"""The 3D print environment: printers, the print check, orientation,
time and filament, plates and batch plans.

Everything here works on a solid and an *up* direction: which way of the
part points away from the bed ("+Z", "-Y" ...).  Nothing is changed in the
part; :func:`orient` gives a copy turned and set down on the bed for the
exports.

The checks are the ones a slicer would show too late: does it fit the bed,
which faces hang out past 45 degrees and need supports, which flat
ceilings are bridges and how long, walls thinner than two lines, and round
holes lying on their side that print better as teardrops.  The estimate is
an estimate: walls from the surface area, infill from what is left, the
printer's realistic flow, a little per layer.  Good to a few tens of
percent, which is enough to plan a week of printing across three machines.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

from . import kernel


@dataclass(frozen=True)
class Printer:
    name: str
    bed: Tuple[float, float, float]     # x, y, z in mm
    flow: float                         # realistic mm3/s for a whole part
    nozzle: float = 0.4
    layer: float = 0.2
    # a plate's own time: heating, levelling, taking the parts off
    plate_minutes: float = 8.0


PRINTERS: Dict[str, Printer] = {p.name: p for p in (
    Printer("Bambu A1 mini", (180.0, 180.0, 180.0), 6.0),
    Printer("Bambu A1", (256.0, 256.0, 256.0), 7.0),
    Printer("Anycubic Kobra 3 Max", (420.0, 420.0, 500.0), 6.0,
            plate_minutes=10.0),
)}


@dataclass(frozen=True)
class Filament:
    name: str
    density: float          # g/cm3
    max_flow: float = 99.0  # mm3/s, TPU is slow whatever the printer


FILAMENTS: Dict[str, Filament] = {f.name: f for f in (
    Filament("PLA", 1.24), Filament("PETG", 1.27), Filament("ABS", 1.04),
    Filament("ASA", 1.07), Filament("TPU", 1.21, 3.0),
    Filament("PA-CF", 1.10, 5.0),
)}

UPS = ("+Z", "-Z", "+X", "-X", "+Y", "-Y")
OVERHANG_DEG = 45.0          # from vertical; past this needs support
BRIDGE_LIMIT = 15.0          # mm a flat ceiling can span on its own
FILAMENT_D = 1.75
BED_MARGIN = 5.0             # kept clear round the bed's edge
GAP = 5.0                    # between parts on a plate


def up_vector(up: str) -> np.ndarray:
    text = str(up or "+Z").strip().upper()
    if len(text) == 1:
        text = "+" + text
    if text not in UPS:
        raise ValueError("up is one of %s, not %r" % (", ".join(UPS), up))
    v = np.zeros(3)
    v["XYZ".index(text[1])] = 1.0 if text[0] == "+" else -1.0
    return v


def printer(name: str) -> Printer:
    if name in PRINTERS:
        return PRINTERS[name]
    low = str(name or "").lower()
    for key, p in PRINTERS.items():
        if low and (low in key.lower()):
            return p
    raise KeyError(name)


# -- the triangles -----------------------------------------------------------


@dataclass
class Net:
    """A part as triangles: corner points (n, 3, 3), each one's outward
    normal and area, and which face of the solid it came from."""

    tris: np.ndarray
    normals: np.ndarray
    areas: np.ndarray
    face: np.ndarray
    faces: list


def triangulate(shape, deflection: float = 0.1,
                angle: float = 0.3) -> Net:
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location

    work = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepMesh_IncrementalMesh(work, max(deflection, 1e-3), False, angle, True)
    found, which, faces = [], [], []
    for face in kernel.faces(work):
        loc = TopLoc_Location()
        net = BRep_Tool.Triangulation_s(face, loc)
        if net is None or not net.NbTriangles():
            continue
        move = loc.Transformation()
        pts = np.array([(q.X(), q.Y(), q.Z()) for q in
                        (net.Node(i).Transformed(move)
                         for i in range(1, net.NbNodes() + 1))])
        tri = np.array([net.Triangle(i).Get()
                        for i in range(1, net.NbTriangles() + 1)],
                       dtype=np.int64) - 1
        if face.Orientation() == TopAbs_REVERSED:
            tri = tri[:, ::-1]
        found.append(pts[tri])
        which.append(np.full(len(tri), len(faces)))
        faces.append(face)
    if not found:
        raise ValueError("the part has no faces")
    tris = np.concatenate(found)
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    length = np.linalg.norm(cross, axis=1)
    normals = cross / np.maximum(length, 1e-12)[:, None]
    return Net(tris, normals, length / 2.0, np.concatenate(which), faces)


def indexed(shape, deflection: float = 0.05,
            angle: float = 0.3) -> Tuple[np.ndarray, np.ndarray]:
    """Points and triangles by index, the points shared between faces, as
    a 3MF or a slicer wants: a closed mesh, not loose triangles."""
    net = triangulate(shape, deflection, angle)
    flat = net.tris.reshape(-1, 3)
    keys = np.round(flat / 1e-5).astype(np.int64)
    uniq, inverse = np.unique(keys, axis=0, return_inverse=True)
    points = np.zeros((len(uniq), 3))
    points[inverse.ravel()] = flat
    tri = inverse.reshape(-1, 3)
    keep = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) \
        & (tri[:, 0] != tri[:, 2])
    return points, tri[keep]


# -- orientation --------------------------------------------------------------


def turn_to(up: str):
    """The gp_Trsf that turns ``up`` to +Z."""
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf
    t = gp_Trsf()
    text = str(up or "+Z").upper()
    if len(text) == 1:
        text = "+" + text
    turns = {"+Z": None, "-Z": ((1, 0, 0), 180), "+X": ((0, 1, 0), -90),
             "-X": ((0, 1, 0), 90), "+Y": ((1, 0, 0), 90),
             "-Y": ((1, 0, 0), -90)}
    if text not in turns:
        raise ValueError("up is one of %s, not %r" % (", ".join(UPS), up))
    if turns[text] is not None:
        axis, deg = turns[text]
        t.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(*axis)),
                      math.radians(deg))
    return t


def orient(shape, up: str = "+Z", rotate90: bool = False, along=()):
    """A copy turned so ``up`` points up, set down at z 0 with its corner
    at the origin.  With ``along``, a list: it first, then each of those
    moved exactly as it was, wherever that leaves them."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt
    t = turn_to(up)
    if rotate90:
        from OCP.gp import gp_Trsf
        r = gp_Trsf()
        r.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)),
                      math.radians(90))
        t = r.Multiplied(t)
    turned = BRepBuilderAPI_Transform(shape, t, True).Shape()
    x0, y0, z0, _x1, _y1, _z1 = kernel.bounding_box(turned)
    if along:
        return [kernel.translate(s, (-x0, -y0, -z0)) for s in [turned] + [
            BRepBuilderAPI_Transform(other, t, True).Shape()
            for other in along]]
    return kernel.translate(turned, (-x0, -y0, -z0))


