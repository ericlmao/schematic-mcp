"""Small, synthetic regressions for joints that look solid in a plan view."""

import pytest

from schematic_mcp.edits import Fill, Region, apply, bounds
from schematic_mcp.review import review
from schematic_mcp.schem import Schematic


def block(s, x, y, z, name):
    s.blocks[y, z, x] = s.id_for(name)


def scan(s, **kw):
    return review(s, bounds(None, s.size), **kw)


@pytest.mark.parametrize(
    "detail,base,dy",
    [
        ("bookshelf", "oak_slab", -1),
        ("lantern[hanging=true]", "oak_slab[type=top]", 1),
        ("iron_chain[axis=y]", "air", 1),
        ("potted_bamboo", "quartz_stairs[half=bottom]", -1),
        ("fern", "stone_bricks", -1),
        ("lantern", "water", -1),
        ("lily_pad", "air", -1),
        ("white_carpet", "cave_air", -1),
    ],
)
def test_fixture_contact(detail, base, dy):
    s = Schematic.empty((3, 5, 3), 5023, (0, 0, 0))
    block(s, 1, 2, 1, detail)
    block(s, 1, 2 + dy, 1, base)
    block(s, 2, 2, 1, "stone")
    r = scan(s)
    assert not r["isolated"]["count"]
    assert r["unsupported"]["examples"][0]["xyz"] == [1, 2, 1]
    floor = {"fern": "grass_block", "lily_pad": "water"}.get(detail, "stone")
    block(s, 1, 2 + dy, 1, floor)
    assert not scan(s)["unsupported"]["count"]


def test_anchors_at_file_edges_and_unsupported_neighbors_outside_crop():
    s = Schematic.empty((5, 4, 3), 5023, (0, 0, 0))
    block(s, 2, 0, 1, "bookshelf")
    block(s, 0, 2, 1, "oak_wall_sign[facing=east]")
    block(s, 1, 1, 0, "lantern")
    block(s, 1, 0, 0, "quartz_slab[type=top]")
    block(s, 2, 1, 1, "oak_trapdoor[open=true,facing=west]")
    block(s, 3, 1, 1, "stone")
    assert not scan(s)["unsupported"]["count"]
    assert not scan(s)["unbacked_trim"]["count"]
    edit = Fill(type="fill", region=Region(low=[3, 1, 1], high=[3, 1, 1]), block="air")
    assert apply(s, [edit], 0, [], None)["review"]["unbacked_trim"]["count"] == 1


def test_changed_support_across_alignment_and_crop():
    a, b = [Schematic.empty((6, 4, 5), 5023, (0, 0, 0)) for _ in range(2)]
    for s, x in ((a, 2), (b, 3)):
        block(s, x, 2, 1, "spruce_wall_banner[facing=east]")
        block(s, x, 2, 2, "bookshelf")  # pre-existing debt
    block(a, 1, 2, 1, "stone")
    r = review(
        b, Region(low=[3, 2, 1], high=[3, 2, 2]).slices(b.size), before=a, after_shift=[1, 0, 0]
    )
    assert r["changed_blocks"] == 0
    assert r["unsupported"]["count"] == 1
    sample = r["unsupported"]["examples"][0]
    assert sample["before_xyz"] == [2, 2, 1] and sample["reason"] == "wall_mount"
    assert scan(b, limit=1)["unsupported"]["count"] == 2


def test_posts_and_slab_halves():
    s = Schematic.empty((5, 5, 3), 5023, (0, 0, 0))
    for x in range(5):
        block(s, x, 1, 1, "spruce_fence" if x < 2 else "spruce_log")
    for x in (0, 1):
        block(s, x, 2, 1, "spruce_slab[type=top]" if x == 0 else "spruce_slab")
    block(s, 2, 0, 1, "stone_slab")
    block(s, 3, 3, 1, "stripped_oak_log")
    block(s, 4, 0, 1, "stone_slab[type=top]")
    report = scan(s)["post_gaps"]
    assert report["count"] == 3
    assert {m["reason"] for m in report["examples"]} == {
        "cap_too_high",
        "partial_base",
        "missing_segment",
    }


def test_planter_and_ledge_vs_continuous_bank():
    s = Schematic.empty((7, 5, 7), 5023, (0, 0, 0))
    block(s, 3, 1, 3, "grass_block")
    for x, z, f in [(2, 3, "west"), (4, 3, "east"), (3, 2, "north"), (3, 4, "south")]:
        block(s, x, 1, z, f"spruce_trapdoor[open=true,facing={f}]")
    assert scan(s)["exposed_soil"]["count"] == 0
    block(s, 3, 1, 2, "air")
    assert scan(s)["exposed_soil"]["count"] == 1
    s.blocks[:] = s.id_for("air")
    s.blocks[0, 1:6, :] = s.id_for("water")
    s.blocks[1, 3, 1:6] = s.id_for("grass_block")
    assert scan(s)["terrain_spikes"]["count"] == 5
    s.blocks[0:2, :3, :] = s.id_for("dirt")
    assert not scan(s)["terrain_spikes"]["count"]


