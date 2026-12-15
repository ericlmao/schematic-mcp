"""Local contact tests. Unknown blocks and neighbors beyond the file are not air."""

import numpy as np

from .blocks import profile, properties
from .schem import AIR

# XYZ offsets from a mounted block to its support, opposite the facing property.
BACK = {"north": (0, 0, 1), "east": (-1, 0, 0), "south": (0, 0, -1), "west": (1, 0, 0)}
PLANTS = frozenset(
    [
        "grass",
        "short_grass",
        "tall_grass",
        "fern",
        "large_fern",
        "dead_bush",
        "pink_petals",
        "leaf_litter",
        "wildflowers",
        "lilac",
        "rose_bush",
        "peony",
        "sunflower",
        "poppy",
        "oxeye_daisy",
        "allium",
        "blue_orchid",
        "cornflower",
        "lily_of_the_valley",
        "dandelion",
        "azure_bluet",
        "red_shrub",
    ]
)
SOIL = {"grass_block", "dirt", "coarse_dirt", "rooted_dirt", "podzol", "moss_block"}
WATER = {"water", "kelp", "kelp_plant", "seagrass", "tall_seagrass", "bubble_column"}
FIXTURES = {"bookshelf", "chiseled_bookshelf", "decorated_pot", "lectern"}
BANK_MATERIALS = SOIL | {
    "gravel",
    "cobblestone",
    "mossy_cobblestone",
    "mossy_stone_bricks",
    "stone",
    "andesite",
    "sand",
    "red_sand",
    "clay",
    "mud",
    "tuff",
    "mycelium",
}
FINDINGS = (
    "unsupported",
    "post_gaps",
    "unbacked_trim",
    "exposed_soil",
    "terrain_spikes",
    "waterline_gaps",
)

# Each palette entry can carry multiple roles. Zero means no known contact problem.
(
    EMPTY,
    WET,
    PLANT,
    LOW,
    HIGH,
    PANEL,
    POST,
    BASE,
    HANG,
    WALL,
    POT,
    STEP,
    EARTH,
    PLANTER,
    BAD_SOIL,
    SHAFT,
    TURF,
    BANK,
    PAD,
    LILY,
) = (1 << i for i in range(20))


def roles(state):
    """Return contact flags and the direction of a wall fitting, if known."""
    if state in AIR:
        return EMPTY, None
    name, p = properties(state)
    if not name.startswith("minecraft:"):
        return 0, None
    n = name[10:]
    if n in WATER:
        return WET, None
    if n.startswith("potted_") or n == "flower_pot":
        return BASE | POT, None
    if n in PLANTS or n.endswith(("_tulip", "_sapling")):
        return PLANT | BASE, None
    if n in SOIL:
        return EARTH | (PLANTER if n == "grass_block" else 0) | (
            TURF if n != "moss_block" else 0
        ), None
    if n.endswith("_trapdoor"):
        if p.get("open") == "true":
            return PANEL, p.get("facing", "north")
        return HIGH if p.get("half") == "top" else LOW, None
    if n.endswith(("_wall_sign", "_wall_banner", "_wall_torch")) or n in ("ladder", "wall_torch"):
        return WALL, p.get("facing", "north")
    if n in ("lantern", "soul_lantern"):
        return HANG if p.get("hanging") == "true" else BASE, None
    if n == "spore_blossom":
        return HANG, None
    if n in ("chain", "iron_chain") and p.get("axis", "y") == "y":
        return HANG, None
    if n.endswith(("_log", "_wood", "_pillar", "_hyphae")) and p.get("axis", "y") == "y":
        # Bark blocks are commonly freeform branches, not interrupted shafts.
        return POST | (SHAFT if n.endswith(("_log", "_pillar")) else 0), None
    if n.endswith(("_fence", "_wall")):
        return POST | SHAFT, None
    if n == "lily_pad":
        return PLANT | LILY, None
    if n in FIXTURES:
        return BASE, None
    if n.endswith("_stairs") and p.get("half", "bottom") == "bottom":
        return STEP, None
    span = profile(state)
    if span == (8, 16):
        return HIGH, None
    if span and span[1] < 16:
        return LOW | (BASE if n.endswith("_carpet") else 0), None
    if n.endswith(("_planks", "_bricks", "_tiles", "_concrete", "_glass")) or n in {
        "stone",
        "smooth_stone",
        "cobblestone",
        "polished_andesite",
        "glass",
    }:
        return BAD_SOIL, None
    return 0, None