def extents(shape, up: str = "+Z") -> Tuple[float, float, float]:
    """Width, depth and height as it would sit on the bed."""
    x0, y0, z0, x1, y1, z1 = kernel.bounding_box(shape)
    size = np.array([x1 - x0, y1 - y0, z1 - z0])
    v = up_vector(up)
    k = int(np.argmax(np.abs(v)))
    # as orient() lays it down: X up puts Z across the bed, Y up puts Z
    # along it
    across, along = {0: (2, 1), 1: (0, 2), 2: (0, 1)}[k]
    # a bounding box carries its gap; 4 places is a tenth of a micron
    return (round(float(size[across]), 4), round(float(size[along]), 4),
            round(float(size[k]), 4))


def fits(size: Tuple[float, float, float], p: Printer) -> Optional[bool]:
    """True as it is, False turned 90 degrees on the bed, None not at all."""
    bx, by = p.bed[0] - 2 * BED_MARGIN, p.bed[1] - 2 * BED_MARGIN
    if size[2] > p.bed[2]:
        return None
    if size[0] <= bx and size[1] <= by:
        return True
    if size[1] <= bx and size[0] <= by:
        return False
    return None


# -- the check ---------------------------------------------------------------


@dataclass
class Finding:
    kind: str           # fit, overhang, bridge, wall, hole, contact, ok
    ok: bool
    text: str
    value: float = 0.0


