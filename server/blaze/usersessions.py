"""UserSessions: who is online, and what Blaze knows about them.

A lookup resolves against every live connection, because this is
how one client learns about another: the roster names a player and
the client asks after them here. A lookup naming somebody who is
away finds nobody and the reply carries no users, which is what EA
sent in every recorded lookupUsers, each asking after an offline
friend.

updateNetworkInfo lives in handlers.py with the rest of the boot path.
"""
from .commands import Component
from .session import dispatcher, value_of
from .gamemanager import _entries
from .handlers import (
    qos_config,
    _conn_group_id,
    _extended_data,
    _now,
    notify_extended_data,
    user_identification,
)

USERS = Component.USER_SESSIONS
USER_LOGOUT = 0x09

# Blaze::LookupUsersRequest::LookupType
BLAZE_ID, PERSONA_NAME, EXTERNAL_ID, ACCOUNT_ID, ORIGIN_PERSONA_ID = range(5)
# Blaze::CrossPlatformLookupType
NUCLEUS_ACCOUNT_ID, ORIGIN_ID, ORIGIN_NAME, FIRST_PARTY_ID = range(4)
# the client sets bit 0 of a user's status when subscribed
SUBSCRIBED = 1
DEVICE_LOCAL = 1
FORCED_LOGOUT_INVALID = 0
USER_SESSION_NORMAL = 0
GEO_FIELDS = ("CNTY", "CTY", "ISP", "LAT", "LON", "ST", "TZ")


def _same_name(given, name: str) -> bool:
    return bool(given) and given.lower() == name.lower()


def _steam_id(session) -> int:
    held = session.state.account.platform_account_id
    return int(held) if held.isdigit() else 0


def _platform_matches(session, info, kind: int) -> bool:
    """Does a PlatformInfo name this session's user."""
    if info is None:
        return False
    persona = session.state.persona
    ea = info.get("EAID")
    if kind == NUCLEUS_ACCOUNT_ID:
        return value_of(ea, "NID", 0) == session.state.account.nucleus_id
    if kind == ORIGIN_ID:
        return value_of(ea, "PCID", 0) == persona.persona_id
    if kind == ORIGIN_NAME:
        return _same_name(value_of(ea, "NAME", ""), persona.name)
    if kind == FIRST_PARTY_ID:
        steam = _steam_id(session)
        return bool(steam) and value_of(info.get("EXID"), "STID") == steam
    return False


def _matches(session, ident, kind: int) -> bool:
    """Does a UserIdentification name this session's user."""
    if ident is None:
        return False
    persona = session.state.persona
    account = session.state.account
    if kind == BLAZE_ID:
        return ident.get("ID") == persona.persona_id
    if kind == PERSONA_NAME:
        return _same_name(ident.get("NAME"), persona.name)
    if kind == EXTERNAL_ID:
        # on PC the external id is the Nucleus account id
        return (ident.get("EXID") == account.nucleus_id
                or _platform_matches(session, ident.get("AIDS"),
                                     NUCLEUS_ACCOUNT_ID))
    if kind == ACCOUNT_ID:
        return ident.get("AID") == account.nucleus_id
    if kind == ORIGIN_PERSONA_ID:
        return ident.get("ORIG") == persona.persona_id
    return False


def _matches_any(session, ident) -> bool:
    kinds = (BLAZE_ID, PERSONA_NAME, EXTERNAL_ID, ACCOUNT_ID,
             ORIGIN_PERSONA_ID)
    return any(_matches(session, ident, kind) for kind in kinds)


def _players(session) -> list:
    """Every live player connection, the caller first.

    A lookup is how one client learns about another, so it resolves
    against everybody here rather than against the caller alone.
    """
    world = session.world
    found = [session]
    for other in (world.sessions if world is not None else []):
        if other is session or getattr(other, "is_server", False):
            continue
        found.append(other)
    return found


def _find(session, ident, kind: int):
    """The live player a UserIdentification names."""
    for other in _players(session):
        if _matches(other, ident, kind):
            return other
    return None


def _find_any(session, ident):
    for other in _players(session):
        if _matches_any(other, ident):
            return other
    return None


def _session_with(session, blaze_id: int):
    """The live player with this Blaze id; zero means the caller."""
    if not blaze_id:
        return session
    for other in _players(session):
        if other.state.blaze_id == blaze_id:
            return other
    return None


def user_data(session):
    """This session's user with everything Blaze knows about them."""
    return session.build("Blaze::UserData", {
        "EDAT": _extended_data(session),
        "FLGS": SUBSCRIBED,
        "USER": user_identification(session),
    })


def _users(session, found: list, request_name: str):
    named = [other.state.persona.name for other in found]
    print(f"  {request_name}: {named or 'nobody'}")
    values = {"ULST": [user_data(other) for other in found]} if found else {}
    return session.build("Blaze::UserDataResponse", values)


