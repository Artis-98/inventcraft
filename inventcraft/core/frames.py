"""The Frame Generator, Inventor's way.

A skeleton, a part with a sketch of lines (a table: a rectangle and four
legs), is placed in an assembly.  Insert Frame puts a frame member on each
line picked: a part of its own, the profile chosen from the library run
the line's length.  The members live in a frame subassembly of their own,
which follows the skeleton wherever it is placed, and when the skeleton's
sketch changes the members grow, shrink and move with it on the next
rebuild.  That is how Inventor's Frame Generator is laid out too: a frame
assembly holding the members, each bound to the skeleton's geometry.

The profiles come from a library of families: a family is a kind of shape
(an equal angle, a square tube, or a closed sketch of your own) and a table
of sizes, one row each.
"""

from __future__ import annotations

import json
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,
                                BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakeWire)
from OCP.GC import GC_MakeArcOfCircle
from OCP.gp import gp_Pnt

from . import kernel
from .kernel import KernelError

# ------------------------------------------------------------------ profiles


def _wire(segments) -> Any:
    """A closed wire on XY from lines ("line", a, b) and arcs ("arc", a,
    through, b)."""
    maker = BRepBuilderAPI_MakeWire()
    for seg in segments:
        if seg[0] == "line":
            a, b = seg[1], seg[2]
            if math.dist(a, b) < 1e-9:
                continue
            maker.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(a[0], a[1], 0.0),
                                              gp_Pnt(b[0], b[1], 0.0)).Edge())
        else:
            a, m, b = seg[1], seg[2], seg[3]
            maker.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(
                gp_Pnt(a[0], a[1], 0.0), gp_Pnt(m[0], m[1], 0.0),
                gp_Pnt(b[0], b[1], 0.0)).Value()).Edge())
    if not maker.IsDone():
        raise KernelError("the profile's outline does not close")
    return maker.Wire()


def _corner(cx, cy, r, start_deg, end_deg):
    """An arc about (cx, cy) as ("arc", a, middle, b)."""
    def at(deg):
        return (cx + r * math.cos(math.radians(deg)),
                cy + r * math.sin(math.radians(deg)))
    return ("arc", at(start_deg), at((start_deg + end_deg) / 2.0),
            at(end_deg))


def rounded_square(side: float, radius: float) -> Any:
    """A square of ``side`` about the origin, its corners rounded."""
    h = side / 2.0
    r = max(0.0, min(radius, h))
    if r < 1e-9:
        return _wire([("line", (-h, -h), (h, -h)), ("line", (h, -h), (h, h)),
                      ("line", (h, h), (-h, h)), ("line", (-h, h), (-h, -h))])
    return _wire([
        ("line", (-h + r, -h), (h - r, -h)), _corner(h - r, -h + r, r, -90, 0),
        ("line", (h, -h + r), (h, h - r)), _corner(h - r, h - r, r, 0, 90),
        ("line", (h - r, h), (-h + r, h)), _corner(-h + r, h - r, r, 90, 180),
        ("line", (-h, h - r), (-h, -h + r)),
        _corner(-h + r, -h + r, r, 180, 270)])


def square_tube(b: float, t: float, ro: float) -> Any:
    """A square hollow section: side ``b``, wall ``t``, outside corner
    radius ``ro``; the inside radius is ``ro - t``, as the standard has it."""
    if b <= 0 or t <= 0 or 2 * t >= b:
        raise KernelError("a tube needs a wall thinner than half its side")
    outer = rounded_square(b, ro)
    inner = rounded_square(b - 2 * t, max(ro - t, 0.0))
    maker = BRepBuilderAPI_MakeFace(outer, True)
    from OCP.TopoDS import TopoDS
    maker.Add(TopoDS.Wire_s(inner.Reversed()))
    from OCP.ShapeFix import ShapeFix_Face
    fixer = ShapeFix_Face(maker.Face())
    fixer.FixOrientation()
    fixer.Perform()
    return fixer.Face()


def equal_angle(b: float, t: float, r1: float, r2: float) -> Any:
    """An equal angle: legs ``b`` along +X and +Y from the heel at the
    origin, ``t`` thick, the root filleted at ``r1`` and the toes rounded
    at ``r2``."""
    if b <= 0 or t <= 0 or t >= b:
        raise KernelError("an angle's legs must be longer than they are thick")
    s45 = math.sqrt(0.5)
    segs = [("line", (0.0, 0.0), (b, 0.0))]
    if r2 > 1e-9:
        segs += [("line", (b, 0.0), (b, t - r2)),
                 _corner(b - r2, t - r2, r2, 0, 90),
                 ("line", (b - r2, t), (t + r1, t))]
    else:
        segs += [("line", (b, 0.0), (b, t)), ("line", (b, t), (t + r1, t))]
    if r1 > 1e-9:
        # the root fillet is concave: about a centre outside the section
        segs.append(("arc", (t + r1, t),
                     (t + r1 - r1 * s45, t + r1 - r1 * s45), (t, t + r1)))
    if r2 > 1e-9:
        segs += [("line", (t, t + r1), (t, b - r2)),
                 _corner(t - r2, b - r2, r2, 0, 90),
                 ("line", (t - r2, b), (0.0, b))]
    else:
        segs += [("line", (t, t + r1), (t, b)), ("line", (t, b), (0.0, b))]
    segs.append(("line", (0.0, b), (0.0, 0.0)))
    return BRepBuilderAPI_MakeFace(_wire(segs), True).Face()


def _filleted(points, radii) -> Any:
    """A closed polygon on XY, each corner rounded at its radius: convex
    corners and the concave roots of a rolled section alike."""
    n = len(points)
    segs = []
    starts, ends = [], []
    for i in range(n):
        p = points[i]
        a, b = points[i - 1], points[(i + 1) % n]
        r = radii[i] if radii else 0.0
        u1 = (a[0] - p[0], a[1] - p[1])
        u2 = (b[0] - p[0], b[1] - p[1])
        l1, l2 = math.hypot(*u1), math.hypot(*u2)
        u1 = (u1[0] / l1, u1[1] / l1)
        u2 = (u2[0] / l2, u2[1] / l2)
        cos_full = max(-1.0, min(1.0, u1[0] * u2[0] + u1[1] * u2[1]))
        half = math.acos(cos_full) / 2.0
        if r <= 1e-9 or half < 1e-6 or abs(half - math.pi / 2) < 1e-9:
            starts.append(p)
            ends.append(p)
            segs.append(None)
            continue
        d = min(r / math.tan(half), 0.499 * l1, 0.499 * l2)
        r = d * math.tan(half)
        t1 = (p[0] + u1[0] * d, p[1] + u1[1] * d)
        t2 = (p[0] + u2[0] * d, p[1] + u2[1] * d)
        bis = (u1[0] + u2[0], u1[1] + u2[1])
        lb = math.hypot(*bis)
        bis = (bis[0] / lb, bis[1] / lb)
        c = (p[0] + bis[0] * r / math.sin(half),
             p[1] + bis[1] * r / math.sin(half))
        mid = (c[0] - bis[0] * r, c[1] - bis[1] * r)
        starts.append(t1)
        ends.append(t2)
        segs.append(("arc", t1, mid, t2))
    out = []
    for i in range(n):
        if segs[i] is not None:
            out.append(segs[i])
        out.append(("line", ends[i], starts[(i + 1) % n]))
    return _wire(out)


def _face(outer, inner=None) -> Any:
    """A face from its outline, with a hole if ``inner`` is given."""
    maker = BRepBuilderAPI_MakeFace(outer, True)
    if inner is None:
        return maker.Face()
    from OCP.TopoDS import TopoDS
    maker.Add(TopoDS.Wire_s(inner.Reversed()))
    from OCP.ShapeFix import ShapeFix_Face
    fixer = ShapeFix_Face(maker.Face())
    fixer.FixOrientation()
    fixer.Perform()
    return fixer.Face()


def _circle(d: float) -> Any:
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir
    edge = BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(0, 0, 0),
                                                   gp_Dir(0, 0, 1)),
                                            d / 2.0)).Edge()
    return BRepBuilderAPI_MakeWire(edge).Wire()


def _need(cond: bool, what: str) -> None:
    if not cond:
        raise KernelError(what)


# where along a tapered flange's outstand, from the web, its thickness is
# given: just short of halfway, which is where DIN 1026-1 puts it (half the
# flange width from the channel's back).  Checked on the areas DIN 1025-1
# and DIN 1026-1 publish, IPN 200 and 400 and UPN 120 and 200, all within
# half a percent; measured halfway every one came out 1.5% heavy
TAPER_AT = 0.44


def i_beam(h: float, b: float, tw: float, tf: float, r: float = 0.0,
           slope: float = 0.0, r2: float = 0.0) -> Any:
    """An I or H section about the origin: depth ``h``, flange ``b``, web
    ``tw``, flange ``tf``, root radius ``r``.  ``slope`` is the flange's
    inner taper in percent (14 for IPN, 0 for IPE and HE), ``tf`` then
    measured TAPER_AT along the flange outstand, and ``r2`` the toe
    radius."""
    _need(h > 2 * tf and b > tw and tw > 0 and tf > 0,
          "an I section needs flanges and a web that fit")
    k = slope / 100.0
    out = (b - tw) / 2.0
    tip = tf - k * out * (1.0 - TAPER_AT)   # inner face at the flange tip
    root = tf + k * out * TAPER_AT          # and where it meets the web
    _need(tip > 0, "the flange taper leaves no flange at the tip")
    x, w, y = b / 2.0, tw / 2.0, h / 2.0
    pts = [(-x, -y), (x, -y), (x, -y + tip), (w, -y + root),
           (w, y - root), (x, y - tip), (x, y), (-x, y), (-x, y - tip),
           (-w, y - root), (-w, -y + root), (-x, -y + tip)]
    rr = [0, 0, r2, r, r, r2, 0, 0, r2, r, r, r2]
    return _face(_filleted(pts, rr))


def channel(h: float, b: float, tw: float, tf: float, r: float = 0.0,
            slope: float = 0.0, r2: float = 0.0) -> Any:
    """A channel, its back on the Y axis and the flanges to +X: depth
    ``h``, flange ``b``, web ``tw``, flange ``tf`` (halfway along the
    outstand if tapered), root ``r``, ``slope`` in percent, toe ``r2``."""
    _need(h > 2 * tf and b > tw and tw > 0 and tf > 0,
          "a channel needs flanges and a web that fit")
    k = slope / 100.0
    out = b - tw
    tip = tf - k * out * (1.0 - TAPER_AT)
    root = tf + k * out * TAPER_AT
    _need(tip > 0, "the flange taper leaves no flange at the tip")
    y = h / 2.0
    pts = [(0, -y), (b, -y), (b, -y + tip), (tw, -y + root),
           (tw, y - root), (b, y - tip), (b, y), (0, y)]
    rr = [0, 0, r2, r, r, r2, 0, 0]
    return _face(_filleted(pts, rr))


def tee(h: float, b: float, tw: float, tf: float, r: float = 0.0,
        r2: float = 0.0) -> Any:
    """A T section: flange ``b`` x ``tf`` along the top, stem ``tw`` down
    to a depth ``h``, root radius ``r``, toe radius ``r2``."""
    _need(h > tf and b > tw and tw > 0 and tf > 0,
          "a T section needs a flange and a stem that fit")
    x, w = b / 2.0, tw / 2.0
    pts = [(-w, 0), (w, 0), (w, h - tf), (x, h - tf), (x, h), (-x, h),
           (-x, h - tf), (-w, h - tf)]
    rr = [r2, r2, r, r2, 0, 0, r2, r]
    return _face(_filleted(pts, rr))


def unequal_angle(a: float, b: float, t: float, r1: float = 0.0,
                  r2: float = 0.0) -> Any:
    """An angle with legs ``a`` up the Y axis and ``b`` along X from the
    heel at the origin, ``t`` thick, root ``r1``, toes ``r2``."""
    _need(t > 0 and t < a and t < b,
          "an angle's legs must be longer than they are thick")
    pts = [(0, 0), (b, 0), (b, t), (t, t), (t, a), (0, a)]
    # a toe is rounded on its inner corner only, as the standards draw it
    rr = [0, 0, r2, r1, r2, 0]
    return _face(_filleted(pts, rr))


