"""Exercise paging, machine comparisons and transactional file output on real models."""
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from inventcraft.bridge.drawing_package import generate
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.host import InProcessHost
from inventcraft.bridge.preflight import review
from inventcraft.core.assembly import AssemblyDocument
from inventcraft.core.drawing import DrawingDocument
from inventcraft.core import sheetrules


def rejected(kind, fn, **kw):
    try:
        fn(**kw)
    except BridgeError as exc:
        assert exc.kind == kind, exc
    else:
        raise AssertionError(kind)


def exercise(root):
    host = InProcessHost()
    host.call("new_document")
    host.call("sheet_rules", dict(thickness=1.5, bend_radius=2, k_factor=.42))
    cuts = [dict(circle=dict(center=[x, y], d=3))
            for x in range(-15, 16, 10) for y in range(-15, 16, 10)]
    assert host.call("build", dict(ops=[
        dict(op="sketch", name="Blank", plane="XY", entities=[
            dict(rect=dict(center=[0, 0], size=[100, 80])), *cuts]),
        dict(op="sheet_face", sketch="Blank", name="Face")]))["ok"]
    plate = root / "Grille.icpart"
    host.call("save_document", dict(path=str(plate)))
    pair = AssemblyDocument()
    for _ in range(2):
        pair.place(str(plate))
    asm = pair.save(str(root / "pair.icasm"))
    args = dict(source=asm, limits={"web": 50}, equipment={"table_x": 200, "table_y": 150})
    before = set(root.iterdir())
    with patch.object(sheetrules, "load_shop", return_value=sheetrules.Shop(table_x=10, table_y=10)), \
            patch.object(sheetrules, "save_shop", side_effect=AssertionError):
        first = review(**args, count=100)
        assert first["counts"] == {"web": 120}, first["summary"]
        assert first["next_start"] == 100
        assert first["totals"]["cutouts"] == 32
        assert first["maxima"]["blank_long"]["model"] == plate.name
        assert first["models"][1]["quantity"] == 2
        assert "table" in str(first["models"][1]["configured_findings"])
        token = first["expected_review"]
        last = review(**args, expected_review=token, start=100, kind="web",
                      model=plate.name, preview=True)
        assert last["next_start"] is None and last["preview_index"] == 100
        assert last["png_base64"].startswith("iVBOR")
        pairs = {(f["cut"], f["other_cut"]) for f in first["findings"] + last["findings"]}
        assert len(pairs) == 120
        assert set(root.iterdir()) == before
    for changes in (dict(start=-1), dict(count=101), dict(limits={"typo": 0}),
                    dict(equipment={"table_x": 0}), dict(equipment={"notes": 1})):
        rejected("BAD_VALUE", review, source=asm, **changes)
    rejected("PATH_NOT_ALLOWED", review, source=asm, allowed_dirs=[root / "other"])
    token = review(**args)["expected_review"]
    plate.write_bytes(plate.read_bytes() + b" ")
    rejected("STALE_REVISION", review, expected_review=token, **args)

    tray = str(ROOT / "examples/weld-cart/Top Tray.icpart")
    out = root / "package"
    args = dict(source=tray, manufacturing=True, folder=str(out), formats=[],
                expected_review=review(tray)["expected_review"])
    rejected("STALE_REVISION", generate, **args, limits={"web": 3})
    rejected("CANCELLED", generate, **args, progress=lambda *_: False)
    with patch("inventcraft.bridge.drawing_package.publish", side_effect=ValueError("test")):
        rejected("BUILD_FAILED", generate, **args)
    assert not out.exists() and not list(root.glob(".ic-review-*"))
    result = generate(**args)
    assert result["folder"] == str(out)
    assert ".ic-review-" not in (out / "manifest.json").read_text()
    assert not DrawingDocument.load(str(next(out.glob("*.icdraw")))).broken_links()
    rejected("WOULD_OVERWRITE", generate, **args)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        exercise(Path(tmp))
    print("PASS saved project preflight")
