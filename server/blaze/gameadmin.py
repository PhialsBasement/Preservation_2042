"""GameManager: changing a game after it exists.

The lobby and match path lives in gamemanager.py. This module holds
the rest of the component: creating games directly, settings and
capacity, admins and bans, host migration, and the pseudo and
tournament games. Each command updates the Game on the world first,
then pushes the notification the client's own handler for that
change listens for, so the client's copy follows the server's.
"""
import uuid as uuidlib

from .commands import Component
from .session import dispatcher, value_of
from .handlers import notify_extended_data
from .gamemanager import (
    CLIENT_VERSION,
    GAME_MANAGER,
    REPORT_TYPE,
    SERVICE_ID,
    SETUP,
    _address_from,
    _attribute_map,
    _empty_external_session,
    _entries,
    _glacier,
    _local_player,
    _now_micros,
    _object_id,
    _replicated_game,
    _replicated_player,
    broadcast_state,
    dataless_reason,
    game_number,
    join_game,
    joined,
    membership,
    notify_dedicated_attributes,
    notify_game_setup,
    notify_join_completed,
    notify_state,
    remove_from_game,
    seat_pending,
)
from .gamebrowser import browser_player
from ..model.game import (Game, GameHost, GameState, GameType,
                          NetworkTopology, PlayerState)
from ..model.matches import follow
from ..model.picks import take_back

GM = "Blaze::GameManager::"

GAME_REMOVED = 0x10
PROMOTED_FROM_QUEUE = 0x18
DEMOTED_TO_QUEUE = 0x1A
MIGRATION_FINISHED = 0x3C
MIGRATION_START = 0x46
PLAYER_ATTRIB_CHANGE = 0x5A
CUSTOM_DATA_CHANGE = 0x5F
SETTINGS_CHANGE = 0x6E
CAPACITY_CHANGE = 0x6F
GAME_RESET = 0x70
TEAM_ROLE_SLOT_CHANGE = 0x75
TEAM_ID_CHANGE = 0x76
PRESENCE_CHANGE = 0x78
MOD_REGISTER_CHANGE = 0x7B
ENTRY_CRITERIA_CHANGE = 0x7C
ADMIN_LIST_CHANGE = 0xCA
NAME_CHANGE = 0xE6

# Blaze::GameManager::GameDestructionReason
SYS_GAME_ENDING = 0
# Blaze::GameManager::UpdateAdminListOperation
ADMIN_ADDED, ADMIN_REMOVED, ADMIN_MIGRATED = 0, 1, 2
# Blaze::GameManager::HostMigrationType
TOPOLOGY, PLATFORM, TOPOLOGY_AND_PLATFORM = 0, 1, 2
# Blaze::GameManager::PlayerRemovedReason
PLAYER_KICKED_WITH_BAN = 10
HOST_EJECTED = 17
CREATE_GAME_CONTEXT = 0
JOINED_GAME = 0
SLOT_TYPES = 4
# a load test command, capped so a stray count
# cannot flood the world with games
PSEUDO_LIMIT = 100


def _enum(kind, value, default):
    """An enum member, or the default for a value it lacks."""
    try:
        return kind(value)
    except ValueError:
        return default


def _game(session, request, tag: str = "GID"):
    return session.world.games.get(value_of(request, tag, 0))


def _player(game, player_id: int):
    for player in game.players:
        if player.blaze_id == player_id:
            return player
    return None


def _ids(value) -> list:
    return [int(item) for item in _entries(value)]


def _slots(value) -> list:
    """Slot capacities, padded to one per slot type."""
    capacity = _ids(value)
    if not capacity:
        return []
    return capacity + [0] * (SLOT_TYPES - len(capacity))


def _role(info):
    """The first role and its capacity in a RoleInformation."""
    for name, criteria in _entries(value_of(info, "CRIT")):
        return name, value_of(criteria, "RCAP", 0)
    return "", 0


