"""Server side HTTP/2 connection.

Scoped to what the game client does: gRPC calls. Requests arrive as
HEADERS then DATA, and replies go back as HEADERS, DATA and a trailers
block carrying grpc-status. A streaming call keeps its stream open,
so its first complete message is answered as if it were unary.

Flow control opens the connection window once, generously, then
returns exactly what each DATA frame used. Granting the big figure
on every frame overflows the client's 31-bit window within a long
session, after which it sends headers and holds every body back.
"""
from dataclasses import dataclass, field

from hpack import Decoder as HpackDecoder, Encoder as HpackEncoder

from .frames import (
    Frame,
    FrameType,
    Flags,
    parse_frames,
    serialize,
    header_block,
    data_payload,
)

PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"

WINDOW_GRANT = 1 << 24
GRPC_PREFIX = 5


def _whole_message(body: bytes) -> bool:
    """True once the body holds one length-prefixed gRPC message."""
    if len(body) < GRPC_PREFIX:
        return False
    return len(body) >= GRPC_PREFIX + int.from_bytes(body[1:5], "big")


@dataclass
class Request:
    stream_id: int
    headers: dict = field(default_factory=dict)
    body: bytes = b""

    @property
    def path(self) -> str:
        return self.headers.get(":path", "")

    @property
    def method(self) -> str:
        return self.headers.get(":method", "")


