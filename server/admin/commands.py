"""The admin command set.

One model behind every transport. The line protocol calls this, and
so will the gRPC sendAdminCommand route, so a command's behaviour
lives in exactly one place.

Nothing here assumes one server or one player. A command that acts
on a server names it, or is routed by the match or the player it
names, and refuses to guess when the name fits more than one.

The vocabulary follows EA's own admin surface (kick, ban, unban,
level, restart, shutdown) because the client's own admin path
speaks those, which keeps the two routes honest about meaning.
"""
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass

from ..model.picks import follow_default, rules_for, set_rule

COMMANDS = {}
ORDER = []

# what the caller on this thread has selected. one connection is
# served per thread, so two admins keep their own current server
_caller = threading.local()


def caller_state() -> dict:
    """The state belonging to whoever is running this command."""
    found = getattr(_caller, "state", None)
    if found is None:
        found = {}
        _caller.state = found
    return found


@dataclass
class Command:
    """One command, and what a caller needs to know to use it."""

    name: str
    usage: str
    summary: str
    handler: object
    needs: int = 0


def command(name: str, usage: str, summary: str, needs: int = 0):
    """Register a handler under a name."""
    def keep(function):
        COMMANDS[name] = Command(name=name, usage=usage, summary=summary,
                                 handler=function, needs=needs)
        ORDER.append(name)
        return function
    return keep


def run(world, line: str, actor: str = "rcon", state: dict = None) -> str:
    """Run one command line and return what to print back."""
    _caller.state = state if state is not None else {}
    parts = (line or "").strip().split()
    if not parts:
        return ""
    name = parts[0].lower()
    args = parts[1:]
    found = COMMANDS.get(name)
    if found is None:
        return f"unknown command {name!r}, try help"
    if len(args) < found.needs:
        return f"usage: {found.usage}"
    lock = getattr(world, "admin_lock", None)
    try:
        if lock is not None:
            with lock:
                return found.handler(world, args, actor)
        return found.handler(world, args, actor)
    except Exception as error:
        return f"{name} failed: {error.__class__.__name__}: {error}"


# ---- finding players, matches and servers ----

def player_sessions(world) -> list:
    """Every connected player, servers left out."""
    return [entry for entry in getattr(world, "sessions", [])
            if getattr(entry, "is_server", False) is False]


def find_session(world, text: str):
    """The player a name or persona id names.

    An exact name wins, then a persona id, then a unique partial.
    Anything that fits more than one player is refused rather than
    guessed at, because guessing kicks the wrong person.
    """
    listed = player_sessions(world)
    wanted = (text or "").strip().lower()
    if not wanted:
        return None, "name somebody"
    exact = [entry for entry in listed
             if entry.state.persona.name.lower() == wanted]
    if len(exact) == 1:
        return exact[0], ""
    if len(exact) > 1:
        return None, f"{text!r} names {len(exact)} players, use a persona id"
    if wanted.isdigit():
        by_id = [entry for entry in listed
                 if str(entry.state.persona.persona_id) == wanted]
        if len(by_id) == 1:
            return by_id[0], ""
    partial = [entry for entry in listed
               if wanted in entry.state.persona.name.lower()]
    if len(partial) == 1:
        return partial[0], ""
    if not partial:
        return None, f"no player matches {text!r}"
    names = ", ".join(entry.state.persona.name for entry in partial)
    return None, f"{text!r} matches several: {names}"


def game_of(world, persona_id: int):
    """The match a player is seated in, if any."""
    for game in live_games(world):
        for player in game.players:
            if player.blaze_id == persona_id:
                return game
    return None


def live_games(world) -> list:
    """Matches, parties and squads left out."""
    return [game for game in list(getattr(world, "games", {}).values())
            if not getattr(game, "is_group", False)]


def server_key(world, game) -> str:
    """How a ban and a command name the server running a match."""
    session = world.dedicated_servers.get(game.game_id) if game else None
    if session is None:
        return ""
    return session.state.persona.name


def servers(world) -> list:
    """Every dedicated server, as (game, session)."""
    found = []
    for game_id, session in list(world.dedicated_servers.items()):
        game = world.games.get(game_id)
        if game is None or session not in world.sessions:
            continue
        found.append((game, session))
    return found


