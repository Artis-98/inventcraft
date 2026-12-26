"""A shell's Direction, against what
Inventor 2027 makes of the same 60 x 40 x 20 block."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.core import features as F  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.naming import RefSet  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def block(doc=None):
    doc = doc or Document()
    made = F.PrimitiveFeature()
    made.kind, made.a, made.b, made.c = "box", "60", "40", "20"
    doc.add_feature(made)
    doc.rebuild()
    x, y, z = kernel.bounding_box(doc.shape)[:3]
    made.origin = tuple(str(round(-v, 6)) for v in (x, y, z))
    doc.rebuild()
    return doc


def refs(doc, kind, test):
    out = RefSet()
    pool = kernel.edges if kind == "edge" else kernel.faces
    out.capture_from(doc.shape, kind, [s for s in pool(doc.shape)
                                       if test(s)])
    return out


def add(doc, made, **fields):
    for key, value in fields.items():
        assert hasattr(made, key), key
        setattr(made, key, value)
    doc.add_feature(made)
    doc.rebuild()
    return made


def is_(doc, name, want, made):
    got = kernel.volume(doc.shape)
    check(name, not made.error and abs(got - want) < 0.02,
          (made.error, got, want))


def top(face):
    return (kernel.face_normal(face) or (0, 0, 0))[2] > 0.99


print("a shell's direction")
for name, way, picked, want in (
        ("inside", "inside", top, 11712), ("outside", "outside", top, 13952),
        ("both", "both", top, 12808),
        ("outside, nothing open", "outside", lambda f: False, 19584),
        ("both, nothing open", "both", lambda f: False, 17616)):
    doc = block()
    made = add(doc, F.ShellFeature(), thickness="2", direction=way,
               refs=refs(doc, "face", picked))
    is_(doc, name, want, made)
    check("  in the file only when it is not inside",
          ("direction" in made.to_dict()) == (way != "inside"))

print("the window")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.show()


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win.new_document(prompt=False)
block(win.document)
pump()
lid = refs(win.document, "face", top)
win.new_feature(F.ShellFeature)
pump()
d = win._active_dialog
check("the window opens on Inside", d.direction.value() == "inside")
d.feature.refs = lid
d.thickness.set_text("2")
d.direction.set_value("outside")
d.commit()
pump()
made = win.document.features[-1]
check("OK keeps the one chosen", made.direction == "outside"
      and abs(kernel.volume(win.document.shape) - 13952) < .02,
      kernel.volume(win.document.shape))
win.edit_feature(made.id)
pump()
check("opened again it is as it was",
      win._active_dialog.direction.value() == "outside")
win._active_dialog.cancel()
pump()

print()
print("FAILED: %s" % FAILS if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
