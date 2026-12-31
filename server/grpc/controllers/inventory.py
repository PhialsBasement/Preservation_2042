"""client.inventory: owned items, wallets and dog tags."""
from ..routing import router
from ..schema import common
from ..schema import inventory

INVENTORY = "/client.inventory.ClientInventory"


@router.method(INVENTORY + "/getPlayerInventory")
def get_player_inventory(call):
    request = call.read(inventory.GetPlayerInventoryRequest)
    session = call.session
    if request.player:
        persona_id = common.PlayerRef.read(request.player).persona_id
        hosted = call.services.inventory._session_for(persona_id)
        if hosted is not None:
            session = hosted
        print("getPlayerInventory for persona %s (%s)"
              % (persona_id, "found" if hosted else "unknown"), flush=True)
    return call.services.inventory.player_inventory(session,
                                                    request.category)


@router.method(INVENTORY + "/getLoadouts")
def get_loadouts(call):
    """Card loadouts of the players a dedicated server hosts.

    inventoryType 1 is the player card view the dog tag module
    asks for at join; the gameplay view is answered empty.
    """
    request = call.read(inventory.GetLoadoutsRequest)
    personas = []
    for raw in request.players or []:
        player = common.PlayerRef.read(raw)
        if player.persona_id:
            personas.append(player.persona_id)
    print("getLoadouts personas=%s type=%s"
          % (personas, request.inventory_type), flush=True)
    return call.services.inventory.loadouts(personas, request.inventory_type)


@router.method(INVENTORY + "/getPlayerWallets")
def get_player_wallets(call):
    return call.services.inventory.wallets(call.session)


@router.method(INVENTORY + "/getDogTags")
def get_dog_tags(call):
    return call.services.inventory.dog_tags(call.session)


@router.method(INVENTORY + "/getInventoryNotifications")
def get_inventory_notifications(call):
    """The client's poll, or the hosting server's stream read for
    one of its players when the request names that player."""
    request = call.read(inventory.InventoryNotificationsRequest)
    body = call.body or b""
    queues = {k: len(v) for k, v in
              call.services.inventory._server_events.items()}
    if request.player:
        persona_id = common.PlayerRef.read(request.player).persona_id
        print("inv read: server branch, persona %s, queues %s, body %s"
              % (persona_id, queues, body[:40].hex()), flush=True)
        return call.services.inventory.server_notification(persona_id)
    print("inv read: client branch, session %s, queues %s, body %s"
          % (getattr(getattr(call.session, "persona", None), "name", None),
             queues, body[:40].hex()), flush=True)
    return call.services.inventory.notifications(call.session)


@router.method(INVENTORY + "/getPotentialItemSources")
def get_potential_item_sources(call):
    return call.services.inventory.item_sources()


@router.method(INVENTORY + "/updateLastPlayedData")
def update_last_played_data(call):
    """Which specialist the player last used."""
    return call.services.inventory.update_last_played(call.session,
                                                      call.body)


@router.method(INVENTORY + "/updateLoadoutItems")
def update_loadout_items(call):
    """Save a kit. The reply carries the version to hold next."""
    request = call.read(inventory.UpdateLoadoutItemsRequest)
    return call.services.inventory.update_loadout_items(call.session,
                                                        request)
