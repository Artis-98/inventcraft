"""0.6.0 batch 4 in the app: screw holes and teardrops from their
dialogs, Print Check (findings, the way up, 3MF plates, the batch plan),
Body Colours on screen and out, and Export All.
"""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core import kernel, threemf                             # noqa: E402
from inventcraft.core.features import HoleFeature, TeardropFeature      # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch4ui_")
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

print("a box with an M8 hole lying on its side")
win.new_primitive("box")
dlg = win._active_dialog
dlg.a.set_text("60")
dlg.b.set_text("60")
dlg.c.set_text("20")
dlg.commit()
pump()
win.start_sketch_on_plane("YZ")
win.editor.sketch.add_point(30, 10)
win.finish_sketch()
pump()
win.new_feature(HoleFeature)
dlg = win._active_dialog
pos = dlg.kind.findData("clearance")
check("Clearance is a hole type", pos >= 0)
dlg.kind.setCurrentIndex(pos)
pump()
check("the screw size is offered, the diameter greyed",
      dlg.size.isEnabled() and not dlg.diameter.isEnabled())
dlg.size.setCurrentIndex(dlg.size.findData("M8"))
dlg.process.setCurrentIndex(dlg.process.findData("machine"))
dlg.preview()
pump()
dlg.commit()
pump()
hole = [f for f in win.document.features if f.type_name == "hole"]
check("it stored M8, machined", hole and hole[-1].size == "M8"
      and hole[-1].process == "machine",
      [(f.hole_type, f.size, f.process) for f in hole])
want = 72000 - math.pi / 4 * 9.0 ** 2 * 60
check("a 9 mm hole through", abs(volume() - want) < 2.0, (volume(), want))

print("Print Check")
dlg = win.show_print_check()
pump(6)
texts = [dlg.findings.item(i).text() for i in range(dlg.findings.count())]
check("it lists what it found", len(texts) >= 5, texts)
check("the hole on its side among them",
      any("on its side" in t for t in texts), texts)
check("and the time and filament", "g," in dlg.estimate_label.text(),
      dlg.estimate_label.text())
dlg.suggest()
pump()
check("six ways up, best first", dlg.ways.rowCount() == 6
      and "(best)" in dlg.ways.item(0, 0).text())
dlg.copies.setValue(5)
dlg.up.setCurrentIndex(dlg.up.findData("+Z"))
dlg.printer.setCurrentIndex(dlg.printer.findData("Bambu A1 mini"))
pump()
files = dlg.export_3mf(os.path.join(WORK, "box.3mf"))
counts = [threemf.read_counts(f)[0] for f in files]
check("five 60 mm boxes on A1 mini plates", sum(counts) == 5,
      (files, counts))
plans = dlg.make_plan()
check("a plan over the three printers", len(plans) == 3 and sum(
    sum(p.copies.values()) for p in plans) == 5, dlg.plan_text.toPlainText())
dlg.close()
pump()

print("a teardrop from its dialog")
before = volume()
win.new_feature(TeardropFeature)
dlg = win._active_dialog
check("it opened", type(dlg).__name__ == "TeardropDialog",
      type(dlg).__name__)
dlg.preview()
pump()
dlg.commit()
pump()
tear = 4.5 ** 2 * (1 - math.pi / 4) * 60
check("the point is cut over the hole", abs(before - volume() - tear) < 2,
      (before - volume(), tear))

print("body colours")
win.new_primitive("box")
dlg = win._active_dialog
dlg.a.set_text("10")
dlg.b.set_text("10")
dlg.c.set_text("10")
dlg.origin_x.set_text("100") if hasattr(dlg, "origin_x") else None
op = getattr(dlg, "operation", None)
if op is not None and hasattr(op, "set_value"):
    op.set_value("new")
dlg.feature.operation = "new"
dlg.feature.origin = ("100", "0", "0")
dlg.preview()
pump()
dlg.commit()
pump()
names = [b.name for b in win.document.bodies if b.valid]
check("two solids", len(names) == 2, names)
colours = win.show_body_colours()
pump()
colours.set_colour(names[1], "#2266dd")
pump()
check("the colour is kept on the part",
      win.document.body_colours.get(names[1]) == "#2266dd")
paint = getattr(win.viewport, "_paint", [])
check("and drawn in it", len(paint) == 1 and paint[0][1] == "#2266dd",
      paint)
colours.close()

print("Export All")
dlg = win.show_export_all()
dlg.folder.setText(os.path.join(WORK, "all"))
done = dlg.export()
names = sorted(os.path.basename(p) for p in done.get("written", []))
check("STEP, STL, 3MF and the parts list in one go", len(names) == 4
      and any(n.endswith(".3mf") for n in names), names)
step = [p for p in done["written"] if p.endswith(".step")]
from inventcraft.core import fileio                                      # noqa: E402
cols = [c for _n, c in fileio.step_colours(step[0])] if step else []
check("the STEP carries the blue", "#2266dd" in cols, cols)
dlg.close()

print("printed part features from the ribbon's dialogs")
win.new_document(prompt=False)
pump()
dlg = win.new_print_feature(
    __import__("inventcraft.core.printfeatures", fromlist=["x"]).HingeFeature)
check("Hinge opens its dialog", type(dlg).__name__ == "HingeDialog",
      type(dlg).__name__)
dlg.widgets["knuckles"][0].setValue(7)
dlg.preview()
pump()
dlg.commit()
pump()
hinge = [f for f in win.document.features if f.type_name == "hinge"]
check("a hinge of seven knuckles, two leaves", hinge
      and hinge[0].knuckles == 7 and len(
          [b for b in win.document.bodies if b.valid]) == 2)
win.new_document(prompt=False)
pump()
win.new_primitive("box")
dlg = win._active_dialog
dlg.a.set_text("100")
dlg.b.set_text("60")
dlg.c.set_text("3")
dlg.commit()
pump()
from inventcraft.core import printfeatures                             # noqa: E402
dlg = win.new_print_feature(printfeatures.LighteningFeature)
check("Lightening opens with its face picker armed",
      type(dlg).__name__ == "LighteningDialog" and dlg.picker is not None)
from inventcraft.core.naming import RefSet                               # noqa: E402
plate = [b for b in win.document.bodies if b.valid][-1].shape
top = max((f for f in kernel.faces(plate)
           if (kernel.face_normal(f) or (0, 0, 0))[2] > 0.99),
          key=lambda f: kernel.shape_centre(f)[2])
refs = RefSet()
refs.capture_from(win.pick_shape(), "face", [top])
dlg.feature.refs = refs
dlg.picker.set_count(1, "face")
before = volume()
dlg.preview()
pump()
dlg.commit()
pump()
check("windows cut through the plate", volume() < before - 3000,
      (before, volume(), [(f.name, f.error) for f in win.document.features
                          if f.error], len(dlg.feature.refs)))

win.document.modified = False
for entry in list(win.session.documents if hasattr(win.session,
                                                   "documents") else []):
    try:
        entry.document.modified = False
    except Exception:
        pass
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
