"""Send commands to the in game REPL.

Denuvo keeps the code encrypted on disk, so the only readable copy
of the game's own parsers is the one in the running process. This
talks to the debug REPL the shim exposes, which can search, read,
cross reference and disassemble that live image.

A reply ends with the prompt, so that is what marks it finished.
Waiting for the socket to go quiet instead costs the whole timeout
on every command. Several commands separated by ";;" run on one
connection, in order.
"""
import argparse
import socket

HOST = "127.0.0.1"
PORT = 9999
PROMPT = b"> "
SEPARATOR = ";;"


def _reply(link, timeout: float) -> bytes:
    """Everything up to the next prompt, or until it goes quiet."""
    link.settimeout(timeout)
    chunks = []
    while True:
        try:
            data = link.recv(65536)
        except socket.timeout:
            break
        if not data:
            break
        chunks.append(data)
        if b"".join(chunks[-2:]).endswith(PROMPT):
            break
    return b"".join(chunks)


def send(command, timeout: float = 20.0, port: int = PORT) -> str:
    """Run one command, or a list of them, and collect the output."""
    commands = [command] if isinstance(command, str) else list(command)
    with socket.create_connection((HOST, port), timeout=timeout) as link:
        _reply(link, timeout)
        spoken = []
        for line in commands:
            link.sendall(line.encode("utf-8") + b"\n")
            spoken.append(_reply(link, timeout).decode("utf-8", "replace"))
    return "".join(spoken)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="+",
                        help=f"one command, or several split by {SEPARATOR}")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args()
    joined = " ".join(args.command)
    commands = [part.strip() for part in joined.split(SEPARATOR)]
    print(send([part for part in commands if part], args.timeout, args.port))


if __name__ == "__main__":
    main()
