"""The making ops an agent drives (inventcraft/bridge/make_ops.py): exploded
views, how parts are made, 3D milling; and an exploded drawing with steps
made through the drawing ops, as an assembly manual would be.

Run in this process, with no MCP, on a copy of the weld cart.
"""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import explode, fileformat  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(tempfile.mkdtemp(prefix="ic_making_"), "cart")
shutil.copytree(os.path.join(ROOT, "examples", "weld-cart"), WORK)
CART = os.path.join(WORK, "Welding Cart.icasm")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def raises(kind, fn, *a, **k):
    try:
        fn(*a, **k)
    except BridgeError as exc:
        return exc.kind == kind
    return False


host = InProcessHost()

print("exploded views")
cart = host.call("open_document", {"path": CART})["doc"]
r = host.call("exploded_views", {"doc": cart})
check("none to start with", r["exploded_views"] == [], r)
r = host.call("explode", {"doc": cart, "action": "auto",
                          "name": "Exploded"})
view = r["exploded_view"]
check("auto explode makes steps from the constraints",
      len(view["steps"]) >= 2 and len(view["moves"]) >= 10, r["summary"])
check("the frame is the base", any("Frame" in b or "Skeleton" in b
                                   for b in view["base"]), view["base"])
first = view["moves"][0]
check("a move takes what is fastened to it along",
      any(m["carried"] for m in view["moves"]), view["moves"][:3])
r = host.call("explode", {"doc": cart, "action": "slide",
                          "components": ["MIG Welder"], "direction": "+Z",
                          "distance": 150, "step": 3})
added = r["exploded_view"]["moves"][-1]
check("a slide goes in", added["step"] == 3 and added["distance"] == 150
      and added["components"] == ["MIG Welder:1"], added)
r = host.call("explode", {"doc": cart, "action": "edit_move",
                          "move": added["id"], "distance": 200,
                          "trail": False})
edited = [m for m in r["exploded_view"]["moves"]
          if m["id"] == added["id"]][0]
check("a move is changed", edited["distance"] == 200
      and edited["trail"] is False, edited)
r = host.call("explode", {"doc": cart, "action": "turn",
                          "components": ["Gas Bottle"], "direction": "+Z",
                          "angle": 45, "step": 3})
check("a turn goes in, about the parts' middle",
      r["exploded_view"]["moves"][-1]["kind"] == "turn"
      and "origin" in r["exploded_view"]["moves"][-1])
host.call("explode", {"doc": cart, "action": "title", "step": 1,
                      "title": "Shelves and plates"})
r = host.call("exploded_views", {"doc": cart})
check("a step has a title", r["exploded_views"][0]["steps"][0]["title"]
      == "Shelves and plates")
check("a bad component is refused, nothing changed",
      raises("NO_OCCURRENCE", host.call, "explode",
             {"doc": cart, "action": "slide", "components": ["Nothing"],
              "distance": 5}))
check("a bad direction is refused",
      raises("BAD_VALUE", host.call, "explode",
             {"doc": cart, "action": "slide", "components": ["MIG Welder"],
              "direction": "sideways"}))
check("a second view with the same name is refused",
      raises("BAD_NAME", host.call, "explode",
             {"doc": cart, "action": "create", "name": "Exploded"}))
host.call("explode", {"doc": cart, "action": "create", "name": "Spare"})
r = host.call("explode", {"doc": cart, "action": "delete", "view": "Spare"})
check("a view is deleted", "deleted" in r["summary"])
check("with two views gone back to one, it needs no name",
      host.call("explode", {"doc": cart, "action": "renumber"})
      ["exploded_view"]["name"] == "Exploded")
host.call("save_document", {"doc": cart})
held = fileformat.read(CART).geometry.get("exploded") or []
check("saved in the assembly", [v["name"] for v in held] == ["Exploded"],
      held)

print("an assembly manual")
dwg = host.call("drawing_create", {"source": CART,
                                   "path": os.path.join(WORK, "Manual.icdraw")}
                )["doc"] if "drawing_create" in __import__(
    "inventcraft.bridge.ops", fromlist=["OPS"]).OPS else None
