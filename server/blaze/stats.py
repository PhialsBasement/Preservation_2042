"""Stats: a player's numbers and the leaderboards built from them.

Battlefield 2042 keeps its real progression in the gRPC careers
service. The Blaze stats component is compiled into the client, but
nothing in the client drives it. It is answered here from the same
career, so a stat recorded anywhere reads back the same through
either surface. A leaderboard lists every player this server knows,
ranked on the stat asked for.
"""
import time

from .commands import Component
from .session import dispatcher, value_of
from .gamemanager import _entries
from .handlers import core_identification

STATS = Component.STATS
S = "Blaze::Stats::"
ASYNC_VALUES = 0x32
ASYNC_TREE = 0x33
# a Blaze user object is UserSessions type 1
USER_ENTITY = (0x7802, 1)
CATEGORY = "career"
FOLDER_ID = 1
# Blaze::Stats::StatRawValue, member 1 is intValue
RAW_INT = 1
ALL_TIME = 0
DAY = 86400
WEEK_DAYS = 7


def _stats(session) -> dict:
    return session.state.career.stats


def _stats_of(session, blaze_id: int) -> dict:
    """One player's numbers: theirs if they are here, else stored."""
    if blaze_id in (0, session.state.blaze_id):
        return _stats(session)
    world = session.world
    career = world.career_for(blaze_id) if world is not None else None
    return career.stats if career is not None else {}


def _players(session) -> list:
    """Every live player, the caller first.

    A leaderboard is a comparison, so it needs more than the one
    person asking for it.
    """
    world = session.world
    found = [session]
    for other in (world.sessions if world is not None else []):
        if other is session or getattr(other, "is_server", False):
            continue
        found.append(other)
    return found


def _names(session, request, tag: str) -> list:
    named = [str(name) for name in _entries(value_of(request, tag))]
    return named or sorted(_stats(session))


def _desc(name: str) -> dict:
    return {
        "CATG": CATEGORY,
        "DFLT": "0",
        "DRVD": False,
        "FRMT": "%d",
        "KIND": "int",
        "LDSC": name,
        "META": "",
        "NAME": name,
        "SDSC": name,
        "TYPE": 0,
    }


def _stat_values(session, request, names: list) -> dict:
    """StatValues for every entity the request asks about."""
    mine = session.state.blaze_id
    entities = [int(item) for item in _entries(value_of(request, "EID"))]
    rows = []
    for entity in entities or [mine]:
        held = _stats_of(session, entity)
        rows.append({
            "EID": entity,
            "ETYP": USER_ENTITY,
            "POFF": value_of(request, "POFF", 0),
            "STAT": [str(held.get(name, 0)) for name in names],
        })
    return {"STAT": rows}


def _stats_response(session, request, names: list):
    return session.build(S + "GetStatsResponse", {
        "KSSV": {"": _stat_values(session, request, names)},
    })


def _rows(session, request, raw: bool):
    """A leaderboard over the players this server knows about."""
    name = value_of(request, "NAME", "")
    listed = [int(item) for item in _entries(value_of(request, "IDLS"))]
    standing = []
    for other in _players(session):
        blaze_id = other.state.blaze_id
        if listed and blaze_id not in listed:
            continue
        standing.append((other, int(_stats_of(session, blaze_id).get(name, 0))))
    standing.sort(key=lambda entry: entry[1], reverse=True)
    rows = []
    for rank, (other, value) in enumerate(standing, start=1):
        row = {
            "RANK": rank,
            "RSTA": str(value),
            "RWFG": raw,
            "STAT": [],
            "UATT": 0,
            "USER": core_identification(other),
        }
        if raw:
            row["RWST"] = session.builder.union(S + "StatRawValue", RAW_INT,
                                                value)
        rows.append(row)
    return session.build(S + "LeaderboardStatValues", {"LDLS": rows})


def _period_ids() -> dict:
    now = int(time.time())
    day = now // DAY
    today = time.gmtime(now)
    return {
        "DBUF": 0, "DHOU": 0, "DLY": day, "DRET": 0,
        "MBUF": 0, "MDAY": 1, "MHOU": 0,
        "MLY": (today.tm_year - 1970) * 12 + today.tm_mon - 1,
        "MRET": 0, "WBUF": 0, "WDAY": 0, "WHOU": 0,
        "WLY": day // WEEK_DAYS, "WRET": 0,
    }


def _entity_count(session):
    counted = sum(1 for other in _players(session)
                  if other.state.career.stats)
    return session.build(S + "EntityCount", {"CNT": counted})


@dispatcher.on(STATS, 0x01)
def get_stat_descs(session, request):
    return session.build(S + "StatDescs", {
        "ETYP": USER_ENTITY,
        "STAT": [_desc(name) for name in _names(session, request, "STAT")],
    })


@dispatcher.on(STATS, 0x02)
def get_stats(session, request):
    return _stats_response(session, request,
                           _names(session, request, "NAME"))


@dispatcher.on(STATS, 0x03)
def get_stat_group_list(session, request):
    return session.build(S + "StatGroupList", {
        "GRPS": [{"DESC": "career statistics", "KSUM": {}, "META": "",
                  "NAME": CATEGORY}],
    })


