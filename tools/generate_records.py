"""Write a descriptor for every message type in the archive.

Coverage comes first: each of the resolved types gets a descriptor
so no record is ever handled as raw bytes. Names come second, from
the table below, which is filled in as each structure is understood.
A field with no entry keeps a positional name and is reported by
tools/verify_records so the remaining work stays visible.
"""
import argparse
from pathlib import Path

from server.content import ContentStore

from .resolve import resolve_store

# path to field number to name, for structures we understand
NAMES = {
    # an item, its definition, and every way it can be obtained.
    # each source field is a different kind, named by its own sid
    "items": {1: "item_id", 7: "definition", 8: "sources"},
    "items.7": {1: "definition_id", 3: "category", 4: "attributes"},
    "items.7.4": {1: "entries"},
    "items.7.4.1": {1: "index", 2: "value_id"},
    "items.8": {1: "unknown", 3: "rank", 4: "quest", 5: "purchase",
                6: "edition", 7: "season"},
    "items.8.1": {1: "source_id"},
    "items.8.3": {1: "source_id", 3: "rank_level"},
    "items.8.4": {1: "source_id", 2: "quest_key"},
    "items.8.5": {1: "source_id", 3: "product_id", 4: "offer_ref"},
    "items.8.6": {1: "entitlement_sid", 2: "edition"},
    "items.8.7": {1: "playstyle_sid", 2: "season", 3: "tier"},
    "items_progress": {1: "item_id", 7: "definition", 8: "sources"},
    "items_progress.7": {1: "definition_id", 3: "category",
                         4: "attributes"},
    "items_progress.7.4": {1: "entries"},
    "items_progress.7.4.1": {1: "index", 2: "value_id"},
    "items_progress.8": {1: "unknown", 3: "rank", 4: "quest",
                         5: "purchase", 6: "edition", 7: "season"},
    "items_progress.8.1": {1: "source_id"},
    "items_progress.8.3": {1: "source_id", 3: "rank_level"},
    "items_progress.8.4": {1: "source_id", 2: "quest_key"},
    "items_progress.8.5": {1: "source_id", 3: "product_id",
                           4: "offer_ref"},
    "items_progress.8.6": {1: "entitlement_sid", 2: "edition"},
    "items_progress.8.7": {1: "playstyle_sid", 2: "season", 3: "tier"},
    "item_sources.2": {3: "rank", 4: "quest", 5: "purchase",
                       6: "edition"},
    "item_sources.2.3": {1: "source_id", 3: "rank_level"},
    "item_sources.2.4": {1: "source_id", 2: "quest_key"},
    "item_sources.2.5": {1: "source_id", 3: "product_id",
                         4: "offer_ref"},
    "item_sources.2.6": {1: "entitlement_sid", 2: "edition"},
    "translations": {1: "string_id", 2: "text", 3: "locale"},
    "translations_stamp": {1: "revision"},
    "progress_summary": {1: "loadout_id", 3: "version", 4: "groups"},
    "progress_summary.4": {1: "slots"},
    "progress_summary.4.1": {1: "slot_index", 2: "item_id"},
    "reference_loadouts": {1: "loadout_id"},
    "reference_default_loadout": {1: "loadout_id"},
    "ping_sites": {1: "name", 2: "address", 3: "port", 4: "token",
                   5: "packet_size"},
    "reference_wallets": {1: "currency", 2: "amount"},
    "reference_stats": {1: "stats"},
    "reference_stats.1": {1: "name", 2: "value"},
    "reference_dogtags": {1: "tag_id", 2: "taken_at", 3: "count",
                          4: "victim", 5: "sequence", 6: "owner",
                          7: "definition_id"},
    "reference_dogtags.2": {1: "seconds", 2: "nanos"},
    "reference_dogtags.4": {1: "player_id"},
    "reference_dogtags.6": {1: "player_id", 2: "display_name"},
    "reference_friends": {1: "persona", 3: "metadata"},
    "reference_friends.1": {1: "key", 2: "display_name", 3: "alias"},
    "reference_friends.1.1": {1: "id"},
    "reference_friends.1.1.1": {1: "persona_id"},
    # a quest: what to do, how it is measured, what it pays out
    "quests": {1: "identity", 2: "view_id", 3: "attributes",
               4: "definition"},
    "quests.1": {2: "category", 3: "key"},
    "quests.3": {1: "name", 2: "value"},
    "quests.4": {1: "key", 2: "kind", 4: "award_group", 5: "award_type",
                 6: "award_count", 8: "criteria", 9: "rewards",
                 12: "name_sid", 13: "description_sid", 15: "experience",
                 17: "available_from", 18: "available_to", 21: "visible",
                 22: "tags"},
    "quests.4.8": {1: "criterion_key", 2: "target_value", 3: "stage",
                   4: "stat_id", 5: "axioms", 6: "label_sid",
                   7: "operator", 8: "checksum"},
    "quests.4.8.5": {1: "axiom_id", 2: "filters", 3: "terms",
                     4: "aggregation"},
    "quests.4.8.5.2": {1: "subject", 2: "operation", 3: "value"},
    "quests.4.8.5.2.1": {1: "parameter_type", 2: "detail",
                         3: "parameter_id", 4: "category_id"},
    "quests.4.8.5.2.3": {1: "parameter_type", 2: "detail",
                         3: "parameter_id", 4: "category_id"},
    "quests.4.9": {1: "reward_key", 2: "tier", 3: "amount"},
    "quests.4.15": {1: "amount", 3: "currency_id"},
    "reference_quest_progress": {1: "category", 2: "entries"},
    "reference_quest_progress.2": {1: "quest_key", 7: "updated_at",
                                   9: "state"},
    "reference_quest_progress.2.7": {1: "seconds", 2: "nanos"},
    "rank_levels": {1: "level", 2: "xp_required", 3: "badge", 4: "label",
                    5: "string_id"},
    "rank_levels.3": {1: "badge"},
    "rank_levels.4": {1: "label"},
    "store_rewards": {1: "reward_key", 2: "item_ref"},
    "store_rewards.2": {1: "item"},
    "store_rewards.2.1": {1: "item_id"},
    "store_offers": {1: "product", 2: "name_sid", 3: "description_sid",
                     4: "kind", 8: "contents", 9: "price",
                     10: "sort_order", 11: "enabled", 15: "schedule"},
    "meta": {1: "value"},
    "store_offers.1": {1: "product_id", 2: "catalog_id"},
    "store_offers.9": {1: "purchase_type", 2: "price"},
    "store_offers.9.2": {1: "currency", 2: "amount"},
    "store_offers.15": {1: "available_from"},
    "quests.4.8.5.3": {1: "parameter_type", 2: "detail",
                       3: "parameter_id"},
    "quests.4.8.5.2.3.2": {4: "value_id"},
    "reference_quest_progress.2": {1: "quest_key", 2: "scope",
                                   5: "progress", 6: "stages",
                                   7: "updated_at", 9: "state"},
    "mixes.10": {1: "rotation"},
    "mixes.10.1": {1: "map", 2: "mode", 3: "max_players", 4: "rounds",
                   6: "mode_variant"},
    "blueprints.3.2.10.2": {1: "source", 2: "kind"},
    "blueprints.3.2.10.2.1": {2: "path"},
    "blueprints.3.5.2.4.2.1": {1: "slot", 2: "path"},
    # a mutator value is a default plus the range it may take
    "blueprints.3.1.3.7": {1: "default", 2: "constraint"},
    "blueprints.3.1.3.7.1": {1: "value"},
    "blueprints.3.1.3.7.2": {1: "range"},
    "blueprints.3.1.3.7.2.1": {1: "minimum", 2: "maximum"},
    "blueprints.3.1.3.8": {1: "default", 2: "constraint"},
    "blueprints.3.1.3.8.2": {1: "range", 2: "options"},
    "blueprints.3.1.3.8.2.1": {1: "minimum", 2: "maximum"},
    "blueprints.3.1.3.9": {1: "default", 2: "option_count"},
    "blueprints.3.1.3.10": {1: "default", 2: "constraint"},
    "blueprints.3.1.3.10.1": {1: "value", 2: "option_count"},
    "blueprints.3.1.3.10.2": {1: "range", 2: "options"},
    "blueprints.3.1.3.10.2.1": {1: "minimum", 2: "maximum"},
    "blueprints.3.1.3.11": {1: "default", 2: "constraint"},
    "blueprints.3.1.3.11.1": {1: "value", 2: "option_count"},
    "blueprints.3.1.3.11.2": {1: "range"},
    "blueprints.3.1.3.11.2.1": {1: "minimum", 2: "maximum"},
    "blueprints.3.2.4": {1: "value", 2: "metadata"},
    "blueprints.3.2.5": {1: "value", 2: "metadata"},
    "blueprints.3.2.7": {1: "value", 2: "metadata"},
    "blueprints.3.2.8": {1: "value", 2: "metadata"},
    # the Portal blueprint: mutators, map rotation, item catalogue
    "blueprints": {1: "blueprint_id", 2: "version", 3: "rules",
                   4: "digest", 5: "presets", 6: "limits", 7: "tags"},
    "blueprints.3": {1: "mutators", 2: "map_modes", 4: "metadata",
                     5: "catalog"},
    "blueprints.3.1": {1: "key", 2: "scope", 3: "definition",
                       4: "labels", 5: "checksum"},
    "blueprints.3.1.4": {1: "entries"},
    "blueprints.3.1.4.1": {1: "slot", 2: "string_id"},
    "blueprints.3.2": {1: "map", 2: "mode", 3: "mode_variant",
                       10: "labels"},
    "blueprints.3.2.10": {1: "entries", 2: "assets"},
    "blueprints.3.2.10.1": {1: "slot", 2: "string_id"},
    "blueprints.3.5": {1: "categories", 2: "items"},
    "blueprints.3.5.1": {1: "key", 2: "name", 3: "item_ids"},
    "blueprints.3.5.2": {1: "item_id", 2: "name", 3: "variant_ids",
                         4: "metadata"},
    "blueprints.3.5.2.4": {1: "labels", 2: "assets"},
    "blueprints.3.5.2.4.1": {1: "slot", 2: "string_id"},
    "blueprints.3.5.2.4.2": {1: "value", 2: "kind"},
    "blueprints.3.5.2.4.2.1": {1: "slot", 2: "text"},
    "blueprints.5": {3: "custom", 4: "classic"},
    "blueprints.5.3": {1: "preset_id", 2: "blueprint_id",
                       3: "rotation", 4: "rules", 8: "labels"},
    "blueprints.5.4": {1: "preset_id", 2: "blueprint_id",
                       3: "rotation", 4: "rules", 8: "labels"},
    "blueprints.5.3.3": {1: "entries"},
    "blueprints.5.4.3": {1: "entries"},
    "blueprints.5.3.3.1": {1: "map", 2: "mode", 3: "max_players",
                           4: "rounds", 6: "mode_variant"},
    "blueprints.5.4.3.1": {1: "map", 2: "mode", 3: "max_players",
                           4: "rounds", 6: "mode_variant"},
    "blueprints.5.3.4": {1: "key", 3: "value", 4: "checksum"},
    "blueprints.5.4.4": {1: "key", 3: "value", 4: "checksum"},
    "game_config": {1: "name", 2: "revision", 3: "settings", 4: "digest",
                    5: "presets", 6: "limits", 7: "tags"},
    "mixes": {1: "mix_id", 2: "kind", 3: "name", 4: "detail", 9: "settings"},
    "mixes.9": {1: "key", 2: "group", 3: "value"},
    "store_catalog": {3: "product", 4: "offer_id", 6: "detail"},
    "store_catalog.3": {1: "product_id"},
    "item_sources": {1: "item_id", 2: "source"},
    "seasons": {2: "number"},
}

