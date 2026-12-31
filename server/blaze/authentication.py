"""Authentication: logging in, the account, entitlements and legal text.

login lives in handlers.py with the boot path. trustedLogin and
expressLogin are the same session starting another way, so they share
it; guestLogin starts it too but answers with a bare SessionInfo, the
reply type its RPC job allocates.

Entitlements are the career's licences, the same ones the gRPC
licence service reports, so granting one here shows up there.
"""
import time

from .. import legal
from .commands import Component
from .session import dispatcher, value_of
from .handlers import _now, _queue_login_notifications, _session_key, login

AUTH = Component.AUTHENTICATION
USERS = Component.USER_SESSIONS
USER_LOGOUT = 0x09
A = "Blaze::Authentication::"

# Blaze::Nucleus codes
ACCOUNT_ACTIVE = 1
EMAIL_VERIFIED = 2
PERSONA_ACTIVE = 2
REASON_NONE = 1
ENTITLEMENT_ACTIVE = 1
ENTITLEMENT_DISABLED = 2
ENTITLEMENT_DELETED = 4
ONLINE_ACCESS = 1
FORCED_LOGOUT_INVALID = 0
USER_SESSION_NORMAL = 0

LEGAL_VERSION = "1"


def _date(seconds: int) -> str:
    if not seconds:
        return ""
    return time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(seconds))


def _start(session):
    """Begin the session, as every login does."""
    _session_key(session)
    session.state.connected = True
    session.logged_in_at = _now()
    _queue_login_notifications(session)


def persona_info(session):
    persona = session.state.persona
    return session.build(A + "PersonaInfo", {
        "DSNM": persona.name,
        "DTCR": "",
        "LADT": session.logged_in_at,
        "NSNM": persona.namespace,
        "PID": persona.persona_id,
        "STAS": PERSONA_ACTIVE,
        "STRC": REASON_NONE,
    })


def entitlement(session, index: int, licence) -> dict:
    """A licence as a Blaze entitlement. Its id is its position."""
    return {
        "DEVI": "",
        "GDAY": "",
        "GNAM": "",
        "ID": index + 1,
        "ISCO": False,
        "PID": session.state.persona.persona_id,
        "PJID": "",
        "PRCA": 0,
        "PRID": licence.name,
        "STAT": ENTITLEMENT_ACTIVE,
        "STRC": REASON_NONE,
        "TAG": licence.name,
        "TDAY": _date(licence.expires_at),
        "TYPE": ONLINE_ACCESS,
        "UCNT": 0,
        "VER": 0,
    }


def _entitlements(session, request):
    tag = value_of(request, "ETAG", "")
    licences = session.state.career.licenses
    return session.build(A + "Entitlements", {
        "NLST": [entitlement(session, index, licence)
                 for index, licence in enumerate(licences)
                 if not tag or licence.name == tag],
    })


SERVER_PERSONA_BASE = 1_000_000_000_000


@dispatcher.on(AUTH, 0x0B)
def trusted_login(session, request):
    """A dedicated server logging in with an access token.

    The request carries the token, an id and its type. The token is
    not checked: this is a private server and the caller is ours.
    The session becomes the server's own identity, so it never
    collides with a player.
    """
    world = session.world
    name = value_of(request, "ID", "") or "kin-server-blaze"
    if world is not None:
        world.next_server_index += 1
        index = world.next_server_index
    else:
        index = 1
    persona = session.state.persona
    persona.name = f"{name}-{index}" if index > 1 else name
    persona.persona_id = SERVER_PERSONA_BASE + index
    session.is_server = True
    session.state.is_server = True
    # a server is no player, so its seat goes back to the pool
    # rather than pushing every later player along by one
    directory = getattr(world, "players", None)
    if directory and session.slot >= 0:
        directory.release(session.slot, session)
        session.slot = -1
    # Blaze hands a session its connection group at login. EA's
    # dedicated host carried a session number here, distinct from
    # every persona, and the same value then names the host in every
    # game it creates or is reset into
    session.connection_group = session.user_session_id
    print(f"  trustedLogin: dedicated server {persona.name!r} "
          f"persona {persona.persona_id} clientType="
          f"{value_of(request, 'CTYP', '?')}")
    return login(session, request)


@dispatcher.on(AUTH, 0x3C)
def express_login(session, request):
    return login(session, request)


@dispatcher.on(AUTH, 0x122)
def guest_login(session, request):
    _start(session)
    state = session.state
    return session.build("Blaze::SessionInfo", {
        "BUID": state.blaze_id,
        "DSNM": state.persona.name,
        "KEY": state.session_key,
        "UID": state.account.nucleus_id,
    })


@dispatcher.on(AUTH, 0x1E)
def get_account(session, request):
    account = session.state.account
    return session.build(A + "AccountInfo", {
        "AMU": False,
        "ASRC": "",
        "CO": account.country,
        "DTCR": "",
        "GOPT": 0,
        "LATH": "",
        "LN": account.locale[:2],
        "LOC": account.locale,
        "RC": REASON_NONE,
        "STAS": ACCOUNT_ACTIVE,
        "STAT": EMAIL_VERIFIED,
        "TPOT": 0,
        "UDU": False,
        "UID": account.nucleus_id,
    })


