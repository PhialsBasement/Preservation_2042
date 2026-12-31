"""Stand a game server up inside the local client.

When nobody on the candidate list is hosting, the machine that asked
becomes the host. This drives the client through the sequence that
is known to work: load the level, join it over the real transport,
drop the round's minimum player count so one player is enough, and
ask the AI manager for bots. The announcer then reports the result,
so anyone probing afterwards finds a live server.

Every address that moves between runs is resolved live. Only the
class keys and field offsets are constants, and those belong to the
build rather than the run.

    python3 -m tools.selfhost --level MP_Discarded --mode Breakthrough0
"""
import argparse
import re
import socket
import time

# globals, stable for this build
CLIENT_PTR = 0x145F3E4D8
WORLD_PTR = 0x145F22058
SETTINGS_MANAGER = 0x145D65140
AI_MANAGER = 0x145DBB470
# settings classes, keyed by their registration record
BF_SERVER_SETTINGS = 0x145BE6AF0
AI_SPAWN_SETTINGS = 0x145DC80B0
# field indices inside those classes
MIN_PLAYERS_FIELD = 23
TEAM2_COUNT_FIELD = 1

CREATOR = 0xE8
SERVER_SLOT = 0x100
CONNECTION = 0xA8
SERVER_PEER = 0x80
SERVER_ENGINE = 0xC0
LOADER_STATE = 0x3978
PEER_MANAGER = 0x44D8
CONN_MANAGER = 0x38
CONN_STATE = 0x100
PLAYER_MANAGER = 0xA8
ROSTER_BEGIN = 0xC8
ROSTER_END = 0xD0
AI_ROSTER_BEGIN = 0x10
AI_ROSTER_END = 0x18

LOADED = 7
UNSET = 0xFFFFFFFF
# how long the proxies stay seated before being dropped. three
# seconds was measured as too short, the round had yet to start
ROUND_HOLD = 15.0
DUMP = re.compile(r"\s*([0-9A-F]{16}): ((?:[0-9a-f]{2} ?)+)")
DUMPING = re.compile(r"dumping\s+(\d+)\s+bytes at ([0-9A-F]{16})")


class Repl:
    """The game's REPL, framed on its prompt."""

    def __init__(self, port: int = 9999, timeout: float = 20.0):
        self.timeout = timeout
        self.sock = socket.create_connection(("127.0.0.1", port),
                                             timeout=timeout)
        self.sock.settimeout(timeout)
        self._drain(0.3)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    def _drain(self, wait: float = 0.05):
        self.sock.settimeout(0.05)
        end = time.monotonic() + wait
        try:
            while time.monotonic() < end:
                if not self.sock.recv(65536):
                    break
        except OSError:
            pass
        self.sock.settimeout(self.timeout)

    def command(self, text: str, timeout: float = None) -> str:
        self._drain()
        window = timeout or self.timeout
        self.sock.settimeout(window)
        self.sock.sendall((text + "\n").encode())
        got = b""
        end = time.monotonic() + window
        while time.monotonic() < end:
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                break
            if not data:
                break
            got += data
            if got.rstrip().endswith(b">"):
                break
        return got.decode(errors="replace")

    def read(self, address: int, size: int) -> bytes:
        for _ in range(3):
            out = self.command(f"read {address:x} {size:x}")
            head = DUMPING.search(out)
            if head is None or int(head.group(2), 16) != address:
                continue
            found = b""
            for line in out.splitlines():
                match = DUMP.match(line)
                if match and int(match.group(1), 16) >= address:
                    found += bytes.fromhex(
                        match.group(2).strip().replace(" ", ""))
            if len(found) >= size:
                return found[:size]
        return b""

    def qword(self, address: int) -> int:
        raw = self.read(address, 8)
        return int.from_bytes(raw, "little") if len(raw) == 8 else 0

    def dword(self, address: int) -> int:
        raw = self.read(address, 4)
        return int.from_bytes(raw, "little") if len(raw) == 4 else 0

    def write(self, address: int, payload: bytes) -> bool:
        out = self.command(f"patch {address:x} {payload.hex()}")
        return "patched" in out

    def write_dword(self, address: int, value: int) -> bool:
        return self.write(address, value.to_bytes(4, "little"))

    def state(self) -> str:
        for line in self.command("clientstate").splitlines():
            if " state " in line:
                return line.split("state")[-1].strip()
        return "?"


