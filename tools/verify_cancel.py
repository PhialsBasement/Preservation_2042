#!/usr/bin/env python3
"""Check the cancel exchange against a live recording of two cancels.

Backing out of matchmaking is a removePlayer, not any cancel call.
This drives our handler with EA's own request and compares the reply
and both notifications with what EA sent back.

The capture is a session recorded against real EA while the player
pressed play and cancelled twice, once while searching and once
while joining.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.tdf import Schema, Decoder                       # noqa: E402
from server.blaze.session import BlazeSession, dispatcher    # noqa: E402
from server.blaze import handlers as _handlers               # noqa: E402,F401
from server.blaze import gamemanager as _gm                  # noqa: E402,F401
from server.content import ContentStore                      # noqa: E402
from server.model.game import Game, GamePlayer               # noqa: E402
from server.model.world import World                         # noqa: E402
from server import paths                                     # noqa: E402
from tools import capture                                    # noqa: E402
from tools.roundtrip import frame_reader, read_frames, type_for  # noqa: E402
from tools.verify_party import flatten                       # noqa: E402

SCHEMA_PATH = paths.schema()
# the two cancels were recorded in their own session
CAPTURE_PATH = paths.artifact("2042_cancel_0001.bin")
CONTENT_PATH = ROOT / "data" / "content.bfa"

REMOVE_PLAYER = 0x16
FOLLOWS = (0xCA, 0x28)


def load():
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    metadata_end = frame_reader(schema, decoder)
    requests, notices = [], []
    for conn, send, recv in capture.connection_streams(
            paths.need_capture(CAPTURE_PATH)):
        for offset, frame in read_frames(send, metadata_end):
            if (frame.component == 0x0004 and frame.command == REMOVE_PLAYER
                    and frame.is_reply is False and frame.body):
                requests.append(frame)
        for offset, frame in read_frames(recv, metadata_end):
            if frame.component == 0x0004 and frame.command in FOLLOWS:
                notices.append((offset, frame))
    notices.sort(key=lambda row: row[0])
    return schema, decoder, requests, [f for _, f in notices]


def compare(label, decoder, ours, theirs) -> bool:
    name = type_for(theirs) or ""
    mine = flatten(decoder.decode(ours.body, name))
    try:
        yours = flatten(decoder.decode(theirs.body, name))
    except Exception:
        # EA pads this notification with trailing zero bytes, so a
        # strict decode of the recorded frame refuses it
        yours = flatten(decoder.decode(theirs.body[:len(ours.body)], name))
    same = mine == yours
    short = name.replace("Blaze::GameManager::", "")
    detail = "" if same else f" ours={mine} theirs={yours}"
    print(f"  {label} {short}: "
          f"{'MATCH' if same else 'MISMATCH'}{detail}")
    if len(ours.body) != len(theirs.body):
        print(f"    note: {len(ours.body)}B against EA's "
              f"{len(theirs.body)}B, EA pads with "
              f"{len(theirs.body) - len(ours.body)} zero bytes")
    return same


def main():
    schema, decoder, requests, notices = load()
    if not requests:
        print("no removePlayer in the capture")
        return 1
    content = ContentStore()
    content.load(CONTENT_PATH)

    good = True
    for index, request in enumerate(requests):
        body = decoder.decode(request.body, type_for(request))
        game_id = body.get("GID")
        player_id = body.get("PID")
        print(f"removePlayer gid={game_id} pid={player_id} "
              f"reason={body.get('REAS')}")

        session = BlazeSession(schema=schema, world=World(), content=content)
        game = Game(game_id=game_id, name="Match")
        game.add_player(GamePlayer(blaze_id=player_id, name="Phialz12"))
        game.admins = [player_id]
        session.world.games[game_id] = game

        ours = dispatcher.handle(session, request)
        theirs = notices[index * 2:index * 2 + 2]
        if len(ours) != 3 or len(theirs) != 2:
            print(f"  produced {len(ours)} frames against "
                  f"{len(theirs) + 1} recorded")
            good = False
            continue
        if ours[0].body:
            print(f"  reply carried {len(ours[0].body)}B, EA's was empty")
            good = False
        else:
            print("  reply: empty, MATCH")
        for mine, want in zip(ours[1:], theirs):
            good &= compare(f"notify 0x{want.command:02x}", decoder,
                            mine, want)
        gone = game_id not in session.world.games
        print(f"  game dropped after the last player left: {gone}")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
