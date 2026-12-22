"""Manufacturing checks on real contours, a saved part and a relocated package."""
import csv
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from inventcraft.bridge.host import InProcessHost
from inventcraft.bridge.errors import BridgeError
from inventcraft.core.drawing import DrawingDocument


def exercise(root):
    host = InProcessHost()

    def call(method, **args):
        return host.call(method, args)

    call("new_document")
    call("sheet_rules", thickness=1.5, bend_radius=2, k_factor=.42)
    build = call("build", ops=[
        dict(op="sketch", name="Blank", plane="XY", entities=[
            dict(rect=dict(center=[0, 0], size=[100, 80])),
            dict(circle=dict(center=[0, 0], d=6)),
            dict(circle=dict(center=[7, 0], d=6)),
            dict(slot=dict(center=[0, 26], length=40, width=4))]),
        dict(op="sheet_face", sketch="Blank", name="Face"),
        dict(op="flange", name="Sides", height=25,
             edges={"edges": {"at": "+z", "kind": "line", "along": "x", "min_length": 90}})])
    assert build["ok"], build
    report = call("sheet_check")
    from unittest.mock import patch
    from inventcraft.core.sheetrules import Shop
    with patch("inventcraft.core.sheetrules.load_shop", return_value=Shop(table_x=10, table_y=10)):
        shop = call("sheet_check")["shop"]
        assert shop["checked"] and any(f["level"] == "fault" and "table" in f["message"]
                                       for f in shop["findings"])
    gaps = report["clearances"]
    assert gaps and gaps["cutouts"] == 3, report
    assert gaps["closest"]["web"]["measured_mm"] == 1
    assert gaps["closest"]["bend"]["measured_mm"] == 8.5, gaps
    assert gaps["violation_counts"] == dict(web=1, edge=0, bend=0, radius=0)
    changed = call("sheet_check", limits=dict(web=1, bend=9, radius=3))
    assert changed["revision"] == report["revision"]
    assert changed["clearances"]["violation_counts"] == dict(web=0, edge=0, bend=1, radius=2)
    for invalid in ({"web": -1}, {"edge": True}, {"other": 1}, {"bend": float("inf")}):
        try:
            call("sheet_check", limits=invalid)
        except BridgeError as exc:
            assert exc.kind == "BAD_VALUE"
        else:
            raise AssertionError(invalid)
    part = root / "Tray.icpart"
    call("save_document", path=str(part))
    out = root / "review"
    args = dict(source=str(part), folder=str(out), manufacturing=True, formats=[], flat=False)
    plan = call("drawing_package", dry_run=True, **args)
    assert plan["models"][0]["draw"] and not out.exists()
    result = call("drawing_package", **args)
    row = result["models"][0]
    assert row["status"] == "review", row
    assert row["shop"] == report["shop"]
    assert result["clearance_violations"]["web"] == 1
    assert row["step_solids"] == row["solids"] == 1
    assert row["flat_pattern"]["holes"] == 3
    assert all((out / f).is_file() for f in row["files"] + result["tables"])
    with (out / "Bends.csv").open(encoding="utf-8-sig") as f:
        assert len(list(csv.DictReader(f))) == 2
    assert "web 1" in (out / "Review.csv").read_text(encoding="utf-8-sig")
    moved = out.rename(root / "moved")
    from inventcraft.core.assembly import AssemblyDocument
    from inventcraft.bridge.drawing_package import generate
    sub = root / "modules"
    sub.mkdir()
    module = AssemblyDocument()
    module.place(str(part))
    module.save(str(sub / "module.icasm"))
    pair = AssemblyDocument()
    for _ in range(2):
        pair.place(str(sub / "module.icasm"))
    path = pair.save(str(root / "pair.icasm"))
    package = root / "pair"
    cancelled = generate(path, str(package), manufacturing=True, include_parts=False,
                         progress=lambda *args: False)
    assert cancelled["counts"] == {"cancelled": 2}
    assert cancelled["models"][1]["quantity"] == 2
    assert (package / "Models/modules/module.icasm").is_file()
    # a machined part is drawn too, a bought or a standard one only listed
    call("new_document")
    assert call("build", ops=[
        dict(op="sketch", name="Block sketch", entities=[
            dict(rect=dict(center=[0, 0], size=[60, 40])),
            dict(circle=dict(center=[10, 0], d=9))]),
        dict(op="extrude", sketch="Block sketch", distance=20,
             name="Block")])["ok"]
    block = root / "Block.icpart"
    call("save_document", path=str(block))
    step = root / "vendor.step"
    call("export", path=str(step))
    call("new_document")
    assert call("build", ops=[dict(op="import", path=str(step))])["ok"]
    bought = root / "Bought.icpart"
    call("save_document", path=str(bought))
    from inventcraft.bridge.drawing_package import made_how
    assert [made_how(p) for p in (part, block, bought)] == [
        "sheet", "machined", "bought"], [
        made_how(p) for p in (part, block, bought)]
    machine = AssemblyDocument()
    for each in (block, bought, part):
        machine.place(str(each))
    path = machine.save(str(root / "machine.icasm"))
    shop = generate(path, str(root / "machine"), manufacturing=True,
                    formats=["pdf"])
    rows = {Path(m["native"]).stem: m for m in shop["models"]}
    assert rows["Block"]["draw"] and any(
        f.endswith("Block.pdf") for f in rows["Block"]["files"]), rows
    assert rows["Block"]["step_valid"] and not rows["Block"]["sheet_metal"]
    assert rows["Bought"]["status"] == "listed" and not rows["Bought"]["files"]
    part.unlink()
    assert not DrawingDocument.load(str(next(moved.glob("*.icdraw")))).broken_links()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("PASS manufacturing review")
