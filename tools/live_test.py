#!/usr/bin/env python3
"""Stand the server up and talk to it over real TLS.

Everything else so far has been offline codec work. This connects a
client to a live socket and exercises all three surfaces: an HTTP/1.1
request, an HTTP/2 gRPC call, and a Blaze exchange through login.
"""
import json
import socket
import ssl
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hpack import Encoder as HpackEncoder, Decoder as HpackDecoder  # noqa: E402
from server import fire2                                    # noqa: E402
from server.app import GameServices, ServerConfig           # noqa: E402
from server.blaze import commands                           # noqa: E402
from server.grpc.framing import encode_message, decode_messages  # noqa: E402
from server.http1 import ServiceConfig                      # noqa: E402
from server.http2.frames import (                           # noqa: E402
    Frame, FrameType, Flags, serialize, parse_frames, header_block,
    data_payload,
)
from server.protobuf.codec import Message                   # noqa: E402
from server.tdf import Decoder, Schema                      # noqa: E402
from server import paths                                    # noqa: E402

HTTPS_PORT = 18443
BLAZE_PORT = 18040
SCHEMA_PATH = paths.schema()


def client_context(alpn):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    context.set_alpn_protocols(alpn)
    return context


def connect(port, alpn):
    raw = socket.create_connection(("127.0.0.1", port), timeout=5)
    return client_context(alpn).wrap_socket(raw, server_hostname="localhost")


def recv_exact(conn, count):
    buffer = b""
    while len(buffer) < count:
        chunk = conn.recv(count - len(buffer))
        if not chunk:
            raise ConnectionError("socket closed early")
        buffer += chunk
    return buffer


def check_http1(failures):
    conn = connect(HTTPS_PORT, ["http/1.1"])
    body = b"grant_type=authorization_code"
    request = (
        f"POST /connect/token HTTP/1.1\r\nHost: accounts.ea.com\r\n"
        f"Content-Length: {len(body)}\r\n\r\n"
    ).encode() + body
    conn.sendall(request)
    time.sleep(0.2)
    response = conn.recv(65536)
    conn.close()
    head, _, payload = response.partition(b"\r\n\r\n")
    status = head.split(b"\r\n")[0].decode()
    try:
        token = json.loads(payload).get("access_token")
    except Exception:
        token = None
    ok = status.endswith("200 OK") and token
    print(f"  http/1.1  {status}  access_token={token!r}")
    if not ok:
        failures.append("http/1.1 token")


def check_grpc(failures):
    conn = connect(HTTPS_PORT, ["h2"])
    if conn.selected_alpn_protocol() != "h2":
        failures.append("alpn did not select h2")
        print(f"  grpc      ALPN chose {conn.selected_alpn_protocol()!r}")
        conn.close()
        return
    encoder = HpackEncoder()
    path = "/client.authentication.ClientAuthentication/viaAuthCode"
    conn.sendall(b"PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n")
    conn.sendall(serialize(Frame(FrameType.SETTINGS, 0, 0, b"")))
    headers = [(":method", "POST"), (":scheme", "https"),
               (":path", path), (":authority", "accounts.grpc.ea.com"),
               ("content-type", "application/grpc")]
    block = encoder.encode(headers)
    conn.sendall(serialize(Frame(FrameType.HEADERS, Flags.END_HEADERS, 1,
                                 block)))
    ask = Message()
    ask.set_text(1, "AUTHCODE-FROM-CLIENT")
    conn.sendall(serialize(Frame(FrameType.DATA, Flags.END_STREAM, 1,
                                 encode_message(ask.to_bytes()))))
    time.sleep(0.4)
    raw = conn.recv(65536)
    conn.close()

    decoder = HpackDecoder()
    status = None
    payload = b""
    for frame, _ in parse_frames(raw):
        if frame.type == FrameType.HEADERS:
            try:
                got = dict(decoder.decode(header_block(frame)))
                status = got.get(":status", status)
            except Exception:
                pass
        elif frame.type == FrameType.DATA:
            payload += data_payload(frame)
    messages = [m for _c, m in decode_messages(payload)] if payload else []
    print(f"  grpc      :status={status} reply={len(messages)} message(s), "
          f"{len(payload)}B")
    if status != "200":
        failures.append("grpc status")


def check_blaze(failures):
    schema = Schema.load(paths.need_schema())
    decoder = Decoder(schema)
    conn = connect(BLAZE_PORT, ["http/1.1"])

    sequence = [
        (commands.Component.UTIL, 0x02, "ping"),
        (commands.Component.UTIL, 0x07, "preAuth"),
        (commands.Component.AUTHENTICATION, 0x0A, "login"),
    ]
    for index, (component, command, name) in enumerate(sequence):
        request = fire2.Frame(component=int(component), command=command,
                              msg_id=index << 24)
        conn.sendall(request.to_bytes())
        time.sleep(0.3)
        head = recv_exact(conn, fire2.HEADER_SIZE)
        size, comp_word, cmd_word, msg_id = struct.unpack(">IIII", head)
        body = recv_exact(conn, size) if size else b""
        expected = commands.response_type(int(component), command)
        detail = f"{size}B"
        if body and expected:
            try:
                value = decoder.decode(body, expected)
                fields = ", ".join(value.tags()[:4])
                detail = f"{size}B [{fields}]"
            except Exception as error:
                failures.append(f"blaze {name}")
                detail = f"DECODE FAILED {error}"
        reply_flag = bool(msg_id & fire2.REPLY_FLAG)
        print(f"  blaze     {name:8} reply={reply_flag} {detail}")
    conn.close()


def main():
    config = ServerConfig(
        schema_path=SCHEMA_PATH,
        cert_path=ROOT / "data/server.crt",
        key_path=ROOT / "data/server.key",
        host="127.0.0.1",
        service=ServiceConfig(base_url="https://127.0.0.1",
                              blaze_port=BLAZE_PORT),
        templates_path=ROOT / "data/grpc_templates.json",
        https_port=HTTPS_PORT,
        blaze_port=BLAZE_PORT,
        redirector_port=HTTPS_PORT,
        quiet=False,
    )
    services = GameServices(config)
    services.start()
    time.sleep(0.4)
    print(f"server up on {HTTPS_PORT} (web) and {BLAZE_PORT} (blaze)")

    failures = []
    check_http1(failures)
    check_grpc(failures)
    check_blaze(failures)

    print()
    if failures:
        print(f"FAIL: {', '.join(failures)}")
        return 1
    print("PASS: all three surfaces answered over TLS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