def pick_server(world, args) -> tuple:
    """The server a command acts on, and the arguments left.

    Named on the line by index, game id or name; otherwise the one
    that was selected; otherwise the only one there is. With
    several and no choice made it refuses, so a command never
    lands on a server the caller did not mean.
    """
    listed = servers(world)
    if not listed:
        return None, None, "no dedicated servers are connected", args
    if args:
        found = match_server(listed, args[0])
        if found is not None:
            return found[0], found[1], "", args[1:]
    chosen = caller_state().get("server")
    if chosen:
        for game, session in listed:
            if session.state.persona.name == chosen:
                return game, session, "", args
        return (None, None,
                f"the selected server {chosen!r} has gone, select another",
                args)
    if len(listed) == 1:
        return listed[0][0], listed[0][1], "", args
    return None, None, (f"several servers: {describe_servers(listed)}. "
                        f"use select <index>, or name one"), args


def pick_scope(world, args, known=()) -> tuple:
    """Whose setting a command is about: one server's own, or with
    `global` in front the default of them all, which is no match and
    no complaint.

    As in pick_server, but a short number in front belongs to the
    command: `versus 1 2` could be read two ways. So a server goes by
    its name or its match here. The words a command knows are never
    taken for part of a name.
    """
    first = args[0].lower() if args else ""
    if first == "global":
        return None, "", args[1:]
    if first and first not in known and not (
            first.isdigit() and len(first) < 4):
        found = match_server(servers(world), first)
        if found is not None:
            return found[0], "", args[1:]
    game, _, why, _ = pick_server(world, [])
    return game, why, args


@contextmanager
def loading(world, game, level: str):
    """Around telling a game server to load a map.

    It asks for the rules of the new mode before it answers, and then
    they have to be this server's, for that map. So only one load runs
    at a time.
    """
    with world.admin_lock:
        before, world.loading = world.loading, (game, level)
        try:
            yield
        finally:
            world.loading = before


def match_server(listed, text: str):
    """A server named by index, game id, exact name or a partial."""
    wanted = (text or "").strip().lower()
    if not wanted:
        return None
    if wanted.isdigit() and len(wanted) < 4:
        index = int(wanted)
        if 0 <= index < len(listed):
            return listed[index]
        return None
    for game, session in listed:
        if wanted in (session.state.persona.name.lower(),
                      str(game.game_id)):
            return game, session
    partial = [entry for entry in listed
               if wanted in entry[1].state.persona.name.lower()]
    return partial[0] if len(partial) == 1 else None


def describe_servers(listed) -> str:
    return ", ".join(f"[{index}] {session.state.persona.name}"
                     for index, (game, session) in enumerate(listed))


def on_server(world, args, command_text: str) -> str:
    """Run one host command against the server the args name."""
    from . import host
    game, session, why, rest = pick_server(world, args)
    if game is None:
        return why
    link, trouble = host.for_game(world, game)
    if link is None:
        return trouble
    full = f"{command_text} {' '.join(rest)}".strip()
    return f"{session.state.persona.name}: {host.tell(link, full)}"


# ---- reading ----

@command("help", "help [command]", "list commands, or explain one")
def _help(world, args, actor):
    if args:
        found = COMMANDS.get(args[0].lower())
        if found is None:
            return f"unknown command {args[0]!r}"
        return f"{found.usage}\n  {found.summary}"
    lines = ["commands:"]
    for name in ORDER:
        entry = COMMANDS[name]
        lines.append(f"  {entry.usage:<38} {entry.summary}")
    return "\n".join(lines)


@command("status", "status", "who is here and what is running")
def _status(world, args, actor):
    listed = player_sessions(world)
    bans = getattr(world, "bans", None)
    return "\n".join([
        f"players: {len(listed)}",
        f"matches: {len(live_games(world))}",
        f"servers: {len(servers(world))}",
        f"bans: {len(bans.entries) if bans else 0}",
        f"region: {getattr(world, 'region', '')}",
    ])


