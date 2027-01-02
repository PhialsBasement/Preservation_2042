"""The match: what is being played, where, and by whom.

Everything the client shows on the deploy screen comes from here.
The captured session had a game named "BREAKTHROUGH - #53209"; that
string is a default in this model rather than a constant in a byte
log, so it can be changed without touching the codec.
"""
from dataclasses import dataclass, field
from enum import IntEnum

from .picks import Picks


class GameState(IntEnum):
    """Blaze::GameManager::GameState, from the type registry."""

    NEW_STATE = 0
    INITIALIZING = 1
    INACTIVE_VIRTUAL = 2
    CONNECTION_VERIFICATION = 3
    POST_GAME = 4
    MIGRATING = 5
    DESTRUCTING = 6
    RESETABLE = 7
    UNRESPONSIVE = 9
    GAME_GROUP_INITIALIZED = 16
    PRE_GAME = 130
    IN_GAME = 131


class PlayerState(IntEnum):
    """Blaze::GameManager::PlayerState, from the type registry."""

    RESERVED = 0
    QUEUED = 1
    ACTIVE_CONNECTING = 2
    ACTIVE_MIGRATING = 3
    ACTIVE_CONNECTED = 4


class PlayerRemovedReason(IntEnum):
    """Blaze::GameManager::PlayerRemovedReason, the values we use.

    A client backing out sends GROUP_LEFT, because the party leaves
    together, and the server reports the individual as PLAYER_LEFT.
    """

    PLAYER_CONN_LOST = 2
    BLAZESERVER_CONN_LOST = 3
    GAME_DESTROYED = 5
    GAME_ENDED = 6
    PLAYER_LEFT = 7
    GROUP_LEFT = 8
    PLAYER_KICKED = 9


class GameType(IntEnum):
    """Blaze::GameManager::GameType. A party or squad is a group."""

    GAME_SESSION = 0
    GROUP = 1


class NetworkTopology(IntEnum):
    """Blaze::GameNetworkTopology, from the type registry.

    PEER_HOSTED names a client as the topology host, which is the
    route to a match with no EA hardware involved.
    """

    CLIENT_SERVER_PEER_HOSTED = 0
    CLIENT_SERVER_DEDICATED = 1
    PEER_TO_PEER_FULL_MESH = 130
    NETWORK_DISABLED = 255


@dataclass
class NetworkAddress:
    """An address pair. Blaze models this as a union, so the encoder
    selects the active member by index."""

    external_ip: int = 0
    external_port: int = 0
    internal_ip: int = 0
    internal_port: int = 0
    machine_id: int = 0


@dataclass
class GameHost:
    """Whoever owns the game's network topology."""

    player_id: int = 0
    session_id: int = 0
    connection_group: int = 0
    slot: int = 0


@dataclass
class GamePlayer:
    """A player as the game roster sees them."""

    blaze_id: int
    name: str
    slot: int = 0
    team: int = 0
    state: int = 0
    connection_group: int = 0
    group_id: int = 0
    user_session_id: int = 0
    # who this player is, so a roster entry describes them rather
    # than whoever it is being sent to
    nucleus_id: int = 0
    country_code: int = 0
    locale_code: int = 0
    namespace: str = ""
    platform: int = 0
    uuid: str = ""
    joined_at: int = 0
    created_at: int = 0
    # wall clock when the seat was given, so a client that is
    # seated and never connects can be told from a slow one
    seated_at: float = 0.0
    # 255 until the client is connected, then its slot
    connection_slot: int = 0
    # the slot this player keeps for as long as it holds a seat.
    # the host keys its connection entry and tunnel key by it, so
    # two players sharing one overwrite each other's link
    link_slot: int = 0
    # a team is chosen once, and index 0 is a real team
    team_assigned: bool = False
    # seated into a match that was already under way, so the state
    # it is waiting for arrives once it has reached the host
    late_join: bool = False
    # the server was handed this player's link, once per connection
    linked: bool = False
    address: NetworkAddress = field(default_factory=NetworkAddress)
    attributes: dict = field(default_factory=dict)
    custom_data: bytes = b""
    role: str = ""
    # the player's Steam id, when they play through Steam
    steam_id: int = 0


