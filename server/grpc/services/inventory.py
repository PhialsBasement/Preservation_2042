"""Wallets, owned items and dog tags.

The inventory reply is the clearest case for constructing rather
than replaying: which items a player owns is a decision this server
makes. Ownership comes from each item's own unlock condition, so
the reply is as long as the career has earned.
"""
import hashlib
import time
import uuid

from ...protobuf.codec import Message, WireType
from ..routing import RpcError, UNKNOWN
from ..schema import inventory as shape


def _outline(raw: bytes) -> str:
    """A one line sketch of a message whose shape is unknown."""
    from ...protobuf.codec import Message, ProtobufError, WireType
    try:
        message = Message.parse(raw)
    except ProtobufError:
        return raw.hex()[:64]
    parts = []
    for entry in message.fields:
        value = entry.value
        if entry.wire_type == WireType.LENGTH:
            try:
                text = value.decode("utf-8")
                shown = text if text.isprintable() else value.hex()[:24]
            except UnicodeDecodeError:
                shown = value.hex()[:24]
        else:
            shown = value
        parts.append(f"{entry.number}={shown}")
    return " ".join(parts)


def catalogue_revision(content) -> str:
    """The revision stamped on the content we are serving."""
    if not content:
        return ""
    record = content.get("meta", "content_revision")
    if record is None:
        return ""
    from ...content.codec import decode
    return decode("meta", record.payload).get("value", "")


