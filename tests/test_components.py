"""Compare the run scan to an independent six-neighbor search on small scenes."""

import asyncio
import json

import numpy as np
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from schematic_mcp.components import detached
from schematic_mcp.edits import Region, bounds
from schematic_mcp.review import review
from schematic_mcp.schem import Schematic
from schematic_mcp.server import make_server


def scene(size=(12, 8, 9)):
    return Schematic.empty(size, 3465, (0, 0, 0))


def scan(s, region=None, limit=5):
    return detached(s, bounds(region, s.size), limit)


def test_water_does_not_anchor_a_platform_but_a_pier_outside_the_crop_does():
    s = scene()
    s.blocks[0] = s.id_for("stone")
    s.blocks[1:3] = s.id_for("water")
    s.blocks[3, 3:6, 3:9] = s.id_for("moss_block")
    s.blocks[4, 4, 6] = s.id_for("cherry_slab")
    area = Region(low=[6, 4, 4], high=[6, 4, 4])
    report = scan(s, area)
    assert report["count"] == 1 and report["blocks"] == 19
    assert report["examples"][0] == {
        "xyz": [6, 4, 4],
        "after": "minecraft:cherry_slab",
        "base_xyz": [3, 3, 3],
        "below_base": "minecraft:water",
        "blocks": 19,
        "low": [3, 3, 3],
        "high": [8, 4, 5],
    }
    # Cutting the scene for display must not cut the support in the review.
    s.blocks[1:3, 3, 3] = s.id_for("oak_log")
    assert not scan(s, area)["count"]


def test_slab_contact_and_groups_that_were_already_floating():
    s = scene()
    s.blocks[1:4, 4, 3:5] = s.id_for("stone")
    s.blocks[0, 4, 3:5] = s.id_for("oak_slab[type=bottom]")
    s.blocks[2, 4, 5:7] = s.id_for("oak_slab[type=top]")
    s.blocks[2, 4, 7:10] = s.id_for("oak_slab[type=bottom]")
    # Two adjoining half slabs on opposite levels do not share a face.
    r = review(s, bounds(None, s.size), before=s, deep=True, limit=1)
    assert r["changed_blocks"] == 0
    assert r["detached_groups"]["count"] == 2
    assert [p["blocks"] for p in r["detached_groups"]["examples"]] == [8]
    assert "detached_groups" not in review(s, bounds(None, s.size))
    s.blocks[0, 4, 3] = s.id_for("oak_slab[type=top]")
    assert scan(s)["blocks"] == 3
    s.blocks[2, 4, 7] = s.id_for("oak_slab[type=double]")
    assert scan(s)["count"] == 0


def test_large_bridge_crossing_internal_chunks():
    s = scene((513, 4, 512))
    s.blocks[2, 1:511, 1:512] = s.id_for("oak_planks")
    assert scan(s)["blocks"] == 510 * 511
    s.blocks[:2, 1, 1] = s.id_for("oak_log")
    assert not scan(s)["count"]


@pytest.mark.parametrize("seed", range(5))
def test_random_runs_match_flood_fill(seed):
    s = scene()
    blocks = np.random.default_rng(seed).random(s.blocks.shape) < 0.23
    s.blocks[blocks] = s.id_for("stone")
    remain = {tuple(q) for q in np.argwhere(blocks)}
    groups = []
    while remain:
        queue = [remain.pop()]
        for p in queue:
            for axis in range(3):
                for sign in [-1, 1]:
                    q = list(p)
                    q[axis] += sign
                    if tuple(q) in remain:
                        remain.remove(tuple(q))
                        queue.append(tuple(q))
        if not any(any(v in (0, m - 1) for v, m in zip(p, s.blocks.shape)) for p in queue):
            groups.append(len(queue))
    got = scan(s, limit=1000)
    assert sorted(groups, reverse=True) == [g["blocks"] for g in got["examples"]]
    assert sum(groups) == got["blocks"]


def test_save_rejection_implicitly_runs_deep_review(tmp_path):
    s = scene()
    s.blocks[0:4, 3, 4] = s.id_for("stone")
    s.blocks[4, 3, 3:6] = s.id_for("oak_planks")
    (tmp_path / "before.schem").write_bytes(s.serialize())
    server = make_server(tmp_path)

    async def guard():
        args = {
            "input": "before.schem",
            "operations": [
                {"type": "fill", "block": "air", "region": {"low": [4, 2, 3], "high": [4, 3, 3]}}
            ],
            "reject": ["detached_groups"],
        }
        content = await server.call_tool("apply_operations", args)
        r = json.loads(content[0].text)
        assert r["failed_checks"] and r["review"]["detached_groups"]["blocks"] == 3
        with pytest.raises(ToolError, match="No file saved. detached_groups"):
            await server.call_tool("apply_operations", args | {"output": "bad.schem"})
        assert not (tmp_path / "bad.schem").exists()

    asyncio.run(guard())


def test_anchor_marks_padded_island_but_not_suspended_lights():
    s = scene()
    s.blocks[2, 2:5, 3:7] = s.id_for("grass_block")
    s.blocks[5, 3, 3:5] = s.id_for("sea_lantern")
    area = bounds(None, s.size)
    assert "hint" in scan(s)
    report = review(s, area, anchors=[[5, 2, 4]])
    assert report["detached_groups"]["count"] == 1
    assert report["detached_groups"]["blocks"] == 2
    assert not detached(s, area, 3, [[5, 2, 4], [3, 5, 3]])["count"]
    for point in ([-1, 0, 1], [1, 1, 1]):
        with pytest.raises(ValueError, match="Anchor"):
            detached(s, area, 3, [point])
