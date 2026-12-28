"""Inspect > Check on an assembly: what it says a part can still do.

A part held on one of the assembly's own planes was called free along it,
and a middle a rounding error beside zero was written 7.154e-32.  In the
window the text ran in behind the buttons.
"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import asmcheck, content  # noqa: E402
from inventcraft.core.assembly import AssemblyConstraint  # noqa: E402
from inventcraft.core.constraints3d import MATE  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.assembly_ui import origin_attachment  # noqa: E402
from inventcraft.ui.inspect6_ui import CheckDialog  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
work = tempfile.mkdtemp(prefix="ic_play_")
part = Document()
content._Part(part).polygon("Plate", 0.0, [(0, 0), (40, 0), (40, 20),
                                           (0, 20)], 5)
part.rebuild()
path = os.path.join(work, "Plate.icpart")
part.save(path)
win.new_assembly(prompt=False)
doc = win.assembly
fixed, loose = doc.place(path), doc.place(path)
doc.rebuild()


def words():
    return asmcheck.play(doc).data["components"][loose.label]


def hold(plane, to):
    doc.add_constraint(AssemblyConstraint(
        kind=MATE, a=origin_attachment(doc, loose.id, plane),
        b=origin_attachment(doc, to, plane)))
    doc.rebuild()


print("held on the planes of the assembly, one after the other")
check("free at first", words()["dof"] == 6, words())
for plane, left in (("XY", 3), ("XZ", 1), ("YZ", 0)):
    hold(plane, 0)
    check("%s: %d left, as the tree says" % (plane, left),
          words()["dof"] == left == doc.freedom().dof[loose.id],
          (words(), doc.freedom().dof))

print("a middle beside zero")
check("is written as zero", asmcheck._g(7.154e-32) == "0"
      and asmcheck._g(-4e-9) == "0" and asmcheck._g(0.0125) == "0.0125"
      and asmcheck._g(-139.87) == "-139.9", asmcheck._g(7.154e-32))
for c in list(doc.constraints)[1:]:
    doc.constraints.remove(c)
import numpy as np  # noqa: E402
real = asmcheck._turn_axis
asmcheck._turn_axis = lambda *a: np.array([12.5, 7.154e-32, -3e-17])
said = " ".join(words()["motions"])
asmcheck._turn_axis = real
check("in what a part turns about too", "through (12.5, 0, 0)" in said
      and not re.search(r"e-\d", said), said)

print("the window")
dialog = CheckDialog(win, "all")
dialog.show()
for kind in range(dialog.which.count()):
    dialog.which.setCurrentIndex(kind)
    for _ in range(3):
        app.processEvents()
    low = dialog.out.geometry().bottom()
    top = min(b.geometry().top() for b in dialog.findChildren(
        QtWidgets.QPushButton) if b.isVisible() and b is not dialog.drag)
    if low >= top or kind == 0:
        check("%s: the text ends above the buttons"
              % dialog.which.currentText(), low < top, (low, top))
dialog.close()

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
