"""0.6.0 batches 1 to 6 on real models: every new map, check and
generator run on a copy of the walking excavator and its parts, timed,
every crash caught; and every new feature saved, opened again and
rebuilt.

    python tools/stress_060.py [--quick]

Prints one line per run and a summary: what failed, what was slow.
Nothing in the repository is changed: it works on a copy in a temp
folder.
"""
from __future__ import annotations

import glob
import math
import os
import shutil
import sys
import tempfile
import time
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from inventcraft.core import (asmcheck, asmtools, content, generators as g,  # noqa
                        inspection as ins, kernel, printjoints as pj,
                        printfeatures as pf)
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

QUICK = "--quick" in sys.argv
RESULTS = []
SLOW = 20.0


def run(what, fn):
    t = time.perf_counter()
    try:
        got = fn()
        dt = time.perf_counter() - t
        RESULTS.append((what, "ok", dt, ""))
        print("ok    %6.2fs  %s" % (dt, what), flush=True)
        return got
    except Exception as exc:                            # noqa: BLE001
        dt = time.perf_counter() - t
        RESULTS.append((what, "FAIL", dt, "%s: %s" % (type(exc).__name__,
                                                      exc)))
        print("FAIL  %6.2fs  %s\n      %s" % (dt, what, "".join(
            traceback.format_exception_only(type(exc), exc)).strip()),
            flush=True)
        traceback.print_exc(limit=3)
        return None


WORK = tempfile.mkdtemp(prefix="ic_stress060_")
src = os.path.join(ROOT, "examples", "walking-excavator")
EX = os.path.join(WORK, "excavator")
shutil.copytree(src, EX)

# ------------------------------------------------------------- parts
parts = sorted(p for p in glob.glob(os.path.join(EX, "**", "*.icpart"),
                                    recursive=True)
               if "OldVersions" not in p)
