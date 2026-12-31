"""Split captured replies into individually addressable records.

A reply like getDefinitions carries thousands of quest records in one
envelope. Preserving the envelope would only ever answer the exact
request that produced it, so the records are pulled apart here and
written to a content archive keyed by id. The server then assembles
whatever envelope a request calls for.

Collections named reference_* are one account's state from the
capture, kept as sample data rather than as the server's answer.
"""
import argparse
from pathlib import Path

from server.content import write_archive
from server.protobuf.codec import Message, ProtobufError

from .exchanges import by_method

CLIENT = "/client."
EADP = "/eadp."


def _sub(message, number):
    """A nested message field, or None."""
    raw = message.first(number)
    if isinstance(raw, (bytes, bytearray)):
        try:
            return Message.parse(raw)
        except ProtobufError:
            return None
    return raw


def _repeated(message, number):
    """Every occurrence of a length delimited field, as bytes."""
    return [value for value in message.get(number)
            if isinstance(value, (bytes, bytearray))]


def _text_id(number):
    def read(record, index):
        return record.text(number) or str(index)
    return read


def _varint_id(number):
    def read(record, index):
        value = record.first(number)
        return str(value) if value is not None else str(index)
    return read


def _nested_text_id(outer, inner):
    def read(record, index):
        nested = _sub(record, outer)
        if nested is not None:
            return nested.text(inner) or str(index)
        return str(index)
    return read


def _top(number):
    def select(response):
        return _repeated(response, number)
    return select


def _nested(outer, inner):
    def select(response):
        nested = _sub(response, outer)
        return _repeated(nested, inner) if nested is not None else []
    return select


def _deep(first, second, third):
    def select(response):
        nested = _sub(response, first)
        nested = _sub(nested, second) if nested is not None else None
        return _repeated(nested, third) if nested is not None else []
    return select


def _whole(number):
    def select(response):
        raw = response.first(number)
        return [bytes(raw)] if isinstance(raw, (bytes, bytearray)) else []
    return select


def _at(first, second):
    """One length delimited field inside a nested message."""
    def select(response):
        nested = _sub(response, first)
        if nested is None:
            return []
        raw = nested.first(second)
        return [bytes(raw)] if isinstance(raw, (bytes, bytearray)) else []
    return select


def _wrapped(first, second):
    """A scalar lifted into a message, so it stays a record."""
    def select(response):
        nested = _sub(response, first)
        if nested is None:
            return []
        raw = nested.first(second)
        if not isinstance(raw, (bytes, bytearray)):
            return []
        holder = Message()
        holder.set(1, bytes(raw))
        return [holder.to_bytes()]
    return select


def _constant(name):
    def read(record, index):
        return name if index == 0 else f"{name}_{index}"
    return read


