"""Airflow through an enclosure: does the air get everywhere?

A study is a fan or more, each with its flow, and the vents the air leaves
or enters by.  The empty space inside the model is found, not drawn: the
solids are laid on a grid of cubes, the openings are closed with a sheet,
and what the fan's side of it reaches without getting outside is the air.
If it does get outside, where it does is said, since that is a hole nobody
thought of or a vent nobody marked.

The answer is speed, and the age of the air as a multiple of the time one
change of air takes: 1 is what perfect mixing gives, and where it is over
STALE the same air sits.  It is solved on a rough grid and then on a finer
one, and how far the two agree is part of the answer.

Air at room temperature, no heat, and a fan that gives the flow it is said
to whatever it has to push against.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from ..core import kernel
from ..core.params import evaluate
from . import study as base
from .airflow_solver import FAN, FLUID, SIDES, VENT, WALL
from .study import StudyError, Target

BLOWER, OPENING = "fan", "vent"
LABELS = {BLOWER: "Fan", OPENING: "Vent"}
AIR = 15.1                          # mm2/s: how much air drags, at 20 C
LITRES = "l/s"
UNITS = {LITRES: 1.0, "m\u00b3/h": 1 / 3.6, "CFM": 0.4719474}
STALE = 2.0                         # changes of air
TOP_SPEED = 0.1                     # of a cube a step; much more is wrong
CELLS = 1.1e6                       # cubes in the box, at fineness 1
MOST = 6.0e6


@dataclass
class Opening:
    """A fan or a vent: the rim of the hole, or a face air comes from."""

    kind: str = OPENING
    id: int = 0
    name: str = ""
    targets: List[Target] = field(default_factory=list)
    flow: str = "2"                 # an expression, in ``unit``
    unit: str = LITRES
    out: bool = False               # a fan that draws air out
    suppressed: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "id": self.id, "name": self.name,
                "targets": [t.to_dict() for t in self.targets],
                "flow": self.flow, "unit": self.unit, "out": self.out,
                "suppressed": self.suppressed}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Opening":
        return cls(str(d.get("kind", OPENING)), int(d.get("id", 0)),
                   str(d.get("name", "")),
                   [Target.from_dict(t) for t in d.get("targets", [])],
                   str(d.get("flow", "2")),
                   d["unit"] if d.get("unit") in UNITS else LITRES,
                   bool(d.get("out")),
                   bool(d.get("suppressed")))


@dataclass
class AirStudy:
    name: str = "Airflow 1"
    openings: List[Opening] = field(default_factory=list)
    fineness: float = 1.0
    left_out: List[int] = field(default_factory=list)

    # the name a static study has for what is in it
    @property
    def items(self) -> List[Opening]:
        return self.openings

    @items.setter
    def items(self, some: List[Opening]) -> None:
        self.openings = some

    def item(self, key: int) -> Optional[Opening]:
        return next((o for o in self.openings if o.id == key), None)

    def add(self, opening: Opening) -> Opening:
        opening.id = max([o.id for o in self.openings] + [0]) + 1
        if not opening.name:
            names, n = {o.name for o in self.openings}, 1
            while "%s %d" % (LABELS[opening.kind], n) in names:
                n += 1
            opening.name = "%s %d" % (LABELS[opening.kind], n)
        self.openings.append(opening)
        return opening

    def to_dict(self) -> Dict[str, Any]:
        return {"what": "air", "name": self.name, "fineness": self.fineness,
                "openings": [o.to_dict() for o in self.openings],
                "left_out": list(self.left_out)}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "AirStudy":
        return cls(str(d.get("name", "Airflow 1")),
                   [Opening.from_dict(o) for o in d.get("openings", [])],
                   float(d.get("fineness", 1.0)),
                   [int(v) for v in d.get("left_out", [])])


def studies_of(document) -> List[AirStudy]:
    return [AirStudy.from_dict(d) for d in
            getattr(document, "studies", None) or []
            if d.get("what") == "air"]


def fresh_name(document) -> str:
    names, n = {d.get("name") for d in document.studies}, 1
    while "Airflow %d" % n in names:
        n += 1
    return "Airflow %d" % n


# ------------------------------------------------------------ the shapes

def triangles(shape, deflection: float) -> np.ndarray:
    """A shape's skin as (n, 3, 3)."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location
    # a copy: the model's own mesh is what the view draws
    shape = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.5, True)
    out = []
    for face in kernel.faces(shape):
        at = TopLoc_Location()
        mesh = BRep_Tool.Triangulation_s(face, at)
        if mesh is None:
            continue
        move = at.Transformation()
        nodes = np.array([[p.X(), p.Y(), p.Z()] for p in (
            mesh.Node(i + 1).Transformed(move)
            for i in range(mesh.NbNodes()))])
        out.append(nodes[np.array([
            mesh.Triangle(i + 1).Get() for i in range(mesh.NbTriangles())])
            - 1])
    return np.concatenate(out) if out else np.zeros((0, 3, 3))


