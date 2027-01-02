"""Verify that a copy of the game named like EA's launcher starts the game.

    python3 dll/tests/verify_launcher.py

launcher_monitor.c watches the copy the way the EA app does.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

DLL = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
SHIMS = {"full": DLL / "dinput8.dll", "minimal": DLL / "minimal/dinput8.dll"}
LAUNCHER = "EAAntiCheat.GameServiceLauncher.exe"
GAME_EXIT_CODE = 42
SPLASH_CLOSES = ("saw_window=1 child_count=0 closed_while_running=1 "
                 f"exit_code={GAME_EXIT_CODE}")
NO_WINDOW = ("saw_window=0 child_count=-1 closed_while_running=0 "
             f"exit_code={GAME_EXIT_CODE}")


def build(name, out, *flags):
    subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", *flags, "-o",
                    out, DLL / "tests" / name], check=True)


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-launcher-") as folder:
        work = Path(folder) / "Battlefield 2042"
        work.mkdir()
        build("launcher_game.c", work / "BF2042.exe")
        build("launcher_monitor.c", work / "monitor.exe", "-municode")
        shutil.copy2(work / "BF2042.exe", work / LAUNCHER)
        notes = work / "game_ran.txt"
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(Path(folder) / "wine"), WINEDEBUG="-all",
                   WINEDLLOVERRIDES="dinput8=n;mscoree,mshtml=")

        def launch(**extra):
            notes.unlink(missing_ok=True)
            done = subprocess.run(["wine", work / "monitor.exe"], cwd=work,
                                  env=env | extra, capture_output=True,
                                  text=True, timeout=60)
            return done.stdout.strip(), notes.read_text()

        try:
            for name, shim in SHIMS.items():
                shutil.copy2(shim, work / "dinput8.dll")
                seen, game = launch()
                assert seen == SPLASH_CLOSES, f"{name}: {seen}"
                assert game.count("command=") == 1, f"{name}: one game: {game}"
                assert 'BF2042.exe" -customarg hello' in game, game
                assert "folder=" in game and "Battlefield 2042\n" in game, game
                assert "port=3216" in game, game

                seen, game = launch(OTHER_VERSION="1")
                assert seen == NO_WINDOW, f"{name}: {seen}"
                assert LAUNCHER in game, \
                    f"{name}: another version must run as the game: {game}"
            print("PASS: both shims start BF2042.exe once with its arguments, "
                  "folder and environment, close EA's splash, pass on the "
                  "exit code, and leave other game versions alone")
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
