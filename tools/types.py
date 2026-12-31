"""Enumerate every distinct message type in the archive.

Descriptors have to cover the whole tree, so the work has to be
counted before it can be finished. Each nested message is keyed by
where it sits (collection plus field path), and the field numbers
and wire types seen there are merged across every record.

The output is the list of types still needing a name, longest first,
so the biggest gaps get closed before the rare ones.
"""
import argparse
from collections import defaultdict

from server.content import ContentStore
from server.protobuf.codec import Message, ProtobufError, WireType


class Catalogue:
    """Distinct structures, keyed by their path in the tree."""

    def __init__(self):
        self.types = defaultdict(lambda: {"fields": {}, "count": 0})

    def walk(self, raw: bytes, path: str, depth: int = 0):
        if depth > 24:
            return
        try:
            message = Message.parse(raw)
        except ProtobufError:
            return
        entry = self.types[path]
        entry["count"] += 1
        for field in message.fields:
            kind = _kind_of(field)
            entry["fields"].setdefault(field.number, set()).add(kind)
            if kind == "message":
                self.walk(field.value, f"{path}.{field.number}", depth + 1)

    def rows(self):
        for path, entry in self.types.items():
            yield path, entry["count"], entry["fields"]


def _kind_of(field) -> str:
    if field.wire_type != WireType.LENGTH:
        return WireType(field.wire_type).name.lower()
    raw = field.value
    if not raw:
        return "empty"
    try:
        parsed = Message.parse(raw)
        if parsed.fields and parsed.to_bytes() == raw:
            return "message"
    except ProtobufError:
        pass
    try:
        text = raw.decode("utf-8")
        if all(ch == "\n" or ch == "\t" or " " <= ch <= "~" for ch in text):
            return "text"
    except UnicodeDecodeError:
        pass
    return "bytes"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", default="data/content.bfa")
    parser.add_argument("--collection", default="")
    parser.add_argument("--show", type=int, default=0)
    args = parser.parse_args()

    store = ContentStore()
    store.load(args.archive)
    catalogue = Catalogue()
    for collection in sorted(store.collections):
        if args.collection and args.collection not in collection:
            continue
        for record in store.list(collection):
            catalogue.walk(record.payload, collection)

    rows = sorted(catalogue.rows(), key=lambda row: -row[1])
    total_fields = 0
    for path, count, fields in rows:
        total_fields += len(fields)
    print(f"{len(rows)} distinct message types, "
          f"{total_fields} distinct fields to name\n")
    shown = rows[:args.show] if args.show else rows
    for path, count, fields in shown:
        spec = " ".join(f"{number}:{'/'.join(sorted(kinds))}"
                        for number, kinds in sorted(fields.items()))
        print(f"{count:7}x  {path}")
        print(f"          {spec}")


if __name__ == "__main__":
    main()
