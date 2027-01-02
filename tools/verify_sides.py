#!/usr/bin/env python3
"""Check changing sides, and players against bots, with a stand-in game.

    python3 -m tools.verify_sides
"""
import contextlib
import io
import socket
import threading
import unittest

from server.admin import commands, sides
from server.admin import host as host_admin
from server.blaze import gamemanager
from server.blaze.gamemanager import changed_arena, full_team, own_arena
from server.content import arena
from server.model.picks import rules_for
from server.panel import PanelService
from tools import verify_multiplayer as base
from tools.verify_dedicated import first_mix


class StandIn:
    """A game server's admin port, with one map and some bots."""

    def __init__(self):
        self.heard = []
        self.people = []
        self.teams = {}
        # a game that puts people back, and one with the DLL from before
        self.stubborn = self.old = False
        self.score = "unknown admin command\n"
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.port = self.socket.getsockname()[1]
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self):
        while True:
            try:
                link, _ = self.socket.accept()
            except OSError:
                return
            threading.Thread(target=self._talk, args=(link,),
                             daemon=True).start()

    def _talk(self, link):
        with link, link.makefile("rb") as lines:
            link.sendall(b"bf2042 admin\n> ")
            for line in lines:
                line = line.decode().strip()
                link.sendall((self.answer(line) + "> ").encode())

    def answer(self, line):
        if line == "info":
            return ("level Game/Levels/MP/MP_Orbital/MP_Orbital\n"
                    "mode Rush0 overall StandAlone\n"
                    "players 5 of 64: 1 human, 4 bot\n")
        if line == "players":
            rows = [f"{i:3d} {name:<24} team {self.teams.get(name, 1)} "
                    "human" for i, name in enumerate(self.people)]
            rows += [f"{i + 10:3d} {'[AI] Bot ' + str(i):<24} team 2 bot"
                     for i in range(4)]
            return "\n".join(rows) + "\n5 on the roster\n"
        if line == "bots":
            return ("settings 1 team1=-1 team2=-1 hold=-1 restores=0 "
                    "disabled=0 fill=30\n")
        if line == "score":
            return self.score
        if line in ("tickets", "roundtime"):
            return f"{line} {1 if line == 'tickets' else 100}\n"
        self.heard.append(line)
        if line.startswith("team "):
            return self.move(*line[5:].rsplit(" ", 1))
        return f"posted ServerLoadLevelMessage: {line}\n" \
            if line.startswith("level") else "ok\n"

    def move(self, name, team):
        if self.old:
            return "unknown admin command\n"
        ran = "job ran on thread 1 after 10 ms\n"
        if name not in self.people:
            return f"{ran}no player named {name}\n"
        was = self.teams.get(name, 1)
        if not self.stubborn:
            self.teams[name] = int(team)
        return (f"{ran}{name} was on team {was}, now on team {team}, "
                "not deployed\n")


class Match(unittest.TestCase):
    """A backend, and a game server whose admin port is a stand-in."""

    player, disconnect, auth = (base.Multiplayer.player,
                                base.Multiplayer.disconnect,
                                base.Multiplayer.auth)
    pool, search = base.Multiplayer.pool, base.Multiplayer.search
    ready, join = base.Multiplayer.ready, base.Multiplayer.join

    def setUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        base.Multiplayer.setUp(self)
        self.world = self.app.world
        self.game = StandIn()
        self.addCleanup(self.game.socket.close)
        self.world.host_admin_port = self.game.port
        # more servers, by the address and port they come from
        self.games = {}

    def tell(self, line):
        return commands.run(self.world, line)

    def reach(self):
        """Every admin port is a stand-in, wherever it says it is."""
        port, link = host_admin.server_port, host_admin.admin_at
        host_admin.server_port = lambda world, at, its=0: self.games.get(
            (at, its), self.game).port
        host_admin.admin_at = lambda world, at, its, name="": link(
            world, "127.0.0.1", its, name)
        self.addCleanup(setattr, host_admin, "server_port", port)
        self.addCleanup(setattr, host_admin, "admin_at", link)

    def server(self, at="192.0.2.1", port=25200):
        """One more server in the pool, with a stand-in of its own:
        its session, its game and the stand-in."""
        host = self.app._blaze_session((at, 30100))
        host.address.internal_port = port
        base.send(host, base.AUTH, 0x0B, {"TOKN": "t", "ID": "box",
                                          "CTYP": 2})
        base.send(host, base.GM, 0x01, {"GMCD": {
            "GNAM": "Pool", "NTOP": 1, "PRES": 1}})
        game = next(self.world.games[number] for number, session
                    in self.world.dedicated_servers.items()
                    if session is host)
        base.send(host, base.GM, 0x03, {
            "GID": game.game_id, "GSTA": int(base.GameState.RESETABLE)})
        host.drain()
        self.games[at, port] = StandIn()
        self.addCleanup(self.games[at, port].socket.close)
        return host, game, self.games[at, port]

    def gone(self, host):
        """That server's process ended."""
        gamemanager.host_gone(host)
        self.world.sessions.remove(host)

    def plays(self, name, host, game, mix):
        """Somebody searches, and it has to be this server they get."""
        player = self.player(name)
        self.search(player, mix)
        self.ready(host, game)
        self.join(player, host, game)
        return player

    def running(self, name, mix=""):
        """A match on a pooled server, and one player in it."""
        host, game = self.pool()
        self.reach()
        player = self.player(name)
        self.search(player, mix or first_mix(self.app.content))
        self.ready(host, game)
        self.join(player, host, game)
        return host, game, player


