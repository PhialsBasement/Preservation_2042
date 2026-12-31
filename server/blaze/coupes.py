"""Glacier playlists ("coupes"), read for what a match needs.

A coupe is Glacier's mix: an experience with a blueprint whose
levels are the rotation. It is a content record lifted out of the
scheduled menu, and it answers the same questions a Kingston mix
does, so the match machinery takes either.

    coupe id    experienceId_blueprintId_hash
    3           experience name
    5           blueprint: 1 id, 2 name, 6.1 levels
    level       1 map, 2 level location, 5 team seats, 7 settings
"""
from ..protobuf.codec import Message, ProtobufError

# the game mode every Glacier level location runs under
UNSET_MODE = "unset"
SEAT_COUNT = 5


class Coupe:
    """A playlist, with the Mix interface create_match reads."""

    def __init__(self, coupe_id: str, record: Message):
        self.mix_id = coupe_id
        self.record = record
        self.name = record.text(3)
        blueprint = record.message(5) or Message()
        self.blueprint_id = blueprint.text(1)
        self.blueprint = blueprint
        self.rotation = []
        levels = blueprint.message(6) or Message()
        for raw in levels.get(1):
            level = Message.parse(bytes(raw))
            self.rotation.append({
                "map": level.text(1),
                "mode": UNSET_MODE,
                "variant": level.text(2),
                "rounds": 1,
                "players": _per_team(level),
            })

    def entry(self, index: int) -> dict:
        if not self.rotation:
            return {"map": "", "mode": UNSET_MODE, "variant": "",
                    "rounds": 1, "players": 0}
        return self.rotation[index % len(self.rotation)]

    def factions(self) -> list:
        """Factions are the server's to pick; a coupe names none."""
        return []

    def maps(self) -> list:
        return [entry["map"] for entry in self.rotation]


def _per_team(level: Message) -> int:
    """Seats per team, the most any team of the level is given."""
    seats = level.message(SEAT_COUNT)
    most = 0
    for raw in (seats.get(1) if seats is not None else []):
        try:
            team = Message.parse(bytes(raw))
        except ProtobufError:
            continue
        most = max(most, team.first(2, 0))
    return most


def load_coupe(content, coupe_id: str):
    """The coupe the client queued for, if the content holds it."""
    if content is None or not coupe_id:
        return None
    record = content.get("coupes", coupe_id)
    if record is None:
        return None
    return Coupe(coupe_id, Message.parse(record.payload))


def coupe_by_blueprint(content, blueprint_id: str):
    """The coupe whose blueprint this is, for getArena."""
    for record in (content.list("coupes") if content is not None else []):
        coupe = Coupe(record.identifier, Message.parse(record.payload))
        if coupe.blueprint_id == blueprint_id:
            return coupe
    return None
