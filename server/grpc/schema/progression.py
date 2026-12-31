"""Rank, experience and career statistics."""
from .descriptor import Descriptor, Kind

StatEntry = Descriptor("StatEntry", [
    (1, "name", Kind.TEXT),
    (2, "value", Kind.VARINT),
])

StatSet = Descriptor("StatSet", [
    (1, "stats", Kind.MESSAGE, True),
])

StatCategory = Descriptor("StatCategory", [
    (1, "category", Kind.TEXT),
    (2, "values", Kind.MESSAGE),
])

PlayerStats = Descriptor("PlayerStats", [
    (1, "player", Kind.MESSAGE),
    (2, "category", Kind.MESSAGE),
])

GetStatsRequest = Descriptor("GetStatsRequest", [
    (1, "category", Kind.TEXT),
    (2, "player", Kind.MESSAGE),
])

GetStatsResponse = Descriptor("GetStatsResponse", [
    (1, "stats", Kind.MESSAGE),
])

# the same common.stats.types messages as the dedicated server
# uses them: several categories and players per call
ServerGetStatsRequest = Descriptor("GetStatsRequest", [
    (1, "categories", Kind.TEXT, True),
    (2, "players", Kind.MESSAGE, True),
    (3, "stat_ids", Kind.TEXT, True),
])

ServerPlayerStats = Descriptor("PlayerStats", [
    (1, "player", Kind.MESSAGE),
    (2, "category", Kind.MESSAGE, True),
])

ServerGetStatsResponse = Descriptor("GetStatsResponse", [
    (1, "player_stats", Kind.MESSAGE, True),
])

# the two write requests. their codecs were stripped from the
# dedicated build, so the numbering here is ours, mirrored by
# the DLL's RpcFillRankXp and RpcFillStatReport. EA's type
# names survive and are kept
RankExperienceUpdate = Descriptor("RankExperienceUpdate", [
    (1, "player", Kind.MESSAGE),
    (2, "rank_type", Kind.VARINT),
    (3, "experience", Kind.VARINT),
])

UpdatePlayerRankExperienceRequest = Descriptor(
    "UpdatePlayerRankExperienceRequest", [
        (1, "updates", Kind.MESSAGE, True),
    ])

StatUpdate = Descriptor("StatUpdate", [
    (1, "value", Kind.VARINT),
])

StatsEntry = Descriptor("StatsEntry", [
    (1, "key", Kind.TEXT),
    (2, "value", Kind.MESSAGE),
])

CategoryPlayerStatUpdate = Descriptor("CategoryPlayerStatUpdate", [
    (1, "player", Kind.MESSAGE),
    (2, "category", Kind.TEXT),
    (3, "stats", Kind.MESSAGE, True),
])

UpdateCategoryStatsRequest = Descriptor("UpdateCategoryStatsRequest", [
    (1, "updates", Kind.MESSAGE, True),
])

RankBadge = Descriptor("RankBadge", [
    (1, "badge", Kind.TEXT),
])

RankLabel = Descriptor("RankLabel", [
    (1, "label", Kind.TEXT),
])

RankLevel = Descriptor("RankLevel", [
    (1, "level", Kind.VARINT),
    (2, "xp_required", Kind.VARINT),
    (3, "badge", Kind.MESSAGE),
    (4, "label", Kind.MESSAGE),
    (5, "string_id", Kind.TEXT),
])

RankLadder = Descriptor("RankLadder", [
    (1, "header", Kind.MESSAGE),
    (2, "levels", Kind.MESSAGE, True),
])

GetRankConfigurationsResponse = Descriptor(
    "GetRankConfigurationsResponse", [
        (1, "ladder", Kind.MESSAGE),
    ])

# read out of the client's own parser, tag switch and all
UInt64Value = Descriptor("UInt64Value", [
    (1, "value", Kind.VARINT),
])

# a oneof over the rank ladders. career is the empty message,
# so the career type on the wire is field 1 with no payload
RankType = Descriptor("RankType", [
    (1, "career", Kind.MESSAGE),
    (2, "battlepass_progression", Kind.MESSAGE),
    (3, "battlepass_prestige", Kind.MESSAGE),
    (4, "battlepass_xp_exchange", Kind.MESSAGE),
])

RankStatus = Descriptor("RankStatus", [
    (1, "rank_type", Kind.MESSAGE),
    (2, "current_level", Kind.VARINT),
    (3, "acknowledged_level", Kind.VARINT),
    (4, "level_experience", Kind.VARINT),
    (5, "total_experience", Kind.VARINT),
    (6, "experience_for_next_level", Kind.MESSAGE),
    (7, "includes_reward", Kind.VARINT),
    (8, "experience_before_daily_cap", Kind.MESSAGE),
    (9, "daily_experience_limit", Kind.MESSAGE),
])

PlayerRankStatus = Descriptor("PlayerRankStatus", [
    (1, "player", Kind.MESSAGE),
    (2, "statuses", Kind.MESSAGE, True),
])

# protobuf.common.rank.types.RankUpStatus, from the extracted
# proto. one level gained, named by where it came from and
# where it went
RankUpStatus = Descriptor("RankUpStatus", [
    (1, "rank_type", Kind.MESSAGE),
    (2, "previous_level", Kind.VARINT),
    (3, "current_level", Kind.VARINT),
    (4, "experience_required_for_next_level", Kind.MESSAGE),
    (5, "player", Kind.MESSAGE),
    (6, "includes_reward", Kind.VARINT),
    (7, "timestamp", Kind.MESSAGE),
    (8, "rewards", Kind.MESSAGE, True),
])

# protobuf.common.rank.types.RankUpNotification, one message on
# the getRankUpNotifications stream. EA opens it with an empty
# status, then sends a rank status per level gained
RankUpNotification = Descriptor("RankUpNotification", [
    (1, "rank_status", Kind.MESSAGE),
    (2, "status", Kind.MESSAGE),
])

GetRankStatusResponse = Descriptor("GetRankStatusResponse", [
    (1, "players", Kind.MESSAGE, True),
])

RankQuery = Descriptor("RankQuery", [
    (1, "keys", Kind.MESSAGE, True),
])

# the server asks on behalf of the players in its match, so
# unlike the client form this one names who it wants
GetRankStatusRequest = Descriptor("GetRankStatusRequest", [
    (1, "players", Kind.MESSAGE, True),
    (2, "rank_types", Kind.MESSAGE, True),
    (3, "context", Kind.VARINT),
])

XPMultiplierList = Descriptor("XPMultiplierList", [
    (1, "context", Kind.MESSAGE),
])

XPMultiplierContext = Descriptor("XPMultiplierContext", [
    (1, "player", Kind.MESSAGE),
])
