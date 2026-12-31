"""Schema guided TDF decoder.

The wire cannot distinguish a union from a struct: both carry STRUCT.
Only the declared member type separates them, so decoding follows the
schema rather than the type byte alone.

Decoding is fidelity preserving. Field order, wire types, union active
indices, generic type ids and container element types are all kept, so
an encode of a decoded message reproduces the input byte for byte.
That property is what makes editing a field safe.
"""
from . import wire
from .types import TdfType, STRUCT_TERMINATOR, UNION_ABSENT


class DecodeError(ValueError):
    """Raised when a payload does not match the schema."""


class Field:
    __slots__ = ("tag", "wire_type", "value")

    def __init__(self, tag, wire_type, value):
        self.tag = tag
        self.wire_type = wire_type
        self.value = value

    def __repr__(self):
        return f"Field({self.tag!r}, {self.wire_type:#04x}, {self.value!r})"


class StructValue:
    """An ordered set of fields, addressable by tag."""

    def __init__(self, type_name=None, fields=None):
        self.type_name = type_name
        self.fields = list(fields or ())

    def get(self, tag, default=None):
        for entry in self.fields:
            if entry.tag == tag:
                return entry.value
        return default

    def set(self, tag, value, wire_type=None):
        for entry in self.fields:
            if entry.tag == tag:
                entry.value = value
                if wire_type is not None:
                    entry.wire_type = wire_type
                return
        if wire_type is None:
            raise DecodeError(f"new field {tag} needs a wire type")
        self.fields.append(Field(tag, wire_type, value))

    def tags(self):
        return [entry.tag for entry in self.fields]

    def __contains__(self, tag):
        return any(entry.tag == tag for entry in self.fields)

    def __len__(self):
        return len(self.fields)

    def __repr__(self):
        return f"StructValue({self.type_name!r}, {self.fields!r})"


class UnionValue:
    """A union. `tag` is None when the union is a list element,
    because list elements omit the member tag."""

    __slots__ = ("active", "tag", "wire_type", "value")

    def __init__(self, active, tag, wire_type, value):
        self.active = active
        self.tag = tag
        self.wire_type = wire_type
        self.value = value

    def __eq__(self, other):
        if not isinstance(other, UnionValue):
            return NotImplemented
        return (self.active == other.active
                and self.value == other.value)

    def __repr__(self):
        return f"UnionValue({self.active}, {self.tag!r}, {self.value!r})"


class GenericValue:
    """A generic holds a type id and a typed payload."""

    __slots__ = ("type_id", "wire_type", "value")

    def __init__(self, type_id, wire_type, value):
        self.type_id = type_id
        self.wire_type = wire_type
        self.value = value

    def __repr__(self):
        return f"GenericValue({self.type_id}, {self.value!r})"


class ListValue:
    __slots__ = ("element_type", "items")

    def __init__(self, element_type, items):
        self.element_type = element_type
        self.items = items

    def __repr__(self):
        return f"ListValue({self.element_type:#04x}, {self.items!r})"


class MapValue:
    __slots__ = ("key_type", "value_type", "items")

    def __init__(self, key_type, value_type, items):
        self.key_type = key_type
        self.value_type = value_type
        self.items = items

    def __repr__(self):
        return f"MapValue({self.items!r})"