@command("servers", "servers", "every dedicated server and its admin port")
def _servers(world, args, actor):
    from . import host
    listed = servers(world)
    if not listed:
        return "no dedicated servers are connected"
    chosen = caller_state().get("server")
    lines = []
    for index, (game, session) in enumerate(listed):
        link, why = host.for_game(world, game)
        where = f"{link.host}:{link.port}" if link else why
        state = getattr(game.state, "name", game.state)
        name = session.state.persona.name
        lines.append(f"{'*' if name == chosen else ' '}[{index}] "
                     f"{name:<22} {game.game_id}  {game.level}/{game.mode}  "
                     f"{state}  {len(game.players)} player(s)  admin {where}")
    lines.append("select <index> to act on one without naming it")
    return "\n".join(lines)


@command("select", "select [index]",
         "act on this server until you select another")
def _select(world, args, actor):
    listed = servers(world)
    if not listed:
        return "no dedicated servers are connected"
    state = caller_state()
    if not args:
        chosen = state.get("server")
        if not chosen:
            return (f"nothing selected. servers: "
                    f"{describe_servers(listed)}")
        return f"selected: {chosen}"
    if args[0].lower() in ("none", "clear", "off"):
        state.pop("server", None)
        return "selection cleared"
    found = match_server(listed, args[0])
    if found is None:
        return (f"no server {args[0]!r}. servers: "
                f"{describe_servers(listed)}")
    game, session = found
    state["server"] = session.state.persona.name
    return (f"selected {session.state.persona.name} ({game.game_id}), "
            f"{game.level}/{game.mode}")


@command("players", "players [server]", "everyone connected, with their match")
def _players(world, args, actor):
    listed = player_sessions(world)
    if not listed:
        return "nobody is connected"
    only = args[0].lower() if args else ""
    lines = [f"{'name':<20} {'persona':<16} {'server':<22} team"]
    shown = 0
    for entry in listed:
        persona = entry.state.persona
        game = game_of(world, persona.persona_id)
        where = server_key(world, game) if game else ""
        if only and only not in where.lower():
            continue
        team = ""
        if game is not None:
            seat = next((p for p in game.players
                         if p.blaze_id == persona.persona_id), None)
            team = str(seat.team) if seat else ""
        lines.append(f"{persona.name:<20} {persona.persona_id:<16} "
                     f"{where:<22} {team}")
        shown += 1
    if shown == 0:
        return f"nobody matches {only!r}"
    return "\n".join(lines)


@command("games", "games", "every match, with its level and roster")
def _games(world, args, actor):
    games = live_games(world)
    if not games:
        return "no matches"
    lines = []
    for game in games:
        state = getattr(game.state, "name", game.state)
        where = server_key(world, game) or "peer hosted"
        lines.append(f"{game.game_id}  {game.level}/{game.mode}  "
                     f"{state}  {len(game.players)} player(s)  {where}")
    return "\n".join(lines)


# ---- acting on players ----

@command("kick", "kick <player> [reason]", "remove a player from their match",
         needs=1)
def _kick(world, args, actor):
    from . import host
    from ..blaze.gamemanager import remove_from_game
    from ..model.game import PlayerRemovedReason
    session, why = find_session(world, args[0])
    if session is None:
        return why
    persona = session.state.persona
    game = game_of(world, persona.persona_id)
    if game is None:
        return f"{persona.name} is not in a match"
    reason = " ".join(args[1:]) or "kicked by an admin"
    # the server holding their game connection is told first,
    # since clearing our roster alone leaves them playing
    link, trouble = host.for_game(world, game)
    said = host.tell(link, f"kick {persona.name}") if link else trouble
    remove_from_game(session, game, persona.persona_id,
                     PlayerRemovedReason.PLAYER_KICKED)
    where = server_key(world, game) or str(game.game_id)
    print(f"  rcon: {actor} kicked {persona.name} "
          f"({persona.persona_id}) from {where}: {reason}")
    return f"kicked {persona.name} from {where}: {reason}\n  server: {said}"


@command("ban", "ban <player> [reason]",
         "kick a player and refuse them a seat on that server", needs=1)
def _ban(world, args, actor):
    return _ban_scoped(world, args, actor, everywhere=False)


@command("gban", "gban <player> [reason]",
         "ban a player from every server this backend runs", needs=1)
