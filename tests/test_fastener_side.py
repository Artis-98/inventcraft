"""Insert Fasteners in the window: the head comes to the side you look at.

A hole clicked without its face was entered from the far end, so the head
sat underneath.  And the face picked for the end counted only with "Every
hole like it" off, which is on when the window opens.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import asmtools, content, kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.inspect6_ui import BoltedDialog  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_side_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + ascii(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def plate(name, thick):
    doc = Document()
    content._Part(doc).polygon(
        "Plate", 0.0, [(0, 0), (60, 0), (60, 30), (0, 30)], thick,
        holes=[((15, 15), 5.5), ((45, 15), 5.5)])
    doc.rebuild()
    path = os.path.join(WORK, name + ".icpart")
    doc.save(path)
    return path


low, high = plate("Low", 10), plate("High", 6)
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
app.processEvents()


def window():
    """The two plates, High on Low, and Insert Fasteners open on them."""
    win.new_assembly(prompt=False)
    doc = win.assembly
    doc.save(os.path.join(tempfile.mkdtemp(dir=WORK), "Two.icasm"))
    doc.place(low)
    top = doc.place(high)
    p = top.placement
    p.position = (p.position[0] * 0, 0.0, 10.0)
    doc.occurrences[0].placement.position = (0.0, 0.0, 0.0)
    win.assembly_ui.rebuild()
    app.processEvents()
    return doc, top, BoltedDialog(win, insert=True)


def faces(top):
    return kernel.faces(top.placed())


def click(dialog, oid, shape):
    win.viewport.selected_component_shapes = lambda: [(oid, shape)]
    dialog.picker.took()
    del win.viewport.selected_component_shapes


def wall(top):
    return next(f for f in faces(top) if kernel.face_normal(f) is None)


def screws(doc):
    """(z the head is at, z of the nut) of every connection made."""
    boxes = {k: [kernel.bounding_box(o.placed()) for o in doc.occurrences
                 if k in o.name] for k in ("4762", "4032")}
    return [((h[2] + h[5]) / 2, (n[2] + n[5]) / 2)
            for h, n in zip(boxes["4762"], boxes["4032"])]


for look, above in (("top", True), ("bottom", False), ("iso", True)):
    print("the hole clicked, seen from", look)
    doc, top, dialog = window()
    win.viewport.set_view(look)
    app.processEvents()
    click(dialog, top.id, wall(top))
    dialog.apply()
    app.processEvents()
    if above:
        got = screws(doc)
        check("both screws", len(got) == 2, got)
        check("  their heads on the side looked at",
              got and all(h > n for h, n in got), got)
    else:
        # the stored name: what the list shows is written for reading
        port = next((p for p in asmtools.ports_of(doc, top)
                     if p.name == dialog.port.currentData()), None)
        check("a hole of the part is chosen", port is not None,
              (dialog.port.currentText(), dialog.port.currentData()))
        check("it is entered from below",
              port is not None and port.direction[2] < 0, port)
        axis = kernel.shape_centre(wall(top))
        check("and it is the hole clicked", port is not None and all(
            abs(a - b) < 1e-3 for a, b in zip(port.origin[:2], axis[:2])),
            (port, axis))
    dialog.close()

print("a flat face first says the side, whatever the view")
doc, top, dialog = window()
win.viewport.set_view("bottom")
app.processEvents()
click(dialog, top.id, max((f for f in faces(top) if (
    kernel.face_normal(f) or (0, 0, 0))[2] > 0.9),
    key=lambda f: kernel.shape_centre(f)[2]))
click(dialog, top.id, wall(top))
dialog.apply()
got = screws(doc)
check("the heads on that face", len(got) == 2 and all(
    h > n for h, n in got), got)
dialog.close()

print("the face it ends at, with every hole like it")
doc, top, dialog = window()
win.viewport.set_view("top")
app.processEvents()
click(dialog, top.id, wall(top))
click(dialog, top.id, min((f for f in faces(top) if (
    kernel.face_normal(f) or (0, 0, 0))[2] < -0.9),
    key=lambda f: kernel.shape_centre(f)[2]))
check("every hole is ticked", dialog.every.isChecked())
joints = dialog.apply()
check("two connections of that grip", joints and len(joints) == 2 and all(
    abs(j.grip - 6.0) < 1e-6 for j in joints),
    [j.lines() for j in joints or []])
dialog.close()

for entry in list(win.session.documents):
    entry.document.modified = False
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
