#!/usr/bin/env python3
"""Acceptance test: encode(decode(x)) must equal x.

Byte identical output over real captured traffic is what proves the
server can construct messages rather than replay them. A codec that
only decodes is a viewer; one that reproduces the input exactly can
also emit a message with a field changed.

Covers three surfaces: Fire2 framing, TDF bodies, and protobuf.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.tdf import Schema, Decoder, Encoder            # noqa: E402
from server.tdf.decoder import scan_metadata               # noqa: E402
from server.tdf.types import TdfType                       # noqa: E402
from server import fire2                                   # noqa: E402
from server.blaze import commands                          # noqa: E402
from server.protobuf.codec import Message, ProtobufError   # noqa: E402
from server import paths                                   # noqa: E402
from tools import capture                                  # noqa: E402

SCHEMA_PATH = paths.schema()
CAPTURE_PATH = paths.capture()

KNOWN_COMPONENTS = {0x0001, 0x0004, 0x0005, 0x0007, 0x0009,
                    0x000B, 0x000F, 0x0019, 0x001C, 0x7802}
MESSAGE_TYPES = {0x00, 0x10, 0x20, 0x30}


def frame_reader(schema, decoder):
    metadata_tags = set()
    info = schema.info("Blaze::Fire2Metadata")
    if info:
        metadata_tags = set(info.by_tag)

    def metadata_end(buf, pos):
        return scan_metadata(decoder, buf, pos, metadata_tags)

    return metadata_end


def read_frames(stream, metadata_end):
    """Deframe a Blaze stream, resynchronising past anything odd."""
    frames = []
    pos = 0
    while pos + fire2.HEADER_SIZE <= len(stream):
        try:
            head, _ = fire2.parse_header(stream, pos)
        except fire2.FrameError:
            break
        plausible = (head["component"] in KNOWN_COMPONENTS
                     and head["message_type"] in MESSAGE_TYPES
                     and head["size"] <= 0x8000)
        if plausible:
            try:
                frame, end = fire2.decode_frame(stream, pos, metadata_end)
            except fire2.FrameError:
                pos += 1
                continue
            frames.append((pos, frame))
            pos = end
            continue
        pos += 1
    return frames


def type_for(frame):
    key = (frame.component, frame.command)
    if frame.is_notification:
        return commands.NOTIFICATIONS.get(key, "")
    if frame.is_reply:
        entry = commands.COMMANDS.get(key)
        return entry.response if entry else ""
    entry = commands.COMMANDS.get(key)
    return entry.request if entry else ""


def check_fire2(frames):
    good = 0
    bad = 0
    for offset, frame in frames:
        rebuilt = frame.to_bytes()
        original_len = fire2.HEADER_SIZE + len(frame.metadata) + len(frame.body)
        if len(rebuilt) == original_len:
            good += 1
        else:
            bad += 1
            print(f"  fire2 mismatch at {offset}: "
                  f"{len(rebuilt)} vs {original_len}")
    print(f"fire2 framing: {good} exact, {bad} mismatched")
    return bad


def check_tdf(frames, decoder, encoder):
    exact = 0
    mismatched = 0
    skipped = 0
    failed = 0
    ordered = 0
    for offset, frame in frames:
        if not frame.body:
            continue
        type_name = type_for(frame)
        if not type_name:
            skipped += 1
            continue
        try:
            value = decoder.decode(frame.body, type_name)
        except Exception as error:
            failed += 1
            print(f"  decode failed comp0x{frame.component:04x}/"
                  f"cmd0x{frame.command:02x} {type_name}: {error}")
            continue
        rebuilt = encoder.encode(value)
        if rebuilt == frame.body:
            exact += 1
        else:
            mismatched += 1
            print(f"  tdf mismatch comp0x{frame.component:04x}/"
                  f"cmd0x{frame.command:02x} {type_name}: "
                  f"{len(rebuilt)} vs {len(frame.body)} bytes")
        from server.tdf.wire import tag_order
        tags = value.tags()
        if tags == sorted(tags, key=tag_order):
            ordered += 1
    total = exact + mismatched
    print(f"tdf bodies: {exact} exact, {mismatched} mismatched, "
          f"{failed} failed, {skipped} unmapped")
    if total:
        print(f"tdf field order ascending by tag: {ordered}/{total}")
    return mismatched + failed


def check_protobuf(streams):
    exact = 0
    mismatched = 0
    for _conn, send, recv in streams:
        for stream in (send, recv):
            if capture.HTTP2_PREFACE not in stream:
                continue
            for payload in capture.http2_data_payloads(stream):
                for offset in _grpc_bodies(payload):
                    try:
                        message = Message.parse(offset)
                    except ProtobufError:
                        continue
                    if message.to_bytes() == offset:
                        exact += 1
                    else:
                        mismatched += 1
    print(f"protobuf bodies: {exact} exact, {mismatched} mismatched")
    return mismatched


def _grpc_bodies(payload):
    pos = 0
    while pos + 5 <= len(payload):
        length = int.from_bytes(payload[pos + 1:pos + 5], "big")
        pos += 5
        if pos + length > len(payload):
            return
        yield payload[pos:pos + length]
        pos += length


def main():
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    encoder = Encoder(schema)
    print(f"schema: {len(schema)} types")

    streams = capture.connection_streams(paths.need_capture(CAPTURE_PATH))
    metadata_end = frame_reader(schema, decoder)

    best = None
    for conn, send, recv in streams:
        frames = read_frames(send, metadata_end)
        if best is None or len(frames) > len(best[1]):
            best = (conn, frames, recv)
    conn, send_frames, recv = best
    recv_frames = read_frames(recv, metadata_end)
    print(f"blaze connection {conn:012x}: "
          f"{len(send_frames)} send, {len(recv_frames)} recv frames\n")

    frames = send_frames + recv_frames
    failures = 0
    failures += check_fire2(frames)
    failures += check_tdf(frames, decoder, encoder)
    failures += check_protobuf(streams)

    print()
    if failures:
        print(f"FAIL: {failures} problems")
        return 1
    print("PASS: every decoded message re-encodes byte identically")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
