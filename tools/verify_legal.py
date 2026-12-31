"""The terms and privacy texts: python3 -m tools.verify_legal."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server import legal
from server.http1.endpoints import ServiceConfig, build_router


class Legal(unittest.TestCase):
    def fetch(self, path):
        return build_router(ServiceConfig()).dispatch("GET", path, None)

    def test_each_game_address_gets_its_document(self):
        for key, name in (("WEBTERMS/US/en/PC2", legal.TERMS),
                          ("WEBPRIVACY/US/en/PC2?x=1", legal.PRIVACY)):
            reply = self.fetch(f"/legalapp/{key}")
            self.assertEqual(reply.status, 200)
            self.assertEqual(reply.body.decode(), legal.document(name))
        self.assertNotEqual(legal.document(legal.TERMS),
                            legal.document(legal.PRIVACY))

    def test_other_documents_are_left_to_the_game(self):
        self.assertIsNone(legal.for_path("/legalapp/EAPLAY/US/en/PC"))

    def test_lines_and_tags_come_out_right(self):
        for name in (legal.TERMS, legal.PRIVACY):
            text = legal.document(name)
            self.assertNotIn("\n", text)
            self.assertEqual(text.count("<b>"), text.count("</b>"))

    def test_an_edit_shows_up_and_a_lost_file_is_survived(self):
        with tempfile.TemporaryDirectory() as temp:
            with mock.patch.object(legal, "FOLDER", Path(temp)):
                (Path(temp) / "terms.txt").write_text("one\ntwo\n")
                self.assertEqual(legal.document(legal.TERMS), "one<br>two")
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(legal.document(legal.PRIVACY),
                                     legal.FALLBACK)


if __name__ == "__main__":
    unittest.main()
