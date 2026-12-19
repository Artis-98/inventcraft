"""Integration checks with real B-reps and exports, no GUI or active tabs."""
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from inventcraft.bridge.host import InProcessHost
from inventcraft.bridge.drawing_package import generate, inspect_sheet
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge import drawing_ops as dr
from inventcraft.core import drawing as dwg

cart = ROOT / "examples" / "weld-cart"
plate = str(cart / "Caster Plate.icpart")
assembly = str(cart / "Welding Cart.icasm")


def rejected(kind, **kwargs):
    try:
        generate(**kwargs)
    except BridgeError as exc:
        assert exc.kind == kind, exc
    else:
        raise AssertionError(kind)


def exercise(root):
    host = InProcessHost()
    out = root / "set"
    rows = host.call("drawing_package", dict(source=assembly, folder=str(out),
                                               dry_run=True))["models"]
    assert not out.exists()
    assert [r["quantity"] for r in rows if r["source"] == plate] == [4]
    assert len({r["source"] for r in rows}) == len(rows)
    assert any("Frame0001" in r["source"] for r in rows)
    rejected("BAD_FORMAT", source=plate, folder=str(out), formats=["../x"])
    rejected("PATH_NOT_ALLOWED", source=assembly, allowed_dirs=[root], dry_run=True)
    rejected("PATH_NOT_ALLOWED", source=plate, allowed_dirs=[cart], folder=str(out))
    assert not out.exists()
    before = Path(plate).read_bytes()
    result = generate(plate, str(out), section="always", detail=True,
                      props={"ManufacturingNote": "CHECK REVISION"},
                      formats=["pdf", "dxf", "png", "pdf"])
    assert result == json.loads((out / "manifest.json").read_text())
    row = result["models"][0]
    assert row["status"] == "generated", row
    assert row["holes_on_base"] == 5 and len(row["files"]) == 4
    assert all((out / f).stat().st_size for f in row["files"])
    assert before == Path(plate).read_bytes()
    rejected("WOULD_OVERWRITE", source=plate, folder=str(out))
    doc = dwg.DrawingDocument.load(str(next(out.glob("*.icdraw"))))
    sh = doc.active()
    assert not doc.broken_links()
    assert not sh.parts_lists[0].infer_fasteners
    assert "tap drill" not in str(sh.parts_lists[0].rows)
    assert any(a.text == "CHECK REVISION" for a in sh.annotations)
    assert {v.kind for v in sh.views} >= {dwg.SECTION, dwg.DETAIL}
    lengths = [abs(a.points[0][i] - a.points[1][i]) / doc.view_scale(sh, sh.view(a.view))
               for a in sh.annotations if a.kind == dwg.LINEAR
               for i in [int(a.axis == "y")]]
    assert sorted(round(n, 2) for n in lengths) == [6, 80, 110], lengths
    ws = dr.Workspace()
    entry = ws.add(doc, "drawing")
    dr._rebuild(entry)
    section = next(v for v in sh.views if v.kind == dwg.SECTION)
    dim = dr._overall(entry, sh, section, "x", 12)
    assert abs(abs(dim.points[1][0] - dim.points[0][0]) - 6) < 0.01
    sh.annotations = []
    section.x = sh.views[0].x
    issues = inspect_sheet(entry)
    assert any("depth" in s for s in issues) and any("overlaps" in s for s in issues)
    tray = generate(str(cart / "Top Tray.icpart"), str(root / "bent"), formats=[])
    model = tray["models"][0]
    assert model["holes_on_base"] == 0 and model["flat_pattern"]["bends"], model
    assert any(f.endswith("-flat.dxf") for f in model["files"])
    partial = generate(assembly, str(root / "partial"), formats=[],
                       progress=lambda i, count, path: i <= 2)
    assert partial["cancelled"] and partial["counts"]["skipped"] == 1
    assert any("without balloons" in s for s in partial["models"][0]["findings"])


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("PASS drawing package")
