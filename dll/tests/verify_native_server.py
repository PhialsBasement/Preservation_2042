"""Test the client-free server start; no game launch or installation.

Pass --image with the unpacked PE to check every routine and table
entry the patch relies on. Requires MinGW and Wine.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def verify_image(image):
    import pefile

    pe = pefile.PE(str(image), fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    source = (DLL / "shim/native_server.inc").read_text()
    names = {n: int(v, 16) for n, v in
             re.findall(r"#define (NS_\w+)\s+(0x[0-9a-f]+)", source)}

    def value(text):
        return sum(names[p.strip()] if p.strip() in names
                   else int(p, 16) for p in text.split("+"))

    sites = re.search(r"NS_SITES\[\] = \{(.*?)\n\};", source, re.S).group(1)
    sites = re.findall(r"\{ (\w+),\s*\{([^}]+)\} \}", sites)
    table = re.search(r"NS_TABLE\[\] = \{(.*?)\n\};", source, re.S).group(1)
    table = re.findall(r"\{ ([^,{}]+),\s*(\w+) \}", table)
    assert len(sites) == 8 and len(table) == 10
    for name, text in sites:
        want = bytes(int(x, 16) for x in text.split(","))
        assert pe.get_data(names[name], 8) == want, f"code at {name}"
    for slot, target in table:
        got = int.from_bytes(pe.get_data(value(slot), 8), "little")
        assert got == base + value(target), f"table entry {slot}"
    print("Supported PE: 8 routines and 10 table entries match", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path)
    args = parser.parse_args()
    if args.image:
        verify_image(args.image)
    with tempfile.TemporaryDirectory(prefix="bf2042-native-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                        str(DLL / "tests/native_server_unit.c"),
                        "-o", str(work / "native.exe")], check=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "native.exe")], cwd=work,
                           env=env, check=True, timeout=90)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
