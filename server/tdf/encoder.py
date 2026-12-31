"""Schema guided TDF encoder.

This is the half that makes the server more than a replay. Messages
are built as structures and serialized here, so a persona name or a
map is a value in the model rather than an offset in a byte log.

Encoding mirrors the decoder exactly, including the two different
union layouts: a union member carries its own tag, while a union used
as a list element omits it because every element shares a type.
"""
from . import wire
from .types import TdfType, STRUCT_TERMINATOR, UNION_ABSENT
from .decoder import (
    StructValue,
    UnionValue,
    GenericValue,
    ListValue,
    MapValue,
)


class EncodeError(ValueError):
    """Raised when a value cannot be written as its declared type."""


class Encoder:
    def __init__(self, schema):
        self.schema = schema

    def encode(self, struct_value: StructValue) -> bytes:
        """Serialize a message body, without the trailing terminator
        that only nested structs carry."""
        out = bytearray()
        for entry in struct_value.fields:
            out += wire.encode_tag(entry.tag)
            out.append(entry.wire_type)
            out += self.write_value(entry.value, entry.wire_type)
        return bytes(out)

    def write_struct(self, value: StructValue) -> bytes:
        return self.encode(value) + bytes((STRUCT_TERMINATOR,))

    def write_value(self, value, wire_type) -> bytes:
        if wire_type == TdfType.STRUCT:
            if isinstance(value, UnionValue):
                return bytes((value.active,)) + self.write_struct(value.value)
            return self.write_struct(value)

        if wire_type == TdfType.UNION:
            if value.active == UNION_ABSENT:
                return bytes((UNION_ABSENT,))
            out = bytearray((value.active,))
            out += wire.encode_tag(value.tag)
            out.append(value.wire_type)
            out += self.write_value(value.value, value.wire_type)
            return bytes(out)

        if wire_type == TdfType.LIST:
            out = bytearray((value.element_type,))
            out += wire.encode_int(len(value.items))
            for item in value.items:
                if value.element_type == TdfType.UNION:
                    out += self.write_union_element(item)
                else:
                    out += self.write_value(item, value.element_type)
            return bytes(out)

        if wire_type == TdfType.MAP:
            out = bytearray((value.key_type, value.value_type))
            out += wire.encode_int(len(value.items))
            for key, val in value.items:
                out += self.write_value(key, value.key_type)
                out += self.write_value(val, value.value_type)
            return bytes(out)

        if wire_type == TdfType.GENERIC:
            out = bytearray((0x01,))
            out += wire.encode_int(value.type_id)
            out.append(0x01)
            out.append(value.wire_type)
            out += self.write_value(value.value, value.wire_type)
            out.append(STRUCT_TERMINATOR)
            return bytes(out)

        if wire_type == TdfType.INTEGER:
            return wire.encode_int(value)
        if wire_type == TdfType.STRING:
            return wire.encode_string(value)
        if wire_type == TdfType.BLOB:
            return wire.encode_blob(value)
        if wire_type == TdfType.FLOAT:
            return wire.encode_float(value)

        if wire_type == TdfType.INT_LIST:
            out = bytearray(wire.encode_int(len(value.items)))
            for item in value.items:
                out += wire.encode_int(item)
            return bytes(out)

        if wire_type in (TdfType.OBJECT_TYPE, TdfType.OBJECT_ID):
            out = bytearray()
            for item in value:
                out += wire.encode_int(item)
            return bytes(out)

        raise EncodeError(f"unsupported wire type {wire_type:#04x}")

    def write_union_element(self, value) -> bytes:
        """A union in a list typed 0x06: index, then the struct."""
        if value.active == UNION_ABSENT:
            return bytes((UNION_ABSENT,))
        return bytes((value.active,)) + self.write_struct(value.value)
