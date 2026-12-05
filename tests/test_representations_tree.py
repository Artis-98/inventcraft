"""Representations in the assembly tree: new, switch, rename, delete
(run hidden)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_triad_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import features as F, kernel  # noqa: E402
from inventcraft.core.features import RefSet  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


from inventcraft.core import asmtools, content, fileformat  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui import assembly_browser as ab  # noqa: E402

win = MainWindow()
win.resize(1500, 900)
win.show()
pump()
part = Document()
content._Part(part).polygon("Plate", 0.0, [(0, 0), (40, 0), (40, 20),
                                           (0, 20)], 5)
part.rebuild()
pp = part.save(os.path.join(WORK, "Lid" + fileformat.extension_for(
    fileformat.PART)))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Box.icasm")
occ = asm.place(pp)
asm.save(asm.path)
win.open_path(asm.path)
pump(20)
ui = win.assembly_ui
tree = ui.browser


def items(kind):
    out = []
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    while it.value():
        if it.value().data(0, ab.ROLE_KIND) == kind:
            out.append(it.value())
        it += 1
    return out


check("a Representations folder in the tree", len(items("reps")) == 1
      and items("reps")[0].text(0) == "Representations: Master")
doc = ui.document
o = doc.occurrences[0]
ui.representation_action("new", "Open")
check("New keeps one, and it is in use",
      [i.text(0) for i in items("rep")] == ["Master", "Open"]
      and items("reps")[0].text(0).endswith("Open"))
ui.representation_action("activate", "Master")
o.placement.position = [0.0, 0.0, 30.0]
ui.representation_action("update", "Master")
tree._double_clicked(items("rep")[1], 0)
pump()
check("double click switches to it", doc.representation == "Open"
      and abs(doc.occurrences[0].placement.position[2]) < 1e-9,
      (doc.representation, doc.occurrences[0].placement.position))
ui.representation_action("rename", "Open", "Shut")
check("renamed", "Shut" in doc.representations and doc.representation
      == "Shut" and [i.text(0) for i in items("rep")] == ["Master", "Shut"])
ui.representation_action("delete", "Shut")
check("deleted", "Shut" not in doc.representations
      and [i.text(0) for i in items("rep")] == ["Master"])

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
