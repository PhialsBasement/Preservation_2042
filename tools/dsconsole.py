"""The dedicated server console the retail build lost.

EA's server window was a status panel, a scrolling log and a
command box. Retail has none of it: there is exactly one
CreateWindowEx call in the whole binary, so the class was
compiled out rather than merely stripped. This is the same three
panes in a terminal, over the admin port, which works on any
machine that can reach the server.

Stdlib only, and no curses: raw mode comes from termios where
there is one and msvcrt on Windows, so it runs in a plain
terminal on either.
"""
import argparse
import os
import socket
import sys
import threading
import time

from . import rcon

REFRESH = 5.0
HISTORY = 200
ESC = "\x1b["


class Keyboard:
    """One key at a time, without waiting for a line."""

    def __init__(self):
        self.windows = os.name == "nt"
        self.saved = None
        self.stream = None

    def __enter__(self):
        if self.windows:
            import msvcrt
            self.stream = msvcrt
            return self
        import termios
        import tty
        self.fd = sys.stdin.fileno()
        self.saved = termios.tcgetattr(self.fd)
        tty.setcbreak(self.fd)
        return self

    def __exit__(self, *_):
        if self.saved is not None:
            import termios
            termios.tcsetattr(self.fd, termios.TCSADRAIN, self.saved)

    def key(self, timeout: float = 0.2):
        """The next key, or None when nothing arrives in time."""
        if self.windows:
            end = time.time() + timeout
            while time.time() < end:
                if self.stream.kbhit():
                    return self.stream.getwch()
                time.sleep(0.01)
            return None
        import select
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        return sys.stdin.read(1) if ready else None


class Screen:
    """Status at the top, output in the middle, a prompt below."""

    def __init__(self):
        self.lines = []
        self.status = ["connecting"]
        self.typed = ""
        self.lock = threading.Lock()

    def write(self, text: str):
        with self.lock:
            for line in text.rstrip("\n").split("\n"):
                self.lines.append(line)
            del self.lines[:-HISTORY]

    def set_status(self, rows):
        with self.lock:
            self.status = rows

    def draw(self):
        size = os.get_terminal_size()
        width, height = size.columns, size.lines
        with self.lock:
            status = list(self.status)
            body = list(self.lines)
            typed = self.typed
        top = [line[:width] for line in status]
        room = max(1, height - len(top) - 2)
        shown = body[-room:]
        out = [ESC + "H" + ESC + "2J"]
        for line in top:
            out.append(ESC + "7m" + line.ljust(width)[:width] + ESC + "0m\n")
        out.append("-" * width + "\n")
        for line in shown:
            out.append(line[:width] + "\n")
        out.append("\n" * max(0, room - len(shown)))
        out.append("> " + typed)
        sys.stdout.write("".join(out))
        sys.stdout.flush()


class Link:
    """A connection to the admin port, reopened when it drops."""

    def __init__(self, host, port, password, timeout):
        self.host, self.port = host, port
        self.password, self.timeout = password, timeout

    def run(self, command: str) -> str:
        try:
            return rcon.send(command, self.password, self.timeout,
                             self.host, self.port)
        except OSError as failed:
            return f"[{self.host}:{self.port} {failed}]"


def status_rows(link: Link) -> list:
    """What the server window kept in its status boxes."""
    text = link.run("serverinfo")
    rows, level, mode, players = [], "", "", ""
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("level "):
            level = stripped[6:]
        elif stripped.startswith("mode "):
            mode = stripped[5:]
        elif "on the roster" in stripped or stripped.startswith("players "):
            players = stripped
    head = f" {link.host}:{link.port}"
    if level:
        head += f"   level {level}"
    if mode:
        head += f"   mode {mode}"
    rows.append(head)
    rows.append(f" {players}" if players else " no roster yet")
    return rows


def watch(link: Link, screen: Screen, stop: threading.Event):
    while not stop.is_set():
        try:
            screen.set_status(status_rows(link))
        except Exception as failed:
            screen.set_status([f" {link.host}:{link.port}  {failed}"])
        screen.draw()
        stop.wait(REFRESH)


def main():
    parser = argparse.ArgumentParser(
        description="the dedicated server console, in a terminal")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=27280,
                        help="the server's admin port, or a backend "
                             "rcon port such as 27270")
    parser.add_argument("--password", default="")
    parser.add_argument("--timeout", type=float, default=15.0)
    args = parser.parse_args()

    link = Link(args.host, args.port, args.password, args.timeout)
    screen = Screen()
    screen.write("the dedicated server console. `help` lists commands, "
                 "`quit` leaves.")
    screen.write(link.run("help"))

    stop = threading.Event()
    watcher = threading.Thread(target=watch, args=(link, screen, stop),
                               daemon=True)
    watcher.start()

    with Keyboard() as keys:
        screen.draw()
        while True:
            key = keys.key()
            if key is None:
                continue
            if key in ("\r", "\n"):
                line = screen.typed.strip()
                screen.typed = ""
                if line in ("quit", "exit"):
                    break
                if line:
                    screen.write("> " + line)
                    screen.write(link.run(line))
            elif key in ("\x7f", "\b"):
                screen.typed = screen.typed[:-1]
            elif key == "\x03":
                break
            elif key.isprintable():
                screen.typed += key
            screen.draw()

    stop.set()
    sys.stdout.write(ESC + "H" + ESC + "2J")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
