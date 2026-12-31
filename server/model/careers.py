"""Careers on disk, so progression outlives the process.

Rank, wallet, purchases and saved kits are the one part of this
server nobody can recover from a capture: they are what a person
did. Holding them in memory alone means a restart hands the player
a stranger's starting state, which defeats preserving the game at
all.

One file per persona, written atomically, in plain JSON so a career
can be read and edited by hand. Values the wire carries as protobuf
are stored base64, because that is what they are: opaque records the
client authored.
"""
import base64
import json
import threading
from pathlib import Path

from .player import (Career, DogTag, Friend, License, Loadout,
                     LoadoutSlot, VoipConsent, default_wallet)

# 2 keeps the kits in the order the client saved them
VERSION = 2


def _pack(raw) -> str:
    """Bytes, or a protobuf message, as text."""
    if raw is None:
        return ""
    if not isinstance(raw, (bytes, bytearray)):
        raw = raw.to_bytes()
    return base64.b64encode(bytes(raw)).decode("ascii")


def _unpack(text: str) -> bytes:
    return base64.b64decode(text) if text else b""


def _tag_out(tag: DogTag) -> dict:
    return {
        "tag_id": tag.tag_id,
        "definition_id": tag.definition_id,
        "victim_id": tag.victim_id,
        "victim_name": tag.victim_name,
        "count": tag.count,
        "taken_at": tag.taken_at,
        "nanos": tag.nanos,
        "sequence": tag.sequence,
    }


def _tag_in(data: dict) -> DogTag:
    return DogTag(
        tag_id=data.get("tag_id", ""),
        definition_id=data.get("definition_id", ""),
        victim_id=int(data.get("victim_id", 0)),
        victim_name=data.get("victim_name", ""),
        count=int(data.get("count", 1)),
        taken_at=int(data.get("taken_at", 0)),
        nanos=int(data.get("nanos", 0)),
        sequence=int(data.get("sequence", 0)),
    )


def _loadout_out(loadout: Loadout) -> dict:
    return {
        "id": loadout.loadout_id,
        "version": loadout.version,
        "groups": [[{"index": slot.index, "item_id": slot.item_id}
                    for slot in group] for group in loadout.groups],
    }


def _loadout_in(loadout_id: str, data: dict) -> Loadout:
    groups = [[LoadoutSlot(index=int(slot.get("index", 0)),
                           item_id=slot.get("item_id", ""))
               for slot in group]
              for group in data.get("groups") or []]
    return Loadout(loadout_id=loadout_id,
                   version=int(data.get("version", 0)),
                   groups=groups)


def _friend_out(friend: Friend) -> dict:
    return {
        "persona_id": friend.persona_id,
        "display_name": friend.display_name,
        "alias": friend.alias,
        "metadata": _pack(friend.metadata),
    }


def _friend_in(data: dict) -> Friend:
    return Friend(persona_id=int(data.get("persona_id", 0)),
                  display_name=data.get("display_name", ""),
                  alias=data.get("alias", ""),
                  metadata=_unpack(data.get("metadata", "")))


def to_dict(career: Career) -> dict:
    """A career as stored."""
    return {
        "version": VERSION,
        "rank": career.rank,
        "experience": career.experience,
        "acknowledged_rank": career.acknowledged_rank,
        "rank_ups": [list(entry) for entry in career.rank_ups],
        "wallet": dict(career.wallet),
        "licenses": [{"name": entry.name, "expires_at": entry.expires_at}
                     for entry in career.licenses],
        "stats": dict(career.stats),
        "dog_tags": [_tag_out(tag) for tag in career.dog_tags],
        "owned_items": list(career.owned_items),
        # a list, because the client is given these in order and
        # takes the first as the one the player is wearing
        "loadouts": [_loadout_out(value)
                     for value in career.loadouts.values()],
        "kits": list(career.kits),
        "default_loadout_id": career.default_loadout_id,
        "progress_loadout_id": career.progress_loadout_id,
        "consent": {
            "recording": career.consent.recording,
            "moderation": career.consent.moderation,
            "transcription": career.consent.transcription,
        },
        "cross_play": career.cross_play,
        "user_bits": _pack(career.user_bits),
        "friends": [_friend_out(entry) for entry in career.friends],
        "blocked": [_friend_out(entry) for entry in career.blocked],
        "followed_hosts": [_pack(raw) for raw in career.followed_hosts],
        "quest_progress": [_pack(raw) for raw in career.quest_progress],
        "progress_items": [_pack(raw) for raw in career.progress_items],
        "last_played": _pack(career.last_played),
        "last_played_characters": list(career.last_played_characters),
        "pending_events": [_pack(event)
                           for event in career.pending_events],
        "event_offset": career.event_offset,
        "inventory_revision": career.inventory_revision,
        "updated_at": career.updated_at,
        "extras": dict(career.extras),
    }


