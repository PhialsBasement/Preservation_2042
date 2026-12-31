"""Authored game content: quests, mixes, collections, strings.

These records were written by the game's designers, so preserving
them means keeping the records themselves. What is constructed here
is the envelope: which records a request selects, in what order, with
what paging. The content store holds the records and can add, edit
or drop one without touching this file.
"""
from .descriptor import Descriptor, Kind

Attribute = Descriptor("Attribute", [
    (1, "name", Kind.TEXT),
    (2, "value", Kind.TEXT),
])

QuestKey = Descriptor("QuestKey", [
    (2, "category", Kind.TEXT),
    (3, "key", Kind.TEXT),
])

QuestTarget = Descriptor("QuestTarget", [
    (1, "key", Kind.TEXT),
    (2, "required", Kind.VARINT),
])

QuestDefinition = Descriptor("QuestDefinition", [
    (1, "identity", Kind.MESSAGE),
    (2, "view_id", Kind.TEXT),
    (3, "attributes", Kind.MESSAGE, True),
    (4, "target", Kind.MESSAGE),
])

GetDefinitionsRequest = Descriptor("GetDefinitionsRequest", [
    (1, "view", Kind.TEXT),
])

GetDefinitionsResponse = Descriptor("GetDefinitionsResponse", [
    (1, "definitions", Kind.MESSAGE, True),
])

ListProgressableRequest = Descriptor("ListProgressableRequest", [
    (1, "player", Kind.MESSAGE),
    (2, "view", Kind.TEXT),
])

ListProgressableResponse = Descriptor("ListProgressableResponse", [
    (1, "progress", Kind.MESSAGE, True),
])

MixSetting = Descriptor("MixSetting", [
    (1, "key", Kind.TEXT),
    (2, "group", Kind.TEXT),
    (3, "value", Kind.MESSAGE),
])

Mix = Descriptor("Mix", [
    (1, "mix_id", Kind.TEXT),
    (2, "kind", Kind.TEXT),
    (3, "name", Kind.TEXT),
    (4, "detail", Kind.MESSAGE),
    (9, "settings", Kind.MESSAGE, True),
])

GetMixesByIdRequest = Descriptor("GetMixesByIdRequest", [
    (1, "mix_ids", Kind.TEXT, True),
])

GetMixesByIdResponse = Descriptor("GetMixesByIdResponse", [
    (1, "mixes", Kind.MESSAGE, True),
])

CollectionKey = Descriptor("CollectionKey", [
    (1, "collection_id", Kind.TEXT),
    (2, "kind", Kind.TEXT),
])

GetCollectionsByIdRequest = Descriptor("GetCollectionsByIdRequest", [
    (1, "keys", Kind.MESSAGE, True),
])

GetCollectionsByIdResponse = Descriptor("GetCollectionsByIdResponse", [
    (1, "collections", Kind.MESSAGE, True),
])

GetScheduledCollectionsRequest = Descriptor(
    "GetScheduledCollectionsRequest", [
        (1, "platform_account_id", Kind.TEXT),
    ])

GetScheduledCollectionsResponse = Descriptor(
    "GetScheduledCollectionsResponse", [
        (1, "schedule", Kind.MESSAGE),
    ])

GetTranslationsRequest = Descriptor("GetTranslationsRequest", [
    (1, "scope", Kind.MESSAGE),
    (4, "stamp", Kind.MESSAGE),
])

Translation = Descriptor("Translation", [
    (1, "string_id", Kind.TEXT),
    (2, "text", Kind.BYTES),
    (3, "locale", Kind.VARINT),
])

TranslationStamp = Descriptor("TranslationStamp", [
    (1, "revision", Kind.VARINT),
])

GetTranslationsResponse = Descriptor("GetTranslationsResponse", [
    (3, "translations", Kind.MESSAGE, True),
    (5, "stamp", Kind.MESSAGE),
])

BlueprintQuery = Descriptor("BlueprintQuery", [
    (1, "blueprint_id", Kind.TEXT),
    (2, "locale", Kind.TEXT),
    (3, "options", Kind.BYTES),
])

BlueprintList = Descriptor("BlueprintList", [
    (1, "blueprints", Kind.MESSAGE, True),
])

PlaygroundQuery = Descriptor("PlaygroundQuery", [
    (2, "kind", Kind.TEXT),
])

PlaygroundPage = Descriptor("PlaygroundPage", [
    (2, "playgrounds", Kind.MESSAGE, True),
])

PlaygroundList = Descriptor("PlaygroundList", [
    (1, "page", Kind.MESSAGE),
])

SeasonSchedule = Descriptor("SeasonSchedule", [
    (2, "current", Kind.MESSAGE),
])

GetSeasonsResponse = Descriptor("GetSeasonsResponse", [
    (2, "seasons", Kind.MESSAGE),
])

ServerFilters = Descriptor("ServerFilters", [
    (1, "modes", Kind.TEXT, True),
    (2, "maps", Kind.TEXT, True),
    (3, "players", Kind.MESSAGE),
    (4, "slots", Kind.MESSAGE),
    (7, "options", Kind.BYTES),
    (8, "range", Kind.MESSAGE),
])

ServerQuery = Descriptor("ServerQuery", [
    (1, "filters", Kind.MESSAGE),
    (2, "context", Kind.MESSAGE),
    (3, "sort", Kind.MESSAGE),
    (4, "cursor", Kind.BYTES),
    (5, "page_size", Kind.VARINT),
])

GameServer = Descriptor("GameServer", [
    (1, "server_id", Kind.TEXT),
    (2, "name", Kind.TEXT),
    (3, "detail", Kind.BYTES),
    (4, "population", Kind.MESSAGE),
    (5, "region", Kind.TEXT),
    (6, "mode", Kind.TEXT),
    (7, "map", Kind.TEXT),
    (8, "owner", Kind.MESSAGE),
    (9, "fill", Kind.VARINT),
    (10, "state", Kind.VARINT),
    (14, "host", Kind.MESSAGE),
    (15, "latency", Kind.MESSAGE),
    (17, "tags", Kind.MESSAGE, True),
    (18, "extra", Kind.BYTES),
])

ServerList = Descriptor("ServerList", [
    (1, "servers", Kind.MESSAGE, True),
    (2, "total", Kind.VARINT),
])

ActionQuery = Descriptor("ActionQuery", [
    (1, "context", Kind.BYTES),
    (2, "requests", Kind.MESSAGE, True),
])

ActionList = Descriptor("ActionList", [
    (1, "actions", Kind.MESSAGE, True),
])
