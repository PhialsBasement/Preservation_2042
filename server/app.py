"""Listeners: TLS termination and protocol selection.

Three ports, matching what the client expects:

    443    HTTPS, carrying HTTP/1.1 and, after ALPN, HTTP/2 for gRPC
    10040  Blaze Fire2, plain for Kingston and TLS for Glacier
    44325  redirector

The client picks HTTP/2 through ALPN, so one listener serves both web
protocols and dispatches on what was negotiated.
"""
import os
import signal
import socket
import ssl
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path

from . import fire2
from . import rtm
from . import title as titles
from . import tokens
from .admin.sides import SideKeeper
from .blaze import registry as _registry  # noqa: F401  (registers handlers)
from .blaze import commands
from .blaze.session import BlazeSession, dispatcher
from .blaze.redirector import Redirector
from .content import ContentStore
from .grpc import Gateway
from .grpc.framing import (GZIP, decode_messages, encode_message,
                           response_headers, response_trailers)
from .grpc.routing import NOT_FOUND, RpcError
from .http1 import ServiceConfig, build_router
from .http2 import Http2Connection, PREFACE
from .model import (Account, CareerStore, Persona, PlayerDirectory,
                    Session, World)
from .model.matches import MatchLog
from .model.picks import rules_for
from .tdf import Schema

HTTPS_PORT = 443
BLAZE_PORT = 10040
REDIRECTOR_PORT = 44325
GOS_REDIRECTOR_PORT = 42127

BACKLOG = 64
READ_SIZE = 65536
# how often an HTTP/2 connection with an open server stream checks
# for messages to push while no bytes arrive
STREAM_POLL = 0.5
# how long one reply may take to leave. the poll above is a read
# timeout, and python counts a whole write against it: the menu's
# catalogues are megabytes, which a player on a slow link or a VPN
# cannot take in half a second, so they were cut off mid login
SEND_SECONDS = 120.0
# replies this big are compressed for a client that takes gzip
COMPRESS_FROM = 64 * 1024
# where a client says which player it is launching as, before it
# logs in. plain text, one line: "identity <name>"
IDENTITY_PORT = 10041
# the id a client repeats so a second socket reaches its player
SESSION_HEADER = "x-gateway-session-id"
FORWARDED_HEADER = "x-forwarded-for"


def forwarded_client(peer: str, headers) -> str:
    """The real client behind a proxy on this machine.

    A gateway connection is paired to its Blaze login by address,
    and a proxy in front makes every player look like the proxy,
    so they all pair with the first login or with none. Only a
    proxy reaching us locally is believed, since the header is
    the client's own word everywhere else.
    """
    if not _is_local_proxy(peer):
        return peer
    sent = (headers or {}).get(FORWARDED_HEADER, "")
    first = sent.split(",")[0].strip()
    return first or peer


def _is_local_proxy(peer: str) -> bool:
    """Loopback, or a docker bridge on this machine."""
    if peer in ("127.0.0.1", "::1", "localhost"):
        return True
    parts = peer.split(".")
    if len(parts) != 4 or not all(p.isdigit() for p in parts):
        return False
    first, second = int(parts[0]), int(parts[1])
    if first == 172 and 16 <= second <= 31:
        return True
    return first == 10
# what may be called without naming a player: the bootstrap a
# client runs before it has an identity, and the server routes,
# which carry the player they are about in the request itself
BOOTSTRAP = ("/client.config.", "/client.localization.",
             "/client.authentication.", "/eadp.", "/Shield.",
             "/server.")
# how often a changed career is written. saving costs
# nothing when nothing changed
SAVE_SECONDS = 20


@dataclass
class ServerConfig:
    schema_path: Path
    cert_path: Path
    key_path: Path
    host: str = "0.0.0.0"
    service: ServiceConfig = field(default_factory=ServiceConfig)
    content_path: Path = None
    # serve the recorded career, which reproduces EA's replies
    # exactly, to tell our construction apart from the protocol
    recorded_career: bool = False
    # where the account to seat pairing is kept between runs
    players_path: Path = None
    # where each player's progression is kept between runs. with
    # none, a career lives only as long as this process
    careers_path: Path = None
    # the install the dedicated server copy shares with us
    game_dir: Path = None
    https_port: int = HTTPS_PORT
    blaze_port: int = BLAZE_PORT
    redirector_port: int = REDIRECTOR_PORT
    gos_redirector_port: int = GOS_REDIRECTOR_PORT
    # the other ports the endpoint map sends the client to
    service_ports: tuple = ()
    # where bans are kept between runs, and the admin port. with
    # no password only loopback is served
    bans_path: Path = None
    rcon_port: int = 0
    rcon_password: str = ""
    # the web panel. no port leaves it off
    panel_port: int = 0
    panel_password: str = ""
    quiet: bool = False


def make_context(config: ServerConfig) -> ssl.SSLContext:
    from .certificate import ensure
    ensure(Path(config.cert_path), Path(config.key_path))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(config.cert_path), str(config.key_path))
    context.set_alpn_protocols(["h2", "http/1.1"])
    # EA DirtySDK expects TLS 1.2 with classic ECDHE-RSA cipher suites,
    # so widen from the modern defaults rather than assume TLS 1.3.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    try:
        context.set_ciphers("DEFAULT:@SECLEVEL=1")
    except ssl.SSLError:
        pass
    try:
        context.set_ecdh_curve("prime256v1")
    except (ValueError, ssl.SSLError):
        pass
    return context