def neighbor(state, reason):
    """Identify the offending neighbor of a joint or fitting for the bounded report."""
    if reason in ("base", "pot_on_step", "plant_on_paving", "partial_base", "above_water"):
        return 0, -1, 0
    if reason in ("hanger", "cap_too_high", "missing_segment"):
        return 0, 1, 0
    if reason in ("wall_mount", "open_trapdoor"):
        return BACK.get(properties(state)[1].get("facing", "north"))
    return None


def tables(palette):
    values, faces = zip(*(roles(s) for s in palette))
    flags = np.asarray(values, dtype=np.uint32)
    for i, state in enumerate(palette):
        bare = state.partition("[")[0]
        if not bare.startswith("minecraft:"):
            continue
        if bare[10:] in BANK_MATERIALS:
            flags[i] |= BANK
        elif bare.endswith(("_wool", "_terracotta", "_concrete")) or bare == "minecraft:terracotta":
            flags[i] |= PAD
    directions = np.array([list(BACK).index(f) if f in BACK else -1 for f in faces], np.int8)
    return flags, directions


def has(values, flags):
    return (values & flags) != 0


def shoreline(s, area, flags):
    """Inspect the visible edge of a pond, including pads touching the shore."""
    y, z, x = area
    start = max(y.start, 1)
    if start >= y.stop or not has(flags, WET).any():
        return {}
    # One extra cell in each direction includes the diagonals of a bend.
    # Outside the file, zeros mean unknown, never air or water.
    width, _, depth = s.size
    margin = (
        (0, 0),
        (int(z.start == 0), int(z.stop == depth)),
        (int(x.start == 0), int(x.stop == width)),
    )
    rows = slice(max(0, z.start - 1), z.stop + 1)
    cols = slice(max(0, x.start - 1), x.stop + 1)
    wet = has(flags[s.blocks[start - 1 : y.stop - 1, rows, cols]], WET)
    if not wet.any():
        return {}
    wet = np.pad(wet, margin)
    surface = np.pad(flags[s.blocks[start : y.stop, rows, cols]], margin)
    open_water = wet & has(surface, EMPTY | PLANT)
    if not open_water.any():
        return {}
    result = {}

    def note(key, reason, mask):
        dy, dz, dx = np.nonzero(mask[:, 1:-1, 1:-1])
        if dy.size:
            result[key, reason] = (dy + (start - y.start), dz, dx)

    # The rim of raised flower sculptures can be just above the water even
    # when the stem touches a bank. Timber decks and native lily pads are fine.
    edge = np.zeros_like(wet)
    bank = has(surface, BANK)
    strip = np.zeros_like(wet)
    for across, along in ((1, 2), (2, 1)):
        left, right = np.roll(open_water, -1, across), np.roll(open_water, 1, across)
        edge |= left | right
        narrow = bank & left & right
        # Three consecutive cells, with open water down both sides. Report
        # the middle so a single boulder or a bank corner stays unmarked.
        strip |= narrow & np.roll(narrow, -1, along) & np.roll(narrow, 1, along)
    note("waterline_gaps", "above_water", wet & edge & has(surface, PAD | BANK))
    note("terrain_spikes", "bank_strip", strip & ~wet)
    return result


