"""Can it be made?  One check per process, on the part as it is.

* ``milling``   a cutter is round and comes in straight: inside corners it
                leaves a radius in, tight radii deep down, deep holes,
                thin walls, faces no straight tool gets to, and how many
                ways the part has to be held;
* ``moulding``  the mould opens in a straight line: walls without draft,
                undercuts, walls too thick or uneven, for the pull that
                suits the part best;
* ``laser``     one flat sheet cut square through (``plasma`` and
                ``waterjet`` the same with their own numbers): what is not
                cut through, holes and webs too small for the thickness,
                and the size of the sheet;
* ``print``     printing.check, in the same words.

The numbers are the usual shop rules, not one machine's; a finding says the
rule it goes by, so it can be argued with.  Each finding knows its faces,
as places in ``kernel.faces(shape)``.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel

PROCESSES = (("milling", "CNC milling"), ("moulding", "Injection moulding"),
             ("laser", "Laser cutting"), ("plasma", "Plasma cutting"),
             ("waterjet", "Waterjet cutting"), ("print", "3D printing"))

AXES = {"+Z": (0, 0, 1), "-Z": (0, 0, -1), "+X": (1, 0, 0),
        "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0)}

# least hole and least web, in thicknesses and in mm, and the thickest
# sheet each usually takes in steel
CUTTING = {"laser": (1.0, 1.0, 1.0, 1.0, 20.0),
           "plasma": (1.5, 5.0, 2.0, 5.0, 25.0),
           "waterjet": (0.5, 1.5, 1.0, 1.5, 100.0)}

CHORD = 0.05            # how close the mesh follows the part
OFF = 0.08              # a ray starts this far off the face, past the chord
MOST_SAMPLES = 1500


@dataclass
class Finding:
    level: str                       # fault, warning, note, ok
    text: str
    faces: List[int] = field(default_factory=list)
    kind: str = ""


@dataclass
class Report:
    process: str
    findings: List[Finding] = field(default_factory=list)
    data: Dict[str, Any] = field(default_factory=dict)

    def add(self, level: str, kind: str, text: str,
            faces: Sequence[int] = ()) -> None:
        self.findings.append(Finding(level, text, sorted(set(
            int(i) for i in faces)), kind))

    @property
    def verdict(self) -> str:
        levels = {f.level for f in self.findings}
        name = dict(PROCESSES)[self.process]
        if name[1].islower():
            name = name[0].lower() + name[1:]
        if "fault" in levels:
            return "Not by %s as it is" % name
        if "warning" in levels:
            return "Yes by %s, with care" % name
        return "Yes by %s" % name

    def lines(self) -> List[str]:
        return [self.verdict] + [f.text for f in self.findings]


def check(shape, process: str = "milling", **args) -> Report:
    if process not in dict(PROCESSES):
        raise ValueError("no process %r: %s" % (process, ", ".join(
            k for k, _n in PROCESSES)))
    if shape is None or shape.IsNull():
        raise ValueError("there is no body to check")
    if process == "milling":
        return milling(shape)
    if process == "moulding":
        return moulding(shape, args.get("pull"),
                        float(args.get("draft", 1.0) or 1.0))
    if process == "print":
        return printing_check(shape, args.get("printer") or "Bambu A1",
                              args.get("up") or "+Z")
    return cutting(shape, process, args.get("sheet"))


# -------------------------------------------------------------- the part

def _unit(v) -> np.ndarray:
    v = np.asarray(v, float)
    n = np.linalg.norm(v)
    return v / n if n > 1e-12 else v


def _side(d) -> str:
    """A direction by name: +Z, or its numbers."""
    for name, v in AXES.items():
        if float(np.dot(_unit(d), v)) > 0.9999:
            return name
    return "(%s)" % ", ".join("%.2f" % c for c in _unit(d))


def _s(n: int) -> str:
    return "" if n == 1 else "s"


class _Rays:
    """Rays against the part, its faces loaded once."""

    def __init__(self, shape) -> None:
        from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
        self.tool = IntCurvesFace_ShapeIntersector()
        self.tool.Load(shape, 1e-4)

    def clear(self, at, way) -> bool:
        from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
        self.tool.PerformNearest(
            gp_Lin(gp_Pnt(*map(float, at)), gp_Dir(*map(float, way))),
            0.0, 1e6)
        return self.tool.NbPnt() == 0


@dataclass
class _Samples:
    points: np.ndarray          # a little off the face, in the air
    normals: np.ndarray
    areas: np.ndarray           # of the face's surface each speaks for
    face: np.ndarray
    net: Any


def _samples(shape) -> _Samples:
    """A few points on every face, more on the big ones."""
    from .printing import triangulate
    net = triangulate(shape, CHORD)
    pts, nrm, area, face = [], [], [], []
    count = max(1, int(net.face.max()) + 1) if len(net.face) else 1
    total = float(net.areas.sum()) or 1.0
    each = max(1, min(6, MOST_SAMPLES // count))
    order = np.argsort(net.face, kind="stable")
    cuts = np.flatnonzero(np.diff(net.face[order])) + 1
    for rows in np.split(order, cuts):
        if not len(rows):
            continue
        whole = float(net.areas[rows].sum())
        want = min(len(rows) * 3, max(each, int(
            0.4 * MOST_SAMPLES * whole / total)))
        # evenly through the face's area, so slivers do not crowd in
        steps = np.cumsum(net.areas[rows])
        at = (np.arange(want) + 0.5) / want * whole
        chosen = rows[np.minimum(np.searchsorted(steps, at), len(rows) - 1)]
        for k, i in enumerate(chosen):
            # not always a triangle's middle: a big flat face is two
            u, v = (k * 0.7548776662 + 0.35) % 1.0, (
                k * 0.5698402910 + 0.3) % 1.0
            if u + v > 1.0:
                u, v = 1.0 - u, 1.0 - v
            u, v = 0.05 + 0.85 * u, 0.05 + 0.85 * v
            a, b, c = net.tris[i]
            p = a + u * (b - a) + v * (c - a)
            pts.append(p + OFF * net.normals[i])
            nrm.append(net.normals[i])
            area.append(whole / want)
            face.append(net.face[i])
    return _Samples(np.array(pts), np.array(nrm), np.array(area),
                    np.array(face), net)


@dataclass
class _Edge:
    at: np.ndarray
    along: np.ndarray
    na: np.ndarray
    nb: np.ndarray
    length: float
    faces: Tuple[int, int]


def _inside_edges(shape) -> List[_Edge]:
    """The sharp edges where two faces meet as an inside corner."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.BRepLProp import BRepLProp_SLProps
    from OCP.gp import gp_Pnt, gp_Vec
    from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_IN,
                            TopAbs_REVERSED)
    from OCP.TopExp import TopExp
    from OCP.TopoDS import TopoDS
    from OCP.TopTools import (
        TopTools_IndexedDataMapOfShapeListOfShape, TopTools_IndexedMapOfShape)
    faces = kernel.faces(shape)
    index = TopTools_IndexedMapOfShape()
    for f in faces:
        index.Add(f)
    owners = TopTools_IndexedDataMapOfShapeListOfShape()
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, owners)
    inside = BRepClass3d_SolidClassifier(shape)

    def normal(edge, face, t):
        curve = BRep_Tool.CurveOnSurface_s(edge, face, 0.0, 1.0)
        if curve is None:
            return None
        uv = curve.Value(t)
        props = BRepLProp_SLProps(BRepAdaptor_Surface(face), uv.X(), uv.Y(),
                                  1, 1e-6)
        if not props.IsNormalDefined():
            return None
        n = props.Normal()
        v = np.array([n.X(), n.Y(), n.Z()])
        return -v if face.Orientation() == TopAbs_REVERSED else v

    out = []
    for i in range(1, owners.Extent() + 1):
        edge = TopoDS.Edge_s(owners.FindKey(i))
        pair = list(owners.FindFromIndex(i))
        if len(pair) != 2 or pair[0].IsSame(pair[1]) \
                or BRep_Tool.Degenerated_s(edge):
            continue
        curve = BRepAdaptor_Curve(edge)
        t = (curve.FirstParameter() + curve.LastParameter()) / 2.0
        fa, fb = (TopoDS.Face_s(f) for f in pair)
        try:
            na, nb = normal(edge, fa, t), normal(edge, fb, t)
        except Exception:                               # noqa: BLE001
            continue
        if na is None or nb is None or float(na @ nb) > 0.985:
            continue                    # they run into each other smoothly
        p, d = gp_Pnt(), gp_Vec()
        curve.D1(t, p, d)
        at = np.array([p.X(), p.Y(), p.Z()])
        # an inside corner has the other wall where an outside one has air
        probe = at + 0.01 * (na - nb)
        inside.Perform(gp_Pnt(*map(float, probe)), 1e-6)
        if inside.State() != TopAbs_IN:
            continue
        length = kernel.edge_length(edge)
        if length < 0.05:
            continue
        out.append(_Edge(at, _unit([d.X(), d.Y(), d.Z()]), na, nb, length,
                         (index.FindIndex(fa) - 1, index.FindIndex(fb) - 1)))
    return out