class Http2Connection:
    """Incremental parser and responder for one client connection."""

    def __init__(self):
        self._decoder = HpackDecoder()
        self._encoder = HpackEncoder()
        self._buffer = bytearray()
        self._streams = {}
        self._answered = set()
        self._fragments = {}
        # server streams the client cancelled with RST_STREAM
        self._reset = set()
        self._window_opened = False
        self._preface_seen = False

    def initial_frames(self) -> bytes:
        """Settings the server sends as soon as a client connects."""
        return serialize(Frame(FrameType.SETTINGS, 0, 0, b""))

    def receive(self, data: bytes):
        """Feed bytes in, get completed requests and bytes to send out."""
        self._buffer += data
        outgoing = bytearray()
        requests = []

        if not self._preface_seen:
            if len(self._buffer) < len(PREFACE):
                return requests, bytes(outgoing)
            if bytes(self._buffer[:len(PREFACE)]) != PREFACE:
                raise ValueError("bad HTTP/2 preface")
            del self._buffer[:len(PREFACE)]
            self._preface_seen = True
            outgoing += self.initial_frames()

        consumed = 0
        seen = []
        for frame, position in parse_frames(self._buffer):
            consumed = position
            seen.append(frame)
            reply, request = self._handle(frame)
            outgoing += reply
            if request is not None:
                requests.append(request)
        if consumed:
            del self._buffer[:consumed]
        if len(data) >= 64 and not requests:
            self._describe(seen)
        return requests, bytes(outgoing)

    def _handle(self, frame: Frame):
        if frame.type == FrameType.SETTINGS:
            if frame.has(Flags.ACK):
                return b"", None
            ack = serialize(Frame(FrameType.SETTINGS, Flags.ACK, 0, b""))
            if self._window_opened:
                return ack, None
            self._window_opened = True
            grant = Frame(FrameType.WINDOW_UPDATE, 0, 0,
                          WINDOW_GRANT.to_bytes(4, "big"))
            return ack + serialize(grant), None

        if frame.type == FrameType.RST_STREAM:
            self._reset.add(frame.stream_id)
            self._streams.pop(frame.stream_id, None)
            return b"", None

        if frame.type == FrameType.PING:
            if frame.has(Flags.ACK):
                return b"", None
            pong = Frame(FrameType.PING, Flags.ACK, 0, frame.payload)
            return serialize(pong), None

        if frame.type == FrameType.HEADERS:
            end_stream = frame.has(Flags.END_STREAM)
            if not frame.has(Flags.END_HEADERS):
                self._fragments[frame.stream_id] = (header_block(frame),
                                                    end_stream)
                return b"", None
            return b"", self._headers(frame.stream_id, header_block(frame),
                                      end_stream)

        if frame.type == FrameType.CONTINUATION:
            block, end_stream = self._fragments.pop(frame.stream_id,
                                                    (b"", False))
            block += frame.payload
            if not frame.has(Flags.END_HEADERS):
                self._fragments[frame.stream_id] = (block, end_stream)
                return b"", None
            return b"", self._headers(frame.stream_id, block, end_stream)

        if frame.type == FrameType.DATA:
            grant = self._credit(frame)
            if frame.stream_id in self._answered:
                return grant, None
            stream = self._streams.setdefault(
                frame.stream_id, Request(frame.stream_id))
            stream.body += data_payload(frame)
            if frame.has(Flags.END_STREAM):
                return grant, self._finish(frame.stream_id)
            if _whole_message(stream.body):
                print(f"  h2 stream {frame.stream_id} {stream.path}: "
                      f"first message complete, answering it")
                self._answered.add(frame.stream_id)
                return grant, self._finish(frame.stream_id)
            return grant, None

        return b"", None

    def _credit(self, frame: Frame) -> bytes:
        """Give back exactly the window a DATA frame used."""
        used = len(frame.payload)
        if used == 0:
            return b""
        out = serialize(Frame(FrameType.WINDOW_UPDATE, 0, 0,
                              used.to_bytes(4, "big")))
        if not frame.has(Flags.END_STREAM):
            out += serialize(Frame(FrameType.WINDOW_UPDATE, 0,
                                   frame.stream_id, used.to_bytes(4, "big")))
        return out

    def _headers(self, stream_id: int, block: bytes, end_stream: bool):
        """A complete header block; HPACK state must see every one."""
        headers = dict(self._decoder.decode(block))
        if stream_id in self._answered:
            return None
        stream = self._streams.setdefault(stream_id, Request(stream_id))
        stream.headers.update(headers)
        return self._finish(stream_id) if end_stream else None

    def _describe(self, frames):
        """Name the frames of a sizeable read that finished nothing."""
        for frame in frames:
            stream = self._streams.get(frame.stream_id)
            note = f" {stream.path} body={len(stream.body)}" if stream else ""
            print(f"  h2 frame type={frame.type} flags={frame.flags:#x} "
                  f"stream={frame.stream_id} len={len(frame.payload)}{note}")
        if self._buffer:
            print(f"  h2 {len(self._buffer)}B of an incomplete frame held")

    def _finish(self, stream_id: int):
        return self._streams.pop(stream_id, None)

    def open_stream(self, stream_id: int, headers) -> bytes:
        """Response headers for a server stream that stays open."""
        self._answered.add(stream_id)
        block = self._encoder.encode(headers)
        return serialize(Frame(FrameType.HEADERS, Flags.END_HEADERS,
                               stream_id, block))

    def push(self, stream_id: int, body: bytes) -> bytes:
        """One more framed message on an open server stream."""
        out = bytearray()
        chunk = 16384
        for start in range(0, len(body), chunk):
            out += serialize(Frame(FrameType.DATA, 0, stream_id,
                                   body[start:start + chunk]))
        return bytes(out)

    def is_reset(self, stream_id: int) -> bool:
        return stream_id in self._reset

    def respond(self, stream_id: int, headers, body: bytes, trailers=None):
        """Serialize a complete unary reply."""
        out = bytearray()
        block = self._encoder.encode(headers)
        out += serialize(Frame(FrameType.HEADERS, Flags.END_HEADERS,
                               stream_id, block))
        chunk = 16384
        for start in range(0, len(body), chunk):
            out += serialize(Frame(FrameType.DATA, 0, stream_id,
                                   body[start:start + chunk]))
        if trailers:
            block = self._encoder.encode(trailers)
            out += serialize(Frame(FrameType.HEADERS,
                                   Flags.END_HEADERS | Flags.END_STREAM,
                                   stream_id, block))
        else:
            out += serialize(Frame(FrameType.DATA, Flags.END_STREAM,
                                   stream_id, b""))
        return bytes(out)
