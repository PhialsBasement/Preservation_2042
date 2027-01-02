"""Match Arenas: the settings a match is played under, as text files.

An Arena is one file in data/arena, a setting to a line:

    # 64 players and bots a side
    SpawnBalancing_MaxHumanCount = 128
    DiceAI_AllowMixedSquads = true
    MaxPlayerCount_PerTeam = 64
    FactionID_PerTeam = 0, 1: 753847964, 2: -1345154873

A per team setting is its value for every team, then any team that
differs. One with more than the usual three slots says so at the
end, as (18 slots). Anything after a # is a comment.

The names and types are listed in data/mutators.txt. Where the game
has two settings of one name, the name means the one EA's Arenas
carry, and any other is written by its 0x id. The game looks each
id up and writes the value without comparing types, so a wrong one
could write bad data: everything here is checked against that list
before it is encoded.

An Arena replaces the one before it, so it has to carry every
setting the match needs.
"""
import functools
import math
import re
import struct
from dataclasses import dataclass
from pathlib import Path

from ..paths import DATA
from ..protobuf.codec import Field, Message, WireType

MUTATORS = DATA / "mutators.txt"
ARENAS = DATA / "arena"
# Arenas the panel brings along, and the folder it saves edits in,
# which is kept with the careers so an update leaves it alone
EXTRA = Path(__file__).resolve().parent.parent / "panel" / "arena"
EDITED = None
# the DLL reads no more than this
MAX_BYTES = 4096
# every per team value EA sent was sized 3
TEAM_SLOTS = 3
MAX_SLOTS = 256
FACTIONS = "FactionID_PerTeam"
OUTFITS = "SoldierVisualCustomizationOverride_PerTeam"
SLOTS_NOTE =re.compile(r"\((\d+) slots\)$")

# StreamedArena and StreamedMutator field numbers
ARENA_MUTATORS = 1
LIST_ENTRY = 1
MUTATOR_ID = 1
# EA's server closed every Arena with this
ARENA_END = Field(3, WireType.LENGTH,
                  bytes.fromhex("10ffffffffffffffffff01"))
# type name: the value's field number, and what it holds
SCALARS = {"float": (2, "float"), "int": (3, "int"),
           "enumInt": (3, "int"), "bool": (5, "bool")}
SPARSE = {"sparseBool": (6, "bool"), "sparseInt": (7, "int"),
          "sparseEnumInt": (7, "int"), "sparseFloat": (8, "float")}
VALUE_FIELDS = SCALARS | SPARSE
# SpawnBalancing_MaxHumanCount, as EA's own Arena carries it
EA_USES = {0xfe6bd833}


class ArenaError(ValueError):
    """An Arena the game should never be given."""


@dataclass(frozen=True)
class Definition:
    """One setting the game knows."""

    ident: int
    kind: str
    name: str


@functools.lru_cache
def definitions() -> dict:
    """Every known setting, by id."""
    found = {}
    for line in MUTATORS.read_text().splitlines():
        if line.strip() == "" or line.startswith("#"):
            continue
        ident, kind, name = line.split()
        if kind not in VALUE_FIELDS:
            raise ArenaError(f"{name} has unknown type {kind}")
        found[int(ident, 16)] = Definition(int(ident, 16), kind, name)
    return found


def resolve(wanted: str) -> Definition:
    """A setting by name or 0x id."""
    known = definitions()
    if wanted.lower().startswith("0x"):
        try:
            return known[int(wanted, 16)]
        except (KeyError, ValueError):
            raise ArenaError(f"no setting has the id {wanted}") from None
    matches = [d for d in known.values() if d.name == wanted]
    usual = [d for d in matches if d.ident in EA_USES] or matches
    if len(usual) == 1:
        return usual[0]
    if matches:
        ids = " or ".join(f"{d.ident:#010x}" for d in matches)
        raise ArenaError(f"two settings are called {wanted}, use {ids}")
    close = [d.name for d in known.values()
             if d.name.lower() == wanted.lower()]
    hint = f", did you mean {close[0]}" if close else ""
    raise ArenaError(f"no setting is called {wanted}{hint}")


def _parse_scalar(kind: str, text: str):
    text = text.strip()
    if kind == "bool":
        if text.lower() not in ("true", "false"):
            raise ArenaError(f"{text!r} should be true or false")
        return text.lower() == "true"
    try:
        value = int(text, 0) if kind == "int" else float(text)
    except ValueError:
        wants = "a whole number" if kind == "int" else "a number"
        raise ArenaError(f"{text!r} should be {wants}") from None
    if kind == "int" and (value < -(1 << 31) or value >= 1 << 31):
        raise ArenaError(f"{text} needs more than 32 bits")
    if kind == "float":
        if math.isinf(value) or math.isnan(value):
            raise ArenaError(f"{text} should be a finite number")
        try:
            struct.pack("<f", value)
        except OverflowError:
            raise ArenaError(f"{text} is too large") from None
    return value


