#!/usr/bin/env python3
"""Extract observed gRPC calls from the capture.

Produces the template set the service layer serves from: for each
gRPC path, the response body the real service returned. Shapes come
from here, values come from the domain model.
"""
import json
import sys
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hpack import Decoder as HpackDecoder                 # noqa: E402
from server.http2.frames import (                          # noqa: E402
    FrameType,
    Flags,
    parse_frames,
    header_block,
    data_payload,
)
from server.grpc.framing import decode_messages           # noqa: E402
from server.protobuf.codec import Message, ProtobufError  # noqa: E402
from server import paths                                  # noqa: E402
from tools import capture                                 # noqa: E402

CAPTURE_PATH = paths.capture()
OUTPUT_PATH = ROOT / "data" / "grpc_templates.json"
REQUEST_PATH = ROOT / "data" / "grpc_requests.json"


def collect(stream, decoder):
    """Return {stream_id: (headers, body)} for one direction.

    Server streams carry no preface, so the start is located rather
    than assumed.
    """
    streams = {}
    pos = capture.http2_offset(stream)
    for frame, position in parse_frames(stream, pos):
        entry = streams.setdefault(frame.stream_id, [{}, bytearray()])
        if frame.type == FrameType.HEADERS:
            try:
                entry[0].update(dict(decoder.decode(header_block(frame))))
            except Exception:
                pass
        elif frame.type == FrameType.DATA:
            entry[1] += data_payload(frame)
    return streams


def first_message(body):
    """The first gRPC framed payload in a DATA stream."""
    for _flag, payload in decode_messages(bytes(body)):
        return payload
    return None


def main():
    templates = OrderedDict()
    requests_seen = OrderedDict()
    calls = 0
    paths = set()

    for _conn, send, recv in capture.connection_streams(
            paths.need_capture(CAPTURE_PATH)):
        if capture.HTTP2_PREFACE not in send:
            continue
        requests = collect(send, HpackDecoder())
        responses = collect(recv, HpackDecoder())
        for stream_id, (headers, sent_body) in sorted(requests.items()):
            path = headers.get(":path")
            if not path:
                continue
            paths.add(path)
            if path not in requests_seen:
                try:
                    asked = first_message(sent_body)
                except Exception:
                    asked = None
                if asked is not None:
                    requests_seen[path] = asked.hex()
            reply = responses.get(stream_id)
            if reply is None:
                continue
            bodies = []
            try:
                for _flag, payload in decode_messages(bytes(reply[1])):
                    bodies.append(payload)
            except Exception:
                continue
            if not bodies:
                continue
            calls += 1
            if path not in templates:
                templates[path] = bodies[0].hex()

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(templates, indent=1))
    REQUEST_PATH.write_text(json.dumps(requests_seen, indent=1))

    print(f"gRPC paths seen        : {len(paths)}")
    print(f"calls with a response  : {calls}")
    print(f"response templates     : {len(templates)}")
    print(f"request templates      : {len(requests_seen)}")
    print(f"output                 : {OUTPUT_PATH}")
    print()
    decodable = 0
    for path, hex_body in templates.items():
        try:
            Message.parse(bytes.fromhex(hex_body))
            decodable += 1
        except ProtobufError:
            print(f"  undecodable: {path}")
    print(f"templates parsing as protobuf: {decodable}/{len(templates)}")
    print()
    for path in sorted(paths):
        mark = "captured" if path in templates else "no reply"
        print(f"  [{mark}] {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