@dataclass
class _Round:
    """A concave round face, or the halves of one: a hole or a corner."""
    radius: float
    axis: np.ndarray
    at: np.ndarray              # on its axis, half way down
    depth: float
    sweep: float                # degrees of it there are
    faces: List[int]
    wall: np.ndarray            # a point of it, off the surface


def _rounds(shape) -> List[_Round]:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    from OCP.TopAbs import TopAbs_REVERSED
    found: Dict[Tuple, List[Any]] = {}
    for i, f in enumerate(kernel.faces(shape)):
        s = BRepAdaptor_Surface(f)
        if s.GetType() != S.GeomAbs_Cylinder:
            continue
        cyl = s.Cylinder()
        # outward normal towards the axis: material round it, not in it
        if cyl.Direct() != (f.Orientation() == TopAbs_REVERSED):
            continue
        a = cyl.Axis()
        d = np.array([a.Direction().X(), a.Direction().Y(),
                      a.Direction().Z()])
        o = np.array([a.Location().X(), a.Location().Y(),
                      a.Location().Z()])
        v0, v1 = s.FirstVParameter(), s.LastVParameter()
        u0, u1 = s.FirstUParameter(), s.LastUParameter()
        p = s.Value((u0 + u1) / 2, (v0 + v1) / 2)
        wall = np.array([p.X(), p.Y(), p.Z()])
        if d[int(np.argmax(np.abs(d)))] < 0:
            d, v0, v1 = -d, -v1, -v0
        base = float(o @ d)
        foot = o - base * d
        key = (round(cyl.Radius(), 3),) + tuple(np.round(d, 3) + 0.0) \
            + tuple(np.round(foot, 2) + 0.0)
        found.setdefault(key, []).append(
            (base + v0, base + v1, math.degrees(u1 - u0), i, foot, d,
             cyl.Radius(), wall))
    out = []
    for rows in found.values():
        rows.sort(key=lambda r: r[0])
        groups: List[List[Any]] = []
        for r in rows:
            # one hole while the pieces run on; past a gap, another
            if groups and r[0] <= max(q[1] for q in groups[-1]) + 0.05:
                groups[-1].append(r)
            else:
                groups.append([r])
        for g in groups:
            lo, hi = min(r[0] for r in g), max(r[1] for r in g)
            # the share of the full tube that is there
            sweep = sum(r[2] * (r[1] - r[0]) for r in g) / max(hi - lo, 1e-9)
            foot, d, radius, wall = g[0][4], g[0][5], g[0][6], g[0][7]
            axis_at = foot + d * (lo + hi) / 2
            inward = _unit(axis_at + d * float((wall - axis_at) @ d) - wall)
            out.append(_Round(radius, d, axis_at, hi - lo, min(sweep, 360.0),
                              [r[3] for r in g], wall + OFF * inward))
    return out


