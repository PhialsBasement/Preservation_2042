#!/usr/bin/env python3
"""Check the web panel against a real backend and a stand-in game.

    python3 -m tools.verify_panel
"""
import http.client
import json
import time
import unittest
from pathlib import Path

from server.blaze.gamemanager import own_arena
from server.content import arena
from server.panel import PanelService, rules
from server.panel.service import home_name
from tools import verify_multiplayer as base
from tools.selfhost import LEVEL_PATHS
from tools.verify_sides import Match, Two, mix_of


class Browser:
    """A panel in front of the backend, and somebody using it."""

    def open(self):
        self.addCleanup(setattr, arena, "EDITED", None)
        self.panel = self.serve()
        self.profiles = self.panel.profiles

    def serve(self, password=""):
        panel = PanelService(self.world, password,
                             self.config.careers_path.parent)
        panel.start("127.0.0.1", 0)
        self.addCleanup(panel.stop)
        return panel

    def ask(self, path, body=None, panel=None, **headers):
        port = (panel or self.panel).http.server_address[1]
        link = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        sent = {"X-Panel": "1"} | {name.replace("_", "-"): value
                                   for name, value in headers.items()}
        link.request("GET" if body is None else "POST", path,
                     None if body is None else json.dumps(body), sent)
        answer = link.getresponse()
        raw = answer.read()
        link.close()
        return answer.status, json.loads(raw) if raw[:1] in b"{[" else raw

    def act(self, who, action, **more):
        return self.ask("/api/profile", {"id": str(who.state.blaze_id),
                                         "action": action, **more})



