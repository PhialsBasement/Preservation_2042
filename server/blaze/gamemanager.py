"""GameManager: parties, squads and matches.

The client creates a game group before it will show a party, so this
is the first thing past the menu. A group is an ordinary Blaze game
with GameType GROUP, no network topology and state
GAME_GROUP_INITIALIZED. A match is the same structure with a
topology, a host and team ids.

Every game the client is told about follows one shape, read off the
capture: the server pushes NotifyGameSetup 0x14, the client joins,
the reply goes back, then NotifyGameSetup 0x16 and the player state
and join notifications. A game the client created itself skips
straight to 0x14.

Everything is built from a Game on the world, so renaming a game or
moving a player changes what the client receives.
"""
import os
import time
import uuid as uuidlib
from pathlib import Path

from .commands import Component
from .session import dispatcher
from ..content import arena as arenas, experiences
from ..content.maps import map_factions, team_settings
from ..model.game import Game, GameHost, GamePlayer, GameState, GameType
from ..model.game import NetworkAddress, NetworkTopology, PlayerState
from ..model.game import PlayerRemovedReason
from ..model.picks import put_aside, rules_for

GAME_MANAGER = Component.GAME_MANAGER

SETUP = 0x14
SETUP_JOINED = 0x16
MATCHMAKING_STATUS = 0x0C
MATCHMAKING_FINISHED = 0x0A
JOIN_COMPLETED = 0x1E
PLATFORM_HOST = 0x47
ATTRIB_CHANGE = 0x50
DEDICATED_ATTRIB_CHANGE = 0x51
STATE_CHANGE = 0x64
PLAYER_STATE_CHANGE = 0x74

CONN_GROUP_TYPE = (30722, 2)
# a group and a game session are different object types, which is
# how the session's membership list tells them apart
GAME_GROUP_TYPE = (4, 2)
GAME_SESSION_TYPE = (4, 1)


def membership(game) -> tuple:
    """The Blaze object id for belonging to this game."""
    kind = GAME_GROUP_TYPE if game.is_group else GAME_SESSION_TYPE
    return kind + (game.game_id,)


def joined(session, game):
    """Record membership and republish the session's extended data."""
    from .handlers import notify_extended_data
    if session.belong_to(membership(game)):
        notify_extended_data(session)

CLIENT_VERSION = "85160078"
SERVICE_ID = "00000000-0000-0000-0000-00007d945120"
GAME_PROTOCOL_HASH = -9031493533792456968
MATCHMAKING_TIMEOUT = 120000000
QOS_TELEMETRY_INTERVAL = 20000000


def _now_micros() -> int:
    return int(time.time() * 1_000_000)


def _add_field(message, tag: str, value, kind=None):
    """Add a field the schema does not declare, in tag order."""
    from ..tdf.decoder import Field
    from ..tdf.types import TdfType
    from ..tdf import wire
    message.fields.append(Field(tag, kind or TdfType.INTEGER, value))
    message.fields.sort(key=lambda entry: wire.tag_order(entry.tag))
    return message


def _entries(value) -> list:
    """The items of a decoded list or map, or nothing."""
    return list(getattr(value, "items", None) or ())


def _attribute_map(value) -> dict:
    """A decoded attribute map, generics unwrapped to their value."""
    return {name: getattr(item, "value", item)
            for name, item in _entries(value)}


def _address_from(union) -> NetworkAddress:
    """Read an IpPairAddress out of a NetworkAddress union."""
    address = NetworkAddress()
    inner = getattr(union, "value", None)
    if inner is None:
        return address
    external = inner.get("EXIP")
    internal = inner.get("INIP")
    if external is not None:
        address.external_ip = external.get("IP") or 0
        address.external_port = external.get("PORT") or 0
    if internal is not None:
        address.internal_ip = internal.get("IP") or 0
        address.internal_port = internal.get("PORT") or 0
    address.machine_id = inner.get("MACI") or 0
    return address


def _party_address(session, party_id: int) -> NetworkAddress:
    """The address the client reported when it made its party."""
    party = session.world.games.get(party_id)
    for player in (party.players if party else ()):
        if player.address is not None and (player.address.external_ip
                                           or player.address.internal_ip):
            return player.address
    return session.address or NetworkAddress()


def _object_id(value) -> int:
    """The id part of a Blaze object id triple."""
    if isinstance(value, tuple) and len(value) == 3:
        return value[2]
    return 0


def _glacier() -> bool:
    from .. import title
    return title.current() is title.GLACIER


def _empty_external_session(session):
    """No platform session: Kingston names Xbox One, Glacier Series."""
    values = {
        "PS4": {"NPSI": ""},
        "PS5": {"MATC": {"MAID": "", "MAOI": ""}, "PSES": {"PSID": ""}},
    }
    if _glacier():
        values["XBX"] = {"MPAU": {"CONS": ""}}
    else:
        values["XONE"] = {"COID": "", "ESNM": "", "STMN": ""}
    return session.build("Blaze::ExternalSessionIdentification", values)


def cross_platforms() -> list:
    """The platforms a game admits: Glacier adds Steam."""
    if _glacier():
        from .glacier import HOSTED_PLATFORMS
        return list(HOSTED_PLATFORMS)
    return [4, 22, 23]


