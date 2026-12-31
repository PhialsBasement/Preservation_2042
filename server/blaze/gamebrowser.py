"""GameManager: the game browser, full game data and config queries.

A browser list is a set of games the server has promised to tell the
client about. The reply names the list and says how many games to
expect; the games themselves arrive as NotifyGameListUpdate, which is
how the client's browser fills in. Lists here are filled once, when
they are opened, and marked final.

The config queries describe what the server offers. This server's
templates are the two its createGameTemplate builds, party and squad,
and it publishes no scenario or browser attribute rules.
"""
from .commands import Component
from .session import dispatcher, value_of
from .gamemanager import (
    GAME_MANAGER,
    _entries,
    _network_address,
    _object_id,
    _replicated_game,
    _replicated_player,
    player_platform_info,
)
from ..model.game import GameType, PlayerState

GM = "Blaze::GameManager::"

GAME_LIST_UPDATE = 0xC9
# the platforms _replicated_game already advertises
PLATFORMS = [4, 22, 23]
SLOT_PUBLIC_PARTICIPANT = 0
FINAL_UPDATE = 1
TEMPLATES = ("party", "squad")


def browser_player(session, game, player):
    """One roster entry, as the browser shows it."""
    account = session.state.account
    persona = session.state.persona
    return session.build(GM + "GameBrowserPlayerData", {
        "AIDS": player_platform_info(session, player),
        "CNTY": player.country_code or account.country_code,
        "ENID": "",
        "EXID": player.nucleus_id or account.nucleus_id,
        "JGTS": player.joined_at,
        "LOC": player.locale_code or account.locale_code,
        "NAME": player.name,
        "NASP": player.namespace or persona.namespace,
        "PATT": dict(player.attributes),
        "PID": player.blaze_id,
        "RCTS": player.created_at,
        "ROLE": player.role or game.role,
        "STAT": player.state,
        "STYP": SLOT_PUBLIC_PARTICIPANT,
        "TIDX": player.team,
    })


def _team_info(game) -> list:
    teams = []
    for index, team_id in enumerate(game.teams):
        size = sum(1 for player in game.players if player.team == index)
        roles = {game.role: size} if game.role else {}
        teams.append({"RMAP": roles, "TID": team_id, "TSZE": size})
    return teams


def browser_game(session, game):
    """A game, as the browser lists it."""
    queued = sum(1 for player in game.players
                 if player.state == PlayerState.QUEUED)
    per_team = (game.capacity[0] if game.capacity else 0) // max(
        len(game.teams), 1)
    values = {
        "ADMN": list(game.admins),
        "ATTR": dict(game.attributes),
        "CAP": list(game.capacity),
        "CPLY": True,
        "CPOV": list(PLATFORMS),
        "CRIT": dict(game.entry_criteria),
        "DSTR": dict(game.dedicated_attributes),
        "GID": game.game_id,
        "GMRG": game.mod_register,
        "GNAM": game.name,
        "GSET": game.settings,
        "GSTA": int(game.state),
        "GTYP": int(game.game_type),
        "GURL": "",
        "HNET": [_network_address(session, game.host)],
        "HOST": game.topology_host.player_id,
        "HSES": game.topology_host.session_id,
        "MODE": game.mode,
        "NTOP": int(game.topology),
        "PCNT": [game.player_count(), 0, 0, 0],
        "PRES": game.presence,
        "PSAS": game.region,
        "PSID": str(game.persisted_id),
        "QCAP": game.queue_capacity,
        "QCNT": queued,
        "RNFO": {"CRIT": {game.role: {"RCAP": game.role_capacity}}},
        "ROST": [browser_player(session, game, player)
                 for player in game.players],
        "SID": 0,
        "TCAP": per_team,
        "TINF": _team_info(game),
        "VOIP": game.voip,
        "VSTR": game.version,
    }
    if game.preferred_slots:
        values["PRDL"] = list(game.preferred_slots)
    return session.build(GM + "GameBrowserGameData", values)


def game_browser_list(session, games):
    """Games as a GameBrowserDataList."""
    return session.build(GM + "GameBrowserDataList", {
        "GDAT": [browser_game(session, game) for game in games],
    })


def games_of(world, blaze_id: int) -> list:
    """Every game that seats this player."""
    return [game for game in world.games.values()
            if any(player.blaze_id == blaze_id for player in game.players)]


def _by_ids(world, request, ids_tag: str) -> list:
    """Games named by id or by persisted id."""
    ids = [int(item) for item in _entries(value_of(request, ids_tag))]
    persisted = set(_entries(value_of(request, "PIDL")))
    return [game for game in world.games.values()
            if game.game_id in ids or str(game.persisted_id) in persisted]


def _listed(world, request) -> list:
    """Games a browser request can see, by the game type it asked."""
    common = value_of(request, "CMGD")
    wanted = value_of(common, "GGTY", GameType.GAME_SESSION)
    games = [game for game in world.games.values()
             if int(game.game_type) == wanted]
    capacity = value_of(request, "LCAP", 0)
    return games[:capacity] if capacity else games


