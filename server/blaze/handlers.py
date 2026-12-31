"""Blaze handlers for the boot path.

Every reply is built from the session's domain state through the
schema. Nothing here copies captured bytes: change the persona name
on the model and the login reply changes with it.

Optional members are simply omitted. TDF is tag keyed, so a message
carries only the fields the server chooses to send.
"""
import secrets
import time
import uuid

from .. import title as titles
from .. import tokens
from .commands import Component
from .session import dispatcher, value_of

UTIL = Component.UTIL
AUTH = Component.AUTHENTICATION
USERS = Component.USER_SESSIONS

SUPPORTED_COMPONENTS = [int(component) for component in Component]

CLIENT_CONFIG = {
    "connIdleTimeout": "90s",
    "pingPeriod": "20s",
    "voipHeadsetUpdateRate": "1000",
    "xlspConnectionIdleTimeout": "300",
}


def _now() -> int:
    return int(time.time())


def _session_key(session) -> str:
    if not session.state.session_key:
        session.state.session_key = uuid.uuid4().hex
    return session.state.session_key


@dispatcher.on(UTIL, 0x02)
def ping(session, request):
    return session.build("Blaze::Util::PingResponse", {"STIM": _now()})


@dispatcher.on(UTIL, 0x01)
def fetch_client_config(session, request):
    cfid = request.get("CFID") if request else None
    conf = titles.current().configs().get(cfid, {})
    return session.build("Blaze::Util::FetchConfigResponse", {"CONF": conf})


@dispatcher.on(UTIL, 0x07)
def pre_auth(session, request):
    values = dict(titles.current().preauth())
    return session.builder.build("Blaze::Util::PreAuthResponse", values)


def qos_config(session) -> dict:
    """The QoS settings preAuth hands out, for the later queries."""
    return titles.current().preauth()["QOSS"]


def _platform_info(session):
    account = session.state.account
    persona = session.state.persona
    ea_ids = session.build("Blaze::EaIdentifiers", {
        "NAME": persona.name,
        "NID": account.nucleus_id,
        "PCID": persona.persona_id,
    })
    return session.build("Blaze::PlatformInfo", {
        "EAID": ea_ids,
        "EXID": external_identifiers(session, steam_id(session)),
        "PLAT": persona.platform,
    })


def steam_id(session) -> int:
    """This player's Steam id, when their account is a Steam one."""
    account = session.state.account
    held = account.platform_account_id
    if account.platform_name.upper() == "STEAM" and held.isdigit():
        return int(held)
    return 0


def external_identifiers(session, steam: int = 0):
    """First party ids. Glacier carries the Steam id and drops SAID."""
    values = {"PSID": 0, "SAID": 0, "STID": 0, "SWID": "", "XBID": 0}
    if titles.current() is titles.GLACIER:
        del values["SAID"]
        values["STID"] = steam
    return session.build("Blaze::ExternalIdentifiers", values)


# connection group object id assigned to this session
CONN_GROUP = ("Blaze::UserSessions", 30722, 2)


def _conn_group_id(session) -> tuple:
    group = session.connection_group or session.state.persona.persona_id
    return (30722, 2, group)


@dispatcher.on(AUTH, 0x0A)
def login(session, request):
    state = session.state
    _session_key(session)
    state.connected = True
    session.logged_in_at = _now()
    _adopt_identity(session, request)
    _load_career(session)
    _queue_login_notifications(session)
    info = _user_login_info(session)
    values = {
        "ANON": False,
        "SESS": info,
        "SPAM": True,
        "UNDR": False,
    }
    title = titles.current()
    if title.login_queue:
        values["LQSZ"] = _empty_login_queue(session)
        values["LQTK"] = 0
    if title.session_key_in_metadata:
        session.reply_metadata = session.encoder.encode(session.build(
            "Blaze::Fire2Metadata", {"CNTX": 0, "ERRC": 0,
                                     "SKEY": _session_key(session)}))
    return session.build("Blaze::Authentication::LoginResponse", values)


