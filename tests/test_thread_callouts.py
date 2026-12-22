"""Threads by name on drawings: a tapped hole reads M8x1.25 DEPTH 12, its
drill after it, in hole notes, hole tables, automatic dimensions and 3D
notes, and is drawn as a thread."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import (                                 # noqa: E402
    annotations, autodim, fileformat, hlr, kernel, threads)
from inventcraft.core import drawing as dwg, views               # noqa: E402
from inventcraft.core.document import Document                   # noqa: E402
from inventcraft.core.features import (                          # noqa: E402
    HoleFeature, PrimitiveFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch      # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


doc = Document()
plate = PrimitiveFeature(kind="box", a="100", b="60", c="20")
doc.add_feature(plate)
doc.rebuild()
box = kernel.bounding_box(doc.shape)


def drill(at, **fields):
    f = SketchFeature()
    f.sketch = Sketch(STANDARD_PLANES["XY"], "S")
    for x, y in at:
        f.sketch.add_circle((x, y), 1.0)
    doc.add_feature(f)
    hole = HoleFeature(sketch_id=f.id, **fields)
    doc.add_feature(hole)
    report = doc.rebuild()
    check("%s built" % (fields.get("size") or "plain"),
          not [x for x in doc.features if getattr(x, "error", "")],
          [x.error for x in doc.features])
    return hole


cx, cy = (box[0] + box[3]) / 2, (box[1] + box[4]) / 2
up = box[2] > -1e-6         # the plate stands on XY: drill up into it
blind = drill([(cx - 30, cy), (cx - 30, cy + 15)], hole_type="tapped",
              size="M8", through=False, depth="16", thread_depth="12",
              process="machine")
drill([(cx, cy)], hole_type="tapped", size="M6", through=True)
drill([(cx + 20, cy)], hole_type="tapped", size="M5", through=True,
      thread_depth="10")
plain = drill([(cx + 35, cy)], diameter="6.8", through=True, size="M3")

print("the feature")
check("a thread in each hole, 12 deep",
      len(blind.marks) == 2 and all(
          abs(threads.Mark.from_list(m).length - 12) < 1e-6
          for m in blind.marks), blind.marks)
check("inside", all(threads.Mark.from_list(m).internal for m in blind.marks))

print("hole notes")
at = (0, 0, 1), (0, 1, 0)
called = threads.callouts_of(doc)
notes = sorted(n[0] for n in views.hole_notes(doc.shape, *at, threads=called))
check("by their threads", notes == sorted([
    "2x M8x1.25 DEPTH 12 (Ø6.8 DEPTH 16)", "M6x1 THRU (Ø5)",
    "M5x0.8 DEPTH 10 (Ø4.2 THRU)", "Ø6.8 THRU, M8 tap drill"]), notes)
notes = [n[0] for n in views.hole_notes(doc.shape, *at, threads=called,
                                        infer_fasteners=False)]
check("known threads are not guesses", any("M6x1" in n for n in notes)
      and "Ø6.8 THRU" in notes, notes)
check("the size for a tag to stand clear",
      views.hole_size("M8x1.25 DEPTH 12 (Ø6.8 DEPTH 16)") == 6.8
      and views.hole_size("M16x2 THRU") == 16.0
      and views.hole_size("Ø8 THRU") == 8.0)
flat = threads.callouts_of(doc, by_size=True)
check("a flat pattern goes by size, but not when a plain hole has it",
      sorted(c.text for c in flat) == ["M5x0.8", "M6x1"], flat)

print("saved and opened")
folder = tempfile.mkdtemp()
path = os.path.join(folder, "plate.icpart")
doc.save(path)
again = Document.load(path)
hole = next(f for f in again.features if f.id == blind.id)
check("thread and depth kept", hole.thread_depth == "12"
      and hole.marks == blind.marks)
old = Document.load(path)
for f in old.features:
    if f.type_name == "hole":
        f.marks = []
notes = [n[0] for n in views.hole_notes(
    doc.shape, *at, threads=threads.callouts_of(old))]
check("an older file's tapped hole still by its thread",
      any(n.startswith("M6x1 THRU") for n in notes), notes)

print("a drawing")
sheet_doc = dwg.DrawingDocument()
sheet_doc.path = os.path.join(folder, "d.icdraw")
sheet = sheet_doc.add_sheet("A3")
view = dwg.View(kind=dwg.BASE, orientation="top", scale=1.0, x=140.0,
                y=190.0)
view.ref = fileformat.ComponentRef(
    path=fileformat.relative_path(path, folder), name="plate.icpart")
sheet_doc.add_view(sheet, view)
table = dwg.PartsList(view=view.id, kind="holes")
sheet.parts_lists.append(table)
gen = views.Generator()
gen.rebuild(sheet_doc, folder)
if os.environ.get("IC_CALLOUT_SHOT"):
    sheet_doc.save(os.path.join(os.environ["IC_CALLOUT_SHOT"],
                                "callouts.icdraw"))
    doc.save(os.path.join(os.environ["IC_CALLOUT_SHOT"], "plate.icpart"))
words = [r.extra["DESCRIPTION"] for r in table.rows]
check("the hole table", words.count("M8x1.25 DEPTH 12 (Ø6.8 DEPTH 16)") == 2
      and len(words) == 5, words)
check("tags as wide as the bore", all(float(r.extra["_r"]) > 0
                                      for r in table.rows))
made = [a.text for a in autodim.for_view(sheet_doc, sheet, view, gen)]
check("automatic dimensions", any("M8x1.25" in (t or "") for t in made),
      made)

print("its thread drawn")


def arcs(orientation, hidden):
    direction, up = hlr.ORIENTATIONS[orientation]
    return [line.kind for line in hlr.thread_lines(
        threads.marks_of(doc), direction, up, hidden=hidden,
        shape=doc.shape)]


check("from the side it is drilled: every thread",
      arcs("bottom", False) == [hlr.THREAD] * 4, arcs("bottom", False))
check("from the other: only the one right through",
      arcs("top", False) == [hlr.THREAD], arcs("top", False))
check("the rest hidden, when hidden lines are on",
      sorted(arcs("top", True)) == sorted([hlr.THREAD] + [hlr.HIDDEN] * 3),
      arcs("top", True))

print("a note in 3D")
bore = next(f for f in kernel.faces(doc.shape)
            if (threads.mark_for_face(f) or threads.Mark(
                (0, 0, 0), (0, 0, 1), 0, 0, 0)).radius == 2.5)
refs, kinds = annotations.capture(doc.shape, [bore])
note = annotations.ModelAnnotation(kind=annotations.HOLE, refs=refs,
                                   ref_kinds=kinds)
annotations.evaluate(note, doc.shape, doc)
check("by its thread too", "M6x1 THRU" in note.display, note.display)

print("too deep")
blind.thread_depth = "30"
doc.rebuild()
check("a thread deeper than its hole is refused",
      "deeper" in str(getattr(blind, "error", "")),
      getattr(blind, "error", ""))

print()
print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
