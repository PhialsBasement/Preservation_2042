"""What is going on right now, read off the game server and Blaze.

Everybody looking at the panel shares one reading, so a room full of
phones asks the game no more often than one does.
"""
import re
import threading
import time
from pathlib import Path

from ..admin import commands, host
from ..blaze.gamemanager import full_team, game_folder, plain_mode
from ..model.game import GameState
from ..model.picks import Picks, rules_for

# how old a reading may be before the game is asked again
FRESH_SECONDS = 1.5
ANSWER_SECONDS = 2.0
QUESTIONS = ("info", "players", "bots", "tickets", "roundtime", "score")
SERVER_LOG = "bf2042_repl_server.log"
LOG_TAIL = 256 * 1024
# the server logs its speed every 30 seconds
LOG_SILENT = 100
NO_SPEED = {"now": None, "past": []}

ROSTER_LINE = re.compile(r"^\s*(\d+) (.*?)\s+team (-?\d+) (bot|human)\s*$",
                         re.M)
LEVEL_LINE = re.compile(r"^level (\S+)", re.M)
MODE_LINE = re.compile(r"^mode (\S*)", re.M)
# what the game server keeps free for people when it fills up
HUMAN_SEATS = 6
SEATS_LINE = re.compile(r"^players \d+ of (\d+)", re.M)
BOTS_LINE = re.compile(r"team1=(-?\d+) team2=(-?\d+) hold=(-?\d+)"
                       r".*?fill=(\d+)", re.S)
SCALE_LINE = re.compile(r"^(?:tickets|roundtime) ([\d.]+)", re.M)
# what each team has left of what it began with, and the seconds left.
# the defenders of a Breakthrough have no tickets, so no line either
SCORE_LINE = re.compile(r"^team ([12]): (\d+) of (\d+)", re.M)
LEFT_LINE = re.compile(r"^left (\d+)", re.M)
SPEED_LINE = re.compile(r"native: (\d+) frames in (\d+) ms")

PHASES = {GameState.RESETABLE: "waiting", GameState.NEW_STATE: "waiting",
          GameState.INITIALIZING: "loading",
          GameState.PRE_GAME: "pregame", GameState.IN_GAME: "playing",
          GameState.POST_GAME: "ended"}


def plain_level(level: str) -> str:
    return (level or "").rpartition("/")[2]


def _first(pattern, text: str, default=None):
    found = pattern.search(text or "")
    return found.group(1) if found else default


def link_to(world, name: str = ""):
    """The admin port of a game server, with its match if it has one.

    A server Blaze knows is asked where it said it listens. With none,
    the usual port on this machine is tried, which answers while the
    server copy is up and not signed in yet. One that has gone gives
    way to the first there is, which is fine for looking, and the
    name says so.
    """
    listed = commands.servers(world)
    picked = next((entry for entry in listed
                   if entry[1].state.persona.name == name),
                  listed[0] if listed else None)
    if picked:
        link, _ = host.for_game(world, picked[0])
        if link is not None:
            return link, picked[0], picked[1].state.persona.name
    port = int(getattr(world, "host_admin_port", host.DEFAULT_PORT))
    return host.admin_at(world, "127.0.0.1", port, "game server"), None, ""