def settings_object(repl: Repl, class_key: int) -> int:
    """The live settings object for a registered class."""
    manager = repl.qword(SETTINGS_MANAGER)
    if manager == 0:
        return 0
    buckets = repl.qword(manager + 0xC8)
    count = repl.dword(manager + 0xD0)
    if buckets == 0 or count == 0:
        return 0
    table = repl.read(buckets, count * 8)
    for index in range(count):
        node = int.from_bytes(table[index * 8:index * 8 + 8], "little")
        guard = 0
        while node and guard < 64:
            entry = repl.read(node, 0x18)
            if len(entry) < 0x18:
                break
            key = int.from_bytes(entry[0:8], "little")
            value = int.from_bytes(entry[8:16], "little")
            if key == class_key and value:
                return value
            node = int.from_bytes(entry[16:24], "little")
            guard += 1
    return 0


def field_offset(repl: Repl, class_key: int, index: int) -> int:
    """Where a field sits inside its settings object."""
    record = repl.qword(class_key)
    if record == 0:
        return 0
    header = repl.read(record, 0x40)
    if len(header) < 0x40:
        return 0
    count = int.from_bytes(header[0x2A:0x2C], "little")
    table = int.from_bytes(header[0x38:0x40], "little")
    if table == 0 or index >= count:
        return 0
    entry = repl.read(table + index * 16, 16)
    if len(entry) < 8:
        return 0
    return int.from_bytes(entry[6:8], "little")


def server_of(repl: Repl) -> int:
    client = repl.qword(CLIENT_PTR)
    creator = repl.qword(client + CREATOR) if client else 0
    return repl.qword(creator + SERVER_SLOT) if creator else 0


def loader_state(repl: Repl, server: int) -> int:
    engine = repl.qword(server + SERVER_ENGINE) if server else 0
    return repl.dword(engine + LOADER_STATE) if engine else -1


def player_count(repl: Repl) -> int:
    world = repl.qword(WORLD_PTR)
    manager = repl.qword(world + PLAYER_MANAGER) if world else 0
    if manager == 0:
        return 0
    begin = repl.qword(manager + ROSTER_BEGIN)
    end = repl.qword(manager + ROSTER_END)
    return (end - begin) // 8 if end >= begin else 0


def bot_count(repl: Repl) -> int:
    manager = repl.qword(AI_MANAGER)
    if manager == 0:
        return 0
    begin = repl.qword(manager + AI_ROSTER_BEGIN)
    end = repl.qword(manager + AI_ROSTER_END)
    return (end - begin) // 8 if end >= begin else 0


