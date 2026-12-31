"""Test the login code answers. Requires MinGW and Wine.

--image PATH also checks both places in the unwrapped exe or a
memory dump of the supported build.
"""
import argparse
import os
from pathlib import Path
import struct
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]
SITES = {"Blaze": 0x2A93F70, "gRPC": 0x15E7120}
OPENING = bytes.fromhex("48895c2410")


def at_rva(path, rva, size):
    """Bytes at an address, from an exe or a dump of one."""
    with path.open("rb") as image:
        head = image.read(4096)
        pe, = struct.unpack_from("<I", head, 60)
        count, = struct.unpack_from("<H", head, pe + 6)
        first = pe + 24 + struct.unpack_from("<H", head, pe + 20)[0]
        for i in range(count):
            virtual, start, raw, offset = struct.unpack_from(
                "<IIII", head, first + 40 * i + 8)
            if start <= rva < start + max(virtual, raw):
                image.seek(rva - start + offset)
                return image.read(size)
    raise SystemExit(f"{rva:#x} is outside {path}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path)
    args = parser.parse_args()
    if args.image:
        for name, rva in SITES.items():
            found = at_rva(args.image, rva, len(OPENING))
            assert found == OPENING, f"{name} at {rva:#x}: {found.hex()}"
        print("both places match the image")
    with tempfile.TemporaryDirectory(prefix="bf2042-login-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                        str(DLL / "tests/login_code_unit.c"),
                        "-o", str(work / "login.exe")], check=True)
        env = dict(os.environ, WINEPREFIX=str(work / "wine"),
                   WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "login.exe")], cwd=work,
                           env=env, check=True, timeout=60)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
