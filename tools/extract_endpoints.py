#!/usr/bin/env python3
"""Pull EA's service endpoint map out of a capture.

The client asks for this map early, over HTTP, and every later
connection it makes is to an address it read here. Our reply used to
carry five invented keys, so anything absent from those five was a
service the client could never reach, including the realtime
messaging channel it retries forever.

The map is preserved rather than invented: this writes it to
data/endpoints.json, and the server rewrites each host to its own
address when it answers.

    python3 -m tools.extract_endpoints
    python3 -m tools.extract_endpoints <capture> --out data/endpoints.json
"""
import argparse
import json
import re
from pathlib import Path

from server import paths

ANCHOR = b'"eadp.realtimemessaging"'
PAIR = re.compile(r'"([^"]+)"\s*:\s*"([^"]*)"')


def find_map(raw: bytes) -> dict:
    """The endpoint object, read around the anchor key."""
    at = raw.find(ANCHOR)
    if at < 0:
        raise SystemExit(f"no {ANCHOR.decode()} in this capture")
    start = raw.rfind(b"{", 0, at)
    end = raw.find(b"}", at)
    if start < 0 or end < 0:
        raise SystemExit("the endpoint object is not bracketed")
    blob = raw[start:end + 1].decode("utf-8", "replace")
    try:
        return json.loads(blob)
    except ValueError:
        # the capture can cut a value short, so fall back to the
        # pairs that did arrive whole
        return dict(PAIR.findall(blob))


def main():
    parser = argparse.ArgumentParser(
        description="preserve EA's service endpoint map")
    parser.add_argument("capture", nargs="?", default=None)
    parser.add_argument("--out", type=Path,
                        default=paths.DATA / "endpoints.json")
    args = parser.parse_args()

    source = paths.need_capture(args.capture)
    found = find_map(source.read_bytes())
    args.out.write_text(json.dumps(found, indent=2, sort_keys=True) + "\n")
    print(f"{len(found)} endpoints from {source.name} -> {args.out}")
    for name in sorted(found):
        if "rtm" in found[name] or "chat" in name:
            print(f"  {name} = {found[name]}")


if __name__ == "__main__":
    main()
