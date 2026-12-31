"""Friends, invites, blocks and Portal host following."""
import base64
import hashlib

from ..schema import social as shape


class SocialService:
    def __init__(self, world=None, content=None):
        self.world = world
        self.content = content

    def friends(self, session, page_size: int = 0):
        """The career's friends list, built from the model."""
        friends = session.career.friends
        entries = [self._friend(friend) for friend in friends]
        page = shape.PageInfo.build(total=len(entries),
                                    returned=len(entries))
        return shape.ListFriendsResponse.build(
            friends=entries, page=page, cursor=self._cursor(friends),
            complete=1)

    def _cursor(self, friends) -> str:
        """A paging token over the list we just returned."""
        if not friends:
            return ""
        digest = hashlib.sha256()
        for friend in friends:
            digest.update(str(friend.persona_id).encode("utf-8"))
        return base64.urlsafe_b64encode(digest.digest()).decode()[:43]

    def _friend(self, friend):
        key = shape.PersonaKey.build(
            id=shape.PersonaId.build(persona_id=str(friend.persona_id)))
        persona = shape.PersonaRef.build(key=key,
                                         display_name=friend.display_name,
                                         alias=friend.alias)
        return shape.FriendEntry.build(persona=persona,
                                       metadata=friend.metadata)

    def sent_invites(self, session):
        return shape.ListInvitesResponse.build(page=self._page([]))

    def received_invites(self, session):
        return shape.ListInvitesResponse.build(page=self._page([]))

    def blocked(self, session):
        entries = [self._friend(entry) for entry in session.career.blocked]
        return shape.ListBlockedResponse.build(blocked=entries,
                                               page=self._page(entries))

    def _page(self, entries):
        """An empty page carries no counters, matching proto3."""
        if entries:
            return shape.PageInfo.build(total=len(entries),
                                        returned=len(entries))
        return shape.PageInfo.build()

    def followed_hosts(self, session):
        """Hosts this player follows, which is the player's own list."""
        hosts = list(session.career.followed_hosts)
        return shape.ListFollowedHostsResponse.build(
            hosts=hosts, count=len(hosts) or None)

    def banned_players(self, session):
        return shape.ListFollowedHostsResponse.build(hosts=[])

    def is_followable(self, session):
        """An empty reply is the observed "yes, nothing to add"."""
        from ..schema.common import Empty
        return Empty.build()
