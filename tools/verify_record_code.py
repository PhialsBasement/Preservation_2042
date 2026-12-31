"""The code recorder on a small program that rewrites itself:
python3 -m tools.verify_record_code. No game needed."""
import contextlib
import io
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools import record_code

PAGE = record_code.PAGE
# three executable pages at the game's base. the first is
# unscrambled for 0.4s, the second is rewritten unchanged
SUBJECT = """
import ctypes, sys, time
libc = ctypes.CDLL(None, use_errno=True)
libc.mmap.restype = ctypes.c_void_p
libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t] + \\
    [ctypes.c_int] * 3 + [ctypes.c_long]
at = libc.mmap(0x140000000, 3 * 4096, 7, 0x100022, -1, 0)
assert at == 0x140000000
ctypes.memset(at, 0xEE, 3 * 4096)
print("ready", flush=True)
sys.stdin.readline()
ctypes.memmove(at + 16, b"readable", 8)
ctypes.memset(at + 4096, 0xEE, 8)
time.sleep(0.4)
ctypes.memset(at + 16, 0xEE, 8)
libc.mprotect(ctypes.c_void_p(at + 8192), 4096, 5)
time.sleep(30)
"""


class RecordCode(unittest.TestCase):
    def test_a_function_readable_for_a_moment_is_caught(self):
        with tempfile.TemporaryDirectory(prefix="bf2042-code-") as temp:
            folder = Path(temp) / "recording"
            game = subprocess.Popen([sys.executable, "-c", SUBJECT],
                                    stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE)
            self.addCleanup(game.stdout.close)
            self.addCleanup(game.stdin.close)
            self.addCleanup(game.wait)
            self.addCleanup(game.kill)
            self.assertEqual(game.stdout.readline(), b"ready\n")

            with record_code.Recorder(game.pid, folder, 1 << 30,
                                      256) as recorder:
                recorder.round(0)
                game.stdin.write(b"go\n")
                game.stdin.flush()
                for step in range(1, 21):
                    time.sleep(0.05)
                    recorder.round(step * 50)
            base = record_code.IMAGE_BASE
            history = record_code.read_index(folder)
            pages = (folder / "pages.bin").read_bytes()
            moments = history[base]
            shown = [pages[n * PAGE + 16:n * PAGE + 24] for _, n in moments]
            self.assertEqual(shown, [b"\xee" * 8, b"readable", b"\xee" * 8])
            self.assertEqual(moments[0][1], moments[2][1])
            self.assertEqual(len(history[base + 2 * PAGE]), 1)
            self.assertEqual(len(history[base + PAGE]), 1)
            self.assertGreaterEqual(recorder.flickers[base + PAGE], 1)
            self.assertEqual(recorder.flickers[base + 2 * PAGE], 0)
            out = Path(temp) / "image.bin"
            with contextlib.redirect_stdout(io.StringIO()) as said:
                record_code.image(folder, moments[1][0] / 1000, out)
                record_code.summary(folder)
                record_code.versions(folder, base + 20)
            self.assertEqual(out.read_bytes()[16:24], b"readable")
            self.assertIn("140000000  2 versions, 2 changes", said.getvalue())
            self.assertIn("140000010 to 140000017", said.getvalue())


if __name__ == "__main__":
    unittest.main()