def rim_of(document, shape, occurrence: int = 0) -> List[Any]:
    """An edge clicked stands for the whole rim of its opening: the loop
    round a hole it is a part of, or itself."""
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.TopoDS import TopoDS
    if shape.ShapeType() == kernel.TopAbs_FACE:
        shape = TopoDS.Face_s(shape)
        if BRepAdaptor_Surface(shape).GetType() == GeomAbs_Plane:
            return [shape]
        # the wall of a round hole: its rim
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
        rims = [e for e in kernel.edges(shape)
                if _over([e], BRepBuilderAPI_MakeFace) is not None]
        return rims[:1] or [shape]
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_WIRE
    whole = base._whole(document, occurrence)
    at, box = base.a_point_on(shape), kernel.bounding_box(shape)
    for face in kernel.faces(whole) if whole is not None else []:
        if BRepAdaptor_Surface(face).GetType() != GeomAbs_Plane:
            continue
        outer = BRepTools.OuterWire_s(TopoDS.Face_s(face))
        for wire in kernel.explore(face, TopAbs_WIRE):
            if wire.IsSame(outer):
                continue
            edges = list(kernel.edges(wire))
            # by where it is: one out of a placed component is another
            # object than the component's own
            if any(e.IsSame(shape) or math.dist(at, base.a_point_on(e)) < 1e-4
                   and math.dist(box, kernel.bounding_box(e)) < 1e-3
                   for e in edges):
                return edges
    return [shape]


def _loops(edges: Sequence[Any]) -> List[List[Any]]:
    """The edges of a grille, slot by slot: those that touch together."""
    from OCP.BRep import BRep_Tool
    from OCP.TopoDS import TopoDS
    ends = [[(p.X(), p.Y(), p.Z()) for p in (
        BRep_Tool.Pnt_s(TopoDS.Vertex_s(v))
        for v in kernel.vertices(e))] for e in edges]
    left, out = set(range(len(edges))), []
    while left:
        group = [left.pop()]
        for i in group:
            near = [j for j in left if any(
                math.dist(p, q) < 1e-4 for p in ends[i] for q in ends[j])]
            left -= set(near)
            group += near
        out.append([edges[i] for i in group])
    return out


def sheets(document, targets: Sequence[Target]):
    """What closes an opening: a sheet over each of its loops, all turned
    one way; and which way is out, when it is a face."""
    shapes = [base.placed(document, t) for t in targets]
    if not shapes or None in shapes:
        raise StudyError("what it was put on is gone, pick it again")
    edges = [s for s in shapes if not kernel.faces(s)]
    made = [patch([s]) for s in shapes if kernel.faces(s)]
    made += [patch(loop) for loop in _loops(edges)]
    ways = [out for _sheet, out in made if out is not None]
    return [sheet for sheet, _out in made], ways[0] if ways else None


