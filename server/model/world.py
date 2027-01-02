"""Regions, ping sites and the season calendar.

A private server usually wants one nearby region rather than EA's
sixteen, so the table is data. The names match EA's so the client's
region labels still resolve.
"""
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import SimpleNamespace

from ..paths import default_game_dir
from .matches import MatchLog
from .picks import NO_RULES

DEFAULT_PROBE_PORT = 4001
DEFAULT_PACKET_SIZE = 512


@dataclass
class PingSite:
    """Somewhere the client measures latency against."""

    name: str
    address: str
    port: int = DEFAULT_PROBE_PORT
    packet_size: int = DEFAULT_PACKET_SIZE
    token: bytes = b""


def default_ping_sites() -> list:
    """EA's regions, so the client shows familiar names."""
    return [
        PingSite("aws-syd", "13.211.111.163"),
        PingSite("aws-sin", "13.251.16.44"),
        PingSite("aws-hkg", "43.199.229.101"),
        PingSite("aws-nrt", "43.207.35.196"),
        PingSite("aws-icn", "3.37.28.119"),
        PingSite("aws-bom", "13.201.179.77"),
        PingSite("aws-cpt", "13.245.13.203"),
        PingSite("aws-sjc", "54.183.178.188"),
        PingSite("aws-pdx", "34.218.232.157"),
        PingSite("aws-brz", "54.207.185.140"),
        PingSite("aws-cmh", "18.216.119.89"),
        PingSite("aws-arn", "16.171.110.235"),
        PingSite("aws-iad", "98.93.194.68"),
        PingSite("aws-fra", "3.121.211.207"),
        PingSite("aws-lhr", "18.132.120.134"),
        PingSite("aws-dub", "3.254.75.185"),
    ]


@dataclass
class ProbeProfile:
    """How the client is told to measure."""

    metric: str = "rtt"
    scope: str = "ALL"
    probe_count: int = 10
    timeout_ms: int = 10000
    interval_ms: int = 25
    packet_size: int = 1500
    attempts: int = 2
    total_timeout_ms: int = 3000


@dataclass
class Season:
    """One live service season."""

    number: int = 5
    starts_at: int = 1759838400
    ends_at: int = 0

    def is_current(self, now: int = 0) -> bool:
        now = now or int(time.time())
        if now < self.starts_at:
            return False
        return self.ends_at == 0 or now < self.ends_at