def _nice(r: float) -> float:
    """A radius rounded up to one worth typing."""
    return math.ceil(max(r, 0.5) * 2.0 - 1e-9) / 2.0


# -------------------------------------------------------------- milling

def milling(shape) -> Report:
    out = Report("milling")
    rays = _Rays(shape)
    faces = kernel.faces(shape)

    # inside corners a round cutter cannot leave sharp: neither wall can be
    # the floor it stands over, because something is in the way
    sharp = [e for e in _inside_edges(shape)
             if not rays.clear(e.at + 0.05 * (e.na + e.nb), e.na)
             and not rays.clear(e.at + 0.05 * (e.na + e.nb), e.nb)]
    if sharp:
        deep = max(e.length for e in sharp)
        out.add("fault", "corner", "%d inside corner%s %s sharp, and a round "
                "cutter leaves its own radius there. Round them to R%g or "
                "more (the deepest runs %.0f mm), or cut a relief past the "
                "corner" % (len(sharp), _s(len(sharp)), "is" if len(sharp)
                            == 1 else "are", _nice(deep / 8.0), deep),
                [i for e in sharp for i in e.faces])

    rounds = _rounds(shape)
    corners = [r for r in rounds if r.sweep < 300
               and (rays.clear(r.wall, r.axis) or rays.clear(r.wall, -r.axis))]
    tight = [(r.depth / (2 * r.radius), r) for r in corners]
    long_ones = [(k, r) for k, r in tight if k > 4.0]
    if long_ones:
        worst, r = max(long_ones, key=lambda kr: kr[0])
        out.add("fault" if worst > 10 else "warning", "reach",
                "%d inside %s a long thin cutter: R%.2g mm, "
                "%.0f mm deep, is %.1f times its width. Up to 4 is easy, "
                "over 10 seldom works; R%g would do" % (
                    len(long_ones), "radius needs" if len(long_ones)
                    == 1 else "radii need", r.radius, r.depth,
                    worst, _nice(r.depth / 8.0)),
                [i for _k, q in long_ones for i in q.faces])
    tiny = [r for r in corners if r.radius < 0.5]
    if tiny:
        out.add("warning", "small", "%d inside %s under 0.5 mm: a "
                "cutter under 1 mm across is slow and breaks easily"
                % (len(tiny), "radius" if len(tiny) == 1 else "radii"),
                [i for r in tiny for i in r.faces])

    holes = [r for r in rounds if r.sweep >= 300]
    deep_holes = [(r.depth / (2 * r.radius), r) for r in holes
                  if r.depth / (2 * r.radius) > 10]
    if deep_holes:
        worst, r = max(deep_holes, key=lambda kr: kr[0])
        out.add("fault" if worst > 30 else "warning", "hole",
                "%d hole%s deeper than 10 times %s width, the worst \u00d8%.3g "
                "x %.0f mm: a long drill, in small steps" % (
                    len(deep_holes), _s(len(deep_holes)),
                    "its" if len(deep_holes) == 1 else "their",
                    2 * r.radius, r.depth),
                [i for _k, q in deep_holes for i in q.faces])
    small = [r for r in holes if 2 * r.radius < 1.0]
    if small:
        out.add("warning", "hole", "%d hole%s under 1 mm across"
                % (len(small), _s(len(small))),
                [i for r in small for i in r.faces])

    from .printing import thin_walls
    thin = thin_walls(shape, 1.0)
    if thin:
        out.add("warning", "wall", "%d wall%s under 1 mm, the thinnest %.2f: "
                "it bends away from the cutter" % (len(thin), _s(len(thin)),
                                                   min(thin)))

    # where a straight tool gets in from, and in how few holdings
    s = _samples(shape)
    ways = [np.array(v, float) for v in AXES.values()]
    for r in holes:
        # a slanted hole is drilled from its own side
        for d in (r.axis, -r.axis):
            if len(ways) < 26 and not any(float(d @ w) > 0.9995
                                          for w in ways):
                ways.append(d)
    reach = np.zeros((len(ways), len(s.points)), dtype=bool)
    for k, d in enumerate(ways):
        for i in np.flatnonzero(s.normals @ d > -0.02):
            reach[k, i] = rays.clear(s.points[i], d)
    free = reach.any(axis=0)
    whole = float(s.areas.sum())
    shut_faces = _mostly(s, ~free)
    if shut_faces:
        out.add("fault", "access", "%d face%s no straight tool reaches from "
                "any side (%.0f mm\u00b2): an undercut or a closed space. Split "
                "the part, open it up, or use a T cutter" % (
                    len(shut_faces), _s(len(shut_faces)),
                    float(s.areas[~free].sum())), shut_faces)
    setups, left = [], free.copy()
    while left.any() and len(setups) < 12:
        gain = (reach & left) @ s.areas
        # the part's own sides before a slant that gains no more
        k = int(np.argmax(gain + np.array([1e-6 if n < 6 else 0.0
                                           for n in range(len(ways))])))
        if gain[k] < 1e-4 * whole:
            break
        setups.append(_side(ways[k]))
        left &= ~reach[k]
    slants = [w for w in setups if w not in AXES]
    out.data["setups"] = setups
    out.add("warning" if len(setups) > 3 or slants else "ok", "setups",
            "%d way%s to hold it: tools from %s%s" % (
                len(setups), _s(len(setups)), ", ".join(setups) or "nowhere",
                ". A slanted side wants a tilting table or a wedge"
                if slants else ""))
    size = kernel.bounding_box(shape)
    out.data["stock"] = [round(size[i + 3] - size[i], 3) for i in range(3)]
    out.data["faces"] = len(faces)
    if len(out.findings) == 1 and out.findings[0].level == "ok":
        out.add("ok", "corner", "No sharp inside corners, deep radii or "
                "thin walls")
    return out


