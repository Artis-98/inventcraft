"""A circle of 2 mm given a thin wall, or a fit, took the program down.

The kernel's flat offset of one whole circle of a millimetre radius or less,
made smaller, does not fail: it ends the process, with all that was not
saved.  Every feature that grows or shrinks a face comes by it: a circle as
the outline that gets smaller, or as a hole in what gets larger.  Each case
is worked out in a process of its own here, and this one looks whether it
came back and with the right body.
"""
import json
import math
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
PI = math.pi
SLOPE = (1 / 14 ** 0.5, 2 / 14 ** 0.5, 3 / 14 ** 0.5)
PLANES = {"flat": ((0, 0, 0), (0, 0, 1), (1, 0, 0)),
          "side": ((5, 6, 7), (0, -1, 0), (1, 0, 0)),
          "under": ((5, 6, 7), (0, 0, -1), (1, 0, 0)),
          "slope": ((5, 6, 7), SLOPE, (3 / 10 ** 0.5, 0, -1 / 10 ** 0.5))}


def cone(r, lean, length=30.0):
    end = r + lean * length
    return PI * length / 3 * (r * r + r * end + end * end)


def cases():
    """name: (what is built, its volume or None where only the coming back
    counts).  Radii of a millimetre and less, and 3 mm, which never fell."""
    out = {}
    for r in (0.6, 1.0, 3.0):
        def ring(a, b):
            return 10 * PI * abs(a * a - b * b)
        t = 0.4
        for plane in PLANES if r == 1.0 else ("flat", "slope"):
            tag = "r%g %s" % (r, plane)
            for side, want, holed in (
                    ("one", ring(r, r - t), 10 * (1600 - 39.2 ** 2)
                     + ring(r + t, r)),
                    ("other", ring(r + t, r), 10 * (40.8 ** 2 - 1600)
                     + ring(r, r - t)),
                    ("middle", ring(r + t / 2, r - t / 2),
                     10 * (40.4 ** 2 - 39.6 ** 2)
                     + ring(r + t / 2, r - t / 2))):
                out["thin %s %s" % (side, tag)] = (
                    ["thin", r, plane, side, False], want)
                # off the flat plane the wall round a hole is lost at any
                # size, an older fault: there only the coming back counts
                out["thin %s plate %s" % (side, tag)] = (
                    ["thin", r, plane, side, True],
                    holed if plane == "flat" or side == "other" else None)
            out["fit pad " + tag] = (["fit", r, plane, "0.1", False],
                                     10 * PI * (r - 0.1) ** 2)
            out["fit pad larger " + tag] = (["fit", r, plane, "-0.1", False],
                                            10 * PI * (r + 0.1) ** 2)
            out["fit pocket round a post " + tag] = (
                ["fit", r, plane, "0.1", True],
                10 * (1600 - 20.2 ** 2 + PI * (r - 0.1) ** 2))
        lean = math.tan(math.radians(1))
        out["sweep closing r%g" % r] = (["sweep", r, "-1", False],
                                        cone(r, -lean))
        out["sweep opening r%g" % r] = (["sweep", r, "1", False],
                                        cone(r, lean))
        out["sweep opening, its hole closing r%g" % r] = (
            ["sweep", r, "1", True],
            sum((10 + 2 * lean * s) ** 2 for s in (
                30 * (i + 0.5) / 2000 for i in range(2000))) * 30 / 2000
            - cone(r, -lean))
        for mirror in (False, True):
            out["notch r%g %s" % (r, mirror)] = (
                ["notch", r, 0.1, mirror], 10 * PI * (r + 0.1) ** 2)
        out["split for the bed r%g" % r] = (["split", r], 300 * PI * r * r)
        out["grill r%g" % r] = (["grill", r], None)
        out["lightening r%g" % r] = (["lighten", r], None)
        out["lightening beside a hole r%g" % r] = (["lighten hole", r], None)
    # a fit or a wall larger than the circle: refused or full, but alive
    out["fit past the middle"] = (["fit", 0.5, "flat", "0.6", False], None)
    out["wall past the middle"] = (["thin", 0.5, "flat", "one", False, "0.6"],
                                   None)
    out["lip"] = (["lip", "lip"], None)
    out["groove"] = (["lip", "groove"], None)
    return out


