#!/usr/bin/env python3
"""Drive the dedicated server lifecycle against the handlers, offline.

Two sessions, as two connections: a server that logs in through
trustedLogin, creates a dedicated game and parks it, and a player
whose matchmaking request must land on that server. Then the server
walks the round: initGameComplete, startGame, endGame and back to
the pool. Every frame each side receives must decode under the
schema.

    python3 -m tools.verify_dedicated
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import fire2                                   # noqa: E402
from server.blaze import commands                          # noqa: E402
from server.blaze import registry as _registry             # noqa: E402,F401
from server.blaze.session import BlazeSession, dispatcher  # noqa: E402
from server.content import ContentStore                    # noqa: E402
from server.model import World                             # noqa: E402
from server.model.game import GameState, NetworkTopology   # noqa: E402
from server.tdf import Schema                              # noqa: E402
from server import paths                                   # noqa: E402

SCHEMA_PATH = paths.schema()
CONTENT_PATH = ROOT / "data" / "content.bfa"

AUTH = int(commands.Component.AUTHENTICATION)
GM = int(commands.Component.GAME_MANAGER)
USERS = int(commands.Component.USER_SESSIONS)
GAME_RESET = 0x70
SETUP = 0x14
STATE_CHANGE = 0x64
MATCHMAKING_FINISHED = 0x0A
ATTRIB_CHANGE = 0x50
PLAYER_JOINING = 0x15
CLAIMING_RESERVATION = 0x19
JOIN_COMPLETED = 0x1E
PLAYER_STATE = 0x74

failures = 0
sequence = 0


def send(session, component, command, type_name=None, values=None):
    """One request through the dispatcher; returns (reply, pushed)."""
    global sequence
    body = b""
    if type_name:
        body = session.encoder.encode(session.build(type_name, values or {}))
    frame = fire2.Frame(component=component, command=command,
                        msg_id=sequence << 24, body=body)
    sequence += 1
    frames = dispatcher.handle(session, frame)
    return frames[0], frames[1:]


def check(session, frames, who):
    """Every pushed frame must decode as its declared type."""
    global failures
    seen = []
    for push in frames:
        kind = commands.notification_type(push.component, push.command)
        try:
            value = session.decoder.decode(push.body, kind)
            seen.append((push.component, push.command, kind, value))
            print(f"      {who} <- {kind} {len(push.body)}B ok")
        except Exception as error:
            failures += 1
            print(f"      {who} <- {kind} FAILED: {error}")
    return seen


def expect(condition, text):
    global failures
    if condition:
        print(f"  ok   {text}")
    else:
        failures += 1
        print(f"  FAIL {text}")


def first_mix(content) -> str:
    """A mix whose rotation names a map, so the reset carries a level."""
    from server.blaze.matchmaking import load_mix
    for record in content.list("mixes"):
        mix = load_mix(content, record.identifier)
        if mix is not None and mix.entry(0)["map"]:
            return record.identifier
    return ""


def main():
    schema = Schema.load(paths.need_schema())
    content = ContentStore()
    content.load(CONTENT_PATH)
    world = World()

    server = BlazeSession(schema=schema, world=world, content=content)
    server.peer = ("10.0.0.5", 41000)
    player = BlazeSession(schema=schema, world=world, content=content)
    player.state.persona.name = "Phialz12"
    player.state.persona.persona_id = 1_000_000_100_001
    player.peer = ("192.168.100.225", 50000)
    # what a client reports in updateNetworkInfo: LAN ip, game port
    from server.model.game import NetworkAddress
    player.address = NetworkAddress(internal_ip=3232248545,
                                    internal_port=3659, machine_id=5)
    world.sessions.extend([server, player])

    print("1. server trusted login")
    reply, pushed = send(server, AUTH, 0x0B,
                         "Blaze::Authentication::TrustedLoginRequest",
                         {"TOKN": "any-token", "ID": "kin-server-blaze",
                          "ITYP": "server", "CTYP": 2})
    login = server.decoder.decode(
        reply.body, "Blaze::Authentication::LoginResponse")
    expect(server.is_server, "session marked as a dedicated server")
    expect(login is not None, "LoginResponse decodes")
    check(server, pushed, "server")

    print("2. server creates a dedicated game")
    reply, pushed = send(server, GM, 0x01,
                         "Blaze::GameManager::CreateGameRequest", {
                             "GMCD": {"GNAM": "Pooled server", "NTOP": 1,
                                      "PRES": 1, "ATTR": {"serverId": "1"}},
                             "PCAP": [128, 0, 0, 0],
                             "TIDS": [1, 2],
                         })
    created = server.decoder.decode(
        reply.body, "Blaze::GameManager::CreateGameResponse")
    game_id = created.get("GID")
    game = world.games.get(game_id)
    expect(game is not None and game.dedicated, "game is dedicated")
    expect(game_id in world.dedicated_servers, "game registered in the pool")
    expect(game is not None and len(game.players) == 0,
           "roster is empty: the server is host, never a player")
    expect(game is not None
           and game.topology_host.connection_group == server.user_session_id,
           "host connection group is the server's session number")
    check(server, pushed, "server")

    print("3. server parks itself")
    reply, pushed = send(server, GM, 0x14,
                         "Blaze::GameManager::ReturnDedicatedServerToPoolRequest",
                         {"GID": game_id})
    expect(game.state == GameState.RESETABLE, "game is RESETABLE")
    check(server, pushed, "server")
    expect(world.parked_dedicated() is not None, "pool has a parked server")

    print("4. player matchmakes")
    mix_id = first_mix(content)
    expect(bool(mix_id), f"a preserved mix exists ({mix_id})")
    from server.tdf.decoder import GenericValue
    from server.tdf.types import TdfType

    def generic(text):
        # scenario attributes are map<string,generic>; the client
        # sends strings, so the generic wraps a string
        return GenericValue(1, TdfType.STRING, text)

    from server.blaze.gamemanager import UNLOADABLE_BUNDLE
    from server.blaze.matchmaking import load_mix
    from tools.selfhost import resolve_level
    picked = [entry["map"] for entry in load_mix(content, mix_id).rotation
              if not resolve_level(entry["map"]).startswith(
                  UNLOADABLE_BUNDLE)][-1]
    reply, pushed = send(player, GM, 0x10,
                         "Blaze::GameManager::StartMatchmakingScenarioRequest",
                         {"SCNM": "matchmaking",
                          "SCNA": {"DESIRED_MIXES": generic(mix_id),
                                   "DESIRED_LEVELS": generic(picked),
                                   "MM_CONTEXT": generic("menu")}})
    player_pushes = check(player, pushed, "player")
    server_pushes = check(server, server.drain(), "server")

    resets = [v for c, cmd, k, v in server_pushes
              if c == GM and cmd == GAME_RESET]
    expect(len(resets) == 1, "server received exactly one NotifyGameReset")
    if resets:
        data = resets[0].get("DATA")
        from server.blaze.gamemanager import _attribute_map
        attrs = _attribute_map(data.get("ATTR")) if data else {}
        expect(data is not None and data.get("GID") == game_id,
               "reset carries the parked game id")
        expect(data is not None and data.get("NTOP") == 1,
               "reset topology is CLIENT_SERVER_DEDICATED")
        expect("level" in attrs and "mode" in attrs,
               f"reset attributes carry level and mode "
               f"({attrs.get('level')}/{attrs.get('mode')})")
        expect(attrs.get("level") == picked,
               f"the server loads the map the player picked ({picked})")
        dstr = _attribute_map(data.get("DSTR")) if data else {}
        expect("levelPath" in dstr and "layerInclusion" in dstr,
               f"reset server attributes carry the load recipe "
               f"({dstr.get('levelPath')} {dstr.get('layerInclusion')})")
        expect(data is not None and data.get("GSTA") == int(GameState.INITIALIZING),
               "reset leaves the game INITIALIZING for the server")
        eown = data.get("EOWN") if data else None
        phst = data.get("PHST") if data else None
        expect(eown is not None and eown.get("HPID") == 0
               and phst is not None and phst.get("HPID") == 0,
               "no external owner and no platform host, as EA's setup")
    setups = [v for c, cmd, k, v in player_pushes
              if c == GM and cmd == SETUP]
    expect(len(setups) == 0, "player waits: no setup before the server loads")
    expect(len(game.pending_seats) == 1, "player is pending on the game")
    expect(game.topology == NetworkTopology.CLIENT_SERVER_DEDICATED,
           "world game topology is dedicated")
    expect(game.state == GameState.INITIALIZING,
           "game is INITIALIZING until the server has loaded")

    print("5. server walks the round")
    for state, label in ((GameState.PRE_GAME, "initGameComplete"),
                         (GameState.IN_GAME, "startGame"),
                         (GameState.POST_GAME, "endGame")):
        reply, pushed = send(server, GM, 0x03,
                             "Blaze::GameManager::AdvanceGameStateRequest",
                             {"GID": game_id, "GSTA": int(state)})
        # the host's own pushes ride back with its reply
        host_reply_pushes = check(server, pushed, "server")
        expect(game.state == state, f"{label}: game is {state.name}")
        heard = check(player, player.drain(), "player")
        states = [v for c, cmd, k, v in heard if c == GM and cmd == STATE_CHANGE]
        if state == GameState.PRE_GAME:
            # EA's deploy capture order: NotifyGameSetup, the
            # attribute pushes, one NotifyGameStateChange. Nothing else
            kinds = [cmd for c, cmd, k, v in heard if c == GM]
            setups = [v for c, cmd, k, v in heard if c == GM and cmd == SETUP]
            expect(len(setups) == 1, "player received NotifyGameSetup at PRE_GAME")
            gm = setups[0].get("GAME") if setups else None
            expect(gm is not None and gm.get("GID") == game_id
                   and gm.get("NTOP") == 1,
                   "player is seated on the server's dedicated game")
            expect(kinds and kinds[0] == SETUP and kinds[-1] == STATE_CHANGE
                   and all(k == ATTRIB_CHANGE for k in kinds[1:-1]),
                   f"EA order setup, attributes, state ({kinds})")
            expect(len(states) == 1 and states[0].get("GSTA") == int(state),
                   "exactly one state change, to PRE_GAME")
            finished = [v for c, cmd, k, v in heard
                        if c == GM and cmd == MATCHMAKING_FINISHED]
            expect(not finished, "no matchmaking finished, as in the capture")
            expect(not game.pending_seats, "no seats left pending")
            # the host was told of the reservation, on a real slot
            host_heard = host_reply_pushes + check(server, server.drain(),
                                                   "server")
            joining = [v for c, cmd, k, v in host_heard
                       if c == GM and cmd == PLAYER_JOINING]
            expect(len(joining) == 1, "host received NotifyPlayerJoining")
            pdat = joining[0].get("PDAT") if joining else None
            expect(pdat is not None
                   and pdat.get("PID") == player.state.persona.persona_id
                   and pdat.get("CSID") == 1 and pdat.get("STAT") == 0,
                   "host's entry: the player, reserved, connection slot 1")
            expect(pdat is not None and pdat.get("UUID") == player.player_uuid,
                   "host and client share the player's uuid")
            expect(gm is not None and gm.get("THST").get("CONG")
                   == server.user_session_id,
                   "host group unchanged by the reset")
            pnet = pdat.get("PNET") if pdat else None
            exip = pnet.value.get("EXIP") if pnet is not None else None
            expect(exip is not None and exip.get("IP") != 0
                   and exip.get("PORT") == 3659,
                   "host is given the player's address and tunnel port")
            # the client claims its reservation with joinGame
            reply, pushed = send(player, GM, 0x09,
                                 "Blaze::GameManager::JoinGameRequest",
                                 {"GID": game_id})
            check(player, pushed, "player")
            host_heard = check(server, server.drain(), "server")
            kinds = [cmd for c, cmd, k, v in host_heard if c == GM]
            expect(kinds == [CLAIMING_RESERVATION, PLAYER_STATE, JOIN_COMPLETED],
                   f"host hears claim, state, join completed ({kinds})")
            claim = [v for c, cmd, k, v in host_heard
                     if c == GM and cmd == CLAIMING_RESERVATION]
            cp = claim[0].get("PDAT") if claim else None
            expect(cp is not None and cp.get("CSID") == 1
                   and cp.get("STAT") == 4,
                   "claim carries the player active on slot 1")
            # the client's link to the host comes up, and EA answers
            # the client with its state and join completed
            reply, pushed = send(player, GM, 0x41,
                                 "Blaze::GameManager::MeshEndpointsConnectedRequest",
                                 {"GID": game_id, "FLGS": 4,
                                  "TCG": (30722, 2, server.user_session_id)})
            told = check(player, pushed, "player")
            kinds = [cmd for c, cmd, k, v in told if c == GM]
            expect(kinds == [PLAYER_STATE, JOIN_COMPLETED, SETUP],
                   f"EA order: state, join completed, squad ({kinds})")
            ext = [cmd for c, cmd, k, v in told if c != GM]
            expect(len(ext) == 1,
                   "extended data update follows join completed")
            states = [v for c, cmd, k, v in told
                      if c == GM and cmd == PLAYER_STATE]
            expect(states and states[0].get("STAT") == 4,
                   "player told it is ACTIVE_CONNECTED")
            expect(game_id in world.games, "dedicated game still registered")
        else:
            # a seated member hears the server's state changes
            expect(any(v.get("GSTA") == int(state) for v in states),
                   f"{label}: seated player heard the state change")

    print("6. server returns to the pool")
    reply, pushed = send(server, GM, 0x14,
                         "Blaze::GameManager::ReturnDedicatedServerToPoolRequest",
                         {"GID": game_id})
    check(server, pushed, "server")
    expect(game.state == GameState.RESETABLE, "game is RESETABLE again")
    expect(world.parked_dedicated() is not None,
           "server is back in the pool")

    print()
    if failures:
        print(f"FAIL: {failures} problems")
        return 1
    print("PASS: dedicated lifecycle, login to pool and back")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
