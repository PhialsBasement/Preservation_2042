#!/usr/bin/env python3
"""A game closes mid match, and the match reports in afterwards.

Runs the real services with the real login and disconnect code, and
no game. What the player earned has to be in their save when they
come back, and nobody else's save may change.

    python3 -m tools.verify_left_early
"""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from server import fire2, paths
from server.app import GameServices, ServerConfig
from server.blaze import commands
from server.blaze.session import dispatcher

ROOT = Path(__file__).resolve().parents[1]
AUTH = int(commands.Component.AUTHENTICATION)
GUN = ("hwprog_rm68_base03", "hwprog_rm68_base03_c1")


class Hung(Exception):
    """Stands in for a connection that has been closed."""


class LeftEarly(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bf2042-left-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.quiet = contextlib.redirect_stdout(io.StringIO())
        self.quiet.__enter__()
        self.addCleanup(self.quiet.__exit__, None, None, None)
        self.app = self.start()

    def start(self):
        return GameServices(ServerConfig(
            schema_path=paths.need_schema(),
            cert_path=ROOT / "data/server.crt",
            key_path=ROOT / "data/server.key",
            content_path=ROOT / "data/content.bfa",
            players_path=self.folder / "players.json",
            careers_path=self.folder / "careers",
            game_dir=self.folder, quiet=True))

    def login(self, name, port):
        session = self.app._blaze_session(("192.0.2.20", port))
        body = session.encoder.encode(session.build(
            "Blaze::Authentication::LoginRequest",
            {"AUTH": f"bf2042-player:{name}:code-{name}"}))
        dispatcher.handle(session, fire2.Frame(
            component=AUTH, command=0x0A, msg_id=0, body=body))
        return session

    def close(self, session):
        """The real disconnect path, with the line already dead."""
        app = self.app

        def dead(_conn, _session):
            raise Hung()
        app._blaze_session, kept = lambda _a: session, app._blaze_session
        app._serve_blaze, served = dead, app._serve_blaze
        try:
            with self.assertRaises(Hung):
                app.handle_blaze(None, ("192.0.2.20", 1))
        finally:
            app._blaze_session, app._serve_blaze = kept, served

    def report(self, persona, kills, xp):
        services = self.app.gateway.services
        services.quests.apply_updates(persona, [
            ("", GUN[0], {GUN[1]: kills}, None, None, False)])
        services.progression.add_experience(persona, xp)
        services.progression.apply_stat_report(
            persona, "kingston_mp", [("Kills_Total", kills)])

    def held(self, session):
        career = session.state.career
        table = self.app.gateway.services.quests.entries(career)
        return (table[("category1", GUN[0])]["criteria"][GUN[1]],
                career.experience, career.stats["Kills_Total"])

    def test_a_late_report_reaches_the_save(self):
        mine = self.login("Phiality", 1)
        friend = self.login("Friend", 2)
        persona = mine.state.persona.persona_id
        self.report(persona, 7, 100)
        self.report(friend.state.persona.persona_id, 2, 20)
        self.close(mine)
        self.report(persona, 5, 60)
        # the autosave must leave the newer save alone
        self.app.save_careers()
        again = self.login("Phiality", 3)
        self.assertEqual(again.state.persona.persona_id, persona)
        self.assertEqual(self.held(again), (12, 160, 12))
        self.assertEqual(self.held(friend), (2, 20, 2))

    def test_a_late_report_after_the_backend_restarts(self):
        mine = self.login("Phiality", 1)
        persona = mine.state.persona.persona_id
        self.report(persona, 7, 100)
        self.close(mine)
        self.app = self.start()
        self.report(persona, 5, 60)
        self.app.save_careers()
        self.assertEqual(self.held(self.login("Phiality", 2)), (12, 160, 12))

    def test_a_stranger_gets_no_save(self):
        self.report(999, 5, 60)
        self.assertEqual(list((self.folder / "careers").glob("*")), [])


if __name__ == "__main__":
    unittest.main()