def _push(session, command: int, type_name: str, values: dict):
    session.notify(GAME_MANAGER, command,
                   session.build(GM + type_name, values))


def create_from_request(session, request, pseudo: bool = False) -> Game:
    """Build a game from a CreateGameRequest, hosted by its creator.

    A client that creates a game hosts it. That is the peer hosted
    topology this server already falls back to when no game server
    answers, so the creator is named topology and platform host.
    """
    data = value_of(request, "GMCD")
    common = value_of(request, "CMGD")
    join = value_of(request, "PLJD")
    persona = session.state.persona
    # the group the session was given at login. the SDK builds the
    # host endpoint once from this and keeps it through every reset
    host = GameHost(player_id=persona.persona_id,
                    session_id=session.user_session_id,
                    connection_group=(session.connection_group
                                      or persona.persona_id))
    capacity = _slots(value_of(request, "PCAP")) or [0] * SLOT_TYPES
    role, role_capacity = _role(value_of(data, "RNFO"))
    started = (GameState.PRE_GAME if value_of(data, "NINI", False)
               else GameState.INITIALIZING)
    name = value_of(data, "GNAM", "") or f"GAME - #{game_number(session)}"
    game = Game(
        name=name,
        game_type=_enum(GameType, value_of(common, "GGTY", 0),
                        GameType.GAME_SESSION),
        template="",
        presence_name="",
        state=started,
        topology=_enum(NetworkTopology, value_of(data, "NTOP", 0),
                       NetworkTopology.CLIENT_SERVER_PEER_HOSTED),
        settings=value_of(data, "GSET", 0),
        voip=value_of(data, "VOIP", 0),
        max_players=value_of(data, "PMAX", 0) or sum(capacity),
        capacity=capacity,
        teams=(_ids(value_of(request, "TIDS"))
               or _ids(value_of(data, "TIDS")) or [0]),
        role=role,
        role_capacity=role_capacity,
        queue_capacity=value_of(data, "QCAP", 0),
        presence=value_of(data, "PRES", 1),
        report_type=value_of(request, "GTYP", "") or REPORT_TYPE,
        uuid=str(uuidlib.uuid4()),
        seed=uuidlib.uuid4().int & 0xFFFFFFFF,
        version=value_of(common, "GVER", "") or CLIENT_VERSION,
        created_at=_now_micros(),
        region=value_of(request, "GCTR", "") or session.region,
        attributes=_attribute_map(value_of(data, "ATTR")),
        dedicated_attributes=_attribute_map(value_of(request, "DSTR")),
        entry_criteria=_attribute_map(value_of(data, "CRIT")),
        mod_register=value_of(data, "GMRG", 0),
        admins=_ids(value_of(request, "ADMN")) or [persona.persona_id],
        pseudo=pseudo,
    )
    game.topology_host = host
    # EA's dedicated setup names no platform host and no external
    # owner. an owner equal to the local user makes the SDK skip
    # building the host's game network altogether
    game.platform_host = GameHost() if session.is_server else host
    game.owner = GameHost() if session.is_server else host
    game.host = _address_from(value_of(common, "PNET"))
    session.world.register(game)

    # EA's dedicated game has no roster entry for its server; the
    # host is the topology host and nothing else
    if session.is_server:
        return game
    player = _local_player(session, game.host,
                           _object_id(value_of(join, "BTPL")),
                           state=PlayerState.ACTIVE_CONNECTED)
    player.joined_at = _now_micros()
    player.role = role
    game.add_player(player)
    return game


def announce_created(session, game):
    """Push a game its creator has just made, as for a party."""
    notify_game_setup(session, game, SETUP,
                      dataless_reason(session, CREATE_GAME_CONTEXT))
    joined(session, game)
    # a dedicated host has no player entry to complete a join for
    if game.players:
        notify_join_completed(session, game, game.players[0])


