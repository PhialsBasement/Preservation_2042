"""Talk to the admin port.

A reply ends with the prompt, same as the game REPL, so a command
returns as soon as the server has finished answering it. Several
commands separated by ";;" run on one connection, in order.
"""
import argparse
import socket

HOST = "127.0.0.1"
PORT = 27260
PROMPT = b"> "
SEPARATOR = ";;"


def _reply(link, timeout: float) -> str:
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
    text = b"".join(chunks).decode("utf-8", "replace")
    return text[:-len(PROMPT)] if text.endswith("> ") else text


def send(command, password: str = "", timeout: float = 10.0,
         host: str = HOST, port: int = PORT) -> str:
    """Run one command, or a list of them, and collect the output."""
    listed = [command] if isinstance(command, str) else list(command)
    with socket.create_connection((host, port), timeout=timeout) as link:
        spoken = [_reply(link, timeout)]
        if password:
            link.sendall(password.encode("utf-8") + b"\n")
            spoken.append(_reply(link, timeout))
        for line in listed:
            link.sendall(line.encode("utf-8") + b"\n")
            spoken.append(_reply(link, timeout))
    return "".join(spoken)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", nargs="+",
                        help=f"one command, or several split by {SEPARATOR}")
    parser.add_argument("--host", default=HOST)
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--password", default="")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()
    joined = " ".join(args.command)
    listed = [part.strip() for part in joined.split(SEPARATOR)]
    print(send([part for part in listed if part], args.password,
               args.timeout, args.host, args.port))


if __name__ == "__main__":
    main()
