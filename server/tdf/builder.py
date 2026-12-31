"""Construct TDF messages from the schema.

The decoder preserves wire types because it reads them off the wire.
A message built from scratch has no wire to read, so the type comes
from the declared member type instead. This is the path every server
reply takes.

Fields are emitted in ascending tag order, which is how the client
writes them in every message observed.
"""
from . import wire
from .types import TdfType, UNION_ABSENT
from .decoder import Field, StructValue, ListValue, MapValue, UnionValue

INTEGER_TYPES = {
    "int8_t", "uint8_t", "int16_t", "uint16_t",
    "int32_t", "uint32_t", "int64_t", "uint64_t",
    "bool", "TimeValue",
}


class BuildError(ValueError):
    """Raised when a value cannot be built as its declared type."""


class Builder:
    def __init__(self, schema, union_element_type=TdfType.STRUCT):
        self.schema = schema
        # how a union is typed as a list element: 0x03 for
        # Kingston, 0x06 for Glacier, as each title's EA sends
        self.union_element_type = union_element_type

    def wire_type(self, declared: str, nested: bool = False) -> int:
        if declared in INTEGER_TYPES:
            return TdfType.INTEGER
        if declared == "string":
            return TdfType.STRING
        if declared == "float":
            return TdfType.FLOAT
        if declared == "blob":
            return TdfType.BLOB
        if declared == "ObjectId":
            return TdfType.OBJECT_ID
        if declared == "ObjectType":
            return TdfType.OBJECT_TYPE
        if declared == "generic":
            return TdfType.GENERIC
        if declared == "variable":
            return TdfType.INT_LIST
        if self.schema.element_type(declared):
            return TdfType.LIST
        if self.schema.map_types(declared)[0]:
            return TdfType.MAP
        kind = self.schema.kind(declared)
        if kind in ("ENUM", "BITFIELD"):
            return TdfType.INTEGER
        if kind == "UNION":
            # the client's decoder demands 0x06 for a direct
            # member and accepts 0x03 for an element, which is
            # the form EA sends inside a list
            return self.union_element_type if nested else TdfType.UNION
        if kind == "CLASS":
            return TdfType.STRUCT
        raise BuildError(f"unknown declared type {declared!r}")

    def build(self, type_name: str, values: dict) -> StructValue:
        """Build a message, taking values keyed by tag."""
        info = self.schema.info(type_name)
        if info is None:
            raise BuildError(f"unknown type {type_name!r}")
        fields = []
        for tag, value in values.items():
            member = info.member_for(tag)
            if member is None:
                raise BuildError(f"{type_name} has no member {tag!r}")
            declared = member.type_name
            kind = self.wire_type(declared)
            fields.append(Field(tag, kind, self.convert(value, kind, declared)))
        fields.sort(key=lambda entry: wire.tag_order(entry.tag))
        return StructValue(type_name, fields)

    def convert(self, value, kind: int, declared: str):
        if kind == TdfType.UNION:
            if isinstance(value, UnionValue):
                return value
            raise BuildError(f"{declared} is a union, supply UnionValue")

        if kind == TdfType.STRUCT:
            if isinstance(value, StructValue) or isinstance(value, UnionValue):
                return value
            if self.schema.is_union(declared):
                raise BuildError(f"{declared} is a union, supply UnionValue")
            return self.build(declared, value or {})

        if kind == TdfType.LIST:
            element = self.schema.element_type(declared)
            element_kind = self.wire_type(element, nested=True)
            items = [self.convert(item, element_kind, element)
                     for item in (value or ())]
            return ListValue(element_kind, items)

        if kind == TdfType.MAP:
            key_type, value_type = self.schema.map_types(declared)
            key_kind = self.wire_type(key_type, nested=True)
            value_kind = self.wire_type(value_type, nested=True)
            items = []
            for key, item in (value or {}).items():
                items.append((self.convert(key, key_kind, key_type),
                              self.convert(item, value_kind, value_type)))
            return MapValue(key_kind, value_kind, items)

        if kind == TdfType.INTEGER and isinstance(value, bool):
            return 1 if value else 0

        if kind == TdfType.INT_LIST and not isinstance(value, ListValue):
            # a "variable" member: 0x07 then a count, 0 when unset
            return ListValue(TdfType.INTEGER, list(value or ()))

        return value

    def union(self, declared: str, active: int, value) -> UnionValue:
        """Build a union member, selected positionally.

        The member tag and its own wire type are carried because a
        union written as a direct member emits them after the active
        index. A list element drops both, which the encoder handles.
        """
        info = self.schema.info(declared)
        member = info.member_at(active) if info else None
        if member is None:
            raise BuildError(f"{declared} has no member at index {active}")
        inner_kind = self.wire_type(member.type_name)
        inner = self.convert(value, inner_kind, member.type_name)
        return UnionValue(active, member.tag, inner_kind, inner)

    def absent_union(self) -> UnionValue:
        """A union the server declares it has no value for."""
        return UnionValue(UNION_ABSENT, None, TdfType.STRUCT, None)
