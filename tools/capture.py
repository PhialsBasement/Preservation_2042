"""Reader for the ProtoSSL plaintext capture.

Record layout written by the in game hook:

    [direction:1][tls content type:1][length:2 LE][connection:8 LE][data]

Direction 0 is client to server. The connection field is the ProtoSSL
session pointer, which lets interleaved TLS connections be separated
and the two directions of one connection paired.
"""
import struct

RECORD_HEADER = 12

SEND = 0
RECV = 1

APPLICATION_DATA = 0x17


def read_records(path):
    """Yield (direction, content_type, connection, payload)."""
    with open(path, "rb") as handle:
        data = handle.read()
    pos = 0
    while pos + RECORD_HEADER <= len(data):
        direction = data[pos]
        content_type = data[pos + 1]
        length = data[pos + 2] | (data[pos + 3] << 8)
        connection = struct.unpack_from("<Q", data, pos + 4)[0]
        start = pos + RECORD_HEADER
        end = start + length
        if end > len(data):
            break
        yield direction, content_type, connection, data[start:end]
        pos = end


def _strip_recv(payload):
    """Recover a receive record's plaintext.

    The hook captures before the TLS 1.3 padding is removed, so the
    content type is the last non zero byte and the padding follows it.
    """
    index = len(payload) - 1
    while index >= 0 and payload[index] == 0:
        index -= 1
    if index < 0:
        return None, None
    return payload[:index], payload[index]


TLS_CONTENT_TYPES = (0x14, 0x15, 0x16, 0x17)


def _score_stream(stream: bytes) -> int:
    """How much of a stream reads back as a protocol we know."""
    if stream[:7] == b"HTTP/1.":
        return 1_000_000 + len(stream)
    pos = http2_offset(stream)
    frames = 0
    payload = 0
    while pos + FRAME_HEADER <= len(stream):
        length = int.from_bytes(stream[pos:pos + 3], "big")
        kind = stream[pos + 3]
        if kind > MAX_FRAME_TYPE or length > 0x40000:
            break
        if kind == FRAME_DATA:
            payload += length
        frames += 1
        pos += FRAME_HEADER + length
    return frames * 16 + payload


def connection_streams(path):
    """Rebuild application data streams, keyed by connection.

    Only TLS 1.3 records carry the content type after the plaintext,
    so stripping every record corrupts a TLS 1.2 connection. Both
    readings are assembled and the one that parses is kept.
    """
    streams = {}
    order = []
    for direction, content_type, connection, payload in read_records(path):
        if connection not in streams:
            streams[connection] = {
                SEND: bytearray(), "recv_raw": bytearray(),
                "recv_stripped": bytearray(),
            }
            order.append(connection)
        entry = streams[connection]
        if direction == SEND:
            if content_type == APPLICATION_DATA:
                entry[SEND] += payload
        else:
            entry["recv_raw"] += payload
            body, kind = _strip_recv(payload)
            if kind in TLS_CONTENT_TYPES and body is not None:
                entry["recv_stripped"] += body
    result = []
    for conn in order:
        entry = streams[conn]
        raw = bytes(entry["recv_raw"])
        stripped = bytes(entry["recv_stripped"])
        recv = raw if _score_stream(raw) > _score_stream(stripped) else stripped
        result.append((conn, bytes(entry[SEND]), recv))
    return result


HTTP2_PREFACE = b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"

FRAME_HEADER = 9
FRAME_DATA = 0x0


FRAME_SETTINGS = 0x4
MAX_FRAME_TYPE = 0x9
SETTING_SIZE = 6


def _frames_parse_from(stream, pos, count=3):
    """True when several frame headers in a row look sane."""
    for _ in range(count):
        if pos + FRAME_HEADER > len(stream):
            return True
        length = int.from_bytes(stream[pos:pos + 3], "big")
        kind = stream[pos + 3]
        if kind > MAX_FRAME_TYPE or length > 0x40000:
            return False
        pos += FRAME_HEADER + length
    return True


def http2_offset(stream) -> int:
    """Where HTTP/2 framing begins in one direction.

    Only the client sends the connection preface. A server stream
    may open with an HTTP/1.1 upgrade response instead, so its first
    SETTINGS frame marks the start. Candidates are confirmed by
    checking that the frames after them also parse.
    """
    start = stream.find(HTTP2_PREFACE)
    if start >= 0:
        return start + len(HTTP2_PREFACE)
    pos = 0
    while pos + FRAME_HEADER <= len(stream):
        length = int.from_bytes(stream[pos:pos + 3], "big")
        kind = stream[pos + 3]
        stream_id = int.from_bytes(stream[pos + 5:pos + 9], "big") & 0x7FFFFFFF
        looks_like_settings = (
            kind == FRAME_SETTINGS
            and stream_id == 0
            and length % SETTING_SIZE == 0
            and length <= 0x100
        )
        if looks_like_settings and _frames_parse_from(stream, pos):
            return pos
        pos += 1
    return 0


def http2_data_payloads(stream):
    """Yield the DATA frame payloads of an HTTP/2 stream.

    Header decoding is deliberately skipped: validating a protobuf
    codec needs the bodies, not the headers.
    """
    pos = http2_offset(stream)
    while pos + FRAME_HEADER <= len(stream):
        length = int.from_bytes(stream[pos:pos + 3], "big")
        kind = stream[pos + 3]
        end = pos + FRAME_HEADER + length
        if end > len(stream):
            break
        if kind == FRAME_DATA and length:
            yield stream[pos + FRAME_HEADER:end]
        pos = end