def _scalar_field(number: int, kind: str, value) -> Field:
    if kind == "float":
        return Field(number, WireType.FIXED32, struct.pack("<f", value))
    return Field(number, WireType.VARINT, int(value))


def _parse_sparse(kind: str, text: str) -> Message:
    """The game's sparse array. Zero values are left off the wire,
    which is how EA sent them."""
    size = TEAM_SLOTS
    note = SLOTS_NOTE.search(text)
    if note:
        size = int(note.group(1))
        text = text[:note.start()]
    first, *rest = text.split(",")
    default = _parse_scalar(kind, first)
    slots = {}
    for part in rest:
        index, _, value = part.partition(":")
        if value == "" or index.strip().isdecimal() is False:
            raise ArenaError(f"{part.strip()!r} should be SLOT: VALUE")
        if int(index) in slots:
            raise ArenaError(f"slot {int(index)} is set twice")
        slots[int(index)] = _parse_scalar(kind, value)
    if size > MAX_SLOTS:
        raise ArenaError(f"{size} slots is past {MAX_SLOTS}")
    if slots and max(slots) >= size:
        raise ArenaError(f"slot {max(slots)} is past the {size} there are")
    message = Message()
    if default:
        message.fields.append(_scalar_field(1, kind, default))
    message.fields.append(Field(2, WireType.VARINT, size))
    for index, value in sorted(slots.items()):
        slot = Message()
        if index:
            slot.fields.append(Field(1, WireType.VARINT, index))
        if value:
            slot.fields.append(_scalar_field(2, kind, value))
        message.fields.append(Field(3, WireType.LENGTH, slot.to_bytes()))
    return message


def _encode_setting(definition: Definition, text: str) -> Field:
    number, kind = VALUE_FIELDS[definition.kind]
    if definition.kind in SPARSE:
        value = Field(number, WireType.LENGTH,
                      _parse_sparse(kind, text).to_bytes())
    else:
        value = _scalar_field(number, kind, _parse_scalar(kind, text))
    body = Message([Field(MUTATOR_ID, WireType.VARINT, definition.ident),
                    value])
    return Field(LIST_ENTRY, WireType.LENGTH, body.to_bytes())


def encode(text: str) -> bytes:
    """An Arena's text as the bytes the game reads."""
    entries, seen = [], set()
    for number, line in enumerate(text.splitlines(), 1):
        line = line.partition("#")[0].strip()
        if line == "":
            continue
        name, _, value = (part.strip() for part in line.partition("="))
        try:
            if "" in (name, value):
                raise ArenaError(f"{line!r} should be NAME = VALUE")
            definition = resolve(name)
            if definition.ident in seen:
                raise ArenaError(f"{name} is set twice")
            entries.append(_encode_setting(definition, value))
        except ArenaError as error:
            raise ArenaError(f"line {number}: {error}") from None
        seen.add(definition.ident)
    if entries == []:
        raise ArenaError("no settings in it")
    raw = Message([Field(ARENA_MUTATORS, WireType.LENGTH,
                         Message(entries).to_bytes()),
                   ARENA_END]).to_bytes()
    if len(raw) > MAX_BYTES:
        raise ArenaError(f"{len(raw)} bytes, the DLL reads {MAX_BYTES}")
    return raw


def _shown_scalar(kind: str, value) -> str:
    if kind == "float":
        number = struct.unpack("<f", value)[0] if value else 0.0
        short = f"{number:g}"
        same = struct.pack("<f", float(short)) == struct.pack("<f", number)
        return short if same else f"{number:.9g}"
    if kind == "bool":
        return "true" if value else "false"
    return str(value - (1 << 64) if value >> 63 else value)


def _shown_value(definition: Definition, body: Message) -> str:
    number, kind = VALUE_FIELDS[definition.kind]
    if definition.kind in SCALARS:
        return _shown_scalar(kind, body.first(number, 0))
    sparse = body.message(number)
    parts = [_shown_scalar(kind, sparse.first(1, 0))]
    for slot in map(Message.parse, sparse.get(3)):
        parts.append(f"{slot.first(1, 0)}: "
                     f"{_shown_scalar(kind, slot.first(2, 0))}")
    size = sparse.first(2, 0)
    note = "" if size == TEAM_SLOTS else f" ({size} slots)"
    return ", ".join(parts) + note


