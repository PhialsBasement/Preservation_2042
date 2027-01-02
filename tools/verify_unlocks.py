#!/usr/bin/env python3
"""Play two matches against the real backend routes, offline.

The match server is imitated as the game behaves: it asks for its
player's saved progress, counts on from it, and reports the gain.
The backend's own configured player shares the first real player's
id here, as it does on a fresh install.

    python3 -m tools.verify_unlocks
"""
import contextlib
import io
import struct
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.content import ContentStore                    # noqa: E402
from server.grpc.framing import decode_messages, encode_message  # noqa: E402
from server.grpc.gateway import Gateway                    # noqa: E402
from server.grpc.schema import common, content             # noqa: E402
from server.grpc.schema import quests as shape             # noqa: E402
from server.grpc.services.inventory import InventoryService  # noqa: E402
from server.grpc.services.quests import QuestService       # noqa: E402
from server.model import World                             # noqa: E402
from server.model.careers import from_dict, to_dict        # noqa: E402
from server.model.player import Career                     # noqa: E402
from server.protobuf.codec import Message                  # noqa: E402

SHARED_ID = 1_000_000_100_001
STORE = ContentStore()
STORE.load(ROOT / "data" / "content.bfa")
GUN = ("hwprog_rm68_base03", "hwprog_rm68_base03_c1")
MASTERY = ("mastery_rank_ar_rm68", "mastery_rank_ar_rm68_c1")


def player(name, career):
    return SimpleNamespace(
        persona=SimpleNamespace(name=name, persona_id=SHARED_ID),
        career=career, is_server=False)


class Unlocks(unittest.TestCase):
    def setUp(self):
        self.world = World()
        self.gate = Gateway(world=self.world, content=STORE)
        self.me = player("Phiality", Career())
        self.world.sessions.append(SimpleNamespace(state=self.me))
        # the server copy's connection carries the configured player
        self.server = player("Nomad", Career())
        self.ref = common.PlayerRef.build(persona_id=SHARED_ID).to_bytes()

    def call(self, path, message):
        with contextlib.redirect_stdout(io.StringIO()):
            reply = self.gate.call(path, encode_message(message.to_bytes()),
                                   self.server)
        return next(payload for _z, payload in decode_messages(reply.body))

    def loaded(self):
        """Every count the match server starts from."""
        body = self.call(
            "/client.quest.ClientQuest/listProgressable",
            content.ListProgressableRequest.build(player=self.ref,
                                                  view="view1"))
        found = {}
        for raw in content.ListProgressableResponse.read(body).progress:
            for item in shape.QuestProgressCategory.read(raw).entries or []:
                entry = shape.QuestProgressEntry.read(item)
                found[entry.quest_key] = (
                    QuestService._criteria(entry.progress), entry.state)
        return found

    def report(self, method, *rows):
        updates = []
        for key, criteria, completed in rows:
            updates.append(shape.PlayerQuestUpdate.build(
                player=self.ref, category="category1", quest_key=key,
                criteria=[shape.QuestCriterionUpdate.build(
                    criterion_key=name, value=struct.pack("<d", value))
                    for name, value in criteria.items()],
                completed=1 if completed else None))
        return self.call("/server.quest.ServerQuest/" + method,
                         shape.UpdateQuestsProgressRequest.build(
                             updates=updates))

    def answered(self, body):
        """The counts a completion is answered with, per quest."""
        found = {}
        for raw in content.ListProgressableResponse.read(body).progress:
            for item in shape.QuestProgressCategory.read(raw).entries or []:
                entry = shape.QuestProgressEntry.read(item)
                found[entry.quest_key] = QuestService._criteria(
                    entry.progress)
        return found

    def test_kills_add_up_over_matches_and_a_restart(self):
        key, counter = GUN
        self.assertEqual(self.loaded()[key][0][counter], 0)
        self.report("updateQuestsProgress", (key, {counter: 7}, False))
        self.assertEqual(self.loaded()[key][0][counter], 7)
        self.me.career = from_dict(to_dict(self.me.career))
        self.assertEqual(self.loaded()[key][0][counter], 7)
        self.report("updateQuestsProgress", (key, {counter: 5}, False))
        self.assertEqual(self.loaded()[key][0][counter], 12)

    def test_a_completion_counts_once_and_starts_over(self):
        key, counter = MASTERY
        self.report("updateQuestsProgress", (key, {counter: 28}, False))
        body = self.report("questComplete", (key, {}, True),
                           (key, {counter: 2, key: 1}, False))
        # any count here and the server stops tracking the quest
        self.assertEqual(self.answered(body), {key: {counter: 0.0}})
        counts, done = self.loaded()[key]
        self.assertEqual((counts[counter], counts[key], done), (0, 1, 1))
        self.report("updateQuestsProgress", (key, {counter: 4}, False))
        self.assertEqual(self.loaded()[key][0][counter], 4)

    def test_a_single_unlock_keeps_its_count(self):
        key, counter = GUN
        body = self.report("questComplete", (key, {}, True),
                           (key, {counter: 25, key: 1}, False))
        self.assertEqual(self.answered(body)[key][counter], 25)
        counts, done = self.loaded()[key]
        self.assertEqual((counts[counter], done), (25, 1))

    def test_a_granted_item_without_a_record_is_listed(self):
        """Once, and with the card or with the rest, never both."""
        known = {record.identifier for name in ("items", "items_progress")
                 for record in STORE.list(name)}
        bare = [record.identifier for record in STORE.list("item_sources")
                if record.identifier not in known]
        self.assertTrue(bare)
        service = InventoryService(self.world, STORE)

        def listed():
            return [Message.parse(bytes(raw)).text(1) for raw in
                    (*service._item_payloads(self.me),
                     *service._progress_items(self.me.career))]
        self.assertFalse(set(bare) & set(listed()))
        self.me.career.owned_items = bare + bare[:1]
        found = listed()
        self.assertEqual(sorted(name for name in found if name in bare),
                         sorted(bare))


if __name__ == "__main__":
    unittest.main()
