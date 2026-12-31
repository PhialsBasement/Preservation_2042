"""Who the player is.

This is the single source of truth behind three different wire
formats: the Blaze login reply, the gRPC identity services, and the
OAuth token payload. Renaming a persona here changes all three,
which is the whole reason the server constructs replies instead of
replaying them.
"""
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path


PLATFORM_PC = 4


@dataclass
class Account:
    """An EA account. Ids are ours to assign on a private server."""

    nucleus_id: int = 1_000_100_000_001
    country: str = "US"
    locale: str = "enUS"
    platform_name: str = "STEAM"
    platform_account_id: str = ""

    @property
    def locale_code(self) -> int:
        """Blaze carries the locale as four packed ASCII bytes."""
        text = (self.locale + "\0\0\0\0")[:4]
        return int.from_bytes(text.encode("ascii"), "big")

    @property
    def country_code(self) -> int:
        """Country as two packed ASCII bytes."""
        text = (self.country + "\0\0")[:2]
        return int.from_bytes(text.encode("ascii"), "big")


@dataclass
class Persona:
    """The in game identity: what other players see."""

    persona_id: int = 1_000_000_100_001
    name: str = "Nomad"
    namespace: str = "cem_ea_id"
    platform: int = PLATFORM_PC
    is_primary: bool = True


@dataclass
class Session:
    """One authenticated connection.

    The session key is echoed back to the client in Fire2 metadata,
    so it is generated per session rather than replayed.
    """

    account: Account = field(default_factory=Account)
    persona: Persona = field(default_factory=Persona)
    session_key: str = ""
    access_token: str = ""
    connected: bool = False
    career: "Career" = None
    session_id: str = ""
    hardware_flags: int = 0
    # the build the client says it runs, when it says so
    client_version: str = ""
    # the game protocol version the gateway settled on with it
    protocol_version: str = ""
    # a dedicated server logs in like a player, and has
    # no career anyone would want kept
    is_server: bool = False
    # Blaze::Util::TelemetryOpt, opted out until the client says
    telemetry_opt: int = 0
    # Authentication opt ins, by name
    opt_ins: dict = field(default_factory=dict)

    def __post_init__(self):
        if self.career is None:
            from .player import Career
            self.career = Career()

    @property
    def blaze_id(self) -> int:
        return self.persona.persona_id

    @property
    def display_name(self) -> str:
        return self.persona.name


@dataclass
class PlayerDirectory:
    """Who each client is, kept stable across launches.

    The Blaze login carries no identity at all: every platform field
    arrives empty and only a one time auth code is set. So a login
    claims the lowest free slot, and the gRPC auth call that follows
    a second later names the platform account behind it. That pairing
    is written to disk, so the same account gets the same persona on
    every later launch instead of being renumbered by connect order.

    A slot is released when its connection closes, which is what
    stops a night of relaunches from walking a player up to Nomad_12.
    """

    path: Path = None
    base_persona_id: int = 0
    base_nucleus_id: int = 0
    base_name: str = "Nomad"
    accounts: dict = field(default_factory=dict)
    held: dict = field(default_factory=dict)
    lock: object = field(default_factory=threading.Lock)
    # where careers live, so an identity with progression behind it
    # is never handed to somebody new
    careers: object = None

    def __post_init__(self):
        if not self.base_persona_id:
            self.base_persona_id = Persona().persona_id
        if not self.base_nucleus_id:
            self.base_nucleus_id = Account().nucleus_id
        self.load()

    def load(self):
        if self.path is None:
            return
        source = Path(self.path)
        if source.exists():
            try:
                with open(source) as handle:
                    stored = json.load(handle)
            except (OSError, ValueError) as error:
                print(f"player directory unreadable, starting "
                      f"empty: {error}")
                return
            if isinstance(stored, dict):
                self.accounts = stored.get("accounts", stored)

    def save(self):
        """Write the file, atomically and per writer.

        Several connections register at once, so the temporary name
        carries the writing thread: one shared name meant two
        writers replacing the same file and the loser failing on a
        path that was already gone.
        """
        if self.path is None:
            return
        target = Path(self.path)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        with open(tmp, "w") as out:
            json.dump({"accounts": self.accounts}, out, indent=2,
                      sort_keys=True)
        tmp.replace(target)

    def claim(self, holder) -> int:
        """The lowest slot nobody is using, taken by this holder."""
        with self.lock:
            slot = 0
            while slot in self.held:
                slot += 1
            self.held[slot] = holder
            return slot

    def release(self, slot: int, holder=None):
        """Give a seat back, unless someone else has taken it."""
        with self.lock:
            if slot in self.held:
                held = self.held[slot]
                if held is None or holder is None or held is holder:
                    del self.held[slot]

    def name_for(self, slot: int) -> str:
        return self.base_name if slot == 0 else f"{self.base_name}_{slot + 1}"

    def persona_for(self, slot: int) -> Persona:
        return Persona(persona_id=self.base_persona_id + slot,
                       name=self.name_for(slot))

    def account_for(self, slot: int) -> Account:
        return Account(nucleus_id=self.base_nucleus_id + slot)

    def stored(self, key: str) -> dict:
        return self.accounts.get(str(key), {})

    def bind(self, key: str, platform: str, slot: int,
             name: str = "") -> dict:
        """Record which platform account a claimed slot belongs to.

        A name already stored for the account wins, so renaming a
        player in the file survives every later launch. An account
        nobody has seen before takes the lowest identity no other
        account holds, which is what keeps two clients registering
        at once from sharing one persona.
        """
        if not key:
            return {}
        key = str(key)
        with self.lock:
            entry = dict(self.accounts.get(key, {}))
            if not entry.get("persona_id"):
                index = self._free_index()
                entry["persona_id"] = self.base_persona_id + index
                entry["nucleus_id"] = self.base_nucleus_id + index
                entry.setdefault("name", name or self.name_for(index))
            entry.setdefault("name", name or self.name_for(slot))
            entry.setdefault("nucleus_id", self.base_nucleus_id + slot)
            # the seat an account owns is the one it first sat in. a
            # second client of the same account (the server's own menu
            # client) keeps its seat without stealing the pairing
            owned = entry.get("slot")
            if owned is None or owned == slot or owned not in self.held:
                entry["slot"] = slot
            entry["platform"] = platform or entry.get("platform", "")
            entry.setdefault("first_seen", int(time.time()))
            entry["last_seen"] = int(time.time())
            changed = self.accounts.get(key) != entry
            self.accounts[key] = entry
            if changed:
                self.save()
            return entry

    def _free_index(self) -> int:
        """The lowest identity offset nobody holds.

        A career file with no account behind it is somebody's
        progression from an earlier run, so a new player is given
        the next identity rather than inheriting that one.
        """
        used = {int(entry["persona_id"]) - self.base_persona_id
                for entry in self.accounts.values()
                if entry.get("persona_id")}
        index = 0
        while index in used or self._has_career(index):
            index += 1
        return index

    def _has_career(self, index: int) -> bool:
        """Is progression already stored under this identity?"""
        store = self.careers
        if store is None:
            return False
        try:
            return store.file_for(self.base_persona_id + index).exists()
        except (OSError, ValueError, TypeError):
            return False
