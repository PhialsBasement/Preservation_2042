#!/usr/bin/env python3
"""Check changing sides, and players against bots, with a stand-in game.

    python3 -m tools.verify_sides
"""
import contextlib
import io
import socket
import threading
import unittest
from types import SimpleNamespace

from server.admin import commands, sides
from server.admin import host as host_admin
from server.blaze.gamemanager import changed_arena, full_team, own_arena
from server.content import arena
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

    def tell(self, line):
        return commands.run(self.world, line)

    def running(self, name, mix=""):
        """A match on a pooled server, and one player in it."""
        host, game = self.pool()
        # its admin port is ours, wherever it says it is
        kept = host_admin.server_port
        link = host_admin.admin_at
        host_admin.server_port = lambda *a, **k: self.game.port
        host_admin.admin_at = lambda world, at, port, name="": link(
            world, "127.0.0.1", self.game.port, name)
        self.addCleanup(setattr, host_admin, "server_port", kept)
        self.addCleanup(setattr, host_admin, "admin_at", link)
        player = self.player(name)
        self.search(player, mix or first_mix(self.app.content))
        self.ready(host, game)
        self.join(player, host, game)
        return host, game, player


class Sides(Match):
    def test_versus_puts_everybody_on_one_side(self):
        """In the seats, and in the match's own rules."""
        def rules():
            match = SimpleNamespace(mode="Rush", level="", attributes={})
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
            before = self.world.versus
            self.assertTrue(self.tell(wrong).startswith("usage"), wrong)
            self.assertEqual(self.world.versus, before)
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
        for line in ("versus 2", "versus 2 full", "versus 2 full 3"):
            self.assertIn("a full team of bots on team 1", self.tell(line))
            self.assertEqual(self.world.versus["bots"], 0)
        for name, size in (("breakthroughpvevp", 64), ("breakthrough", 64),
                           ("conquest", 64), ("conquestsmall", 32),
                           ("rush", 32)):
            raw, said = changed_arena(self.world, arena.named(name).hex(),
                                      name)
            found = dict(line.split(" = ", 1) for line in
                         arena.decode(bytes.fromhex(raw)).splitlines())
            self.assertEqual(found["MaxPlayerCount_PerTeam"],
                             f"{size}, 2: 3", name)
            self.assertIn("a full team of bots", said)
        self.tell("versus off")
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
        self.tell("versus 2 32")
        carol = self.player("Carol")
        self.search(carol, mix)
        self.join(carol, host, game)
        self.assertEqual(next(p.team for p in game.players if p.blaze_id
                              == carol.state.blaze_id), 1)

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
        self.world.sides[me] = 2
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
        self.tell("versus 2 32")
        self.world.rules_in_use = {"versus": None}
        keeper.look()
        self.assertEqual(self.game.teams, {})
        self.world.rules_in_use = {"versus": self.world.versus}
        keeper.look()
        self.assertEqual(self.game.teams, {"Alice": 2})
        # the side picked for one player goes before it
        self.world.sides[alice.state.blaze_id] = 1
        keeper.look()
        self.assertEqual(self.game.teams, {"Alice": 1})
        # an old DLL is asked once, not every second and a half
        self.game.old, self.game.teams = True, {"Alice": 2}
        before = len(self.game.heard)
        for _ in range(5):
            keeper.look()
        self.assertEqual(len(self.game.heard), before + 1)


if __name__ == "__main__":
    unittest.main()
