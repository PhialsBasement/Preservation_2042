"""Verify the minimal dinput8.dll shim in an isolated Wine prefix."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]
MINIMAL_DLL = DLL / "minimal" / "dinput8.dll"


def main():
    assert MINIMAL_DLL.exists(), f"missing {MINIMAL_DLL}; run `make -C dll minimal` first"
    cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
    with tempfile.TemporaryDirectory(prefix="bf2042-dinput8-min-") as folder:
        work = Path(folder)
        shutil.copy2(MINIMAL_DLL, work / "dinput8.dll")
        host_exe = work / "dinput8_minimal_unit.exe"
        subprocess.run(
            [cc, "-O2", "-Wall", "-Wextra", "-Werror",
             str(DLL / "tests" / "dinput8_minimal_unit.c"),
             "-o", str(host_exe)],
            check=True,
        )
        env = {k: v for k, v in os.environ.items() if not k.startswith("BF2042_")}
        env.update(
            WINEPREFIX=str(work / "wine"),
            WINEDEBUG="-all",
            WINEDLLOVERRIDES="dinput8=n,b",
        )
        try:
            result = subprocess.run(
                ["wine", str(host_exe)],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
            )
            assert result.returncode == 0, (
                f"exit {result.returncode}: {result.stdout}{result.stderr}"
            )
            print("PASS: exports present, launch call skipped")
        finally:
            env = {"WINEPREFIX": str(work / "wine"), "WINEDEBUG": "-all"}
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