def decode(raw: bytes) -> str:
    """The game's bytes as Arena text, for one out of a capture."""
    known = definitions()
    names = [d.name for d in known.values()]
    lines = []
    for entry in Message.parse(raw).message(ARENA_MUTATORS).fields:
        body = Message.parse(entry.value)
        ident = body.first(MUTATOR_ID, 0)
        if ident not in known:
            raise ArenaError(f"unknown setting {ident:#010x}")
        definition = known[ident]
        value = _shown_value(definition, body)
        if ident in EA_USES or names.count(definition.name) == 1:
            lines.append(f"{definition.name} = {value}")
        else:
            lines.append(f"{ident:#010x} = {value}  # {definition.name}")
    text = "\n".join(lines) + "\n"
    if encode(text) != raw:
        raise ArenaError("this one holds more than the text can say")
    return text


def changed(text: str, teams: dict) -> str:
    """An Arena's text where some settings have other values for the
    teams, in their order."""
    lines = [line for line in text.splitlines()
             if line.partition("=")[0].strip() not in teams]
    for name, values in teams.items():
        slots = ", ".join(f"{team}: {value}"
                          for team, value in enumerate(values, 1))
        lines.append(f"{name} = 0, {slots}")
    return "\n".join(lines) + "\n"


def load(path, teams=None) -> bytes:
    """One Arena file, encoded. Its name is part of any error."""
    try:
        text = Path(path).read_text(encoding="utf-8")
        return encode(changed(text, teams) if teams else text)
    except (ArenaError, UnicodeDecodeError) as error:
        raise ArenaError(f"{Path(path).name}, {error}") from None


def named(name: str, teams=None) -> bytes:
    """An Arena out of data/arena by name, or nothing. A map may have
    settings of its own for its teams."""
    path = find(name)
    return load(path, teams) if path else b""


def find(name: str):
    """The file an Arena is read from, or None. One edited in the
    panel goes before the one it was made from."""
    for folder in filter(None, (EDITED, ARENAS, EXTRA)):
        path = folder / f"{name}.txt"
        if path.is_file():
            return path
    return None


def team_size(raw: bytes, mode: str = "") -> int:
    """How many a side this Arena plays with.

    One that leaves it to the game is taken for what its mode is
    known to have: 64 in Breakthrough and Conquest, 32 in the rest.
    """
    for line in decode(raw).splitlines():
        name, _, value = line.partition("=")
        if name.strip() == "MaxPlayerCount_PerTeam":
            size = value.partition(",")[0].partition("(")[0].strip()
            if size.isdecimal() and 0 < int(size) <= 64:
                return int(size)
    mode = mode.lower()
    large = mode.startswith(("breakthrough", "conquest"))
    return 64 if large and "small" not in mode else 32


def versus(raw: bytes, side: int, bots: int, humans: int,
           fixed: bool = False, mode: str = "") -> bytes:
    """The same Arena with the players on one side and the bots on
    the other. 0 bots means as many as a team has in this mode.

    Usually the sides are just sized to fit, and the game's own
    backfill fills what is left. `fixed` asks for Portal's PvE bots
    instead, which are counted per team.
    """
    other = 3 - side
    bots = bots or team_size(raw, mode)
    wanted = {
        "MaxPlayerCount_PerTeam": f"{bots}, {side}: {humans}",
        "SpawnBalancing_MaxHumanCount": str(humans),
        "Spawnbalancing_AIToHumanRatio": str(bots),
        "SpawnBalancing_Warfare_MaxBackfillAICount": str(bots),
        "Spawnbalancing_PlayerBufferSize": "0",
        "AiBackfillEqualizeForTeams": "false",
        "DiceAI_AllowMixedSquads": "false",
    }
    if fixed:
        wanted |= {
            "SpawnBalancing_Warfare_MaxBackfillAICount": "0",
            "Spawnbalancing_Enable": "false",
            "AiSpawnType": "1",
            "AiMaxCount_PerTeam": f"0, {other}: {bots}",
        }
    return adjust(raw, wanted)


def adjust(raw: bytes, wanted: dict) -> bytes:
    """The same Arena with these settings in place of its own."""
    kept = [line for line in decode(raw).splitlines()
            if line.partition("=")[0].strip() not in wanted]
    return encode("\n".join(kept + [f"{name} = {value}" for name, value
                                    in wanted.items()]))
