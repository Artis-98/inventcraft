"""A pattern on both sides of the original: Inventor's Midplane."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    PatternFeature, PrimitiveFeature,
)
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pin(doc, x=0):
    made = PrimitiveFeature()
    made.kind = "box"
    made.a = made.b = made.c = "4"
    made.origin = (str(x), "0", "0")
    doc.add_feature(made)
    return made


def spots(doc, axis=0):
    """Where the solids start, along one axis."""
    return sorted({round(kernel.bounding_box(s)[axis], 3) for s in
                   kernel.explore(doc.shape, kernel.TopAbs_SOLID)})


def pattern(**fields):
    doc = Document()
    first = pin(doc)
    made = PatternFeature()
    made.parents, made.count2 = [first.id], "1"
    for name, value in fields.items():
        setattr(made, name, value)
    doc.add_feature(made)
    doc.rebuild()
    check("builds", not made.error, made.error)
    return doc, made


for rule in (False, True):
    doc = Document()
    pin(doc, -20)
    source = pin(doc)
    made = PatternFeature(parents=[source.id], count2="1")
    doc.add_feature(made)
    if rule:
        source.suppress_if = "1"
    else:
        source.suppressed = True
    doc.rebuild()
    check("explain suppressed pattern source, rule=%s" % rule,
          "suppressed" in made.error and "select" not in made.error, made.error)
    source.suppressed, source.suppress_if = False, ""
    doc.rebuild()
    check("source restored, pattern works", not made.error, made.error)

print("rectangular")
doc, made = pattern(count1="5", spacing1="10")
check("one way without it", spots(doc) == [0, 10, 20, 30, 40], spots(doc))
check("and nothing new in the file", "mid1" not in made.to_dict())
doc, made = pattern(count1="5", spacing1="10", mid1=True)
check("five: two each side", spots(doc) == [-20, -10, 0, 10, 20], spots(doc))
again = PatternFeature()
again.load_fields(made.to_dict())
check("kept in the file", again.mid1 and not again.mid2)
doc, made = pattern(count1="4", spacing1="10", mid1=True)
check("four: the one over goes its way", spots(doc) == [-10, 0, 10, 20],
      spots(doc))
doc, made = pattern(count1="4", spacing1="10", mid1=True, flip1=True)
check("flipped, the other way", spots(doc) == [-20, -10, 0, 10], spots(doc))
doc, made = pattern(count1="2", spacing1="10", count2="3", spacing2="10",
                    mid2=True)
check("the second direction on its own", spots(doc) == [0, 10]
      and spots(doc, 1) == [-10, 0, 10], (spots(doc), spots(doc, 1)))

# a copy goes by its number, and what is built on it finds it by that
stood = {}
for count in (2, 3, 4, 5, 8):
    doc = Document()
    pin(doc)
    doc.rebuild()
    made = PatternFeature()
    made.of, made.bodies, made.copies = "bodies", [doc.bodies[0].name], "new"
    made.count1, made.spacing1, made.count2 = str(count), "10", "1"
    made.mid1 = True
    doc.add_feature(made)
    doc.rebuild()
    now = {b.name: round(kernel.bounding_box(b.shape)[0], 3)
           for b in doc.bodies}
    check("%d are made" % count, len(now) == count, now)
    check("  more of them leave the ones there were where they stood",
          all(now[name] == at for name, at in stood.items()), (stood, now))
    stood = now

print("circular")


def turned(**fields):
    doc = Document()
    first = pin(doc, 30)
    made = PatternFeature()
    made.mode, made.parents = "circular", [first.id]
    for name, value in fields.items():
        setattr(made, name, value)
    doc.add_feature(made)
    doc.rebuild()
    check("builds", not made.error, made.error)
    return kernel.bounding_box(doc.shape)


box = turned(count1="3", full_circle=False, angle="60", mid1=True)
check("both sides of it", box[1] < -10 and box[4] > 10, box)
box = turned(count1="3", full_circle=False, angle="60")
check("one way without it", box[1] > -0.01, box)
one, two = turned(count1="6"), turned(count1="6", mid1=True)
check("right round it makes no difference",
      all(abs(a - b) < 1e-6 for a, b in zip(one, two)), (one, two))

print("the dialog")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
win.new_document(prompt=False)
first = pin(win.document)
win.rebuild()
win.new_feature(PatternFeature, parents=[first.id], count1="3",
                spacing1="10", count2="1")
app.processEvents()
dialog = win._active_dialog
check("Midplane is offered in each direction",
      dialog.mid1.isVisibleTo(dialog) and dialog.mid2.isVisibleTo(dialog))
dialog.mid1.setChecked(True)
app.processEvents()
check("ticked, the preview has both sides",
      spots(win.document) == [-10, 0, 10], spots(win.document))
dialog.kind.set_value("circular")
dialog._sync_enabled()
check("a full circle does not ask", not dialog.mid1.isVisibleTo(dialog))
dialog.full.setChecked(False)
app.processEvents()
check("part of one does", dialog.mid1.isVisibleTo(dialog)
      and not dialog.mid2.isVisibleTo(dialog))
dialog.cancel()

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
