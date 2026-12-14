import asyncio
import json

import pytest
from mcp.server.fastmcp.exceptions import ToolError
from pydantic import ValidationError

from schematic_mcp.paths import PathCheck, check_path, trace
from schematic_mcp.schem import Schematic
from schematic_mcp.server import make_server


def bridge():
    s = Schematic.empty((10, 7, 9), 3465, (0, 0, 0))
    s.blocks[0] = s.id_for("water")
    s.blocks[1, 1:8, 1:9] = s.id_for("spruce_planks")
    return s


def run(s, points, limit=5, **kwargs):
    return check_path(
        s, PathCheck(type="path", name="bank crossing", points=points, **kwargs), limit
    )


def test_width_edges_headroom_and_avoided_trigger():
    s = bridge()
    path = [[2, 2, 2], [6, 2, 2], [6, 2, 6]]
    assert run(s, path, width=3)["passed"]
    s.blocks[1, 1, 7] = s.id_for("air")  # outside corner, neither center line
    s.blocks[2, 3, 4] = s.id_for("spruce_fence")
    s.blocks[4, 4, 5] = s.id_for("cherry_leaves")
    assert run(s, path)["passed"]
    report = run(s, path, width=3, headroom=3, avoid=[{"low": [6, 2, 6], "high": [6, 3, 6]}])
    assert report["reasons"] == {"obstruction": 2, "floor": 1, "reserved": 1}
    assert {tuple(e["xyz"]) for e in report["examples"]} == {
        (7, 1, 1),
        (4, 2, 3),
        (5, 4, 4),
        (6, 2, 6),
    }
    assert run(s, path, width=3, limit=1)["count"] == 2
    assert len(run(s, path, width=3, limit=1)["examples"]) == 1


def test_stairs_are_checked_at_shared_edges_in_both_directions():
    s = bridge()
    for x in range(3, 6):
        s.blocks[x - 1, 2, x] = s.id_for("stone_stairs[facing=east]")
    s.blocks[4, 2, 6] = s.id_for("stone")
    pts = [[2, 2, 2], [5, 5, 2], [6, 5, 2]]
    for p in (pts, pts[::-1]):
        assert run(s, p)["passed"]
    for state, reason in [
        ("stone", "step"),
        ("stone_stairs[facing=west]", "step"),
        ("stone_stairs[facing=north]", "crosswise_stair"),
        ("stone_stairs[half=top]", "step"),
    ]:
        s.blocks[3, 2, 4] = s.id_for(state)
        for p in (pts, pts[::-1]):
            assert run(s, p)["reasons"].get(reason)


def test_slabs_fluid_and_floor_whitelist():
    s = bridge()
    s.blocks[1, 2, 3] = s.id_for("spruce_slab")
    path = [[2, 2, 2], [4, 2, 2]]
    assert run(s, path)["passed"]
    assert run(s, path, floor=["spruce_planks"])["reasons"] == {"floor": 1}
    s.blocks[1, 2, 3] = s.id_for("water")
    assert not run(s, path, floor=["spruce_planks", "water"])["passed"]
    s.blocks[1, 2, 3] = s.id_for("mod:floor")
    assert not run(s, path)["passed"]
    assert run(s, path, floor=["spruce_planks", "mod:floor"])["passed"]


def test_diagonal_is_walked_and_bad_paths_do_not_wrap():
    s = bridge()
    r = run(s, [[1, 2, 2], [5, 2, 6]])
    assert r["passed"] and r["checked"] == 9
    assert run(s, [[0, 2, 0], [0, 2, 6]], width=3)["reasons"]["outside"] == 7
    assert run(s, [[3, 2, 1], [3, 2, 6]], width=4)["checked"] == 24
    with pytest.raises(ValueError, match="outside"):
        run(s, [[1, 2, 1], [200000000, 2, 1]])
    with pytest.raises(ValueError, match="rise"):
        run(s, [[1, 2, 1], [1, 4, 1]])
    with pytest.raises(ValidationError):
        run(s, [[1, 2, 1], [1, 3, 2]], width=0)


def test_dry_run_and_optional_save_guard_for_broken_walk(tmp_path):
    s = bridge()
    (tmp_path / "lane.schem").write_bytes(s.serialize())
    server = make_server(tmp_path)

    async def scenario():
        args = {
            "input": "lane.schem",
            "operations": [
                {
                    "type": "fill",
                    "block": "oak_log",
                    "region": {"low": [3, 2, 2], "high": [3, 3, 2]},
                }
            ],
            "requirements": [
                {"name": "east lane", "type": "path", "width": 3, "points": [[2, 2, 3], [5, 2, 3]]}
            ],
        }
        content = await server.call_tool("apply_operations", args)
        dry = json.loads(content[0].text)
        assert dry["failed_checks"] == ["path east lane at [3, 2, 2]"]
        with pytest.raises(ToolError, match="east lane"):
            await server.call_tool("apply_operations", args | {"output": "bad.schem"})
        assert not (tmp_path / "bad.schem").exists()

    asyncio.run(scenario())


def test_diagonal_interpolation_is_reversible():
    points = [[0, 1, 0], [1, 1, 1], [4, 2, 4], [6, 2, 5]]
    assert list(trace(points)) == list(trace(points[::-1]))[::-1]


def test_copper_inlays_and_unknown_floor_diagnostic():
    s = bridge()
    for x, n in enumerate(
        (
            "copper_grate",
            "waxed_exposed_copper_grate",
            "waxed_exposed_cut_copper",
            "chiseled_cinnabar",
        ),
        2,
    ):
        s.blocks[1, 2, x] = s.id_for(n)
    assert run(s, [[1, 2, 2], [6, 2, 2]])["passed"]
    s.blocks[1, 2, 3] = s.id_for("waxed_exposed_chiseled_copper")
    s.blocks[1, 2, 2] = s.id_for("cut_sandstone")
    assert run(s, [[1, 2, 2], [6, 2, 2]])["passed"]
    s.blocks[1, 2, 2] = s.id_for("mod:grate")
    assert run(s, [[1, 2, 2], [6, 2, 2]])["reasons"] == {"unknown_floor": 1}
