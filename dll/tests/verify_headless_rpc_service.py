"""Check headless native Rank service construction without the game."""
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-headless-rpc-service-") as folder:
        executable = Path(folder) / "headless_rpc_service"
        subprocess.run([
            os.environ.get("HOST_CC", "cc"), "-std=c11", "-O2",
            "-Wall", "-Wextra", "-Werror",
            str(DLL / "tests/headless_rpc_service_unit.c"), "-o", str(executable),
        ], check=True)
        subprocess.run([str(executable)], check=True, timeout=10)


if __name__ == "__main__":
    main()