@dataclass
class Game:
    """A match, or a group such as a party or a squad."""

    game_id: int = 1
    persisted_id: int = 0
    name: str = "BREAKTHROUGH - #53209"
    level: str = "MP_Kaleidoscope"
    mode: str = "BreakthroughLarge0"
    game_type: GameType = GameType.GAME_SESSION
    template: str = ""
    presence_name: str = "kingstonGameGroup"
    state: GameState = GameState.PRE_GAME
    topology: NetworkTopology = NetworkTopology.NETWORK_DISABLED
    settings: int = 0
    voip: int = 0
    max_players: int = 128
    capacity: list = field(default_factory=list)
    uuid: str = ""
    seed: int = 0
    version: str = ""
    created_at: int = 0
    host: NetworkAddress = field(default_factory=NetworkAddress)
    topology_host: GameHost = field(default_factory=GameHost)
    owner: GameHost = field(default_factory=GameHost)
    # empty unless a client is hosting the match itself
    platform_host: GameHost = field(default_factory=GameHost)
    players: list = field(default_factory=list)
    attributes: dict = field(default_factory=dict)
    admins: list = field(default_factory=list)
    teams: list = field(default_factory=lambda: [0])
    role: str = ""
    role_capacity: int = 4
    report_type: str = ""
    scenario: str = ""
    # a dedicated game carries the server's address and pool
    # settings; a peer hosted one leaves both empty
    dedicated: bool = False
    dedicated_attributes: dict = field(default_factory=dict)
    # players waiting for the server to finish loading after a
    # reset, as (session, party id, matchmaking session id)
    pending_seats: list = field(default_factory=list)
    # the playlist its first player queued for. an admin's pick can
    # move the match to another one, and friends still have to find it
    queued_mix: str = ""
    # when the reset was sent, so a server that never loads can be
    # told apart from one that is merely slow
    reset_at: float = 0.0
    queue_capacity: int = 0
    nat_type: int = 0
    np_session_id: str = ""
    connection_mode: int = 0
    presence: int = 1
    region: str = ""
    preferred_slots: list = field(default_factory=list)
    banned: list = field(default_factory=list)
    entry_criteria: dict = field(default_factory=dict)
    mod_register: int = 0
    pseudo: bool = False
    # Glacier: the id platforms know this game by, handed out on
    # request, and when that id stops being valid
    external_id: str = ""
    external_expires_ms: int = 0
    # when the round started, in microseconds; 0 until it has
    started_at: int = 0
    # what an admin picked for the next match on this server
    picks: Picks = field(default_factory=Picks)
    # the rules this match was started with, or None when its mode has
    # no Arena to put them in. a later pick never changes them
    rules: object = None
    # the experience it plays, a folder in data/experiences, or nothing
    experience: str = ""

    @property
    def is_group(self) -> bool:
        return self.game_type == GameType.GROUP

    def add_player(self, player: GamePlayer) -> GamePlayer:
        """Seat a player in the lowest roster slot nobody holds.

        Counting the roster instead would hand a leaver's slot to
        nobody and give the next player one past the end.
        """
        taken = {other.slot for other in self.players}
        slot = 0
        while slot in taken:
            slot += 1
        player.slot = slot
        self.players.append(player)
        return player

    def player_count(self) -> int:
        return len(self.players)

    def free_connection_slot(self) -> int:
        """The lowest connection slot nobody in this game holds.

        Slot 0 belongs to the dedicated host, so players start at 1.
        """
        taken = {player.link_slot for player in self.players
                 if player.link_slot}
        slot = 1
        while slot in taken:
            slot += 1
        return slot

    def smallest_team(self) -> int:
        """The team index with the fewest players in it."""
        if len(self.teams) < 2:
            return 0
        counts = [0] * len(self.teams)
        for player in self.players:
            if 0 <= player.team < len(counts):
                counts[player.team] += 1
        return counts.index(min(counts))

    def seats_taken(self) -> int:
        """Players holding a seat, including those still loading."""
        return len(self.players) + len(self.pending_seats)
