"""Hold a reply while a marker file exists.

Set BF2042_HOLD_REDIRECTOR to a file path before starting the server.
While that file exists, the redirector replies wait, which keeps the
client from reaching Blaze login until the file is removed. Used to
install hooks over the REPL before the first login RPC fires.
"""
import os
import time
from pathlib import Path

_HOLD = os.environ.get("BF2042_HOLD_REDIRECTOR", "")
POLL_SECONDS = 0.5


def wait_for_release(label: str) -> None:
    if not _HOLD:
        return
    marker = Path(_HOLD)
    if not marker.exists():
        return
    print(f"  {label} held: remove {marker} to release")
    while marker.exists():
        time.sleep(POLL_SECONDS)
    print(f"  {label} released")
