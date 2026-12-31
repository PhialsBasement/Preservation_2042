"""server.quest: quest progress the match reports back.

Weapon mastery, the attachment unlock counters and the season
challenges are all quests. The dedicated server evaluates them
against the definitions it loaded at join and reports criterion
values and completions here; the client's listProgressable route
reads back what was stored.

The codecs for these two requests were stripped from the
dedicated build like the stat writes were, so the bodies follow
our own numbering in schema.quests, authored by the server DLL.
"""
from ..routing import router
from ..schema import common
from ..schema import content
from ..schema import quests
from ..services.quests import value_of

QUEST = "/server.quest.ServerQuest"


@router.method(QUEST + "/updateQuestsProgress")
def update_quests_progress(call):
    _record("updateQuestsProgress", call)
    request = call.read(quests.UpdateQuestsProgressRequest)
    _apply(call, request.updates)
    return quests.UpdateQuestsProgressResponse.build(progress=[])


@router.method(QUEST + "/questComplete")
def quest_complete(call):
    """A completion is answered with the entries it changed, in the
    listProgressable shape: the server module converts that into
    its own records and tells the client what was unlocked."""
    _record("questComplete", call)
    request = call.read(quests.QuestCompleteRequest)
    touched = _apply(call, request.updates)
    payloads = []
    for persona_id, keys in touched.items():
        session = call.services.quests._session_for(persona_id)
        if session is not None:
            payloads.extend(call.services.quests.progress_payloads(
                session.career, keys))
    return content.ListProgressableResponse.build(progress=payloads)


def _apply(call, updates) -> dict:
    """Store a report, and say which quests it touched per player.

    A completion sends two rows for its quest, the completion and
    then what it counted. Only the first is marked completed.
    """
    changes = {}
    for raw in updates or []:
        update = quests.PlayerQuestUpdate.read(raw)
        player = common.PlayerRef.read(update.player) \
            if update.player else None
        if player is None or player.persona_id == 0:
            continue
        if update.quest_key == "":
            continue
        criteria = {}
        stage = None
        for item in update.criteria or []:
            row = quests.QuestCriterionUpdate.read(item)
            criteria[row.criterion_key] = value_of(row.value)
            if row.stage:
                stage = row.stage
        # the values the server claims, printed because a quest
        # counting somebody else's kills shows up here first
        told = " ".join(f"{name}={value:g}"
                        for name, value in criteria.items())
        print("  quest %s/%s persona=%s %s%s"
              % (update.category, update.quest_key, player.persona_id,
                 told or "no criteria",
                 " completed" if update.completed else ""), flush=True)
        changes.setdefault(player.persona_id, []).append((
            update.category, update.quest_key, criteria, stage,
            update.state if "state" in update else None,
            bool(update.completed)))
    for persona_id, rows in changes.items():
        call.services.quests.apply_updates(persona_id, rows)
    return {persona_id: [row[1] for row in rows]
            for persona_id, rows in changes.items()}


def _record(name: str, call):
    body = call.body or b""
    print("server quest %s: %d bytes %s"
          % (name, len(body), body[:160].hex()), flush=True)
