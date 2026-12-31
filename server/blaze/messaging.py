"""Blaze messaging: the client talking to its party and its inbox.

At the main menu the client publishes its loadouts to the party as a
message addressed to the party's game object. Every message it sends
expects an id back, and a reply with no id leaves it waiting, which
is where our session used to stop matching a recorded one.

Messages are kept on the world so fetch, get, touch and purge have
something to act on. A fetch delivers each match as NotifyMessage and
answers with the count: the reply says how many, the notifications
carry them. With a party of one there is nobody else to relay a sent
message to, so sending stores it and answers with its id.
"""
import time

from .commands import Component
from .session import dispatcher, value_of
from .gamemanager import _entries, _object_id
from .handlers import core_identification, external_identifiers

MESSAGING = Component.MESSAGING
NOTIFY_MESSAGE = 0x01
MSG = "Blaze::Messaging::"
# a Blaze user object is UserSessions type 1
USER_OBJECT_TYPE = (0x7802, 1)
NO_OBJECT_TYPE = (0, 0)
# Blaze::Messaging::MessageOrder
ORDER_TIME_DESC = 2


def _store(session, request, targets: list, target_type) -> dict:
    """Keep a message, returning what was kept."""
    world = session.world
    persona = session.state.persona
    world.next_message_id += 1
    message = {
        "id": world.next_message_id,
        "source": USER_OBJECT_TYPE + (session.state.blaze_id,),
        # who sent it, so a reader is told the author rather than
        # being handed itself as the sender
        "source_name": persona.name,
        "source_id": persona.persona_id,
        "source_namespace": persona.namespace,
        "source_platform": persona.platform,
        "source_nucleus": session.state.account.nucleus_id,
        "targets": targets,
        "target_type": tuple(target_type or NO_OBJECT_TYPE),
        "type": value_of(request, "TYPE", 0),
        "tag": value_of(request, "TAG", 0),
        "status": value_of(request, "STAT", 0),
        "flags": value_of(request, "FLAG", 0),
        "attributes": {int(key): value for key, value
                       in _entries(value_of(request, "ATTR"))},
        "time": int(time.time()),
    }
    world.messages.append(message)
    return message


def _author(session, message: dict):
    """The player who sent a message, as CoreIdentification."""
    if not message.get("source_name"):
        return core_identification(session)
    ea_ids = session.build("Blaze::EaIdentifiers", {
        "NAME": message["source_name"],
        "NID": message["source_nucleus"],
        "PCID": message["source_id"],
    })
    platform = session.build("Blaze::PlatformInfo", {
        "EAID": ea_ids,
        "EXID": external_identifiers(session),
        "PLAT": message["source_platform"],
    })
    return session.build("Blaze::CoreIdentification", {
        "AIDS": platform,
        "EXID": 0,
        "ID": message["source_id"],
        "NAME": message["source_name"],
        "NASP": message["source_namespace"],
    })


def _recipients(session, message: dict) -> list:
    """The live sessions a message is addressed to.

    A message to a party or a squad reaches its members, one to a
    user reaches that user, and the sender is left out because EA
    relays a message rather than echoing it.
    """
    from .gamemanager import player_sessions, sessions_of
    world = session.world
    kind = tuple(message["target_type"] or NO_OBJECT_TYPE)
    found = []
    for target in message["targets"]:
        if kind == USER_OBJECT_TYPE:
            for other in (world.sessions if world is not None else []):
                if other.state.blaze_id == int(target):
                    found.append(other)
            continue
        game = world.games.get(int(target)) if world is not None else None
        if game is None:
            continue
        for other in sessions_of(world, game) + player_sessions(world, game):
            if other in found:
                continue
            found.append(other)
    return [other for other in found if other is not session]


def server_message(session, message: dict):
    """A kept message, as the client receives one."""
    return session.build(MSG + "ServerMessage", {
        "FLAG": 0,
        "MGID": message["id"],
        "PYLD": {
            "ATTR": dict(message["attributes"]),
            "FLAG": message["flags"],
            "STAT": message["status"],
            "TAG": message["tag"],
            "TIDS": list(message["targets"]),
            "TTYP": message["target_type"],
            "TYPE": message["type"],
        },
        "SRCE": message["source"],
        "TIME": message["time"],
        "USER": _author(session, message),
    })


SERVER_SOURCE_NAME = "SERVER"
# which attribute carries the text. the client's own chat says
# so on the wire, and send_message prints what it sent
DEFAULT_TEXT_ATTRIBUTE = 1


