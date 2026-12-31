"""Dump the Blaze TDF type registry out of a memory image.

The offline twin of the REPL DLL's `tdfdump` command. That one walks
the `.tls` section of the running process; this one walks the same
records in a flat memory image, so it needs no game and no REPL.

The image is flat: file offset equals RVA, so a virtual address is
`IMAGE_BASE + fileOffset`.

The image defaults to $BF2042_IMAGE, and writing the schema into
data/blaze_tdf_schema.txt is what makes the tree self contained.

    python3 -m tools.tdfdump --out data/blaze_tdf_schema.txt
    python3 -m tools.tdfdump image.bin --find NotifyMatchmakingFinished

Record layout, found by stepping 8 bytes at a time and testing the
first dword for the kind:

    kind  0x0b class, 0x0a union, 0x05 enum, 0x08 bitfield

    class / union      enum
    +0x08 name         +0x08 name
    +0x10 scope        +0x20 values
    +0x30 members      +0x28 value count
    +0x38 member count
    +0x40 type id      type id sits at record -0x10

    member entry, 48 bytes     enum value entry, 32 bytes
    +0x08 name                 +0x10 name
    +0x20 tag (packed dword)   +0x18 value
    +0x28 field offset
"""
import argparse
import struct
from collections import Counter

from server import paths

IMAGE_BASE = 0x140000000
# the registry sits well inside .tls; a generous window costs little
SCAN_LO = 0x145C00000
SCAN_HI = 0x145E00000
STRIDE = 8
MEMBER_SIZE = 48
ENUM_VALUE_SIZE = 32
MAX_MEMBERS = 512

CLASS = 0x0B
UNION = 0x0A
ENUM = 0x05
BITFIELD = 0x08
# the kind a type info record carries at +0x00
TYPE_MAP = 0x02
TYPE_LIST = 0x03
MAX_NESTING = 4
# every TDF type id is 0x8xxxxxxx. the settings reflection records
# share the kind byte, so without this they scan in as false types
TYPE_ID_MASK = 0x80000000
KINDS = {CLASS: "CLASS", UNION: "UNION", ENUM: "ENUM",
         BITFIELD: "BITFIELD"}


def tag_name(word: int) -> str:
    """Four character tag, six bits per character.

    Shift off the low byte, then take groups of six bits from bit 18
    down, adding 0x20 to each non zero group.
    """
    packed = word >> 8
    out = ""
    for shift in (18, 12, 6, 0):
        code = (packed >> shift) & 0x3F
        if code:
            out += chr(code + 0x20)
    return out


class Image:
    """A flat memory image addressed by virtual address."""

    def __init__(self, path, base=IMAGE_BASE):
        with open(path, "rb") as handle:
            self.data = handle.read()
        self.base = base

    def holds(self, address, size=1) -> bool:
        offset = address - self.base
        return 0 <= offset and offset + size <= len(self.data)

    def u32(self, address) -> int:
        if not self.holds(address, 4):
            return 0
        return struct.unpack_from("<I", self.data, address - self.base)[0]

    def u64(self, address) -> int:
        if not self.holds(address, 8):
            return 0
        return struct.unpack_from("<Q", self.data, address - self.base)[0]

    def text(self, address, limit=200):
        """A NUL terminated ASCII string, or nothing."""
        if not self.holds(address, 1):
            return None
        raw = self.data[address - self.base:address - self.base + limit]
        raw = raw.split(b"\0")[0]
        if 0 < len(raw) < limit and all(32 <= c < 127 for c in raw):
            return raw.decode()
        return None


class Member:
    def __init__(self, tag, name, offset, type_name):
        self.tag = tag
        self.name = name
        self.offset = offset
        self.type_name = type_name

    def __str__(self):
        return (f"  {self.tag:<4} {self.name:<40} "
                f"off=0x{self.offset:x} type={self.type_name}")


class Value:
    def __init__(self, name, value):
        self.name = name
        self.value = value

    def __str__(self):
        return f"  {self.name:<40} = {self.value}"


class Record:
    def __init__(self, kind, address, type_id, name):
        self.kind = kind
        self.address = address
        self.type_id = type_id
        self.name = name
        self.members = []
        self.values = []

    def header(self) -> str:
        word = KINDS[self.kind]
        if self.kind == ENUM:
            return f"{word} 0x{self.type_id:08x} {self.name} " \
                   f"values={len(self.values)}"
        if self.kind == BITFIELD:
            return f"{word} 0x{self.type_id:08x} {self.name}"
        return f"{word} 0x{self.type_id:08x} {self.name} " \
               f"members={len(self.members)}"

    def lines(self):
        yield self.header()
        for entry in self.members:
            yield str(entry)
        for entry in self.values:
            yield str(entry)


