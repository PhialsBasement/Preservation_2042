"""EA Javelin's Shield service.

The client asks the anticheat service during its menu refresh. When
the answer is UNIMPLEMENTED it abandons the rest of that refresh and
never asks for rank, which leaves the XP display blank. Observed as a
clean correlation across four sessions: every run that called Shield
skipped getRankStatus, every run that did not called it.

This server runs no anticheat, so the truthful answer is an empty
success rather than an error. The whole service is answered the same
way because only one of its methods has been seen.
"""
from ..routing import router

SHIELD = "/Shield."


@router.service(SHIELD)
def shield(call):
    """Accept and drop anything the anticheat service asks."""
    return None