# read off the live level manager with the REPL's `levels`, which
# walks what the loader itself registered. the paths are irregular:
# season and Mica maps carry a root prefix, IwoJima's directory is
# MP_IwoJima2042 while its file is MP_IwoJima, its `game` segment
# is lowercase, and Ridge has no MP/ segment at all. no rule
# derives these, so they are a table
LEVEL_PATHS = {
    "MP_Discarded": "Game/Levels/MP/MP_Discarded/MP_Discarded",
    "MP_Hourglass": "Game/Levels/MP/MP_Hourglass/MP_Hourglass",
    "MP_Irreversible": "Game/Levels/MP/MP_Irreversible/MP_Irreversible",
    "MP_Kaleidoscope": "Game/Levels/MP/MP_Kaleidoscope/MP_Kaleidoscope",
    "MP_LongHaul": "Game/Levels/MP/MP_LongHaul/MP_LongHaul",
    "MP_Orbital": "Game/Levels/MP/MP_Orbital/MP_Orbital",
    "MP_TheWall": "Game/Levels/MP/MP_TheWall/MP_TheWall",
    "MP_Frost": "Mica/Game/Levels/MP/MP_Frost/MP_Frost",
    "MP_Harbor": "Mica/Game/Levels/MP/MP_Harbor/MP_Harbor",
    "MP_LightHouse": "Mica/Game/Levels/MP/MP_LightHouse/MP_LightHouse",
    "MP_Oasis": "Mica/Game/Levels/MP/MP_Oasis/MP_Oasis",
    "MP_Port": "Mica/Game/Levels/MP/MP_Port/MP_Port",
    "MP_Rural": "Mica/Game/Levels/MP/MP_Rural/MP_Rural",
    "MP_Ridge": "Season01/Game/Levels/MP_Ridge/MP_Ridge",
    "MP_Drained": "Season02/Game/Levels/MP/MP_Drained/MP_Drained",
    "MP_LightsOut": "Season03/Game/Levels/MP/MP_LightsOut/MP_LightsOut",
    "MP_Boulder": "Season04/Game/Levels/MP/MP_Boulder/MP_Boulder",
    "MP_Scarred": "Season05/Game/Levels/MP/MP_Scarred/MP_Scarred",
    "MP_Salem": "Season06/Game/Levels/MP/MP_Salem/MP_Salem",
    "MP_Cassava": "Season07/Game/Levels/MP/MP_Cassava/MP_Cassava",
    "MP_Stadium": "Season07_1/Game/Levels/MP/MP_Stadium/MP_Stadium",
    "MP_IwoJima": "RunMode09/game/Levels/MP/MP_IwoJima2042/MP_IwoJima",
}
FALLBACK_LEVEL = "MP_Discarded"


def resolve_level(level: str) -> str:
    """The path the loader registered for a map name.

    A name absent from the table has no derivable path, since the
    prefixes and directory names follow no rule, so the fallback
    is a map known to load rather than an invented path.
    """
    if "/" in level:
        return level
    path = LEVEL_PATHS.get(level)
    if path:
        return path
    print(f"  {level} has no known path, using {FALLBACK_LEVEL}")
    return LEVEL_PATHS[FALLBACK_LEVEL]


def host_level(repl: Repl, level: str, mode: str, wait: float) -> int:
    """Load the level and wait for the server to finish."""
    path = resolve_level(level)
    inclusion = f"{mode};OverallGameMode=StandAlone"
    print(f"  hosting {path} {inclusion}")
    repl.command(f"hostlocal {path} {inclusion} retail noconnect",
                 timeout=40.0)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        time.sleep(1.0)
        server = server_of(repl)
        state = loader_state(repl, server) if server else -1
        if state == LOADED:
            print(f"  level up, server {server:x}")
            return server
    print("  level did not finish loading")
    return 0


def join_own_server(repl: Repl, server: int, wait: float) -> bool:
    """Join the server we just started, over the real transport.

    The first attempt always fails and has to be allowed to close.
    The client then has to be moved off the online tunnel onto the
    socket manager the server peer actually uses.
    """
    client = repl.qword(CLIENT_PTR)
    connection = repl.qword(client + CONNECTION)
    peer = repl.qword(server + SERVER_PEER)
    if connection == 0 or peer == 0:
        print("  no connection or peer to work with")
        return False
    print("  first join, expected to fail")
    repl.command("joinlocal", timeout=20.0)
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        time.sleep(1.0)
        if repl.dword(connection + CONN_STATE) == 0:
            break
    manager = repl.qword(peer + PEER_MANAGER)
    if manager == 0:
        print("  the server peer has no socket manager")
        return False
    repl.write(connection + CONN_MANAGER, manager.to_bytes(8, "little"))
    print(f"  seeded the real transport {manager:x}")
    repl.command("joinlocal", timeout=20.0)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        time.sleep(1.0)
        if repl.state().startswith("12"):
            print("  joined, client is ingame")
            return True
    print(f"  join did not settle, client is {repl.state()}")
    return False


def allow_one_player(repl: Repl) -> bool:
    """A round normally waits for a crowd. One is enough here."""
    obj = settings_object(repl, BF_SERVER_SETTINGS)
    offset = field_offset(repl, BF_SERVER_SETTINGS, MIN_PLAYERS_FIELD)
    if obj == 0 or offset == 0:
        print("  could not find the round settings")
        return False
    before = repl.dword(obj + offset)
    repl.write_dword(obj + offset, 1)
    after = repl.dword(obj + offset)
    print(f"  minimum players {-1 if before == UNSET else before} "
          f"-> {after}")
    return after == 1