class GameServices:
    """Owns the shared schema and serves every listener."""

    def __init__(self, config: ServerConfig):
        self.config = config
        self.title = titles.current()
        self.schema = Schema.load(config.schema_path)
        if self.title.schema_overlay:
            added = self.schema.extend(self.title.schema_overlay)
            if not config.quiet:
                print(f"schema: {added} {self.title.codename} member(s) "
                      f"from {self.title.schema_overlay.name}")
        self.router = build_router(config.service)
        self.context = make_context(config)
        self.world = World(blaze_host=config.service.blaze_host,
                           blaze_port=config.service.blaze_port)
        if config.game_dir:
            self.world.game_dir = Path(config.game_dir)
        self._use_ping_sites()
        self._use_careers()
        self._use_bans()
        self.content = ContentStore()
        if config.content_path and Path(config.content_path).exists():
            loaded = self.content.load(config.content_path)
            if not config.quiet:
                print(f"content: {loaded} records "
                      f"{self.content.summary()}")
        if self.title is titles.KINGSTON:
            from .content.playlists import add_playlists
            added = add_playlists(self.content)
            if added and not config.quiet:
                print(f"content: added playlists {', '.join(added)}")
            if config.game_dir:
                from tools.selfhost import LEVEL_PATHS
                from .content.maps import add_maps
                maps = add_maps(self.content, config.game_dir, LEVEL_PATHS)
                if maps and not config.quiet:
                    print(f"content: added maps {', '.join(maps)}")
        # the admin commands read the rotation out of the content
        # store, so the world carries it rather than a session
        self.world.content = self.content
        # translation bundles are content served over plain HTTP
        self.router.content = self.content
        self.gateway = Gateway(world=self.world, content=self.content)
        self.session = self._player_session()
        # identities are seats, claimed at connect and given back at
        # close, so a relaunch is the same player rather than the next
        # number. the directory remembers which account owns a seat
        self.world.players = PlayerDirectory(
            path=config.players_path,
            base_persona_id=self.session.persona.persona_id,
            base_nucleus_id=self.session.account.nucleus_id,
            base_name=self.session.persona.name,
            careers=self.world.careers)
        self._blaze_lock = threading.Lock()
        # who the autosave writes. the configured player stays out:
        # it shares its id with the first account, never its career
        self._slot_sessions = {}
        self._threads = []

    def _use_ping_sites(self):
        """Point Glacier's ping sites at this server's reflector.

        Each site keeps its region name, so the client's labels
        still resolve, and gets its own token to sign probes with.
        """
        port = self.title.qos_port
        if port == 0:
            return
        import secrets
        for site in self.world.ping_sites:
            site.address = self.config.service.blaze_host
            site.port = port
            site.token = secrets.token_bytes(16)

    def _use_careers(self):
        """Keep progression between runs, unless told otherwise.

        The recorded career is exempt: it exists to reproduce EA's
        replies byte for byte, so writing a played version of it
        back would quietly retire the only control we have.
        """
        folder = self.config.careers_path
        if not folder:
            return
        if self.config.recorded_career:
            if not self.config.quiet:
                print("careers: not kept, the recorded career is a control")
            return
        self.world.careers = CareerStore(folder)
        self.world.matches = MatchLog(Path(folder).parent / "matches.json")
        if not self.config.quiet:
            print(f"careers kept in {self.world.careers.path}")

    def _use_bans(self):
        """Keep bans between runs, so one outlives a restart."""
        from .model.bans import BanStore
        self.world.bans = BanStore(self.config.bans_path)
        if self.config.quiet:
            return
        kept = len(self.world.bans.entries)
        where = self.config.bans_path or "memory only"
        print(f"bans: {kept} kept in {where}")

    def save_career(self, state) -> bool:
        """Write one player's career, if they changed it."""
        store = self.world.careers
        if store is None or state is None or state.is_server:
            return False
        if not store.save(state.persona.persona_id, state.career):
            return False
        print(f"  career saved: {state.persona.name} "
              f"({state.persona.persona_id})")
        return True

    def save_careers(self) -> int:
        """Write every career a player has changed."""
        if self.world.careers is None:
            return 0
        with self._blaze_lock:
            everyone = list(self._slot_sessions.values())
        return sum(1 for state in everyone if self.save_career(state))

    def _autosave(self):
        """Write changed careers on a timer, for a hard shutdown.

        A career can change while it is being written out, which
        Python reports as a RuntimeError on the copy. The write is
        then abandoned and the next tick redoes it, because the
        change that interrupted it also marks the career dirty.
        """
        while True:
            time.sleep(SAVE_SECONDS)
            try:
                self.save_careers()
                self.world.matches.save()
            except RuntimeError as error:
                print(f"  career changed while saving, retrying "
                      f"in {SAVE_SECONDS}s: {error}")

    def _player_session(self) -> Session:
        """The player this server is hosting.

        The career starts empty and is filled by what the player
        does. Nothing about a player is ever seeded from a capture:
        a recording describes whoever was recorded, so serving it
        back would hand every player that person's career.
        """
        session = Session()
        # every other player is derived from this one, so the
        # title's persona namespace and platform start here
        session.persona.namespace = self.title.namespace
        session.persona.platform = self.title.platform
        careers = self.gateway.services.careers
        if self.config.recorded_career:
            session.career = careers.reference()
            if not self.config.quiet:
                print(f"player: {session.persona.name} (recorded career, "
                      f"replies match the capture byte for byte)")
            return session
        session.career = careers.fresh()
        if not self.config.quiet:
            print(f"player: {session.persona.name} (new career)")
        return session

    def start(self):
        """Bind every listener and return once they are accepting."""
        self.listen(self.config.https_port, self.handle_web)
        self.listen(self.config.blaze_port, self.handle_blaze,
                    tls=self.title.blaze_tls)
        if self.config.redirector_port != self.config.https_port:
            self.listen(self.config.redirector_port, self.handle_web)
        self.listen(self.config.gos_redirector_port, self.handle_redirector)
        self.listen(42230, self.handle_web)
        self.listen(IDENTITY_PORT, self.handle_identity, tls=False)
        for port in sorted(self.config.service_ports):
            self.listen(port, self.handle_service)
        if self.title.qos_port:
            from .qos_reflector import QosReflector
            QosReflector(self.world, self.config.host,
                         self.title.qos_port).start()
            if not self.config.quiet:
                print(f"qos reflector on udp {self.config.host}:"
                      f"{self.title.qos_port} for "
                      f"{len(self.world.ping_sites)} ping site(s)")
        self._start_rcon()
        self._start_panel()
        SideKeeper(self.world).start()
        if self.world.careers is not None:
            keeper = threading.Thread(target=self._autosave, daemon=True)
            keeper.start()

    def _start_rcon(self):
        """Bind the admin port, when one was asked for."""
        if not self.config.rcon_port:
            return
        from .admin import RconService
        self.rcon = RconService(self.world, self.config.rcon_password)
        self.listen(self.config.rcon_port, self.rcon.handle, tls=False)
        if self.config.quiet:
            return
        guard = ("password required" if self.config.rcon_password
                 else "loopback only, no password set")
        print(f"rcon: :{self.config.rcon_port}, {guard}")

    def _start_panel(self):
        """Serve the web panel, when a port was asked for."""
        if not self.config.panel_port:
            return
        from .panel import PanelService
        kept = self.config.careers_path or self.config.players_path
        self.panel = PanelService(
            self.world, self.config.panel_password,
            Path(kept).parent if kept else None)
        try:
            self.panel.start(self.config.host, self.config.panel_port)
        except OSError as error:
            # the game matters more than the page about it
            print(f"panel: not started on :{self.config.panel_port}, "
                  f"{error}")
            return
        if self.config.panel_password:
            where, guard = self.config.service.blaze_host, "password required"
        else:
            where, guard = "localhost", "loopback only, no password set"
        print(f"panel: http://{where}:{self.config.panel_port}, {guard}")

    def serve_forever(self):
        self.start()
        try:
            for thread in self._threads:
                thread.join()
        finally:
            # a shutdown is usually a keyboard interrupt, so the
            # last few minutes of play are saved on the way out.
            # a second interrupt lands mid save and loses them, so
            # the signal is dropped until the writing is done
            for kind in (signal.SIGINT, signal.SIGTERM):
                signal.signal(kind, signal.SIG_IGN)
            self.save_careers()
            self.world.matches.save()

    def listen(self, port: int, handler, tls=True):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((self.config.host, port))
        server.listen(BACKLOG)
        if not self.config.quiet:
            print(f"listening on {self.config.host}:{port} tls={tls}")
        thread = threading.Thread(target=self._accept,
                                  args=(server, handler, tls), daemon=True)
        thread.start()
        self._threads.append(thread)

    def _accept(self, server, handler, tls):
        while True:
            raw, address = server.accept()
            worker = threading.Thread(target=self._wrap,
                                      args=(raw, address, handler, tls),
                                      daemon=True)
            worker.start()

    def _wrap(self, raw, address, handler, tls):
        local_port = raw.getsockname()[1]
        if tls:
            try:
                peek = raw.recv(16, socket.MSG_PEEK)
                print(f"conn on :{local_port} from {address} "
                      f"first: {peek.hex()}")
                conn = self.context.wrap_socket(raw, server_side=True)
            except ssl.SSLError as error:
                print(f"tls handshake failed on :{local_port} from "
                      f"{address}: {error}")
                raw.close()
                return
            except OSError as error:
                # the client opens sockets it then abandons. linux
                # calls that an EOF, windows calls it a reset, and
                # a reset used to take the worker down with it
                print(f"connection on :{local_port} from {address} "
                      f"left before TLS: {error}")
                raw.close()
                return
        else:
            print(f"raw conn on :{local_port} from {address}")
            conn = raw
        try:
            handler(conn, address)
        except (ConnectionError, ssl.SSLError) as error:
            if not self.config.quiet:
                print(f"connection from {address} ended: {error}")
        except OSError as error:
            if not self.config.quiet:
                print(f"socket error from {address}: {error}")
        except Exception:
            # a handler defect must be visible, never swallowed
            traceback.print_exc()
        finally:
            conn.close()

    def handle_service(self, conn, address):
        """A port the endpoint map names, other than the web one.

        Realtime messaging, chat, stats and leaderboards each live
        on their own port at EA. The client has never reached any
        of them here, so there is nothing to implement against yet.
        This answers the ones that speak a protocol we already know
        and, for anything else, writes down what arrived so it can
        be read rather than guessed at.
        """
        port = conn.getsockname()[1]
        protocol = conn.selected_alpn_protocol()
        print(f"service connection on :{port} from {address}: "
              f"alpn={protocol!r}")
        if protocol == "h2":
            return self._serve_http2(conn, self.session, address[0])
        opening = conn.recv(READ_SIZE)
        if not opening:
            print(f"  :{port} closed without saying anything")
            return
        if bytes(opening[:len(PREFACE)]) == PREFACE:
            return self._serve_http2(conn, self.session, address[0], opening)
        if self.title is titles.GLACIER and opening.startswith(b"GET "):
            return self._upgrade_opening(conn, opening)
        if rtm.looks_framed(opening):
            return self._serve_rtm(conn, port, opening)
        if opening[:4].decode("latin-1").isalpha():
            print(f"  :{port} speaks text: {bytes(opening[:120])!r}")
            return self._serve_http1(conn, self.session, address[0])
        self._describe_service(port, opening, conn)

    def _serve_rtm(self, conn, port: int, opening: bytes):
        """The realtime messaging channel, frame by frame.

        This is the push channel: the client holds it open for the
        whole session and the backend sends events down it. Only
        the login and the heartbeat are answered so far, and every
        other frame is named by its slot so it can be read.
        """
        if self.title is titles.GLACIER:
            return self._serve_glacier_rtm(conn, port, opening)
        buffer = bytearray(opening)
        key = self.session.session_key
        while True:
            while True:
                try:
                    payload = rtm.read_frame(buffer)
                except rtm.FrameError as error:
                    print(f"  :{port} rtm gave up: {error}")
                    return
                if payload is None:
                    break
                print(f"  rtm recv {len(payload)}B  {rtm.describe(payload)}")
                reply = rtm.answer(payload, key)
                if reply:
                    conn.sendall(reply)
                    print(f"  rtm sent {len(reply)}B  "
                          f"{rtm.describe(reply[4:])}")
            data = conn.recv(READ_SIZE)
            if not data:
                print(f"  :{port} rtm closed")
                return
            buffer += data

    def _serve_glacier_rtm(self, conn, port: int, opening: bytes,
                           websocket: bool = False):
        """Glacier's realtime messaging, on a socket or a websocket."""
        from . import rtm_glacier
        lock = threading.Lock()

        def send(payload: bytes):
            framed = rtm.frame(payload)
            with lock:
                conn.sendall(rtm_glacier.write_ws(framed)
                             if websocket else framed)

        link = rtm_glacier.Connection(self.rtm_sessions, self.world, send)
        buffer = bytearray(opening)
        stream = bytearray()
        try:
            while True:
                if websocket:
                    while True:
                        found = rtm_glacier.read_ws(buffer)
                        if found is None:
                            break
                        opcode, data = found
                        if opcode == rtm_glacier.OP_CLOSE:
                            return
                        if opcode == rtm_glacier.OP_PING:
                            conn.sendall(rtm_glacier.write_ws(
                                data, rtm_glacier.OP_PONG))
                            continue
                        stream += data
                else:
                    stream, buffer = buffer, bytearray()
                while True:
                    try:
                        payload = rtm.read_frame(stream)
                    except rtm.FrameError as error:
                        print(f"  :{port} rtm gave up: {error}")
                        return
                    if payload is None:
                        break
                    for reply in link.answer(payload):
                        send(reply)
                data = conn.recv(READ_SIZE)
                if not data:
                    return
                buffer += data
        finally:
            link.close()

    def _upgrade_opening(self, conn, opening: bytes):
        """A request opening a service port: Glacier's websocket."""
        buffer = bytearray(opening)
        while b"\r\n\r\n" not in buffer:
            data = conn.recv(READ_SIZE)
            if not data:
                return
            buffer += data
        end = buffer.find(b"\r\n\r\n")
        head = bytes(buffer[:end]).decode("latin-1", "replace")
        if "upgrade: websocket" not in head.lower():
            print(f"  service port asked for {head.splitlines()[0]!r}")
            return
        return self._serve_websocket(conn, head, bytes(buffer[end + 4:]))

    def _serve_websocket(self, conn, head: str, rest: bytes):
        """An upgrade to a websocket, which Glacier's overlay uses."""
        from . import rtm_glacier
        key = ""
        for line in head.split("\r\n")[1:]:
            name, _, value = line.partition(":")
            if name.strip().lower() == "sec-websocket-key":
                key = value.strip()
        conn.sendall(rtm_glacier.handshake(key))
        port = conn.getsockname()[1]
        return self._serve_glacier_rtm(conn, port, rest, websocket=True)

    def _describe_service(self, port: int, opening: bytes, conn):
        """Write down an unknown protocol until it stops talking."""
        total = 0
        data = opening
        while data:
            total += len(data)
            print(f"  :{port} {len(data)}B ({total}B so far)")
            print(f"    hex {data[:64].hex()}")
            print(f"    txt {''.join(chr(c) if 32 <= c < 127 else '.' for c in data[:96])}")
            try:
                data = conn.recv(READ_SIZE)
            except (ConnectionError, ssl.SSLError, OSError) as error:
                print(f"  :{port} ended: {error}")
                return
        print(f"  :{port} closed after {total}B")

    def handle_web(self, conn, address):
        """HTTP/1.1 or HTTP/2, depending on what ALPN chose."""
        protocol = conn.selected_alpn_protocol()
        if not self.config.quiet:
            print(f"web connection from {address}: alpn={protocol!r}")
        state = self.session
        if protocol == "h2":
            self._serve_http2(conn, state, address[0])
        else:
            self._serve_http1(conn, state, address[0])

    def _serve_http1(self, conn, state, peer=""):
        buffer = bytearray()
        while True:
            data = conn.recv(READ_SIZE)
            if not data:
                return
            buffer += data
            while True:
                # the client speaks HTTP/2 without negotiating it by
                # ALPN, either from the first byte or after an HTTP/1.1
                # request on the same socket
                if bytes(buffer[:len(PREFACE)]) == PREFACE:
                    return self._serve_http2(conn, state, peer,
                                             bytes(buffer))
                if PREFACE.startswith(bytes(buffer)):
                    break
                end = buffer.find(b"\r\n\r\n")
                if end < 0:
                    break
                head = bytes(buffer[:end]).decode("latin-1", "replace")
                lines = head.split("\r\n")
                method, path = (lines[0].split(" ") + ["", ""])[:2]
                if (self.title is titles.GLACIER
                        and "upgrade: websocket" in head.lower()):
                    return self._serve_websocket(conn, head,
                                                 bytes(buffer[end + 4:]))
                length = 0
                for line in lines[1:]:
                    if line.lower().startswith("content-length:"):
                        length = int(line.split(":", 1)[1].strip() or 0)
                total = end + 4 + length
                if len(buffer) < total:
                    break
                body = bytes(buffer[end + 4:total])
                del buffer[:total]
                response = self.router.dispatch(method, path, state, body)
                if not self.config.quiet:
                    print(f"  HTTP {method} {path} -> {response.status} "
                          f"{len(response.body)}B "
                          f"{bytes(response.body[:120])!r}")
                conn.sendall(response.to_bytes())

    @staticmethod
    def _send(conn, data: bytes):
        """Write everything, however slowly the player takes it."""
        polling = conn.gettimeout()
        conn.settimeout(SEND_SECONDS)
        try:
            conn.sendall(data)
        finally:
            conn.settimeout(polling)

    def _serve_http2(self, conn, state, peer="", pending=b""):
        http2 = Http2Connection()
        self._send(conn, http2.initial_frames())
        # server streams held open: stream id -> (path, session). the
        # socket is polled so their messages go out between reads
        streams = {}
        conn.settimeout(STREAM_POLL)
        while True:
            if pending:
                data, pending = pending, b""
            else:
                try:
                    data = conn.recv(READ_SIZE)
                except (socket.timeout, TimeoutError):
                    data = None
                if data == b"":
                    return
            if data:
                requests, outgoing = http2.receive(data)
                if outgoing:
                    self._send(conn, outgoing)
                for request in requests:
                    try:
                        state = self._bind_identity(request, state, peer)
                    except RpcError as refused:
                        self._send(conn, http2.respond(
                            request.stream_id, response_headers(), b"",
                            response_trailers(refused.code, refused.message)))
                        print(f"  grpc {request.path} refused: "
                              f"{refused.message}", flush=True)
                        continue
                    first = self.gateway.stream_open(request.path,
                                                     request.body, state)
                    if first is not None:
                        out = http2.open_stream(request.stream_id,
                                                response_headers())
                        for payload in first:
                            out += http2.push(request.stream_id,
                                              encode_message(payload))
                        self._send(conn, out)
                        streams[request.stream_id] = (request.path, state)
                        print(f"  grpc {request.path} held open as stream "
                              f"{request.stream_id}", flush=True)
                        continue
                    reply = self._answer_grpc(http2, request, state, peer)
                    self._send(conn, reply)
                    if not self.config.quiet:
                        print(f"  grpc {request.path} -> {len(reply)}B")
                if not self.config.quiet:
                    print(f"  h2 recv={len(data)}B requests={len(requests)} "
                          f"sent={len(outgoing)}B")
            for sid, (path, owner) in list(streams.items()):
                if http2.is_reset(sid):
                    streams.pop(sid)
                    print(f"  grpc stream {sid} {path} reset by the client",
                          flush=True)
                    continue
                messages = self.gateway.stream_poll(path, owner)
                if messages:
                    self._send(conn, b"".join(
                        http2.push(sid, encode_message(m))
                        for m in messages))
                    print(f"  grpc stream {sid} {path}: pushed "
                          f"{len(messages)} message(s)", flush=True)

    def _bind_identity(self, request, state, peer=""):
        """Serve the player this request belongs to, not seat 0.

        Three ways in, in this order: the session id a client
        repeats on its later calls (Kingston's header, or the sid in
        Glacier's bearer token), the auth call that pairs a gRPC
        connection with a Blaze login, and the connection's own
        state once it has one. A call that needs a player and names
        none is refused rather than served somebody else's career.
        """
        headers = getattr(request, "headers", None) or {}
        peer = forwarded_client(peer, headers)
        wanted = (headers.get(SESSION_HEADER, "")
                  or tokens.session_id_of(tokens.bearer(headers)))
        if wanted:
            found = self._session_by_id(wanted)
            if found is None:
                raise RpcError(NOT_FOUND, f"no live session {wanted}")
            return found
        named = self.gateway.auth_identity(request.path, request.body)
        if named is not None:
            return self._bind_auth(named, state, peer)
        local = self.title.local_path(request.path)
        if self._is_live(state) or local.startswith(BOOTSTRAP):
            return state
        raise RpcError(NOT_FOUND, f"{request.path} names no session")

    def _session_by_id(self, wanted: str):
        """The live player whose session carries this id."""
        with self.world.lock:
            for entry in self.world.sessions:
                if getattr(entry, "is_server", False):
                    continue
                if entry.state.session_id == wanted and entry.state.connected:
                    return entry.state
        return None

    def _is_live(self, state) -> bool:
        """Does a live connection already own this state?

        The configured player counts too: it is what a web
        connection starts with, including the server copy's, whose
        gateway calls name their player in the request body.
        """
        if state is self.session:
            return True
        with self.world.lock:
            return any(entry.state is state for entry in self.world.sessions)

    def _bind_auth(self, named, state, peer=""):
        """Pair this gRPC connection with the Blaze login behind it."""
        code, key, platform = named
        owner = self.world.session_for_auth(code, peer)
        if owner is None:
            print(f"  auth from {peer}: account {key or '?'} has no "
                  f"blaze login yet, serving seat 0")
            return state
        owner.grpc_bound = True
        entry = self.world.players.bind(key, platform, owner.slot)
        # a client that named itself at login keeps that identity;
        # this call only records which account it belongs to
        if getattr(owner, "identity_named", False) is False:
            self._adopt_account(owner, entry)
        # reading it stamps the id the client repeats later, so a
        # second socket of the same player reaches the same career
        owner.player_uuid
        joined = "by code" if code == owner.auth_code else "by host"
        print(f"  auth from {peer}: account {key or '?'} ({platform}) "
              f"is {owner.state.persona.name!r} persona "
              f"{owner.state.persona.persona_id}, seat {owner.slot}, "
              f"joined {joined}")
        return owner.state

    def _adopt_account(self, owner, entry: dict):
        """Give a connection the identity its own account owns.

        The client names its platform account here, and that is the
        only identity it ever presents, so the persona and the
        career follow from it rather than from the seat the
        connection happened to claim.
        """
        if not entry:
            return
        persona = owner.state.persona
        wanted = int(entry.get("persona_id") or 0)
        if wanted and wanted != persona.persona_id:
            persona.persona_id = wanted
            owner.state.account.nucleus_id = int(
                entry.get("nucleus_id") or owner.state.account.nucleus_id)
            # the uuid and the session id are derived from the
            # persona, so they are taken again for the new one
            owner.state.session_id = ""
            store = self.world.careers
            stored = store.load(wanted) if store is not None else None
            owner.state.career = (stored if stored is not None
                                  else self.gateway.services.careers.fresh())
            with self._blaze_lock:
                self._slot_sessions[owner.slot] = owner.state
            print(f"  career for account is persona {wanted}: rank "
                  f"{owner.state.career.rank}, "
                  f"{len(owner.state.career.owned_items)} granted item(s)")
        name = entry.get("name")
        if name:
            persona.name = name

    def _answer_grpc(self, http2, request, state, peer=""):
        reply = self.gateway.call(request.path, request.body, state, peer)
        if not self.config.quiet:
            status = dict(reply.trailers).get("grpc-status", "0")
            print(f"  grpc {request.path} -> {len(reply.body)}B "
                  f"status={status}")
        headers, body = self._compressed(request, reply)
        return http2.respond(request.stream_id, headers, body,
                             reply.trailers)

    @staticmethod
    def _compressed(request, reply) -> tuple:
        """The reply's headers and body, gzipped when that helps.

        Only for a client that lists gzip in grpc-accept-encoding.
        BF2042_GRPC_GZIP=0 sends everything as it is.
        """
        accepted = [name.strip() for name in str(request.headers.get(
            "grpc-accept-encoding", "")).split(",")]
        if (len(reply.body) < COMPRESS_FROM or GZIP not in accepted
                or os.environ.get("BF2042_GRPC_GZIP") == "0"):
            return reply.headers, reply.body
        body = b"".join(encode_message(payload, GZIP)
                        for _packed, payload in decode_messages(reply.body))
        return list(reply.headers) + [("grpc-encoding", GZIP)], body

    def _extra_player(self, index: int) -> Session:
        """A distinct player for one connection.

        Derived from the configured player: persona id and account
        id are offset so they never collide, and the persona name
        gets a suffix. Each gets its own fresh career.

        Every connection takes a fresh one, so a dedicated server
        and the player who takes its seat afterwards never share an
        identity, a session key or a career.
        """
        base = self.session
        directory = self.world.players
        persona = Persona(
            persona_id=base.persona.persona_id + index,
            name=(directory.name_for(index) if directory is not None
                  else f"{base.persona.name}_{index + 1}"),
            namespace=base.persona.namespace,
            platform=base.persona.platform,
            is_primary=base.persona.is_primary,
        )
        account = Account(
            nucleus_id=base.account.nucleus_id + index,
            country=base.account.country,
            locale=base.account.locale,
            platform_name=base.account.platform_name,
            platform_account_id=base.account.platform_account_id,
        )
        state = Session(account=account, persona=persona)
        state.career = self.gateway.services.careers.fresh()
        return state

    def _blaze_session(self, address) -> BlazeSession:
        """A Blaze session seated in the lowest free identity.

        A seat is held only while its connection is open, so the
        player who launches first is the same person on every launch
        instead of being pushed along by whatever else connected.
        """
        slot = self.world.players.claim(None)
        with self._blaze_lock:
            state = self._extra_player(slot)
            self._slot_sessions[slot] = state
        session = BlazeSession(schema=self.schema, state=state,
                               world=self.world, content=self.content)
        session.peer = (address[0], address[1])
        session.slot = slot
        self.world.players.held[slot] = session
        # live from the moment it exists: a login names a player,
        # and naming one means looking at who is already here
        with self.world.lock:
            self.world.sessions.append(session)
        if not self.config.quiet:
            print(f"blaze seat {slot} from {address}: "
                  f"{state.persona.name} (persona {state.persona.persona_id})")
        return session

    def handle_blaze(self, conn, address):
        """Fire2 request and reply, plus queued notifications.

        The socket is polled rather than blocked on, so a notification
        another connection queued for this session (a reset pushed to a
        dedicated server) goes out without waiting for this client to
        speak first.
        """
        session = self._blaze_session(address)
        try:
            self._serve_blaze(conn, session)
        finally:
            from .blaze.gamemanager import host_gone, leave_all_games
            leave_all_games(session)
            if session.is_server:
                host_gone(session)
            # a late match report reads the save from here on, so the
            # copy in memory is written once and then let go
            with self.world.lock:
                if session in self.world.sessions:
                    self.world.sessions.remove(session)
                self.save_career(session.state)
                with self._blaze_lock:
                    if self._slot_sessions.get(session.slot) is session.state:
                        del self._slot_sessions[session.slot]
            if session.slot >= 0:
                self.world.players.release(session.slot, session)
                print(f"  seat {session.slot} "
                      f"({session.state.persona.name}) free")
            if session.is_server:
                print(f"  dedicated server {session.state.persona.name!r} "
                      f"disconnected")

    def _flush_pushed(self, conn, session):
        for outgoing in session.drain():
            print(f"  BLAZE push comp0x{outgoing.component:04x}/"
                  f"cmd0x{outgoing.command:02x} {len(outgoing.body)}B "
                  f"-> {session.state.persona.name}")
            conn.sendall(outgoing.to_bytes())

    def _serve_blaze(self, conn, session):
        buffer = bytearray()
        conn.settimeout(0.25)
        while True:
            try:
                data = conn.recv(READ_SIZE)
            except socket.timeout:
                from .blaze.gamemanager import (expire_pending_seats,
                                                expire_phantom_seats)
                expire_pending_seats(self.world)
                expire_phantom_seats(self.world)
                self._flush_pushed(conn, session)
                continue
            if not data:
                return
            buffer += data
            while len(buffer) >= fire2.HEADER_SIZE:
                head, _ = fire2.parse_header(buffer, 0)
                total = fire2.frame_length(head)
                if len(buffer) < total:
                    break
                frame, _ = fire2.decode_frame(
                    buffer, 0, fire2.declared_metadata(head))
                del buffer[:total]
                cmd = commands.command(frame.component, frame.command)
                name = cmd.name if cmd else "?"
                print(f"  BLAZE recv comp0x{frame.component:04x}/"
                      f"cmd0x{frame.command:02x} ({name}) "
                      f"msgid=0x{frame.msg_id:08x} {len(frame.body)}B")
                replies = dispatcher.handle(session, frame)
                for outgoing in replies:
                    print(f"  BLAZE send comp0x{outgoing.component:04x}/"
                          f"cmd0x{outgoing.command:02x} "
                          f"msgid=0x{outgoing.msg_id:08x} {len(outgoing.body)}B")
                    conn.sendall(outgoing.to_bytes())

    def handle_identity(self, conn, address):
        """A client naming the player it is about to log in as.

        One line of text, "identity <name>", sent before the game
        reaches Blaze. The login that follows from this host takes
        the name, which is what lets two clients on one machine be
        two different players.
        """
        buffer = bytearray()
        while len(buffer) < 512:
            data = conn.recv(READ_SIZE)
            if not data:
                break
            buffer += data
            if b"\n" in buffer:
                break
        line = bytes(buffer).decode("utf-8", "replace").strip()
        parts = line.split()
        word = parts[0].lower() if parts else ""
        name = parts[1] if len(parts) > 1 else ""
        if word == "arena":
            # arena <name> [port <n> [spare]]
            port = parts[3] if parts[2:3] == ["port"] and \
                len(parts) > 3 else ""
            conn.sendall(self._arena_reply(
                name, address[0], int(port) if port.isdecimal() else 0,
                parts[4:] == ["spare"]))
            return
        if word == "experience":
            # experience port <n>: what this match plays, read again
            port = parts[2] if name == "port" and len(parts) > 2 else ""
            port = int(port) if port.isdecimal() else 0
            game = self._asking(address[0], port)
            conn.sendall(self._arena_reply(
                game.experience if game is not None else "", address[0],
                port))
            return
        if word != "identity" or name == "":
            conn.sendall(b"usage: identity <name> [port <n>]\n")
            return
        # the tunnel port this launch really binds. a second client
        # on one machine binds its own but keeps advertising the
        # default, so what it says here wins
        port = 0
        role = ""
        if len(parts) > 3 and parts[2].lower() == "port":
            port = int(parts[3]) if parts[3].isdigit() else 0
        if len(parts) > 3 and parts[2].lower() == "role":
            role = parts[3].lower()
        self.world.claim_name(address[0], name, port, role)
        print(f"  identity claimed from {address[0]}: {name!r}"
              f"{f' tunnel {port}' if port else ''}"
              f"{f' role {role}' if role else ''}", flush=True)
        conn.sendall(f"claimed {name}\n".encode("utf-8"))

    def _asking(self, host: str, port: int):
        """The match of the game server that asks for an Arena, or None.

        It says which game port it has, as several can run on one
        machine. A DLL from before that does not, and then it is the
        one being told to load a map, or the only one there.
        """
        from .admin.commands import servers
        from .admin.host import nearest
        here = nearest(host)
        found = [(game, session.host_address().external_port)
                 for game, session in servers(self.world)
                 if nearest(session.peer[0]) == here]
        games = [game for game, its in found if port and its == port] or \
            [game for game, _ in found]
        told = self.world.loading[0]
        if told is not None and (told in games or not games):
            return told
        return games[0] if len(games) == 1 else None

    def _arena_reply(self, name: str, host: str, port: int = 0,
                     spare: bool = False) -> bytes:
        """One Arena for a server whose admin changed the mode.

        No match stands behind such a change, so the server asks for
        the new mode's Arena by name. The name is a plain word: it
        arrives over the network and ends up in a file name. A file
        with a mistake in it gets an answer the server refuses, so
        the running match is left as it is. What an admin picked for
        that server goes on top, and is what its match is started with.
        A spare is for the players only, in a mode that has no Arena,
        so nobody's picks are in it.
        """
        from .admin.commands import server_key
        from .blaze.gamemanager import (changed_arena, game_folder,
                                        with_experience)
        from .content import arena, experiences
        from .content.maps import team_settings
        plain = name.isascii() and name.replace("_", "").isalnum()
        game = self._asking(host, port)
        # the map an admin is about to load keeps its own factions
        level = self.world.loading[1]
        try:
            found = arena.named(name.lower(), team_settings(
                game_folder(self.world), level)) if plain else b""
            started = None
            if found and not spare:
                changed, _, started = changed_arena(
                    found.hex(), name, level, rules_for(self.world, game))
                found = bytes.fromhex(changed)
            # with nothing to send the running match may well go on
            if found and game is not None:
                game.rules = started
            # a script is for a game server of ours, not for who asks
            if plain and not spare and game is not None:
                game.experience = name.lower() \
                    if experiences.exists(name.lower()) else ""
                found = bytes.fromhex(with_experience(
                    found.hex(), game.experience, script=True))
        except arena.ArenaError as error:
            print(f"  ARENA NOT USED: {error}", flush=True)
            return b"broken\n"
        who = server_key(self.world, game) or \
            f"{host}, which has no match here"
        print(f"  arena {name!r} asked for by {who}: "
              f"{'sent' if found else 'none'}", flush=True)
        return f"arena {found.hex()}\n".encode() if found else b"none\n"

    def handle_redirector(self, conn, address):
        """HTTP redirector: answer with XML pointing at our Blaze address."""
        redirector = Redirector(self.config.service.blaze_host,
                                self.config.service.blaze_port)
        buffer = bytearray()
        while True:
            data = conn.recv(READ_SIZE)
            if not data:
                return
            buffer += data
            while True:
                end = buffer.find(b"\r\n\r\n")
                if end < 0:
                    break
                head = bytes(buffer[:end]).decode("latin-1", "replace")
                first = head.split("\r\n")[0]
                length = 0
                for line in head.split("\r\n"):
                    if line.lower().startswith("content-length:"):
                        length = int(line.split(":", 1)[1].strip() or 0)
                total = end + 4 + length
                if len(buffer) < total:
                    break
                del buffer[:total]
                if not self.config.quiet:
                    print(f"  redirector {first} -> "
                          f"{self.config.service.blaze_host}:"
                          f"{self.config.service.blaze_port}")
                from .hold import wait_for_release
                wait_for_release("redirector")
                conn.sendall(redirector.http_response())