def _mostly(s: _Samples, bad: np.ndarray, share: float = 0.34) -> List[int]:
    """The faces a good share of whose points are ``bad``: one stray point
    by an edge does not condemn a face."""
    out = []
    for f in np.unique(s.face[bad]) if bad.any() else ():
        mine = s.face == f
        if bad[mine].mean() >= share:
            out.append(int(f))
    return out


# ------------------------------------------------------------- moulding

def moulding(shape, pull: Any = None, draft: float = 1.0) -> Report:
    out = Report("moulding")
    rays = _Rays(shape)
    s = _samples(shape)
    whole = float(s.areas.sum())
    if pull is not None:
        d = AXES.get(str(pull).upper()) if isinstance(pull, str) else pull
        if d is None or np.linalg.norm(d) < 1e-9:
            raise ValueError("pull is +X, +Y, +Z or a direction, not %r"
                             % (pull,))
        tries = [_unit(d)]
    else:
        tries = [np.array(AXES[k], float) for k in ("+Z", "+Y", "+X")]
    lean = math.sin(math.radians(0.3))
    best = None
    for d in tries:
        dot = s.normals @ d
        stuck = np.zeros(len(s.points), dtype=bool)
        for i in range(len(s.points)):
            up = dot[i] > -lean and rays.clear(s.points[i], d)
            stuck[i] = not up and not (dot[i] < lean and rays.clear(
                s.points[i], -d))
        angle = np.degrees(np.arcsin(np.clip(np.abs(dot), 0.0, 1.0)))
        straight = angle < draft - 0.05
        held, walls = _mostly(s, stuck), _mostly(s, straight & ~stuck, 0.5)
        score = (round(float(s.areas[stuck].sum()) / whole, 3),
                 float(s.areas[straight].sum()))
        if best is None or score < best[0]:
            best = (score, d, stuck, held, walls)
    _score, d, stuck, held, walls = best
    out.data["pull"] = _side(d)
    out.add("note", "pull", "The mould opens along %s%s" % (
        _side(d).lstrip("+"), "" if pull is not None
        else ", the way that suits it best"))
    if held:
        out.add("fault", "undercut", "%d face%s hold%s the part in the mould "
                "(%.0f mm\u00b2): an undercut needs a slide or a lifter, or a "
                "slot through the wall under it" % (
                    len(held), _s(len(held)), "s" if len(held) == 1 else "",
                    float(s.areas[stuck].sum())), held)
    if walls:
        out.add("warning", "draft", "%d face%s with less than %g\u00b0 of draft: "
                "they drag and scratch on the way out. Lean them 1 to 2\u00b0, "
                "3\u00b0 with a texture (Extrude has a Taper)" % (
                    len(walls), _s(len(walls)), draft), walls)
    elif not held:
        out.add("ok", "draft", "Every wall leans at least %g\u00b0" % draft)

    from .printing import thin_walls
    thin = thin_walls(shape, 0.8)
    if thin:
        out.add("fault", "wall", "%d wall%s under 0.8 mm, the thinnest %.2f: "
                "the plastic may not fill it" % (len(thin), _s(len(thin)),
                                                 min(thin)))
    thick = _ball_thickness(s)
    if len(thick):
        usual = float(np.median(thick))
        most = float(np.percentile(thick, 98))
        out.data["wall"] = {"usual": round(usual, 2), "thickest": round(
            most, 2)}
        fat = _mostly(s, thick > max(4.0, 0.9 * most), 0.2)
        if most > 4.0:
            out.add("fault" if most > 8.0 else "warning", "wall",
                    "Up to %.1f mm thick: over 4 mm it sinks, warps and "
                    "cools slowly. Hollow it to an even wall of 2 to 3 mm "
                    "with ribs" % most, fat)
        elif most > 1.7 * usual:
            out.add("warning", "wall", "The wall goes from about %.1f to "
                    "%.1f mm: uneven walls leave sink marks" % (usual, most),
                    fat)
        else:
            out.add("ok", "wall", "An even wall of about %.1f mm" % usual)
    inner = _inside_edges(shape)
    if inner:
        out.add("note", "corner", "%d sharp inside corner%s: a radius of "
                "half the wall fills better and does not crack" % (
                    len(inner), _s(len(inner))),
                [i for e in inner for i in e.faces])
    return out


