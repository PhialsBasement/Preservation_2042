"""Inventory, wallets and dog tags.

Ownership is player state: the item ids are content, but which of
them a player holds is ours to decide. That is why the inventory
reply is assembled from the catalog and the player's grants instead
of being handed back as a recorded list.
"""
from .descriptor import Descriptor, Kind

WalletEntry = Descriptor("WalletEntry", [
    (1, "currency", Kind.TEXT),
    (2, "amount", Kind.VARINT),
])

WalletStamp = Descriptor("WalletStamp", [
    (1, "updated_at", Kind.VARINT),
])

GetPlayerWalletsResponse = Descriptor("GetPlayerWalletsResponse", [
    (1, "wallets", Kind.MESSAGE, True),
    (2, "stamp", Kind.MESSAGE),
])

GetPlayerInventoryRequest = Descriptor("GetPlayerInventoryRequest", [
    (1, "category", Kind.VARINT),
    # the dedicated server names the hosted player it loads;
    # the client leaves it out and means itself
    (3, "player", Kind.MESSAGE),
    (4, "view", Kind.VARINT),
])

ItemRef = Descriptor("ItemRef", [
    (1, "item_id", Kind.TEXT),
])

# GameplayInventory, named from the client's own debug printers:
# loadoutSlots, lastPlayedLoadoutItemId, lastPlayedCharacterItemId,
# lastPlayedCharacters. The numbers past 2 follow that order.
InventoryProgress = Descriptor("InventoryProgress", [
    (1, "items", Kind.MESSAGE, True),
    (2, "summary", Kind.MESSAGE, True),
    (3, "last_played_loadout", Kind.MESSAGE),
    (4, "last_played_character", Kind.MESSAGE),
    (5, "last_played_characters", Kind.MESSAGE, True),
])

InventoryItem = Descriptor("InventoryItem", [
    (1, "item_id", Kind.TEXT),
    (7, "attributes", Kind.MESSAGE),
    (8, "state", Kind.MESSAGE),
])

LoadoutRef = Descriptor("LoadoutRef", [
    (1, "loadout_id", Kind.TEXT),
])

LoadoutSlot = Descriptor("LoadoutSlot", [
    (1, "slot_index", Kind.VARINT),
    (2, "item_id", Kind.TEXT),
])

LoadoutGroup = Descriptor("LoadoutGroup", [
    (1, "slots", Kind.MESSAGE, True),
])

LoadoutState = Descriptor("LoadoutState", [
    (1, "loadout_id", Kind.TEXT),
    (3, "version", Kind.VARINT),
    (4, "groups", Kind.MESSAGE, True),
])

UpdateLoadoutItemsBody = Descriptor("UpdateLoadoutItemsBody", [
    (4, "version", Kind.VARINT),
    (5, "loadout_id", Kind.TEXT),
    (7, "groups", Kind.MESSAGE, True),
])

UpdateLoadoutItemsRequest = Descriptor("UpdateLoadoutItemsRequest", [
    (1, "update", Kind.MESSAGE),
])

UpdateLoadoutItemsResponse = Descriptor("UpdateLoadoutItemsResponse", [
    (1, "loadout", Kind.MESSAGE),
])

InventoryItems = Descriptor("InventoryItems", [
    (1, "items", Kind.MESSAGE, True),
    (4, "default_loadout", Kind.MESSAGE),
    (5, "loadouts", Kind.MESSAGE, True),
])

PlayerInventory = Descriptor("PlayerInventory", [
    (1, "player", Kind.MESSAGE),
    (3, "revision", Kind.TEXT),
    (4, "contents", Kind.MESSAGE),
    (5, "progress", Kind.MESSAGE),
])

GetPlayerInventoryResponse = Descriptor("GetPlayerInventoryResponse", [
    (1, "inventory", Kind.MESSAGE),
    (2, "stamp", Kind.MESSAGE),
])

# getLoadouts: the dedicated server asks for its players' card
# loadouts (inventoryType 1) at join, through the client codec
# GetLoadoutsRequest / GetLoadoutsResponse; shapes read off the
# codecs (PlayerCardLoadout vtable 0x144fa5560 and friends)
GetLoadoutsRequest = Descriptor("GetLoadoutsRequest", [
    (1, "players", Kind.MESSAGE, True),
    (2, "inventory_type", Kind.VARINT),
])

StringValue = Descriptor("StringValue", [
    (1, "value", Kind.TEXT),
])

