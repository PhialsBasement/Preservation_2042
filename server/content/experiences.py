"""An experience: what a match plays by beyond its map and settings.

Each is a folder in data/experiences, made by the build in scripting/:

    script.lua   what the match server runs
    texts.json   every text the script shows, as a list

EA's backend sent a mode's rules to the match server and the players
inside the Arena. This puts an experience in the same place. The texts go
where the rules went, as a player's game only shows texts it was sent. The
script goes behind them in a field of our own, which the match server's
DLL takes off before anything else reads the Arena.
"""
import json

from ..paths import DATA
from ..protobuf.codec import Field, Message, WireType
from .arena import ArenaError

FOLDER = DATA / "experiences"
# the DLL reads no more than this, settings included
MAX_BYTES = 1 << 20

# StreamedArena and StreamedMod field numbers
ARENA_MOD = 3
MOD_INFLATED_SIZE = 2
MOD_TEXT = 3
# ours, and always the last one
ARENA_SCRIPT = 100
# -1 as protobuf writes it, which is what EA sent for "not compressed"
NOT_INFLATED = (1 << 64) - 1


def exists(name: str) -> bool:
    return (FOLDER / name / "script.lua").is_file()


def _texts(path) -> str:
    """The texts as the JSON a player's game collects them from."""
    texts = json.loads(path.read_text(encoding="utf-8")) \
        if path.is_file() else []
    if not isinstance(texts, list) or \
            not all(isinstance(text, str) for text in texts):
        raise ArenaError(f"{path} should be a list of texts")
    return json.dumps({"texts": texts})


def attach(raw: bytes, name: str, script: bool) -> bytes:
    """That Arena, or none, with an experience's texts in it, and with
    its script when it is for the match server."""
    if not exists(name):
        return raw
    folder = FOLDER / name
    try:
        mod = Message()
        mod.set(MOD_INFLATED_SIZE, NOT_INFLATED, WireType.VARINT)
        mod.set_text(MOD_TEXT, _texts(folder / "texts.json"))
        source = (folder / "script.lua").read_text(encoding="utf-8")
    except (OSError, ValueError) as error:
        raise ArenaError(f"experience {name}: {error}") from None
    fields = [field for field in Message.parse(raw).fields
              if field.number != ARENA_MOD]
    fields.append(Field(ARENA_MOD, WireType.LENGTH, mod.to_bytes()))
    if script:
        fields.append(Field(ARENA_SCRIPT, WireType.LENGTH,
                            source.encode("utf-8")))
    whole = Message(fields).to_bytes()
    if len(whole) > MAX_BYTES:
        raise ArenaError(f"experience {name}: {len(whole)} bytes, "
                         f"the DLL reads {MAX_BYTES}")
    return whole