class Panel(Browser, Match):
    def setUp(self):
        super().setUp()
        self.open()

    # ---- who gets in ----

    def test_another_site_cannot_press_buttons(self):
        status, _ = self.ask("/api/state", X_Panel="")
        self.assertEqual(status, 403)
        status, _ = self.ask("/api/state", Host="evil.example.com")
        self.assertEqual(status, 403)
        for name in ("127.0.0.1:8042", "192.168.1.50", "[::1]:8042",
                     "gamebox:8042", "games.lan", "localhost"):
            self.assertTrue(home_name(name), name)
        for name in ("evil.com", "127.0.0.1.evil.com", "lan.evil.com:8042",
                     "xlan.com"):
            self.assertFalse(home_name(name), name)

    def test_password(self):
        panel = self.serve("naïve 1")
        self.assertEqual(self.ask("/", panel=panel)[0], 200)
        self.assertEqual(self.ask("/api/state", panel=panel)[0], 401)
        right = {"X_Panel_Password": "na%C3%AFve%201"}
        self.assertEqual(self.ask("/api/state", panel=panel, **right)[0], 200)
        # with a password it may have a real name as well
        self.assertEqual(self.ask("/api/state", panel=panel,
                                  Host="bf.example.com", **right)[0], 200)
        for _ in range(8):
            self.assertEqual(self.ask("/api/state", panel=panel,
                                      X_Panel_Password="no")[0], 401)
        self.assertEqual(self.ask("/api/state", panel=panel, **right)[0], 429)

    def test_without_a_password_only_loopback_is_served(self):
        from server.panel.service import Refused
        self.panel.admit("127.0.0.1", "localhost:8042", "")
        for peer in ("192.168.1.50", "172.17.0.1", "203.0.113.9"):
            with self.assertRaises(Refused) as refused:
                self.panel.admit(peer, "192.168.1.10:8042", "")
            self.assertEqual(refused.exception.status, 403)
            self.assertIn("BF2042_PANEL_PASSWORD", str(refused.exception))
        # with one, they only have to know it
        guarded = self.serve("secret")
        guarded.admit("192.168.1.50", "192.168.1.10:8042", "secret")

    # ---- matches and numbers ----

    def report(self, who, xp=0, **stats):
        """What the game server sends about a player."""
        progression = self.app.gateway.services.progression
        if xp:
            progression.add_experience(who.state.blaze_id, xp)
        if stats:
            progression.apply_stat_report(who.state.blaze_id, "kingston_mp",
                                          list(stats.items()))

    def test_a_match_goes_into_the_history(self):
        host, game, alice = self.running("Alice")
        base.send(host, base.GM, 0x03, {"GID": game.game_id, "GSTA": 131})
        me = str(alice.state.blaze_id)
        live = self.ask("/api/state")[1]["match"]
        self.assertEqual([p["id"] for p in live["players"]], [me])
        self.assertFalse(live["over"])
        self.assertEqual(live["bots"], [0, 4])
        self.assertEqual(self.ask("/api/matches")[1]["matches"], [])
        self.report(alice, xp=300)
        self.panel.watcher.stale()
        live = self.ask("/api/state")[1]["match"]
        self.assertEqual(live["players"][0]["xp"], 300)
        base.leave_all_games(alice)
        # her numbers come in once she has gone
        self.report(alice, xp=50, Kills_Total=7, deaths_total=2,
                    won_match_total=1)
        self.panel.watcher.stale()
        self.assertIsNone(self.ask("/api/state")[1]["match"])
        listed = self.ask("/api/matches")[1]["matches"]
        self.assertEqual(len(listed), 1)
        match, mine = listed[0], listed[0]["players"][0]
        self.assertEqual((match["id"], match["how"], match["over"]),
                         (live["id"], "left", True))
        self.assertEqual((mine["name"], mine["xp"]), ("Alice", 350))
        self.assertEqual(mine["main"], {"kills": 7, "deaths": 2, "won": 1})
        # the game's own count of wins says which side took it
        self.assertEqual((match["won"], mine["won"]), (mine["team"], True))
        self.assertNotIn("stats", mine)
        full = self.ask(f"/api/match?id={match['id']}")[1]
        self.assertEqual(full["players"][0]["stats"],
                         {"Kills_Total": 7, "deaths_total": 2,
                          "won_match_total": 1})
        about = self.ask(f"/api/player?id={me}")[1]
        self.assertEqual(about["main"], {"kills": 7, "deaths": 2, "won": 1})
        self.assertEqual((about["history"]["matches"],
                          about["history"]["xp"]), (1, 350))
        # kept over a restart, and gone when somebody says so
        from server.model.matches import MatchLog
        self.assertTrue(self.world.matches.save())
        self.assertFalse(self.world.matches.save())
        again = MatchLog(self.world.matches.path)
        self.assertEqual(again.listed(), listed)
        self.assertEqual(self.ask("/api/match", {"id": "5"})[0], 404)
        self.assertEqual(self.ask("/api/match", {"id": str(match["id"])})[1],
                         {"matches": [], "running": []})
        self.assertEqual(MatchLog(self.world.matches.path).listed(), [])

    def test_every_round_is_a_match_of_its_own(self):
        host, game, alice = self.running("Alice")
        log = self.world.matches

        def start():
            base.send(host, base.GM, 0x03, {"GID": game.game_id,
                                            "GSTA": 131})
        start()
        self.report(alice, xp=100)
        # the round's last report crosses the start of the next one
        start()
        self.report(alice, Kills_Total=3)
        self.assertEqual(log.listed()[0]["players"][0]["main"], {"kills": 3})
        log.live[game.game_id]["at"] -= 60
        self.report(alice, xp=200)
        self.ask("/api/level", {"level": "MP_Ridge", "mode": "Rush"})
        self.report(alice, Kills_Total=1)
        log.decided({alice.state.blaze_id: True})
        listed = log.listed()
        self.assertEqual([m["players"][0]["xp"] for m in listed], [200, 100])
        self.assertEqual({m["how"] for m in listed}, {"replaced"})
        self.assertEqual((listed[0]["won"], listed[0]["players"][0]["won"]),
                         (1, True))
        self.assertEqual(log.running(game.game_id)["level"], "MP_Ridge")
        answer = self.ask("/api/match", {"all": True})[1]
        self.assertEqual(answer["matches"], [])
        self.assertEqual([(m["level"], m["server"]) for m
                          in answer["running"]], [("MP_Ridge", "dedicated")])
        # a search called off is not a match, and nor is a party
        log.past.clear()
        game.state = base.GameState.IN_GAME
        start()
        base.leave_all_games(alice)
        self.assertEqual(log.listed(), [])

    def test_the_tickets_of_a_match(self):
        host, game, alice = self.running("Alice")
        base.send(host, base.GM, 0x03, {"GID": game.game_id, "GSTA": 131})

        def state():
            self.panel.watcher.stale()
            return self.ask("/api/state")[1]
        # the DLL from before, and one that has not found them yet
        for said, why in (("unknown admin command\n", False),
                          ("no score yet, looking for it\n", True),
                          ("no score in this match\n", False)):
            self.game.score = said
            found = state()
            self.assertEqual(found["scoreless"], why)
            self.assertIsNone(found["score"])
            self.assertEqual(found["match"]["tickets"], [])
        self.game.score = ("team 1: 651 of 700\nteam 2: 581 of 700\n"
                           "left 2474\n")
        found = state()
        self.assertEqual(found["score"], {
            "teams": [[651, 700], [581, 700]], "left": 2474})
        self.assertEqual(found["match"]["tickets"], [[651, 700], [581, 700]])
        self.assertNotIn("course", found["match"])
        # a point every so often, not one for every look at the page
        state()
        entry = self.world.matches.live[game.game_id]
        self.assertEqual([p[1:] for p in entry["course"]], [[651, 581]])
        # only the attackers have any in a Breakthrough
        entry["at"] -= 60
        self.game.score = "team 1: 0 of 350\n"
        found = state()
        self.assertEqual(found["score"], {"teams": [[0, 350], None],
                                          "left": 0})
        full = self.ask(f"/api/match?id={found['match']['id']}")[1]
        self.assertEqual([p[1:] for p in full["course"]],
                         [[651, 581], [0, None]])
        # a long match keeps its first and last point, and a bounded rest
        from server.model.matches import COURSE_POINTS, MatchLog
        for second in range(70, 9000, 10):
            entry["at"] = time.time() - second
            MatchLog._follow_tickets(entry, [[second, 9000], None])
        course = entry["course"]
        self.assertLessEqual(len(course), COURSE_POINTS)
        self.assertEqual((course[0][0], course[-1][0]), (0, 8990))
        self.assertEqual(sorted(course), course)

    def test_a_damaged_history_is_put_aside(self):
        from server.model.matches import KEPT, MatchLog
        path = self.config.careers_path.parent / "broken.json"
        path.write_text("{")
        self.assertEqual(MatchLog(path).listed(), [])
        self.assertTrue(path.with_suffix(".damaged").exists())
        # and a long one stays a size that loads
        log = MatchLog(path)
        one = {"level": "MP_Ridge", "mode": "Rush", "how": "left", "won": 0,
               "rules": {}, "bots": [0, 0], "tickets": []}
        for number in range(KEPT + 40):
            log.past.append({**one, "id": number, "at": number * 1000,
                             "end": number * 1000 + 500, "players": {"7": {
                                 "name": "A", "team": 1, "at": 0,
                                 "seconds": 9, "here": 0, "xp": 5,
                                 "stats": {f"Stat_{n}": n for n
                                           in range(300)} | {
                                               "Kills_Total": 4}}}})
        log._trim()
        self.assertEqual(len(log.past), KEPT)
        self.assertEqual(log.one(50)["players"][0]["stats"], {"kills": 4})
        self.assertEqual(len(log.one(KEPT + 39)["players"][0]["stats"]), 301)

    def test_deleting_a_player(self):
        from server.model.bans import EVERYWHERE
        alice, bob = self.player("Alice"), self.player("Bob")
        for who in (alice, bob):
            who.state.career.touch()
            self.app.save_career(who.state)
        me = alice.state.blaze_id
        self.auth(alice, "alice-account")
        self.assertEqual(self.act(alice, "remove")[0], 409)
        self.disconnect(alice)
        host, game = self.pool()
        game.picks.sides[me] = 2
        self.world.bans.add(me, "Alice", "", "test", EVERYWHERE)
        self.assertIn("ban", self.act(alice, "remove")[1]["error"])
        self.world.bans.remove(me, EVERYWHERE)
        self.act(alice, "backup")
        status, answer = self.act(alice, "remove")
        self.assertEqual(status, 200)
        self.assertNotIn(str(me), [p["id"] for p in answer["profiles"]])
        self.assertIn(str(bob.state.blaze_id),
                      [p["id"] for p in answer["profiles"]])
        self.assertFalse(self.world.careers.file_for(me).exists())
        self.assertEqual(game.picks.sides, {})
        self.assertNotIn(me, [entry.get("persona_id") for entry
                              in self.world.players.accounts.values()])
        # the copies are out of reach of whoever gets the id next
        self.assertEqual(self.profiles.backups(me), [])
        kept = list((self.config.careers_path.parent
                     / "deleted_profiles").glob("*/*.json"))
        self.assertEqual(len(kept), 2)
        self.assertEqual(self.act(alice, "remove")[0], 200)

    def test_only_its_own_files_are_served(self):
        for path in ("/../run.py", "/%2e%2e/run.py", "/service.py",
                     "/api/../run.py", "/api/_kept_settings", "/api/"):
            self.assertEqual(self.ask(path)[0], 404, path)

    def test_odd_requests_are_refused_and_not_fatal(self):
        self.pool()
        for path, body in (("/api/run", {}), ("/api/run", {"line": "  "}),
                           ("/api/run", {"line": "x" * 999}),
                           ("/api/level", {"level": "MP_A B", "mode": "x"}),
                           ("/api/next", {"level": "MP_Harbor",
                                          "mode": "Rush"}),
                           ("/api/versus", {"on": True, "side": 3}),
                           ("/api/presets", {"names": ["nope"]}),
                           ("/api/presets", {"names": 5}),
                           ("/api/team", {"id": "abc", "side": 1}),
                           ("/api/profile", {"id": "1", "action": "rm"}),
                           ("/api/arena", {"name": "../x", "text": "A=1"})):
            status, answer = self.ask(path, body)
            self.assertEqual(status, 400, (path, body, answer))
        self.assertEqual(self.ask("/api/state")[0], 200)

    def test_one_line_stays_one_command(self):
        self.ask("/api/run", {"target": "game",
                              "line": "kick A\nshutdown now\r\nlevel X"})
        self.assertEqual(self.game.heard, ["kick A shutdown now  level X"])

    # ---- the match ----

    def test_state_without_a_server(self):
        self.game.socket.close()
        self.world.host_admin_port = 1
        status, state = self.ask("/api/state")
        self.assertEqual((status, state["phase"]), (200, "off"))

    def test_state_of_a_match(self):
        host, game, alice = self.running("Alice")
        self.game.people = ["Alice"]
        state = self.ask("/api/state")[1]
        self.assertEqual((state["phase"], state["level"], state["mode"]),
                         ("pregame", "MP_Orbital", "Rush"))
        self.assertEqual(sum(x["bot"] for x in state["roster"]), 4)
        self.assertEqual([x["id"] for x in state["roster"] if not x["bot"]],
                         [str(alice.state.blaze_id)])

    def test_the_games_word_on_a_side_goes_first(self):
        host, game, alice = self.running("Alice")
        game.players[0].team = 1
        self.assertEqual(self.ask("/api/state")[1]["people"][0]["team"], 2)
        self.game.people = ["Alice"]        # the stand-in says team 1
        self.panel.watcher.stale()
        self.assertEqual(self.ask("/api/state")[1]["people"][0]["team"], 1)

    def test_moving_a_player_from_the_panel(self):
        host, game, alice = self.running("Alice")
        who = str(alice.state.blaze_id)
        status, answer = self.ask("/api/team", {"id": who, "side": 2})
        self.assertEqual((status, answer["moved"]), (200, False))
        self.game.people = ["Alice"]
        for side in (2, 1):
            status, answer = self.ask("/api/team", {"id": who, "side": side})
            self.assertEqual((status, answer["moved"]), (200, True))
            state = self.ask("/api/state")[1]
            self.assertEqual(state["people"][0]["team"], side)
            self.assertEqual(state["people"][0]["side"], side)
        self.ask("/api/team", {"id": who, "side": 0})
        self.assertEqual(self.ask("/api/state")[1]["people"][0]["side"], 0)
        # a game folder nobody updated is said out loud
        self.game.old = True
        status, answer = self.ask("/api/team", {"id": who, "side": 2})
        self.assertEqual(status, 409)
        self.assertIn("bf2042_repl.dll", answer["error"])

    def told(self, player, frames=()) -> dict:
        """The match as this player's game has it once all is said:
        the setup, then every attribute pushed after it."""
        from server.blaze import commands
        from server.blaze.gamemanager import _attribute_map
        known = {}
        for frame in list(frames) + player.drain():
            if frame.component != base.GM or frame.command not in (
                    0x14, 0x50):
                continue
            value = player.decoder.decode(
                frame.body, commands.notification_type(frame.component,
                                                       frame.command))
            game = value.get("GAME")
            if game is None and "mixId" not in known:
                continue
            attributes = _attribute_map((game or value).get("ATTR"))
            if game is None or "mixId" in attributes:
                known.update(attributes)
        return known

    def mix(self, mode, playlist=""):
        """A playlist of this mode."""
        from server.blaze.matchmaking import load_mix
        for record in self.app.content.list("mixes"):
            mix = load_mix(self.app.content, record.identifier)
            if mix.rotation and mix.rotation[0]["mode"] == mode and \
                    playlist in mix.playlist():
                return mix
        raise AssertionError(mode)

    def agrees(self, known, level, mode, variant=None):
        """What the player was told is that map, by every name it has."""
        from server.blaze.matchmaking import load_mix
        variant = variant or f"{mode}0"
        self.assertEqual(
            {name: known[name] for name in
             ("level", "mode", "levellocation", "levelAndLevellocation")},
            {"level": level, "mode": mode, "levellocation": variant,
             "levelAndLevellocation": f"{level};{variant}"})
        mix = load_mix(self.app.content, known["mixId"])
        entry = mix.entry(int(known["currentMapIndex"]))
        self.assertEqual(entry["map"], level)
        return mix, entry

    def test_a_player_who_comes_back_gets_a_squad_on_the_new_side(self):
        """Every match has to go like the first one, sides included."""
        from server.blaze import commands
        host, game = self.pool()
        alice = self.player("Alice")
        mix = self.mix("Breakthrough", "pvevp").mix_id
        who = str(alice.state.blaze_id)
        heard = []
        for side in (1, 2, 1, 2):
            self.ask("/api/team", {"id": who, "side": side})
            self.ask("/api/run", {"line": f"kick {who}"})
            alice.drain()
            self.search(alice, mix)
            self.assertEqual(alice.drain(), [], "told of a match too early")
            self.ready(host, game)
            frames = alice.drain()
            self.assertEqual(frames[0].command, 0x14)
            seat = game.players[0]
            self.assertEqual(seat.team, side - 1)
            base.send(alice, base.GM, 0x09, {"GID": game.game_id})
            told = base.send(alice, base.GM, 0x41, {
                "GID": game.game_id, "FLGS": 4,
                "TCG": (30722, 2, host.connection_group)})
            heard.append([(f.component, f.command) for f in told])
            squads = [alice.decoder.decode(
                f.body, commands.notification_type(f.component, f.command))
                .get("GAME") for f in told if (f.component, f.command)
                == (base.GM, 0x14)]
            self.assertEqual(len(squads), 1, f"no squad on side {side}")
            from server.blaze.gamemanager import _attribute_map
            squad = _attribute_map(squads[0].get("ATTR"))
            self.assertEqual(squad["team"], str(side))
            self.assertEqual(squad["currentGameId"], str(game.game_id))
            # the client joins it, and leaves it again with the match
            base.send(alice, base.GM, 0x09, {"GID": squads[0].get("GID")})
        self.assertEqual(heard, heard[:1] * 4)

    def test_next_match_goes_to_the_picked_map_once(self):
        host, game = self.pool()
        alice = self.player("Alice")
        queued = self.mix("Breakthrough", "pvevp")
        for level in ("MP_Discarded", "MP_TheWall", "MP_Discarded"):
            self.ask("/api/next", {"level": level, "mode": "Breakthrough"})
            self.search(alice, queued.mix_id)
            self.assertEqual((game.level, game.mode), (level, "Breakthrough"))
            recipe = (self.config.game_dir / "bf2042_reset.txt").read_text()
            self.assertTrue(recipe.startswith(LEVEL_PATHS[level]))
            self.assertIn("Breakthrough0", recipe)
            self.assertEqual(game.picks.next_match, ())
            self.ready(host, game)
            mix, entry = self.agrees(self.told(alice), level, "Breakthrough")
            self.assertEqual(mix.mix_id, queued.mix_id)
            self.assertEqual(entry["mode"], "Breakthrough")
            self.join(alice, host, game)
            base.leave_all_games(alice)
            alice.drain()
            self.assertEqual(game.state, base.GameState.RESETABLE)

    def test_next_match_from_another_playlist(self):
        cases = (("Conquest", "pvevp", "MP_Discarded", "Breakthrough", True),
                 ("Breakthrough", "pvehard", "MP_Orbital", "ConquestSmall",
                  True),
                 ("Breakthrough", "pvevp", "MP_Boulder", "Rush", True),
                 ("HazardZone", "", "MP_IwoJima", "Breakthrough", True),
                 ("Breakthrough", "pvevp", "MP_Cassava", "BreakthroughSmall",
                  False),
                 ("Conquest", "pvevp", "MP_Discarded", "BreakthroughSmall",
                  False),
                 ("Conquest", "pvevp", "MP_Cassava", "Rush", True),
                 ("Breakthrough", "pvevp", "MP_Orbital", "ConquestSmall",
                  False))
        for queue, playlist, level, mode, exact in cases:
            with self.subTest(queue=queue, level=level, mode=mode):
                self.setUp()
                host, game = self.pool()
                alice, bob = self.player("Alice"), self.player("Bob")
                queued = self.mix(queue, playlist)
                self.ask("/api/next", {"level": level, "mode": mode})
                self.search(alice, queued.mix_id)
                self.ready(host, game)
                mix, entry = self.agrees(self.told(alice), level, mode)
                self.assertEqual(entry["mode"] == mode, exact)
                if mode == "ConquestSmall":
                    self.assertEqual(mix.playlist(), "conquest" + playlist)
                self.join(alice, host, game)
                # a friend in the same queue comes to the same match
                said = self.search(bob, queued.mix_id)
                self.agrees(self.told(bob, said), level, mode)
                self.join(bob, host, game)
                self.assertEqual(len(game.players), 2)
                # and the match after that is an ordinary one again
                for player in (alice, bob):
                    base.leave_all_games(player)
                    player.drain()
                self.search(alice, queued.mix_id)
                self.ready(host, game)
                known = self.told(alice)
                self.assertEqual(known["mixId"], queued.mix_id)
                entry = queued.entry(int(known["currentMapIndex"]))
                self.agrees(known, entry["map"], entry["mode"],
                            entry["variant"])

    def test_a_late_player_is_told_the_map_that_is_on(self):
        mix = self.mix("Breakthrough", "pvevp").mix_id
        host, game, alice = self.running("Alice", mix)
        for number, (line, level, mode) in enumerate((
                ("level MP_TheWall Breakthrough", "MP_TheWall",
                 "Breakthrough"),
                ("level Game/Levels/MP/MP_Orbital/MP_Orbital Rush0",
                 "MP_Orbital", "Rush"),
                ("nextlevel", None, None))):
            self.ask("/api/run", {"target": "backend", "line": line})
            bob = self.player(f"Bob{number}")
            known = self.told(bob, self.search(bob, mix))
            if level:
                self.agrees(known, level, mode)
            else:
                self.agrees(known, game.level, known["mode"])
                self.assertFalse(known["mode"][-1].isdigit())
            self.join(bob, host, game)

    def test_a_full_team_is_as_large_as_the_rules_make_it(self):
        host, game, _ = self.running("Alice")
        # 32 a side less two, on a server with 64 seats and 6 for people
        self.assertEqual(self.ask("/api/state")[1]["bots"]["fill"], 29)
        # Control has no rules of its own, so the server keeps its guess
        self.assertEqual(game.mode, "Onslaught")
        self.ask("/api/run", {"target": "backend", "line": "bots fill"})
        self.assertEqual(self.game.heard[-1], "bots fill")
        game.mode, game.attributes["mixId"] = "Breakthrough", ""
        # the panel goes by what the server plays, and that is Rush
        for target, size in (("game", 30), ("backend", 62)):
            self.game.heard.clear()
            self.assertEqual(self.ask("/api/run", {
                "target": target, "line": "bots fill"})[0], 200)
            self.assertEqual(self.game.heard[-1], f"bots fill {size}")
        for bots, kept in ((0, 0), (64, 64), (12, 12)):
            self.ask("/api/versus", {"on": True, "side": 1, "bots": bots,
                                     "players": 2})
            self.assertEqual(game.picks.rules["versus"]["bots"], kept)

    def test_maps_out_of_mods(self):
        """Listed with the stock ones, and loaded like them."""
        from server.content.maps import add_maps
        folder = Path(self.config.game_dir)
        for mod, name, text in (
                ("beach", "MP_Beach", "mp_ridge\nBeach\n"),
                ("one", "MP_One", "mp_ridge\nOne\nConquestSmall0\n"),
                ("_off", "MP_Off", "mp_ridge\nOff\n"),
                ("odd", "MP_Odd", "mp_nowhere\nOdd\n")):
            maps = folder / "Overlays" / mod / "maps"
            maps.mkdir(parents=True)
            (maps / f"{name}.map").write_text(text)
        stock = dict(LEVEL_PATHS)
        self.addCleanup(lambda: (LEVEL_PATHS.clear(),
                                 LEVEL_PATHS.update(stock)))
        add_maps(self.app.content, folder, LEVEL_PATHS)
        self.assertEqual(self.ask("/api/catalog")[1]["maps"], [
            {"id": "MP_Beach", "name": "Beach", "like": "mp_ridge",
             "modes": []},
            {"id": "MP_One", "name": "One", "like": "mp_ridge",
             "modes": ["ConquestSmall"]}])
        self.running("Alice")
        self.assertEqual(self.ask("/api/next", {
            "level": "MP_Beach", "mode": "Conquest"})[1],
            {"next": ["MP_Beach", "Conquest"]})
        self.assertEqual(self.ask("/api/next", {
            "level": "MP_Off", "mode": "Conquest"})[0], 400)
        self.assertTrue(self.ask("/api/level", {
            "level": "MP_Beach", "mode": "Conquest"})[1]["ok"])
        self.assertIn("level MP_Beach Conquest", self.game.heard[-1])

    def test_a_map_loaded_by_an_admin_keeps_its_factions(self):
        maps = Path(self.config.game_dir) / "Overlays" / "beach" / "maps"
        maps.mkdir(parents=True)
        (maps / "MP_Beach.map").write_text(
            "mp_ridge\nBeach\n\n\nmenu\n"
            "teams QuandalianKingdom FactionRUS soldiers\n")
        self.running("Alice")
        answer, given = self.game.answer, []

        def asks(line):
            # the game server wants the rules while it is being told
            if line.startswith("level "):
                given.append(self.app._arena_reply("conquest", "127.0.0.1"))
            return answer(line)
        self.game.answer = asks
        own = f"{arena.FACTIONS} = 0, 1: -86078750, 2: -1345154873"
        for level, kept in (("MP_Beach", True), ("MP_Ridge", False)):
            self.ask("/api/level", {"level": level, "mode": "Conquest"})
            self.ask("/api/run", {"target": "backend",
                                  "line": f"level {level} Conquest"})
            for reply in given:
                text = arena.decode(bytes.fromhex(
                    reply.decode().split()[1]))
                self.assertEqual(own in text, kept, level)
            self.assertGreaterEqual(len(given), 2)
            self.assertEqual(self.world.loading, (None, ""))
            given.clear()

    def test_a_missing_game_folder_is_said(self):
        self.assertTrue(self.ask("/api/state")[1]["folder"])
        for folder in (None, self.config.game_dir / "gone"):
            self.world.game_dir = folder
            self.panel.watcher.stale()
            self.assertFalse(self.ask("/api/state")[1]["folder"])

    def test_level_reads_the_rules_anew(self):
        self.running("Alice")
        answer = self.ask("/api/level", {"level": "MP_TheWall",
                                         "mode": "Breakthrough"})[1]
        self.assertTrue(answer["ok"], answer)
        self.assertEqual(self.game.heard[-1],
                         "level MP_TheWall Breakthrough breakthroughpvevp")

    # ---- rules ----

    def test_every_preset_fits_every_map_and_mode(self):
        modes = ("breakthroughpvevp", "breakthroughsmall", "conquest",
                 "conquestsmall", "rush")
        everything = rules.chosen(list(rules.PRESETS))
        odd = rules.chosen(["clear", "hard", "chaos"])
        versus = {"side": 1, "bots": 32, "humans": 2, "fixed": True}
        for mode in modes:
            raw = arena.named(mode)
            self.assertTrue(raw, mode)
            for level in LEVEL_PATHS:
                for names in (everything, odd):
                    wanted = rules.settings(names, level, versus)
                    made = arena.adjust(arena.versus(raw, **versus), wanted)
                    text = arena.decode(made)
                    for name, value in wanted.items():
                        self.assertIn(f"{name} = ", text)

    def test_one_preset_from_a_group(self):
        picked = self.ask("/api/presets", {"global": True, "names": [
            "hard", "easy", "storm", "clear", "chaos"]})[1]["presets"]
        self.assertEqual(picked, ["chaos", "storm", "easy"])

    def test_rules_files(self):
        before = arena.named("rush")
        status, answer = self.ask("/api/arena", {
            "name": "rush", "text": "MaxPlayerCount_PerTeam = lots"})
        self.assertEqual(status, 400)
        self.assertEqual(arena.named("rush"), before)
        self.ask("/api/arena", {"name": "rush",
                                "text": "MaxPlayerCount_PerTeam = 12\n"})
        self.assertIn("= 12", arena.decode(arena.named("rush")))
        # the original is where it was
        self.assertEqual(arena.load(arena.ARENAS / "rush.txt"), before)
        self.ask("/api/arena/reset", {"name": "rush"})
        self.assertEqual(arena.named("rush"), before)

    def test_presets_reach_the_match(self):
        # there is no server to give its own yet
        self.assertEqual(self.ask("/api/presets", {
            "names": ["hardcore"]})[0], 409)
        self.ask("/api/presets", {"names": ["hardcore"], "global": True})
        host, game, alice = self.running("Alice", mix_of(
            self.app.content, "Rush"))
        state = self.ask("/api/state")[1]
        self.assertFalse(state["pending"])
        self.assertEqual(state["inUse"]["presets"], ["hardcore"])
        raw, name = own_arena(self.world, game)
        self.assertIn("DamageMultiplier_PerTeam = 1.5",
                      arena.decode(bytes.fromhex(raw)))
        self.ask("/api/presets", {"names": []})
        self.assertTrue(self.ask("/api/state")[1]["pending"])

    def test_the_same_map_again_is_a_match_with_the_new_rules(self):
        host, game, alice = self.running("Alice", mix_of(
            self.app.content, "Rush"))
        base.send(host, base.GM, 0x03, {"GID": game.game_id, "GSTA": 131})
        self.report(alice, xp=100)
        answer, body = self.game.answer, {"level": game.level,
                                          "mode": game.mode}

        def asks(line):
            if line.startswith("level "):
                self.app._arena_reply("rush", "192.0.2.1")
            return answer(line)
        self.game.answer = asks
        self.ask("/api/presets", {"names": ["hardcore"]})
        state = self.ask("/api/state")[1]
        self.assertEqual((state["pending"], state["match"]["rules"]),
                         (True, {"versus": None, "presets": []}))
        self.assertTrue(self.ask("/api/level", body)[1]["ok"])
        state = self.ask("/api/state")[1]
        self.assertEqual((state["pending"], state["match"]["rules"]),
                         (False, {"versus": None, "presets": ["hardcore"]}))
        self.assertEqual([m["rules"]["presets"] for m in
                          self.world.matches.listed()], [[]])

    # ---- profiles ----

    def saved(self, who):
        path = self.world.careers.file_for(who.state.blaze_id)
        return json.loads(path.read_text())

    def test_unlock_while_connected_and_while_away(self):
        for name, leave in (("Alice", False), ("Bob", True)):
            who = self.player(name)
            self.auth(who, key=f"account-{name}")
            who.state.career.credit("PREMIUM", 5)
            self.app.save_career(who.state)
            if leave:
                self.disconnect(who)
            status, answer = self.act(who, "unlock", rank="99")
            self.assertEqual(status, 200, answer)
            self.assertEqual("restarting" in answer["said"], not leave)
            kept = self.saved(who)
            self.assertEqual(kept["rank"], 99)
            self.assertGreater(len(kept["owned_items"]), 10000)
            self.assertEqual(kept["wallet"]["PREMIUM"], 50005)
            # an autosave afterwards does not put the old one back
            if not leave:
                who.state.career.touch()
                self.app.save_career(who.state)
                self.assertEqual(self.saved(who)["rank"], 99)
            about = next(x for x in answer["profiles"]
                         if x["id"] == str(who.state.blaze_id))
            self.assertEqual(about["name"], name)
            status, answer = self.act(who, "restore",
                                      name=about["backups"][0])
            self.assertEqual(status, 200, answer)
            self.assertEqual(self.saved(who)["rank"], 1)
            self.assertEqual(len(self.saved(who)["owned_items"]), 0)

    def test_reset_keeps_a_copy_and_the_same_career_object(self):
        who = self.player("Alice")
        who.state.career.rank = 40
        who.state.career.touch()
        held = who.state.career
        self.act(who, "reset")
        self.assertIs(who.state.career, held)
        self.assertEqual((held.rank, held.balance("PREMIUM")), (1, 50000))
        name = self.profiles.backups(who.state.blaze_id)[0]
        status, copy = self.ask(f"/api/backup?id={who.state.blaze_id}"
                                f"&name={name}")
        self.assertEqual((status, copy["rank"]), (200, 40))
        self.act(who, "import", data=copy)
        self.assertEqual(held.rank, 40)
        status, _ = self.act(who, "import", data={"something": "else"})
        self.assertEqual((status, held.rank), (409, 40))
        status, _ = self.ask(f"/api/backup?id={who.state.blaze_id}"
                             f"&name=../../players")
        self.assertEqual(status, 409)

    def test_nothing_is_replaced_during_a_match(self):
        host, game, alice = self.running("Alice")
        for action in ("reset", "repair", "clear_kits"):
            self.assertEqual(self.act(alice, action)[0], 409, action)
        self.assertEqual(self.act(alice, "unlock", rank=5)[0], 200)

    def test_repair(self):
        who = self.player("Alice")
        career = who.state.career
        self.assertIn("is fine", self.act(who, "repair")[1]["said"])
        career.rank, career.acknowledged_rank = 5000, 9000
        career.owned_items = ["nope", "nope"]
        career.wallet["COINS"] = -4
        career.licenses = []
        career.touch()
        said = self.act(who, "repair")[1]["said"]
        self.assertIn("Repaired", said)
        self.assertEqual((career.rank, career.owned_items,
                          career.wallet["COINS"]), (1098, [], 0))
        self.assertEqual(len(career.licenses), 2)
        self.assertIn("is fine", self.act(who, "repair")[1]["said"])

    def test_repair_of_a_file_nobody_can_read(self):
        who = self.player("Alice")
        who.state.career.rank = 12
        who.state.career.touch()
        self.app.save_career(who.state)
        self.act(who, "backup")
        self.disconnect(who)
        path = self.world.careers.file_for(who.state.blaze_id)
        path.write_text('{"rank": 12, "wal')
        listed = self.ask("/api/profiles")[1]["profiles"]
        self.assertTrue(listed[0]["broken"])
        self.assertEqual(self.act(who, "unlock")[0], 409)
        self.assertIn("last good", self.act(who, "repair")[1]["said"])
        self.assertEqual(self.saved(who)["rank"], 12)
        broken = list((self.profiles.folder / path.stem)
                      .glob("*.damaged"))
        self.assertEqual(len(broken), 1)

    def test_copies_made_by_hand_outlive_the_others(self):
        who = self.player("Alice")
        by_hand = self.profiles.backup(who.state.blaze_id)
        for _ in range(35):
            self.profiles.backup(who.state.blaze_id, "rank")
        kept = self.profiles.backups(who.state.blaze_id)
        self.assertIn(by_hand, kept)
        self.assertEqual(len(kept), 31)

    def test_clear_kits_keeps_progress(self):
        who = self.player("Alice")
        career = who.state.career
        career.rank = 33
        career.loadout("kit").version = 5
        career.touch()
        self.act(who, "clear_kits")
        self.assertEqual((career.rank, career.loadouts), (33, {}))


