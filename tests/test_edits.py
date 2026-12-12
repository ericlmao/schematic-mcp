import io

import numpy as np
import pytest
from PIL import Image
from pydantic import TypeAdapter, ValidationError

from schematic_mcp.edits import Batch, Copy, Region, apply, transform
from schematic_mcp.render import render
from schematic_mcp.schem import Schematic
from schematic_mcp.server import Workspace, positions


def run(ops, protect=(), load=None):
    s = Schematic.empty((7, 6, 5), 3465, (0, 0, 0))
    result = apply(s, TypeAdapter(Batch).validate_python(ops), 42, protect, load)
    return s, result


def test_protected_and_states():
    s, result = run(
        [
            {"type": "fill", "block": "oak_log[axis=z]"},
            {"type": "replace_family", "source": "oak", "target": "spruce"},
            {
                "type": "replace",
                "match": ["spruce_log"],
                "block": "birch_log",
                "preserve_states": True,
                "exposed_only": True,
            },
            {"type": "replace", "match": ["birch_log[axis=x]"], "block": "air"},
        ],
        [Region(low=[0, 0, 0], high=[1, 5, 0])],
    )
    assert result["changes_per_operation"] == [198, 198, 33, 0]
    assert s.blocks[5, 0, 0] == 0
    assert s.palette[s.blocks[5, 0, 2]] == "minecraft:birch_log[axis=z]"
    assert s.palette[s.blocks[4, 0, 2]] == "minecraft:spruce_log[axis=z]"


def test_surface_determinism():
    ops = [
        {"type": "fill", "block": "grass_block", "region": {"low": [0, 0, 0], "high": [6, 0, 4]}},
        {"type": "fill", "block": "stone", "region": {"low": [0, 3, 0], "high": [2, 3, 4]}},
        {"type": "overlay", "match": ["grass_block"], "block": "snow", "probability": 0.7},
    ]
    s, _ = run(ops)
    assert s.serialize() == run(ops)[0].serialize()
    assert 0 < np.count_nonzero(s.blocks[1]) < 20
    assert not s.blocks[1, :, :3].any() and not s.blocks[4].any()


def test_copy():
    s, _ = run(
        [
            {
                "type": "fill",
                "block": "oak_stairs[facing=north,shape=inner_left]",
                "region": {"low": [0, 0, 0], "high": [1, 0, 0]},
            },
            {
                "type": "copy",
                "region": {"low": [0, 0, 0], "high": [2, 0, 0]},
                "destination": [1, 0, 0],
                "rotate": 90,
                "mirror": "x",
                "skip_air": False,
            },
        ]
    )
    assert s.blocks[0, 0, 1] == 0
    assert s.palette[s.blocks[0, 2, 1]] == "minecraft:oak_stairs[facing=east,shape=inner_right]"
    op = Copy(type="copy", region=Region(low=[0] * 3, high=[0] * 3), destination=[0] * 3, rotate=90)
    assert transform("minecraft:rail[shape=north_east]", op) == "minecraft:rail[shape=south_east]"
    assert transform("minecraft:oak_log[axis=x]", op) == "minecraft:oak_log[axis=z]"
    t, _ = run(
        [
            {
                "type": "copy",
                "source_file": "second.schem",
                "region": {"low": [0, 0, 0], "high": [1, 0, 2]},
                "destination": [3, 2, 0],
            }
        ],
        load=lambda name: s,
    )
    assert t.palette[t.blocks[2, 2, 4]] == s.palette[s.blocks[0, 2, 1]]


@pytest.mark.parametrize("shape", ["box", "ellipsoid", "shell", "walls", "cylinder"])
def test_shapes_and_views(shape):
    s, _ = run([{"type": "fill", "block": "stone", "shape": shape}])
    assert s.blocks[2, 2, 3] == (0 if shape in ("shell", "walls") else 1)
    for view in ("north", "east", "west", "south", "top", "isometric"):
        image = Image.open(io.BytesIO(render(s, np.s_[:, :, :], view, 256)))
        assert image.format == "PNG" and len(image.getcolors()) > 1


def test_errors_and_paging():
    with pytest.raises(ValueError, match="Invalid region"):
        run([{"type": "fill", "block": "air", "region": {"low": [0] * 3, "high": [7] * 3}}])
    with pytest.raises(ValidationError):
        run([{"type": "fill", "block": "air", "regoin": {}}])
    assert list(positions(np.ones((2, 128, 512), bool), 65535, 2)) == [(511, 0, 127), (0, 1, 0)]


def test_workspace(tmp_path):
    w = Workspace(tmp_path)
    s, _ = run([{"type": "fill", "block": "air"}])
    w.save("a.schem", s)
    (tmp_path / "s.schem").symlink_to(tmp_path / "a.schem")
    for invalid in ("../a.schem", "/a.schem", "s.schem", "x.png", "a.schem", "a\\b.schem"):
        with pytest.raises(ValueError):
            w.save(invalid, s)
    with pytest.raises(ValueError):
        w.load("s.schem")
    assert w.load("a.schem").size == s.size


def test_side_view_detail_heights_and_floor():
    s = Schematic.empty((6, 1, 1), 3465, (0, 0, 0))
    states = [
        "red_carpet",
        "snow[layers=1]",
        "snow[layers=5]",
        "oak_slab[type=bottom]",
        "oak_slab[type=top]",
        "stone",
    ]
    s.blocks[0, 0] = [s.id_for(state) for state in states]
    # Exact 32 pixels per block, 8 pixels of frame on each side.
    image = Image.open(io.BytesIO(render(s, np.s_[:, :, :], "south", 208)))
    assert image.size == (208, 48)
    pixels = np.asarray(image)[8:-8, 8:-8]
    filled = np.any(pixels != (27, 35, 45), axis=2)[:, 16::32]
    assert filled.sum(axis=0).tolist() == [2, 4, 20, 16, 16, 32]
    assert filled[-1, 3] and filled[0, 4] and not filled[0, 3] and not filled[-1, 4]


def test_side_view_shows_behind_carpet():
    s = Schematic.empty((1, 1, 2), 3465, (0, 0, 0))
    s.blocks[0, 0, 0] = s.id_for("blue_concrete")
    s.blocks[0, 1, 0] = s.id_for("red_carpet")
    image = Image.open(io.BytesIO(render(s, np.s_[:, :, :], "south", 128)))
    upper = image.getpixel((55, 10))
    lower = image.getpixel((55, 118))
    assert upper[2] > upper[0] and lower[0] > lower[2]