def _gban(world, args, actor):
    return _ban_scoped(world, args, actor, everywhere=True)


def _ban_scoped(world, args, actor, everywhere: bool) -> str:
    from . import host
    from ..blaze.gamemanager import remove_from_game
    from ..model.bans import EVERYWHERE
    from ..model.game import PlayerRemovedReason
    store = getattr(world, "bans", None)
    if store is None:
        return "no ban store, start with --bans"
    reason = " ".join(args[1:]) or "banned by an admin"
    session, why = find_session(world, args[0])
    if session is None:
        return _ban_absent(world, store, args[0], reason, actor,
                           everywhere) or why
    persona = session.state.persona
    game = game_of(world, persona.persona_id)
    where = EVERYWHERE if everywhere else server_key(world, game)
    if everywhere is False and where == "":
        return (f"{persona.name} is on no dedicated server, so name the "
                f"scope: gban bans them from every server")
    store.add(persona.persona_id, persona.name, reason, actor, where)
    said = ""
    if game is not None:
        if persona.persona_id not in game.banned:
            game.banned.append(persona.persona_id)
        link, trouble = host.for_game(world, game)
        said = host.tell(link, f"kick {persona.name}") if link else trouble
        remove_from_game(session, game, persona.persona_id,
                         PlayerRemovedReason.PLAYER_KICKED)
    scope = "every server" if everywhere else where
    print(f"  rcon: {actor} banned {persona.name} "
          f"({persona.persona_id}) from {scope}: {reason}")
    tail = f"\n  server: {said}" if said else ""
    return (f"banned {persona.name} ({persona.persona_id}) from "
            f"{scope}: {reason}{tail}")


def _ban_absent(world, store, text: str, reason: str, actor: str,
                everywhere: bool) -> str:
    """Ban a persona id for somebody who is not connected."""
    from ..model.bans import EVERYWHERE
    if text.strip().isdigit() is False:
        return ""
    if everywhere is False:
        return ("that player is away, so there is no server to scope the "
                "ban to. gban bans them from every server")
    persona_id = int(text.strip())
    store.add(persona_id, "", reason, actor, EVERYWHERE)
    print(f"  rcon: {actor} banned persona {persona_id} everywhere: {reason}")
    return f"banned persona {persona_id} from every server: {reason}"


@command("unban", "unban <player> [server]",
         "lift a ban, on one server or everywhere", needs=1)
def _unban(world, args, actor):
    store = getattr(world, "bans", None)
    if store is None:
        return "no ban store, start with --bans"
    found = store.find(args[0])
    if not found:
        return f"no ban matches {args[0]!r}"
    wanted = args[1].lower() if len(args) > 1 else ""
    if wanted:
        found = [ban for ban in found if ban.server.lower() == wanted]
        if not found:
            return f"{args[0]!r} is not banned on {args[1]!r}"
    persona_ids = {ban.persona_id for ban in found}
    if len(persona_ids) > 1:
        names = ", ".join(f"{ban.name or ban.persona_id}" for ban in found)
        return f"{args[0]!r} matches several: {names}"
    persona_id = found[0].persona_id
    label = found[0].name or persona_id
    gone = 0
    for ban in found:
        gone += store.remove(persona_id, ban.server)
    # a ban also names the match it was given in, so lifting it
    # has to clear both or the player stays locked out of that one
    cleared = 0
    for game in live_games(world):
        if persona_id in game.banned:
            game.banned.remove(persona_id)
            cleared += 1
    print(f"  rcon: {actor} lifted {gone} ban(s) on {label}")
    tail = f", cleared from {cleared} match(es)" if cleared else ""
    return f"lifted {gone} ban(s) on {label}{tail}"


@command("banlist", "banlist [server]", "every ban being kept")
def _banlist(world, args, actor):
    store = getattr(world, "bans", None)
    if store is None:
        return "no ban store, start with --bans"
    listed = store.all()
    wanted = args[0].lower() if args else ""
    if wanted:
        listed = [ban for ban in listed if ban.server.lower() == wanted]
    if not listed:
        return f"no bans on {args[0]!r}" if wanted else "no bans"
    lines = []
    for ban in listed:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(ban.at))
        lines.append(f"{ban.persona_id:<16} {ban.name or '?':<20} "
                     f"{ban.where:<22} {when}  {ban.reason}")
    return "\n".join(lines)


