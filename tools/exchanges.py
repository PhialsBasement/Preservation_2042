"""Pair gRPC requests with their replies in the capture.

Both directions of every HTTP/2 connection are walked so a service
can be studied as a call rather than as a lone response. Several
calls to one method with different arguments stay distinct, which is
what the config service needs.
"""
from collections import defaultdict
from dataclasses import dataclass

from hpack import Decoder

from server.grpc.framing import GrpcError, decode_messages
from server.http2.frames import FrameType, data_payload, header_block, \
    parse_frames

from . import capture


@dataclass
class Exchange:
    """One request and reply on a gRPC method."""

    path: str
    request: bytes
    response: bytes
    connection: int
    stream_id: int
    status: str = ""


def _streams(stream: bytes):
    """Collect headers and DATA per stream id, in one direction."""
    decoder = Decoder()
    headers = {}
    bodies = defaultdict(bytearray)
    for frame, _ in parse_frames(stream, capture.http2_offset(stream)):
        if frame.type == FrameType.HEADERS:
            try:
                fields = dict(decoder.decode(header_block(frame)))
            except Exception:
                continue
            headers.setdefault(frame.stream_id, {}).update(fields)
        elif frame.type == FrameType.DATA:
            bodies[frame.stream_id] += data_payload(frame)
    return headers, bodies


def _first_message(body: bytes) -> bytes:
    if not body:
        return b""
    try:
        for _compressed, payload in decode_messages(body):
            return payload
    except GrpcError:
        return b""
    return b""


def is_flow_file(path) -> bool:
    """A mitmproxy flow file: tnetstrings, a length then a colon."""
    with open(path, "rb") as handle:
        head = handle.read(12)
    length, colon, _ = head.partition(b":")
    return bool(colon) and length.isdigit()


def flow_exchanges(path):
    """Exchanges out of a mitmproxy flow file, as the BF6 dump is."""
    from .bf6grpc import calls
    for index, method, requests, responses in calls(path):
        yield Exchange(path=method,
                       request=requests[0] if requests else b"",
                       response=responses[0] if responses else b"",
                       connection=index, stream_id=1, status="200")


def grpc_exchanges(path):
    """Yield an Exchange for every gRPC call in the capture."""
    if is_flow_file(path):
        yield from flow_exchanges(path)
        return
    for connection, send, recv in capture.connection_streams(path):
        if capture.HTTP2_PREFACE not in send:
            continue
        request_headers, request_bodies = _streams(send)
        response_headers, response_bodies = _streams(recv)
        for stream_id, fields in sorted(request_headers.items()):
            method = fields.get(":path")
            if not method:
                continue
            yield Exchange(
                path=method,
                request=_first_message(bytes(request_bodies.get(stream_id, b""))),
                response=_first_message(bytes(response_bodies.get(stream_id, b""))),
                connection=connection,
                stream_id=stream_id,
                status=response_headers.get(stream_id, {}).get(":status", ""),
            )


def by_method(path):
    """Group exchanges by method, preserving call order."""
    grouped = defaultdict(list)
    for exchange in grpc_exchanges(path):
        grouped[exchange.path].append(exchange)
    return grouped