def _empty_login_queue(session):
    """No queue: EA's reply when a login goes straight through."""
    return session.build("Blaze::Authentication::LoginQueueInfo", {
        "LQAR": 0, "LQPS": 0, "LQRA": 20_000_000, "LQRT": 0,
        "LQSZ": 0, "OQPS": 0, "OQSZ": 0,
    })


NAMED_LOGIN = "bf2042-player:"


def _named_login(code: str) -> tuple:
    """A login that names its player, as (name, code).

    The retail client carries a one time code and nothing else, so
    a name here comes from a second client that knows who it is.
    """
    if not code.startswith(NAMED_LOGIN):
        return "", code
    parts = code[len(NAMED_LOGIN):].split(":", 1)
    return parts[0].strip(), (parts[1] if len(parts) > 1 else "")


def _already_here(session, name: str) -> bool:
    """Is a player of this name logged in on another connection?"""
    world = session.world
    for other in (world.sessions if world is not None else []):
        if other is session or getattr(other, "is_server", False):
            continue
        if not other.state.connected:
            continue
        if other.state.persona.name.lower() == name.lower():
            return True
    return False


def _account_of(request) -> tuple:
    """The account a login names, as (key, display name).

    A login can carry its platform account: the Steam id in AIDS,
    the external id, or the EA ids. The retail client leaves all of
    them empty and sends only a one time code, so this is what a
    client that knows who it is fills in.
    """
    if request is None:
        return "", ""
    platform = value_of(request, "AIDS")
    ea_ids = value_of(platform, "EAID") if platform is not None else None
    external = value_of(platform, "EXID") if platform is not None else None
    steam = value_of(external, "STID", 0) if external is not None else 0
    nucleus = value_of(ea_ids, "NID", 0) if ea_ids is not None else 0
    persona = value_of(ea_ids, "PCID", 0) if ea_ids is not None else 0
    name = value_of(ea_ids, "NAME", "") if ea_ids is not None else ""
    key = steam or value_of(request, "EXTI", 0) or nucleus or persona
    if key:
        return str(key), name
    # Glacier's platform fields are just as empty, but its login
    # carries the EA access token, and that names the account
    found, given, _platform = tokens.account_of(value_of(request, "TOKN", ""))
    return found, name or given


def _seat_owner(players, slot: int) -> tuple:
    """The account that used this seat most recently, as (key, entry).

    Several accounts can carry the same seat over a session's life,
    so the newest wins rather than whichever sorts first.
    """
    best_key, best = "", None
    for key, entry in (players.accounts.items() if players else ()):
        if entry.get("slot") != slot:
            continue
        if best is None or entry.get("last_seen", 0) > best.get("last_seen", 0):
            best_key, best = key, entry
    return best_key, (best or {})


def _adopt_account(session, players, key: str, name: str, why: str):
    """Take the persona and ids the named account owns."""
    entry = players.bind(key, "", session.slot, name) if players else {}
    persona = session.state.persona
    persona.name = entry.get("name") or name or persona.name
    persona.persona_id = entry.get("persona_id") or persona.persona_id
    account = session.state.account
    account.nucleus_id = entry.get("nucleus_id") or account.nucleus_id
    print(f"  login: account {key} is {persona.name!r} persona "
          f"{persona.persona_id} ({why})")


def _adopt_named(session, players, name: str):
    """Identity from the name the login carried.

    Two connections cannot be one player: the second is refused
    rather than handed the first one's live career.
    """
    if _already_here(session, name):
        raise ConnectionError(f"{name} is already logged in")
    entry = players.bind(f"name:{name.lower()}", "", session.slot,
                         name) if players is not None else {}
    session.identity_named = True
    persona = session.state.persona
    persona.name = entry.get("name") or name
    persona.persona_id = entry.get("persona_id") or persona.persona_id
    account = session.state.account
    account.nucleus_id = entry.get("nucleus_id") or account.nucleus_id
    print(f"  login: {persona.name!r} persona {persona.persona_id} "
          f"by name")


