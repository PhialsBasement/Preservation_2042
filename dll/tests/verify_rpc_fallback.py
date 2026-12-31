"""Compile and run isolated native RPC fallback tests; never opens the game."""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-rpc-fallback-test-") as folder:
        work = Path(folder)
        executable = work / "rpc_fallback.exe"
        subprocess.run([
            os.environ.get("CC", "x86_64-w64-mingw32-gcc"),
            "-O2", "-Wall", "-Wextra", "-Werror",
            str(DLL / "tests/rpc_fallback_unit.c"), "-o", str(executable),
        ], check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(executable)], cwd=work, env=env,
                           check=True, timeout=90)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