PlayerCardBadge = Descriptor("PlayerCardBadge", [
    (1, "item_id", Kind.TEXT),
    (2, "mastery_level", Kind.VARINT),
    (3, "tier", Kind.VARINT),
])

PlayerCardBadgeEntry = Descriptor("PlayerCardBadgeEntry", [
    (1, "key", Kind.VARINT),
    (2, "value", Kind.MESSAGE),
])

PlayerCardLoadout = Descriptor("PlayerCardLoadout", [
    (1, "player", Kind.MESSAGE),
    (2, "persona_name", Kind.TEXT),
    (3, "career_rank", Kind.VARINT),
    (4, "background", Kind.MESSAGE),
    (5, "ticon", Kind.MESSAGE),
    (6, "badges", Kind.MESSAGE, True),
    (7, "loadout_item_id", Kind.TEXT),
])

PlayerCardLoadouts = Descriptor("PlayerCardLoadouts", [
    (1, "loadouts", Kind.MESSAGE, True),
])

PlayerLoadouts = Descriptor("PlayerLoadouts", [
    (1, "gameplay", Kind.MESSAGE),
    (2, "player_card", Kind.MESSAGE),
])

GetLoadoutsResponse = Descriptor("GetLoadoutsResponse", [
    (1, "loadouts", Kind.MESSAGE),
])

InventoryStamp = Descriptor("InventoryStamp", [
    (1, "updated_at_ms", Kind.VARINT),
])

Moment = Descriptor("Moment", [
    (1, "seconds", Kind.VARINT),
    (2, "nanos", Kind.VARINT),
])

DogTagOwner = Descriptor("DogTagOwner", [
    (1, "player_id", Kind.VARINT),
    (2, "display_name", Kind.TEXT),
])

DogTagVictim = Descriptor("DogTagVictim", [
    (1, "player_id", Kind.VARINT),
])

DogTag = Descriptor("DogTag", [
    (1, "tag_id", Kind.TEXT),
    (2, "taken_at", Kind.MESSAGE),
    (3, "count", Kind.VARINT),
    (4, "victim", Kind.MESSAGE),
    (5, "sequence", Kind.VARINT),
    (6, "owner", Kind.MESSAGE),
    (7, "definition_id", Kind.TEXT),
])

DogTagPage = Descriptor("DogTagPage", [
    (1, "player", Kind.MESSAGE),
    (2, "tags", Kind.MESSAGE, True),
])

GetDogTagsRequest = Descriptor("GetDogTagsRequest", [
    (1, "player", Kind.MESSAGE),
])

GetDogTagsResponse = Descriptor("GetDogTagsResponse", [
    (1, "page", Kind.MESSAGE),
])

NotificationList = Descriptor("NotificationList", [
    (2, "notifications", Kind.BYTES),
])

# the client polls for these, and a purchase has to show up here
# or the menu keeps the balance and items it already had
WalletUpdate = Descriptor("WalletUpdate", [
    (1, "currency", Kind.TEXT),
    (2, "balance", Kind.VARINT),
    (3, "balance_delta", Kind.VARINT),
])

# ItemUpdate, from the client codec (vtable 0x144fa3cf8): the
# item, and which inventory it lands in, 0 gameplay, 1 player card
ItemUpdate = Descriptor("ItemUpdate", [
    (1, "item_id", Kind.TEXT),
    (2, "item_type", Kind.VARINT),
    (5, "source", Kind.MESSAGE),
])

InventoryEvent = Descriptor("InventoryEvent", [
    (1, "wallet", Kind.MESSAGE, True),
    (2, "items", Kind.MESSAGE, True),
    (4, "offset", Kind.VARINT),
    (6, "is_silent", Kind.VARINT),
])

InventoryNotification = Descriptor("InventoryNotification", [
    (1, "event", Kind.MESSAGE),
    (2, "status", Kind.MESSAGE),
])

# InventoryNotificationsRequest: 1 offset and 2 cutoff from the
# client codec; the dedicated server adds 3, the hosted player
InventoryNotificationsRequest = Descriptor("InventoryNotificationsRequest", [
    (1, "offset", Kind.MESSAGE),
    (2, "cutoff", Kind.MESSAGE),
    (3, "player", Kind.MESSAGE),
])

ItemSourceList = Descriptor("ItemSourceList", [
    (1, "sources", Kind.MESSAGE, True),
])