def _join_response(session, game):
    return session.build(GM + "JoinGameResponse", {
        "ESID": _empty_external_session(session),
        "GID": game.game_id,
        "JGS": JOINED_GAME,
        "OCAL": 0,
    })


def destroy(session, game, reason: int):
    """Remove a game and tell the client it is gone.

    A dedicated server destroying its own game takes every seated
    player with it: the seats are released and their searches
    failed, so nobody is left on a game that no longer exists.
    """
    session.world.games.pop(game.game_id, None)
    _push(session, GAME_REMOVED, "NotifyGameRemoved",
          {"GID": game.game_id, "REAS": reason})
    kept = membership(game)
    if kept in session.memberships:
        session.memberships.remove(kept)
        notify_extended_data(session)
    if game.dedicated:
        from .gamemanager import release_seats
        release_seats(session.world, game,
                      f"server destroyed the game (reason {reason})")


def _team_rosters(game) -> list:
    return [{
        "RSTR": [{"PID": player.blaze_id, "ROLE": player.role or game.role}
                 for player in game.players if player.team == index],
        "TID": team_id,
    } for index, team_id in enumerate(game.teams)]


def notify_capacity(session, game):
    _push(session, CAPACITY_CHANGE, "NotifyGameCapacityChange", {
        "CAP": list(game.capacity),
        "GID": game.game_id,
        "LFPJ": False,
        "RNFO": {"CRIT": {game.role: {"RCAP": game.role_capacity}}},
        "TRST": _team_rosters(game),
    })


def _admin_change(session, game, player_id: int, operation: int):
    _push(session, ADMIN_LIST_CHANGE, "NotifyAdminListChange", {
        "ALST": player_id,
        "GID": game.game_id,
        "OPER": operation,
        "UID": session.state.blaze_id,
    })


def _set_state(session, game, state: GameState):
    game.state = state
    broadcast_state(session, game)


@dispatcher.on(GAME_MANAGER, 0x01)
def create_game(session, request):
    """Create a game from explicit settings, hosted by the caller."""
    game = create_from_request(session, request)
    hosting = game.topology == NetworkTopology.CLIENT_SERVER_DEDICATED
    if session.is_server or hosting:
        # a dedicated game is what the pool hands out. the server
        # listens on its game port at the address it connected from
        game.dedicated = True
        game.topology = NetworkTopology.CLIENT_SERVER_DEDICATED
        if not game.host.external_ip:
            game.host = session.host_address()
        take_back(session.world, game)
        session.world.dedicated_servers[game.game_id] = session
        print(f"  createGame by dedicated server {session.state.persona.name!r}"
              f" id={game.game_id} addr={game.host.external_ip}:"
              f"{game.host.external_port}, parked once RESETABLE")
    else:
        print(f"  createGame {game.name!r} id={game.game_id} "
              f"topology={game.topology.name}")
    announce_created(session, game)
    return session.build(GM + "CreateGameResponse", {
        "ESID": _empty_external_session(session),
        "GID": game.game_id,
    })


@dispatcher.on(GAME_MANAGER, 0x02)
def destroy_game(session, request):
    """Destroy a game on the caller's word.

    The client sends this about three times a session, including to
    reject a game it was pushed but did not ask for.
    """
    game_id = value_of(request, "GID", 0)
    game = session.world.games.get(game_id)
    reason = value_of(request, "REAS", SYS_GAME_ENDING)
    print(f"  destroyGame {game_id} reason={reason} "
          f"({'known' if game else 'unknown'})")
    if game is not None:
        destroy(session, game, reason)
    return session.build(GM + "DestroyGameResponse", {"GID": game_id})


@dispatcher.on(GAME_MANAGER, 0x03)
def advance_game_state(session, request):
    """Move a game to the state its host names."""
    game = _game(session, request)
    wanted = value_of(request, "GSTA", 0)
    state = _enum(GameState, wanted, None)
    if game is None or state is None:
        print(f"  advanceGameState refused, state {wanted}")
        return None
    print(f"  advanceGameState {game.game_id} -> {state.name}")
    _set_state(session, game, state)
    follow(session.world.matches, game, state)
    if state == GameState.PRE_GAME and game.dedicated:
        seat_pending(session, game)
    return None


