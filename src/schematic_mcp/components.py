"""Find detached structures using face contacts and run-length connected components.

Group entire X runs instead of allocating a Python graph node per voxel. The scan
is global even for a cropped report: a bridge pier can be well outside the crop.
"""

from array import array

import numpy as np

from .blocks import properties
from .schem import AIR
from .support import PLANTS, WATER

# Bits describe contact with the lower and upper halves of a side face.
LOW, HIGH, BOTH = 1, 2, 3
MAX_RUNS = 4_000_000


def contact(state):
    """Conservative side contacts. Small props do not hold up a building."""
    if state in AIR:
        return 0
    name, p = properties(state)
    if not name.startswith("minecraft:"):
        return BOTH
    n = name[10:]
    if (
        n in WATER | PLANTS
        or n in {"lava", "lily_pad", "vine", "torch", "wall_torch", "light", "flower_pot"}
        or n.startswith("potted_")
        or n.endswith(("_carpet", "_banner", "_sign", "_button", "_tulip", "_sapling"))
    ):
        return 0
    if n.endswith("_slab"):
        return {"top": HIGH, "bottom": LOW}.get(p.get("type", "bottom"), BOTH)
    if n.endswith("_trapdoor") and p.get("open") != "true":
        return HIGH if p.get("half") == "top" else LOW
    return BOTH


def spans(rows, lookup):
    """Return sorted flat starts and inclusive ends, splitting at every row boundary."""
    starts, ends = array("i"), array("i")
    width = rows.shape[1]
    step = max(1, 262144 // width)
    for j in range(0, len(rows), step):
        masks = lookup[rows[j : j + step]]
        connected = (masks[:, 1:] & masks[:, :-1]) != 0
        left = masks != 0
        right = left.copy()
        left[:, 1:] &= ~connected
        right[:, :-1] &= ~connected
        for output, visible in ((starts, left), (ends, right)):
            output.frombytes((np.flatnonzero(visible) + j * width).astype(np.int32).tobytes())
        if len(starts) > MAX_RUNS:
            raise ValueError("Too many disjoint block runs for a global scan. Use deep=false.")
    return np.frombuffer(starts, np.int32), np.frombuffer(ends, np.int32)


def roots(rows, lookup, depth, starts):
    """Union neighboring runs across Z and Y, including partial slab profiles."""
    parent = array("i", range(len(starts)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    width = rows.shape[1]
    step = max(1, 262144 // width)
    for vertical, distance in ((False, 1), (True, depth)):
        for j in range(0, len(rows) - distance, step):
            stop = min(j + step, len(rows) - distance)
            a = lookup[rows[j:stop]]
            b = lookup[rows[j + distance : stop + distance]]
            if vertical:
                links = ((a & HIGH) != 0) & ((b & LOW) != 0)
            else:
                links = (a & b) != 0
                links[(depth - 1 - j) % depth :: depth] = False
            # Only the first contact of each consecutive pair needs a union.
            same = ((a[:, 1:] & a[:, :-1]) != 0) & ((b[:, 1:] & b[:, :-1]) != 0)
            links[:, 1:] &= ~(links[:, :-1] & same)
            points = np.flatnonzero(links) + j * width
            if not points.size:
                continue
            first = np.searchsorted(starts, points, side="right") - 1
            second = np.searchsorted(starts, points + distance * width, side="right") - 1
            for left, right in zip(first.tolist(), second.tolist()):
                u, v = root(left), root(right)
                if u != v:
                    parent[max(u, v)] = min(u, v)
    for i in range(len(parent)):
        parent[i] = root(i)
    return np.frombuffer(parent, np.int32)


def detached(s, area, limit, anchors=None, skip=0):
    """Report whole groups intersecting the region. All six file faces can hide an anchor."""
    width, height, depth = s.size
    rows = s.blocks.reshape(-1, width)
    lookup = np.array([contact(b) for b in s.palette], np.uint8)
    anchor_cells = []
    for x, y, z in anchors or []:
        if not (0 <= x < width and 0 <= y < height and 0 <= z < depth):
            raise ValueError(f"Anchor {[x, y, z]} is outside the schematic")
        if not lookup[s.blocks[y, z, x]]:
            raise ValueError(f"Anchor {[x, y, z]} must lie inside a structural block")
        anchor_cells.append((y * depth + z) * width + x)
    start, end = spans(rows, lookup)
    report = {"count": 0, "blocks": 0, "examples": []}
    if not len(start):
        return report
    groups = roots(rows, lookup, depth, start)
    line, x = np.divmod(start, width)
    y, z = np.divmod(line, depth)
    last = end % width
    boundary = (
        (x == 0) | (last == width - 1) | (y == 0) | (y == height - 1) | (z == 0) | (z == depth - 1)
    )
    included = np.zeros(len(groups), bool)
    ay, az, ax = area
    intersect = (
        (x < ax.stop)
        & (last >= ax.start)
        & (y >= ay.start)
        & (y < ay.stop)
        & (z >= az.start)
        & (z < az.stop)
    )
    included[groups[intersect]] = True
    included[groups[boundary]] = False
    if anchor_cells:
        anchored = np.searchsorted(start, anchor_cells, side="right") - 1
        included[groups[anchored]] = False
    elif not boundary.any():
        report["hint"] = (
            "Nothing reaches a file face. Set anchors inside the intended foundation for a padded or floating map."
        )
    selected = np.flatnonzero(included)
    if not selected.size:
        return report
    sizes = np.bincount(groups, weights=end - start + 1).astype(np.int64)
    report["count"] = len(selected)
    report["blocks"] = int(sizes[selected].sum())
    # Largest first so a loose roof is not hidden by a page of individual leaves.
    for g in selected[np.argsort(-sizes[selected], kind="stable")[skip : skip + limit]]:
        mask = groups == g
        first = np.flatnonzero(mask & intersect)[0]
        a, b, c = max(int(x[first]), ax.start), int(y[first]), int(z[first])
        # The first run is at the bottom of this component. Record the actual
        # material under it even when the selected crop is higher up the wall.
        foot = int(g)
        report["examples"].append(
            {
                "xyz": [a, b, c],
                "after": s.palette[s.blocks[b, c, a]],
                "base_xyz": [int(x[foot]), int(y[foot]), int(z[foot])],
                "below_base": s.palette[s.blocks[y[foot] - 1, z[foot], x[foot]]],
                "blocks": int(sizes[g]),
                "low": [int(x[mask].min()), int(y[mask].min()), int(z[mask].min())],
                "high": [int(last[mask].max()), int(y[mask].max()), int(z[mask].max())],
            }
        )
    return report
