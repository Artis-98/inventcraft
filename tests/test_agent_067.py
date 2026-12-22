"""What agents were still missing before 0.6.5: pulling a face, what holds
a face that was picked, section views kept in the file, a plan over every
printer, and the kit for a model site."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops, selection                    # noqa: E402
from inventcraft.bridge.errors import BridgeError                # noqa: E402
from inventcraft.bridge.workspace import Workspace               # noqa: E402
from inventcraft.core import kernel                              # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def refused(name, kind, ws, op, args):
    try:
        out = ops.call(ws, op, args)
        # a build says which op failed, and why, instead of raising
        check(name, op == "build" and not out.get("ok", True)
              and kind in str(out), out)
    except BridgeError as exc:
        check(name, exc.kind == kind and exc.hints, (exc.kind, exc.message))


def box(ws, distance="20"):
    ops.call(ws, "new_document", {})
    ops.call(ws, "build", {"ops": [
        {"op": "parameter", "name": "h", "value": 20},
        {"op": "sketch", "id": "s", "entities": [
            {"rect": {"size": [60, 40]}}]},
        {"op": "extrude", "id": "e", "name": "Block", "sketch": "$s",
         "distance": distance}]})
    return ws.get("")


def size(ws):
    return ops.call(ws, "inspect", {})["bbox"]


def test_pull():
    print("press pull")
    ws = Workspace()
    entry = box(ws)
    out = ops.call(ws, "build", {"ops": [
        {"op": "press_pull", "face": "Block.end", "by": 5}]})
    check("the distance changed, no step added",
          str(entry.document.features[-1].distance) == "25"
          and entry.document.features[-1].name == "Block", out)
    check("the part is 25 high", 25 in [round(v, 3) for v in size(ws)],
          size(ws))
    check("the answer says what changed", "Distance of Block, 20 to 25"
          in str(out), out)
    ops.call(ws, "build", {"ops": [
        {"op": "press_pull", "face": "Block.end", "to": 12}]})
    check("to a value", 12 in [round(v, 3) for v in size(ws)], size(ws))
    ops.call(ws, "build", {"ops": [
        {"op": "press_pull", "face": "Block.end", "by": "h/4"}]})
    check("by an expression", 17 in [round(v, 3) for v in size(ws)],
          size(ws))
    refused("by and to", "BAD_OP", ws, "build", {"ops": [
        {"op": "press_pull", "face": "Block.end", "to": 12, "by": 1}]})
    refused("an edge", "BAD_REF", ws, "build", {"ops": [
        {"op": "press_pull", "by": 1, "face": selection.describe_picks(
            entry, kernel.edges(entry.document.shape)[:1])
            ["edges"][0]["handle"]}]})

    ws2 = Workspace()
    held = box(ws2, "h")
    ops.call(ws2, "build", {"ops": [
        {"op": "press_pull", "face": "Block.end", "by": 5}]})
    check("an equation is kept", "h" in str(
        held.document.features[-1].distance), held.document.features[-1])

    path = os.path.join(tempfile.mkdtemp(), "b.step")
    ops.call(ws, "export", {"path": path})
    ws3 = Workspace()
    ops.call(ws3, "new_document", {})
    ops.call(ws3, "build", {"ops": [{"op": "import", "path": path}]})
    dumb = ws3.get("")
    top = max(kernel.faces(dumb.document.shape),
              key=lambda f: kernel.shape_centre(f)[2])
    pick = selection.describe_picks(dumb, [top])["faces"][0]
    check("nothing drives a STEP face", "driven_by" not in pick, pick)
    out = ops.call(ws3, "build", {"ops": [
        {"op": "press_pull", "face": pick["ref"], "by": 3}]})
    check("a STEP face is pushed", 20 in [round(v, 3) for v in size(ws3)]
          and dumb.document.features[-1].type_name == "direct",
          (size(ws3), out))
    refused("to, with nothing to set", "BAD_VALUE", ws3, "build", {"ops": [
        {"op": "press_pull", "face": selection.describe_picks(dumb, [min(
            kernel.faces(dumb.document.shape),
            key=lambda f: kernel.shape_centre(f)[2])])["faces"][0]["ref"],
         "to": 3}]})


def test_driver():
    print("what holds a picked face")
    ws = Workspace()
    entry = box(ws)
    top = max(kernel.faces(entry.document.shape),
              key=lambda f: kernel.shape_centre(f)[2])
    got = selection.describe_picks(entry, [top])["faces"][0]
    check("the size and its value", got.get("driven_by")
          == "Distance of Block = 20", got)


def test_sections():
    print("section views kept in the file")
    ws = Workspace()
    entry = box(ws)
    rev = entry.revision
    out = ops.call(ws, "properties", {"section_views": {
        "Middle": "XZ", "Off": {"plane": "YZ", "offset": 10}}})
    check("kept", out.get("section_views") == ["Middle", "Off"]
          and entry.revision > rev and entry.document.modified, out)
    for name, plain in (("Middle", "XZ"),
                        ("Off", {"plane": "YZ", "offset": 10})):
        a = ops.call(ws, "render_view", {"style": "shaded", "section": name})
        b = ops.call(ws, "render_view", {"style": "shaded",
                                         "section": plain})
        check("%s cuts as the plane does" % name,
              a["png_base64"] == b["png_base64"])
    path = os.path.join(tempfile.mkdtemp(), "b.icpart")
    ops.call(ws, "save_document", {"path": path})
    ws2 = Workspace()
    ops.call(ws2, "open_document", {"path": path})
    check("still there in the file", list(
        ws2.get("").document.section_views) == ["Middle", "Off"])
    out = ops.call(ws, "properties", {"section_views": {"Off": None}})
    check("let go", out["section_views"] == ["Middle"], out)
    entry.document.undo()
    check("and back with undo", "Off" in entry.document.section_views)
    refused("a name that is not there", "BAD_REF", ws, "properties",
            {"section_views": {"Nope": None}})
    refused("not a plane", "BAD_VALUE", ws, "properties",
            {"section_views": {"X": {"plane": "XZ", "of": 3}}})
    refused("an old revision", "STALE_REVISION", ws, "properties",
            {"section_views": {"X": "XZ"}, "expected_revision": rev})


def test_shop():
    print("printers and the kit for a site")
    folder = tempfile.mkdtemp()
    ws = Workspace()
    box(ws)
    ops.call(ws, "save_document", {"path": os.path.join(folder,
                                                        "Block.icpart")})
    got = ops.call(ws, "inspect", {"printer": "Bambu A1, Kobra 3 Max"})
    check("a part on the best printer", len(got["print"]["printers"]) == 2
          and sum(sum(p["copies"].values()) for p in
                  got["print"]["printers"]) == 1, got["print"])
    ops.call(ws, "new_document", {"type": "assembly"})
    doc = ws.active
    for x in (0, 100, 200):
        ops.call(ws, "place_component", {
            "doc": doc, "file": os.path.join(folder, "Block.icpart"),
            "transform": {"position": [x, 0, 0]}})
    got = ops.call(ws, "inspect", {"doc": doc, "printer": "all"})["print"]
    check("three copies over the printers", sum(sum(p["copies"].values())
          for p in got["printers"]) == 3 and got["done_in_minutes"] > 0, got)
    refused("a printer nobody has", "BAD_PRINT", ws, "inspect",
            {"doc": doc, "printer": "Bambu A1, Nope"})
    out = ops.call(ws, "export", {
        "doc": doc, "path": folder, "about": "Three blocks.",
        "publish": {"name": "Blocks", "tags": ["test"]}})
    check("one file, three to print", len(out["models"]) == 1
          and "x3" in out["models"][0] and "3 x Block" in out["text"], out)
    check("four pictures", len(out["pictures"]) == 4 and all(
        os.path.getsize(p) > 5000 for p in out["pictures"]), out["pictures"])
    refused("not over the last one", "WOULD_OVERWRITE", ws, "export",
            {"doc": doc, "path": folder, "publish": {"name": "Blocks"}})
    refused("a word it does not know", "BAD_VALUE", ws, "export",
            {"doc": doc, "path": folder, "publish": {"license": "CC"}})


if __name__ == "__main__":
    for test in (test_pull, test_driver, test_sections, test_shop):
        test()
    print("\n%d failed" % len(FAILS) if FAILS else "\nall passed")
    sys.exit(1 if FAILS else 0)
