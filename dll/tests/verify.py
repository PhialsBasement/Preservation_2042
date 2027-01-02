"""Cross-compile and exercise the actual DLL in an isolated Wine test host.

Run from any directory: python3 dll/tests/verify.py
Requires MinGW and Wine. All test binaries, logs and Wine state live in /tmp.
"""
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

DLL_DIR = Path(__file__).resolve().parents[1]


def reply(link):
    data = bytearray()
    while not data.endswith(b"> "):
        chunk = link.recv(65536)
        if not chunk:
            raise AssertionError(f"disconnected before prompt: {data!r}")
        data.extend(chunk)
    return bytes(data)


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-repl-test-") as folder:
        work = Path(folder)
        cc = os.environ.get("CC", "x86_64-w64-mingw32-gcc")
        libraries = [str(DLL_DIR / "luajit/src/libluajit.a"), "-lws2_32"]
        for source, output, flags in (
            (DLL_DIR / "bf2042_repl.c", "bf2042_repl.dll", ["-shared", "-static-libgcc", *libraries]),
            (DLL_DIR / "tests/repl_unit.c", "unit.exe", libraries),
            (DLL_DIR / "tests/repl_host.c", "host.exe", []),
        ):
            subprocess.run([cc, "-O2", "-Wall", "-Wextra", "-Werror",
                            f"-I{DLL_DIR}/luajit/src", str(source),
                            "-o", str(work / output), *flags], check=True)
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all",
                   BF2042_RUNTIME="0", BF2042_REPL="1")
        with socket.socket() as reservation:
            reservation.bind(("127.0.0.1", 0))
            port = reservation.getsockname()[1]
        env["BF2042_REPL_PORT"] = str(port)
        subprocess.run(["wine", str(work / "unit.exe")], cwd=work, env=env,
                       check=True, timeout=90)
        host = subprocess.Popen(["wine", str(work / "host.exe"),
                                 str(work / "bf2042_repl.dll")], cwd=work, env=env,
                                stdout=subprocess.DEVNULL)
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    link = socket.create_connection(("127.0.0.1", port), timeout=2)
                    break
                except OSError:
                    if host.poll() is not None or time.monotonic() > deadline:
                        raise AssertionError("debugger listener did not start")
                    time.sleep(0.1)
            with link:
                link.settimeout(10)
                assert b"debugger REPL" in reply(link)

                def command(text):
                    link.sendall(text.encode() + b"\n")
                    return reply(link)

                help_text = command("help")
                assert b"readstr" in help_text and b"hostlocal" not in help_text
                assert b"runtime disabled" in command("hostlocal")
                assert b"hookinfo" in command("help runtime")
                assert b"thread" in command("threads")
                link.sendall(b"ba")
                link.sendall(b"se\r")
                assert b"image base:" in reply(link)
                link.sendall(b"\nread 0 -1\n")
                assert b"usage:" in reply(link)
                assert command("") == b"> "
                address = re.search(rb"at ([0-9A-Fa-f]+)", command("alloc 1000"))[1].decode()
                assert b"patched 3 bytes" in command(f"patch {address} 41 42 43")
                assert b"41 42 43" in command(f"read {address} 3")
                assert b"bad hex" in command(f"patch {address} 44zz")
                assert b"41 42 43" in command(f"read {address} 3")
                assert b"restored 3 bytes" in command("unpatch")
                assert b"00 00 00" in command(f"read {address} 3")
                # An overlong line with a valid mutation prefix is discarded whole.
                bad = f"patch {address} 55".encode() + b" " * 1200 + b"\n"
                link.sendall(bad)
                assert b"discarded" in reply(link)
                assert b"00" in command(f"read {address} 1")
                link.sendall(b"base\0ignored\n")
                assert b"discarded" in reply(link)
                assert b"unknown command" in command("baseball")
                assert b"streaming=0" in command("capstat")
                assert b"not hooked" in command("hookinfo")
                link.sendall(b"quit\n")
                assert link.recv(16) == b"bye\n"
            with socket.create_connection(("127.0.0.1", port), timeout=2) as link:
                assert b"debugger REPL" in reply(link)
            assert not list(work.glob("*.bin")), "debugger started automatic capture"
            print("DLL smoke checks passed: commands, memory, framing, reconnect, passive startup")
        finally:
            # Stop only this test's isolated Wine instance.
            subprocess.run(["wineserver", "-k"], env=env, check=False)
            host.wait(timeout=10)


if __name__ == "__main__":
    main()
