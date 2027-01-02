"""Run the admin port's score command against a made up game.

A folder of pages read from a live game can be named, and then the
game's own code does the setting.

Requires MinGW and Wine. CC names another compiler.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-score-test-") as folder:
        work = Path(folder)
        for name in ("score", "score_set"):
            subprocess.run([
                os.environ.get("CC", "x86_64-w64-mingw32-gcc"),
                "-O2", "-Wall", "-Wextra", "-Werror", f"-I{DLL}/luajit/src",
                str(DLL / f"tests/{name}_unit.c"), "-o",
                str(work / f"{name}.exe"),
                str(DLL / "luajit/src/libluajit.a"), "-lws2_32",
            ], check=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        pages = [f"Z:{Path(name).resolve()}" for name in sys.argv[1:2]]
        try:
            for name, extra in (("score", []), ("score_set", pages)):
                subprocess.run(["wine", str(work / f"{name}.exe"), *extra],
                               cwd=work, env=env, check=True, timeout=90)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