def rect_tube(h: float, b: float, t: float, ro: float = 0.0) -> Any:
    """A rectangular hollow section about the origin: ``b`` wide along X,
    ``h`` tall, wall ``t``, outside corner ``ro``, inside ``ro - t``."""
    _need(t > 0 and 2 * t < min(h, b),
          "a tube needs a wall thinner than half its side")
    x, y = b / 2.0, h / 2.0
    xi, yi = x - t, y - t
    ri = max(ro - t, 0.0)
    outer = _filleted([(-x, -y), (x, -y), (x, y), (-x, y)], [ro] * 4)
    inner = _filleted([(-xi, -yi), (xi, -yi), (xi, yi), (-xi, yi)], [ri] * 4)
    return _face(outer, inner)


def round_tube(d: float, t: float) -> Any:
    """A circular hollow section about the origin."""
    _need(t > 0 and 2 * t < d, "a tube needs a wall thinner than its radius")
    return _face(_circle(d), _circle(d - 2 * t))


def round_bar(d: float) -> Any:
    _need(d > 0, "a bar needs a diameter")
    return _face(_circle(d))


def flat_bar(b: float, t: float, r: float = 0.0) -> Any:
    """A flat or square bar about the origin, ``b`` wide, ``t`` thick."""
    _need(b > 0 and t > 0, "a bar needs a width and a thickness")
    x, y = b / 2.0, t / 2.0
    return _face(_filleted([(-x, -y), (x, -y), (x, y), (-x, y)], [r] * 4))


def slot_groove(cell: float, slot: float, lip: float, cavity: float,
                web: float, depth: float, vee: float = 0.0
                ) -> List[Tuple[float, float]]:
    """One slot of an aluminium extrusion, opening towards +X, about the
    middle of its cell, from the lower lip round the cavity to the upper.

    ``web`` is the wall left on the diagonal, between one slot's cavity and
    the next one's: that is what the slanted sides are for."""
    h, o, c = cell / 2.0, slot / 2.0, cavity / 2.0
    inner, floor, off = h - lip, h - depth, web / math.sqrt(2.0)
    _need(0 < slot < cavity < cell and lip > 0 and web > 0,
          "a slot needs an opening narrower than its cavity")
    _need(floor > off and c + off < inner,
          "the slots run into each other: less depth or a thinner web")
    _need(not vee or slot < vee < cell and (vee - slot) / 2.0 < lip,
          "the V has to be wider than the slot and shallower than the lip")
    up = [(floor, floor - off), (c + off, c), (inner, c), (inner, o)]
    if vee:
        up.append((h - (vee - slot) / 2.0, o))
    up.append((h, (vee or slot) / 2.0))
    return [(x, -y) for x, y in reversed(up)] + up


def slot_profile(cell: float, slot: float, lip: float, cavity: float,
                 web: float, depth: float, vee: float = 0.0
                 ) -> List[Tuple[float, float]]:
    """A square extrusion's outline with a slot in each side, counter
    clockwise, sharp cornered."""
    h = cell / 2.0
    side = slot_groove(cell, slot, lip, cavity, web, depth, vee)
    out: List[Tuple[float, float]] = []
    for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1)):
        out += [(x * c - y * s, x * s + y * c) for x, y in side + [(h, h)]]
    return out


def has_cell(kind: str, nx: int, ny: int):
    """Whether a slotted extrusion of ``nx`` by ``ny`` cells has one at
    (i, j): a C-beam is without those in the middle of its open side."""
    def there(i: int, j: int) -> bool:
        return 0 <= i < nx and 0 <= j < ny and not (
            kind == "c_beam" and j > 0 and 0 < i < nx - 1)
    return there


def c_beam(**dims) -> Any:
    """A C-beam: a row of slotted cells with a wall of them up each end,
    its channel open to +Y."""
    return slot_rail(kind="c_beam", **dims)


def slot_rail(h: float, b: float, cell: float, slot: float, lip: float,
              cavity: float, web: float, depth: float, core: float,
              vee: float = 0.0, r: float = 0.0,
              kind: str = "slot_rail") -> Any:
    """A slotted aluminium extrusion about the origin, ``b`` wide and ``h``
    high, made of square cells: 2040 is two of 20.  Every outside face has
    a slot per cell; where cells meet there is a hollow between them."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.TopTools import TopTools_ListOfShape
    nx, ny = int(round(b / cell)), int(round(h / cell))
    _need(nx >= 1 and ny >= 1 and abs(nx * cell - b) < 1e-6
          and abs(ny * cell - h) < 1e-6,
          "an extrusion is a whole number of cells wide and high")
    there = has_cell(kind, nx, ny)
    half, off = cell / 2.0, web / math.sqrt(2.0)
    floor, inner = half - depth, half - lip
    groove = slot_groove(cell, slot, lip, cavity, web, depth, vee)
    # clear of the outside, so the cut has no face to share with it
    groove = [(half + 1.0, groove[0][1])] + groove + [
        (half + 1.0, groove[-1][1])]
    neck = min(1.5 * lip, depth - 1e-3)
    tools = []

    def cut(points, x, y, c=1, s=0):
        tools.append(_face(_filleted(
            [(x + p * c - q * s, y + p * s + q * c) for p, q in points],
            None)))

    turns = ((1, 0), (0, 1), (-1, 0), (0, -1))
    for i in range(nx):
        for j in range(ny):
            if not there(i, j):
                continue
            x, y = (i + 0.5) * cell - b / 2.0, (j + 0.5) * cell - h / 2.0
            if core > 0:
                from OCP.gp import gp_Trsf, gp_Vec
                from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
                move = gp_Trsf()
                move.SetTranslation(gp_Vec(x, y, 0.0))
                tools.append(BRepBuilderAPI_Transform(
                    _face(_circle(core)), move, True).Shape())
            for c, s in turns:
                if there(i + c, j + s):
                    if c + s < 0:
                        continue            # the neighbour has cut it
                    # the hollow between this cell and the next: tapered
                    # to the outside wall, open to the one beside it
                    half_side = []
                    for t in (-1, 1):
                        # +Y of the turned frame is (-s, c)
                        # and only where the cell across has one too
                        beside = there(i - s * t, j + c * t) and there(
                            i + c - s * t, j + s + c * t)
                        half_side.append(
                            [(half - depth, t * half), (half + depth, t * half)]
                            if beside else
                            [(half - depth, t * (floor - off)),
                             (half - neck, t * (half - neck - off)),
                             (half - neck, t * inner),
                             (half + neck, t * inner),
                             (half + neck, t * (half - neck - off)),
                             (half + depth, t * (floor - off))])
                    low, high = half_side
                    cut(low + high[::-1], x, y, c, s)
                else:
                    cut(groove, x, y, c, s)
    # where four cells meet, the hollows' corners are taken off as the webs
    # would be
    for i in range(1, nx):
        for j in range(1, ny):
            if not all(there(i - p, j - q) for p in (0, 1) for q in (0, 1)):
                continue
            d = depth + off
            cut([(-d, -depth), (-depth, -d), (depth, -d), (d, -depth),
                 (d, depth), (depth, d), (-depth, d), (-d, depth)],
                i * cell - b / 2.0, j * cell - h / 2.0)
    x, y = b / 2.0, h / 2.0
    if kind == "c_beam":
        ring = [(-x, -y), (x, -y), (x, y), (x - cell, y),
                (x - cell, cell - y), (cell - x, cell - y), (cell - x, y),
                (-x, y)]
        block = _face(_filleted(ring, [r] * 4 + [0.0, 0.0] + [r] * 2))
    else:
        block = _face(_filleted([(-x, -y), (x, -y), (x, y), (-x, y)],
                                [r] * 4))
    args, held = TopTools_ListOfShape(), TopTools_ListOfShape()
    args.Append(block)
    for tool in tools:
        held.Append(tool)
    maker = BRepAlgoAPI_Cut()
    maker.SetArguments(args)
    maker.SetTools(held)
    maker.Build()
    _need(maker.IsDone(), "the extrusion's slots could not be cut")
    clean = ShapeUpgrade_UnifySameDomain(maker.Shape(), True, True, False)
    clean.Build()
    faces = kernel.faces(clean.Shape())
    _need(len(faces) == 1, "the extrusion falls apart: its web is too thin")
    return faces[0]


# --------------------------------------------------------------- the library


@dataclass
class ProfileFamily:
    """A family of profiles: a kind of shape and a table of sizes.

    ``kind`` is "angle" (columns b, t, r1, r2), "square_tube" (b, t, ro) or
    "sketch": then ``source`` is a part file whose sketch is the profile,
    and the columns are its parameters, set row by row.
    """

    id: str
    name: str
    standard: str = ""
    category: str = ""
    kind: str = "angle"
    columns: List[str] = field(default_factory=list)
    rows: List[List[Any]] = field(default_factory=list)   # [designation, ...]
    source: str = ""
    builtin: bool = False

    def sizes(self) -> List[str]:
        return [str(r[0]) for r in self.rows]

    def row(self, size: str) -> Dict[str, float]:
        for r in self.rows:
            if str(r[0]) == size:
                return {c: float(v) for c, v in zip(self.columns, r[1:])}
        raise KeyError("%s has no size %s" % (self.name, size))

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "standard": self.standard,
                "category": self.category, "kind": self.kind,
                "columns": list(self.columns),
                "rows": [list(r) for r in self.rows], "source": self.source}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "ProfileFamily":
        return cls(id=str(data["id"]), name=str(data.get("name", data["id"])),
                   standard=str(data.get("standard", "")),
                   category=str(data.get("category", "")),
                   kind=str(data.get("kind", "angle")),
                   columns=[str(c) for c in data.get("columns", [])],
                   rows=[list(r) for r in data.get("rows", [])],
                   source=str(data.get("source", "")))


COLUMNS = {"angle": ["b", "t", "r1", "r2"],
           "square_tube": ["b", "t", "ro"],
           "unequal_angle": ["a", "b", "t", "r1", "r2"],
           "i_beam": ["h", "b", "tw", "tf", "r", "slope", "r2"],
           "channel": ["h", "b", "tw", "tf", "r", "slope", "r2"],
           "tee": ["h", "b", "tw", "tf", "r", "r2"],
           "rect_tube": ["h", "b", "t", "ro"],
           "round_tube": ["d", "t"],
           "round_bar": ["d"],
           "flat_bar": ["b", "t", "r"],
           "pipe": ["d", "t", "r"],
           "cable": ["d", "r"],
           "slot_rail": ["h", "b", "cell", "slot", "lip", "cavity", "web",
                         "depth", "core", "vee", "r"]}
COLUMNS["c_beam"] = COLUMNS["slot_rail"]
# what a member is made of when nobody says: extrusions are never steel
KIND_MATERIALS = {"slot_rail": "Aluminium 6063",
                  "c_beam": "Aluminium 6063"}
# the kinds routed along their lines and bent at the corners, not sawn
ROUTED_KINDS = ("pipe", "cable")
CATEGORIES = {"angle": "Angles", "square_tube": "Square Tubes",
              "unequal_angle": "Angles", "i_beam": "I and H Beams",
              "channel": "Channels", "tee": "T Sections",
              "rect_tube": "Rectangular Tubes", "round_tube": "Round Tubes",
              "round_bar": "Bars", "flat_bar": "Bars", "pipe": "Piping",
              "cable": "Cables", "slot_rail": "Aluminium Extrusions",
              "c_beam": "Aluminium Extrusions",
              "sketch": "Custom"}
# the kinds a family of your own can be, as the New Family dialog names them
KIND_NAMES = {"square_tube": "Square tube", "rect_tube": "Rectangular tube",
              "round_tube": "Round tube", "angle": "Equal angle",
              "unequal_angle": "Unequal angle", "i_beam": "I or H beam",
              "channel": "Channel", "tee": "T section",
              "flat_bar": "Flat or square bar", "round_bar": "Round bar",
              "pipe": "Pipe, bent at the corners",
              "cable": "Cable, routed along lines",
              "slot_rail": "Slotted aluminium extrusion",
              "c_beam": "Slotted aluminium C-beam",
              "sketch": "Sketch in a part"}
_SHAPES = {"unequal_angle": unequal_angle, "i_beam": i_beam,
           "channel": channel, "tee": tee, "rect_tube": rect_tube,
           "round_tube": round_tube, "round_bar": round_bar,
           "flat_bar": flat_bar, "slot_rail": slot_rail,
           "c_beam": c_beam,
           "pipe": lambda d, t, r=0.0: round_tube(d, t),
           "cable": lambda d, r=0.0: round_bar(d)}


def builtin_families() -> List[ProfileFamily]:
    from . import profile_tables as tables
    return [
        ProfileFamily("din-en-10056-1-equal", "DIN EN 10056-1 Equal Angles",
                      "DIN EN 10056-1", "Angles", "angle", COLUMNS["angle"],
                      [list(r) for r in tables.EQUAL_ANGLES_DIN_EN_10056_1],
                      builtin=True),
        ProfileFamily("din-en-10219-2-square",
                      "DIN EN 10219-2 Square Hollow Sections",
                      "DIN EN 10219-2", "Square Tubes", "square_tube",
                      COLUMNS["square_tube"],
                      [list(r) for r in tables.SQUARE_HOLLOW_DIN_EN_10219_2],
                      builtin=True),
    ] + _catalogue()


_CATALOGUE: Optional[List[ProfileFamily]] = None


def _catalogue() -> List[ProfileFamily]:
    """The standard library's steel shapes (inventcraft/stdlib/profiles), kept
    apart from the two above so those keep their ids."""
    global _CATALOGUE
    if _CATALOGUE is None:
        from . import stdlib
        _CATALOGUE = [ProfileFamily(t.id, t.name, t.standard, t.category,
                                    t.kind, list(COLUMNS[t.kind]),
                                    [list(r) for r in t.rows], builtin=True)
                      for t in stdlib.profiles()
                      if t.columns == COLUMNS.get(t.kind)]
    return _CATALOGUE


def library_folder() -> str:
    """Where your own profile families are kept, one JSON file each."""
    base = os.environ.get("INVENTCRAFT_PROFILE_LIBRARY")
    if base:
        return base
    from .prefs import config_dir
    return os.path.join(config_dir(), "profiles")


def families() -> List[ProfileFamily]:
    """Every family: those that come with InventCraft, then your own."""
    out = builtin_families()
    folder = library_folder()
    if os.path.isdir(folder):
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    out.append(ProfileFamily.from_dict(json.load(f)))
            except (OSError, ValueError, KeyError):
                continue
    return out


def family(family_id: str) -> ProfileFamily:
    for f in families():
        if f.id == family_id:
            return f
    raise KeyError("there is no profile family %s" % family_id)


def save_family(fam: ProfileFamily) -> str:
    """Keep one of your own families in the library."""
    if fam.builtin:
        raise ValueError("the families that come with InventCraft are "
                         "fixed; copy one to change it")
    folder = library_folder()
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, re.sub(r"[^A-Za-z0-9_.-]+", "-", fam.id)
                        + ".json")
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(fam.to_dict(), handle, indent=1)
    return path


def delete_family(family_id: str) -> None:
    for name in os.listdir(library_folder()):
        path = os.path.join(library_folder(), name)
        try:
            with open(path, encoding="utf-8") as handle:
                if json.load(handle).get("id") == family_id:
                    os.remove(path)
        except (OSError, ValueError):
            continue


def sketch_parameters(path: str) -> List[str]:
    """The names a sketch profile's table can set: the part's own
    parameters and its dimensions' names."""
    doc = _open_part(path)
    names = [p.name for p in doc.params]
    for sketch in doc.all_sketches().values():
        for c in sketch.constraints.values():
            if c.is_dimension and c.name and c.name not in names:
                names.append(c.name)
    return names