def _prefix_of(session, request) -> list:
    prefix = value_of(request, "PREF", "")
    if not prefix:
        return []
    return [other for other in _players(session)
            if other.state.persona.name.lower().startswith(prefix.lower())]


def _named_in(session, request) -> list:
    names = [str(name) for name in _entries(value_of(request, "PLST"))]
    return [other for other in _players(session)
            if any(_same_name(name, other.state.persona.name)
                   for name in names)]


def geo_location(session):
    """Where this user is, as far as the server claims to know."""
    values = {
        "CNTY": session.state.account.country,
        "CTY": "",
        "ID": session.state.blaze_id,
        "ISP": "",
        "LAT": 0.0,
        "LON": 0.0,
        "OPT": session.geo_opt_in,
        "OVER": bool(session.geo_override),
        "ST": "",
        "TZ": "",
    }
    values.update(session.geo_override)
    return session.build("Blaze::GeoLocationData", values)


@dispatcher.on(USERS, 0x01)
def validate_session_key(session, request):
    """Check a session key against the one handed out at login."""
    good = value_of(request, "SKEY", "") == session.state.session_key
    print(f"  validateSessionKey {'ok' if good else 'mismatch'}")
    return None


@dispatcher.on(USERS, 0x03)
def fetch_extended_data(session, request):
    found = _session_with(session, value_of(request, "BUID", 0))
    return _extended_data(found) if found is not None else None


@dispatcher.on(USERS, 0x05)
def update_extended_data_attribute(session, request):
    """Set or clear one DMAP entry, keyed by component and key."""
    if request is None:
        return None
    key = (value_of(request, "COMP", 0) << 16) | value_of(request, "KEY", 0)
    if value_of(request, "OPER", False):
        session.data_map.pop(key, None)
    else:
        session.data_map[key] = value_of(request, "VALU", 0)
    notify_extended_data(session)
    return None


@dispatcher.on(USERS, 0x08)
def update_hardware_flags(session, request):
    """Record the client's hardware flags.

    EA answered with an empty reply and no push in every recording,
    so the flags only reappear in the next extended data update.
    """
    session.state.hardware_flags = value_of(request, "HWFG", 0)
    return None


@dispatcher.on(USERS, 0x0C)
def lookup_user(session, request):
    """One user by any identifier they carry."""
    found = _find_any(session, request)
    return user_data(found) if found is not None else None


def _looked_up(session, request) -> list:
    """The live players a lookup request names."""
    kind = value_of(request, "LTYP", BLAZE_ID)
    found = []
    for ident in _entries(value_of(request, "ULST")):
        other = _find(session, ident, kind)
        if other is None or other in found:
            continue
        found.append(other)
    return found


@dispatcher.on(USERS, 0x0D)
def lookup_users(session, request):
    kind = value_of(request, "LTYP", BLAZE_ID)
    return _users(session, _looked_up(session, request),
                  f"lookupUsers type={kind}")


@dispatcher.on(USERS, 0x0E)
def lookup_users_by_prefix(session, request):
    return _users(session, _prefix_of(session, request),
                  "lookupUsersByPrefix")


@dispatcher.on(USERS, 0x0F)
def lookup_users_identification(session, request):
    """Identities only, for users named in the request."""
    found = _looked_up(session, request)
    values = {"ULST": [user_identification(other) for other in found]} \
        if found else {}
    return session.build("Blaze::LookupUsersResponse", values)


@dispatcher.on(USERS, 0x17)
def lookup_user_geo_ip_data(session, request):
    found = _session_with(session, value_of(request, "BID", 0))
    return geo_location(found) if found is not None else None


@dispatcher.on(USERS, 0x18)
def override_user_geo_ip_data(session, request):
    """Replace the claimed location with the one the client gives."""
    if request is None:
        return None
    session.geo_override = {tag: request.get(tag) for tag in GEO_FIELDS
                            if tag in request}
    return None


@dispatcher.on(USERS, 0x19)
def update_user_session_client_data(session, request):
    """Opaque title data for the session, which Blaze only relays."""
    print(f"  updateUserSessionClientData "
          f"{'with' if request is not None else 'without'} data")
    return None


@dispatcher.on(USERS, 0x1A)
def set_user_info_attribute(session, request):
    """Set user info attribute bits, under the mask given."""
    if request is None:
        return None
    bits = value_of(request, "ATTV", 0)
    mask = value_of(request, "MASK", 0)
    held = session.user_info_attribute
    session.user_info_attribute = ((held & ~mask) | (bits & mask)
                                   if mask else bits)
    notify_extended_data(session)
    return None


@dispatcher.on(USERS, 0x1B)
def reset_user_geo_ip_data(session, request):
    session.geo_override = {}
    return None


@dispatcher.on(USERS, 0x20)
def lookup_user_session_id(session, request):
    found = _session_with(session, value_of(request, "UID", 0))
    values = {"SID": [found.user_session_id]} if found is not None else {}
    return session.build("Blaze::LookupUserSessionIdResponse", values)