def broadcast(world, text: str, actor: str = "rcon") -> int:
    """Send text to every connected player, from the server itself.

    Shaped like a relayed player message, because that is the only
    message this client is known to display. Says how many were
    told.
    """
    listed = [entry for entry in getattr(world, "sessions", [])
              if getattr(entry, "is_server", False) is False]
    attribute = int(getattr(world, "say_attribute", 0)
                    or DEFAULT_TEXT_ATTRIBUTE)
    told = 0
    for other in listed:
        world.next_message_id += 1
        message = {
            "id": world.next_message_id,
            "source": USER_OBJECT_TYPE + (0,),
            "source_name": SERVER_SOURCE_NAME,
            "source_id": 0,
            "source_namespace": "",
            "source_platform": 0,
            "source_nucleus": 0,
            "targets": [other.state.blaze_id],
            "target_type": USER_OBJECT_TYPE,
            "type": 0,
            "tag": 0,
            "status": 0,
            "flags": 0,
            "attributes": {attribute: text},
            "time": int(time.time()),
        }
        world.messages.append(message)
        other.notify(MESSAGING, NOTIFY_MESSAGE, server_message(other, message))
        told += 1
    return told


def _matching(session, request) -> list:
    """Kept messages a fetch, get, touch or purge request selects."""
    wanted = value_of(request, "MGID", 0)
    kind = value_of(request, "TYPE", 0)
    kinds = [int(item) for item in _entries(value_of(request, "TYPL"))]
    source = _object_id(value_of(request, "SRCE"))
    target = _object_id(value_of(request, "TARG"))
    mask = value_of(request, "SMSK", 0)
    status = value_of(request, "STAT", 0)
    found = []
    for message in session.world.messages:
        if wanted and message["id"] != wanted:
            continue
        if kind and message["type"] != kind:
            continue
        if kinds and message["type"] not in kinds:
            continue
        if source and message["source"][2] != source:
            continue
        if target and target not in message["targets"]:
            continue
        if mask and (message["status"] & mask) != (status & mask):
            continue
        found.append(message)
    if value_of(request, "SORT", 0) == ORDER_TIME_DESC:
        found.reverse()
    size = value_of(request, "PSIZ", 0)
    if size:
        start = value_of(request, "PIDX", 0) * size
        found = found[start:start + size]
    return found


@dispatcher.on(MESSAGING, 0x01)
def send_message(session, request):
    """Accept a message and give it an id."""
    targets = [int(item) for item in _entries(value_of(request, "TIDS"))]
    message = _store(session, request, targets, value_of(request, "TTYP"))
    delivered = _recipients(session, message)
    for other in delivered:
        other.notify(MESSAGING, NOTIFY_MESSAGE,
                     server_message(other, message))
    # the attributes are printed in full because one of them
    # carries the chat text, and that is what `say` needs to match
    print(f"  message {message['id']} from {message['source_name']} to "
          f"{targets or 'nobody'}, {len(delivered)} recipient(s), "
          f"attributes {message['attributes']}")
    return session.build(MSG + "SendMessageResponse", {
        "MGID": message["id"],
        "MIDS": [message["id"]],
    })


@dispatcher.on(MESSAGING, 0x02)
def fetch_messages(session, request):
    """Deliver matching messages as notifications, answer the count."""
    found = _matching(session, request)
    for message in found:
        session.notify(MESSAGING, NOTIFY_MESSAGE,
                       server_message(session, message))
    return session.build(MSG + "FetchMessageResponse",
                         {"MCNT": len(found)})


@dispatcher.on(MESSAGING, 0x03)
def purge_messages(session, request):
    found = _matching(session, request)
    kept = session.world.messages
    session.world.messages = [message for message in kept
                              if message not in found]
    return session.build(MSG + "PurgeMessageResponse",
                         {"MCNT": len(found)})


@dispatcher.on(MESSAGING, 0x04)
def touch_messages(session, request):
    """Set status bits on matching messages, such as read."""
    found = _matching(session, request)
    mask = value_of(request, "TMSK", 0)
    bits = value_of(request, "TSTA", 0)
    for message in found:
        message["status"] = (message["status"] & ~mask) | (bits & mask)
    return session.build(MSG + "TouchMessageResponse",
                         {"MCNT": len(found)})


@dispatcher.on(MESSAGING, 0x05)
def get_messages(session, request):
    """Matching messages returned in the reply itself."""
    return session.build(MSG + "GetMessagesResponse", {
        "MSLT": [server_message(session, message)
                 for message in _matching(session, request)],
    })


@dispatcher.on(MESSAGING, 0x07)
def send_global_message(session, request):
    """A message to everyone, kept with no particular target."""
    message = _store(session, request, [], NO_OBJECT_TYPE)
    return session.build(MSG + "SendGlobalMessageResponse",
                         {"MIDS": [message["id"]]})