class TwoPanels(Browser, Two):
    """The panel with two servers to pick from."""

    def setUp(self):
        super().setUp()
        self.open()

    def state(self, server=""):
        self.panel.watcher.stale()
        return self.ask(f"/api/state?server={server}")[1]

    def test_a_change_stays_on_the_picked_server(self):
        self.assertEqual([x["name"] for x in self.state()["servers"]],
                         ["box", "box-2"])
        before = json.dumps(self.state("box"))
        for path, body in (
                ("versus", {"on": True, "side": 2, "bots": 9, "players": 3}),
                ("presets", {"names": ["chaos"]}),
                ("next", {"level": "MP_Ridge", "mode": "Rush"}),
                ("level", {"level": "MP_Ridge", "mode": "Rush"}),
                ("run", {"target": "game", "line": "tickets 2"}),
                ("run", {"target": "backend", "line": "bots 7"})):
            status, answer = self.ask(f"/api/{path}",
                                      {**body, "server": "box-2"})
            self.assertEqual(status, 200, (path, answer))
        self.assertEqual(self.here.heard, [])
        self.assertEqual([line.split()[0] for line in self.there.heard],
                         ["level", "tickets", "bots"])
        other = self.state("box-2")
        self.assertEqual((other["versus"]["side"], other["presets"],
                          other["next"], other["own"]),
                         (2, ["chaos"], ["MP_Ridge", "Rush"],
                          {"versus": True, "presets": True}))
        after, was = self.state("box"), json.loads(before)
        for name in ("versus", "presets", "next", "own", "level", "inUse",
                     "defaults", "roster"):
            self.assertEqual(after[name], was[name], name)

    def test_the_default_and_the_way_back_to_it(self):
        def found():
            return [(state["presets"], state["own"]["presets"]) for state
                    in map(self.state, ("box", "box-2"))]
        self.ask("/api/presets", {"names": ["storm"], "global": True})
        self.assertEqual(found(), [(["storm"], False)] * 2)
        self.ask("/api/presets", {"names": [], "server": "box"})
        self.assertEqual(found(), [([], True), (["storm"], False)])
        self.assertEqual(self.state()["defaults"]["presets"], ["storm"])
        self.assertEqual([x["own"] for x in self.state()["servers"]],
                         [["presets"], []])
        answer = self.ask("/api/presets", {"default": True,
                                           "server": "box"})[1]
        self.assertEqual(answer, {"presets": ["storm"]})
        self.assertEqual(found(), [(["storm"], False)] * 2)

    def test_a_server_that_is_gone_is_not_swapped_for_another(self):
        self.gone(self.a)
        # looking shows the one that is left, and says which it is
        self.assertEqual(self.state("box")["server"], "box-2")
        for path, body in (
                ("versus", {"on": True, "side": 2, "bots": 9, "players": 3}),
                ("presets", {"names": ["chaos"]}),
                ("next", {"level": "MP_Ridge", "mode": "Rush"}),
                ("level", {"level": "MP_Ridge", "mode": "Rush"}),
                ("run", {"target": "game", "line": "shutdown now"})):
            status, answer = self.ask(f"/api/{path}",
                                      {**body, "server": "box"})
            self.assertEqual(status, 409, (path, answer))
        self.assertEqual(self.there.heard, [])
        self.assertFalse(self.two.picks)

    def test_with_several_one_has_to_be_named(self):
        for path, body in (("versus", {"on": False}), ("presets", {}),
                           ("next", {}), ("run", {"target": "game",
                                                  "line": "restart"})):
            self.assertEqual(self.ask(f"/api/{path}", body)[0], 409, path)
        self.assertEqual(self.here.heard + self.there.heard, [])

    def test_players_and_matches_say_which_server(self):
        alice = self.plays("Alice", self.a, self.one, self.rush)
        self.plays("Bob", self.b, self.two, self.siege)
        for host, game in ((self.a, self.one), (self.b, self.two)):
            base.send(host, base.GM, 0x03, {"GID": game.game_id,
                                            "GSTA": 131})
        people = {x["name"]: (x["team"] > 0, x["where"])
                  for x in self.state("box-2")["people"]}
        self.assertEqual(people, {"Alice": (False, "box"),
                                  "Bob": (True, "box-2")})
        running = self.ask("/api/matches")[1]["running"]
        self.assertEqual({x["server"]: x["players"][0]["name"]
                          for x in running}, {"box": "Alice",
                                              "box-2": "Bob"})
        # a side for somebody who plays elsewhere waits for them
        who = str(alice.state.blaze_id)
        status, answer = self.ask("/api/team", {"id": who, "side": 2,
                                                "server": "box-2"})
        self.assertEqual((status, answer["moved"]), (200, False))
        self.assertEqual(self.here.heard + self.there.heard, [])
        self.assertEqual(self.two.picks.sides, {alice.state.blaze_id: 2})


if __name__ == "__main__":
    unittest.main()
