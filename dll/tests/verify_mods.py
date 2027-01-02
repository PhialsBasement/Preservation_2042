"""Verify the Mods folder of dinput8.dll in an isolated Wine prefix.

    python3 dll/tests/verify_mods.py [WINE]
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

DLL = Path(__file__).resolve().parents[1]
CC = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
REPLACED = r"Data\Win32\cas_01.cas"
UNTOUCHED = r"Data\Win32\cas_02.cas"
ONLY_IN_MODS = r"Data\Win32\cas_03.cas"
NOWHERE = r"Data\Win32\cas_04.cas"
RVA_TABLE_SIGNED = 0x2ed6233
SETNS_DIL = bytes.fromhex("400f99c7")   # the game's own code
ACCEPT = "40b70190"                     # mov dil,1; nop
RVA_KEY_LOAD = 0x2ecccf7
RVA_KEY = 0x2f00000                     # anywhere in the test program
KEY = bytes(range(0x10, 0x20))
LOAD_KEY = b"\x48\x8d\x0d" + struct.pack(     # lea rcx,[key]
    "<i", RVA_KEY - (RVA_KEY_LOAD + 7))


def plant(host, code, rva=RVA_TABLE_SIGNED):
    """Give the test program the game's bytes where the DLL looks."""
    raw = bytearray(host.read_bytes())
    pe = struct.unpack_from("<I", raw, 0x3c)[0]
    sections, = struct.unpack_from("<H", raw, pe + 6)
    table = pe + 24 + struct.unpack_from("<H", raw, pe + 20)[0]
    for at in range(table, table + 40 * sections, 40):
        size, start, stored, offset = struct.unpack_from("<4I", raw, at + 8)
        spot = rva - start
        if 0 <= spot < stored:
            raw[offset + spot:offset + spot + len(code)] = code
            host.write_bytes(raw)
            return
    raise SystemExit("the test program does not reach the check")


def main():
    wine = sys.argv[1] if len(sys.argv) > 1 else "wine"
    with tempfile.TemporaryDirectory(prefix="bf2042-mods-") as folder:
        work = Path(folder)
        shutil.copy2(DLL / "dinput8.dll", work)
        for name, text in {"Data/Win32/cas_01.cas": "original",
                           "Data/Win32/cas_02.cas": "original",
                           "Mods/Data/Win32/cas_01.cas": "modded",
                           "Mods/Data/Win32/cas_03.cas": "new"}.items():
            (work / name).parent.mkdir(parents=True, exist_ok=True)
            (work / name).write_text(text)
        subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", "-o",
                        work / "host.exe", DLL / "tests/mods_unit.c",
                        "-ldinput8"], check=True)
        subprocess.run([CC, "-O2", "-Wall", "-Wextra", "-Werror", "-municode",
                        "-o", work / "find_ex.exe",
                        DLL / "tests/mods_find_ex_unit.c"], check=True)
        host = work / "host.exe"
        plant(host, SETNS_DIL)
        plant(host, LOAD_KEY, RVA_KEY_LOAD)
        plant(host, KEY, RVA_KEY)
        shutil.copy2(host, work / "other.exe")
        plant(work / "other.exe", bytes(4))
        plant(work / "other.exe", bytes(7), RVA_KEY_LOAD)
        saved_key = work / "bf2042_initfs.key"
        base = {k: v for k, v in os.environ.items()
                if not k.startswith("BF2042_")}
        base.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all",
                    WINEDLLOVERRIDES="dinput8=n,b")

        def run(mods, *words, program="host.exe"):
            done = subprocess.run([wine, work / program, *words], cwd=work,
                                  env=base | {"BF2042_MODS": mods}, text=True,
                                  capture_output=True, timeout=120)
            assert done.returncode == 0, done.stderr
            return done.stdout.split("\n")[:-1]

        try:
            assert run("0", REPLACED) == ["original"], "off must change nothing"
            assert not saved_key.exists(), "off must save nothing"
            assert run("1", REPLACED, program="other.exe") == ["original"]
            assert not saved_key.exists(), "an unknown version has no key"
            assert run("1", REPLACED, UNTOUCHED) == ["modded", "original"]
            assert saved_key.read_text() == KEY.hex()
            assert run("1", "threads", REPLACED) == ["wrong 0 of 8000"]
            other = run("1", REPLACED, program="other.exe")
            assert other == ["original"], \
                f"an unknown game version must be left alone: {other}"
            run("1", "write", REPLACED)
            assert (work / "Mods/Data/Win32/cas_01.cas").read_text() == \
                "modded", "a write must not reach the mod"
            assert run("1", ONLY_IN_MODS) == ["new"]
            assert run("1", "exists", ONLY_IN_MODS) == ["1 1"]
            assert run("1", "exists", NOWHERE) == ["0 0"]
            assert run("0", "exists", ONLY_IN_MODS) == ["0 0"]
            # "new" and "modded" are 3 and 6 letters, "original" is 8
            assert run("1", "find", ONLY_IN_MODS) == ["1 found, last 3 bytes"]
            assert run("1", "find", REPLACED) == ["1 found, last 6 bytes"]
            assert run("1", "find", UNTOUCHED) == ["1 found, last 8 bytes"]
            assert run("1", "find", NOWHERE) == ["0 found, last 0 bytes"]
            assert run("0", "find", ONLY_IN_MODS) == ["0 found, last 0 bytes"]
            assert run("1", "find", r"Data\Win32\*.cas")[0].startswith("2 ")

            def find_as_windows_10(path):
                folder, name = path.rsplit("\\", 1)
                return run("0", folder, name, program="find_ex.exe")

            assert find_as_windows_10(REPLACED) == ["1 found, first 6 bytes"]
            assert find_as_windows_10(UNTOUCHED) == ["1 found, first 8 bytes"]
            assert find_as_windows_10(ONLY_IN_MODS) == \
                ["1 found, first 3 bytes"]
            assert find_as_windows_10(NOWHERE) == ["0 found, first 0 bytes"]
            assert run("0", "check") == [SETNS_DIL.hex()]
            assert run("1", "check") == [ACCEPT]
            print("PASS: off by default, serves replaced and new files to open, ask after "
                  "and find, "
                  "accepts changed tables, holds under 16 threads, never "
                  "redirects a write, saves the initfs key, leaves other "
                  "versions alone")
        finally:
            subprocess.run([str(Path(wine).with_name("wineserver"))
                            if "/" in wine else "wineserver", "-k"],
                           env=base, check=False)


if __name__ == "__main__":
    main()
