"""List maps from the game's mods folder in the menu.

A mod makes a map with a file `Overlays/<mod>/maps/<Name>.map`. Its
first line names the stock map it starts out as, such as `mp_ridge`,
and its second is the title that players see. A third line may name the
modes it has, such as `ConquestSmall0`, with spaces between; without
one it has all of its stock map's. A fourth may say where the map is,
and a fifth is for the explorer. A sixth names the two factions that
fight on it, behind a folder that is for the explorer, in the order of
the teams. In Breakthrough team 1 attacks. Behind them it says
`soldiers` when those have looks of their own. Each line
after that is a text of the map's own, such as the name of a faction: its
id, then the words.

The menu shows what the backend tells it, so each map gets the records
its stock map has: one for every mode, a title, and a place in the
same playlists.
"""
import re
import zlib
from dataclasses import dataclass
from pathlib import Path

from .arena import FACTIONS, OUTFITS
from ..protobuf.codec import Field, Message, ProtobufError, WireType

MODS, OFF = "Overlays", ("_", ".")
BLUEPRINT, BLUEPRINT_MODES, MODE_ENTRY = "blueprints", 3, 2
ENTRY_MAP, ENTRY_MODE = 1, 3
ROTATION, ROTATION_ENTRY, ROTATION_MODE = 10, 1, 6
TEXT_ID, TEXT, TEXT_KIND = 1, 2, 3
PLAIN_TEXT = 201
STAMP, STAMP_BITS = 1, 0x7FFFFFFF
SIDES_LINE, TEXTS_LINE = 5, 6
TEAMS, SOLDIERS = 2, "soldiers"
# the game's green and red team, whose outfits the map replaces.
# it goes by their place in its list of outfits
WORN = (1, 2)
STOCK_TITLE = re.compile(rb"ID_LVL_[A-Z0-9_]+")
PICTURE_TITLE = re.compile(rb"title=[^&]*")


@dataclass(frozen=True)
class OwnMap:
    name: str
    like: str
    title: str
    modes: tuple = ()
    place: str = ""
    texts: tuple = ()
    sides: tuple = ()
    has_soldiers: bool = False

    @property
    def title_id(self) -> str:
        return f"ID_ARRIVAL_MAP_{self.name.upper()}"

    @property
    def place_id(self) -> str:
        return f"ID_ARRIVAL_PLACE_{self.name.upper()}"


def faction_number(name: str) -> int:
    """The game's number for a faction, made from its name. It is
    signed, as the game's own are sent."""
    number = 5381
    for byte in f"BFFactionId_{name}".encode():
        number = (number * 33 ^ byte) & 0xFFFFFFFF
    return number - (1 << 32) if number >> 31 else number


def map_factions(game_dir, name: str) -> tuple:
    """The factions that fight on a map, by team, or nothing when it
    is the usual ones."""
    own = _named(game_dir, name)
    return tuple(faction_number(side) for side in own.sides) if own else ()


def team_settings(game_dir, name: str) -> dict:
    """What a match on a map has for its teams in place of the usual,
    by the names of the Arena's settings."""
    own = _named(game_dir, name)
    if own is None or not own.sides:
        return {}
    settings = {FACTIONS: map_factions(game_dir, name)}
    if own.has_soldiers:
        settings[OUTFITS] = WORN
    return settings


def _named(game_dir, name: str):
    if game_dir is None or not name:
        return None
    return next((own for own in find_maps(game_dir)
                 if own.name.lower() == name.lower()), None)


def find_maps(game_dir) -> list:
    """The maps of every mod that is on."""
    found = {}
    folder = Path(game_dir) / MODS
    for path in sorted(folder.glob("*/maps/*.map")):
        if path.parent.parent.name.startswith(OFF):
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
        like, title, modes, place = (line.strip()
                                     for line in (lines + ["", "", ""])[:4])
        texts = [line.strip().partition(" ") for line in lines[TEXTS_LINE:]]
        texts = tuple((name, words.strip()) for name, _, words in texts
                      if words.strip())
        sides = "".join(lines[SIDES_LINE:TEXTS_LINE]).split()[1:]
        if like:
            found[path.stem.lower()] = OwnMap(path.stem, like,
                                              title or path.stem,
                                              tuple(modes.split()), place,
                                              texts, tuple(sides[:TEAMS]),
                                              SOLDIERS in sides[TEAMS:])
    return list(found.values())


