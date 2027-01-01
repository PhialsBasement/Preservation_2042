"""Matches that were played here, and what everybody did in them.

Blaze knows when a match starts, who sits in it and when it is over,
and the game server reports experience as it is earned and a player's
numbers when they leave or the round ends. This puts the two together
and keeps the last few hundred matches in a file beside the careers.
"""
import json
import threading
import time
from pathlib import Path

from .game import GameState

KEPT = 300
# a round's numbers run to hundreds of entries, so only the newest
# matches keep them all and the rest keep what the list shows
DETAILED = 20
# how often the tickets go into a match's course, and how long it gets
COURSE_SECONDS = 10
COURSE_POINTS = 120
# the numbers of somebody who left come in a moment later
LATE_SECONDS = 600
# a round's last reports can cross the start of the next one, in which
# nobody has earned anything while the map still loads
SETTLE_SECONDS = 20
# shorter than this, with nothing earned, and nobody played
SHORTEST = 30

# what the game calls the numbers everybody asks about. it writes them
# as Kills_Total and deaths_total alike, so case does not count
KNOWN = {
    "kills": "kills_total",
    "deaths": "deaths_total",
    "assists": "assists_total",
    "headshots": "kills_headshots_total",
    "people": "human_kills_total",
    "fired": "shots_fired_total",
    "hit": "shots_hit_total",
    "damage": "dmg_total",
    "revives": "revives_teammates_total",
    "captures": "cap_obj_total",
    "vehicles": "destroyed_veh_total",
    "mvp": "mvp_total",
    "played": "played_match_total",
    "won": "won_match_total",
    "lost": "lost_match_total",
    "seconds": "tp_gm_all",
    "xp": "xp_all",
}


def known(stats: dict) -> dict:
    """The numbers with a plain name, out of a whole report or out of
    what is left of one."""
    plain = {name.lower(): value for name, value in stats.items()}
    return {name: plain.get(theirs, plain.get(name))
            for name, theirs in KNOWN.items()
            if theirs in plain or name in plain}


def plain_level(level: str) -> str:
    return (level or "").rpartition("/")[2]


def plain_mode(mode: str) -> str:
    return (mode or "").rstrip("0123456789")


