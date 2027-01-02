"""Verify that both dinput8.dll shims refuse to load next to EA's anti-cheat.

    python3 dll/tests/verify_guard.py

Nothing of EA's is used: small programs here carry the names of its files.
"""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

DLL = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
SHIMS = {"full": DLL / "dinput8.dll", "minimal": DLL / "minimal/dinput8.dll"}
SERVICE = "eaanticheat.gameservice.exe"
LAUNCHER = "EAAntiCheat.GameServiceLauncher.exe"
STARTED = "the game runs"

# As large as the game in memory, since the shim looks at fixed places in it
GAME = """
#include <windows.h>
#include <dinput.h>
#include <stdio.h>
static volatile char image[IMAGE_MB * 1024 * 1024];
int main(int argc, char **argv) {
    (void)argv;
    image[0] = 1;
    if (argc > 99) DirectInput8Create(NULL, 0, NULL, NULL, NULL);
    puts("the game runs");
    return 0;
}
"""
IDLE = "#include <windows.h>\nint main(void) { Sleep(60000); return 0; }\n"
GAME_MB = 300
LAUNCHER_MB = 20


def build(source, out, *flags):
    subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", "-x", "c", "-",
                    "-o", out, *flags], input=source, text=True, check=True)


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-guard-") as folder:
        work = Path(folder)
        build(GAME, work / "BF2042.exe", f"-DIMAGE_MB={GAME_MB}", "-ldinput8")
        build(GAME, work / "small.exe", f"-DIMAGE_MB={LAUNCHER_MB}",
              "-ldinput8")
        build(IDLE, work / SERVICE)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all",
                   WINEDLLOVERRIDES="dinput8=n;mscoree,mshtml=")

        def starts(program):
            done = subprocess.run(["wine", work / program], cwd=work, env=env,
                                  capture_output=True, text=True, timeout=60)
            return STARTED in done.stdout

        try:
            for name, shim in SHIMS.items():
                shutil.copy2(shim, work / "dinput8.dll")

                assert starts("BF2042.exe"), f"{name}: the game must start"
                shutil.copy2(work / "BF2042.exe", work / LAUNCHER)
                assert starts(LAUNCHER), \
                    f"{name}: a copy of the game as the launcher must start"

                shutil.copy2(work / "small.exe", work / LAUNCHER)
                assert not starts(LAUNCHER), \
                    f"{name}: EA's own launcher must not get the DLL"

                service = subprocess.Popen(["wine", work / SERVICE], cwd=work,
                                           env=env)
                try:
                    subprocess.run(["wine", "cmd", "/c", "exit"], env=env,
                                   check=True, timeout=60)
                    assert not starts("BF2042.exe"), \
                        f"{name}: the game must not start with the " \
                        "anti-cheat running"
                finally:
                    subprocess.run(["wine", "taskkill", "/f", "/im", SERVICE],
                                   env=env, capture_output=True, timeout=60)
                    service.wait(timeout=60)
                assert starts("BF2042.exe"), \
                    f"{name}: the game must start once the anti-cheat is gone"
            print("PASS: both shims start the game and its copy, refuse EA's "
                  "launcher, and refuse while the anti-cheat service runs")
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
