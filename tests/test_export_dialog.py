"""Saving a copy in another format: File > Export, Save As and the Export
buttons share one file dialog with Options in it (which sheets, black
lines, resolution, STL quality).  A drawing exports as PDF, DXF, SVG or
PNG from File > Export, which used to say it had no body to export."""
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ["INVENTCRAFT_SETTINGS_ORG"] = "IITEG-tests"

from PySide6 import QtCore, QtWidgets  # noqa: E402

FAILS = []
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms):
    t = QtCore.QElapsedTimer()
    t.start()
    while t.elapsed() < ms:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 20)


app = QtWidgets.QApplication(sys.argv)
from inventcraft.ui import export_dialog as ed  # noqa: E402

print("sheet ranges")
check("1-3, 5 of six", ed.parse_range("1-3, 5", 6) == [0, 1, 2, 4])
check("out of range left out", ed.parse_range("2, 9", 3) == [1])
try:
    ed.parse_range("x", 3)
    check("nonsense refused", False)
except ValueError:
    check("nonsense refused", True)

print("the dialog")
d = ed.ExportFileDialog(None, "Export", os.path.join(tempfile.gettempdir(),
                                                     "a.pdf"),
                        ed.DRAWING_FORMATS, sheet_count=3, default="pdf")
check("it has an Options button", d.options_button.isEnabled()
      and d.options_button.text() == "Options...")
check("and says what goes in", "All sheets" in d.summary.text(),
      d.summary.text())
d.selectNameFilter(dict(ed.DRAWING_FORMATS)["png"])
d._filter_changed(d.selectedNameFilter())
check("a picture says its resolution", "dpi" in d.summary.text(),
      d.summary.text())
o = ed.OptionsDialog(None, "pdf", ed.ExportOptions(), 3)
o.ranged.setChecked(True)
o.range_text.setText("2-3")
o.black.setChecked(True)
o._ok()
check("options are kept", o.options.sheets == "range"
      and o.options.sheet_range == "2-3" and o.options.black)
native = ed.ExportFileDialog(None, "Save As", "x.icdraw", ed.DRAWING_FORMATS,
                             native="InventCraft Drawing (*.icdraw)")
check("Save As offers the drawing's own type first",
      native.selectedNameFilter().startswith("InventCraft")
      and not native.options_button.isEnabled())

print("writing a drawing")
from inventcraft.ui.main_window import MainWindow  # noqa: E402

work = tempfile.mkdtemp(prefix="ic_export_")
cart = os.path.join(work, "cart")
shutil.copytree(os.path.join(ROOT, "examples", "weld-cart"), cart)
drawing = next((f for f in os.listdir(cart) if f.endswith(".icdraw")), None)
win = MainWindow()
win.resize(1300, 850)
win.show()
if drawing is None:
    from inventcraft.core import views
    from inventcraft.core.drawing import BASE, DrawingDocument, View
    from inventcraft.core import fileformat
    dd = DrawingDocument()
    dd.path = os.path.join(cart, "Cart.icdraw")
    for n in range(3):
        sh = dd.add_sheet("A3")
        v = View(kind=BASE, orientation="iso", scale=0.1, x=200, y=150)
        v.ref = fileformat.ComponentRef(path="Welding Cart.icasm",
                                        name="Welding Cart.icasm",
                                        label="Welding Cart")
        dd.add_view(sh, v)
    views.Generator().rebuild(dd)
    dd.save(dd.path)
    drawing = "Cart.icdraw"
win.open_path(os.path.join(cart, drawing))
settle(3000)
doc = win.drawing
check("a drawing is open", doc is not None and len(doc.sheets) >= 2)

out = os.path.join(work, "out")
os.makedirs(out)
opts = ed.ExportOptions(sheets="range", sheet_range="1-2", black=True,
                        dpi=96)
colours = {k: s.colour for k, s in doc.styles.items()}
pdf = ed.write_drawing(doc, os.path.join(out, "c.pdf"), "pdf", opts,
                       doc.active())
check("a PDF of the range", os.path.exists(pdf[0]))
pngs = ed.write_drawing(doc, os.path.join(out, "c.png"), "png", opts,
                        doc.active())
check("one picture a sheet", len(pngs) == 2
      and all(os.path.exists(p) for p in pngs), pngs)
check("the drawing's own colours are back",
      {k: s.colour for k, s in doc.styles.items()} == colours)

# File > Export on a drawing no longer asks for a body
said = []
QtWidgets.QMessageBox.information = staticmethod(
    lambda *a, **k: said.append(a[2] if len(a) > 2 else ""))
target = os.path.join(out, "via-export.pdf")
ed.ExportFileDialog.run = lambda self: (target, "pdf", ed.ExportOptions())
win.export_geometry()
settle(1500)
check("File > Export writes the drawing", os.path.exists(target)
      and not said, said)

# Save As as a PDF leaves the drawing where it was
before = doc.path
copy = os.path.join(out, "saved-as.pdf")
ed.ExportFileDialog.run = lambda self: (copy, "pdf", ed.ExportOptions())
win.save_document(as_new=True)
settle(1500)
check("Save As PDF writes a copy", os.path.exists(copy))
check("and the drawing stays itself", doc.path == before)
own = os.path.join(out, "renamed.icdraw")
ed.ExportFileDialog.run = lambda self: (own, "", ed.ExportOptions())
win.save_document(as_new=True)
settle(800)
check("Save As its own type saves the drawing there",
      os.path.exists(own) and doc.path == own, doc.path)

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
