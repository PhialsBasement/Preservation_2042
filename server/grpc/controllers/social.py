"""eadp friends and privacy, plus Portal host following."""
from ..routing import router
from ..schema import social

FRIENDS = "/eadp.friends.v1.Friends"
INVITES = "/eadp.friends.v1.Invites"
BLOCK = "/eadp.social.privacy.v1.Block"
COMMUNITY = "/client.communitygames.CommunityGames"


@router.method(FRIENDS + "/ListFriends")
def list_friends(call):
    request = call.read(social.ListFriendsRequest)
    return call.services.social.friends(call.session, request.page_size)


@router.method(INVITES + "/ListSentFriendInvites")
def list_sent_invites(call):
    return call.services.social.sent_invites(call.session)


@router.method(INVITES + "/ListReceivedFriendInvites")
def list_received_invites(call):
    return call.services.social.received_invites(call.session)


@router.method(BLOCK + "/ListBlockedPlayers")
def list_blocked_players(call):
    return call.services.social.blocked(call.session)


@router.method(COMMUNITY + "/listFollowedHosts")
def list_followed_hosts(call):
    return call.services.social.followed_hosts(call.session)


@router.method(COMMUNITY + "/listBannedPlayers")
def list_banned_players(call):
    return call.services.social.banned_players(call.session)


@router.method(COMMUNITY + "/isFollowableHost")
def is_followable_host(call):
    return call.services.social.is_followable(call.session)
