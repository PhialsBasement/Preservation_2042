"""Test that a server's end gets a reason. Requires MinGW and Wine."""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-exit-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function", "-Wno-unused-variable",
                        str(DLL / "tests/exit_reason_unit.c"),
                        "-lws2_32", "-o", str(work / "exit.exe")], check=True)
        env = dict(os.environ, WINEPREFIX=str(work / "wine"),
                   WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "exit.exe")], cwd=work,
                           env=env, check=True, timeout=60)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
