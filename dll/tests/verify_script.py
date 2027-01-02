"""Run match scripts against a made up game.

Requires MinGW and Wine, and LuaJIT as built by make -C dll.
"""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    subprocess.run(["make", "-C", str(DLL), "runtime/script_prelude.h"],
                   check=True, stdout=subprocess.DEVNULL)
    with tempfile.TemporaryDirectory(prefix="bf2042-script-test-") as folder:
        work = Path(folder)
        subprocess.run([
            os.environ.get("CC", "x86_64-w64-mingw32-gcc"),
            "-O2", "-Wall", "-Wextra", "-Werror", f"-I{DLL}/luajit/src",
            str(DLL / "tests/script_unit.c"), "-o", str(work / "script.exe"),
            str(DLL / "luajit/src/libluajit.a"), "-lws2_32",
        ], check=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "script.exe")],
                           cwd=work, env=env, check=True, timeout=120)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
