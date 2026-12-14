"""Read bounded sign labels for inspection. Never reserialize, interpret or run their data."""

import json

from . import nbt

STRING = 8
MAX_SIDE_BYTES = 16384
MAX_LINE = 256


def is_sign(state):
    name = state.partition("[")[0]
    return name.startswith("minecraft:") and name.endswith("_sign")


def string(tag):
    # NBT modified UTF-8 encodes NUL specially and supplementary characters as
    # paired UTF-16 surrogates. Decode a copy only, leaving the original tag intact.
    raw = bytes(tag.expect(STRING)[2:]).replace(b"\xc0\x80", b"\0")
    text = raw.decode("utf-8", "surrogatepass")
    return text.encode("utf-16-le", "surrogatepass").decode("utf-16-le")


def literal(value):
    """A legacy component can contain styled runs. Ignore click/hover metadata."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return "".join(literal(child) for child in value)
    if isinstance(value, dict) and isinstance(value.get("text"), str):
        return value["text"] + literal(value.get("extra", []))
    raise ValueError("Nonliteral component")


def items(tag):
    reader = nbt.Reader(tag.expect(nbt.LIST))
    kind, count = reader.byte(), reader.count()
    for _ in range(count):
        yield reader.payload(kind)


def component(tag):
    if tag.kind == STRING:
        text = string(tag)
        # Modern literal strings and older serialized text components both
        # occur in Sponge exports. Do not try to resolve translations, selectors
        # or other dynamic data against a server.
        if text.lstrip().startswith(("{", "[", '"')):
            try:
                value = json.loads(text)
            except json.JSONDecodeError:
                return text
            return literal(value)
        return text
    if tag.kind == nbt.LIST:
        return "".join(component(part) for part in items(tag))
    fields = tag.fields()
    if b"" in fields:
        return component(fields[b""])
    if b"text" not in fields:
        raise ValueError("Nonliteral component")
    label = string(fields[b"text"])
    if b"extra" in fields:
        label += component(fields[b"extra"])
    return label


def read_side(tile, side):
    """Return plain lines, or None for absent, malformed, dynamic or excessive text."""
    if tile is None or len(tile.data) > MAX_SIDE_BYTES * 2:
        return None
    try:
        fields = tile.fields()
        if b"Data" in fields:
            fields = fields[b"Data"].fields()
        key = side.encode("ascii") + b"_text"
        if key in fields:
            messages = fields[key].fields()[b"messages"]
            if len(messages.data) > MAX_SIDE_BYTES:
                return None
            parts = list(items(messages))
            if len(parts) != 4:
                return None
            lines = [component(part) for part in parts]
        elif side == "front" and any(f"Text{i}".encode() in fields for i in range(1, 5)):
            lines = [
                component(fields[k]) if k in fields else ""
                for k in (b"Text1", b"Text2", b"Text3", b"Text4")
            ]
        else:
            return None
        for line in lines:
            if len(line) > MAX_LINE:
                return None
            line.encode("utf-8")  # JSON escape sequences can encode lone surrogates.
        return lines
    except (KeyError, ValueError, RecursionError):
        return None
