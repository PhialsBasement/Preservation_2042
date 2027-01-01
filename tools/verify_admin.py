#!/usr/bin/env python3
"""Check the admin command model against a world of several servers.

The world holds two dedicated servers, each running a match, and
three players spread across them. Every check that could pass by
accident with one server and one player is driven with more than
one of each: routing by player, routing by server name, refusing
an ambiguous name, and bans that hold on one server while leaving
the other alone.
"""
import socket
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.admin import commands                              # noqa: E402
from server.admin import host as hostmod                       # noqa: E402
from server.admin.rcon import RconService                      # noqa: E402
from server.blaze.session import BlazeSession                  # noqa: E402
from server.model import Session                               # noqa: E402
from server.model.bans import BanStore, EVERYWHERE             # noqa: E402
from server.model.game import (Game, GamePlayer,               # noqa: E402
                               GameState, NetworkAddress)
from server.model.servers import ServerInfo, ServerRegistry    # noqa: E402
from server.model.world import World                           # noqa: E402
from server.tdf import Schema                                  # noqa: E402
from server import paths                                       # noqa: E402

PASSED = []
FAILED = []
SPOKEN = []


def check(label: str, got, want):
    if got == want:
        PASSED.append(label)
        print(f"  ok   {label}")
        return True
    FAILED.append(label)
    print(f"  FAIL {label}")
    print(f"       got  {got!r}")
    print(f"       want {want!r}")
    return False


def contains(label: str, text: str, wanted: str):
    if wanted in (text or ""):
        PASSED.append(label)
        print(f"  ok   {label}")
        return True
    FAILED.append(label)
    print(f"  FAIL {label}")
    print(f"       {text!r} lacks {wanted!r}")
    return False


def lacks(label: str, text: str, unwanted: str):
    if unwanted in (text or ""):
        FAILED.append(label)
        print(f"  FAIL {label}")
        print(f"       {text!r} still holds {unwanted!r}")
        return False
    PASSED.append(label)
    print(f"  ok   {label}")
    return True


class FakeLink:
    """An admin port that records instead of reaching a game."""

    def __init__(self, name, host, port):
        self.name = name
        self.host = host
        self.port = port

    def send(self, command):
        SPOKEN.append((self.name, command))
        return f"{self.name} did {command}"


def build_world(schema, tmp: Path):
    """Two servers, two matches, three players."""
    world = World()
    world.bans = BanStore(tmp / "bans.json")
    world.servers = ServerRegistry(candidates=[])
    world.host_admin_port = 27280
    made = {}
    for index, (server_name, level, port) in enumerate((
            ("alpha-server", "MP_Discarded", 27280),
            ("bravo-server", "MP_Hourglass", 27281))):
        game = Game()
        game.game_id = 109_000_000_000_000 + index * 8
        game.level = level
        game.mode = "Breakthrough0"
        game.state = GameState.IN_GAME
        game.dedicated = True
        world.games[game.game_id] = game
        state = Session()
        state.persona.name = server_name
        state.persona.persona_id = 900 + index
        session = BlazeSession(schema=schema, state=state, world=world,
                               is_server=True)
        session.peer = ("127.0.0.1", 40000 + index)
        session.address = NetworkAddress(internal_port=25201 + index)
        world.sessions.append(session)
        world.dedicated_servers[game.game_id] = session
        world.servers.seen[("127.0.0.1", 25201 + index)] = ServerInfo(
            host="127.0.0.1", port=25201 + index, level=level,
            admin_port=port, name=server_name)
        made[server_name] = game
    seating = (("Phiality", "alpha-server", 1),
               ("Dev007", "alpha-server", 2),
               ("Nomad", "bravo-server", 1))
    for index, (name, where, team) in enumerate(seating):
        state = Session()
        state.persona.name = name
        state.persona.persona_id = 5000 + index
        session = BlazeSession(schema=schema, state=state, world=world)
        world.sessions.append(session)
        made[where].add_player(GamePlayer(blaze_id=state.persona.persona_id,
                                          name=name, team=team, slot=index))
    return world, made


