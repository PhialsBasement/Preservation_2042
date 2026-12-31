"""Building a career from stored state.

A server needs to load a player who already exists, so this reads a
career out of the content store and hands back a model object. The
reference career preserved from the capture is loaded the same way
any saved career would be, which is what lets the constructed
replies be checked against the recorded ones.
"""
from ...model import Career, DogTag, Friend, LoadoutSlot
from ...model.player import License, STARTING_BALANCES
from ..schema import inventory as inventory_shape
from ..schema import progression as progression_shape
from ..schema import social as social_shape

REFERENCE = "reference"


class CareerService:
    """Loads and stores careers."""

    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content
        self.careers = {}

    def fresh(self) -> Career:
        """A new career: rank one, no history, and the starting
        balance this server chooses to hand out.

        Nothing here comes from the capture. It used to load the
        recorded wallet, and since rank is read off the season
        ledger, every new player arrived at the recorded player's
        rank holding the recorded player's money.
        """
        from ...title import GLACIER, current
        if current() is GLACIER:
            from ..glacier.career import fresh_career
            return fresh_career()
        career = Career()
        for currency, amount in STARTING_BALANCES.items():
            career.wallet[currency] = amount
        # the licences a new account holds. the other recorded ones
        # are the reference player's, and one of them unlocks card
        # items by edition, which a new player has yet to earn
        career.licenses = [License("kingston_gating_int"),
                           License("standard-edition-license")]
        return career

    def reference(self) -> Career:
        """The career preserved from the capture."""
        career = Career()
        # the recorded account held the whole catalogue, which
        # tools/verify_grpc.py confirms byte for byte
        career.owned_items = [record.identifier for record
                              in self.content.list("items")] \
            if self.content else []
        self._load_wallet(career)
        self._load_stats(career)
        self._load_dog_tags(career)
        self._load_friends(career)
        self._load_loadouts(career)
        career.followed_hosts = self._records_payloads(
            "reference_followed_hosts")
        career.quest_progress = self._records_payloads(
            "reference_quest_progress")
        career.progress_items = self._records_payloads("items_progress")
        return career

    def _records_payloads(self, collection: str) -> list:
        return [record.payload for record in self._records(collection)]

    def _load_loadouts(self, career: Career):
        """Read the recorded characters and the saved card.

        What the extractor filed as reference_loadouts is the last
        played character list: every id in it is an item in the
        catalogue, and EA sends them where its own parser expects
        lastPlayedCharacters.
        """
        for record in self._records("reference_loadouts"):
            ref = inventory_shape.LoadoutRef.read(record.payload)
            if ref.loadout_id:
                career.last_played_characters.append(ref.loadout_id)
        for record in self._records("reference_default_loadout"):
            ref = inventory_shape.LoadoutRef.read(record.payload)
            if ref.loadout_id:
                career.default_loadout_id = ref.loadout_id
        for record in self._records("progress_summary"):
            state = inventory_shape.LoadoutState.read(record.payload)
            if not state.loadout_id:
                continue
            loadout = career.loadout(state.loadout_id)
            loadout.version = state.version
            loadout.apply(self._read_groups(state.groups))
            career.progress_loadout_id = state.loadout_id

    def _read_groups(self, groups) -> list:
        read = []
        for raw in groups:
            group = inventory_shape.LoadoutGroup.read(raw)
            slots = []
            for entry in group.slots:
                slot = inventory_shape.LoadoutSlot.read(entry)
                slots.append(LoadoutSlot(index=slot.slot_index,
                                         item_id=slot.item_id))
            read.append(slots)
        return read

    def live(self) -> Career:
        """The career this server hosts.

        Progression is seeded from storage, but nothing arrives
        pre equipped: what a player has equipped is whatever they
        last saved, so a recorded kit never overwrites their own.
        """
        career = self.reference()
        for loadout in career.loadouts.values():
            loadout.groups = []
        return career

    def for_player(self, persona_id: int) -> Career:
        """The stored career for a player, created on first sight."""
        key = str(persona_id)
        if key not in self.careers:
            self.careers[key] = self.fresh()
        return self.careers[key]

    def _records(self, collection: str) -> list:
        return self.content.list(collection) if self.content else []

    def _load_wallet(self, career: Career):
        """Load balances, keeping the stored ledger order."""
        loaded = {}
        for record in self._records("reference_wallets"):
            entry = inventory_shape.WalletEntry.read(record.payload)
            if entry.currency:
                loaded[entry.currency] = entry.amount
        if not loaded:
            return
        for currency, amount in career.wallet.items():
            loaded.setdefault(currency, amount)
        career.wallet = loaded

    def _load_stats(self, career: Career):
        for record in self._records("reference_stats"):
            table = progression_shape.StatSet.read(record.payload)
            for raw in table.stats:
                stat = progression_shape.StatEntry.read(raw)
                if stat.name:
                    career.stats[stat.name] = stat.value

    def _load_dog_tags(self, career: Career):
        for record in self._records("reference_dogtags"):
            tag = inventory_shape.DogTag.read(record.payload)
            moment = inventory_shape.Moment.read(tag.taken_at)
            owner = inventory_shape.DogTagOwner.read(tag.owner)
            victim = inventory_shape.DogTagVictim.read(tag.victim)
            career.dog_tags.append(DogTag(
                tag_id=tag.tag_id,
                definition_id=tag.definition_id,
                victim_id=victim.player_id or owner.player_id,
                victim_name=owner.display_name,
                count=tag.count,
                taken_at=moment.seconds,
                nanos=moment.nanos,
                sequence=tag.sequence,
            ))

    def _load_friends(self, career: Career):
        for record in self._records("reference_friends"):
            entry = social_shape.FriendEntry.read(record.payload)
            persona = social_shape.PersonaRef.read(entry.persona)
            key = social_shape.PersonaKey.read(persona.key)
            identity = social_shape.PersonaId.read(key.id)
            career.friends.append(Friend(
                persona_id=int(identity.persona_id or 0),
                display_name=persona.display_name,
                alias=persona.alias,
                metadata=entry.metadata,
            ))
