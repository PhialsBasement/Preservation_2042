"""Copy a range of the running game's memory to a file.

Denuvo decrypts the code only in the process, so the readable copy
of the game's parsers exists just once, at runtime. Pulling a window
of it to disk gives a decompiler something real to work on, at a
size worth analysing rather than the whole packed image.
"""
import argparse
import re
from pathlib import Path

from .repl import send

LINE = re.compile(r"^([0-9A-Fa-f]{8,16}):((?:\s+[0-9A-Fa-f]{2})+)", re.M)


def fetch(start: int, length: int, chunk: int = 0x800) -> bytes:
    """Read a range in chunks, keeping the bytes in address order."""
    out = bytearray()
    at = start
    while at < start + length:
        want = min(chunk, start + length - at)
        text = send(f"dis {at:X} {want}", timeout=30.0)
        found = {}
        for match in LINE.finditer(text):
            address = int(match.group(1), 16)
            data = bytes.fromhex(match.group(2).replace(" ", ""))
            found[address] = data
        if not found:
            raise SystemExit(f"no bytes returned at 0x{at:x}")
        for address in sorted(found):
            if address < at:
                continue
            gap = address - (start + len(out))
            if gap > 0:
                out += b"\x00" * gap
            out += found[address]
        at = start + len(out)
    return bytes(out[:length])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("start")
    parser.add_argument("length")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    start = int(args.start, 16)
    length = int(args.length, 16)
    data = fetch(start, length)
    Path(args.out).write_bytes(data)
    print(f"wrote {len(data)} bytes from 0x{start:x} to {args.out}")


if __name__ == "__main__":
    main()
