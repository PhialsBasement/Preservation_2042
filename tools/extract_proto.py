"""Recover the whole protobuf schema from the decrypted image.

Each generated message leaves three things behind: its name as a
string, a table of method pointers straight after that string, and
inside those methods the two halves of a definition. The parser
compares the wire tag of every field it accepts, which gives field
numbers and wire types. The debug printer references one format
string per field, which gives names and a hint at the type.

Walking every type name turns that into a .proto for the whole
surface, rather than the handful of messages a capture happened to
exercise.
"""
import argparse
import re
import struct
from pathlib import Path

import capstone

BASE = 0x140000000
CODE_LOW = 0x140001000
CODE_HIGH = 0x144665000
DATA_HIGH = 0x153000000

TYPE_NAME = re.compile(
    rb"(?:protobuf|eadp|client)\.[A-Za-z0-9_.]{4,90}\x00")
FIELD_LINE = re.compile(r"^%s\s+([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$")
NUMERIC = re.compile(r"^(?:0x[0-9a-fA-F]+|[0-9]+)$")

WIRE_KINDS = {0: "varint", 1: "fixed64", 2: "message", 5: "fixed32"}

KIND_HINTS = [("[", "repeated"), ('"%s"', "string"), ("%llu", "uint64"),
              ("%lld", "int64"), ("%llx", "fixed64"), ("%u", "uint32"),
              ("%d", "int32"), ("%f", "float"), ("%s", "message")]


def hint_of(pattern: str) -> str:
    for marker, name in KIND_HINTS:
        if marker in pattern:
            return name
    return ""


class Image:
    def __init__(self, path):
        self.data = Path(path).read_bytes()
        self.engine = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64)

    def at(self, va: int, size: int) -> bytes:
        return self.data[va - BASE:va - BASE + size]

    def string(self, va: int) -> str:
        raw = self.at(va, 200).split(b"\x00")[0]
        try:
            return raw.decode("ascii")
        except UnicodeDecodeError:
            return ""

    def table_after(self, end: int) -> list:
        """Method pointers following a name, past any padding.

        The table has to start in the alignment padding itself. A
        type whose methods were stripped has none, and scanning on
        would find the next type's table and describe this message
        with that one's fields.
        """
        found = []
        start = (end + 7) // 8 * 8
        for offset in range(start, start + 600, 8):
            word = struct.unpack_from("<Q", self.data, offset - BASE)[0]
            if CODE_LOW <= word < CODE_HIGH:
                if not found and offset - end > 8:
                    break
                found.append(word)
                if len(found) >= 6:
                    break
            elif found:
                break
        return found

    def function_size(self, va: int, cap: int = 0x3000) -> int:
        body = self.at(va, cap)
        end = body.find(b"\xcc\xcc")
        return end if end > 0 else cap

    def tags_in(self, va: int) -> list:
        """Tag constants the parser accepts.

        A tag reaches the code two ways: compared against the tag
        the reader just pulled, or handed to the try-consume helper
        in edx. Taking any immediate at all picks up unrelated
        constants and shifts every field by one.
        """
        size = self.function_size(va)
        seen = []
        pending = None
        for insn in self.engine.disasm(self.at(va, size), va):
            parts = insn.op_str.split(", ")
            value = parts[1] if len(parts) == 2 else ""
            number = int(value, 0) if NUMERIC.match(value) else None
            if insn.mnemonic == "mov" and parts and parts[0] == "edx":
                pending = number
                continue
            if insn.mnemonic == "call":
                if pending is not None and self._is_tag(pending):
                    if pending not in seen:
                        seen.append(pending)
                pending = None
                continue
            if insn.mnemonic == "cmp" and number is not None:
                if self._is_tag(number) and number not in seen:
                    seen.append(number)
        return seen

    @staticmethod
    def _is_tag(number: int) -> bool:
        if number is None or number < 8 or number > 0x3FF:
            return False
        return (number & 7) in WIRE_KINDS

    def strings_in(self, va: int) -> list:
        """Format strings the printer points at, in order."""
        size = self.function_size(va)
        body = self.at(va, size)
        found = []
        for match in re.finditer(rb"[\x48\x4c]\x8d[\x05\x0d\x15\x1d\x25\x2d"
                                 rb"\x35\x3d]", body):
            offset = match.start()
            if offset + 7 > len(body):
                continue
            disp = struct.unpack_from("<i", body, offset + 3)[0]
            target = va + offset + 7 + disp
            if CODE_HIGH <= target < DATA_HIGH:
                text = self.string(target)
                if text:
                    found.append(text)
        return found


VARINT_HINTS = {"uint64", "int64", "int32", "uint32", "varint", "bool"}
LENGTH_HINTS = {"string", "message", "repeated", "bytes"}


def fits(hint: str, wire: str) -> bool:
    """Whether a printed field could be carried by this wire type."""
    if wire == "varint":
        return hint in VARINT_HINTS or hint == ""
    if wire == "message":
        return hint in LENGTH_HINTS or hint == ""
    if wire == "fixed32":
        return hint in ("float", "fixed32", "")
    return hint in ("fixed64", "int64", "uint64", "")


def fields_of(image: Image, table: list):
    """Pair the parser's tags with the printer's names.

    Tags are the authority on number and wire type, so they are
    sorted into field order. Names are then walked in printed order
    and attached to the next tag that could carry them, which keeps
    the two aligned when a printer omits a field.
    """
    tags = image.tags_in(table[3]) if len(table) > 3 else []
    ordered = sorted({tag >> 3: tag for tag in tags}.values())
    names = []
    if len(table) > 4:
        for text in image.strings_in(table[4]):
            match = FIELD_LINE.match(text)
            if match:
                names.append((match.group(1), hint_of(match.group(2))))

    fields = []
    cursor = 0
    for tag in ordered:
        number = tag >> 3
        wire = WIRE_KINDS.get(tag & 7, "bytes")
        name, hint = "", ""
        if cursor < len(names) and fits(names[cursor][1], wire):
            name, hint = names[cursor]
            cursor += 1
        fields.append((number, name, wire, hint))
    return fields, cursor


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("image")
    parser.add_argument("--out", default="data/bf2042.proto")
    args = parser.parse_args()

    image = Image(args.image)
    lines = ["// Recovered from the running game by tools/extract_proto.py",
             "// Numbers come from each message's parser, names from its",
             "// debug printer. A blank name means the printer was absent.",
             ""]
    described = 0
    total_fields = 0
    named_fields = 0
    for match in TYPE_NAME.finditer(image.data):
        name = match.group()[:-1].decode("ascii")
        table = image.table_after(BASE + match.end())
        if len(table) < 4:
            continue
        fields, _named = fields_of(image, table)
        if not fields:
            continue
        described += 1
        total_fields += len(fields)
        lines.append(f"message {name} {{")
        for number, field, wire, hint in fields:
            label = field or f"field{number}"
            if field:
                named_fields += 1
            kind = hint or wire
            lines.append(f"    {kind} {label} = {number};")
        lines.append("}")
        lines.append("")
    Path(args.out).write_text("\n".join(lines))
    print(f"{described} messages, {total_fields} fields, "
          f"{named_fields} named -> {args.out}")


if __name__ == "__main__":
    main()
