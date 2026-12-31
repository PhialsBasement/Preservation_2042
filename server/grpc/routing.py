"""Method routing and the call context handed to a controller.

A controller receives everything it needs to answer without reaching
for globals: the decoded request body, the caller's session, the
world, and the content store. Returning a Message is enough; the
transport frames it.
"""
from dataclasses import dataclass, field

from ..protobuf.codec import Message

OK = "0"
UNKNOWN = "2"
NOT_FOUND = "5"
UNIMPLEMENTED = "12"
INTERNAL = "13"


class RpcError(Exception):
    """A gRPC status to return instead of a message."""

    def __init__(self, code: str = UNKNOWN, message: str = ""):
        super().__init__(message or code)
        self.code = code
        self.message = message


@dataclass
class Call:
    """One inbound gRPC call."""

    path: str
    body: bytes
    session: object = None
    world: object = None
    content: object = None
    services: object = None

    def read(self, descriptor):
        """Decode the request body against a descriptor."""
        return descriptor.read(self.body)

    @property
    def message(self) -> Message:
        return Message.parse(self.body) if self.body else Message()


@dataclass
class Router:
    """Maps a gRPC method path to the controller that answers it."""

    routes: dict = field(default_factory=dict)
    prefixes: dict = field(default_factory=dict)
    missing: set = field(default_factory=set)
    # routes one title alone answers, by title then path; they
    # win over shared ones, so both titles' paths can differ
    title_routes: dict = field(default_factory=dict)

    def method(self, path: str, title: str = ""):
        def decorate(function):
            if title:
                self.title_routes.setdefault(title, {})[path] = function
            else:
                self.routes[path] = function
            return function
        return decorate

    def service(self, prefix: str):
        """Answer every method of one service the same way."""
        def decorate(function):
            self.prefixes[prefix] = function
            return function
        return decorate

    def handles(self, path: str) -> bool:
        return self._find(path) is not None

    def _find(self, path: str):
        """The controller for a path, the title's own one first.

        Glacier calls arrive as /santiago.client.*. A controller
        registered under that full path answers in Glacier's
        shapes; without one, the shared /client.* route does.
        """
        from ..title import current
        title = current()
        own = self.title_routes.get(title.key, {}).get(path)
        if own is not None:
            return own
        local = title.local_path(path)
        for candidate in dict.fromkeys((path, local)):
            handler = self.routes.get(candidate)
            if handler is not None:
                return handler
            for prefix, catchall in self.prefixes.items():
                if candidate.startswith(prefix):
                    return catchall
        return None

    def dispatch(self, call: Call):
        """Run the controller for a call, or report it unimplemented."""
        handler = self._find(call.path)
        if handler is None:
            self.missing.add(call.path)
            raise RpcError(UNIMPLEMENTED, f"no controller for {call.path}")
        result = handler(call)
        if result is None:
            return Message()
        return result

    def paths(self) -> list:
        return sorted(self.routes)


router = Router()
