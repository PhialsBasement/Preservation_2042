"""Check every captured gRPC message against its descriptor.

A message passes when it decodes into named fields at every depth
and re-encodes to the bytes that were captured. That makes an
overlooked field a failure rather than something a handler can quietly
skip, which is how fields previously got dismissed as unimportant.
"""
import argparse
from collections import Counter

from server.content.codec import Node, UnknownRecord, decode, encode
from server.grpc.schema.wire import WIRE
from server.protobuf.codec import ProtobufError

from .exchanges import by_method
from .generate_wire import root_of


def walk_names(node: Node, unnamed: Counter, total: Counter):
    for entry in node.entries:
        total[node.path] += 1
        if entry.name.startswith("f") and entry.name[1:].isdigit():
            unnamed[f"{node.path}:{entry.number}"] += 1
        if isinstance(entry.value, Node):
            walk_names(entry.value, unnamed, total)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("captures", nargs="+")
    parser.add_argument("--show", type=int, default=12)
    args = parser.parse_args()

    passed = failed = 0
    unnamed = Counter()
    total = Counter()
    broken = []
    for capture in args.captures:
        for method, exchanges in by_method(capture).items():
            for index, exchange in enumerate(exchanges):
                for kind, raw in (("req", exchange.request),
                                  ("res", exchange.response)):
                    if not raw:
                        continue
                    path = root_of(kind, method)
                    try:
                        node = decode(path, raw, WIRE)
                    except (UnknownRecord, ProtobufError) as error:
                        failed += 1
                        broken.append(f"{path} call{index}: {error}")
                        continue
                    if encode(node) == raw:
                        passed += 1
                    else:
                        failed += 1
                        broken.append(f"{path} call{index}: bytes differ")
                    walk_names(node, unnamed, total)

    fields = sum(total.values())
    missing = sum(unnamed.values())
    print(f"{passed} messages decode and re-encode exactly, {failed} failed")
    print(f"{fields} field instances, {fields - missing} named "
          f"({100 * (fields - missing) // max(fields, 1)}%)")
    for line in broken[:args.show]:
        print("  " + line)
    if unnamed:
        print(f"\n{len(unnamed)} unnamed positions, most used first:")
        for key, count in unnamed.most_common(args.show):
            print(f"  {count:7}x  {key}")


if __name__ == "__main__":
    main()
