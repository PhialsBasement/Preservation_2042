"""The Arena text files: python3 -m tools.verify_arenas."""
import hashlib
import unittest

from server.content import arena

# EA's 392 bytes, as captured from a live Breakthrough match
EA_CAPTURE = ("805839286967320eed67df748b6b9abe"
              "14f5d694e7dd26775ffa4d2a8223bab5", 392)


class Arenas(unittest.TestCase):
    def refused(self, text, why):
        with self.assertRaisesRegex(arena.ArenaError, why):
            arena.encode(text)

    def test_every_file_is_good_and_reads_back(self):
        files = sorted(arena.ARENAS.glob("*.txt"))
        self.assertTrue(files)
        for path in files:
            with self.subTest(path.name):
                raw = arena.load(path)
                self.assertEqual(arena.encode(arena.decode(raw)), raw)

    def test_breakthrough_is_still_what_ea_sent(self):
        raw = arena.named("breakthrough")
        self.assertEqual(
            (hashlib.sha256(raw).hexdigest(), len(raw)), EA_CAPTURE)

    def test_a_name_without_a_file_gives_nothing(self):
        self.assertEqual(arena.named("nothere"), b"")

    def test_a_map_has_its_own_teams_and_the_modes_rules(self):
        teams = {arena.FACTIONS: (-86078750, -1225934644),
                 arena.OUTFITS: (1, 2)}
        for name in ("conquestsmall", "breakthrough"):
            usual, own = (arena.decode(arena.named(name, changes))
                          for changes in (None, teams))
            changed = set(own.splitlines()) ^ set(usual.splitlines())
            for setting, (one, other) in teams.items():
                self.assertIn(f"{setting} = 0, 1: {one}, 2: {other}",
                              changed)
            self.assertTrue(all(line.split(" = ")[0] in teams
                                for line in changed), changed)

    def test_comments_and_blank_lines_are_skipped(self):
        self.assertEqual(
            arena.encode("# a note\n\nIsCoop = true  # yes\n"),
            arena.encode("IsCoop=true"))

    def test_mistakes_are_named_with_their_line(self):
        self.refused("IsCoop = true\nIsCop = true", "line 2: no setting")
        self.refused("iscoop = true", "did you mean IsCoop")
        self.refused("IsCoop = 1", "true or false")
        self.refused("IsCoop", "NAME = VALUE")
        self.refused("IsCoop = true\nIsCoop = false", "set twice")
        self.refused("BT_Lobby_MaxPlayers = lots", "whole number")
        self.refused("BT_Lobby_MaxPlayers = 3000000000", "32 bits")
        self.refused("TicketMultiplier = inf", "finite")
        self.refused("MaxPlayerCount_PerTeam = 64, 3: 1", "past the 3")
        self.refused("MaxPlayerCount_PerTeam = 64, 1: 2, 1: 3", "twice")
        self.refused("MaxPlayerCount_PerTeam = 64, 1", "SLOT: VALUE")
        self.refused("0x00000001 = 1", "no setting has the id")
        self.refused("# only a note", "no settings")


if __name__ == "__main__":
    unittest.main()