class Decoder:
    def __init__(self, schema):
        self.schema = schema

    def decode(self, payload, type_name) -> StructValue:
        value, end = self.read_struct(bytes(payload) + b"\x00", 0, type_name)
        if end < len(payload):
            raise DecodeError(f"{end} of {len(payload)} bytes consumed")
        return value

    def read_struct(self, buf, pos, type_name):
        fields = []
        while pos < len(buf):
            if buf[pos] == STRUCT_TERMINATOR:
                pos += 1
                break
            tag, pos = wire.decode_tag(buf, pos)
            if pos >= len(buf):
                raise DecodeError("truncated after tag")
            wire_type = buf[pos]
            pos += 1
            declared = self.schema.member_type(type_name, tag)
            value, pos = self.read_value(buf, pos, wire_type, declared)
            fields.append(Field(tag, wire_type, value))
        return StructValue(type_name, fields), pos

    def read_value(self, buf, pos, wire_type, declared):
        if wire_type == TdfType.STRUCT:
            if declared and self.schema.is_union(declared):
                active = buf[pos]
                pos += 1
                member = self.schema.union_member_type(declared, active)
                inner, pos = self.read_struct(buf, pos, member)
                return UnionValue(active, None, TdfType.STRUCT, inner), pos
            return self.read_struct(buf, pos, declared)

        if wire_type == TdfType.UNION:
            active = buf[pos]
            pos += 1
            if active == UNION_ABSENT:
                return UnionValue(active, None, None, None), pos
            tag, pos = wire.decode_tag(buf, pos)
            member_type = buf[pos]
            pos += 1
            member = self.schema.union_member_type(declared, active)
            value, pos = self.read_value(buf, pos, member_type, member)
            return UnionValue(active, tag, member_type, value), pos

        if wire_type == TdfType.LIST:
            element_type = buf[pos]
            pos += 1
            count, pos = wire.decode_int(buf, pos)
            element_decl = self.schema.element_type(declared)
            items = []
            for _ in range(count):
                if element_type == TdfType.UNION:
                    item, pos = self.read_union_element(buf, pos,
                                                        element_decl)
                else:
                    item, pos = self.read_value(buf, pos, element_type,
                                                element_decl)
                items.append(item)
            return ListValue(element_type, items), pos

        if wire_type == TdfType.MAP:
            key_type = buf[pos]
            value_type = buf[pos + 1]
            pos += 2
            count, pos = wire.decode_int(buf, pos)
            key_decl, value_decl = self.schema.map_types(declared)
            items = []
            for _ in range(count):
                key, pos = self.read_value(buf, pos, key_type, key_decl)
                val, pos = self.read_value(buf, pos, value_type, value_decl)
                items.append((key, val))
            return MapValue(key_type, value_type, items), pos

        if wire_type == TdfType.GENERIC:
            pos += 1
            type_id, pos = wire.decode_int(buf, pos)
            pos += 1
            inner_type = buf[pos]
            pos += 1
            value, pos = self.read_value(buf, pos, inner_type, None)
            if pos < len(buf) and buf[pos] == STRUCT_TERMINATOR:
                pos += 1
            return GenericValue(type_id, inner_type, value), pos

        if wire_type == TdfType.INTEGER:
            return wire.decode_int(buf, pos)
        if wire_type == TdfType.STRING:
            return wire.decode_string(buf, pos)
        if wire_type == TdfType.BLOB:
            return wire.decode_blob(buf, pos)
        if wire_type == TdfType.FLOAT:
            return wire.decode_float(buf, pos)

        if wire_type == TdfType.INT_LIST:
            count, pos = wire.decode_int(buf, pos)
            items = []
            for _ in range(count):
                item, pos = wire.decode_int(buf, pos)
                items.append(item)
            return ListValue(TdfType.INTEGER, items), pos

        if wire_type in (TdfType.OBJECT_TYPE, TdfType.OBJECT_ID):
            parts = 2 if wire_type == TdfType.OBJECT_TYPE else 3
            values = []
            for _ in range(parts):
                item, pos = wire.decode_int(buf, pos)
                values.append(item)
            return tuple(values), pos

        raise DecodeError(f"unsupported wire type {wire_type:#04x}")

    def read_union_element(self, buf, pos, declared):
        """A union as a list element typed 0x06, Glacier's form.

        The active index is followed by the member's struct body,
        with no member tag: every element shares the list's type.
        """
        active = buf[pos]
        pos += 1
        if active == UNION_ABSENT:
            return UnionValue(active, None, None, None), pos
        member = self.schema.union_member_type(declared, active)
        inner, pos = self.read_struct(buf, pos, member)
        return UnionValue(active, None, TdfType.STRUCT, inner), pos


def scan_metadata(decoder, buf, pos, member_tags):
    """Consume a leading Fire2Metadata block, if one is present.

    Gated on CNTX because NAME is also a metadata tag and is common
    in ordinary payloads, so an unguarded scan would eat real fields.
    """
    from .types import METADATA_SENTINEL

    if pos + wire.TAG_SIZE > len(buf):
        return pos
    first, _ = wire.decode_tag(buf, pos)
    if first != METADATA_SENTINEL:
        return pos
    while pos + wire.TAG_SIZE < len(buf):
        tag, after = wire.decode_tag(buf, pos)
        if tag not in member_tags:
            break
        wire_type = buf[after]
        after += 1
        try:
            _, after = decoder.read_value(buf, after, wire_type, None)
        except (DecodeError, wire.WireError, IndexError):
            break
        pos = after
    return pos
