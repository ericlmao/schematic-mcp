"""Small big-endian NBT envelope reader. Keep untouched payloads byte-for-byte.

Only names in the schematic schema and block states are ASCII. The storage layer never
re-encodes modified UTF-8. Sign inspection works on a read-only copy.
"""

import struct
from dataclasses import dataclass

SHORT, INT, BYTE_ARRAY, LIST, COMPOUND, INT_ARRAY = 2, 3, 7, 9, 10, 11
_FIXED = {1: 1, 2: 2, 3: 4, 4: 8, 5: 4, 6: 8}
_ARRAY = {7: 1, 11: 4, 12: 8}


@dataclass(frozen=True)
class Tag:
    kind: int
    data: bytes | memoryview

    def expect(self, kind):
        if self.kind != kind:
            raise ValueError(f"Expected NBT tag {kind}, found {self.kind}")
        return self.data

    def number(self, kind=INT):
        return int.from_bytes(self.expect(kind), "big", signed=kind != SHORT)

    def vector(self):
        data = self.expect(INT_ARRAY)
        if len(data) != 16:
            raise ValueError("Expected a three-coordinate IntArray")
        return struct.unpack_from(">iii", data, 4)

    def fields(self):
        reader = Reader(self.expect(COMPOUND))
        result = {}
        while kind := reader.byte():
            name = reader.name()
            if name in result or len(result) >= 65536:
                raise ValueError("Duplicate or excessive NBT fields")
            result[name] = reader.payload(kind)
        return result

    def compounds(self):
        reader = Reader(self.expect(LIST))
        kind, count = reader.byte(), reader.count()
        if count and kind != COMPOUND:
            raise ValueError("Expected a list of NBT compounds")
        for _ in range(count):
            yield reader.payload(kind)


class Reader:
    def __init__(self, data):
        self.data = memoryview(data)
        self.pos = 0
        self.remaining = 2_000_000

    def take(self, length):
        start = self.pos
        self.pos += length
        if self.pos > len(self.data):
            raise ValueError("Truncated NBT payload")
        return self.data[start : self.pos]

    def byte(self):
        return self.take(1)[0]

    def count(self):
        n = int.from_bytes(self.take(4), "big", signed=True)
        if n < 0:
            raise ValueError("Negative NBT length")
        return n

    def name(self):
        return bytes(self.take(int.from_bytes(self.take(2), "big")))

    def payload(self, kind):
        start = self.pos
        self.skip(kind, 0)
        return Tag(kind, self.data[start : self.pos])

    def skip(self, kind, depth):
        self.remaining -= 1
        if depth > 128 or self.remaining < 0:
            raise ValueError("NBT exceeds depth or complexity limit")
        if kind in _FIXED:
            self.take(_FIXED[kind])
        elif kind in _ARRAY:
            self.take(self.count() * _ARRAY[kind])
        elif kind == 8:
            self.name()
        elif kind == LIST:
            item, count = self.byte(), self.count()
            if item in _FIXED:
                self.take(count * _FIXED[item])
            else:
                for _ in range(count):
                    self.skip(item, depth + 1)
        elif kind == COMPOUND:
            while child := self.byte():
                self.name()
                self.skip(child, depth + 1)
        else:
            raise ValueError(f"Invalid NBT tag {kind}")


def parse(data):
    reader = Reader(data)
    if reader.byte() != COMPOUND:
        raise ValueError("Expected an NBT compound root")
    name = reader.name()
    root = reader.payload(COMPOUND)
    if reader.pos != len(data):
        raise ValueError("Trailing bytes after NBT root")
    return name, root.fields()


def named(name, tag):
    return struct.pack(">BH", tag.kind, len(name)) + name + tag.data


def compound(fields):
    return Tag(COMPOUND, b"".join(named(k, v) for k, v in fields.items()) + b"\0")


def integer(n):
    return Tag(INT, struct.pack(">i", n))


def vector(xyz):
    return Tag(INT_ARRAY, struct.pack(">iiii", 3, *xyz))


def compound_list(items):
    return Tag(LIST, struct.pack(">Bi", COMPOUND, len(items)) + b"".join(t.data for t in items))
