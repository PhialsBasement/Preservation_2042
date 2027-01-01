"""Talking to each game server's own admin port.

Every dedicated server listens on a port of its own and announces
it, so a backend running several of them reaches each one at its
own address. A command names the server it acts on, or is routed
by the match or the player it names.
"""
import socket

DEFAULT_PORT = 27280
PROMPT = b"> "


class HostAdmin:
    """One admin port on one game server."""

    def __init__(self, host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                 password: str = "", name: str = "", timeout: float = 5.0):
        self.host = host
        self.port = int(port or DEFAULT_PORT)
        self.password = password or ""
        self.name = name or f"{host}:{self.port}"
        self.timeout = timeout

    def send(self, command: str) -> str:
        """Run one command, returning what that server said."""
        return self.send_all([command])[0]

    def send_all(self, commands) -> list:
        """Several commands over one connection, an answer to each.

        A server that stops answering leaves the rest empty, so a
        busy port costs one wait rather than one for every command.
        """
        self.cut = False
        with socket.create_connection((self.host, self.port),
                                      timeout=self.timeout) as link:
            self._read(link)
            if self.password:
                link.sendall(self.password.encode("utf-8") + b"\n")
                self._read(link)
            said = []
            for command in commands:
                if self.cut and len(commands) > 1:
                    said.append("")
                    continue
                link.sendall(command.encode("utf-8") + b"\n")
                said.append(self._read(link))
            return said

    def _read(self, link) -> str:
        link.settimeout(self.timeout)
        chunks = []
        while True:
            try:
                data = link.recv(65536)
            except socket.timeout:
                self.cut = True
                break
            if not data:
                break
            chunks.append(data)
            if b"".join(chunks[-2:]).endswith(PROMPT):
                break
        text = b"".join(chunks).decode("utf-8", "replace")
        return text[:-2] if text.endswith("> ") else text


def _cache(world) -> dict:
    found = getattr(world, "host_admins", None)
    if found is None:
        found = {}
        world.host_admins = found
    return found


def admin_at(world, host: str, port: int, name: str = "") -> HostAdmin:
    """The admin link to one address, kept between commands."""
    key = (host, int(port))
    cache = _cache(world)
    if key not in cache:
        cache[key] = HostAdmin(
            host=host, port=port, name=name,
            password=getattr(world, "host_admin_password", ""))
    return cache[key]


def nearest(host: str) -> str:
    """Loopback for a server on this machine, else the address itself.

    A game server with no admin password listens on loopback only, yet
    it signs in over whatever address its config names, which on a LAN
    is this machine's own. Only an address of ours can be bound.
    """
    try:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        with socket.socket(family, socket.SOCK_DGRAM) as probe:
            probe.bind((host, 0))
    except OSError:
        return host
    return "127.0.0.1"


def server_port(world, host: str, game_port: int = 0) -> int:
    """The admin port a server announced, or the configured one."""
    registry = getattr(world, "servers", None)
    info = registry.endpoint(host, game_port) if registry else None
    if info is None and registry is not None:
        # nothing heard from this host yet, so ask now rather
        # than refuse a command that names a live server
        registry.probe()
        info = registry.endpoint(host, game_port)
    if info is not None and info.admin_port:
        return info.admin_port
    return int(getattr(world, "host_admin_port", DEFAULT_PORT))


def for_game(world, game):
    """The admin link to whichever server runs this match."""
    session = world.dedicated_servers.get(game.game_id)
    if session is None:
        from ..blaze.gamemanager import dedicated_host
        session = dedicated_host(world, game)
    if session is None:
        return None, f"match {game.game_id} has no dedicated server"
    host = session.peer[0] if session.peer else "127.0.0.1"
    address = getattr(session, "address", None)
    port = 0
    if address is not None:
        port = address.internal_port or address.external_port or 0
    name = session.state.persona.name
    return admin_at(world, nearest(host), server_port(world, host, port),
                    name), ""


def known_servers(world) -> list:
    """Every dedicated server this backend can administer.

    Built from the Blaze sessions that logged in as servers, so a
    server counts whether or not it answered the last probe.
    """
    found = []
    for game_id, session in list(world.dedicated_servers.items()):
        game = world.games.get(game_id)
        if game is None or session not in world.sessions:
            continue
        link, why = for_game(world, game)
        found.append((game, session, link, why))
    return found


def tell(link, command: str) -> str:
    """Send one command, reporting a failure plainly."""
    if link is None:
        return "no server to tell"
    try:
        return link.send(command).strip()
    except OSError as error:
        return f"{link.name} did not answer on :{link.port}: {error}"