def _match(session, game) -> dict:
    return {"FIT": 0, "GAM": browser_game(session, game)}


def open_list(session, games, capacity: int, snapshot: bool):
    """Open a browser list and push its games."""
    world = session.world
    world.next_list_id += 1
    list_id = world.next_list_id
    world.game_lists[list_id] = [game.game_id for game in games]
    print(f"  game list {list_id}: {len(games)} game(s), "
          f"{'snapshot' if snapshot else 'subscription'}")
    session.notify(GAME_MANAGER, GAME_LIST_UPDATE, session.build(
        GM + "NotifyGameListUpdate", {
            "DONE": FINAL_UPDATE,
            "GLID": list_id,
            "REMV": [],
            "UPDT": [_match(session, game) for game in games],
        }))
    return session.build(GM + "GetGameListResponse", {
        "GLID": list_id,
        "GMLT": snapshot,
        "LCAP": capacity,
        "MAXF": 0,
        "NGD": len(games),
        "UPIN": 0,
    })


@dispatcher.on(GAME_MANAGER, 0x62)
def get_game_browser_attributes_config(session, request):
    """Browser scenario attributes: this server publishes none."""
    return session.build(GM + "GetGameBrowserScenariosAttributesResponse",
                         {"GBRA": {}})


@dispatcher.on(GAME_MANAGER, 0x63)
def get_game_list_by_scenario(session, request):
    """A browser list opened by scenario name."""
    games = _listed(session.world, request)
    return open_list(session, games, 0, False)


@dispatcher.on(GAME_MANAGER, 0x64)
def get_game_list_snapshot(session, request):
    """A browser list taken once."""
    games = _listed(session.world, request)
    return open_list(session, games, value_of(request, "LCAP", 0), True)


@dispatcher.on(GAME_MANAGER, 0x65)
def get_game_list_subscription(session, request):
    """A browser list the client keeps open."""
    games = _listed(session.world, request)
    return open_list(session, games, value_of(request, "LCAP", 0), False)


@dispatcher.on(GAME_MANAGER, 0x66)
def destroy_game_list(session, request):
    """Close a browser list."""
    list_id = value_of(request, "GLID", 0)
    session.world.game_lists.pop(list_id, None)
    print(f"  destroyGameList {list_id}")
    return None


@dispatcher.on(GAME_MANAGER, 0x67)
def get_full_game_data(session, request):
    """The whole replicated game for each game asked about."""
    games = _by_ids(session.world, request, "GIDL")
    return session.build(GM + "GetFullGameDataResponse", {
        "LGAM": [{
            "GAME": _replicated_game(session, game),
            "MODE": game.mode,
            "PROS": [_replicated_player(session, game, player)
                     for player in game.players],
            "QROS": [],
        } for game in games],
    })


@dispatcher.on(GAME_MANAGER, 0x68)
def get_matchmaking_config(session, request):
    """Matchmaking rules: this server matches by scenario alone."""
    return session.build(GM + "GetMatchmakingConfigResponse",
                         {"GLST": [], "RLST": []})


@dispatcher.on(GAME_MANAGER, 0x69)
def get_game_data_from_id(session, request):
    """Browser data for games named by id."""
    return game_browser_list(session,
                             _by_ids(session.world, request, "GLST"))


@dispatcher.on(GAME_MANAGER, 0x6C)
def get_scenario_attributes_config(session, request):
    """Scenario attributes: this server publishes none."""
    return session.build(GM + "GetScenariosAttributesResponse",
                         {"MSID": {}})


@dispatcher.on(GAME_MANAGER, 0x6F)
def get_user_set_game_list_subscription(session, request):
    """A list of the games a user set is in.

    The only users here are this session's, so the set resolves to
    the games that seat this player.
    """
    user_set = value_of(request, "USID")
    print(f"  user set {_object_id(user_set)}")
    games = games_of(session.world, session.state.blaze_id)
    return open_list(session, games, 0, False)


@dispatcher.on(GAME_MANAGER, 0x72)
def get_create_game_template_attributes_config(session, request):
    """The game templates this server builds."""
    return session.build(GM + "GetTemplatesAttributesResponse",
                         {"MSID": {name: {} for name in TEMPLATES}})


@dispatcher.on(GAME_MANAGER, 0x98)
def get_game_list_snapshot_sync(session, request):
    """A browser snapshot returned in the reply itself."""
    games = _listed(session.world, request)
    return session.build(GM + "GetGameListSyncResponse", {
        "MAXF": 0,
        "NGD": len(games),
        "UPDT": [_match(session, game) for game in games],
    })


@dispatcher.on(GAME_MANAGER, 0xCE)
def get_templates_and_attributes(session, request):
    """The game templates this server builds, with no attributes."""
    return session.build(GM + "GetTemplatesAndAttributesResponse",
                         {"MSID": {name: {} for name in TEMPLATES}})


@dispatcher.on(GAME_MANAGER, 0xCF)
def get_scenarios_and_attributes(session, request):
    """Scenarios: this server publishes none."""
    return session.build(GM + "GetScenariosAndAttributesResponse",
                         {"MSID": {}})
