"""Joint Between Bodies: two plates of one part, found where they meet,
the overlap shared out as fingers, tabs or dovetails (no window)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventcraft.core import features as F, kernel  # noqa: E402
from inventcraft.core import printjoints as pj  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def plates(b_from_y=0.0):
    """Plate A along X, 5 thick; plate B along Y, 5 thick, starting at
    ``b_from_y``: 0 runs it into A's corner, 5 butts it against A."""
    doc = Document()
    a = F.PrimitiveFeature()
    a.kind, a.a, a.b, a.c = "box", "100", "5", "40"
    doc.add_feature(a)
    b = F.PrimitiveFeature()
    b.kind, b.a, b.b, b.c = "box", "5", str(80 - b_from_y), "40"
    b.origin = ["0", str(b_from_y), "0"]
    b.operation = F.NEW_BODY if hasattr(F, "NEW_BODY") else "new_body"
    doc.add_feature(b)
    doc.rebuild()
    return doc


def bodies(doc):
    return list(kernel.solids(doc.shape))


def clash(doc):
    got = bodies(doc)
    try:
        return kernel.volume(kernel.boolean(got[0], got[1], "intersect"))
    except Exception:                                   # noqa: BLE001
        return 0.0          # nothing in common at all


for kind in ("finger", "tabs", "dovetail"):
    for start, how in ((0.0, "overlapping"), (5.0, "butting")):
        doc = plates(start)
        n = len(bodies(doc))
        before = kernel.volume(kernel.boolean(bodies(doc)[0],
                                              bodies(doc)[1], "join"))
        f = pj.BodyJointFeature()
        f.kind = kind
        f.count = 3 if kind != "finger" else 5
        f.tab = "8"
        doc.add_feature(f)
        doc.rebuild()
        got = bodies(doc)
        check("%s, %s: built" % (kind, how), not f.error and len(got) == n,
              f.error)
        if f.error:
            continue
        check("%s, %s: the two no longer share any volume" % (kind, how),
              clash(doc) < 1e-3, clash(doc))
        after = kernel.volume(kernel.boolean(got[0], got[1], "join"))
        check("%s, %s: together they fill the corner, less the clearance"
              % (kind, how), abs(after - before) < 0.03 * before,
              (before, after))
        if kind == "finger":
            # B has fingers into A's corner: its top view shows notches
            vb = kernel.volume(got[1])
            check("finger, %s: each keeps some of the corner" % how,
                  vb > 5 * (80 - start) * 40 * 0.9 - 5 * 5 * 40, vb)

# a twist lock: a round boss stood on a plate, the boss locks into it
doc = Document()
plate = F.PrimitiveFeature()
plate.kind, plate.a, plate.b, plate.c = "box", "60", "60", "8"
doc.add_feature(plate)
boss = F.PrimitiveFeature()
boss.kind, boss.a, boss.b = "cylinder", "15", "20"
boss.origin = ["30", "30", "8"]
boss.operation = F.NEW_BODY if hasattr(F, "NEW_BODY") else "new_body"
doc.add_feature(boss)
doc.rebuild()
va, vb = (kernel.volume(s) for s in bodies(doc))
f = pj.BodyJointFeature()
f.kind, f.count = "twist", 3
doc.add_feature(f)
doc.rebuild()
got = bodies(doc)
check("twist: built", not f.error and len(got) == 2, f.error)
if not f.error:
    check("twist: no shared volume", clash(doc) < 1e-3, clash(doc))
    check("twist: the plate has the socket cut",
          kernel.volume(got[0]) < va - 100, (va, kernel.volume(got[0])))
    check("twist: the boss has its post and lugs",
          kernel.volume(got[1]) > vb + 100, (vb, kernel.volume(got[1])))
f.count = 12
doc.rebuild()
check("twist: too many lugs is said", "lugs" in (f.error or ""), f.error)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