@dataclass
class Report:
    printer: str
    up: str
    size: Tuple[float, float, float]
    fits: Optional[bool]
    findings: List[Finding] = field(default_factory=list)
    support_area: float = 0.0
    contact_area: float = 0.0
    volume: float = 0.0
    area: float = 0.0
    height: float = 0.0
    support_volume: float = 0.0

    @property
    def problems(self) -> List[Finding]:
        return [f for f in self.findings if not f.ok]

    def text(self) -> str:
        return "\n".join(("ok    " if f.ok else "check ") + f.text
                         for f in self.findings)


def _down(net: Net, up: np.ndarray):
    """Heights over the bed, and which triangles face down past the
    overhang angle (sloped) or flat (ceilings), the bed excepted."""
    h = (net.tris @ up)                    # (n, 3)
    base = float(h.min())
    h = h - base
    dot = net.normals @ up
    on_bed = (h.max(axis=1) < 0.05) & (dot < -0.99)
    limit = -math.sin(math.radians(OVERHANG_DEG))
    flat = (dot < -0.985) & ~on_bed
    sloped = (dot < limit) & ~flat & ~on_bed
    return h, dot, on_bed, flat, sloped


def check(shape, printer_name: str = "Bambu A1", up: str = "+Z",
          net: Optional[Net] = None) -> Report:
    p = printer(printer_name)
    upv = up_vector(up)
    net = net or triangulate(shape)
    size = extents(shape, up)
    report = Report(p.name, up, size, fits(size, p))
    report.volume = kernel.volume(shape)
    report.area = float(net.areas.sum())
    report.height = size[2]
    add = report.findings.append

    if report.fits is None:
        add(Finding("fit", False, "%.0f x %.0f x %.0f mm does not fit the "
                    "%s (%.0f x %.0f x %.0f): split it or stand it another "
                    "way" % (size + (p.name,) + p.bed)))
    else:
        add(Finding("fit", True, "%.0f x %.0f x %.0f mm fits the %s%s"
                    % (size + (p.name,)
                       + ("" if report.fits else ", turned 90 degrees",))))

    h, dot, on_bed, flat, sloped = _down(net, upv)
    report.contact_area = float(net.areas[on_bed].sum())
    footprint = size[0] * size[1]
    if report.contact_area < max(20.0, 0.05 * footprint):
        add(Finding("contact", False, "only %.0f mm2 touches the bed: it may "
                    "come loose; a brim, or another way up" %
                    report.contact_area, report.contact_area))
    else:
        add(Finding("contact", True, "%.0f mm2 on the bed"
                    % report.contact_area, report.contact_area))

    # flat ceilings, face by face: a short one bridges, a long one does not
    long_bridges, longest = 0.0, 0.0
    bridge_faces = set(net.face[flat].tolist())
    for fi in bridge_faces:
        mask = flat & (net.face == fi)
        pts = net.tris[mask].reshape(-1, 3)
        span = _span(pts, upv)
        longest = max(longest, span)
        if span > BRIDGE_LIMIT:
            long_bridges += float(net.areas[mask].sum())
    if bridge_faces:
        add(Finding("bridge", longest <= BRIDGE_LIMIT,
                    "%d flat ceiling%s, the longest span %.0f mm%s" % (
                        len(bridge_faces), "" if len(bridge_faces) == 1
                        else "s", longest, "" if longest <= BRIDGE_LIMIT
                        else ": over %.0f mm wants supports" % BRIDGE_LIMIT),
                    longest))
    slope_area = float(net.areas[sloped].sum())
    report.support_area = slope_area + long_bridges
    needs = sloped.copy()
    if long_bridges:
        for fi in bridge_faces:
            mask = flat & (net.face == fi)
            if _span(net.tris[mask].reshape(-1, 3), upv) > BRIDGE_LIMIT:
                needs |= mask
    heights = h[needs].mean(axis=1) if needs.any() else np.zeros(0)
    report.support_volume = float((net.areas[needs] * heights).sum()) * 0.15
    if slope_area > 1.0:
        add(Finding("overhang", False, "%.0f mm2 hangs out past %.0f "
                    "degrees and needs supports" % (slope_area,
                                                    OVERHANG_DEG),
                    slope_area))
    else:
        add(Finding("overhang", True, "no overhang past %.0f degrees"
                    % OVERHANG_DEG))
    if report.support_area > 1.0:
        add(Finding("support", False, "supports under %.0f mm2, about "
                    "%.1f g of them" % (report.support_area,
                                        report.support_volume * 1.24e-3),
                    report.support_area))
    else:
        add(Finding("support", True, "prints without supports"))

    thin = thin_walls(shape, 2 * p.nozzle)
    if thin:
        add(Finding("wall", False, "%d wall%s under %.1f mm (two lines), the "
                    "thinnest %.2f mm" % (len(thin), "" if len(thin) == 1
                                          else "s", 2 * p.nozzle,
                                          min(thin)), min(thin)))
    else:
        add(Finding("wall", True, "no wall under %.1f mm" % (2 * p.nozzle)))

    sideways = sideways_holes(shape, up)
    if sideways:
        add(Finding("hole", False, "%d round hole%s lying on its side; a "
                    "teardrop prints them without a sagging top" % (
                        len(sideways), "" if len(sideways) == 1 else "s"),
                    len(sideways)))
    return report


