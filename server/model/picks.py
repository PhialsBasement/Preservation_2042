"""What an admin picked for the matches to come.

One backend can have several game servers. The sides, the next map and
the rules of a server are its own and sit on its game, so nothing of
one server can reach another. The rules also have a default for every
server, which counts until a server has a setting of its own. What a
running match was started with is a third thing, and kept in
`game.rules`.
"""
from dataclasses import dataclass, field

# the rules there are, and what they are with nobody asking for any
NO_RULES = {"versus": None, "presets": ()}


@dataclass
class Picks:
    """One server's own, for its next match."""

    # players against bots, and the presets, by name. what is not in
    # here follows the default. None and () are off, not missing
    rules: dict = field(default_factory=dict)
    # the team of a player, 1 or 2, by blaze id
    sides: dict = field(default_factory=dict)
    # a map and mode, whatever playlist somebody queues for. used once
    next_match: tuple = ()

    def __bool__(self) -> bool:
        return bool(self.rules or self.sides or self.next_match)


def rules_for(world, game=None) -> dict:
    """The rules the next match on this server starts with, or the
    defaults when no server is named."""
    picks = getattr(game, "picks", None) or Picks()
    found = {**NO_RULES, **getattr(world, "defaults", {}), **picks.rules}
    versus = found["versus"]
    return {"versus": dict(versus) if versus else None,
            "presets": list(found["presets"])}


def set_rule(world, game, name: str, value) -> None:
    """Give a server a rule of its own, or set the default."""
    (world.defaults if game is None else game.picks.rules)[name] = value


def follow_default(game, name: str) -> None:
    """Drop a server's own rule, which brings the default back."""
    game.picks.rules.pop(name, None)


def place_of(game) -> str:
    """Where a server listens.

    Its name has a number that goes up with every login, so after a
    restart only this tells that it is the same server.
    """
    return f"{game.host.external_ip}:{game.host.external_port}"


def put_aside(world, game) -> None:
    """A server left, or gave up its game: keep what it had."""
    if game.picks:
        world.picks_left[place_of(game)] = game.picks


def take_back(world, game) -> None:
    """It is back, and so are its picks."""
    game.picks = world.picks_left.pop(place_of(game), None) or Picks()


def forget_player(world, persona_id: int) -> None:
    """A deleted player has no side on any server."""
    for picks in [*world.picks_left.values(),
                  *(game.picks for game in list(world.games.values()))]:
        picks.sides.pop(persona_id, None)