@dispatcher.on(GAME_MANAGER, 0x04)
def set_game_settings(session, request):
    """Change game setting bits, under the mask the client sends."""
    game = _game(session, request)
    if game is None:
        return None
    bits = value_of(request, "GSET", 0)
    mask = value_of(request, "GSTM", 0)
    game.settings = ((game.settings & ~mask) | (bits & mask)
                     if mask else bits)
    _push(session, SETTINGS_CHANGE, "NotifyGameSettingsChange",
          {"ATTR": game.settings, "GID": game.game_id})
    return None


@dispatcher.on(GAME_MANAGER, 0x05)
def set_player_capacity(session, request):
    """Resize a game's slots and roles."""
    game = _game(session, request)
    if game is None:
        return None
    capacity = _slots(value_of(request, "PCAP"))
    if capacity:
        game.capacity = capacity
    role, role_capacity = _role(value_of(request, "RNFO"))
    if role:
        game.role, game.role_capacity = role, role_capacity
    notify_capacity(session, game)
    return None


@dispatcher.on(GAME_MANAGER, 0x06)
def set_presence_mode(session, request):
    game = _game(session, request)
    if game is None:
        return None
    game.presence = value_of(request, "PRES", game.presence)
    _push(session, PRESENCE_CHANGE, "NotifyPresenceModeChanged",
          {"GID": game.game_id, "PRES": game.presence})
    return None


@dispatcher.on(GAME_MANAGER, 0x08)
def set_player_attributes(session, request):
    game = _game(session, request)
    player_id = value_of(request, "PID", 0)
    player = _player(game, player_id) if game else None
    if player is None:
        return None
    changed = _attribute_map(value_of(request, "ATTR"))
    player.attributes.update(changed)
    _push(session, PLAYER_ATTRIB_CHANGE, "NotifyPlayerAttribChange",
          {"ATTR": changed, "GID": game.game_id, "PID": player_id})
    return None


@dispatcher.on(GAME_MANAGER, 0x12)
def set_player_custom_data(session, request):
    game = _game(session, request)
    player_id = value_of(request, "PID", 0)
    player = _player(game, player_id) if game else None
    if player is None:
        return None
    player.custom_data = bytes(value_of(request, "CDAT", b""))
    _push(session, CUSTOM_DATA_CHANGE, "NotifyPlayerCustomDataChange", {
        "CDAT": player.custom_data,
        "GID": game.game_id,
        "PID": player_id,
    })
    return None


@dispatcher.on(GAME_MANAGER, 0x13)
def replay_game(session, request):
    """Start the same game over, back in pre game."""
    game = _game(session, request)
    if game is not None:
        _set_state(session, game, GameState.PRE_GAME)
    return None


@dispatcher.on(GAME_MANAGER, 0x14)
def return_dedicated_server_to_pool(session, request):
    """Park a dedicated game until it is reset for a new match."""
    game = _game(session, request)
    if game is not None:
        _set_state(session, game, GameState.RESETABLE)
    return None


@dispatcher.on(GAME_MANAGER, 0x15)
def set_dedicated_server_attributes(session, request):
    changed = _attribute_map(value_of(request, "ATTR"))
    for game_id in _ids(value_of(request, "GIDL")):
        game = session.world.games.get(game_id)
        if game is None:
            continue
        game.dedicated_attributes.update(changed)
        notify_dedicated_attributes(session, game, changed)
    return None