# The window sets this: the document behind a file as it is being edited
# now, unsaved edits and all, or None.  A skeleton edited in place in the
# assembly is read from there, so the frame follows the sketch as it is
# on screen rather than as it was last saved.
live_document = None


def _live(path: str, kind):
    """The document behind a file as it is open in the window now, if it
    is and it is a ``kind``; None when it is only on disk."""
    if live_document is None:
        return None
    try:
        held = live_document(path)
    except Exception:
        return None
    return held if isinstance(held, kind) else None


def open_frame(path: str):
    """A frame assembly to change: the one open in the window if it is,
    so the two do not part ways, or else read from its file."""
    from .assembly import AssemblyDocument
    held = _live(path, AssemblyDocument)
    if held is not None and getattr(held, "frame", None) is not None:
        return held
    return AssemblyDocument.load(path)


def _open_part(path: str):
    if live_document is not None:
        try:
            held = live_document(path)
        except Exception:
            held = None
        if held is not None and hasattr(held, "all_sketches"):
            return held
    from .document import Document
    doc = Document.load(path)
    doc.rebuild()
    return doc


def profile_face(kind: str, dims: Dict[str, float], source: str = ""):
    """The profile as a face on XY."""
    if kind == "angle":
        return equal_angle(dims["b"], dims["t"], dims.get("r1", 0.0),
                           dims.get("r2", 0.0))
    if kind == "square_tube":
        return square_tube(dims["b"], dims["t"], dims.get("ro", 0.0))
    if kind in _SHAPES:
        return _SHAPES[kind](**{k: float(v) for k, v in dims.items()
                        if k in COLUMNS[kind]})
    if kind == "sketch":
        doc = _open_part(source)
        for name, value in dims.items():
            try:
                doc.set_parameter(name, repr(float(value)))
            except Exception:
                raise KernelError("the profile sketch has nothing called %s"
                                  % name)
        doc.rebuild()
        sketches = list(doc.all_sketches().values())
        if not sketches:
            raise KernelError("the profile part has no sketch")
        sketch = sketches[0]
        faces = kernel.sketch_faces(sketch)
        if not faces:
            raise KernelError("the profile sketch is not closed")
        face = faces[0] if len(faces) == 1 else max(faces,
                                                    key=kernel.face_area)
        # into the sketch's own coordinates, on XY
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax3, gp_Dir, gp_Trsf
        p = sketch.plane
        move = gp_Trsf()
        move.SetTransformation(gp_Ax3(gp_Pnt(*p.origin), gp_Dir(*p.normal),
                                      gp_Dir(*p.xdir)))
        return kernel.faces(BRepBuilderAPI_Transform(face, move,
                                                     True).Shape())[0]
    raise KernelError("there is no profile kind %s" % kind)


# where a member's line runs through its profile: a box's corners, edge
# middles and middle, as Inventor's nine points
ANCHORS = ("tl", "tc", "tr", "ml", "mc", "mr", "bl", "bc", "br")


def anchor_point(face, anchor: str) -> Tuple[float, float]:
    x0, y0, _z0, x1, y1, _z1 = kernel.bounding_box(face)
    xs = {"l": x0, "c": (x0 + x1) / 2.0, "r": x1}
    ys = {"b": y0, "m": (y0 + y1) / 2.0, "t": y1}
    return xs[anchor[1]], ys[anchor[0]]


# ------------------------------------------------------------- the frame


@dataclass
class Member:
    """One frame member: the skeleton lines it runs along (one, or a
    straight run of several merged), its profile and how it sits."""

    id: int = 0
    sketch: int = 0             # the skeleton sketch its lines are in
    lines: List[int] = field(default_factory=list)
    family: str = ""
    size: str = ""
    anchor: str = "mc"
    offset_a: float = 0.0
    offset_b: float = 0.0
    rotate: float = 0.0
    mirror: bool = False
    material: str = ""
    part: str = ""              # the member's part file, from the frame's
    occurrence: int = 0
    # a pipe's: its bend radius (0 for its size's own) and insulation, a
    # thickness and material, made a part of its own beside the tube
    bend_radius: float = 0.0
    insulation: float = 0.0
    insulation_material: str = ""
    insulation_part: str = ""
    insulation_occurrence: int = 0
    # a pipe's route when it runs through more than one sketch: its lines
    # as [sketch, line] pairs, in the order they are walked
    segments: List[List[int]] = field(default_factory=list)
    error: str = ""
    # a pipe's line number ("100-CW-001") and which way it flows along
    # its run: "forward" from its first point, "back", or "" not said
    line_number: str = ""
    flow: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "sketch": self.sketch,
                "lines": list(self.lines),
                "family": self.family, "size": self.size,
                "anchor": self.anchor, "offset_a": self.offset_a,
                "offset_b": self.offset_b, "rotate": self.rotate,
                "mirror": self.mirror, "material": self.material,
                "part": self.part, "occurrence": self.occurrence,
                "bend_radius": self.bend_radius,
                "insulation": self.insulation,
                "insulation_material": self.insulation_material,
                "insulation_part": self.insulation_part,
                "insulation_occurrence": self.insulation_occurrence,
                "segments": [list(k) for k in self.segments],
                **({"line_number": self.line_number}
                   if self.line_number else {}),
                **({"flow": self.flow} if self.flow else {})}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Member":
        return cls(id=int(d.get("id", 0)),
                   sketch=int(d.get("sketch", 0)),
                   lines=[int(x) for x in d.get("lines", [])],
                   family=str(d.get("family", "")),
                   size=str(d.get("size", "")),
                   anchor=str(d.get("anchor", "mc")),
                   offset_a=float(d.get("offset_a", 0.0)),
                   offset_b=float(d.get("offset_b", 0.0)),
                   rotate=float(d.get("rotate", 0.0)),
                   mirror=bool(d.get("mirror", False)),
                   material=str(d.get("material", "")),
                   part=str(d.get("part", "")),
                   occurrence=int(d.get("occurrence", 0)),
                   bend_radius=float(d.get("bend_radius", 0.0)),
                   insulation=float(d.get("insulation", 0.0)),
                   insulation_material=str(d.get("insulation_material",
                                                 "")),
                   insulation_part=str(d.get("insulation_part", "")),
                   insulation_occurrence=int(d.get("insulation_occurrence",
                                                   0)),
                   segments=[[int(a), int(b)]
                             for a, b in d.get("segments", [])],
                   line_number=str(d.get("line_number", "")),
                   flow=str(d.get("flow", "")))


@dataclass
class FrameDefinition:
    """What makes a frame assembly a frame: its skeleton (a part file and
    the sketch in it) and its members."""

    skeleton: str = ""          # the skeleton part, relative to the frame
    sketch: int = 0             # the sketch feature's id in that part
    sketch_name: str = ""
    members: List[Member] = field(default_factory=list)
    treatments: List["Treatment"] = field(default_factory=list)
    # the pipe fittings put in where pipes meet: {key, part, occurrence}
    fittings: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"skeleton": self.skeleton, "sketch": self.sketch,
                "sketch_name": self.sketch_name,
                "members": [m.to_dict() for m in self.members],
                "treatments": [t.to_dict() for t in self.treatments],
                "fittings": [dict(f) for f in self.fittings]}

    def member(self, member_id: int) -> Optional[Member]:
        return next((m for m in self.members if m.id == member_id), None)

    @classmethod
    def from_dict(cls, d: Optional[Dict[str, Any]]
                  ) -> Optional["FrameDefinition"]:
        if not isinstance(d, dict):
            return None
        return cls(skeleton=str(d.get("skeleton", "")),
                   sketch=int(d.get("sketch", 0)),
                   sketch_name=str(d.get("sketch_name", "")),
                   members=[Member.from_dict(m) for m in d.get("members", [])],
                   treatments=[Treatment.from_dict(t)
                               for t in d.get("treatments", [])],
                   fittings=[dict(f) for f in d.get("fittings", [])])


# a part's straight edges are offered as lines too, so a frame or a pipe
# can go along a block's edges as well as a sketch's lines; past this many
# the part is a model, not a layout, and its edges are not offered
MODEL_EDGES_MAX = 400


class _EdgePlane:
    """What a member needs of a sketch plane: which way is up across it."""

    def __init__(self, normal) -> None:
        self.normal = tuple(normal)


def model_edges(doc) -> Dict[int, Tuple[Any, str, Dict[int, Any]]]:
    """A part's straight model edges, each as a sketch of one line, keyed
    by minus the edge's number: (a plane, "Edge n", {1: (start, end)}).

    Each takes the plane of a flat face beside it, so a tube along a
    block's edge lies flat on that face, as one along a sketch line lies
    on the sketch.  Numbered as the part's edges are explored, which holds
    while the part keeps its shape and only its sizes change: a block
    made longer keeps its members, each on its edge, longer.
    """
    shape = getattr(doc, "shape", None)
    if shape is None or shape.IsNull():
        return {}
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Line, GeomAbs_Plane
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE
    from OCP.TopExp import TopExp
    from OCP.TopTools import (TopTools_IndexedDataMapOfShapeListOfShape,
                              TopTools_IndexedMapOfShape)
    from OCP.TopoDS import TopoDS
    edges = TopTools_IndexedMapOfShape()
    TopExp.MapShapes_s(shape, TopAbs_EDGE, edges)
    if edges.Extent() > MODEL_EDGES_MAX:
        return {}
    faces_of = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, faces_of)
    out = {}
    for i in range(1, edges.Extent() + 1):
        edge = TopoDS.Edge_s(edges.FindKey(i))
        try:
            curve = BRepAdaptor_Curve(edge)
            if curve.GetType() != GeomAbs_Line:
                continue
            a = curve.Value(curve.FirstParameter())
            b = curve.Value(curve.LastParameter())
        except Exception:
            continue
        start, end = (a.X(), a.Y(), a.Z()), (b.X(), b.Y(), b.Z())
        if math.dist(start, end) < 1e-6:
            continue
        normal = None
        if faces_of.Contains(edge):
            for face in faces_of.FindFromKey(edge):
                try:
                    surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
                    if surface.GetType() == GeomAbs_Plane:
                        d = surface.Plane().Axis().Direction()
                        normal = (d.X(), d.Y(), d.Z())
                        break
                except Exception:
                    continue
        if normal is None:
            run = _unit(_sub(end, start))
            normal = (0.0, 0.0, 1.0) if abs(run[2]) < 0.9 else (1.0, 0.0, 0.0)
        out[-i] = (_EdgePlane(normal), "Edge %d" % i, {1: (start, end)})
    return out


