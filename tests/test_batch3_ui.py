"""0.6.0 batch 3 in the app: the Shaft dialog's table of steps and the
Hole dialog's bearing seat, each built and checked by volume.
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.features import HoleFeature, ShaftFeature         # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=3):
    for _ in range(n):
        app.processEvents()


def volume():
    shape = win.document.shape
    return kernel.volume(shape) if shape is not None else 0.0


win = MainWindow()
win.show()
pump()
win.new_document(prompt=False)
pump()

print("the Shaft dialog")
win.new_feature(ShaftFeature)
dlg = win._active_dialog
check("it opened", dlg is not None and type(dlg).__name__ == "ShaftDialog")
dlg.table.setRowCount(0)
dlg._add_row({"d": "10", "length": "20"})
dlg._add_row({"bearing": "6001"})
dlg.chamfer.set_text("0")
dlg.preview()
pump()
want = math.pi / 4 * (10 ** 2 * 20 + 12 ** 2 * 8)
check("the steps preview", abs(volume() - want) < 1.0, (volume(), want))
dlg.commit()
pump()
shaft = [f for f in win.document.features if f.type_name == "shaft"]
win.edit_feature(shaft[0].id)
dlg = win._active_dialog
dlg.table.item(0, 5).setText("1.1 x 0.5")
dlg.table.item(0, 3).setText("1")
check("a groove and a flat typed in the table",
      dlg.sections()[0].get("groove") == ["1.1", "0.5"]
      and dlg.sections()[0].get("flat") == "1", dlg.sections())
before = volume()
dlg.preview()
pump()
dlg.commit()
pump()
check("they cut the shaft", volume() < before - 5, (before, volume()))
check("it is in the tree with its steps", len(shaft) == 1
      and shaft[0].sections[1].get("bearing") == "6001",
      [f.sections for f in shaft])

print("a bearing seat in the Hole dialog")
win.new_document(prompt=False)
pump()
win.new_primitive("box")
dlg = win._active_dialog
dlg.a.set_text("60")
dlg.b.set_text("60")
dlg.c.set_text("20")
dlg.commit()
pump()
win.start_sketch_on_plane("XY")
win.set_sketch_tool("point")
win.editor.sketch.add_point(30, 30) if hasattr(win.editor, "sketch") \
    else None
win.finish_sketch()
pump()
win.new_feature(HoleFeature)
dlg = win._active_dialog
check("the hole dialog opened", dlg is not None)
pos = dlg.kind.findData("bearing")
check("Bearing seat is a type", pos >= 0)
dlg.kind.setCurrentIndex(pos)
dlg.bearing.setCurrentIndex(dlg.bearing.findData("608"))
dlg.lead_in.set_text("0")
check("the diameter is greyed out for a seat", not dlg.diameter.isEnabled())
dlg.preview()
pump()
dlg.commit()
pump()
hole = [f for f in win.document.features if f.type_name == "hole"]
check("it stored the bearing", hole and hole[0].hole_type == "bearing"
      and hole[0].bearing == "608", [(f.hole_type, f.bearing)
                                     for f in hole])
from inventcraft.core import bearings                                    # noqa: E402
b = bearings.find("608")
want = 72000 - math.pi / 4 * (22 ** 2 * 7 + b.outer_land ** 2 * 13)
check("the seat is cut", abs(volume() - want) < 2.0, (volume(), want))

print("a shell with a thicker floor")
from inventcraft.core.features import ShellFeature                      # noqa: E402
from inventcraft.core.naming import RefSet                                # noqa: E402
win.new_document(prompt=False)
pump()
win.new_primitive("box")
dlg = win._active_dialog
for w in (dlg.a, dlg.b, dlg.c):
    w.set_text("40")
dlg.commit()
pump()
win.new_feature(ShellFeature)
dlg = win._active_dialog
check("the shell dialog has a unique faces picker",
      hasattr(dlg, "unique_picker"))
pump()
dlg.unique_picker.set_picking(True)
pump()
check("picking unique faces stops the open faces picker",
      not dlg.picker.picking and dlg.wants_selection() == "face")
shape = win.document.shape
top = [f for f in kernel.faces(shape) if kernel.shape_centre(f)[2] > 39.9]
bottom = [f for f in kernel.faces(shape) if kernel.shape_centre(f)[2] < 0.1]
dlg.feature.refs = RefSet()
dlg.feature.refs.capture_from(shape, "face", top)
dlg.feature.unique_refs = RefSet()
dlg.feature.unique_refs.capture_from(shape, "face", bottom)
dlg.thickness.set_text("2")
dlg.unique_thickness.set_text("6")
dlg.preview()
pump()
dlg.commit()
pump()
check("2 mm walls and a 6 mm floor",
      abs(volume() - (64000 - 36 * 36 * 34)) < 1.0, volume())

print("a conflict with a one-click fix")
win.new_document(prompt=False)
pump()
win.start_sketch_on_plane("XY")
pump()
sk = win.editor.sketch
lid = sk.add_line((0, 0), (30, 0))
a, b = sk.entities[lid].points
sk.add_constraint("horizontal", entities=[lid])
dim = sk.add_constraint("distance_y", points=[a, b], value=10)
win.editor.solve()
pump()
check("the sketch reads as conflicting",
      win.editor.status_state() == "conflict", sk.solve_message)
check("the Fix button shows what it will do",
      win.status_fix.isVisibleTo(win) and "driven" in
      win.status_fix.text(), win.status_fix.text())
win.status_fix.click()
pump()
check("one click and it is solved", not sk.conflicting
      and win.editor.status_state() != "conflict", sk.solve_message)
check("the dimension stayed, driven", dim in sk.constraints
      and not sk.constraints[dim].driving)
check("and the button went away", not win.status_fix.isVisibleTo(win))
win.finish_sketch()
pump()

win.document.modified = False
win.close()
print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
