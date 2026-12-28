"""The one look at closing sees every change: also one that a command made
without saying so, after which another command did nothing.

And what a file holds beside what a step for Ctrl+Z does, the lines of a
drawing's views, is not taken for nothing.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["INVENTCRAFT_NO_WORKERS"] = "1"

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import hlr, unsaved  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.cam import CamDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.drawing import DrawingDocument  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_look_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def quietly(doc):
    """Something the file keeps, changed without a word."""
    doc.units = "in" if doc.units == "mm" else "mm"


for kind in (Document, AssemblyDocument, DrawingDocument, CamDocument):
    name = kind.__name__
    for saved_here in (True, False):
        doc = kind()
        path = doc.save(os.path.join(WORK, name))
        if not saved_here:
            doc = kind.load(path)
        how = "%s, %s: " % (name, "saved" if saved_here else "opened")
        doc.push_undo()                 # a command that does nothing
        doc.modified = True
        check(how + "a command that did nothing leaves nothing to save",
              not unsaved.look(doc))
        quietly(doc)
        doc.push_undo()                 # and one more after the quiet one
        doc.modified = True
        check(how + "with a quiet change before it there is", unsaved.look(
            doc) and doc.modified)
        check(how + "asked again it says the same", unsaved.look(doc))
        doc.save(path)
        check(how + "saved, there is not", not unsaved.look(doc))

print("a view drawn again")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()


def pump(n=8):
    for _ in range(n):
        app.processEvents()


def block(a):
    part = Document()
    part.add_feature(PrimitiveFeature(kind="box", a=a, b="30", c="10"))
    part.rebuild()
    return part.save(os.path.join(WORK, "Block"))


BLOCK = block("40")
win.new_drawing(prompt=False)
win.drawing.path = os.path.join(WORK, "Sheet.icdraw")
ui = win.drawing_ui
d, u = hlr.ORIENTATIONS["front"]
view = ui.create_views({"path": BLOCK, "scale": 1.0, "name": "Front"},
                       d, u, 120.0, 150.0, [])
win.save_document()
pump()
sheet = win.drawing
was = sheet.active().views[0].projection.to_dict()
sheet_entry = win.session.active
win.open_path(BLOCK)
# cut inside the same outline in its tab, its file as it was
win.document.add_feature(PrimitiveFeature(
    kind="box", a="10", b="30", c="4", origin=("15", "0", "3"),
    operation="cut"))
win.rebuild()
win.session.active = sheet_entry        # there without taking it already
win._set_workspace(sheet_entry.doc_type)
win.drawing = sheet
sheet.push_undo()                       # a command that changed nothing
ui.update_view(view.id)
pump()
now = sheet.active().views[0].projection.to_dict()
check("the view has other lines, as wide as before",
      now != was and abs(view.projection.width - 40.0) < 0.01)
win._update_title()
check("they are to be saved", sheet.modified
      and win.windowTitle().endswith("*"))
win.save_document()
os.remove(BLOCK)
again = DrawingDocument.load(sheet.path)
check("and stand in the file, with the part gone",
      again.active().views[0].projection.to_dict() == now)

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