@command("say", "say <text>", "send a message to everybody", needs=1)
def _say(world, args, actor):
    from ..blaze.messaging import broadcast
    text = " ".join(args)
    told = broadcast(world, text, actor)
    print(f"  rcon: {actor} said {text!r} to {told} player(s)")
    return f"said to {told} player(s): {text}"


# ---- acting on a server ----

@command("roster", "roster [server]",
         "who the game server itself has on its roster")
def _roster(world, args, actor):
    return on_server(world, args, "players")


@command("serverinfo", "serverinfo [server]",
         "what a game server reports about itself")
def _serverinfo(world, args, actor):
    return on_server(world, args, "info")


@command("level", "level [server] <MAP> [MODE]",
         "that server loads a level through its own loader")
def _level(world, args, actor):
    from . import host
    game, session, why, rest = pick_server(world, args)
    if game is None:
        return why
    if not rest:
        return "usage: level [server] <MAP> [MODE]"
    link, trouble = host.for_game(world, game)
    if link is None:
        return trouble
    with loading(world, game, rest[0]):
        said = host.tell(link, "level " + " ".join(rest))
    _follow_level(world, game, rest[0], rest[1] if len(rest) > 1 else "",
                  "posted" in said)
    print(f"  rcon: {actor} sent {session.state.persona.name} to {rest[0]}")
    return f"{session.state.persona.name}: {said}"


@command("restart", "restart [server]", "that server loads its level again")
def _restart(world, args, actor):
    print(f"  rcon: {actor} restarted a level")
    return _new_round(world, args)


@command("nextround", "nextround [server]",
         "the round restarts on the same level, as restartRound does")
def _nextround(world, args, actor):
    print(f"  rcon: {actor} started the next round")
    return _new_round(world, args)


def _new_round(world, args) -> str:
    """Load the level again, which is another match for the history."""
    said = on_server(world, args, "restart")
    game = pick_server(world, args)[0]
    if game is not None and "posted" in said and \
            game.game_id in world.matches.live:
        world.matches.started(game)
    return said


@command("nextlevel", "nextlevel [server]",
         "the server loads the next level in its rotation")
def _nextlevel(world, args, actor):
    from . import host
    game, session, why, rest = pick_server(world, args)
    if game is None:
        return why
    entry, trouble = _next_in_rotation(world, game)
    if entry is None:
        return trouble
    link, why = host.for_game(world, game)
    if link is None:
        return why
    with loading(world, game, entry["map"]):
        said = host.tell(link, f"level {entry['path']} {entry['mode']}")
    _follow_level(world, game, entry["map"], entry["mode"],
                  "posted" in said)
    print(f"  rcon: {actor} sent {session.state.persona.name} to "
          f"{entry['map']}")
    return f"{session.state.persona.name}: {said}"


def _next_in_rotation(world, game) -> tuple:
    """The next map and mode for this match, from its own mix.

    The rotation is ours to keep, since the server holds one level
    at a time, so the entry is resolved here and the server is
    told which level to load.
    """
    from ..blaze.matchmaking import load_mix
    from ..blaze.gamemanager import _selfhost_mode
    from tools.selfhost import resolve_level
    mix_id = game.attributes.get("mixId", "")
    mix = load_mix(getattr(world, "content", None), mix_id)
    if mix is None or not mix.rotation:
        return None, (f"match {game.game_id} has no rotation "
                      f"({mix_id!r}), so name a level instead")
    index = world.map_index(mix.mix_id, len(mix.rotation))
    entry = dict(mix.entry(index))
    return {"map": entry["map"],
            "mode": _selfhost_mode(entry),
            "path": resolve_level(entry["map"])}, ""


@command("bots", "bots [server] [count|fill|off]",
         "fill one server's match with bots")
def _bots(world, args, actor):
    from . import host
    game, session, why, rest = pick_server(world, args)
    if game is None:
        return why
    link, trouble = host.for_game(world, game)
    if link is None:
        return trouble
    said = host.tell(link, full_bots(world, game, rest))
    print(f"  rcon: {actor} set bots on {session.state.persona.name}")
    return f"{session.state.persona.name}: {said}"