def _changed(raw: bytes, change) -> bytes:
    """The same message with `change` applied to every string in it."""
    try:
        message = Message.parse(raw)
    except ProtobufError:
        return change(raw)
    if not message.fields or message.to_bytes() != raw:
        return change(raw)
    for field in message.fields:
        if field.wire_type == WireType.LENGTH:
            field.value = _changed(bytes(field.value), change)
    return message.to_bytes()


def _is_wanted(raw: bytes, own: OwnMap, mode_field: int) -> bool:
    """Whether an entry is the stock map's, in a mode that ours has too."""
    entry = Message.parse(raw)
    if entry.text(ENTRY_MAP).lower() != own.like.lower():
        return False
    return not own.modes or entry.text(mode_field) in own.modes


def _with_copies(fields: list, number: int, own: OwnMap, mode_field: int,
                 copy) -> list:
    """The fields, with a copy behind each entry of the stock map."""
    out = []
    for field in fields:
        out.append(field)
        if field.number == number and _is_wanted(bytes(field.value), own,
                                                 mode_field):
            out.append(Field(number, WireType.LENGTH,
                             copy(bytes(field.value))))
    return out


def _mode_entry(own: OwnMap):
    title = own.title_id.encode()

    def change(text: bytes) -> bytes:
        text = STOCK_TITLE.sub(title, text)
        return PICTURE_TITLE.sub(b"title=" + title, text)

    def copy(raw: bytes) -> bytes:
        entry = Message.parse(_changed(raw, change))
        entry.set_text(ENTRY_MAP, own.name)
        return entry.to_bytes()
    return copy


def _rotation_entry(own: OwnMap):
    def copy(raw: bytes) -> bytes:
        entry = Message.parse(raw)
        entry.set_text(ENTRY_MAP, own.name)
        return entry.to_bytes()
    return copy


def _add_to_blueprints(store, own: OwnMap) -> int:
    added = 0
    for record in store.list(BLUEPRINT):
        root = Message.parse(bytes(record.payload))
        modes = root.message(BLUEPRINT_MODES)
        if modes is None:
            continue
        before = len(modes.fields)
        modes.fields = _with_copies(modes.fields, MODE_ENTRY, own,
                                    ENTRY_MODE, _mode_entry(own))
        added += len(modes.fields) - before
        root.set(BLUEPRINT_MODES, modes.to_bytes(), WireType.LENGTH)
        store.put(BLUEPRINT, record.identifier, root.to_bytes())
    return added


def _add_to_mixes(store, own: OwnMap) -> int:
    added = 0
    for record in store.list("mixes"):
        mix = Message.parse(bytes(record.payload))
        rotation = mix.message(ROTATION)
        if rotation is None:
            continue
        before = len(rotation.fields)
        rotation.fields = _with_copies(rotation.fields, ROTATION_ENTRY, own,
                                       ROTATION_MODE, _rotation_entry(own))
        if len(rotation.fields) == before:
            continue
        added += 1
        mix.set(ROTATION, rotation.to_bytes(), WireType.LENGTH)
        store.put("mixes", record.identifier, mix.to_bytes())
    return added


def _add_text(store, identifier: str, words: str):
    text = Message()
    text.set_text(TEXT_ID, identifier)
    text.set_text(TEXT, words)
    text.set(TEXT_KIND, PLAIN_TEXT)
    store.put("translations", identifier, text.to_bytes())


def _add_texts(store, own: OwnMap):
    texts = [(own.title_id, own.title), *own.texts]
    if own.place:
        texts.append((own.place_id, own.place))
    for name, words in texts:
        _add_text(store, name, words)
    # the game keeps texts until their stamp is another one, so
    # other words have to make another stamp
    words = repr(texts).encode()
    for record in store.list("translations_stamp"):
        stamp = Message.parse(bytes(record.payload))
        before = stamp.first(STAMP, 0)
        stamp.set(STAMP, zlib.crc32(words, before) & STAMP_BITS or 1)
        store.put("translations_stamp", record.identifier, stamp.to_bytes())


def add_maps(store, game_dir, level_paths: dict) -> list:
    """List every map of our own, and say where each one's level is."""
    listed = []
    for own in find_maps(game_dir):
        stock = next((name for name in level_paths
                      if name.lower() == own.like.lower()), None)
        if stock is None or own.name in level_paths:
            print(f"content: {own.name} is made from {own.like}, "
                  f"which cannot be listed")
            continue
        level_paths[own.name] = re.sub(re.escape(stock), own.name,
                                       level_paths[stock], flags=re.I)
        modes, mixes = _add_to_blueprints(store, own), _add_to_mixes(store, own)
        _add_texts(store, own)
        listed.append(f"{own.title} ({modes} modes, {mixes} playlists)")
    return listed
