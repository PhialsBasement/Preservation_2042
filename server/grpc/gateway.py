"""The entry point the transport calls.

Owns the services and the router, turns one inbound call into a
reply, and converts a raised status into gRPC trailers. Keeping this
here means the HTTP/2 layer never imports a controller.
"""
from dataclasses import dataclass, field

from ..content import ContentStore
from ..model import World
from .framing import decode_messages, encode_message, response_headers, \
    response_trailers
from .routing import Call, OK, RpcError, router
from .services import Services
from . import controllers  # noqa: F401  (registers every route)


# server streams Glacier's client holds open all session
HELD_OPEN = frozenset((
    "/eadp.friends.v2.FriendsNotificationsService/StreamNotifications",
    "/eadp.feeds.reader.v1.ReaderService/StreamFeedsEvents",
    "/eadp.social.gameinvite.v1.GameInviteService/"
    "SubscribeToReceivedGameInviteNotifications",
))


@dataclass
class Reply:
    """What the transport needs to write back."""

    headers: list
    body: bytes
    trailers: list


@dataclass
class Gateway:
    """Routes gRPC calls into the service layer."""

    world: World = field(default_factory=World)
    content: ContentStore = field(default_factory=ContentStore)
    services: Services = None

    def __post_init__(self):
        if self.services is None:
            self.services = Services(self.world, self.content)

    def load_content(self, path) -> int:
        loaded = self.content.load(path)
        return loaded

    def handles(self, path: str) -> bool:
        return router.handles(path)

    def call(self, path: str, body: bytes, session,
             peer_address: str = "") -> Reply:
        """Answer one gRPC call."""
        request = Call(path=path, body=self._payload(body), session=session,
                       world=self.world, content=self.content,
                       services=self.services)
        request.peer_address = peer_address
        try:
            message = router.dispatch(request)
        except RpcError as error:
            return Reply(response_headers(), b"",
                         response_trailers(error.code, error.message))
        # a server stream that ends after a few messages answers
        # with a list of them
        messages = message if isinstance(message, list) else [message]
        body = b"".join(encode_message(each.to_bytes()) for each in messages)
        return Reply(response_headers(), body, response_trailers(OK))

    # server streaming on retail: the client keeps it open and the
    # backend pushes each inventory event or level as it happens
    STREAMED = "/client.inventory.ClientInventory/getInventoryNotifications"
    RANK_UPS = "/client.rank.ClientRank/getRankUpNotifications"

    def stream_open(self, path: str, body: bytes, session):
        """The first messages of a call served as an open stream, or
        None when the call is answered once.

        The hosting server's read names its player and stays a
        single reply. A client's call opens the stream: a status
        comes first, which EA's stream reader takes as established
        without handing the module a delta, then anything queued.
        """
        if path in HELD_OPEN:
            # Glacier's push channels: open, and quiet until the
            # server has something for the player
            return []
        if self._local(path) == self.RANK_UPS:
            return [b"\x12\x00"] + self.stream_poll(path, session)
        if self._local(path) != self.STREAMED:
            return None
        from .schema import inventory as inventory_shape
        request = inventory_shape.InventoryNotificationsRequest.read(
            self._payload(body))
        if request.player:
            return None
        return [b"\x12\x00"] + self.stream_poll(path, session)

    def stream_poll(self, path: str, session) -> list:
        """Messages to push on an open stream now."""
        if session is None:
            return []
        local = self._local(path)
        if local == self.STREAMED:
            return self.services.inventory.client_stream_messages(session)
        if local == self.RANK_UPS:
            return self.services.progression.client_stream_messages(session)
        return []

    @staticmethod
    def _local(path: str) -> str:
        from ..title import current
        return current().local_path(path)

    def auth_identity(self, path: str, body: bytes):
        """The account behind an auth call, as (code, key, platform).

        This is the only place the client names itself: the Blaze
        login sends every platform field empty. None for any other
        call, so the transport can ask about each one cheaply.
        """
        if path.endswith("/viaJWT"):
            return self._jwt_identity(body)
        if path.endswith("/viaAuthCode") is False:
            return None
        from .schema import account as account_shape
        try:
            wanted = account_shape.ViaAuthCodeRequest.read(
                self._payload(body))
        except Exception as error:
            print(f"  auth call undecodable: {error}")
            return None
        platform = account_shape.PlatformInfo.read(wanted.platform)
        return (wanted.auth_code, wanted.platform_account_id,
                platform.platform)

    def _jwt_identity(self, body: bytes):
        """Glacier's auth call: the EA token is the code and the id.

        The Blaze login carried the same token, so it pairs the two
        connections exactly as Kingston's auth code does.
        """
        from .. import tokens
        from .schema import account as account_shape
        try:
            wanted = account_shape.ViaJwtRequest.read(self._payload(body))
        except Exception as error:
            print(f"  auth call undecodable: {error}")
            return None
        key, _name, platform = tokens.account_of(wanted.token)
        named = account_shape.PlatformInfo.read(wanted.platform).platform
        return wanted.token, key, named or platform

    def _payload(self, body: bytes) -> bytes:
        """Unwrap the first gRPC frame, tolerating an empty body."""
        if not body:
            return b""
        for _compressed, payload in decode_messages(body):
            return payload
        return b""

    def coverage(self) -> tuple:
        """How many methods have controllers, and what is missing."""
        return len(router.routes), sorted(router.missing)
