#!/usr/bin/env python3
"""Check that a level gained is a level the client is told about.

The dedicated server pushes experience through
/server.rank.ServerRank/updateRankExperience, which the backend
folds into the career. This drives that path and then asks the two
questions the menu asks, so a rank up that reaches the career but
never reaches the client fails here rather than in game.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server.grpc.gateway import Gateway                          # noqa: E402
from server.grpc.services.progression import ProgressionService  # noqa: E402
from server.grpc.schema import progression as shape              # noqa: E402
from server.model.careers import from_dict, to_dict              # noqa: E402
from server.model.player import Career                           # noqa: E402

PASSED = []
FAILED = []


def check(label, got, want):
    if got == want:
        PASSED.append(label)
        print(f"  ok   {label}")
        return True
    FAILED.append(label)
    print(f"  FAIL {label}")
    print(f"       got  {got!r}")
    print(f"       want {want!r}")
    return False


class FakePersona:
    name = "Phiality"
    persona_id = 1000000100006
    namespace = "cem_ea_id"
    platform = 0


class FakeSession:
    def __init__(self, career):
        self.career = career
        self.persona = FakePersona()
        self.account = type("A", (), {"nucleus_id": 2000000000001})()


class Service(ProgressionService):
    """The real service, with the session lookup stubbed."""

    LEVEL_COST = 1000

    def __init__(self, session):
        super().__init__(world=None, content=None)
        self.session = session

    def _session_for(self, persona_id):
        return self.session

    def _ref(self, session):
        return b""

    def _next_level_cost(self, rank):
        """A flat ladder, so the test owns its own arithmetic."""
        return self.LEVEL_COST

    def _total_experience(self, career):
        return career.experience + career.rank * self.LEVEL_COST


def fields_of(blob) -> dict:
    """Decode a protobuf blob into {field number: [values]}."""
    if hasattr(blob, "to_bytes"):
        blob = blob.to_bytes()
    found = {}
    at = 0
    while at < len(blob):
        key, at = _varint(blob, at)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, at = _varint(blob, at)
        elif wire == 2:
            size, at = _varint(blob, at)
            value, at = blob[at:at + size], at + size
        else:
            break
        found.setdefault(number, []).append(value)
    return found


def _varint(blob, at):
    value = shift = 0
    while at < len(blob):
        byte = blob[at]
        at += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            break
        shift += 7
    return value, at


def shown_experience(status) -> int:
    """The bar as the client draws it, image 0x1419c9990: the next
    level's cost less what the message says is still required."""
    return Service.LEVEL_COST - fields_of(status[4][0])[1][0]


def main():
    career = Career()
    session = FakeSession(career)
    service = Service(session)

    print("a round's experience arrives")
    start_rank = career.rank
    service.add_experience(FakePersona.persona_id, 9845)
    check("the career gained levels", career.rank > start_rank, True)
    # one award that crosses several levels is one rank up, since
    # RankUpStatus names where it came from and where it got to
    check("the jump was recorded once", len(career.rank_ups), 1)
    check("it spans the whole jump",
          career.rank_ups[0][:2], (start_rank, career.rank))
    check("acknowledged still trails the new rank",
          career.acknowledged_rank < career.rank, True)

    print("the menu asks where it stands")
    status = service.rank_status(session)
    body = fields_of(status)
    player = fields_of(body[1][0])
    entry = fields_of(player[2][0])
    check("current level is the new rank", entry[2][0], career.rank)
    check("acknowledged level trails it, so a rank up is pending",
          entry[3][0], career.acknowledged_rank)

    print("the rank up goes out on the stream the client holds open")
    gate = Gateway()
    gate.services.progression = service
    opened = gate.stream_open(Gateway.RANK_UPS, b"", session)
    check("it opens the way EA opens it", opened[0], b"\x12\x00")
    check("one message for the award", len(opened), 2)
    first = fields_of(opened[1])
    check("the level is in field 1, and the status is left out",
          sorted(first), [1])
    inner = fields_of(first[1][0])
    check("it names the level left behind", inner[2][0], start_rank)
    check("it names the level reached", inner[3][0], career.rank)
    check("the client works out the real experience from it",
          shown_experience(inner), career.experience)
    check("it carries a timestamp", 7 in inner, True)
    check("collecting clears the queue", career.rank_ups, [])
    check("collecting acknowledges the rank",
          career.acknowledged_rank, career.rank)

    print("and stays quiet afterwards")
    check("a second poll hands over nothing",
          gate.stream_poll(Gateway.RANK_UPS, session), [])
    status = fields_of(service.rank_status(session))
    entry = fields_of(fields_of(status[1][0])[2][0])
    check("acknowledged now matches current", entry[3][0], entry[2][0])

    print("experience inside a level moves the bar")
    service.add_experience(FakePersona.persona_id, 40)
    service.add_experience(FakePersona.persona_id, 60)
    pushed = gate.stream_poll(Gateway.RANK_UPS, session)
    check("two awards between polls are one message", len(pushed), 1)
    inner = fields_of(fields_of(pushed[0])[1][0])
    check("the level stays, so nothing is celebrated",
          (inner[2][0], inner[3][0]), (career.rank, career.rank))
    check("and the bar follows", shown_experience(inner), career.experience)
    check("then it is quiet again",
          gate.stream_poll(Gateway.RANK_UPS, session), [])

    print("a level gained survives a restart")
    service.add_experience(FakePersona.persona_id, 5000)
    pending = len(career.rank_ups)
    reloaded = from_dict(to_dict(career))
    check("the pending rank ups were written and read back",
          len(reloaded.rank_ups), pending)
    check("acknowledged survived too",
          reloaded.acknowledged_rank, career.acknowledged_rank)

    print("an older career file stays quiet")
    stored = to_dict(career)
    stored.pop("acknowledged_rank")
    stored.pop("rank_ups")
    old = from_dict(stored)
    check("it starts already acknowledged", old.acknowledged_rank, old.rank)
    check("with nothing to celebrate", old.rank_ups, [])

    print(f"\n{len(PASSED)} passed, {len(FAILED)} failed")
    for label in FAILED:
        print(f"  failed: {label}")
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