def test_mod_blocks_and_closed_trapdoors_are_not_wall_mounts():
    s = Schematic.empty((4, 4, 4), 5023, (0, 0, 0))
    block(s, 1, 1, 1, "mod:oak_trapdoor[open=true]")
    block(s, 2, 1, 2, "oak_trapdoor[open=false]")
    assert scan(s)["unbacked_trim"]["count"] == 0


def test_real_post_footing_and_decorative_overhang():
    s = build_post_scene()
    block(s, 3, 0, 1, "spruce_planks")
    block(s, 3, 1, 1, "dark_oak_trapdoor[open=true,facing=east]")
    block(s, 3, 2, 1, "stripped_spruce_log[axis=y]")
    block(s, 3, 3, 1, "stripped_spruce_log[axis=y]")
    assert scan(s)["post_gaps"]["count"] == 1
    block(s, 3, 1, 1, "stripped_spruce_log")
    assert not scan(s)["post_gaps"]["count"]


def build_post_scene():
    s = Schematic.empty((7, 5, 3), 5023, (0, 0, 0))
    block(s, 1, 1, 1, "dark_oak_wood")
    block(s, 1, 3, 1, "dark_oak_wood")
    block(s, 2, 2, 1, "oak_planks")
    block(s, 2, 3, 1, "potted_red_tulip")
    assert not scan(s)["unsupported"]["count"]
    return s


def test_support_coordinates_follow_the_baseline_shift():
    a, b = [Schematic.empty((6, 4, 4), 3465, (0, 0, 0)) for _ in range(2)]
    block(a, 1, 2, 1, "bookshelf")
    block(a, 1, 1, 1, "birch_planks")
    block(b, 2, 2, 1, "bookshelf")
    result = review(
        b, Region(low=[2, 2, 1], high=[2, 2, 1]).slices(b.size), before=a, after_shift=[1, 0, 0]
    )
    r = result["unsupported"]["examples"][0]
    assert (r["neighbor_xyz"], r["neighbor"], r["before_neighbor"]) == (
        [2, 1, 1],
        "minecraft:air",
        "minecraft:birch_planks",
    )


@pytest.mark.parametrize("edge", ["moss_block", "green_terracotta", "green_wool", "grass_block"])
def test_raised_pad_touching_the_bank_is_not_a_detached_group(edge):
    a, b = [Schematic.empty((7, 4, 5), 3465, (0, 0, 0)) for _ in range(2)]
    for s in (a, b):
        s.blocks[0] = s.id_for("stone")
        s.blocks[1] = s.id_for("water[level=0]")
        s.blocks[1:3, 2, :3] = s.id_for("moss_block")
        block(s, 3, 2, 2, edge)
        block(s, 4, 2, 2, "lily_pad")
        block(s, 6, 2, 1, "spruce_planks")
        block(s, 1, 2, 4, "mod:green_terracotta")
    block(a, 3, 1, 2, "stone")
    assert not scan(a)["waterline_gaps"]["count"]
    full = scan(b, deep=True)
    assert full["detached_groups"]["count"] == 0
    assert full["waterline_gaps"]["count"] == 1
    crop = Region(low=[3, 2, 2], high=[3, 2, 2]).slices(b.size)
    f = review(b, crop, before=a)["waterline_gaps"]["examples"][0]
    assert f["xyz"] == [3, 2, 2] and f["before_neighbor"] == "minecraft:stone"
    assert f["neighbor"] == "minecraft:water[level=0]"
    assert not review(b, crop, before=b)["waterline_gaps"]["count"]


@pytest.mark.parametrize("axis", ["x", "z"])
def test_shore_strip_needs_water_on_both_sides_and_checks_beyond_a_crop(axis):
    s = Schematic.empty((5, 4, 5), 3465, (0, 0, 0))
    s.blocks[1] = s.id_for("water")
    for i in range(1, 4):
        x, z = (i, 2) if axis == "x" else (2, i)
        s.blocks[1:3, z, x] = s.id_for("mossy_cobblestone" if i != 1 else "gravel")
    assert scan(s)["terrain_spikes"]["count"] == 1
    crop = Region(low=[2, 2, 2], high=[2, 2, 2]).slices(s.size)
    assert review(s, crop)["terrain_spikes"]["examples"][0]["reason"] == "bank_strip"
    block(s, 1, 1, 1, "stone")
    assert not scan(s)["terrain_spikes"]["count"]


def test_no_shore_wraparound_or_submerged_bank_warning():
    s = Schematic.empty((4, 3, 4), 3465, (0, 0, 0))
    s.blocks[0] = s.id_for("water")
    s.blocks[1] = s.id_for("water")
    s.blocks[:2, :, 0] = s.id_for("stone")
    s.blocks[1, :, 1] = s.id_for("green_wool")
    s.blocks[1, :, 3] = s.id_for("air")
    r = scan(s)
    assert not r["waterline_gaps"]["count"] and not r["terrain_spikes"]["count"]
    assert not scan(Schematic.empty((1, 1, 1), 3465, (0, 0, 0)))["waterline_gaps"]["count"]
