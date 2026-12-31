"""Playlists of our own, added beside the ones EA left behind.

The play menu is content: a collection of tiles, each naming the mix
it queues for, and a mix holding the maps, the mode and the player
count. EA's last menu has no 2042 Rush, only Rush under Bad Company
2's factions, though the maps, the mode and the menu text all still
ship with the game.

A new playlist is built from EA's standard Breakthrough as the
pattern: the same records with the maps, mode, names and ids
replaced. The archive on disk stays as it was preserved.
"""
import hashlib

from ..protobuf.codec import Field, Message, ProtobufError, WireType

# EA's standard Breakthrough: the mix, and its tile in the menu
PATTERN_MIX = ("1748432994856_b15d815709c521c0347a86f85d981f76fe8e0384"
               "9a7e19899a358cf2d1897d61")
PATTERN_TILE = "2_0_Multiplayer"

MIX_ID, MIX_NAME, MIX_SETTINGS, MIX_ROTATION = 1, 3, 9, 10
ROTATION_ENTRY = 1
MAP, MODE, PLAYERS, ROUNDS, VARIANT = 1, 2, 3, 4, 6
SETTING_NAME = 1
SECTION, SECTION_INDEX, SECTION_HEADER, TILE = 5, 1, 2, 3
TILE_ID = 1

# the mix's settings that belong to every mode
SHARED_SETTINGS = ("Spawnbalancing_AIToHumanRatio", "Spawnbalancing_Enable",
                   "FactionID_PerTeam")

RUSH_TAG = "rushpvevp"
RUSH_PLAYERS = 64
# 2042's own maps, each of which Portal lists with a Rush layer
RUSH_MAPS = (
    "MP_Orbital", "MP_Hourglass", "MP_Kaleidoscope", "MP_Irreversible",
    "MP_Discarded", "MP_LongHaul", "MP_TheWall", "MP_Ridge", "MP_Drained",
    "MP_LightsOut", "MP_Boulder", "MP_Scarred", "MP_Stadium",
    "MP_Cassava", "MP_Salem",
)
RUSH_SECTION = 3
RUSH_TILE = "3_1_Multiplayer"
RUSH_TILE_TEXT = {
    "ID_ARRIVAL_PLAYSTYLE_BREAKTHROUGH_DESC": "ID_ARRIVAL_PLAYSTYLE_RUSH",
    "ID_ARRIVAL_PLAYSTYLE_2042_BT_32V32_MODE":
        "ID_ARRIVAL_EXP_RUSH_LRG_MODE",
    "ID_ARRIVAL_PLAYSTYLE_BREAKTHROUGH_DESC2":
        "ID_ARRIVAL_PLAYSTYLE_RUSH_DESC",
    "[BB_PREFIX]/kingston/mix/KIN_S3_ESC_BT-aa475009.png":
        "[BB_PREFIX]/kingston/mix/PROD_S5_Action_4-39c472fb.png",
}
# the section EA keyed as rush holds Team Deathmatch alone
RUSH_SECTION_TEXT = {
    "ID_ARRIVAL_PLAYSTYLE_TEAMDEATHMATCH": "ID_ARRIVAL_PLAYSTYLE_RUSH_TDM",
}


def rush_mix_id() -> str:
    """Shaped as EA's are, and the same on every start."""
    digest = hashlib.sha256(b"kingston rush 2042").hexdigest()
    return f"{PATTERN_MIX.partition('_')[0]}_{digest}"


def _replaced(raw: bytes, table: dict) -> bytes:
    """The same message with whole string fields swapped, at any
    depth. Everything else is written back byte for byte."""
    if raw in table:
        return table[raw]
    try:
        message = Message.parse(raw)
    except ProtobufError:
        return raw
    if message.to_bytes() != raw:
        return raw
    for field in message.fields:
        if field.wire_type == WireType.LENGTH:
            field.value = _replaced(bytes(field.value), table)
    return message.to_bytes()


def _table(pairs: dict) -> dict:
    return {old.encode(): new.encode() for old, new in pairs.items()}


def _rush_mix(pattern: bytes) -> bytes:
    renamed = _replaced(pattern, _table({
        PATTERN_MIX: rush_mix_id(),
        "Breakthrough": "Rush",
        "breakthroughpvevp": RUSH_TAG,
    }))
    mix = Message.parse(renamed)
    shared = {name.encode() for name in SHARED_SETTINGS}
    mix.fields = [field for field in mix.fields
                  if field.number != MIX_SETTINGS
                  or Message.parse(field.value).first(SETTING_NAME) in shared]
    rotation = mix.message(MIX_ROTATION)
    rest = [field for field in rotation.fields
            if field.number != ROTATION_ENTRY]
    entries = []
    for name in RUSH_MAPS:
        entry = Message()
        entry.set_text(MAP, name)
        entry.set_text(MODE, "Rush")
        entry.set(PLAYERS, RUSH_PLAYERS)
        entry.set(ROUNDS, 1)
        entry.set_text(VARIANT, "Rush0")
        entries.append(Field(ROTATION_ENTRY, WireType.LENGTH,
                             entry.to_bytes()))
    rotation.fields = entries + rest
    mix.set(MIX_ROTATION, rotation.to_bytes(), WireType.LENGTH)
    return mix.to_bytes()


def _find_tile(menu: Message, tile_id: str):
    """The section holding a tile, and the tile's bytes."""
    for section in menu.fields:
        if section.number != SECTION:
            continue
        for field in Message.parse(section.value).fields:
            if field.number == TILE and \
                    Message.parse(field.value).text(TILE_ID) == tile_id:
                return section, bytes(field.value)
    return None, b""


def _with_rush_tile(raw: bytes) -> bytes:
    """EA's menu with a Rush tile after Team Deathmatch."""
    menu = Message.parse(raw)
    _, pattern = _find_tile(menu, PATTERN_TILE)
    if pattern == b"" or _find_tile(menu, RUSH_TILE)[0] is not None:
        return raw
    tile = _replaced(pattern, _table({
        PATTERN_TILE: RUSH_TILE,
        f"{PATTERN_TILE}_0": f"{RUSH_TILE}_0",
        PATTERN_MIX: rush_mix_id(),
        **RUSH_TILE_TEXT,
    }))
    for field in menu.fields:
        if field.number != SECTION:
            continue
        section = Message.parse(field.value)
        if section.first(SECTION_INDEX) != RUSH_SECTION:
            continue
        for part in section.fields:
            if part.number == SECTION_HEADER:
                part.value = _replaced(bytes(part.value),
                                       _table(RUSH_SECTION_TEXT))
        last = max(at for at, part in enumerate(section.fields)
                   if part.number == TILE)
        section.fields.insert(last + 1, Field(TILE, WireType.LENGTH, tile))
        field.value = section.to_bytes()
    return menu.to_bytes()


def add_playlists(store) -> list:
    """Add our playlists to a loaded store, and name them."""
    pattern = store.get("mixes", PATTERN_MIX)
    if pattern is None:
        return []
    store.put("mixes", rush_mix_id(), _rush_mix(pattern.payload))
    for record in store.list("play_collections"):
        store.put("play_collections", record.identifier,
                  _with_rush_tile(record.payload))
    return ["Rush"]
