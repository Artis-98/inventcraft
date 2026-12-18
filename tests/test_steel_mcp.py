"""Exercise Steel Connections over MCP and render a six-detail sample."""
import asyncio
import base64
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
DETAILS = [("node", style) for style in (
    "web_fin", "seat_angles", "haunched", "end_plate", "reinforced", "beam_splice")]


async def sample(client, folder):
    async def call(tool, **args):
        reply = await client.call_tool(tool, args)
        assert not reply.is_error, str(reply.content)[:500]
        return json.loads(reply.content[-1].text)

    rail = str(folder/"rail")
    preview = await call("frame_railing", dry_run=True, bays=2, pickets=2)
    assert preview["counts"] == dict(posts=3, top=1, rails=2, pickets=4)
    railing = await call("frame_railing", folder=rail, bays=2, pickets=2)
    assert {k: len(v) for k, v in railing["ids"].items()} == preview["counts"]
    assert (await client.call_tool("frame_railing", {"folder": rail})).is_error
    foot = await call("frame_tool", action="connection_plan", doc=railing["doc"],
                      args=dict(builder="steel_connections.foot",
                                members=railing["ids"]["posts"][:1], values={"style": "base"}))
    assert foot["schedule"] and not foot["cuts"]
    installed = await call("frame_tool", action="fit_connection", doc=railing["doc"],
                           args=dict(builder="steel_connections.foot",
                                     members=railing["ids"]["posts"][:1], values={"style": "base"}))
    assert Path(installed["path"]).is_file()
    platform = "steel_connections.platform"
    layout = await call("plugins", action="plan", builder=platform)
    assert layout["layout"]["risers"] == 10 and layout["layout"]["treads"] == 9
    made = await call("plugins", action="run", builder=platform, folder=str(folder/"access"))
    reviewed = await call("plugins", action="command", command="steel_connections.review",
                          doc=made["doc"])
    report = json.loads(reviewed["said"][0])["reports"]["assembly"]
    assert report["rebuilt"] and not report["interference"]["count"] and not report["isolated"]
    props = await call("properties", doc=made["doc"])
    saved = json.loads(props["properties"]["InventCraftRecipe"])
    assert saved["builder"] == platform
    saved["values"]["height"] = 2000
    revised = await call("plugins", action="plan", **saved)
    assert revised["layout"]["risers"] == 12
    model = (await call("new_document", type="assembly"))["doc"]
    await call("save_document", doc=model, path=str(folder/"Connections.icasm"))
    steps = []
    for i, (family, style) in enumerate(DETAILS):
        request = dict(builder="steel_connections."+family, values={"style": style})
        plan = await call("plugins", action="plan", **request)
        target = folder/style
        assert not target.exists() and "parts" not in plan
        made = await call("plugins", action="run", folder=str(target), **request)
        assert len(made["parts"]) == plan["occurrences"]
        shift = (i % 3 - 1)*990
        centre = [shift, -.50*shift, (1-i//3)*1070]
        orientation = [0, 0, 0]
        steps.append({"place_component": {"file": made["path"], "grounded": True,
                      "transform": {"position": centre, "euler": orientation}}})
    await call("assemble", doc=model, steps=steps)
    check = await call("assembly_check", doc=model)
    assert check["ok"] and check["components"] == len(DETAILS)
    await call("save_document", doc=model)
    rendered = await client.call_tool("render_view", {
        "doc": model, "view": [0.5, 1, -0.20], "style": "shaded_edges",
        "width": 1880, "height": 1200})
    assert not rendered.is_error, str(rendered.content)[:500]
    (folder/"Connections.png").write_bytes(base64.b64decode(rendered.content[0].data))


async def main(folder):
    cfg = str(folder/"config")
    os.environ["INVENTCRAFT_CONFIG_DIR"] = cfg
    from inventcraft.core import plugins
    params = StdioServerParameters(
        command=sys.executable, cwd=str(ROOT),
        args=["-m", "inventcraft.mcp", "--host", "headless", "--tools", "+frames,+sheetmetal"],
        env=dict(os.environ, PYTHONPATH=str(ROOT), INVENTCRAFT_ALLOW_DIRS=str(folder)))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            reply = await session.call_tool("frame_railing", dict(
                folder=str(folder/"standalone"), size="30 x 30 x 2", pickets=3))
            assert not reply.is_error, str(reply.content)[:500]
            result = json.loads(reply.content[-1].text)
            assert len(result["ids"]["posts"]) == 4 and len(result["ids"]["pickets"]) == 9
            assert Path(result["path"]).is_file()
            caps = dict(doc=result["doc"], action="end_plate", args=dict(
                members=result["ids"]["top"], end="both", thickness=2.5, offset=-1,
                pattern="single", diameter=12, corner="bottom_right"))
            preview = await session.call_tool("frame_tool", dict(caps, dry_run=True))
            assert not preview.is_error, str(preview.content)[:500]
            assert len(json.loads(preview.content[-1].text)["plates"]) == 2
            placed = await session.call_tool("frame_tool", caps)
            assert not placed.is_error, str(placed.content)[:500]
            assert (await session.call_tool("frame_tool", caps)).is_error
            for plate in json.loads(placed.content[-1].text)["plates"]:
                opened = await session.call_tool("open_document", dict(path=plate["path"]))
                part = json.loads(opened.content[-1].text)["doc"]
                flat = await session.call_tool("flat_pattern", dict(doc=part))
                assert not flat.is_error, str(flat.content)[:500]
                info = json.loads(flat.content[-1].text)
                assert info["thickness"] == 2.5 and info["width"] == 28 and info["holes"] == 1, info
            frame_path = next((folder/"standalone").rglob("Frame0001.icasm"))
            opened = await session.call_tool("open_document", dict(path=str(frame_path)))
            frame_id = json.loads(opened.content[-1].text)["doc"]
            checked = await session.call_tool("assembly_check", dict(doc=frame_id))
            assert json.loads(checked.content[-1].text)["ok"], str(checked.content)[:500]
    plugins.switch("steel_connections", True)
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            await sample(session, folder)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        asyncio.run(main(Path(folder)))
    print("PASS connection catalog via stdio")
