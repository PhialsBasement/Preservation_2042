"""Dump a running process's mapped image to a flat file.

The game ships encrypted and only decrypts itself in memory, so the
copy worth analysing is the live one. Reading it straight out of
/proc keeps the original addresses: the dump is written at its own
base, so an address seen in the process is the same address in a
decompiler.

Unmapped holes inside the range are written as zeroes rather than
skipped, which keeps every later address aligned.
"""
import argparse
from pathlib import Path

CHUNK = 1 << 22


def regions(pid: int, low: int, high: int):
    """Readable mappings that fall inside the range."""
    found = []
    for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
        span, perms = line.split()[0], line.split()[1]
        start, end = (int(part, 16) for part in span.split("-"))
        if perms[0] != "r" or end <= low or start >= high:
            continue
        found.append((max(start, low), min(end, high)))
    return found


def dump(pid: int, low: int, high: int, out: Path) -> int:
    written = 0
    with open(f"/proc/{pid}/mem", "rb", 0) as source, open(out, "wb") as sink:
        for start, end in regions(pid, low, high):
            sink.seek(start - low)
            source.seek(start)
            remaining = end - start
            while remaining > 0:
                want = min(CHUNK, remaining)
                try:
                    data = source.read(want)
                except OSError:
                    break
                if not data:
                    break
                sink.write(data)
                written += len(data)
                remaining -= len(data)
        sink.truncate(high - low)
    return written


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("pid", type=int)
    parser.add_argument("--base", default="140000000")
    parser.add_argument("--end", default="152814000")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    low = int(args.base, 16)
    high = int(args.end, 16)
    written = dump(args.pid, low, high, Path(args.out))
    print(f"base 0x{low:x} size 0x{high - low:x}, {written} bytes read")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