class Sides(Match):
    def test_versus_puts_everybody_on_one_side(self):
        """In the seats, and in the match's own rules."""
        host, match = self.pool()
        match.mode, match.level = "Rush", ""

        def rules():
            raw, _ = own_arena(self.world, match)
            return dict(line.split(" = ", 1) for line in
                        arena.decode(bytes.fromhex(raw)).splitlines())
        normal = rules()
        for side in (1, 2):
            self.assertIn(f"on team {side}", self.tell(f"versus {side} 32"))
            found = rules()
            self.assertEqual(found["MaxPlayerCount_PerTeam"],
                             f"32, {side}: 2")
            self.assertEqual(
                found["SpawnBalancing_Warfare_MaxBackfillAICount"], "32")
            self.assertEqual(found["FactionID_PerTeam"],
                             normal["FactionID_PerTeam"])
        self.tell("versus 1 20 3 pve")
        found = rules()
        self.assertEqual(found["AiMaxCount_PerTeam"], "0, 2: 20")
        self.assertEqual(found["MaxPlayerCount_PerTeam"], "20, 1: 3")
        for wrong in ("versus 3", "versus 1 0", "versus full",
                      "versus 1 0 2", "versus 1 65", "versus x",
                      "versus 1 2 3 4", "versus pve"):
            before = dict(match.picks.rules)
            self.assertTrue(self.tell(wrong).startswith("usage"), wrong)
            self.assertEqual(match.picks.rules, before)
        self.tell("versus off")
        self.assertEqual(rules(), normal)

    def test_a_map_keeps_its_factions(self):
        """Players against bots go on top of what the map has."""
        teams = {arena.FACTIONS: (-86078750, -1345154873),
                 arena.OUTFITS: (1, 2)}
        _, match, _ = self.running("Alice")
        match.mode, match.attributes["mixId"] = "ConquestSmall", ""
        for line in ("versus off", "versus 1 20 2"):
            self.tell(line)
            raw, _ = own_arena(self.world, match, teams)
            found = arena.decode(bytes.fromhex(raw)).splitlines()
            for name, (one, other) in teams.items():
                self.assertIn(f"{name} = 0, 1: {one}, 2: {other}", found)

    def test_a_full_team_is_as_large_as_the_rules_make_it(self):
        for line in ("versus global 2", "versus global 2 full",
                     "versus global 2 full 3"):
            self.assertIn("a full team of bots on team 1", self.tell(line))
            self.assertEqual(self.world.defaults["versus"]["bots"], 0)
        for name, size in (("breakthroughpvevp", 64), ("breakthrough", 64),
                           ("conquest", 64), ("conquestsmall", 32),
                           ("rush", 32)):
            raw, said, _ = changed_arena(arena.named(name).hex(), name, "",
                                         rules_for(self.world))
            found = dict(line.split(" = ", 1) for line in
                         arena.decode(bytes.fromhex(raw)).splitlines())
            self.assertEqual(found["MaxPlayerCount_PerTeam"],
                             f"{size}, 2: 3", name)
            self.assertIn("a full team of bots", said)
        self.tell("versus global off")
        # the same when a match is filled up, less the players' seats
        for mode, size in (("Breakthrough", 62), ("Conquest0", 62),
                           ("ConquestSmall", 30), ("Rush", 30),
                           ("NoSuchMode", 0)):
            self.assertEqual(full_team(self.world, None, mode), size, mode)
        host, game, _ = self.running("Alice")
        game.mode, game.attributes["mixId"] = "Breakthrough", ""
        self.tell("bots fill")
        self.assertEqual(self.game.heard[-1], "bots fill 62")

    def test_a_side_or_versus_decides_the_seat(self):
        host, game, alice = self.running("Alice")
        mix = first_mix(self.app.content)
        bob = self.player("Bob")
        self.assertIn("team 1", self.tell("team Bob 1"))
        self.search(bob, mix)
        self.join(bob, host, game)
        self.assertEqual({p.team for p in game.players}, {0})
        # a setting is for the next match, and this one goes on as it is
        self.tell("versus 1 32")
        carol = self.player("Carol")
        self.search(carol, mix)
        self.join(carol, host, game)
        team = {p.name: p.team for p in game.players}
        self.assertEqual(team["Carol"], 1)
        for player in (alice, bob, carol):
            base.leave_all_games(player)
        self.tell("team Bob 2")
        mode = mix_of(self.app.content, "Breakthrough")
        for player in (alice, bob, carol):
            self.search(player, mode)
            if player is alice:
                self.ready(host, game)
            self.join(player, host, game)
        self.assertEqual({p.name: p.team for p in game.players},
                         {"Alice": 0, "Bob": 1, "Carol": 0})

    def test_a_side_changes_in_the_middle_of_a_match(self):
        """The player stays in, and Blaze's count follows the game."""
        host, game, alice = self.running("Alice")
        seat = game.players[0]
        # seated, and not on the game server's roster yet
        self.assertIn("as soon as", self.tell("team Alice 2"))
        self.game.people = ["Alice"]
        for side in (2, 1, 2):
            self.assertIn(f"now on team {side}",
                          self.tell(f"team Alice {side}"))
            self.assertEqual(self.game.teams["Alice"], side)
            self.assertEqual([p.team for p in game.players], [side - 1])
        self.assertIs(game.players[0], seat)
        squads = [g for g in self.world.games.values() if g.is_group
                  and g.template == "squad"]
        self.assertEqual([g.attributes["team"] for g in squads], ["2"])
        for wrong in ("team Alice 3", "team Alice x"):
            self.assertTrue(self.tell(wrong).startswith("usage"), wrong)
        self.assertIn("no player", self.tell("team Nobody 1"))
        self.game.old = True
        self.assertEqual(self.tell("team Alice 1"), sides.OLD_DLL)

    def test_the_keeper_moves_players_as_they_arrive(self):
        keeper = sides.SideKeeper(self.world)
        host, game, alice = self.running("Alice")
        me = alice.state.blaze_id

        def moves():
            return [line for line in self.game.heard
                    if line.startswith("team ")]
        keeper.look()
        self.assertEqual(moves(), [])           # nobody asked for anything
        game.picks.sides[me] = 2
        keeper.look()
        self.assertEqual(moves(), [])           # not on the roster yet
        self.game.people, self.game.teams = ["Alice"], {"Alice": 0}
        keeper.look()
        self.assertEqual(moves(), [])           # the game has not picked yet
        self.game.teams = {"Alice": 1}
        keeper.look()
        keeper.look()
        self.assertEqual(moves(), ["team Alice 2"])
        self.assertEqual(game.players[0].team, 1)
        # put back once, and moved again
        self.game.teams = {"Alice": 1}
        keeper.look()
        self.assertEqual(len(moves()), 2)
        # a game that never lets go is not fought for ever
        self.game.stubborn, self.game.teams = True, {"Alice": 1}
        for _ in range(20):
            keeper.look()
        self.assertEqual(len(moves()), sides.MOVES)
        # a new arrival is a new start
        self.game.people = []
        keeper.look()
        self.game.people, self.game.stubborn = ["Alice"], False
        keeper.look()
        self.assertEqual(len(moves()), sides.MOVES + 1)
        self.assertEqual(self.game.teams, {"Alice": 2})

    def test_versus_counts_for_the_match_it_started(self):
        keeper = sides.SideKeeper(self.world)
        host, game, alice = self.running("Alice")
        self.game.people = ["Alice"]
        game.rules = rules_for(self.world, game)
        self.tell("versus 2 32")
        keeper.look()
        self.assertEqual(self.game.teams, {})
        game.rules = rules_for(self.world, game)
        self.tell("versus off")
        keeper.look()
        self.assertEqual(self.game.teams, {"Alice": 2})
        # the side picked for one player goes before it
        game.picks.sides[alice.state.blaze_id] = 1
        keeper.look()
        self.assertEqual(self.game.teams, {"Alice": 1})
        # an old DLL is asked once, not every second and a half
        self.game.old, self.game.teams = True, {"Alice": 2}
        before = len(self.game.heard)
        for _ in range(5):
            keeper.look()
        self.assertEqual(len(self.game.heard), before + 1)


