"""Career statistics, the rank ladder and experience modifiers."""
import os
import time
from contextlib import nullcontext

from ..schema import progression as shape


class ProgressionService:
    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content

    def stats(self, session, category: str):
        """Statistics for one category, from the career.

        A fresh career reports nothing, which the client renders as
        a blank career rather than as an error.
        """
        career = session.career
        entries = [shape.StatEntry.build(name=name, value=value)
                   for name, value in career.stats.items()]
        values = shape.StatSet.build(stats=entries)
        block = shape.StatCategory.build(category=category, values=values)
        stats = shape.PlayerStats.build(player=self._ref(session),
                                        category=block)
        return shape.GetStatsResponse.build(stats=stats)

    def rank_ladder(self):
        """The level table, preserved as one record per level."""
        levels = self.content.payloads("rank_levels") if self.content else []
        header = self.content.payloads("rank_header") if self.content else []
        ladder = shape.RankLadder.build(
            header=header[0] if header else None, levels=levels)
        return shape.GetRankConfigurationsResponse.build(ladder=ladder)

    def xp_multipliers(self, session):
        context = shape.XPMultiplierContext.build(player=self._ref(session))
        return shape.XPMultiplierList.build(context=context)

    def rank_status(self, session, request=None):
        """Where the career sits on the ladder.

        Shape read from the client's own parser. The menu shows
        experience toward the next level from field 6, so a reply
        without it reads as zero of zero.
        """
        career = session.career
        # acknowledged trails current while a level is waiting to
        # be celebrated: equal values tell the menu it has seen
        # every level already, which kept rank ups invisible
        status = shape.RankStatus.build(
            current_level=career.rank,
            acknowledged_level=min(career.acknowledged_rank, career.rank),
            level_experience=career.experience,
            total_experience=self._total_experience(career),
            experience_for_next_level=shape.UInt64Value.build(
                value=self._next_level_cost(career.rank)),
        )
        player = shape.PlayerRankStatus.build(player=self._ref(session),
                                              statuses=[status])
        return shape.GetRankStatusResponse.build(players=[player])

    def stats_for(self, personas, categories):
        """Statistics for players the dedicated server names.

        One block per requested persona, each carrying every
        requested category from that player's career.
        """
        players = []
        for persona_id in personas:
            session = self._session_for(persona_id)
            if session is None:
                continue
            career = session.career
            entries = [shape.StatEntry.build(name=name, value=value)
                       for name, value in career.stats.items()]
            blocks = [shape.StatCategory.build(
                          category=category,
                          values=shape.StatSet.build(stats=entries))
                      for category in (categories or ["kingston_mp"])]
            players.append(shape.ServerPlayerStats.build(
                player=self._ref(session), category=blocks))
        return shape.ServerGetStatsResponse.build(player_stats=players)

    def add_experience(self, persona_id: int, amount: int):
        """Credit round experience and walk the ladder.

        The dedicated server reports the round's experience once at
        round end. Levels are stepped with the same ladder the menu
        reads, so a level up here is what the client shows next.
        Returns the identity state that changed, or None.
        """
        with self._reporting(persona_id) as state:
            if state is None or amount <= 0:
                return None
            self._credit(state, amount)
            if self.world:
                self.world.matches.earned(persona_id, amount)
            return state

    def _credit(self, state, amount: int):
        career = state.career
        career.experience += amount
        was = career.rank
        cost = self._next_level_cost(career.rank)
        while cost and career.experience >= cost:
            career.experience -= cost
            career.rank += 1
            cost = self._next_level_cost(career.rank)
        if career.rank > was:
            # the menu celebrates a level only when it is told,
            # so each one is kept until the client collects it
            career.rank_ups.append((was, career.rank, int(time.time())))
        career.experience_moved = True
        career.touch()
        print("career %s: +%d xp -> rank %d, %d into the level"
              % (state.persona.name, amount, career.rank,
                 career.experience), flush=True)

    def apply_stat_report(self, persona_id: int, category: str, stats):
        """Fold a round's stat report into the career.

        The server's repository started this round from an empty
        seed, so every reported value is the round's own. Totals
        accumulate, InRound counters are the round's transient copy
        and are kept only as the last round's values.
        """
        with self._reporting(persona_id) as state:
            if state is None:
                return None
            self._fold_stats(state, category, stats)
            if self.world:
                self.world.matches.reported(persona_id, stats)
            return state

    def _fold_stats(self, state, category: str, stats):
        career = state.career
        totals = 0
        for name, value in stats:
            if "inround" in name.lower():
                career.stats["last_" + name] = int(value)
                continue
            career.stats[name] = career.stats.get(name, 0) + int(value)
            totals += 1
        career.touch()
        print("career %s: %s report, %d totals folded in, %d entries"
              % (state.persona.name, category, totals, len(stats)),
              flush=True)

    def rank_status_for(self, personas, rank_types=()):
        """Rank for players the dedicated server names.

        The server asks about its match, not about itself, so the
        answer is per requested persona rather than per session,
        and every status names the rank type it was asked for.
        The career type is the empty message, so an unnamed
        request still gets one status back.
        """
        if not rank_types:
            rank_types = [shape.RankType.build(career=b"").to_bytes()]
        players = []
        for persona_id in personas:
            session = self._session_for(persona_id)
            if session is None:
                continue
            career = session.career
            statuses = []
            for rank_type in rank_types:
                statuses.append(shape.RankStatus.build(
                    rank_type=rank_type,
                    current_level=career.rank,
                    acknowledged_level=career.rank,
                    level_experience=career.experience,
                    total_experience=self._total_experience(career),
                    experience_for_next_level=shape.UInt64Value.build(
                        value=self._flush_threshold(career)),
                ))
            players.append(shape.PlayerRankStatus.build(
                player=self._ref(session), statuses=statuses))
        return shape.GetRankStatusResponse.build(players=players)

    def _flush_threshold(self, career) -> int:
        """How much round experience the server banks before it
        reports it.

        The server module sends updateRankExperience once the
        experience gathered since its last send reaches the value
        in this field, and the reply refreshes it. Every 100 points
        by default, which is the cadence the live game showed.
        BF2042_XP_FLUSH_THRESHOLD changes the step; 0 turns the
        reports off, the field then carries the plain level cost
        and the server reports only when the player leaves.
        """
        raw = os.environ.get("BF2042_XP_FLUSH_THRESHOLD")
        step = int(raw) if raw else 100
        if step <= 0:
            return self._next_level_cost(career.rank)
        return step

    def _reporting(self, persona_id: int):
        """The player a match report names, who may have left."""
        return (self.world.reporting(persona_id) if self.world
                else nullcontext(self._session_for(persona_id)))

    def _session_for(self, persona_id: int):
        """The identity state behind a Blaze session.

        A Blaze session wraps its identity in .state, and that is
        the object carrying the persona and the career, the same
        shape the gRPC handlers receive as their session.
        """
        for entry in (self.world.sessions if self.world else []):
            state = getattr(entry, "state", None)
            persona = getattr(state, "persona", None)
            if persona and persona.persona_id == persona_id:
                return state
        return None

    def _total_experience(self, career) -> int:
        """Experience across the career, ladder plus this level."""
        return self._experience_at(career.rank) + career.experience

    def _experience_at(self, level: int) -> int:
        for record in (self.content.list("rank_levels")
                       if self.content else []):
            entry = shape.RankLevel.read(record.payload)
            if entry.level == level:
                return entry.xp_required
        return 0

    def _next_level_cost(self, level: int) -> int:
        """What the ladder says the next level costs."""
        best = 0
        for record in (self.content.list("rank_levels")
                       if self.content else []):
            entry = shape.RankLevel.read(record.payload)
            if entry.level == level + 1:
                return entry.xp_required
            if entry.level > level and (best == 0 or entry.level < best):
                best = entry.xp_required
        return best

    def rank_offers(self):
        from ..schema import commerce
        return commerce.OfferList.build(offers=[])

    def client_stream_messages(self, session) -> list:
        """What to push on the client's open rank stream now.

        The client keeps its rank and experience from this message
        and never asks again in a session, so one goes out whenever
        experience moves. It takes the experience as the next
        level's cost less the amount still required, and celebrates
        only when the level is above the previous one.
        """
        from ..schema import common
        career = getattr(session, "career", None)
        if career is None or not (career.rank_ups
                                  or career.experience_moved):
            return []
        gained, career.rank_ups = career.rank_ups, []
        career.experience_moved = False
        level = career.rank
        left = max(0, self._next_level_cost(level) - career.experience)
        status = shape.RankUpStatus.build(
            rank_type=shape.RankType.build(career=b""),
            previous_level=gained[0][0] if gained else level,
            current_level=level,
            experience_required_for_next_level=shape.UInt64Value.build(
                value=left),
            player=self._ref(session),
            includes_reward=0,
            timestamp=common.timestamp(
                gained[-1][2] if gained else int(time.time())),
        )
        if gained:
            print(f"career {session.persona.name}: handing over a rank up, "
                  f"now level {level}", flush=True)
            career.acknowledged_rank = level
            career.touch()
        return [shape.RankUpNotification.build(
            rank_status=status).to_bytes()]

    def _ref(self, session):
        from .identity import IdentityService
        return IdentityService().ref(session)
