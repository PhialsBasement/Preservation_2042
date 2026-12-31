"""Read the live OnlineSettings object out of the running game.

Offsets come from the image's reflection tables, recovered in
data/settings_layout.txt. The values themselves live on the heap,
so this needs the game running with the REPL up. The menu is enough.

    python3 -m tools.online_settings
"""
import argparse

from tools.selfhost import Repl, settings_object

ONLINE_SETTINGS = 0x145FBA360
# the game's own cached Settings<OnlineSettings>() pointer
CACHED_OBJECT = 0x145BD1DC0

# OnlineSettings, runtime slot == ddf ordinal
FIELDS = {
    "Environment": (0xB4, "u32"),
    "IsSecure": (0x111, "bool"),
    "ClientIsPresenceEnabled": (0x110, "bool"),
    "ServerIsPresenceEnabled": (0x119, "bool"),
    "MinPlayerCapacity": (0xC8, "u32"),
    "ServerBackend": (0x100, "u32"),
    "ServerIsReconfigurable": (0x115, "bool"),
    "SupportHostMigration": (0x11A, "bool"),
    "ShouldControlBlaze": (0x10C, "bool"),
    "ShouldControlDirtySock": (0x112, "bool"),
    "ServerLoginPersonaName": (0x50, "str"),
    "ServerLoginEmail": (0x70, "str"),
    "TrustedLoginPath": (0x30, "str"),
    "TrustedLoginCertFilename": (0x68, "str"),
    "TrustedLoginKeyFilename": (0x90, "str"),
}
PLATFORMS = 0x58

# OnlinePlatformConfiguration, 0x38 bytes inline per element
PLATFORM_STRIDE = 0x38
PLATFORM_FIELDS = {
    "ServerBackends": 0x00,
    "ClientBackends": 0x08,
    "ServerGameBackends": 0x18,
    "Platform": 0x30,
    "IsFallback": 0x34,
}

# OnlineBackend is an extendable enum: values are name hashes
BACKEND_NAMES = ["Unknown", "Blaze", "BlazeInProc", "DirtySock", "Nucleus",
                 "FirstParty", "Lan", "Local", "Peer", "FrontEnd",
                 "Playground", "GameManagement", "Party"]
ENVIRONMENTS = ["Development", "Test", "Certification", "Production"]
# PresenceBackendData.BackendType, written by every data constructor
BACKEND_TYPE = 0x20


def name_hash(text: str) -> int:
    """Frostbite name hash: djb2 with xor, seed 5381."""
    h = 5381
    for c in text.encode():
        h = ((h * 33) ^ c) & 0xFFFFFFFF
    return h


BACKEND_BY_HASH = {name_hash("OnlineBackend_" + n): n for n in BACKEND_NAMES}


def backend_name(value: int) -> str:
    return BACKEND_BY_HASH.get(value, f"unknown hash {value:08x}")


def array(repl: Repl, slot: int):
    """A Frostbite array: element pointer, count stored just before it."""
    items = repl.qword(slot)
    if items == 0:
        return 0, 0
    return items, repl.dword(items - 4)


def string(repl: Repl, slot: int) -> str:
    ptr = repl.qword(slot)
    if ptr == 0:
        return "<null>"
    raw = repl.read(ptr, 64)
    text = raw.split(b"\0", 1)[0]
    if all(32 <= b < 127 for b in text):
        return text.decode() or "<empty>"
    return f"<ptr {ptr:x}>"


def value(repl: Repl, addr: int, kind: str):
    if kind == "bool":
        raw = repl.read(addr, 1)
        return bool(raw[0]) if raw else None
    if kind == "u32":
        return repl.dword(addr)
    if kind == "str":
        return string(repl, addr)
    return None


def backend_list(repl: Repl, slot: int, label: str):
    items, count = array(repl, slot)
    print(f"      {label}: {count} entries")
    for i in range(min(count, 16)):
        obj = repl.qword(items + i * 8)
        vtable = repl.qword(obj) if obj else 0
        kind = backend_name(repl.dword(obj + BACKEND_TYPE)) if obj else "null"
        print(f"        [{i}] {kind:16} object {obj:x} vtable {vtable:x}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=9999)
    args = parser.parse_args()

    repl = Repl(port=args.port)
    try:
        obj = repl.qword(CACHED_OBJECT)
        if obj == 0:
            obj = settings_object(repl, ONLINE_SETTINGS)
        if obj == 0:
            print("OnlineSettings object not found in the settings manager")
            return 1
        print(f"OnlineSettings object at {obj:x}")
        for name, (off, kind) in FIELDS.items():
            got = value(repl, obj + off, kind)
            note = ""
            if name == "ServerBackend" and isinstance(got, int):
                note = backend_name(got)
                got = f"{got:08x}"
            if name == "Environment" and isinstance(got, int):
                note = ENVIRONMENTS[got] if got < len(ENVIRONMENTS) else "?"
            print(f"  {name:28} +0x{off:03x} = {got} {note}")

        items, count = array(repl, obj + PLATFORMS)
        print(f"  Platforms                    +0x{PLATFORMS:03x} = {count} entries at {items:x}")
        for i in range(count):
            base = items + i * PLATFORM_STRIDE
            platform = repl.dword(base + PLATFORM_FIELDS["Platform"])
            fallback = repl.read(base + PLATFORM_FIELDS["IsFallback"], 1)
            print(f"    [{i}] platform {platform} fallback {bool(fallback[0]) if fallback else None}")
            for label in ("ClientBackends", "ServerBackends", "ServerGameBackends"):
                backend_list(repl, base + PLATFORM_FIELDS[label], label)
    finally:
        repl.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