HEADER = '''"""Descriptors for every preserved content record.

Generated by tools/generate_records.py from the archive, then
curated: field numbers come from the wire, names come from the
table in that script. Every message type in the archive appears
here, so a record is always parsed into fields rather than carried
around as bytes.

Regenerate after extracting new content, then fill in any name that
still reads as a bare position.
"""
from .descriptor import Descriptor, Kind

'''


def _safe(sample: str) -> str:
    """A sample trimmed to something safe for a source comment."""
    keep = [char for char in sample[:24]
            if char.isprintable() and char not in "#\\"]
    return "".join(keep).strip()


def identifier(path: str) -> str:
    """A Python name for a path such as quests.4.8."""
    parts = path.replace(".", "_").split("_")
    return "".join(part.capitalize() if part.isalpha() else f"F{part}"
                   for part in parts)


def render(resolved: dict) -> str:
    out = [HEADER]
    names = []
    for path in sorted(resolved):
        fields = resolved[path]
        symbol = identifier(path)
        names.append((path, symbol))
        out.append(f"{symbol} = Descriptor({path!r}, [\n")
        table = NAMES.get(path, {})
        for number, (kind, repeated, samples) in sorted(fields.items()):
            name = table.get(number, f"f{number}")
            tail = ", True" if repeated else ""
            comment = ""
            shown = ", ".join(_safe(sample) for sample in samples[:2])
            if shown.strip():
                comment = f"  # {shown}"
            out.append(f"    ({number}, {name!r}, Kind.{kind}{tail}),"
                       f"{comment}\n")
        out.append("])\n\n")
    out.append("RECORDS = {\n")
    for path, symbol in names:
        out.append(f"    {path!r}: {symbol},\n")
    out.append("}\n")
    return "".join(out)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--archive", default="data/content.bfa")
    parser.add_argument("--out", default="server/grpc/schema/records.py")
    args = parser.parse_args()

    store = ContentStore()
    store.load(args.archive)
    resolved = resolve_store(store)
    source = render(resolved)
    Path(args.out).write_text(source)
    named = 0
    total = 0
    for path, fields in resolved.items():
        table = NAMES.get(path, {})
        for number in fields:
            total += 1
            if number in table:
                named += 1
    print(f"{len(resolved)} descriptors, {total} fields, {named} named "
          f"({100 * named // max(total, 1)}%)")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