@dataclass
class World:
    """Server wide state that is not tied to one player."""

    ping_sites: list = field(default_factory=default_ping_sites)
    probe: ProbeProfile = field(default_factory=ProbeProfile)
    season: Season = field(default_factory=Season)
    region: str = "aws-syd"
    games: dict = field(default_factory=dict)
    rotation: dict = field(default_factory=dict)
    # a game server's address and identity when one is available.
    # with none, matches are peer hosted by the joining client
    dedicated: object = None
    dedicated_host: object = None
    # candidates matchmaking asks before building a match. with
    # none, whatever was configured at startup is used as is
    servers: object = None
    # what to stand up locally when no candidate answers
    selfhost: object = None
    # EA's ids sit around 1.09e14, so ours start in the same range.
    # the start moves with the clock so a restarted backend never
    # hands out an id a still running client remembers: a client
    # told to join a game whose id it already holds destroys it
    next_game_id: int = field(default_factory=lambda: (
        109_000_000_000_000 + (int(time.time()) - 1_700_000_000) * 4096))
    next_message_id: int = 0
    # game browser lists by list id, each a set of game ids
    game_lists: dict = field(default_factory=dict)
    next_list_id: int = 0
    # messages held for fetch, as Messaging ServerMessage values
    messages: list = field(default_factory=list)
    # Util user settings, by blaze id then key
    user_settings: dict = field(default_factory=dict)
    # finished game reports, newest last
    game_reports: list = field(default_factory=list)
    # every match played here, and what each player did in it
    matches: object = field(default_factory=MatchLog)
    # where Blaze itself listens, handed out by the redirector
    blaze_host: str = "127.0.0.1"
    blaze_port: int = 10040
    # every live Blaze connection, so one session can be pushed a
    # notification because of what another one asked for
    sessions: list = field(default_factory=list)
    # one connection per thread, all of them reading and changing
    # the same games, rosters and sessions. reentrant because a
    # handler that holds it goes on to call another one
    lock: object = field(default_factory=threading.RLock)
    # names clients announced for their next login, by host
    claimed_names: dict = field(default_factory=dict)
    # Glacier presence sessions, by token hex
    presence: dict = field(default_factory=dict)
    # stable identities, keyed by the platform account a client
    # names on its first gRPC call
    players: object = None
    # where careers are kept between runs. with none, a player's
    # progression lives only as long as this process
    careers: object = None
    # the install both processes share, where the reset
    # recipe and the arena are written
    game_dir: object = field(default_factory=default_game_dir)
    # Arena hex every reset writes, whatever the mode. with
    # none, the mode's own file in data/arena is used
    pinned_arena: str = ""
    # the rules of every server without its own, see model/picks.py
    defaults: dict = field(default_factory=lambda: dict(NO_RULES))
    # the picks of servers that are away, by where they listen
    picks_left: dict = field(default_factory=dict)
    # the match that an admin is loading a map in, and that map. the
    # game server asks for the rules while it is being told
    loading: tuple = (None, "")
    # one admin command at a time. apart from `lock`, which every call
    # of every player takes, as a game server can be slow to answer
    admin_lock: object = field(default_factory=threading.RLock)
    # dedicated server games by id, each with the session hosting it
    dedicated_servers: dict = field(default_factory=dict)
    next_server_index: int = 0
    # the game port a dedicated server listens on, until it says
    # only for a server that reported no port of its own
    server_game_port: int = 25201

    def session_for_auth(self, auth_code: str, peer_host: str = ""):
        """The player connection that logged in with this auth code.

        The client hands the same one time code to Blaze and to the
        gRPC gateway, so it joins a player's two connections. When the
        codes differ the newest unclaimed login from the same host is
        taken instead, which is the same client either way.
        """
        players = [entry for entry in self.sessions
                   if getattr(entry, "is_server", False) is False]
        if auth_code:
            for entry in players:
                if getattr(entry, "auth_code", "") == auth_code:
                    return entry
        matching = [entry for entry in players
                    if entry.peer[0] == peer_host and entry.logged_in_at]
        unclaimed = [entry for entry in matching
                     if getattr(entry, "grpc_bound", False) is False]
        # one candidate is this client. several means two players
        # share a host and the code is the only thing telling them
        # apart, so guessing would hand over the wrong career
        if len(unclaimed) == 1:
            return unclaimed[0]
        if not unclaimed and len(matching) == 1:
            return matching[0]
        return None

    def parked_dedicated(self):
        """A dedicated server waiting in the pool, with its session."""
        from .game import GameState
        for game_id, host in list(self.dedicated_servers.items()):
            game = self.games.get(game_id)
            if game is None or host not in self.sessions:
                self.dedicated_servers.pop(game_id, None)
                continue
            if game.state == GameState.RESETABLE:
                return game, host
        return None

    def game_for_mix(self, mix_id: str):
        """A dedicated game of this mix a player can still join.

        A match that is loading, waiting or running takes the next
        searcher, so a second player joins the first one's game
        instead of asking for a server that is already busy.
        """
        from .game import GameState
        open_states = (GameState.INITIALIZING, GameState.PRE_GAME,
                       GameState.IN_GAME)
        for game_id, host in list(self.dedicated_servers.items()):
            game = self.games.get(game_id)
            if game is None or host not in self.sessions:
                continue
            if not mix_id or mix_id not in (game.attributes.get("mixId"),
                                            game.queued_mix):
                continue
            if game.state in open_states:
                return game, host
        return None

    def claim_name(self, host: str, name: str, port: int = 0,
                   role: str = "") -> None:
        """A client saying who it is, and what it is here to do."""
        with self.lock:
            self.claimed_names.setdefault(host, []).append(
                (name, port, role, time.time()))

    def take_name(self, host: str, ttl: float = 300.0) -> tuple:
        """The claim a client left for its next login, if fresh.

        Claims are taken in the order they arrived, so two clients
        starting together get the names they each asked for.
        """
        now = time.time()
        with self.lock:
            waiting = self.claimed_names.get(host) or []
            while waiting:
                name, port, role, when = waiting.pop(0)
                if now - when <= ttl:
                    return name, port, role
            return "", 0, ""

    def career_for(self, blaze_id: int):
        """The career behind a Blaze id.

        A player who is here answers from the career their session
        holds; one who has gone answers from the store, so an end of
        round report still credits everybody it names.
        """
        for entry in self.sessions:
            if entry.state.blaze_id == blaze_id:
                return entry.state.career
        store = self.careers
        return store.load(blaze_id) if store is not None else None

    @contextmanager
    def reporting(self, persona_id: int):
        """The player a match report is about, for as long as it
        takes to credit them, and then saved if they have left.

        A player whose game closed is gone before the server says
        what they earned. The lock keeps their login or logout from
        landing between the read and the save.
        """
        with self.lock:
            player = self._reported_player(persona_id)
            yield player
            if player is not None:
                self.keep_career(persona_id, player.career)

    def _reported_player(self, persona_id: int):
        for entry in self.sessions:
            state = getattr(entry, "state", None)
            persona = getattr(state, "persona", None)
            if persona and persona.persona_id == persona_id:
                return state
        store = self.careers
        career = store.load(persona_id) if store is not None else None
        if career is None:
            return None
        print(f"  report for persona {persona_id}, who has left: "
              f"kept in their save", flush=True)
        return SimpleNamespace(career=career, persona=SimpleNamespace(
            persona_id=persona_id, name=f"persona {persona_id} (left)"))

    def keep_career(self, blaze_id: int, career) -> bool:
        """Write back a career this world loaded from the store."""
        store = self.careers
        if store is None or career is None:
            return False
        for entry in self.sessions:
            if entry.state.career is career:
                return False
        return store.save(blaze_id, career)

    def site(self, name: str):
        for entry in self.ping_sites:
            if entry.name == name:
                return entry
        return None

    def map_index(self, mix_id: str, count: int) -> int:
        """Step through a mix's rotation, one map per match.

        The position lives only as long as this process, and most
        rotations list Iwo Jima first, so starting every mix at
        entry 0 put the first match of each mode there after every
        restart. A mix starts at a random entry instead.
        """
        import random
        if count <= 0:
            return 0
        if mix_id not in self.rotation:
            self.rotation[mix_id] = random.randrange(count) - 1
        seen = self.rotation[mix_id] + 1
        self.rotation[mix_id] = seen
        return seen % count

    def pick_server(self, on_selfhost=None, level=None, mode=None):
        """Point the next match at a live server, or at nobody.

        Called once per match. Whoever answers the probe becomes the
        dedicated host; silence leaves the match peer hosted, which
        is the client bringing its own server up.
        """
        if self.servers is None:
            return None
        from .game import GameHost, NetworkAddress
        from .servers import pack_ipv4
        found = self.servers.choose()
        if found is None and self.selfhost is not None:
            if on_selfhost is not None:
                on_selfhost()
            found = self._become_host(level, mode)
        if found is None:
            self.dedicated = None
            self.dedicated_host = None
            return None
        self.dedicated = NetworkAddress(external_ip=pack_ipv4(found.host),
                                        external_port=found.port)
        self.dedicated_host = GameHost(player_id=-1, session_id=1,
                                       connection_group=1)
        return found

    def _become_host(self, level=None, mode=None):
        """Nobody is serving, so this machine starts serving.

        The local client is driven through the host sequence and
        then announces itself, so the next probe finds it and later
        players join it rather than standing up their own.

        The level and mode come from the playlist the player asked
        for. The configured pair is only a fallback for when the
        request names neither.
        """
        from tools.selfhost import stand_up
        plan = self.selfhost
        level = level or plan["level"]
        mode = mode or plan["mode"]
        asked = "as requested" if level != plan["level"] else "configured"
        print(f"  nobody answered, hosting {level} {mode} here ({asked})")
        outcome = stand_up(level, mode, plan["bots"],
                           plan["repl_port"],
                           proxies=plan.get("proxies", 16))
        if outcome["hosted"] is False:
            print("  self host failed, the client hosts this one")
            return None
        return self.servers.choose()

    def register(self, game):
        """Give a game an id and remember it."""
        self.next_game_id += 4
        game.game_id = self.next_game_id
        game.persisted_id = self.next_game_id + 9363
        self.games[game.game_id] = game
        return game