def mix_of(content, mode: str) -> str:
    """The id of a playlist with nothing but this mode in it."""
    from server.blaze.matchmaking import load_mix
    for record in content.list("mixes"):
        mix = load_mix(content, record.identifier)
        if mix.rotation and {entry["mode"] for entry
                             in mix.rotation} == {mode}:
            return mix.mix_id
    raise AssertionError(mode)


class Two(Match):
    """A backend with two servers, each with a stand-in of its own."""

    def setUp(self):
        super().setUp()
        self.reach()
        self.rush = mix_of(self.app.content, "Rush")
        self.siege = mix_of(self.app.content, "Breakthrough")
        # the second has the number in its name that a login adds
        self.a, self.one, self.here = self.server("192.0.2.1")
        self.b, self.two, self.there = self.server("192.0.2.2")


class TwoServers(Two):
    """What is set for one server never reaches another."""

    def recipe(self, game):
        """The rules this server would be handed for a match now."""
        raw, _ = own_arena(self.world, game)
        return dict(line.split(" = ", 1) for line in
                    arena.decode(bytes.fromhex(raw)).splitlines())

    def test_a_slow_load_holds_up_the_next_load_and_no_player(self):
        asked, answer = threading.Event(), threading.Event()
        at_once = self.here.answer

        def slowly(line):
            if line.startswith("level"):
                asked.set()
                answer.wait(4)
            return at_once(line)
        self.here.answer = slowly
        first = threading.Thread(
            target=PanelService(self.world).post_level, args=(
                {"server": "box", "level": "MP_Ridge", "mode": "Rush"},
                "127.0.0.1"))
        second = threading.Thread(
            target=self.tell, args=("level box-2 MP_Orbital Rush",))
        first.start()
        self.assertTrue(asked.wait(4), "the first server is told to load")
        # every call a player's game makes takes this lock
        free = self.world.lock.acquire(timeout=1)
        if free:
            self.world.lock.release()
        second.start()
        second.join(0.3)
        meanwhile, told = self.world.loading, list(self.there.heard)
        answer.set()
        first.join(9)
        second.join(9)
        self.assertTrue(free, "players wait for the game server")
        self.assertEqual(meanwhile, (self.one, "MP_Ridge"))
        self.assertEqual(told, [], "two loads at the same time")
        self.assertEqual(self.there.heard, ["level MP_Orbital Rush"])
        self.assertEqual(self.world.loading, (None, ""))

    def test_versus_on_one_moves_nobody_on_the_other(self):
        alice = self.plays("Alice", self.a, self.one, self.rush)
        self.assertIn("box-2", self.tell("versus box-2 2 32"))
        bob = self.plays("Bob", self.b, self.two, self.siege)
        self.assertEqual([p.name for p in self.one.players], ["Alice"])
        self.assertEqual([p.name for p in self.two.players], ["Bob"])
        # the game puts both of them on team 1, as it always does
        self.here.people, self.there.people = ["Alice"], ["Bob"]
        keeper = sides.SideKeeper(self.world)
        for _ in range(3):
            keeper.look()
        self.assertEqual(self.here.heard, [])
        self.assertEqual(self.there.heard, ["team Bob 2"])
        self.assertEqual(self.one.rules, {"versus": None, "presets": []})
        self.assertEqual(self.two.rules["versus"]["side"], 2)
        # and nothing that is set now touches either match
        for line in ("versus box 2", "versus box-2 1", "versus global 1 9",
                     "presets box hardcore", "versus box-2 default"):
            self.assertFalse(self.tell(line).startswith("usage"), line)
            for _ in range(2):
                keeper.look()
        self.assertEqual((self.here.heard, self.there.heard),
                         ([], ["team Bob 2"]))
        self.assertEqual(self.one.rules, {"versus": None, "presets": []})
        # the match after that has them, on its own server
        base.leave_all_games(alice)
        self.search(alice, self.rush)
        self.assertEqual(self.one.rules["versus"]["side"], 2)
        self.assertEqual(self.one.rules["presets"], ["hardcore"])
        self.assertEqual(self.two.rules["presets"], [])

    def test_the_default_counts_until_a_server_has_its_own(self):
        def sides_of():
            return [(rules_for(self.world, game)["versus"] or {}).get("side")
                    for game in (self.one, self.two)]
        self.assertIn("every server", self.tell("versus global 1 20"))
        self.assertEqual(sides_of(), [1, 1])
        self.assertIn("(its own)", self.tell("versus box-2 2"))
        self.assertEqual(sides_of(), [1, 2])
        self.tell("versus global off")
        self.assertEqual(sides_of(), [None, 2])
        # off is a setting too, and not the same as none
        self.tell("versus global 1")
        self.assertIn("is off", self.tell("versus box-2 off"))
        self.assertEqual(sides_of(), [1, None])
        self.assertIn("(the default)", self.tell("versus box-2 default"))
        self.assertEqual(sides_of(), [1, 1])
        self.tell("presets global hardcore storm")
        self.assertIn("none", self.tell("presets box off"))
        self.assertEqual([rules_for(self.world, game)["presets"]
                          for game in (self.one, self.two)],
                         [[], ["hardcore", "storm"]])
        one, two = self.recipe_of("Rush"), self.recipe_of("Rush", self.two)
        self.assertNotIn("DamageMultiplier_PerTeam", one)
        self.assertEqual(two["DamageMultiplier_PerTeam"], "1.5")
        self.assertIn("There is no rule set", self.tell("presets box nope"))

    def recipe_of(self, mode, game=None):
        game = game or self.one
        game.mode, game.attributes["mixId"] = mode, ""
        return self.recipe(game)

    def test_a_command_never_guesses_the_server(self):
        for line in ("versus 2", "versus off", "presets hardcore",
                     "nextmatch MP_Orbital Rush", "versus", "versus 1 2 2"):
            self.assertIn("several servers", self.tell(line), line)
        self.assertFalse(self.one.picks or self.two.picks)
        self.assertEqual(rules_for(self.world),
                         {"versus": None, "presets": []})
        # by name, by match, or as the one that was selected
        self.tell("versus box 1")
        self.tell(f"versus {self.two.game_id} 2")
        self.assertEqual(self.one.picks.rules["versus"]["side"], 1)
        self.assertEqual(self.two.picks.rules["versus"]["side"], 2)
        chosen = {}
        commands.run(self.world, "select 1", state=chosen)
        commands.run(self.world, "versus 1 2 2", state=chosen)
        self.assertEqual(self.two.picks.rules["versus"]["bots"], 2)
        self.assertIn("usage", self.tell("nextmatch global"))

    def test_the_next_map_is_the_picked_servers(self):
        self.assertIn("box-2", self.tell("nextmatch box-2 mp_ridge Rush"))
        self.assertIn("cannot load",
                      self.tell("nextmatch box MP_Nowhere Rush"))
        # the first in the pool takes the player, and not that map
        self.plays("Alice", self.a, self.one, self.siege)
        self.assertNotEqual((self.one.level, self.one.mode),
                            ("MP_Ridge", "Rush"))
        self.assertEqual(self.two.picks.next_match, ("MP_Ridge", "Rush"))
        self.plays("Bob", self.b, self.two, self.rush)
        self.assertEqual((self.two.level, self.two.mode),
                         ("MP_Ridge", "Rush"))
        self.assertEqual(self.two.picks.next_match, ())
        self.tell("nextmatch box MP_Orbital Rush")
        self.tell("nextmatch box off")
        self.assertEqual(self.one.picks.next_match, ())

    def test_a_side_is_kept_on_the_server_it_was_picked_on(self):
        alice = self.player("Alice")
        me = alice.state.blaze_id
        self.assertIn("several servers", self.tell("team Alice 2"))
        self.assertIn("on joining box-2", self.tell("team box-2 Alice 2"))
        self.assertEqual((self.one.picks.sides, self.two.picks.sides),
                         ({}, {me: 2}))
        self.search(alice, self.rush)
        self.ready(self.a, self.one)
        self.join(alice, self.a, self.one)
        self.here.people = ["Alice"]
        keeper = sides.SideKeeper(self.world)
        keeper.look()
        self.assertEqual(self.here.heard, [])
        # in a match it says itself which server is meant
        self.assertIn("now on team 1", self.tell("team Alice 1"))
        self.assertEqual((self.one.picks.sides, self.two.picks.sides),
                         ({me: 1}, {me: 2}))
        # and a pick for another server leaves that match alone
        before = list(self.here.heard)
        self.tell("team box-2 Alice auto")
        self.assertEqual((self.here.heard, self.two.picks.sides),
                         (before, {}))

    def test_a_server_that_comes_back_has_its_own_again(self):
        """After a restart its name has another number."""
        self.tell("versus box 2 9")
        self.tell("presets box-2 chaos")
        self.gone(self.a)
        self.gone(self.b)
        _, late, _ = self.server("192.0.2.3")
        self.assertFalse(late.picks)
        _, two, _ = self.server("192.0.2.2")
        _, one, _ = self.server("192.0.2.1")
        self.assertEqual(one.picks.rules["versus"]["bots"], 9)
        self.assertEqual(two.picks.rules, {"presets": ("chaos",)})
        self.assertEqual(self.world.picks_left, {})

    def test_each_server_is_handed_its_own_rules(self):
        """A mode an admin changes to, asked for by the game server.
        Two of them are on one machine, and a DLL from before does not
        say which one it is."""
        self.gone(self.b)
        _, two, _ = self.server("192.0.2.1", 25300)
        one = self.one
        name = commands.server_key(self.world, two)
        self.tell(f"versus {name} 2 20")
        self.tell("versus global 1 10")

        def bots(answer):
            text = arena.decode(bytes.fromhex(answer.decode().split()[1]))
            return dict(line.split(" = ", 1) for line in text.splitlines())[
                "SpawnBalancing_Warfare_MaxBackfillAICount"]
        ask = self.app._arena_reply
        self.assertEqual(bots(ask("rush", "192.0.2.1", 25300)), "20")
        self.assertEqual((one.rules, two.rules["versus"]["bots"]), (None, 20))
        self.assertEqual(bots(ask("rush", "192.0.2.1", 25200)), "10")
        self.assertEqual(one.rules["versus"]["bots"], 10)
        # no telling which: the default, and no match is changed
        for game in (one, two):
            game.rules = None
        for where, port in (("192.0.2.1", 0), ("192.0.2.9", 25200)):
            self.assertEqual(bots(ask("rush", where, port)), "10")
        self.assertEqual((one.rules, two.rules), (None, None))
        # unless one of them was just told to load something
        with commands.loading(self.world, two, "MP_Ridge"):
            self.assertEqual(bots(ask("rush", "192.0.2.1")), "20")
        self.assertEqual((one.rules, two.rules["versus"]["bots"]), (None, 20))
        # nothing by that name: the match goes on, and so do its rules
        kept = two.rules
        self.assertEqual(ask("onslaught", "192.0.2.1", 25300), b"none\n")
        self.assertEqual(two.rules, kept)
        # the spare one is for players in a mode without any rules
        plain = ask("breakthrough", "192.0.2.1", 25300, True)
        self.assertEqual(plain.decode().split()[1],
                         arena.named("breakthrough").hex())
        self.assertIsNone(two.rules)

    def test_the_wire_says_which_server_asks(self):
        def ask(line):
            ours, theirs = socket.socketpair()
            with ours, theirs:
                ours.sendall(line)
                self.app.handle_identity(theirs, ("192.0.2.1", 5))
                return ours.recv(1 << 20)
        seen = []
        self.app._arena_reply = lambda *asked: seen.append(asked) or b"x\n"
        for line in (b"arena rush\n", b"arena rush port 25300\n",
                     b"arena rush port 25300 spare\n", b"arena rush port\n"):
            ask(line)
        self.assertEqual(seen, [
            ("rush", "192.0.2.1", 0, False),
            ("rush", "192.0.2.1", 25300, False),
            ("rush", "192.0.2.1", 25300, True),
            ("rush", "192.0.2.1", 0, False)])


if __name__ == "__main__":
    unittest.main()
