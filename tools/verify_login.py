#!/usr/bin/env python3
"""Compare our login notifications against EA's recorded ones.

The login reply and the two notifications that follow it are the first
thing the client receives, so a field we invent here is a field it has
to cope with before anything else works. This checks the field sets
match, not just that ours decode.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.tdf import Schema, Decoder                       # noqa: E402
from server.blaze.session import BlazeSession, dispatcher    # noqa: E402
from server.blaze import handlers as _handlers               # noqa: E402,F401
from server.blaze import gamemanager as _gm                  # noqa: E402,F401
from server.blaze import messaging as _msg                   # noqa: E402,F401
from server.model.world import World                         # noqa: E402
from server import paths                                     # noqa: E402
from tools import capture                                    # noqa: E402
from tools.roundtrip import frame_reader, read_frames, type_for  # noqa: E402
from tools.verify_party import flatten, leaf_tag, FREE       # noqa: E402

SCHEMA_PATH = paths.schema()
CAPTURE_PATH = paths.capture()

LOGIN = (0x0001, 0x0A)
WANTED = ((0x7802, 0x08), (0x7802, 0x02))
CHOSEN = FREE | {"KEY", "LLOG", "LAST", "STIM", "SESS", "ULST"}


def main():
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    metadata_end = frame_reader(schema, decoder)

    request = None
    theirs = {}
    for conn, send, recv in capture.connection_streams(
            paths.need_capture(CAPTURE_PATH)):
        for offset, frame in read_frames(send, metadata_end):
            if (frame.component, frame.command) == LOGIN and frame.body:
                request = request or frame
        for offset, frame in read_frames(recv, metadata_end):
            key = (frame.component, frame.command)
            if frame.is_notification and key in WANTED and key not in theirs:
                theirs[key] = frame
    if request is None or len(theirs) < 2:
        print("capture is missing the login exchange")
        return 1

    session = BlazeSession(schema=schema, world=World())
    ours = dispatcher.handle(session, request)

    good = True
    for frame in ours[1:]:
        key = (frame.component, frame.command)
        want = theirs.get(key)
        name = type_for(want) if want else ""
        if want is None:
            print(f"  notify 0x{frame.command:02x}: not in the recording")
            good = False
            continue
        mine = flatten(decoder.decode(frame.body, name))
        yours = flatten(decoder.decode(want.body, name))
        missing = sorted(set(yours) - set(mine))
        extra = sorted(set(mine) - set(yours))
        hard = [k for k in sorted(set(mine) & set(yours))
                if mine[k] != yours[k] and leaf_tag(k) not in CHOSEN]
        short = name.replace("Blaze::", "")
        if missing:
            print(f"  {short}: MISSING {missing}")
        if extra:
            print(f"  {short}: EXTRA {extra}")
        for k in hard[:6]:
            print(f"  {short}: DIFFERS {k} ours={mine[k]!r} "
                  f"theirs={yours[k]!r}")
        ok = not (missing or extra or hard)
        good &= ok
        print(f"  {short}: {len(frame.body)}B against EA's {len(want.body)}B, "
              f"{len(yours)} fields, {'MATCH' if ok else 'MISMATCH'}")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