def patch(shapes: Sequence[Any]) -> Tuple[Any, Optional[np.ndarray]]:
    """The sheet over one loop: from the edges round it, from the wall of
    a hole, or a flat face itself, which then says which way is out."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.GeomAbs import GeomAbs_Plane
    faces = [s for shape in shapes for s in kernel.faces(shape)]
    edges = [] if faces else [e for s in shapes for e in kernel.edges(s)]
    if faces:
        face = faces[0]
        if BRepAdaptor_Surface(face).GetType() == GeomAbs_Plane:
            return face, base.outward(face)
        # the wall of a hole: the rim at either end closes it
        for edge in kernel.edges(face):
            made = _over([edge], BRepBuilderAPI_MakeFace)
            if made is not None:
                return made, None
        raise StudyError("pick the rim of the hole, not its wall")
    made = _over(edges, BRepBuilderAPI_MakeFace)
    if made is None:
        raise StudyError("the edges picked do not go round a flat opening")
    return made, None


def _over(edges, make):
    from OCP.BRep import BRep_Tool
    try:
        wire = kernel.chain_wire(edges)
        if not BRep_Tool.IsClosed_s(wire):
            return None
        made = make(wire, True)
        return made.Face() if made.IsDone() else None
    except Exception:                                   # noqa: BLE001
        return None


# -------------------------------------------------------------- the grid

def crossings(tris: np.ndarray, axis: int, low: np.ndarray, h: float,
              n: Sequence[int]) -> Tuple[np.ndarray, np.ndarray]:
    """Where lines along ``axis`` through the middles of the cubes go
    through the triangles: which line, and how far along."""
    b, c = [k for k in range(3) if k != axis]
    # a hair off the middle, so no line runs along an edge
    off = np.array([0.5 + 3.17e-4, 0.5 + 1.73e-4])
    flat = (tris[:, :, (b, c)] - low[[b, c]]) / h - off
    first = np.maximum(np.ceil(flat.min(1)), 0).astype(int)
    last = np.minimum(np.floor(flat.max(1)),
                      (n[b] - 1, n[c] - 1)).astype(int)
    size = np.maximum(last - first + 1, 0)
    many = size[:, 0] * size[:, 1]
    lines, alongs = [], []
    use = np.flatnonzero(many)
    start = 0
    total = np.cumsum(many[use])
    while start < len(use):
        # a few million at a time
        done = total[start - 1] if start else 0
        end = max(start + 1, int(np.searchsorted(total, done + 3e6)))
        some = use[start:end]
        start = end
        which = np.repeat(some, many[some])
        k = np.arange(len(which)) - np.repeat(
            np.cumsum(many[some]) - many[some], many[some])
        i = first[which, 0] + k // size[which, 1]
        j = first[which, 1] + k % size[which, 1]
        p, q, r = (flat[which, m] for m in range(3))
        x, y = i - r[:, 0], j - r[:, 1]
        area = (p[:, 0] - r[:, 0]) * (q[:, 1] - r[:, 1]) \
            - (q[:, 0] - r[:, 0]) * (p[:, 1] - r[:, 1])
        with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
            s = (x * (q[:, 1] - r[:, 1]) - (q[:, 0] - r[:, 0]) * y) / area
            t = ((p[:, 0] - r[:, 0]) * y - x * (p[:, 1] - r[:, 1])) / area
            hit = (np.abs(area) > 1e-14) & (s >= 0) & (t >= 0) \
                & (s + t <= 1)
        way = tris[which[hit]][:, :, axis]
        s, t = s[hit], t[hit]
        lines.append(i[hit] * n[c] + j[hit])
        alongs.append(s * way[:, 0] + t * way[:, 1]
                      + (1 - s - t) * way[:, 2])
    if not lines:
        return np.zeros(0, int), np.zeros(0)
    line, along = np.concatenate(lines), np.concatenate(alongs)
    order = np.lexsort((along, line))
    return line[order], along[order]


def solid_cells(tris: np.ndarray, low: np.ndarray, h: float,
                n: Sequence[int], ends=None) -> np.ndarray:
    """The cubes a solid fills: those whose middle is in it, and for a wall
    thinner than a cube the one it runs through, so no wall leaks.

    ``ends``, six grids, take the cubes a solid ends in without reaching
    their middle, from below and from above along each axis: one that has
    both is the gap between two parts that fit, and no way for air."""
    out = np.zeros(tuple(n), bool)
    for axis in range(3):
        b, c = [k for k in range(3) if k != axis]
        line, along = crossings(tris, axis, low, h, n)
        if not len(line):
            continue
        # in and out by turns along each line
        begins = np.r_[True, line[1:] != line[:-1]]
        nth = np.arange(len(line)) - np.maximum.accumulate(
            np.where(begins, np.arange(len(line)), 0))
        enter = np.flatnonzero((nth[:-1] % 2 == 0) & (line[1:] == line[:-1]))
        z0 = (along[enter] - low[axis]) / h
        z1 = (along[enter + 1] - low[axis]) / h
        line = line[enter]
        for side, z, short in ((0, z1, z1 % 1 < 0.5), (1, z0, z0 % 1 > 0.5)
                               ) if ends is not None else ():
            k = np.floor(z).astype(int)
            use = short & (k >= 0) & (k < n[axis])
            where = [None] * 3
            where[b], where[c] = np.divmod(line[use], n[c])
            where[axis] = k[use]
            ends[2 * axis + side][tuple(where)] = True
        k0 = np.ceil(z0 - 0.5).astype(int)
        k1 = np.floor(z1 - 0.5).astype(int)
        thin = k1 < k0
        k0[thin] = k1[thin] = np.floor((z0 + z1)[thin] / 2).astype(int)
        keep = (z1 - z0 > 1e-6) & (thin | (axis == 0))
        k0 = np.clip(k0, 0, n[axis])[keep]
        k1 = np.clip(k1 + 1, 0, n[axis])[keep]
        line = line[keep]
        steps = np.zeros((n[b] * n[c], n[axis] + 1), "i4")
        np.add.at(steps, (line, k0), 1)
        np.add.at(steps, (line, k1), -1)
        inside = np.cumsum(steps, 1)[:, :-1] > 0
        out |= np.moveaxis(inside.reshape(n[b], n[c], n[axis]), 2, axis)
    return out


def sheet_cells(tris: np.ndarray, low: np.ndarray, h: float,
                n: Sequence[int]) -> np.ndarray:
    """The cubes a sheet goes through, as rows of (i, j, k)."""
    out = []
    for p, q, r in tris:
        m = max(1, int(math.ceil(max(np.linalg.norm(q - p), np.linalg.norm(
            r - p), np.linalg.norm(q - r)) / (0.3 * h))))
        s, t = np.meshgrid(np.arange(m + 1) / m, np.arange(m + 1) / m)
        use = s + t <= 1 + 1e-9
        s, t = s[use][:, None], t[use][:, None]
        out.append(np.unique(np.floor((
            p + s * (q - p) + t * (r - p) - low) / h).astype(int), axis=0))
    if not out:
        return np.zeros((0, 3), int)
    cells = np.unique(np.concatenate(out), axis=0)
    return cells[((cells >= 0) & (cells < np.array(n))).all(1)]


@dataclass
class Space:
    """The air of a model on a grid, ready to solve."""

    kind: np.ndarray
    vin: np.ndarray                 # as a part of the fastest, TOP_SPEED
    low: np.ndarray
    h: float
    flow: float                     # mm3/s through it
    top: float                      # mm/s that TOP_SPEED stands for
    owner: np.ndarray               # which opening a cube is of, or -1
    narrow: List[str] = field(default_factory=list)

    @property
    def volume(self) -> float:
        return float((self.kind == FLUID).sum()) * self.h ** 3

    @property
    def change(self) -> float:
        """Seconds to bring in as much air as there is."""
        return self.volume / self.flow

    def grid(self, name: str) -> Dict[str, Any]:
        step = self.h * TOP_SPEED / self.top
        return {"file": name, "nu": AIR * step / self.h ** 2,
                "change": self.change / step, "h": self.h,
                "low": self.low.tolist(),
                "speed": self.top / TOP_SPEED / 1000.0}


@dataclass
class Model:
    """What the grids are made from: skins and openings."""

    solids: List[np.ndarray]
    openings: List[Tuple[Opening, np.ndarray, np.ndarray, float]]
    low: np.ndarray
    high: np.ndarray


def model_of(document, study: AirStudy) -> Model:
    bodies = base.bodies_of(document, study)
    if not bodies:
        raise StudyError("there is no solid here for air to go through")
    live = [o for o in study.openings if not o.suppressed]
    if not any(o.kind == BLOWER for o in live):
        raise StudyError("nothing moves the air: add a fan")
    if not any(o.kind == OPENING for o in live):
        raise StudyError("the air has nowhere else to go: add a vent")
    low, high = np.array([np.inf] * 3), np.array([-np.inf] * 3)
    solids = []
    for body in bodies:
        x0, y0, z0, x1, y1, z1 = kernel.bounding_box(body.shape)
        size = math.dist((x0, y0, z0), (x1, y1, z1))
        tris = triangles(body.shape, max(size * 5e-4, 1e-3))
        if len(tris):
            solids.append(tris)
            low = np.minimum(low, tris.min((0, 1)))
            high = np.maximum(high, tris.max((0, 1)))
    openings = []
    for o in live:
        try:
            some, out = sheets(document, o.targets)
        except StudyError as exc:
            raise StudyError("%s: %s" % (o.name, exc)) from None
        parts, first = [], None
        for sheet in some:
            tris = triangles(sheet, max(float(np.linalg.norm(high - low))
                                        * 2e-4, 1e-3))
            if not len(tris):
                continue
            way = _way(tris)
            first = way if first is None else first
            parts.append(tris if way @ first >= 0 else tris[:, ::-1])
        tris = np.concatenate(parts) if parts else np.zeros((0, 3, 3))
        if not len(tris):
            raise StudyError("%s: its opening cannot be closed" % o.name)
        flow = 0.0
        if o.kind == BLOWER:
            try:
                flow = litres_of(document, o) * 1e6
            except StudyError as exc:
                raise StudyError("%s: %s" % (o.name, exc)) from None
        openings.append((o, tris, out, flow))
    return Model(solids, openings, low, high)


def litres_of(document, o: Opening) -> float:
    """What a fan moves, in litres a second."""
    try:
        flow = float(evaluate(o.flow, base._values(document)))
    except Exception as exc:                            # noqa: BLE001
        raise StudyError(str(exc)) from None
    if not (flow > 0 and math.isfinite(flow)):
        raise StudyError("its flow has to be more than nothing")
    return flow * UNITS[o.unit]


def _way(tris) -> np.ndarray:
    way = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]).sum(0)
    return way / max(float(np.linalg.norm(way)), 1e-12)


def _area(tris) -> float:
    return float(np.linalg.norm(np.cross(
        tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0]), axis=1).sum()) / 2


def cube(model: Model, fineness: float) -> float:
    """The size of cube that suits the model: so many in the box."""
    size = np.maximum(model.high - model.low, 1e-3)
    return float((np.prod(size) / min(CELLS * max(fineness, 0.05), MOST))
                 ** (1 / 3))


def space_of(model: Model, h: float) -> Space:
    from scipy import ndimage
    margin = 3
    # not on a round number, so no wall falls just between two cubes
    low = model.low - (margin + 0.137) * h
    n = tuple(int(v) for v in np.ceil(
        (model.high - low) / h + margin).astype(int))
    solid = np.zeros(n, bool)
    ends = np.zeros((6,) + n, bool)
    for tris in model.solids:
        # each on its own piece of the grid
        a = np.maximum(np.floor((tris.min((0, 1)) - low) / h).astype(int) - 1,
                       0)
        b = np.minimum(np.ceil((tris.max((0, 1)) - low) / h).astype(int) + 1,
                       n)
        piece = (slice(a[0], b[0]), slice(a[1], b[1]), slice(a[2], b[2]))
        solid[piece] |= solid_cells(tris, low + a * h, h, b - a,
                                    ends[(slice(None),) + piece])
    for axis in range(3):
        solid |= ends[2 * axis] & ends[2 * axis + 1]
    kind = np.where(solid, WALL, FLUID).astype("u1")
    owner = np.full(n, -1, "i2")
    narrow = []
    for k, (o, tris, out, _flow) in enumerate(model.openings):
        # a face is the skin of something solid: the air is in front of it
        shift = out * 0.51 * h if out is not None else 0.0
        cells = tuple(sheet_cells(tris + shift, low, h, n).T)
        free = kind[cells] == FLUID
        cells = tuple(c[free] for c in cells)
        if len(cells[0]) < 6:
            raise StudyError("%s is only %d cubes of the grid: raise the "
                             "fineness" % (o.name, len(cells[0])))
        across = np.abs(_way(tris)).sum()       # a slanted sheet has more
        if len(cells[0]) * h * h < 0.7 * _area(tris) * max(across, 1.0):
            narrow.append(o.name)
        kind[cells] = FAN if o.kind == BLOWER else VENT
        owner[cells] = k
    air = kind == FLUID
    label, _many = ndimage.label(air)
    outside = label[0, 0, 0]
    touched = set()
    for k, (o, *_rest) in enumerate(model.openings):
        if o.kind == BLOWER:
            touched |= set(np.unique(label[ndimage.binary_dilation(
                owner == k) & air]).tolist())
    inside = touched - {0, outside}
    if not inside:
        raise StudyError(_leaks(model, air, owner, low, h))
    inner = np.isin(label, sorted(inside))
    if (inner & ndimage.binary_dilation(kind == VENT)).sum() == 0:
        raise StudyError("the air from the fan does not reach a vent")
    kind[air & ~inner] = WALL
    vin = np.zeros(n + (3,), "f4")
    blown = max(sum(f for o, _t, _n, f in model.openings if not o.out),
                sum(f for o, _t, _n, f in model.openings if o.out))
    vents = sum(_area(t) for o, t, _n, _f in model.openings
                if o.kind == OPENING)
    top = blown / vents
    speeds = []
    for k, (o, tris, _out, flow) in enumerate(model.openings):
        if o.kind != BLOWER:
            continue
        way = _way(tris)
        mine = owner == k
        through = np.zeros(3)
        for c in SIDES:
            through += c * (mine & np.roll(inner, tuple(-c), (0, 1, 2))
                            ).sum()
        if not through.any():
            raise StudyError("%s blows into nothing" % o.name)
        if through @ way < 0:
            way = -way
        # as much through the grid's own steps as through the real opening
        speed = flow / (h * h * float(through @ way))
        speeds.append((mine, way * (-1 if o.out else 1) * speed))
        top = max(top, speed)
    for mine, v in speeds:
        vin[mine] = v / top * TOP_SPEED
    return Space(kind, vin, low, h, blown, top, owner, narrow)


def _leaks(model: Model, air, owner, low, h) -> str:
    """Where the air gets out that nobody marked: what closes when every
    passage is made narrower, a cube at a time."""
    from scipy import ndimage
    fan = next(k for k, o in enumerate(model.openings)
               if o[0].kind == BLOWER)
    room = ndimage.distance_transform_edt(air | (owner >= 0))
    room[owner >= 0] = 0
    near = ndimage.distance_transform_edt(owner != fan)
    for r in range(1, 40):
        label, many = ndimage.label(room > r)
        outside = label[0, 0, 0]
        close = np.unique(label[(near < r + 3.5) & (label > 0)])
        inside = [v for v in close if v != outside]
        if not inside or (label == inside[0]).sum() < 30:
            if not many:
                break
            continue            # still one space: narrower yet
        # grown back through the air only: they meet in the gap
        a, b = (ndimage.binary_dilation(x, iterations=r + 3, mask=air)
                for x in (np.isin(label, inside), label == outside))
        gaps, found = ndimage.label(air & a & b)
        if not found:
            break
        size = ndimage.sum_labels(np.ones_like(gaps), gaps,
                                  range(1, found + 1))
        said = []
        for g in np.argsort(-size)[:4]:
            at = low + (np.array(ndimage.center_of_mass(gaps == g + 1))
                        + 0.5) * h
            said.append("(%.0f, %.0f, %.0f)" % tuple(at))
        return ("the space is not closed: air also gets out near %s, "
                "through a gap about %.1f mm wide. Close it, or mark it as "
                "a vent" % (" and ".join(said), 2 * r * h))
    return ("the fan is not on a closed space: air flow needs an enclosure, "
            "with every opening marked as a fan or a vent")


# ------------------------------------------------------------ the answer

@dataclass
class AirResult:
    study: str
    kind: np.ndarray
    u: np.ndarray                   # m/s
    age: np.ndarray                 # changes of air
    low: np.ndarray
    h: float
    summary: Dict[str, Any]

    def at(self, cell) -> List[float]:
        return (self.low + (np.asarray(cell) + 0.5) * self.h).tolist()

    def lines(self) -> List[str]:
        s = self.summary
        out = ["%.2f litres of air, %.3g l/s: changed every %.2g s" % (
            s["volume"], s["flow"], s["change"]),
            "%.1f%% of the space is stale (over %g changes old); the air is "
            "%.2f changes old on average" % (s["stale"], STALE, s["age"])]
        for spot in s["spots"]:
            out.append("the same air sits near (%.0f, %.0f, %.0f): %.1f ml, "
                       "up to %.1f changes old" % (*spot["at"], spot["ml"],
                                                   spot["age"]))
        for o in s["openings"]:
            out.append("%s: %.3g l/s %s, %.2g m/s" % (
                o["name"], abs(o["flow"]), "in" if o["flow"] > 0 else "out",
                o["speed"]))
        return out + s["notes"]


def measures(space: Space, u: np.ndarray, age: np.ndarray,
             names: Sequence[str]) -> Dict[str, Any]:
    """The numbers of one grid."""
    from scipy import ndimage
    fluid = space.kind == FLUID
    old = fluid & (age > STALE)
    spots = []
    label, many = ndimage.label(old)
    if many:
        size = ndimage.sum_labels(old, label, range(1, many + 1))
        for g in np.argsort(-size)[:3]:
            ml = float(size[g]) * space.h ** 3 / 1000.0
            if size[g] < 8 or size[g] < 5e-4 * fluid.sum():
                continue
            held = np.where(label == g + 1, age, 0)
            at = np.unravel_index(int(held.argmax()), held.shape)
            spots.append({"at": (space.low + (np.array(at) + 0.5)
                                 * space.h).tolist(),
                          "ml": ml, "age": float(held[at])})
    openings = []
    for k, name in enumerate(names):
        mine, flow, faces = space.owner == k, 0.0, 0
        for c in SIDES:
            there = np.roll(mine, tuple(c), (0, 1, 2)) & fluid
            driven = np.roll(space.vin, tuple(c), (0, 1, 2))[there] @ c \
                * space.top / TOP_SPEED / 1000.0
            free = u[there] @ c
            flow += float((driven if (space.kind[mine] == FAN).any()
                           else free).sum())
            faces += int(there.sum())
        litres = flow * space.h ** 2 / 1000.0
        openings.append({"name": name, "flow": litres,
                         "speed": abs(flow) / max(faces, 1)})
    # the speed in the last cube before a vent is a little under what goes
    # through it; what the fans bring has to leave, so the vents share that
    blown = sum(o["flow"] for o, k in zip(openings, range(len(names)))
                if (space.kind[space.owner == k] == FAN).any())
    free = [o for k, o in enumerate(openings)
            if (space.kind[space.owner == k] == VENT).any()]
    seen = sum(o["flow"] for o in free)
    if seen * blown < 0 and 0.75 < -blown / seen < 1.33:
        for o in free:
            o["flow"] *= -blown / seen
            o["speed"] *= -blown / seen
    speed = np.linalg.norm(u, axis=-1)
    return {"volume": space.volume / 1e6, "flow": space.flow / 1e6,
            "change": space.change, "cells": int(fluid.sum()),
            "cube": space.h, "age": float(age[fluid].mean()),
            "stale": 100.0 * float(old.sum()) / max(int(fluid.sum()), 1),
            "top": float(speed.max()), "spots": spots,
            "openings": openings, "notes": []}


def prepare(model: Model, study: AirStudy, folder: str, slow: bool = False):
    """Both grids written; the model itself is not touched any more."""
    h = cube(model, study.fineness * (0.05 if slow else 1.0))
    spaces = []
    for k, size in enumerate((h * 1.5, h)):
        try:
            space = space_of(model, size)
        except StudyError:
            if k == 0:
                continue            # too rough to hold it: only the finer
            raise
        name = "grid_%d.npz" % len(spaces)
        np.savez(os.path.join(folder, name), kind=space.kind, vin=space.vin)
        spaces.append((name, space))
    with open(os.path.join(folder, "job.json"), "w", encoding="utf-8") as fh:
        json.dump({"what": "air", "slow": slow,
                   "grids": [s.grid(name) for name, s in spaces]}, fh)
    return [s for _name, s in spaces], [o[0].name for o in model.openings]


class NoCard(StudyError):
    """The grid is too fine to be solved without a graphics card."""


def solve(folder: str, study: AirStudy, spaces: List[Space],
          names: Sequence[str], say=lambda t: None,
          started=lambda s: None) -> AirResult:
    """Solved in a process of its own.  Touches no model."""
    solving = base.Solving(folder)
    started(solving)
    solving.wait(say)
    if solving.stopped:
        raise StudyError("stopped")
    try:
        with open(os.path.join(folder, "result.json"),
                  encoding="utf-8") as fh:
            told = json.load(fh)
    except OSError:
        raise StudyError("the solver stopped without an answer") from None
    if not told.get("ok"):
        if "NoCard" in told.get("why", ""):
            raise NoCard("no graphics card that can compute")
        raise StudyError(told.get("why", "it could not be solved"))
    got = []
    for k, space in enumerate(spaces):
        with np.load(os.path.join(folder, "flow_%d.npz" % k)) as held:
            u, age = held["u"], held["age"]
        got.append((space, u, age, measures(space, u, age, names)))
    space, u, age, summary = got[-1]
    summary.update(seconds=told["seconds"], on=told["runs"][-1]["on"])
    if len(got) > 1:
        rough = got[0][3]
        summary["rough"] = {k: rough[k] for k in ("stale", "age", "cube")}
        apart = abs(rough["stale"] - summary["stale"])
        summary["settled"] = bool(apart < max(1.0, 0.25 * summary["stale"])
                                  and abs(rough["age"] - summary["age"])
                                  < 0.1 * summary["age"])
    else:
        summary["settled"] = False
    if not summary["settled"]:
        summary["notes"].append(
            "a rougher grid gave another answer (%s): raise the fineness "
            "before relying on this" % (
                "%.1f%% stale" % summary["rough"]["stale"]
                if "rough" in summary else "it could not hold the openings"))
    if space.narrow:
        summary["notes"].append(
            "%s: finer than the grid, so less open than it is: raise the "
            "fineness" % ", ".join(space.narrow))
    if told["runs"][-1].get("calmed"):
        summary["notes"].append("the flow was wild and had to be calmed: "
                                "speeds are a little too even")
    return AirResult(study.name, space.kind, u, age, space.low, space.h,
                     summary)


def run(document, study: AirStudy, say: Callable[[str], None] = lambda t: None,
        started=lambda s: None, slow: bool = False) -> AirResult:
    say("Finding the space inside")
    return work(model_of(document, study), study, say, started, slow)


def work(model: Model, study: AirStudy, say=lambda t: None,
         started=lambda s: None, slow: bool = False) -> AirResult:
    """All but reading the model, so it can go on beside the window."""
    folder = tempfile.mkdtemp(prefix="ic_air_")
    try:
        try:
            spaces, names = prepare(model, study, folder, slow)
            return solve(folder, study, spaces, names, say, started)
        except NoCard:
            say("No graphics card can do this here: on the processor, "
                "rougher")
            spaces, names = prepare(model, study, folder, True)
            got = solve(folder, study, spaces, names, say, started)
            got.summary["notes"].append(
                "solved on the processor, on a much rougher grid")
            return got
    finally:
        shutil.rmtree(folder, ignore_errors=True)
