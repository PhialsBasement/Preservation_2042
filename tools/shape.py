"""Infer protobuf message shapes from captured bytes.

No .proto files exist for EA's services, so the schema has to be read
back off the wire. This walks a message and reports, per field number,
the wire types seen, how often the field repeats, and a guess at the
value kind (nested message, utf8 text, blob, or number).

Output feeds the hand written descriptors in server/grpc/schema.
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

from server.protobuf.codec import Message, ProtobufError, WireType


def _looks_like_text(raw: bytes) -> bool:
    if not raw:
        return False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return all(ch == "\n" or ch == "\t" or " " <= ch <= "~" for ch in text)


def _looks_like_message(raw: bytes) -> bool:
    if not raw:
        return False
    try:
        parsed = Message.parse(raw)
    except ProtobufError:
        return False
    return bool(parsed.fields) and parsed.to_bytes() == raw


def classify(raw: bytes) -> str:
    """Name the most likely kind for a length delimited value.

    Printable text wins over a nested message reading, since short
    ascii almost always re-parses as plausible protobuf by accident.
    """
    if _looks_like_text(raw):
        return "message" if len(raw) > 96 and _looks_like_message(raw) else "text"
    if _looks_like_message(raw):
        return "message"
    return "blob"


class Shape:
    """Accumulated observations for one message type."""

    def __init__(self):
        self.count = 0
        self.fields = defaultdict(lambda: {
            "kinds": set(), "repeats": 0, "samples": [], "child": None,
        })

    def observe(self, message: Message, depth: int, limit: int):
        self.count += 1
        seen = defaultdict(int)
        for field in message.fields:
            seen[field.number] += 1
            entry = self.fields[field.number]
            if field.wire_type == WireType.LENGTH:
                kind = classify(field.value)
                entry["kinds"].add(kind)
                if kind == "message" and depth < limit:
                    if entry["child"] is None:
                        entry["child"] = Shape()
                    entry["child"].observe(
                        Message.parse(field.value), depth + 1, limit)
                elif kind == "text" and len(entry["samples"]) < 3:
                    text = field.value.decode("utf-8")
                    if len(text) <= 48:
                        entry["samples"].append(text)
            else:
                entry["kinds"].add(WireType(field.wire_type).name.lower())
                if len(entry["samples"]) < 3 and field.wire_type == 0:
                    entry["samples"].append(field.value)
        for number, times in seen.items():
            self.fields[number]["repeats"] = max(
                self.fields[number]["repeats"], times)

    def render(self, indent: int = 0, out=None):
        out = [] if out is None else out
        pad = "  " * indent
        for number in sorted(self.fields):
            entry = self.fields[number]
            kinds = "/".join(sorted(entry["kinds"]))
            mark = " repeated" if entry["repeats"] > 1 else ""
            samples = ""
            if entry["samples"]:
                shown = ", ".join(repr(s) for s in entry["samples"][:3])
                samples = f"  eg {shown}"
            out.append(f"{pad}{number}: {kinds}{mark}{samples}")
            if entry["child"] is not None:
                entry["child"].render(indent + 1, out)
        return out


def shape_of(raw: bytes, depth: int = 6) -> Shape:
    shape = Shape()
    shape.observe(Message.parse(raw), 0, depth)
    return shape


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("service", nargs="?", default="")
    parser.add_argument("--requests", action="store_true")
    parser.add_argument("--depth", type=int, default=6)
    parser.add_argument("--data", default="data")
    args = parser.parse_args()

    name = "grpc_requests.json" if args.requests else "grpc_templates.json"
    raw = json.loads((Path(args.data) / name).read_text())
    for path, hex_body in sorted(raw.items()):
        if args.service and args.service.lower() not in path.lower():
            continue
        body = bytes.fromhex(hex_body)
        print(f"=== {path}  ({len(body)}B) ===")
        if not body:
            print("  (empty)")
            continue
        try:
            for line in shape_of(body, args.depth).render():
                print("  " + line)
        except ProtobufError as error:
            print(f"  unparsed: {error}")


if __name__ == "__main__":
    main()