def _span(pts: np.ndarray, up: np.ndarray) -> float:
    """The shorter side of a flat patch's box, across the bed plane: how
    far a bridge has to reach."""
    k = int(np.argmax(np.abs(up)))
    other = [i for i in range(3) if i != k]
    flat = pts[:, other]
    a = flat.max(axis=0) - flat.min(axis=0)
    return float(a.min())


def thin_walls(shape, minimum: float, limit: int = 300) -> List[float]:
    """The thickness of each wall under ``minimum``: pairs of flat faces
    back to back, facing away from each other, closer than that."""
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    planes = []
    for f in kernel.faces(shape):
        n = kernel.face_normal(f)
        if n is None:
            continue
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import GeomAbs_SurfaceType as S
        if BRepAdaptor_Surface(f).GetType() != S.GeomAbs_Plane:
            continue
        n = np.array(n)             # outward already
        planes.append((f, n, np.array(kernel.shape_centre(f))))
        if len(planes) > limit:
            return []
    out = []
    for i, (fa, na, ca) in enumerate(planes):
        for fb, nb, cb in planes[i + 1:]:
            if float(na @ nb) > -0.999:
                continue
            gap = float((cb - ca) @ na)
            if not -minimum < gap < -1e-6:
                continue
            dist = BRepExtrema_DistShapeShape(fa, fb)
            if dist.IsDone() and abs(dist.Value() + gap) < 1e-3:
                out.append(-gap)
    return out


def sideways_holes(shape, up: str = "+Z", smallest: float = 2.0
                   ) -> List[Tuple]:
    """Round holes whose axis lies flat on the bed, wider than
    ``smallest`` across: (face, centre, axis, radius) each."""
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.GeomAbs import GeomAbs_SurfaceType as S
    from OCP.TopAbs import TopAbs_OUT
    upv = up_vector(up)
    out = []
    for f in kernel.faces(shape):
        surface = BRepAdaptor_Surface(f)
        if surface.GetType() != S.GeomAbs_Cylinder:
            continue
        cyl = surface.Cylinder()
        r = cyl.Radius()
        if 2 * r < smallest:
            continue
        ax = cyl.Axis()
        d = np.array([ax.Direction().X(), ax.Direction().Y(),
                      ax.Direction().Z()])
        if abs(float(d @ upv)) > 0.02:
            continue
        c = np.array(kernel.shape_centre(f))
        o = np.array([ax.Location().X(), ax.Location().Y(),
                      ax.Location().Z()])
        on_axis = o + d * float((c - o) @ d)
        # a hole has nothing on its axis; a boss has itself there
        inside = BRepClass3d_SolidClassifier(shape, kernel.pnt(on_axis),
                                             1e-6)
        if inside.State() != TopAbs_OUT:
            continue
        out.append((f, on_axis, d, r))
    return out


# -- which way up -------------------------------------------------------------


@dataclass
class Choice:
    up: str
    score: float
    fits: Optional[bool]
    support_area: float
    contact_area: float
    height: float
    reasons: List[str]


