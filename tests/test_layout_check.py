"""Check Layout: text run off the sheet, and a view's label on one of its
dimensions, are found (no window needed)."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventcraft.core import drawing as dwg, manual  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


doc = dwg.DrawingDocument()
sheet = doc.add_sheet("A3", dwg.LANDSCAPE)
check("an empty sheet is fine", manual.overlaps(doc) == [])

# a note whose text runs past the right border of an A3 (420 wide)
note = dwg.Annotation(id=doc.new_id() if hasattr(doc, "new_id") else 901,
                      kind=dwg.NOTE, view=0, points=[[380.0, 150.0]],
                      text="2x 4 THRU CBORE 8 DEPTH 50")
sheet.annotations.append(note)
found = manual.overlaps(doc)
check("a note off the edge is found", any(
    "edge of the sheet" in f[2] for f in found), found)
note.points = [[200.0, 150.0]]
check("moved in, it is not", not any(
    "edge of the sheet" in f[2] for f in manual.overlaps(doc)))
sheet.annotations.remove(note)

# a view with its label under it, and a dimension right where it sits
view = dwg.View(kind=dwg.BASE, orientation="front", scale=1.0, x=200.0,
                y=150.0, label_visible=True)
view.id = 77
view.projection = SimpleNamespace(box=(-30.0, -20.0, 30.0, 20.0))
sheet.views.append(view)
dim = dwg.Annotation(id=78, kind=dwg.LINEAR, view=77,
                     points=[[-30.0, -20.0], [30.0, -20.0]],
                     offset=[0.0, -6.0])
sheet.annotations.append(dim)
found = manual.overlaps(doc)
check("a label on a dimension is found", any(
    "label of view" in f[1] for f in found), found)
dim.offset = [0.0, 30.0]
dim.points = [[-30.0, 20.0], [30.0, 20.0]]
check("a dimension above the view leaves it be", not any(
    "label of view" in f[1] for f in manual.overlaps(doc)))

# placed too far right, it is slid back in
far = dwg.Annotation(id=99, kind=dwg.NOTE, view=0, points=[[395.0, 150.0]],
                     text="BEND  DIR  ANGLE  RADIUS  LENGTH")
sheet.annotations.append(far)
check("keep_on_sheet moves it", manual.keep_on_sheet(sheet, far))
check("and then it is inside", not any(
    "edge of the sheet" in f[2] for f in manual.overlaps(doc)),
    far.points)
check("left alone when it fits", not manual.keep_on_sheet(sheet, far))

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
