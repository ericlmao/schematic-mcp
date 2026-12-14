import asyncio
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from schematic_mcp.components import detached
from schematic_mcp.edits import Copy, Fill, Region, apply, bounds, transform
from schematic_mcp.schem import Schematic
from schematic_mcp.server import make_server


@pytest.mark.parametrize("axis", list("xyz"))
@pytest.mark.parametrize("diameters", [(7, 7), (10, 8), (13, 9)])
def test_rings_are_connected_have_depth_and_keep_the_opening(axis, diameters):
    a, b = diameters
    size = [a, b]
    size.insert("xyz".index(axis), 3)
    s = Schematic.empty([n + 2 for n in size], 3465, (0, 0, 0))
    region = Region(low=[1] * 3, high=size)
    fill = Fill(type="fill", shape="ring", axis=axis, block="obsidian", region=region)
    apply(s, [fill], 0, [], None)
    plane = np.moveaxis(s.blocks[region.slices(s.size)], "yzx".index(axis), 0)
    assert np.array_equal(plane[0], plane[-1])
    assert not plane[:, plane.shape[1] // 2, plane.shape[2] // 2].any()
    assert np.array_equal(plane[:, ::-1], plane) and np.array_equal(plane[:, :, ::-1], plane)
    assert detached(s, bounds(None, s.size), 5)["count"] == 1
    s.blocks[:] = s.id_for("blue_concrete")
    apply(s, [fill], 0, [], None)
    assert (plane[:, plane.shape[1] // 2, plane.shape[2] // 2] == s.id_for("blue_concrete")).all()


def test_invalid_shapes_are_not_silently_filled():
    with pytest.raises(ValidationError):
        Fill(type="fill", block="stone", shape="box", axis="x")
    with pytest.raises(ValidationError):
        Fill(type="fill", block="stone", shape="cylinder", thickness=2)
    s = Schematic.empty((4, 4, 4), 3465, (0, 0, 0))
    with pytest.raises(ValueError, match="no opening"):
        apply(s, [Fill(type="fill", shape="ring", thickness=2, block="stone")], 0, [], None)


def test_example_has_depth_and_preserves_both_paths(tmp_path):
    spec = json.loads((Path(__file__).resolve().parents[1] / "examples/gate.json").read_text())

    async def workflow():
        server = make_server(tmp_path)
        r = await server.call_tool("create_schematic", spec)
        result = json.loads(r[0].text)
        assert not result["failed_checks"] and result["review"]["detached_groups"]["count"] == 0
        assert all(q["passed"] for q in result["review"]["requirements"])

    asyncio.run(workflow())


def test_rotating_an_implicit_facing():
    op = Copy(type="copy", region=Region(low=[0] * 3, high=[0] * 3), destination=[0] * 3, rotate=90)
    assert transform("minecraft:spruce_stairs", op) == "minecraft:spruce_stairs[facing=east]"
    assert transform("minecraft:oak_trapdoor", op) == "minecraft:oak_trapdoor[facing=east]"
