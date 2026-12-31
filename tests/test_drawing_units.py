"""A drawing says the unit its sizes are in, millimetres or inches.

One made from "ANSI (in)" said UNITS in over sizes in millimetres, so a
4 inch plate read 101.6 in; since 0.7.1 its sizes are in inches.  An old
drawing keeps its text until Update, and its millimetres.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg, hlr, templates  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

failures = []


def check(name, ok, said=""):
    print("  %s  %s  %s" % ("PASS" if ok else "FAIL", name, said))
    if not ok:
        failures.append(name)


def units(doc):
    return dwg.properties_for(doc, doc.active())["Drawing.Units"]


WORK = tempfile.mkdtemp()
SHOP = os.path.join(WORK, "Templates")
templates.seed(SHOP)
INCH = templates.Template("ANSI (in)", next(
    os.path.join(SHOP, n) for n in os.listdir(SHOP)
    if n.startswith("ANSI (in)")))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()

print("a new drawing")
made = templates.new_from(INCH)
check("from ANSI (in) says in, and is", units(made) == "in"
      and made.size_unit == "in", units(made))
check("and is ANSI still", made.standard == "ANSI")
check("from none says mm", units(templates.new_from(None)) == "mm")

part = Document()                       # a plate of 4 by 2 inches
part.units = "in"
part.add_feature(PrimitiveFeature(kind="box", a="4 in", b="2 in", c="10 mm"))
part.rebuild()
plate = part.save(os.path.join(WORK, "Plate"))

print("the units button")
win.document.units = "in"
win._sync_units()
check("a part's can be changed", win.status_units.isEnabled()
      and win.status_units.text() == "in")
of_part = win.status_units.toolTip()
win.new_drawing(template=INCH)
check("a drawing's says in", win.status_units.text() == "in",
      win.status_units.text())
check("and can be pressed", win.status_units.isEnabled())
check("and says what it does", win.status_units.toolTip() != of_part)
asked = []
win._ask_unit_change = lambda *a: asked.append(a)
win.change_units("mm")
check("nothing is asked about a part", not asked)
check("and the drawing is in millimetres", win.drawing.size_unit == "mm"
      and win.status_units.text() == "mm")

print("an old drawing")
win.drawing.path = os.path.join(WORK, "Old" + os.path.splitext(INCH.path)[1])
toward, up = hlr.ORIENTATIONS["front"]
win.drawing_ui.create_views({"path": plate, "scale": 1.0, "name": "Front"},
                            toward, up, 120.0, 120.0, [])
app.processEvents()
wide = win.drawing.active().views[0].projection.width
check("a 4 inch plate is 101.6 on it", abs(wide - 101.6) < 0.01, wide)
old = win.drawing
old.units = "in"                        # as 0.6.9 saved it
path = old.save(old.path)
old.modified = False
win.close_entry(win.session.active)
win.open_path(path)
check("is the one on screen", win.in_drawing and win.drawing is not old)
check("keeps its text when opened", units(win.drawing) == "in")
check("while the button says what the sizes are in",
      win.status_units.text() == "mm")
win.drawing_ui.rebuild()
check("and when only drawn", units(win.drawing) == "in"
      and not win.drawing.modified)
win.drawing_ui.update_pressed()
check("Update puts it right", units(win.drawing) == "mm")
check("and that is something to save", win.drawing.modified)
win.drawing.save(path)
check("and stays right in the file",
      units(dwg.DrawingDocument.load(path)) == "mm")

print("back on a part")
win._adopt(Document.load(plate), "part")
check("its unit shows", win.status_units.text() == "in")
check("and can be changed", win.status_units.isEnabled()
      and win.status_units.toolTip() == of_part)

print("\n%d failed" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
