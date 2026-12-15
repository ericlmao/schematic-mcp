"""Named final-state requirements for hand-built or generated structures."""

from typing import Annotated, Literal

import numpy as np
from pydantic import Field, StrictInt, model_validator

from .blocks import air, profile, properties, selection
from .edits import Matches, Model, Placement, Point, Region, placed, transform
from .paths import PathCheck, check_path
from .review import chunks, record, step_profile
from .schem import AIR, MAX_BLOCKS, normalize
from .signs import is_sign, read_side

Count = Annotated[StrictInt, Field(ge=0, le=MAX_BLOCKS)]
Label = Annotated[str, Field(min_length=1, max_length=80)]


class Coverage(Model):
    type: Literal["coverage"]
    name: Label
    region: Region
    match: Matches | None = Field(
        default=None, description="Count these blocks. Default counts all non-air."
    )
    min_count: Count | None = Field(
        default=None, description="Default: entire box, or zero when only a maximum is given"
    )
    max_count: Count | None = None

    @model_validator(mode="after")
    def ordered(self):
        if (
            self.min_count is not None
            and self.max_count is not None
            and self.min_count > self.max_count
        ):
            raise ValueError("min_count exceeds max_count")
        return self


class Pattern(Placement):
    type: Literal["pattern"]
    name: Label
    source: Region
    destination: Point = Field(description="Minimum XYZ of the expected copy, after transforming")
    mode: Literal["exact", "shape", "occupancy"] = "exact"
    match: Matches | None = Field(
        default=None,
        description="Check a position if the expected or actual state matches. Omit to include air and all materials.",
    )


def coverage(s, rule, limit, start=0):
    area = rule.region.slices(s.size)
    size = s.blocks[area].size
    minimum = (
        rule.min_count if rule.min_count is not None else size if rule.max_count is None else 0
    )
    maximum = size if rule.max_count is None else rule.max_count
    wanted = selection(s.palette, rule.match) if rule.match else ~air(s.palette)
    count = sum(int(np.count_nonzero(wanted[s.blocks[part]])) for part in chunks(area))
    missing = max(0, minimum - count)
    excess = max(0, count - maximum)
    finding = {"count": 0, "examples": []}
    if missing or excess:
        for part in chunks(area):
            mask = wanted[s.blocks[part]]
            record(finding, ~mask if missing else mask, part, s, None, (0, 0, 0), limit, start)
            if len(finding["examples"]) >= limit:
                break
    return {
        "checked": size,
        "matched": count,
        "minimum": minimum,
        "maximum": maximum,
        "passed": not (missing or excess),
        "missing": missing,
        "excess": excess,
        "examples": finding["examples"],
    }


def signature(state, mode):
    if mode == "exact":
        return state
    if mode == "occupancy":
        return state not in AIR
    if state in AIR:
        return "air"
    name, props = properties(state)
    if not name.startswith("minecraft:"):
        return state
    if step := step_profile(state):
        return step
    if name.endswith("_trapdoor"):
        if props.get("open") == "true":
            return "panel", props.get("facing", "north")
        return "lid", props.get("half", "bottom")
    if name.endswith(("_log", "_wood", "_pillar")):
        return "post", props.get("axis", "y")
    if name.endswith(("_fence", "_wall", "_pane")):
        return name.rsplit("_", 1)[1], tuple(
            props.get(d) for d in ("north", "east", "south", "west", "up")
        )
    return profile(state) or state


def pattern(s, rule, limit, start=0):
    src = rule.source.slices(s.size)
    expected, dest = placed(s.blocks[src], rule, s.size)
    # Match the transformed state, including directional properties, without modifying the palette.
    transformed = [normalize(transform(state, rule)) for state in s.palette]
    keys = {}

    def ids(palette):
        return np.array(
            [keys.setdefault(signature(state, rule.mode), len(keys)) for state in palette], np.int32
        )

    left, right = ids(transformed), ids(s.palette)
    if rule.match:
        include_left = selection(transformed, rule.match)
        include_right = selection(s.palette, rule.match)
    checked = 0
    result = {"count": 0, "examples": []}
    for part in chunks(dest):
        cut = tuple(slice(p.start - d.start, p.stop - d.start) for p, d in zip(part, dest))
        a, b = expected[cut], s.blocks[part]
        wrong = left[a] != right[b]
        if rule.match:
            include = include_left[a] | include_right[b]
            checked += int(include.sum())
            wrong &= include
        else:
            checked += a.size
        record(result, wrong, part, s, None, (0, 0, 0), limit, start)
    for sample in result["examples"]:
        x, y, z = (n - base for n, base in zip(sample["xyz"], rule.destination))
        sample["expected"] = transformed[expected[y, z, x]]
        # Invert the rotation, then undo the source reflection.
        _, d, w = s.blocks[src].shape
        u, v = [(x, z), (z, d - 1 - x), (w - 1 - x, d - 1 - z), (w - 1 - z, x)][rule.rotate // 90]
        if rule.mirror == "x":
            u = w - 1 - u
        if rule.mirror == "z":
            v = d - 1 - v
        sample["source_xyz"] = [n + base for n, base in zip((u, y, v), rule.source.low)]
    return {"checked": checked, "passed": checked > 0 and not result["count"], **result}


class Sign(Model):
    type: Literal["sign"]
    name: Label
    xyz: Point
    side: Literal["front", "back"] = "front"
    text: Annotated[
        str,
        Field(
            min_length=1,
            max_length=1027,
            description="Expected literal label. Whitespace including line breaks is collapsed.",
        ),
    ]


def sign(s, rule, limit, start=0):
    x, y, z = rule.xyz
    if not all(0 <= a < n for a, n in zip(rule.xyz, s.size)):
        raise ValueError(f"Sign position {rule.xyz} outside the schematic")
    block = s.palette[s.blocks[y, z, x]]
    lines = read_side(s.tiles.get((x, y, z)), rule.side) if is_sign(block) else None
    text = " ".join(" ".join(lines).split()) if lines is not None else None
    passed = text == " ".join(rule.text.split())
    return {
        "passed": passed,
        "side": rule.side,
        "examples": []
        if passed or start
        else [
            {
                "xyz": rule.xyz,
                "after": block,
                "expected": rule.text,
                "actual": text,
                "reason": "label" if text is not None else "missing_or_unreadable",
            }
        ],
    }


Rule = Annotated[Coverage | Pattern | PathCheck | Sign, Field(discriminator="type")]
Requirements = Annotated[
    list[Rule],
    Field(
        min_length=1,
        max_length=64,
        description="Named final-state checks. Failed requirements prevent saving.",
    ),
]


def check_requirements(s, requirements, limit=3, start=0):
    results = []
    for rule in requirements:
        check = {"coverage": coverage, "pattern": pattern, "path": check_path, "sign": sign}[
            rule.type
        ]
        results.append({"name": rule.name, "type": rule.type, **check(s, rule, limit, start)})
    return results
