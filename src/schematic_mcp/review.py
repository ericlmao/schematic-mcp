"""Geometry and coverage warnings. All coordinates are local to the result."""

import numpy as np

from . import support
from .blocks import air, air_faces, profile, properties, selection
from .components import detached


def chunks(area):
    """Bound temporary arrays even for flat or very tall builds."""
    y, z, x = area
    rows = 262144 // (x.stop - x.start)
    layers = max(1, rows // (z.stop - z.start))
    for start in range(y.start, y.stop, layers):
        for row in range(z.start, z.stop, rows):
            yield (
                slice(start, min(y.stop, start + layers)),
                slice(row, min(z.stop, row + rows)),
                x,
            )


def translate(area, shift, size):
    result = tuple(slice(a.start - d, a.stop - d) for a, d in zip(area, shift))
    if any(a.start < 0 or a.stop > n for a, n in zip(result, size)):
        raise ValueError(
            "Choose a region in after coordinates that also fits before with after_shift"
        )
    return result


def record(finding, mask, area, after, before, shift, limit, start=0):
    """Collect samples for this page while counting every hit across chunks."""
    count = int(np.count_nonzero(mask))
    skip = max(0, start - finding["count"])
    finding["count"] += count
    remaining = limit - len(finding["examples"])
    if count <= skip or remaining <= 0:
        return
    dy, dz, dx = shift
    for flat in np.flatnonzero(mask)[skip : skip + remaining]:
        y, z, x = (a.start + int(i) for a, i in zip(area, np.unravel_index(flat, mask.shape)))
        item = {"xyz": [x, y, z], "after": after.palette[after.blocks[y, z, x]]}
        if before is not None:
            item["before"] = before.palette[before.blocks[y - dy, z - dz, x - dx]]
            if any(shift):
                item["before_xyz"] = [x - dx, y - dy, z - dz]
        finding["examples"].append(item)


def singles(after, area, candidates, is_air, full):
    """Check the whole file beyond a crop. Skip cells with unknown neighbors at file edges."""
    isolated = np.zeros_like(candidates)
    lone = np.zeros_like(candidates)
    coords = np.nonzero(candidates)
    y, z, x = (v + a.start for v, a in zip(coords, area))
    height, depth, width = after.blocks.shape
    interior = (y > 0) & (y < height - 1) & (z > 0) & (z < depth - 1) & (x > 0) & (x < width - 1)
    y, z, x = y[interior], z[interior], x[interior]
    alone = is_air[after.blocks[y + 1, z, x]]
    for dz, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        alone &= is_air[after.blocks[y, z + dz, x + dx]]
    floating = is_air[after.blocks[y - 1, z, x]]
    local = tuple(v[interior] for v in coords)
    isolated[local] = alone & floating
    lone[local] = alone & ~floating & full[after.blocks[y, z, x]]
    return isolated, lone


def is_thin(state):
    span = profile(state)
    return span is not None and span[1] < 16 and not state.partition("[")[0].endswith("_slab")


def step_profile(state):
    name, props = properties(state)
    if name.startswith("minecraft:"):
        if name.endswith("_stairs"):
            return (
                "stairs",
                props.get("facing", "north"),
                props.get("half", "bottom"),
                props.get("shape", "straight"),
            )
        if name.endswith("_slab") and props.get("type") != "double":
            return ("slab", props.get("type", "bottom"))
    return None


def check_support(findings, part, after, before, shift, limit, roles, previous, start):
    """Compare the condition, not just the anchor. Removing its support is an edit too."""
    problems = support.issues(after, part, roles)
    if not problems:
        return
    old = {}
    if before is not None:
        old = support.issues(before, translate(part, shift, before.blocks.shape), previous)
    seen = {}
    for (key, reason), pos in problems.items():
        mask = np.zeros(after.blocks[part].shape, bool)
        mask[pos] = True
        if (key, reason) in old:
            mask[old[key, reason]] = False
        if key in seen:
            mask &= ~seen[key]
            seen[key] |= mask
        else:
            seen[key] = mask
        entry = findings[key]
        first = len(entry["examples"])
        record(entry, mask, part, after, before, shift, limit, start)
        for row in entry["examples"][first:]:
            row["reason"] = reason
            offset = support.neighbor(row["after"], reason)
            if offset:
                x, y, z = (n + d for n, d in zip(row["xyz"], offset))
                row["neighbor_xyz"] = [x, y, z]
                row["neighbor"] = after.palette[after.blocks[y, z, x]]
                if before is not None:
                    i, j, k = y - shift[0], z - shift[1], x - shift[2]
                    if all(0 <= a < n for a, n in zip((i, j, k), before.blocks.shape)):
                        row["before_neighbor"] = before.palette[before.blocks[i, j, k]]


def review(
    after,
    area,
    *,
    before=None,
    after_shift=None,
    unwanted_surface=None,
    surface_faces=None,
    limit=5,
    start=0,
    deep=False,
    anchors=None,
):
    """Use final states, ignoring palette order and transient intermediate operations."""
    dx, dy, dz = after_shift or (0, 0, 0)
    shift = dy, dz, dx
    is_air = air(after.palette)
    full = np.array([profile(state) == (0, 16) for state in after.palette])
    keys = ["isolated", "lone_cubes", *support.FINDINGS]
    roles = support.tables(after.palette)
    previous = None
    if before is not None:
        if after_shift is None and (before.size != after.size or before.offset != after.offset):
            raise ValueError(
                "Dimensions or offsets differ. Verify landmarks and specify after_shift explicitly."
            )
        translate(area, shift, before.blocks.shape)
        previous = roles if before.palette is after.palette else support.tables(before.palette)
        old_air = air(before.palette)
        old_full = (
            full
            if before.palette is after.palette
            else np.array([profile(state) == (0, 16) for state in before.palette])
        )
        thin = np.array([is_thin(state) for state in before.palette])
        lookup = np.array([before.index.get(state, -1) for state in after.palette], np.int32)
        shapes = {None: 0}

        def step_ids(palette):
            return np.array(
                [shapes.setdefault(step_profile(s), len(shapes)) for s in palette], np.int32
            )

        old_steps, new_steps = step_ids(before.palette), step_ids(after.palette)
        keys.extend(["thin_to_full", "step_changes"])
    elif after_shift is not None:
        raise ValueError("after_shift requires before")
    if surface_faces and not unwanted_surface:
        raise ValueError("air_faces requires unwanted_surface")
    if unwanted_surface:
        unwanted = selection(after.palette, unwanted_surface)
        keys.append("unwanted_surface")
    findings = {key: {"count": 0, "examples": []} for key in keys}
    changed = 0
    for part in chunks(area):
        new = after.blocks[part]
        check_support(findings, part, after, before, shift, limit, roles, previous, start)
        if unwanted_surface:
            mask = unwanted[new] & air_faces(after.blocks, is_air, part, surface_faces or ["up"])
            record(findings["unwanted_surface"], mask, part, after, before, shift, limit, start)
        candidates = ~is_air[new]
        if before is not None:
            previous_part = translate(part, shift, before.blocks.shape)
            old = before.blocks[previous_part]
            diff = new != old if before.palette is after.palette else lookup[new] != old
            count = int(np.count_nonzero(diff))
            changed += count
            record(
                findings["thin_to_full"],
                thin[old] & full[new],
                part,
                after,
                before,
                shift,
                limit,
                start,
            )
            steps = old_steps[old]
            record(
                findings["step_changes"],
                (steps != 0) & (steps != new_steps[new]),
                part,
                after,
                before,
                shift,
                limit,
                start,
            )
        if candidates.any():
            isolated, lone = singles(after, part, candidates, is_air, full)
            if before is not None and (isolated.any() or lone.any()):
                # The support can vanish even if the isolated block was never edited.
                was_isolated, was_lone = singles(
                    before, previous_part, (isolated | lone) & ~old_air[old], old_air, old_full
                )
                isolated &= ~was_isolated
                lone &= ~was_lone
            record(findings["isolated"], isolated, part, after, before, shift, limit, start)
            record(findings["lone_cubes"], lone, part, after, before, shift, limit, start)
    if before is not None:
        findings["changed_blocks"] = changed
    if deep or anchors:
        findings["detached_groups"] = detached(after, area, limit, anchors, start)
    return findings


def check_clearances(after, keep_clear, limit=1, start=0):
    """Every requested box must contain only air, including any pre-existing obstacles."""
    is_air = air(after.palette)
    results = []
    for region in keep_clear:
        finding = {"count": 0, "examples": []}
        for part in chunks(region.slices(after.size)):
            record(finding, ~is_air[after.blocks[part]], part, after, None, (0, 0, 0), limit, start)
        results.append({"region": region.model_dump(), **finding})
    return results
