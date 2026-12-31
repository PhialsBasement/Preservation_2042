"""Validate headless startup patches; no game launch or installation.

Pass --image with the supported unpacked PE to verify original instructions
and execute its window initializer/creator in an isolated synthetic host.
Requires MinGW/Wine; image validation additionally needs pefile/capstone.
"""
import argparse
import os
from pathlib import Path
import re
import subprocess
import tempfile

DLL = Path(__file__).resolve().parents[1]


def verify_image(image, work):
    import capstone
    import pefile

    pe = pefile.PE(str(image), fast_load=True)
    base = pe.OPTIONAL_HEADER.ImageBase
    source = (DLL / "shim/headless.inc").read_text()
    entries = re.findall(
        r"\{\s*(0x[0-9a-f]+),\s*(\d+),\s*\{([^}]+)\},\s*\{([^}]+)\}\s*\}", source)
    assert len(entries) == 10
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)
    md.detail = True
    for rva_text, length_text, original_text, replacement_text in entries:
        rva, length = int(rva_text, 16), int(length_text)
        original = bytes(int(x, 16) for x in re.findall(r"0x[0-9a-f]+", original_text))
        replacement = bytes(int(x, 16) for x in re.findall(r"0x[0-9a-f]+", replacement_text))
        assert len(original) == len(replacement) == length
        assert pe.get_data(rva, length) == original, f"unsupported image: {rva_text}"
        if rva == 0x35ee04:
            ins = list(md.disasm(replacement, base + rva))
            assert len(ins) == 2 and ins[0].mnemonic == "mov" and ins[1].mnemonic == "jmp"
            assert ins[0].address + ins[0].size + ins[0].operands[1].mem.disp == base + 0x5D65140
            assert ins[1].operands[0].imm == base + 0x35EEAF
        elif rva == 0x259E5E2:
            ins = next(md.disasm(replacement, base + rva))
            assert ins.mnemonic == "jmp" and ins.operands[0].imm == base + 0x259E6E0
    unit = (DLL / "tests/headless_unit.c").read_text()
    block = re.search(r"settings_code\[\] = \{([^}]+)\}", unit).group(1)
    settings = bytes(int(x, 16) for x in re.findall(r"0x[0-9a-f]+", block))
    assert pe.get_data(0x35EDC5, len(settings)) == settings
    fixture = work / "window.bin"
    fixture.write_bytes(pe.get_data(0x806870, 0x11B) + pe.get_data(0x8061A0, 0x29))
    print("Supported PE: all ten original sites, settings fixture and jump targets verified", flush=True)
    return fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="bf2042-headless-test-") as folder:
        work = Path(folder)
        fixture = verify_image(args.image, work) if args.image else None
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        for sources, output, flags in (
            ([DLL / "dllmain.c", DLL / "dinput8.def"], "dinput8.dll", ["-shared", "-static-libgcc"]),
            ([DLL / "tests/headless_unit.c"], "headless.exe", []),
        ):
            subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                            *(str(p) for p in sources), "-o", str(work / output), *flags], check=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "headless.exe"),
                            *([str(fixture)] if fixture else [])],
                           cwd=work, env=env, check=True, timeout=90)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
