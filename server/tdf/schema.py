"""The Blaze type registry, dumped from the running client.

Member order is significant: a union's active index selects a member
positionally, and every member of Blaze::NetworkAddress shares the
tag VALU, so a tag keyed mapping alone would collapse them.
"""
from dataclasses import dataclass, field

KINDS = ("CLASS", "UNION", "ENUM", "BITFIELD")


@dataclass(frozen=True)
class Member:
    tag: str
    name: str
    type_name: str


@dataclass
class TypeInfo:
    name: str
    kind: str
    members: list = field(default_factory=list)
    by_tag: dict = field(default_factory=dict)

    def member_for(self, tag: str):
        return self.by_tag.get(tag)

    def member_at(self, index: int):
        if 0 <= index < len(self.members):
            return self.members[index]
        return None


class Schema:
    """Loaded type registry, addressed by fully qualified name."""

    def __init__(self, types: dict):
        self.types = types

    @classmethod
    def load(cls, path) -> "Schema":
        schema = cls({})
        schema._read(path, replace=True)
        return schema

    def extend(self, path) -> int:
        """Add the members an overlay names, in the same format.

        A type the base already has keeps its members and gains the
        overlay's; a type it lacks is added whole. This is how a
        newer build's fields ride on a schema dumped from an older
        one. Returns how many members were added.
        """
        return self._read(path, replace=False)

    def _read(self, path, replace: bool) -> int:
        added = 0
        current = None
        with open(path, encoding="latin-1") as handle:
            for raw in handle:
                line = raw.rstrip("\r\n")
                if line[:1] not in (" ", "\t") and line.strip():
                    parts = line.split()
                    current = None
                    if len(parts) >= 3 and parts[0] in KINDS:
                        current = None if replace else self.types.get(parts[2])
                        if current is None:
                            current = TypeInfo(parts[2], parts[0])
                            self.types[parts[2]] = current
                    continue
                if current is None or " off=0x" not in line:
                    continue
                parts = line.split()
                type_name = "?"
                for token in parts:
                    if token.startswith("type="):
                        type_name = token[5:]
                member = Member(parts[0], parts[1], type_name)
                if member.tag in current.by_tag and not replace:
                    continue
                current.members.append(member)
                current.by_tag[member.tag] = member
                added += 1
        return added

    def info(self, name):
        return self.types.get(name) if name else None

    def kind(self, name):
        info = self.info(name)
        return info.kind if info else None

    def is_union(self, name) -> bool:
        return self.kind(name) == "UNION"

    def member_type(self, type_name, tag):
        info = self.info(type_name)
        if info is None:
            return None
        member = info.member_for(tag)
        return member.type_name if member else None

    def union_member_type(self, type_name, active: int):
        info = self.info(type_name)
        if info is None:
            return None
        member = info.member_at(active)
        return member.type_name if member else None

    @staticmethod
    def element_type(type_name):
        """list<X> yields X."""
        if type_name and type_name.startswith("list<") and type_name.endswith(">"):
            return type_name[5:-1]
        return None

    @staticmethod
    def map_types(type_name):
        """map<K,V> yields (K, V), respecting nested angle brackets."""
        if not (type_name and type_name.startswith("map<") and type_name.endswith(">")):
            return None, None
        body = type_name[4:-1]
        depth = 0
        for index, char in enumerate(body):
            if char == "<":
                depth += 1
            elif char == ">":
                depth -= 1
            elif char == "," and depth == 0:
                return body[:index], body[index + 1:]
        return None, None

    def __len__(self):
        return len(self.types)
