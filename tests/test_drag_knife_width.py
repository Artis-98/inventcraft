"""A drag knife cuts on the line: picked after a cutter, it does not keep
the cutter's diameter and cut every part too big."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.cam import CamDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    HoleFeature, PrimitiveFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


folder = tempfile.mkdtemp()
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="80", b="50", c="1"))
part.rebuild()
f = SketchFeature()
f.sketch = Sketch(STANDARD_PLANES["XY"], "S")
f.sketch.add_circle((20, 20), 2.0)
part.add_feature(f)
part.add_feature(HoleFeature(sketch_id=f.id, diameter="4"))
part.rebuild()
path = part.save(os.path.join(folder, "gasket"))


def sheet(process, first="Spindle, 6 mm cutter, light passes"):
    cam = CamDocument()
    cam.path = os.path.join(folder, "nest.iccam")
    cam.sheet_width, cam.sheet_height = "600", "400"
    cam.sheet_thickness = "1"
    for _ in range(2):
        cam.add_part(path)
    assert cam.apply_process(first)
    assert cam.apply_process(process)
    cam.rebuild()
    cam.auto_arrange()
    cam.rebuild()
    return cam


def sizes(cam):
    return sorted(round(b[3] - b[0], 2) for b in (
        kernel.bounding_box(c.wire) for c in cam.last_report.toolpath.passes
        if c.wire is not None))


cam = sheet("Drag knife")
check("the knife has no width", float(cam.tool_diameter) == 0,
      cam.tool_diameter)
check("cut as big as they are, holes too", sizes(cam) == [4, 4, 80, 80],
      sizes(cam))
check("nothing wrong with it", not cam.last_report.toolpath.errors,
      cam.last_report.toolpath.errors)
boxes = sorted(kernel.bounding_box(c.wire)[0::3]
               for c in cam.last_report.toolpath.passes
               if c.wire is not None and c.outer)
check("the parts apart", boxes[1][0] - boxes[0][1] > 1.9, boxes)
out = cam.export_gcode(os.path.join(folder, "nest.nc"))
check("and written", os.path.getsize(out) > 100)
cam.save(cam.path)
again = CamDocument.load(cam.path)
check("kept in the file", float(again.tool_diameter) == 0
      and again.process == "Drag knife")
again.tool_diameter = "6"           # as such a file was saved before
again.save(again.path)
check("an older file stays as it was saved",
      CamDocument.load(again.path).tool_diameter == "6")
cam = sheet("Plasma, 1 to 3 mm steel", "Drag knife")
check("the plasma after it has its kerf", cam.tool_diameter == "1.2"
      and sizes(cam) == [2.8, 2.8, 81.2, 81.2], sizes(cam))
sys.exit(1 if FAILS else 0)
