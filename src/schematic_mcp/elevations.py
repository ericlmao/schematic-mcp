"""Directional silhouettes for close side views. Units are sixteenths of a block."""

import numpy as np

from .blocks import profile, properties
from .schem import AIR

RIGHT = {"north": "west", "east": "north", "south": "east", "west": "south"}
LEFT = {v: k for k, v in RIGHT.items()}


def rectangles(state, view):
    """Visible rectangles, measured from the bottom left of a cell."""
    if state in AIR:
        return ()
    name, p = properties(state)
    full = ((0, 0, 16, 16),)
    if not name.startswith("minecraft:"):
        return full
    n = name[10:]
    facing = p.get("facing", "north")
    left, right = LEFT[view], RIGHT[view]
    top = p.get("half") == "top"
    if n.endswith("_stairs") and p.get("shape", "straight") == "straight":
        if facing not in (left, right):
            return full
        edge = 8 if facing == right else 0
        return ((0, 8 if top else 0, 16, 16 if top else 8), (edge, 0, edge + 8, 16))
    if n.endswith("_trapdoor"):
        if p.get("open") == "true":
            if facing not in (left, right):
                return full
            return ((0, 0, 3, 16),) if facing == right else ((13, 0, 16, 16),)
        return ((0, 13, 16, 16),) if top else ((0, 0, 16, 3),)
    if n.endswith("_fence"):
        parts = [(6, 0, 10, 16)]
        for side, x in ((left, 0), (right, 8)):
            if p.get(side) == "true":
                parts.extend([(x, 6, x + 8, 9), (x, 12, x + 8, 15)])
        return parts
    if n in ("chain", "iron_chain"):
        if p.get("axis", "y") == "y":
            return ((6, 0, 10, 16),)
        return (
            ((0, 6, 16, 10),)
            if p["axis"] == ("x" if view in ("north", "south") else "z")
            else ((6, 6, 10, 10),)
        )
    if n in ("lantern", "soul_lantern"):
        return (
            ((5, 1, 11, 9), (7, 9, 9, 16))
            if p.get("hanging") == "true"
            else ((5, 0, 11, 8), (7, 8, 9, 11))
        )
    if n.startswith("potted_") or n == "flower_pot":
        return ((5, 0, 11, 6),) if n == "flower_pot" else ((5, 0, 11, 6), (7, 6, 9, 12))
    if n == "water":
        return ((0, 0, 16, 14),)
    low, high = profile(state) or (0, 16)
    return ((0, low, 16, high),)


def elevation(rays, palette, view, samples):
    """Trace once per distinct visibility mask, without upsampling the 3D array."""

    # At low zoom keep a narrow rail, carpet or post at least one pixel wide.
    def interval(a, b):
        start = min(samples - 1, round(a * samples / 16))
        return slice(start, max(start + 1, round(b * samples / 16)))

    masks = np.zeros((samples, samples, len(palette)), dtype=bool)
    for idx, state in enumerate(palette):
        for x, y, X, Y in rectangles(state, view):
            masks[interval(16 - Y, 16 - y), interval(x, X), idx] = True
    water = np.array([s.partition("[")[0] == "minecraft:water" for s in palette])
    rows, cols = rays.shape[1:]
    out = np.empty((rows, cols, samples * samples), np.int32)
    depths = np.empty_like(out)
    # Pixels sharing a shape mask all see the same foremost material and depth.
    bands = {}
    for i, mask in enumerate(masks.reshape(-1, len(palette))):
        bands.setdefault(mask.tobytes(), []).append(i)
    for key, pixels in bands.items():
        visible = np.frombuffer(key, dtype=bool)
        filled = visible[rays]
        if water.any() and not visible[water].any():
            # The water surface dips only where it is not covered by more water.
            filled[:, 1:] |= water[rays[:, 1:]] & water[rays[:, :-1]]
        first = filled.argmax(axis=0)
        nearest = np.take_along_axis(rays, first[None], axis=0)[0].astype(np.int32)
        nearest[~filled.any(axis=0)] = -1
        out[:, :, pixels] = nearest[:, :, None]
        depths[:, :, pixels] = first[:, :, None]

    def expand(a):
        return (
            a.reshape(rows, cols, samples, samples)
            .transpose(0, 2, 1, 3)
            .reshape(rows * samples, cols * samples)
        )

    return expand(out), expand(depths)
