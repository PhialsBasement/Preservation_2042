"""The line protocol in front of the admin commands.

One command per line, the answer back, then a prompt, which is the
same framing the game REPL uses so a client can tell a finished
reply from a slow one. The gRPC route will call the same command
model rather than reimplementing any of this.

With no password set, only loopback is served, because an open
admin port with no secret is a gift to whoever finds it.
"""
import socket

from . import commands

PROMPT = b"> "
BANNER = "bf2042 rcon. type help"
LOOPBACK = ("127.0.0.1", "::1", "localhost")


def is_loopback(host: str) -> bool:
    return host in LOOPBACK


class RconService:
    """Serves one admin connection at a time, per thread."""

    def __init__(self, world, password: str = "", actor: str = "rcon"):
        self.world = world
        self.password = password or ""
        self.actor = actor

    def serves(self, host: str) -> bool:
        """Whether this peer may be served at all."""
        return bool(self.password) or is_loopback(host)

    def handle(self, conn, address):
        """One connection, until the peer goes away."""
        host = address[0] if address else ""
        if self.serves(host) is False:
            self._send(conn, "refused: no password is set, so only "
                             "loopback is served\n")
            conn.close()
            return
        allowed = self.password == ""
        # this connection's own selection, so two admins can work
        # on different servers at once
        state = {}
        # one prompt per reply, so the greeting and its password
        # question go out together rather than as two frames
        greeting = BANNER + "\n"
        if self.password:
            greeting += "password:\n"
        self._send(conn, greeting)
        try:
            for line in self._lines(conn):
                if allowed is False:
                    allowed = self._check(conn, host, line)
                    continue
                if line.lower() in ("quit", "exit"):
                    self._send(conn, "bye\n")
                    break
                answer = commands.run(self.world, line,
                                      f"{self.actor}@{host}", state)
                self._send(conn, (answer + "\n") if answer else "")
        except OSError:
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _check(self, conn, host: str, line: str) -> bool:
        """Take the password line, saying whether it was right."""
        if line == self.password:
            print(f"rcon: {host} signed in")
            self._send(conn, "ok\n")
            return True
        print(f"rcon: {host} gave a wrong password")
        self._send(conn, "wrong password\n")
        raise OSError("bad password")

    def _send(self, conn, text: str):
        conn.sendall(text.encode("utf-8") + PROMPT)

    def _lines(self, conn):
        """Yield one stripped line at a time off the socket."""
        held = b""
        while True:
            try:
                chunk = conn.recv(4096)
            except socket.timeout:
                continue
            if not chunk:
                return
            held += chunk
            while b"\n" in held:
                raw, _, held = held.partition(b"\n")
                text = raw.decode("utf-8", "replace").strip()
                if text:
                    yield text
