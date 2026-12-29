"""The threads on the copies of a tapped hole or a threaded shaft are drawn
like the first one: in the model, on paper and in an assembly."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import drawing as dwg, fileformat, hlr  # noqa: E402
from inventcraft.core import kernel, threads, views, workers  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    HoleFeature, MirrorFeature, PatternFeature, PrimitiveFeature,
    SketchFeature, ThreadFeature)
from inventcraft.core.naming import RefSet  # noqa: E402
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402

FAILS = []
workers.pool = lambda: None         # drawn here, as an agent's are
folder = tempfile.mkdtemp()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def part(at=(-30, -15), wide="100", **hole):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a=wide, b="60", c="20",
                                     origin=("-50", "-30", "0")))
    doc.rebuild()
    f = SketchFeature()
    f.sketch = Sketch(STANDARD_PLANES["XY"], "S")
    f.sketch.add_circle(at, 1.0)
    doc.add_feature(f)
    made = HoleFeature(sketch_id=f.id, **dict(dict(
        hole_type="tapped", size="M4", process="machine"), **hole))
    doc.add_feature(made)
    doc.rebuild()
    return doc, made


def errors(doc):
    return [f.error for f in doc.features if f.error]


def where(marks):
    """The middle of each thread, and how long it is."""
    return sorted(tuple(round(o + d * m.length / 2, 2) + 0.0 for o, d in
                        zip(m.origin, m.axis)) + (round(m.length, 2),)
                  for m in marks)


def drawn(doc):
    return errors(doc) or where(threads.marks_of(doc))


# rows of six, and saved, opened and read without building it
doc, hole = part()
row = PatternFeature(parents=[hole.id], mode="rectangular", count1="3",
                     spacing1="20", dir1="X", count2="2", spacing2="30",
                     dir2="Y")
doc.add_feature(row)
doc.rebuild()
six = sorted((x, y, 10.0, 20.0) for x in (-30.0, -10.0, 10.0)
             for y in (-15.0, 15.0))
check("a pattern of six", drawn(doc) == six, drawn(doc))
check("each at its pitch, inside", all(
    m.internal and abs(m.pitch - 0.7) < 1e-9 and abs(m.radius - 1.65) < 1e-6
    for m in threads.marks_of(doc)))
path = doc.save(os.path.join(folder, "plate"))
check("read from its file", where(threads.marks_in_file(path)) == six,
      where(threads.marks_in_file(path)))
again = Document.load(path)
check("opened again", drawn(again) == six, drawn(again))
picture = threads.picture(threads.marks_of(doc))
one = kernel.bounding_box(picture)
check("drawn as one picture, a helix and two rings in each",
      len(kernel.explore(picture, kernel.TopAbs_WIRE)) == 18)
check("standing where the holes are", all(
    abs(a - b) < 0.05 for a, b in zip(one, (-31.65, -16.65, 0, 11.65, 16.65,
                                            20))), one)
row.count1 = "2"
doc.rebuild()
check("fewer copies, fewer threads", len(threads.marks_of(doc)) == 4)
row.suppressed = True
doc.rebuild()
check("none of a suppressed pattern", len(threads.marks_of(doc)) == 1)
row.suppressed = False
doc.rollback_index = 2
doc.rebuild()
check("none before the hole is made", threads.marks_of(doc) == [],
      drawn(doc))
doc.rollback_index = None

# a file from before keeps its first thread, and only that, until it is
# saved again
opened = fileformat.read(path)
opened.geometry.pop("copied_threads")
old = fileformat.write(os.path.join(folder, "old"), "part", opened.geometry,
                       units="mm")
check("an old file read", len(threads.marks_in_file(old)) == 1)
check("and opened", drawn(Document.load(old)) == six)

# copies in the air have none, through more metal it is longer
doc, hole = part()
doc.add_feature(PatternFeature(parents=[hole.id], mode="rectangular",
                               count1="6", spacing1="22", dir1="X"))
doc.rebuild()
check("none in the air", drawn(doc) == [
    (x, -15.0, 10.0, 20.0) for x in (-30.0, -8.0, 14.0, 36.0)], drawn(doc))
doc, hole = part()
doc.add_feature(PrimitiveFeature(kind="box", a="50", b="60", c="35",
                                 origin=("0", "-30", "0")))
doc.features.insert(1, doc.features.pop())
doc.add_feature(MirrorFeature(plane="YZ", scope="features",
                              parents=[hole.id]))
doc.rebuild()
through = doc.last_report.ok and threads._reach(
    threads.Mark((30.0, -15.0, 0.0), (0.0, 0.0, 1.0), 1.65, 20.0, 0.7),
    threads._round_faces(doc.shape))
check("as long as the copy's own hole", drawn(doc) == [
    (-30.0, -15.0, 10.0, 20.0), (30.0, -15.0, round(
        sum(through) / 2, 2), round(through[1] - through[0], 2))],
    (drawn(doc), through))

# blind, mirrored, and that mirrored again; and round an axis
doc, hole = part(through=False, depth="10", thread_depth="8")
first = threads.marks_of(doc)
mirror = MirrorFeature(plane="YZ", scope="features", parents=[hole.id])
doc.add_feature(mirror)
doc.add_feature(PatternFeature(parents=[mirror.id], mode="rectangular",
                               count1="2", spacing1="30", dir1="Y"))
doc.rebuild()
x, y, z, long = where(first)[0]
check("a blind one, a pattern of its mirror", drawn(doc) == sorted(
    [(x, y, z, long), (-x, y, z, long), (-x, y + 30, z, long)])
      and long == 8.0, drawn(doc))
check("cut from the same side", len({m.axis[2] > 0 for m in
                                     threads.marks_of(doc)}) == 1)
doc, hole = part(at=(-20, -15))
doc.add_feature(PatternFeature(parents=[hole.id], mode="circular",
                               count1="4", axis="Z"))
doc.rebuild()
check("round an axis", [m[:2] for m in drawn(doc)] == [
    (-20.0, -15.0), (-15.0, 20.0), (15.0, -20.0), (20.0, 15.0)], drawn(doc))
doc, hole = part(wide="50")
doc.add_feature(MirrorFeature(plane="YZ", scope="body"))
doc.rebuild()
check("the whole part mirrored", [m[0] for m in drawn(doc)]
      == [-30.0, 30.0], drawn(doc))
doc, hole = part(at=(0, 0))
doc.add_feature(MirrorFeature(plane="YZ", scope="features",
                              parents=[hole.id]))
doc.rebuild()
check("one mirrored onto itself is one", len(threads.marks_of(doc)) == 1)

# a threaded pin, with its copies
doc = Document()
doc.add_feature(PrimitiveFeature(kind="box", a="80", b="20", c="5"))
pin = PrimitiveFeature(kind="cylinder", a="4", b="20",
                       origin=("10", "10", "5"))
doc.add_feature(pin)
doc.rebuild()
f = ThreadFeature(designation="M8", diameter=8.0, pitch=1.25)
f.refs = RefSet()
f.refs.capture_from(doc.shape, "face", [
    s for s in kernel.faces(doc.shape)
    if (threads.mark_for_face(s) or threads.Mark((), (), 0, 0, 0)).radius
    == 4.0])
doc.add_feature(f)
doc.add_feature(PatternFeature(parents=[pin.id, f.id], mode="rectangular",
                               count1="3", spacing1="20", dir1="X"))
doc.rebuild()
check("three threaded pins", [m[0] for m in drawn(doc)]
      == [10.0, 30.0, 50.0] and not any(m.internal for m in
                                        threads.marks_of(doc)), drawn(doc))


# on paper: three quarters of a circle on each hole, in a drawing made
# now; one made before keeps its lines until it is updated
def circles(view):
    return sum(1 for line in view.projection.lines
               if line.kind in (hlr.THREAD, hlr.HIDDEN)
               and len(line.points) == 55)


doc = dwg.DrawingDocument()
doc.path = os.path.join(folder, "d.icdraw")
sheet = doc.add_sheet("A3")
base = dwg.View(kind=dwg.BASE, orientation="top", scale=1.0, x=120, y=150)
base.ref = fileformat.ComponentRef(path=os.path.basename(path), name="p")
doc.add_view(sheet, base)
views.Generator().rebuild(doc, folder)
check("six circles on paper", circles(base) == 6, circles(base))
kept = [line for line in base.projection.lines if len(line.points) == 55]
for line in kept[1:]:
    base.projection.lines.remove(line)
doc.save(doc.path)
old = dwg.DrawingDocument.load(doc.path)
view = old.active().view(base.id)
gen = views.Generator()
gen.rebuild(old, folder)
check("a drawing of before looks as it was saved", circles(view) == 1,
      circles(view))
gen.rebuild(old, folder, force=True)
check("updated, it has all six", circles(view) == 6, circles(view))

print()
print("%d FAILURES" % len(FAILS) if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
