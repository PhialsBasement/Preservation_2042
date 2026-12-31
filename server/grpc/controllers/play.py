"""client.play, community games content, seasons and quests."""
from ..routing import router
from ..schema import common
from ..schema import content

PLAY = "/client.play.ClientPlay"
COMMUNITY = "/client.communitygames.CommunityGames"
QUEST = "/client.quest.ClientQuest"
SEASONS = "/client.scheduler.ClientSeasons"


@router.method(PLAY + "/getMixesById")
def get_mixes_by_id(call):
    request = call.read(content.GetMixesByIdRequest)
    return call.services.catalog.mixes(request.mix_ids)


@router.method(PLAY + "/getCollectionsById")
def get_collections_by_id(call):
    request = call.read(content.GetCollectionsByIdRequest)
    keys = [content.CollectionKey.read(raw).collection_id
            for raw in request.keys]
    return call.services.catalog.collections(keys)


@router.method(PLAY + "/getScheduledCollections")
def get_scheduled_collections(call):
    return call.services.catalog.scheduled_collections()


@router.method(COMMUNITY + "/getBlueprintsById")
def get_blueprints_by_id(call):
    request = call.read(content.BlueprintQuery)
    return call.services.catalog.blueprints(request.blueprint_id)


@router.method(COMMUNITY + "/getFilteredGameServers")
def get_filtered_game_servers(call):
    """The Portal server browser."""
    request = call.read(content.ServerQuery)
    filters = content.ServerFilters.read(request.filters)
    return call.services.catalog.game_servers(_Query(filters,
                                                     request.page_size))


class _Query:
    """Filters plus paging, as the browser service reads them."""

    def __init__(self, filters, page_size):
        self.modes = filters.modes
        self.maps = filters.maps
        self.page_size = page_size


@router.method(COMMUNITY + "/getScheduledBlueprints")
def get_scheduled_blueprints(call):
    return call.services.catalog.scheduled_blueprints()


@router.method(COMMUNITY + "/listPlaygroundsByOwnerV2")
def list_playgrounds_by_owner(call):
    request = call.read(content.PlaygroundQuery)
    return call.services.catalog.playgrounds(request.kind)


@router.method(QUEST + "/getDefinitions")
def get_quest_definitions(call):
    request = call.read(content.GetDefinitionsRequest)
    return call.services.catalog.quests(request.view)


@router.method(QUEST + "/listProgressable")
def list_progressable(call):
    request = call.read(content.ListProgressableRequest)
    # the dedicated server asks for a player it hosts, the client
    # for itself; the player field names whose progress is meant
    persona_id = None
    if request.player:
        persona_id = common.PlayerRef.read(request.player).persona_id
    return call.services.catalog.quest_progress(call.session, request.view,
                                                persona_id)


@router.method(SEASONS + "/getSeasons")
def get_seasons(call):
    return call.services.catalog.seasons()
