import asyncio
import io
import json

import nbtlib
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from schematic_mcp import nbt
from schematic_mcp.schem import Schematic
from schematic_mcp.server import make_server
from schematic_mcp.signs import read_side


def tag(data):
    buf = io.BytesIO()
    nbtlib.Compound(data).write(buf)
    return nbt.Tag(nbt.COMPOUND, buf.getvalue())


def tile(*lines):
    data = nbtlib.Compound(
        {"front_text": nbtlib.Compound({"messages": nbtlib.List[nbtlib.String](lines)})}
    )
    return tag(
        {"Id": nbtlib.String("minecraft:sign"), "Pos": nbtlib.IntArray([1, 1, 1]), "Data": data}
    )


def test_literal_text_both_formats_without_events_or_reencoding():
    s = tile("", "Rogue", "道場", "")
    assert read_side(s, "front") == ["", "Rogue", "道場", ""]
    assert read_side(s, "back") is None
    text = '{"text":"Petal","extra":[{"text":" Shop"}],"clickEvent":{"action":"run_command","value":"untrusted"}}'
    old = tag({"Text1": nbtlib.String(text), "Text3": nbtlib.String('"West"')})
    assert read_side(old, "front") == ["Petal Shop", "", "West", ""]
    assert read_side(old, "back") is None
    # The sign query decodes a presentation copy of Java's modified UTF-8.
    raw = b"\xc0\x80\xed\xa0\xbd\xed\xb8\x80"
    encoded = nbt.compound({b"Text1": nbt.Tag(8, len(raw).to_bytes(2, "big") + raw)})
    assert read_side(encoded, "front")[0] == "\0😀"
    assert encoded.fields()[b"Text1"].data[2:] == raw


def test_modern_compound_text_and_unreadable_messages():
    lines = nbtlib.List[nbtlib.Compound]([nbtlib.Compound({"text": nbtlib.String("North")})] * 4)
    back = tag({"back_text": nbtlib.Compound({"messages": lines})})
    assert read_side(back, "back") == ["North"] * 4
    for s in [
        tile("only one"),
        tile('{"selector":"@s"}', "", "", ""),
        tile("x" * 257, "", "", ""),
        tag({"Text1": nbtlib.Int(4)}),
        tile('"\\ud800"', "", "", ""),
    ]:
        assert read_side(s, "front") is None


def test_sign_query_and_label_guard_preserve_nbt(tmp_path):
    s = Schematic.empty((6, 4, 6), 3465, (0, 0, 0))
    s.blocks[1, 1, 1:3] = s.id_for("spruce_wall_sign[facing=south]")
    s.blocks[1, 1, 3] = s.id_for("stone")
    s.tiles[1, 1, 1] = tile("", "West", "market lane", "")
    file = tmp_path / "street.schem"
    raw = s.serialize()
    file.write_bytes(raw)
    server = make_server(tmp_path)

    async def content(tool, **args):
        data = await server.call_tool(tool, args)
        return json.loads(data[0].text)

    async def workflow():
        default = await content("query_blocks", input=file.name, block_entities_only=True)
        assert "sign_text" not in default["blocks"][0]
        r = await content("query_blocks", input=file.name, signs_only=True)
        assert r["total"] == 2
        assert r["blocks"][0]["sign_text"]["front"][1] == "West"
        assert r["blocks"][1]["sign_text"]["front"] is None
        guard = {"type": "sign", "name": "wayfinding", "xyz": [1, 1, 1], "text": "West market lane"}
        good = await content("review_build", after=file.name, requirements=[guard])
        assert good["requirements"][0]["passed"]
        args = {
            "input": file.name,
            "operations": [
                {"type": "fill", "region": {"low": [1, 1, 1], "high": [1, 1, 1]}, "block": "air"}
            ],
            "requirements": [guard],
            "remove_block_entities": True,
        }
        bad = await content("apply_operations", **args)
        assert bad["failed_checks"] == ["sign wayfinding at [1, 1, 1]"]
        with pytest.raises(ToolError, match="wayfinding"):
            await content("apply_operations", **args, output="failed.schem")
        assert not (tmp_path / "failed.schem").exists()

    asyncio.run(workflow())
    assert file.read_bytes() == raw
