"""A small round hole in a part on a cutting sheet took the program down.

The kernel's offset of one whole circle of a millimetre radius or less, made
smaller, does not fail: it ends the process, and all that was not saved is
gone.  Every sheet with a hole of 2 mm did it, with any kerf that fits.  So
the work is done in a second process here, and this one looks whether it
came back.
"""
import math
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:400]) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


if "--child" not in sys.argv:
    for part in ("circle", "sheet", "window"):
        done = subprocess.run([sys.executable, "-u", os.path.abspath(__file__),
                               "--child", part], capture_output=True,
                              text=True, encoding="utf-8", errors="replace",
                              timeout=200)
        print(done.stdout, flush=True)
        check("%s: the program is still there, and all of it right" % part,
              done.returncode == 0,
              "ended with %s %s" % (done.returncode, done.stderr[-300:]))
    sys.exit(1 if FAILS else 0)

from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox,                  # noqa: E402
                             BRepPrimAPI_MakeCylinder)
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,           # noqa: E402
                                BRepBuilderAPI_MakeWire)
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt                 # noqa: E402

from inventcraft.core import gcode, kernel, sheet, toolpath as tp  # noqa: E402

part = sys.argv[sys.argv.index("--child") + 1]


def around(kerf):
    """Widths on both sides of one kerf, and of two."""
    return [w * kerf for w in (0.5, 0.95, 1.0, 1.002, 1.05, 1.5, 1.9, 1.999,
                               2.0, 2.001, 2.1, 4.0)]


if part == "circle":
    print("one circle, offset by itself")
    bad, tried = [], 0
    for radius in (0.05, 0.4, 0.75, 0.999, 1.0, 1.001, 1.2, 5.0):
        for by in [radius * m for m in (0.01, 0.5, 0.6, 0.99, 1.0, 1.01,
                                        2.0)]:
            for outward in (True, False):
                tried += 1
                wire = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(
                    gp_Circ(gp_Ax2(gp_Pnt(30, 40, 0), gp_Dir(0, 0, 1)),
                            radius)).Edge()).Wire()
                got, why = tp.offset_wire(wire, by, outward)
                left = radius + (by if outward else -by)
                if left < 6e-4:       # an area that counts as none
                    if got is not None or not ("does not fit" in why
                                               or "closes up" in why):
                        bad.append((radius, by, outward, why))
                    continue
                if got is None or abs(tp._area(got) - math.pi * left ** 2) \
                        > 1e-6 * max(1.0, left ** 2):
                    bad.append((radius, by, outward, why))
    check("%d offsets, each by its radius or refused in words" % tried,
          not bad, bad)

