"""Write the types match scripts are checked against, from a live match.

The game lists every action, value, event and enum of its Portal engine
with the types they take. This reads those lists through the debugger and
writes scripting/types/bf2042.d.ts. Only needed again if the game changes.

Needs a server in a Portal mode, such as ModBuilderCustom0:
    python3 -m tools.script_types
"""
import argparse
import json
from pathlib import Path
import re
import socket
import struct

from tools.repl import HOST, _reply

TARGET = Path(__file__).parents[1] / "scripting/types/bf2042.d.ts"
SERVER_PORT = 9998
TIMEOUT_S = 20
BLOCK = 0x400
MAX_NAME = 128

# where things are. dll/runtime/script_engine.inc has the same layout
ENGINE = 0x145f7c620
DATA = 0x18
TYPES, VALUES, EVENTS, ENUMS, ACTIONS = 0x20, 0x28, 0x60, 0x58, 0x68
LIST_ITEMS, LIST_MERGED, LIST_IS_MERGED = 0x20, 0x28, 0x44
NAME, INNER, FUNCTION = 0x18, 0x40, 0x48
OVERLOADS, SIGNATURE_TAKES, SIGNATURE_RETURNS = 0x18, 0x18, 0x28
CHECK_TARGET = 0x20
CHECK_TYPE, CHECK_ENUM = 0x144e37120, 0x144e37160
EVENT_ARGUMENT_SIZE = 0x10
ENUM_PART_SIZE = 0x20

LUA_TYPES = {"Number": "number", "Boolean": "boolean", "String": "string",
             "Variable": "Value"}
# the engine only says these are lists, not of what
LISTS = {
    "AllPlayers": "Player", "AllVehicles": "Vehicle", "AllMCOMs": "MCOM",
    "AllCapturePoints": "CapturePoint", "AllAmmoBoxes": "AmmoBox",
    "GetPlayersOnPoint": "Player", "GetAllPlayersInVehicle": "Player",
}
# scripts' own functions all take it, the game's do not. scripting/build.mjs
# leaves it out where the two meet
THIS = "this: unknown"
HEAD = """\
// The game's own functions, made by tools/script_types.py. Do not edit.

/** @noSelf */
declare namespace mod {
"""
TAIL = """
    // Lists are plain arrays here. These are for scripts from Battlefield 6.
    function CountOf(list: readonly unknown[]): number;
    function ValueInArray<T>(list: readonly T[], index: number): T;
    function RandomValueInArray<T>(list: readonly T[]): T | undefined;
}

/** Writes to the server's log. */
declare function print(this: void, ...words: unknown[]): void;
declare function setTimeout(this: void, run: (this: void) => void, milliseconds?: number): number;
declare function clearTimeout(this: void, id: number): void;
"""


class Memory:
    """The server's memory, read once per block."""

    def __init__(self, link):
        self.link = link
        self.blocks = {}

    def ask(self, at, size):
        self.link.sendall(f"read {at:x} {size:x}\n".encode())
        said = _reply(self.link, TIMEOUT_S).decode("utf-8", "replace")
        rows = re.findall(r"[0-9A-F]{16}: ((?:[0-9a-f]{2} ?)+)", said)
        return bytes.fromhex("".join(rows))

    def block(self, at):
        if at not in self.blocks:
            self.blocks[at] = self.ask(at, BLOCK)
            if len(self.blocks[at]) != BLOCK:
                raise SystemExit(f"cannot read {at:x}. did the match end?")
        return self.blocks[at]

    def read(self, at, size):
        first = at - at % BLOCK
        blocks = range(first, at + size, BLOCK)
        return b"".join(map(self.block, blocks))[at - first:][:size]

    def pointer(self, at):
        return struct.unpack("<Q", self.read(at, 8))[0]

    def text(self, at):
        return self.read(at, MAX_NAME).split(b"\0")[0].decode("ascii")

    def name(self, item):
        return self.text(self.pointer(item + NAME))

    def count(self, array):
        return struct.unpack("<I", self.read(array - 4, 4))[0] & 0x7FFFFFFF

    def array(self, at):
        return [self.pointer(at + 8 * i) for i in range(self.count(at))]

    def items(self, listed):
        if self.read(listed + LIST_IS_MERGED, 1)[0]:
            listed = self.pointer(listed + LIST_MERGED)
        return self.array(self.pointer(listed + LIST_ITEMS))


def type_name(name):
    return LUA_TYPES.get(name, name)


