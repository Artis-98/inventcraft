"""A drawing's small things as Inventor has them under ISO: a dimension's
arrow comes out the size its style says, 2.5 by 1.0; the value of a
diameter or a radius lies along its leader; a hole's note goes whole with
its hole."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                      # noqa: E402

from inventcraft.core import drawing as dwg, hlr                  # noqa: E402
from inventcraft.core import manual, views as viewgen                     # noqa: E402
from inventcraft.core.document import Document                    # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature       # noqa: E402
from inventcraft.ui import sheetpaint                             # noqa: E402
from inventcraft.ui.main_window import MainWindow                 # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
folder = tempfile.mkdtemp(prefix="ic_looks_")
part = Document()
part.add_feature(PrimitiveFeature(name="Plate", kind="box",
                                  a="100", b="60", c="10"))
hole = PrimitiveFeature(name="Hole", kind="cylinder", a="8", b="10",
                        operation=CUT, origin=("50", "30", "0"))
part.add_feature(hole)
part.rebuild()
PART = part.save(os.path.join(folder, "Plate"))

win = MainWindow()
win.show()
win.new_drawing(prompt=False)
ui = win.drawing_ui


def settle(ms=300):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
    ui.refine_now(60)


settle()
doc = win.drawing
sheet = doc.active()
doc.path = os.path.join(folder, "Plate.icdraw")
view = ui.create_views({"path": PART, "scale": 1.0, "name": "Plate"},
                       *hlr.ORIENTATIONS["top"], 150.0, 150.0, [])
settle()

heads, words = [], []
real_head, real_text = sheetpaint._arrow_head, sheetpaint._text
SCALE = 10.0


def head(painter, tip, dx, dy, size):
    heads.append(size / SCALE)
    real_head(painter, tip, dx, dy, size)


def text(painter, layout, said, x, y, *a, **k):
    words.append((said, x, y, k.get("turn", 0.0)))
    real_text(painter, layout, said, x, y, *a, **k)


def painted():
    """The arrows and the words of the sheet, ten pixels to a millimetre."""
    del heads[:], words[:]
    wide, high = sheet.extent()
    image = QtGui.QImage(int(wide * SCALE), int(high * SCALE),
                         QtGui.QImage.Format_RGB32)
    image.fill(QtCore.Qt.white)
    painter = QtGui.QPainter(image)
    sheetpaint._arrow_head, sheetpaint._text = head, text
    try:
        sheetpaint.paint(painter, doc, sheet,
                         sheetpaint.Layout(SCALE, 0.0, 0.0, high))
    finally:
        sheetpaint._arrow_head, sheetpaint._text = real_head, real_text
        painter.end()


print("a dimension's arrow")
note = dwg.Annotation(kind=dwg.LINEAR, view=view.id, axis="x",
                      points=[[-50.0, 30.0], [50.0, 30.0]], offset=[0.0, 12.0])
doc.add_annotation(sheet, note)
painted()
check("2.5 on the paper, both of them",
      len(heads) == 2 and all(abs(h - 2.5) < 0.05 for h in heads), heads)
doc.styles["dimension"].arrow_size = 4.0
painted()
check("and what the style says, when it says another",
      all(abs(h - 4.0) < 0.05 for h in heads), heads)
doc.styles["dimension"].arrow_size = 2.5
sheet.annotations.remove(note)

print("a diameter's value")
for way, turn in ((30.0, 30.0), (150.0, -30.0), (-60.0, -60.0)):
    a = math.radians(way)
    rim = [8.0 * math.cos(a), 8.0 * math.sin(a)]
    note = dwg.Annotation(kind=dwg.DIAMETER, view=view.id,
                          points=[[0.0, 0.0], rim],
                          offset=[20.0 * math.cos(a), 20.0 * math.sin(a)])
    doc.add_annotation(sheet, note)
    painted()
    said = [w for w in words if "16" in w[0]]
    check("along its leader, at %d degrees" % way,
          len(said) == 1 and abs(said[0][3] - turn) < 0.01, said)
    note.offset = [0.5 * math.cos(a), 0.5 * math.sin(a)]
    painted()
    said = [w for w in words if "16" in w[0]][0]
    out = math.hypot(said[1] - view.x, said[2] - view.y)
    check("  dragged onto the circle, it keeps clear of it", out > 12.0, out)
    at = win.sheet_canvas.layout().to_device(said[1], said[2])
    check("  and is taken hold of where it is written",
          win.sheet_canvas.annotation_at(*at) == note.id)
    box = [b for _w, _v, kind, b in manual._written(doc, sheet)
           if kind == dwg.DIAMETER][0]
    check("  where the check for overlaps looks for it too",
          box[0] < said[1] < box[2] and box[1] < said[2] < box[3],
          (box, said))
    sheet.annotations.remove(note)

print("a hole's note")
shape = ui.generator.model_of(doc, sheet, view)
direction, up = ui.generator.orientation(doc, sheet, view)
middle = view.projection.centre
label, at, _n = viewgen.hole_notes(shape, direction, up, middle)[0][:3]
note = dwg.Annotation(kind=dwg.LEADER, view=view.id,
                      points=[[5.657, 5.657]], offset=[15.0, 12.0], text=label)
viewgen.tie_hole_note(note, shape, direction, up, (0.0, 0.0), middle)
doc.add_annotation(sheet, note)
painted()
before = [w for w in words if w[0] == note.text][0]
hole.origin = ("53", "28", "0")
part.rebuild()
part.save(PART)
ui.rebuild(force=True)
settle()
painted()
after = [w for w in words if w[0] == note.text][0]
check("goes whole with its hole", not note.sick and abs(after[1] - before[1] - 3.0) < 0.05
      and abs(after[2] - before[2] + 2.0) < 0.05, (before, after))

doc.modified = False
print()
print("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
