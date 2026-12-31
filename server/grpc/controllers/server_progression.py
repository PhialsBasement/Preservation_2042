"""server.rank and server.stats: what the match reports back.

These routes never shipped in the retail client. The generated
stubs and the message codecs were stripped from it, but the
providers that drive them survived, so the game still tries to
call them and we supply the other end.

Route names come from the provider methods themselves, for
example ServerRankModuleDataProviderOnlineImpl_updateRankExperience,
rather than from the message type names, which disagree.

The write bodies are logged rather than decoded. Their schema is
the one thing genuinely gone from the image, so the field
numbering gets read off real traffic instead of invented.
"""
from ..routing import router
from ..schema import common
from ..schema import progression

RANK = "/server.rank.ServerRank"
STATS = "/server.stats.ServerStats"


@router.method(RANK + "/getRankStatus")
def get_rank_status(call):
    request = call.read(progression.GetRankStatusRequest)
    personas = []
    for entry in request.players or []:
        player = common.PlayerRef.read(entry)
        if player.persona_id:
            personas.append(player.persona_id)
    # the server names the rank types it wants, and each status
    # in the answer carries the type it belongs to
    rank_types = [_raw(entry) for entry in (request.rank_types or [])]
    print("server getRankStatus personas=%s rankTypes=%s"
          % (personas, [entry.hex() for entry in rank_types]),
          flush=True)
    return call.services.progression.rank_status_for(personas,
                                                     rank_types)


@router.method(STATS + "/getStats")
def get_stats(call):
    request = call.read(progression.ServerGetStatsRequest)
    personas = []
    for entry in request.players or []:
        player = common.PlayerRef.read(entry)
        if player.persona_id:
            personas.append(player.persona_id)
    categories = list(request.categories or [])
    print("server getStats personas=%s categories=%s statIds=%s"
          % (personas, categories, list(request.stat_ids or [])),
          flush=True)
    return call.services.progression.stats_for(personas, categories)


@router.method(RANK + "/updateRankExperience")
def update_rank_experience(call):
    """Round experience from the dedicated server.

    Answered with the updated rank status of everyone credited,
    the shape the rank descriptor on the server parses.
    """
    _record("updateRankExperience", call)
    request = call.read(progression.UpdatePlayerRankExperienceRequest)
    credited = []
    for entry in request.updates or []:
        update = progression.RankExperienceUpdate.read(entry)
        player = common.PlayerRef.read(update.player)
        print("server updateRankExperience persona=%s rankType=%s xp=%s"
              % (player.persona_id, update.rank_type, update.experience),
              flush=True)
        state = call.services.progression.add_experience(
            player.persona_id, update.experience or 0)
        if state is not None:
            credited.append(player.persona_id)
    return call.services.progression.rank_status_for(credited)


@router.method(STATS + "/reportCategoryStatsForCurrentRound")
def report_category_stats(call):
    """The round's stats from the dedicated server, per category."""
    _record("reportCategoryStatsForCurrentRound", call)
    request = call.read(progression.UpdateCategoryStatsRequest)
    for entry in request.updates or []:
        update = progression.CategoryPlayerStatUpdate.read(entry)
        player = common.PlayerRef.read(update.player)
        stats = []
        for raw in update.stats or []:
            item = progression.StatsEntry.read(raw)
            value = progression.StatUpdate.read(item.value).value if item.value else 0
            stats.append((item.key, value or 0))
        print("server reportCategoryStats persona=%s category=%s %d stat(s)"
              % (player.persona_id, update.category, len(stats)),
              flush=True)
        call.services.progression.apply_stat_report(
            player.persona_id, update.category, stats)
    return progression.ServerGetStatsResponse.build(player_stats=[])


def _raw(entry) -> bytes:
    """A nested message as its wire bytes, parsed or opaque."""
    if isinstance(entry, (bytes, bytearray)):
        return bytes(entry)
    return entry.to_bytes()


def _record(name: str, call):
    """Keep the raw body until its shape is known."""
    body = call.body or b""
    print("server write %s: %d bytes %s"
          % (name, len(body), body[:96].hex()), flush=True)
