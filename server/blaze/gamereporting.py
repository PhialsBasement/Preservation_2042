"""GameReporting: the end of round report, and reading reports back.

The client sends exactly one command here, submitTrustedEndGameReport,
at the end of a round, and expects a void reply. Its Kingston report
says which players won. This server folds that into the career as
games played and wins, keeps the report as history for the query
commands, and pushes ResultNotification, the push EA's server sends
once a report is processed. The client decodes that push and drops
it, since it registers no handler for it.
"""
import time

from .commands import Component
from .session import dispatcher, value_of
from .gamemanager import REPORT_TYPE, _entries

GAME_REPORTING = Component.GAME_REPORTING
GR = "Blaze::GameReporting::"
RESULT = 0x72
HISTORY_QUERY = "recentGames"
HISTORY_VIEW = "playerHistory"
GAMES_PLAYED = "gamesPlayed"
WINS = "wins"
NO_ERROR = 0


def _results(report) -> dict:
    """Every player the Kingston report names, and whether they won."""
    inner = getattr(report, "value", report)
    players = value_of(inner, "PLYR") if hasattr(inner, "get") else None
    return {int(player_id): bool(value_of(entry, "BWON", 0))
            for player_id, entry in _entries(players)}


def _credit(world, blaze_id: int, won: bool) -> bool:
    """Count a finished round on one player's career."""
    career = world.career_for(blaze_id) if world is not None else None
    if career is None:
        return False
    career.set_stat(GAMES_PLAYED, career.stats.get(GAMES_PLAYED, 0) + 1)
    if won:
        career.set_stat(WINS, career.stats.get(WINS, 0) + 1)
    world.keep_career(blaze_id, career)
    return True


def _record(session, request, final: bool, online: bool = True):
    """Keep a report, credit the career, and push the result."""
    report = value_of(request, "RPRT")
    grid = value_of(report, "GRID", 0)
    name = value_of(report, "GTYP", "") or REPORT_TYPE
    world = session.world
    results = _results(value_of(report, "GAME"))
    won = results.get(session.state.blaze_id, False)
    credited = 0
    if final:
        world.matches.decided(results)
        # the dedicated server reports for everybody who played, so
        # each named player is credited on their own career
        for blaze_id, player_won in results.items():
            credited += 1 if _credit(world, blaze_id, player_won) else 0
        if not results:
            career = session.state.career
            career.set_stat(GAMES_PLAYED,
                            career.stats.get(GAMES_PLAYED, 0) + 1)
    history = session.world.game_reports
    history.append({
        "FGRE": "",
        "FLAG": 0,
        "GHID": len(history) + 1,
        "GRID": grid,
        "GTYP": name,
        "ONLI": online,
        "TIME": int(time.time()),
        "TRM": {},
    })
    print(f"  game report {grid} {name!r} final={final} won={won}, "
          f"{len(results)} player(s) named, {credited} credited")
    session.notify(GAME_REPORTING, RESULT, session.build(
        GR + "ResultNotification", {
            "EROR": NO_ERROR,
            "FNL": final,
            "GHID": len(history),
            "GRID": grid,
        }))
    return None


def _query(name: str) -> dict:
    return {"COLS": [], "FILT": [], "GTYP": REPORT_TYPE, "MGRR": 10,
            "QNAM": name}


def _view_info(name: str) -> dict:
    return {"DESC": "", "GTYP": REPORT_TYPE, "META": "", "VNAM": name}


def _view(session):
    return session.build(GR + "GetGameReportViewResponse",
                         {"ENID": [session.state.blaze_id], "LGRC": []})


@dispatcher.on(GAME_REPORTING, 0x01)
def submit_game_report(session, request):
    return _record(session, request, final=True)


@dispatcher.on(GAME_REPORTING, 0x02)
def submit_offline_game_report(session, request):
    return _record(session, request, final=True, online=False)


@dispatcher.on(GAME_REPORTING, 0x64)
def submit_trusted_mid_game_report(session, request):
    return _record(session, request, final=False)


@dispatcher.on(GAME_REPORTING, 0x65)
def submit_trusted_end_game_report(session, request):
    return _record(session, request, final=True)


@dispatcher.on(GAME_REPORTING, 0x03)
def submit_game_events(session, request):
    events = list(_entries(value_of(request, "GMES")))
    print(f"  game events {value_of(request, 'PROC', '')!r}: "
          f"{len(events)}")
    return None


@dispatcher.on(GAME_REPORTING, 0x04)
def get_game_report_query(session, request):
    name = value_of(request, "QNAM", "") or HISTORY_QUERY
    return session.build(GR + "GameReportQuery", _query(name))


@dispatcher.on(GAME_REPORTING, 0x05)
def get_game_report_queries_list(session, request):
    return session.build(GR + "GameReportQueriesList",
                         {"QUER": [_query(HISTORY_QUERY)]})


@dispatcher.on(GAME_REPORTING, 0x06)
def get_game_reports(session, request):
    """Kept reports, newest first, up to the count asked for."""
    newest = list(reversed(session.world.game_reports))
    limit = value_of(request, "MGRR", 0)
    return session.build(GR + "GameReportsList",
                         {"GMRS": newest[:limit] if limit else newest})


@dispatcher.on(GAME_REPORTING, 0x07)
def get_game_report_view(session, request):
    return _view(session)


@dispatcher.on(GAME_REPORTING, 0x0E)
def get_tournament_game_report_view(session, request):
    return _view(session)


@dispatcher.on(GAME_REPORTING, 0x08)
def get_game_report_view_info(session, request):
    name = value_of(request, "VNAM", "") or HISTORY_VIEW
    return session.build(GR + "GameReportViewInfo", _view_info(name))


@dispatcher.on(GAME_REPORTING, 0x09)
def get_game_report_view_info_list(session, request):
    return session.build(GR + "GameReportViewInfosList",
                         {"INFO": [_view_info(HISTORY_VIEW)]})


@dispatcher.on(GAME_REPORTING, 0x0A)
def get_game_report_types(session, request):
    return session.build(GR + "GetGameReportTypesResponse",
                         {"GRTS": [{"GTNA": REPORT_TYPE, "HIST": []}]})


@dispatcher.on(GAME_REPORTING, 0x0B)
def update_metric(session, request):
    """A server metric the client counts up, which is only logged."""
    print(f"  updateMetric {value_of(request, 'METR', '')!r} "
          f"{value_of(request, 'VALU', 0)}")
    return None


@dispatcher.on(GAME_REPORTING, 0x0C)
def get_game_report_column_info(session, request):
    return session.build(GR + "GameReportColumnInfoResponse", {"CIL": []})


@dispatcher.on(GAME_REPORTING, 0x0D)
def get_game_report_column_values(session, request):
    return session.build(GR + "GetGameReportColumnValuesResponse",
                         {"ENID": [], "LGRC": []})
