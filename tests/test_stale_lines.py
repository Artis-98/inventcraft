"""The status line and the tips do not go on saying what is no longer so:
the sheet's first thickness after another was given, "Placed 1 component(s)"
after it was constrained, and a Face that is "Thickness thick"."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui import sheetmetal_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


face = F.SheetFaceFeature()
check("a Face as thick as the sheet says so",
      "Thickness thick" not in face.summary()
      and "as thick as the sheet" in face.summary(), face.summary())
face.thickness = "3"
check("and its own thickness when it has one",
      "3 thick" in face.summary(), face.summary())

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def pump(ms=300):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


win = MainWindow()
win.show()
pump(500)
said = win.status_message
win.new_document(prompt=False)
win.convert_to_sheet_metal()
check("a part made into sheet metal says how thick",
      " thick" in said.text(), said.text())


def accept(dialog):
    assert dialog.apply("2", "Thickness", "0.44")
    return QtWidgets.QDialog.Accepted


real = sheetmetal_ui.SheetMetalDefaultsDialog.exec
sheetmetal_ui.SheetMetalDefaultsDialog.exec = accept
win.edit_sheet_metal_defaults()
check("and no longer, once the defaults say another", said.text() == "",
      said.text())
said.setText("Something else.")
win.edit_sheet_metal_defaults()
check("another line is left alone", said.text() == "Something else.")
sheetmetal_ui.SheetMetalDefaultsDialog.exec = real

doc = Document()
doc.add_feature(F.PrimitiveFeature(kind="box", a="20", b="20", c="10"))
doc.rebuild()
path = os.path.join(tempfile.mkdtemp(prefix="ic_said_"), "peg.icpart")
doc.save(path)
win.new_assembly(prompt=False)
ui = win.assembly_ui
ui.place_files([path])
check("a component placed is said", said.text().startswith("Placed 1"),
      said.text())
ui.resolve()
check("until it is tied to another", said.text() == "", said.text())
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
