"""The Bill of Materials exports what its tab shows, in every language."""
import csv
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui import bom_ui, i18n  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
folder = tempfile.mkdtemp()
asm = AssemblyDocument()
asm.path = os.path.join(folder, "a.icasm")
for name in ("Plate", "Pin"):
    part = Document()
    part.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="10"))
    part.rebuild()
    asm.place(part.save(os.path.join(folder, name)))
asm.place(os.path.join(folder, "Pin.icpart"))
asm.rebuild(folder)
asm.save(asm.path)

for code in ("en", "de"):
    i18n.load(code)
    dialog = bom_ui.BomDialog(None, asm)
    i18n.apply(dialog)
    for widget in dialog.findChildren(QtWidgets.QWidget):
        i18n.apply(widget)
    for at in range(dialog.tabs.count()):
        dialog.tabs.setCurrentIndex(at)
        out = os.path.join(folder, "%s%d.csv" % (code, at))
        QtWidgets.QFileDialog.getSaveFileName = staticmethod(
            lambda *a, **k: (out, ""))
        dialog.export()
        with open(out, encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        check("%s, tab %s: a heading and both parts" % (
            code, ascii(dialog.tabs.tabText(at))), len(rows) == 3, rows)
    if code == "de":
        check("its tabs are in German",
              dialog.tabs.tabText(0) != bom_ui.MODEL_DATA)
    dialog.close()
i18n.load("en")
sys.exit(1 if FAILS else 0)
