#!/usr/bin/env python3
"""Check that a map from a mod is listed and can be picked.

    python3 -m tools.verify_own_maps
"""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.blaze.gamemanager import (ARENA_FILE,              # noqa: E402
                                      SERVER_ARENA_FILE,
                                      write_reset_recipe)
from server.blaze.matchmaking import asked_index, load_mix     # noqa: E402
from server.content import ContentStore, arena                 # noqa: E402
from server.content.maps import add_maps, map_factions         # noqa: E402
from server.protobuf.codec import Message                      # noqa: E402
from tools.selfhost import LEVEL_PATHS                         # noqa: E402

BREAKTHROUGH = ("1748432994856_b15d815709c521c0347a86f85d981f76fe8e0384"
                "9a7e19899a358cf2d1897d61")
STOCK, NAME, TITLE = "MP_Ridge", "MP_Beach", "Beach"
PLACE = "Vice City, Leonida"
FACTION_ID, FACTION = "ID_LOBBY_NORTH_ARMY", "Northern Union"
ONE_MODE_MAP, ONLY_MODE = "MP_Empty", "ConquestSmall0"
PATH = "Season01/Game/Levels/MP_Beach/MP_Beach"
MODES_AT, ENTRY, MAP, MODE = 3, 2, 1, 2


def modes(store, name: str) -> list:
    """The modes the menu knows a map in."""
    root = Message.parse(bytes(store.list("blueprints")[0].payload))
    entries = [Message.parse(bytes(field.value))
               for field in root.message(MODES_AT).fields
               if field.number == ENTRY]
    return [entry.text(MODE) for entry in entries if entry.text(MAP) == name]


def stamp_with(words: str) -> int:
    """What texts are stamped with when a map has these words."""
    store = ContentStore()
    store.load(ROOT / "data" / "content.bfa")
    with tempfile.TemporaryDirectory() as folder:
        maps = Path(folder) / "Overlays" / "beach" / "maps"
        maps.mkdir(parents=True)
        (maps / f"{NAME}.map").write_text(
            f"mp_ridge\n{TITLE}\n\n\n\n\n{FACTION_ID} {words}\n")
        add_maps(store, folder, dict(LEVEL_PATHS))
    stamp = store.list("translations_stamp")[0]
    return Message.parse(bytes(stamp.payload)).first(1, 0)


def match_factions(store, folder: str, name: str) -> list:
    """The factions in the settings that client and server are given."""
    world = SimpleNamespace(game_dir=folder, pinned_arena="", content=store)
    game = SimpleNamespace(
        game_id=1, mode="ConquestSmall", attributes={},
        dedicated_attributes={"levelPath": f"Levels/{name}/{name}",
                              "layerInclusion": "GameMode=ConquestSmall0"})
    assert write_reset_recipe(world, game)
    client = (Path(folder) / ARENA_FILE).read_text()
    server = (Path(folder) / SERVER_ARENA_FILE).read_text().split("\n")[2]
    return [line for text in (client, server)
            for line in arena.decode(bytes.fromhex(text)).splitlines()
            if line.startswith((arena.FACTIONS, arena.OUTFITS))]


def main():
    store, paths = ContentStore(), dict(LEVEL_PATHS)
    store.load(ROOT / "data" / "content.bfa")
    stock_modes = modes(store, STOCK)
    before = len(load_mix(store, BREAKTHROUGH).rotation)
    with tempfile.TemporaryDirectory() as folder:
        for mod in ("beach", "_off"):
            maps = Path(folder) / "Overlays" / mod / "maps"
            maps.mkdir(parents=True)
            name = NAME if mod == "beach" else "MP_Other"
            (maps / f"{name}.map").write_text(
                f"mp_ridge\n{TITLE}\n\n{PLACE}\nmods/{mod}/menu\n"
                "mods/teams QuandalianKingdom FactionRUS soldiers\n"
                f"{FACTION_ID} {FACTION}\n")
        # a map that has only one of its stock map's modes
        one = Path(folder) / "Overlays" / "empty" / "maps"
        one.mkdir(parents=True)
        (one / f"{ONE_MODE_MAP}.map").write_text(
            f"mp_ridge\nEmpty\n{ONLY_MODE}\n")
        listed = add_maps(store, folder, paths)
        sides = [map_factions(folder, name)
                 for name in (NAME, ONE_MODE_MAP, STOCK)]
        given, usual = (match_factions(store, folder, name)
                        for name in (NAME, STOCK))

    mix = load_mix(store, BREAKTHROUGH)
    index = asked_index(mix, {"DESIRED_LEVELS": NAME})
    record = store.get("translations", "ID_ARRIVAL_MAP_MP_BEACH")
    place = store.get("translations", "ID_ARRIVAL_PLACE_MP_BEACH")
    faction = store.get("translations", FACTION_ID)
    checks = {
        "other texts have another stamp, so that the game takes them":
            stamp_with("Union") != stamp_with("Onion"),
        "the same texts have the same one":
            stamp_with("Union") == stamp_with("Union"),
        "both maps are listed, and none of a mod that is off":
            len(listed) == 2,
        "a map with one mode is listed in that alone":
            modes(store, ONE_MODE_MAP) == ["ConquestSmall"],
        "and is in no playlist of another mode":
            asked_index(mix, {"DESIRED_LEVELS": ONE_MODE_MAP}) is None,
        "it has every mode its stock map has":
            stock_modes and modes(store, NAME) == stock_modes,
        "the stock map keeps its own": modes(store, STOCK) == stock_modes,
        "the playlist has one more map": len(mix.rotation) == before + 1,
        "picking it finds it": index is not None
            and mix.rotation[index]["map"] == NAME,
        "its level is found": paths.get(NAME) == PATH,
        "its title is sent": record is not None
            and Message.parse(bytes(record.payload)).text(2) == TITLE,
        "its place is sent": place is not None
            and Message.parse(bytes(place.payload)).text(2) == PLACE,
        "its factions have the game's numbers, and others none":
            sides == [(-86078750, -1345154873), (), ()],
        "client and server are told its factions and outfits": given == [
            f"{arena.FACTIONS} = 0, 1: -86078750, 2: -1345154873",
            f"{arena.OUTFITS} = 0, 1: 1, 2: 2"] * 2,
        "a stock map keeps the US and RU": usual == [
            f"{arena.FACTIONS} = 0, 1: 753847964, 2: -1345154873"] * 2,
        "its factions' names are sent": faction is not None
            and Message.parse(bytes(faction.payload)).text(2) == FACTION,
    }
    for name, passed in checks.items():
        print(f"  {'ok  ' if passed else 'FAIL'} {name}")
    print("PASS" if all(checks.values()) else "MISMATCH", listed)
    raise SystemExit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