def skeleton_sketches(path: str) -> Dict[int, Tuple[Any, str, Dict[int, Any]]]:
    """Every sketch of a skeleton part as it stands now, by its feature's
    id: (its plane, its name, {line id: (start, end)} in the part's
    coordinates).  The part's straight edges come too, under negative ids
    (model_edges)."""
    doc = _open_part(path)
    out = {}
    for sketch_id, sketch in doc.all_sketches().items():
        lines = {}
        for eid, entity in sketch.entities.items():
            if entity.kind != "line" or entity.construction:
                continue
            a = sketch.points[entity.points[0]]
            b = sketch.points[entity.points[1]]
            lines[eid] = (sketch.plane.to_3d(a.x, a.y),
                          sketch.plane.to_3d(b.x, b.y))
        owner = doc.feature(sketch_id)
        out[sketch_id] = (sketch.plane, getattr(owner, "name", sketch.name),
                          lines)
    out.update(model_edges(doc))
    return out


def skeleton_lines(path: str, sketch_id: int, sketch_name: str = ""):
    """One skeleton sketch's lines: (its plane, {line id: (start, end)})."""
    sketches = skeleton_sketches(path)
    found = sketches.get(sketch_id)
    if found is None and sketch_name:
        found = next((s for s in sketches.values() if s[1] == sketch_name),
                     None)
    if found is None:
        raise KernelError("the skeleton has no sketch %s"
                          % (sketch_name or sketch_id))
    return found[0], found[2]


def run_of(lines, ids: Sequence[int]):
    """The two ends of a member's lines: one line's, or a straight run of
    several merged into one."""
    points = []
    for i in ids:
        if i not in lines:
            raise KernelError("a line it runs along is gone from the "
                              "skeleton")
        points += list(lines[i])
    if len(ids) == 1:
        return lines[ids[0]]
    a, b = lines[ids[0]]
    d = _unit(_sub(b, a))
    for p in points:
        off = _sub(p, a)
        across = _sub(off, _mul(d, _dot(off, d)))
        if math.sqrt(_dot(across, across)) > 1e-6:
            raise KernelError("merged lines must run in one straight line")
    along = sorted(points, key=lambda p: _dot(_sub(p, a), d))
    return along[0], along[-1]


def mergeable_runs(lines, ids: Sequence[int]) -> List[List[int]]:
    """Merge Frame Members: the picked lines grouped into straight runs,
    each run touching end to end, in the order they were picked."""
    left = list(ids)
    runs = []
    while left:
        run = [left.pop(0)]
        grown = True
        while grown:
            grown = False
            for other in list(left):
                try:
                    run_of(lines, run + [other])
                except KernelError:
                    continue
                ends = [p for i in run for p in lines[i]]
                if any(math.dist(p, q) < 1e-6 for p in ends
                       for q in lines[other]):
                    run.append(other)
                    left.remove(other)
                    grown = True
        runs.append(run)
    return runs


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(_dot(a, a)) or 1.0
    return (a[0] / n, a[1] / n, a[2] / n)


def member_frame(start, end, plane_normal, rotate_deg: float = 0.0):
    """The member's axes in the skeleton: Z along the line, Y up out of
    the skeleton's sketch plane (or across it, for a line standing on it),
    X across; turned ``rotate_deg`` about Z.  Columns X, Y, Z."""
    import numpy as np
    z = _unit(_sub(end, start))
    up = _unit(plane_normal)
    if abs(_dot(up, z)) > 0.99:
        # a leg, standing on the plane: its Y keeps to the plane's X
        up = (1.0, 0.0, 0.0) if abs(z[0]) < 0.9 else (0.0, 1.0, 0.0)
        up = _unit(_sub(up, _mul(z, _dot(up, z))))
    y = _unit(_sub(up, _mul(z, _dot(up, z))))
    x = _cross(y, z)
    a = math.radians(rotate_deg)
    c, s = math.cos(a), math.sin(a)
    x, y = (tuple(c * x[i] + s * y[i] for i in range(3)),
            tuple(-s * x[i] + c * y[i] for i in range(3)))
    return np.array([x, y, z]).T


def member_placement(member: Member, face, start, end, plane_normal):
    """Where a member's part sits in the frame: its profile's anchor on
    the line's start, offset, turned, the part's Z along the line."""
    import numpy as np
    from .constraints3d import Placement, rotation_vector
    m = member_frame(start, end, plane_normal, member.rotate)
    ax, ay = anchor_point(face, member.anchor)
    local = np.array([ax - member.offset_a, ay - member.offset_b, 0.0])
    position = np.array(start, dtype=float) - m @ local
    return Placement([float(c) for c in position],
                     [float(c) for c in rotation_vector(m)])


def member_part_name(member: Member, fam: ProfileFamily) -> str:
    stem = re.sub(r"[^A-Za-z0-9_.-]+", " ", "%s %s" % (
        fam.standard or fam.name, member.size)).strip()
    return "%s %05d" % (stem, member.id)


# ------------------------------------------------------ a member's part
#
# Made as Inventor makes one: a sketch of the profile, its dimensions
# written in the part's parameters (G_B, G_T, G_RO and so on, from the
# family's table), extruded G_L long, then the end treatments' cuts.  So a
# member opened on its own is an ordinary part: the extrusion is a solid
# for whatever comes after it to join to or cut from, and the profile can
# be changed in its sketch.  The Frame Generator only ever touches the
# parameters, the sketch's place on Z and the end treatments; what is
# added after them stays.

PROFILE_SKETCH = "Profile"
EXTRUSION = "Extrusion"


def member_parameter(key: str) -> str:
    """The part parameter a family's column is written in: b is G_B."""
    return "G_" + re.sub(r"[^A-Za-z0-9_]", "_", key).upper()


class _Drawing:
    """A profile drawn into a sketch, mirrored across Y if it is, with
    its constraints and dimensions."""

    def __init__(self, sketch, mirror: bool) -> None:
        self.sketch = sketch
        self.k = -1.0 if mirror else 1.0

    def at(self, x: float, y: float) -> Tuple[float, float]:
        return (self.k * x, y)

    def point(self, x: float, y: float) -> int:
        found = self.sketch.point_at(*self.at(x, y), tol=1e-6)
        if found is None:
            raise KernelError("the profile's sketch lost a corner")
        return found

    def line(self, a, b) -> int:
        eid = self.sketch.add_line(self.at(*a), self.at(*b))
        p, q = self.sketch.entities[eid].points
        pa, pb = self.sketch.points[p], self.sketch.points[q]
        self.sketch.add_constraint(
            "horizontal" if abs(pa.y - pb.y) < 1e-9 else "vertical",
            entities=[eid])
        return eid

    def arc(self, centre, r: float, start_deg: float, end_deg: float) -> int:
        """Counter-clockwise from start to end as drawn unmirrored; a
        mirror turns it the other way round."""
        if self.k < 0:
            start_deg, end_deg = 180.0 - end_deg, 180.0 - start_deg
        return self.sketch.add_arc(self.at(*centre), r,
                                   math.radians(start_deg),
                                   math.radians(end_deg))

    def centre(self, eid: int) -> int:
        return self.sketch.entities[eid].points[0]

    def tangent(self, *pairs) -> None:
        for a, b in pairs:
            self.sketch.add_constraint("tangent", entities=[a, b])

    def equal(self, first: int, *others: int) -> None:
        for other in others:
            self.sketch.add_constraint("equal", entities=[first, other])

    def radius(self, eid: int, name: str) -> None:
        self.sketch.add_constraint("radius", entities=[eid],
                                   value=self.sketch.entities[eid].radius,
                                   expression=name)

    def across(self, kind: str, a: int, b: int, name: str) -> None:
        """A distance_x or distance_y, its points put in the order that
        makes it positive as drawn, so a mirror keeps the same value."""
        pa, pb = self.sketch.points[a], self.sketch.points[b]
        gap = (pb.x - pa.x) if kind == "distance_x" else (pb.y - pa.y)
        if gap < 0:
            a, b, gap = b, a, -gap
        self.sketch.add_constraint(kind, points=[a, b], value=gap,
                                   expression=name)


def _tube_sketch(d: _Drawing, b: float, t: float, ro: float) -> None:
    """A square hollow section, about the origin: the outside corners
    rounded at G_RO and the inside ones on the same centres, G_T in."""
    s = d.sketch

    def loop(h, r):
        lines = [d.line((-h + r, -h), (h - r, -h)),
                 d.line((h, -h + r), (h, h - r)),
                 d.line((h - r, h), (-h + r, h)),
                 d.line((-h, h - r), (-h, -h + r))]
        arcs = [d.arc((h - r, -h + r), r, -90, 0),
                d.arc((h - r, h - r), r, 0, 90),
                d.arc((-h + r, h - r), r, 90, 180),
                d.arc((-h + r, -h + r), r, 180, 270)]
        d.tangent(*[(arcs[i], lines[i]) for i in range(4)],
                  *[(arcs[i], lines[(i + 1) % 4]) for i in range(4)])
        d.equal(arcs[0], *arcs[1:])
        return lines, arcs

    h = b / 2.0
    lines, arcs = loop(h, ro)
    inner_lines, inner_arcs = loop(h - t, ro - t)
    d.radius(arcs[3], "G_RO")
    d.across("distance_x", d.point(-h, -h + ro), d.point(h, -h + ro), "G_B")
    d.across("distance_y", d.point(-h + ro, -h), d.point(-h + ro, h), "G_B")
    # held on the origin: the middle of the line between two corners'
    # centres
    origin = s.add_point(0.0, 0.0, fixed=True)
    diagonal = s.add_line_ids(d.centre(arcs[3]), d.centre(arcs[1]),
                              construction=True)
    s.add_constraint("midpoint", points=[origin], entities=[diagonal])
    for i in (1, 3):
        s.add_constraint("concentric", entities=[inner_arcs[i], arcs[i]])
    s.add_constraint("radial_gap", entities=[inner_arcs[3], arcs[3]],
                     value=t, expression="G_T")


def _angle_sketch(d: _Drawing, b: float, t: float, r1: float,
                  r2: float) -> None:
    """An equal angle, its heel on the origin and its legs along X and Y."""
    s = d.sketch
    legs = [d.line((0.0, 0.0), (b, 0.0)), d.line((b, 0.0), (b, t - r2))]
    toe = d.arc((b - r2, t - r2), r2, 0, 90)
    inside = d.line((b - r2, t), (t + r1, t))
    root = d.arc((t + r1, t + r1), r1, 180, 270)
    up = d.line((t, t + r1), (t, b - r2))
    toe2 = d.arc((t - r2, b - r2), r2, 0, 90)
    top = d.line((t - r2, b), (0.0, b))
    d.line((0.0, b), (0.0, 0.0))
    d.tangent((toe, legs[1]), (toe, inside), (root, inside), (root, up),
              (toe2, up), (toe2, top))
    heel = d.point(0.0, 0.0)
    s.add_constraint("fix", points=[heel])
    d.across("distance_x", heel, d.point(b, 0.0), "G_B")
    d.across("distance_y", heel, d.point(0.0, b), "G_B")
    d.across("distance_y", heel, d.point(b - r2, t), "G_T")
    d.across("distance_x", heel, d.point(t, t + r1), "G_T")
    d.radius(root, "G_R1")
    d.radius(toe, "G_R2")
    d.equal(toe, toe2)


