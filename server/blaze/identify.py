"""Name a message the command map does not cover yet.

A capture only shows the commands one session happened to send, so
the client can always arrive with a command id we have never seen.
Rather than guess what it is, read the tags off the wire and ask the
schema which classes carry exactly those members. That is the same
tag matching that produced the command map in the first place, and
it is self validating: a wrong answer fails to account for a tag.
"""
from ..tdf import wire


def top_level_tags(body: bytes) -> list:
    """The tags at the top level of a TDF body, in wire order.

    Values are skipped by length rather than parsed, because the
    point is to identify the message, not to read it.
    """
    from ..tdf.types import STRUCT_TERMINATOR
    tags = []
    pos = 0
    while pos < len(body):
        if body[pos] == STRUCT_TERMINATOR:
            break
        try:
            tag, pos = wire.decode_tag(body, pos)
        except (wire.WireError, IndexError, ValueError):
            break
        if pos >= len(body):
            break
        kind = body[pos]
        pos += 1
        tags.append(tag)
        pos = _skip(body, pos, kind)
        if pos < 0:
            break
    return tags


def _skip(body: bytes, pos: int, kind: int, depth: int = 0) -> int:
    """Step over one value of the given wire type."""
    try:
        if kind == 0x00:
            _, pos = wire.decode_int(body, pos)
            return pos
        if kind == 0x01:
            _, pos = wire.decode_string(body, pos)
            return pos
        if kind == 0x02:
            _, pos = wire.decode_blob(body, pos)
            return pos
        if kind == 0x03 and depth < 6:
            return _skip_struct(body, pos, depth)
    except (wire.WireError, IndexError, ValueError):
        return -1
    # lists, maps and generics end the scan. the tags read so far
    # are enough to name a message, and guessing risks nonsense
    return -1


def _skip_struct(body: bytes, pos: int, depth: int) -> int:
    """Step over a nested struct, which ends on a terminator byte."""
    from ..tdf.types import STRUCT_TERMINATOR
    while pos < len(body):
        if body[pos] == STRUCT_TERMINATOR:
            return pos + 1
        tag, pos = wire.decode_tag(body, pos)
        if pos >= len(body):
            return -1
        kind = body[pos]
        pos = _skip(body, pos + 1, kind, depth + 1)
        if pos < 0:
            return -1
    return -1


def candidates(schema, tags, limit: int = 6) -> list:
    """Schema classes whose members cover these tags.

    Ranked by how tightly the class fits: every tag explained, and
    the fewest unused members left over.
    """
    wanted = set(tags)
    if not wanted:
        return []
    found = []
    for name, info in schema.types.items():
        members = set(getattr(info, "by_tag", ()) or ())
        if members and wanted.issubset(members):
            found.append((len(members - wanted), len(members), name))
    found.sort()
    return [name for _, _, name in found[:limit]]


def fits(decoder, body: bytes, names) -> list:
    """Of these classes, the ones that decode the body exactly.

    Consuming every byte is the discriminator. A class that leaves
    bytes over, or overruns, is the wrong answer whatever its tags
    look like.
    """
    exact = []
    for name in names:
        try:
            decoder.decode(body, name)
        except Exception:
            continue
        exact.append(name)
    return exact


def summarise(decoder, body: bytes, name: str, limit: int = 6) -> str:
    """A short look at what a decoded message actually says."""
    try:
        tree = decoder.decode(body, name)
    except Exception as exc:
        return f"decode failed: {exc}"
    parts = []
    for entry in tree.fields[:limit]:
        parts.append(f"{entry.tag}={_preview(entry.value)}")
    return " ".join(parts)[:900]


def _preview(value, depth: int = 0) -> str:
    """A short rendering of one decoded value.

    A map and a list both expose `items`, so they are told apart by
    whether an entry is a key and value pair.
    """
    if depth > 2:
        return "..."
    items = getattr(value, "items", None)
    if items is not None:
        shown = []
        for item in list(items)[:5]:
            if isinstance(item, tuple) and len(item) == 2:
                shown.append(f"{item[0]}={_preview(item[1], depth + 1)}")
            else:
                shown.append(_preview(item, depth + 1))
        more = "..." if len(list(items)) > 5 else ""
        return "{" + ", ".join(shown) + more + "}"
    fields = getattr(value, "fields", None)
    if fields is not None:
        inner = ", ".join(f"{f.tag}={_preview(f.value, depth + 1)}"
                          for f in fields[:5])
        return "(" + inner + ")"
    return repr(value)[:60]


def describe(schema, component: int, command: int, body: bytes,
             decoder=None) -> str:
    """One line naming an unmapped command as best we can."""
    tags = top_level_tags(body)
    shown = ",".join(tags) if tags else "no readable tags"
    names = candidates(schema, tags)
    head = (f"unmapped comp0x{component:04x}/cmd0x{command:02x} "
            f"{len(body)}B tags=[{shown}]")
    if decoder is not None and names:
        # a full decode is cheap and discriminating, so cast wider
        exact = fits(decoder, body, candidates(schema, tags, limit=400))
        if exact:
            best = exact[0]
            return (f"{head} decodes exactly as {best}"
                    f"{' (or ' + ', '.join(exact[1:]) + ')' if exact[1:] else ''}"
                    f" :: {summarise(decoder, body, best)}")
    if names:
        return f"{head} looks like: {', '.join(names)}"
    return f"{head} no class matches"