if part == "sheet":
    for process in gcode.BUILT_IN:
        kerf = process.kerf
        widths = around(kerf) if kerf else [0.3, 1.0, 1.5, 2.0, 2.1, 6.0]
        cases = [("round", w, 0.0) for w in widths + [1.5, 2.0]]
        cases += [("slot", w, 7.0 + kerf) for w in widths]
        cases += [("slot", 1.6 * kerf + 0.5, run) for run in widths]
        body = BRepPrimAPI_MakeBox(700, 140, 3).Shape()
        want = {}
        for i, (kind, w, run) in enumerate(cases):
            x, y = 25.0 + 41.0 * (i % 16), 25.0 + 45.0 * (i // 16)
            r = w / 2.0
            tool = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(x, y, -1), gp_Dir(0, 0, 1)), r, 5).Shape()
            if kind == "slot":
                run = min(run, 30.0 - w)
                other = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(
                    x + run, y, -1), gp_Dir(0, 0, 1)), r, 5).Shape()
                tool = kernel.boolean(kernel.boolean(
                    tool, BRepPrimAPI_MakeBox(gp_Pnt(x, y - r, -1), run, w,
                                              5).Shape(), "join"),
                    other, "join")
            body = kernel.boolean(body, tool, "cut")
            left = r - kerf / 2.0
            want[i] = (kind, w, run, None if kerf and w <= kerf + 1e-3
                       else math.pi * left ** 2 + 2 * left * run,
                       (x + run / 2.0, y))
        found = sheet.detect_cut_face(body)
        flat = sheet.flatten(body, found.face, found.thickness)
        report = tp.generate([tp.Job(part_id=1, name="p", profile=flat,
                                     position=(100, 100))],
                             tp.Tool(diameter=kerf),
                             tp.Sheet(1000, 1000, 3))
        holes = [c for c in report.passes if not c.outer]
        good = sorted(tp._area(c.wire) for c in holes if c.ok)
        hoped = sorted(v[3] for v in want.values() if v[3] is not None)
        check("%s: %d holes and slots, %d cut, the others refused" % (
            process.name, len(cases), len(hoped)),
            len(holes) == len(cases) and len(good) == len(hoped) and all(
                abs(a - b) < 1e-4 * max(1.0, b)
                for a, b in zip(good, hoped))
            and all("narrower" in c.error for c in holes if not c.ok),
            (len(holes), good, hoped, [c.error for c in holes if not c.ok]))
        # a tiny round part, cut round its outside
        disc = BRepPrimAPI_MakeCylinder(0.75, 0.5).Shape()
        found = sheet.detect_cut_face(disc)
        if found.ok:
            flat = sheet.flatten(disc, found.face, found.thickness)
            cut = tp.generate([tp.Job(part_id=1, name="d", profile=flat,
                                      position=(100, 100))],
                              tp.Tool(diameter=kerf),
                              tp.Sheet(1000, 1000, 0.5)).passes[0]
            check("  and a disc of 1.5 mm, from outside", cut.ok and abs(
                tp._area(cut.wire) - math.pi * (0.75 + kerf / 2) ** 2)
                < 1e-5, cut.error)

if part == "window":
    from PySide6 import QtWidgets                                  # noqa: E402
    from inventcraft.core.document import Document                 # noqa: E402
    from inventcraft.core.features import (                        # noqa: E402
        ExtrudeFeature, HoleFeature, SketchFeature)
    from inventcraft.core.sketch import STANDARD_PLANES, Sketch    # noqa: E402
    from inventcraft.ui.main_window import MainWindow              # noqa: E402
    app = QtWidgets.QApplication(sys.argv)
    win = MainWindow()
    win.resize(1200, 800)
    win.show()
    app.processEvents()
    doc = Document()
    outline = SketchFeature()
    outline.sketch = Sketch(STANDARD_PLANES["XY"], "Outline")
    outline.sketch.add_rectangle((0, 0), (60, 40))
    doc.add_feature(outline)
    plate = ExtrudeFeature()
    plate.distance = "3"
    plate.profiles.add(outline.id, (30, 20))
    doc.add_feature(plate)
    spots = SketchFeature()
    spots.sketch = Sketch(STANDARD_PLANES["XY"], "Holes")
    spots.sketch.add_circle((20, 20), 1.0)
    doc.add_feature(spots)
    hole = HoleFeature()
    hole.sketch_id, hole.diameter, hole.through = spots.id, "2", True
    doc.add_feature(hole)
    doc.rebuild()
    path = doc.save(os.path.join(tempfile.mkdtemp(prefix="ic_small_"),
                                 "plate"))
    win.new_cam()
    app.processEvents()
    win.cam.apply_process("Plasma, 1 to 3 mm steel")
    QtWidgets.QFileDialog.getOpenFileNames = staticmethod(
        lambda *a, **k: ([path], ""))
    win.cam_ui.add_part()
    app.processEvents()
    cuts = win.cam.last_report.toolpath.cuts
    check("a plate with a 2 mm hole on a plasma sheet: two cuts",
          len(cuts) == 2 and win.cam.last_report.ok,
          win.cam.last_report.message)
    check("the hole's runs 0.4 mm from its middle", bool(cuts) and abs(
        min(tp._area(c.wire) for c in cuts) - math.pi * 0.16) < 1e-6)
    code = win.cam.export_gcode(path + ".nc")
    check("and it goes out as G-code", os.path.getsize(code) > 100)

sys.stdout.flush()
os._exit(1 if FAILS else 0)