def from_dict(data: dict) -> Career:
    """A stored career, back as the model object."""
    career = Career()
    career.rank = int(data.get("rank", career.rank))
    career.experience = int(data.get("experience", 0))
    # a career written before rank ups were kept has seen its
    # own rank already, so it starts quiet rather than replaying
    career.acknowledged_rank = int(data.get("acknowledged_rank",
                                            career.rank))
    career.rank_ups = [tuple(int(part) for part in entry)
                       for entry in (data.get("rank_ups") or [])
                       if len(entry) == 3]
    # the stored ledger order is kept, since the wallet reply lists
    # currencies in it. a currency the file predates is appended
    wallet = {name: int(value)
              for name, value in (data.get("wallet") or {}).items()}
    for name, value in default_wallet().items():
        wallet.setdefault(name, value)
    career.wallet = wallet
    licences = data.get("licenses")
    if licences is not None:
        career.licenses = [License(entry.get("name", ""),
                                   int(entry.get("expires_at", 0)))
                           for entry in licences]
    career.stats = {name: int(value)
                    for name, value in (data.get("stats") or {}).items()}
    career.dog_tags = [_tag_in(entry) for entry in data.get("dog_tags") or []]
    career.owned_items = list(data.get("owned_items") or [])
    stored = data.get("loadouts") or []
    if isinstance(stored, dict):
        # version 1 keyed kits by id, which json then sorted, so the
        # order the client saved them in was lost
        pairs = sorted(stored.items())
    else:
        pairs = [(entry.get("id", ""), entry) for entry in stored]
    career.loadouts = {key: _loadout_in(key, value)
                       for key, value in pairs if key}
    career.kits = list(data.get("kits") or [])
    career.default_loadout_id = data.get("default_loadout_id", "")
    career.progress_loadout_id = data.get("progress_loadout_id", "")
    consent = data.get("consent") or {}
    career.consent = VoipConsent(
        recording=bool(consent.get("recording", True)),
        moderation=bool(consent.get("moderation", True)),
        transcription=bool(consent.get("transcription", True)))
    career.cross_play = bool(data.get("cross_play", True))
    career.user_bits = _unpack(data.get("user_bits", ""))
    career.friends = [_friend_in(entry) for entry in data.get("friends") or []]
    career.blocked = [_friend_in(entry) for entry in data.get("blocked") or []]
    career.followed_hosts = [_unpack(raw)
                             for raw in data.get("followed_hosts") or []]
    career.quest_progress = [_unpack(raw)
                             for raw in data.get("quest_progress") or []]
    career.progress_items = [_unpack(raw)
                             for raw in data.get("progress_items") or []]
    career.last_played = _unpack(data.get("last_played", ""))
    career.last_played_characters = list(
        data.get("last_played_characters") or [])
    career.pending_events = [_unpack(raw)
                             for raw in data.get("pending_events") or []]
    career.event_offset = int(data.get("event_offset", 0))
    career.inventory_revision = data.get("inventory_revision", "")
    career.updated_at = int(data.get("updated_at", 0))
    career.extras = dict(data.get("extras") or {})
    return career


class CareerStore:
    """Careers on disk, one file per persona.

    A save is skipped when nothing has changed the career since the
    last one, which is what makes an autosave loop cheap enough to
    run while a match is in progress.
    """

    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()
        self.saved = {}

    def file_for(self, persona_id) -> Path:
        return self.path / f"{int(persona_id)}.json"

    def load(self, persona_id):
        """The stored career for a persona, or nothing."""
        source = self.file_for(persona_id)
        if not source.exists():
            return None
        try:
            with open(source) as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            print(f"career {source} unreadable, starting fresh: {error}")
            return None
        career = from_dict(data)
        self.saved[int(persona_id)] = career.revision
        return career

    def save(self, persona_id, career) -> bool:
        """Write a career, unless nothing has touched it."""
        key = int(persona_id)
        if career is None or career.revision == self.saved.get(key, 0):
            return False
        target = self.file_for(key)
        payload = json.dumps(to_dict(career), indent=2, sort_keys=True)
        with self.lock:
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_suffix(".tmp")
            with open(tmp, "w") as out:
                out.write(payload)
            tmp.replace(target)
        self.saved[key] = career.revision
        return True

    def forget(self, persona_id):
        """Stop tracking a persona, so its next save writes."""
        self.saved.pop(int(persona_id), None)
