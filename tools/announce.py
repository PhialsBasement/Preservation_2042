"""Announce a running game server to the matchmaker.

Run this on the machine that is hosting. It answers the matchmaker's
probe with what the server is actually running, read live out of the
game through the REPL, so the reply describes the real match rather
than a fixed string. With no REPL reachable it still answers, and
reports itself as idle.

    python3 -m tools.announce --game-port 25200
"""
import argparse
import re
import socket
import time

from server.model.servers import (GAME_PORT, PROBE_PORT, build_reply,
                                  read_request)

CLIENT_PTR = 0x145F3E4D8
WORLD_PTR = 0x145F22058
CREATOR = 0xE8
SERVER_SLOT = 0x100
LEVEL_PATH = 0xA0
PLAYER_MANAGER = 0xA8
ROSTER_BEGIN = 0xC8
ROSTER_END = 0xD0
MAX_PLAYERS = 0x10
DUMP = re.compile(r"\s*([0-9A-F]{16}): ((?:[0-9a-f]{2} ?)+)")


class Repl:
    """A short lived connection to the game's REPL."""

    def __init__(self, port: int, timeout: float = 3.0):
        self.port = port
        self.timeout = timeout
        self.sock = None

    def connect(self) -> bool:
        try:
            self.sock = socket.create_connection(("127.0.0.1", self.port),
                                                 timeout=self.timeout)
            self.sock.settimeout(self.timeout)
            self._drain()
            return True
        except OSError:
            self.sock = None
            return False

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None

    def _drain(self, wait: float = 0.2):
        self.sock.settimeout(0.05)
        end = time.monotonic() + wait
        try:
            while time.monotonic() < end:
                if not self.sock.recv(65536):
                    break
        except OSError:
            pass
        self.sock.settimeout(self.timeout)

    def command(self, text: str) -> str:
        if self.sock is None:
            return ""
        self._drain(0.05)
        try:
            self.sock.sendall((text + "\n").encode())
        except OSError:
            self.close()
            return ""
        got = b""
        end = time.monotonic() + self.timeout
        while time.monotonic() < end:
            try:
                data = self.sock.recv(65536)
            except socket.timeout:
                break
            except OSError:
                self.close()
                break
            if not data:
                break
            got += data
            if got.rstrip().endswith(b">"):
                break
        return got.decode(errors="replace")

    def read(self, address: int, size: int) -> bytes:
        out = self.command(f"read {address:x} {size:x}")
        found = b""
        for line in out.splitlines():
            match = DUMP.match(line)
            if match and int(match.group(1), 16) >= address:
                text = match.group(2).strip().replace(" ", "")
                found += bytes.fromhex(text)
        return found[:size]

    def qword(self, address: int) -> int:
        raw = self.read(address, 8)
        return int.from_bytes(raw, "little") if len(raw) == 8 else 0

    def dword(self, address: int) -> int:
        raw = self.read(address, 4)
        return int.from_bytes(raw, "little") if len(raw) == 4 else 0

    def string(self, address: int) -> str:
        out = self.command(f"readstr {address:x}")
        match = re.search(r'"(.*)"', out)
        return match.group(1) if match else ""


def live_state(repl: Repl) -> dict:
    """Level, mode and player count, straight out of the game."""
    state = {"level": "", "mode": "", "players": 0, "capacity": 0}
    if not repl.connect():
        return state
    try:
        client = repl.qword(CLIENT_PTR)
        creator = repl.qword(client + CREATOR) if client else 0
        server = repl.qword(creator + SERVER_SLOT) if creator else 0
        if server:
            path = repl.qword(server + LEVEL_PATH)
            if path:
                state["level"] = repl.string(path).rsplit("/", 1)[-1]
        world = repl.qword(WORLD_PTR)
        manager = repl.qword(world + PLAYER_MANAGER) if world else 0
        if manager:
            begin = repl.qword(manager + ROSTER_BEGIN)
            end = repl.qword(manager + ROSTER_END)
            if end >= begin:
                state["players"] = (end - begin) // 8
            state["capacity"] = repl.dword(manager + MAX_PLAYERS)
    finally:
        repl.close()
    return state


def serve(probe_port: int, game_port: int, repl_port: int, mode: str,
          quiet: bool, cache_for: float = 2.0):
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("0.0.0.0", probe_port))
    print(f"announcing game port {game_port} on probe port {probe_port}")
    repl = Repl(repl_port)
    # reading the game costs several round trips, so a burst of
    # probes shares one answer
    cached = None
    cached_at = 0.0
    while True:
        try:
            data, peer = sock.recvfrom(2048)
        except OSError:
            continue
        nonce = read_request(data)
        if not nonce:
            continue
        now = time.monotonic()
        if cached is None or now - cached_at > cache_for:
            cached = live_state(repl)
            cached_at = now
        state = cached
        values = {
            "port": game_port,
            "level": state["level"],
            "mode": mode or state["mode"],
            "players": state["players"],
            "capacity": state["capacity"],
        }
        try:
            sock.sendto(build_reply(nonce, values), peer)
        except OSError:
            continue
        if not quiet:
            print(f"  probe from {peer[0]} answered: "
                  f"{values['level'] or 'idle'} "
                  f"{values['players']}/{values['capacity']}")


def main():
    parser = argparse.ArgumentParser(description="announce a game server")
    parser.add_argument("--probe-port", type=int, default=PROBE_PORT)
    parser.add_argument("--game-port", type=int, default=GAME_PORT)
    parser.add_argument("--repl-port", type=int, default=9999,
                        help="the game's REPL, for live state")
    parser.add_argument("--mode", default="",
                        help="mode name to report when the game "
                             "cannot be asked")
    parser.add_argument("--cache", type=float, default=2.0,
                        help="seconds to reuse one reading of the game")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    serve(args.probe_port, args.game_port, args.repl_port, args.mode,
          args.quiet, args.cache)


if __name__ == "__main__":
    main()
