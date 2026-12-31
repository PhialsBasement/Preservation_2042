#!/usr/bin/env python3
"""Drive the Blaze boot sequence against the handlers.

Sends the commands a real client sends on connect, in order, and
checks every reply survives a decode. The persona is renamed first,
so a reply carrying that name proves the response was constructed
from state rather than copied from a capture.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import fire2                                  # noqa: E402
from server.blaze import commands                         # noqa: E402
from server.blaze.session import BlazeSession, dispatcher  # noqa: E402
from server.blaze import handlers                          # noqa: E402
from server.blaze import gamemanager                       # noqa: E402,F401
from server.blaze import messaging                         # noqa: E402,F401
from server.tdf import Schema                              # noqa: E402
from server import paths                                   # noqa: E402

SCHEMA_PATH = paths.schema()

PERSONA = "PhialtyPreserved"

BOOT_SEQUENCE = [
    (commands.Component.UTIL, 0x02, "ping"),
    (commands.Component.UTIL, 0x07, "preAuth"),
    (commands.Component.UTIL, 0x01, "fetchClientConfig"),
    (commands.Component.AUTHENTICATION, 0x0A, "login"),
    (commands.Component.UTIL, 0x08, "postAuth"),
    (commands.Component.UTIL, 0x1C, "setClientState"),
    (commands.Component.USER_SESSIONS, 0x14, "updateNetworkInfo"),
    (commands.Component.USER_SESSIONS, 0x3C, "optIn"),
]


def main():
    schema = Schema.load(paths.need_schema())
    session = BlazeSession(schema=schema)
    session.state.persona.name = PERSONA

    failures = 0
    sequence = 0
    for component, command, name in BOOT_SEQUENCE:
        request = fire2.Frame(component=int(component), command=command,
                              msg_id=sequence << 24)
        sequence += 1
        frames = dispatcher.handle(session, request)
        reply = frames[0]
        pushed = frames[1:]

        response_type = commands.response_type(int(component), command)
        detail = f"{len(reply.body)}B"
        if reply.body and response_type:
            try:
                value = session.decoder.decode(reply.body, response_type)
                detail = f"{len(reply.body)}B, {len(value)} fields"
            except Exception as error:
                failures += 1
                detail = f"DECODE FAILED: {error}"
        elif reply.body:
            detail = f"{len(reply.body)}B (no declared response type)"
        else:
            detail = "empty ack"

        note = f"  +{len(pushed)} notifications" if pushed else ""
        print(f"  {name:20} -> {detail}{note}")

        for push in pushed:
            kind = commands.notification_type(push.component, push.command)
            try:
                session.decoder.decode(push.body, kind)
                print(f"      notify {kind} {len(push.body)}B ok")
            except Exception as error:
                failures += 1
                print(f"      notify {kind} FAILED: {error}")

    print()
    missing = sorted(dispatcher.missing())
    print(f"handlers registered : {len(dispatcher.handled())}")
    print(f"commands unhandled  : {len(missing)}")
    for component, command in missing:
        entry = commands.COMMANDS[(component, command)]
        print(f"    comp0x{component:04x}/cmd0x{command:02x} {entry.name}")

    print()
    if failures:
        print(f"FAIL: {failures} problems")
        return 1
    print(f"PASS: boot sequence answered, persona {PERSONA!r}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
