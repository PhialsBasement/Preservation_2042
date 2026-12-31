"""Message descriptors, standing in for the missing .proto files.

EA ships no descriptors, so every shape here was read back off the
wire and written down as a declaration: field number, name, kind, and
whether it repeats. That declaration is then used in both directions,
which is what separates this from byte replay. A descriptor can build
a reply from our own values and can read a client request into named
fields, so a request we never captured still decodes correctly.

Field numbers are the contract with the client and must match what
was observed. Names are ours, chosen to describe the value.
"""
from enum import Enum

from ...protobuf.codec import Message, WireType


class Kind(Enum):
    """How a field's value is carried on the wire."""

    VARINT = "varint"
    BOOL = "bool"
    TEXT = "text"
    BYTES = "bytes"
    MESSAGE = "message"
    FIXED32 = "fixed32"
    FIXED64 = "fixed64"

    @property
    def wire_type(self) -> int:
        if self in (Kind.TEXT, Kind.BYTES, Kind.MESSAGE):
            return WireType.LENGTH
        if self is Kind.FIXED32:
            return WireType.FIXED32
        if self is Kind.FIXED64:
            return WireType.FIXED64
        return WireType.VARINT


class Spec:
    """One field declaration."""

    __slots__ = ("number", "name", "kind", "repeated", "of")

    def __init__(self, number, name, kind, repeated=False, of=None):
        self.number = number
        self.name = name
        self.kind = kind
        self.repeated = repeated
        self.of = of

    def __repr__(self):
        return f"Spec({self.number}, {self.name!r}, {self.kind.name})"


class Row:
    """Decoded fields, reached by the names in the descriptor."""

    def __init__(self, descriptor, values):
        self._descriptor = descriptor
        self._values = values

    def __getattr__(self, name):
        if name in self._values:
            return self._values[name]
        spec = self._descriptor.by_name.get(name)
        if spec is None:
            raise AttributeError(
                f"{self._descriptor.name} has no field {name!r}")
        return [] if spec.repeated else _empty_for(spec.kind)

    def __contains__(self, name):
        return name in self._values

    def get(self, name, default=None):
        return self._values.get(name, default)

    def __repr__(self):
        shown = {k: v for k, v in self._values.items()}
        return f"{self._descriptor.name}({shown!r})"


def _empty_for(kind: Kind):
    if kind is Kind.TEXT:
        return ""
    if kind is Kind.BYTES:
        return b""
    if kind is Kind.BOOL:
        return False
    if kind is Kind.MESSAGE:
        return None
    return 0


class Descriptor:
    """A named message shape that can build and read its own bytes."""

    def __init__(self, name: str, fields):
        self.name = name
        self.specs = []
        for entry in fields:
            self.specs.append(entry if isinstance(entry, Spec)
                              else Spec(*entry))
        self.by_number = {spec.number: spec for spec in self.specs}
        self.by_name = {spec.name: spec for spec in self.specs}

    def field(self, number, name, kind, repeated=False, of=None):
        """Declare one more field after construction."""
        spec = Spec(number, name, kind, repeated, of)
        self.specs.append(spec)
        self.by_number[number] = spec
        self.by_name[name] = spec
        return self

    def build(self, **values) -> Message:
        """Construct a message from named values.

        Fields are emitted in declaration order, which matches the
        ascending field order every observed reply used.
        """
        message = Message()
        for spec in self.specs:
            if spec.name not in values:
                continue
            value = values[spec.name]
            if value is None:
                continue
            if spec.repeated:
                for item in value:
                    _append(message, spec, item)
            else:
                _append(message, spec, value)
        return message

    def read(self, source) -> Row:
        """Read a message, or raw bytes, into named fields."""
        if isinstance(source, (bytes, bytearray)):
            source = Message.parse(source)
        if source is None:
            return Row(self, {})
        values = {}
        for field in source.fields:
            spec = self.by_number.get(field.number)
            if spec is None:
                continue
            value = _decode(spec, field.value)
            if spec.repeated:
                values.setdefault(spec.name, []).append(value)
            elif spec.name not in values:
                values[spec.name] = value
        return Row(self, values)

    def __repr__(self):
        return f"Descriptor({self.name!r}, {len(self.specs)} fields)"


def _append(message: Message, spec: Spec, value):
    if spec.kind is Kind.TEXT:
        raw = value.encode("utf-8") if isinstance(value, str) else bytes(value)
        message.fields.append(_field(spec, raw))
    elif spec.kind is Kind.BYTES:
        message.fields.append(_field(spec, bytes(value)))
    elif spec.kind is Kind.MESSAGE:
        raw = value.to_bytes() if isinstance(value, Message) else bytes(value)
        message.fields.append(_field(spec, raw))
    elif spec.kind is Kind.BOOL:
        message.fields.append(_field(spec, 1 if value else 0))
    else:
        message.fields.append(_field(spec, value))


def _field(spec: Spec, value):
    from ...protobuf.codec import Field
    return Field(spec.number, spec.kind.wire_type, value)


def _decode(spec: Spec, raw):
    if spec.kind is Kind.TEXT:
        if isinstance(raw, (bytes, bytearray)):
            return raw.decode("utf-8", "replace")
        return str(raw)
    if spec.kind is Kind.BOOL:
        return bool(raw)
    if spec.kind is Kind.MESSAGE:
        if isinstance(raw, (bytes, bytearray)):
            return _parse_or_raw(raw)
        return raw
    return raw


def _parse_or_raw(raw: bytes):
    """Nested messages that are opaque stay as bytes."""
    from ...protobuf.codec import ProtobufError
    try:
        return Message.parse(raw)
    except ProtobufError:
        return raw