def use_fake_links(world):
    """Answer admin calls in the test instead of dialling a game."""
    def fake(w, hostname, port, name=""):
        return FakeLink(name or f"{hostname}:{port}", hostname, port)
    hostmod.admin_at = fake


def run_checks(world, made):
    alpha, bravo = made["alpha-server"], made["bravo-server"]

    print("reading a world of several servers")
    contains("status counts both servers",
             commands.run(world, "status"), "servers: 2")
    answer = commands.run(world, "servers")
    contains("servers lists alpha", answer, "alpha-server")
    contains("servers lists bravo", answer, "bravo-server")
    contains("servers reports each admin port", answer, "27281")
    answer = commands.run(world, "players")
    contains("players names the server each one is on", answer,
             "alpha-server")
    contains("players covers the second server", answer, "bravo-server")
    contains("players can be filtered to one server",
             commands.run(world, "players bravo-server"), "Nomad")
    lacks("a filtered list leaves the others out",
          commands.run(world, "players bravo-server"), "Phiality")

    print("naming a server")
    # one admin connection, so a selection survives between
    # commands the way it does on a real one
    seat = {}

    def as_admin(line):
        return commands.run(world, line, "test", seat)

    as_admin("select none")
    game, session, why, rest = commands.pick_server(world, [])
    check("with several servers, one must be named", game, None)
    contains("the refusal lists them", why, "bravo-server")
    game, session, why, rest = commands.pick_server(world, ["bravo-server"])
    check("a server name picks it", game.game_id, bravo.game_id)
    game, session, why, rest = commands.pick_server(
        world, [str(alpha.game_id), "MP_Orbital"])
    check("a game id picks it too", game.game_id, alpha.game_id)
    check("the rest of the line is left alone", rest, ["MP_Orbital"])
    game, session, why, rest = commands.pick_server(world, ["1"])
    check("an index picks it", game.game_id, bravo.game_id)

    print("selecting one")
    contains("servers are listed with an index",
             as_admin("servers"), "[1]")
    contains("select names what it picked",
             as_admin("select 1"), "bravo-server")
    game, session, why, rest = commands.pick_server(world, [])
    check("a bare command now lands on the selection",
          game.game_id, bravo.game_id)
    contains("the listing marks the selected one",
             as_admin("servers"), "*[1]")
    contains("select on its own reports it",
             as_admin("select"), "selected: bravo-server")
    as_admin("select 1")
    game, session, why, rest = commands.pick_server(world, ["alpha-server"])
    check("naming one still overrides the selection",
          game.game_id, alpha.game_id)
    contains("an unknown index is refused",
             as_admin("select 9"), "no server")
    other = {}
    commands.run(world, "select", "other", other)
    check("another admin keeps their own selection",
          other.get("server"), None)
    as_admin("select none")
    game, session, why, rest = commands.pick_server(world, [])
    check("clearing it brings the refusal back", game, None)

    print("routing a command to the right server")
    SPOKEN.clear()
    commands.run(world, "bots bravo-server fill")
    check("bots went to one server", len(SPOKEN), 1)
    check("bots went to the named one", SPOKEN[0][0], "bravo-server")
    SPOKEN.clear()
    commands.run(world, "level alpha-server MP_Orbital Conquest0")
    check("level went to the named server", SPOKEN[0][0], "alpha-server")
    contains("level carried the map", SPOKEN[0][1], "MP_Orbital")
    check("the match followed the level", alpha.level, "MP_Orbital")
    check("the other match was left alone", bravo.level, "MP_Hourglass")

    print("kick routes by the player, not by a default server")
    SPOKEN.clear()
    answer = commands.run(world, "kick Nomad wandering off")
    contains("kick reports the server", answer, "bravo-server")
    check("only one server was told", len(SPOKEN), 1)
    check("the player's own server was told", SPOKEN[0][0], "bravo-server")
    check("the host was told the name", SPOKEN[0][1], "kick Nomad")
    check("the roster shrank", [p.name for p in bravo.players], [])
    check("the other roster is untouched",
          sorted(p.name for p in alpha.players), ["Dev007", "Phiality"])

    print("an ambiguous player is refused")
    extra = [s for s in world.sessions
             if s.state.persona.name == "Dev007"][0]
    twin = BlazeSession(schema=extra.schema, state=Session(), world=world)
    twin.state.persona.name = "Dev007"
    twin.state.persona.persona_id = 5099
    world.sessions.append(twin)
    contains("two players of one name need the id",
             commands.run(world, "kick Dev007"), "use a persona id")
    world.sessions.remove(twin)

    print("bans are scoped to the server that gave them")
    SPOKEN.clear()
    answer = commands.run(world, "ban Phiality griefing")
    contains("ban names the server", answer, "alpha-server")
    check("the ban is kept for that server",
          world.bans.has(5000, "alpha-server"), True)
    check("the other server is unaffected",
          world.bans.has(5000, "bravo-server"), False)
    reread = BanStore(world.bans.path)
    check("the scope survives a reload",
          reread.get(5000, "alpha-server").server, "alpha-server")
    check("and stays off the other server",
          reread.has(5000, "bravo-server"), False)

    print("refusing a banned player, per server")
    from server.blaze.gamemanager import refuse_banned
    keeper = [s for s in world.sessions
              if s.state.persona.name == "Phiality"][0]
    check("banned on alpha", refuse_banned(keeper, alpha), True)
    check("free to play on bravo", refuse_banned(keeper, bravo), False)

    print("a global ban holds everywhere")
    commands.run(world, "unban Phiality")
    commands.run(world, "gban Phiality cheating")
    check("the global ban is kept",
          world.bans.get(5000, EVERYWHERE).where, "every server")
    check("it refuses on alpha", refuse_banned(keeper, alpha), True)
    check("it refuses on bravo too", refuse_banned(keeper, bravo), True)
    contains("banlist shows the scope",
             commands.run(world, "banlist"), "every server")
    commands.run(world, "unban Phiality")
    check("lifting it clears both", refuse_banned(keeper, bravo), False)

    print("say reaches every player on every server")
    for entry in commands.player_sessions(world):
        entry.drain()
    answer = commands.run(world, "say round starts in one minute")
    contains("say counts them all", answer, "3 player(s)")
    told = [len(entry.drain()) > 0
            for entry in commands.player_sessions(world)]
    check("each player was told", told, [True, True, True])


