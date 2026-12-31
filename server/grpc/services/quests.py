"""Quest progress per career.

The dedicated server evaluates the quests and reports criterion
values as they change; the menu reads the same entries back through
listProgressable. The career keeps the entries in the wire form the
client expects, one payload per category group, so serving them is a
copy and updating them is a decode, a change and a re-encode.
"""
import struct
import time
from contextlib import nullcontext

from ..schema import common
from ..schema import quests as shape

# the environment name the captured scopes carried
SCOPE_ENV = "kingston-prod"


def value_of(raw) -> float:
    """A criterion value: a double carried as eight raw bytes."""
    if isinstance(raw, (bytes, bytearray)) and len(raw) == 8:
        return struct.unpack("<d", bytes(raw))[0]
    return float(raw or 0)


class QuestService:
    """Reads and updates the quest progress kept on a career."""

    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content
        self._categories = None
        self._awards = {}
        self._items_by_quest = None
        self._criteria_keys = None
        self._reconciled = set()
        # set by Services: a completion grants items and queues
        # the inventory event the client shows as an unlock
        self.inventory = None

    def entries(self, career) -> dict:
        """Decoded progress: (category, quest key) -> entry dict."""
        table = {}
        for payload in career.quest_progress:
            group = shape.QuestProgressCategory.read(payload)
            for raw in group.entries or []:
                entry = shape.QuestProgressEntry.read(raw)
                table[(group.category, entry.quest_key)] = {
                    "scope": entry.scope,
                    "criteria": self._criteria(entry.progress),
                    "stages": entry.stages,
                    "updated_at": entry.updated_at,
                    "window": entry.window,
                    "state": entry.state,
                }
        return table

    def ensure_seeded(self, career) -> bool:
        """Give a career without progress the live service's list.

        The captured account carried one entry per progressable
        quest, most of them untouched: no criterion values, stage
        list as issued, completion count zero. The server evaluates
        the quests in that list, so a player starts with the same
        keys and stages at zero rather than with nothing.
        """
        if career.quest_progress or self.content is None:
            self.reconcile_rewards(career)
            return False
        from ..schema import records
        # the captured list lacks whatever that account had already
        # finished, so the keys come from the definitions and the
        # captured list only lends each quest its stage list
        issued = {}
        for record in self.content.list("reference_quest_progress"):
            group = records.ReferenceQuestProgress.read(record.payload)
            for raw in group.entries or []:
                entry = records.ReferenceQuestProgressF2.read(raw)
                if entry.quest_key:
                    issued[entry.quest_key] = (entry.stages, entry.f8)
        table = {}
        for record in self.content.list("quests"):
            quest = records.Quests.read(record.payload)
            identity = records.QuestsF1.read(quest.identity) \
                if quest.identity else None
            if identity is None or not identity.key:
                continue
            stages, window = issued.get(identity.key, (b"", None))
            table[(identity.category, identity.key)] = {
                "scope": self._scope(identity.category, identity.key),
                # every criterion the definition declares, at zero.
                # an entry with no criteria at all reads to the
                # server module as a quest with nothing outstanding,
                # and it completes it at its target
                "criteria": {name: 0.0
                             for name in self.criteria_keys(identity.key)},
                "stages": stages or b"\x02",
                "updated_at": None,
                "window": window,
                "state": 0,
            }
        if not table:
            return False
        career.quest_progress = self._encode(table)
        career.touch()
        print("quest progress seeded: %d entries" % len(table), flush=True)
        return True

    def apply_update(self, persona_id: int, category: str, quest_key: str,
                     criteria, stage=None, state=None, completed=False):
        """Fold one reported quest change into the career."""
        entries = self.apply_updates(persona_id, [
            (category, quest_key, criteria, stage, state, completed)])
        return entries[0] if entries else None

    def apply_updates(self, persona_id: int, updates) -> list:
        """Fold every change of one report into the career.

        A round's end can report hundreds, and the career's table
        takes a quarter second to read and write, so it is opened
        once for all of them.
        """
        with (self.world.reporting(persona_id) if self.world
              else nullcontext(self._session_for(persona_id))) as session:
            if session is None:
                return []
            return self._apply_all(session, persona_id, updates)

    def _apply_all(self, session, persona_id: int, updates) -> list:
        career = session.career
        self.ensure_seeded(career)
        table = self.entries(career)
        changed = [self._apply_one(session, table, *update)
                   for update in updates]
        # after the whole report: what a completion counted comes
        # in the row behind it
        for quest_key, entry, completed in changed:
            if completed and self.completion_limit(quest_key) == 0:
                self._start_over(quest_key, entry)
        career.quest_progress = self._encode(table)
        career.touch()
        for quest_key, _entry, completed in changed:
            if completed:
                granted = self._grant_rewards(career, quest_key, persona_id)
                if granted:
                    print(f"quest {session.persona.name}: {quest_key} "
                          f"granted {granted}", flush=True)
        return [entry for _key, entry, _completed in changed]

    def _apply_one(self, session, table, category, quest_key, criteria,
                   stage, state, completed) -> tuple:
        """One change on the open table: (key, entry, completed).

        Criterion values are what the round added, so they add to
        what was stored: the server sends its count less the one it
        last held (image 0x141a37920), which goes negative when a
        repeatable quest starts over. A completion raises the
        completion count, and the entry is stamped.
        """
        if not category:
            category = self.category_of(quest_key)
        key = (category, quest_key)
        entry = table.get(key)
        if entry is None:
            entry = {
                "scope": self._scope(category, quest_key),
                "criteria": {},
                "stages": b"\x02",
                "updated_at": None,
                "window": None,
                "state": 0,
            }
            table[key] = entry
        for name, value in (criteria or {}).items():
            held = entry["criteria"].get(name, 0.0)
            entry["criteria"][name] = max(0.0, held + float(value))
        if stage is not None:
            entry["stages"] = bytes([int(stage)])
        if state is not None:
            entry["state"] = int(state)
        elif completed:
            # the completion write and the leave flush can both
            # report the same completion; a once only award stays
            # at one, a limited one at its repetition count
            limit = self.completion_limit(quest_key)
            current = int(entry["state"] or 0)
            if limit == 0 or current < limit:
                entry["state"] = current + 1
            else:
                completed = False
        entry["updated_at"] = common.timestamp(int(time.time()))
        print("quest %s: %s/%s %s%s" % (
            session.persona.name, category, quest_key, entry["criteria"],
            " completed" if completed else ""), flush=True)
        return quest_key, entry, completed

    def _start_over(self, quest_key: str, entry: dict):
        """Take one completion's worth off a repeatable quest.

        Left at its target, it completes again on every join. EA's
        own career holds a mastery rank's count below the target.
        """
        for name, target in self.criteria_keys(quest_key).items():
            held = entry["criteria"].get(name, 0.0)
            entry["criteria"][name] = max(0.0, held - float(target))

    def progress_payloads(self, career, keys) -> list:
        """What a completion is answered with, grouped by category.

        The server module drops an entry that carries any count and
        keeps tracking one at zero (image 0x141b19540), so a quest
        that can complete again goes out empty.
        """
        wanted = set(keys)
        table = {}
        for key, entry in self.entries(career).items():
            if key[1] not in wanted:
                continue
            if self.completion_limit(key[1]) == 0:
                entry = dict(entry, criteria={})
            table[key] = entry
        return self._encode(table)

    def reconcile_rewards(self, career) -> list:
        """Grant what completed quests owe a career, once per load.

        Completions recorded before rewards were granted, or by a
        run that stopped early, leave items unowned; the first read
        of a career after start hands them over.
        """
        if self.content is None or id(career) in self._reconciled:
            return []
        self._reconciled.add(id(career))
        granted = []
        for (category, quest_key), entry in self.entries(career).items():
            if int(entry["state"] or 0) > 0:
                granted.extend(self._grant_rewards(career, quest_key))
        if granted:
            print("quest rewards reconciled: %d item(s)" % len(granted),
                  flush=True)
        return granted

    def _grant_rewards(self, career, quest_key: str,
                       persona_id: int = 0) -> list:
        """The items whose source is this quest, added to the career.

        The catalogue names each item's unlock source; a completed
        quest hands over every item that names it, and the client
        collects the inventory event as the unlock notification.
        """
        items = [item for item in self.items_for_quest(quest_key)
                 if item not in career.owned_items]
        if not items:
            return []
        career.owned_items.extend(items)
        if self.inventory is not None:
            self.inventory.record_purchase(career, "", 0, items, persona_id,
                                           quest_key)
        career.touch()
        return items

    def items_for_quest(self, quest_key: str) -> list:
        if self._items_by_quest is None:
            self._items_by_quest = {}
            from ..schema import records
            for record in (self.content.list("item_sources")
                           if self.content else []):
                sources = records.ItemSources.read(record.payload)
                for raw in sources.source or []:
                    source = records.ItemSourcesF2.read(raw)
                    if not source.quest:
                        continue
                    quest = records.ItemSourcesF2F4.read(source.quest)
                    if quest.quest_key:
                        self._items_by_quest.setdefault(
                            quest.quest_key, []).append(sources.item_id)
        return list(self._items_by_quest.get(quest_key, []))

    def category_of(self, quest_key: str) -> str:
        """The category a quest belongs to, from the definitions."""
        self._load_definitions()
        return self._categories.get(quest_key, "category1")

    def completion_limit(self, quest_key: str) -> int:
        """How many times a quest may complete: 1 for a once only
        award, its repetition count for a limited one, 0 when it
        is unlimited or unknown."""
        self._load_definitions()
        award_type, count = self._awards.get(quest_key, ("", 0))
        if award_type == "AwardType_OnceGlobally":
            return 1
        if award_type == "AwardType_Limited":
            return max(1, int(count or 1))
        return 0

    def _load_definitions(self):
        if self._categories is not None:
            return
        self._categories = {}
        self._awards = {}
        from ..schema import records
        for record in (self.content.list("quests") if self.content else []):
            quest = records.Quests.read(record.payload)
            identity = records.QuestsF1.read(quest.identity) \
                if quest.identity else None
            if identity is None or not identity.key:
                continue
            self._categories[identity.key] = identity.category
            definition = records.QuestsF4.read(quest.definition) \
                if quest.definition else None
            if definition is not None:
                self._awards[identity.key] = (definition.award_type,
                                              definition.award_count)

    def criteria_keys(self, quest_key: str) -> dict:
        """Every criterion a quest declares, and its target.

        Kept so an untouched quest still reports each criterion at
        zero: the server module reads a quest with no criteria as
        one with nothing left to do and completes it.
        """
        if self._criteria_keys is None:
            from ..schema import records
            self._criteria_keys = {}
            for record in (self.content.list("quests")
                           if self.content else []):
                quest = records.Quests.read(record.payload)
                identity = records.QuestsF1.read(quest.identity) \
                    if quest.identity else None
                definition = records.QuestsF4.read(quest.definition) \
                    if quest.definition else None
                if identity is None or definition is None:
                    continue
                targets = {}
                for raw in definition.criteria or []:
                    row = records.QuestsF4F8.read(raw)
                    if row.criterion_key:
                        targets[row.criterion_key] = row.target_value or 0
                if targets:
                    self._criteria_keys[identity.key] = targets
        return self._criteria_keys.get(quest_key, {})

    def _encode(self, table: dict) -> list:
        groups = {}
        for (category, quest_key), entry in table.items():
            if not quest_key:
                continue
            # a career seeded before the criteria were filled in
            # still reports zeros rather than an empty list
            criteria = dict(entry["criteria"] or {})
            for name in self.criteria_keys(quest_key):
                criteria.setdefault(name, 0.0)
            groups.setdefault(category, []).append(
                shape.QuestProgressEntry.build(
                    quest_key=quest_key,
                    scope=entry["scope"] or self._scope(category, quest_key),
                    progress=self._progress(criteria),
                    stages=entry["stages"] or b"\x02",
                    updated_at=entry["updated_at"],
                    window=entry["window"],
                    state=entry["state"],
                ))
        return [shape.QuestProgressCategory.build(
                    category=category, entries=entries).to_bytes()
                for category, entries in groups.items()]

    @staticmethod
    def _criteria(raw) -> dict:
        found = {}
        if not raw:
            return found
        listing = shape.CriterionProgressList.read(raw)
        for item in listing.criteria or []:
            row = shape.CriterionProgress.read(item)
            found[row.criterion_key] = value_of(row.value)
        return found

    @staticmethod
    def _progress(criteria: dict) -> bytes:
        if not criteria:
            return b""
        items = []
        for name, value in criteria.items():
            items.append(shape.CriterionProgress.build(
                criterion_key=name, value=struct.pack("<d", float(value))))
        return shape.CriterionProgressList.build(criteria=items).to_bytes()

    @staticmethod
    def _scope(category: str, quest_key: str) -> bytes:
        def part(text):
            raw = text.encode("utf-8")
            return bytes([len(raw)]) + raw
        return b"\x02" + part(SCOPE_ENV) + part(category) + part(quest_key)

    def _session_for(self, persona_id: int):
        for entry in (self.world.sessions if self.world else []):
            state = getattr(entry, "state", None)
            persona = getattr(state, "persona", None)
            if persona and persona.persona_id == persona_id:
                return state
        return None
