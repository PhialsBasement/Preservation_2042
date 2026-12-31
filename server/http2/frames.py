"""HTTP/2 frame codec.

Every frame is a nine byte header followed by its payload: a 24 bit
length, a type, flags, and a 31 bit stream id. Only the frame types
the game client actually uses are handled.
"""
from dataclasses import dataclass
from enum import IntEnum

FRAME_HEADER = 9

MAX_FRAME_SIZE = 1 << 24


class FrameType(IntEnum):
    DATA = 0x0
    HEADERS = 0x1
    PRIORITY = 0x2
    RST_STREAM = 0x3
    SETTINGS = 0x4
    PUSH_PROMISE = 0x5
    PING = 0x6
    GOAWAY = 0x7
    WINDOW_UPDATE = 0x8
    CONTINUATION = 0x9


class Flags(IntEnum):
    END_STREAM = 0x1
    ACK = 0x1
    END_HEADERS = 0x4
    PADDED = 0x8
    PRIORITY = 0x20


class FrameError(ValueError):
    """Raised when a buffer is not a valid HTTP/2 frame."""


@dataclass
class Frame:
    type: int
    flags: int
    stream_id: int
    payload: bytes = b""

    def has(self, flag: int) -> bool:
        return bool(self.flags & flag)


def serialize(frame: Frame) -> bytes:
    length = len(frame.payload)
    if length >= MAX_FRAME_SIZE:
        raise FrameError("frame too large")
    head = bytes((
        (length >> 16) & 0xFF,
        (length >> 8) & 0xFF,
        length & 0xFF,
        frame.type & 0xFF,
        frame.flags & 0xFF,
        (frame.stream_id >> 24) & 0x7F,
        (frame.stream_id >> 16) & 0xFF,
        (frame.stream_id >> 8) & 0xFF,
        frame.stream_id & 0xFF,
    ))
    return head + frame.payload


def parse_frames(buf, pos: int = 0):
    """Yield (frame, next_position) for every complete frame."""
    while pos + FRAME_HEADER <= len(buf):
        length = int.from_bytes(buf[pos:pos + 3], "big")
        end = pos + FRAME_HEADER + length
        if end > len(buf):
            return
        frame = Frame(
            type=buf[pos + 3],
            flags=buf[pos + 4],
            stream_id=int.from_bytes(buf[pos + 5:pos + 9], "big") & 0x7FFFFFFF,
            payload=bytes(buf[pos + FRAME_HEADER:end]),
        )
        pos = end
        yield frame, pos


def header_block(frame: Frame) -> bytes:
    """Strip padding and priority so HPACK sees only its own block."""
    payload = frame.payload
    if frame.has(Flags.PADDED):
        pad = payload[0]
        payload = payload[1:len(payload) - pad]
    if frame.has(Flags.PRIORITY):
        payload = payload[5:]
    return payload


def data_payload(frame: Frame) -> bytes:
    payload = frame.payload
    if frame.has(Flags.PADDED):
        pad = payload[0]
        payload = payload[1:len(payload) - pad]
    return payload
