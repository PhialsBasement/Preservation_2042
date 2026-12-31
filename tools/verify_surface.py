#!/usr/bin/env python3
"""Drive every Blaze command this server answers, and stop at the
first one that is wrong.

The client's own tables name 204 commands across 8 components. Each
is sent through the dispatcher the way a frame from the client
arrives, in a fresh world holding a logged in player and a party. A
command fails when it has no handler, when the handler raises, when
its reply does not decode as the declared reply type byte for byte,
when it answers although it declares no reply, or when it pushes a
notification that is unmapped or does not survive a decode.

Run it as a module, so tools/types.py cannot shadow the stdlib:

    python3 -u -m tools.verify_surface
"""
from pathlib import Path

from server import fire2
from server.blaze import commands
from server.blaze import registry  # noqa: F401  (registers handlers)
from server.blaze.commands import Component
from server.blaze.session import BlazeSession, dispatcher
from server.content import ContentStore
from server.model.world import World
from server.tdf import Schema
from server import paths

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = paths.schema()
CONTENT_PATH = ROOT / "data" / "content.bfa"

EXPECTED = {
    Component.AUTHENTICATION: 25,
    Component.GAME_MANAGER: 71,
    Component.REDIRECTOR: 4,
    Component.STATS: 28,
    Component.UTIL: 23,
    Component.MESSAGING: 6,
    Component.GAME_REPORTING: 16,
    Component.USER_SESSIONS: 31,
}
NOTIFICATIONS = 56
REQUEST_ID = 0x01000000


class SurfaceError(AssertionError):
    """A command the server answers wrongly."""


def check_table(schema):
    """The table covers the client's surface and names real types."""
    for component, count in EXPECTED.items():
        found = sum(1 for key in commands.COMMANDS if key[0] == component)
        if found != count:
            raise SurfaceError(f"{component.name}: {found} commands, "
                               f"the client names {count}")
    if len(commands.NOTIFICATIONS) != NOTIFICATIONS:
        raise SurfaceError(f"{len(commands.NOTIFICATIONS)} notifications, "
                           f"the client names {NOTIFICATIONS}")
    for key, entry in commands.COMMANDS.items():
        for name in (entry.request, entry.response):
            if name and schema.info(name) is None:
                raise SurfaceError(f"{entry.name}: no type {name}")
        if key not in dispatcher.handlers:
            raise SurfaceError(f"{entry.name} 0x{key[0]:04x}/"
                               f"0x{key[1]:02x}: no handler")
    for key, name in commands.NOTIFICATIONS.items():
        if schema.info(name) is None:
            raise SurfaceError(f"notification {key}: no type {name}")
    print(f"table: {len(commands.COMMANDS)} commands, "
          f"{len(commands.NOTIFICATIONS)} notifications, all handled")


def request(component, command, body=b""):
    return fire2.Frame(component=int(component), command=command,
                       msg_id=REQUEST_ID, body=body)


def fixture(schema, content):
    """A logged in player holding a party, with pushes cleared."""
    session = BlazeSession(schema=schema, world=World(), content=content)
    dispatcher.handle(session, request(Component.AUTHENTICATION, 0x0A))
    template = session.build("Blaze::GameManager::CreateGameTemplateRequest",
                             {"TMPN": "party"})
    dispatcher.handle(session, request(Component.GAME_MANAGER, 0x0A,
                                       session.encoder.encode(template)))
    session.notifications = []
    party = next(iter(session.world.games))
    return session, party


def sample(session, type_name, game_id):
    """Request values that point at the fixture's player and party."""
    persona = session.state.persona
    values = {}
    for member in session.schema.info(type_name).members:
        tag, declared = member.tag, member.type_name
        if tag in ("GID", "GMID") and declared == "uint64_t":
            values[tag] = game_id
        elif tag in ("PID", "BUID", "BID", "ID", "HOST") and \
                declared == "int64_t":
            values[tag] = persona.persona_id
        elif tag in ("GIDL", "GLST") and declared == "list<uint64_t>":
            values[tag] = [game_id]
        elif tag == "PLST" and declared == "list<string>":
            values[tag] = [persona.name]
        elif tag in ("NAME", "PREF") and declared == "string":
            values[tag] = persona.name
    return values


def roundtrip(session, body, type_name, label):
    """Decoding then encoding must give back the same bytes."""
    try:
        tree = session.decoder.decode(body, type_name)
    except Exception as exc:
        raise SurfaceError(f"{label}: does not decode as {type_name}: "
                           f"{exc}") from exc
    again = session.encoder.encode(tree)
    if again != body:
        raise SurfaceError(f"{label}: {type_name} does not re-encode "
                           f"({len(body)}B in, {len(again)}B out)")


def exercise(schema, content, key, entry):
    session, party = fixture(schema, content)
    component, command = key
    body = b""
    if entry.request:
        built = session.build(entry.request,
                              sample(session, entry.request, party))
        body = session.encoder.encode(built)
    label = f"0x{component:04x}/0x{command:02x} {entry.name}"
    frames = dispatcher.handle(session, request(component, command, body))
    reply, pushes = frames[0], frames[1:]
    if reply.body:
        if not entry.response:
            raise SurfaceError(f"{label}: answered {len(reply.body)}B "
                               f"but declares no reply")
        roundtrip(session, reply.body, entry.response, label)
    for push in pushes:
        name = commands.notification_type(push.component, push.command)
        if not name:
            raise SurfaceError(f"{label}: pushed unmapped notification "
                               f"0x{push.component:04x}/"
                               f"0x{push.command:02x}")
        if push.body:
            roundtrip(session, push.body, name, f"{label} push")
    print(f"ok {label}: reply {len(reply.body)}B, {len(pushes)} push(es)",
          flush=True)


def main():
    schema = Schema.load(paths.need_schema())
    content = ContentStore()
    content.load(CONTENT_PATH)
    check_table(schema)
    for key in sorted(commands.COMMANDS):
        exercise(schema, content, key, commands.COMMANDS[key])
    print(f"all {len(commands.COMMANDS)} commands answered correctly")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
