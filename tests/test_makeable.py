"""Can it be made?  Each process against shapes whose answer is known, the
window's list and the bridge (idea 261)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # noqa: E402
from OCP.BRepPrimAPI import (  # noqa: E402
    BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # noqa: E402
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import kernel, makeable  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def box(a, b):
    return BRepPrimAPI_MakeBox(gp_Pnt(*a), gp_Pnt(*b)).Shape()


def cyl(r, h, at, d=(0, 0, 1)):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*at), gp_Dir(*d)), r,
                                    h).Shape()


def cut(shape, *tools):
    for t in tools:
        shape = BRepAlgoAPI_Cut(shape, t).Shape()
    return shape


def kinds(report, *levels):
    return {f.kind for f in report.findings if f.level in levels}


block = box((0, 0, 0), (60, 40, 30))

print("milling")
r = makeable.check(block, "milling")
check("a block is fine", not kinds(r, "fault", "warning"), r.lines())
r = makeable.check(cut(block, box((30, -1, 10), (61, 41, 31))), "milling")
check("a step is cut square by the end of the cutter",
      not kinds(r, "fault", "warning"), r.lines())
r = makeable.check(cut(block, box((10, 10, 10), (50, 30, 31))), "milling")
corner = next((f for f in r.findings if f.kind == "corner"), None)
check("a pocket's four corners are not", corner is not None
      and corner.level == "fault" and corner.text.startswith("4 inside"),
      r.lines())
check("the four walls named, not the floor", len(corner.faces) == 4,
      corner.faces)
deep = cut(block, cyl(1, 40, (20, 20, -1)))
check("a 2 mm hole 30 deep: a long drill",
      "hole" in kinds(makeable.check(deep, "milling"), "warning"))
hollow = cut(block, box((10, 10, 10), (50, 30, 20)))
check("a closed space is reached by nothing", "access" in kinds(
    makeable.check(hollow, "milling"), "fault"))
slant = makeable.check(cut(block, cyl(3, 80, (-5, 20, 15), (1, 0, 1))),
                       "milling")
check("a slanted hole is drilled from its own side", any(
    s.startswith("(") for s in slant.data["setups"])
    and "access" not in kinds(slant, "fault"), slant.data)

print("moulding")
tray = cut(block, box((2, 2, 2), (58, 38, 31)))
r = makeable.check(tray, "moulding")
check("a tray opens along Z, its walls want draft", r.data["pull"] == "+Z"
      and "draft" in kinds(r, "warning")
      and "undercut" not in kinds(r, "fault"), r.lines())
check("its wall about 2 mm", 1.8 < r.data["wall"]["usual"] < 2.6, r.data)
r = makeable.check(cut(tray, box((-1, 15, 10), (3, 25, 20))), "moulding")
check("a window in the wall is an undercut", "undercut" in kinds(r, "fault"),
      r.lines())
check("a solid block is far too thick", "wall" in kinds(
    makeable.check(block, "moulding"), "fault"))
cone = BRepPrimAPI_MakeCone(20, 10, 30).Shape()
check("a cone leans enough", "draft" in kinds(
    makeable.check(cone, "moulding", pull="+Z"), "ok"))

print("cutting")
plate = cut(box((0, 0, 0), (200, 100, 6)), cyl(10, 10, (100, 50, -1)))
r = makeable.check(plate, "laser", sheet=(3000, 1500))
check("a plate with a hole", not kinds(r, "fault", "warning")
      and r.data["thickness"] == 6.0, r.lines())
tight = cut(plate, cyl(2, 10, (20, 20, -1)), box((113, 40, -1),
                                                 (150, 60, 7)))
r = makeable.check(tight, "laser", sheet=(3000, 1500))
check("a small hole and a thin strip", {"hole", "web"} <= kinds(r, "warning"),
      r.lines())
check("a countersink is a second job", "through" in kinds(makeable.check(
    cut(plate, cyl(8, 10, (40, 60, 3))), "laser"), "warning"))
check("too big for the sheet", "size" in kinds(makeable.check(
    plate, "plasma", sheet=(150, 90)), "fault"))
check("a block is not a sheet", "sheet" in kinds(makeable.check(
    block, "laser"), "fault"))

print("a part with many faces, in good time")
grid = plate
for x in range(8, 200, 16):
    for y in range(8, 100, 14):
        grid = cut(grid, cyl(3, 10, (x, y, -1)))
start = time.perf_counter()
makeable.check(grid, "milling")
makeable.check(grid, "moulding")
took = time.perf_counter() - start
check("%d faces, both checks in %.1f s" % (len(kernel.faces(grid)), took),
      took < 15)

print("the window")
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="40", b="30",
                                          c="20"))
win.rebuild()
dialog = win.inspect6.make()
check("opens on milling for a solid", dialog.process.currentData()
      == "milling" and dialog.list.count() > 0)
dialog.process.setCurrentIndex(dialog.process.findData("moulding"))
draft = next(dialog.list.item(i) for i in range(dialog.list.count())
             if "draft" in dialog.list.item(i).text())
dialog.show_finding(draft)
check("a finding is lit up on the part", bool(dialog._drawn))
if os.environ.get("IC_SHOT"):
    win.viewport.grab_image(os.environ["IC_SHOT"])
    dialog.grab().save(os.environ["IC_SHOT"] + ".dialog.png")
dialog.close()
check("and put out when the window closes", not dialog._drawn)

print("the bridge")
ws = Workspace()
O = ops.OPS
h = O["new_document"](ws, type="part")["doc"]
O["build"](ws, doc=h, ops=[
    {"op": "primitive", "kind": "box", "a": 40, "b": 30, "c": 20}])
got = O["inspect"](ws, doc=h, analysis={"kind": "make",
                                        "process": "moulding"})["analysis"]
check("a verdict and faces to act on", got["verdict"].startswith("Not by")
      and any(f.get("faces", [""])[0].startswith("@F")
              for f in got["findings"] if f.get("faces")), got)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