def _fixed_sketch(sketch, face) -> None:
    """A profile's outline as it is, every point held: for a profile
    there is no drawing of with dimensions."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS
    explorer = TopExp_Explorer(face, TopAbs_EDGE)
    while explorer.More():
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(explorer.Current()))
        a = curve.Value(curve.FirstParameter())
        b = curve.Value(curve.LastParameter())
        if curve.GetType() == GeomAbs_Line:
            sketch.add_line((a.X(), a.Y()), (b.X(), b.Y()))
        elif curve.GetType() == GeomAbs_Circle:
            circle = curve.Circle()
            c = circle.Location()
            sense = 1.0 if circle.Axis().Direction().Z() > 0 else -1.0
            u0, u1 = curve.FirstParameter(), curve.LastParameter()
            r = circle.Radius()
            if abs(u1 - u0 - 2 * math.pi) < 1e-9:
                sketch.add_circle((c.X(), c.Y()), r)
            else:
                ang = [math.atan2(p.Y() - c.Y(), p.X() - c.X())
                       for p in (a, b)]
                if sense < 0:
                    ang.reverse()
                sketch.add_arc((c.X(), c.Y()), r, ang[0], ang[1])
        else:
            raise KernelError("the profile has a curve a sketch cannot hold")
        explorer.Next()
    for point in sketch.points.values():
        point.fixed = True


def member_sketch(kind: str, dims: Dict[str, float], source: str = "",
                  mirror: bool = False):
    """The profile as a sketch on XY, and the part parameters its
    dimensions read: (sketch, {name: value})."""
    from .sketch import Sketch, SketchPlane
    sketch = Sketch(SketchPlane(), PROFILE_SKETCH)
    values = {member_parameter(k): float(v) for k, v in dims.items()}
    d = _Drawing(sketch, mirror)
    try:
        if kind == "square_tube" and dims.get("ro", 0.0) > dims["t"] + 1e-6:
            _tube_sketch(d, dims["b"], dims["t"], dims["ro"])
        elif kind == "angle" and dims.get("r1", 0.0) > 1e-6 \
                and dims.get("r2", 0.0) > 1e-6:
            _angle_sketch(d, dims["b"], dims["t"], dims["r1"], dims["r2"])
        elif kind == "sketch" and not mirror:
            sketch, values = _copied_sketch(source, dims)
        else:
            raise KernelError("drawn as it is")
        # checked against the profile itself: a sketch that came out other
        # than the profile, or will not solve, is not worth having
        solved = Sketch.from_dict(sketch.to_dict())
        if not solved.solve(dict(values)):
            raise KernelError("its sketch does not solve")
        want = kernel.face_area(built_face(kind, dims, source, mirror))
        got = _area(kernel.sketch_profile(solved))
        if abs(got - want) > 1e-3 * max(want, 1.0):
            raise KernelError("its sketch is not the profile")
    except (KernelError, KeyError, ValueError):
        sketch = Sketch(SketchPlane(), PROFILE_SKETCH)
        _fixed_sketch(sketch, built_face(kind, dims, source, mirror))
        values = {member_parameter(k): float(v) for k, v in dims.items()}
    return sketch, values


def _area(shape) -> float:
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopoDS import TopoDS
    return sum(kernel.face_area(TopoDS.Face_s(f))
               for f in kernel.explore(shape, TopAbs_FACE))


def _copied_sketch(source: str, dims: Dict[str, float]):
    """A sketch profile's own sketch, moved on to XY, and the parameters
    it reads, with the table's row written in."""
    from .sketch import Sketch, SketchPlane
    doc = _open_part(source)
    sketches = list(doc.all_sketches().values())
    if not sketches:
        raise KernelError("the profile part has no sketch")
    data = sketches[0].to_dict()
    data["projections"] = []
    sketch = Sketch.from_dict(data)
    sketch.plane = SketchPlane()
    sketch.name = PROFILE_SKETCH
    values = {p.name: p.value for p in doc.params}
    named = {c.name: c for c in sketch.constraints.values() if c.name}
    for key, value in dims.items():
        if key in named:
            named[key].expression = repr(float(value))
            named[key].value = float(value)
        else:
            values[key] = float(value)
    return sketch, values


def _set_parameter(doc, name: str, value: float) -> None:
    text = "%.6g" % value
    held = doc.params.get(name)
    if held is None:
        doc.params.add(name, text, comment="Frame Generator")
    elif held.expression != text:
        doc.params.set_expression(name, text)


def write_member_part(path: str, member: Member, fam: ProfileFamily,
                      length: float, ends: Optional[Dict[str, Any]] = None
                      ) -> bool:
    """The member's part: its profile's sketch, extruded its length, and
    its ends as the end treatments leave them.  Written only when
    something in it changed; True when it was."""
    from .document import Document
    from .features import (ExtrudeFeature, FrameEndsFeature,
                           FrameMemberFeature, ProfileSelection,
                           SketchFeature)
    from .sketch import SketchPlane
    dims = fam.row(member.size)
    ends = ends or {}
    wanted = {"family": fam.id, "size": member.size, "kind": fam.kind,
              "dims": dims, "length": "%.6f" % length,
              "mirror": member.mirror,
              "source": fam.source,
              "extend_a": float(ends.get("extend_a", 0.0)),
              "extend_b": float(ends.get("extend_b", 0.0)),
              "cuts": [list(c) for c in ends.get("cuts", [])],
              "notches": [dict(n) for n in ends.get("notches", [])]}
    # A member's part is a part like any other: holes, cuts and whatever
    # else are put on it after the member, and stay there.  So only the
    # member's own features are brought up to date, in the part as it is
    # open now if it is, and nothing else in it is touched.
    doc, current = _live(path, Document), None
    if doc is None and os.path.exists(path):
        try:
            # only looked at; built below if it has to change
            doc = Document.load(path, build=False)
        except Exception:
            doc = None
    if doc is None:
        doc = Document()
    current = next((f for f in doc.features
                    if isinstance(f, FrameEndsFeature)), None)
    repaint = bool(getattr(member, "_material_said", False) and member.material
                   and doc.material != member.material)
    if current is not None and not repaint and all(
            getattr(current, k) == v for k, v in wanted.items()):
        return False
    profile = doc.feature(current.sketch_id) if current else None
    extrusion = doc.feature(current.extrude_id) if current else None
    redraw = current is None or profile is None or any(
        getattr(current, k) != wanted[k]
        for k in ("family", "kind", "source", "mirror"))
    if current is None:
        # a new part, or one the Frame Generator made before members were
        # sketches: its one Frame Member feature becomes the three
        old = next((f for f in doc.features
                    if isinstance(f, FrameMemberFeature)), None)
        at = doc.index_of(old.id) if old is not None else 0
        if old is not None:
            doc.remove_feature(old.id)
        profile = SketchFeature(name=PROFILE_SKETCH)
        doc.add_feature(profile, at)
        extrusion = ExtrudeFeature(name=EXTRUSION)
        extrusion.distance = "G_L"
        doc.add_feature(extrusion, at + 1)
        current = FrameEndsFeature()
        doc.add_feature(current, at + 2)
        current.sketch_id, current.extrude_id = profile.id, extrusion.id
    if redraw:
        sketch, values = member_sketch(fam.kind, dims, fam.source,
                                       member.mirror)
        profile.sketch = sketch
        for name in [p.name for p in doc.params]:
            if name.startswith("G_") and name != "G_L" \
                    and name not in values:
                try:
                    doc.params.remove(name)
                except Exception:
                    pass
    else:
        values = ({member_parameter(k): float(v) for k, v in dims.items()}
                  if fam.kind != "sketch"
                  else _copied_sketch(fam.source, dims)[1])
    for name, value in values.items():
        _set_parameter(doc, name, value)
    extend_a, extend_b = wanted["extend_a"], wanted["extend_b"]
    _set_parameter(doc, "G_L", length + extend_a + extend_b)
    # the sketch sits where the start end now is, so the extrusion runs
    # from there the whole length, ends and all
    profile.sketch.plane = SketchPlane((0.0, 0.0, -extend_a),
                                       (0.0, 0.0, 1.0), (1.0, 0.0, 0.0),
                                       name="XY Plane")
    # the whole sketch is the profile, the material inside its outline
    # less the holes, so it stays the profile however the sketch is
    # changed; picked regions are known by a point, which a new size moves
    extrusion.sketch_id = profile.id
    if redraw:
        extrusion.profiles = ProfileSelection()
    for key, value in wanted.items():
        setattr(current, key, value)
    current.name = "End Treatments"
    if member.material:
        doc.material = member.material
    elif redraw and fam.kind in KIND_MATERIALS:
        doc.material = KIND_MATERIALS[fam.kind]
    doc.properties["Description"] = "%s %s" % (fam.name, member.size)
    doc.properties["Stock Number"] = member.size
    doc.rebuild()
    # the length to cut it to: the longest it is, ends and all
    shape = getattr(doc, "shape", None)
    cut_length = length
    if shape is not None and not shape.IsNull():
        box = kernel.bounding_box(shape)
        cut_length = box[5] - box[2]
    doc.properties["Length"] = "%.3f" % cut_length
    doc.save(path)
    return True


def sync(frame_doc) -> List[str]:
    """Bring a frame assembly's members up to its skeleton as it is now:
    each member's part at its line's length, and its place on the line.
    Returns what went wrong, member by member."""
    fd = frame_doc.frame
    if fd is None:
        return []
    base = frame_doc.base_dir
    skeleton = os.path.normpath(os.path.join(base, fd.skeleton)) \
        if base and not os.path.isabs(fd.skeleton) else fd.skeleton
    problems = []
    try:
        sketches = skeleton_sketches(skeleton)
    except Exception as exc:
        for member in fd.members:
            member.error = "the skeleton cannot be read: %s" % exc
        return [str(exc)]
    by_id = {o.id: o for o in frame_doc.occurrences}
    frame_doc.frame_changed = False
    geos = member_geometries(fd, sketches, problems)
    ends = resolve(fd, straight(geos), problems)
    for member in fd.members:
        if member.id not in geos:
            continue
        try:
            geo = geos[member.id]
            fam = geo.fam
            length = geo.length
            if not member.part:
                member.part = member_part_name(member, fam) + ".icpart"
            path = os.path.join(base, member.part) if base else member.part
            if is_pipe(geo):
                from . import piping_parts
                if piping_parts.write_pipe_part(path, member, geo):
                    frame_doc.frame_changed = True
                if piping_parts.sync_insulation(frame_doc, member, geo):
                    frame_doc.frame_changed = True
            elif write_member_part(path, member, fam, length,
                                   ends.get(member.id)):
                frame_doc.frame_changed = True
            occurrence = by_id.get(member.occurrence)
            if occurrence is None:
                occurrence = frame_doc.place(path)
                member.occurrence = occurrence.id
                frame_doc.frame_changed = True
            occurrence.grounded = True
            placed = geo.placement
            if (occurrence.placement.to_dict() != placed.to_dict()):
                occurrence.placement = placed
                frame_doc.frame_changed = True
        except (KernelError, KeyError, ValueError) as exc:
            member.error = str(exc)
            problems.append("member %d: %s" % (member.id, exc))
    try:
        from . import piping_parts
        if piping_parts.sync_fittings(frame_doc,
                                      getattr(fd, "planned_fittings", [])):
            frame_doc.frame_changed = True
    except (KernelError, KeyError, ValueError) as exc:
        problems.append("fittings: %s" % exc)
    return problems


def member_geometries(fd: FrameDefinition, sketches, problems: List[str]
                      ) -> Dict[int, "MemberGeometry"]:
    """Each member as the skeleton places it now, by its id; what cannot
    be placed is told in ``problems`` and on the member."""
    out = {}
    for member in fd.members:
        member.error = ""
        try:
            fam = family(member.family)
            found = sketches.get(member.sketch or fd.sketch)
            if found is None:
                raise KernelError("its sketch is gone from the skeleton")
            plane, _name, lines = found
            if fam.kind in ROUTED_KINDS:
                if member.segments:
                    out[member.id] = pipe_geometry(
                        member, fam, all_lines(sketches), plane.normal,
                        [tuple(k) for k in member.segments])
                else:
                    out[member.id] = pipe_geometry(member, fam, lines,
                                                   plane.normal)
                continue
            start, end = run_of(lines, member.lines)
            if math.dist(start, end) < 1e-6:
                raise KernelError("its line has no length")
            out[member.id] = MemberGeometry(member, fam, start, end,
                                            plane.normal)
        except (KernelError, KeyError, ValueError) as exc:
            member.error = str(exc)
            problems.append("member %d: %s" % (member.id, exc))
    fit_pipes(fd, out, problems)
    return out


