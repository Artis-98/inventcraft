"""Design workflows over stdio with the shipped examples."""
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


def interference():
    from inventcraft.bridge.ops import _assembly_review

    check = dict(doc="d1", rebuild={"ok": True}, failed=[], redundant=[],
                 dof=2, free={"wheel": 2}, ok=False)
    for partial in ({"complete": False, "next_start": 3},
                    {"complete": True, "failed": [["a", "b"]]}):
        passed, findings = [], []
        details = _assembly_review(dict(check, interference=partial),
                                   findings, passed)
        assert findings and "no clashes" not in passed
        assert details["free"]["wheel"] == 2
        if not partial["complete"]:
            assert details["resume"] == {"doc": "d1", "start": 3}


async def exercise(session, cfg):
    async def call(tool, **args):
        r = await session.call_tool(tool, args)
        assert not r.is_error, str(r.content)[:1000]
        return json.loads(r.content[-1].text)

    status = await call("status", capabilities=True)
    assert status["groups"]["drawing"]["enabled"]
    assert "drawing_layout" in status["groups"]["drawing"]["tools"]
    part = str(ROOT / "examples/weld-cart/Caster Plate.icpart")
    plan = await call("drawing_package", source=part, dry_run=True)
    assert plan["models"][0]["quantity"] == 1
    target = Path(cfg) / "drawing-set"
    published = await call("drawing_package", source=part, folder=str(target), formats=["pdf"])
    assert published["counts"] == {"generated": 1}, published
    assert (target / "manifest.json").is_file()
    tray = str(ROOT / "examples/weld-cart/Top Tray.icpart")
    assert "manufacturing_preflight" in status["groups"]["drawing"]["tools"]
    options = dict(source=tray, limits={"radius": 100}, equipment={"brake_length": 3000})
    checked = await session.call_tool("manufacturing_preflight", dict(options, preview=True))
    assert not checked.is_error, str(checked.content)[:500]
    assert checked.content[0].type == "image"
    token = json.loads(checked.content[-1].text)["expected_review"]
    review = await call("drawing_package", folder=str(Path(cfg) / "shop"), **options,
                        manufacturing=True, expected_review=token, formats=[])
    assert review["review_id"] == token
    assert review["models"][0]["clearances"]["violation_counts"]["radius"] > 0
    assert review["review_items"] and "Bends.csv" in review["tables"]
    refused = await session.call_tool("drawing_package", {"source": part, "folder": str(target)})
    assert refused.is_error
    assert "drawing_package" in status["groups"]["drawing"]["tools"]
    doc = (await call("open_document", path=part))["doc"]
    multiple = await session.call_tool("render_views", dict(
        doc=doc, views=["front", "right", "iso"], lighting="soft", width=300, height=240))
    assert not multiple.is_error, str(multiple.content)[:200]
    assert sum(c.type == "image" for c in multiple.content) == 3
    assert (await session.call_tool("viewport_control", dict(doc=doc))).is_error
    assert "sketch_checks" in (await call("self_check", doc=doc))["details"]
    result = await session.call_tool("find_geometry", {
        "doc": doc, "previews": True, "where": {"limit": 2}})
    assert not result.is_error, str(result.content)[:600]
    assert len([b for b in result.content if b.type == "image"]) == 2
    data = json.loads(result.content[-1].text)
    assert [i["number"] for i in data["items"]] == [1, 2]
    page = data["paging"]["items"]
    assert page["total"] == data["found"] and page["next_offset"] == 2
    await call("measure", doc=doc, a=data["items"][0]["ref"])
    last = await call("find_geometry", doc=doc, offset=page["total"] - 1)
    assert last["paging"]["items"]["next_offset"] is None
    assert len(last["items"]) == 1

    invalid = await session.call_tool("drawing_layout", {
        "source": doc, "layout": "invalid"})
    assert invalid.is_error
    assert len((await call("status"))["documents"]) == len(status["documents"]) + 1
    plan = (await call("inspect", doc=doc, analysis={
        "kind": "view_plan", "limit": 1}))["analysis"]
    assert len(plan["bores"]) == plan["next_offset"] == 1
    assert plan["ranking"][0]["end_on"] >= 2
    part_sheet = await call("drawing_layout", source=doc, isometric=True)
    print("Part", part_sheet["checks"], flush=True)
    assert part_sheet["views"][0]["looks"] == plan["front"]
    assert part_sheet["checks"]["ok"]
    assert not part_sheet["saved"] and len(part_sheet["views"]) == 4
    assert part_sheet["checks"]["details"]["sheets"][0]["annotations"] >= 3
    preview = await session.call_tool("drawing_render", {"doc": part_sheet["doc"]})
    assert any(b.type == "image" for b in preview.content)
    ansi = await session.call_tool("drawing_layout", {
        "source": doc, "standard": "ANSI", "annotate": False,
        "front": "front", "preview": True})
    assert not ansi.is_error and ansi.content[0].type == "image"
    sheet = json.loads(ansi.content[-1].text)
    assert sheet["checks"]["details"]["sheets"][0]["annotations"] == 0
    assert [v["looks"] for v in sheet["views"]] == ["front", "right", "bottom"]
    partial = await session.call_tool("drawing_layout", {
        "source": doc, "scale": "not-a-scale"})
    assert partial.is_error
    recovery = json.loads(partial.content[0].text)
    assert recovery["failed"] == "drawing_base_view" and not recovery["saved"]
    await call("model_tree", doc=recovery["doc"])
    house = str(ROOT / "examples/tiny-brick-house/Tiny Brick House.icasm")
    assembly = (await call("open_document", path=house))["doc"]
    report = await call("assembly_check", doc=assembly, interference=False,
                        reviews=["play", "fasteners", "play"])
    assert set(report["reviews"]) == {"play", "fasteners"}
    assert all("faults" in row for row in report["reviews"].values())
    bad = await session.call_tool("assembly_check", {
        "doc": assembly, "reviews": ["unknown"]})
    assert bad.is_error
    house_sheet = await call("drawing_layout", source=house, layout="assembly")
    print("Assembly", house_sheet["checks"], flush=True)
    sheet = house_sheet["checks"]["details"]["sheets"][0]
    assert sheet["views"] == sheet["parts_lists"] == 1
    assert sheet["annotations"] > 0
    empty = await call("drawing_create", source=doc)
    review = await call("self_check", doc=empty["doc"])
    assert not review["ok"] and "No views" in review["findings"][0]


async def main():
    with tempfile.TemporaryDirectory() as cfg:
        params = StdioServerParameters(
            command=sys.executable, cwd=str(ROOT),
            args=["-m", "inventcraft.mcp", "--host", "headless", "--tools", "all"],
            env=dict(os.environ, PYTHONPATH=str(ROOT), INVENTCRAFT_CONFIG_DIR=cfg,
                     INVENTCRAFT_ALLOW_DIRS=cfg))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                await exercise(session, cfg)


if __name__ == "__main__":
    interference()
    asyncio.run(main())
    print("PASS design workflows")