def full_bots(world, game, words, mode: str = "") -> str:
    """The `bots` line for the game server. A full team is as large as
    the match's rules make it, which the server does not know."""
    from ..blaze.gamemanager import full_team
    words = [word.lower() for word in words] or ["fill"]
    if words == ["fill"]:
        most = full_team(world, game, mode)
        words += [str(most)] if most else []
    return " ".join(["bots", *words])


RULE_WORDS = ("off", "default")
ANY_SERVER = ("no game server is connected. put `global` in front to set "
              "what every server starts with")


def _scope(world, args, known) -> tuple:
    """The same as pick_scope, with help when there is no server."""
    game, why, rest = pick_scope(world, args, (*RULE_WORDS, *known))
    return game, why if servers(world) or not why else ANY_SERVER, rest


def _where(world, game, name: str) -> str:
    """What a rule was set for, in front of what it is by now."""
    if game is None:
        return "every server without its own, from the next match"
    kept = "its own" if name in game.picks.rules else "the default"
    return f"{server_key(world, game)}, from the next match ({kept})"


@command("versus", "versus [server|global] [1|2|off|default] [bots|full] "
         "[players] [pve]",
         "from the next match on, every player on one team against bots")
def _versus(world, args, actor):
    """Players on one team, bots on the other.

    Every server has the global setting until it gets its own, and
    `default` takes that away again. Kept until the backend stops. A
    match that is already up keeps its teams and rules.
    """
    usage = ("usage: versus [server|global] <1|2|off|default> "
             "[bots 1..64|full] [players 1..64] [pve]")
    game, why, rest = _scope(world, args, ("1", "2", "full", "pve"))
    if why:
        return why
    words = [word.lower() for word in rest]
    if words == ["default"] and game is not None:
        follow_default(game, "versus")
    elif words == ["off"]:
        set_rule(world, game, "versus", None)
    elif words:
        fixed = words[-1] == "pve"
        numbers = words[:-1] if fixed else words
        # 0 is a full team, as large as the next match's mode has them
        full = numbers[1:2] == ["full"]
        if full:
            numbers[1] = "0"
        if not (1 <= len(numbers) <= 3 and all(n.isdecimal()
                                               for n in numbers)):
            return usage
        side, bots, humans = [int(n) for n in numbers] + \
            [0, 2][len(numbers) - 1:]
        full = full or len(numbers) == 1
        if side not in (1, 2) or not (1 <= (bots or full) <= 64 and
                                      1 <= humans <= 64):
            return usage
        set_rule(world, game, "versus", {"side": side, "bots": bots,
                                         "humans": humans, "fixed": fixed})
    now = rules_for(world, game)["versus"]
    where = _where(world, game, "versus")
    if words:
        print(f"  rcon: {actor} set versus {' '.join(words)}: {where}")
    if now is None:
        return f"{where}: versus is off" + ("" if words else f". {usage}")
    return (f"{where}: up to {now['humans']} player(s) on team "
            f"{now['side']}, {now['bots'] or 'a full team of'} "
            f"{'PvE ' if now['fixed'] else ''}bots on team "
            f"{3 - now['side']}")


@command("presets", "presets [server|global] [name ...|off|default]",
         "ready made rules for the next match, such as hardcore")
def _presets(world, args, actor):
    """Switch rule presets on, in place of the ones before."""
    from ..content import arena
    from ..panel import rules
    game, why, rest = _scope(world, args, rules.PRESETS)
    if why:
        return why
    words = [word.lower() for word in rest]
    if words == ["default"] and game is not None:
        follow_default(game, "presets")
    elif words:
        try:
            picked = rules.chosen([] if words == ["off"] else words)
            # one that does not fit should fail here, where somebody
            # is looking, and not as the match starts
            base = arena.named("rush")
            if base:
                arena.adjust(base, rules.settings(
                    picked, game.level if game else "",
                    rules_for(world, game)["versus"])
                    or {"XpCapValue": "10000"})
        except ValueError as error:
            return f"{error} There are: {', '.join(rules.PRESETS)}."
        set_rule(world, game, "presets", picked)
    where = _where(world, game, "presets")
    if words:
        print(f"  rcon: {actor} set presets {' '.join(words)}: {where}")
    return f"{where}: {' '.join(rules_for(world, game)['presets']) or 'none'}"


