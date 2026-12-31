"""Check the Arena files, find a setting, or read a captured one.

Arenas are text files in data/arena, and the backend encodes them
as a match starts. To change one, edit it. The format is described
in server/content/arena.py.

    python3 -m tools.build_arena                 check every file
    python3 -m tools.build_arena --find squad    settings by name
    python3 -m tools.build_arena --decode HEX    captured bytes
"""
import argparse

from server.content import arena


def check() -> int:
    """Every file, and how many of them are broken."""
    broken = 0
    for path in sorted(arena.ARENAS.glob("*.txt")):
        try:
            print(f"ok    {path.name}, {len(arena.load(path))} bytes")
        except arena.ArenaError as error:
            broken += 1
            print(f"WRONG {error}")
    return broken


def main():
    parser = argparse.ArgumentParser(description="Work with match Arenas")
    parser.add_argument("--find", metavar="WORD",
                        help="list the settings with this in their name")
    parser.add_argument("--decode", metavar="HEX",
                        help="print a captured Arena as text")
    args = parser.parse_args()
    if args.find:
        for known in arena.definitions().values():
            if args.find.lower() in known.name.lower():
                print(f"{known.ident:#010x}  {known.kind:<13}  {known.name}")
    elif args.decode:
        try:
            print(arena.decode(bytes.fromhex(args.decode)), end="")
        except ValueError as error:
            parser.error(str(error))
    elif check():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
