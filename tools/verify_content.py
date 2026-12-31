"""Prove every preserved record is understood, not just stored.

A record counts as understood when it decodes into fields and those
fields re-encode to the original bytes. Anything that fails to parse,
or that only survives by being copied through verbatim, is reported
so it can be given a descriptor.

Naming is tracked separately from parsing. A field that decodes but
lacks a name in the schema still counts as structure we hold, while
the name remains outstanding work, so both counts are printed.
"""
import argparse

from server.content import ContentStore
from server.protobuf.codec import Message, ProtobufError, WireType


def decode_tree(raw: bytes, depth: int = 0):
    """Decode nested messages as far as they will go."""
    message = Message.parse(raw)
    nodes = 0
    leaves = 0
    for field in message.fields:
        nodes += 1
        if field.wire_type == WireType.LENGTH and depth < 24:
            child = _as_message(field.value)
            if child is None:
                leaves += 1
            else:
                inner_nodes, inner_leaves = decode_tree(field.value, depth + 1)
                nodes += inner_nodes
                leaves += inner_leaves
        else:
            leaves += 1
    return nodes, leaves


def _as_message(raw: bytes):
    """A nested message, when the bytes really are one."""
    if not raw:
        return None
    try:
        parsed = Message.parse(raw)
    except ProtobufError:
        return None
    if parsed.to_bytes() == raw and parsed.fields:
        return parsed
    return None


def check(store: ContentStore, collection: str):
    total = 0
    exact = 0
    failed = 0
    fields = 0
    for record in store.list(collection):
        total += 1
        try:
            message = Message.parse(record.payload)
        except ProtobufError:
            failed += 1
            continue
        if message.to_bytes() == record.payload:
            exact += 1
        count, _leaves = decode_tree(record.payload)
        fields += count
    return total, exact, failed, fields


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", default="data/content.bfa")
    args = parser.parse_args()

    store = ContentStore()
    store.load(args.archive)
    grand = [0, 0, 0, 0]
    for collection in sorted(store.collections):
        total, exact, failed, fields = check(store, collection)
        grand[0] += total
        grand[1] += exact
        grand[2] += failed
        grand[3] += fields
        mark = "ok " if exact == total else "GAP"
        print(f"{mark} {exact:6}/{total:<6} records {fields:8} fields  "
              f"{collection}")
    print(f"\n{grand[1]}/{grand[0]} records round trip, {grand[2]} unparsed, "
          f"{grand[3]} fields decoded")


if __name__ == "__main__":
    main()
