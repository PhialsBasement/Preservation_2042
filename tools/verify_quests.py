#!/usr/bin/env python3
"""Check that a quest nobody has touched reports its criteria.

A progress entry with no criterion rows reads to the dedicated
server's quest module as a quest with nothing outstanding, and it
answers by completing the quest and writing the criterion at its
target. That is how a career with forty kills ended up holding
weapon tiers finished at three thousand.

So every entry has to carry each criterion the definition
declares, at zero, and this drives the real service against the
real content to prove it.
"""
import contextlib
import io
import struct
import sys
import time
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.content import ContentStore                        # noqa: E402
from server.grpc.schema import quests as shape                 # noqa: E402
from server.grpc.services.quests import QuestService           # noqa: E402
from server.model.player import Career                         # noqa: E402

PASSED = []
FAILED = []


def check(label, got, want):
    if got == want:
        PASSED.append(label)
        print(f"  ok   {label}")
        return True
    FAILED.append(label)
    print(f"  FAIL {label}")
    print(f"       got  {got!r}")
    print(f"       want {want!r}")
    return False


def entries_of(service, career) -> dict:
    """Every encoded entry, as {quest key: {criterion: value}}."""
    found = {}
    for raw in career.quest_progress:
        group = shape.QuestProgressCategory.read(raw)
        for item in group.entries or []:
            entry = shape.QuestProgressEntry.read(item)
            values = {}
            if entry.progress:
                listing = shape.CriterionProgressList.read(entry.progress)
                for row in listing.criteria or []:
                    one = shape.CriterionProgress.read(row)
                    # a criterion value goes out as a packed double
                    raw = one.value or b""
                    values[one.criterion_key] = (
                        struct.unpack("<d", raw)[0] if len(raw) == 8 else raw)
            found[entry.quest_key] = values
    return found


def main():
    store = ContentStore()
    store.load(ROOT / "data" / "content.bfa")
    service = QuestService(world=None, content=store)

    print("the definitions name their criteria")
    keys = list(service.criteria_keys("mastery_class_ass_badge"))
    check("the assault badge declares one criterion", len(keys), 1)
    check("and it is the one the server reports",
          keys[0], "mastery_class_ass_prestige_c1")

    print("a fresh career is seeded with them")
    career = Career()
    service.ensure_seeded(career)
    table = service.entries(career)
    check("the seed covers the catalogue", len(table) > 1000, True)
    seeded = [entry for entry in table.values() if entry["criteria"]]
    check("most entries carry criteria", len(seeded) > 1000, True)
    badge = table.get(("category1", "mastery_class_ass_badge"))
    check("the badge is seeded", badge is not None, True)
    check("its criterion starts at zero",
          badge["criteria"].get("mastery_class_ass_prestige_c1"), 0.0)
    check("and it is not marked done", int(badge["state"] or 0), 0)

    print("and they reach the wire")
    encoded = entries_of(service, career)
    check("the badge is encoded",
          "mastery_class_ass_badge" in encoded, True)
    check("with its criterion present, at zero",
          encoded["mastery_class_ass_badge"].get(
              "mastery_class_ass_prestige_c1"), 0.0)
    empty = [key for key, values in encoded.items()
             if not values and service.criteria_keys(key)]
    check("no quest with declared criteria goes out empty", empty[:3], [])

    print("an old career missing them is filled in on the way out")
    stale = Career()
    service.ensure_seeded(stale)
    table = service.entries(stale)
    for entry in table.values():
        entry["criteria"] = {}
    stale.quest_progress = service._encode(table)
    encoded = entries_of(service, stale)
    check("the badge still reports its criterion",
          encoded["mastery_class_ass_badge"].get(
              "mastery_class_ass_prestige_c1"), 0.0)

    print("progress that exists is left alone")
    service.apply_update = QuestService.apply_update.__get__(service)
    table = service.entries(career)
    table[("category1", "mastery_class_ass_badge")]["criteria"] = {
        "mastery_class_ass_prestige_c1": 4.0}
    career.quest_progress = service._encode(table)
    encoded = entries_of(service, career)
    check("a real value survives the fill",
          encoded["mastery_class_ass_badge"].get(
              "mastery_class_ass_prestige_c1"), 4.0)

    print("a round's end reports every quest at once")
    career = Career()
    service.ensure_seeded(career)
    service._session_for = lambda _persona: SimpleNamespace(
        career=career, persona=SimpleNamespace(name="test"))
    keys = [key for _group, key in service.entries(career)
            if service.criteria_keys(key)][:400]
    first = {key: next(iter(service.criteria_keys(key))) for key in keys}
    started = time.monotonic()
    with contextlib.redirect_stdout(io.StringIO()):
        service.apply_updates(1, [
            ("", key, {first[key]: 7}, None, None, False)
            for key in keys])
    taken = time.monotonic() - started
    encoded = entries_of(service, career)
    kept = [key for key in keys
            if encoded[key][first[key]] == 7.0]
    check("all 400 are stored", len(kept), 400)
    check("well inside the game's ten seconds", taken < 5, True)

    print("the next match adds to the last one")
    key = "hwunlock_mtar21"
    with contextlib.redirect_stdout(io.StringIO()):
        for gained in (27, 5):
            service.apply_updates(1, [
                ("", key, {"hwunlock_mtar21_c2": gained}, None, None, False)])
    check("27 and then 5 more is 32",
          entries_of(service, career)[key]["hwunlock_mtar21_c2"], 32.0)
    with contextlib.redirect_stdout(io.StringIO()):
        service.apply_updates(1, [
            ("", key, {"hwunlock_mtar21_c2": -32}, None, None, False)])
    check("a quest that starts over goes back to nothing",
          entries_of(service, career)[key]["hwunlock_mtar21_c2"], 0.0)

    print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
    for label in FAILED:
        print(f"  failed: {label}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
