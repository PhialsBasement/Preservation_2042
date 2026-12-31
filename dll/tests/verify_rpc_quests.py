"""Test a full round's quest report. Requires MinGW and Wine.

The DLL's own code authors it and the backend's schema reads it.
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DLL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DLL.parent))

from server.grpc.schema import common, progression, quests  # noqa: E402
from server.grpc.services.quests import value_of  # noqa: E402

QUESTS, PLAYERS, STATS = 300, 64, 250


def rows(body):
    """Each quest in a body as (persona, key, {criterion: value})."""
    found = []
    request = quests.UpdateQuestsProgressRequest.read(body)
    for raw in request.updates or []:
        update = quests.PlayerQuestUpdate.read(raw)
        criteria = [quests.QuestCriterionUpdate.read(item)
                    for item in update.criteria or []]
        found.append((common.PlayerRef.read(update.player).persona_id,
                      update.quest_key,
                      {row.criterion_key: value_of(row.value)
                       for row in criteria}))
    return found


def stats(body):
    """Each player in a body as {persona: {stat: value}}."""
    found = {}
    request = progression.UpdateCategoryStatsRequest.read(body)
    for raw in request.updates or []:
        update = progression.CategoryPlayerStatUpdate.read(raw)
        rows = [progression.StatsEntry.read(item)
                for item in update.stats or []]
        found[common.PlayerRef.read(update.player).persona_id] = {
            row.key: progression.StatUpdate.read(row.value).value or 0
            for row in rows}
    return found


def main():
    want = [(1000000100001,f"hwprog_some_long_weapon_base{i:03d}",
             {f"hwprog_some_long_weapon_{i:03d}_c{k}": float(i * 10 + k)
              for k in range(2)}) for i in range(QUESTS)]
    with tempfile.TemporaryDirectory(prefix="bf2042-quest-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                        str(DLL / "tests/rpc_quests_unit.c"),
                        "-o", str(work / "quests.exe")], check=True)
        env = dict(os.environ, WINEPREFIX=str(work / "wine"),
                   WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(work / "quests.exe")], cwd=work,
                           env=env, check=True, timeout=60)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)
        assert rows((work / "body.bin").read_bytes()) == want
        short = rows((work / "short.bin").read_bytes())
        assert 0 < len(short) < QUESTS and short == want[:len(short)]
        told = stats((work / "stats.bin").read_bytes())
        assert told == {1000 + p: {f"kw_wp_some_long_gun_{i:03d}":
                                   p * 1000 + i for i in range(STATS)}
                        for p in range(PLAYERS)}
    print(f"the backend read all {QUESTS} quests back, and the stats of "
          f"all {PLAYERS} players")


if __name__ == "__main__":
    main()
