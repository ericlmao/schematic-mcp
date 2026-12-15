"""Protocol checks without model credentials, Minecraft, or a network service."""

import asyncio
import base64
import json
import sys
from contextlib import asynccontextmanager

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from schematic_mcp.server import make_server


@asynccontextmanager
async def client(root):
    params = StdioServerParameters(
        command=sys.executable, args=["-m", "schematic_mcp.server", "--root", str(root)]
    )
    async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        yield session


async def call(session, name, **args):
    result = await session.call_tool(name, args)
    assert not result.isError, result.content
    return json.loads(result.content[0].text)


def test_restart(tmp_path):
    async def workflow():
        async with client(tmp_path) as session:
            tools = {tool.name: tool for tool in (await session.list_tools()).tools}
            assert tools["review_build"].annotations.readOnlyHint
            assert "keep_clear" in tools["apply_operations"].inputSchema["properties"]
            await call(
                session,
                "create_schematic",
                output="in.schem",
                size=[8, 5, 6],
                data_version=3465,
                operations=[
                    {
                        "type": "fill",
                        "block": "oak_planks",
                        "region": {"low": [0, 0, 0], "high": [7, 0, 5]},
                    }
                ],
            )
            args = {
                "input": "in.schem",
                "operations": [
                    {"type": "replace_family", "source": "oak", "target": "spruce"},
                    {"type": "overlay", "match": ["spruce_planks"], "block": "snow"},
                ],
            }
            assert (await call(session, "apply_operations", **args))["changed_blocks"] == 96
            assert (await call(session, "list_schematics"))["files"] == ["in.schem"]
            assert (
                await session.call_tool("apply_operations", dict(**args, output="in.schem"))
            ).isError
            assert (
                await session.call_tool(
                    "apply_operations",
                    {
                        "input": "in.schem",
                        "output": "failed.schem",
                        "operations": args["operations"] + [{"type": "fill", "block": "bad name"}],
                    },
                )
            ).isError
            await call(session, "apply_operations", output="out.schem", **args)
        async with client(tmp_path) as session:
            assert (await call(session, "list_schematics"))["files"] == ["in.schem", "out.schem"]
            assert (await call(session, "inspect_schematic", input="in.schem"))["counts"][
                "minecraft:oak_planks"
            ] == 48
            assert (await call(session, "validate_schematic", input="out.schem"))["valid"]
            assert (await call(session, "diff_schematics", before="in.schem", after="out.schem"))[
                "changed_blocks"
            ] == 96
            found = await call(
                session,
                "query_blocks",
                input="out.schem",
                match=["snow"],
                region={"low": [2, 0, 3], "high": [4, 2, 4]},
            )
            assert found["total"] == 6 and found["blocks"][0]["xyz"] == [2, 1, 3]
            for view in ("top", "inspection"):
                result = await session.call_tool(
                    "render_schematic", {"input": "out.schem", "view": view}
                )
                assert base64.b64decode(result.content[0].data).startswith(b"\x89PNG")

    asyncio.run(workflow())


def test_stateless_http(tmp_path):
    app = make_server(tmp_path).streamable_http_app()
    headers = {
        "accept": "application/json, text/event-stream",
        "mcp-protocol-version": "2025-06-18",
    }

    async def workflow():
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8765"
            ) as http,
        ):
            await check(http)

    async def check(http):
        for method, params in [
            ("tools/list", {}),
            ("tools/call", {"name": "list_schematics", "arguments": {}}),
        ]:
            response = await http.post(
                "/mcp",
                headers=headers,
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
            )
            assert response.status_code == 200 and "mcp-session-id" not in response.headers
            assert "result" in response.json() and not response.json()["result"].get("isError")

    asyncio.run(workflow())


def test_example_files(tmp_path):
    from pathlib import Path

    examples = Path(__file__).resolve().parents[1] / "examples"
    create = json.loads((examples / "courtyard.json").read_text())
    edit = json.loads((examples / "winter.json").read_text())

    async def workflow():
        server = make_server(tmp_path)
        await server.call_tool("create_schematic", create)
        await server.call_tool("apply_operations", edit)
        inspection = await server.call_tool(
            "review_build", json.loads((examples / "inspection.json").read_text())
        )
        assert all(q["passed"] for q in json.loads(inspection[0].text)["requirements"])
        diff = await server.call_tool(
            "diff_schematics", {"before": edit["input"], "after": edit["output"]}
        )
        assert json.loads(diff[0].text)["changed_blocks"] == 403
        report = await server.call_tool(
            "review_build", json.loads((examples / "review.json").read_text())
        )
        checks = json.loads(report[0].text)
        assert checks["clearances"][0]["count"] == 0
        assert checks["unwanted_surface"]["count"] == checks["thin_to_full"]["count"] == 0

    asyncio.run(workflow())