def issues(s, area, lookup):
    """Only gather neighbors of relevant cells, reading across chunk and crop boundaries."""
    flags, faces = lookup
    ids = s.blocks[area]
    found = shoreline(s, area, flags)
    coords = np.nonzero(has(flags[ids], POST | BASE | HANG | PANEL | WALL | EARTH | LILY))
    if not coords[0].size:
        return found
    y, z, x = (p + a.start for p, a in zip(coords, area))
    ids = ids[coords]
    role, facing = flags[ids], faces[ids]
    width, height, length = s.size

    def at(dx=0, dy=0, dz=0):
        i, j, k = x + dx, y + dy, z + dz
        valid = (i >= 0) & (i < width) & (j >= 0) & (j < height) & (k >= 0) & (k < length)
        # Unknown neighbors at a schematic edge must never look like a known gap.
        out = np.zeros_like(role)
        out[valid] = flags[s.blocks[j[valid], k[valid], i[valid]]]
        return out

    def note(key, mask, reason):
        if mask.any():
            found[key, reason] = tuple(c[mask] for c in coords)

    below, above = at(dy=-1), at(dy=1)
    void = EMPTY | WET | PLANT
    note("unsupported", has(role, BASE) & has(below, EMPTY | WET | LOW | PANEL), "base")
    note("unsupported", has(role, LILY) & has(below, EMPTY | LOW | PANEL), "base")
    note("unsupported", has(role, POT) & has(below, STEP), "pot_on_step")
    note("unsupported", has(role, PLANT) & has(below, BAD_SOIL), "plant_on_paving")
    note("unsupported", has(role, HANG) & has(above, void | HIGH | PANEL), "hanger")
    posts = has(role, POST)
    note("post_gaps", posts & has(above, HIGH), "cap_too_high")
    partial = posts & has(below, LOW)
    if (posts & has(below, PANEL)).any():
        # A shutter or lantern shade below a projecting eave is not a pier footing.
        partial |= posts & has(below, PANEL) & has(at(dy=-2), BAD_SOIL | EARTH | POST)
    note("post_gaps", partial, "partial_base")
    if (posts & has(above, EMPTY)).any():
        note(
            "post_gaps",
            has(role, SHAFT) & has(above, EMPTY) & has(at(dy=2), SHAFT),
            "missing_segment",
        )

    if has(role, PANEL | WALL | EARTH).any():
        sides = [at(*back) for back in BACK.values()]
        for i, side in enumerate(sides):
            loose = (facing == i) & has(side, void)
            note("unsupported", loose & has(role, WALL), "wall_mount")
            note("unbacked_trim", loose & has(role, PANEL), "open_trapdoor")
        if has(role, EARTH).any():
            open_sides = [has(side, void) for side in sides]
            framed = np.zeros_like(role, dtype=bool)
            for i, (dx, _, dz) in enumerate(BACK.values()):
                if has(sides[i], PANEL).any():
                    # A panel on that side must actually face away from this bed.
                    panel = has(sides[i], PANEL)
                    framed[panel] |= (
                        faces[s.blocks[y[panel], z[panel] + dz, x[panel] + dx]] == (i + 2) % 4
                    )
            note(
                "exposed_soil",
                framed & has(role, PLANTER) & np.logical_or.reduce(open_sides),
                "open_planter",
            )
            terrain = has(role, EARTH) & has(above, EMPTY | PLANT)
            if terrain.any():
                drops = [has(at(dx, -1, dz), void) for dx, _, dz in BACK.values()]
                ledge = (np.sum(open_sides, axis=0) >= 3) & (np.sum(drops, axis=0) >= 2)
                ridge = np.zeros_like(terrain)
                for i in (0, 1):
                    a, b = i, i + 2
                    ridge |= (
                        open_sides[a]
                        & open_sides[b]
                        & drops[a]
                        & drops[b]
                        & (has(sides[a] | sides[b], WET) | has(role, TURF))
                    )
                note(
                    "terrain_spikes", terrain & ((ledge & has(role, TURF)) | ridge), "exposed_ledge"
                )
    return found