pick = parts[::max(1, len(parts) // (8 if QUICK else 24))]
print("%d parts, trying %d" % (len(parts), len(pick)))
for path in pick:
    name = os.path.basename(path)
    doc = run("open and build %s" % name,
              lambda: (lambda d: (d.rebuild(), d)[1])(Document.load(path)))
    if doc is None or doc.shape is None:
        continue
    shape = doc.shape
    faces = kernel.faces(shape)
    run("%s: readout of 1, 2, 5 faces" % name, lambda: [
        ins.readout(faces[:k]) for k in (1, 2, 5)])
    if len(faces) > 1:
        run("%s: named measure" % name,
            lambda: ins.named(faces[0], faces[-1]))
    box = kernel.bounding_box(shape)
    mid = [(box[k] + box[k + 3]) / 2 for k in range(3)]
    run("%s: section at the middle" % name,
        lambda: ins.section(shape, mid, (0, 0, 1)))
    run("%s: draft" % name, lambda: ins.draft(shape, (0, 0, 1)))
    run("%s: curvature" % name, lambda: ins.curvature(shape))
    run("%s: zebra" % name, lambda: ins.zebra(shape, (1, 1, -1),
                                              up=(0, 0, 1)))
    run("%s: wall thickness" % name, lambda: ins.thickness(shape, 2.0))
    run("%s: faces against itself" % name, lambda: (
        lambda r: None if not r["new"] and not r["gone"] else
        (_ for _ in ()).throw(AssertionError(r["lines"])))(
            ins.face_changes(shape, shape)))
    run("%s: contents in and out" % name, lambda: (
        ins.set_contents(doc, "Filament", "1 kg"),
        doc.mass_properties()["mass_g"],
        ins.set_contents(doc, "", 0)))

# --------------------------------------------------------- assemblies
asms = sorted(glob.glob(os.path.join(EX, "subassemblies", "*.icasm")))
asms.append(os.path.join(EX, "Walking Excavator.icasm"))
if QUICK:
    asms = asms[:3]
for path in asms:
    name = os.path.basename(path)
    a = run("open and build %s" % name,
            lambda: (lambda d: (d.rebuild(), d)[1])(
                AssemblyDocument.load(path)))
    if a is None:
        continue
    for check, kw in (("interference", {"budget": 120.0}),
                      ("clearance", {"threshold": 0.5}),
                      ("play", {}), ("order", {}), ("tool_access", {}),
                      ("fasteners", {}), ("tip_over", {}), ("thermal", {})):
        rep = run("%s: %s" % (name, check),
                  lambda: asmcheck.CHECKS[check](a, **kw))
        if rep is not None:
            print("      %d finding(s), %d fault(s)" % (len(rep.findings),
                                                       len(rep.faults)))
    driven = next((c for c in a.constraints
                   if str(c.offset or "").strip() not in ("", "0")), None)
    if driven is not None:
        try:
            v = float(driven.offset)
        except ValueError:
            v = None
        if v is not None:
            run("%s: motion sweep of %s" % (name, driven.name),
                lambda: asmcheck.sweep(a, driven.id, v, v + 5.0, 4))
    run("%s: ports of every component" % name, lambda: [
        asmtools.ports_of(a, o) for o in a.active()])

# --------------------------------------------------------- generators
print("generators")
for shaft in (3, 5, 8, 10, 12, 15, 17, 20, 25, 30, 35):
    run("bearings for a %d mm shaft" % shaft,
        lambda: g.choose_bearing(shaft, 500, 100, 1500, 20000))
for name in ("608", "6204", "6305", "16005", "6007"):
    run("bearing part %s" % name, lambda: g.bearing_part(name))
for m, z in ((0.5, 12), (1, 17), (1, 40), (2, 25), (1.5, 60)):
    run("spur gear m%g z%d" % (m, z), lambda: g.spur_gear(m, z, 6, 4))
for t in (12, 16, 20, 36, 60):
    run("pulley %dT" % t, lambda: g.pulley(t, 5))
for spec in ((0.5, 6, 20, 6), (1, 10, 30, 8), (2, 20, 60, 10)):
    run("spring %s" % (spec,), lambda: g.Spring(*spec).part())
run("shaft and its check", lambda: g.Shaft(
    [(15, 12), (40, 15), (100, 20), (15, 12)]).check(
        (10, 160), [(80, 200, -900)], 15.0))

# --------------------------------------------- bolted joints in an assembly
print("bolted joints")


def plate(name, w, d, t, holes, material):
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, [(0, 0), (w, 0), (w, d),
                                              (0, d)], t, holes=holes)
    doc.material = material
    doc.rebuild()
    p = os.path.join(WORK, name + ".icpart")
    doc.save(p)
    return p


for size, clear, tap in (("M3", 3.4, 2.5), ("M4", 4.5, 3.3),
                         ("M5", 5.5, 4.2), ("M6", 6.6, 5.0),
                         ("M8", 9.0, 6.8), ("M10", 11.0, 8.5)):
    def joint():
        holes = [((15, 15), clear), ((45, 15), clear)]
        top = plate("Top %s" % size, 60, 30, 6, holes, "PLA")
        blk = plate("Block %s" % size, 60, 30, 25,
                    [((15, 15), tap), ((45, 15), tap)], "Aluminium 6061")
        a = AssemblyDocument()
        a.path = os.path.join(WORK, "joint %s.icasm" % size)
        a.save(a.path)
        ob, ot = a.place(blk), a.place(top)
        a.rebuild()
        mouths = [p.name for p in asmtools.ports_of(a, ot)
                  if p.kind == "bore" and p.direction[2] > 0.5]
        bottoms = [p.name for p in asmtools.ports_of(a, ot)
                   if p.kind == "bore" and p.direction[2] < -0.5]
        tops = [p.name for p in asmtools.ports_of(a, ob)
                if p.kind == "bore" and p.direction[2] > 0.5]
        asmtools.connect(a, ot.id, bottoms[0], ob.id, tops[0])
        asmtools.connect(a, ot.id, bottoms[1], ob.id, tops[1])
        a.rebuild()
        js = g.insert_fasteners(a, ot.id, mouths[0])
        a.rebuild()
        rep = asmcheck.fastener_check(a)
        bad = [f.text for f in rep.findings if f.level == "fault"]
        if bad or len(js) != 2:
            raise AssertionError(bad or "%d joints" % len(js))
        inter = asmcheck.interference(a)
        if inter.faults:
            raise AssertionError(inter.lines())
        a.save(a.path)
        again = AssemblyDocument.load(a.path)
        again.rebuild()
        if len(again.occurrences) != len(a.occurrences):
            raise AssertionError("not the same after saving")
        return js[0].lines()
    run("Insert Fasteners %s, checked, saved and opened" % size, joint)

# --------------------------- every new feature saved, opened and rebuilt
print("print features saved and opened again")
from inventcraft.core.features import SketchFeature  # noqa: E402
from inventcraft.core.sketch import Sketch  # noqa: E402


def round_trip(cls, draw, **kw):
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, [(0, 0), (60, 0), (60, 40),
                                              (0, 40)], 10)
    sk = Sketch(content._xy(10), "S")
    draw(sk)
    sf = SketchFeature(name="S")
    sf.sketch = sk
    doc.add_feature(sf)
    doc.add_feature(cls(sketch_id=sf.id, **kw))
    doc.rebuild()
    v = kernel.volume(doc.shape)
    p = os.path.join(WORK, "%s.icpart" % cls.type_name)
    doc.save(p)
    back = Document.load(p)
    back.rebuild()
    bad = [f.name for f in back.features if getattr(f, "error", None)]
    if bad or abs(kernel.volume(back.shape) - v) > 1e-3 * v:
        raise AssertionError(bad or "volume changed")


line = lambda s: s.add_line((5, 20), (55, 20))                  # noqa: E731
pt = lambda s: s.add_point(30, 20)                               # noqa: E731
for cls, draw, kw in (
        (pj.TabSlotFeature, line, {"kind": "slot"}),
        (pj.TBoltPocketFeature, pt, {"angle": "90"}),
        (pj.DovetailFeature, line, {"kind": "groove"}),
        (pj.FingerJointFeature, line, {"side": "b"}),
        (pj.RestFeature, lambda s: s.add_circle((30, 20), 8),
         {"draft": "5"}),
        (pj.TwistLockFeature, pt, {"kind": "socket", "diameter": "16"}),
        (pf.SnapFitFeature, pt, {"style": "nub"})):
    run("%s saved and opened" % cls.__name__,
        lambda: round_trip(cls, draw, **kw))

# ----------------------------------------------------------- the summary
fails = [r for r in RESULTS if r[1] == "FAIL"]
slow = sorted((r for r in RESULTS if r[2] > SLOW), key=lambda r: -r[2])
print("\n%d runs, %d failed, %d over %ds" % (len(RESULTS), len(fails),
                                            len(slow), SLOW))
for what, _s, dt, why in fails:
    print("FAILED  %s\n        %s" % (what, why))
for what, _s, dt, _w in slow:
    print("SLOW    %6.1fs  %s" % (dt, what))
shutil.rmtree(WORK, ignore_errors=True)
sys.exit(1 if fails else 0)
