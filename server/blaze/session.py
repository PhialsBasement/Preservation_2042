"""Blaze session state and request dispatch.

One BlazeSession exists per connected client. It owns the codec
objects, the domain state that replies are built from, and the queue
of notifications the server pushes without being asked.

Handlers receive a decoded request and return either a message to
send back or None for an empty acknowledgement, which is what the
client expects for several commands.
"""
import threading
from dataclasses import dataclass, field

from .. import fire2
from ..model import Session
from ..tdf import Decoder, Encoder
from ..tdf.builder import Builder
from . import commands


def value_of(message, tag, default=None):
    """A field of a decoded message, or the default when absent.

    Handlers see None when a request had no body or failed to
    decode, so every read goes through here rather than assuming.
    """
    if message is None:
        return default
    found = message.get(tag)
    return default if found is None else found


@dataclass
class BlazeSession:
    """Everything one connected client needs."""

    schema: object
    state: Session = field(default_factory=Session)
    notifications: list = field(default_factory=list)
    world: object = None
    content: object = None
    address: object = None
    # the live matchmaking search, as (session id, game id)
    matchmaking: object = None
    # what the client told us in updateNetworkInfo, echoed back in
    # its extended data
    ping_sites: dict = field(default_factory=dict)
    qos: object = None
    # every Blaze object this session belongs to, in join order
    memberships: list = field(default_factory=list)
    # the client's own connection group, which it reports as BTPL
    # when it creates its party. EA lists the same value for the
    # player in every game, and the client meshes to whatever we list
    connection_group: int = 0
    # extended data DMAP, keyed by (component << 16) | key
    data_map: dict = field(default_factory=lambda: {0x78020001: 0})
    user_info_attribute: int = 0
    geo_opt_in: bool = True
    geo_override: dict = field(default_factory=dict)
    device_id: str = ""
    client_data: dict = field(default_factory=dict)
    client_metrics: dict = field(default_factory=dict)
    # Blaze::ClientState as (mode, status)
    client_state: tuple = (0, 0)
    connection_active: bool = True
    ping_suspended_for: int = 0
    logged_in_at: int = 0
    # a dedicated server that came in through trustedLogin
    is_server: bool = False
    # the client named its own identity at login, so the gateway
    # auth call records the pairing rather than deciding it
    identity_named: bool = False
    # the menu client inside a dedicated server copy
    server_client: bool = False
    # the tunnel port this client really binds, when it told us.
    # a second client on one machine binds its own port and keeps
    # advertising the default, which points the host at the first
    tunnel_port: int = 0
    # the identity slot this connection holds, given back on close
    slot: int = -1
    # the one time code the login carried, which the gRPC auth call
    # repeats, so the two connections can be joined
    auth_code: str = ""
    grpc_bound: bool = False
    # Glacier: minted at preAuth, repeated at login
    login_queue_token: int = 0
    # Fire2 metadata for the reply being built, taken once
    reply_metadata: bytes = b""
    # Glacier: the game platforms show this player as playing
    primary_external_game: int = 0
    # the TCP peer, as (host, port), for a server's game address
    peer: tuple = ("127.0.0.1", 0)
    # notifications can be queued from another connection's thread
    lock: object = field(default_factory=threading.Lock)

    def host_address(self):
        """Where this session's game server listens.

        Shaped as EA's dedicated host was in the deploy capture: the
        external pair set, the internal pair zero, and the machine id
        the server reported in its own network info update.
        """
        from ..model.game import NetworkAddress
        from ..model.servers import pack_ipv4
        reported = self.address
        # the SDK binds the server's tunnel to the game port it
        # reports as its internal port. that is the port to hand
        # out; the configured one only covers a server that said
        # nothing
        port = 0
        if reported is not None:
            port = reported.internal_port or reported.external_port
        if not port:
            port = self.world.server_game_port if self.world else 25201
        machine = getattr(reported, "machine_id", 0) if reported else 0
        return NetworkAddress(external_ip=pack_ipv4(self.peer[0]),
                              external_port=port,
                              internal_ip=0, internal_port=0,
                              machine_id=machine or 1835772776)

    def belong_to(self, object_id) -> bool:
        """Record membership, saying whether it is new."""
        if object_id in self.memberships:
            return False
        self.memberships.append(object_id)
        return True

    def best_ping_site(self) -> str:
        """The site the client reported the lowest latency to."""
        if not self.ping_sites:
            return ""
        return min(self.ping_sites, key=self.ping_sites.get)

    def __post_init__(self):
        if self.address is None:
            from ..model.game import NetworkAddress
            self.address = NetworkAddress()
        from ..title import current
        self.decoder = Decoder(self.schema)
        self.encoder = Encoder(self.schema)
        self.builder = Builder(self.schema, current().union_list_type)

    def build(self, type_name: str, values: dict):
        return self.builder.build(type_name, values)

    @property
    def context(self) -> int:
        """Fire2 metadata context id, echoed on server notifications."""
        return self.state.persona.persona_id + 4_040_385_000_000

    @property
    def user_session_id(self) -> int:
        """Blaze's id for this connection, distinct from the persona."""
        return self.state.persona.persona_id + 10_430_066_972_812

    @property
    def player_uuid(self) -> str:
        """One uuid for this player, derived from the persona.

        A random uuid4 here made the game's Frostbite onlineId
        random per session, which broke the persona lookup.
        """
        pid = self.state.persona.persona_id
        if not self.state.session_id:
            self.state.session_id = (
                "%08x-%04x-4%03x-8%03x-%012x"
                % (pid & 0xFFFFFFFF, (pid >> 32) & 0xFFFF,
                   (pid >> 48) & 0xFFF, pid & 0xFFF,
                   pid & 0xFFFFFFFFFFFF))
        return self.state.session_id

    @property
    def region(self) -> str:
        return getattr(self.world, "region", "") or ""

    def notify(self, component: int, command: int, message=None,
               metadata: dict = None):
        """Queue a server pushed notification, with its Fire2 metadata.

        `metadata` adds fields to the block, which some Glacier
        notifications carry beside the context.
        """
        body = self.encoder.encode(message) if message is not None else b""
        fields = {"CNTX": self.context, "ERRC": 0}
        fields.update(metadata or {})
        meta = self.encoder.encode(self.builder.build(
            "Blaze::Fire2Metadata", fields))
        with self.lock:
            self.notifications.append(
                fire2.notification(component, command, body, metadata=meta))

    def drain(self):
        with self.lock:
            pending = self.notifications
            self.notifications = []
        return pending