def _migrate(session, request, kind: int):
    """Hand hosting to another player in the game."""
    game = _game(session, request)
    wanted = value_of(request, "HOST", session.state.blaze_id)
    player = _player(game, wanted) if game else None
    if player is None:
        print(f"  host migration refused, no player {wanted}")
        return None
    host = GameHost(player_id=player.blaze_id,
                    session_id=player.user_session_id,
                    connection_group=player.connection_group,
                    slot=player.slot)
    if kind in (TOPOLOGY, TOPOLOGY_AND_PLATFORM):
        game.topology_host = host
    if kind in (PLATFORM, TOPOLOGY_AND_PLATFORM):
        game.platform_host = host
    print(f"  host migration {game.game_id} to {player.blaze_id}")
    _push(session, MIGRATION_START, "NotifyHostMigrationStart", {
        "CSLT": player.connection_slot,
        "GID": game.game_id,
        "HOST": player.blaze_id,
        "PMIG": kind,
        # newHostSlotId, which is the player's slot rather than
        # where it sits in the roster
        "SLOT": player.link_slot or player.connection_slot,
    })
    return None


@dispatcher.on(GAME_MANAGER, 0x17)
def migrate_game(session, request):
    return _migrate(session, request, TOPOLOGY_AND_PLATFORM)


@dispatcher.on(GAME_MANAGER, 0x2E)
def request_platform_host(session, request):
    return _migrate(session, request, PLATFORM)


@dispatcher.on(GAME_MANAGER, 0x18)
def update_game_host_migration_status(session, request):
    """The new host reporting in, which completes the migration."""
    game = _game(session, request)
    if game is not None:
        _push(session, MIGRATION_FINISHED, "NotifyHostMigrationFinished",
              {"GID": game.game_id})
    return None


@dispatcher.on(GAME_MANAGER, 0x19)
def reset_dedicated_server(session, request):
    """Reuse a parked dedicated game, or create one when none is."""
    parked = [game for game in session.world.games.values()
              if game.dedicated and game.state == GameState.RESETABLE]
    if not parked:
        game = create_from_request(session, request)
        announce_created(session, game)
        return _join_response(session, game)
    game = parked[0]
    data = value_of(request, "GMCD")
    game.name = value_of(data, "GNAM", "") or game.name
    game.attributes.update(_attribute_map(value_of(data, "ATTR")))
    game.settings = value_of(data, "GSET", game.settings)
    game.state = GameState.PRE_GAME
    print(f"  resetDedicatedServer reused {game.game_id}")
    _push(session, GAME_RESET, "NotifyGameReset",
          {"DATA": _replicated_game(session, game)})
    return _join_response(session, game)


@dispatcher.on(GAME_MANAGER, 0x1A)
def update_game_session(session, request):
    """The client publishing its platform session id for a game."""
    game = _game(session, request)
    np_session = value_of(request, "NPSI", "")
    if game is not None:
        game.np_session_id = np_session
    print(f"  updateGameSession npsi={np_session!r}")
    return None


@dispatcher.on(GAME_MANAGER, 0x1B)
def ban_player(session, request):
    """Ban players from a game, removing any still seated."""
    game = _game(session, request)
    if game is None:
        return None
    for player_id in _ids(value_of(request, "PLST")):
        if player_id not in game.banned:
            game.banned.append(player_id)
        seated = _player(game, player_id) is not None
        if seated and remove_from_game(session, game, player_id,
                                       PLAYER_KICKED_WITH_BAN):
            break
    return None


@dispatcher.on(GAME_MANAGER, 0x1E)
def join_game_by_user_list(session, request):
    """Join a game on behalf of a list of users.

    The list here is this session's own player, so it is a join.
    """
    return join_game(session, request)


@dispatcher.on(GAME_MANAGER, 0x1F)
def remove_player_from_banned_list(session, request):
    game = _game(session, request)
    player_id = value_of(request, "PID", 0)
    if game is not None and player_id in game.banned:
        game.banned.remove(player_id)
    return None


@dispatcher.on(GAME_MANAGER, 0x20)
def clear_banned_list(session, request):
    game = _game(session, request)
    if game is not None:
        game.banned.clear()
    return None


