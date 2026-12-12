import gzip
import io
import struct

import nbtlib as nbt
import numpy as np
import pytest

from schematic_mcp.edits import Fill, Region, apply
from schematic_mcp.schem import Schematic, decode, encode, normalize, shape


def fixture(version):
    # Independent writer, including a spare ID, nested NBT and sparse varints.
    fields = nbt.Compound(
        {
            "Version": nbt.Int(version),
            "DataVersion": nbt.Int(3465),
            "Width": nbt.Short(3),
            "Height": nbt.Short(2),
            "Length": nbt.Short(2),
            "Metadata": nbt.Compound(
                {"Custom": nbt.LongArray([1, -4]), "Note": nbt.String("sign")}
            ),
            "Offset": nbt.IntArray([-5, 7, 4]),
            "Entities": nbt.List[nbt.Compound](
                [
                    nbt.Compound(
                        {
                            "Id": nbt.String("minecraft:pig"),
                            "Pos": nbt.List[nbt.Double]([1.5, 0.0, 1.0]),
                        }
                    )
                ]
            ),
        }
    )
    blocks = nbt.Compound() if version == 3 else fields
    blocks["Palette"] = nbt.Compound(
        {
            "minecraft:air": nbt.Int(0),
            "minecraft:chest[facing=east]": nbt.Int(130),
            "minecraft:oak_log[axis=x]": nbt.Int(1),
        }
    )
    blocks["BlockEntities"] = nbt.List[nbt.Compound](
        [
            nbt.Compound(
                {
                    "Pos": nbt.IntArray([2, 0, 1]),
                    "Id": nbt.String("minecraft:chest"),
                    "Data": nbt.Compound({"Items": nbt.List[nbt.Compound]([])}),
                }
            )
        ]
    )
    blocks["Data" if version == 3 else "BlockData"] = nbt.ByteArray(
        [0, 1, 0, 0, 0, -126, 1, 1, 0, 0, 0, 0, 0]
    )
    if version == 3:
        fields["Blocks"] = blocks
        fields["Biomes"] = nbt.Compound(
            {
                "Palette": nbt.Compound({"minecraft:plains": nbt.Int(0)}),
                "Data": nbt.ByteArray([0] * 12),
            }
        )
        root = nbt.File({"Schematic": fields})
    else:
        fields["PaletteMax"] = nbt.Int(131)
        fields["BiomePalette"] = nbt.Compound({"minecraft:plains": nbt.Int(0)})
        fields["BiomeData"] = nbt.ByteArray([0] * 6)
        root = nbt.File(fields, root_name="Schematic")
    stream = io.BytesIO()
    root.write(stream)
    return gzip.compress(stream.getvalue())


@pytest.mark.parametrize("version", [2, 3])
def test_interop(version):
    raw = fixture(version)
    s = Schematic.read(io.BytesIO(raw))
    assert s.size == (3, 2, 2) and s.offset == (-5, 7, 4) and s.entity_count == 1
    assert s.palette[s.blocks[0, 1, 2]] == "minecraft:chest[facing=east]"
    assert s.palette[s.blocks[1, 0, 0]] == "minecraft:oak_log[axis=x]"
    apply(
        s,
        [Fill(type="fill", block="stone", region=Region(low=[0, 1, 1], high=[0, 1, 1]))],
        0,
        [],
        None,
    )

    def unpack(data):
        root = nbt.File.parse(io.BytesIO(gzip.decompress(data)))
        assert root.root_name == ("Schematic" if version == 2 else "")
        return root["Schematic"] if version == 3 else root

    before, after = unpack(raw), unpack(s.serialize())
    for tag in [
        "Metadata",
        "Entities",
        "Offset",
        "DataVersion",
        "Biomes" if version == 3 else "BiomeData",
    ]:
        assert before[tag].snbt() == after[tag].snbt()
    a, b = (doc["Blocks"] if version == 3 else doc for doc in (before, after))
    assert a["BlockEntities"].snbt() == b["BlockEntities"].snbt()
    if version == 2:
        assert b["PaletteMax"] == 4
    inv = {int(i): k for k, i in b["Palette"].items()}
    states = [inv[int(i)] for i in b["Data" if version == 3 else "BlockData"]]
    assert states[9] == "minecraft:stone" and states[5] == "minecraft:chest[facing=east]"


def test_preserve_java_string():
    # A supplementary character encoded as a pair of surrogate code units.
    modified_utf8 = b"\xed\xa0\xbd\xed\xb8\x80"
    raw = gzip.decompress(fixture(3)).replace(b"\x00\x04sign", b"\x00\x06" + modified_utf8)
    s = Schematic.read(io.BytesIO(gzip.compress(raw)))
    assert modified_utf8 in gzip.decompress(s.serialize())


def test_block_entity_safeguard():
    s = Schematic.read(io.BytesIO(fixture(3)))
    ops = [Fill(type="fill", block="air")]
    with pytest.raises(ValueError, match="block entity"):
        apply(s, ops, 0, [], None)
    s = Schematic.read(io.BytesIO(fixture(3)))
    assert apply(s, ops, 0, [], None, True)["removed_block_entities"] == 1
    assert not Schematic.read(io.BytesIO(s.serialize())).tiles


def test_varints():
    ids = np.array([0, 127, 128, 255, 16383, 16384, 65535], np.uint16)
    assert encode(ids) == bytes.fromhex("00 7f 8001 ff01 ff7f 808001 ffff03")
    ids = np.tile(ids, 100000).reshape(100, 100, 70)
    decoded = decode(encode(ids), (70, 100, 100), np.arange(65536))
    np.testing.assert_array_equal(decoded, ids)


@pytest.mark.parametrize(
    "data", [b"", b"\x80", b"\x01", b"\x00\x00", b"\xff\xff\x04", b"\x80\x80\x80\x00"]
)
def test_bad_varints(data):
    with pytest.raises(ValueError):
        decode(data, (1, 1, 1), np.array([0] + [-1] * 65535))


@pytest.mark.parametrize(
    "raw",
    [
        b"bad",
        b"\x0a\x00\x00",
        b"\x0a\x00\x00\x07\x00\x01k" + struct.pack(">i", -1),
        gzip.decompress(fixture(3))[:-1],
    ],
)
def test_bad_nbt(raw):
    with pytest.raises(ValueError):
        Schematic.read(io.BytesIO(gzip.compress(raw)))


def test_limits_and_validation():
    for size in [(0, 2, 1), (65536, 1, 1), (500, 500, 500)]:
        with pytest.raises(ValueError):
            shape(size)
    assert (
        normalize("oak_stairs[half=top,facing=west]")
        == "minecraft:oak_stairs[facing=west,half=top]"
    )
    for state in ["x[a=b,a=c]", "oak_stairs[]", "invalid state", ""]:
        with pytest.raises(ValueError):
            normalize(state)


def test_spawn_size_and_large_air_runs():
    assert shape((511, 283, 478)) == (283, 478, 511)
    ids = np.zeros((10, 200, 1001), np.uint16)
    ids.ravel()[999999:1000001] = [65535, 128]
    np.testing.assert_array_equal(decode(encode(ids), (1001, 10, 200), np.arange(65536)), ids)
