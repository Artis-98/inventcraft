"""What the tests of the two timing pulley families share: every pulley
built, and its teeth measured on the solid."""
import os

from family_checks_first import (box, check, close, done, holes, made, math,
                                 refused, rounds, shipped)
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_SurfaceType
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

# pitch, belt: least toothed width; least flange height
WIDTHS = {"XL": ({6.4: 7.1, 9.5: 10.4}, 1.0),
          "L": ({12.7: 14, 19.1: 20.3, 25.4: 26.7}, 1.5),
          "T5": ({10: 11.5, 16: 17.5, 25: 26.5}, 1.2),
          "T10": ({16: 18, 25: 27, 32: 34, 50: 52}, 2.2),
          "5M": ({9: 11, 15: 17, 25: 27}, 2.7),
          "8M": ({20: 22, 30: 32, 50: 53}, 4.1)}
# outside diameters: XL and L from ISO 5294 table 5 (to 0.01), T5 and T10
# the pitch diameters of DIN 7721-2 less 1 and 2, 5M and 8M z p / pi less 2a
OUTSIDE = {("XL", 10): 15.66, ("XL", 20): 31.83, ("L", 10): 29.56,
           ("L", 20): 59.88, ("T5", 20): 31.0, ("T10", 20): 61.8,
           ("5M", 20): 30.69, ("8M", 28): 70.08}
# flank to the groove's middle, depth: by the least number of teeth
FORM = {"XL": ((0, 25, 1.65),), "L": ((0, 20, 2.67),),
        "T5": ((0, 25, 1.25), (21, 25, 1.95)),
        "T10": ((0, 25, 2.6), (21, 25, 3.4)),
        "5M": ((0, 10, 1.989), (17, 6, 2.009), (26, 2, 2.052)),
        "8M": ((0, 11.3, 3.295), (28, 7, 3.604))}
# the groove's width between its flanks: at the bottom for XL and L, at the
# outside for T5 and T10
STRAIGHT = {"XL": (1.32,), "L": (3.05,), "T5": (2.96, 3.32),
            "T10": (6.02, 6.57)}
# bottom radius, by the same steps
ROUND = {"5M": (1.265, 1.270, 1.438), "8M": (2.675, 2.629)}


def upright(doc):
    """The flat faces that stand along the axis: normal's angle, distance."""
    out, walk = [], TopExp_Explorer(doc.shape, TopAbs_FACE)
    while walk.More():
        surface = BRepAdaptor_Surface(TopoDS.Face_s(walk.Current()))
        walk.Next()
        if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Plane:
            plane = surface.Plane()
            n, p = plane.Axis().Direction(), plane.Location()
            if abs(n.Z()) < 1e-9:
                far = n.X() * p.X() + n.Y() * p.Y()
                s = -1 if far < 0 else 1
                out.append((math.degrees(math.atan2(s * n.Y(), s * n.X())),
                            abs(far)))
    return out


def look(name, count):
    """All the family's sizes, or this shard's share of them."""
    part, parts = map(int, os.environ.get("INVENTCRAFT_SHARD",
                                          "0/1").split("/"))
    total, seen = 0, set()
    fam = shipped(name)
    check("%s: %d sizes" % (name, count), len(fam.rows) == count,
          len(fam.rows))
    for row in fam.rows[part::parts]:
        size, kind, z = row["size"], row["profile"], int(row["z"])
        total += 1
        bore = row["bore_most"] if total % 2 else row["bore_least"]
        doc = made(fam, size, {"bore": bore})
        widths, high = WIDTHS[kind]
        wide, od = widths[row["belt"]], row["od"]
        if (kind, z) in OUTSIDE:
            seen.add((kind, z))
            check(size + " outside diameter",
                  close(od, OUTSIDE[kind, z], 0.011), od)
        r = od / 2 + high
        got = box(doc)
        check(size + " outer size", all(close(a, b, 1e-3) for a, b in zip(
            got, (-r, -r, 0, r, r, wide + 3))), got)
        check(size + " bore", (0.0, 0.0) in holes(doc, bore, "Z"))
        lands = [c for c in rounds(doc, False) if close(c[0], od, 1e-3)
                 and math.hypot(*c[1][:2]) < 1e-6]
        check(size + " a land for each tooth", len(lands) == z, len(lands))
        step = [i for i, f in enumerate(FORM[kind]) if z >= f[0]][-1]
        _from, lean, depth = FORM[kind][step]
        flat = upright(doc)
        root = od / 2 - depth
        if kind != "8M":
            floors = [a for a, d in flat if close(d, root, 1e-3)]
            check(size + " a groove for each tooth", len(floors) == z,
                  len(floors))
        # both flanks of the first groove, about X; one stands at 90 - lean
        # to it and the other at lean - 90
        if kind in STRAIGHT:
            t = math.tan(math.radians(lean))
            width = STRAIGHT[kind][min(step, len(STRAIGHT[kind]) - 1)]
            if kind in ("XL", "L"):
                at, half = root, width / 2
            else:
                half = width / 2
                at = math.sqrt((od / 2) ** 2 - half ** 2)
            far = abs(half - at * t) * math.cos(math.radians(lean))
            sides = [d for a, d in flat if close(d, far, 1e-3)]
            check(size + " the flanks", len(sides) == 2 * z, len(sides))
        else:
            seats = [c for c in rounds(doc, True)
                     if close(c[0], 2 * ROUND[kind][step], 1e-3)]
            each = 1 if kind == "8M" else 2
            check(size + " round bottoms", len(seats) == each * z,
                  len(seats))
            deep = {round(math.hypot(*c[1][:2]) - ROUND[kind][step], 3)
                    for c in seats}
            if kind == "8M":
                check(size + " depth", all(
                    close(d, root, 1.1e-3) for d in deep), deep)
    if parts == 1:
        want = {k for k in OUTSIDE if k[0] in {r["profile"]
                                               for r in fam.rows}}
        check("every outside diameter known beforehand was met",
              seen == want, want - seen)
    first = fam.rows[0]
    check("a bore past the teeth is refused", refused(
        lambda: made(fam, first["size"], {"bore": first["bore_most"] + 1})))
    done("%d timing pulleys" % total)
