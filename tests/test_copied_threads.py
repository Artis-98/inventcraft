"""The copies of a tapped hole, by a pattern or a mirror, are noted by their
thread like the first one."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import threads, views  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    HoleFeature, MirrorFeature, PatternFeature, PrimitiveFeature,
    SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402

FAILS = []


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


def notes(doc):
    errors = [f.error for f in doc.features if f.error]
    return errors or sorted(n[0] for n in views.hole_notes(
        doc.shape, (0, 0, 1), (0, 1, 0), threads=threads.callouts_of(doc)))


THREAD = "M4x0.7 THRU (\u00d83.3)"
row = dict(mode="rectangular", count1="3", spacing1="20", dir1="X",
           count2="2", spacing2="30", dir2="Y")
doc, hole = part()
doc.add_feature(PatternFeature(parents=[hole.id], **row))
doc.rebuild()
check("a pattern of six", notes(doc) == ["6x " + THREAD], notes(doc))
for f in doc.features:
    if f.type_name == "pattern":
        pattern = f
doc.add_feature(MirrorFeature(plane="YZ", scope="features",
                              parents=[hole.id]))
doc.rebuild()
check("and a mirror of the first", notes(doc) == ["7x " + THREAD], notes(doc))

doc, hole = part(at=(-20, -15))
doc.add_feature(PatternFeature(parents=[hole.id], mode="circular",
                               count1="4", axis="Z"))
doc.rebuild()
check("round an axis", notes(doc) == ["4x " + THREAD], notes(doc))

doc, hole = part(through=False, depth="10", thread_depth="8")
doc.add_feature(MirrorFeature(plane="YZ", scope="features",
                              parents=[hole.id]))
doc.rebuild()
check("a blind one mirrored, as deep",
      notes(doc) == ["2x M4x0.7 DEPTH 8 (\u00d83.3 DEPTH 10)"], notes(doc))
doc.add_feature(PatternFeature(parents=[doc.features[-1].id],
                               mode="rectangular", count1="2",
                               spacing1="30", dir1="Y"))
doc.rebuild()
check("a pattern of a mirror", notes(doc)
      == ["3x M4x0.7 DEPTH 8 (\u00d83.3 DEPTH 10)"], notes(doc))
folder = tempfile.mkdtemp()
doc.save(os.path.join(folder, "p.icpart"))
again = Document.load(os.path.join(folder, "p.icpart"))
check("and after saving and opening", notes(again) == notes(doc),
      notes(again))

doc, hole = part(wide="50")
doc.add_feature(MirrorFeature(plane="YZ", scope="body"))
doc.rebuild()
check("the whole part mirrored", notes(doc) == ["2x " + THREAD], notes(doc))

# a plain hole of the same size beside them stays plain
doc, hole = part()
f = SketchFeature()
f.sketch = Sketch(STANDARD_PLANES["XY"], "S2")
f.sketch.add_circle((30, 15), 1.0)
doc.add_feature(f)
doc.add_feature(HoleFeature(sketch_id=f.id, diameter="3.3"))
doc.add_feature(PatternFeature(parents=[hole.id], mode="rectangular",
                               count1="2", spacing1="20", dir1="X"))
doc.rebuild()
check("a plain hole stays plain", notes(doc)
      == ["2x " + THREAD, "\u00d83.3 THRU, M4 tap drill"], notes(doc))
sys.exit(1 if FAILS else 0)