def run_protocol_checks(world):
    print("line protocol")
    service = RconService(world, password="secret")
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(2)
    port = listener.getsockname()[1]

    def serve():
        conn, address = listener.accept()
        service.handle(conn, address)

    threading.Thread(target=serve, daemon=True).start()
    from tools.rcon import send
    answer = send(["status"], password="secret", host="127.0.0.1", port=port)
    contains("the banner is sent", answer, "bf2042 rcon")
    contains("the password is accepted", answer, "ok")
    contains("a command answers", answer, "servers: 2")

    threading.Thread(target=serve, daemon=True).start()
    answer = send(["status"], password="wrong", host="127.0.0.1", port=port)
    contains("a wrong password is refused", answer, "wrong password")
    listener.close()

    print("finding a server on this machine")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        ours = probe.getsockname()[0]
    for address, wanted in ((ours, "127.0.0.1"), ("127.0.0.1", "127.0.0.1"),
                            ("192.0.2.77", "192.0.2.77"),
                            ("no address", "no address")):
        check(f"{'our own address' if address == ours else address} "
              f"is asked on {wanted}", hostmod.nearest(address), wanted)

    print("guarding the port")
    open_service = RconService(world, password="")
    check("loopback is served with no password",
          open_service.serves("127.0.0.1"), True)
    check("a remote peer is refused with no password",
          open_service.serves("10.0.0.5"), False)
    check("a password serves any peer",
          RconService(world, password="x").serves("10.0.0.5"), True)


def main():
    schema = Schema.load(paths.need_schema())
    tmp = ROOT / "artifacts" / "verify_admin"
    tmp.mkdir(parents=True, exist_ok=True)
    for stale in tmp.glob("*.json"):
        stale.unlink()
    world, made = build_world(schema, tmp)
    use_fake_links(world)
    run_checks(world, made)
    run_protocol_checks(world)
    print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
    for label in FAILED:
        print(f"  failed: {label}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