def fit_pipes(fd: FrameDefinition, geos: Dict[int, "MemberGeometry"],
              problems: List[str]) -> None:
    """The fittings where separate pipes meet, kept on the frame as
    ``planned_fittings``, and each pipe cut back into its sockets."""
    from . import piping, piping_fittings
    fd.planned_fittings = []
    if not any(is_pipe(g) for g in geos.values()):
        return
    fd.planned_fittings, trims = piping_fittings.plan(geos, problems)
    for mid, back in trims.items():
        geo = geos[mid]
        try:
            pts = piping_fittings.trim(geo.local_points, back.get("a", 0.0),
                                       back.get("b", 0.0))
            geo.route = piping.route(pts, geo.route.radius)
            geo.length = geo.route.length
        except KernelError as exc:
            geo.member.error = str(exc)
            problems.append("member %d: %s" % (mid, exc))


def all_lines(sketches) -> Dict[Tuple[int, int], Any]:
    """Every line of every sketch of a skeleton, by (sketch, line): what a
    pipe running from one sketch into another is routed through."""
    return {(sid, lid): ends for sid, found in sketches.items()
            for lid, ends in found[2].items()}


def pipe_geometry(member: Member, fam: "ProfileFamily", lines, normal,
                  keys=None) -> "MemberGeometry":
    """A pipe as the skeleton places it: its part sits on the run's
    first point, Z up its first leg, and its route is in the part's own
    coordinates.  ``keys`` are its lines in ``lines`` when not
    ``member.lines``."""
    from . import piping
    points = piping.run_points(lines, list(keys) if keys is not None
                               else member.lines)
    member.anchor, member.offset_a, member.offset_b = "mc", 0.0, 0.0
    geo = MemberGeometry(member, fam, points[0], points[1], normal)
    local = [geo.to_local(p) for p in points]
    geo.local_points = local
    geo.route = piping.route(local, piping.radius_of(member, geo.dims))
    geo.length = geo.route.length
    return geo


def is_pipe(geo) -> bool:
    return getattr(geo, "route", None) is not None


def straight(geos: Dict[int, "MemberGeometry"]
             ) -> Dict[int, "MemberGeometry"]:
    """The members end treatments work on: all but the pipes."""
    return {k: g for k, g in geos.items() if not is_pipe(g)}


def skeleton_path(frame_doc) -> str:
    fd = frame_doc.frame
    base = frame_doc.base_dir
    return os.path.normpath(os.path.join(base, fd.skeleton)) \
        if base and not os.path.isabs(fd.skeleton) else fd.skeleton


def geometry_solid(geo: "MemberGeometry", ends: Optional[Dict[str, Any]]
                   = None, insulation: bool = False):
    """A member's solid in its part's coordinates: a pipe bent along its
    route (or its insulation), any other member its extruded profile."""
    if is_pipe(geo):
        from . import piping
        d, t = geo.dims["d"], geo.dims.get("t", 0.0)
        if insulation:
            thk = geo.member.insulation
            return piping.tube_solid(geo.route.points, d + 2 * thk, thk,
                                     geo.route.radius)
        return piping.tube_solid(geo.route.points, d, t, geo.route.radius)
    e = ends or {}
    return member_solid(geo.fam.kind, geo.dims, geo.fam.source,
                        geo.member.mirror, geo.length,
                        e.get("extend_a", 0.0), e.get("extend_b", 0.0),
                        e.get("cuts", []), e.get("notches", []))


_FRAME_CACHE: Dict[str, Tuple[float, Optional[FrameDefinition]]] = {}


def read_frame(path: str) -> Optional[FrameDefinition]:
    """A frame assembly's definition, read once per change of the file;
    None for an assembly that is not a frame."""
    from . import fileformat
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return None
    key = os.path.normcase(os.path.abspath(path))
    held = _FRAME_CACHE.get(key)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        fd = FrameDefinition.from_dict(
            (fileformat.read(path).geometry or {}).get("frame"))
    except Exception:
        fd = None
    _FRAME_CACHE[key] = (stamp, fd)
    return fd


def is_frame(path: str) -> bool:
    """Whether an assembly file is a frame assembly."""
    return read_frame(path) is not None


_MEMBER_CACHE: Dict[str, Tuple[float, bool]] = {}


def is_member_part(path: str) -> bool:
    """Whether a part file is a frame member's, made by the Frame
    Generator."""
    from . import fileformat
    try:
        stamp = os.path.getmtime(path)
    except OSError:
        return False
    key = os.path.normcase(os.path.abspath(path))
    held = _MEMBER_CACHE.get(key)
    if held is not None and held[0] == stamp:
        return held[1]
    try:
        features = (fileformat.read(path).geometry or {}).get("features", [])
        found = any(isinstance(f, dict) and f.get("type") in (
            "frame_member", "frame_ends", "pipe_run") for f in features)
    except Exception:
        found = False
    _MEMBER_CACHE[key] = (stamp, found)
    return found


def refresh(path: str) -> List[str]:
    """A frame assembly brought up to its skeleton, and saved when that
    changed anything: what an assembly placing it does before it builds,
    so a skeleton edited since moves the members."""
    from .assembly import AssemblyDocument
    held = _live(path, AssemblyDocument)
    if held is not None and getattr(held, "frame", None) is not None:
        # open in the window: that is the frame the assembly is shown, so
        # it is the one brought up, and built again to show it
        held.rebuild()
        if getattr(held, "frame_changed", False):
            held.save(path)
        return ["member %d: %s" % (m.id, m.error)
                for m in held.frame.members if m.error]
    frame_doc = AssemblyDocument.load(path)
    problems = sync(frame_doc)
    if getattr(frame_doc, "frame_changed", False):
        frame_doc.save(path)
    return problems


def frame_folder(parent, number: int) -> str:
    """Where frame ``number`` of an assembly goes: F10.icasm's Frame0003
    in F10/Frame0003, as Inventor puts it."""
    return os.path.join(parent.base_dir, parent.title, "Frame%04d" % number)


def member_runs(fam: "ProfileFamily", lines, line_ids: Sequence[int],
                merge: bool) -> List[List[int]]:
    """The members picked lines make: a pipe's lines meeting end to end
    are one run; others one member a line, or straight runs merged."""
    if fam.kind in ROUTED_KINDS:
        from . import piping
        return piping.runs(lines, list(line_ids)) if merge \
            else [[i] for i in line_ids]
    return mergeable_runs(lines, list(line_ids)) if merge \
        else [[i] for i in line_ids]


def insert(parent, skeleton_occurrence, sketch_id: int, line_ids,
           family_id: str, size: str, anchor: str = "mc",
           offset_a: float = 0.0, offset_b: float = 0.0, rotate: float = 0.0,
           mirror: bool = False, merge: bool = False, material: str = "",
           frame_occurrence=None, bend_radius: float = 0.0,
           insulation: float = 0.0, insulation_material: str = "",
           segments=None):
    """Insert Frame: members on the picked skeleton lines.  The first
    insert on a skeleton makes the frame assembly, beside the parent in a
    folder of its own, and places it in the parent following the
    skeleton; later ones add to it.  Returns the frame assembly."""
    from .assembly import AssemblyDocument
    if not parent.path:
        raise ValueError("save the assembly first: the frame's files go "
                         "beside it")
    fam = family(family_id)
    fam.row(size)
    skeleton = parent.component_path(skeleton_occurrence)
    if skeleton is None:
        raise ValueError("the skeleton's file cannot be found")
    sketches = skeleton_sketches(skeleton)
    if sketch_id not in sketches:
        raise ValueError("the skeleton has no sketch %s" % sketch_id)
    if frame_occurrence is not None:
        frame_path = parent.component_path(frame_occurrence)
        frame_doc = AssemblyDocument.load(frame_path)
    else:
        # Inventor's layout: a folder named for the assembly beside it, and
        # in that one folder per frame, the frame and its members' parts
        number = 1
        while os.path.exists(frame_folder(parent, number)):
            number += 1
        folder = frame_folder(parent, number)
        os.makedirs(folder)
        frame_doc = AssemblyDocument()
        frame_doc.path = os.path.join(folder, "Frame%04d.icasm" % number)
        frame_doc.frame = FrameDefinition(
            skeleton=os.path.relpath(skeleton, folder).replace(os.sep, "/"),
            sketch=sketch_id, sketch_name=sketches[sketch_id][1])
    fd = frame_doc.frame
    if segments is not None:
        # a pipe through lines of any of the skeleton's sketches, given as
        # (sketch, line): each run is one member, its route kept whole
        keys = [tuple(int(c) for c in k) for k in segments]
        runs = member_runs(fam, all_lines(sketches), keys, merge)
    else:
        lines = sketches[sketch_id][2]
        runs = member_runs(fam, lines, list(line_ids), merge)
    next_id = max([m.id for m in fd.members] + [0]) + 1
    for run in runs:
        route: List[List[int]] = []
        home = sketch_id
        if segments is not None:
            home = run[0][0]
            route = [list(k) for k in run] \
                if any(k[0] != home for k in run) else []
            run = [k[1] for k in run if k[0] == home] if not route \
                else [k[1] for k in run]
        fd.members.append(Member(id=next_id, sketch=home, lines=run,
                                 segments=route,
                                 family=family_id,
                                 size=size, anchor=anchor,
                                 offset_a=offset_a, offset_b=offset_b,
                                 rotate=rotate, mirror=mirror,
                                 material=material, bend_radius=bend_radius,
                                 insulation=insulation,
                                 insulation_material=insulation_material))
        next_id += 1
    problems = sync(frame_doc)
    frame_doc.save(frame_doc.path)
    from OCP.TopAbs import TopAbs_SOLID
    if skeleton_occurrence.shape is None or not kernel.explore(
            skeleton_occurrence.shape, TopAbs_SOLID):
        # lines to lay the frame out by: nothing to make, buy or weigh
        skeleton_occurrence.reference = True
    if frame_occurrence is None:
        frame_occurrence = parent.place(frame_doc.path)
        frame_occurrence.grounded = True
    frame_occurrence.follows = skeleton_occurrence.id
    frame_occurrence.placement = skeleton_occurrence.placement.copy()
    parent.modified = True
    return frame_doc, frame_occurrence, problems


# ------------------------------------------------------- end treatments
#
# Inventor's Frame panel: Miter, Corner Joint, Trim - Extend To Face, Notch
# and Lengthen - Shorten.  Each is kept in the frame, by the members it
# joins, and worked out afresh from the skeleton every time the frame is
# brought up to it, so a treated corner follows a sketch edit as the bare
# members do.  What a treatment does to a member lands in that member's
# part: how far each end runs past its line, the planes it is cut off at,
# and the shapes notched out of it.  A later treatment on the same end of a
# member replaces an earlier one there, as Inventor's does; a Lengthen -
# Shorten adds to whatever the end has.

TREATMENTS = ("miter", "corner", "trim_face", "notch", "lengthen")


@dataclass
class Treatment:
    id: int = 0
    kind: str = "miter"
    members: List[int] = field(default_factory=list)
    others: List[int] = field(default_factory=list)
    params: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "kind": self.kind,
                "members": list(self.members), "others": list(self.others),
                "params": dict(self.params)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Treatment":
        return cls(id=int(d.get("id", 0)), kind=str(d.get("kind", "miter")),
                   members=[int(x) for x in d.get("members", [])],
                   others=[int(x) for x in d.get("others", [])],
                   params=dict(d.get("params") or {}))


def built_face(kind: str, dims: Dict[str, float], source: str = "",
               mirror: bool = False):
    """The profile as a member's part has it: mirrored if it is."""
    face = profile_face(kind, dims, source)
    if mirror:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        from OCP.gp import gp_Ax2, gp_Dir, gp_Trsf
        flip = gp_Trsf()
        flip.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
        face = kernel.faces(BRepBuilderAPI_Transform(face, flip,
                                                     True).Shape())[0]
    return face


