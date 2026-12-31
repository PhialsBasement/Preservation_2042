"""Shapes shared across several services.

PlayerRef is the important one. Nearly every request carries it, so
reading it correctly is what lets a service answer for whichever
player is asking rather than for the account that happened to be
recorded.
"""
from .descriptor import Descriptor, Kind

# namespace 1 is cem_ea_id, the only value observed
NAMESPACE_EA = 1

PlayerRef = Descriptor("PlayerRef", [
    (1, "nucleus_id", Kind.VARINT),
    (2, "persona_id", Kind.VARINT),
    (3, "namespace", Kind.VARINT),
])

Timestamp = Descriptor("Timestamp", [
    (1, "seconds", Kind.VARINT),
])

PlatformInfo = Descriptor("PlatformInfo", [
    (1, "platform", Kind.TEXT),
])

ExternalIds = Descriptor("ExternalIds", [
    (1, "platform_id", Kind.TEXT),
    (2, "platform_display_id", Kind.TEXT),
])

Empty = Descriptor("Empty", [])


def player_ref(player):
    """Build a PlayerRef from a persona in the domain model."""
    return PlayerRef.build(nucleus_id=player.nucleus_id,
                           persona_id=player.persona_id,
                           namespace=NAMESPACE_EA)


def timestamp(seconds: int):
    return Timestamp.build(seconds=int(seconds))
