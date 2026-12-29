"""A countersunk hole's note says its countersink, and no longer that it is
a tap's drill; a chamfer round a hole is not called one."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from inventcraft.core import kernel, threads, views  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    HoleFeature, MirrorFeature, PrimitiveFeature, SketchFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def part(*holes):
    doc = Document()
    doc.add_feature(PrimitiveFeature(kind="box", a="100", b="60", c="20",
                                     origin=("-50", "-30", "0")))
    doc.rebuild()
    for at, fields in holes:
        f = SketchFeature()
        f.sketch = Sketch(STANDARD_PLANES["XY"], "S")
        f.sketch.add_circle(at, 1.0)
        doc.add_feature(f)
        doc.add_feature(HoleFeature(sketch_id=f.id, **fields))
    doc.rebuild()
    return doc


def notes(doc):
    return [f.error for f in doc.features if f.error] or sorted(
        n[0] for n in views.hole_notes(
            doc.shape, (0, 0, 1), (0, 1, 0),
            threads=threads.callouts_of(doc)))


forming = dict(hole_type="forming", size="M3", process="print")
doc = part(((-30, 0), forming), ((30, 0), dict(diameter="2.6")))
check("forming pilot and equal plain bore stay separate", notes(doc) == [
    "M3 thread forming THRU (Ø2.6)", "Ø2.6 THRU, M2 clearance"], notes(doc))
doc = part(((0, 0), dict(forming, process="machine", through=False, depth="8")))
check("machined forming pilot keeps its depth",
      notes(doc) == ["M3 thread forming DEPTH 8 (Ø2.5)"], notes(doc))

SUNK = dict(hole_type="countersink", diameter="5", cb_diameter="10",
            cs_angle="90")
for reverse in (False, True):
    for field, a, b, expected in (
            ("cs_angle", SUNK, dict(SUNK, cs_angle="82"),
             ["Ø5 THRU  CSK Ø10 X 82°", "Ø5 THRU  CSK Ø10 X 90°"]),
            ("opening", SUNK, dict(SUNK, cb_diameter="11"),
             ["Ø5 THRU  CSK Ø10 X 90°", "Ø5 THRU  CSK Ø11 X 90°"]),
            ("depth", dict(SUNK, through=False, depth="10"),
             dict(SUNK, through=False, depth="12"),
             ["Ø5 DEPTH 10  CSK Ø10 X 90°", "Ø5 DEPTH 12  CSK Ø10 X 90°"]),
            ("thread", dict(diameter="5"),
             dict(hole_type="tapped", size="M6", process="machine"),
             ["M6x1 THRU (Ø5)", "Ø5 THRU, M6 tap drill"])):
        pair = [((-30, 0), a), ((30, 0), b)]
        got = notes(part(*(pair[::-1] if reverse else pair)))
        check("separate %s, reversed=%s" % (field, reverse), got == expected, got)

doc = part(((-30, 0), SUNK))
check("right through", notes(doc)
      == ["\u00d85 THRU  CSK \u00d810 X 90\u00b0"], notes(doc))
doc.add_feature(MirrorFeature(plane="YZ", scope="features",
                              parents=[doc.features[-1].id]))
doc.rebuild()
check("and its mirror", notes(doc)
      == ["2x \u00d85 THRU  CSK \u00d810 X 90\u00b0"], notes(doc))
doc = part(((-30, 0), dict(SUNK, through=False, depth="12", tip="118",
                           cs_angle="82")))
check("blind, as deep as it was drilled", notes(doc)
      == ["\u00d85 DEPTH 12  CSK \u00d810 X 82\u00b0"], notes(doc))
doc = part(((-30, 0), dict(SUNK, diameter="5.5")))
check("still a screw's clearance", notes(doc)
      == ["\u00d85.5 THRU  CSK \u00d810 X 90\u00b0, M5 clearance"], notes(doc))
doc = part(((-30, 0), SUNK), ((0, 0), dict(diameter="5")),
           ((30, 0), dict(hole_type="tapped", size="M6", process="machine")))
check("a plain and a tapped one beside it", notes(doc) == sorted([
    "\u00d85 THRU  CSK \u00d810 X 90\u00b0", "\u00d85 THRU, M6 tap drill",
    "M6x1 THRU (\u00d85)"]), notes(doc))
BORED = dict(hole_type="counterbore", cb_diameter="10", cb_depth="4")
doc = part(((-30, 0), dict(BORED, diameter="5")),
           ((0, 0), dict(BORED, diameter="5.5")), ((30, 0), dict(diameter="5")))
check("a counterbored one is not for a tap either", notes(doc) == sorted([
    "\u00d85 THRU  CBORE \u00d810 DEPTH 4",
    "\u00d85.5 THRU  CBORE \u00d810 DEPTH 4, M5 clearance",
    "\u00d85 THRU, M6 tap drill"]), notes(doc))
doc = part(((-30, 0), SUNK), ((0, 0), dict(diameter="5")),
           ((30, 0), dict(hole_type="tapped", size="M6", process="machine")))
# a chamfer of one millimetre round that plain hole
eased = kernel.boolean(doc.shape, kernel.cone(
    3.5, 2.5, 1.0, (0, 0, 0), (0, 0, 1)), "cut")
said = sorted(n[0] for n in views.hole_notes(
    eased, (0, 0, 1), (0, 1, 0), threads=threads.callouts_of(doc)))
check("a chamfer is not called out", "\u00d85 THRU, M6 tap drill" in said
      and sum("CSK" in s for s in said) == 1, said)
sys.exit(1 if FAILS else 0)