class BlazeError(Exception):
    """A request refused with a Blaze error code.

    The code travels in the reply's Fire2 metadata as ERRC, and the
    message id carries both the reply and notify flags.
    """

    def __init__(self, code: int, why: str = ""):
        super().__init__(why or f"blaze error {code:#010x}")
        self.code = code


# Blaze system errors: the code above, component 0 below
ERR_AUTHENTICATION_REQUIRED = 0x4004_0000
ERROR_FLAGS = fire2.REPLY_FLAG | fire2.NOTIFY_FLAG
# answered before login, as Blaze does: boot, auth, redirect
OPEN_COMPONENTS = (commands.Component.AUTHENTICATION,
                   commands.Component.REDIRECTOR, commands.Component.UTIL)


def error_reply(session, frame, code: int):
    """The frame a refused request gets back."""
    context = session.context if session.logged_in_at else 0
    metadata = session.encoder.encode(session.build(
        "Blaze::Fire2Metadata", {"CNTX": context, "ERRC": code}))
    return fire2.Frame(component=frame.component, command=frame.command,
                       msg_id=frame.msg_id | ERROR_FLAGS,
                       message_type=frame.message_type, metadata=metadata)


def needs_login(session, frame) -> bool:
    """Glacier's Blaze refuses a user command before login."""
    from ..title import GLACIER, current
    if current() is not GLACIER or session.logged_in_at:
        return False
    return frame.component not in OPEN_COMPONENTS


class Dispatcher:
    """Routes a component and command to the handler that answers it."""

    def __init__(self):
        self.handlers = {}

    def on(self, component: int, command: int):
        def decorate(function):
            self.handlers[(int(component), int(command))] = function
            return function
        return decorate

    def handled(self):
        return set(self.handlers)

    def missing(self):
        """Commands seen in real traffic with no handler yet."""
        known = set(commands.COMMANDS)
        return {key for key in known if key not in self.handlers}

    def handle(self, session: BlazeSession, frame: fire2.Frame):
        """Answer one request, returning frames to write back."""
        key = (frame.component, frame.command)
        handler = self.handlers.get(key)
        request = None
        request_type = commands.request_type(*key)
        if request_type and frame.body:
            try:
                request = session.decoder.decode(frame.body, request_type)
            except Exception:
                request = None

        if handler is None:
            # naming an unknown command is a convenience, so it is
            # never allowed to take the connection down with it
            try:
                from .identify import describe
                print("  " + describe(session.schema, frame.component,
                                      frame.command, frame.body,
                                      session.decoder))
            except Exception as exc:
                print(f"  unmapped comp0x{frame.component:04x}/"
                      f"cmd0x{frame.command:02x} {len(frame.body)}B, "
                      f"could not be named: {exc!r}")

        if needs_login(session, frame):
            return [error_reply(session, frame, ERR_AUTHENTICATION_REQUIRED)]
        try:
            reply = handler(session, request) if handler else None
        except BlazeError as refused:
            print(f"  refused comp0x{frame.component:04x}/"
                  f"cmd0x{frame.command:02x}: {refused}")
            session.reply_metadata = b""
            return [error_reply(session, frame, refused.code)]
        body = session.encoder.encode(reply) if reply is not None else b""
        metadata, session.reply_metadata = session.reply_metadata, b""
        frames = [fire2.reply_to(frame, body, metadata)]
        frames.extend(session.drain())
        return frames


dispatcher = Dispatcher()