@dispatcher.on(GAME_MANAGER, 0x21)
def get_banned_list(session, request):
    game = _game(session, request)
    banned = list(game.banned) if game else []
    return session.build(GM + "BannedListResponse", {"BANM": banned})


def _move_in_queue(session, request, before, after, command: int):
    """Move a player between queue states and say so."""
    game = _game(session, request)
    player = _player(game, value_of(request, "PID", 0)) if game else None
    if player is None or player.state != before:
        return None
    player.state = after
    _push(session, command, "NotifyPlayerJoining", {
        "GID": game.game_id,
        "PDAT": _replicated_player(session, game, player),
        "QOST": False,
    })
    return None


@dispatcher.on(GAME_MANAGER, 0x26)
def add_queued_player_to_game(session, request):
    return _move_in_queue(session, request, PlayerState.QUEUED,
                          PlayerState.ACTIVE_CONNECTING,
                          PROMOTED_FROM_QUEUE)


@dispatcher.on(GAME_MANAGER, 0x2F)
def demote_reserved_player_to_queue(session, request):
    return _move_in_queue(session, request, PlayerState.RESERVED,
                          PlayerState.QUEUED, DEMOTED_TO_QUEUE)


@dispatcher.on(GAME_MANAGER, 0x27)
def update_game_name(session, request):
    game = _game(session, request)
    if game is None:
        return None
    game.name = value_of(request, "GNAM", game.name)
    _push(session, NAME_CHANGE, "NotifyGameNameChange",
          {"GID": game.game_id, "GNAM": game.name})
    return None


@dispatcher.on(GAME_MANAGER, 0x28)
def eject_host(session, request):
    """The host leaving the game it hosts.

    The client sends this when its host connection fails. With
    replaceHost set, hosting passes to whoever remains.
    """
    game = _game(session, request)
    if game is None:
        return None
    host_id = game.topology_host.player_id
    print(f"  ejectHost {game.game_id} host={host_id}")
    # a group has no topology host, so there is nobody to eject
    if _player(game, host_id) is None:
        return None
    if remove_from_game(session, game, host_id, HOST_EJECTED):
        return None
    if value_of(request, "REPH", False) and game.players:
        successor = game.players[0]
        game.topology_host = GameHost(
            player_id=successor.blaze_id,
            session_id=successor.user_session_id,
            connection_group=successor.connection_group,
            slot=successor.slot)
    return None


@dispatcher.on(GAME_MANAGER, 0x29)
def set_game_mod_register(session, request):
    game = _game(session, request, "GMID")
    if game is None:
        return None
    game.mod_register = value_of(request, "GMRG", 0)
    _push(session, MOD_REGISTER_CHANGE, "NotifyGameModRegisterChanged",
          {"GMID": game.game_id, "GMRG": game.mod_register})
    return None


@dispatcher.on(GAME_MANAGER, 0x2A)
def set_game_entry_criteria(session, request):
    game = _game(session, request, "GMID")
    if game is None:
        return None
    game.entry_criteria = _attribute_map(value_of(request, "CRIT"))
    roles = {role: _attribute_map(criteria) for role, criteria
             in _entries(value_of(request, "RCRT"))}
    _push(session, ENTRY_CRITERIA_CHANGE, "NotifyGameEntryCriteriaChanged",
          {"CRIT": dict(game.entry_criteria), "GMID": game.game_id,
           "RCRT": roles})
    return None


@dispatcher.on(GAME_MANAGER, 0x2B)
def preferred_join_opt_out(session, request):
    """The player declining preferred joins into their game.

    Preferred joins lock a game for invited players; this server
    never locks one, so the opt out has nothing to release.
    """
    print(f"  preferredJoinOptOut {value_of(request, 'GID', 0)}")
    return None


