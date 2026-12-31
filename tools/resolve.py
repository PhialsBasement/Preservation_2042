"""Decide what each field in the archive actually is.

Protobuf keeps the wire type but drops the declared type, and short
text re-parses as a plausible message often enough that guessing per
value gets it wrong. Every instance of a field is therefore examined
together, and one kind is chosen for the field as a whole.

The rules, in order:
  a length delimited field is bytes if any instance fails to decode
  as text and fails to decode as a message
  it is a message if any instance decodes as a message and fails as
  text, and every instance decodes as a message
  otherwise it is text
Repeatedness is recorded when any single parent carries the field
more than once.
"""
from collections import defaultdict

from server.protobuf.codec import Message, ProtobufError, WireType

# a parsed field number above this is a sign of a bad reading
PLAUSIBLE_FIELD = 2048

CONTROL_ALLOWED = ("\n", "\r", "\t")


def is_text(raw: bytes) -> bool:
    """Valid utf8 without stray control characters."""
    if not raw:
        return False
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return False
    for char in text:
        if char in CONTROL_ALLOWED:
            continue
        if ord(char) < 0x20 or ord(char) == 0x7F:
            return False
    return True


def as_message(raw: bytes):
    """Parse as a message, insisting it round trips and looks sane."""
    if not raw:
        return None
    try:
        parsed = Message.parse(raw)
    except ProtobufError:
        return None
    if not parsed.fields or parsed.to_bytes() != raw:
        return None
    for field in parsed.fields:
        if field.number > PLAUSIBLE_FIELD:
            return None
    return parsed


class Observation:
    """What was seen for one field across the whole archive."""

    __slots__ = ("wire_types", "text_ok", "message_ok", "total", "repeated",
                 "samples")

    def __init__(self):
        self.wire_types = set()
        self.text_ok = 0
        self.message_ok = 0
        self.total = 0
        self.repeated = False
        self.samples = []

    def note(self, field):
        self.total += 1
        self.wire_types.add(field.wire_type)
        if field.wire_type != WireType.LENGTH:
            if field.wire_type == WireType.VARINT:
                self._note_number(field.value)
            return
        raw = field.value
        if is_text(raw):
            self.text_ok += 1
            if len(self.samples) < 3 and len(raw) <= 48:
                self.samples.append(raw.decode("utf-8"))
        if as_message(raw) is not None:
            self.message_ok += 1

    def _note_number(self, value):
        """Keep a few distinct numbers, which hint at the meaning."""
        if len(self.samples) >= 4:
            return
        shown = str(value)
        if shown not in self.samples:
            self.samples.append(shown)

    def kind(self) -> str:
        if WireType.FIXED32 in self.wire_types:
            return "FIXED32"
        if WireType.FIXED64 in self.wire_types:
            return "FIXED64"
        if WireType.VARINT in self.wire_types:
            return "VARINT"
        if self.total == 0:
            return "BYTES"
        if self.message_ok == self.total and self.text_ok < self.total:
            return "MESSAGE"
        if self.text_ok == self.total:
            return "TEXT"
        if self.message_ok == self.total:
            return "MESSAGE"
        return "BYTES"


class Resolver:
    """Walks records and resolves every field it meets."""

    def __init__(self):
        self.fields = defaultdict(lambda: defaultdict(Observation))

    def walk(self, raw: bytes, path: str, depth: int = 0):
        if depth > 24:
            return
        try:
            message = Message.parse(raw)
        except ProtobufError:
            return
        seen = defaultdict(int)
        for field in message.fields:
            seen[field.number] += 1
            observation = self.fields[path][field.number]
            observation.note(field)
        for number, times in seen.items():
            if times > 1:
                self.fields[path][number].repeated = True
        # descend into anything that could be a message, then prune
        # once every instance has been seen and the kind is settled
        for field in message.fields:
            if field.wire_type == WireType.LENGTH:
                if as_message(field.value) is not None:
                    self.walk(field.value, f"{path}.{field.number}",
                              depth + 1)

    def resolve(self) -> dict:
        """Path to {number: (kind, repeated, samples)}."""
        resolved = {}
        for path, fields in self.fields.items():
            entry = {}
            for number, observation in sorted(fields.items()):
                entry[number] = (observation.kind(), observation.repeated,
                                 list(observation.samples))
            resolved[path] = entry
        return {path: entry for path, entry in resolved.items()
                if _reachable(path, resolved)}


def _reachable(path: str, resolved: dict) -> bool:
    """Keep a path only when its parent field resolved to a message."""
    if "." not in path:
        return True
    parent, _, number = path.rpartition(".")
    entry = resolved.get(parent)
    if entry is None:
        return False
    field = entry.get(int(number))
    if field is None or field[0] != "MESSAGE":
        return False
    return _reachable(parent, resolved)


def resolve_store(store, collections=None) -> dict:
    resolver = Resolver()
    for collection in sorted(store.collections):
        if collections and collection not in collections:
            continue
        for record in store.list(collection):
            resolver.walk(record.payload, collection)
    return resolver.resolve()
