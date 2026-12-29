"""The Nest window on a CAM sheet, through a real MainWindow."""

import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets                                     # noqa: E402

from inventcraft.core.cam import (                                # noqa: E402
    NO_SHEET, STRAIGHT_CUTS, CamDocument)
from inventcraft.core.document import Document                    # noqa: E402
from inventcraft.core.features import (                           # noqa: E402
    ExtrudeFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch       # noqa: E402
from inventcraft.ui.main_window import MainWindow                 # noqa: E402
from inventcraft.ui.nest_ui import NestDialog                     # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_nestui_")
app = QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()
app.processEvents()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def until(what, seconds=60.0):
    end = time.monotonic() + seconds
    while not what() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return what()


def ell(name, a, b, t):
    doc = Document()
    drawn = SketchFeature()
    drawn.sketch = Sketch(STANDARD_PLANES["XY"], "Outline")
    ring = [(0, 0), (a, 0), (a, t), (t, t), (t, b), (0, b)]
    for p, q in zip(ring, ring[1:] + ring[:1]):
        drawn.sketch.add_line(p, q)
    doc.add_feature(drawn)
    body = ExtrudeFeature()
    body.distance = "3"
    body.profiles.add(drawn.id, (t / 2, t / 2))
    doc.add_feature(body)
    doc.rebuild()
    return doc.save(os.path.join(WORK, name))


sheet = CamDocument()
sheet.sheet_width, sheet.sheet_height, sheet.margin = "500", "400", "10"
sheet.add_part(ell("Large", 300, 250, 80))
sheet.add_part(ell("Small", 120, 100, 40))
path = sheet.save(os.path.join(WORK, "Job"))
win.open_path(path)
app.processEvents()
ui, doc = win.cam_ui, win.cam
ui.rebuild()

print("the window")
ui.nest_dialog()
dialog = ui.dialog
check("Nest Parts opens it", isinstance(dialog, NestDialog))
check("with a line for each part", dialog.parts.rowCount() == 2
      and dialog.parts.item(0, 0).text() == "Large")
check("and the document's own sheet first",
      [dialog.sheets.item(0, c).text() for c in range(3)]
      == ["500", "400", ""])
dialog.parts.cellWidget(0, 1).setValue(6)
dialog.parts.cellWidget(1, 1).setValue(5)
dialog.parts.cellWidget(1, 2).setCurrentIndex(
    dialog.parts.cellWidget(1, 2).findData("180"))
dialog.seconds.setValue(1)
dialog.start_or_stop()
check("it works while the window stays alive", dialog.running
      and dialog.start.text() == "Stop" and not dialog.ok.isEnabled())
check("and comes to an end", until(lambda: not dialog.running))
check("the quantities are laid out", len(doc.parts) == 11
      and not doc.left_out(), (len(doc.parts), len(doc.left_out())))
check("over more than one sheet, all of which cut",
      len(doc.sheets) > 1 and all(r.ok for r in doc.all_toolpaths()),
      [r.errors for r in doc.all_toolpaths()])
small = [p for p in doc.parts if p.ref.label == "Small"]
check("a part turns only as it may",
      {p.rotation % 180.0 for p in small} == {0.0},
      [p.rotation for p in small])
check("it says how it went", "sheet(s)" in dialog.note.text(),
      dialog.note.text())
dialog.commit()
app.processEvents()
check("OK keeps it", ui.dialog is None and len(doc.sheets) > 1)

print("the sheets")
top = ui.browser.topLevelItem(0)
lines = [top.child(i).text(0) for i in range(top.childCount())]
check("the tree has a line for each",
      sum(t.startswith("Sheet ") for t in lines) == len(doc.sheets), lines)
ui.step_sheet(1)
check("Next Sheet looks at the second", doc.current == 1)
ui.host.save_document()
ui.step_sheet(-1)
ui.step_sheet(1)
win.update_title()
check("and looking is no change to save", not doc.modified
      and not win.windowTitle().endswith("*"), win.windowTitle())
check("and draws only what lies there",
      len(win.viewport.component_ids()) == len(doc.on_sheet())
      if hasattr(win.viewport, "component_ids") else True)
there = doc.on_sheet(0)[0]
ui.browser.part_selected.emit(there.id)
check("a part picked in the tree brings up its sheet", doc.current == 0)
ui.send_to_sheet(there.id, len(doc.sheets))
check("a part is sent to a new sheet", there.sheet == len(doc.sheets) - 1
      and there.manual)
win.undo() if hasattr(win, "undo") else (doc.undo(), ui.rebuild())
app.processEvents()

print("cancel and stop")
win.save_document()
before = doc.snapshot()
ui.nest_dialog()
dialog = ui.dialog
dialog.mode.setCurrentIndex(dialog.mode.findData(STRAIGHT_CUTS))
check("by hand is not kept for straight cuts", not dialog.keep.isEnabled())
dialog.sheets.item(0, 2).setText("1")
dialog._add_size(["450", "380", "1"])
dialog.seconds.setValue(600)
dialog.start_or_stop()
until(lambda: dialog._latest is None and doc.nest.count == "1"
      and "Still" in dialog.note.text(), 20)
dialog.start_or_stop()
check("Stop ends it with the best so far", until(
    lambda: not dialog.running, 20))
check("each sheet of its own size", {s.size for s in doc.sheets}
      == {None, (450.0, 380.0)}, [s.size for s in doc.sheets])
check("what did not fit is told", doc.left_out()
      and "did not fit" in dialog.note.text(), dialog.note.text())
check("and listed apart in the tree", any(
    ui.browser.topLevelItem(0).child(i).text(0) == "Did not fit"
    for i in range(ui.browser.topLevelItem(0).childCount())))
dialog.cancel()
app.processEvents()
check("Cancel puts everything back", doc.snapshot() == before
      and all(p.sheet != NO_SHEET for p in doc.parts))
check("with nothing left to save", not doc.modified
      and not win.windowTitle().endswith("*"), win.windowTitle())
ui.nest_dialog()
ui.dialog.start_or_stop()
ui.dialog.close()
app.processEvents()
check("closed while it works, it lets go", ui.dialog is None
      and doc.snapshot() == before)

shutil.rmtree(WORK, ignore_errors=True)
print("\nALL PASSED" if not FAILS else "\n%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
