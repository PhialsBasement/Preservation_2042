"""Test which CPUs a server is given. Requires MinGW and Wine."""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-cores-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                        str(DLL / "tests/cores_unit.c"),
                        "-o", str(work / "cores.exe")], check=True)
        env = dict(os.environ, WINEPREFIX=str(work / "wine"),
                   WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "cores.exe")], cwd=work,
                           env=env, check=True, timeout=60)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
