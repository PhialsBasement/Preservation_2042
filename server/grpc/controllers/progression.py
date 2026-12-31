"""client.rank and client.stats: the career's numbers."""
from ..routing import router
from ..schema import progression

RANK = "/client.rank.ClientRank"
STATS = "/client.stats.ClientStats"

DEFAULT_CATEGORY = "kingston_mp"


@router.method(STATS + "/getStats")
def get_stats(call):
    request = call.read(progression.GetStatsRequest)
    category = request.category or DEFAULT_CATEGORY
    return call.services.progression.stats(call.session, category)


@router.method(RANK + "/getRankConfigurations")
def get_rank_configurations(call):
    return call.services.progression.rank_ladder()


@router.method(RANK + "/getXPMultipliers")
def get_xp_multipliers(call):
    return call.services.progression.xp_multipliers(call.session)


@router.method(RANK + "/getRankStatus")
def get_rank_status(call):
    return call.services.progression.rank_status(call.session)


@router.method(RANK + "/getOffers")
def get_rank_offers(call):
    return call.services.progression.rank_offers()


@router.method(RANK + "/getRankUpNotifications")
def get_rank_up_notifications(call):
    """The stream's opening status. Levels follow as they happen."""
    return progression.RankUpNotification.build(status=b"")
