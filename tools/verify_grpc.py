"""Check constructed replies against the ones EA sent.

Every captured request is put back through the gateway and the reply
we build is compared with the reply that was recorded. The captured
bytes are the specification here, never the answer: the server has
already produced its reply from the model by the time the comparison
runs.

A field is reported as matching, differing, missing or added. Live
values such as a clock reading are expected to differ, so the report
names them rather than hiding them.
"""
import argparse

from server.content import ContentStore
from server.grpc import Gateway
from server.grpc.framing import encode_message
from server.model import Account, Persona, Session, World
from server.protobuf.codec import Message, ProtobufError

from .exchanges import by_method

# values that are minted per session or read off a clock
EXPECTED_DRIFT = {
    "/client.authentication.ClientAuthentication/viaAuthCode": {1},
    "/client.inventory.ClientInventory/getPlayerWallets": {2},
    "/client.inventory.ClientInventory/getPlayerInventory": {2},
    "/eadp.qoscoordinator.QOSCoordinator/ClientCall": {2, 3},
    "/eadp.friends.v1.Friends/ListFriends": {3},
}


def reference_session(career=None) -> Session:
    """Put the capture's own account here, so a diff is like for
    like. These are the ids a new install starts with."""
    account = Account(platform_account_id="85160078")
    persona = Persona()
    session = Session(account=account, persona=persona)
    if career is not None:
        session.career = career
    return session


def _fields(raw: bytes) -> dict:
    """Top level fields, keyed by number, values concatenated."""
    try:
        message = Message.parse(raw)
    except ProtobufError:
        return {}
    grouped = {}
    for field in message.fields:
        value = field.value
        blob = value if isinstance(value, bytes) else bytes(str(value), "utf8")
        grouped.setdefault(field.number, bytearray()).extend(blob)
    return {number: bytes(value) for number, value in grouped.items()}


def compare(observed: bytes, produced: bytes, drift) -> dict:
    theirs = _fields(observed)
    ours = _fields(produced)
    report = {"same": [], "differs": [], "missing": [], "added": [],
              "drift": []}
    for number in sorted(set(theirs) | set(ours)):
        if number in theirs and number not in ours:
            report["missing"].append(number)
        elif number in ours and number not in theirs:
            report["added"].append(number)
        elif theirs[number] == ours[number]:
            report["same"].append(number)
        elif number in drift:
            report["drift"].append(number)
        else:
            report["differs"].append(number)
    return report


def grade(report) -> str:
    """One word for how close a reply came."""
    if len(report["differs"]) > 0:
        return "DIFFERS"
    if len(report["missing"]) > 0 or len(report["added"]) > 0:
        return "shape"
    return "exact"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("capture")
    parser.add_argument("--content", default="data/content.bfa")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--fresh", action="store_true",
                        help="use a new career instead of the saved one")
    args = parser.parse_args()

    content = ContentStore()
    loaded = content.load(args.content)
    gateway = Gateway(world=World(), content=content)
    careers = gateway.services.careers
    career = careers.fresh() if args.fresh else careers.reference()
    print(f"content records: {loaded}")
    print(f"career: {len(career.stats)} stats, {len(career.dog_tags)} tags, "
          f"{len(career.friends)} friends")

    grouped = by_method(args.capture)
    tally = {"exact": 0, "shape": 0, "DIFFERS": 0}
    for method in sorted(grouped):
        for exchange in grouped[method]:
            session = reference_session(career)
            reply = gateway.call(method, encode_message(exchange.request),
                                 session)
            produced = reply.body[5:] if reply.body else b""
            drift = EXPECTED_DRIFT.get(method, set())
            report = compare(exchange.response, produced, drift)
            mark = grade(report)
            tally[mark] += 1
            size = f"{len(produced)}B vs {len(exchange.response)}B"
            print(f"{mark:8} {size:>22}  {method}")
            if args.verbose or mark != "exact":
                for key in ("differs", "missing", "added", "drift"):
                    if report[key]:
                        print(f"           {key}: {report[key]}")
    total = sum(tally.values())
    print(f"\n{tally['exact']} exact, {tally['shape']} same shape, "
          f"{tally['DIFFERS']} differing, of {total}")


if __name__ == "__main__":
    main()