def _samples(face, per_edge: int = 12) -> List[Tuple[float, float]]:
    """Points round a profile's edges, enough to find how far it reaches
    in any direction."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.TopAbs import TopAbs_EDGE
    from OCP.TopoDS import TopoDS
    out = []
    for edge in kernel.explore(face, TopAbs_EDGE):
        curve = BRepAdaptor_Curve(TopoDS.Edge_s(edge))
        u0, u1 = curve.FirstParameter(), curve.LastParameter()
        for i in range(per_edge + 1):
            p = curve.Value(u0 + (u1 - u0) * i / per_edge)
            out.append((p.X(), p.Y()))
    return out


class MemberGeometry:
    """A member as the skeleton places it: its line, its axes, where its
    part sits, and its profile in the part's own coordinates."""

    def __init__(self, member: Member, fam: "ProfileFamily", start, end,
                 normal) -> None:
        import numpy as np
        self.member = member
        self.fam = fam
        self.route = None           # a pipe's bends, from pipe_geometry
        self.start = tuple(float(c) for c in start)
        self.end = tuple(float(c) for c in end)
        self.length = math.dist(self.start, self.end)
        self.dir = _unit(_sub(self.end, self.start))
        self.normal = normal
        dims = fam.row(member.size)
        self.dims = dims
        plain = profile_face(fam.kind, dims, fam.source)
        self.face = built_face(fam.kind, dims, fam.source, member.mirror)
        self.placement = member_placement(member, plain, self.start,
                                          self.end, normal)
        self.m = self.placement.matrix()
        self.pos = np.array(self.placement.position, dtype=float)
        ax, ay = anchor_point(plain, member.anchor)
        self.line_xy = (ax - member.offset_a, ay - member.offset_b)
        self.points = _samples(self.face)
        self.reach = max(math.hypot(x - self.line_xy[0], y - self.line_xy[1])
                         for x, y in self.points) if self.points else 0.0

    def to_local(self, w):
        import numpy as np
        return tuple(float(c) for c in self.m.T @ (np.asarray(w, float)
                                                   - self.pos))

    def dir_local(self, d):
        import numpy as np
        return tuple(float(c) for c in self.m.T @ np.asarray(d, float))

    def to_world(self, q):
        import numpy as np
        return tuple(float(c) for c in self.pos + self.m @ np.asarray(q,
                                                                      float))

    def dir_world(self, d):
        import numpy as np
        return tuple(float(c) for c in self.m @ np.asarray(d, float))

    def end_point(self, end: str):
        return self.start if end == "a" else self.end

    def outward(self, end: str):
        return _mul(self.dir, -1.0) if end == "a" else self.dir

    def nearer_end(self, point) -> str:
        return "a" if math.dist(self.start, point) <= math.dist(
            self.end, point) else "b"

    def face_plane(self, toward, far: bool = False):
        """The plane of this member's side facing ``toward`` (a world
        direction), or the far side: (a point, the direction out of it),
        both in the world, running along the member."""
        u = self.dir_local(toward)
        ux, uy = u[0], u[1]
        n = math.hypot(ux, uy)
        if n < 1e-9:
            raise KernelError("the members run the same way")
        ux, uy = ux / n, uy / n
        reach = [x * ux + y * uy for x, y in self.points]
        s = min(reach) if far else max(reach)
        point = self.to_world((s * ux, s * uy, 0.0))
        out = self.dir_world((ux, uy, 0.0))
        return point, (out if not far else _mul(out, -1.0))


def _closest(a0, da, b0, db):
    """The nearest points of two lines, and their parameters."""
    w = _sub(a0, b0)
    a, b, c = _dot(da, da), _dot(da, db), _dot(db, db)
    d, e = _dot(da, w), _dot(db, w)
    den = a * c - b * b
    if abs(den) < 1e-12:
        raise KernelError("the members are parallel")
    s = (b * e - c * d) / den
    t = (a * e - b * d) / den
    pa = tuple(a0[i] + s * da[i] for i in range(3))
    pb = tuple(b0[i] + t * db[i] for i in range(3))
    return pa, pb, s, t


def _reach_to(geo: MemberGeometry, end: str, point, cut) -> float:
    """How far an end must run past its line for all of its profile to
    get to the plane through ``point`` with ``cut`` the side cut away."""
    out = geo.outward(end)
    c = _dot(out, cut)
    if c < 0.05:
        raise KernelError("member %d does not run into that plane"
                          % geo.member.id)
    t = _dot(_sub(point, geo.end_point(end)), cut) / c
    spread = geo.reach * math.sqrt(max(0.0, 1.0 - c * c)) / c
    return max(0.0, t + spread + 1.0)


def _corner_of(a: MemberGeometry, b: MemberGeometry):
    """Where two members meet: the point, the end of each at it, and each
    one's direction from it into its own length."""
    pa, pb, _s, _t = _closest(a.start, a.dir, b.start, b.dir)
    corner = tuple((pa[i] + pb[i]) / 2.0 for i in range(3))
    ea, eb = a.nearer_end(corner), b.nearer_end(corner)
    return corner, ea, eb, _mul(a.outward(ea), -1.0), \
        _mul(b.outward(eb), -1.0)


def _miter(a, b, gap: float, split: bool):
    corner, ea, eb, da, db = _corner_of(a, b)
    n = _sub(da, db)
    if math.sqrt(_dot(n, n)) < 1e-9:
        raise KernelError("members %d and %d run on in one line"
                          % (a.member.id, b.member.id))
    n = _unit(n)
    ga, gb = (gap / 2.0, gap / 2.0) if split else (gap, 0.0)
    pa = tuple(corner[i] + n[i] * ga for i in range(3))
    pb = tuple(corner[i] - n[i] * gb for i in range(3))
    return [(a, ea, pa, _mul(n, -1.0)), (b, eb, pb, n)]


def _corner_joint(a, b, gap: float, extend: bool):
    """``a`` trimmed to ``b``'s near side, ``b`` run on to ``a``'s far
    side: a butt joint."""
    corner, ea, eb, da, db = _corner_of(a, b)
    point, out = b.face_plane(da)
    point = tuple(point[i] + out[i] * gap for i in range(3))
    cuts = [(a, ea, point, _mul(out, -1.0))]
    # a member that runs on past the joint (a post on a rail) is not ended
    # there; one that stops about at it is, on the far side of the other
    if extend and math.dist(b.end_point(eb), corner) <= a.reach + b.reach + 1:
        far, far_out = a.face_plane(db, far=True)
        cuts.append((b, eb, far, far_out))
    return cuts


def _trim_face(geo, point, normal, offset: float):
    """A member's nearer end run to, or cut back to, a plane."""
    n = _unit(normal)
    t = [_dot(_sub(geo.end_point(e), point), n) for e in ("a", "b")]
    # the end nearer the plane, and the side of it away from the member
    end = "a" if abs(t[0]) <= abs(t[1]) else "b"
    keep = t[1] if end == "a" else t[0]
    cut = n if keep < 0 else _mul(n, -1.0)
    p = tuple(point[i] - cut[i] * offset for i in range(3))
    return [(geo, end, p, cut)]


def resolve(fd: "FrameDefinition", geos: Dict[int, MemberGeometry],
            problems: List[str]) -> Dict[int, Dict[str, Any]]:
    """Every member's ends as the treatments leave them: how far each runs
    past its line, the planes it is cut off at, in its part's coordinates,
    and what is notched out of it."""
    ends: Dict[int, Dict[str, Any]] = {
        mid: {"cut": {}, "shift": {"a": 0.0, "b": 0.0}, "notch": []}
        for mid in geos}
    notches = []
    for t in fd.treatments:
        try:
            p = t.params
            gap = float(p.get("gap", 0.0))
            cuts = []
            if t.kind == "miter":
                for a_id, b_id in zip(t.members[0::2], t.members[1::2]):
                    cuts += _miter(geos[a_id], geos[b_id], gap,
                                   bool(p.get("split", True)))
            elif t.kind == "corner":
                for a_id in t.members:
                    for b_id in t.others:
                        cuts += _corner_joint(geos[a_id], geos[b_id], gap,
                                              bool(p.get("extend", True)))
            elif t.kind == "trim_face":
                for a_id in t.members:
                    cuts += _trim_face(geos[a_id], p["point"], p["normal"],
                                       float(p.get("offset", 0.0)))
            elif t.kind == "notch":
                notches.append(t)
            elif t.kind == "lengthen":
                amount = float(p.get("amount", 0.0))
                side = p.get("side", "b")
                for mid in t.members:
                    shift = ends[mid]["shift"]
                    if side == "both":
                        shift["a"] += amount / 2.0
                        shift["b"] += amount / 2.0
                    else:
                        shift[side] += amount
            made: Dict[Tuple[int, str], List[Any]] = {}
            for geo, end, point, cut in cuts:
                made.setdefault((geo.member.id, end), []).append((point, cut))
            for (mid, end), planes in made.items():
                if t.kind == "corner" and mid not in t.members:
                    # run on to the far side of the furthest one it holds
                    planes = [max(planes, key=lambda p: _reach_to(
                        geos[mid], end, *p))]
                elif t.kind != "corner":
                    planes = planes[-1:]
                ends[mid]["cut"][end] = planes
        except (KeyError, KernelError, ValueError, TypeError) as exc:
            problems.append("%s %d: %s" % (t.kind, t.id, exc))
    out: Dict[int, Dict[str, Any]] = {}
    for mid, geo in geos.items():
        e = ends[mid]
        ext = {"a": e["shift"]["a"], "b": e["shift"]["b"]}
        planes = []
        for end, held in e["cut"].items():
            reach = []
            for point, cut in held:
                try:
                    reach.append(_reach_to(geo, end, point, cut))
                except KernelError as exc:
                    problems.append(str(exc))
                    continue
                # a lengthened end takes its cut along with it
                moved = _mul(geo.outward(end), e["shift"][end])
                point = tuple(point[i] + moved[i] for i in range(3))
                planes.append([round(c, 6) for c in geo.to_local(point)]
                              + [round(c, 9) for c in geo.dir_local(cut)])
            if reach:
                ext[end] = max(reach) + e["shift"][end]
        out[mid] = {"extend_a": round(ext["a"], 6),
                    "extend_b": round(ext["b"], 6),
                    "cuts": planes, "notches": []}
    for t in notches:
        for a_id in t.members:
            for b_id in t.others:
                try:
                    _notch(geos[a_id], geos[b_id], out,
                           float(t.params.get("gap", 0.0)))
                except (KeyError, KernelError) as exc:
                    problems.append("notch %d: %s" % (t.id, exc))
    return out


def _notch(a: MemberGeometry, b: MemberGeometry, out, gap: float) -> None:
    """``b``'s outline cut out of ``a``; when ``b`` crosses ``a`` at its
    end, run it to the far side or the axial plane of a round post."""
    _pa, _pb, s, _t = _closest(a.start, a.dir, b.start, b.dir)
    near_end = None
    if s < b.reach + 1.0:
        near_end = "a"
    elif s > a.length - b.reach - 1.0:
        near_end = "b"
    if near_end is not None:
        into = _mul(a.outward(near_end), -1.0)
        far, far_out = b.face_plane(into, far=True)
        if a.fam.kind == b.fam.kind == "round_tube":
            # A post spanning the arm's width cuts it completely in two.
            # Stop at the axial plane, before the far-side crescents.
            pa, pb, _, _ = _closest(a.pos, a.dir, b.pos, b.dir)
            if math.dist(pa, pb) + a.dims["d"] / 2 <= b.dims["d"] / 2 + 1e-6:
                far = pb
        ext = _reach_to(a, near_end, far, far_out)
        key = "extend_a" if near_end == "a" else "extend_b"
        out[a.member.id][key] = round(max(out[a.member.id][key], ext), 6)
        out[a.member.id]["cuts"].append(
            [round(c, 6) for c in a.to_local(far)]
            + [round(c, 9) for c in a.dir_local(far_out)])
    nb = out[b.member.id]
    # b's part coordinates into a's
    rot = a.m.T @ b.m
    move = a.m.T @ (b.pos - a.pos)
    matrix = [float(rot[i, j]) for i in range(3) for j in range(3)] + \
        [float(c) for c in move]
    out[a.member.id]["notches"].append({
        "kind": b.fam.kind, "dims": dict(b.dims), "source": b.fam.source,
        "mirror": b.member.mirror, "gap": gap,
        "z0": -nb["extend_a"], "z1": b.length + nb["extend_b"],
        "matrix": [round(c, 9) for c in matrix]})


def notch_tool(n: Dict[str, Any]):
    """A notching member's outline, grown by the gap and filled, run its
    length, in the notched member's coordinates."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_Transform)
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffset
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_Arc
    from OCP.gp import gp_Trsf
    face = built_face(n["kind"], n["dims"], n.get("source", ""),
                      bool(n.get("mirror", False)))
    outer = BRepTools.OuterWire_s(face)
    gap = float(n.get("gap", 0.0))
    if gap > 1e-9:
        grow = BRepOffsetAPI_MakeOffset(outer, GeomAbs_Arc)
        grow.Perform(gap)
        from OCP.TopAbs import TopAbs_WIRE
        from OCP.TopoDS import TopoDS
        outer = TopoDS.Wire_s(kernel.explore(grow.Shape(), TopAbs_WIRE)[0])
    filled = BRepBuilderAPI_MakeFace(outer, True).Face()
    z0, z1 = float(n["z0"]), float(n["z1"])
    solid = kernel.extrude(kernel.translate(filled, (0.0, 0.0, z0)),
                           (0.0, 0.0, 1.0), z1 - z0)
    m = n["matrix"]
    trsf = gp_Trsf()
    trsf.SetValues(m[0], m[1], m[2], m[9], m[3], m[4], m[5], m[10],
                   m[6], m[7], m[8], m[11])
    return BRepBuilderAPI_Transform(solid, trsf, True).Shape()


def half_space(cut: Sequence[float]):
    """What a cut plane takes away: everything past it, as a solid."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace
    from OCP.gp import gp_Dir, gp_Pln
    p, n = cut[:3], cut[3:6]
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*p), gp_Dir(*n))).Face()
    ref = gp_Pnt(p[0] + n[0], p[1] + n[1], p[2] + n[2])
    return BRepPrimAPI_MakeHalfSpace(face, ref).Solid()