@command("nextmatch", "nextmatch [server] [<MAP> <MODE>|off]",
         "the map of that server's next match, whatever is searched for")
def _nextmatch(world, args, actor):
    from tools.selfhost import LEVEL_PATHS
    game, why, rest = pick_scope(world, args, ("off",))
    if why:
        return why
    if game is None or len(rest) > 2:
        return "usage: nextmatch [server] [<MAP> <MODE>|off]"
    if [word.lower() for word in rest] == ["off"]:
        game.picks.next_match = ()
    elif rest:
        level = next((name for name in LEVEL_PATHS
                      if name.lower() == rest[0].lower()), "")
        if not level or LEVEL_PATHS[level].startswith("Mica/"):
            return f"the server cannot load {rest[0]!r}"
        if len(rest) < 2 or not rest[1].isalnum():
            return "usage: nextmatch [server] [<MAP> <MODE>|off]"
        game.picks.next_match = level, rest[1]
    picked = " ".join(game.picks.next_match) or "as the player searches"
    where = server_key(world, game)
    if rest:
        print(f"  rcon: {actor} set the next match of {where}: {picked}")
    return f"{where}, next match: {picked}"


@command("team", "team [server] <player> <1|2|auto>",
         "move a player to a team, in the match they are in and the next",
         needs=2)
def _team(world, args, actor):
    """Pick a player's team on one server.

    Somebody in a match changes sides there and then, without leaving
    it, and that match says which server is meant. The pick is kept,
    so they land on that team in later matches there too, until it is
    set to auto or the backend stops.
    """
    from . import sides
    # this used to send people out of the match, which `now` asked for
    words = args[:-1] if args[-1].lower() == "now" and len(args) > 2 \
        else args
    who, side = words[:-1], words[-1].lower()
    if side not in ("1", "2", "auto"):
        return "usage: team [server] <player> <1|2|auto>"
    session, why = find_session(world, " ".join(who))
    game = None
    if session is None and len(who) > 1:
        # a name can have a space in it, so the server comes second
        named, _, rest = pick_scope(world, who)
        if named is not None and len(rest) < len(who):
            game = named
            session, why = find_session(world, " ".join(rest))
    if session is None:
        return why
    persona = session.state.persona
    playing = game_of(world, persona.persona_id)
    if game is None and playing is not None and server_key(world, playing):
        game = playing
    if game is None:
        game, _, why, _ = pick_server(world, [])
        if game is None:
            return why
    where = server_key(world, game)
    print(f"  rcon: {actor} set team {side} for {persona.name} on {where}")
    if side == "auto":
        game.picks.sides.pop(session.state.blaze_id, None)
        return f"{persona.name} goes to whichever team has room on {where}"
    game.picks.sides[session.state.blaze_id] = int(side)
    if game is not playing:
        return f"{persona.name} goes to team {side} on joining {where}"
    return sides.move(world, game, session, int(side))[1]


@command("minplayers", "minplayers [server] [n]",
         "how many players a round needs to start")
def _minplayers(world, args, actor):
    return on_server(world, args, "minplayers")


@command("shutdown", "shutdown [server] [now]",
         "the server shuts itself down, at the end of the round or now")
def _shutdown(world, args, actor):
    print(f"  rcon: {actor} asked a server to shut down")
    return on_server(world, args, "shutdown")


def _follow_level(world, game, level: str, mode: str, posted: bool):
    """Keep this match describing the level its server is loading."""
    from ..blaze.gamemanager import notify_attributes, sessions_of
    short = level.rsplit("/", 1)[-1]
    game.level = short
    update = {"level": short}
    if mode:
        game.mode = mode
        update["mode"] = mode
    game.attributes.update(update)
    before = world.matches.live.get(game.game_id)
    world.matches.seen(game)
    # the same map again, with other rules maybe, is another match too
    if posted and before and \
            world.matches.live.get(game.game_id) is before:
        world.matches.started(game)
    for other in sessions_of(world, game):
        notify_attributes(other, game, update)
