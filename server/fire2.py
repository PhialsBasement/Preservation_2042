"""Fire2 framing.

A frame is a sixteen byte big endian header, an optional
Fire2Metadata block, then the body. The header's size field counts
the body alone and excludes the metadata, which is the detail that
makes notification frames decode correctly.

Message identity travels in the message id rather than the message
type: a reply is the request id with REPLY_FLAG set, and a server
notification uses NOTIFY_FLAG. Both carry message type 0x10.

That "message type" is the length of the metadata block. Kingston
never shows it, since its block is always sixteen bytes, but
Glacier's traffic has 14, 16 and 77 (a login reply carrying the
session key). A frame with metadata writes its real length there.
"""
import struct
from dataclasses import dataclass, field

HEADER_SIZE = 16

REPLY_FLAG = 0x00200000
NOTIFY_FLAG = 0x00400000

MSG_REQUEST = 0x00
MSG_REPLY = 0x10
MSG_NOTIFY = 0x20
MSG_ERROR = 0x30


class FrameError(ValueError):
    """Raised when a buffer is not a valid Fire2 frame."""


@dataclass
class Frame:
    component: int
    command: int
    msg_id: int
    body: bytes = b""
    message_type: int = MSG_REQUEST
    qtype: int = 0
    metadata: bytes = b""

    @property
    def is_reply(self) -> bool:
        return bool(self.msg_id & REPLY_FLAG)

    @property
    def is_notification(self) -> bool:
        return bool(self.msg_id & NOTIFY_FLAG)

    @property
    def sequence(self) -> int:
        return self.msg_id >> 24

    def to_bytes(self) -> bytes:
        meta_size = len(self.metadata) if self.metadata else self.message_type
        header = struct.pack(
            ">IIII",
            len(self.body),
            (meta_size << 16) | self.component,
            (self.command << 16) | self.qtype,
            self.msg_id,
        )
        return header + self.metadata + self.body


def reply_to(request: Frame, body: bytes = b"", metadata: bytes = b"") -> Frame:
    """Build the reply the client expects for a request."""
    return Frame(
        component=request.component,
        command=request.command,
        msg_id=request.msg_id | REPLY_FLAG,
        body=body,
        message_type=request.message_type,
        metadata=metadata,
    )


def notification(component: int, command: int, body: bytes = b"",
                 metadata: bytes = b"") -> Frame:
    """Build a server pushed notification."""
    return Frame(
        component=component,
        command=command,
        msg_id=NOTIFY_FLAG,
        body=body,
        message_type=MSG_REPLY,
        metadata=metadata,
    )


def parse_header(buf, pos: int):
    if pos + HEADER_SIZE > len(buf):
        raise FrameError("truncated header")
    size, comp_word, cmd_word, msg_id = struct.unpack_from(">IIII", buf, pos)
    return {
        "size": size,
        "component": comp_word & 0xFFFF,
        "message_type": comp_word >> 16,
        "command": cmd_word >> 16,
        "qtype": cmd_word & 0xFFFF,
        "msg_id": msg_id,
    }, pos + HEADER_SIZE


def frame_length(head: dict) -> int:
    """Header, metadata and body of a frame, from its header."""
    return HEADER_SIZE + head["message_type"] + head["size"]


def declared_metadata(head: dict):
    """A metadata_end for decode_frame that trusts the header."""
    return lambda buf, pos: pos + head["message_type"]


def decode_frame(buf, pos: int, metadata_end=None):
    """Read one frame.

    `metadata_end` is a callable taking (buf, pos) and returning the
    position after any Fire2Metadata block, since detecting that block
    needs the schema and framing stays free of that dependency.
    """
    head, pos = parse_header(buf, pos)
    if metadata_end is not None:
        after = metadata_end(buf, pos)
    else:
        after = pos
    metadata = bytes(buf[pos:after])
    end = after + head["size"]
    if end > len(buf):
        raise FrameError("truncated body")
    frame = Frame(
        component=head["component"],
        command=head["command"],
        msg_id=head["msg_id"],
        body=bytes(buf[after:end]),
        message_type=head["message_type"],
        qtype=head["qtype"],
        metadata=metadata,
    )
    return frame, end