def child(job):
    from inventcraft.core import features as F, frames, kernel
    from inventcraft.core import printfeatures as pf, sketch
    from inventcraft.core.document import Document
    from inventcraft.core.naming import RefSet
    doc = Document()

    def add(feature, **fields):
        for key, value in fields.items():
            assert hasattr(feature, key), key
            setattr(feature, key, value)
        doc.add_feature(feature)
        doc.rebuild()
        return feature

    def draw(plane, *circles, box=0.0):
        drawn = F.SketchFeature()
        drawn.sketch = sketch.Sketch(sketch.SketchPlane(*PLANES[plane]), "s")
        if box:
            drawn.sketch.add_rectangle((-box, -box), (box, box))
        for r in circles:
            drawn.sketch.add_circle((0, 0), r)
        return add(drawn).id

    def top(length=10.0):
        refs = RefSet()
        refs.capture_from(doc.shape, "face", [max(
            (f for f in kernel.faces(doc.shape)
             if (kernel.face_normal(f) or (0, 0, 0))[2] > 0.99),
            key=lambda f: kernel.shape_centre(f)[2])])
        return refs

    kind, *rest = job
    if kind == "thin":
        r, plane, side, plate, *t = rest
        last = add(F.ExtrudeFeature(), sketch_id=draw(
            plane, r, box=20 if plate else 0), distance="10", thin=True,
            thickness=t[0] if t else "0.4", thin_side=side)
    elif kind == "fit":
        r, plane, fit, pocket = rest
        if pocket:
            add(F.ExtrudeFeature(), sketch_id=draw(plane, box=20),
                distance="10")
        last = add(F.ExtrudeFeature(), sketch_id=draw(
            plane, r, box=10 if pocket else 0), distance="10", fit=fit,
            **({"operation": F.CUT} if pocket else {}))
    elif kind == "sweep":
        r, taper, holed = rest
        drawn = draw("flat", r, box=5 if holed else 0)
        way = F.SketchFeature()
        way.sketch = sketch.Sketch(sketch.SketchPlane(
            (0, 0, 0), (0, -1, 0), (1, 0, 0)))
        way.sketch.add_line((0, 0), (0, 30))
        add(way)
        last = add(F.SweepFeature(), sketch_id=drawn, path_id=way.id,
                   taper=taper)
    elif kind == "notch":
        r, gap, mirror = rest
        solid = frames.notch_tool({
            "kind": "round_bar", "dims": {"d": 2 * r}, "gap": gap,
            "mirror": mirror, "z0": 0, "z1": 10,
            "matrix": [1, 0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0]})
        return {"error": "", "volume": kernel.volume(solid),
                "faces": len(kernel.faces(solid))}
    elif kind == "split":
        add(F.ExtrudeFeature(), sketch_id=draw("side", *rest),
            distance="300")
        last = add(pf.BedSplitFeature())
        return {"error": last.error, "faces": len(doc.bodies),
                "volume": sum(kernel.volume(b.shape) for b in doc.bodies)}
    elif kind == "grill":
        add(F.ExtrudeFeature(), sketch_id=draw("flat", box=20), distance="3")
        last = add(pf.GrillFeature(), sketch_id=draw("flat", *rest),
                   margin="0.2", slot="0.5", web="0.8")
    elif kind.startswith("lighten"):
        add(F.ExtrudeFeature(), sketch_id=draw(
            "flat", *rest, box=20 if "hole" in kind else 0), distance="3")
        last = add(pf.LighteningFeature(), refs=top(), margin="0.8",
                   cell="10" if "hole" in kind else "0.5", web="0.8",
                   corner="0")
    elif kind == "lip":
        add(F.ExtrudeFeature(), sketch_id=draw("flat", 1.7, 0.05),
            distance="5")
        last = add(pf.LipFeature(), refs=top(), kind=rest[0])
    return {"error": last.error, "volume": kernel.volume(doc.shape)
            if doc.shape is not None else 0.0,
            "faces": len(kernel.faces(doc.shape))
            if doc.shape is not None else 0}


if "--child" in sys.argv:
    for name in sys.argv[sys.argv.index("--child") + 1:]:
        print("AT", json.dumps(name), flush=True)
        try:
            made = child(cases()[name][0])
        except Exception as exc:                        # noqa: BLE001
            made = {"error": "raised %r" % exc, "volume": -1, "faces": -1}
        print("MADE", json.dumps(made), flush=True)
    sys.stdout.flush()
    os._exit(0)


def worked_out(names):
    """What each case made, and None for one its process died of; the ones
    after that go on in a new process."""
    got, todo = {}, list(names)
    while todo:
        done = subprocess.run(
            [sys.executable, "-u", os.path.abspath(__file__), "--child"]
            + todo, capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=250)
        at = None
        for line in done.stdout.splitlines():
            if line.startswith("AT "):
                at = json.loads(line[3:])
                got[at] = None
            elif line.startswith("MADE "):
                got[at] = json.loads(line[5:])
        if at is None:
            raise SystemExit("no answer: " + done.stderr[-600:])
        todo = todo[todo.index(at) + 1:]
    return got


FAILS = []
every = cases()
names = list(every)
with ThreadPoolExecutor(3) as pool:
    found = {}
    for part in pool.map(worked_out, [names[i::3] for i in range(3)]):
        found.update(part)
for name in names:
    made, want = found[name], every[name][1]
    ok = made is not None and (
        not made["error"].startswith("raised") if want is None
        else not made["error"] or name.startswith("split")) and (
        want is None or abs(made["volume"] - want) < 1e-3 * want)
    print("  %s  %s  %s" % ("PASS" if ok else "FAIL", name,
                            "THE PROGRAM ENDED" if made is None else
                            made if not ok or want is None else ""))
    if not ok:
        FAILS.append(name)
if "--save" in sys.argv:
    with open(sys.argv[sys.argv.index("--save") + 1], "w") as out:
        json.dump(found, out)
print("%d of %d right" % (len(names) - len(FAILS), len(names)))
sys.exit(1 if FAILS else 0)