def fill_with_bots(repl: Repl, per_team: int) -> bool:
    """Ask the AI manager for bots, which it then creates itself."""
    obj = settings_object(repl, AI_SPAWN_SETTINGS)
    team2 = field_offset(repl, AI_SPAWN_SETTINGS, TEAM2_COUNT_FIELD)
    if obj == 0 or team2 == 0:
        print("  could not find the bot settings")
        return False
    # team one is the dword before team two and carries no name
    team1 = team2 - 4
    repl.write_dword(obj + team1, per_team)
    repl.write_dword(obj + team2, per_team)
    print(f"  bot target {per_team} per team, set at {obj + team1:x}")
    return True


def start_round(repl: Repl, proxies: int, hold: float = ROUND_HOLD) -> bool:
    """Seat proxy players so the round can start, then drop them.

    The round waits on a player count that only proxy players
    satisfy. Bots are ignored by that gate. Once the round is
    running it never goes back, so the proxies can leave.
    """
    out = repl.command(f"proxyadd {proxies}", timeout=40.0)
    added = 0
    for line in out.splitlines():
        found = re.search(r"added (\d+) of", line)
        if found:
            added = int(found.group(1))
    print(f"  seated {added} proxy players")
    if added == 0:
        return False
    # measured: the round needs well over 3s to actually begin,
    # and kicking early leaves the bots stalled at one
    print(f"  holding {hold:.0f}s for the round to start")
    time.sleep(hold)
    out = repl.command("proxykick", timeout=40.0)
    dropped = 0
    for line in out.splitlines():
        found = re.search(r"dropped (\d+)", line)
        if found:
            dropped = int(found.group(1))
    print(f"  dropped {dropped} proxy players")
    return True


def stand_up(level: str, mode: str, bots: int = 16, repl_port: int = 9999,
             load_wait: float = 90.0, join_wait: float = 30.0,
             settle: float = 12.0, proxies: int = 16,
             round_hold: float = ROUND_HOLD) -> dict:
    """Bring a server up in the local client and report on it."""
    result = {"hosted": False, "joined": False, "players": 0, "bots": 0,
              "level": level, "mode": mode}
    try:
        repl = Repl(repl_port)
    except OSError as error:
        print(f"selfhost: no REPL on {repl_port}: {error}")
        return result
    try:
        print(f"selfhost: client is {repl.state()}")
        server = host_level(repl, level, mode, load_wait)
        if server == 0:
            return result
        result["hosted"] = True
        result["joined"] = join_own_server(repl, server, join_wait)
        allow_one_player(repl)
        # order matters: targets written before the round exists
        # get reset, so the proxies go first and bots last
        start_round(repl, proxies, round_hold)
        fill_with_bots(repl, bots)
        deadline = time.monotonic() + settle
        while time.monotonic() < deadline:
            time.sleep(2.0)
            result["bots"] = bot_count(repl)
            result["players"] = player_count(repl)
            if result["bots"] >= bots:
                break
        print(f"selfhost: {result['players']} players, "
              f"{result['bots']} bots, client {repl.state()}")
        return result
    finally:
        repl.close()


def main():
    parser = argparse.ArgumentParser(description="host a match locally")
    parser.add_argument("--level", default="MP_Discarded")
    parser.add_argument("--mode", default="Breakthrough0")
    parser.add_argument("--bots", type=int, default=16,
                        help="per team")
    parser.add_argument("--proxies", type=int, default=16,
                        help="proxy players seated to start the round")
    parser.add_argument("--round-hold", type=float, default=ROUND_HOLD,
                        help="seconds the proxies stay seated")
    parser.add_argument("--repl-port", type=int, default=9999)
    parser.add_argument("--load-wait", type=float, default=90.0)
    args = parser.parse_args()
    outcome = stand_up(args.level, args.mode, args.bots, args.repl_port,
                       args.load_wait, proxies=args.proxies,
                       round_hold=args.round_hold)
    raise SystemExit(0 if outcome["hosted"] else 1)


if __name__ == "__main__":
    main()
