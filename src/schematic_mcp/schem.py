"""Sponge v2 and v3 block storage. Public coordinates are XYZ, arrays are YZX."""

import gzip
import math
import re
import struct
import zlib

import numpy as np

from . import nbt

MAX_BYTES = 128 * 1024**2
MAX_BLOCKS = 80 * 1024**2
AIR = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air"}
DIMENSIONS = (b"Width", b"Height", b"Length")
STATE = re.compile(
    r"(?:[a-z0-9_.-]+:)?[a-z0-9_./-]+(?:\[[a-z0-9_]+=[a-z0-9_.-]+(?:,[a-z0-9_]+=[a-z0-9_.-]+)*\])?"
)


def normalize(state):
    if len(state) > 1024 or not STATE.fullmatch(state):
        raise ValueError(f"Invalid block state: {state[:100]}")
    name, _, props = state.partition("[")
    if ":" not in name:
        name = "minecraft:" + name
    if len(name) + len(props) + bool(props) > 1024:
        raise ValueError("Namespaced block state exceeds 1024 characters")
    if not props:
        return name
    pairs = sorted(props[:-1].split(","))
    if len({p.split("=")[0] for p in pairs}) != len(pairs):
        raise ValueError("Duplicate block property")
    return name + "[" + ",".join(pairs) + "]"


def shape(size):
    x, y, z = size
    if min(size) < 1 or max(size) > 65535 or math.prod(size) > MAX_BLOCKS:
        raise ValueError(f"Expected positive dimensions <= 65535 and <= {MAX_BLOCKS} blocks")
    return y, z, x


def decode(data, size, lookup):
    """Decode up to 16-bit palette IDs, including sparse and multibyte IDs."""
    raw = np.frombuffer(data, np.uint8)
    blocks = np.empty(math.prod(size), np.uint16)
    if len(raw) == blocks.size and raw.max() < 128:
        blocks[:] = raw
    else:
        # Work in chunks ending at varint boundaries to bound temporary memory.
        start = dest = 0
        while start < len(raw):
            end = min(start + 1_000_000, len(raw))
            while end > start and raw[end - 1] >= 128:
                end -= 1
                if end < min(start + 1_000_000, len(raw)) - 2:
                    raise ValueError("Invalid palette varint")
            if end == start:
                raise ValueError("Truncated palette varint")
            chunk = raw[start:end]
            if chunk.max() < 128:
                if dest + len(chunk) > blocks.size:
                    raise ValueError("Wrong number of blocks")
                blocks[dest : dest + len(chunk)] = chunk
                dest += len(chunk)
                start = end
                continue
            stops = np.flatnonzero(chunk < 128)
            lengths = np.diff(stops, prepend=-1)
            if lengths.max() > 3 or dest + len(stops) > blocks.size:
                raise ValueError("Invalid block data length or varint")
            starts = stops + 1 - lengths
            values = (chunk[starts] & 127).astype(np.uint32)
            for i in (1, 2):
                more = lengths > i
                values[more] |= (chunk[starts[more] + i].astype(np.uint32) & 127) << (7 * i)
            if values.max() > 65535:
                raise ValueError("Palette index exceeds 65535")
            blocks[dest : dest + len(stops)] = values
            dest += len(stops)
            start = end
        if dest != blocks.size:
            raise ValueError("Wrong number of blocks")
    # Map sparse palette IDs in place, without allocating an int32 volume.
    for start in range(0, len(blocks), 1_000_000):
        chunk = blocks[start : start + 1_000_000]
        mapped = lookup[chunk]
        if mapped.min() < 0:
            raise ValueError("Block data references missing palette entries")
        chunk[:] = mapped
    return blocks.reshape(shape(size))


def encode(blocks):
    flat = blocks.ravel()
    if flat.max() < 128:
        return flat.astype(np.uint8).tobytes()
    data = bytearray()
    for start in range(0, len(flat), 1_000_000):
        ids = flat[start : start + 1_000_000]
        if ids.max() < 128:
            data.extend(ids.astype(np.uint8).tobytes())
            continue
        parts = np.empty((len(ids), 3), np.uint8)
        parts[:, 0] = (ids & 127) | ((ids >= 128) * 128)
        parts[:, 1] = ((ids >> 7) & 127) | ((ids >= 16384) * 128)
        parts[:, 2] = ids >> 14
        keep = np.column_stack((np.ones(len(ids), bool), ids >= 128, ids >= 16384))
        data.extend(parts[keep].tobytes())
    return bytes(data)