def _adopt_identity(session, request):
    """Take the login's auth code, and any name already stored.

    The code is the only identity a retail Blaze login carries. It
    is kept so the gRPC auth call that follows can be matched to
    this connection and name the platform account behind it.
    """
    raw = value_of(request, "AUTH", "") if request is not None else ""
    name, code = _named_login(raw)
    # Glacier sends its EA token instead, and the same token to
    # viaJWT, so it joins the two connections as a code does
    token = value_of(request, "TOKN", "")
    code = code or token
    if token:
        _take_platform_account(session, token)
    if code:
        session.auth_code = code
    players = getattr(session.world, "players", None)
    if session.is_server:
        return
    if name:
        _adopt_named(session, players, name)
        return
    if players is None:
        return
    # the name this client announced for its launch, which is how
    # two clients on one machine are two different players
    claimed, tunnel, role = session.world.take_name(session.peer[0]) \
        if session.world is not None else ("", 0, "")
    if tunnel:
        session.tunnel_port = tunnel
    if role == "server":
        # the copy's menu client: it logs in, and it stays out of
        # matchmaking so it never takes a seat meant for a player
        session.server_client = True
    if claimed:
        _adopt_named(session, players, claimed)
        return
    # the identity the client presents, when it presents one
    key, given = _account_of(request)
    if key:
        _adopt_account(session, players, key, given, "named by the client")
        session.identity_named = True
        return
    # nothing named: the account that last used this seat, which the
    # gateway auth call records. an account decides this, never the
    # order rows happen to sit in the file
    key, entry = _seat_owner(players, session.slot)
    if key:
        _adopt_account(session, players, key, entry.get("name", ""),
                       f"last on seat {session.slot}")


def _take_platform_account(session, token: str):
    """The platform account an EA token names, onto the session."""
    key, _name, platform = tokens.account_of(token)
    account = session.state.account
    if platform:
        account.platform_name = platform
    if key:
        account.platform_account_id = key


def _load_career(session):
    """Serve back the progression this persona already earned.

    A connection starts with a new career because who the client
    is only becomes known at login, so this is the first moment
    the stored one can be found. A dedicated server has no career
    worth keeping, and the recorded career is a control that must
    reproduce EA's bytes, so neither is stored or loaded over.
    """
    world = session.world
    store = getattr(world, "careers", None) if world is not None else None
    if store is None or session.is_server:
        return
    stored = store.load(session.state.persona.persona_id)
    if stored is None:
        return
    session.state.career = stored
    print(f"  career loaded for {session.state.persona.name}: rank "
          f"{stored.rank}, {len(stored.kits)} kit(s), "
          f"{stored.balance('PREMIUM')} BFC, "
          f"{len(stored.owned_items)} granted item(s)")


def _user_login_info(session):
    state = session.state
    persona = state.persona
    values = {
        "1CON": False,
        "AIDS": _platform_info(session),
        "BUID": state.blaze_id,
        "FRST": False,
        "GEO": True,
        "KEY": _session_key(session),
        "LLOG": _now(),
        "PDTL": session.build("Blaze::Authentication::PersonaDetails", {
            "DSNM": persona.name,
            "LAST": _now(),
            "PID": persona.persona_id,
            "XREF": 0,
        }),
        "UID": state.account.nucleus_id,
    }
    if titles.current().extra_login_fields:
        values["PAAI"] = 0
        values["PDTL"] = session.build(
            "Blaze::Authentication::PersonaDetails", {
                "DSNM": persona.name,
                "LAST": _now(),
                "PID": persona.persona_id,
                # an active persona, the only status a login has
                "STAS": 0,
                "XREF": steam_id(session),
            })
    return session.build("Blaze::Authentication::UserLoginInfo", values)


def _queue_login_notifications(session):
    """Tell the client its own session exists."""
    state = session.state
    persona = state.persona
    account = state.account
    cgid = _conn_group_id(session)

    values = {
        "1CON": False,
        "AIDS": _platform_info(session),
        "ALOC": account.locale_code,
        "BUID": state.blaze_id,
        "CGID": cgid,
        "CNTY": account.country_code,
        "DSNM": persona.name,
        "FRST": False,
        "KEY": _session_key(session),
        "LAST": _now(),
        "LLOG": _now(),
        "NASP": persona.namespace,
        "PID": persona.persona_id,
        "PLAT": persona.platform,
        "UID": account.nucleus_id,
    }
    glacier_fields = titles.current().extra_login_fields
    if glacier_fields:
        values["ANON"] = False
        values["APCS"] = {"SDAT": ""}
        values["PAAI"] = 0
        # a gameplay session, not an anonymous or tool one
        values["USTP"] = 0
        values["XREF"] = 0
    login_info = session.build("Blaze::UserSessionLoginInfo", values)
    session.notify(USERS, 0x08, login_info)

    identification = user_identification(session)
    session.belong_to(cgid)
    added = {
        "DATA": _extended_data(session),
        "USER": identification,
    }
    if glacier_fields:
        added["APCS"] = {"SDAT": ""}
    added = session.build("Blaze::NotifyUserAdded", added)
    session.notify(USERS, 0x02, added)


