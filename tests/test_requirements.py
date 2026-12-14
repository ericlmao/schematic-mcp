import asyncio
import json

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import TypeAdapter, ValidationError

from schematic_mcp.edits import Copy, apply
from schematic_mcp.requirements import Requirements, check_requirements
from schematic_mcp.schem import Schematic
from schematic_mcp.server import make_server


def example():
    return Schematic.empty((12, 5, 9), 5023, (0, 0, 0))


def checks(s, *rules, limit=3):
    return check_requirements(s, TypeAdapter(Requirements).validate_python(list(rules)), limit)


def test_floor_clearance_clutter_and_pier_holes():
    s = example()
    s.blocks[1:4, 1, 1:6] = s.id_for("oak_log")
    s.blocks[2, 1, 3] = s.id_for("air")
    box = {"low": [1, 1, 1], "high": [5, 3, 1]}
    wall = {"type": "coverage", "name": "Merchant rear", "region": box}
    result = checks(
        s, wall, wall | {"min_count": 13}, wall | {"match": ["oak_log"], "max_count": 2}, limit=1
    )
    assert result[0]["examples"][0]["xyz"] == [3, 2, 1] and result[0]["missing"] == 1
    assert result[1]["passed"]
    assert result[2]["excess"] == 12 and len(result[2]["examples"]) == 1
    with pytest.raises(ValidationError):
        checks(s, wall | {"min_count": 2, "max_count": 1})
    with pytest.raises(ValueError, match="Invalid region"):
        checks(s, wall | {"region": {"low": [10, 0, 0], "high": [13, 3, 1]}})


@pytest.mark.parametrize("rotate", [0, 90, 180, 270])
@pytest.mark.parametrize("mirror", [None, "x", "z"])
def test_pattern_uses_same_transforms_as_copy_and_locates_both_sides(rotate, mirror):
    s = example()
    positions = [[1, 1, 1], [3, 2, 2], [1, 2, 2]]
    for (x, y, z), b in zip(
        positions,
        [
            "spruce_trapdoor[facing=south,open=true]",
            "oak_stairs[facing=east,shape=inner_right]",
            "stone",
        ],
    ):
        s.blocks[y, z, x] = s.id_for(b)
    box = {"low": [1, 1, 1], "high": [3, 2, 2]}
    placement = {"destination": [6, 0, 4], "mirror": mirror, "rotate": rotate}
    op = Copy(type="copy", region=box, **placement)
    apply(s, [op], 0, [], None)
    rule = {"type": "pattern", "name": "rear returns", "source": box, **placement}
    assert checks(s, rule)[0]["passed"]
    s.blocks[:, 4:, 6:] = s.id_for("air")
    r = checks(s, rule)[0]
    assert r["count"] == 3 and sorted(x["source_xyz"] for x in r["examples"]) == sorted(positions)
    for ex in r["examples"]:
        x, y, z = ex["source_xyz"]
        assert ex["expected"].split("[")[0] == s.palette[s.blocks[y, z, x]].split("[")[0]


def test_filter_does_not_hide_missing_or_extra_trim():
    s = example()
    s.blocks[1, 1, 1] = s.id_for("oak_trapdoor[facing=east,open=true]")
    s.blocks[1, 1, 6] = s.id_for("spruce_trapdoor[facing=west,open=true]")
    s.blocks[1, 1, 2] = s.id_for("stone")
    r = {
        "type": "pattern",
        "name": "planter ends",
        "source": {"low": [1, 1, 1], "high": [2, 1, 1]},
        "destination": [5, 1, 1],
        "mirror": "x",
        "match": ["spruce_trapdoor", "oak_trapdoor"],
    }
    assert checks(s, r)[0]["count"] == 1
    assert checks(s, r | {"mode": "shape"})[0]["passed"]
    s.blocks[1, 1, 6] = s.id_for("air")
    s.blocks[1, 1, 5] = s.id_for("spruce_trapdoor")
    assert checks(s, r | {"mode": "shape"})[0]["count"] == 2
    assert not checks(s, r | {"match": ["jungle_trapdoor"]})[0]["passed"]


def test_creating_and_reviewing_requirement_failures(tmp_path):
    async def workflow():
        server = make_server(tmp_path)
        args = {"size": [5, 3, 5], "data_version": 5023, "output": "floor.schem"}
        box = {"low": [0, 0, 0], "high": [4, 0, 4]}
        rules = [{"name": "solid floor", "type": "coverage", "region": box, "match": ["stone"]}]
        with pytest.raises(ToolError, match="solid floor"):
            await server.call_tool("create_schematic", args | {"requirements": rules})
        assert not (tmp_path / "floor.schem").exists()
        await server.call_tool("create_schematic", args)
        result = await server.call_tool(
            "review_build", {"after": "floor.schem", "requirements": rules, "limit": 2}
        )
        r = json.loads(result[0].text)["requirements"][0]
        assert not r["passed"] and len(r["examples"]) == 2

    asyncio.run(workflow())
