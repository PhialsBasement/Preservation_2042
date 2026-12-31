"""Queries over preserved content.

Every method here selects records and wraps them in the envelope the
caller asked for. Selection is the point: getMixesById returns the
mixes whose ids were requested, in the order requested, so a client
asking for a mix that was never captured gets a clean miss instead
of somebody else's list.
"""
import time

from ..schema import account, content as shape


class CatalogService:
    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content
        # set by Services: quest progress is seeded on first read
        self.quest_service = None

    def _records(self, collection: str) -> list:
        return self.content.payloads(collection) if self.content else []

    def config(self, name: str):
        """One named configuration block, by name."""
        record = self.content.get("game_config", name) if self.content else None
        if record is None:
            return account.GetConfigResponse.build()
        return account.GetConfigResponse.build(config=record.payload)

    def config_names(self) -> list:
        return [record.identifier
                for record in (self.content.list("game_config")
                               if self.content else [])]

    def config_by_revision(self, revision: str):
        """The block the client named by its revision digest."""
        for record in (self.content.list("game_config")
                       if self.content else []):
            entry = account.ConfigEntry.read(record.payload)
            if entry.revision and entry.revision == revision:
                return account.GetConfigResponse.build(config=record.payload)
        return None

    def translations(self, held_revision: int = 0):
        """The string table, or just the stamp when unchanged."""
        stamp = self._translation_stamp()
        current = shape.TranslationStamp.read(stamp).revision
        if held_revision and held_revision == current:
            return shape.GetTranslationsResponse.build(stamp=stamp)
        return shape.GetTranslationsResponse.build(
            translations=self._records("translations"), stamp=stamp)

    def _translation_stamp(self):
        records = self._records("translations_stamp")
        if records:
            return records[0]
        return shape.TranslationStamp.build(revision=self._revision())

    def _revision(self) -> int:
        season = self.world.season if self.world else None
        return int(season.starts_at) if season else int(time.time())

    def mixes(self, mix_ids):
        """Only the mixes asked for, in the order asked."""
        selected = self.content.select("mixes", mix_ids) if self.content else []
        return shape.GetMixesByIdResponse.build(
            mixes=[record.payload for record in selected])

    def collections(self, keys):
        wanted = [key for key in keys if key]
        selected = self.content.select("play_collections", wanted) \
            if self.content else []
        payloads = [record.payload for record in selected]
        if not payloads:
            payloads = self._records("play_collections")
        return shape.GetCollectionsByIdResponse.build(collections=payloads)

    def scheduled_collections(self):
        payloads = self._records("scheduled_collections")
        first = payloads[0] if payloads else None
        return shape.GetScheduledCollectionsResponse.build(schedule=first)

    def blueprints(self, blueprint_id: str = ""):
        if blueprint_id and self.content:
            record = self.content.get("blueprints", blueprint_id)
            if record is not None:
                return shape.BlueprintList.build(blueprints=[record.payload])
        return shape.BlueprintList.build(blueprints=self._records("blueprints"))

    def scheduled_blueprints(self):
        return shape.BlueprintList.build(
            blueprints=self._records("scheduled_blueprints"))

    def playgrounds(self, kind: str = ""):
        page = shape.PlaygroundPage.build(
            playgrounds=self._records("playgrounds"))
        return shape.PlaygroundList.build(page=page)

    def quests(self, view: str):
        """Quest definitions for one view."""
        return shape.GetDefinitionsResponse.build(
            definitions=self._records("quests"))

    def quest_progress(self, session, view: str, persona_id=None):
        """How far a player has got, which starts at nothing.

        A named persona is looked up among the live sessions, which
        is how the dedicated server reads the progress of a player
        it hosts. Its own connection carries the configured player,
        whose id the first real account shares, so that career is
        the wrong one even when the ids match.
        """
        career = session.career
        if persona_id:
            if persona_id != session.persona.persona_id:
                career = None
            for entry in (self.world.sessions if self.world else []):
                state = getattr(entry, "state", None)
                persona = getattr(state, "persona", None)
                if persona and persona.persona_id == persona_id:
                    career = state.career
                    break
        if career and self.quest_service:
            self.quest_service.ensure_seeded(career)
        return shape.ListProgressableResponse.build(
            progress=list(career.quest_progress) if career else [])

    def seasons(self):
        payloads = self._records("seasons")
        first = payloads[0] if payloads else None
        return shape.GetSeasonsResponse.build(seasons=first)

    def game_servers(self, query):
        """The Portal browser: servers matching the filters asked for.

        Filtering happens here rather than being a recorded page, so
        a mode or map the capture never asked about still narrows
        the list correctly.
        """
        modes = set(query.modes)
        maps = set(query.maps)
        matched = []
        for record in (self.content.list("game_servers")
                       if self.content else []):
            server = shape.GameServer.read(record.payload)
            if modes and server.mode not in modes:
                continue
            if maps and server.map not in maps:
                continue
            matched.append(record.payload)
        page = query.page_size or len(matched)
        return shape.ServerList.build(servers=matched[:page],
                                      total=len(matched))

    def actions(self):
        return shape.ActionList.build(actions=self._records("unified_actions"))