def user_identification(session):
    """This session's user, as login and every lookup report it."""
    state = session.state
    persona = state.persona
    account = state.account
    return session.build("Blaze::UserIdentification", {
        "AID": account.nucleus_id,
        "AIDS": _platform_info(session),
        "ALOC": account.locale_code,
        "CNTY": account.country_code,
        "EXID": 0,
        "ID": state.blaze_id,
        "ISPP": persona.is_primary,
        "NAME": persona.name,
        "NASP": persona.namespace,
        "ORIG": persona.persona_id,
        "PIDI": account.nucleus_id,
    })


def core_identification(session):
    """The short form of this user that stats and messages carry."""
    persona = session.state.persona
    return session.build("Blaze::CoreIdentification", {
        "AIDS": _platform_info(session),
        "EXID": 0,
        "ID": persona.persona_id,
        "NAME": persona.name,
        "NASP": persona.namespace,
    })


TICKER_HOST = "127.0.0.1"
TICKER_PORT = 8999


def ticker_server(session):
    """Where the ticker lives, for postAuth and getTickerServer."""
    key = ""
    if titles.current() is titles.GLACIER:
        # Glacier's ticker key: who, where, which profile, and the
        # client's rate and buffer settings
        key = (f"{session.state.blaze_id},{TICKER_HOST}:{TICKER_PORT},"
               f"{glacier.QOS_PROFILE},10,50,50,50,50,0,0")
    return session.build("Blaze::Util::GetTickerServerResponse", {
        "ADRS": TICKER_HOST,
        "PORT": TICKER_PORT,
        "SKEY": key,
    })


def glacier_telemetry(session):
    """Where Glacier sends telemetry: this server's own web port.

    Every event is accepted and dropped there, so nothing is
    filtered or switched off by country here.
    """
    account = session.state.account
    base = f"https://{session.world.blaze_host}" if session.world \
        else "https://127.0.0.1"
    return session.build("Blaze::Util::GetTelemetryServerResponse", {
        "ADRS": base,
        "ANON": False,
        "BKEY": b"",
        "CTRY": account.country_code,
        "DISA": "",
        "ECCT": False,
        "EDCT": False,
        "FILT": "",
        "LOC": account.locale_code,
        "MINR": False,
        "NOOK": "",
        "PENV": "prod",
        "PORT": 443,
        "PURL": base,
        "SDLY": 15000,
        "SESS": _session_key(session)[:11],
        "SKEY": _session_key(session),
        "SPCT": 75,
        "STIM": "Default",
        "SVNM": titles.current().telemetry_name,
    })


@dispatcher.on(UTIL, 0x08)
def post_auth(session, request):
    if request is not None:
        session.device_id = request.get("UDID") or ""
    if titles.current() is titles.GLACIER:
        return session.build("Blaze::Util::PostAuthResponse", {
            "TELE": glacier_telemetry(session),
            "TICK": ticker_server(session),
            "UROP": session.build("Blaze::Util::UserOptions", {
                "TMOP": session.state.telemetry_opt,
                "UID": session.state.blaze_id,
            }),
        })
    telemetry = session.build("Blaze::Util::GetTelemetryServerResponse", {
        "ADRS": "127.0.0.1",
        "ANON": False,
        "DISA": "",
        "FILT": "",
        "LOC": session.state.account.locale_code,
        "MINR": False,
        "NOOK": "",
        "PENV": "prod",
        "PORT": 9988,
        "SDLY": 15000,
        "SESS": _session_key(session),
        "SKEY": "",
        "SPCT": 75,
        "STIM": "",
        "SVNM": titles.current().telemetry_name,
    })
    ticker = ticker_server(session)
    options = session.build("Blaze::Util::UserOptions",
                            {"UID": session.state.blaze_id})
    return session.build("Blaze::Util::PostAuthResponse", {
        "TELE": telemetry,
        "TICK": ticker,
        "UROP": options,
    })


