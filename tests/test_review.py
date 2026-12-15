import numpy as np
import pytest

from schematic_mcp.edits import Region, Replace, apply, bounds
from schematic_mcp.review import check_clearances, review
from schematic_mcp.schem import Schematic


def build(size=(10, 5, 5), offset=(0, 0, 0)):
    return Schematic.empty(size, 3465, offset)


def scan(after, before=None, region=None, **kwargs):
    return review(after, bounds(region, after.size), before=before, **kwargs)


def test_preserve_ground_details():
    a, b = build(), build()
    for x, (old, new) in enumerate(
        [
            ("moss_carpet", "snow_block"),
            ("moss_carpet", "white_wool"),
            ("red_carpet", "snow[layers=1]"),
            ("blue_carpet", "air"),
            ("oak_pressure_plate", "birch_pressure_plate"),
            ("snow[layers=1]", "stone"),
            ("stone", "snow_block"),
            ("snow[layers=8]", "stone"),
            ("mod:jade_carpet", "stone"),
            ("gray_carpet", "mod:crystal_block"),
        ]
    ):
        a.blocks[1, 2, x] = a.id_for(old)
        b.blocks[1, 2, x] = b.id_for(new)
    result = scan(b, a, limit=2)
    assert result["changed_blocks"] == 10
    assert result["thin_to_full"]["count"] == 3
    assert [sample["xyz"] for sample in result["thin_to_full"]["examples"]] == [
        [0, 1, 2],
        [1, 1, 2],
    ]
    assert result["thin_to_full"]["examples"][1]["after"] == "minecraft:white_wool"


def test_steps_and_palette_order():
    a, b = build(), build()
    b.id_for("clay")
    for x, (old, new) in enumerate(
        [
            ("oak_slab[type=top]", "spruce_slab[type=top,waterlogged=false]"),
            ("birch_slab[type=top]", "oak_slab"),
            ("stone_slab[type=double]", "stone"),
            ("oak_stairs[facing=west]", "stone_stairs[facing=west,shape=straight]"),
            ("stone_stairs[half=top]", "oak_stairs[half=bottom]"),
            ("spruce_stairs[facing=south]", "spruce_stairs[facing=east]"),
            ("spruce_stairs", "air"),
            ("birch_stairs", "birch_stairs"),
        ]
    ):
        a.blocks[1, 2, x] = a.id_for(old)
        b.blocks[1, 2, x] = b.id_for(new)
    result = scan(b, a)
    assert result["changed_blocks"] == 7
    assert [sample["xyz"][0] for sample in result["step_changes"]["examples"]] == [1, 4, 5, 6]


def test_crop_checks_real_neighbors_and_ignores_existing_singles():
    a, b = build(), build()
    for s in (a, b):
        s.blocks[2, 2, 3] = s.id_for("gold_block")
        s.blocks[1, 2, 5:7] = s.id_for("dirt")
        s.blocks[2, 2, 9] = s.id_for("dirt")
    b.blocks[2, 2, [1, 5, 8]] = b.id_for("stone")
    b.blocks[2, 2, 6] = b.id_for("cave_air")
    crop = Region(low=[1, 2, 2], high=[8, 2, 2])
    result = scan(b, a, crop)
    assert result["isolated"]["count"] == result["lone_cubes"]["count"] == 1
    assert result["isolated"]["examples"][0]["xyz"] == [1, 2, 2]
    assert result["lone_cubes"]["examples"][0]["xyz"] == [5, 2, 2]
    assert scan(b, region=crop)["isolated"]["count"] == 2


def test_covered_ground_selector_and_review_agree():
    a = build()
    a.blocks[0] = a.id_for("grass_block[snowy=false]")
    a.blocks[3, :, :3] = a.id_for("oak_planks")
    a.blocks[1, 2, 1] = a.id_for("moss_block")
    a.blocks[4, 2, 1] = a.id_for("grass_block[snowy=true]")
    crop = Region(low=[0, 0, 0], high=[2, 0, 4])
    assert scan(a, region=crop, unwanted_surface=["grass_block"])["unwanted_surface"]["count"] == 14
    assert scan(a, unwanted_surface=["grass_block[snowy=true]"])["unwanted_surface"]["count"] == 1
    assert scan(a, a, unwanted_surface=["grass_block"])["unwanted_surface"]["count"] == 50
    op = Replace(type="replace", match=["grass_block"], block="stone", region=crop)
    assert (
        apply(a, [op.model_copy(update={"exposed_only": True})], 0, [], None)["changed_blocks"] == 0
    )
    assert (
        apply(a, [op.model_copy(update={"air_above": True})], 0, [], None)["changed_blocks"] == 14
    )
    assert scan(a, region=crop, unwanted_surface=["grass_block"])["unwanted_surface"]["count"] == 0
    assert a.palette[a.blocks[0, 2, 1]] == "minecraft:grass_block[snowy=false]"


def test_explicit_alignment_and_clearance():
    a, b = build(), build((11, 6, 4), (-1, -1, 1))
    a.blocks[0, 2, 3] = a.id_for("red_carpet")
    b.blocks[1, 1, 4] = b.id_for("red_concrete")
    point = Region(low=[4, 1, 1], high=[4, 1, 1])
    with pytest.raises(ValueError, match="after_shift"):
        scan(b, a, point)
    with pytest.raises(ValueError, match="after_shift"):
        scan(build(offset=(1, 2, 3)), a)
    with pytest.raises(ValueError, match="requires before"):
        scan(b, after_shift=[0, 0, 0])
    with pytest.raises(ValueError, match="fits before"):
        scan(b, a, after_shift=[1, 1, -1])
    sample = scan(b, a, point, after_shift=[1, 1, -1])["thin_to_full"]["examples"][0]
    assert sample["xyz"] == [4, 1, 1] and sample["before_xyz"] == [3, 0, 2]
    assert check_clearances(b, [point])[0]["count"] == 1
    assert check_clearances(a, [point])[0]["count"] == 0


def test_chunk_boundaries():
    a, b = build((513, 2, 512)), build((513, 2, 512))
    a.blocks[0, :, :] = a.id_for("red_carpet")
    b.blocks[0, :, :] = b.id_for("brick_slab[type=double]")
    b.blocks[1, -1, -1] = b.id_for("stone")
    assert np.count_nonzero(a.blocks) > 262144
    report = scan(b, a, unwanted_surface=["brick_slab"])
    assert report["thin_to_full"]["count"] == 513 * 512
    assert report["unwanted_surface"]["count"] == 513 * 512 - 1
    assert report["changed_blocks"] == 513 * 512 + 1


def test_cutting_the_last_neighbor_in_a_different_chunk():
    a, b = build((513, 4, 512)), build((513, 4, 512))
    for s in (a, b):
        s.blocks[2, 2, 2] = s.id_for("sea_lantern")
        s.blocks[2, 2, 4] = s.id_for("stone")
    a.blocks[1, 2, 2] = a.id_for("oak_planks")
    result = scan(b, a, Region(low=[1, 2, 1], high=[5, 2, 3]))
    assert result["changed_blocks"] == 0
    assert result["isolated"]["count"] == 1
    assert result["isolated"]["examples"][0]["xyz"] == [2, 2, 2]
    assert scan(a, b)["lone_cubes"]["count"] == 1
