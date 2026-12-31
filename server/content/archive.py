"""A small record archive for preserved game content.

The quest, blueprint and storefront records were authored by the
game's designers and cannot be invented, so they are preserved. What
matters is that they are preserved as records rather than as one
response per endpoint: each is addressable by collection and id, can
be listed, replaced or removed, and the reply that carries it is
assembled per request.

Layout is deliberately plain so the file stays inspectable:

    magic  "BFA1"
    count  u32
    then per record
        u16 collection length, collection bytes
        u16 id length, id bytes
        u32 payload length, payload bytes
"""
import struct
from pathlib import Path

MAGIC = b"BFA1"


class ArchiveError(ValueError):
    """Raised when an archive cannot be read."""


def write_archive(path, records) -> int:
    """Write (collection, id, payload) triples to disk."""
    entries = list(records)
    out = bytearray(MAGIC)
    out += struct.pack(">I", len(entries))
    for collection, identifier, payload in entries:
        name = collection.encode("utf-8")
        key = str(identifier).encode("utf-8")
        out += struct.pack(">H", len(name)) + name
        out += struct.pack(">H", len(key)) + key
        out += struct.pack(">I", len(payload)) + bytes(payload)
    Path(path).write_bytes(bytes(out))
    return len(entries)


def read_archive(path):
    """Yield (collection, id, payload) triples from disk."""
    raw = Path(path).read_bytes()
    if raw[:4] != MAGIC:
        raise ArchiveError("not a content archive")
    count, = struct.unpack_from(">I", raw, 4)
    pos = 8
    for _ in range(count):
        length, = struct.unpack_from(">H", raw, pos)
        pos += 2
        collection = raw[pos:pos + length].decode("utf-8")
        pos += length
        length, = struct.unpack_from(">H", raw, pos)
        pos += 2
        identifier = raw[pos:pos + length].decode("utf-8")
        pos += length
        length, = struct.unpack_from(">I", raw, pos)
        pos += 4
        payload = raw[pos:pos + length]
        pos += length
        yield collection, identifier, payload