@dispatcher.on(UTIL, 0x05)
def get_telemetry_server(session, request):
    if titles.current() is titles.GLACIER:
        return glacier_telemetry(session)
    return session.build("Blaze::Util::GetTelemetryServerResponse", {
        "ADRS": "127.0.0.1",
        "PORT": 9988,
        "SVNM": titles.current().telemetry_name,
    })


@dispatcher.on(USERS, 0x14)
def update_network_info(session, request):
    """Take the client's address, ping times and QoS, then echo them.

    EA answers this by pushing the session's extended data back,
    with the ping map it was just given and the best site picked
    out of it. The client is told about itself here before it is
    told about any game.
    """
    from .gamemanager import _address_from, _entries
    info = request.get("INFO") if request else None
    if info is None:
        return None
    session.address = _address_from(info.get("ADDR"))
    session.ping_sites = dict(_entries(info.get("NLMP")))
    session.qos = info.get("NQOS")
    addr = session.address
    # a client that told us the port it really binds outranks the
    # one it advertises, which is the default every client claims
    if session.tunnel_port:
        if addr.internal_port:
            addr.internal_port = session.tunnel_port
        if addr.external_port:
            addr.external_port = session.tunnel_port
        print(f"  tunnel port for {session.state.persona.name}: "
              f"{session.tunnel_port}")
    who = "server" if session.is_server else session.state.persona.name
    print(f"  network info from {who}: internal {addr.internal_ip}:"
          f"{addr.internal_port} external {addr.external_ip}:"
          f"{addr.external_port} machine {addr.machine_id}")
    notify_extended_data(session)
    return None


def _qos_values(session) -> dict:
    """The QoS block the client reported, or an empty one."""
    reported = session.qos
    if reported is None:
        return {"BWHR": 0, "CNFG": 0, "DBPS": 0,
                "NAHR": 0, "NATT": 0, "UBPS": 0}
    return {tag: reported.get(tag) or 0
            for tag in ("BWHR", "CNFG", "DBPS", "NAHR", "NATT", "UBPS")}


def _known_address(session):
    """The client's address once it has reported one, else nothing.

    EA sends an absent NetworkAddress union here until the client
    reports one in updateNetworkInfo, which is what the caller emits
    when this returns nothing.
    """
    address = session.address
    if address is not None and (address.external_ip or address.internal_ip):
        return address
    return None


def _extended_data(session):
    """Everything Blaze knows about this session."""
    from .gamemanager import _network_address
    account = session.state.account
    values = {
        "BPS": session.best_ping_site(),
        "CTY": "",
        "DMAP": dict(session.data_map),
        "HWFG": session.state.hardware_flags,
        "ISP": "",
        "QDAT": _qos_values(session),
        "TZ": "",
        "UATT": session.user_info_attribute,
        "ULST": list(session.memberships) or [_conn_group_id(session)],
        "XPLT": session.state.career.cross_play,
    }
    if session.ping_sites:
        values["PSM"] = dict(session.ping_sites)
    if titles.current().extra_login_fields:
        # Blaze::ClientType: a gameplay user, or a dedicated server
        values["CTYP"] = 2 if session.is_server else 0
        values["CVAR"] = []
    address = _known_address(session)
    if address is None:
        values["ADDR"] = session.builder.absent_union()
    else:
        values["ADDR"] = _network_address(session, address)
    return session.build("Blaze::UserSessionExtendedData", values)


def notify_extended_data(session):
    """Republish the session's extended data to its owner."""
    session.notify(USERS, 0x01, session.build(
        "Blaze::UserSessionExtendedDataUpdate", {
            "DATA": _extended_data(session),
            "SUBS": True,
            "USID": session.state.blaze_id,
        }))