@dispatcher.on(GAME_MANAGER, 0x2D)
def create_or_join_game(session, request):
    """Join the game with this persisted id, or create it."""
    wanted = value_of(request, "PGID", "")
    for game in session.world.games.values():
        if wanted and str(game.persisted_id) == wanted:
            values = {"GID": game.game_id}
            join_data = value_of(request, "PLJD")
            if join_data is not None:
                values["PLJD"] = join_data
            return join_game(session,
                             session.build(GM + "JoinGameRequest", values))
    game = create_from_request(session, request)
    announce_created(session, game)
    return _join_response(session, game)


@dispatcher.on(GAME_MANAGER, 0x32)
def create_pseudo_game(session, request):
    """A game created for load testing, flagged as pseudo."""
    game = create_from_request(session, request, pseudo=True)
    announce_created(session, game)
    return session.build(GM + "CreateGameResponse", {
        "ESID": _empty_external_session(session),
        "GID": game.game_id,
    })


@dispatcher.on(GAME_MANAGER, 0x33)
def create_pseudo_games(session, request):
    """Create empty pseudo games, a count per variant."""
    world = session.world
    for variant, count in _entries(value_of(request, "PGVM")):
        for _ in range(min(int(count), PSEUDO_LIMIT)):
            world.register(Game(name=variant, pseudo=True,
                                state=GameState.PRE_GAME,
                                uuid=str(uuidlib.uuid4()),
                                version=CLIENT_VERSION,
                                created_at=_now_micros()))
    return None


@dispatcher.on(GAME_MANAGER, 0x34)
def cancel_create_pseudo_games(session, request):
    """Pseudo games are made at once, so nothing is left to cancel."""
    return None


@dispatcher.on(GAME_MANAGER, 0x35)
def destroy_all_pseudo_games(session, request):
    for game in [game for game in session.world.games.values()
                 if game.pseudo]:
        destroy(session, game, SYS_GAME_ENDING)
    return None


@dispatcher.on(GAME_MANAGER, 0x5A)
def create_tournament_game(session, request):
    game = create_from_request(session, request)
    announce_created(session, game)
    return session.build(GM + "CreateTournamentGameResponse", {
        "ESID": _empty_external_session(session),
        "GID": game.game_id,
        "JGS": JOINED_GAME,
        "SCID": SERVICE_ID,
    })


@dispatcher.on(GAME_MANAGER, 0x5B)
def cancel_tournament_game(session, request):
    game = _game(session, request)
    if game is not None:
        destroy(session, game, SYS_GAME_ENDING)
    return None


@dispatcher.on(GAME_MANAGER, 0x5C)
def get_tournament_game_status(session, request):
    game = _game(session, request)
    if game is None:
        return session.build(GM + "GetTournamentGameStatusResult", {})
    return session.build(GM + "GetTournamentGameStatusResult", {
        "GID": game.game_id,
        "GNAM": game.name,
        "GSTA": int(game.state),
        "ROST": [browser_player(session, game, player)
                 for player in game.players],
    })


@dispatcher.on(GAME_MANAGER, 0x6A)
def add_admin_player(session, request):
    game = _game(session, request)
    player_id = value_of(request, "PID", 0)
    if game is None or player_id in game.admins:
        return None
    game.admins.append(player_id)
    _admin_change(session, game, player_id, ADMIN_ADDED)
    return None


@dispatcher.on(GAME_MANAGER, 0x6B)
def remove_admin_player(session, request):
    game = _game(session, request)
    player_id = value_of(request, "PID", 0)
    if game is None or player_id not in game.admins:
        return None
    game.admins.remove(player_id)
    _admin_change(session, game, player_id, ADMIN_REMOVED)
    return None


@dispatcher.on(GAME_MANAGER, 0x6E)
def migrate_admin_player(session, request):
    """Pass the caller's admin rights to another player."""
    game = _game(session, request)
    player_id = value_of(request, "PID", 0)
    if game is None:
        return None
    caller = session.state.blaze_id
    if player_id not in game.admins:
        game.admins.append(player_id)
    if caller != player_id and caller in game.admins:
        game.admins.remove(caller)
    _admin_change(session, game, player_id, ADMIN_MIGRATED)
    return None


