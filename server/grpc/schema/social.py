"""Friends, invites, blocks and followed Portal hosts.

The friend entry is the only observed shape that carries a display
name, so it doubles as the reference for how EADP models a persona.
"""
from .descriptor import Descriptor, Kind

PersonaId = Descriptor("PersonaId", [
    (1, "persona_id", Kind.TEXT),
])

PersonaKey = Descriptor("PersonaKey", [
    (1, "id", Kind.MESSAGE),
])

PersonaRef = Descriptor("PersonaRef", [
    (1, "key", Kind.MESSAGE),
    (2, "display_name", Kind.TEXT),
    (3, "alias", Kind.TEXT),
])

FriendEntry = Descriptor("FriendEntry", [
    (1, "persona", Kind.MESSAGE),
    (3, "metadata", Kind.BYTES),
])

PageInfo = Descriptor("PageInfo", [
    (1, "total", Kind.VARINT),
    (2, "returned", Kind.VARINT),
])

ListFriendsRequest = Descriptor("ListFriendsRequest", [
    (1, "owner", Kind.MESSAGE),
    (3, "page_size", Kind.VARINT),
])

ListFriendsResponse = Descriptor("ListFriendsResponse", [
    (1, "friends", Kind.MESSAGE, True),
    (2, "page", Kind.MESSAGE),
    (3, "cursor", Kind.TEXT),
    (4, "complete", Kind.VARINT),
])

ListInvitesResponse = Descriptor("ListInvitesResponse", [
    (1, "invites", Kind.MESSAGE, True),
    (2, "page", Kind.MESSAGE),
])

ListBlockedResponse = Descriptor("ListBlockedResponse", [
    (1, "blocked", Kind.MESSAGE, True),
    (2, "page", Kind.MESSAGE),
])

FollowedHost = Descriptor("FollowedHost", [
    (1, "player", Kind.MESSAGE),
    (2, "followers", Kind.VARINT),
])

ListFollowedHostsRequest = Descriptor("ListFollowedHostsRequest", [
    (2, "page_size", Kind.VARINT),
])

ListFollowedHostsResponse = Descriptor("ListFollowedHostsResponse", [
    (1, "hosts", Kind.MESSAGE, True),
    (2, "count", Kind.VARINT),
])

ListBannedPlayersRequest = Descriptor("ListBannedPlayersRequest", [
    (2, "page_size", Kind.VARINT),
])

IsFollowableHostRequest = Descriptor("IsFollowableHostRequest", [
    (1, "player", Kind.MESSAGE),
])
