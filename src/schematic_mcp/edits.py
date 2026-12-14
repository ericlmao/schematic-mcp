"""Validated editing instructions. Region endpoints are inclusive XYZ."""

from copy import copy
from typing import Annotated, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator

from .blocks import FACES, air, air_above, air_faces, properties, selection
from .review import review
from .schem import normalize

FaceList = Annotated[list[Literal[*FACES]], Field(min_length=1, max_length=6)]
Point = Annotated[list[StrictInt], Field(min_length=3, max_length=3)]
State = Annotated[str, Field(min_length=1, max_length=1024)]
Matches = Annotated[list[State], Field(min_length=1, max_length=256)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Region(Model):
    low: Point
    high: Point

    def slices(self, size):
        if any(not 0 <= a <= b < n for a, b, n in zip(self.low, self.high, size)):
            raise ValueError(f"Invalid region {self.low}..{self.high} for XYZ size {size}")
        x, y, z = (slice(a, b + 1) for a, b in zip(self.low, self.high))
        return y, z, x


def bounds(region, size):
    return (region or Region(low=[0, 0, 0], high=[n - 1 for n in size])).slices(size)


class Paint(Model):
    region: Region | None = None
    probability: float = Field(default=1, ge=0, le=1, description="Seeded per-block probability")


class Fill(Paint):
    type: Literal["fill"]
    block: State
    shape: Literal["box", "walls", "shell", "ellipsoid", "cylinder", "ring"] = "box"
    axis: Literal["x", "y", "z"] = Field(
        default="y", description="Cylinder or ring depth axis. For a vertical portal use x or z."
    )
    thickness: StrictInt = Field(
        default=1,
        ge=1,
        le=32767,
        description="Rim width in blocks for a ring. The opening is left untouched.",
    )
    match: Matches | None = Field(default=None, description="Only paint these existing states")

    @model_validator(mode="after")
    def shape_options(self):
        if self.axis != "y" and self.shape not in ("cylinder", "ring"):
            raise ValueError("axis only applies to a cylinder or ring")
        if self.thickness != 1 and self.shape != "ring":
            raise ValueError("thickness only applies to a ring")
        return self


class Replace(Paint):
    type: Literal["replace"]
    match: Matches
    block: State
    preserve_states: bool = Field(
        default=False, description="Inherit properties for compatible materials only"
    )
    exposed_only: bool = Field(
        default=False, description="Only the highest non-air block in each column"
    )
    air_faces: FaceList | None = Field(
        default=None,
        description="Only non-air blocks next to air on any listed face. Reads beyond the region.",
    )
    air_above: bool = Field(
        default=False,
        description="Only non-air blocks with air immediately above, including under roofs",
    )


class Family(Paint):
    type: Literal["replace_family"]
    source: str = Field(pattern=r"^[a-z0-9_]+$")
    target: str = Field(pattern=r"^[a-z0-9_]+$")


class Overlay(Paint):
    type: Literal["overlay"]
    match: Matches = Field(
        description="Allowed support blocks. Places one block above the highest matching sky-exposed surface."
    )
    block: State


class Placement(Model):
    rotate: Literal[0, 90, 180, 270] = Field(default=0, description="Clockwise viewed from above")
    mirror: Literal["x", "z"] | None = Field(
        default=None, description="Reflect along axis before rotating"
    )


class Copy(Placement):
    type: Literal["copy"]
    region: Region = Field(description="Source area, snapshotted before the copy")
    destination: Point = Field(description="Lowest XYZ of destination after rotation")
    source_file: str | None = Field(default=None, description="Default: current build")
    skip_air: bool = True


Operation = Annotated[Fill | Replace | Family | Overlay | Copy, Field(discriminator="type")]
Batch = Annotated[list[Operation], Field(min_length=1, max_length=256)]


def surface(s):
    solid = ~air(s.palette)[s.blocks[::-1]]
    return np.where(solid.any(axis=0), s.size[1] - 1 - solid.argmax(axis=0), -1)


def geometry(shape, dims, axis="y", thickness=1):
    y, z, x = np.ogrid[tuple(slice(n) for n in dims)]
    h, d, w = dims
    if shape in ("shell", "walls"):
        edges = (x == 0) | (x == w - 1) | (z == 0) | (z == d - 1)
        return edges if shape == "walls" else edges | (y == 0) | (y == h - 1)
    if shape == "ellipsoid":
        return ((2 * x + 1 - w) / w) ** 2 + ((2 * z + 1 - d) / d) ** 2 + (
            (2 * y + 1 - h) / h
        ) ** 2 <= 1
    # Work in the cross-section only. The paint mask broadcasts it through the depth.
    (a, m), (b, n) = [(p, size) for key, p, size in zip("yzx", (y, z, x), dims) if key != axis]
    u, v = np.abs(2 * a + 1 - m), np.abs(2 * b + 1 - n)
    filled = (u / m) ** 2 + (v / n) ** 2 <= 1
    if shape == "ring":
        # Erode the filled ellipse by square neighborhoods. An independent
        # smaller ellipse can leave diagonal-only joints on a one-block rim.
        r = 2 * thickness
        inner = ((u + r) / m) ** 2 + ((v + r) / n) ** 2 <= 1
        if not inner.any():
            raise ValueError("Ring has no opening. Widen its region or reduce thickness.")
        filled &= ~inner
    return filled


def state_with(name, props):
    if not props:
        return name
    return name + "[" + ",".join(f"{k}={v}" for k, v in props.items()) + "]"


def replacement(state, op):
    old, props = properties(state)
    if isinstance(op, Family):
        # Handle stripped logs and avoid changing dark_oak when asked for oak.
        for prefix in ("minecraft:", "minecraft:stripped_"):
            if old.startswith(prefix + op.source + "_"):
                return state_with(prefix + op.target + old[len(prefix + op.source) :], props)
        return state
    new, overrides = properties(normalize(op.block))
    return state_with(new, props | overrides) if op.preserve_states else op.block


def transform(state, op):
    """Transform common Java block properties along with the copied voxels."""
    name, props = properties(state)
    directions = ["north", "east", "south", "west"]
    turn = op.rotate // 90

    def remap(word):
        if word not in directions:
            return word
        idx = directions.index(word)
        if op.mirror:
            idx = (0 if op.mirror == "x" else 2) - idx
        return directions[(idx + turn) % 4]

    if (
        name.startswith("minecraft:")
        and name.endswith(("_stairs", "_trapdoor"))
        and remap("north") != "north"
    ):
        props.setdefault("facing", "north")
    result = {}
    for key, value in props.items():
        if key == "axis" and value in ("x", "z") and turn % 2:
            value = "z" if value == "x" else "x"
        elif key == "rotation" and value.isdigit():
            angle = int(value)
            if op.mirror:
                angle = (0 if op.mirror == "x" else 8) - angle
            value = str((angle + 4 * turn) % 16)
        elif key in ("facing", "orientation", "shape", "hinge", "type"):
            words = [remap(word) for word in value.split("_")]
            if op.mirror:
                words = [{"left": "right", "right": "left"}.get(word, word) for word in words]
            if key == "shape" and len(words) == 2 and all(w in directions for w in words):
                # Rail straights and corners have canonical names.
                words.sort(key=["north", "south", "east", "west"].index)
            value = "_".join(words)
        result[remap(key)] = value
    return state_with(name, result)


def placed(blocks, op, size):
    """Return the same oriented view and destination slices for edits and comparisons."""
    voxels = blocks
    if op.mirror:
        voxels = np.flip(voxels, axis=2 if op.mirror == "x" else 1)
    voxels = np.rot90(voxels, -op.rotate // 90, axes=(1, 2))
    h, d, w = voxels.shape
    high = [v + n - 1 for v, n in zip(op.destination, (w, h, d))]
    dest = Region(low=op.destination, high=high).slices(size)
    return voxels, dest


def copy_region(s, op, load, protected):
    source = load(op.source_file) if op.source_file is not None else s
    if source.data_version != s.data_version:
        raise ValueError("Copy requires identical Minecraft DataVersion")
    src = op.region.slices(source.size)
    for pos in source.tiles:
        if all(a <= v <= b for a, v, b in zip(op.region.low, pos, op.region.high)):
            raise ValueError(
                f"Copy would duplicate block entity at {pos}. Select a smaller source."
            )
    voxels, dest = placed(source.blocks[src], op, s.size)
    target = s.blocks[dest]
    mask = ~protected[dest]
    if op.skip_air:
        mask &= ~air(source.palette)[voxels]
    # Snapshot the palette as well as the block data for overlapping self-copies.
    originals = source.palette.copy()
    ids = np.zeros(len(originals), np.uint16)
    for i in np.flatnonzero(np.bincount(voxels.ravel())):
        ids[i] = s.id_for(transform(originals[i], op))
    result = ids[voxels]
    mask &= target != result
    target[mask] = result[mask]
    return int(mask.sum())


def paint(s, op, rng, protected):
    area = bounds(op.region, s.size)
    target = s.blocks[area]
    mask = ~protected[area]
    if isinstance(op, Overlay):
        heights = surface(s)
        z, x = np.indices(heights.shape, sparse=True)
        support = selection(s.palette, op.match)[s.blocks[heights, z, x]] & (heights >= 0)
        # The destination, not the supporting block, must be inside the region.
        y = np.arange(area[0].start, area[0].stop)[:, None, None]
        mask &= ((heights + 1)[area[1:]] == y) & support[area[1:]]
    elif not isinstance(op, Family):
        if op.match:
            mask &= selection(s.palette, op.match)[target]
        if isinstance(op, Fill) and op.shape != "box":
            mask &= geometry(op.shape, target.shape, op.axis, op.thickness)
        if isinstance(op, Replace) and op.exposed_only:
            y = np.arange(area[0].start, area[0].stop)[:, None, None]
            mask &= surface(s)[area[1:]] == y
        if isinstance(op, Replace) and op.air_faces:
            mask &= air_faces(s.blocks, air(s.palette), area, op.air_faces)
        if isinstance(op, Replace) and op.air_above:
            mask &= air_above(s.blocks, air(s.palette), area)
    if op.probability < 1:
        mask &= rng.random(target.shape, dtype=np.float32) < op.probability
    if isinstance(op, (Family, Replace)):
        if isinstance(op, Replace):
            normalize(op.block)
        remap = np.arange(len(s.palette), dtype=np.uint16)
        for i in np.flatnonzero(np.bincount(target[mask])):
            remap[i] = s.id_for(replacement(s.palette[i], op))
        value = remap[target]
        mask &= target != value
        target[mask] = value[mask]
    else:
        value = s.id_for(op.block)
        mask &= target != value
        target[mask] = value
    return int(mask.sum())


def apply(s, operations, seed, protect, load, remove_block_entities=False):
    protected = np.zeros_like(s.blocks, dtype=bool)
    for region in protect:
        protected[region.slices(s.size)] = True
    # Palette IDs are append-only, so the snapshot can share the palette.
    before = copy(s)
    before.blocks = s.blocks.copy()
    rng = np.random.default_rng(seed)
    changes = []
    for i, op in enumerate(operations, 1):
        try:
            if isinstance(op, Copy):
                changes.append(copy_region(s, op, load, protected))
            else:
                changes.append(paint(s, op, rng, protected))
        except ValueError as exc:
            raise ValueError(f"Operation {i}: {exc}") from exc
    removed = []
    for x, y, z in s.tiles:
        old = s.palette[before.blocks[y, z, x]].partition("[")[0]
        new = s.palette[s.blocks[y, z, x]].partition("[")[0]
        if old != new:
            if not remove_block_entities:
                raise ValueError(
                    f"Would remove block entity at {(x, y, z)}. Protect that area or explicitly enable remove_block_entities."
                )
            removed.append((x, y, z))
    for pos in removed:
        del s.tiles[pos]
    report = review(s, bounds(None, s.size), before=before, limit=3)
    return {
        "changes_per_operation": changes,
        "changed_blocks": report.pop("changed_blocks"),
        "review": report,
        "removed_block_entities": len(removed),
    }