def suggest(shape, printer_name: str = "Bambu A1") -> List[Choice]:
    """The six ways up, best first, each with why."""
    p = printer(printer_name)
    net = triangulate(shape, 0.2)
    out = []
    for up in UPS:
        upv = up_vector(up)
        size = extents(shape, up)
        f = fits(size, p)
        h, dot, on_bed, flat, sloped = _down(net, upv)
        contact = float(net.areas[on_bed].sum())
        support = float(net.areas[sloped].sum())
        for fi in set(net.face[flat].tolist()):
            mask = flat & (net.face == fi)
            if _span(net.tris[mask].reshape(-1, 3), upv) > BRIDGE_LIMIT:
                support += float(net.areas[mask].sum())
        reasons = []
        if f is None:
            reasons.append("does not fit the %s" % p.name)
        reasons.append("no supports" if support < 1.0 else
                       "%.0f mm2 needs supports" % support)
        reasons.append("%.0f mm2 flat on the bed" % contact if contact > 1
                       else "nothing flat on the bed")
        layers = int(math.ceil(size[2] / p.layer))
        reasons.append("%.0f mm tall, %d layers" % (size[2], layers))
        score = (support + 0.8 * size[2] * math.sqrt(max(size[0] * size[1],
                                                         1.0)) / 10.0
                 - 0.05 * contact + (1e9 if f is None else 0.0)
                 + (5e3 if contact < 1.0 else 0.0))
        out.append(Choice(up, score, f, support, contact, size[2], reasons))
    out.sort(key=lambda c: (c.score, UPS.index(c.up)))
    return out


# -- time and filament ---------------------------------------------------------


@dataclass
class Estimate:
    minutes: float
    grams: float
    metres: float
    volume: float          # mm3 of plastic laid down

    def text(self) -> str:
        return "%s, %.0f g, %.1f m of filament" % (
            hours_text(self.minutes), self.grams, self.metres)


def hours_text(minutes: float) -> str:
    m = int(round(minutes))
    return "%d h %02d min" % divmod(m, 60) if m >= 60 else "%d min" % m


def estimate(shape, printer_name: str = "Bambu A1", up: str = "+Z",
             filament: str = "PLA", infill: float = 0.15,
             walls: int = 2, report: Optional[Report] = None) -> Estimate:
    p = printer(printer_name)
    fil = FILAMENTS.get(str(filament).upper(), FILAMENTS["PLA"])
    report = report or check(shape, p.name, up)
    shell_t = walls * p.nozzle * 1.1
    shell = min(report.volume, report.area * shell_t)
    plastic = shell + max(0.0, report.volume - shell) * max(0.0, infill) \
        + report.support_volume
    flow = min(p.flow, fil.max_flow)
    layers = math.ceil(report.height / p.layer)
    seconds = plastic / flow * 1.1 + layers * 1.5
    grams = plastic * fil.density / 1000.0
    metres = plastic / (math.pi * (FILAMENT_D / 2) ** 2) / 1000.0
    return Estimate(seconds / 60.0, grams, metres, plastic)


# -- plates --------------------------------------------------------------------


@dataclass
class Placed:
    name: str
    copy: int
    x: float
    y: float
    turned: bool
    size: Tuple[float, float, float]


def pack(items: Sequence[Tuple[str, Tuple[float, float, float], int]],
         p: Printer) -> List[List[Placed]]:
    """Copies of each (name, size, count) laid out on as few plates as
    shelf packing manages: rows across the bed, the tallest-first parts
    setting each row's depth."""
    bx, by = p.bed[0] - 2 * BED_MARGIN, p.bed[1] - 2 * BED_MARGIN
    todo = []
    for name, size, count in items:
        f = fits(size, p)
        if f is None:
            raise ValueError("%s does not fit the %s" % (name, p.name))
        w, d = (size[0], size[1]) if f else (size[1], size[0])
        turned = not f
        # lie long parts along X, rows pack tighter that way
        if d > w and d <= bx and w <= by:
            w, d, turned = d, w, not turned
        for k in range(int(count)):
            todo.append((name, k, w, d, turned, size))
    todo.sort(key=lambda t: (-t[3], -t[2]))
    plates: List[List[Placed]] = []
    plate: List[Placed] = []
    x = y = row = 0.0
    for name, k, w, d, turned, size in todo:
        if x + w > bx + 1e-9:
            x, y, row = 0.0, y + row + GAP, 0.0
        if y + d > by + 1e-9:
            plates.append(plate)
            plate, x, y, row = [], 0.0, 0.0, 0.0
        plate.append(Placed(name, k, BED_MARGIN + x, BED_MARGIN + y,
                            turned, size))
        x += w + GAP
        row = max(row, d)
    if plate:
        plates.append(plate)
    return plates


