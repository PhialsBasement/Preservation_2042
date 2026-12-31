#!/usr/bin/env python3
"""Check that a search gets the map the player picked in the menu.

Every playlist EA left behind is asked for every map it has.

    python3 -m tools.verify_map_choice
"""
import contextlib
import io
from types import SimpleNamespace

from server.blaze.gamemanager import (UNLOADABLE_BUNDLE, chosen_index,
                                      live_match)
from server.blaze.matchmaking import Mix, asked_index
from server.content import ContentStore
from server.content.codec import decode
from server.model import World
from tools.selfhost import resolve_level

from .verify_dedicated import CONTENT_PATH


def loads(level: str) -> bool:
    return not resolve_level(level).startswith(UNLOADABLE_BUNDLE)


def quietly(call, *args):
    """The handlers print what they do; here only the answer matters."""
    with contextlib.redirect_stdout(io.StringIO()):
        return call(*args)


def preserved_mixes() -> list:
    content = ContentStore()
    content.load(CONTENT_PATH)
    return [Mix(record.identifier, decode("mixes", record.payload))
            for record in content.list("mixes")]


def every_map_can_be_picked(mixes) -> int:
    world, picked = World(), 0
    for mix in mixes:
        for level in {entry["map"] for entry in mix.rotation}:
            if not quietly(loads, level):
                continue
            index = quietly(chosen_index, world, mix,
                            {"DESIRED_LEVELS": level})
            got = mix.rotation[index]["map"]
            assert got == level, f"{mix.name}: asked {level}, got {got}"
            picked += 1
    return picked


def a_name_is_understood_however_it_is_written():
    mix = SimpleNamespace(name="test", mix_id="test", rotation=[
        {"map": "MP_Orbital", "variant": "Rush0"},
        {"map": "MP_Ridge", "variant": "Conquest0"},
        {"map": "MP_Ridge", "variant": "Breakthrough0"}])
    ridge, ridge_breakthrough = 1, 2
    for spelling in ("MP_Ridge", "mp_ridge", " MP_Ridge ", ["MP_Ridge"],
                     "Season01/Game/Levels/MP_Ridge/MP_Ridge"):
        assert asked_index(mix, {"DESIRED_LEVELS": spelling}) == ridge
    layer = {"DESIRED_LEVELS": "MP_Ridge",
             "DESIRED_LEVELLOCATION": "Breakthrough0"}
    assert asked_index(mix, layer) == ridge_breakthrough
    for nothing in ({}, {"DESIRED_LEVELS": ""}, {"DESIRED_LEVELS": None},
                    {"DESIRED_LEVELS": "MP_London"}):
        assert asked_index(mix, nothing) is None


def an_unknown_map_still_finds_a_match(mix):
    index = quietly(chosen_index, World(), mix,
                    {"DESIRED_LEVELS": "MP_London"})
    assert 0 <= index < len(mix.rotation)


def another_map_takes_a_free_server_when_there_is_one():
    mix = SimpleNamespace(name="test", mix_id="test", rotation=[
        {"map": "MP_Orbital", "variant": ""},
        {"map": "MP_Ridge", "variant": ""}])
    running = (SimpleNamespace(level="MP_Orbital"), "its server")

    def world(has_free_server):
        return SimpleNamespace(
            game_for_mix=lambda mix_id: running,
            parked_dedicated=lambda: "free" if has_free_server else None)

    other, same = {"DESIRED_LEVELS": "MP_Ridge"}, \
        {"DESIRED_LEVELS": "MP_Orbital"}
    assert live_match(world(True), mix, other) is None
    assert live_match(world(False), mix, other) is running
    assert live_match(world(True), mix, same) is running
    assert live_match(world(True), mix, {}) is running


def main():
    mixes = preserved_mixes()
    picked = every_map_can_be_picked(mixes)
    a_name_is_understood_however_it_is_written()
    an_unknown_map_still_finds_a_match(next(m for m in mixes if m.rotation))
    another_map_takes_a_free_server_when_there_is_one()
    print(f"PASS: {picked} picks over {len(mixes)} playlists each got their "
          f"map; an unknown map still finds a match")


if __name__ == "__main__":
    main()
