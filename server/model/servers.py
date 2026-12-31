"""Finding a game server to point a match at.

A match has to run somewhere. The game port cannot be used to ask,
because a client hosted server registers no browser info string and
so answers an info request from nobody. Instead a host that is
serving announces itself on a small port of our own, and matchmaking
asks the candidates who is alive. With nobody answering, the match
stays peer hosted and the joining client brings its own server up.
"""
import os
import socket
import time
from dataclasses import dataclass, field

PROBE_PORT = 25199
GAME_PORT = 25200
MAGIC_REQUEST = b"BF2042Q1"
MAGIC_REPLY = b"BF2042R1"
NONCE_SIZE = 8
# an announcer reads the live game before it answers, so the
# window allows for that. it returns as soon as everyone replies
PROBE_TIMEOUT = 1.5


def pack_ipv4(host: str) -> int:
    """Dotted quad to the integer Blaze carries."""
    try:
        packed = socket.inet_aton(socket.gethostbyname(host))
    except OSError:
        return 0
    return int.from_bytes(packed, "big")


@dataclass
class ServerInfo:
    """What a host said about itself."""

    host: str = ""
    port: int = GAME_PORT
    level: str = ""
    mode: str = ""
    players: int = 0
    capacity: int = 0
    rtt_ms: float = 0.0
    # where this instance takes admin commands, and what it calls
    # itself, so several servers on one machine stay distinct
    admin_port: int = 0
    name: str = ""

    @property
    def key(self) -> str:
        """How this server is named in a command and in a ban."""
        return self.name or f"{self.host}:{self.port}"

    def describe(self) -> str:
        what = f"{self.level}/{self.mode}" if self.level else "idle"
        admin = f" admin :{self.admin_port}" if self.admin_port else ""
        return (f"{self.key} {self.host}:{self.port} {what} "
                f"{self.players}/{self.capacity} {self.rtt_ms}ms{admin}")


def parse_reply(payload: bytes) -> dict:
    """A reply body is plain key=value lines."""
    values = {}
    for line in payload.decode("utf-8", "replace").splitlines():
        name, _, value = line.partition("=")
        if name.strip():
            values[name.strip()] = value.strip()
    return values


def build_reply(nonce: bytes, values: dict) -> bytes:
    body = "\n".join(f"{name}={value}" for name, value in values.items())
    return MAGIC_REPLY + nonce + body.encode("utf-8")


def build_request(nonce: bytes) -> bytes:
    return MAGIC_REQUEST + nonce


def read_request(data: bytes) -> bytes:
    """The nonce of a probe, or nothing when it is not ours."""
    if not data.startswith(MAGIC_REQUEST):
        return b""
    return data[len(MAGIC_REQUEST):len(MAGIC_REQUEST) + NONCE_SIZE]


@dataclass
class ServerRegistry:
    """The hosts worth asking, and who answered last."""

    candidates: list = field(default_factory=list)
    probe_port: int = PROBE_PORT
    timeout: float = PROBE_TIMEOUT
    last: list = field(default_factory=list)
    # every server that has ever answered, by address, so an
    # admin command can reach one that is busy right now
    seen: dict = field(default_factory=dict)

    def probe(self) -> list:
        """Ask every candidate at once, return whoever answered."""
        self.last = []
        if not self.candidates:
            return []
        nonce = os.urandom(NONCE_SIZE)
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(self.timeout)
        started = time.monotonic()
        asked = 0
        for entry in self.candidates:
            name, _, port = entry.partition(":")
            try:
                sock.sendto(build_request(nonce),
                            (name, int(port or self.probe_port)))
                asked += 1
            except OSError:
                continue
        if not asked:
            sock.close()
            return []
        answered = []
        deadline = started + self.timeout
        while len(answered) < asked:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            sock.settimeout(left)
            try:
                data, peer = sock.recvfrom(2048)
            except (socket.timeout, OSError):
                break
            if not data.startswith(MAGIC_REPLY):
                continue
            head = len(MAGIC_REPLY)
            if data[head:head + NONCE_SIZE] != nonce:
                continue
            body = parse_reply(data[head + NONCE_SIZE:])
            answered.append(ServerInfo(
                host=body.get("host") or peer[0],
                port=int(body.get("port") or GAME_PORT),
                level=body.get("level", ""),
                mode=body.get("mode", ""),
                players=int(body.get("players") or 0),
                capacity=int(body.get("capacity") or 0),
                rtt_ms=round((time.monotonic() - started) * 1000, 1),
                admin_port=int(body.get("admin") or 0),
                name=body.get("name", ""),
            ))
        sock.close()
        self.last = answered
        for entry in answered:
            self.seen[(entry.host, entry.port)] = entry
        return answered

    def endpoint(self, host: str, port: int = 0):
        """What a host said last, by address, across probes."""
        if port:
            return self.seen.get((host, int(port)))
        for (seen_host, _), entry in self.seen.items():
            if seen_host == host:
                return entry
        return None

    def by_name(self, name: str):
        """A server by the name it announced."""
        lowered = (name or "").lower()
        for entry in self.seen.values():
            if entry.key.lower() == lowered:
                return entry
        return None

    def choose(self):
        """The server a new match should use, or nothing."""
        live = self.probe()
        if not live:
            return None
        roomy = [entry for entry in live
                 if entry.capacity == 0 or entry.players < entry.capacity]
        pool = roomy or live
        pool.sort(key=lambda entry: (entry.players, entry.rtt_ms))
        return pool[0]