@dispatcher.on(USERS, 0x21)
def fetch_last_locale_used_and_auth_error(session, request):
    return session.build("Blaze::FetchLastLocaleUsedAndAuthErrorResponse", {
        "LAHE": "",
        "LLUD": session.state.account.locale,
    })


@dispatcher.on(USERS, 0x22)
def fetch_user_first_last_auth_time(session, request):
    """Login times. The server keeps no history, only this session."""
    when = session.logged_in_at or _now()
    return session.build("Blaze::FetchUserFirstLastAuthTimeResponse",
                         {"UFAT": when, "ULAT": when})


@dispatcher.on(USERS, 0x25)
def set_user_geo_opt_in(session, request):
    session.geo_opt_in = bool(value_of(request, "OPT", True))
    return None


@dispatcher.on(USERS, 0x29)
def enable_user_audit_logging(session, request):
    users = list(_entries(value_of(request, "ULST")))
    print(f"  audit logging on for {users}")
    return None


@dispatcher.on(USERS, 0x2A)
def disable_user_audit_logging(session, request):
    users = list(_entries(value_of(request, "ULST")))
    print(f"  audit logging off for {users}")
    return None


@dispatcher.on(USERS, 0x2D)
def get_unique_device_id(session, request):
    """The device id the client reported in postAuth."""
    return session.build("Blaze::GetUniqueDeviceIdResponse",
                         {"UDID": session.device_id})


@dispatcher.on(USERS, 0x2F)
def lookup_users_by_prefix_multi_namespace(session, request):
    return _users(session, _prefix_of(session, request),
                  "lookupUsersByPrefixMultiNamespace")


@dispatcher.on(USERS, 0x30)
def lookup_users_by_persona_name_multi_namespace(session, request):
    wanted = value_of(request, "PREF", "")
    found = [other for other in _players(session)
             if _same_name(wanted, other.state.persona.name)]
    return _users(session, found, "lookupUsersByPersonaNameMultiNamespace")


@dispatcher.on(USERS, 0x31)
def lookup_users_by_persona_names_multi_namespace(session, request):
    return _users(session, _named_in(session, request),
                  "lookupUsersByPersonaNamesMultiNamespace")


@dispatcher.on(USERS, 0x32)
def lookup_users_by_persona_names(session, request):
    return _users(session, _named_in(session, request),
                  "lookupUsersByPersonaNames")


@dispatcher.on(USERS, 0x36)
def force_own_session_logout(session, request):
    """Log out a session of this user named by its key."""
    if value_of(request, "KEY", "") != session.state.session_key:
        return None
    session.state.connected = False
    session.notify(USERS, USER_LOGOUT, session.build(
        "Blaze::UserSessionLogoutInfo", {
            "BID": session.state.blaze_id,
            "FLRS": FORCED_LOGOUT_INVALID,
            "USTP": USER_SESSION_NORMAL,
        }))
    return None


@dispatcher.on(USERS, 0x37)
def update_local_user_group(session, request):
    """Group the local users of this connection.

    There is one local user, so the group is its connection group.
    """
    indices = [int(index) for index in _entries(value_of(request, "CUIL"))]
    return session.build("Blaze::UpdateLocalUserGroupResponse", {
        "CUIL": indices,
        "UGID": _conn_group_id(session),
    })


@dispatcher.on(USERS, 0x3A)
def get_qos_ping_sites(session, request):
    """The ping sites, the same ones preAuth hands out."""
    sites = {site.name: {"PSA": site.address, "PSP": site.port}
             for site in session.world.ping_sites}
    return session.build("Blaze::QosPingSitesResponse", {
        "CNFG": 0,
        "LTPS": sites,
        "QPR": qos_config(session)["QCNF"]["QPR"],
    })


@dispatcher.on(USERS, 0x3C)
def set_user_cross_platform_opt_in(session, request):
    """Record the crossplay choice, published as XPLT."""
    career = session.state.career
    wanted = bool(value_of(request, "OPT", career.cross_play))
    if wanted != career.cross_play:
        career.cross_play = wanted
        career.touch()
        notify_extended_data(session)
    return None


@dispatcher.on(USERS, 0x3D)
def lookup_users_cross_platform(session, request):
    kind = value_of(request, "LTYP", NUCLEUS_ACCOUNT_ID)
    found = []
    for info in _entries(value_of(request, "PIL")):
        for other in _players(session):
            if _platform_matches(other, info, kind) and other not in found:
                found.append(other)
    return _users(session, found, f"lookupUsersCrossPlatform type={kind}")


@dispatcher.on(USERS, 0x3E)
def get_device_locality(session, request):
    return session.build("Blaze::GetDeviceLocalityResponse",
                         {"DVLO": DEVICE_LOCAL})