def argument(memory, check):
    """What one argument may be: its name and its type."""
    kind, target = memory.pointer(check), memory.pointer(check + CHECK_TARGET)
    if kind not in (CHECK_TYPE, CHECK_ENUM):
        return "value", "Value"
    name = memory.name(target)
    return argument_name(name), type_name(name)


def argument_name(name):
    return name.lower() if name.isupper() else name[0].lower() + name[1:]


def arguments(pairs):
    """Written out, with a number behind names that come up twice."""
    names = [name for name, _ in pairs]
    return ", ".join(
        f"{name}{names[:i].count(name) + 1 if names.count(name) > 1 else ''}"
        f": {kind}" for i, (name, kind) in enumerate(pairs))


def functions(memory, listed, like):
    """Every function of a list, apart from the engine's built-ins."""
    items = {memory.name(item): item for item in memory.items(listed)}
    wanted = memory.pointer(items[like])
    for name, item in sorted(items.items()):
        if memory.pointer(item) != wanted or not memory.pointer(item + FUNCTION):
            continue
        overloads = memory.pointer(item + INNER)
        if not overloads:       # an action that takes nothing
            yield name, None
            continue
        for signature in memory.array(memory.pointer(overloads + OVERLOADS)):
            yield name, signature


def signature_line(memory, name, signature, is_value):
    if not signature:
        return f"    function {name}(): void;\n"
    checks = memory.array(memory.pointer(signature + SIGNATURE_TAKES))
    takes = arguments([argument(memory, check) for check in checks])
    gives = "void"
    if is_value:
        returned = memory.pointer(signature + SIGNATURE_RETURNS)
        gives = type_name(memory.name(returned))
    if gives == "Array":
        gives = LISTS[name] + "[]"
    return f"    function {name}({takes}): {gives};\n"


def event_line(memory, event):
    at = memory.pointer(event + INNER)
    pairs = []
    for i in range(memory.count(at)):
        what = memory.pointer(at + i * EVENT_ARGUMENT_SIZE)
        name = memory.name(what)
        kind = memory.name(memory.pointer(what + INNER))
        pairs.append((argument_name(name), type_name(kind)))
    return (f"        type {memory.name(event)} = "
            f"({', '.join(filter(None, [THIS, arguments(pairs)]))})"
            " => void | Promise<void>;\n")


def enum_lines(memory, enum):
    name, parts = memory.name(enum), memory.pointer(enum + INNER)
    items = [memory.name(item) for i in range(memory.count(parts))
             for item in memory.items(memory.pointer(parts + i * ENUM_PART_SIZE))]
    yield f"    interface {name} {{ readonly __{name}: never }}\n"
    yield f"    const {name}: {{\n"
    for item in sorted(set(items)):
        # names such as "A-91" are only allowed in quotes
        key = item if item.isidentifier() else json.dumps(item)
        yield f"        readonly {key}: {name};\n"
    yield "    };\n"


def declarations(memory, data):
    def listed(which):
        return memory.pointer(data + which)

    yield HEAD
    enums = memory.items(listed(ENUMS))
    for item in memory.items(listed(TYPES)):
        name = memory.name(item)
        if name not in LUA_TYPES and name != "Array":
            yield f"    interface {name} {{ readonly __{name}: never }}\n"
    yield "    type Value = number | boolean | string | object;\n"
    yield "\n    // What a script can export, and what it is told.\n"
    yield "    namespace events {\n"
    for event in memory.items(listed(EVENTS)):
        yield event_line(memory, event)
    yield f"        type OngoingGlobal = ({THIS}) => void;\n    }}\n\n"
    for which, like in ((ACTIONS, "Kill"), (VALUES, "CreateVector")):
        for name, signature in functions(memory, listed(which), like):
            yield signature_line(memory, name, signature, which == VALUES)
        yield "\n"
    for enum in enums:
        yield from enum_lines(memory, enum)
    yield TAIL


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--port", type=int, default=SERVER_PORT)
    port = parser.parse_args().port
    with socket.create_connection((HOST, port), timeout=TIMEOUT_S) as link:
        _reply(link, TIMEOUT_S)
        memory = Memory(link)
        engine = memory.pointer(ENGINE)
        if not engine:
            raise SystemExit("no Portal engine: start a ModBuilder mode first")
        text = "".join(declarations(memory, memory.pointer(engine - 8 + DATA)))
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(text, encoding="ascii")
    print(f"{TARGET}: {text.count('    function ')} signatures, "
          f"{text.count('        type On')} events")


if __name__ == "__main__":
    main()
