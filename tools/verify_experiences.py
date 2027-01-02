"""An experience reaches the match server whole, and the players only as
the texts they need.

    python3 -m tools.verify_experiences
"""
import json
from pathlib import Path
import tempfile
import types
import unittest

from server.app import GameServices
from server.blaze import gamemanager
from server.content import arena, experiences
from server.model import World
from server.model.game import Game
from server.protobuf.codec import Message

SCRIPT = 'return { OnPlayerDied = function() mod.Message("Bye") end }'
TEXTS = ["Bye", 'Say "hi" to {}']
LEVEL = "Game/Levels/MP/MP_Orbital/MP_Orbital"
SERVER_HOST, GAME_PORT = "127.0.0.1", 25201


def texts_in(raw: bytes) -> list:
    """What a player's game would find in the rules' place."""
    mod = Message.parse(Message.parse(raw).first(experiences.ARENA_MOD))
    return json.loads(mod.first(experiences.MOD_TEXT))["texts"]


def script_in(raw: bytes):
    return Message.parse(raw).first(experiences.ARENA_SCRIPT)


class Experiences(unittest.TestCase):
    def setUp(self):
        made = tempfile.TemporaryDirectory()
        self.addCleanup(made.cleanup)
        self.data, self.install = Path(made.name, "data"), Path(made.name)
        usual = experiences.FOLDER
        self.addCleanup(setattr, experiences, "FOLDER", usual)
        experiences.FOLDER = self.data
        self.world = World(game_dir=self.install)
        self.make("modbuildercustom")

    def make(self, name, texts=json.dumps(TEXTS)):
        folder = self.data / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "script.lua").write_text(SCRIPT)
        (folder / "texts.json").write_text(texts)

    def match(self, mode):
        game = Game(game_id=1)
        game.mode, game.level = mode, "MP_Orbital"
        game.dedicated_attributes.update(
            levelPath=LEVEL, layerInclusion=f"GameMode={mode}0")
        return game

    def written(self, game):
        """What the match server reads for itself, and for players."""
        self.assertTrue(gamemanager.write_reset_recipe(self.world, game))
        own = (self.install / gamemanager.SERVER_ARENA_FILE).read_text()
        players = (self.install / gamemanager.ARENA_FILE).read_text()
        return bytes.fromhex(own.splitlines()[2]), bytes.fromhex(players)

    def test_the_match_gets_the_script_and_players_get_the_texts(self):
        game = self.match("ModBuilderCustom")
        server, players = self.written(game)
        self.assertEqual(game.experience, "modbuildercustom")
        self.assertEqual(script_in(server), SCRIPT.encode())
        self.assertIsNone(script_in(players))
        self.assertEqual(texts_in(players), TEXTS)

    def test_settings_of_the_mode_are_kept(self):
        self.make("rush")
        plain = Message.parse(arena.named("rush")).first(arena.ARENA_MUTATORS)
        for raw in self.written(self.match("Rush")):
            self.assertEqual(
                Message.parse(raw).first(arena.ARENA_MUTATORS), plain)

    def test_a_mode_without_one_is_sent_what_it_always_was(self):
        server, players = self.written(self.match("Breakthrough"))
        usual = gamemanager.own_arena(self.world, self.match("Breakthrough"))
        self.assertEqual(server.hex(), usual[0])
        self.assertEqual(players.hex(), usual[0])

    def test_broken_texts_leave_the_match_without_it(self):
        for broken in ('{"not": "a list"}', "[1]", "nonsense"):
            self.make("rush", broken)
            server, _ = self.written(self.match("Rush"))
            self.assertIsNone(script_in(server), broken)

    def test_one_too_big_for_the_dll_is_refused(self):
        big = json.dumps(["x" * experiences.MAX_BYTES])
        self.make("rush", big)
        with self.assertRaises(arena.ArenaError):
            experiences.attach(b"", "rush", script=True)

    def ask(self, name, game):
        """What a game server hears back for an experience by name."""
        app = types.SimpleNamespace(world=self.world,
                                    _asking=lambda host, port: game)
        said = GameServices._arena_reply(app, name, SERVER_HOST, GAME_PORT)
        word, _, sent = said.decode().strip().partition(" ")
        return word, bytes.fromhex(sent)

    def test_a_game_server_can_ask_for_one_by_name(self):
        self.make("launch")
        game = self.match("ModBuilderCustom")
        word, raw = self.ask("launch", game)
        self.assertEqual((word, script_in(raw)), ("arena", SCRIPT.encode()))
        self.assertEqual(game.experience, "launch")

    def test_anybody_else_is_not_given_the_script(self):
        self.assertEqual(self.ask("modbuildercustom", None), ("none", b""))


if __name__ == "__main__":
    unittest.main()
