"""Check that every record decodes through named fields and back.

This is the test that says whether content is understood or merely
stored. A record passes when it decodes into Nodes, every field
reaches a descriptor, and re-encoding reproduces the original bytes.

Fields still carrying a positional name are counted separately and
listed, since those are the ones left to identify.
"""
import argparse
from collections import Counter

from server.content import ContentStore
from server.content.codec import UnknownRecord, decode, encode
from server.content.codec import Node
from server.protobuf.codec import ProtobufError


def walk_names(node: Node, counts: Counter, unnamed: Counter):
    for entry in node.entries:
        counts[node.path] += 1
        if entry.name.startswith("f") and entry.name[1:].isdigit():
            unnamed[f"{node.path}:{entry.number}"] += 1
        if isinstance(entry.value, Node):
            walk_names(entry.value, counts, unnamed)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", default="data/content.bfa")
    parser.add_argument("--show", type=int, default=12)
    args = parser.parse_args()

    store = ContentStore()
    store.load(args.archive)
    total = exact = failed = 0
    counts = Counter()
    unnamed = Counter()
    broken = []
    for collection in sorted(store.collections):
        for record in store.list(collection):
            total += 1
            try:
                node = decode(collection, record.payload)
            except (UnknownRecord, ProtobufError) as error:
                failed += 1
                broken.append(f"{collection}/{record.identifier}: {error}")
                continue
            if encode(node) == record.payload:
                exact += 1
            else:
                broken.append(f"{collection}/{record.identifier}: bytes differ")
            walk_names(node, counts, unnamed)

    fields = sum(counts.values())
    missing = sum(unnamed.values())
    print(f"{exact}/{total} records decode and re-encode exactly, "
          f"{failed} unparsed")
    print(f"{fields} field instances decoded, {fields - missing} named "
          f"({100 * (fields - missing) // max(fields, 1)}%)")
    if broken:
        print(f"\n{len(broken)} problem records:")
        for line in broken[:args.show]:
            print("  " + line)
    if unnamed:
        print(f"\n{len(unnamed)} field positions still unnamed, "
              f"most used first:")
        for key, count in unnamed.most_common(args.show):
            print(f"  {count:7}x  {key}")


if __name__ == "__main__":
    main()
