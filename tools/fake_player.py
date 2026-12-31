#!/usr/bin/env python3
"""Stand in for a second game instance: a player who matchmakes.

Connects to the emulator's Blaze port as a plain client, logs in,
and asks for a match. With a dedicated server parked in the pool the
emulator resets that server, which is the trigger the hosting
instance is waiting for.

    python3 -m tools.fake_player [--mix ID] [--host 127.0.0.1]
"""
import argparse
import socket
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import fire2                                   # noqa: E402
from server.blaze import commands                          # noqa: E402
from server.content import ContentStore                    # noqa: E402
from server.tdf import Schema, Decoder, Encoder            # noqa: E402
from server.tdf.builder import Builder                     # noqa: E402
from server.tdf.decoder import GenericValue                # noqa: E402
from server.tdf.types import TdfType                       # noqa: E402
from server import paths                                   # noqa: E402

SCHEMA_PATH = paths.schema()
CONTENT_PATH = ROOT / "data" / "content.bfa"
UTIL = int(commands.Component.UTIL)
AUTH = int(commands.Component.AUTHENTICATION)
GM = int(commands.Component.GAME_MANAGER)


class Player:
    def __init__(self, host: str, port: int, schema):
        self.sock = socket.create_connection((host, port), timeout=10)
        self.encoder = Encoder(schema)
        self.decoder = Decoder(schema)
        self.builder = Builder(schema)
        self.sequence = 0
        self.buffer = bytearray()

    def send(self, component, command, type_name=None, values=None):
        body = b""
        if type_name:
            body = self.encoder.encode(
                self.builder.build(type_name, values or {}))
        frame = fire2.Frame(component=component, command=command,
                            msg_id=self.sequence << 24, body=body)
        self.sequence += 1
        self.sock.sendall(frame.to_bytes())
        return self.collect(want_reply=True)

    def collect(self, want_reply=False, quiet_for=1.0):
        """Frames until the reply arrives, then whatever follows."""
        frames = []
        self.sock.settimeout(quiet_for)
        seen_reply = not want_reply
        while True:
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                if seen_reply:
                    return frames
                continue
            if not data:
                return frames
            self.buffer += data
            while len(self.buffer) >= fire2.HEADER_SIZE:
                head, _ = fire2.parse_header(self.buffer, 0)
                total = fire2.HEADER_SIZE + head["size"]
                if len(self.buffer) < total:
                    break
                frame, used = fire2.decode_frame(self.buffer, 0)
                del self.buffer[:used]
                frames.append(frame)
                if frame.is_reply:
                    seen_reply = True

    def describe(self, frame):
        if frame.is_reply:
            kind = commands.response_type(frame.component, frame.command)
        else:
            kind = commands.notification_type(frame.component, frame.command)
        text = f"{'reply' if frame.is_reply else 'notify'} " \
               f"comp0x{frame.component:04x}/cmd0x{frame.command:02x} " \
               f"{kind or '?'} {len(frame.body)}B"
        if kind and frame.body:
            try:
                value = self.decoder.decode(frame.body, kind)
                gid = value.get("GID") if hasattr(value, "get") else None
                game = value.get("GAME") if hasattr(value, "get") else None
                if game is not None:
                    gid = game.get("GID")
                    text += f" game {gid} state {game.get('GSTA')}"
                elif gid is not None:
                    text += f" game {gid} state {value.get('GSTA')}"
            except Exception as error:
                text += f" (decode failed: {error})"
        return text


def first_mix(content) -> str:
    from server.blaze.matchmaking import load_mix
    for record in content.list("mixes"):
        mix = load_mix(content, record.identifier)
        if mix is not None and mix.entry(0)["map"]:
            return record.identifier
    return ""


def generic(text):
    return GenericValue(1, TdfType.STRING, text)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=10040)
    parser.add_argument("--mix", default="")
    parser.add_argument("--linger", type=float, default=20.0,
                        help="seconds to keep listening after the match")
    args = parser.parse_args()

    schema = Schema.load(paths.need_schema())
    content = ContentStore()
    content.load(CONTENT_PATH)
    mix_id = args.mix or first_mix(content)
    if not mix_id:
        print("no preserved mix names a map")
        return 1

    player = Player(args.host, args.port, schema)
    steps = [
        (UTIL, 0x02, None, None, "ping"),
        (UTIL, 0x07, "Blaze::Util::PreAuthRequest",
         {"CDAT": {"LANG": 0x656e5553, "CTRY": 0x5553, "TYPE": 0,
                   "SVCN": "bf-2021-pc-gen5"}}, "preAuth"),
        (AUTH, 0x0A, "Blaze::Authentication::LoginRequest",
         {"AUTH": "fake-player", "CTYP": 0, "PRDT": "bf-2021-pc-gen5"},
         "login"),
        (UTIL, 0x08, None, None, "postAuth"),
        (GM, 0x10, "Blaze::GameManager::StartMatchmakingScenarioRequest",
         {"SCNM": "matchmaking",
          "SCNA": {"DESIRED_MIXES": generic(mix_id),
                   "MM_CONTEXT": generic("menu")}},
         f"startMatchmakingScenario mix {mix_id[:24]}"),
    ]
    for component, command, type_name, values, label in steps:
        print(f"-> {label}")
        for frame in player.send(component, command, type_name, values):
            print("   " + player.describe(frame))

    print(f"listening {args.linger:.0f}s for what the match does next")
    for frame in player.collect(quiet_for=args.linger):
        print("   " + player.describe(frame))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
