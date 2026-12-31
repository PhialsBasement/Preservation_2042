"""Call EA's live gateway and record what it answers.

Reflection is switched off, so the way to learn the current shape of
a reply is to ask for one. Requests are replayed from a capture and
sent with a gateway session, and the answer is written out for the
same decoding the captures get.

This talks to the real service with the player's own session, so it
is for reading back their own data, nothing else.
"""
import argparse
import uuid
from pathlib import Path

import grpc

from server.grpc.framing import decode_messages, encode_message

TENANCY = "prod_default-prod_default-kingston-common"


def invoke(target: str, method: str, payload: bytes, session: str,
           timeout: float = 20.0) -> bytes:
    """One unary gRPC call, framing handled by hand."""
    channel = grpc.secure_channel(target, grpc.ssl_channel_credentials())
    call = channel.unary_unary(method,
                               request_serializer=lambda x: x,
                               response_deserializer=lambda x: x)
    metadata = [("x-dice-tenancy", TENANCY),
                ("x-gateway-session-id", session),
                ("x-request-id", str(uuid.uuid4()).upper()),
                ("user-agent", "ProtoHttp 2.0/DS 15.1.7.0.4 (Windows)")]
    return call(payload, metadata=metadata, timeout=timeout)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("method")
    parser.add_argument("--target", default="kingston-prod-cgw.ops.dice.se:443")
    parser.add_argument("--session", required=True)
    parser.add_argument("--request", default="",
                        help="hex encoded request body")
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    body = bytes.fromhex(args.request) if args.request else b""
    try:
        reply = invoke(args.target, args.method, encode_message(body),
                       args.session)
    except grpc.RpcError as error:
        print(f"{error.code().name}: {error.details()!r}")
        for key, value in (error.trailing_metadata() or ()):
            print(f"   {key}: {value}")
        return

    payload = b""
    for _compressed, message in decode_messages(reply):
        payload = message
        break
    print(f"{len(payload)}B reply")
    if args.out:
        Path(args.out).write_bytes(payload)
        print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