def member_solid(kind, dims, source, mirror, length, extend_a=0.0,
                 extend_b=0.0, cuts=(), notches=()):
    """A member as its part builds it, in the part's coordinates."""
    face = built_face(kind, dims, source, mirror)
    total = length + extend_a + extend_b
    if total <= 1e-6:
        raise KernelError("it is shortened to nothing")
    solid = kernel.extrude(kernel.translate(face, (0.0, 0.0, -extend_a)),
                           (0.0, 0.0, 1.0), total)
    for cut in cuts:
        solid = kernel.boolean(solid, half_space(cut), "cut")
    for n in notches:
        solid = kernel.boolean(solid, notch_tool(n), "cut")
    return solid


# ----------------------------------------------- changing a frame after

CHANGEABLE = ("family", "size", "anchor", "offset_a", "offset_b", "rotate",
              "mirror", "material", "bend_radius", "insulation",
              "insulation_material")


def change_members(frame_doc, member_ids: Sequence[int], **fields
                   ) -> List[str]:
    """Change Frame: new values for some members, the rest left as they
    are.  A member that changes family or size gets a part named for what
    it is now, and the old one goes.  Returns what went wrong."""
    fd = frame_doc.frame
    if fd is None:
        raise ValueError("that is not a frame")
    unknown = set(fields) - set(CHANGEABLE)
    if unknown:
        raise ValueError("cannot change %s" % ", ".join(sorted(unknown)))
    if "family" in fields or "size" in fields:
        fam = family(fields.get("family") or fd.member(member_ids[0]).family)
        if "size" in fields:
            fam.row(fields["size"])
    base = frame_doc.base_dir
    for mid in member_ids:
        member = fd.member(mid)
        if member is None:
            continue
        renamed = any(k in fields and fields[k] != getattr(member, k)
                      for k in ("family", "size"))
        for key, value in fields.items():
            setattr(member, key, value)
        # said now, so it goes on the part even where nothing else changes
        member._material_said = "material" in fields
        if renamed and member.part:
            # renamed for what it is now, not made again: whatever was
            # put on the part after the member goes with it
            old = os.path.join(base, member.part) if base else member.part
            part = member_part_name(member, family(member.family)) \
                + ".icpart"
            new = os.path.join(base, part) if base else part
            if member.occurrence:
                frame_doc.remove_occurrence(member.occurrence)
            member.occurrence = 0
            member.part = part
            if member.insulation_occurrence:
                # made again under its new name by the sync
                frame_doc.remove_occurrence(member.insulation_occurrence)
                member.insulation_occurrence = 0
                old_ins = os.path.join(base, member.insulation_part) \
                    if base else member.insulation_part
                member.insulation_part = ""
                try:
                    if os.path.exists(old_ins):
                        os.remove(old_ins)
                except OSError:
                    pass
            held = _live(old, object)
            try:
                if os.path.exists(old) and os.path.normcase(old) \
                        != os.path.normcase(new):
                    os.replace(old, new)
                    if held is not None:
                        # open in a tab: it follows the file
                        held.path = new
            except OSError:
                pass
    problems = sync(frame_doc)
    frame_doc.save(frame_doc.path)
    return problems


def meeting_pairs(frame_doc, member_ids: Sequence[int]) -> List[int]:
    """Miter every corner: of the picked members, each two whose lines
    meet end to end at an angle, as one list two by two, the way a miter
    takes them.  Six sides of a hexagon picked give its six corners."""
    fd = frame_doc.frame
    if fd is None:
        return []
    geos = straight(member_geometries(fd, skeleton_sketches(
        skeleton_path(frame_doc)), []))
    picked = [m for m in dict.fromkeys(member_ids) if m in geos]
    out: List[int] = []
    for i, a in enumerate(picked):
        for b in picked[i + 1:]:
            ga, gb = geos[a], geos[b]
            if abs(_dot(ga.dir, gb.dir)) > 1 - 1e-9:
                continue            # in one line, or side by side
            if any(math.dist(p, q) < 1e-3 for p in (ga.start, ga.end)
                   for q in (gb.start, gb.end)):
                out += [a, b]
    return out


def add_treatment(frame_doc, kind: str, members: Sequence[int],
                  others: Sequence[int] = (), **params) -> Tuple[
                      "Treatment", List[str]]:
    """An end treatment on some members, kept in the frame and made
    straight away.  Returns it and what went wrong."""
    fd = frame_doc.frame
    if fd is None:
        raise ValueError("that is not a frame")
    if kind not in TREATMENTS:
        raise ValueError("there is no end treatment %s" % kind)
    known = {m.id for m in fd.members}
    for mid in list(members) + list(others):
        if mid not in known:
            raise ValueError("the frame has no member %d" % mid)
    if kind == "miter" and (len(members) < 2 or len(members) % 2):
        raise ValueError("a miter joins members two by two")
    if kind in ("corner", "notch") and not (members and others):
        raise ValueError("pick the members to cut and the ones they meet")
    if kind == "trim_face" and ("point" not in params
                                or "normal" not in params):
        raise ValueError("pick the face to trim or extend to")
    treatment = Treatment(id=max([t.id for t in fd.treatments] + [0]) + 1,
                          kind=kind, members=list(members),
                          others=list(others), params=dict(params))
    fd.treatments.append(treatment)
    problems = sync(frame_doc)
    frame_doc.save(frame_doc.path)
    return treatment, problems


def remove_treatments(frame_doc, member_ids: Sequence[int]) -> int:
    """Remove End Treatments: every treatment on these members goes, and
    the members are as Insert Frame made them again. A treatment that also
    holds other joints keeps those: a ring mitred in one go loses only the
    corners the picked members are at.  Returns how many were touched."""
    fd = frame_doc.frame
    picked = set(member_ids)
    keep, gone = [], 0
    for t in fd.treatments:
        if not picked & (set(t.members) | set(t.others)):
            keep.append(t)
            continue
        gone += 1
        if t.kind == "miter":
            t.members = [i for a, b in zip(t.members[0::2], t.members[1::2])
                         if a not in picked and b not in picked
                         for i in (a, b)]
        else:
            t.members = [i for i in t.members if i not in picked]
            had = bool(t.others)
            t.others = [i for i in t.others if i not in picked]
            if had and not t.others:
                continue
        if t.members:
            keep.append(t)
    fd.treatments = keep
    sync(frame_doc)
    frame_doc.save(frame_doc.path)
    return gone


def treatments_on(fd: "FrameDefinition", member_id: int) -> List["Treatment"]:
    return [t for t in fd.treatments
            if member_id in t.members or member_id in t.others]


def member_world_solids(frame_doc, member_ids: Optional[Sequence[int]] = None,
                        changes: Optional[Dict[str, Any]] = None,
                        extra: Optional["Treatment"] = None):
    """{member id: its solid where it sits in the frame}, the treatments
    worked out, as they would be with ``changes`` made to those members
    and ``extra`` added to the treatments: what a preview shows before
    anything is written."""
    import copy as _copy
    fd = _copy.deepcopy(frame_doc.frame)
    if fd is None:
        return {}
    if changes:
        for mid in member_ids or []:
            member = fd.member(mid)
            for key, value in changes.items():
                setattr(member, key, value)
    if extra is not None:
        fd.treatments.append(extra)
    base = frame_doc.base_dir
    skeleton = os.path.normpath(os.path.join(base, fd.skeleton)) \
        if base and not os.path.isabs(fd.skeleton) else fd.skeleton
    problems: List[str] = []
    geos = member_geometries(fd, skeleton_sketches(skeleton), problems)
    ends = resolve(fd, straight(geos), problems)
    out = {}
    for mid in (member_ids if member_ids is not None else list(geos)):
        geo = geos.get(mid)
        if geo is None:
            continue
        try:
            solid = geometry_solid(geo, ends.get(mid, {}))
            if is_pipe(geo) and geo.member.insulation > 0:
                solid = kernel.compound([solid, geometry_solid(
                    geo, insulation=True)])
        except KernelError:
            continue
        out[mid] = solid.Moved(geo.placement.location())
    return out


def preview_solids(parent, skeleton_occurrence, line_ids_by_sketch,
                   family_id: str, size: str, anchor: str = "mc",
                   offset_a: float = 0.0, offset_b: float = 0.0,
                   rotate: float = 0.0, mirror: bool = False,
                   merge: bool = False, bend_radius: float = 0.0,
                   insulation: float = 0.0):
    """The members Insert Frame would make, as solids where they would
    sit in the parent assembly, nothing written."""
    skeleton = parent.component_path(skeleton_occurrence)
    sketches = skeleton_sketches(skeleton)
    fam = family(family_id)
    fam.row(size)
    out = []
    location = skeleton_occurrence.placement.location()
    if fam.kind in ROUTED_KINDS:
        lines = all_lines(sketches)
        keys = [(sid, lid) for sid, ids in line_ids_by_sketch.items()
                for lid in ids if (sid, lid) in lines]
        for run in member_runs(fam, lines, keys, merge):
            member = Member(id=0, sketch=run[0][0], family=family_id,
                            size=size, bend_radius=bend_radius,
                            insulation=insulation)
            try:
                plane = sketches[run[0][0]][0]
                geo = pipe_geometry(member, fam, lines, plane.normal, run)
                solid = geometry_solid(geo)
                if insulation > 0:
                    solid = kernel.compound([solid, geometry_solid(
                        geo, insulation=True)])
            except (KernelError, KeyError, ValueError):
                continue
            out.append(solid.Moved(geo.placement.location()).Moved(location))
        return out
    for sketch_id, line_ids in line_ids_by_sketch.items():
        found = sketches.get(sketch_id)
        if found is None:
            continue
        plane, _name, lines = found
        for run in member_runs(fam, lines, list(line_ids), merge):
            member = Member(id=0, sketch=sketch_id, lines=run,
                            family=family_id, size=size, anchor=anchor,
                            offset_a=offset_a, offset_b=offset_b,
                            rotate=rotate, mirror=mirror,
                            bend_radius=bend_radius, insulation=insulation)
            try:
                if fam.kind in ROUTED_KINDS:
                    geo = pipe_geometry(member, fam, lines, plane.normal)
                else:
                    start, end = run_of(lines, run)
                    geo = MemberGeometry(member, fam, start, end,
                                         plane.normal)
                solid = geometry_solid(geo)
                if is_pipe(geo) and insulation > 0:
                    solid = kernel.compound([solid, geometry_solid(
                        geo, insulation=True)])
            except (KernelError, KeyError, ValueError):
                continue
            out.append(solid.Moved(geo.placement.location()).Moved(location))
    return out


def member_axes(frame_doc) -> Dict[int, Tuple[Any, Any, float]]:
    """{member id: (start, end, how far its profile reaches from it)}: the
    line down the middle of each member's profile, in the frame, for
    picking members in the view."""
    fd = frame_doc.frame
    if fd is None:
        return {}
    base = frame_doc.base_dir
    skeleton = os.path.normpath(os.path.join(base, fd.skeleton)) \
        if base and not os.path.isabs(fd.skeleton) else fd.skeleton
    out = {}
    for mid, geo in member_geometries(fd, skeleton_sketches(skeleton),
                                      []).items():
        if is_pipe(geo):
            # picked by its longest leg
            pts = geo.route.points
            a, b = max(zip(pts, pts[1:]), key=lambda ab: math.dist(*ab))
            out[mid] = (geo.to_world(a), geo.to_world(b),
                        geo.dims["d"] / 2.0 + geo.member.insulation)
            continue
        x0, y0, _z0, x1, y1, _z1 = kernel.bounding_box(geo.face)
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        reach = max(math.hypot(x - cx, y - cy) for x, y in geo.points)
        out[mid] = (geo.to_world((cx, cy, 0.0)),
                    geo.to_world((cx, cy, geo.length)), reach)
    return out