@dispatcher.on(AUTH, 0x1D)
def list_user_entitlements2(session, request):
    return _entitlements(session, request)


@dispatcher.on(AUTH, 0x20)
def list_entitlements(session, request):
    return _entitlements(session, request)


@dispatcher.on(AUTH, 0x30)
def list_persona_entitlements2(session, request):
    return _entitlements(session, request)


@dispatcher.on(AUTH, 0x1F)
def grant_entitlement(session, request):
    tag = value_of(request, "TAG", "")
    if tag:
        session.state.career.grant(tag)
    return None


@dispatcher.on(AUTH, 0x27)
def grant_entitlement2(session, request):
    career = session.state.career
    tag = value_of(request, "TAG", "")
    if not tag:
        return session.build(A + "GrantEntitlement2Response",
                             {"ISGR": False})
    licence = career.grant(tag)
    index = career.licenses.index(licence)
    return session.build(A + "GrantEntitlement2Response", {
        "ENTI": entitlement(session, index, licence),
        "ISGR": True,
    })


@dispatcher.on(AUTH, 0x2B)
def modify_entitlement2(session, request):
    """Disabling or deleting an entitlement takes the licence away."""
    licences = session.state.career.licenses
    index = value_of(request, "EID", 0) - 1
    status = value_of(request, "STAT", ENTITLEMENT_ACTIVE)
    if 0 <= index < len(licences) and status in (ENTITLEMENT_DISABLED,
                                                ENTITLEMENT_DELETED):
        print(f"  entitlement {licences[index].name} removed")
        del licences[index]
        session.state.career.touch()
    return None


@dispatcher.on(AUTH, 0x22)
def get_use_count(session, request):
    """No licence here is consumable, so none has uses."""
    return session.build(A + "UseCount", {"UCNT": 0})


@dispatcher.on(AUTH, 0x23)
def decrement_use_count(session, request):
    return session.build(A + "DecrementUseCount",
                         {"UCTC": 0, "UCTR": 0})


@dispatcher.on(AUTH, 0x34)
def get_opt_in(session, request):
    name = value_of(request, "NAME", "")
    return session.build(A + "OptInValue",
                         {"VALU": session.state.opt_ins.get(name, False)})


@dispatcher.on(AUTH, 0x35)
def enable_opt_in(session, request):
    session.state.opt_ins[value_of(request, "NAME", "")] = True
    return None


@dispatcher.on(AUTH, 0x36)
def disable_opt_in(session, request):
    session.state.opt_ins[value_of(request, "NAME", "")] = False
    return None


@dispatcher.on(AUTH, 0x46)
def logout(session, request):
    """End the session. EA follows logout with UserUnauthenticated."""
    state = session.state
    state.connected = False
    session.notify(USERS, USER_LOGOUT, session.build(
        "Blaze::UserSessionLogoutInfo", {
            "BID": state.blaze_id,
            "FLRS": FORCED_LOGOUT_INVALID,
            "USTP": USER_SESSION_NORMAL,
        }))
    return None


@dispatcher.on(AUTH, 0x5A)
def get_persona(session, request):
    return session.build(A + "GetPersonaResponse", {
        "PINF": persona_info(session),
        "UID": session.state.account.nucleus_id,
    })


@dispatcher.on(AUTH, 0x64)
def list_personas(session, request):
    persona = session.state.persona
    return session.build(A + "ListPersonasResponse", {
        "PINF": [{
            "DSNM": persona.name,
            "LAST": session.logged_in_at,
            "PID": persona.persona_id,
            "STAS": PERSONA_ACTIVE,
            "XREF": 0,
        }],
    })


@dispatcher.on(AUTH, 0xE6)
def create_wal_user_session(session, request):
    """A web access layer session, which this server does not run."""
    print("  createWalUserSession")
    return None


@dispatcher.on(AUTH, 0xF2)
def get_email_opt_in_settings(session, request):
    """Nobody here will email the player, so both answers are no."""
    return session.build(A + "GetEmailOptInSettingsResponse",
                         {"EAMC": 0, "PMC": 0})


def _legal_document(session, request, name):
    wanted = value_of(request, "FTCH", True)
    text = legal.document(name)
    return session.build(A + "GetLegalDocContentResponse", {
        "LDVC": LEGAL_VERSION,
        "TCOL": len(text.encode("utf-8")),
        "TCOT": text if wanted else "",
    })


@dispatcher.on(AUTH, 0x2F)
def get_privacy_policy_content(session, request):
    return _legal_document(session, request, legal.PRIVACY)


@dispatcher.on(AUTH, 0xF6)
def get_terms_of_service_content(session, request):
    return _legal_document(session, request, legal.TERMS)


@dispatcher.on(AUTH, 0x104)
def get_origin_persona(session, request):
    """The persona named by id or by name, when it is this one."""
    persona = session.state.persona
    named = getattr(value_of(request, "UIOP"), "value", None)
    if named == persona.persona_id or (
            isinstance(named, str) and named.lower() == persona.name.lower()):
        return persona_info(session)
    return session.build(A + "PersonaInfo", {})


@dispatcher.on(AUTH, 0x136)
def update_access_token(session, request):
    token = value_of(request, "TOKN", "")
    if token:
        session.state.access_token = token
    return session.build(A + "UpdateAccessTokenResponse",
                         {"TKUP": bool(token)})
