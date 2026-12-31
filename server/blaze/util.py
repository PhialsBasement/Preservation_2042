"""Util: configuration, settings and housekeeping.

fetchClientConfig, ping, preAuth, postAuth and getTelemetryServer are
answered in handlers.py, where the boot path lives. The rest of Util
is here. User settings are kept on the world per player, so they
outlive a connection for as long as the server runs.
"""
from .commands import Component
from .session import dispatcher, value_of
from .gamemanager import _entries
from .handlers import fetch_client_config, qos_config, ticker_server

UTIL = Component.UTIL
# Blaze::Util::FilterResult
FILTER_RESULT_PASSED = 0
CLIENT_DATA = ("CTRY", "IITO", "LANG", "SVCN", "TYPE")
CLIENT_METRICS = ("UBFL", "UDEV", "UFLG", "ULRC", "UNAT", "USTA")


def _settings(session, request) -> dict:
    """The settings store for the player a request names."""
    owner = value_of(request, "UID", 0) or session.state.blaze_id
    return session.world.user_settings.setdefault(owner, {})


def _fields(request, tags) -> dict:
    if request is None:
        return {}
    return {tag: request.get(tag) for tag in tags if tag in request}


@dispatcher.on(UTIL, 0x03)
def set_client_data(session, request):
    session.client_data = _fields(request, CLIENT_DATA)
    return None


@dispatcher.on(UTIL, 0x04)
def localize_strings(session, request):
    """Localized strings. The server holds no string table, so each
    id stands for itself and the client falls back to its own."""
    ids = [str(item) for item in _entries(value_of(request, "LSID"))]
    return session.build("Blaze::Util::LocalizeStringsResponse",
                         {"SMAP": {item: item for item in ids}})


@dispatcher.on(UTIL, 0x06)
def get_ticker_server(session, request):
    return ticker_server(session)


@dispatcher.on(UTIL, 0x0A)
def user_settings_load(session, request):
    key = value_of(request, "KEY", "")
    data = _settings(session, request).get(key, "")
    return session.build("Blaze::Util::UserSettingsResponse",
                         {"DATA": data, "KEY": key})


@dispatcher.on(UTIL, 0x0B)
def user_settings_save(session, request):
    key = value_of(request, "KEY", "")
    _settings(session, request)[key] = value_of(request, "DATA", "")
    return None


@dispatcher.on(UTIL, 0x0C)
def user_settings_load_all(session, request):
    return session.build("Blaze::Util::UserSettingsLoadAllResponse",
                         {"SMAP": dict(_settings(session, request))})


@dispatcher.on(UTIL, 0x0E)
def delete_user_settings(session, request):
    _settings(session, request).pop(value_of(request, "KEY", ""), None)
    return None


@dispatcher.on(UTIL, 0x0F)
def user_settings_load_multiple(session, request):
    held = _settings(session, request)
    keys = [str(key) for key in _entries(value_of(request, "KEYS"))]
    return session.build("Blaze::Util::UserSettingsLoadMultipleResponse",
                         {"SMAP": {key: held[key] for key in keys
                                   if key in held}})


@dispatcher.on(UTIL, 0x14)
def filter_for_profanity(session, request):
    """Pass every string unchanged: this server keeps no word list."""
    texts = [value_of(entry, "UTXT", "")
             for entry in _entries(value_of(request, "UTXT"))]
    return session.build("Blaze::Util::FilterUserTextResponse", {
        "TLST": [{"DIRT": FILTER_RESULT_PASSED, "UTXT": text}
                 for text in texts],
    })


@dispatcher.on(UTIL, 0x15)
def fetch_qos_config(session, request):
    """The QoS config, the same one preAuth hands out."""
    return session.build("Blaze::QosConfigInfo", qos_config(session))


@dispatcher.on(UTIL, 0x16)
def set_client_metrics(session, request):
    session.client_metrics = _fields(request, CLIENT_METRICS)
    return None


@dispatcher.on(UTIL, 0x17)
def set_connection_state(session, request):
    session.connection_active = bool(value_of(request, "ACTV", True))
    return None


@dispatcher.on(UTIL, 0x19)
def get_user_options(session, request):
    return session.build("Blaze::Util::UserOptions", {
        "TMOP": session.state.telemetry_opt,
        "UID": value_of(request, "UID", 0) or session.state.blaze_id,
    })


@dispatcher.on(UTIL, 0x1A)
def set_user_options(session, request):
    state = session.state
    state.telemetry_opt = value_of(request, "TMOP", state.telemetry_opt)
    return None


@dispatcher.on(UTIL, 0x1B)
def suspend_user_ping(session, request):
    """Stop expecting pings for a while, in microseconds."""
    session.ping_suspended_for = value_of(request, "TVAL", 0)
    return None


@dispatcher.on(UTIL, 0x1C)
def set_client_state(session, request):
    """Record whether the client is at the menu or in a match."""
    session.client_state = (value_of(request, "MODE", 0),
                            value_of(request, "STAT", 0))
    print(f"  setClientState {session.state.persona.name}: "
          f"mode={session.client_state[0]} status={session.client_state[1]}")
    # MODE 1 is the menu. a client that reports the menu while it
    # holds a seat is not inside the server: the seat goes back
    if session.client_state[0] == MODE_MENU:
        from .gamemanager import back_in_menu
        back_in_menu(session)
    return None


MODE_MENU = 1


@dispatcher.on(UTIL, 0x1D)
def set_client_user_metrics(session, request):
    """Speech to text metrics, which the server only logs."""
    events = value_of(request, "SECO", 0) + value_of(request, "TECO", 0)
    print(f"  setClientUserMetrics {events} event(s)")
    return None


@dispatcher.on(UTIL, 0x1E)
def fetch_client_config_authenticated(session, request):
    return fetch_client_config(session, request)
