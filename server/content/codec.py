"""Decode preserved records into named fields, and back again.

Every content record is turned into a tree of Nodes whose fields
carry the names from the generated descriptors. Nothing is held as
an undecoded message, so a record can be read, edited and written
back by name.

Wire order is kept on the Node rather than taken from the
descriptor, so re-encoding reproduces the original bytes even when
a producer emitted fields in an unusual order.
"""
from dataclasses import dataclass, field as dataclass_field

from ..grpc.schema.descriptor import Kind
from ..grpc.schema.records import RECORDS
from ..protobuf.codec import Field, Message, ProtobufError, WireType


@dataclass
class Entry:
    """One decoded field."""

    name: str
    number: int
    kind: Kind
    value: object


@dataclass
class Node:
    """A decoded message, addressable by field name."""

    path: str
    entries: list = dataclass_field(default_factory=list)

    def get(self, name: str, default=None):
        for entry in self.entries:
            if entry.name == name:
                return entry.value
        return default

    def all(self, name: str) -> list:
        return [entry.value for entry in self.entries if entry.name == name]

    def set(self, name: str, value):
        for entry in self.entries:
            if entry.name == name:
                entry.value = value
                return True
        return False

    def names(self) -> list:
        return [entry.name for entry in self.entries]

    def __repr__(self):
        shown = ", ".join(f"{e.name}={_short(e.value)}"
                          for e in self.entries[:6])
        return f"Node({self.path}: {shown})"


def _short(value):
    if isinstance(value, Node):
        return f"<{value.path}>"
    text = repr(value)
    return text if len(text) <= 30 else text[:27] + "..."


class UnknownRecord(KeyError):
    """Raised when a path has no generated descriptor."""


def decode(path: str, raw: bytes, registry=None) -> Node:
    """Decode one record, naming every field on the way down."""
    registry = RECORDS if registry is None else registry
    descriptor = registry.get(path)
    if descriptor is None:
        raise UnknownRecord(path)
    node = Node(path)
    for wire in Message.parse(raw).fields:
        spec = descriptor.by_number.get(wire.number)
        name = spec.name if spec else f"f{wire.number}"
        kind = spec.kind if spec else _fallback_kind(wire)
        node.entries.append(Entry(name, wire.number, kind,
                                  _decode_value(path, wire, kind, registry)))
    return node


def _fallback_kind(wire) -> Kind:
    """A field the descriptors have yet to see."""
    if wire.wire_type == WireType.VARINT:
        return Kind.VARINT
    if wire.wire_type == WireType.FIXED32:
        return Kind.FIXED32
    if wire.wire_type == WireType.FIXED64:
        return Kind.FIXED64
    return Kind.BYTES


def _decode_value(path: str, wire, kind: Kind, registry=None):
    if kind is Kind.MESSAGE:
        child = f"{path}.{wire.number}"
        try:
            return decode(child, wire.value, registry)
        except (UnknownRecord, ProtobufError):
            return wire.value
    if kind is Kind.TEXT:
        return wire.value.decode("utf-8", "surrogateescape")
    if kind in (Kind.FIXED32, Kind.FIXED64, Kind.BYTES):
        return wire.value
    return wire.value


def encode(node: Node) -> bytes:
    """Re-encode a decoded record, preserving its field order."""
    message = Message()
    for entry in node.entries:
        message.fields.append(Field(entry.number,
                                    entry.kind.wire_type,
                                    _encode_value(entry)))
    return message.to_bytes()


def _encode_value(entry: Entry):
    value = entry.value
    if isinstance(value, Node):
        return encode(value)
    if entry.kind is Kind.TEXT and isinstance(value, str):
        return value.encode("utf-8", "surrogateescape")
    return value
