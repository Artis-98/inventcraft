"""Profile repair and trial edits over default stdio."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


async def exercise(session, cfg):
    async def call(tool, **args):
        r = await session.call_tool(tool, args)
        assert not r.is_error, str(r.content)[:1000]
        return json.loads(r.content[-1].text)

    doc = (await call("new_document"))["doc"]
    contour = dict(op="sketch", name="Contour", plane="XY", entities=[
        dict(polyline=[[0, 0], [80, 0], [80, 50], [0, 50], [0, 0.06]], closed=False)])
    r = await session.call_tool("build", dict(doc=doc, ops=[contour]))
    assert not r.is_error, r.content
    review = await call("part_assist", doc=doc)
    assert review["features"][0]["inspect"]["feature"] == review["features"][0]["id"]
    profile = await call("part_assist", **review["features"][0]["inspect"])
    preview = await call("part_assist", **profile["issues"][0]["preview"])
    assert preview["open_ends"] == 0 and 0 < preview["max_movement_mm"] <= 0.1
    assert review == await call("part_assist", doc=doc)
    await call("part_assist", **preview["apply"])
    stale = await session.call_tool("part_assist", preview["apply"])
    assert stale.is_error and "STALE_REVISION" in str(stale.content)
    status = await call("sketch_status", doc=doc, sketch="Contour")
    assert len(status["regions"]) == 1
    body = dict(op="extrude", sketch="Contour", name="Plate", distance=6)
    r = await session.call_tool("build", dict(doc=doc, ops=[body]))
    assert not r.is_error, r.content
    result = await call("part_assist", doc=doc, action="compare", feature="Plate",
                        field="distance", values=[0, 5, 8])
    assert [t["ok"] for t in result["trials"]] == [False, True, True]
    await call("part_assist", **result["trials"][2]["apply"])
    assert (await call("part_assist", doc=doc))["geometry"]["bbox"][2] == 8


async def main():
    with tempfile.TemporaryDirectory() as cfg:
        params = StdioServerParameters(
            command=sys.executable, cwd=str(ROOT),
            args=["-m", "inventcraft.mcp", "--host", "headless"],
            env=dict(os.environ, PYTHONPATH=str(ROOT), INVENTCRAFT_CONFIG_DIR=cfg,
                     INVENTCRAFT_ALLOW_DIRS=cfg))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await exercise(session, cfg)


if __name__ == "__main__":
    asyncio.run(main())
    print("PASS part assist")
