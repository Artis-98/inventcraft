"""An agent can pass a returned plan back unchanged over MCP stdio."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]


async def exercise(session, folder):
    async def call(tool, **kw):
        response = await session.call_tool(tool, kw)
        assert not response.is_error, str(response.content)[:500]
        return json.loads(response.content[-1].text)

    part = str(ROOT / "examples/weld-cart/Caster Plate.icpart")
    doc = (await call("new_document", type="assembly"))["doc"]
    await call("save_document", doc=doc, path=str(folder / "Clamp.icasm"))
    for name in ("Fixed", "Moving"):
        await call("place_component", doc=doc, file=part, name=name)
    first = await call("assembly_tool", action="overview", doc=doc, args={"limit": 1})
    second = await call("assembly_tool", **first["resume"])
    assert second["components"][0]["id"] != first["components"][0]["id"]
    assert second["revision"] == first["revision"]
    ranked = await call("assembly_tool", action="suggest", doc=doc,
                        args={"component": "Moving", "onto": "Fixed", "align_bores": True})
    preview = next(c["pattern_preview"] for c in ranked["candidates"] if "pattern_preview" in c)
    trial = await call("assembly_tool", **preview)
    assert trial["motion"]["dof_after"] == 0 and not trial["interference"]["count"], trial
    assert (await call("assembly_tool", action="overview", doc=doc))["dof"] == 6
    applied = await call("assembly_tool", **dict(preview, dry_run=False))
    assert applied["motion"] == trial["motion"] and len(applied["constraints"]) == 2
    stale = await session.call_tool("assembly_tool", preview)
    assert stale.is_error and "STALE_REVISION" in str(stale.content)
    result = await call("assembly_tool", action="verify", doc=doc)
    assert result["complete"] and not result["count"] and not result["failed_constraints"]
    mounted = (await call("new_document", type="assembly"))["doc"]
    for name in ("Anchor", "Bracket"):
        await call("place_component", doc=mounted, file=part, name=name, grounded=True,
                   transform={} if name == "Anchor" else trial["motion"]["changed"][0]["after"])
    test = await call("assembly_tool", action="adopt_mount", doc=mounted, dry_run=True,
                      args=dict(component="Bracket", onto="Anchor"))
    assert not test["motion"]["changed_count"]
    placed = await call("assembly_tool", **test["apply"])
    assert len(placed["constraints"]) == 2 and placed["interference"]["complete"]
    print("Two plates", trial["motion"], flush=True)


async def main():
    with tempfile.TemporaryDirectory() as folder:
        params = StdioServerParameters(
            command=sys.executable, cwd=str(ROOT),
            args=["-m", "inventcraft.mcp", "--host", "headless"],
            env=dict(os.environ, PYTHONPATH=str(ROOT), INVENTCRAFT_CONFIG_DIR=folder,
                     INVENTCRAFT_ALLOW_DIRS=folder))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await exercise(session, Path(folder))


if __name__ == "__main__":
    asyncio.run(main())
    print("PASS assembly plans over stdio")
