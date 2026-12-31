"""Matchmaking: turn a scenario request into a match.

The client asks for a scenario by name and names the mix it wants.
That mix is a preserved record, and it carries the whole answer: the
map rotation, the mode and its variant, the round count, the player
count and the faction ids per team. So the match is built from
content rather than from a table of constants.

The attribute notifications EA sends while a match comes up are
reproduced from the same record, which is why `currentMapIndex`
agrees with the level name.
"""
import re

from ..content.codec import decode

LEVELS = "DESIRED_LEVELS"
LAYERS = "DESIRED_LEVELLOCATION"

FACTION_SETTING = "FactionID_PerTeam"
SIGN_BIT = 1 << 63
UINT64 = 1 << 64


def _as_signed(value: int) -> int:
    """Faction ids are stored unsigned but sent signed."""
    value &= UINT64 - 1
    return value - UINT64 if value & SIGN_BIT else value


def _first(node, name):
    for entry in node.entries:
        if entry.name == name:
            return entry.value
    return None


def _all(node, name) -> list:
    return [entry.value for entry in node.entries if entry.name == name]


class Mix:
    """A preserved mix, read for what a match needs."""

    def __init__(self, mix_id: str, node):
        self.mix_id = mix_id
        self.node = node
        self.name = _first(node, "name") or ""
        self.rotation = []
        block = _first(node, "f10")
        for entry in (_all(block, "rotation") if block else []):
            self.rotation.append({
                "map": _first(entry, "map") or "",
                "mode": _first(entry, "mode") or "",
                "variant": _first(entry, "mode_variant") or "",
                "rounds": _first(entry, "rounds") or 1,
                "players": _first(entry, "max_players") or 0,
            })

    def entry(self, index: int) -> dict:
        if not self.rotation:
            return {"map": "", "mode": self.name, "variant": "",
                    "rounds": 1, "players": 0}
        return self.rotation[index % len(self.rotation)]

    def playlist(self) -> str:
        """EA's tag for the playlist, such as breakthroughpvevp.

        Solo/co-op and standard Breakthrough share a mode and a
        name, so this is what tells them apart.
        """
        node = self.node
        for step in ("f14", "f1", "f1", "f1"):
            node = _first(node, step) if hasattr(node, "entries") else None
        return node if isinstance(node, str) else ""

    def factions(self) -> list:
        """Faction id per team, in team order."""
        for setting in _all(self.node, "settings"):
            if _first(setting, "key") != FACTION_SETTING:
                continue
            value = _first(setting, "value")
            block = _first(value, "f8") if value else None
            found = []
            for pair in (_all(block, "f3") if block else []):
                found.append(_as_signed(_first(pair, "f2") or 0))
            return found
        return []


def _names(value) -> list:
    """The names in a search attribute, without folders or case."""
    parts = value if isinstance(value, list) else re.split(r"[,;]",
                                                           str(value or ""))
    names = (str(part).strip().rpartition("/")[2].lower() for part in parts)
    return [name for name in names if name]


def asked_maps(wanted: dict) -> list:
    """The maps a player picked in the menu; none means any will do."""
    return _names(wanted.get(LEVELS))


def asked_index(mix, wanted: dict):
    """Where the picked map sits in the mix's rotation, or None.

    A map can be there several times with different layers, so one that
    also has the picked layer goes first.
    """
    maps, layers = asked_maps(wanted), _names(wanted.get(LAYERS))
    found = [index for index, entry in enumerate(mix.rotation)
             if entry["map"].lower() in maps]
    exact = [index for index in found
             if mix.rotation[index]["variant"].lower() in layers]
    return next(iter(exact or found), None)


def load_mix(content, mix_id: str):
    """The mix record the client asked for, if we preserved it."""
    if content is None or not mix_id:
        return None
    record = content.get("mixes", mix_id)
    if record is None:
        return None
    return Mix(mix_id, decode("mixes", record.payload))
