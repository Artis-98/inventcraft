"""The design tasks agents are scored on (idea 260), each with what the
right answer is.

A task says in words what to make, the way a person would, with every size
that matters. ``shape(**sizes)`` makes the right answer straight from the
geometry kernel, not through InventCraft's features, so a mistake in a
feature cannot make a wrong answer look right. ``turn`` is the change asked
for afterwards: a named parameter set to a new value, which a model whose
tree holds together follows and a pile of numbers does not.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional, Tuple

from inventcraft.core import kernel as k


@dataclass
class Task:
    id: str
    words: str
    shape: Callable[..., Any]
    level: int = 1                          # 1 easy, 2 middling, 3 hard
    turn: Optional[Tuple[str, float]] = None
    kind: str = "part"                      # part, assembly, drawing
    needs: Dict[str, Any] = field(default_factory=dict)


def cut(body, *tools):
    for t in tools:
        body = k.boolean(body, t, "cut")
    return body


def join(body, *others):
    for t in others:
        body = k.boolean(body, t, "join")
    return k.unify(body)


def upright(shape):
    """Its edges along Z."""
    out = []
    for e in k.edges(shape):
        a, b = [k.vertex_point(v) for v in k.vertices(e)][:2] \
            if len(k.vertices(e)) == 2 else ((0, 0, 0), (1, 0, 0))
        if abs(a[0] - b[0]) < 1e-6 and abs(a[1] - b[1]) < 1e-6:
            out.append(e)
    return out


def plate(W=80.0, H=50.0, T=8.0):
    return cut(k.box(W, H, T), *[
        k.cylinder(3, T, (x, y, 0)) for x in (10, W - 10)
        for y in (10, H - 10)])


def angle(L=60.0):
    body = join(k.box(L, 50, 5), k.box(L, 5, 40))
    inside = [e for e in k.edges(body) if len(k.vertices(e)) == 2 and all(
        abs(p[1] - 5) < 1e-6 and abs(p[2] - 5) < 1e-6
        for p in map(k.vertex_point, k.vertices(e)))]
    body = k.fillet(body, inside, 6)
    return cut(body, *[k.cylinder(3.3, 5, (x, 32, 0))
                       for x in (15, L - 15)], *[
        k.cylinder(3.3, 5, (x, 0, 27), (0, 1, 0)) for x in (15, L - 15)])


def bushing(L=35.0):
    body = join(k.cylinder(25, 6), k.cylinder(15, L))
    return cut(body, k.cylinder(10, L), *[
        k.cylinder(2.5, 6, (20 * math.cos(a), 20 * math.sin(a), 0))
        for a in (i * math.pi / 3 for i in range(6))])


def tray(W=100.0, H=30.0):
    outer = k.box(W, 60, H)
    outer = k.fillet(outer, upright(outer), 5)
    inner = k.box(W - 4, 56, H, (2, 2, 2))
    inner = k.fillet(inner, upright(inner), 3)
    return cut(outer, inner)


def hub(L=25.0):
    return cut(k.cylinder(20, L), k.cylinder(8, L),
               k.box(5, 10.3, L, (-2.5, 0, 0)))


def shaft(M=40.0):
    def cone(r, z, up):
        # the chamfer's ring, 1 mm at 45 degrees
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        return BRepPrimAPI_MakeCone(
            gp_Ax2(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)),
            r - 1 if up else r, r if up else r - 1, 1.0).Shape()
    return join(cone(10, 0, True), k.cylinder(10, 29, (0, 0, 1)),
                k.cylinder(15, M, (0, 0, 30)),
                k.cylinder(12.5, 19, (0, 0, 30 + M)),
                cone(12.5, 49 + M, False))


def block(P=30.0):
    return cut(k.box(60, 40, 20), *[t for x in (30 - P / 2, 30 + P / 2)
                                    for t in (
        k.cylinder(4.5, 20, (x, 20, 0)),
        k.cylinder(7.5, 9, (x, 20, 11)))])


def gusset(H=50.0):
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.gp import gp_Pnt
    poly = BRepBuilderAPI_MakePolygon()
    for y, z in ((6, 6), (40, 6), (6, H - 10)):
        poly.Add(gp_Pnt(17, y, z))
    poly.Close()
    rib = k.extrude(BRepBuilderAPI_MakeFace(poly.Wire()).Face(), (1, 0, 0),
                    6)
    return join(k.box(40, 50, 6), k.box(40, 6, H), rib)


def bent_tube(S=50.0):
    def rod(r):
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeTorus
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
        turn = BRepPrimAPI_MakeTorus(
            gp_Ax2(gp_Pnt(30, 0, S), gp_Dir(0, 1, 0), gp_Dir(-1, 0, 0)),
            30, r, math.pi / 2).Shape()
        return join(k.cylinder(r, S), turn,
                    k.cylinder(r, S, (30, 0, S + 30), (1, 0, 0)))
    return cut(rod(6), rod(4))


def standoff(L=25.0):
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.gp import gp_Pnt
    r = 5 / math.cos(math.pi / 6)
    poly = BRepBuilderAPI_MakePolygon()
    for i in range(6):
        poly.Add(gp_Pnt(r * math.cos(i * math.pi / 3),
                        r * math.sin(i * math.pi / 3), 0))
    poly.Close()
    return cut(k.extrude(BRepBuilderAPI_MakeFace(poly.Wire()).Face(),
                         (0, 0, 1), L), k.cylinder(2.1, L))


def disc(D=120.0):
    return cut(k.cylinder(D / 2, 4), k.cylinder(10, 4), *[
        k.cylinder(7.5, 4, (40 * math.cos(a), 40 * math.sin(a), 0))
        for a in (i * math.pi / 4 for i in range(8))])


def pinned():
    two = cut(k.box(60, 60, 20), k.cylinder(5, 20, (30, 30, 0)))
    return join(two, k.cylinder(5, 20, (30, 30, 0)))


END = (" Work in millimetres. Name the parameters as given, so that "
       "changing one changes the part.")

TASKS = [
    Task("plate", "A mounting plate 80 wide (parameter W), 50 deep and 8 "
         "thick, with four 6 mm holes through it, their centres 10 mm from "
         "the edges. When W changes the holes stay 10 mm from the edges."
         + END, plate, 1, ("W", 100.0)),
    Task("angle", "An L bracket 60 long (parameter L) from 5 mm material: "
         "one leg 50 deep, the other 40 high, both measured outside. A 6 mm "
         "fillet in the inside corner. In each leg two 6.6 mm holes, 15 mm "
         "in from each end of the length; 32 mm from the outside of the "
         "corner in the 50 leg, 27 mm in the 40 leg." + END,
         angle, 2, ("L", 90.0)),
    Task("bushing", "A flanged bushing, all on one axis: a flange 50 in "
         "diameter and 6 thick, a barrel 30 in diameter, 35 long over all "
         "with the flange counted (parameter L), a 20 mm bore through "
         "everything, and six 5 mm holes through the flange evenly round a "
         "40 mm circle." + END, bushing, 2, ("L", 50.0)),
    Task("tray", "An open box, no lid: 100 by 60 outside (100 is parameter "
         "W) and 30 high, walls and floor 2 thick. The four upright outside "
         "edges have a 5 mm radius and the walls stay 2 thick round them."
         + END, tray, 2, ("W", 140.0)),
    Task("hub", "A hub 40 in diameter and 25 long (parameter L) with a 16 "
         "mm bore through it and a keyway 5 wide the full length; from the "
         "far side of the bore to the bottom of the keyway is 18.3 mm."
         + END, hub, 2, ("L", 32.0)),
    Task("shaft", "A stepped shaft: 20 in diameter for 30 mm, then 30 in "
         "diameter for 40 mm (this length is parameter M), then 25 in "
         "diameter for 20 mm. A 1 mm by 45 degree chamfer on both ends of "
         "the shaft, nowhere else." + END, shaft, 1, ("M", 65.0)),
    Task("block", "A block 60 by 40 by 20 high with two holes for M8 "
         "socket head screws from the top, on the middle line of its 40 mm "
         "side, 30 mm apart (parameter P) and centred along the 60: 9 mm "
         "through, counterbored 15 mm in diameter and 9 mm deep." + END,
         block, 2, ("P", 40.0)),
    Task("gusset", "A shelf bracket 40 wide and 6 thick: a base 50 deep "
         "lying flat, a back wall 50 high (parameter H, over all) along "
         "one of the base's 40 mm edges, flush with it. One 6 mm triangular "
         "rib in the middle of the width between them: on the base it "
         "reaches 40 mm from the wall's outside, on the wall it stops 10 mm "
         "below the top." + END, gusset, 2, ("H", 70.0)),
    Task("bent_tube", "A round tube, 12 mm outside and 8 mm inside: 50 mm "
         "straight, a 90 degree bend of 30 mm radius on the centre line, "
         "then 50 mm straight again (both straights are parameter S)."
         + END, bent_tube, 3, ("S", 70.0)),
    Task("standoff", "A hexagonal standoff, 10 mm across flats and 25 long "
         "(parameter L), with a 4.2 mm hole right through." + END,
         standoff, 1, ("L", 40.0)),
    Task("disc", "A disc 120 in diameter (parameter D) and 4 thick, a 20 "
         "mm hole in the middle and eight 15 mm holes evenly round an 80 mm "
         "circle, made as one pattern." + END, disc, 1, ("D", 150.0)),
    Task("pinned", "An assembly of three parts, each saved in its own "
         "file: two plates 60 by 60 by 10 with a 10 mm hole through the "
         "middle, one on top of the other with their edges in line, and a "
         "pin 10 in diameter and 20 long through both holes, flush top and "
         "bottom. Held by constraints, so only turning the pin is left "
         "free, or nothing.", pinned, 2, None, "assembly",
         {"components": 3, "free": 1}),
    Task("drawing", "First the plate: 80 wide, 50 deep and 8 thick, with "
         "four 6 mm holes through it, their centres 10 mm from the edges. "
         "Save it, then make a drawing of it on A4 with at least two "
         "views and every size needed to make it: 80, 50, 8, the hole size "
         "and the holes' places. Save the drawing beside the part.",
         plate, 2, None, "drawing",
         {"views": 2, "sizes": [80, 50, 8, 6, 10]}),
]
BY_ID = {t.id: t for t in TASKS}
