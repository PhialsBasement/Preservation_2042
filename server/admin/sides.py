"""Keeping players on the side an admin picked.

Blaze names a team for everyone it seats, and the game server goes its
own way all the same: a player seated on team 2 turned up on team 1 of
its roster every time. So the game server is told, through its admin
port, once the player is on that roster. Its `team` command is the
engine's own change of team, which the player's game follows too.
"""
import re
import threading
import time

from . import commands, host

LOOK_SECONDS = 1.5
ANSWER_SECONDS = 2.0
# a game that keeps putting somebody back is left alone after this
# many moves, until they leave. one that held this long counts as done
MOVES = 6
HELD_SECONDS = 30.0

HUMAN_LINE = re.compile(r"^\s*\d+ (.*?)\s+team (-?\d+) human\s*$", re.M)
MOVED = re.compile(r"now on team (\d)")
OLD_DLL = ("this game server's DLL has no team command, so nobody was "
           "moved. put the new dll/bf2042_repl.dll in the game folder "
           "and restart the game")


def wanted(world, blaze_id: int) -> int:
    """The side a player belongs on right now, or 0 for any."""
    picked = getattr(world, "sides", {}).get(blaze_id, 0)
    if picked:
        return picked
    # players against bots is a rule of the match, so it counts as
    # the running match was started and not as it is set by now
    rules = getattr(world, "rules_in_use", None) or {}
    return (rules.get("versus") or {}).get("side", 0)


def move(world, game, session, side: int) -> tuple:
    """Put a player on a team in the match they are in.

    Says whether it worked, and what to tell whoever asked.
    """
    from ..blaze.gamemanager import changed_team
    link, trouble = host.for_game(world, game)
    if link is None:
        return False, trouble
    name = session.state.persona.name
    said = host.tell(link, f"team {name} {side}")
    if "unknown admin command" in said:
        return False, OLD_DLL
    found = MOVED.search(said)
    if found and int(found.group(1)) == side:
        changed_team(world, game, session.state.blaze_id, side)
        return True, found.string.splitlines()[-1]
    if "no player named" in said or "no server running" in said:
        return False, f"{name} is moved as soon as the match has them"
    return False, said


class SideKeeper:
    """Looks at the roster while somebody has a side to be on."""

    def __init__(self, world):
        self.world = world
        # by match, player and side: moves made, since when it has been
        # right, and what the last move said
        self.seen = {}
        # the last server found without the command
        self.old = None

    def start(self):
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        while True:
            time.sleep(LOOK_SECONDS)
            try:
                self.look()
            except Exception as error:
                # the next look starts afresh
                print(f"  sides: {error.__class__.__name__}: {error}",
                      flush=True)

    def look(self):
        """One round over every match somebody has to be on a side of."""
        world = self.world
        playing = set()
        for game, server in commands.servers(world):
            sides = {}
            for session in commands.player_sessions(world):
                who = session.state.blaze_id
                side = wanted(world, who)
                if side and any(seat.blaze_id == who
                                for seat in list(game.players)):
                    sides[session.state.persona.name] = session, side
            if sides:
                playing |= self._match(game, server, sides)
        self.seen = {key: value for key, value in self.seen.items()
                     if key in playing}

    def _match(self, game, server, sides: dict) -> set:
        """Move whoever this game server has on the wrong side."""
        link, _ = host.for_game(self.world, game)
        if link is None or server is self.old:
            return set()
        quick = host.HostAdmin(link.host, link.port, link.password,
                               link.name, timeout=ANSWER_SECONDS)
        try:
            roster = HUMAN_LINE.findall(quick.send("players"))
        except OSError:
            return set()
        here, now = set(), time.monotonic()
        for name, team in roster:
            session, side = sides.get(name, (None, 0))
            team = int(team)
            # nobody is moved before the game has given them a team
            if not side or team not in (1, 2):
                continue
            key = (game.game_id, name, side)
            here.add(key)
            moves, since, before = self.seen.get(key, (0, None, ""))
            if team == side:
                since = since or now
                if now - since > HELD_SECONDS:
                    moves = 0
                self.seen[key] = (moves, since, before)
                continue
            if moves >= MOVES:
                continue
            worked, said = move(self.world, game, session, side)
            if said != before or worked:
                print(f"  sides: {name} was on team {team}: {said}",
                      flush=True)
            if said == OLD_DLL:
                self.old = server
                break
            moves += worked
            if moves == MOVES and worked:
                print(f"  sides: the game keeps putting {name} back on "
                      f"team {team}, giving up until they rejoin",
                      flush=True)
            self.seen[key] = (moves, None, said)
        return here
