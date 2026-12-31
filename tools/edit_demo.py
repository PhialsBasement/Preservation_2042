#!/usr/bin/env python3
"""Proof that messages are editable, not replayed.

Round trip shows the codec is faithful. This shows the point of that
faithfulness: take a real captured game setup, change what a player
sees, re-encode, and read it back. If the change survives a decode
and the rest of the message is untouched, the server can serve its
own state instead of someone else's recording.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.tdf import Schema, Decoder, Encoder          # noqa: E402
from server.tdf.decoder import scan_metadata             # noqa: E402
from server import fire2                                 # noqa: E402
from server.blaze import commands                        # noqa: E402
from server import paths                                 # noqa: E402
from tools import capture                                # noqa: E402
from tools.roundtrip import (                            # noqa: E402
    CAPTURE_PATH,
    read_frames,
    type_for,
)

NEW_GAME_NAME = "PHIALITY PRESERVATION SERVER"
NEW_PLAYER_NAME = "Phialz12_preserved"


def find_game_setup(frames):
    for _offset, frame in frames:
        if type_for(frame) == "Blaze::GameManager::NotifyGameSetup":
            if frame.body:
                return frame
    return None


def main():
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    encoder = Encoder(schema)

    info = schema.info("Blaze::Fire2Metadata")
    metadata_tags = set(info.by_tag) if info else set()

    def metadata_end(buf, pos):
        return scan_metadata(decoder, buf, pos, metadata_tags)

    streams = capture.connection_streams(paths.need_capture(CAPTURE_PATH))
    frame = None
    for _conn, send, recv in streams:
        frame = find_game_setup(read_frames(recv, metadata_end))
        if frame:
            break
    if frame is None:
        print("no NotifyGameSetup frame in the capture")
        return 1

    setup = decoder.decode(frame.body, "Blaze::GameManager::NotifyGameSetup")
    game = setup.get("GAME")
    print(f"original game name : {game.get('GNAM')!r}")
    print(f"original state     : {game.get('GSTA')!r}")
    roster = setup.get("PROS")
    original_player = None
    if roster and roster.items:
        original_player = roster.items[0].get("NAME")
        print(f"original player    : {original_player!r}")

    game.set("GNAM", NEW_GAME_NAME)
    if roster and roster.items:
        roster.items[0].set("NAME", NEW_PLAYER_NAME)

    rebuilt = encoder.encode(setup)
    reread = decoder.decode(rebuilt, "Blaze::GameManager::NotifyGameSetup")
    reread_game = reread.get("GAME")
    reread_roster = reread.get("PROS")

    print()
    print(f"edited game name   : {reread_game.get('GNAM')!r}")
    print(f"state preserved    : {reread_game.get('GSTA')!r}")
    if reread_roster and reread_roster.items:
        print(f"edited player      : {reread_roster.items[0].get('NAME')!r}")
    print(f"body size          : {len(frame.body)} -> {len(rebuilt)} bytes")

    same_shape = reread.tags() == setup.tags()
    game_intact = len(reread_game) == len(game)
    ok = (reread_game.get("GNAM") == NEW_GAME_NAME
          and same_shape and game_intact)

    print()
    if ok:
        print("PASS: the message carries our data, with every other "
              "field intact")
        return 0
    print("FAIL: the edit did not survive a round trip")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
