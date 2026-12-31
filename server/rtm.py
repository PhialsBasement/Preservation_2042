"""EA's realtime messaging channel.

The client opens one long lived TLS connection to the port the
endpoint map names and speaks length prefixed protobuf on it: four
bytes of big endian length, then a Communication message. This is
the only channel shaped like an event arriving at a client that is
already in a match, which is what a level up mid round looks like.

Every name and slot number here was read out of the client's own
image, under protobuf.com.ea.eadp.antelope.rtm.protocol, rather
than guessed:

    Communication      { v1 = 1 }
    CommunicationV1    { requestId = 6, success = 22, heartbeat = 29,
                         notification = 13, error = 19, ... }
    LoginRequestV3     { token = 1, reconnect = 2, heartbeat = 3,
                         userType = 4, productId = 5, ... }
    SuccessV1          { loginV2Success = 1, chatInitiateSuccess = 2,
                         loginV3Response = 3 }
    LoginV3Response    { sessionKey = 1, connectedSessions = 2 }

The client sends its login in slot 42, which its own parser does not
accept, because that slot only ever travels client to server.
"""
import os
import struct
import uuid

from .protobuf.codec import Message, ProtobufError, WireType

LENGTH_SIZE = 4
MAX_FRAME = 1 << 20

ENVELOPE = 1

# CommunicationV1 slots, named by the client's own debug printer.
# The ones it parses are what a server is allowed to send.
SLOTS = {
    6: "requestId",
    7: "presenceSubscribe",
    8: "presenceUnsubscribe",
    10: "presenceUpdate",
    12: "presence",
    13: "notification",
    14: "chatInitiate",
    15: "chatLeave",
    16: "chatMembersRequest",
    17: "chatMembers",
    19: "error",
    21: "reconnectRequest",
    22: "success",
    23: "pointToPointMessage",
    25: "chatChannelsRequest",
    26: "chatChannels",
    28: "loginRequest",
    29: "heartbeat",
    30: "worldChatAssign",
    32: "muteUser",
    33: "unmuteUser",
    35: "worldChatConfigurationRequest",
    37: "worldChatChannelsRequest",
    41: "fetchStickyMessages",
}

# Read off the wire, which outranks the table above: the client
# tags its login as field 39 and its request id as field 1, where
# the printer derived names say otherwise. Section 22 of the notes
# warns that printer order and field order part company.
LOGIN_V3 = 39
REQUEST_ID = 1

# Still unproven. The printer calls 22 success, and SuccessV1
# carries loginV3Response, but the same offset that moved the login
# may have moved this, so it is settable while we find out.
SUCCESS = int(os.environ.get("BF2042_RTM_SUCCESS_SLOT") or 22)

HEARTBEAT = 29
NOTIFICATION = 13
LOGIN_V3_RESPONSE = 3
SESSION_KEY = 1


class FrameError(ValueError):
    """Raised when a buffer is not a realtime messaging frame."""


def looks_framed(opening: bytes) -> bool:
    """Does this opening read as a length prefixed frame."""
    if len(opening) < LENGTH_SIZE:
        return False
    size = struct.unpack_from(">I", opening, 0)[0]
    return 0 < size <= MAX_FRAME


def frame(payload: bytes) -> bytes:
    return struct.pack(">I", len(payload)) + payload


def read_frame(buffer: bytearray):
    """One whole frame off the front, or nothing yet."""
    if len(buffer) < LENGTH_SIZE:
        return None
    size = struct.unpack_from(">I", buffer, 0)[0]
    if size > MAX_FRAME:
        raise FrameError(f"frame of {size} bytes")
    if len(buffer) < LENGTH_SIZE + size:
        return None
    payload = bytes(buffer[LENGTH_SIZE:LENGTH_SIZE + size])
    del buffer[:LENGTH_SIZE + size]
    return payload


def envelope(fields) -> bytes:
    """Wrap CommunicationV1 fields in a Communication and frame it."""
    inner = Message()
    for number, value, kind in fields:
        inner.set(number, value, kind)
    outer = Message()
    outer.set(ENVELOPE, inner.to_bytes(), WireType.LENGTH)
    return frame(outer.to_bytes())


def login_response(request_id: str, session_key: str) -> bytes:
    """Success, carrying the session key the client logs in with."""
    login = Message()
    login.set_text(SESSION_KEY, session_key)
    success = Message()
    success.set(LOGIN_V3_RESPONSE, login.to_bytes(), WireType.LENGTH)
    fields = [(SUCCESS, success.to_bytes(), WireType.LENGTH)]
    if request_id:
        fields.insert(0, (REQUEST_ID, request_id.encode("utf-8"),
                          WireType.LENGTH))
    return envelope(fields)


def notification(kind: str, payload: str, request_id: str = "") -> bytes:
    """A pushed event: a type and its payload, both strings.

    NotificationV1 is {type, payload}, so the payload is whatever
    the sending service chose to put in it.
    """
    notice = Message()
    notice.set_text(1, kind)
    notice.set_text(2, payload)
    fields = [(NOTIFICATION, notice.to_bytes(), WireType.LENGTH)]
    if request_id:
        fields.insert(0, (REQUEST_ID, request_id.encode("utf-8"),
                          WireType.LENGTH))
    return envelope(fields)


def describe(payload: bytes) -> str:
    """One line naming the slots a frame carries."""
    try:
        inner = Message.parse(Message.parse(payload).first(ENVELOPE) or b"")
    except (ProtobufError, TypeError):
        return f"{len(payload)}B, unparsed"
    parts = []
    for field in inner.fields:
        name = SLOTS.get(field.number, f"slot{field.number}")
        value = field.value
        if field.wire_type == WireType.LENGTH:
            try:
                text = value.decode("ascii")
                shown = text if text.isprintable() else f"{len(value)}B"
            except UnicodeDecodeError:
                shown = f"{len(value)}B"
        else:
            shown = value
        parts.append(f"{name}={shown}")
    return " ".join(parts)


def request_id_of(payload: bytes) -> str:
    """The id the client tagged this frame with, if any."""
    try:
        inner = Message.parse(Message.parse(payload).first(ENVELOPE) or b"")
    except (ProtobufError, TypeError):
        return ""
    return inner.text(REQUEST_ID, "")


def slots_of(payload: bytes) -> set:
    try:
        inner = Message.parse(Message.parse(payload).first(ENVELOPE) or b"")
    except (ProtobufError, TypeError):
        return set()
    return {field.number for field in inner.fields}


def answer(payload: bytes, session_key: str = "") -> bytes:
    """What to send back, or nothing when there is no answer yet.

    A login is answered with the success the client waits for. A
    heartbeat is answered with a heartbeat, so the connection is
    held open rather than timing out. Anything else is logged by
    the caller and left alone until it is understood.
    """
    slots = slots_of(payload)
    request = request_id_of(payload)
    if LOGIN_V3 in slots:
        # slot 0 is the control: say nothing, to find out whether a
        # wrong answer is what closes the connection or whether it
        # closes on its own
        if SUCCESS == 0:
            return b""
        return login_response(request, session_key or uuid.uuid4().hex)
    if HEARTBEAT in slots:
        return envelope([(HEARTBEAT, b"", WireType.LENGTH)])
    return b""
