"""Run the admin port's score command against a made up game.

Requires MinGW and Wine. CC names another compiler.
"""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-score-test-") as folder:
        work = Path(folder)
        subprocess.run([
            os.environ.get("CC", "x86_64-w64-mingw32-gcc"),
            "-O2", "-Wall", "-Wextra", "-Werror",
            str(DLL / "tests/score_unit.c"), "-o", str(work / "score.exe"),
            "-lws2_32",
        ], check=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "score.exe")], cwd=work,
                           env=env, check=True, timeout=90)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
