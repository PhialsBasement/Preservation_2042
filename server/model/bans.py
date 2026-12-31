"""Bans that outlive a match.

A game's own banned list dies with the game, so a ban given by an
admin is kept here instead and checked when a player asks for a
seat. A ban names the server it was given on, the way EA scopes
one to a serverId, and a ban with no server named holds
everywhere this backend serves.
"""
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

EVERYWHERE = ""


@dataclass
class Ban:
    """One banned player on one server, or on all of them."""

    persona_id: int
    name: str = ""
    reason: str = ""
    at: float = 0.0
    by: str = "rcon"
    server: str = EVERYWHERE

    @property
    def key(self) -> tuple:
        return (self.server, self.persona_id)

    @property
    def where(self) -> str:
        return self.server or "every server"

    def as_dict(self) -> dict:
        return {"persona_id": self.persona_id, "name": self.name,
                "reason": self.reason, "at": self.at, "by": self.by,
                "server": self.server}


@dataclass
class BanStore:
    """Every ban, keyed by the server it was given on."""

    path: object = None
    entries: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.path is not None:
            self.path = Path(self.path)
            self.load()

    def load(self) -> int:
        """Read the file, tolerating one that is absent or broken."""
        if self.path is None or not self.path.exists():
            return 0
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            print(f"bans: {self.path} unreadable, starting empty: {error}")
            return 0
        for item in raw if isinstance(raw, list) else []:
            try:
                ban = Ban(persona_id=int(item["persona_id"]),
                          name=str(item.get("name", "")),
                          reason=str(item.get("reason", "")),
                          at=float(item.get("at", 0.0)),
                          by=str(item.get("by", "rcon")),
                          server=str(item.get("server", EVERYWHERE)))
            except (KeyError, TypeError, ValueError):
                continue
            self.entries[ban.key] = ban
        return len(self.entries)

    def save(self) -> bool:
        """Write the file, saying plainly when it cannot be written."""
        if self.path is None:
            return False
        listed = [ban.as_dict() for ban in self.entries.values()]
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(listed, indent=2) + "\n")
            tmp.replace(self.path)
        except OSError as error:
            print(f"bans: {self.path} unwritable: {error}")
            return False
        return True

    def add(self, persona_id: int, name: str = "", reason: str = "",
            by: str = "rcon", server: str = EVERYWHERE) -> Ban:
        ban = Ban(persona_id=int(persona_id), name=name, reason=reason,
                  at=time.time(), by=by, server=server or EVERYWHERE)
        self.entries[ban.key] = ban
        self.save()
        return ban

    def remove(self, persona_id: int, server: str = None) -> int:
        """Lift bans on this persona, on one server or on all."""
        gone = 0
        for key in list(self.entries):
            if key[1] != int(persona_id):
                continue
            if server is not None and key[0] != (server or EVERYWHERE):
                continue
            self.entries.pop(key)
            gone += 1
        if gone:
            self.save()
        return gone

    def has(self, persona_id: int, server: str = EVERYWHERE) -> bool:
        """Is this player banned here, or everywhere?"""
        return self.get(persona_id, server) is not None

    def get(self, persona_id: int, server: str = EVERYWHERE):
        """The ban that keeps this player out, if one does."""
        pid = int(persona_id)
        found = self.entries.get((EVERYWHERE, pid))
        if found is not None:
            return found
        if not server:
            return None
        return self.entries.get((server, pid))

    def find(self, text: str) -> list:
        """Bans matching a persona id or a name, loosely."""
        text = (text or "").strip()
        if not text:
            return []
        if text.isdigit():
            wanted = int(text)
            listed = [ban for ban in self.entries.values()
                      if ban.persona_id == wanted]
            if listed:
                return listed
        lowered = text.lower()
        exact = [ban for ban in self.entries.values()
                 if ban.name.lower() == lowered]
        if exact:
            return exact
        return [ban for ban in self.entries.values()
                if lowered in ban.name.lower()]

    def all(self) -> list:
        return sorted(self.entries.values(), key=lambda ban: ban.at)
