"""The 0.5.4 features, as an AI agent reaches them over MCP:

* create_component: a new part made in an assembly on a face (held flush
  to it) or on the assembly's own plane (grounded);
* place_component at the origin, grounded (Place Grounded at Origin);
* origin planes as constraint references, and DOF in the answers;
* drawing_image: a picture on a sheet, kept in the drawing;
* drawing_export and flat_pattern to .dwg, InventCraft's own DWG.
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtGui, QtWidgets                           # noqa: E402

from inventcraft.bridge.errors import BridgeError                     # noqa: E402
from inventcraft.bridge.host import InProcessHost                     # noqa: E402
from inventcraft.mcp import server                                    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_mcp054_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def raises(kind, fn, *args):
    try:
        fn(*args)
    except BridgeError as exc:
        return exc.kind == kind
    return False


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
host = InProcessHost()


def part(name, ops):
    host.call("new_document")
    host.call("build", {"ops": ops})
    path = os.path.join(WORK, name + ".icpart")
    host.call("save_document", {"path": path})
    return path


base = part("Base", [
    {"op": "sketch", "id": "s1", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [100, 60]}, "id": "r"}]},
    {"op": "extrude", "id": "e1", "sketch": "$s1", "distance": 10}])

print("tools")
check("create_component and drawing_image are MCP tools",
      "create_component" in server.GROUPS["assembly"]
      and "drawing_image" in server.GROUPS["drawing"])

print("an assembly")
a = host.call("new_document", {"type": "assembly", "name": "Box"})["doc"]
host.call("save_document", {"doc": a,
                            "path": os.path.join(WORK, "Box.icasm")})
r = host.call("place_component", {"doc": a, "file": base, "name": "Base",
                                  "transform": {"position": [0, 0, 0]},
                                  "grounded": True})
occ = r["occurrence"]
check("placed grounded at the origin",
      occ.get("grounded") and "grounded" in r["summary"], r["summary"])

print("create_component on a face")
lid = os.path.join(WORK, "Lid.icpart")
r = host.call("create_component", {"doc": a, "file": lid,
                                   "on": "Base:1/Extrude.end"})
check("the part file is made", os.path.isfile(lid))
check("flush to the face, not grounded",
      "flush" in r["summary"] and not r["occurrence"].get("grounded"),
      r["summary"])
check("it says what to do next", r.get("next"))
doc = host.workspace.entries[a].document
new = doc.occurrences[-1]
z = new.placement.apply_direction((0.0, 0.0, 1.0))
o = new.placement.apply_point((0.0, 0.0, 0.0))
check("its XY on the top face, facing up",
      z[2] > 0.999 and abs(o[2] - 10.0) < 1e-6, (z, o))
check("an existing file is refused", raises(
    "WOULD_OVERWRITE", host.call, "create_component",
    {"doc": a, "file": lid, "on": "XY"}))

print("create_component on an origin plane and on the assembly's")
side = os.path.join(WORK, "Side.icpart")
r = host.call("create_component", {"doc": a, "file": side,
                                   "on": "Base:1/origin.XZ"})
check("on a part's origin plane", os.path.isfile(side)
      and "flush" in r["summary"], r["summary"])
floor = os.path.join(WORK, "Floor.icpart")
r = host.call("create_component", {"doc": a, "file": floor, "on": "YZ"})
check("on the assembly's plane it is grounded",
      r["occurrence"].get("grounded"), r["summary"])
dry = os.path.join(WORK, "Dry.icpart")
host.call("create_component", {"doc": a, "file": dry, "on": "XY",
                               "dry_run": True})
check("a dry run leaves no file", not os.path.exists(dry))

print("constraints to origin planes, DOF reported")
plate = part("Plate", [
    {"op": "sketch", "id": "s1", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [40, 40]}, "id": "r"}]},
    {"op": "extrude", "id": "e1", "sketch": "$s1", "distance": 4}])
host.call("place_component", {"doc": a, "file": plate, "name": "Plate"})
r = host.call("constrain", {"doc": a, "kind": "flush",
                            "a": "Base:1/origin.XZ",
                            "b": "Plate:1/origin.XZ"})
check("an origin plane takes a constraint, and the DOF drop",
      r["dof"].get("Plate:1") is not None and r["dof"]["Plate:1"] < 6,
      r.get("dof"))

print("a drawing with a picture, as DWG")
logo = os.path.join(WORK, "logo.png")
img = QtGui.QImage(200, 100, QtGui.QImage.Format_RGB32)
img.fill(QtGui.QColor("#e08020"))
img.save(logo)
r = host.call("drawing_create", {"source": base, "size": "A3"})
dr = r["doc"]
host.call("drawing_base_view", {"doc": dr, "orientation": "front"})
r = host.call("drawing_image", {"doc": dr, "file": logo, "at": [60, 40],
                                "width": 50})
check("a picture on the sheet, its height from the picture",
      r["size"] == [50.0, 25.0] and r["at"] == [60.0, 40.0], r)
ddoc = host.workspace.entries[dr].document
check("kept in the drawing", len(ddoc.used_images()) == 1)
check("a file that is not a picture is refused", raises(
    "BAD_FILE", host.call, "drawing_image", {"doc": dr, "file": base}))
out = os.path.join(WORK, "Base.dwg")
r = host.call("drawing_export", {"doc": dr, "path": out})
data = open(out, "rb").read()
check("drawing_export writes a real DWG", data[:6] == b"AC1015", data[:6])

print("a flat pattern as DWG")
host.call("new_document")
host.call("build", {"ops": [
    {"op": "sketch", "id": "s1", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [80, 50]}, "id": "r"}]},
    {"op": "extrude", "id": "e1", "sketch": "$s1", "distance": 2}]})
host.call("sheet_rules", {"thickness": 2})
flat = os.path.join(WORK, "Flat.dwg")
try:
    host.call("flat_pattern", {"path": flat})
    check("flat_pattern writes a real DWG",
          open(flat, "rb").read()[:6] == b"AC1015")
except BridgeError as exc:
    check("flat_pattern writes a real DWG", False, exc)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
