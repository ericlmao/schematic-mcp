"""Conservative walking clearance along explicitly supplied full-width paths."""

from collections import Counter
from itertools import pairwise, product
from typing import Annotated, Literal

from pydantic import Field, StrictInt

from .blocks import profile, properties, selection
from .edits import Matches, Model, Point, Region
from .schem import AIR
from .support import PLANTS, WATER

DIRECTION = {"north": (0, -1), "east": (1, 0), "south": (0, 1), "west": (-1, 0)}
LIMIT = 262144


class PathCheck(Model):
    type: Literal["path"]
    name: Annotated[str, Field(min_length=1, max_length=80)]
    points: Annotated[
        list[Point],
        Field(
            min_length=2,
            max_length=256,
            description="Feet XYZ waypoints. Y is the cell above each floor or tread. Include both ends and bends.",
        ),
    ]
    width: Annotated[
        StrictInt,
        Field(
            ge=1,
            le=32,
            description="Columns across. For even widths, the extra column lies toward positive X or Z.",
        ),
    ] = 1
    headroom: Annotated[StrictInt, Field(ge=2, le=16)] = 2
    floor: Matches | None = Field(
        default=None,
        description="Optional paving whitelist. Unknown states on this list are assumed full height.",
    )
    avoid: (
        Annotated[
            list[Region],
            Field(
                max_length=32,
                description="Do not enter these volumes, even if air, e.g. teleport triggers.",
            ),
        ]
        | None
    ) = None


def trace(points):
    """Connect diagonal waypoints with cardinal steps so corners cannot be jumped."""
    yield tuple(points[0])
    for start, stop in pairwise(points):
        # Resolve interpolation ties identically on the return journey.
        reverse = start > stop
        (x, y, z), (X, Y, Z) = (stop, start) if reverse else (start, stop)
        dx, dz = abs(X - x), abs(Z - z)
        n = dx + dz
        if not n or abs(Y - y) > n:
            raise ValueError(
                "Each path segment needs a horizontal run at least as long as its rise"
            )
        for i in range(n - 1, -1, -1) if reverse else range(1, n + 1):
            j = round(i * dx / n)
            yield (
                x + j * (1 if X > x else -1),
                y + round(i * (Y - y) / n),
                z + (i - j) * (1 if Z > z else -1),
            )


def floor_shape(state, approved):
    name, p = properties(state)
    n = name.removeprefix("minecraft:")
    if (
        state in AIR
        or n in WATER
        or n in PLANTS
        or n
        in {"lava", "magma_block", "campfire", "soul_campfire", "cactus", "powder_snow", "fire"}
        or n.endswith(("_wall", "_fence", "_pane", "_trapdoor", "_carpet", "_sign", "_banner"))
    ):
        return None
    if name.startswith("minecraft:") and n.endswith("_stairs"):
        if p.get("half", "bottom") == "top":
            return 16
        if p.get("shape", "straight") != "straight":
            return None
        return DIRECTION.get(p.get("facing", "north"))
    span = profile(state)
    if span:
        return span[1] if span[1] >= 8 else None
    if name.startswith("minecraft:") and (
        n.endswith(("_cut_copper", "_chiseled_copper", "_copper_grate", "_copper_bulb"))
        or n in {"cut_copper", "chiseled_copper", "copper_grate", "copper_bulb"}
    ):
        return 16
    if approved or n in {
        "bricks",
        "cut_sandstone",
        "cut_red_sandstone",
        "smooth_sandstone",
        "smooth_red_sandstone",
        "chiseled_sandstone",
        "chiseled_red_sandstone",
        "packed_mud",
        "polished_tuff",
        "chiseled_stone_bricks",
        "chiseled_cinnabar",
        "quartz_pillar",
        "dirt_path",
        "farmland",
    }:
        return 15 if n in {"dirt_path", "farmland"} else 16
    return None


def edge_height(shape, dx, dz):
    if isinstance(shape, int):
        return shape
    if shape == (dx, dz):
        return 16
    if shape == (-dx, -dz):
        return 8
    return None


def check_path(s, rule, limit, start=0):
    for p in rule.points:
        if not all(0 <= v < n for v, n in zip(p, s.size)):
            raise ValueError(f"Path point {p} is outside the schematic")
    for box in rule.avoid or []:
        box.slices(s.size)
    length = sum(abs(a[0] - b[0]) + abs(a[2] - b[2]) for a, b in pairwise(rule.points))
    if (length + 1) * rule.width > LIMIT:
        raise ValueError("Split long paths into smaller checks")
    allowed = selection(s.palette, rule.floor) if rule.floor else None
    shapes = [floor_shape(state, allowed is not None) for state in s.palette]
    width, height, depth = s.size
    offsets = range(-((rule.width - 1) // 2), rule.width // 2 + 1)
    checked = {}
    bad = set()
    examples = []
    reasons = Counter()

    def warn(point, reason, xyz, state=None):
        if point in bad:
            return
        bad.add(point)
        reasons[reason] += 1
        if len(bad) > start and len(examples) < limit:
            example = {"reason": reason, "feet": list(point), "xyz": list(xyz)}
            if state is not None:
                example["after"] = state
            examples.append(example)

    def probe(point):
        if point in checked:
            return checked[point]
        if len(checked) >= LIMIT:
            raise ValueError("Split wide paths into smaller checks")
        checked[point] = None
        x, y, z = point
        if not (0 <= x < width and 0 < y and y + rule.headroom <= height and 0 <= z < depth):
            warn(point, "outside", point)
            return None
        for box in rule.avoid or []:
            a, b, c = box.low
            A, B, C = box.high
            if a <= x <= A and c <= z <= C and y <= B and y + rule.headroom > b:
                warn(point, "reserved", (x, max(y, b), z))
                return None
        idx = s.blocks[y - 1, z, x]
        if shapes[idx] is None or (allowed is not None and not allowed[idx]):
            reason = "floor"
            if shapes[idx] is None and floor_shape(s.palette[idx], True) is not None:
                reason = "unknown_floor"
            warn(point, reason, (x, y - 1, z), s.palette[idx])
            return None
        for j in range(y, y + rule.headroom):
            state = s.palette[s.blocks[j, z, x]]
            if state not in AIR:
                warn(point, "obstruction", (x, j, z), state)
                return None
        checked[point] = shapes[idx]
        return shapes[idx]

    previous = None
    for p, q in pairwise(trace(rule.points)):
        dx, dz = q[0] - p[0], q[2] - p[2]
        if previous is not None and previous != (dx, dz):
            for u, v in product(offsets, repeat=2):
                probe((p[0] + u, p[1], p[2] + v))
        previous = dx, dz
        for j in offsets:
            a = (p[0] + j * abs(dz), p[1], p[2] + j * abs(dx))
            b = (a[0] + dx, q[1], a[2] + dz)
            low, high = probe(a), probe(b)
            if low is None or high is None:
                continue
            first = edge_height(low, dx, dz)
            second = edge_height(high, -dx, -dz)
            if first is None or second is None:
                at = a if first is None else b
                warn(at, "crosswise_stair", (at[0], at[1] - 1, at[2]))
            elif abs((b[1] - a[1]) * 16 + second - first) > 8:
                # Test both directions. Even a safe drop can strand the return trip.
                at = max((a, b), key=lambda point: point[1])
                warn(
                    at,
                    "step",
                    (at[0], at[1] - 1, at[2]),
                    s.palette[s.blocks[at[1] - 1, at[2], at[0]]],
                )
    return {
        "checked": len(checked),
        "count": len(bad),
        "passed": not bad,
        "reasons": dict(reasons),
        "examples": examples,
    }
