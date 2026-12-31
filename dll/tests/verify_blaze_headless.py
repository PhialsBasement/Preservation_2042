"""Test headless shutdown guards on synthetic memory; no game or Wine needed."""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-headless-shutdown-test-") as folder:
        executable = Path(folder) / "blaze_headless"
        subprocess.run([
            os.environ.get("HOST_CC", "cc"), "-std=c11", "-O2",
            "-Wall", "-Wextra", "-Werror",
            str(DLL / "tests/blaze_headless_unit.c"), "-o", str(executable),
        ], check=True)
        subprocess.run([str(executable)], check=True, timeout=10)


if __name__ == "__main__":
    main()