if dwg is not None:
    r = host.call("drawing_base_view", {"doc": dwg, "orientation": "iso",
                                        "display": "visible",
                                        "exploded": "Exploded", "step": 1})
    check("a base view shows a step", r["view"].get("name") is not None,
          r)
    check("an exploded view that is not there is refused",
          raises("NOT_FOUND", host.call, "drawing_base_view",
                 {"doc": dwg, "exploded": "Nope"}))
    check("a step that is not there is refused",
          raises("BAD_VALUE", host.call, "drawing_base_view",
                 {"doc": dwg, "exploded": "Exploded", "step": 42}))
    png = os.path.join(WORK, "manual.png")
    host.call("drawing_export", {"doc": dwg, "path": png})
    check("the sheet exports", os.path.exists(png))
    from inventcraft.core.drawing import DrawingDocument
    from inventcraft.core import views as viewgen
    d = host.workspace.get(dwg).document if hasattr(host, "workspace") \
        else None
    if d is not None:
        lines = [l.kind for v in d.sheets[0].views if v.projection
                 for l in v.projection.lines]
        check("the step has trails and arrows",
              "trail" in lines and "arrowhead" in lines,
              sorted(set(lines)))

print("a picture manual")
pdf = os.path.join(WORK, "Cart Manual.pdf")
r = host.call("manual", {"doc": cart, "pdf": pdf})
check("a parts page and a page per step",
      r["sheets"][0] == "Parts" and "Step 1" in r["sheets"]
      and not r["errors"], r)
check("written as a drawing and a PDF", os.path.exists(r["path"])
      and os.path.exists(pdf) and os.path.getsize(pdf) > 10000)
check("not over an existing one",
      raises("WOULD_OVERWRITE", host.call, "manual", {"doc": cart}))
from inventcraft.core.drawing import DrawingDocument  # noqa: E402
book = DrawingDocument.load(r["path"])
step1 = [s for s in book.sheets if s.name == "Step 1"][0]
check("a step page has no border or title block, a step number and a box",
      step1.border == "" and step1.title_block == ""
      and any(a.text == "1" for a in step1.annotations)
      and any(getattr(a, "frame", False) for a in step1.annotations))

print("manufacturing")
r = host.call("manufacturing", {"doc": cart})
check("every part has a process",
      all(p["process"] or p["file"].startswith("Cart Skeleton")
          for p in r["parts"]), [p for p in r["parts"] if not p["process"]])
check("sheet metal is plasma with bending, a guess",
      any(p["process"] == "Plasma + bending" and p["guessed"]
          for p in r["parts"]))
r = host.call("manufacturing", {"doc": cart,
                                "set_process": {"Gas Bottle": "Bought"},
                                "set_material": {"Handle Gusset":
                                                 "Aluminium 6061"}})
gas = [p for p in r["parts"] if p["file"].startswith("Gas Bottle")][0]
gusset = [p for p in r["parts"] if p["file"].startswith("Handle Gusset")][0]
check("a process is set on the part", gas["process"] == "Bought"
      and gas["guessed"] is False, gas)
check("a material is set on the part",
      gusset["material"] == "Aluminium 6061", gusset)
check("written into the part's file",
      (fileformat.read(os.path.join(WORK, "Gas Bottle.icpart")).geometry
       .get("properties") or {}).get("Process") == "Bought")
check("an unknown material is refused",
      raises("BAD_VALUE", host.call, "manufacturing",
             {"doc": cart, "set_material": {"Caster": "Unobtainium"}}))

print("mill")
part = host.call("new_document")["doc"]
host.call("build", {"ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [40, 30]}}]},
    {"op": "extrude", "id": "e", "sketch": "$s", "distance": 12},
    {"op": "fillet", "radius": 4, "edges": {"along": "z"}}]})
nc = os.path.join(WORK, "block.nc")
r = host.call("mill", {"doc": part, "path": nc, "operations": [
    {"kind": "roughing", "tool": {"kind": "flat", "diameter": 6}},
    {"kind": "waterline", "tool": {"kind": "ball", "diameter": 3}},
    {"kind": "raster", "tool": {"kind": "ball", "diameter": 3},
     "stepover": 0.6}], "resolution": 0.25})
check("three toolpaths", len(r["toolpaths"]) == 3, r.get("summary"))
check("the G-code is written", os.path.exists(nc) and r["lines"] > 100)
check("nothing cut into the part", r["deepest_into_part_mm"] <= 0.05,
      r["deepest_into_part_mm"])
check("an existing file is not overwritten",
      raises("WOULD_OVERWRITE", host.call, "mill",
             {"doc": part, "path": nc}))
r = host.call("mill", {"doc": part, "side": "bottom", "resolution": 0.3})
check("a flipped setup", r["side"] == "bottom" and r["toolpaths"])
check("a bad side is refused",
      raises("BAD_VALUE", host.call, "mill", {"doc": part, "side": "under"}))

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