class Watcher:
    def __init__(self, world):
        self.world = world
        self.lock = threading.Lock()
        self.read = {}

    def stale(self):
        """Ask again next time, since something was just changed."""
        self.read = {}

    def now(self, server: str = "") -> dict:
        with self.lock:
            at, found = self.read.get(server, (0, None))
            if found is None or time.monotonic() - at > FRESH_SECONDS:
                found = self._look(server)
                self.read[server] = (time.monotonic(), found)
            return found

    def _look(self, server: str) -> dict:
        world = self.world
        link, game, name = link_to(world, server)
        try:
            # a shorter wait than a command gets, since pages hang on it
            quick = host.HostAdmin(link.host, link.port, link.password,
                                   link.name, timeout=ANSWER_SECONDS)
            said = dict(zip(QUESTIONS, quick.send_all(QUESTIONS)))
            trouble = ""
        except OSError as error:
            said, trouble = {}, str(error)
        if not any(said.values()):
            said = {}
        info = said.get("info", "")
        running = "level " in info
        level = plain_level(_first(LEVEL_LINE, info, ""))
        mode = plain_mode(_first(MODE_LINE, info, ""))
        if level.startswith("(") or not running:
            level = plain_level(game.level) if game else ""
            mode = plain_mode(game.mode) if game else ""
        roster = self._roster(said.get("players", ""))
        bots = BOTS_LINE.search(said.get("bots", ""))
        score = self._score(said.get("score", "")) if running else None
        running_match = self._match(game, roster, score)
        in_use = game.rules if game else None
        picks = game.picks if game else Picks()
        asked = rules_for(world, game)
        folder = game_folder(world)
        listed = commands.servers(world)
        seats = int(_first(SEATS_LINE, info, 0))
        return {
            "phase": self._phase(game, said, running),
            # without it the server never hears which map to load
            "folder": folder is not None and folder.is_dir(),
            "trouble": trouble,
            "server": name,
            "servers": [{"name": session.state.persona.name,
                         "level": plain_level(other.level),
                         "mode": plain_mode(other.mode),
                         "phase": PHASES.get(other.state, "waiting"),
                         "own": sorted(other.picks.rules)}
                        for other, session in listed],
            "level": level, "mode": mode,
            "seats": seats,
            "roster": roster,
            "people": self._people(game, picks, roster),
            "bots": {"team1": int(bots[1]), "team2": int(bots[2]),
                     "held": int(bots[3]),
                     "fill": self._fill(game, mode, seats) or int(bots[4])}
            if bots else None,
            "tickets": float(_first(SCALE_LINE, said.get("tickets"), 0)),
            "roundtime": float(_first(SCALE_LINE, said.get("roundtime"), 0)),
            "score": score,
            # the round is not under way yet. a game server that does not
            # know the command says something else
            "scoreless": bool(running and not score and
                              "no score yet" in said.get("score", "")),
            # the log has no name on it, so with several nobody knows
            # whose speed that is
            "speed": self._speed() if len(listed) < 2 else NO_SPEED,
            # what the next match here starts with, which of it is this
            # server's own, and what the others follow
            "versus": asked["versus"], "presets": asked["presets"],
            "own": {name: name in picks.rules for name in asked},
            "defaults": rules_for(world),
            "next": list(picks.next_match),
            "match": running_match, "clock": time.time(),
            "inUse": in_use,
            "pending": bool(running and in_use is not None
                            and in_use != asked),
        }

    def _fill(self, game, mode: str, seats: int) -> int:
        """A full team of bots, as the game server would count it."""
        full = full_team(self.world, game, mode)
        return min(full, (seats - HUMAN_SEATS) // 2) \
            if full and seats > HUMAN_SEATS + 2 else full

    @staticmethod
    def _score(text: str):
        """The tickets by team, or None while the game server has not
        found them, in a mode without any and with an older DLL."""
        teams = {int(team): [int(left), int(full)]
                 for team, left, full in SCORE_LINE.findall(text)}
        if not teams:
            return None
        return {"teams": [teams.get(1), teams.get(2)],
                "left": int(_first(LEFT_LINE, text, 0))}

    def _match(self, game, roster: list, score=None):
        """The running match as the history has it so far."""
        if game is None:
            return None
        matches = self.world.matches
        matches.seen(game, bots=[
            sum(entry["bot"] and entry["team"] == team for entry in roster)
            for team in (1, 2)] if roster else None,
            tickets=score["teams"] if score else None)
        return matches.running(game.game_id)

    def _phase(self, game, said: dict, running: bool) -> str:
        if game is not None:
            phase = PHASES.get(game.state, "waiting")
            if said or phase in ("waiting", "loading"):
                return phase
            return "silent"
        if not said:
            return "off"
        return "playing" if running else "starting"

    def _roster(self, text: str) -> list:
        people = {entry.state.persona.name: entry.state.persona.persona_id
                  for entry in commands.player_sessions(self.world)}
        found = []
        for slot, name, team, kind in ROSTER_LINE.findall(text):
            entry = {"slot": int(slot), "name": name, "team": int(team),
                     "bot": kind == "bot"}
            if not entry["bot"] and name in people:
                entry["id"] = str(people[name])
            found.append(entry)
        return found

    def _people(self, here, picks, roster: list) -> list:
        """Everybody signed in, whether or not they are in a match.

        `team` is for this server's match alone, and `where` names the
        server they play on. The game server's word on a player's team
        goes before Blaze's, which only knows the side it asked for.
        """
        playing = {entry["id"]: entry["team"] for entry in roster
                   if entry.get("id") and entry["team"] in (1, 2)}
        found = []
        for entry in commands.player_sessions(self.world):
            persona = entry.state.persona
            game = commands.game_of(self.world, persona.persona_id)
            seat = next((player for player in game.players
                         if player.blaze_id == persona.persona_id),
                        None) if game is not None and game is here \
                else None
            found.append({
                "id": str(persona.persona_id), "name": persona.name,
                "team": playing.get(str(persona.persona_id),
                                    seat.team + 1) if seat else 0,
                "where": commands.server_key(self.world, game),
                "side": picks.sides.get(persona.persona_id, 0)})
        return found

    def _speed(self) -> dict:
        """Ticks a second, as the server copy's log has them."""
        from ..blaze.gamemanager import game_folder
        folder = game_folder(self.world)
        if folder is None:
            return NO_SPEED
        path = Path(folder) / SERVER_LOG
        try:
            if time.time() - path.stat().st_mtime > LOG_SILENT:
                return NO_SPEED
            with open(path, "rb") as log:
                log.seek(0, 2)
                log.seek(max(0, log.tell() - LOG_TAIL))
                text = log.read().decode("utf-8", "replace")
        except OSError:
            return NO_SPEED
        past = [round(int(frames) * 1000 / int(took), 1)
                for frames, took in SPEED_LINE.findall(text) if int(took)]
        return {"now": past[-1] if past else None, "past": past[-40:]}
