"""Test the room physics has for threads. Requires MinGW and Wine.

Pass --image with the unpacked PE to check its code as well.
"""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]
CODE = {0x123CAF0: "b840100400c3", 0xB10BCA2: "41b810000000"}


def verify_image(image):
    import pefile

    pe = pefile.PE(str(image), fast_load=True)
    for rva, code in CODE.items():
        found = pe.get_data(rva, len(code) // 2).hex()
        assert found == code, f"{rva:x} holds {found}, expected {code}"
    print("the image has both places")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--image", type=Path)
    args = parser.parse_args()
    if args.image:
        verify_image(args.image)
    with tempfile.TemporaryDirectory(prefix="bf2042-slots-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                        "-Wno-unused-function",
                        str(DLL / "tests/thread_slots_unit.c"),
                        "-o", str(work / "slots.exe")], check=True)
        env = dict(os.environ, WINEPREFIX=str(work / "wine"),
                   WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "slots.exe")], cwd=work,
                           env=env, check=True, timeout=60)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