@dispatcher.on(GAME_MANAGER, 0x6D)
def change_game_team_id(session, request):
    game = _game(session, request)
    index = value_of(request, "TIDX", 0)
    if game is None or index >= len(game.teams):
        return None
    old = game.teams[index]
    game.teams[index] = value_of(request, "NTID", old)
    _push(session, TEAM_ID_CHANGE, "NotifyGameTeamIdChange", {
        "GID": game.game_id,
        "NTID": game.teams[index],
        "OTID": old,
        "TIDX": index,
    })
    return None


@dispatcher.on(GAME_MANAGER, 0x70)
def swap_players(session, request):
    """Move players between teams, roles and slot types."""
    game = _game(session, request)
    if game is None:
        return None
    for swap in _entries(value_of(request, "LGAM")):
        player = _player(game, value_of(swap, "PID", 0))
        if player is None:
            continue
        player.team = value_of(swap, "TIDX", player.team)
        player.role = value_of(swap, "ROLE", player.role)
        _push(session, TEAM_ROLE_SLOT_CHANGE,
              "NotifyGamePlayerTeamRoleSlotChange", {
                  "GID": game.game_id,
                  "PID": player.blaze_id,
                  "ROLE": player.role or game.role,
                  "SLOT": value_of(swap, "SLOT", 0),
                  "TIDX": player.team,
              })
    return None


@dispatcher.on(GAME_MANAGER, 0xB1)
def update_primary_external_session_for_user(session, request):
    """Name the game a user's platform presence should show.

    This server keeps no first party sessions, so the answer is the
    game the client named with an empty external session.

    Glacier answers with the primary before and after the update.
    Only a game session the player is present in can be primary; a
    party never is, which is what EA's replies show.
    """
    if _glacier():
        return _glacier_primary_session(session, request)
    return session.build(
        GM + "UpdateExternalSessionPresenceForUserResponse", {
            "ESID": _empty_external_session(session),
            "GID": value_of(request, "CGID", 0),
            "USEI": session.state.blaze_id,
        })


# Blaze::ExternalSessionActivityType, set for a game session
ACTIVITY_PSN_MATCH = 1


def _primary_game(request) -> int:
    """The game session among the player's games, if any."""
    for activity in _entries(value_of(request, "GACT")):
        if value_of(activity, "GGTY", 1) == 0 and value_of(activity, "PRES"):
            return value_of(activity, "GID", 0)
    return 0


def _session_result(session, game_id: int, playing: bool):
    values = {
        "PUSH": "",
        "UGID": game_id,
        "USID": _empty_external_session(session),
        "UTID": 0,
    }
    if playing:
        values["UACT"] = {ACTIVITY_PSN_MATCH: True}
    return session.build(GM + "UpdatedExternalSessionForUserResult", values)


def _glacier_primary_session(session, request):
    before = session.primary_external_game
    after = _primary_game(request)
    session.primary_external_game = after
    return session.build(
        GM + "UpdateExternalSessionPresenceForUserResponse", {
            "PSES": _session_result(session, before, False),
            "USEI": 0,
            "USES": _session_result(session, after, bool(after)),
        })


@dispatcher.on(GAME_MANAGER, 0xC9)
def update_external_session_image(session, request):
    """A platform session image, which this server keeps no copy of."""
    image = value_of(request, "UIMG", b"")
    print(f"  updateExternalSessionImage {len(image)}B")
    return None


@dispatcher.on(GAME_MANAGER, 0xCA)
def update_external_session_status(session, request):
    """A platform session status line, which this server shows nowhere."""
    status = value_of(request, "SSTA")
    print(f"  updateExternalSessionStatus "
          f"{value_of(status, 'UNLO', '')!r}")
    return None
