"""Player state: what a career holds.

Every value the menu shows about a player lives here, so changing a
balance, granting a licence or clearing statistics is a change to
this model rather than to a captured reply. Defaults reproduce the
account in the reference capture, which keeps the observed values
available as a starting point without hard coding them into a codec.
"""
import time
from dataclasses import dataclass, field

SEASONS = 10

BASE_CURRENCIES = ("COINS", "GRIND", "PREMIUM")

# what a career starts with. PREMIUM is the BFC the store prices
# are quoted in, so that is the balance the menu counter shows.
# these are this server's choice rather than preserved values
STARTING_BALANCES = {"PREMIUM": 50000}

# how far a save moves a loadout version, as observed
STEP_QUOTED = 20
STEP_UNQUOTED = 5


def default_wallet() -> dict:
    """A balance per currency, including the per season ledgers."""
    balances = {name: 0 for name in BASE_CURRENCIES}
    for season in range(1, SEASONS + 1):
        for kind in ("XP", "PRESTIGE", "PROGRESSION"):
            balances[f"S{season:02d}_{kind}"] = 0
    return balances


@dataclass
class License:
    """An entitlement. A zero expiry means it never lapses."""

    name: str
    expires_at: int = 0


def default_licenses() -> list:
    """What a full account holds, with the observed expiries."""
    return [
        License("kingston_gating_int"),
        License("standard-edition-license", 1741576920),
        License("player-rank-over-10"),
        License("ea_play_standard", 1789040400),
    ]


@dataclass
class DogTag:
    """A trophy taken from another player."""

    tag_id: str
    definition_id: str
    victim_id: int = 0
    victim_name: str = ""
    count: int = 1
    taken_at: int = 0
    nanos: int = 0
    sequence: int = 0


@dataclass
class LoadoutSlot:
    """One equipped thing, at a fixed position in its group."""

    index: int
    item_id: str


@dataclass
class Loadout:
    """A saved kit.

    Slots arrive in groups, which is how the client separates the
    weapon, gadget and appearance sections of one kit. The version
    is owned by the server: the client sends back the one it holds
    and is given the new one after a save.
    """

    loadout_id: str
    version: int = 0
    groups: list = field(default_factory=list)

    def apply(self, groups) -> "Loadout":
        """Replace the equipped slots with the ones supplied."""
        self.groups = [list(group) for group in groups]
        return self

    def bump(self, held: int = 0) -> int:
        """Advance from the version the client quoted.

        The client keeps its own counter and quotes the same value
        again on every launch, so the new version is derived from
        what it sent rather than from a counter kept here. Treating
        a lower number as stale rejects the client forever and
        hands back an older kit, which is how a saved gun was lost.

        A save quoting a version advances by twenty, one quoting
        none by five. Both strides come from the captured saves.
        """
        step = STEP_QUOTED if held else STEP_UNQUOTED
        base = int(held) if held else self.version
        self.version = base + step
        return self.version

    def slots(self) -> list:
        return [slot for group in self.groups for slot in group]


@dataclass
class VoipConsent:
    recording: bool = True
    moderation: bool = True
    transcription: bool = True


@dataclass
class Career:
    """One player's progression, inventory and social state."""

    rank: int = 1
    experience: int = 0
    # the last level the client was told about. while it trails
    # rank, the menu has a rank up it has yet to celebrate
    acknowledged_rank: int = 1
    # levels gained since the client last collected them, each
    # as (previous level, new level, when)
    rank_ups: list = field(default_factory=list)
    # experience the client has yet to hear about. it asks for
    # its status after logging in, so this one is never saved
    experience_moved: bool = False
    wallet: dict = field(default_factory=default_wallet)
    licenses: list = field(default_factory=default_licenses)
    stats: dict = field(default_factory=dict)
    dog_tags: list = field(default_factory=list)
    owned_items: list = field(default_factory=list)
    loadouts: dict = field(default_factory=dict)
    kits: list = field(default_factory=list)
    default_loadout_id: str = ""
    progress_loadout_id: str = ""
    consent: VoipConsent = field(default_factory=VoipConsent)
    cross_play: bool = True
    user_bits: bytes = b""
    friends: list = field(default_factory=list)
    blocked: list = field(default_factory=list)
    followed_hosts: list = field(default_factory=list)
    quest_progress: list = field(default_factory=list)
    progress_items: list = field(default_factory=list)
    last_played: bytes = b""
    last_played_characters: list = field(default_factory=list)
    # events the client has yet to collect, and the
    # running offset it uses to ask for newer ones
    pending_events: list = field(default_factory=list)
    event_offset: int = 0
    inventory_revision: str = ""
    updated_at: int = 0
    # counts changes rather than dating them, so two
    # edits in one second are still two changes
    revision: int = 0
    # state only one title keeps, as plain JSON: Glacier's slot
    # loadouts, player card and licence grant times live here
    extras: dict = field(default_factory=dict)

    def touch(self) -> int:
        self.revision += 1
        self.updated_at = int(time.time())
        return self.updated_at

    def balance(self, currency: str) -> int:
        return int(self.wallet.get(currency, 0))

    def credit(self, currency: str, amount: int) -> int:
        self.wallet[currency] = self.balance(currency) + int(amount)
        self.touch()
        return self.wallet[currency]

    def grant(self, name: str, expires_at: int = 0) -> License:
        for existing in self.licenses:
            if existing.name == name:
                existing.expires_at = expires_at
                self.touch()
                return existing
        licence = License(name, expires_at)
        self.licenses.append(licence)
        self.touch()
        return licence

    def holds(self, name: str) -> bool:
        return any(entry.name == name for entry in self.licenses)

    def set_stat(self, name: str, value: int) -> int:
        self.stats[name] = int(value)
        self.touch()
        return self.stats[name]

    def loadout(self, loadout_id: str) -> Loadout:
        """The kit with this id, created empty when new."""
        if loadout_id not in self.loadouts:
            self.loadouts[loadout_id] = Loadout(loadout_id)
        return self.loadouts[loadout_id]

    def add_dog_tag(self, tag: DogTag) -> DogTag:
        tag.sequence = len(self.dog_tags) + 1
        if not tag.taken_at:
            tag.taken_at = int(time.time())
        self.dog_tags.append(tag)
        self.touch()
        return tag


@dataclass
class Friend:
    """Another persona, as the friends list shows them."""

    persona_id: int
    display_name: str
    alias: str = ""
    metadata: bytes = b""

    def __post_init__(self):
        if not self.alias:
            self.alias = self.display_name
