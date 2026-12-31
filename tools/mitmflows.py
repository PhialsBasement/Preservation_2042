"""Read a mitmproxy flow file without mitmproxy installed.

A flow file is a stream of tnetstrings, one per flow. HTTP flows
carry `request` and `response`; TCP and UDP flows carry `messages`,
each a `[from_client, content, timestamp]` triple.

    python3 -m tools.mitmflows [FILE]
"""
import argparse

from server import paths

BF6_DUMP = "bf6dump/latestdumpwebmitmformat"


def _parse(data, i=0):
    colon = data.index(b":", i)
    size = int(data[i:colon])
    body = data[colon + 1:colon + 1 + size]
    tag = data[colon + 1 + size:colon + 2 + size]
    end = colon + 2 + size
    if tag == b",":
        return body, end
    if tag == b";":
        return body.decode("utf-8", "replace"), end
    if tag == b"#":
        return int(body), end
    if tag == b"^":
        return float(body), end
    if tag == b"!":
        return body == b"true", end
    if tag == b"~":
        return None, end
    if tag == b"]":
        items, pos = [], 0
        while pos < len(body):
            item, pos = _parse(body, pos)
            items.append(item)
        return items, end
    if tag == b"}":
        fields, pos = {}, 0
        while pos < len(body):
            key, pos = _parse(body, pos)
            value, pos = _parse(body, pos)
            fields[key.decode() if isinstance(key, bytes) else key] = value
        return fields, end
    raise ValueError(f"unknown tnetstring tag {tag!r} at {i}")


def flows(path):
    """Yield every flow in the file, in capture order."""
    data = paths.require(path, "the mitmproxy flow file").read_bytes()
    pos = 0
    while pos < len(data):
        flow, pos = _parse(data, pos)
        yield flow


def flow_at(path, index):
    """The flow at one position in the file."""
    for n, flow in enumerate(flows(path)):
        if n == index:
            return flow
    raise IndexError(f"no flow {index} in {path}")


def describe(n, flow):
    """One line naming a flow, as the listing prints it."""
    if flow.get("type") == "http":
        request = flow["request"]
        response = flow.get("response") or {}
        return (f"{n} http {request.get('method', b'').decode()} "
                f"{request.get('host')}:{request.get('port')} "
                f"{request.get('path', b'').decode()[:120]} "
                f"{response.get('status_code')} "
                f"{len(response.get('content') or b'')}")
    server = flow.get("server_conn", {})
    return (f"{n} {flow.get('type')} {server.get('address')} "
            f"{server.get('sni') or ''} "
            f"{len(flow.get('messages') or [])} msgs")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("file", nargs="?",
                        default=paths.artifact(BF6_DUMP))
    args = parser.parse_args()
    for n, flow in enumerate(flows(args.file)):
        print(describe(n, flow))


if __name__ == "__main__":
    main()