def _ball_thickness(s: _Samples, most: int = 6000) -> np.ndarray:
    """How thick the part is under each sample: the biggest ball that fits
    inside touching it there, against a cloud of the part's surface."""
    net = s.net
    total = float(net.areas.sum())
    if total <= 0:
        return np.zeros(0)
    steps = np.cumsum(net.areas)
    rng = np.random.default_rng(7)
    rows = np.minimum(np.searchsorted(steps, rng.random(most) * total),
                      len(net.tris) - 1)
    u, v = rng.random(most), rng.random(most)
    over = u + v > 1
    u[over], v[over] = 1 - u[over], 1 - v[over]
    a, b, c = (net.tris[rows][:, k] for k in range(3))
    cloud = a + u[:, None] * (b - a) + v[:, None] * (c - a)
    out = np.zeros(len(s.points))
    start = s.points - OFF * s.normals
    for i in range(len(start)):
        q = cloud - start[i]
        down = -(q @ s.normals[i])
        near = down > 2 * CHORD
        if near.any():
            out[i] = 2 * float(np.min((q[near] ** 2).sum(axis=1)
                                      / (2 * down[near])))
    return out


# -------------------------------------------------------------- cutting

def cutting(shape, process: str = "laser",
            sheet: Optional[Sequence[float]] = None) -> Report:
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.BRepTools import BRepTools
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    from OCP.GeomAbs import GeomAbs_CurveType as K
    out = Report(process)
    hole_t, hole_mm, web_t, web_mm, thickest = CUTTING[process]
    faces = kernel.faces(shape)
    flats = []
    for i, f in enumerate(faces):
        if BRepAdaptor_Surface(f).GetType() == S.GeomAbs_Plane:
            n = kernel.face_normal(f)
            if n is not None:
                flats.append((kernel.surface_area(f), i, np.array(n)))
    if not flats:
        out.add("fault", "sheet", "Nothing flat to cut it from")
        return out
    _area, top, n = max(flats, key=lambda r: r[0])
    height = {i: float(np.array(kernel.shape_centre(faces[i])) @ n)
              for _a, i, m in flats if abs(float(m @ n)) > 0.9999}
    high, low = max(height.values()), min(height.values())
    t = high - low
    size = _across(shape, n)
    if t < 1e-6 or max(size) < 1e-6:
        out.add("fault", "sheet", "Nothing flat to cut it from")
        return out
    out.data.update(thickness=round(t, 3), size=[round(v, 2) for v in size])

    # everything but the two skins has to stand square between them
    shelves = [i for i, h in height.items()
               if high - h > 1e-3 and h - low > 1e-3]
    slanted = []
    for i, f in enumerate(faces):
        if i in height:
            continue
        s = BRepAdaptor_Surface(f)
        kind = s.GetType()
        if kind == S.GeomAbs_Plane:
            m = kernel.face_normal(f)
            square = m is not None and abs(float(np.array(m) @ n)) < 1e-3
        elif kind == S.GeomAbs_Cylinder:
            a = s.Cylinder().Axis().Direction()
            square = abs(a.X() * n[0] + a.Y() * n[1] + a.Z() * n[2]) > 0.9999
        elif kind == S.GeomAbs_SurfaceOfExtrusion:
            a = s.Direction()
            square = abs(a.X() * n[0] + a.Y() * n[1] + a.Z() * n[2]) > 0.9999
        else:
            square = False
        if not square:
            slanted.append(i)
    if t > 0.5 * min(size):
        out.add("fault", "sheet", "It is %.1f mm thick and %.0f x %.0f: a "
                "block, not a sheet" % ((t,) + tuple(size)))
    if shelves or slanted:
        odd = shelves + slanted
        bent = len(slanted) > len(faces) / 2
        out.add("fault" if bent else "warning", "through", "%d face%s %s not "
                "cut square through: %s" % (
                    len(odd), _s(len(odd)), "is" if len(odd) == 1 else "are",
                    "this is not one flat sheet; a bent part is cut from its "
                    "flat pattern" if bent else
                    "chamfers, countersinks and pockets are a second job"),
                odd)
    if t > thickest:
        out.add("fault", "thickness", "%.1f mm is thicker than %s usually "
                "takes (%g mm in steel)" % (t, dict(PROCESSES)[process]
                                            .lower(), thickest))
    if sheet is None:
        from .sheetrules import load_shop
        shop = load_shop()
        sheet = (shop.table_x, shop.table_y)
        if process == "plasma" and t > shop.max_cut:
            out.add("fault", "thickness", "%.1f mm is thicker than this "
                    "workshop's plasma cuts (%g mm)" % (t, shop.max_cut))
    if max(size) > max(sheet) or min(size) > min(sheet):
        out.add("fault", "size", "%.0f x %.0f mm is bigger than the sheet, "
                "%.0f x %.0f" % (tuple(size) + tuple(sheet)))

    # the holes in the biggest skin, and what is left between them
    face = faces[top]
    outer = BRepTools.OuterWire_s(face)
    wires = kernel.explore(face, kernel.TopAbs_WIRE)
    least = max(hole_mm, hole_t * t)
    small = []
    for w in wires:
        if w.IsSame(outer):
            continue
        edges = kernel.explore(w, kernel.TopAbs_EDGE)
        first = BRepAdaptor_Curve(kernel.TopoDS.Edge_s(edges[0]))
        if first.GetType() == K.GeomAbs_Circle and all(
                BRepAdaptor_Curve(kernel.TopoDS.Edge_s(e)).GetType()
                == K.GeomAbs_Circle for e in edges):
            wide = 2 * first.Circle().Radius()
        else:
            wide = _narrowest(w, n)
        if wide < least - 1e-6:
            small.append(wide)
    if small:
        out.add("warning", "hole", "%d hole%s or slot%s under %.3g mm wide, "
                "the smallest %.3g: the usual least for %s in %.3g mm sheet. "
                "Mark and drill them, or make them bigger" % (
                    len(small), _s(len(small)), _s(len(small)), least,
                    min(small), dict(PROCESSES)[process].lower(), t), [top])
    least = max(web_mm, web_t * t)
    thin, narrow = 0, 1e9
    boxes = [kernel.bounding_box(w) for w in wires]
    for i, a in enumerate(wires[:200]):
        for j in range(i + 1, min(len(wires), 200)):
            gap = max(max(boxes[i][k] - boxes[j][k + 3],
                          boxes[j][k] - boxes[i][k + 3]) for k in range(3))
            if gap > least:
                continue
            d = BRepExtrema_DistShapeShape(a, wires[j])
            if d.IsDone() and d.Value() < least - 1e-6:
                thin += 1
                narrow = min(narrow, d.Value())
    if thin:
        out.add("warning", "web", "%d strip%s of metal between cuts under "
                "%.3g mm, the narrowest %.2g: it warps or burns away" % (
                    thin, _s(thin), least, narrow), [top])
    if all(f.level == "ok" for f in out.findings):
        out.add("ok", "sheet", "One flat sheet, %.3g mm, %.0f x %.0f mm, cut "
                "square through" % ((t,) + tuple(size)))
    return out


