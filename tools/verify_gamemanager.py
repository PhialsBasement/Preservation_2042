#!/usr/bin/env python3
"""Replay the recorded GameManager session through our handlers.

Every request the client sent is fed to the dispatcher in the order it
was sent, and every reply and notification we produce is matched to the
one EA produced for the same command and game, then compared field by
field. Identifiers a server chooses for itself are listed rather than
failed.

Frames are paired by command and game rather than by position, because
the recording interleaves the server's own pushes with whatever the
client happened to be asking at the time, and that ordering is timing
rather than protocol.

This is the acceptance test for the lobby and match path: it needs no
game running and it fails in a second rather than a reboot.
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
from server.model.world import World                         # noqa: E402
from server import paths                                     # noqa: E402
from tools import capture                                    # noqa: E402
from tools.roundtrip import frame_reader, read_frames, type_for  # noqa: E402
from tools.verify_party import flatten, leaf_tag, FREE       # noqa: E402

SCHEMA_PATH = paths.schema()
CAPTURE_PATH = paths.capture()
CONTENT_PATH = ROOT / "data" / "content.bfa"

# EA's ids for the three games, so a replayed request resolves
PARTY = 109398211140932
MATCH = 109378271380550
SQUAD = 109404185710340
NAMES = {PARTY: "party", MATCH: "match", SQUAD: "squad"}

# a match's display name is the server's to pick, like its ids.
# ULST holds those same ids, and PSM holds ping times the client
# measured, which differ every run. the field sets are still
# compared, so a missing or extra membership still shows up.
CHOSEN = FREE | {"GSID", "MSID", "MSCD", "SEED", "RCRE", "CTIM", "FJOB",
                 "GNAM", "ULST", "PSM"}


def game_of(decoder, frame) -> int:
    """Which game a frame is about, if it names one."""
    name = type_for(frame) or ""
    if not (frame.body and name):
        return 0
    try:
        tree = decoder.decode(frame.body, name)
    except Exception:
        return 0
    found = tree.get("GID")
    if found is None:
        inner = tree.get("GAME")
        found = inner.get("GID") if inner is not None else None
    return found or 0


def load():
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    metadata_end = frame_reader(schema, decoder)
    requests, outgoing, network = [], [], []
    for conn, send, recv in capture.connection_streams(
            paths.need_capture(CAPTURE_PATH)):
        for offset, frame in read_frames(send, metadata_end):
            # login seeds the session, updateNetworkInfo gives it an
            # address and ping times. both precede any game.
            if (frame.component, frame.command) in ((0x0001, 0x0a),
                                                    (0x7802, 0x14)):
                if len(network) < 2:
                    network.append(frame)
            if frame.component == 0x0004 and frame.is_reply is False:
                requests.append((frame.msg_id >> 24, frame))
        for offset, frame in read_frames(recv, metadata_end):
            # user session notifications count too: joining a game
            # republishes the session's membership list
            if frame.component in (0x0004, 0x7802):
                outgoing.append((offset, frame))
    requests.sort(key=lambda row: row[0])
    outgoing.sort(key=lambda row: row[0])
    return (schema, decoder, [f for _, f in requests],
            [f for _, f in outgoing], network)


def describe(frame) -> str:
    name = (type_for(frame) or "?").replace("Blaze::GameManager::", "")
    kind = ("notify" if frame.is_notification
            else "reply" if frame.is_reply else "req")
    return f"{kind} 0x{frame.command:02x} {name}"


def compare(label, decoder, ours, theirs) -> bool:
    name = type_for(theirs) or ""
    if not (theirs.body or ours.body):
        print(f"    {label}: empty, matches")
        return True
    try:
        mine = flatten(decoder.decode(ours.body, name))
        yours = flatten(decoder.decode(theirs.body, name))
    except Exception as exc:
        print(f"    {label}: decode failed, {exc}")
        return False
    missing = sorted(set(yours) - set(mine))
    extra = sorted(set(mine) - set(yours))
    hard = [(key, mine[key], yours[key])
            for key in sorted(set(mine) & set(yours))
            if mine[key] != yours[key] and leaf_tag(key) not in CHOSEN]
    if missing:
        print(f"    {label}: MISSING {len(missing)}: {', '.join(missing[:8])}")
    if extra:
        print(f"    {label}: EXTRA {len(extra)}: {', '.join(extra[:8])}")
    for key, got, want in hard[:6]:
        print(f"    {label}: DIFFERS {key} ours={got!r} theirs={want!r}")
    ok = not (missing or extra or hard)
    if ok:
        print(f"    {label}: {len(yours)} fields, MATCH")
    return ok


def rename(world, old: int, new: int):
    """Give a game EA's id so later requests resolve against it."""
    game = world.games.pop(old, None)
    if game is None:
        return
    game.game_id = new
    world.games[new] = game


def configure(session, decoder, network):
    """Put the server in the state the recording was made in.

    The client's own address comes from its updateNetworkInfo, and
    the match is made dedicated against EA's game server, so the
    comparison is like for like rather than a diff of two designs.
    """
    from server.model.game import GameHost, NetworkAddress
    for frame in network:
        dispatcher.handle(session, frame)
    session.notifications = []
    session.world.dedicated = NetworkAddress(
        external_ip=57351924, external_port=21227, machine_id=1835772776)
    session.world.dedicated_host = GameHost(
        player_id=-9205357638223526887,
        session_id=11365384461815,
        connection_group=10979712781815)
    # EA's session picked map 9 of the rotation
    session.world.rotation[MIX_ID] = 8


MIX_ID = ("1748433138490_766418b1c2f91410244d444f407f72274f70370ff6be63"
          "dec012ef9e79eec50d")


def main():
    schema, decoder, requests, recorded, network = load()
    content = ContentStore()
    content.load(CONTENT_PATH)
    session = BlazeSession(schema=schema, world=World(), content=content)
    configure(session, decoder, network)

    pool = {}
    for frame in recorded:
        key = (frame.command, frame.is_notification, game_of(decoder, frame))
        pool.setdefault(key, []).append(frame)

    good = True
    matched = 0
    # our ids to EA's, so a frame built before the rename still pairs
    alias = {}
    for request in requests:
        print(describe(request))
        before = set(session.world.games)
        ours = dispatcher.handle(session, request)
        for game_id in sorted(set(session.world.games) - before):
            game = session.world.games[game_id]
            target = {"party": PARTY, "squad": SQUAD}.get(game.template, MATCH)
            alias[game_id] = target
            rename(session.world, game_id, target)

        for frame in ours:
            gid = alias.get(game_of(decoder, frame), game_of(decoder, frame))
            key = (frame.command, frame.is_notification, gid)
            waiting = pool.get(key)
            if not waiting:
                print(f"    {describe(frame)} {NAMES.get(gid, gid or '')}: "
                      f"nothing recorded to compare against")
                good = False
                continue
            want = waiting.pop(0)
            matched += 1
            good &= compare(f"{describe(frame)} {NAMES.get(gid, '')}".strip(),
                            decoder, frame, want)

    leftover = sorted((key, len(rows)) for key, rows in pool.items() if rows)
    print()
    for (command, notify, gid), count in leftover:
        kind = "notify" if notify else "reply"
        print(f"not produced: {kind} 0x{command:02x} "
              f"{NAMES.get(gid, gid or '')} x{count}")
    print(f"matched {matched} of {len(recorded)} recorded frames "
          f"across {len(requests)} requests")
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
