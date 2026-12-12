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


def air_above(blocks, is_air, area):
    """Test real neighbors outside a crop. Treat the schematic ceiling as open."""
    y, z, x = area
    result = ~is_air[blocks[area]]
    stop = min(y.stop, blocks.shape[0] - 1)
    result[: stop - y.start] &= is_air[blocks[y.start + 1 : stop + 1, z, x]]
    return result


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