@dispatcher.on(STATS, 0x04)
def get_stat_group(session, request):
    return session.build(S + "StatGroupResponse", {
        "CNAM": CATEGORY,
        "DESC": "career statistics",
        "ETYP": USER_ENTITY,
        "KSUM": {},
        "META": "",
        "NAME": value_of(request, "NAME", "") or CATEGORY,
        "STAT": [_desc(name) for name in sorted(_stats(session))],
    })


@dispatcher.on(STATS, 0x05)
def get_stats_by_group(session, request):
    return _stats_response(session, request, sorted(_stats(session)))


@dispatcher.on(STATS, 0x06)
def get_date_range(session, request):
    season = session.world.season
    return session.build(S + "DateRange", {
        "END": season.ends_at or int(time.time()),
        "STRT": season.starts_at,
    })


@dispatcher.on(STATS, 0x07)
def get_entity_count(session, request):
    return _entity_count(session)


@dispatcher.on(STATS, 0x0A)
def get_leaderboard_group(session, request):
    name = value_of(request, "NAME", "")
    return session.build(S + "LeaderboardGroupResponse", {
        "ASCD": False,
        "BNAM": name,
        "DESC": name,
        "ETYP": USER_ENTITY,
        "KSUM": {},
        "LBSZ": 1,
        "LIST": [_desc(name)],
        "META": "",
        "NAME": name,
        "SNAM": name,
    })


@dispatcher.on(STATS, 0x0B)
def get_leaderboard_folder_group(session, request):
    name = value_of(request, "NAME", "") or CATEGORY
    return session.build(S + "LeaderboardFolderGroup", {
        "FLDS": [],
        "META": "",
        "OWDS": name,
        "OWID": value_of(request, "FLID", 0) or FOLDER_ID,
        "OWNM": name,
        "PRID": 0,
        "SDES": name,
    })


@dispatcher.on(STATS, 0x0C)
@dispatcher.on(STATS, 0x0D)
@dispatcher.on(STATS, 0x0E)
def get_leaderboard(session, request):
    return _rows(session, request, raw=False)


@dispatcher.on(STATS, 0x15)
@dispatcher.on(STATS, 0x16)
@dispatcher.on(STATS, 0x17)
@dispatcher.on(STATS, 0xD4)
@dispatcher.on(STATS, 0xDE)
@dispatcher.on(STATS, 0xE8)
def get_leaderboard_raw(session, request):
    return _rows(session, request, raw=True)


@dispatcher.on(STATS, 0x0F)
def get_key_scopes_map(session, request):
    """Key scopes split stats by a key; the career has none."""
    return session.build(S + "KeyScopes", {"KSIT": {}})


@dispatcher.on(STATS, 0x10)
@dispatcher.on(STATS, 0xA2)
def get_stats_by_group_async(session, request):
    """Acknowledge, then deliver the values as a notification."""
    session.notify(STATS, ASYNC_VALUES, session.build(
        S + "KeyScopedStatValues", {
            "GRNM": value_of(request, "NAME", "") or CATEGORY,
            "KEY": "",
            "LAST": True,
            "STS": _stat_values(session, request, sorted(_stats(session))),
            "VID": value_of(request, "VID", 0),
        }))
    return None


@dispatcher.on(STATS, 0x11)
@dispatcher.on(STATS, 0xAC)
def get_leaderboard_tree_async(session, request):
    """Acknowledge, then deliver the one folder as a notification."""
    folder = value_of(request, "NAME", "") or CATEGORY
    session.notify(STATS, ASYNC_TREE, session.build(
        S + "LeaderboardTreeNodes", {
            "LTNL": [{
                "CHDC": 0,
                "CHDS": 0,
                "LAST": True,
                "NAME": folder,
                "NDID": FOLDER_ID,
                "RTNM": folder,
                "SDES": folder,
            }],
        }))
    return None


@dispatcher.on(STATS, 0x12)
def get_leaderboard_entity_count(session, request):
    return _entity_count(session)


@dispatcher.on(STATS, 0x13)
def get_stat_category_list(session, request):
    return session.build(S + "StatCategoryList", {
        "CATS": [{
            "CTYP": 0,
            "DESC": "career statistics",
            "ETYP": USER_ENTITY,
            "KEYS": [],
            "NAME": CATEGORY,
            "PTYP": [ALL_TIME],
        }],
    })


@dispatcher.on(STATS, 0x14)
def get_period_ids(session, request):
    return session.build(S + "PeriodIds", _period_ids())


@dispatcher.on(STATS, 0x18)
def change_keyscope_value(session, request):
    """Move an entity between key scope values; the career has none."""
    print(f"  changeKeyscopeValue {value_of(request, 'KSNM', '')!r}")
    return None


@dispatcher.on(STATS, 0x19)
def get_entity_rank(session, request):
    """Where each player asked about stands on this stat."""
    name = value_of(request, "NAME", "")
    standing = sorted(_players(session), reverse=True,
                      key=lambda other: int(
                          _stats_of(session, other.state.blaze_id).get(name, 0)))
    ranks = {other.state.blaze_id: rank
             for rank, other in enumerate(standing, start=1)}
    wanted = [int(item) for item in _entries(value_of(request, "EID"))]
    if wanted:
        ranks = {key: value for key, value in ranks.items() if key in wanted}
    return session.build(S + "GetEntityRankResponse", {"ERKM": ranks})
