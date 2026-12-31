#!/usr/bin/env python3
"""Check the party exchange against EA's recorded answer.

Feeds the real CreateGameTemplateRequest from the capture into our
handler, then compares the reply and the NotifyGameSetup we produce
against the ones EA actually sent. Identifiers that a server is free
to choose (game ids, uuids, timestamps) are expected to differ, so
they are listed rather than treated as failures.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.tdf import Schema, Decoder                       # noqa: E402
from server.blaze.session import BlazeSession, dispatcher    # noqa: E402
from server.blaze import handlers as _handlers               # noqa: E402,F401
from server.blaze import gamemanager as _gm                  # noqa: E402,F401
from server.model.world import World                         # noqa: E402
from server import fire2                                     # noqa: E402
from server import paths                                     # noqa: E402
from tools import capture                                    # noqa: E402
from tools.roundtrip import frame_reader, read_frames, type_for  # noqa: E402

SCHEMA_PATH = paths.schema()
CAPTURE_PATH = paths.capture()

# chosen per session, so a difference here is correct behaviour
FREE = {"GID", "GSID", "UUID", "CTIM", "TIME", "UID", "SEED", "SCID",
        "CONG", "UGID", "GPVH", "PNET", "EXID", "ADMN", "PID"}


def collect(path):
    """The GameManager 0x0a request, its reply, and the setup notify."""
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    metadata_end = frame_reader(schema, decoder)
    found = []
    for conn, send, recv in capture.connection_streams(
            paths.need_capture(path)):
        for data in (send, recv):
            for offset, frame in read_frames(data, metadata_end):
                if frame.component != 0x0004:
                    continue
                if frame.command in (0x0A, 0x14):
                    found.append((offset, frame))
    found.sort(key=lambda row: row[0])
    request = reply = notify = None
    for _, frame in found:
        if frame.command == 0x0A and frame.is_reply:
            reply = reply or frame
        elif frame.command == 0x0A:
            request = request or frame
        elif frame.command == 0x14 and notify is None:
            notify = frame
    return schema, decoder, request, reply, notify


def flatten(value, path="", out=None):
    """Every leaf in a decoded message, keyed by its tag path."""
    if out is None:
        out = {}
    fields = getattr(value, "fields", None)
    if fields is not None:
        for entry in fields:
            flatten(entry.value, f"{path}.{entry.tag}" if path else entry.tag,
                    out)
        return out
    items = getattr(value, "items", None)
    if items is not None:
        for index, item in enumerate(items):
            if isinstance(item, tuple) and len(item) == 2:
                flatten(item[1], f"{path}[{item[0]!r}]", out)
            else:
                flatten(item, f"{path}[{index}]", out)
        return out
    inner = getattr(value, "value", None)
    if inner is not None and hasattr(inner, "fields"):
        flatten(inner, f"{path}!{value.active}", out)
        return out
    out[path] = value
    return out


def leaf_tag(path: str) -> str:
    return path.split(".")[-1].split("[")[0].split("!")[0]


def compare(label, ours, theirs):
    mine = flatten(ours)
    yours = flatten(theirs)
    missing = sorted(set(yours) - set(mine))
    extra = sorted(set(mine) - set(yours))
    differing = []
    for key in sorted(set(mine) & set(yours)):
        if mine[key] != yours[key]:
            differing.append((key, mine[key], yours[key]))

    free = [row for row in differing if leaf_tag(row[0]) in FREE]
    hard = [row for row in differing if leaf_tag(row[0]) not in FREE]

    print(f"{label}: {len(yours)} fields recorded, {len(mine)} built")
    if missing:
        print(f"  MISSING {len(missing)}: {', '.join(missing[:12])}")
    if extra:
        print(f"  EXTRA   {len(extra)}: {', '.join(extra[:12])}")
    for key, got, want in hard:
        print(f"  DIFFERS {key}: ours={got!r} theirs={want!r}")
    if free:
        print(f"  chosen by us ({len(free)}): "
              f"{', '.join(sorted(row[0] for row in free))[:200]}")
    ok = not (missing or extra or hard)
    print(f"  => {'MATCH' if ok else 'MISMATCH'}")
    return ok


def main():
    schema, decoder, request, reply, notify = collect(CAPTURE_PATH)
    if request is None or reply is None or notify is None:
        print("capture is missing part of the party exchange")
        return 1

    session = BlazeSession(schema=schema, world=World())
    frames = dispatcher.handle(session, request)
    if len(frames) < 2:
        print(f"expected a reply and a notification, produced {len(frames)}")
        return 1

    our_reply, our_notify = frames[0], frames[1]

    good = compare("JoinGameResponse",
                   decoder.decode(our_reply.body, type_for(reply)),
                   decoder.decode(reply.body, type_for(reply)))
    print()
    good &= compare("NotifyGameSetup",
                    decoder.decode(our_notify.body, type_for(notify)),
                    decoder.decode(notify.body, type_for(notify)))
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
