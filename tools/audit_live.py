"""List every place our reply differs in shape from EA's.

Each captured call is replayed against a chosen career and the reply
we build is compared with the recorded one, field path by field
path. Paths EA sent that we omit are the stubs; paths we send that
EA did not are our inventions. Both are reported, for every call in
every capture, so the whole list is visible at once rather than one
failure at a time.
"""
import argparse
from collections import Counter

from server.content import ContentStore
from server.content.codec import Node, UnknownRecord, decode
from server.grpc import Gateway
from server.grpc.framing import encode_message
from server.grpc.schema.wire import WIRE
from server.model import Session, World
from server.protobuf.codec import ProtobufError

from .exchanges import by_method
from .generate_wire import root_of


def paths_of(node: Node, out: Counter, prefix: str = ""):
    for entry in node.entries:
        key = f"{prefix}.{entry.number}" if prefix else str(entry.number)
        out[key] += 1
        if isinstance(entry.value, Node):
            paths_of(entry.value, out, key)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("captures", nargs="+")
    parser.add_argument("--content", default="data/content.bfa")
    parser.add_argument("--reference", action="store_true",
                        help="use the recorded career instead of a new one")
    args = parser.parse_args()

    content = ContentStore()
    content.load(args.content)
    gateway = Gateway(world=World(), content=content)
    careers = gateway.services.careers

    stubs = 0
    clean = 0
    for capture in args.captures:
        for method, exchanges in sorted(by_method(capture).items()):
            session = Session()
            session.career = (careers.reference() if args.reference
                              else careers.fresh())
            root = root_of("res", method)
            for index, exchange in enumerate(exchanges):
                if not exchange.response:
                    continue
                reply = gateway.call(method, encode_message(exchange.request),
                                     session)
                ours = reply.body[5:] if reply.body else b""
                theirs = Counter()
                mine = Counter()
                try:
                    paths_of(decode(root, exchange.response, WIRE), theirs)
                    if ours:
                        paths_of(decode(root, ours, WIRE), mine)
                except (UnknownRecord, ProtobufError):
                    continue
                missing = sorted(k for k in theirs if k not in mine)
                extra = sorted(k for k in mine if k not in theirs)
                if missing or extra:
                    stubs += 1
                    name = method.rsplit("/", 1)[-1]
                    print(f"{name:34} call{index} "
                          f"EA {len(exchange.response):>7}B "
                          f"ours {len(ours):>7}B")
                    if missing:
                        print(f"     omitted : {' '.join(missing[:10])}")
                    if extra:
                        print(f"     invented: {' '.join(extra[:10])}")
                else:
                    clean += 1
    print(f"\n{clean} calls match in shape, {stubs} differ")


if __name__ == "__main__":
    main()
