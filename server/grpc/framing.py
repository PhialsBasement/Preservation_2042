"""gRPC length prefixed message framing.

Each message on a gRPC stream is a compression flag byte followed by
a four byte big endian length and that many bytes of protobuf. A
single HTTP/2 DATA stream can carry several.

The flag is load bearing. When it is set the payload is compressed
per the grpc-encoding header, and handing those bytes straight to a
protobuf parser yields nothing but invalid wire types. Battlefield
2042 negotiated identity encoding, but EA's services do send gzip,
so inbound messages are decompressed here.
"""
import gzip
import struct
import zlib

PREFIX_SIZE = 5

COMPRESSION_NONE = 0
COMPRESSION_SET = 1

STATUS_OK = "0"

IDENTITY = "identity"
GZIP = "gzip"


class GrpcError(ValueError):
    """Raised when a gRPC frame is malformed."""


def decompress(payload: bytes) -> bytes:
    """Inflate a compressed payload, tolerating header variations."""
    for attempt in (gzip.decompress,
                    zlib.decompress,
                    lambda raw: zlib.decompress(raw, -zlib.MAX_WBITS)):
        try:
            return attempt(payload)
        except Exception:
            continue
    raise GrpcError("could not decompress gRPC payload")


def encode_message(payload: bytes, encoding: str = IDENTITY) -> bytes:
    """Frame one message, compressing when an encoding is requested."""
    if encoding and encoding != IDENTITY:
        if encoding != GZIP:
            raise GrpcError(f"unsupported grpc-encoding {encoding}")
        payload = gzip.compress(payload)
        flag = COMPRESSION_SET
    else:
        flag = COMPRESSION_NONE
    return struct.pack(">BI", flag, len(payload)) + payload


def decode_messages(buf):
    """Yield (was_compressed, plaintext payload) for each message."""
    pos = 0
    while pos + PREFIX_SIZE <= len(buf):
        flag, length = struct.unpack_from(">BI", buf, pos)
        pos += PREFIX_SIZE
        if pos + length > len(buf):
            raise GrpcError("truncated gRPC message")
        payload = bytes(buf[pos:pos + length])
        pos += length
        if flag == COMPRESSION_SET:
            payload = decompress(payload)
        yield bool(flag), payload


def response_headers(content_type: str = "application/grpc") -> list:
    return [
        (":status", "200"),
        ("content-type", content_type),
    ]


def response_trailers(status: str = STATUS_OK, message: str = "") -> list:
    trailers = [("grpc-status", status)]
    if message:
        trailers.append(("grpc-message", message))
    return trailers