class InventoryService:
    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content
        self._grants = {}
        # career id -> events the hosting server has yet to read
        self._server_events = {}
        # item id to configuration id, read from the catalogue once
        self._configured = None
        # quest families whose rewards are card items, read once
        self._card_families = None

    def wallets(self, session):
        """Every currency the career holds.

        A zero balance still names its currency, which is how the
        client learns the ledger exists before anything is earned.
        """
        career = session.career
        entries = []
        for currency, amount in career.wallet.items():
            if amount:
                entries.append(shape.WalletEntry.build(currency=currency,
                                                       amount=amount))
            else:
                entries.append(shape.WalletEntry.build(currency=currency))
        stamp = shape.WalletStamp.build(
            updated_at=career.updated_at or int(time.time()))
        return shape.GetPlayerWalletsResponse.build(wallets=entries,
                                                    stamp=stamp)

    def owned_item_ids(self, session) -> list:
        """The ids this career holds, in catalogue order.

        Ownership is worked out from each item's unlock condition
        against this career, so a new player starts with the base
        items and earns the rank, quest and season locked ones.
        Items the career lists outright are added to that set.
        """
        career = session.career
        if not self.content:
            return list(career.owned_items)
        key = (career.rank, len(career.quest_progress),
               tuple(sorted(entry.name for entry in career.licenses)))
        if self._grants.get("key") != key:
            self._grants = {"key": key, "ids": set(self._earned(career))}
        earned = self._grants["ids"]
        granted = set(career.owned_items)
        # a purchase adds to what the career earned. replacing
        # the set meant one purchase emptied the inventory
        return [record.identifier
                for record in self.content.list("items")
                if record.identifier in earned
                or record.identifier in granted]

    def _earned(self, career) -> list:
        """Every item whose unlock condition this career meets."""
        from ...content.codec import decode
        earned = []
        for record in self.content.list("items"):
            sources = decode("items", record.payload).get("sources")
            if sources is None or self._unlocked(sources, career):
                earned.append(record.identifier)
        return earned

    def _unlocked(self, sources, career) -> bool:
        """Read the unlock condition an item carries.

        EA stamps each owned item with where it came from:
        SID_UNKNOWN_SOURCE for the base items, SID_RANK_SOURCE with
        a rank_level, an entitlement_sid, a quest_key, or a season
        tier. A quest reward arrives through the grant that
        completing it makes, and a season tier needs a pass this
        server has yet to model, so neither unlocks on its own.
        """
        for entry in sources.entries:
            if entry.name == "unknown":
                return True
            if entry.name == "rank":
                needed = entry.value.get("rank_level", 0)
                if career.rank >= needed:
                    return True
            if entry.name == "edition":
                held = entry.value.get("entitlement_sid", "")
                if held and career.holds(held):
                    return True
        return False

    def revision(self, session) -> str:
        """Which catalogue this inventory was built against.

        The catalogue's own revision where the content carries one,
        otherwise a digest of the ids held.
        """
        career = session.career
        if career.inventory_revision:
            return career.inventory_revision
        catalogue = self._catalogue_revision()
        if catalogue:
            return catalogue
        digest = hashlib.sha1()
        for identifier in self.owned_item_ids(session):
            digest.update(identifier.encode("utf-8"))
        return digest.hexdigest()

    def _catalogue_revision(self) -> str:
        return catalogue_revision(self.content)

    def _item_payloads(self, session) -> list:
        """Item records for the ids this career owns.

        Equipped items are deliberately absent here: EA keeps them
        in the progression section instead, and adding them to this
        list makes the reply diverge from a recorded one.
        """
        if not self.content:
            return []
        career = session.career
        return [self._with_configuration(record, career) for record in
                self.content.select("items", self.owned_item_ids(session))] \
            + self._sourced_payloads(career, card=False)

    def _sourced_payloads(self, career, card: bool) -> list:
        """Granted items the catalogue never preserved.

        The recorded account had yet to earn some items, so they
        have no record of their own, only a source: most mastery
        attachments are among them. Leaving them out showed them
        locked again on the next login. An item record is its id
        and one of its sources, which is what EA sent for every
        item it did list.
        """
        if not self.content:
            return []
        from ..schema import records
        built = []
        for item_id in dict.fromkeys(career.owned_items):
            if self.content.get("items", item_id) is not None or \
                    self.content.get("items_progress", item_id) is not None:
                continue
            record = self.content.get("item_sources", item_id)
            if record is None or bool(self._item_type(item_id)) != card:
                continue
            source = Message.parse(record.payload).first(2)
            if source is None:
                # listed with no way to earn it. EA labels an item
                # it hands to everybody this way
                source = records.ItemsF8.build(
                    unknown=records.ItemsF8F1.build(
                        source_id="SID_UNKNOWN_SOURCE")).to_bytes()
            built.append(records.Items.build(
                item_id=item_id, sources=bytes(source)).to_bytes())
        return built

    def _quest_families(self, record) -> set:
        """The families of the quests that reward an item: mastery,
        hwprog and so on, the first word of each key."""
        from ..schema import records
        found = set()
        for raw in records.ItemSources.read(record.payload).source or []:
            source = records.ItemSourcesF2.read(raw)
            if source.quest:
                key = records.ItemSourcesF2F4.read(source.quest).quest_key
                found.add((key or "").split("_")[0])
        return found

    def _rewards_cards(self, record) -> bool:
        """Is an item with no record of its own a card item?

        Told by its quest: every preserved reward of the mastery
        family, for one, is on the player card.
        """
        if self._card_families is None:
            seen = {"items": set(), "items_progress": set()}
            for entry in self.content.list("item_sources"):
                for name, families in seen.items():
                    if self.content.get(name, entry.identifier) is not None:
                        families |= self._quest_families(entry)
            self._card_families = seen["items_progress"] - seen["items"]
        return bool(self._quest_families(record) & self._card_families)

    def _with_configuration(self, record, career) -> bytes:
        """An item record carrying this player's own attachments.

        Field 7 of an item is its configuration: an id, a revision
        and the slots the player filled. This is where the client
        reads what it has equipped, and the catalogue copy belongs
        to whoever was recorded, so the career's own replaces it.
        Serving the recorded one is why a swapped attachment came
        back every launch: the client was told to forget it.
        """
        held = self._configurations().get(record.identifier)
        loadout = career.loadouts.get(held) if held else None
        if loadout is None or not loadout.groups:
            return record.payload
        message = Message.parse(record.payload)
        message.set(7, self.loadout_state(loadout).to_bytes(),
                    WireType.LENGTH)
        return message.to_bytes()

    def _configurations(self) -> dict:
        """Which configuration id each item in the catalogue owns."""
        if self._configured is None:
            found = {}
            for record in self.content.list("items"):
                raw = Message.parse(record.payload).first(7)
                if raw is not None:
                    found[record.identifier] = \
                        shape.LoadoutState.read(raw).loadout_id
            self._configured = found
            print(f"  {len(found)} catalogue items carry a configuration")
        return self._configured

    def player_inventory(self, session, category: int = 0):
        """The whole inventory, or the progression view of it.

        The client asks for one of two views: everything it can
        equip, or what is currently progressing. Both are assembled
        around the same player and revision.
        """
        if category:
            section = self._progress_section(session)
            inventory = shape.PlayerInventory.build(
                player=self._ref(session),
                revision=self.revision(session),
                progress=section,
            )
        else:
            inventory = shape.PlayerInventory.build(
                player=self._ref(session),
                revision=self.revision(session),
                contents=self._contents(session),
            )
        stamp = shape.InventoryStamp.build(
            updated_at_ms=int(time.time() * 1000))
        return shape.GetPlayerInventoryResponse.build(inventory=inventory,
                                                      stamp=stamp)

    def _contents(self, session):
        """The equippable items, and which characters were played.

        Fields 4 and 5 are lastPlayedCharacterItemId and
        lastPlayedCharacters in the client's own parser, and every
        id EA puts there is an item. They used to be filled from
        the configuration ids the client saves, which name no item
        at all, so the client was told its last characters were
        thirty one things that do not exist.
        """
        career = session.career
        played = list(dict.fromkeys(career.last_played_characters))
        default = None
        if career.default_loadout_id:
            default = shape.LoadoutRef.build(
                loadout_id=career.default_loadout_id)
        return shape.InventoryItems.build(
            items=self._item_payloads(session),
            default_loadout=default,
            loadouts=[shape.LoadoutRef.build(loadout_id=item)
                      for item in played],
        )

    def _progress_section(self, session):
        """The player card: its catalogue, and the one card kit.

        The client's own proto calls this field playerCard, and its
        playerCardLoadout is a single message. EA sends exactly one.
        Listing every kit here is read as one merged card whose id
        is whichever kit came last, so the client then saves the
        player's card over that kit. Serving none is better than
        serving the wrong one: the client keeps its own card and
        tells us the right id the next time it is changed.
        """
        career = session.career
        card = self._card_loadout(career)
        return shape.InventoryProgress.build(
            items=self._progress_items(career),
            summary=[self.loadout_state(card)] if card else [],
        )

    def _card_id(self, career) -> str:
        """The id this server gives the player's card.

        EA's server names the card and the client quotes that id
        back on every later save. Ours has to name one too, and it
        has to be an id no gameplay kit uses, or the client writes
        the card over a weapon kit the way it did before.
        """
        held = career.loadouts.get(career.progress_loadout_id)
        if career.progress_loadout_id:
            if held is None or self._holds_gameplay(held) is False:
                return career.progress_loadout_id
        career.progress_loadout_id = str(uuid.uuid4())
        print(f"  the card arrived with no id, naming it "
              f"{career.progress_loadout_id}")
        return career.progress_loadout_id

    def _holds_gameplay(self, loadout) -> bool:
        """Does this kit equip anything from the gameplay catalogue."""
        if self.content is None:
            return False
        return any(self.content.get("items", slot.item_id)
                   for slot in loadout.slots())

    def loadouts(self, persona_ids, inventory_type: int):
        """getLoadouts: the card loadout of each named player.

        The server module matches each record to the player key it
        asked for, so the player must echo the persona. Background
        and tag icon left empty make the module pick its defaults;
        the card kit id and the career rank come from the career.
        """
        cards = []
        if int(inventory_type or 0) == 1:
            for persona_id in persona_ids:
                session = self._session_for(persona_id)
                if session is None:
                    continue
                career = session.career
                card = self._card_loadout(career)
                fields = self._card_fields(card)
                cards.append(shape.PlayerCardLoadout.build(
                    player=self._ref(session),
                    persona_name=session.persona.name,
                    career_rank=career.rank,
                    background=fields.get("background"),
                    ticon=fields.get("ticon"),
                    badges=fields.get("badges", []),
                    loadout_item_id=card.loadout_id if card else "",
                ))
        block = shape.PlayerLoadouts.build(
            player_card=shape.PlayerCardLoadouts.build(loadouts=cards))
        return shape.GetLoadoutsResponse.build(loadouts=block)

    def _card_fields(self, card) -> dict:
        """The card kit's groups as the card record wants them.

        The client's card builder (FUN_141B6BB40) saves three groups:
        the tag icon, the background, then the badges, each badge
        under its slot index 1..3. The record keys badges the same.
        """
        fields = {}
        if card is None:
            return fields
        groups = list(card.groups)
        if len(groups) > 0 and groups[0]:
            fields["ticon"] = shape.StringValue.build(
                value=groups[0][0].item_id)
        if len(groups) > 1 and groups[1]:
            fields["background"] = shape.StringValue.build(
                value=groups[1][0].item_id)
        badges = []
        for group in groups[2:]:
            for slot in group:
                badges.append(shape.PlayerCardBadgeEntry.build(
                    key=slot.index,
                    value=shape.PlayerCardBadge.build(
                        item_id=slot.item_id, mastery_level=1, tier=1)))
        if badges:
            fields["badges"] = badges
        return fields

    def _session_for(self, persona_id: int):
        for entry in (self.world.sessions if self.world else []):
            state = getattr(entry, "state", None)
            persona = getattr(state, "persona", None)
            if persona and persona.persona_id == persona_id:
                return state
        return None

    def _card_loadout(self, career):
        """The kit that is the player card, when the career has one.

        The card is the kit whose slots all come from the card
        catalogue, which is the same 234 records EA lists beside it
        in this very reply. A career that has been told which kit it
        is keeps that answer.
        """
        named = career.loadouts.get(career.progress_loadout_id)
        if named is not None and named.groups:
            # a card we named ourselves can hold items we never
            # preserved, so the test is that it equips no weapons
            if self._holds_gameplay(named) is False:
                return self._earned_card(career, named)
        # the client reuses an id: the kit we were told was the
        # card came back holding weapons, so the answer is stale
        career.progress_loadout_id = ""
        for loadout in career.loadouts.values():
            if self.is_player_card(loadout):
                career.progress_loadout_id = loadout.loadout_id
                return self._earned_card(career, loadout)
        return None

    def _earned_card(self, career, loadout):
        """The card as the player may wear it.

        A kit can name an item the career has yet to earn, from a
        stored card or an older run. The kit keeps it, and the card
        the client is shown leaves it out.
        """
        from ...model.player import Loadout, LoadoutSlot
        groups = []
        locked = 0
        for group in loadout.groups:
            kept = []
            for slot in group:
                if self._holds_card_item(career, slot.item_id):
                    kept.append(LoadoutSlot(slot.index, slot.item_id))
                else:
                    locked += 1
            groups.append(kept)
        if locked == 0:
            return loadout
        print(f"  card {loadout.loadout_id}: {locked} item(s) not earned "
              f"yet, left off", flush=True)
        return Loadout(loadout.loadout_id, version=loadout.version,
                       groups=groups)

    def is_player_card(self, loadout) -> bool:
        """Does this kit hold card items rather than gameplay ones.

        It has to name at least one item from the card catalogue and
        none from the gameplay one. An item in neither decides
        nothing on its own, since the client knows twice as many
        items as we preserve.
        """
        slots = loadout.slots()
        if not slots or self.content is None:
            return False
        cards = sum(1 for slot in slots
                    if self.content.get("items_progress", slot.item_id))
        played = sum(1 for slot in slots
                     if self.content.get("items", slot.item_id))
        return cards > 0 and played == 0

    def _progress_items(self, career) -> list:
        """Definitions for the progression items, plus what is equipped.

        These records carry unlock conditions, so they are content
        like the main catalogue. Which of them a career holds is the
        part that belongs to the player, and anything a kit equips
        is included so the client can resolve the slot.
        """
        if career.progress_items:
            return list(career.progress_items)
        # only what this career has earned: the base items, the
        # ones its rank or edition reaches, and what a quest or a
        # purchase granted it outright
        return [record.payload
                for record in (self.content.list("items_progress")
                               if self.content else [])
                if self._holds_card_item(career, record.identifier, record)] \
            + self._sourced_payloads(career, card=True)

    def _holds_card_item(self, career, item_id: str, record=None) -> bool:
        """Has this career earned this player card item?

        An item the catalogue never preserved decides nothing, so
        it is left alone rather than taken away.
        """
        if career.progress_items or item_id in career.owned_items:
            return True
        if record is None:
            record = self.content.get("items_progress", item_id) \
                if self.content else None
        if record is None:
            return True
        return self._unlocked_record(record, career)

    def _equipped(self, career) -> list:
        seen = []
        for loadout in career.loadouts.values():
            for slot in loadout.slots():
                if slot.item_id and slot.item_id not in seen:
                    seen.append(slot.item_id)
        return seen

    def _unlocked_record(self, record, career) -> bool:
        from ...content.codec import decode
        sources = decode("items_progress", record.payload).get("sources")
        return sources is None or self._unlocked(sources, career)

    def loadout_state(self, loadout):
        """One kit as the client reads it."""
        groups = []
        for group in loadout.groups:
            slots = [shape.LoadoutSlot.build(slot_index=slot.index,
                                             item_id=slot.item_id)
                     for slot in group]
            groups.append(shape.LoadoutGroup.build(slots=slots))
        # a revision of zero is absent on the wire, not a zero
        return shape.LoadoutState.build(loadout_id=loadout.loadout_id,
                                        version=loadout.version or None,
                                        groups=groups)

    def update_loadout_items(self, session, request):
        """Save equipped items and hand back the new version.

        A save carrying no loadout id is the player card. The client
        names a kit by the id the server gave it, and it has none
        for the card until we send one, so it sends the card
        anonymously. Dropping those is why a changed card never
        survived a relaunch.
        """
        body = shape.UpdateLoadoutItemsBody.read(request.update)
        career = session.career
        anonymous = bool(body.loadout_id) is False
        loadout_id = body.loadout_id or self._card_id(career)
        loadout = career.loadout(loadout_id)
        slots = sum(len(shape.LoadoutGroup.read(raw).slots)
                    for raw in body.groups)
        print(f"  loadout save {loadout_id} held={body.version} "
              f"stored={loadout.version} slots={slots}"
              f"{' (card, sent with no id)' if anonymous else ''}")
        groups = self._read_groups(body.groups)
        # a card can only wear what the player earned, so a save
        # naming anything else is refused rather than granting it
        unearned = [slot.item_id for group in groups for slot in group
                    if self._holds_card_item(career, slot.item_id) is False]
        if unearned:
            print(f"  loadout save refused, not earned: {unearned}")
            raise RpcError(UNKNOWN, f"not owned: {unearned[0]}")
        loadout.apply(groups)
        loadout.bump(body.version)
        if anonymous or self.is_player_card(loadout):
            # the client just told us which kit its card is, which
            # is the only way to learn it
            career.progress_loadout_id = loadout.loadout_id
            print(f"  that kit is the player card ({slots} slot(s))")
        career.touch()
        return shape.UpdateLoadoutItemsResponse.build(
            loadout=self.loadout_state(loadout))

    def update_last_played(self, session, body: bytes):
        """Store what the client reports as last played.

        Observed shape: repeated field 3 only, the character item
        ids in most recently used order, and never a loadout id.
        The body is kept verbatim alongside the parsed ids.
        """
        from ...protobuf.codec import Message, ProtobufError
        from ..schema.common import Empty
        career = session.career
        career.last_played = body
        try:
            picked = [shape.ItemRef.read(raw).item_id
                      for raw in Message.parse(body).get(3)
                      if isinstance(raw, (bytes, bytearray))]
        except ProtobufError:
            picked = []
        if picked:
            # the client merges the list we serve into its own and
            # reports both, so the same character arrives twice and
            # the list would double on every launch
            career.last_played_characters = list(dict.fromkeys(picked))
            # the character named first is the one the client shows
            # as current, which is the same id EA puts in field 4
            career.default_loadout_id = picked[0]
        career.touch()
        print(f"  last played: {' '.join(x[:8] for x in picked)}"
              f"  | full: {_outline(body)[:220]}")
        return Empty.build()

    def _read_groups(self, groups) -> list:
        from ...model import LoadoutSlot as Slot
        read = []
        for raw in groups:
            group = shape.LoadoutGroup.read(raw)
            slots = []
            for entry in group.slots:
                slot = shape.LoadoutSlot.read(entry)
                slots.append(Slot(index=slot.slot_index,
                                  item_id=slot.item_id))
            read.append(slots)
        return read

    def dog_tags(self, session):
        career = session.career
        tags = [self._dog_tag(entry) for entry in career.dog_tags]
        page = shape.DogTagPage.build(player=self._ref(session), tags=tags)
        return shape.GetDogTagsResponse.build(page=page)

    def _dog_tag(self, tag):
        """A tag. A kill on a bot carries a name but no player id."""
        victim = None
        if tag.victim_id:
            victim = shape.DogTagVictim.build(player_id=tag.victim_id)
        return shape.DogTag.build(
            tag_id=tag.tag_id,
            taken_at=shape.Moment.build(seconds=tag.taken_at,
                                        nanos=tag.nanos),
            count=tag.count,
            victim=victim,
            sequence=tag.sequence or None,
            owner=shape.DogTagOwner.build(
                player_id=tag.victim_id or None,
                display_name=tag.victim_name or None),
            definition_id=tag.definition_id,
        )

    def notifications(self, session):
        """Hand over anything the career has done since last asked.

        A purchase that only changes server state leaves the menu
        showing the old balance, so the change is queued here and
        collected on the client's next poll.
        """
        career = session.career
        if not career.pending_events:
            return shape.NotificationList.build(notifications=b"")
        event = career.pending_events.pop(0)
        return shape.InventoryNotification.build(event=event)

    def client_stream_messages(self, session) -> list:
        """Everything queued for the client's open notification
        stream, one InventoryNotification per event."""
        career = getattr(session, "career", None)
        out = []
        while career is not None and career.pending_events:
            event = career.pending_events.pop(0)
            out.append(shape.InventoryNotification.build(
                event=event).to_bytes())
        if out:
            print("client inventory stream for %s: %d event(s)"
                  % (session.persona.name, len(out)), flush=True)
        return out

    def record_purchase(self, career, currency: str, delta: int, items,
                        persona_id: int = 0, quest_key: str = ""):
        """Queue the wallet change and the items a purchase gave.

        The hosting server's copy is keyed by persona: a player who
        logs in again gets a fresh career object while the stream
        keeps asking for the same persona.
        """
        career.event_offset += 1
        wallet = []
        if currency:
            wallet.append(shape.WalletUpdate.build(
                currency=currency, balance=career.balance(currency),
                balance_delta=delta))
        # an event carries ItemUpdates: the id, the collection it
        # lands in (1 card, 0 gameplay) and where it came from
        updates = [shape.ItemUpdate.build(
            item_id=item, item_type=self._item_type(item) or None,
            source=self._source_for(item, quest_key) or None)
            for item in items]
        event = shape.InventoryEvent.build(
            wallet=wallet, items=updates, offset=career.event_offset)
        career.pending_events.append(event)
        if items:
            key = persona_id or self._persona_of(career)
            self._server_events.setdefault(key, []).append(
                shape.InventoryEvent.build(items=updates,
                                           offset=career.event_offset))
            sourced = sum(1 for item in items
                          if self._source_for(item, quest_key))
            print("server inventory event queued for %s: %d item(s), "
                  "%d with a source" % (key, len(updates), sourced),
                  flush=True)

    def _source_for(self, item_id: str, quest_key: str = "") -> bytes:
        """The catalogue's own ContentSource for a quest reward.

        ItemUpdate field 5 carries it. Without it the converter
        FUN_141796810 falls to its default arm and writes the empty
        source, which is what every grant sent so far. Only the
        quest case is sent: a purchase has its own source case and
        labelling one as a quest unlock would be a lie.
        """
        if self.content is None or not quest_key:
            return b""
        from ..schema import records
        record = self.content.get("item_sources", item_id)
        if record is None:
            return b""
        sources = records.ItemSources.read(record.payload)
        for raw in sources.source or []:
            entry = records.ItemSourcesF2.read(raw)
            if not entry.quest:
                continue
            quest = records.ItemSourcesF2F4.read(entry.quest)
            if quest.quest_key == quest_key:
                return raw.to_bytes() if hasattr(raw, "to_bytes") \
                    else bytes(raw)
        return b""

    def _persona_of(self, career) -> int:
        for entry in (self.world.sessions if self.world else []):
            state = getattr(entry, "state", None)
            if getattr(state, "career", None) is career:
                persona = getattr(state, "persona", None)
                if persona:
                    return persona.persona_id
        return 0

    def _item_type(self, item_id: str) -> int:
        """1 for a player card item, 0 for a gameplay item."""
        if self.content is None:
            return 0
        if self.content.get("items_progress", item_id) is not None:
            return 1
        if self.content.get("items", item_id) is not None:
            return 0
        record = self.content.get("item_sources", item_id)
        return 1 if record is not None and self._rewards_cards(record) else 0

    def server_notification(self, persona_id: int):
        """The next event for the stream the hosting server keeps
        for this player, or an empty notification."""
        queue = self._server_events.get(persona_id)
        if not queue:
            return shape.InventoryNotification.build()
        event = queue.pop(0)
        print("server inventory notification for %s: %d left"
              % (persona_id, len(queue)), flush=True)
        return shape.InventoryNotification.build(event=event)

    def item_sources(self):
        sources = self.content.payloads("item_sources") if self.content else []
        return shape.ItemSourceList.build(sources=sources)

    def _ref(self, session):
        from .identity import IdentityService
        return IdentityService().ref(session)