class Schematic:
    def __init__(self, name, root):
        self.name, self.root = name, root
        self.fields = root[b"Schematic"].fields() if b"Schematic" in root else root
        fields = self.fields
        self.version = fields[b"Version"].number()
        if self.version not in (2, 3):
            raise ValueError("Only Sponge .schem versions 2 and 3 are supported")
        self.data_version = fields[b"DataVersion"].number()
        if self.data_version <= 0:
            raise ValueError("Expected a positive Minecraft DataVersion")
        self.size = tuple(fields[key].number(nbt.SHORT) for key in DIMENSIONS)
        shape(self.size)
        self.offset = fields[b"Offset"].vector() if b"Offset" in fields else (0, 0, 0)
        self.container = fields[b"Blocks"].fields() if self.version == 3 else fields
        self.data_key = b"Data" if self.version == 3 else b"BlockData"
        self.palette = []
        self.index = {}
        lookup = np.full(65536, -1, np.int32)
        for key, tag in self.container[b"Palette"].fields().items():
            idx = tag.number()
            if not 0 <= idx <= 65535 or lookup[idx] != -1:
                raise ValueError("Invalid or duplicate palette index")
            lookup[idx] = self.id_for(key.decode("ascii"))
        raw = self.container[self.data_key].expect(nbt.BYTE_ARRAY)
        self.blocks = decode(memoryview(raw)[4:], self.size, lookup)
        self.entity_count = (
            sum(1 for _ in fields[b"Entities"].compounds()) if b"Entities" in fields else 0
        )
        self.tiles = {}
        if b"BlockEntities" in self.container:
            for tile in self.container[b"BlockEntities"].compounds():
                pos = tile.fields()[b"Pos"].vector()
                if pos in self.tiles or any(i < 0 or i >= n for i, n in zip(pos, self.size)):
                    raise ValueError(f"Invalid or duplicate block entity at {pos}")
                self.tiles[pos] = tile

    def id_for(self, state):
        state = normalize(state)
        if state not in self.index:
            if len(self.palette) == 65536:
                raise ValueError("Too many block states")
            self.index[state] = len(self.palette)
            self.palette.append(state)
        return self.index[state]

    @classmethod
    def empty(cls, size, data_version, offset):
        count = math.prod(shape(size))
        fields = {
            b"Version": nbt.integer(3),
            b"DataVersion": nbt.integer(data_version),
            b"Offset": nbt.vector(offset),
            b"Blocks": nbt.compound(
                {
                    b"Palette": nbt.compound({b"minecraft:air": nbt.integer(0)}),
                    b"Data": nbt.Tag(nbt.BYTE_ARRAY, struct.pack(">i", count) + bytes(count)),
                }
            ),
        }
        for key, dim in zip(DIMENSIONS, size):
            fields[key] = nbt.Tag(nbt.SHORT, struct.pack(">H", dim))
        return cls(b"", {b"Schematic": nbt.compound(fields)})

    @classmethod
    def read(cls, stream):
        try:
            with gzip.GzipFile(fileobj=stream) as gz:
                data = gz.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES:
                raise ValueError("Uncompressed schematic exceeds 128 MiB")
            return cls(*nbt.parse(data))
        except (EOFError, gzip.BadGzipFile, zlib.error) as exc:
            raise ValueError("Expected a gzip-compressed Sponge .schem file") from exc
        except KeyError as exc:
            raise ValueError(f"Missing schematic tag {exc}") from exc

    def serialize(self):
        # Compact unused palette entries (including intermediate operation results).
        used = np.flatnonzero(np.bincount(self.blocks.ravel()))
        mapping = np.zeros(len(self.palette), np.uint16)
        mapping[used] = np.arange(len(used), dtype=np.uint16)
        palette = {self.palette[idx].encode(): nbt.integer(i) for i, idx in enumerate(used)}
        data = encode(mapping[self.blocks])
        container = self.container.copy()
        container[b"Palette"] = nbt.compound(palette)
        container[self.data_key] = nbt.Tag(nbt.BYTE_ARRAY, struct.pack(">i", len(data)) + data)
        if self.tiles or b"BlockEntities" in container:
            container[b"BlockEntities"] = nbt.compound_list(list(self.tiles.values()))
        if self.version == 2:
            fields = container
            fields[b"PaletteMax"] = nbt.integer(len(used))
        else:
            fields = {**self.fields, b"Blocks": nbt.compound(container)}
        root = (
            {**self.root, b"Schematic": nbt.compound(fields)}
            if b"Schematic" in self.root
            else fields
        )
        raw = nbt.named(self.name, nbt.compound(root))
        if len(raw) > MAX_BYTES:
            raise ValueError("Output exceeds 128 MiB uncompressed")
        return gzip.compress(raw, compresslevel=5, mtime=0)
