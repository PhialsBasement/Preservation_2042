"""Primitive Heat2 wire codec.

A tag is four characters packed into 24 bits, six bits each, biased
by 0x20; a missing character encodes as zero, which is how three
character tags such as SET arise. Integers are base 128 with the
sign carried in bit 6 of the first byte.
"""
import struct as _struct

TAG_SIZE = 3

_CHAR_BIAS = 0x20
_SIGN_BIT = 0x40
_MORE_BIT = 0x80
_SIX_BITS = 0x3F
_SEVEN_BITS = 0x7F


class WireError(ValueError):
    """Raised when a buffer is not valid TDF."""


def encode_tag(name: str) -> bytes:
    if len(name) > 4:
        raise WireError(f"tag too long: {name!r}")
    packed = 0
    for index in range(4):
        char = 0
        if index < len(name):
            char = (ord(name[index]) - _CHAR_BIAS) & _SIX_BITS
        packed |= char << (18 - 6 * index)
    return bytes(((packed >> 16) & 0xFF, (packed >> 8) & 0xFF, packed & 0xFF))


def decode_tag(buf, pos: int):
    if pos + TAG_SIZE > len(buf):
        raise WireError("truncated tag")
    packed = (buf[pos] << 16) | (buf[pos + 1] << 8) | buf[pos + 2]
    name = ""
    for shift in (18, 12, 6, 0):
        char = (packed >> shift) & _SIX_BITS
        if char:
            name += chr(char + _CHAR_BIAS)
    return name, pos + TAG_SIZE


def tag_order(name: str) -> int:
    """Sort key matching the ascending tag order used on the wire."""
    packed = encode_tag(name)
    return (packed[0] << 16) | (packed[1] << 8) | packed[2]


def encode_int(value: int) -> bytes:
    negative = value < 0
    magnitude = -value if negative else value
    head = magnitude & _SIX_BITS
    magnitude >>= 6
    if negative:
        head |= _SIGN_BIT
    if magnitude:
        head |= _MORE_BIT
    out = bytearray((head,))
    while magnitude:
        part = magnitude & _SEVEN_BITS
        magnitude >>= 7
        if magnitude:
            part |= _MORE_BIT
        out.append(part)
    return bytes(out)


def decode_int(buf, pos: int):
    if pos >= len(buf):
        raise WireError("truncated integer")
    head = buf[pos]
    pos += 1
    negative = bool(head & _SIGN_BIT)
    value = head & _SIX_BITS
    shift = 6
    more = head & _MORE_BIT
    while more:
        if pos >= len(buf):
            raise WireError("truncated integer")
        part = buf[pos]
        pos += 1
        value |= (part & _SEVEN_BITS) << shift
        shift += 7
        more = part & _MORE_BIT
    return (-value if negative else value), pos


def encode_string(text) -> bytes:
    raw = text.encode("latin-1") if isinstance(text, str) else bytes(text)
    return encode_int(len(raw) + 1) + raw + b"\x00"


def decode_string(buf, pos: int):
    length, pos = decode_int(buf, pos)
    if pos + length > len(buf):
        raise WireError("truncated string")
    raw = bytes(buf[pos:pos + length])
    return raw.split(b"\x00", 1)[0].decode("latin-1"), pos + length


def encode_blob(data) -> bytes:
    raw = bytes(data)
    return encode_int(len(raw)) + raw


def decode_blob(buf, pos: int):
    length, pos = decode_int(buf, pos)
    if pos + length > len(buf):
        raise WireError("truncated blob")
    return bytes(buf[pos:pos + length]), pos + length


def encode_float(value: float) -> bytes:
    return _struct.pack(">f", value)


def decode_float(buf, pos: int):
    if pos + 4 > len(buf):
        raise WireError("truncated float")
    return _struct.unpack_from(">f", buf, pos)[0], pos + 4
