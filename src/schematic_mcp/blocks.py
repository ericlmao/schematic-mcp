"""Shared palette and block geometry helpers. Arrays use YZX order."""

import numpy as np

from .schem import AIR, normalize


def selection(palette, match):
    patterns = {normalize(m) for m in match}
    return np.array([s in patterns or s.partition("[")[0] in patterns for s in palette])


def air(palette):
    return np.array([s in AIR for s in palette])


def properties(state):
    name, _, props = state.partition("[")
    return name, dict(pair.split("=") for pair in props[:-1].split(",") if pair)


# Array axis and displacement, in YZX order.
FACES = {
    "up": (0, 1),
    "down": (0, -1),
    "north": (1, -1),
    "south": (1, 1),
    "west": (2, -1),
    "east": (2, 1),
}


def air_faces(blocks, is_air, area, faces):
    """Non-air cells with at least one requested face exposed, looking beyond the crop."""
    result = np.zeros(blocks[area].shape, bool)
    for face in faces:
        axis, step = FACES[face]
        a = area[axis]
        lo, hi = max(a.start, -step), min(a.stop, blocks.shape[axis] - step)
        if face == "up" and hi < a.stop:
            # Preserve air_above's open ceiling. Other unknown edges do not count.
            result[-1] = True
        if hi <= lo:
            continue
        src = list(area)
        src[axis] = slice(lo + step, hi + step)
        dest = [slice(None)] * 3
        dest[axis] = slice(lo - a.start, hi - a.start)
        result[tuple(dest)] |= is_air[blocks[tuple(src)]]
    result &= ~is_air[blocks[area]]
    return result


def air_above(blocks, is_air, area):
    return air_faces(blocks, is_air, area, ("up",))


# Approximate vertical profile in sixteenths for low details and simple slabs.
# Unknown shapes still draw as cubes but never count as confirmed full blocks.
FULL_NAMES = frozenset(
    [
        "stone",
        "cobblestone",
        "mossy_cobblestone",
        "granite",
        "diorite",
        "andesite",
        "deepslate",
        "cobbled_deepslate",
        "tuff",
        "calcite",
        "basalt",
        "blackstone",
        "bedrock",
        "dirt",
        "coarse_dirt",
        "rooted_dirt",
        "podzol",
        "mycelium",
        "mud",
        "sand",
        "red_sand",
        "gravel",
        "clay",
        "terracotta",
        "ice",
        "packed_ice",
        "blue_ice",
        "glass",
        "glowstone",
        "sea_lantern",
        "shroomlight",
        "netherrack",
        "sandstone",
        "red_sandstone",
        "end_stone",
        "smooth_stone",
        "smooth_quartz",
        "obsidian",
        "prismarine",
        "dark_prismarine",
        "polished_andesite",
        "polished_granite",
        "polished_diorite",
    ]
)


def profile(state):
    name, props = properties(state)
    if not name.startswith("minecraft:"):
        return None
    name = name.removeprefix("minecraft:")
    if name.endswith(("_carpet", "_pressure_plate")) or name in {
        "rail",
        "powered_rail",
        "detector_rail",
        "activator_rail",
        "redstone_wire",
        "pink_petals",
        "leaf_litter",
        "wildflowers",
    }:
        return (0, 1)
    if name == "snow":
        layers = props.get("layers", "1")
        if layers in "12345678" and len(layers) == 1:
            return (0, 2 * int(layers))
    if name.endswith("_slab"):
        return {"top": (8, 16), "bottom": (0, 8), "double": (0, 16)}.get(
            props.get("type", "bottom")
        )
    if name in FULL_NAMES or name.endswith(
        (
            "_block",
            "_wool",
            "_terracotta",
            "_concrete",
            "_concrete_powder",
            "_glass",
            "_bricks",
            "_tiles",
            "_planks",
            "_log",
            "_wood",
            "_ore",
            "_froglight",
        )
    ):
        return (0, 16)
    return None
