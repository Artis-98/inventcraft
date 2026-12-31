"""Every V-belt pulley of the library, its grooves measured on the solid
against ISO 4183."""
from family_checks_first import (check, close, done, holes, is_box, made,
                                 math, refused, rounds, shipped)
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.GeomAbs import GeomAbs_SurfaceType
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

# pitch width, b min, h min, e, f, last diameter with 34 degrees, and the
# standard's own top width at 34 and 38 degrees, plus or minus 0.13
TABLE = {"SPZ": (8.5, 2, 9, 12, 8, 80, 9.7, 9.9),
         "SPA": (11, 2.75, 11, 15, 10, 118, 12.7, 12.9),
         "SPB": (14, 3.5, 14, 19, 12.5, 190, 16.1, 16.4),
         "SPC": (19, 4.8, 19, 25.5, 17, 315, 21.9, 22.3)}


def flanks(doc):
    """The cones: half angle in degrees, and where on the axis each is at a
    given radius."""
    out, walk = [], TopExp_Explorer(doc.shape, TopAbs_FACE)
    while walk.More():
        surface = BRepAdaptor_Surface(TopoDS.Face_s(walk.Current()))
        walk.Next()
        if surface.GetType() == GeomAbs_SurfaceType.GeomAbs_Cone:
            cone = surface.Cone()
            a, r, z = cone.SemiAngle(), cone.RefRadius(), \
                cone.Axis().Location().Z()
            way = cone.Axis().Direction().Z()
            out.append((90 - abs(math.degrees(a)), lambda x, a=a, r=r, z=z,
                        w=way: z + w * (x - r) / math.tan(a)))
    return out


fam = shipped("v-belt-pulley-iso-4183")
check("39 sizes", len(fam.rows) == 39, len(fam.rows))
for i, row in enumerate(fam.rows):
    size, dp = row["size"], row["dp"]
    lp, b, h, e, f, last, narrow, broad = TABLE[row["section"]]
    count = (1, 2, 3, 8)[i % 4]
    bore = row["bore_least"] if i % 2 else row["bore_most"]
    doc = made(fam, size, {"grooves": count, "bore": bore})
    said = "%s, %d grooves" % (size, count)
    r, wide = dp / 2 + b, (count - 1) * e + 2 * f
    is_box(said, doc, (-r, -r, 0, r, r, wide))
    check(said + " bore", holes(doc, bore, "Z") == [(0.0, 0.0)])
    sides = flanks(doc)
    check(said + " two flanks a groove", len(sides) == 2 * count, len(sides))
    check(said + " groove angle", all(
        close(a, 17 if dp <= last else 19, 1e-3) for a, _z in sides),
        [a for a, _z in sides])
    at = sorted(z(dp / 2) for _a, z in sides)
    want = sorted(f + k * e + s * lp / 2 for k in range(count)
                  for s in (-1, 1))
    check(said + " pitch width in its place", len(at) == len(want) and all(
        close(p, q, 1e-3) for p, q in zip(at, want)), at)
    top = sorted(z(r) for _a, z in sides)
    check(said + " width at the top", close(
        top[1] - top[0], narrow if dp <= last else broad, 0.13), top[:2])
    roots = [c for c in rounds(doc, False) if close(c[0], dp - 2 * h, 1e-3)]
    check(said + " depth", len(roots) == count, len(roots))
check("nine grooves are refused",
      refused(lambda: made(fam, "SPZ 100", {"grooves": 9})))
check("two and a half grooves are refused",
      refused(lambda: made(fam, "SPZ 100", {"grooves": 2.5})))
done("%d pulleys" % len(fam.rows))
