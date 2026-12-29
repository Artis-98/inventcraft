"""The Convert Mesh window: opened from the ribbon, it says what it made
round, and can be opened again."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from OCP.BRepMesh import BRepMesh_IncrementalMesh  # noqa: E402
from OCP.StlAPI import StlAPI_Writer  # noqa: E402
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.features import ImportFeature  # noqa: E402
from inventcraft.core.meshconvert import ConvertMeshFeature  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


plate = kernel.box(60, 40, 10)
for x in (15, 40):
    plate = kernel.boolean(plate, kernel.cylinder(
        4, 10, (x, 20, 0), (0, 0, 1)), "cut")
BRepMesh_IncrementalMesh(plate, 0.05, False, 0.3, True)
path = os.path.join(tempfile.mkdtemp(), "plate.stl")
writer = StlAPI_Writer()
writer.Write(plate, path)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

from inventcraft.ui.main_window import MainWindow  # noqa: E402

win = MainWindow()
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win.new_document(prompt=False)
harness.reset()
win.new_feature(ConvertMeshFeature)
check("with no body it says so, under its own name",
      [title for _kind, title, _text in harness.shown] == ["Convert Mesh"],
      harness.shown)
win.document.add_feature(ImportFeature(path=path))
win.document.rebuild()
pump()
facets = len(kernel.faces(win.document.shape))
button = next((b for b in win.findChildren(QtWidgets.QToolButton)
               if "imported mesh truly round" in b.toolTip()), None)
check("a button in the ribbon", button is not None)
win.new_feature(ConvertMeshFeature)
pump()
d = win._active_dialog
check("the window", d is not None and d.windowTitle() == "Convert Mesh")
check("it says what it did", "2 holes and 0 posts made round"
      in d.status.text(), d.status.text())
check("the holes are round in the view",
      len(kernel.faces(win.document.shape)) == 8 < facets)
d.tolerance.set_text("0")
d.preview()
pump()
check("a tolerance of nothing is refused", not d.ok_button.isEnabled(),
      d.status.text())
d.tolerance.set_text("0.02")
d.preview()
d.commit()
pump()
made = win.document.features[-1]
check("OK keeps it", isinstance(made, ConvertMeshFeature)
      and made.tolerance == "0.02" and not made.error)
win.undo()
pump()
check("undone, the facets are back",
      len(kernel.faces(win.document.shape)) == facets,
      [(f.type_name, f.error) for f in win.document.features]
      + [len(kernel.faces(win.document.shape))])
win.redo()
pump()
made = win.document.features[-1]
win.edit_feature(made.id)
pump()
d = win._active_dialog
check("opened again it is as it was", d.tolerance.text() == "0.02",
      d.tolerance.text())
d.cancel()
pump()
check("and cancelled, still round",
      len(kernel.faces(win.document.shape)) == 8)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
