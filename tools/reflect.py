"""Ask a live gRPC server to describe itself.

Server reflection returns real FileDescriptorProto bytes: every
message, field, number and label, as the service was compiled. That
is the schema the game binary only partly reveals, so when a server
answers this it settles the guesswork outright.

Requests and responses are built with our own protobuf codec, since
the reflection messages are small and hand writing them avoids a
generated stub.
"""
import argparse

import grpc

from server.protobuf.codec import Message, ProtobufError

LIST_SERVICES = 7
FILE_BY_SYMBOL = 4

RESPONSE_FILES = 4
RESPONSE_SERVICES = 6
RESPONSE_ERROR = 7

METHOD = "/grpc.reflection.v1alpha.ServerReflection/ServerReflectionInfo"
METHOD_V1 = "/grpc.reflection.v1.ServerReflection/ServerReflectionInfo"


def request(field: int, value: str = "") -> bytes:
    message = Message()
    message.set(field, value.encode("utf-8"))
    return message.to_bytes()


def call(channel, payloads, method: str):
    """One bidirectional reflection exchange."""
    stream = channel.stream_stream(method,
                                   request_serializer=lambda x: x,
                                   response_deserializer=lambda x: x)
    return list(stream(iter(payloads), timeout=25))


def services_of(raw: bytes):
    reply = Message.parse(raw)
    listing = reply.first(RESPONSE_SERVICES)
    names = []
    if isinstance(listing, bytes):
        for entry in Message.parse(listing).get(1):
            if isinstance(entry, bytes):
                names.append(Message.parse(entry).text(1))
    error = reply.first(RESPONSE_ERROR)
    if isinstance(error, bytes):
        detail = Message.parse(error)
        names.append(f"(error {detail.first(1)}: {detail.text(2)})")
    return names


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("--symbol", default="")
    parser.add_argument("--plaintext", action="store_true")
    args = parser.parse_args()

    credentials = grpc.ssl_channel_credentials()
    for method in (METHOD, METHOD_V1):
        channel = (grpc.insecure_channel(args.target) if args.plaintext
                   else grpc.secure_channel(args.target, credentials))
        payload = (request(FILE_BY_SYMBOL, args.symbol) if args.symbol
                   else request(LIST_SERVICES))
        print(f"== {method}")
        try:
            replies = call(channel, [payload], method)
        except grpc.RpcError as error:
            print(f"   {error.code().name}: {error.details()}")
            continue
        except ProtobufError as error:
            print(f"   malformed reply: {error}")
            continue
        for raw in replies:
            for name in services_of(raw):
                print(f"   {name}")
            if not services_of(raw):
                print(f"   {len(raw)}B reply")


if __name__ == "__main__":
    main()