def _across(shape, n) -> List[float]:
    """The two sizes of the part seen along ``n``, the least box it turns
    into."""
    from .printing import triangulate
    pts = triangulate(shape, 0.2).tris.reshape(-1, 3)
    return _least_box(pts, n)


def _narrowest(wire, n) -> float:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    pts = []
    for e in kernel.explore(wire, kernel.TopAbs_EDGE):
        c = BRepAdaptor_Curve(kernel.TopoDS.Edge_s(e))
        for t in np.linspace(c.FirstParameter(), c.LastParameter(), 16):
            p = c.Value(float(t))
            pts.append((p.X(), p.Y(), p.Z()))
    return min(_least_box(np.array(pts), n))


def _least_box(pts: np.ndarray, n) -> List[float]:
    n = _unit(n)
    x = _unit(np.cross(n, (1.0, 0, 0) if abs(n[0]) < 0.9 else (0, 1.0, 0)))
    y = np.cross(n, x)
    flat = np.column_stack([pts @ x, pts @ y])
    best = None
    for deg in range(0, 90, 1):
        a = math.radians(deg)
        c, s = math.cos(a), math.sin(a)
        u = flat[:, 0] * c + flat[:, 1] * s
        v = flat[:, 1] * c - flat[:, 0] * s
        size = [float(np.ptp(u)), float(np.ptp(v))]
        if best is None or size[0] * size[1] < best[0] - 1e-6:
            best = (size[0] * size[1], size)
    return sorted(best[1], reverse=True)


# ------------------------------------------------------------- printing

def printing_check(shape, printer: str, up: str) -> Report:
    from . import printing
    rep = printing.check(shape, printer, up)
    out = Report("print")
    for f in rep.findings:
        level = "ok" if f.ok else ("fault" if f.kind == "fit"
                                   else "warning")
        out.add(level, f.kind, f.text[:1].upper() + f.text[1:])
    out.data.update(printer=rep.printer, up=up)
    return out