def team_capacities(game: Game) -> list:
    """Participant seats split per team, as Glacier lists them."""
    teams = max(len(game.teams), 1)
    seats = game.capacity[0] if game.capacity else game.max_players
    return [seats // teams] * teams


# how long a Glacier match holds a dropped player's seat
DISCONNECT_RESERVATION = 300_000_000


def _host_info(session, host: GameHost):
    return session.build("Blaze::GameManager::HostInfo", {
        "CONG": host.connection_group,
        "CSID": 0,
        "HPID": host.player_id,
        "HSES": host.session_id,
        "HSLT": host.slot,
    })


def _address_values(address: NetworkAddress) -> dict:
    return {
        "EXIP": {"IP": address.external_ip, "MACI": 0,
                 "PORT": address.external_port},
        "INIP": {"IP": address.internal_ip, "MACI": 0,
                 "PORT": address.internal_port},
        "MACI": address.machine_id,
    }


def _network_address(session, address: NetworkAddress):
    """A NetworkAddress union, active member 2, an IpPairAddress."""
    return session.builder.union("Blaze::NetworkAddress", 2,
                                 _address_values(address))


def _platform_info(session):
    from .handlers import _platform_info as shared
    return shared(session)


def player_platform_info(session, player: GamePlayer):
    """PlatformInfo for the player described, not for the reader.

    The client inserts every roster entry into its UserManager from
    this, so the reader's own account ids here name the wrong
    person for everyone else in the game.
    """
    account = session.state.account
    persona = session.state.persona
    ea_ids = session.build("Blaze::EaIdentifiers", {
        "NAME": player.name,
        "NID": player.nucleus_id or account.nucleus_id,
        "PCID": player.blaze_id,
    })
    from .handlers import external_identifiers
    return session.build("Blaze::PlatformInfo", {
        "EAID": ea_ids,
        "EXID": external_identifiers(session, player.steam_id),
        "PLAT": player.platform or persona.platform,
    })


def _replicated_player(session, game: Game, player: GamePlayer):
    account = session.state.account
    persona = session.state.persona
    values = {
        "AIDS": player_platform_info(session, player),
        "BLOB": player.custom_data,
        "CNTY": player.country_code or account.country_code,
        "CONG": player.connection_group,
        "CSID": player.connection_slot,
        "DSUI": 0,
        "ENCR": "",
        "EXID": player.nucleus_id or account.nucleus_id,
        "GID": game.game_id,
        "JFPS": 1,
        "JVMM": 0 if game.is_group else 1,
        "LOC": player.locale_code or account.locale_code,
        "NAME": player.name,
        "NASP": player.namespace or persona.namespace,
        "PID": player.blaze_id,
        "PNET": _network_address(session, player.address),
        "PSET": 1,
        "RCRE": player.created_at,
        "ROLE": game.role,
        "SCEN": game.scenario,
        # SID is this player's slot id and SLOT is the slot type,
        # which the registry calls out. sending the roster index as
        # a type, and one slot id for everybody, described a second
        # player as something its own client could not place
        "SID": 0 if game.is_group else (player.link_slot
                                        or player.connection_slot),
        "SLOT": PUBLIC_PARTICIPANT,
        "STAT": player.state,
        "TIDX": player.team,
        "TIME": player.joined_at,
        "UGID": (GAME_GROUP_TYPE + (player.group_id,) if player.group_id
                 else CONN_GROUP_TYPE + (player.connection_group,)),
        "UID": player.user_session_id,
        "UUID": player.uuid,
    }
    if player.attributes:
        values["PATT"] = dict(player.attributes)
    if player.role:
        values["ROLE"] = player.role
    if _glacier():
        values["PRET"] = 0
    return session.build("Blaze::GameManager::ReplicatedGamePlayer", values)


def _replicated_game(session, game: Game):
    """The game as the client replicates it."""
    values = {
        "ADMN": list(game.admins),
        "APRS": 1,
        "ATTR": dict(game.attributes),
        "BCPL": [4, 22, 23],
        "CAP": game.capacity,
        "CCMD": game.connection_mode,
        "COID": "",
        "CPLY": 1,
        "CPOV": [4, 22, 23],
        "CTIM": game.created_at,
        "DHST": _host_info(session, game.topology_host),
        "DRTO": 0,
        "EOWN": _host_info(session, game.owner),
        "ESID": _empty_external_session(session),
        "ESNM": "",
        "GEAD": "",
        "GEEU": "",
        "GGTY": int(game.game_type),
        "GID": game.game_id,
        "GMRG": 0 if game.is_group else 1,
        "GNAM": game.name,
        "GPVH": GAME_PROTOCOL_HASH,
        "GSET": game.settings,
        "GSEU": "",
        "GSID": game.persisted_id,
        "GSTA": int(game.state),
        "GTYP": game.report_type,
        "GURL": "",
        "ICPG": 0,
        "MCAP": game.max_players,
        "MNCP": 1,
        "NPSI": "",
        "NQOS": {"BWHR": 0, "CNFG": 0, "DBPS": 0,
                 "NAHR": 0, "NATT": game.nat_type, "UBPS": 0},
        "NRES": 0,
        "NTOP": int(game.topology),
        "PGID": "",
        "PGSR": b"",
        "PHST": _host_info(session, game.platform_host),
        "POOL": "",
        "PRES": game.presence,
        "PRTO": 0,
        "PSAS": game.region,
        "PSEU": 0,
        "PSNM": game.presence_name,
        "QCAP": game.queue_capacity,
        "RNFO": {"CRIT": {game.role: {"RCAP": game.role_capacity}}},
        "SCID": SERVICE_ID,
        "SEED": game.seed,
        "STMN": "",
        "TAME": game.template,
        "THST": _host_info(session, game.topology_host),
        "TID": {"TID": "", "TORG": ""},
        "TIDS": list(game.teams),
        "UUID": game.uuid,
        "VOIP": game.voip,
        "VSTR": game.version,
    }
    if game.is_group is False:
        host = [_network_address(session, game.host)]
        values["HNET"] = host
        values["OCPL"] = [4, 22, 23]
        if game.dedicated:
            values["DNET"] = host
            values["DSTR"] = dict(game.dedicated_attributes)
    if game.preferred_slots:
        values["PRDL"] = list(game.preferred_slots)
    if _glacier():
        _glacier_game_values(game, values)
    return session.build("Blaze::GameManager::ReplicatedGameData", values)


def _glacier_game_values(game: Game, values: dict):
    """Where Glacier's replicated game departs from Kingston's.

    The Xbox One session fields are gone; the external game id, the
    owners platforms see, per team seats and the start time are new.
    """
    for tag in ("COID", "ESNM", "SCID", "STMN"):
        values.pop(tag, None)
    platforms = cross_platforms()
    values["BCPL"] = platforms
    values["CPOV"] = platforms
    if "OCPL" in values:
        values["OCPL"] = platforms
    values["CPOP"] = 0
    values["EGID"] = game.external_id
    values["GRTO"] = 0
    values["GSTI"] = game.started_at
    values["TCAP"] = team_capacities(game)
    if game.is_group is False:
        values["EOBS"] = [values["THST"]]
        values["DRTO"] = DISCONNECT_RESERVATION
        # Blaze owns a Glacier match, so it lists no admins
        values.pop("ADMN", None)


def dataless_reason(session, context: int = 0):
    """The setup reason for a game the client already knows about."""
    return session.builder.union("Blaze::GameManager::GameSetupReason",
                                 0, {"DCTX": context})


def indirect_join_reason(session):
    """The setup reason for a game the server puts the player into."""
    return session.builder.union("Blaze::GameManager::GameSetupReason",
                                 1, {"GRID": (0, 0, 0), "RPVC": 1})


def matchmaking_reason(session, game: Game, session_id: int):
    """The setup reason for a match that matchmaking produced.

    Glacier's names no user session, and its searches run longer.
    """
    values = {
        "ETTM": 0,
        "FIT": 97,
        "FJOB": 1465027470,
        "GENT": 1,
        "INIT": session.state.persona.persona_id,
        "MAXF": 100,
        "MSCD": session_id,
        "MSID": session_id,
        "RSLT": 0,
        "TMAT": 0,
        "TOUT": matchmaking_timeout(),
        "TPMA": 0,
        "TTM": 0,
        "TUGM": 1716,
        "TUMM": 18,
        "TUSR": 2225,
        "USID": session.user_session_id,
    }
    if _glacier():
        del values["USID"]
    return session.builder.union("Blaze::GameManager::GameSetupReason", 3,
                                 values)


GLACIER_MATCHMAKING_TIMEOUT = 180_000_000


def matchmaking_timeout() -> int:
    return GLACIER_MATCHMAKING_TIMEOUT if _glacier() else MATCHMAKING_TIMEOUT


# a game the client has joined always reports this context
JOINED_CONTEXT = 3


def notify_game_setup(session, game: Game, command: int = SETUP, reason=None,
                      roster=None):
    """Push the whole game to the client.

    The roster defaults to everyone seated. A caller passes its own
    when the client should be told about the others separately.
    """
    if reason is None:
        reason = dataless_reason(session, JOINED_CONTEXT
                                 if command == SETUP_JOINED else 0)
    listed = game.players if roster is None else roster
    message = session.build("Blaze::GameManager::NotifyGameSetup", {
        "GAME": _replicated_game(session, game),
        "LFPJ": 0,
        "MNAM": "mode",
        "PROS": [_replicated_player(session, game, player)
                 for player in listed],
        "QOSS": {"DURA": 0, "INTV": 0, "SIZE": 0},
        "QOSV": 0,
        "REAS": reason,
        "TELM": QOS_TELEMETRY_INTERVAL,
    })
    session.notify(GAME_MANAGER, command, message)


PLAYER_JOINING = 0x15
CLAIMING_RESERVATION = 0x19


def notify_player_joining(host_session, player_session, game: Game,
                          player: GamePlayer, command: int = PLAYER_JOINING):
    """Tell the game's host about a player, as EA's host was told.

    The host builds its connection entry and tunnel key from this,
    indexed by the player's connection slot, so the slot is real.
    """
    host_session.notify(GAME_MANAGER, command, player_session.build(
        "Blaze::GameManager::NotifyPlayerJoining", {
            "GID": game.game_id,
            "PDAT": _replicated_player(player_session, game, player),
            "QOST": 0,
        }))


# every map in this bundle has bailed at load, with one client
# and with two, so a rotation steps past them for now
UNLOADABLE_BUNDLE = "Mica/"


def playable_index(world, mix) -> int:
    """The next rotation entry the server can actually load.

    Only Kingston's levels are known by path here, so a Glacier
    rotation simply takes its next entry.
    """
    count = len(mix.rotation)
    if _glacier():
        return world.map_index(mix.mix_id, count or 1)
    from tools.selfhost import resolve_level
    for _ in range(max(count, 1)):
        index = world.map_index(mix.mix_id, count)
        entry = mix.rotation[index] if count else None
        if entry is None:
            return index
        level = resolve_level(entry.get("map", ""))
        if level.startswith(UNLOADABLE_BUNDLE):
            print(f"  skipping {entry.get('map')}: {UNLOADABLE_BUNDLE}"
                  f" maps bail at load")
            continue
        return index
    return 0


def chosen_index(world, mix, wanted: dict) -> int:
    """The map the player picked, or else the rotation's next one."""
    from .matchmaking import asked_index, asked_maps
    asked = [] if _glacier() else asked_maps(wanted)
    if not asked:
        return playable_index(world, mix)
    from tools.selfhost import resolve_level
    index = asked_index(mix, wanted)
    if index is None:
        print(f"  asked for {', '.join(asked)}, which {mix.name} does not "
              f"have: taking the next map")
        return playable_index(world, mix)
    level = mix.rotation[index]["map"]
    if resolve_level(level).startswith(UNLOADABLE_BUNDLE):
        print(f"  asked for {level}, but {UNLOADABLE_BUNDLE} maps bail at "
              f"load: taking the next map")
        return playable_index(world, mix)
    print(f"  asked for {level}")
    return index


def live_match(world, mix, wanted: dict):
    """A running game this search can join, with its server, or None.

    A player who picked another map gets a free server when there is
    one. With none free, joining the match that is up beats no match.
    """
    from .matchmaking import asked_index, asked_maps
    live = world.game_for_mix(mix.mix_id)
    if live is None or _glacier() or not asked_maps(wanted):
        return live
    index = asked_index(mix, wanted)
    if index is None or live[0].level == mix.rotation[index]["map"]:
        return live
    return None if world.parked_dedicated() is not None else live


def dedicated_host(world, game: Game):
    """The server session hosting a dedicated game, if any."""
    if world is None or not game.dedicated:
        return None
    return world.dedicated_servers.get(game.game_id)


def notify_join_completed(session, game: Game, player: GamePlayer):
    session.notify(GAME_MANAGER, JOIN_COMPLETED, session.build(
        "Blaze::GameManager::NotifyPlayerJoinCompleted", {
            "GID": game.game_id,
            "PID": player.blaze_id,
            "TIME": player.joined_at,
        }))


def notify_player_state(session, game: Game, player: GamePlayer):
    session.notify(GAME_MANAGER, PLAYER_STATE_CHANGE, session.build(
        "Blaze::GameManager::NotifyGamePlayerStateChange", {
            "GID": game.game_id,
            "PID": player.blaze_id,
            "STAT": player.state,
        }))


def notify_state(session, game: Game):
    session.notify(GAME_MANAGER, STATE_CHANGE, session.build(
        "Blaze::GameManager::NotifyGameStateChange", {
            "GID": game.game_id,
            "GSTA": int(game.state),
        }))


def notify_attributes(session, game: Game, changed: dict):
    """Push changed game attributes, as 0x50 NotifyGameAttribChange.

    This holds for a dedicated game too: EA's recording of a
    dedicated match carries its attribute pushes as 0x50. The
    dedicated variant 0x51 is for the server's own DSTR map.
    """
    session.notify(GAME_MANAGER, ATTRIB_CHANGE, session.build(
        "Blaze::GameManager::NotifyGameAttribChange", {
            "ATTR": dict(changed),
            "GID": game.game_id,
        }))


def notify_dedicated_attributes(session, game: Game, changed: dict):
    """Push changed dedicated server attributes, as 0x51."""
    session.notify(GAME_MANAGER, DEDICATED_ATTRIB_CHANGE, session.build(
        "Blaze::GameManager::NotifyDedicatedServerAttribChange", {
            "ATTR": dict(changed),
            "GID": game.game_id,
        }))


def _local_player(session, address: NetworkAddress, connection_group: int,
                  team: int = 0, state: int = 4):
    from .handlers import steam_id
    state_obj = session.state
    # the client meshes to whatever group we list for it, so this is
    # the session's own identity and never a game or host id
    connection_group = connection_group or state_obj.persona.persona_id
    return GamePlayer(
        blaze_id=state_obj.persona.persona_id,
        name=state_obj.persona.name,
        state=state,
        team=team,
        connection_group=connection_group,
        user_session_id=session.user_session_id,
        nucleus_id=state_obj.account.nucleus_id,
        country_code=state_obj.account.country_code,
        locale_code=state_obj.account.locale_code,
        namespace=state_obj.persona.namespace,
        platform=state_obj.persona.platform,
        uuid=session.player_uuid,
        address=address,
        steam_id=steam_id(session),
    )


def _group_settings(template: str) -> int:
    """GSET as EA sends it, per group template."""
    return 33052 if template == "party" else 33036


def create_group(session, request) -> Game:
    """Build a party or squad from the client's template request."""
    attributes = _attribute_map(request.get("TMPA") if request else None)
    template = (request.get("TMPN") if request else "") or "party"
    capacity = int(attributes.get("PLAYER_CAPACITY") or 4)

    game = Game(
        name=template.capitalize(),
        game_type=GameType.GROUP,
        template=template,
        presence_name="kingstonGameGroup",
        state=GameState.GAME_GROUP_INITIALIZED,
        topology=NetworkTopology.NETWORK_DISABLED,
        settings=_group_settings(template),
        voip=2,
        connection_mode=2,
        max_players=capacity,
        role_capacity=capacity,
        capacity=[capacity, 0, 0, 0],
        teams=[0],
        uuid=str(uuidlib.uuid4()),
        seed=875025336,
        version=CLIENT_VERSION,
        created_at=_now_micros(),
        attributes={
            "gameserverid": "",
            "GroupType": template,
            "mode": attributes.get("CCS_GAMEMODE", "voip"),
        },
        admins=[session.state.persona.persona_id],
    )
    session.world.register(game)

    join_data = request.get("PJD") if request else None
    group_id = _object_id(join_data.get("BTPL")) if join_data else 0
    common = request.get("CGD") if request else None
    address = _address_from(common.get("PNET")) if common else NetworkAddress()
    # observed: a party's roster reports the internal port on both
    # halves, while a squad or match reports the external one
    address.external_port = address.internal_port

    session.connection_group = group_id or session.connection_group
    player = _local_player(session, address, group_id)
    player.joined_at = _now_micros()
    if _glacier():
        _take_join_attributes(game, player, join_data, common)
    game.add_player(player)
    return game


def _take_join_attributes(game: Game, player: GamePlayer, join_data,
                          common):
    """Glacier: the player's own attributes and the client build.

    The client names its licences, experiences and platoon in the
    join data, and every roster entry carries them back to everyone.
    """
    for entry in _entries(join_data.get("PLDL") if join_data else None):
        wanted = _attribute_map(entry.get("PLYA"))
        if wanted:
            player.attributes.update(wanted)
    version = common.get("GVER") if common is not None else ""
    if version:
        game.version = version


@dispatcher.on(GAME_MANAGER, 0x0A)
def create_game_template(session, request):
    """Create the party the client asked for."""
    game = create_group(session, request)
    print(f"  game group {game.template!r} id={game.game_id} "
          f"cap={game.max_players}")
    notify_game_setup(session, game)
    joined(session, game)
    notify_join_completed(session, game, game.players[0])
    return session.build("Blaze::GameManager::JoinGameResponse", {
        "ESID": _empty_external_session(session),
        "GID": game.game_id,
        "JGS": 0,
        "OCAL": 0,
    })


EXTERNAL_GAME_ID = 0x91
# how long an external game id stays valid, in milliseconds
EXTERNAL_ID_LIFETIME_MS = 7 * 24 * 3600 * 1000


@dispatcher.on(GAME_MANAGER, 0xD1)
def get_external_game_id(session, request):
    """Glacier: the id a game is known by outside Blaze.

    Minted once per game and kept, so every member is told the
    same id. The members hear it as 0x91.
    """
    from .session import value_of
    game_id = value_of(request, "GMID", 0)
    game = session.world.games.get(game_id) if session.world else None
    if game is None:
        return None
    fresh = not game.external_id
    if fresh:
        game.external_id = str(uuidlib.uuid4())
        game.external_expires_ms = (int(time.time() * 1000)
                                    + EXTERNAL_ID_LIFETIME_MS)
    if fresh:
        named = {"EGID": game.external_id, "GMID": game.game_id}
        for member in members_of(session.world, game) or [session]:
            member.notify(GAME_MANAGER, EXTERNAL_GAME_ID, member.build(
                "Blaze::GameManager::NotifyExternalGameId", named))
    return session.build("Blaze::GameManager::GetExternalGameIdResponse", {
        "EGID": game.external_id,
        "EXPD": game.external_expires_ms,
    })


def members_of(world, game: Game) -> list:
    """The live connections seated in a game."""
    ids = {player.blaze_id for player in game.players}
    with world.lock:
        return [other for other in world.sessions
                if other.state.persona.persona_id in ids]


@dispatcher.on(GAME_MANAGER, 0x07)
def set_game_attributes(session, request):
    """Store the attributes and tell the client they changed."""
    game = session.world.games.get(request.get("GID")) if request else None
    changed = _attribute_map(request.get("ATTR") if request else None)
    if game is None:
        return None
    game.attributes.update(changed)
    notify_attributes(session, game, changed)
    return None


# observed on join: a match seats the player already connected in
# the slot it holds, a group in slot 0 still connecting
JOINED_GROUP = (0, PlayerState.ACTIVE_CONNECTING)
CONNECTED = PlayerState.ACTIVE_CONNECTED


@dispatcher.on(GAME_MANAGER, 0x09)
def join_game(session, request):
    """Seat the player in a game the server already announced."""
    game = session.world.games.get(request.get("GID")) if request else None
    if game is None:
        print(f"  join refused, unknown game {request.get('GID')}")
        return None
    if refuse_banned(session, game):
        return None
    join_data = request.get("PLJD") if request else None
    group_id = _object_id(join_data.get("BTPL")) if join_data else 0
    # the joiner's own entry, never whoever happens to sit first
    mine = session.state.persona.persona_id
    player = next((p for p in game.players if p.blaze_id == mine), None)
    if player is None:
        player = _local_player(session, session.address, group_id, state=0)
        game.add_player(player)
    player.group_id = group_id
    if game.is_group:
        player.connection_slot, player.state = JOINED_GROUP
    else:
        # the slot it was given when it took the seat, so the host
        # finds the link it already built for this player
        assign_seat(game, player)
        player.connection_slot, player.state = player.link_slot, CONNECTED

    reply = session.build("Blaze::GameManager::JoinGameResponse", {
        "ESID": _empty_external_session(session),
        "GID": game.game_id,
        "JGS": 0,
        "OCAL": 0,
    })
    if game.is_group:
        session.notify(GAME_MANAGER, PLATFORM_HOST, session.build(
            "Blaze::GameManager::NotifyPlatformHostInitialized", {
                "GID": game.game_id, "PHID": 0, "PHST": 0,
            }))
    elif game.topology == NetworkTopology.CLIENT_SERVER_PEER_HOSTED:
        # nobody else can host a one player match, so the player is
        # told it is the platform host. EA never sends this because
        # every recorded match was dedicated
        print(f"  naming player platform host of {game.game_id}")
        session.notify(GAME_MANAGER, PLATFORM_HOST, session.build(
            "Blaze::GameManager::NotifyPlatformHostInitialized", {
                "GID": game.game_id,
                "PHID": player.blaze_id,
                "PHST": player.connection_slot,
            }))
    notify_game_setup(session, game, SETUP_JOINED)
    # the roster goes out with the joining state, then the player
    # settles into the connected one
    player.state = CONNECTED
    host = dedicated_host(session.world, game)
    # EA's dedicated join settles only once the player's link to the
    # host is up: connected, join completed, extended data, then the
    # squad, all from the mesh report
    if not host:
        joined(session, game)
        notify_player_state(session, game, player)
        notify_join_completed(session, game, player)
        if game.is_group is False:
            offer_squad(session, game)
    if host and host != session:
        # the reservation is claimed: the host updates its entry
        # and hears the join settle, as every member does
        notify_player_joining(host, session, game, player,
                              CLAIMING_RESERVATION)
        notify_player_state(host, game, player)
        notify_join_completed(host, game, player)
    return reply


def player_sessions(world, game: Game) -> list:
    """The live connections of the players seated in this game."""
    found = []
    for player in game.players:
        other = _session_of(world, player.blaze_id) if world else None
        if other is not None:
            found.append(other)
    return found


def squad_for(session, match: Game) -> Game:
    """The squad this player's side uses in this match.

    One squad per team, reused while it has room, so two players on
    a side share a squad rather than each getting one of their own.
    """
    mine = session.state.persona.persona_id
    seated = next((player for player in match.players
                   if player.blaze_id == mine), None)
    team = str((seated.team if seated else 0) + 1)
    for game in list(session.world.games.values()):
        if game.is_group is False or game.template != "squad":
            continue
        if game.attributes.get("currentGameId") != str(match.game_id):
            continue
        if game.attributes.get("team") != team:
            continue
        if len(game.players) < game.max_players:
            return game
    return create_squad(session, match, match.attributes.get("mixId", ""),
                        team)


def offer_squad(session, game: Game):
    """Put a player into the squad their side uses in this match.

    Glacier's Blaze makes no squad games; the game itself groups
    its players, so a Glacier match offers none.
    """
    if _glacier():
        return
    squad = squad_for(session, game)
    player = _local_player(session, session.address,
                           session.connection_group, state=0)
    player.connection_slot = UNCONNECTED_SLOT
    player.created_at = _now_micros()
    squad.add_player(player)
    print(f"  squad id={squad.game_id} for match {game.game_id}: "
          f"{len(squad.players)} member(s) on team "
          f"{squad.attributes.get('team')}")
    notify_game_setup(session, squad, SETUP, indirect_join_reason(session))
    # the squad's other members hear about the one joining them
    for other in player_sessions(session.world, squad):
        if other is session:
            continue
        notify_player_joining(other, session, squad, player)


def finish_dedicated_join(session, game: Game):
    """Extended data and the squad, after join completed, once."""
    if membership(game) in session.memberships:
        return
    joined(session, game)
    offer_squad(session, game)


MATCH_SETTINGS = 300
MATCH_CAPACITY = 128
MATCH_QUEUE = 10
MATCH_NAT = 3
MATCH_TEMPLATE = "pvePacker"
REPORT_TYPE = "kingstonGameReport"
DEDICATED_POOL = {"gameResetPriority": "100", "resettablePool": "mp-s"}

# a Glacier match's template, presence, report, settings
GLACIER_TEMPLATE = "glTimeBasedPacker"
GLACIER_PRESENCE = "normalGame"
GLACIER_REPORT = "battlefieldGameReport"
GLACIER_SETTINGS = 4194606
GLACIER_POOL = {"gameResetPriority": "100", "resettablePool": "mp-r"}
GLACIER_TENANCY = "prod_default-prod_default-santiago-common"
# owner fields of a match Blaze itself runs
SERVER_OWNED = "INTERNAL"


def glacier_match(game: Game, coupe, index: int, session):
    """Make a match Glacier's: its kind, its name, its attributes.

    Everything is read off the coupe the player queued for and the
    level it lands on; the owner is Blaze itself.
    """
    from ..grpc.glacier.play import required_licenses, experience_of
    entry = coupe.entry(index)
    game.name = f"{coupe.name.upper()} - #{game_number(session)}"
    game.template = GLACIER_TEMPLATE
    game.presence_name = GLACIER_PRESENCE
    game.report_type = GLACIER_REPORT
    game.settings = GLACIER_SETTINGS
    game.preferred_slots = [22]
    if game.dedicated:
        game.dedicated_attributes = dict(GLACIER_POOL)
    licenses = required_licenses(session.content,
                                 experience_of(coupe.mix_id))
    game.attributes = {
        "coupeId": coupe.mix_id,
        "creatorPersonaId": SERVER_OWNED,
        "currentMapIndex": str(index),
        "currentRound": "0",
        "experienceName": coupe.name,
        "hostPersonaId": SERVER_OWNED,
        "level": entry["map"],
        "levelAndLevellocation": f"{entry['map']};{entry['variant']}",
        "levellocation": entry["variant"],
        "lifecycle_action": "",
        "mapIndex": str(index),
        "mapRotation": ",".join(coupe.maps()),
        "mode": entry["mode"],
        "ownerNucleusId": SERVER_OWNED,
        "ownerPersonaId": SERVER_OWNED,
        "ownerPlatform": SERVER_OWNED,
        "progress": "0",
        "quickplayEnabled": "0",
        "remixId": coupe.mix_id.split("_", 1)[1],
        "requiredLicenses": ",".join(licenses),
        "servermode": "matchmaking_only",
        "skillSetting": "team",
        "team_assignment": "use_blaze_assigned_teams",
        "tenancy": GLACIER_TENANCY,
        "totalRounds": str(entry["rounds"]),
        "ugcExperience": "0",
    }
    game.attributes.update(_revisions(session.content))
    return game


def create_match(session, scenario: str, mix, party_id: int,
                 map_index: int = 0) -> Game:
    """Build the match a scenario asked for, out of its mix.

    With a game server configured the match is dedicated and points
    at it; with none the joining client hosts it.
    """
    entry = mix.entry(map_index)
    per_team = int(entry["players"] or 4)
    persona = session.state.persona
    world = session.world
    dedicated = world.dedicated is not None
    # the client hosts its own match, so the host is the address it
    # reported when it made its party. updateNetworkInfo leaves the
    # session address empty, so that is not a usable source here
    host = world.dedicated or _party_address(session, party_id)
    host_info = world.dedicated_host or GameHost(
        player_id=persona.persona_id,
        session_id=session.user_session_id,
        connection_group=session.connection_group,
    )

    game = Game(
        name=f"{entry['mode'].upper()} - #{game_number(session)}",
        level=entry["map"],
        mode=entry["mode"],
        game_type=GameType.GAME_SESSION,
        template=MATCH_TEMPLATE,
        presence_name="",
        state=GameState.INITIALIZING,
        topology=(NetworkTopology.CLIENT_SERVER_DEDICATED if dedicated
                  else NetworkTopology.CLIENT_SERVER_PEER_HOSTED),
        settings=MATCH_SETTINGS,
        voip=0,
        connection_mode=0,
        max_players=MATCH_CAPACITY,
        capacity=[per_team * 2, 0, 0, 0],
        teams=[1, 2],
        role="soldier",
        role_capacity=per_team,
        report_type=REPORT_TYPE,
        scenario=scenario,
        queue_capacity=MATCH_QUEUE,
        nat_type=MATCH_NAT,
        uuid=str(uuidlib.uuid4()),
        seed=495460464,
        version=CLIENT_VERSION,
        created_at=_now_micros(),
        region=session.region,
        presence=1,
        preferred_slots=[22],
        dedicated=dedicated,
        dedicated_attributes=dict(DEDICATED_POOL) if dedicated else {},
        host=host,
        attributes={
            "data_retrieval": "ok",
            "level": entry["map"],
            "levellocation": entry["variant"],
            "lifecycle_action": "",
            "mixId": mix.mix_id,
            "mode": entry["mode"],
            "progress": "0",
            "sessionInsulator": str(persona.persona_id),
            "team_assignment": "use_blaze_assigned_teams",
        },
        admins=([host_info.player_id, persona.persona_id] if dedicated
                else [persona.persona_id]),
    )
    game.topology_host = host_info
    if not dedicated:
        # the player hosts its own match, so it is named in PHST and
        # in the platform host notification after it joins
        game.platform_host = host_info
    if _glacier():
        game.version = _party_version(session, party_id) or game.version
        glacier_match(game, mix, map_index, session)
    session.world.register(game)

    # announced but not yet connected: no slot, no join time
    player = _local_player(session, session.address,
                           session.connection_group, team=0, state=0)
    player.group_id = party_id
    player.connection_slot = UNCONNECTED_SLOT
    player.created_at = _now_micros()
    game.add_player(player)
    return game


def _party_version(session, party_id: int) -> str:
    """The client build the player's party was made with."""
    party = session.world.games.get(party_id) if session.world else None
    return party.version if party is not None else ""


UNCONNECTED_SLOT = 255
# Blaze::GameManager::SlotType: a player takes a public one, and
# one is a private participant, two a spectator
PUBLIC_PARTICIPANT = 0
SQUAD_SLOTS = [4, 20, 23, 19]


def create_squad(session, match: Game, mix_id: str, team: str = "1") -> Game:
    """A fresh empty squad for one side of a match."""
    game = Game(
        name="Squad",
        game_type=GameType.GROUP,
        template="squad",
        presence_name="kingstonGameGroup",
        state=GameState.GAME_GROUP_INITIALIZED,
        topology=NetworkTopology.NETWORK_DISABLED,
        settings=_group_settings("squad"),
        voip=2,
        connection_mode=2,
        max_players=4,
        role_capacity=4,
        capacity=[4, 0, 0, 0],
        teams=[0],
        uuid=str(uuidlib.uuid4()),
        seed=1976625220,
        version=CLIENT_VERSION,
        created_at=_now_micros(),
        region=session.region,
        presence=0,
        preferred_slots=list(SQUAD_SLOTS),
        attributes={
            "currentGameId": str(match.game_id),
            "DESIRED_MIXES": mix_id,
            "GroupType": "squad",
            "mode": "voip",
            "privacy": "open",
            "receivedMix": "",
            "squad": "1",
            "team": team,
        },
        admins=[match.topology_host.player_id],
    )
    # a squad belongs to the match host, not to the player
    game.owner = match.topology_host
    session.world.register(game)
    return game


def game_number(session) -> int:
    """The short number that appears in a match name."""
    return session.world.next_game_id % 100000


def _revisions(content) -> dict:
    """The config revisions the client is told a match was built with."""
    if _glacier():
        return _glacier_revisions(content)
    from ..content.codec import decode
    found = {}
    for name, tag in (("gamesettings", "gameSettingsRevision"),
                      ("killswitches", "killswitchesRevision")):
        record = content.get("game_config", name) if content else None
        if record is None:
            continue
        value = decode("game_config", record.payload).get("revision")
        if value:
            found[tag] = value
    return found


def _glacier_revisions(content) -> dict:
    """Glacier's revisions: each schedule config's own digest."""
    from ..protobuf.codec import Message, ProtobufError
    found = {}
    for name, tag in (("gamesettings", "gameSettingsRevision"),
                      ("killswitches", "killswitchesRevision")):
        record = content.get("schedule_configs", name) if content else None
        if record is None:
            continue
        try:
            config = Message.parse(record.payload).message(2)
        except ProtobufError:
            continue
        if config is not None and config.text(2):
            found[tag] = config.text(2)
    return found


def plain_mode(mode: str) -> str:
    """Breakthrough0 as Breakthrough."""
    return (mode or "").rstrip("0123456789")


def match_entry(game: Game, mix, map_index: int) -> tuple:
    """Where this match sits in its rotation, and what it plays.

    An admin can pick a map the rotation has elsewhere, or not at all.
    The client loads what it is told here while the server loads its
    own, so the two have to agree or the player waits for a server
    that is on another map.
    """
    entry = dict(mix.entry(map_index))
    level = (game.level or "").rpartition("/")[2]
    mode = plain_mode(game.mode)
    if not level or (entry["map"].lower() == level.lower() and mode.lower()
                     in ("", plain_mode(entry["mode"]).lower())):
        return map_index, entry
    found = rotation_index(mix, level, mode)
    if found >= 0:
        return found, dict(mix.entry(found))
    # the map under another mode still shows its name and picture
    near = rotation_index(mix, level, "")
    entry |= {"map": level, "mode": mode,
              "variant": _selfhost_mode({"mode": game.mode})}
    return (near if near >= 0 else map_index), entry


def playlist_for(content, mix, level: str, mode: str) -> tuple:
    """A playlist holding this map and mode, and where it sits there.

    The one the player queued for comes first, then one against the
    same opponents, so a solo search stays a solo match. With none
    that has the mode, its bigger sibling's or any entry with the map
    will do, since the match then overrides what the entry says.
    """
    from .matchmaking import load_mix

    def opponents(playlist: str) -> str:
        # breakthroughpvehard is against hard bots, pvevp the usual mix
        return playlist[playlist.find("pve"):] if "pve" in playlist else ""

    wanted = opponents(mix.playlist().lower())
    others = []
    for record in content.list("mixes") if content is not None else []:
        other = load_mix(content, record.identifier)
        if (other is None or other.mix_id == mix.mix_id or not other.rotation
                or other.name.startswith("PROD_Portal")):
            continue
        kind = opponents(other.playlist().lower())
        if kind in (wanted, "pvevp", ""):
            others.append((kind != wanted, not kind, len(others), other))
    choices = [mix] + [entry[-1] for entry in sorted(others)]
    for name in dict.fromkeys((mode, mode.removesuffix("Small"))):
        for choice in choices:
            index = rotation_index(choice, level, name)
            if index >= 0:
                return choice, index
    return mix, max(rotation_index(mix, level, ""), 0)


def _match_updates(session, game: Game, mix, map_index: int) -> list:
    """The attribute pushes EA sends while a match comes up."""
    map_index, entry = match_entry(game, mix, map_index)
    factions = (map_factions(game_folder(session.world), entry["map"])
                or mix.factions())
    updates = []
    revisions = _revisions(session.content)
    if revisions:
        updates.append(revisions)
    updates.append({"currentMapIndex": str(map_index),
                    "currentRound": "0",
                    "totalRounds": str(entry["rounds"])})
    updates.append({"level": entry["map"],
                    "levelAndLevellocation":
                        f"{entry['map']};{entry['variant']}",
                    "levellocation": entry["variant"],
                    "mode": entry["mode"]})
    if factions:
        updates.append({"factions": ":".join(str(x) for x in factions)})
    return updates


def _selfhost_mode(entry) -> str:
    """The GameMode token the host sequence wants, from a mix.

    The rotation's own variant wins, since Oasis runs ConquestSmall1.
    Without one, the mode gets variant 0, so "Rush" becomes "Rush0";
    a name that already ends in a digit is left alone.
    """
    variant = (entry.get("variant") or "").strip()
    if variant:
        return variant
    mode = (entry.get("mode") or "").strip()
    if not mode:
        return ""
    return mode if mode[-1].isdigit() else mode + "0"


def notify_matchmaking_status(session, session_id: int, age: int = 0):
    session.notify(GAME_MANAGER, MATCHMAKING_STATUS, session.build(
        "Blaze::GameManager::NotifyMatchmakingAsyncStatus", {
            "INST": 57,
            "MSCD": session_id,
            "MSID": session_id,
            "PAST": {"OVRL": 97.02250671386719, "SCOR": [0.9850000143051147]},
            "SAGE": age,
            "USID": session.user_session_id,
        }))


# Blaze::GameManager::MatchmakingResult
SESSION_CANCELED = 4
SUCCESS_JOINED_NEW_GAME = 1
GAME_SETUP_FAILED = 6
NO_DEDICATED_SERVER = 10
# how long a reset server gets to load before the search is failed
SETUP_DEADLINE = 90.0
# how long a seated player gets to bring its mesh up before the
# seat is taken back. a client that fails the join says nothing,
# so without this its phantom seat holds the game for ever
JOIN_DEADLINE = 75.0


def notify_matchmaking_finished(session, session_id: int,
                                result: int = SESSION_CANCELED,
                                game_id: int = 0):
    """End a search the server is no longer going to satisfy.

    Sent before this machine stands its own server up, so the client
    stops searching rather than being pulled into a level with a
    search still in flight.
    """
    session.notify(GAME_MANAGER, MATCHMAKING_FINISHED, session.build(
        "Blaze::GameManager::NotifyMatchmakingFinished", {
            "DURA": 0,
            "MAXF": 100,
            "MGID": game_id,
            "MSCD": session_id,
            "MSID": session_id,
            "RSLT": result,
            "USID": session.user_session_id,
        }))


# Glacier's SUBSESSION_CRITERIA to the variant it selects
SUBSESSION_VARIANTS = {"two_subs": "twoSubsessions"}


@dispatcher.on(GAME_MANAGER, 0x10)
def start_matchmaking_scenario(session, request):
    """Answer a scenario request, then bring the match up."""
    from .matchmaking import load_mix

    # the menu client inside a server copy searches too, and every
    # search it wins takes a seat from a player and resets a server
    if getattr(session, "server_client", False):
        print(f"  search from {session.state.persona.name!r} ignored: "
              f"that client belongs to a server copy")
        return None
    scenario = (request.get("SCNM") if request else "") or ""
    wanted = _attribute_map(request.get("SCNA") if request else None)
    join_data = request.get("PLJD") if request else None
    party_id = _object_id(join_data.get("BTPL")) if join_data else 0
    if _glacier():
        # Glacier queues for a coupe, its playlist, not a mix
        from .coupes import load_coupe
        mix = load_coupe(session.content, wanted.get("DESIRED_COUPES", ""))
    else:
        mix = load_mix(session.content, wanted.get("DESIRED_MIXES", ""))
    asked = {name: value for name, value in wanted.items()
             if name.startswith(("DESIRED_", "UNDESIRED_"))}
    print(f"  search {scenario!r} asks for {asked}")
    match_session = session.user_session_id + 39_020_654_508_999

    values = {
        "COID": "", "ESNM": "", "ETTM": 0,
        "MSID": match_session,
        "RTAG": "", "SCID": "",
        "STMN": "",
        "VARI": wanted.get("MM_CONTEXT", "menu"),
    }
    if _glacier():
        # no Xbox One session fields, and the variant names the
        # subsession split the client asked for
        for tag in ("COID", "ESNM", "SCID", "STMN"):
            del values[tag]
        criteria = wanted.get("SUBSESSION_CRITERIA", "")
        values["VARI"] = SUBSESSION_VARIANTS.get(criteria, criteria)
    reply = session.build(
        "Blaze::GameManager::StartMatchmakingScenarioResponse", values)
    # the client's registry omits SET, yet EA sends it, so it is
    # added by hand rather than through the schema
    _add_field(reply, "SET", matchmaking_timeout())

    # the search reports its age, so the second status is a tick older
    notify_matchmaking_status(session, match_session, 0)
    notify_matchmaking_status(session, match_session, 1)
    if mix is None:
        print(f"  matchmaking {scenario!r}: mix not preserved, no match built")
        return reply

    # searches arrive on their own threads, so the choice between
    # joining a game and resetting a server is made once at a time
    with session.world.lock:
        index = chosen_index(session.world, mix, wanted)

        # a game already up for this mix takes the player, so a
        # second search joins the first one's match rather than
        # asking for a server that is already busy
        live = live_match(session.world, mix, wanted)
        if live is not None:
            game, host_session = live
            if join_live(session, host_session, game, mix, party_id,
                         match_session):
                session.matchmaking = (match_session, game.game_id)
            else:
                notify_matchmaking_finished(session, match_session,
                                            NO_DEDICATED_SERVER)
                session.matchmaking = None
            return reply

        # a Blaze dedicated server in the pool is the only host. the
        # client is never driven from here; it hears about the game
        # through matchmaking and joins on its own
        parked = session.world.parked_dedicated()
        if parked is not None:
            game, host_session = parked
            assign_dedicated(session, host_session, game, mix, index,
                             party_id, match_session)
            session.matchmaking = (match_session, game.game_id)
            return reply
    if session.world.dedicated_servers or session.world.selfhost:
        print(f"  no dedicated server in the pool, search "
              f"{match_session} ends with no server")
        notify_matchmaking_finished(session, match_session,
                                    NO_DEDICATED_SERVER)
        session.matchmaking = None
        return reply

    chosen = session.world.pick_server(level=None, mode=None)
    if chosen is not None:
        print(f"  server answered: {chosen.describe()}")
    game = create_match(session, scenario, mix, party_id, index)
    host = game.topology_host
    print(f"  match {game.name!r} id={game.game_id} "
          f"{game.level}/{game.mode} topology={game.topology.name}")
    print(f"    host conng={host.connection_group} pid={host.player_id} "
          f"ses={host.session_id} addr={game.host.external_ip}:"
          f"{game.host.external_port}")
    print(f"    player conng={session.state.persona.persona_id}")
    notify_game_setup(session, game, SETUP,
                      matchmaking_reason(session, game, match_session))

    # the client sets currentGameId on its own party, so the server
    # only reports the match's own attributes; a Glacier match
    # is announced with every attribute already set
    for update in ([] if _glacier()
                   else _match_updates(session, game, mix, index)):
        game.attributes.update(update)
        notify_attributes(session, game, update)
    # a dedicated game is already running when it is handed out, so
    # EA advances it immediately. a client hosting its own match has
    # to build it first and say so, which is finalizeGameCreation
    if game.topology != NetworkTopology.CLIENT_SERVER_PEER_HOSTED:
        game.state = GameState.PRE_GAME
        notify_state(session, game)
    else:
        print(f"    left {game.game_id} INITIALIZING for the host")
    session.matchmaking = (match_session, game.game_id)
    return reply


GAME_RESET = 0x70


def assign_dedicated(session, host_session, game: Game, mix, map_index: int,
                     party_id: int, match_session: int):
    """Reset a parked dedicated server for this player's match.

    This is the reset EA's matchmaker sent a pooled server: the game
    keeps its id and host, takes the mix's level, mode and attributes,
    and the server learns of it through NotifyGameReset. The player is
    then seated the same way as in any dedicated match.
    """
    queued, chosen = mix.mix_id, None
    if game.picks.next_match and not _glacier() and \
            not (session.world.selfhost or {}).get("pin_reset"):
        level, mode = game.picks.next_match
        game.picks.next_match = ()
        mix, map_index = playlist_for(session.content, mix, level, mode)
        chosen = dict(mix.entry(map_index))
        if chosen["mode"].lower() != mode.lower():
            chosen |= {"mode": mode, "variant": ""}
        chosen["map"] = level
        print(f"  an admin picked {level} {mode}")
    apply_reset(session, host_session, game, mix, map_index, chosen)
    # others who queue the way this player did come to this match too
    game.queued_mix = queued
    # the player is seated once the server reports initGameComplete
    game.pending_seats.append((session, party_id, match_session, mix,
                               map_index))


def apply_reset(session, host_session, game: Game, mix, map_index: int,
                chosen: dict = None):
    """Point a dedicated server at a level and tell it to load.

    Everything a reset does apart from seating anybody, so the
    matchmaker and an admin command can share one body. `chosen`
    overrides the rotation entry, which is how an admin names a
    level the rotation does not hold next.
    """
    entry = dict(chosen or mix.entry(map_index))
    pinned = (session.world.selfhost or {}).get("pin_reset")
    if pinned:
        # soft run: every reset loads one known map and mode,
        # whatever playlist the player queued for
        entry["map"], entry["mode"] = pinned
        entry["variant"] = ""
        print(f"  reset pinned to {entry['map']} {entry['mode']}")
    per_team = int(entry["players"] or 4)
    persona = session.state.persona
    server = host_session.state.persona

    game.name = f"{entry['mode'].upper()} - #{game_number(session)}"
    game.level = entry["map"]
    game.mode = entry["mode"]
    game.queued_mix = mix.mix_id
    game.template = MATCH_TEMPLATE
    game.topology = NetworkTopology.CLIENT_SERVER_DEDICATED
    game.dedicated = True
    game.settings = MATCH_SETTINGS
    game.max_players = MATCH_CAPACITY
    game.capacity = [per_team * 2, 0, 0, 0]
    game.teams = [1, 2]
    game.role = "soldier"
    game.role_capacity = per_team
    game.report_type = REPORT_TYPE
    game.queue_capacity = MATCH_QUEUE
    game.nat_type = MATCH_NAT
    game.scenario = "matchmaking"
    game.dedicated_attributes = dict(DEDICATED_POOL)
    # what the server itself needs to load: the registered level
    # path and the layer inclusion, resolved here so every server
    # gets the same answer. only Kingston's paths are known
    if _glacier() is False:
        from tools.selfhost import resolve_level
        game.dedicated_attributes.update({
            "levelPath": resolve_level(entry["map"]),
            "layerInclusion":
                f"{_selfhost_mode(entry)};OverallGameMode=StandAlone",
        })
    game.players = []
    # the server answers the reset with initGameComplete, which is
    # what moves the game to PRE_GAME for everyone
    game.state = GameState.INITIALIZING
    # the host keeps the group its login gave it; the reset must
    # not rename the endpoint the server built at create
    game.topology_host = GameHost(
        player_id=server.persona_id,
        session_id=host_session.user_session_id,
        connection_group=(host_session.connection_group
                          or server.persona_id),
    )
    game.platform_host = GameHost()
    game.admins = [server.persona_id, persona.persona_id]
    game.attributes.update({
        "data_retrieval": "ok",
        "level": entry["map"],
        "levellocation": entry["variant"],
        "lifecycle_action": "",
        "mixId": mix.mix_id,
        "mode": entry["mode"],
        "progress": "0",
        "sessionInsulator": str(persona.persona_id),
        "team_assignment": "use_blaze_assigned_teams",
    })
    for update in _match_updates(session, game, mix, map_index):
        game.attributes.update(update)
    if _glacier():
        glacier_match(game, mix, map_index, session)

    print(f"  reset dedicated server {server.name!r} game {game.game_id}: "
          f"{game.level}/{game.mode} at {game.host.external_ip}:"
          f"{game.host.external_port}")
    # the recipe goes to the server as a text file it reads when the
    # reset fires: level path on line one, layer inclusion on two
    write_reset_recipe(session.world, game)
    # the server is told first, so it is loading before the player is
    # pointed at it
    host_session.notify(GAME_MANAGER, GAME_RESET, host_session.build(
        "Blaze::GameManager::NotifyGameReset",
        {"DATA": _replicated_game(host_session, game)}))
    game.reset_at = time.time()


def seated_sessions(world, game: Game) -> list:
    """The live player connections holding a seat in this game."""
    found = []
    for player in game.players:
        for other in world.sessions:
            if getattr(other, "is_server", False):
                continue
            if other.state.persona.persona_id == player.blaze_id:
                found.append((other, player.group_id))
    return found


def rotation_index(mix, level: str, mode: str) -> int:
    """Where a named level sits in a mix's rotation, or -1."""
    wanted = (level or "").lower()
    for index, entry in enumerate(mix.rotation if mix else []):
        if entry["map"].lower() != wanted:
            continue
        if mode and entry["mode"].lower() != mode.lower():
            continue
        return index
    return -1


def reload_level(world, game: Game, level: str = "", mode: str = "",
                 same: bool = False) -> str:
    """Load a level on a running dedicated game, keeping its players.

    This is the reset the matchmaker sends a pooled server, issued
    on purpose instead of because somebody queued. Everyone seated
    is queued to be seated again, so the match reappears with the
    same people once the server reports it is up.
    """
    host_session = world.dedicated_servers.get(game.game_id)
    if host_session is None:
        host_session = dedicated_host(world, game)
    if host_session is None:
        return f"game {game.game_id} has no dedicated server"
    from .matchmaking import load_mix
    mix = load_mix(getattr(world, "content", None),
                   game.attributes.get("mixId", ""))
    if mix is None:
        return (f"game {game.game_id} has no preserved mix "
                f"({game.attributes.get('mixId', '')!r}), so its rotation "
                f"is unknown")
    index = int(game.attributes.get("currentMapIndex", 0) or 0)
    chosen = None
    if same:
        chosen = dict(mix.entry(index))
    elif level:
        found = rotation_index(mix, level, mode)
        if found >= 0:
            index = found
        else:
            # a level outside this rotation still loads: the entry
            # is built here rather than looked up
            chosen = dict(mix.entry(index))
            chosen["map"] = level
            chosen["variant"] = ""
            if mode:
                chosen["mode"] = mode
    else:
        index = world.map_index(mix.mix_id, len(mix.rotation) or 1)
    seated = seated_sessions(world, game)
    anchor = seated[0][0] if seated else host_session
    apply_reset(anchor, host_session, game, mix, index, chosen)
    for other, party_id in seated:
        game.pending_seats.append((other, party_id, 0, mix, index))
    who = ", ".join(other.state.persona.name for other, _ in seated)
    print(f"  admin reset {game.game_id} to {game.level}/{game.mode}, "
          f"re-seating {who or 'nobody'}")
    return (f"{game.game_id} loading {game.level}/{game.mode}, "
            f"{len(seated)} player(s) re-seated when it is up")


RESET_FILE = "bf2042_reset.txt"
LINK_FILE = "bf2042_link.txt"
ARENA_FILE = "bf2042_arena.txt"
SERVER_ARENA_FILE = "bf2042_arena_server.txt"


def game_folder(world):
    """The install the server copy reads its recipe out of, or
    None when no folder was named."""
    from ..paths import default_game_dir
    found = getattr(world, "game_dir", None) if world is not None else None
    return Path(found) if found else default_game_dir()


def write_reset_recipe(world, game: Game) -> bool:
    """The level and mode the server loads, as files it reads.

    The two processes meet in the game folder, so a folder that is
    wrong or unwritable leaves the copy parked with nothing to
    load. That is said plainly here rather than raised, because the
    alternative is dropping the player's Blaze connection for a
    problem that is ours and not theirs.
    """
    # whatever the last match had is over
    game.rules = None
    folder = game_folder(world)
    if folder is None:
        print("  RESET RECIPE NOT WRITTEN: no game folder named, "
              "pass --game-dir or set BF2042_GAME_DIR")
        return False
    text = (f"{game.dedicated_attributes.get('levelPath', '')}\n"
            f"{game.dedicated_attributes.get('layerInclusion', '')}\n"
            f"{game.game_id}\n")
    lines = text.split("\n")
    try:
        recipe = folder / RESET_FILE
        tmp = recipe.with_suffix(".tmp")
        tmp.write_text(text)
        os.replace(tmp, recipe)
        # a fresh round starts with no links wired
        (folder / LINK_FILE).write_text("")
        # the joining client waits for the match's Arena; this
        # build's server cannot fetch one, so the DLL feeds this
        # the server is given one only when the mode has its own
        teams = team_settings(folder, lines[0].rpartition("/")[2])
        own, source = (world.pinned_arena, "pinned") \
            if world.pinned_arena else own_arena(world, game, teams)
        game.experience = own_experience(world, game)
        arena = with_experience(own, game.experience) or client_arena(teams)
        for_server = with_experience(own, game.experience, script=True)
        (folder / ARENA_FILE).write_text(arena)
        (folder / SERVER_ARENA_FILE).write_text(
            f"{lines[0]}\n{lines[1]}\n{for_server}\n")
    except OSError as error:
        print(f"  RESET RECIPE NOT WRITTEN in {folder}: {error}")
        print("  the server copy stays parked until --game-dir "
              "names the install")
        return False
    print(f"  reset recipe written: {lines[0]} {lines[1]}")
    print(f"  arena: {source}, for client and server" if own else
          f"  arena: {game.mode} has none, preset for the client only")
    if game.experience:
        print(f"  experience: {game.experience}")
    return True


def read_arena(name: str, teams=None) -> str:
    """One Arena out of data/arena as the hex the DLL reads, or
    nothing.

    A file with a mistake in it is named here and left out: the
    match runs on the game's defaults and the player stays online.
    """
    try:
        return arenas.named(name, teams).hex()
    except arenas.ArenaError as error:
        print(f"  ARENA NOT USED: {error}", flush=True)
        return ""


def own_arena(world, game: Game, teams=None) -> tuple:
    """The Arena made for this match and its name, or nothing.

    data/arena/<playlist>.txt wins, then data/arena/<mode>.txt, both
    lowercase. Adding a file there is all it takes to give a match
    its own rules on both sides. A match whose mode was pinned or
    named by an admin has left its playlist, so only the mode counts.
    """
    for name in own_arena_names(world, game):
        arena = read_arena(name, teams)
        if arena:
            arena, name, game.rules = changed_arena(
                arena, name, getattr(game, "level", ""),
                rules_for(world, game))
            return arena, name
    return "", ""


def own_experience(world, game: Game) -> str:
    """The experience this match plays, or nothing. It is named as the
    match's Arena would be."""
    return next(filter(experiences.exists, own_arena_names(world, game)), "")


def with_experience(arena: str, name: str, script: bool = False) -> str:
    """That Arena with an experience in it, or as it was when the
    experience has a mistake in it."""
    try:
        return experiences.attach(bytes.fromhex(arena), name, script).hex() \
            if name else arena
    except arenas.ArenaError as error:
        print(f"  EXPERIENCE NOT USED: {error}", flush=True)
        return arena


def own_arena_names(world, game: Game) -> list:
    """The files a match's Arena may come from, best first."""
    from .matchmaking import load_mix
    mode = (game.mode or "").lower()
    # the same two a game server tries when its mode is changed
    names = [f"{mode}pvevp", mode] if mode else []
    mix = load_mix(getattr(world, "content", None),
                   game.attributes.get("mixId", ""))
    if mix and mode in {entry["mode"].lower() for entry in mix.rotation}:
        # EA's Portal playlists share the tag mica or carry none,
        # so their own name is what tells them apart
        own = "_".join(mix.name.lower().split())
        names = [mix.playlist().lower(), own, mode]
    return [name for name in names if name]


def full_team(world, game, mode: str = "") -> int:
    """How many bots fill a team in this match, or 0 for the game
    server's own guess, when the mode has no Arena.

    The server only knows its modes as they are without one, where
    Breakthrough has 30 a side. The Arena makes that 64. Two seats a
    team are left for players.
    """
    mode = plain_mode(mode).lower()
    names = [f"{mode}pvevp", mode] if mode else []
    if game is not None and mode in ("", plain_mode(game.mode).lower()):
        names = own_arena_names(world, game) + names
    for name in names:
        try:
            raw = arenas.named(name)
        except arenas.ArenaError:
            continue
        if raw:
            return max(1, arenas.team_size(raw, name) - 2)
    return 0


def changed_arena(arena: str, name: str, level: str, wanted: dict) -> tuple:
    """That Arena with what an admin wanted on top, which is players
    against bots and the presets; its name; and the rules it has now."""
    from ..panel import rules
    versus, presets = wanted["versus"], wanted["presets"]
    if versus is None and not presets:
        return arena, name, wanted
    raw, plain = bytes.fromhex(arena), name
    try:
        if versus:
            raw = arenas.versus(raw, **versus, mode=name)
            name += (f", players on team {versus['side']} against "
                     f"{versus['bots'] or 'a full team of'} bots")
        changes = rules.settings(presets, level, versus)
        if changes:
            raw = arenas.adjust(raw, changes)
            name += f", with {' '.join(presets)}"
    except arenas.ArenaError as error:
        print(f"  ARENA LEFT AS IT WAS: {error}", flush=True)
        return arena, plain, {"versus": None, "presets": []}
    return raw.hex(), name, wanted


def client_arena(teams=None) -> str:
    """What a client is given when the mode has no Arena.

    A joining client waits for one, so it gets the Arena EA's server
    streamed for a real Breakthrough match, cut from a capture. The
    server runs fine without and keeps its defaults.
    """
    return read_arena("breakthrough", teams)


def assign_seat(game: Game, player: GamePlayer) -> None:
    """Give a player its own connection slot and a team.

    The host keys its connection entry and tunnel key by the slot,
    so two players sharing one overwrite each other's link. The team
    is chosen once, because the game says Blaze assigns them. A match
    of players against bots has them all on one side.
    """
    if not player.link_slot:
        player.link_slot = game.free_connection_slot()
    if not player.team_assigned and len(game.teams) > 1:
        counts = [0] * len(game.teams)
        for other in game.players:
            if other is not player and 0 <= other.team < len(counts):
                counts[other.team] += 1
        versus = (game.rules or {}).get("versus")
        asked = game.picks.sides.get(player.blaze_id)
        player.team = (asked - 1 if asked else
                       versus["side"] - 1 if versus
                       else counts.index(min(counts)))
        player.team_assigned = True


def _still_here(world, session) -> bool:
    """Is this connection still live?

    A closed connection is taken off the world's list, which is
    what tells a seat worth filling from one whose player left
    while the server was still loading.
    """
    if world is None:
        return True
    return session in world.sessions


def seat_player(player_session, host_session, game: Game, party_id: int,
                match_session: int, mix, map_index: int,
                late: bool = False) -> GamePlayer:
    """Seat one player in a game the server is already running.

    The player gets the usual game setup and then joins through its
    own Blaze game join, which is the path that shows the level
    loading screen and gives the game a chat box. A late joiner is
    told the state the match is really in.
    """
    # EA's Blaze filled a player's external address from the
    # connection it saw. with it the host dials the player; with
    # zero the host only waits. here that is the peer address on
    # the port the client reported for its tunnel
    from ..model.servers import pack_ipv4
    reported = player_session.address
    peer_ip = pack_ipv4(player_session.peer[0])
    address = NetworkAddress(
        external_ip=reported.external_ip or peer_ip,
        external_port=reported.external_port or reported.internal_port,
        internal_ip=reported.internal_ip or peer_ip,
        internal_port=reported.internal_port,
        machine_id=reported.machine_id)
    player = _local_player(player_session, address,
                           player_session.connection_group,
                           team=0, state=0)
    player.group_id = party_id
    player.connection_slot = UNCONNECTED_SLOT
    player.created_at = _now_micros()
    player.seated_at = time.time()
    player.late_join = late
    game.add_player(player)
    assign_seat(game, player)
    player_session.world.matches.seated(game)
    print(f"  seating {player.name!r} on {game.game_id} in slot "
          f"{player.link_slot} team {player.team} through matchmaking "
          f"{match_session}")
    # EA's deploy capture, dedicated match: NotifyGameSetup with
    # the game still INITIALIZING and the matchmaking reason, the
    # attribute pushes, then one NotifyGameStateChange to
    # PRE_GAME. A match already running is described as it is
    # a reset server is described as coming up, which is EA's own
    # sequence. a match under way carries its real state: the
    # official late join capture sets GSTA to IN_GAME here and
    # sends no state change afterwards
    real_state = game.state
    game.state = real_state if late else GameState.INITIALIZING
    # EA's own late join capture carries the whole game in the
    # setup, roster included, so everyone seated goes out here
    notify_game_setup(player_session, game, SETUP,
                      matchmaking_reason(player_session, game,
                                         match_session))
    game.state = real_state
    for update in _match_updates(player_session, game, mix, map_index):
        notify_attributes(player_session, game, update)
    # a late joiner is left waiting until it has reached the host.
    # told the match was already running, it never dialled: the
    # real state reaches it once its join completes
    if late is False:
        notify_state(player_session, game)
    # the host learns of the reservation now, with the slot the
    # player will connect on, so its entry exists before the
    # client's first packet. everyone already inside hears it too
    player.connection_slot = player.link_slot
    notify_player_joining(host_session, player_session, game, player)
    for other in sessions_of(player_session.world, game):
        if other is host_session or other is player_session:
            continue
        notify_player_joining(other, player_session, game, player)
    player.connection_slot = UNCONNECTED_SLOT
    return player


def seat_pending(host_session, game: Game):
    """Seat the players a reset left waiting, now the server is up."""
    seats, game.pending_seats = game.pending_seats, []
    world = getattr(host_session, "world", None)
    for player_session, party_id, match_session, mix, map_index in seats:
        if not _still_here(world, player_session):
            print(f"  {player_session.state.persona.name} left before the "
                  f"server was ready: seat dropped")
            continue
        seat_player(player_session, host_session, game, party_id,
                    match_session, mix, map_index)


def banning_server(world, game: Game) -> str:
    """The server a ban on this match is scoped to.

    A ban belongs to the server that gave it, so it holds on that
    server across matches and leaves the others alone.
    """
    host = world.dedicated_servers.get(game.game_id) if world else None
    if host is None:
        host = dedicated_host(world, game)
    return host.state.persona.name if host is not None else ""


def refuse_banned(session, game: Game) -> bool:
    """Whether this player is banned from this match.

    A ban given by an admin is kept on the world and scoped to one
    server, or to all of them. The game's own banned list still
    counts, which is what the client's own ban command fills.
    """
    persona = session.state.persona
    store = getattr(session.world, "bans", None)
    where = banning_server(session.world, game)
    ban = store.get(persona.persona_id, where) if store is not None else None
    if ban is None and persona.persona_id not in game.banned:
        return False
    why = ban.reason if ban is not None else "banned from this game"
    scope = ban.where if ban is not None else where or "this game"
    print(f"  join refused, {persona.name} is banned on {scope}: {why}")
    return True


def has_room(game: Game) -> bool:
    """Is there a seat left, counting players still loading?"""
    limit = (game.capacity[0] if game.capacity else 0) or game.max_players
    return game.seats_taken() < limit


def join_live(session, host_session, game: Game, mix, party_id: int,
              match_session: int) -> bool:
    """Put a searching player into a match that is already up.

    A game still loading takes a reservation and seats it when the
    server reports ready. One already running seats the player now,
    which is what a late join is. Says whether there was room.
    """
    mine = session.state.persona.persona_id
    if refuse_banned(session, game):
        return False
    if any(player.blaze_id == mine for player in game.players):
        print(f"  {session.state.persona.name} is already in "
              f"{game.game_id}")
        return True
    if any(seat[0] is session for seat in game.pending_seats):
        return True
    if not has_room(game):
        print(f"  game {game.game_id} is full: {game.seats_taken()} seat(s)")
        return False
    if game.attributes.get("mixId", mix.mix_id) != mix.mix_id:
        # an admin's pick moved the match to another playlist
        from .matchmaking import load_mix
        mix = load_mix(session.content, game.attributes["mixId"]) or mix
    index = int(game.attributes.get("currentMapIndex", 0) or 0)
    if game.state == GameState.INITIALIZING:
        game.pending_seats.append((session, party_id, match_session,
                                   mix, index))
        print(f"  {session.state.persona.name} waits for {game.game_id} "
              f"to finish loading")
        return True
    print(f"  {session.state.persona.name} joins {game.game_id} while it "
          f"is {GameState(game.state).name}")
    seat_player(session, host_session, game, party_id, match_session,
                mix, index, late=True)
    return True




def sessions_of(world, game: Game) -> list:
    """Every live session that hears about this game."""
    if world is None:
        return []
    key = membership(game)
    host = world.dedicated_servers.get(game.game_id)
    found = []
    for other in world.sessions:
        # a player still searching is told nothing until seated
        if other is host or key in other.memberships:
            found.append(other)
    return found


def broadcast_state(session, game: Game):
    """Push a state change to everyone in the game, caller included."""
    targets = sessions_of(session.world, game)
    if session not in targets:
        targets.append(session)
    for other in targets:
        notify_state(other, game)


PLAYER_REMOVED = 0x28
ADMIN_LIST_CHANGE = 0xCA
ADMIN_REMOVED = 1


def remove_from_game(session, game, player_id: int,
                     reason: int = PlayerRemovedReason.PLAYER_LEFT) -> bool:
    """Take a player out of a game and tell the client.

    Order was read off a live session: the admin list change, then
    the removal. An emptied match goes with its last player; a group
    stays, because the client still owns it. Says whether the game
    was dropped.
    """
    game_id = game.game_id
    game.players = [player for player in game.players
                    if player.blaze_id != player_id]
    if player_id in game.admins:
        game.admins.remove(player_id)
    session.notify(GAME_MANAGER, ADMIN_LIST_CHANGE, session.build(
        "Blaze::GameManager::NotifyAdminListChange", {
            "ALST": player_id,
            "GID": game_id,
            "OPER": ADMIN_REMOVED,
            "UID": 0,
        }))
    removed = session.build(
        "Blaze::GameManager::NotifyPlayerRemoved", {
            "GID": game_id,
            "LFPJ": 0,
            "PID": player_id,
            "REAS": reason,
        })
    session.notify(GAME_MANAGER, PLAYER_REMOVED, removed)
    # everyone still in the game watches the roster shrink
    targets = list(sessions_of(session.world, game))
    host = dedicated_host(session.world, game)
    if host:
        targets.append(host)
    told = {id(session)}
    for other in targets:
        if id(other) in told:
            continue
        told.add(id(other))
        other.notify(GAME_MANAGER, PLAYER_REMOVED, removed)
    forget_membership(session.world, game, player_id)
    session.world.matches.seated(game)
    # a dedicated game outlives its match: it is finished and parked
    # rather than destroyed, so the pool can hand it out again
    if game.dedicated:
        finish_dedicated(session, game)
        return False
    if game.players or game.is_group:
        return False
    session.world.matches.ended(game, "left")
    session.world.games.pop(game_id, None)
    return True


def forget_membership(world, game: Game, player_id: int) -> None:
    """Let a player who left come back as if for the first time.

    A pooled server keeps its game id from one match to the next. A
    player still counted as a member there was told of the next match
    before it was seated, and got no squad in it, so a new side never
    reached the client.
    """
    if world is None:
        return
    left = [game]
    if game.is_group is False:
        for squad in list(world.games.values()):
            if (squad.is_group and squad.template == "squad"
                    and squad.attributes.get("currentGameId")
                    == str(game.game_id)):
                squad.players = [player for player in squad.players
                                 if player.blaze_id != player_id]
                left.append(squad)
                if not squad.players:
                    world.games.pop(squad.game_id, None)
    session = _session_of(world, player_id)
    for entry in left if session is not None else ():
        if membership(entry) in session.memberships:
            session.memberships.remove(membership(entry))


def changed_team(world, game: Game, player_id: int, side: int) -> None:
    """Follow a player the game server moved to the other team.

    Only the count is kept right, for whoever joins next. The player's
    own game already knows, and a squad here is no more than a shared
    voice channel, so it goes along once all of it is on that team.
    """
    teams = {player.blaze_id: player.team for player in game.players}
    for player in game.players:
        if player.blaze_id == player_id:
            player.team = teams[player_id] = side - 1
    world.matches.seated(game)
    for squad in list(world.games.values()):
        if (squad.is_group and squad.template == "squad"
                and squad.attributes.get("currentGameId")
                == str(game.game_id)
                and any(player.blaze_id == player_id
                        for player in squad.players)
                and all(teams.get(player.blaze_id) == side - 1
                        for player in squad.players)):
            squad.attributes["team"] = str(side)


PROXY_PREFIX = "proxy-"


def human_players(game: Game) -> list:
    """The players a match exists for.

    The round's player count gate is satisfied with proxy bodies
    named Proxy-N, and bots are not players at all, so neither
    keeps a match alive once the people have gone.
    """
    return [player for player in game.players
            if not str(player.name).lower().startswith(PROXY_PREFIX)]


def finish_dedicated(session, game: Game) -> bool:
    """End an emptied dedicated match and park it for the next one.

    EA's pooled server does this itself: the match ends, the game
    walks to POST_GAME, then the server returns it to the pool as
    RESETABLE, which is the state `parked_dedicated` hands out.
    Says whether it parked the game.
    """
    host = dedicated_host(session.world, game)
    if host is None or human_players(game):
        return False
    session.world.matches.ended(game, "left")
    game.players = []
    game.pending_seats = []
    for state in (GameState.POST_GAME, GameState.RESETABLE):
        game.state = state
        broadcast_state(session, game)
    session.world.dedicated_servers[game.game_id] = host
    print(f"  dedicated game {game.game_id} is empty: finished and "
          f"parked as RESETABLE")
    return True


def expire_pending_seats(world) -> None:
    """Fail a search whose dedicated server never finished loading.

    A reset server that wedges mid load leaves the player waiting on
    a NotifyGameSetup that will never come, with the client showing
    no reason. Telling it the setup failed ends the search cleanly
    and parks the game so the pool can try it again.
    """
    if world is None:
        return
    now = time.time()
    for game in list(world.games.values()):
        overdue = (game.pending_seats and game.reset_at
                   and game.state == GameState.INITIALIZING
                   and now - game.reset_at >= SETUP_DEADLINE)
        if overdue:
            waiting, game.pending_seats = game.pending_seats, []
            game.reset_at = 0.0
            print(f"  game {game.game_id} never loaded in "
                  f"{SETUP_DEADLINE:.0f}s: failing "
                  f"{len(waiting)} search(es)")
            for entry in waiting:
                player_session, match_session = entry[0], entry[2]
                notify_matchmaking_finished(player_session, match_session,
                                            GAME_SETUP_FAILED, game.game_id)
                player_session.matchmaking = None
            host = dedicated_host(world, game)
            if host is not None:
                game.state = GameState.RESETABLE
                notify_state(host, game)


def expire_phantom_seats(world) -> None:
    """Take back a seat from a client that never connected.

    A client whose join fails says nothing at all, so its seat sits
    on the game for ever, the game stays out of the pool, and every
    later search finds no server. Removing the seat parks the game
    the same way leaving does.
    """
    if world is None:
        return
    now = time.time()
    for game in list(world.games.values()):
        live = (game.dedicated and game.players
                and game.state in (GameState.PRE_GAME, GameState.IN_GAME))
        if live:
            for player in _stale_seats(game, now):
                print(f"  {player.name} never connected in "
                      f"{JOIN_DEADLINE:.0f}s: taking the seat back")
                session = _session_of(world, player.blaze_id)
                if session is None:
                    game.players = [other for other in game.players
                                    if other.blaze_id != player.blaze_id]
                    finish_dedicated_for(world, game)
                else:
                    remove_from_game(session, game, player.blaze_id,
                                     PlayerRemovedReason.PLAYER_CONN_LOST)


def _stale_seats(game: Game, now: float) -> list:
    """Humans holding a seat with their mesh still down."""
    return [player for player in human_players(game)
            if player.seated_at
            and player.state != PlayerState.ACTIVE_CONNECTED
            and now - player.seated_at >= JOIN_DEADLINE]


def _session_of(world, blaze_id: int):
    for entry in world.sessions:
        if entry.state.blaze_id == blaze_id:
            return entry
    return None


def finish_dedicated_for(world, game: Game) -> None:
    """finish_dedicated when no player session is to hand."""
    host = dedicated_host(world, game)
    if host is not None and human_players(game) == []:
        world.matches.ended(game, "left")
        game.players = []
        game.pending_seats = []
        for state in (GameState.POST_GAME, GameState.RESETABLE):
            game.state = state
            broadcast_state(host, game)
        world.dedicated_servers[game.game_id] = host
        print(f"  dedicated game {game.game_id} emptied: parked")


def release_seats(world, game: Game, why: str) -> None:
    """Send every seated or waiting player back to the menu.

    The server is dead or gone, so nobody is inside it: each seat
    is released, the game is taken away from the client, and a
    search still waiting on it is failed so the client stops
    showing Searching.
    """
    if world is None:
        return
    key = membership(game)
    world.matches.ended(game, "server")
    seated = [(player.blaze_id, player.name) for player in human_players(game)]
    waiting, game.pending_seats = game.pending_seats, []
    game.players = []
    for blaze_id, name in seated:
        session = _session_of(world, blaze_id)
        if session is None:
            continue
        print(f"  {name} released from game {game.game_id}: {why}")
        # the client leaves a game the way EA's server takes it
        # out: its own removal first, then the game going away
        session.notify(GAME_MANAGER, PLAYER_REMOVED, session.build(
            "Blaze::GameManager::NotifyPlayerRemoved", {
                "GID": game.game_id,
                "LFPJ": 0,
                "PID": blaze_id,
                "REAS": PlayerRemovedReason.PLAYER_CONN_LOST,
            }))
        session.notify(GAME_MANAGER, 0x10, session.build(
            "Blaze::GameManager::NotifyGameRemoved", {
                "GID": game.game_id,
                "REAS": 0,
            }))
        if key in session.memberships:
            session.memberships.remove(key)
        pending = getattr(session, "matchmaking", None)
        if pending and pending[1] == game.game_id:
            notify_matchmaking_finished(session, pending[0],
                                        GAME_SETUP_FAILED, game.game_id)
            session.matchmaking = None
    for entry in waiting:
        player_session, match_session = entry[0], entry[2]
        print(f"  {player_session.state.persona.name} search failed: {why}")
        notify_matchmaking_finished(player_session, match_session,
                                    GAME_SETUP_FAILED, game.game_id)
        player_session.matchmaking = None
    put_aside(world, game)
    world.dedicated_servers.pop(game.game_id, None)


def host_gone(session) -> None:
    """A dedicated server dropped: its games die with it."""
    world = getattr(session, "world", None)
    if world is None:
        return
    for game_id, host in list(world.dedicated_servers.items()):
        if host is not session:
            continue
        game = world.games.pop(game_id, None)
        if game is not None:
            release_seats(world, game, "server disconnected")
        world.dedicated_servers.pop(game_id, None)


def back_in_menu(session) -> None:
    """A seated client says it is at the menu: it is not inside.

    Release the seat the way leaving does, so the game parks and
    the next search finds it, and drop any search still tied to
    that game.
    """
    world = getattr(session, "world", None)
    if world is None or session.is_server:
        return
    player_id = session.state.blaze_id
    for game in list(world.games.values()):
        if not game.dedicated:
            continue
        if not any(player.blaze_id == player_id
                   for player in game.players):
            continue
        print(f"  {session.state.persona.name} is back in the menu: "
              f"releasing the seat on {game.game_id}")
        remove_from_game(session, game, player_id,
                         PlayerRemovedReason.PLAYER_LEFT)
    pending = getattr(session, "matchmaking", None)
    if pending:
        notify_matchmaking_finished(session, pending[0],
                                    SESSION_CANCELED, pending[1])
        session.matchmaking = None


def leave_all_games(session) -> None:
    """Drop a departing session from every game it still sits in.

    A client that quits never sends removePlayer, so without this
    its seat outlives the connection and an emptied dedicated match
    looks occupied for good.
    """
    world = getattr(session, "world", None)
    if world is None or session.is_server:
        return
    player_id = session.state.blaze_id
    for game in list(world.games.values()):
        if not any(player.blaze_id == player_id
                   for player in game.players):
            continue
        print(f"  {session.state.persona.name} left game "
              f"{game.game_id} by disconnecting")
        remove_from_game(session, game, player_id,
                         PlayerRemovedReason.PLAYER_CONN_LOST)


@dispatcher.on(GAME_MANAGER, 0x0B)
@dispatcher.on(GAME_MANAGER, 0x16)
def remove_player(session, request):
    """Take a player out of a game, which is also how a cancel works.

    removePlayer 0x0B and leaveGameByGroup 0x16 carry the same
    RemovePlayerRequest; the client picks the id at run time inside
    its LeaveGameJob. Backing out of matchmaking is the client
    removing itself from the game the server had already built for
    it, rather than any cancel call. The request says GROUP_LEFT
    because the party leaves together; the notification reports the
    individual as PLAYER_LEFT.
    """
    game_id = request.get("GID") if request else 0
    player_id = request.get("PID") if request else 0
    reason = request.get("REAS") if request else 0
    try:
        why = PlayerRemovedReason(reason).name
    except ValueError:
        why = "?"
    print(f"  removePlayer gid={game_id} pid={player_id} "
          f"reason={reason} ({why})")
    game = session.world.games.get(game_id)
    if game is None:
        print(f"  removePlayer for unknown game {game_id}")
        return None

    # the search that produced an emptied match stays live, since
    # the client cancels it separately and expects it to exist
    if remove_from_game(session, game, player_id):
        print(f"  removePlayer {player_id}, dropped empty game {game_id}")
    else:
        print(f"  removePlayer {player_id} from game {game_id}")
    return None


@dispatcher.on(GAME_MANAGER, 0x11)
def cancel_matchmaking_scenario(session, request):
    """Stop a search that has yet to produce a game.

    Observed live: the client sends this with a lone MSID when the
    player presses cancel while still searching. Once a game
    exists it uses removePlayer instead, which is why EA's own
    recording never carried this command.
    """
    wanted = request.get("MSID") if request else 0
    live = getattr(session, "matchmaking", None)
    if live is None:
        print(f"  cancel matchmaking {wanted}: nothing in flight")
        return None
    session_id, game_id = live
    session.matchmaking = None
    game = session.world.games.get(game_id)
    if game is None:
        print(f"  cancel matchmaking {session_id}, game {game_id} is gone")
        return None
    # only this player's reservation goes: the game may be a pooled
    # server other searches are still waiting on
    game.pending_seats = [seat for seat in game.pending_seats
                          if seat[0] is not session]
    kept = game.dedicated or game.players or game.pending_seats
    if not kept:
        session.world.games.pop(game_id, None)
    print(f"  cancel matchmaking {session_id} on game {game_id}: "
          f"{'seat released' if kept else 'game dropped'}")
    return None


@dispatcher.on(GAME_MANAGER, 0x41)
def mesh_endpoints_connected(session, request):
    """The client reporting a mesh endpoint is up.

    EA's working session sends this twice for a match: FLGS=0 for
    the player's own connection group, then FLGS=4 for the host's.
    The second one is the dedicated host connect.
    """
    game_id = request.get("GID") if request else 0
    target = request.get("TCG") if request else None
    flags = request.get("FLGS") if request else 0
    status = request.get("STAT") if request else None
    game = session.world.games.get(game_id)
    where = game.name if game is not None else "?"
    print(f"  meshConnected gid={game_id} ({where}) target={target} "
          f"flags={flags} status={status}")
    # the dedicated host reporting a player's link is up: hand the
    # server its game, player and connection slot to wire the link
    # into its socket manager, as EA's server did on join complete.
    # its report comes with FLGS 4 or 0, seen live, so the player it
    # names is what counts
    if session.is_server and game is not None:
        for player in _players_in_group(game, target):
            if player.linked is False:
                player.linked = write_link(session.world, game, player)
    # a player's link to the host is up. EA then told that player
    # it is connected and its join is complete; the client holds its
    # loading screen until it hears both
    host = dedicated_host(session.world, game) if game is not None else None
    if (host and host != session and (flags or 0) & 4
            and _object_id(target) == game.topology_host.connection_group):
        mine = session.state.persona.persona_id
        for player in game.players:
            if player.blaze_id == mine:
                player.state = PlayerState.ACTIVE_CONNECTED
                notify_player_state(session, game, player)
                notify_join_completed(session, game, player)
                print(f"  {session.state.persona.name} connected to the "
                      f"host of {game.game_id}, join completed")
                finish_dedicated_join(session, game)
                player.late_join = False
    return None


def _players_in_group(game: Game, target) -> list:
    group = _object_id(target)
    return [player for player in game.players
            if player.connection_group == group]


def _link_down(session, game_id: int, target) -> None:
    """The server lost a player, whose next link is a new one."""
    game = session.world.games.get(game_id)
    if session.is_server and game is not None:
        for player in _players_in_group(game, target):
            player.linked = False


def write_link(world, game: Game, player: GamePlayer) -> bool:
    folder = game_folder(world)
    if folder is None:
        print("  LINK NOT WRITTEN: no game folder named")
        return False
    path = folder / LINK_FILE
    try:
        with open(path, "a") as out:
            out.write(f"{game.game_id} {player.blaze_id} "
                      f"{player.connection_slot}\n")
    except OSError as error:
        print(f"  LINK NOT WRITTEN to {path}: {error}")
        return False
    print(f"  link written: player {player.blaze_id} slot "
          f"{player.connection_slot} on {game.game_id}")
    return True


@dispatcher.on(GAME_MANAGER, 0x42)
def mesh_endpoints_disconnected(session, request):
    """The client reporting a mesh endpoint went away.

    Observed with TCG=(30722, 2, 0), a null target group, which is
    the client saying it could not reach what it was pointed at.
    """
    game_id = request.get("GID") if request else 0
    target = _object_id(request.get("TCG")) if request else 0
    print(f"  meshDisconnected gid={game_id} target={target}")
    _link_down(session, game_id, request.get("TCG") if request else None)
    return None


@dispatcher.on(GAME_MANAGER, 0x43)
def mesh_endpoints_connection_lost(session, request):
    """The client reporting a mesh connection dropped after it was up.

    Distinct from meshEndpointsDisconnected, which reports a target
    the client never reached. Nothing on the server changes: the
    client decides whether to leave, and says so with removePlayer.
    """
    game_id = request.get("GID") if request else 0
    target = _object_id(request.get("TCG")) if request else 0
    flags = request.get("FLGS") if request else 0
    print(f"  meshConnectionLost gid={game_id} target={target} "
          f"flags={flags}")
    _link_down(session, game_id, request.get("TCG") if request else None)
    return None


@dispatcher.on(GAME_MANAGER, 0x0F)
def finalize_game_creation(session, request):
    """The host saying a game it created is built and ready.

    A game the client hosts sits in INITIALIZING until the host has
    brought its network up, then finalizeGameCreation moves it to
    PRE_GAME. The request also carries the platform session id.
    """
    game_id = request.get("GID") if request else 0
    np_session = request.get("NPSI") if request else ""
    game = session.world.games.get(game_id)
    print(f"  finalizeGameCreation gid={game_id} npsi={np_session!r}")
    if game is None:
        return None
    game.np_session_id = np_session or game.np_session_id
    if game.state == GameState.INITIALIZING:
        game.state = GameState.PRE_GAME
        notify_state(session, game)
    return None


@dispatcher.on(GAME_MANAGER, 0x71)
def get_game_data_by_user(session, request):
    """Which games and groups a user is in.

    The client asks while recovering from a failure, to learn what it
    still belongs to. The reply type, GameBrowserDataList, is the one
    the client's RPC job allocates, and it lists every game on this
    server that seats the user.
    """
    from .gamebrowser import game_browser_list, games_of
    user = request.get("USER") if request else None
    wanted = user.get("ID") if user is not None else 0
    blaze_id = wanted or session.state.blaze_id
    games = games_of(session.world, blaze_id)
    print(f"  getGameDataByUser {blaze_id}: {len(games)} game(s)")
    return game_browser_list(session, games)


@dispatcher.on(GAME_MANAGER, 0xAB)
def telemetry_report(session, request):
    """Match telemetry, printed and dropped."""
    print(f"  telemetry from {session.state.persona.name}: "
          f"{str(request)[:600]}")
    return None