# collection, method, record selector, id reader
PLAN = [
    ("quests", CLIENT + "quest.ClientQuest/getDefinitions",
     _top(1), _nested_text_id(1, 3)),
    ("translations", CLIENT + "localization.ClientLocalization/getTranslations",
     _top(3), _text_id(1)),
    ("mixes", CLIENT + "play.ClientPlay/getMixesById",
     _top(1), _text_id(1)),
    ("play_collections", CLIENT + "play.ClientPlay/getCollectionsById",
     _top(1), _text_id(1)),
    ("scheduled_collections",
     CLIENT + "play.ClientPlay/getScheduledCollections",
     _top(1), _text_id(1)),
    ("blueprints", CLIENT + "communitygames.CommunityGames/getBlueprintsById",
     _top(1), _text_id(1)),
    ("scheduled_blueprints",
     CLIENT + "communitygames.CommunityGames/getScheduledBlueprints",
     _top(1), _text_id(1)),
    ("playgrounds",
     CLIENT + "communitygames.CommunityGames/listPlaygroundsByOwnerV2",
     _nested(1, 2), _nested_text_id(1, 1)),
    ("game_servers",
     CLIENT + "communitygames.CommunityGames/getFilteredGameServers",
     _top(1), _text_id(1)),
    ("store_offers", CLIENT + "store.ClientStore/getOffers",
     _top(3), _text_id(2)),
    ("store_index", CLIENT + "store.ClientStore/getOffers",
     _whole(2), _constant("index")),
    ("store_rewards", CLIENT + "store.ClientStore/getOffers",
     _top(4), _text_id(1)),
    ("store_stamp", CLIENT + "store.ClientStore/getOffers",
     _whole(5), _constant("stamp")),
    ("rank_header", CLIENT + "rank.ClientRank/getRankConfigurations",
     _nested(1, 1), _constant("header")),
    ("translations_stamp",
     CLIENT + "localization.ClientLocalization/getTranslations",
     _whole(5), _constant("stamp")),
    ("items_progress", CLIENT + "inventory.ClientInventory/getPlayerInventory",
     _deep(1, 5, 1), _text_id(1)),
    ("progress_summary",
     CLIENT + "inventory.ClientInventory/getPlayerInventory",
     _deep(1, 5, 2), _constant("summary")),
    ("item_sources", CLIENT + "inventory.ClientInventory/getPotentialItemSources",
     _top(1), _text_id(1)),
    ("store_catalog",
     CLIENT + "first_party.ClientFirstPartyCommerce/getStoreCatalog",
     _top(1), _text_id(4)),
    ("rank_levels", CLIENT + "rank.ClientRank/getRankConfigurations",
     _nested(1, 2), _varint_id(1)),
    ("items", CLIENT + "inventory.ClientInventory/getPlayerInventory",
     _deep(1, 4, 1), _text_id(1)),
    ("seasons", CLIENT + "scheduler.ClientSeasons/getSeasons",
     _whole(2), _constant("current")),
    ("game_config", CLIENT + "config.ClientConfig/getConfig",
     _top(1), _text_id(1)),
    ("unified_actions",
     CLIENT + "unifiedmessaging.ClientUnifiedMessaging/fetchActions",
     _top(1), _text_id(1)),
    ("reference_loadouts",
     CLIENT + "inventory.ClientInventory/getPlayerInventory",
     _deep(1, 4, 5), _constant("loadout")),
    ("reference_default_loadout",
     CLIENT + "inventory.ClientInventory/getPlayerInventory",
     _deep(1, 4, 4), _constant("default")),
    ("ping_sites", EADP + "qoscoordinator.QOSCoordinator/ClientCall",
     _top(7), _text_id(1)),
    ("meta", CLIENT + "inventory.ClientInventory/getPlayerInventory",
     _wrapped(1, 3), _constant("content_revision")),
    ("reference_wallets",
     CLIENT + "inventory.ClientInventory/getPlayerWallets",
     _top(1), _text_id(1)),
    ("reference_dogtags", CLIENT + "inventory.ClientInventory/getDogTags",
     _nested(1, 2), _text_id(1)),
    ("reference_stats", CLIENT + "stats.ClientStats/getStats",
     _deep(1, 2, 2), _constant("kingston_mp")),
    ("reference_friends", EADP + "friends.v1.Friends/ListFriends",
     _top(1), _nested_text_id(1, 2)),
    ("reference_followed_hosts",
     CLIENT + "communitygames.CommunityGames/listFollowedHosts",
     _top(1), _constant("host")),
    ("reference_quest_progress",
     CLIENT + "quest.ClientQuest/listProgressable",
     _top(1), _constant("progress")),
]


def extract(capture_paths, plan=None):
    """Walk the plan over every capture, returning record triples."""
    plan = PLAN if plan is None else plan
    if isinstance(capture_paths, str):
        capture_paths = [capture_paths]
    # a collection is a snapshot, so the first capture that has one
    # wins and later captures only fill in what is still missing
    per_capture = [by_method(path) for path in capture_paths]
    records = []
    seen = {}
    filled = set()
    for collection, method, select, read_id in plan:
        exchanges = []
        for grouped in per_capture:
            found = grouped.get(method, [])
            if found and (collection not in filled):
                exchanges = found
                filled.add(collection)
                break
        for exchange in exchanges:
            if not exchange.response:
                continue
            try:
                envelope = Message.parse(exchange.response)
            except ProtobufError:
                continue
            for index, payload in enumerate(select(envelope)):
                try:
                    record = Message.parse(payload)
                except ProtobufError:
                    record = Message()
                identifier = _unique(seen, collection,
                                     read_id(record, index), payload)
                if identifier is None:
                    continue
                records.append((collection, identifier, payload))
    return records


def _unique(seen, collection: str, identifier: str, payload: bytes):
    """Keep a repeated id apart, and drop an exact duplicate.

    Two records can share an id, and the same call can be captured
    twice. The first case must not lose a record, the second must
    not double one.
    """
    key = (collection, identifier)
    held = seen.get(key)
    if held is None:
        seen[key] = payload
        return identifier
    if held == payload:
        return None
    suffix = 2
    while (collection, f"{identifier}#{suffix}") in seen:
        suffix += 1
    unique = f"{identifier}#{suffix}"
    seen[(collection, unique)] = payload
    return unique


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("captures", nargs="+")
    parser.add_argument("--out", default="data/content.bfa")
    args = parser.parse_args()

    records = extract(args.captures)
    counts = {}
    for collection, _identifier, payload in records:
        entry = counts.setdefault(collection, [0, 0])
        entry[0] += 1
        entry[1] += len(payload)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    write_archive(args.out, records)
    for collection in sorted(counts):
        count, size = counts[collection]
        print(f"{count:7} records {size:9} bytes  {collection}")
    print(f"wrote {len(records)} records to {args.out}")


if __name__ == "__main__":
    main()
