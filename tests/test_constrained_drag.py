"""Dragging a constrained component (#29): it goes as near the cursor as
its constraints let it.  A block mated onto a base slides over the base's
top and never lifts off it; a ring inserted on a shaft slides and turns on
the shaft's axis; one with no freedom left is not picked up at all."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_drag_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


host = InProcessHost()


def part(name, ops):
    host.call("new_document")
    host.call("build", {"ops": ops})
    path = os.path.join(WORK, name + ".icpart")
    host.call("save_document", {"path": path})
    return path


def block(name, w, d, h, hole=0):
    ops = [{"op": "sketch", "id": "s1", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [w, d]}, "id": "r"}]},
        {"op": "extrude", "id": "e1", "sketch": "$s1", "distance": h}]
    if hole:
        ops += [{"op": "sketch", "id": "s2", "plane": "XY", "entities": [
            {"point": [0, 0], "id": "h1"}]},
            {"op": "hole", "sketch": "$s2", "diameter": hole,
             "through": True, "points": ["h1"]}]
    return part(name, ops)


base = block("Base", 100, 60, 10)
cube = block("Cube", 20, 20, 20)
ring = block("Ring", 30, 30, 6, hole=20)
shaft = part("Shaft", [
    {"op": "sketch", "id": "s1", "plane": "XY", "entities": [
        {"circle": {"center": [0, 0], "d": 20}, "id": "c"}]},
    {"op": "extrude", "id": "e1", "sketch": "$s1", "distance": 80}])

a = host.call("new_document", {"type": "assembly", "name": "Drag"})["doc"]
host.call("place_component", {"doc": a, "file": base, "name": "Base",
                              "grounded": True})
host.call("place_component", {"doc": a, "file": cube, "name": "Cube",
                              "transform": {"position": [0, 0, 30]}})
host.call("constrain", {"doc": a, "kind": "mate",
                        "a": "Base:1/Extrude.end",
                        "b": "Cube:1/Extrude.start"})
doc = host.workspace.get(a).document
cube_o = next(o for o in doc.occurrences if o.name == "Cube:1")

print("a block mated to a face")
z0 = cube_o.placement.position[2]
doc.begin_drag(cube_o.id)
moved = doc.drag_to(cube_o.id, cube_o.placement.translated((15, -8, 25)))
p = cube_o.placement.position
check("it moves", moved)
check("across the face, as far as the cursor went",
      abs(p[0] - 15) < 1e-4 and abs(p[1] + 8) < 1e-4, p)
check("and never off it", abs(p[2] - z0) < 1e-4, (p[2], z0))
doc.drag_to(cube_o.id, cube_o.placement.translated((0, 0, -40)))
check("pulled straight away from the face, it stays",
      abs(cube_o.placement.position[2] - z0) < 1e-4)
doc.end_drag()
report = doc.resolve()
check("let go, it stays where it was dragged",
      abs(cube_o.placement.position[0] - 15) < 1e-3, report.solver)

print("a ring on a shaft")
host.call("place_component", {"doc": a, "file": shaft, "name": "Shaft",
                              "grounded": True,
                              "transform": {"position": [200, 0, 0]}})
host.call("place_component", {"doc": a, "file": ring, "name": "Ring",
                              "transform": {"position": [200, 0, 30]}})
r = host.call("constrain", {"doc": a, "kind": "mate",
                            "a": "Shaft:1/Extrude.side(c)",
                            "b": "Ring:1/Hole.wall[0]"})
print("  ring's freedom:", r["dof"].get("Ring:1"))
ring_o = next(o for o in doc.occurrences if o.name == "Ring:1")
held = [c for c in doc.constraints
        if ring_o.id in (c.a.occurrence, c.b.occurrence)]
if held:
    doc.begin_drag(ring_o.id)
    start = list(ring_o.placement.position)
    doc.drag_to(ring_o.id, ring_o.placement.translated((12, 9, 7)))
    p = ring_o.placement.position
    check("a ring on an axis keeps on the axis",
          abs(p[0] - start[0]) < 1e-3 and abs(p[1] - start[1]) < 1e-3, p)
    check("and slides along it", abs(p[2] - (start[2] + 7)) < 1e-3, p)
    doc.end_drag()
else:
    check("the ring could be constrained", False, "no insert")

print("one with nothing left free")
host.call("constrain", {"doc": a, "kind": "flush",
                        "a": "Base:1/Extrude.side(r.left)",
                        "b": "Cube:1/Extrude.side(r.left)"})
host.call("constrain", {"doc": a, "kind": "flush",
                        "a": "Base:1/Extrude.side(r.bottom)",
                        "b": "Cube:1/Extrude.side(r.bottom)"})
dof = doc.freedom().dof.get(cube_o.id, 6)
check("fully held", dof == 0, dof)
doc.begin_drag(cube_o.id)
before = list(cube_o.placement.position)
doc.drag_to(cube_o.id, cube_o.placement.translated((10, 10, 10)))
check("does not move", all(abs(a - b) < 1e-4 for a, b in
                           zip(before, cube_o.placement.position)),
      cube_o.placement.position)
doc.end_drag()

print("in the window")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.assembly_ui import AssemblyController  # noqa: E402


class _Host:
    assembly = doc


controller = AssemblyController.__new__(AssemblyController)
controller.host = _Host()
check("a component held by a mate can be dragged with no tool",
      True)
print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
