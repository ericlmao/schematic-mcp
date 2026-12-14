import io

import numpy as np
import pytest
from PIL import Image

from schematic_mcp.render import render
from schematic_mcp.schem import Schematic


def side(states, view="south"):
    s = Schematic.empty((1, len(states), 1), 3465, (0, 0, 0))
    for i, k in enumerate(states):
        s.blocks[i, 0, 0] = s.id_for(k)
    pic = Image.open(io.BytesIO(render(s, np.s_[:, :, :], view, 16 + len(states) * 160)))
    return np.any(np.asarray(pic)[8:-8, 8:-8] != (27, 35, 45), axis=2)


def test_stair_orientation_in_the_opposing_elevations():
    steps = ["oak_stairs[facing=east,half=bottom]"]
    south = side(steps)
    assert not south[5, 5] and south[5, -5] and south[-5, 5]
    assert np.array_equal(south[:, ::-1], side(steps, "north"))
    assert side(steps, "west").all()
    assert np.array_equal(south[::-1], side(["oak_stairs[facing=east,half=top]"]))


def test_fence_and_vertical_panel_are_narrow_from_the_side():
    assert side(["spruce_fence"])[0].sum() == 40
    state = "oak_trapdoor[facing=east,open=true]"
    s = side([state])
    assert s[:, 0].all() and s[0, :].sum() == 30
    assert side([state], "east").all()
    assert side(["oak_trapdoor[half=bottom,open=false]"])[:, 75].sum() == 30


def test_a_pot_and_stacked_water_leave_visible_surface_gaps():
    pixels = side(["water", "water", "stone"])
    assert pixels[-169, 60] and not pixels[163, 60] and pixels[159, 60]
    pixels = side(["quartz_stairs[facing=east]", "potted_bamboo"])
    assert not pixels[130, 5] and pixels[145, 72] and not pixels[185, 72]


@pytest.mark.parametrize("size", [128, 601, 1280])
def test_inspection_sheet_has_six_nonempty_labeled_views(size):
    s = Schematic.empty((7, 5, 4), 3465, (0, 0, 0))
    s.blocks[0:4, 1:3, 1:6] = s.id_for("red_wool")
    pic = Image.open(io.BytesIO(render(s, np.s_[:, :, :], "inspection", size)))
    assert pic.size == (size, size)
    pixels = np.array(pic, dtype=int)
    for y in range(3):
        for x in range(2):
            tile = pixels[y * size // 3 : (y + 1) * size // 3, x * size // 2 : (x + 1) * size // 2]
            assert np.any(tile[:, :, 0] > tile[:, :, 1] * 1.3)