# -- the week's printing ------------------------------------------------------


@dataclass
class Job:
    name: str
    shape: object
    count: int
    up: str = "+Z"


@dataclass
class Plan:
    printer: str
    copies: Dict[str, int]
    plates: List[List[Placed]]
    minutes: float
    grams: float

    def text(self) -> str:
        what = ", ".join("%d x %s" % (n, k) for k, n in self.copies.items())
        return "%s: %s on %d plate%s, %s, %.0f g" % (
            self.printer, what or "nothing", len(self.plates),
            "" if len(self.plates) == 1 else "s", hours_text(self.minutes),
            self.grams)


def plan(jobs: Sequence[Job], printers: Optional[Sequence[str]] = None,
         filament: str = "PLA") -> List[Plan]:
    """Spread the copies over the printers so the last one finishes as
    early as it can: the longest copies first, each to the printer that
    would finish it soonest, then each printer's copies packed into
    plates."""
    names = list(printers or PRINTERS)
    machines = [printer(n) for n in names]
    names = [m.name for m in machines]      # "Kobra 3 Max" is a short one
    per: Dict[str, Dict[str, Tuple]] = {}
    for job in jobs:
        size = extents(job.shape, job.up)
        rep = check(job.shape, machines[0].name, job.up)
        per[job.name] = {}
        for m in machines:
            if fits(size, m) is None:
                continue
            est = estimate(job.shape, m.name, job.up, filament, report=rep)
            per[job.name][m.name] = (est.minutes, est.grams, size)
        if not per[job.name]:
            raise ValueError("%s fits none of the printers" % job.name)
    copies = []
    for job in jobs:
        longest = max(t[0] for t in per[job.name].values())
        copies += [(longest, job.name)] * int(job.count)
    copies.sort(reverse=True)
    load = {m.name: 0.0 for m in machines}
    took: Dict[str, Dict[str, int]] = {m.name: {} for m in machines}
    for _t, name in copies:
        best = min(per[name], key=lambda m: (
            load[m] + per[name][m][0]
            + PRINTERS[m].plate_minutes * 0.2, names.index(m)))
        load[best] += per[name][best][0]
        took[best][name] = took[best].get(name, 0) + 1
    out = []
    for m in machines:
        items = [(name, per[name][m.name][2], n)
                 for name, n in took[m.name].items()]
        plates = pack(items, m) if items else []
        minutes = sum(per[name][m.name][0] * n
                      for name, n in took[m.name].items())
        minutes += len(plates) * m.plate_minutes
        grams = sum(per[name][m.name][1] * n
                    for name, n in took[m.name].items())
        out.append(Plan(m.name, took[m.name], plates, minutes, grams))
    return out


# -- getting it ready for the slicer ------------------------------------------


def elephant_foot(shape, size: float):
    """A chamfer of ``size`` round the bottom of a part set on the bed at
    z 0, so the first layer squashing out comes back to the drawn size."""
    if size <= 0:
        return shape
    z0 = kernel.bounding_box(shape)[2]
    edges = []
    for e in kernel.edges(shape):
        b = kernel.bounding_box(e)
        if abs(b[2] - z0) < 1e-4 and abs(b[5] - z0) < 1e-4:
            edges.append(e)
    if not edges:
        return shape
    try:
        out = kernel.chamfer(shape, edges, size)
    except Exception:  # noqa: BLE001
        return shape
    return out if kernel.is_valid(out) else shape


def plate_shapes(plate: Sequence[Placed], shapes: Dict[str, object],
                 ups: Dict[str, str], foot: float = 0.0):
    """Each part on a plate turned, set down and moved to its place:
    (name, shape) pairs ready to write."""
    out = []
    cache: Dict[Tuple[str, bool], object] = {}
    for placed in plate:
        key = (placed.name, placed.turned)
        if key not in cache:
            ready = orient(shapes[placed.name], ups.get(placed.name, "+Z"),
                           placed.turned)
            cache[key] = elephant_foot(ready, foot)
        out.append(("%s %d" % (placed.name, placed.copy + 1),
                    kernel.translate(cache[key], (placed.x, placed.y, 0.0))))
    return out
