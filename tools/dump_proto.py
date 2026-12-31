"""Recover protobuf schemas from the game's own binary.

The client has to know every message it speaks, and its generated
debug printers leave the evidence behind: a type name followed by a
format string per field, carrying the field's real name and a hint
at its type. Reading those back gives the schema EA never shipped,
with the names their engineers used.

This is the whole surface, every package the binary knows, rather
than the handful of services a capture happened to exercise.
"""
import argparse
import re
from collections import OrderedDict
from pathlib import Path

STRINGS = re.compile(rb"[ -~]{4,}")

# a fully qualified message name, as the debug printer writes it
TYPE_NAME = re.compile(
    r"^(?:protobuf|eadp|client|google|com)\.[A-Za-z0-9_.]+$")

# one field of a message: "%s  fieldName: %s," or "%s  items: ["
FIELD_LINE = re.compile(r"^%s\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")

# how the printer renders each protobuf kind
KINDS = [
    ("[", "repeated"),
    ('"%s"', "string"),
    ("%llu", "uint64"),
    ("%lld", "int64"),
    ("%llx", "fixed64"),
    ("%u", "uint32"),
    ("%d", "int32"),
    ("%f", "float"),
    ("%s", "message"),
]


def kind_of(pattern: str) -> str:
    for marker, name in KINDS:
        if marker in pattern:
            return name
    return "unknown"


def harvest(data: bytes) -> OrderedDict:
    """Walk the binary, grouping field lines under the last type."""
    messages = OrderedDict()
    current = None
    for match in STRINGS.finditer(data):
        try:
            text = match.group().decode("ascii")
        except UnicodeDecodeError:
            continue
        if TYPE_NAME.match(text):
            current = text
            messages.setdefault(current, OrderedDict())
            continue
        field = FIELD_LINE.match(text)
        if field and current:
            name, pattern = field.group(1), field.group(2)
            messages[current].setdefault(name, kind_of(pattern))
    return messages


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binaries", nargs="+")
    parser.add_argument("--out", default="data/proto_schema.txt")
    parser.add_argument("--filter", default="")
    args = parser.parse_args()

    merged = OrderedDict()
    for binary in args.binaries:
        found = harvest(Path(binary).read_bytes())
        for name, fields in found.items():
            merged.setdefault(name, OrderedDict()).update(fields)

    described = {name: fields for name, fields in merged.items() if fields}
    lines = []
    for name in sorted(described):
        lines.append(name)
        for field, kind in described[name].items():
            lines.append(f"    {kind} {field}")
        lines.append("")
    Path(args.out).write_text("\n".join(lines))

    total = sum(len(fields) for fields in described.values())
    print(f"{len(merged)} type names, {len(described)} with fields, "
          f"{total} fields")
    print(f"wrote {args.out}")
    for name in sorted(described):
        if args.filter and args.filter not in name:
            continue
        print(f"  {name}  ({len(described[name])} fields)")


if __name__ == "__main__":
    main()
