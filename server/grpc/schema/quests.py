"""Quest progress: what the menu reads and what the match reports.

The entry shapes are the ones the client's listProgressable reply
carried in the capture. A quest's progress is one entry per quest
key inside a category group: the criterion values, the stage list,
the completion count and the time of the last change.

The two server writes, updateQuestsProgress and questComplete, had
their codecs stripped from the dedicated build, so their bodies use
our own numbering, authored by the server DLL from the arguments the
quest module passes its provider.
"""
from .descriptor import Descriptor, Kind

CriterionProgress = Descriptor("CriterionProgress", [
    (1, "criterion_key", Kind.TEXT),
    (2, "value", Kind.FIXED64),
])

CriterionProgressList = Descriptor("CriterionProgressList", [
    (1, "criteria", Kind.MESSAGE, True),
])

QuestProgressEntry = Descriptor("QuestProgressEntry", [
    (1, "quest_key", Kind.TEXT),
    (2, "scope", Kind.BYTES),
    (5, "progress", Kind.BYTES),
    (6, "stages", Kind.BYTES),
    (7, "updated_at", Kind.MESSAGE),
    (8, "window", Kind.MESSAGE),
    (9, "state", Kind.VARINT),
])

QuestProgressCategory = Descriptor("QuestProgressCategory", [
    (1, "category", Kind.TEXT),
    (2, "entries", Kind.MESSAGE, True),
])

QuestCriterionUpdate = Descriptor("QuestCriterionUpdate", [
    (1, "criterion_key", Kind.TEXT),
    (2, "value", Kind.FIXED64),
    (3, "stage", Kind.VARINT),
])

PlayerQuestUpdate = Descriptor("PlayerQuestUpdate", [
    (1, "player", Kind.MESSAGE),
    (2, "category", Kind.TEXT),
    (3, "quest_key", Kind.TEXT),
    (4, "criteria", Kind.MESSAGE, True),
    (5, "state", Kind.VARINT),
    (6, "completed", Kind.VARINT),
    (7, "progress", Kind.VARINT),
])

UpdateQuestsProgressRequest = Descriptor("UpdateQuestsProgressRequest", [
    (1, "updates", Kind.MESSAGE, True),
])

QuestCompleteRequest = Descriptor("QuestCompleteRequest", [
    (1, "updates", Kind.MESSAGE, True),
])

UpdateQuestsProgressResponse = Descriptor("UpdateQuestsProgressResponse", [
    (1, "progress", Kind.MESSAGE, True),
])
