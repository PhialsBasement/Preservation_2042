"""Merge the shape of every record in each content collection.

Shapes are inferred across all records at once, so a field that only
some records carry still shows up. That is what the descriptors need
in order to parse the whole archive rather than the first example.
"""
import argparse

from server.content import ContentStore
from server.protobuf.codec import ProtobufError

from .shape import Shape


def survey(store: ContentStore, collection: str, depth: int, limit: int):
    shape = Shape()
    seen = 0
    for record in store.list(collection):
        if limit and seen >= limit:
            break
        try:
            shape.observe(record.message(), 0, depth)
        except ProtobufError:
            continue
        seen += 1
    return shape, seen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("collection", nargs="?", default="")
    parser.add_argument("--archive", default="data/content.bfa")
    parser.add_argument("--depth", type=int, default=4)
    parser.add_argument("--limit", type=int, default=0,
                        help="records per collection, 0 for all")
    args = parser.parse_args()

    store = ContentStore()
    store.load(args.archive)
    for collection in sorted(store.collections):
        if args.collection and args.collection not in collection:
            continue
        shape, seen = survey(store, collection, args.depth, args.limit)
        print(f"=== {collection} ({seen} records) ===")
        for line in shape.render():
            print("  " + line)


if __name__ == "__main__":
    main()