def test_review_and_save_guards(tmp_path):
    point = {"low": [2, 1, 2], "high": [2, 1, 2]}
    path = {"low": [1, 1, 1], "high": [3, 2, 3]}
    create = {
        "size": [5, 4, 5],
        "data_version": 3465,
        "output": "base.schem",
        "operations": [
            {"type": "fill", "block": "stone", "region": {"low": [0, 0, 0], "high": [4, 0, 4]}},
            {"type": "fill", "block": "red_carpet", "region": point},
        ],
    }
    edits = {
        "input": "base.schem",
        "operations": [
            {"type": "replace", "match": ["red_carpet"], "block": "red_wool", "air_above": True}
        ],
    }

    async def workflow():
        async with client(tmp_path) as session:
            assert (
                await session.call_tool("create_schematic", dict(**create, keep_clear=[path]))
            ).isError
            assert not (tmp_path / "base.schem").exists()
            await call(session, "create_schematic", **create)
            dry = await call(
                session, "apply_operations", **edits, reject=["thin_to_full"], keep_clear=[path]
            )
            assert len(dry["failed_checks"]) == 2
            assert dry["review"]["thin_to_full"]["examples"][0]["xyz"] == [2, 1, 2]
            for args in ({"reject": ["thin_to_full"]}, {"keep_clear": [path]}):
                blocked = await session.call_tool(
                    "apply_operations", dict(**edits, **args, output="bad.schem")
                )
                assert blocked.isError and "[2, 1, 2]" in blocked.content[0].text
                assert not (tmp_path / "bad.schem").exists()
            saved = await call(session, "apply_operations", **edits, output="intentional.schem")
            assert saved["review"]["thin_to_full"]["count"] == 1
            report = await call(
                session,
                "review_build",
                before="base.schem",
                after="intentional.schem",
                unwanted_surface=["red_wool"],
                keep_clear=[path],
            )
            assert report["thin_to_full"] == saved["review"]["thin_to_full"]
            assert report["unwanted_surface"]["count"] == report["clearances"][0]["count"] == 1
            assert not any(report["file_changes"].values())
            edits["operations"].append({"type": "fill", "block": "air", "region": point})
            final = await call(
                session,
                "apply_operations",
                **edits,
                reject=["thin_to_full"],
                keep_clear=[path],
                output="clear.schem",
            )
            assert final["failed_checks"] == []
            assert final["review"]["thin_to_full"]["count"] == 0

    asyncio.run(workflow())


def test_post_guard_catches_a_removed_support(tmp_path):
    async def workflow():
        async with client(tmp_path) as session:
            await call(
                session,
                "create_schematic",
                output="hut.schem",
                size=[4, 4, 4],
                data_version=3465,
                operations=[
                    {
                        "type": "fill",
                        "region": {"low": [1, 0, 1], "high": [2, 3, 1]},
                        "block": "spruce_planks",
                    },
                    {
                        "type": "fill",
                        "region": {"low": [1, 1, 1], "high": [1, 2, 1]},
                        "block": "bookshelf",
                    },
                ],
            )
            args = {
                "input": "hut.schem",
                "reject": ["unsupported"],
                "operations": [
                    {
                        "type": "fill",
                        "region": {"low": [1, 0, 1], "high": [1, 0, 1]},
                        "block": "air",
                    }
                ],
            }
            dry = await call(session, "apply_operations", **args)
            assert dry["failed_checks"] == ["unsupported at [1, 1, 1]"]
            assert dry["review"]["unsupported"]["count"] == 1
            result = await session.call_tool("apply_operations", dict(args, output="broken.schem"))
            assert result.isError and not (tmp_path / "broken.schem").exists()

    asyncio.run(workflow())


def test_review_pages_cover_every_match_across_chunks(tmp_path):
    from schematic_mcp.schem import Schematic

    s = Schematic.empty((256, 12, 256), 5023, (0, 0, 0))
    # Four equally sized groups spanning three of the bounded review chunks.
    for y, x in [(2, 6), (2, 9), (5, 7), (9, 8)]:
        s.blocks[y, 3, x] = s.id_for("bookshelf")
    (tmp_path / "stalls.schem").write_bytes(s.serialize())
    box = {"low": [6, 2, 3], "high": [9, 9, 3]}
    rules = [
        {"type": "coverage", "name": "Clear", "region": box, "max_count": 0},
        {"type": "pattern", "name": "Returns", "source": box, "destination": [6, 2, 5]},
        {"type": "path", "name": "Bridge", "points": [[6, 3, 9], [9, 3, 9]]},
        {"type": "sign", "name": "Sign", "xyz": [8, 9, 3], "text": "Open"},
    ]
    args = {
        "after": "stalls.schem",
        "requirements": rules,
        "keep_clear": [box],
        "deep": True,
        "unwanted_surface": ["bookshelf"],
    }
    server = make_server(tmp_path)

    async def run():
        async def page(**opts):
            data = await server.call_tool("review_build", args | opts)
            r = json.loads(data[0].text)
            return (
                [
                    r[name]
                    for name in ("unsupported", "isolated", "detached_groups", "unwanted_surface")
                ]
                + r["clearances"]
                + r["requirements"]
            )

        whole = await page()
        pages = [await page(start=n, limit=2) for n in (0, 2, 4)]
        for i, report in enumerate(whole):
            assert len(report["examples"]) == (1 if i == len(whole) - 1 else 4)
            assert report["examples"] == [row for part in pages for row in part[i]["examples"]]
            for part in pages:
                assert part[i] | {"examples": report["examples"]} == report
        assert all(not r["passed"] for r in pages[-1][-len(rules) :])

    asyncio.run(run())
