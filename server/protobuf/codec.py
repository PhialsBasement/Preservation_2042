"""Descriptor free protobuf codec.

EA's .proto files are not available, but protobuf carries the field
number and wire type in every tag, so messages can be decoded, edited
and re-encoded without them.

Fidelity matters more than convenience here: fields keep their wire
order and their original wire type, and length delimited values stay
as raw bytes until something asks to read them as a nested message.
That is what allows a decode followed by an encode to reproduce the
input byte for byte.
"""
from enum import IntEnum


class WireType(IntEnum):
    VARINT = 0
    FIXED64 = 1
    LENGTH = 2
    FIXED32 = 5


class ProtobufError(ValueError):
    """Raised when a buffer is not valid protobuf."""


def encode_varint(value: int) -> bytes:
    if value < 0:
        value += 1 << 64
    out = bytearray()
    while True:
        part = value & 0x7F
        value >>= 7
        if value:
            out.append(part | 0x80)
        else:
            out.append(part)
            return bytes(out)


def decode_varint(buf, pos: int):
    result = 0
    shift = 0
    while True:
        if pos >= len(buf):
            raise ProtobufError("truncated varint")
        part = buf[pos]
        pos += 1
        result |= (part & 0x7F) << shift
        if (part & 0x80) == 0:
            return result, pos
        shift += 7
        if shift > 63:
            raise ProtobufError("varint too long")


class Field:
    """One protobuf field, holding its original wire type."""

    __slots__ = ("number", "wire_type", "value")

    def __init__(self, number: int, wire_type: int, value):
        self.number = number
        self.wire_type = wire_type
        self.value = value

    def __repr__(self):
        return f"Field({self.number}, {WireType(self.wire_type).name}, {self.value!r})"


class Message:
    """An ordered bag of protobuf fields.

    Repeated fields are ordinary duplicates, so order is preserved
    rather than collapsed into a mapping.
    """

    def __init__(self, fields=None):
        self.fields = list(fields or ())

    @classmethod
    def parse(cls, buf) -> "Message":
        fields = []
        pos = 0
        while pos < len(buf):
            tag, pos = decode_varint(buf, pos)
            number = tag >> 3
            wire_type = tag & 0x07
            if number == 0:
                raise ProtobufError("field number zero")
            if wire_type == WireType.VARINT:
                value, pos = decode_varint(buf, pos)
            elif wire_type == WireType.FIXED64:
                value = bytes(buf[pos:pos + 8])
                pos += 8
            elif wire_type == WireType.LENGTH:
                length, pos = decode_varint(buf, pos)
                if pos + length > len(buf):
                    raise ProtobufError("truncated length delimited field")
                value = bytes(buf[pos:pos + length])
                pos += length
            elif wire_type == WireType.FIXED32:
                value = bytes(buf[pos:pos + 4])
                pos += 4
            else:
                raise ProtobufError(f"unsupported wire type {wire_type}")
            fields.append(Field(number, wire_type, value))
        return cls(fields)

    def to_bytes(self) -> bytes:
        out = bytearray()
        for field in self.fields:
            out += encode_varint((field.number << 3) | field.wire_type)
            value = field.value
            if field.wire_type == WireType.VARINT:
                out += encode_varint(value)
            elif field.wire_type == WireType.LENGTH:
                raw = value.to_bytes() if isinstance(value, Message) else bytes(value)
                out += encode_varint(len(raw)) + raw
            else:
                out += bytes(value)
        return bytes(out)

    def get(self, number: int):
        return [f.value for f in self.fields if f.number == number]

    def first(self, number: int, default=None):
        for field in self.fields:
            if field.number == number:
                return field.value
        return default

    def set(self, number: int, value, wire_type=None):
        """Replace the first matching field, or append a new one."""
        if wire_type is None:
            wire_type = _infer_wire_type(value)
        for field in self.fields:
            if field.number == number:
                field.wire_type = wire_type
                field.value = value
                return
        self.fields.append(Field(number, wire_type, value))

    def set_text(self, number: int, text: str):
        self.set(number, text.encode("utf-8"), WireType.LENGTH)

    def text(self, number: int, default=""):
        raw = self.first(number)
        if isinstance(raw, (bytes, bytearray)):
            return raw.decode("utf-8", "replace")
        return default

    def message(self, number: int):
        """Read a length delimited field as a nested message."""
        raw = self.first(number)
        if isinstance(raw, Message):
            return raw
        if isinstance(raw, (bytes, bytearray)):
            return Message.parse(raw)
        return None

    def __repr__(self):
        return f"Message({self.fields!r})"


def _infer_wire_type(value) -> int:
    if isinstance(value, bool) or isinstance(value, int):
        return WireType.VARINT
    if isinstance(value, (bytes, bytearray, str, Message)):
        return WireType.LENGTH
    raise ProtobufError(f"cannot infer wire type for {type(value).__name__}")