class MatchLog:
    """The running matches by game id, and the finished ones."""

    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self.live = {}
        self.past = []
        self.changed = False
        self._load()

    # ---- what happens in a match ----

    def started(self, game, rules=None):
        """A round begins. One still open on that server is over."""
        if game.is_group:
            return
        with self.lock:
            self.ended(game, "replaced")
            now = time.time()
            self.live[game.game_id] = {
                "id": self._free_id(now), "level": plain_level(game.level),
                "mode": plain_mode(game.mode), "at": now, "end": 0,
                "how": "", "won": 0, "rules": dict(rules or {}),
                "players": {}, "bots": [0, 0], "tickets": [], "course": []}
            self.seated(game)

    def _free_id(self, now: float) -> int:
        taken = {entry["id"] for entry in self.past}
        taken |= {entry["id"] for entry in self.live.values()}
        number = int(now * 1000)
        while number in taken:
            number += 1
        return number

    def seated(self, game):
        """Who is in it right now, people only."""
        with self.lock:
            entry = self.live.get(game.game_id)
            if entry is None:
                return
            now = time.time()
            here = {str(player.blaze_id): player for player in game.players
                    if not player.name.lower().startswith("proxy-")}
            for key, player in here.items():
                kept = entry["players"].setdefault(key, {
                    "name": player.name, "team": 0, "at": now,
                    "seconds": 0, "here": now, "xp": 0, "stats": {}})
                kept["team"] = player.team + 1
                kept["here"] = kept["here"] or now
            for key, kept in entry["players"].items():
                if kept["here"] and key not in here:
                    kept["seconds"] += now - kept["here"]
                    kept["here"] = 0

    def seen(self, game, bots=None, tickets=None):
        """What the game server says about it, now and then."""
        with self.lock:
            entry = self.live.get(game.game_id)
            if entry is None or entry["end"]:
                return
            if (plain_level(game.level), plain_mode(game.mode)) != (
                    entry["level"], entry["mode"]):
                self.started(game, entry["rules"])
                entry = self.live[game.game_id]
            self.seated(game)
            if bots:
                entry["bots"] = [max(pair) for pair
                                 in zip(entry["bots"], bots)]
            if tickets:
                entry["tickets"] = list(tickets)
                self._follow_tickets(entry, tickets)

    @staticmethod
    def _follow_tickets(entry, tickets):
        """A point of the match's course now and then, and every other
        one of them gone when there are too many to draw."""
        course = entry.setdefault("course", [])
        second = int(time.time() - entry["at"])
        if course and second - course[-1][0] < COURSE_SECONDS:
            return
        course.append([second, *(pair and pair[0] for pair in tickets)])
        if len(course) > COURSE_POINTS:
            del course[1:-1:2]

    def ended(self, game, how: str):
        """It is over: played out, left by everybody, or replaced."""
        with self.lock:
            entry = self.live.pop(game.game_id, None)
            if entry is None:
                return
            now = entry["end"] or time.time()
            entry["end"], entry["how"] = now, entry["how"] or how
            for kept in entry["players"].values():
                if kept["here"]:
                    kept["seconds"] += max(0, now - kept["here"])
                    kept["here"] = 0
            self.past.append(entry)
            self._trim()
            self.changed = True

    def over(self, game):
        """The round is decided, with everybody still in it."""
        with self.lock:
            entry = self.live.get(game.game_id)
            if entry is not None and not entry["end"]:
                entry["end"], entry["how"] = time.time(), "finished"

    # ---- what the game server reports ----

    def _of(self, persona_id: int):
        """The match a report about this player belongs to."""
        key, now = str(persona_id), time.time()
        live = next((entry for entry in self.live.values()
                     if key in entry["players"]), None)
        last = next((entry for entry in reversed(self.past)
                     if key in entry["players"]), None)
        if live is not None and (
                last is None or now - live["at"] > SETTLE_SECONDS
                or now - last["end"] > 2 * SETTLE_SECONDS):
            return live, live["players"][key]
        if last is not None and now - last["end"] <= LATE_SECONDS:
            return last, last["players"][key]
        return None, None

    def earned(self, persona_id: int, experience: int):
        with self.lock:
            _, kept = self._of(persona_id)
            if kept is not None and experience > 0:
                kept["xp"] += int(experience)
                self.changed = True

    def reported(self, persona_id: int, stats):
        """A player's numbers, each the round's own."""
        with self.lock:
            _, kept = self._of(persona_id)
            if kept is None:
                return
            for name, value in stats:
                kept["stats"][name] = kept["stats"].get(name, 0) + int(value)
            self.changed = True
            # a round that was played out says who won it
            main = known(dict(stats))
            if main.get("won") or main.get("lost"):
                self.decided({persona_id: bool(main.get("won"))})

    def decided(self, results: dict):
        """Who won, as a report names each player."""
        with self.lock:
            for persona_id, won in results.items():
                entry, kept = self._of(persona_id)
                if kept is None:
                    continue
                kept["won"] = bool(won)
                if kept["team"] in (1, 2):
                    entry["won"] = kept["team"] if won else 3 - kept["team"]
                self.changed = True

    # ---- reading ----

    def running(self, game_id: int):
        """The open match on a server, in the shape of a listed one."""
        with self.lock:
            entry = self.live.get(game_id)
            return self._shown(entry) if entry else None

    def listed(self) -> list:
        """Every finished match, newest first."""
        with self.lock:
            return [self._shown(entry) for entry in reversed(self.past)
                    if _played(entry)]

    def one(self, number: int):
        """A match with every number there is about it."""
        with self.lock:
            for entry in list(self.live.values()) + self.past:
                if entry["id"] == number:
                    return self._shown(entry, full=True)
        return None

    @staticmethod
    def _shown(entry: dict, full: bool = False) -> dict:
        now = entry["end"] or time.time()
        people = []
        for key, kept in entry["players"].items():
            person = {"id": key if key.isdigit() else "",
                      "name": kept["name"], "team": kept["team"],
                      "xp": kept["xp"], "won": kept.get("won"),
                      "seconds": int(kept["seconds"] + (
                          max(0, now - kept["here"]) if kept["here"] else 0)),
                      "here": bool(kept["here"]),
                      "main": known(kept["stats"])}
            if full:
                person["stats"] = dict(sorted(kept["stats"].items()))
            people.append(person)
        people.sort(key=lambda person: -person["xp"])
        return {**({"course": entry.get("course", [])} if full else {}),
                "id": entry["id"], "level": entry["level"],
                "mode": entry["mode"], "at": int(entry["at"]),
                "seconds": int(now - entry["at"]),
                "over": bool(entry["end"]), "how": entry["how"],
                "won": entry["won"], "bots": entry["bots"],
                "tickets": entry["tickets"], "rules": entry["rules"],
                "players": people}

    def career(self, persona_id: int) -> dict:
        """One player over every match kept here."""
        key = str(persona_id)
        total = {"matches": 0, "seconds": 0, "xp": 0, "won": 0, "lost": 0,
                 "best": 0, "levels": {}, "recent": []}
        for match in self.listed():
            mine = next((person for person in match["players"]
                         if person["id"] == key), None)
            if mine is None:
                continue
            total["matches"] += 1
            total["seconds"] += mine["seconds"]
            total["xp"] += mine["xp"]
            total["best"] = max(total["best"], mine["xp"])
            if mine["won"] is not None:
                total["won" if mine["won"] else "lost"] += 1
            level = match["level"]
            total["levels"][level] = (total["levels"].get(level, 0)
                                      + mine["seconds"])
            if len(total["recent"]) < 8:
                total["recent"].append({
                    "id": match["id"], "at": match["at"], "level": level,
                    "mode": match["mode"], "xp": mine["xp"],
                    "seconds": mine["seconds"], "won": mine["won"],
                    "main": mine["main"]})
        return total

    # ---- taking things out ----

    def remove(self, number: int) -> bool:
        with self.lock:
            before = len(self.past)
            self.past = [entry for entry in self.past
                         if entry["id"] != number]
            self.changed = self.changed or len(self.past) != before
            return len(self.past) != before

    def clear(self) -> int:
        with self.lock:
            gone, self.past = len(self.past), []
            self.changed = True
            return gone

    def forget(self, persona_id: int):
        """Keep a deleted player's name in the matches they played,
        and nothing a new player could be taken for them by: the next
        one to come gets the id that is free now."""
        key = str(persona_id)
        with self.lock:
            for entry in [*self.past, *self.live.values()]:
                kept = entry["players"].pop(key, None)
                if kept is not None:
                    entry["players"][f"gone-{key}-{entry['id']}"] = kept
                    self.changed = True

    # ---- the file ----

    def _trim(self):
        self.past = [entry for entry in self.past if _played(entry)
                     or time.time() - entry["end"] < LATE_SECONDS][-KEPT:]
        for entry in self.past[:-DETAILED]:
            for kept in entry["players"].values():
                if len(kept["stats"]) > len(KNOWN):
                    kept["stats"] = known(kept["stats"])

    def _load(self):
        if self.path is None or not self.path.exists():
            return
        try:
            stored = json.loads(self.path.read_text(encoding="utf-8"))
            self.past = [entry for entry in stored["matches"]
                         if isinstance(entry, dict)
                         and {"id", "at", "end", "players"} <= set(entry)]
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"match history {self.path} unreadable, starting "
                  f"empty: {error}")
            # kept for a second look rather than written over
            try:
                self.path.replace(self.path.with_suffix(".damaged"))
            except OSError:
                pass

    def save(self) -> bool:
        """Write the finished matches, if there is anything new."""
        with self.lock:
            if self.path is None or not self.changed:
                return False
            text = json.dumps({"matches": self.past}, separators=(",", ":"))
            self.changed = False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(self.path)
        except OSError as error:
            self.changed = True
            print(f"match history not saved: {error}")
            return False
        return True


def _played(entry: dict) -> bool:
    """Did anybody really play it, or was it a search called off?"""
    people = entry["players"].values()
    return bool(people) and (
        any(kept["xp"] or kept["stats"] for kept in people)
        or entry["end"] - entry["at"] >= SHORTEST)


def follow(log: MatchLog, game, state, rules=None):
    """A game's host moved it to a state."""
    if state == GameState.IN_GAME:
        log.started(game, rules)
    elif state == GameState.POST_GAME:
        log.over(game)
