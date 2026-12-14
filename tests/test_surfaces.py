import numpy as np
import pytest

from schematic_mcp.blocks import air, air_faces
from schematic_mcp.edits import Region, Replace, apply, bounds
from schematic_mcp.review import review
from schematic_mcp.schem import Schematic


@pytest.mark.parametrize(
    "face,delta",
    [
        ("up", (0, 1, 0)),
        ("down", (0, -1, 0)),
        ("west", (-1, 0, 0)),
        ("east", (1, 0, 0)),
        ("north", (0, 0, -1)),
        ("south", (0, 0, 1)),
    ],
)
def test_real_faces_across_an_interior_crop(face, delta):
    s = Schematic.empty((5, 4, 7), 3465, (0, 0, 0))
    s.blocks[:] = s.id_for("stone")
    dx, dy, dz = delta
    s.blocks[2 + dy, 3 + dz, 1 + dx] = s.id_for("cave_air")
    box = Region(low=[1, 2, 3], high=[1, 2, 3])
    area = box.slices(s.size)
    opts = {"unwanted_surface": ["stone"], "surface_faces": [face]}
    assert review(s, area, **opts)["unwanted_surface"]["count"] == 1
    op = Replace(type="replace", match=["stone"], block="andesite", region=box, air_faces=[face])
    assert apply(s, [op], 0, [], None)["changed_blocks"] == 1
    assert review(s, area, **opts)["unwanted_surface"]["count"] == 0


def test_combined_faces_do_not_wrap_or_treat_crop_edges_as_air():
    s = Schematic.empty((4, 2, 5), 3465, (0, 0, 0))
    s.blocks[:] = s.id_for("dirt")
    s.blocks[1, 2, 3] = s.id_for("air")
    crop = bounds(None, s.size)
    result = air_faces(s.blocks, air(s.palette), crop, ["down", "east", "west"])
    assert np.argwhere(result).tolist() == [[1, 2, 2]]
    assert review(s, crop, unwanted_surface=["dirt"])["unwanted_surface"]["count"] == 20
    with pytest.raises(ValueError, match="requires unwanted_surface"):
        review(s, crop, surface_faces=["down"])