def type_name(image, info, depth=0) -> str:
    """A declared type's name, out of its type info record.

    The whole schema guided codec turns on this name: a union and a
    struct are identical on the wire, and a list has to say what it
    holds. A named type keeps its string at +0x08, but a container
    builds its name at runtime, on a heap no memory image carries,
    so those are spelled out again from the types they point at.
    """
    if depth > MAX_NESTING or image.holds(info, 0x38) is False:
        return "?"
    kind = image.u32(info)
    if kind == TYPE_LIST:
        held = type_name(image, image.u64(info + 0x28), depth + 1)
        return f"list<{held}>"
    if kind == TYPE_MAP:
        key = type_name(image, image.u64(info + 0x28), depth + 1)
        value = type_name(image, image.u64(info + 0x30), depth + 1)
        return f"map<{key},{value}>"
    return image.text(image.u64(info + 0x08)) or "?"


def read_class(image, address, kind):
    name = image.text(image.u64(address + 0x08))
    if name is None:
        return None
    count = image.u64(address + 0x38)
    members = image.u64(address + 0x30)
    if count > MAX_MEMBERS:
        return None
    if count and not image.holds(members, count * MEMBER_SIZE):
        return None
    record = Record(kind, address, image.u32(address + 0x40), name)
    for index in range(count):
        entry = members + index * MEMBER_SIZE
        record.members.append(Member(
            tag_name(image.u32(entry + 0x20)),
            image.text(image.u64(entry + 0x08)) or "?",
            image.u64(entry + 0x28),
            type_name(image, image.u64(entry))))
    return record


def read_enum(image, address):
    name = image.text(image.u64(address + 0x08))
    if name is None:
        return None
    values = image.u64(address + 0x20)
    count = image.u64(address + 0x28)
    if count == 0 or count > MAX_MEMBERS:
        return None
    if not image.holds(values, count * ENUM_VALUE_SIZE):
        return None
    # an enum keeps its type id just before the record
    record = Record(ENUM, address, image.u32(address - 0x10), name)
    for index in range(count):
        entry = values + index * ENUM_VALUE_SIZE
        label = image.text(image.u64(entry + 0x10))
        if label is None:
            continue
        record.values.append(Value(label, image.u64(entry + 0x18)))
    return record


def read_bitfield(image, address):
    name = image.text(image.u64(address + 0x08))
    scope = image.text(image.u64(address + 0x10))
    if name is None or scope is None:
        return None
    return Record(BITFIELD, address, image.u32(address - 8), name)


def accept(record) -> bool:
    """Reject the settings records that share the kind byte.

    A class, union or enum carries a 0x8xxxxxxx type id, so the id
    alone separates them. A bitfield keeps its id elsewhere and does
    not follow that rule, so those are judged by name instead.
    """
    if record.kind == BITFIELD:
        return record.name.startswith("Blaze::")
    return bool(record.type_id & TYPE_ID_MASK)


def walk(image, low=SCAN_LO, high=SCAN_HI):
    """Every type record in the window, in address order."""
    found = {}
    address = low
    while address + 0x50 <= high:
        kind = image.u32(address)
        record = None
        if kind in (CLASS, UNION):
            record = read_class(image, address, kind)
        elif kind == ENUM:
            record = read_enum(image, address)
        elif kind == BITFIELD:
            record = read_bitfield(image, address)
        if record is not None and accept(record):
            found.setdefault(record.name, record)
        address += STRIDE
    return found


def main():
    parser = argparse.ArgumentParser(
        description="dump the Blaze TDF registry from a memory image")
    parser.add_argument("image", nargs="?", default=None,
                        help="flat memory image, else $BF2042_IMAGE")
    parser.add_argument("--base", type=lambda v: int(v, 0),
                        default=IMAGE_BASE)
    parser.add_argument("--low", type=lambda v: int(v, 0), default=SCAN_LO)
    parser.add_argument("--high", type=lambda v: int(v, 0), default=SCAN_HI)
    parser.add_argument("--out", help="write the schema here")
    parser.add_argument("--find", action="append", default=[],
                        help="print only types whose name contains this")
    args = parser.parse_args()

    wanted = paths.require(args.image or paths.image(),
                           "the decrypted game image", "BF2042_IMAGE")
    image = Image(wanted, args.base)
    records = walk(image, args.low, args.high)
    tally = Counter(KINDS[r.kind] for r in records.values())
    print(f"{len(records)} records  {dict(tally)}")

    chosen = list(records.values())
    if args.find:
        chosen = [r for r in chosen
                  if any(needle.lower() in r.name.lower()
                         for needle in args.find)]
        print(f"{len(chosen)} match {args.find}")
    chosen.sort(key=lambda r: r.address)

    if args.out:
        with open(args.out, "w") as handle:
            for record in chosen:
                for line in record.lines():
                    handle.write(line + "\n")
        print(f"wrote {args.out}")
        return
    if args.find:
        for record in chosen:
            for line in record.lines():
                print(line)


if __name__ == "__main__":
    main()
