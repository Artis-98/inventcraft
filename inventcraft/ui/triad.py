"""Drag handles in the 3D view.

The user's rule for 0.5.6: nothing is placed by typing X, Y and Z.  Things
are picked in the view and pulled about there.  A Triad is the piece that
makes that possible anywhere: three arrows (red X, green Y, blue Z, or any
axes given) standing on a point; a press on one pulls along it.  Optional
corner points scale, and an optional ring turns about the third axis; or an
arc between each two arrows turns about the other one, every way there is.

It plugs into the viewport's grabber, chaining to whatever grabber was
there before (the 3D annotations' text), so a press that misses every
handle goes on to it.  Whoever owns the triad hears

    moved(kind, index, amount)      while dragging
    finished(kind, index, amount)   on release

with kind "move" (amount in mm along axis ``index``), "scale" (a factor,
from the centre) or "turn" (degrees about axis ``index``).  ``amount`` is
from where the drag began, so an owner keeps what it had at the press and
adds the amount; nothing piles up.
"""

from __future__ import annotations

import math
from typing import Callable, List, Optional, Sequence, Tuple

from .theme import C

Vec = Tuple[float, float, float]
AXES: List[Vec] = [(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)]
COLOURS = ["#e5484d", "#46a758", "#3e83f8"]
PICK = 12                    # pixels: how near a handle a press grabs it
ARROW = 0.11                 # an arrow's length, a share of the view
ALL = "all"                  # turn: an arc about each axis, not one ring


def _unit(v: Sequence[float]) -> Vec:
    n = math.sqrt(sum(float(c) * float(c) for c in v)) or 1.0
    return (float(v[0]) / n, float(v[1]) / n, float(v[2]) / n)


def _add(a, b, k: float = 1.0) -> Vec:
    return (a[0] + b[0] * k, a[1] + b[1] * k, a[2] + b[2] * k)


def _dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b) -> Vec:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _segment_distance(x, y, ax, ay, bx, by) -> float:
    dx, dy = bx - ax, by - ay
    span = dx * dx + dy * dy
    t = 0.0 if span == 0 else max(0.0, min(1.0, (
        (x - ax) * dx + (y - ay) * dy) / span))
    px, py = ax + t * dx, ay + t * dy
    return math.hypot(x - px, y - py)


def axis_distance(viewport, x: int, y: int, origin: Vec, direction: Vec
                  ) -> Optional[float]:
    """How far along a 3D line the cursor is: where the cursor's ray comes
    closest to it (the viewport's own sum, for any line)."""
    ray = viewport.ray_at(x, y)
    if ray is None:
        return None
    eye, view_dir = ray
    d = direction
    w0 = tuple(origin[i] - eye[i] for i in range(3))
    a = _dot(d, d)
    b = _dot(d, view_dir)
    c = _dot(view_dir, view_dir)
    dd = _dot(d, w0)
    ee = _dot(view_dir, w0)
    den = a * c - b * b
    if abs(den) < 1e-12:
        return None
    return (b * ee - c * dd) / den


class _Grab:
    """One press on a handle, followed to its release."""

    def __init__(self, triad: "Triad", kind: str, index: int, x: int, y: int):
        self.triad = triad
        self.kind = kind
        self.index = index
        # measured from where the handles stood when taken: they go along
        # with what they move, and measuring from there would give the
        # pull back at every other step
        self.frame = triad.origin, list(triad.axes)
        self.start = triad._measure(kind, index, x, y, self.frame)
        self.amount = 0.0 if kind != "scale" else 1.0
        # handles that stand over what is to be clicked: a press that goes
        # nowhere is a click on that, and the viewport's to answer
        self.click_through = triad.clicks
        self._pressed = (x, y) if triad.clicks else None

    def move(self, x: int, y: int) -> None:
        if self._pressed is not None:
            if math.hypot(x - self._pressed[0], y - self._pressed[1]) <= 4.0:
                return
            self._pressed, self.click_through = None, False
        now = self.triad._measure(self.kind, self.index, x, y, self.frame)
        if now is None or self.start is None:
            return
        if self.kind == "scale":
            self.amount = max(0.01, now / self.start) if self.start else 1.0
        elif self.kind == "turn":
            turned = now - self.start
            while turned > 180.0:
                turned -= 360.0
            while turned < -180.0:
                turned += 360.0
            self.amount = turned
        else:
            self.amount = now - self.start
        self.triad._report("moved", self.kind, self.index, self.amount)

    def finish(self) -> None:
        if self._pressed is not None:
            return                      # it never went anywhere
        self.triad._report("finished", self.kind, self.index, self.amount)


class Triad:
    """Arrows on a point that drag it; see the module's note."""

    def __init__(self, viewport,
                 moved: Callable[[str, int, float], None],
                 finished: Optional[Callable[[str, int, float], None]] = None,
                 axes: Optional[Sequence[Sequence[float]]] = None,
                 labels: Sequence[str] = ("X", "Y", "Z"),
                 scale: bool = False, turn=False,
                 size: Optional[Sequence[float]] = None,
                 clicks: bool = False) -> None:
        self.viewport = viewport
        self.clicks = clicks
        self.moved_cb = moved
        self.finished_cb = finished
        self.axes: List[Vec] = [_unit(a) for a in (axes or AXES)]
        self.labels = list(labels)
        self.scale = scale
        self.turn = turn
        # a box's half sizes along the axes, for its corner points
        self.size = list(size) if size else None
        self.origin: Optional[Vec] = None
        self.enabled = [True] * len(self.axes)
        # a label that is a size being read, not an axis' letter: larger,
        # and dark enough to read over the part
        self.label_colour: Optional[str] = None
        self.label_height = 13.0
        self._drawn: List[object] = []
        self._previous = getattr(viewport, "grabber", None)
        viewport.grabber = self._grab_at
        try:
            viewport.span_changed.connect(self.draw)
        except Exception:
            pass

    # -- owner's side ---------------------------------------------------------

    def place(self, origin: Optional[Sequence[float]],
              axes: Optional[Sequence[Sequence[float]]] = None,
              size: Optional[Sequence[float]] = None) -> None:
        """Stand the handles on a point (None: hide them)."""
        self.origin = None if origin is None else tuple(
            float(c) for c in origin)
        if axes is not None:
            self.axes = [_unit(a) for a in axes]
        if size is not None:
            self.size = list(size)
        self.draw()

    def close(self) -> None:
        self.origin = None
        self._clear()
        if self.viewport.grabber == self._grab_at:
            self.viewport.grabber = self._previous
        try:
            self.viewport.span_changed.disconnect(self.draw)
        except Exception:
            pass
        try:
            self.viewport.redraw()
        except Exception:
            pass

    # -- drawing --------------------------------------------------------------

    def _length(self) -> float:
        return max(1.0, self.viewport.view_span() * ARROW)

    def _clear(self) -> None:
        if self._drawn:
            self.viewport.remove_drawn(self._drawn)
        self._drawn = []

    def corners(self) -> List[Vec]:
        if self.origin is None or not self.size:
            return []
        out = []
        for sx in (-1, 1):
            for sy in (-1, 1):
                for sz in ((-1, 1) if self.size[2] else (0,)):
                    p = self.origin
                    for k, s in enumerate((sx, sy, sz)):
                        p = _add(p, self.axes[k], s * self.size[k])
                    out.append(p)
        return out

    def _ring(self, steps: int = 48) -> List[Vec]:
        r = self._length() * 0.75
        u, v = self.axes[0], self.axes[1]
        return [_add(_add(self.origin, u, r * math.cos(2 * math.pi * i / steps)),
                     v, r * math.sin(2 * math.pi * i / steps))
                for i in range(steps + 1)]

    def _arc(self, about: int, steps: int = 16) -> List[Vec]:
        """A quarter of the way round an axis, from the next arrow to the
        one after it."""
        r = self._length() * 0.8
        u, v = self.axes[(about + 1) % 3], self.axes[(about + 2) % 3]
        return [_add(_add(self.origin, u, r * math.cos(a)), v,
                     r * math.sin(a))
                for a in (math.pi / 2 * i / steps for i in range(steps + 1))]

    def turns(self) -> List[Tuple[int, List[Vec]]]:
        """(axis, the points of its handle) for each way it can be turned.
        An arc seen edge on is left out: there is no telling how far round
        it the cursor is."""
        if not self.turn:
            return []
        if self.turn != ALL:
            return [(2, self._ring())]
        try:
            look = self.viewport.view_direction()
        except Exception:                               # noqa: BLE001
            look = None
        return [(k, self._arc(k)) for k in range(3)
                if look is None or abs(_dot(self.axes[k], look)) > 0.08]

    def draw(self) -> None:
        self._clear()
        vp = self.viewport
        if self.origin is None:
            try:
                vp.redraw()
            except Exception:
                pass
            return
        length = self._length()
        with vp.collecting() as drawn:
            for k, axis in enumerate(self.axes):
                if not self.enabled[k]:
                    continue
                colour = COLOURS[k % 3]
                vp.draw_arrow(self.origin, axis, colour, length=length,
                              preview=False, width=2.5)
                if k < len(self.labels):
                    vp.draw_text(self.labels[k],
                                 _add(self.origin, axis, length * 1.18),
                                 self.label_colour or colour,
                                 self.label_height)
            vp.draw_point(self.origin, C.annotation, 4.0)
            for k, ring in self.turns():
                for a, b in zip(ring, ring[1:]):
                    vp.draw_edge(a, b, COLOURS[k],
                                 3.0 if self.turn == ALL else 1.8)
            for p in self.corners():
                vp.draw_point(p, C.annotation, 5.0)
        self._drawn = list(drawn)
        vp.over_all(self._drawn)
        vp.redraw()

    # -- picking and dragging -------------------------------------------------

    def _hit(self, x: int, y: int) -> Optional[Tuple[str, int]]:
        if self.origin is None:
            return None
        vp = self.viewport
        length = self._length()
        ox, oy = vp.project(self.origin)
        best = None
        for k, axis in enumerate(self.axes):
            if not self.enabled[k]:
                continue
            bx, by = vp.project(_add(self.origin, axis, length))
            d = _segment_distance(x, y, ox, oy, bx, by)
            if d <= PICK and (best is None or d < best[0]):
                best = (d, ("move", k))
        for i, p in enumerate(self.corners()):
            px, py = vp.project(p)
            d = math.hypot(x - px, y - py)
            if d <= PICK and (best is None or d < best[0]):
                best = (d, ("scale", i))
        for k, ring in self.turns():
            pts = [vp.project(p) for p in ring]
            for (ax, ay), (bx, by) in zip(pts, pts[1:]):
                d = _segment_distance(x, y, ax, ay, bx, by)
                if d <= PICK and (best is None or d < best[0]):
                    best = (d, ("turn", k))
        return best[1] if best else None

    def _grab_at(self, x: int, y: int):
        hit = self._hit(x, y)
        if hit is None:
            if self._previous is not None:
                return self._previous(x, y)
            return None
        return _Grab(self, hit[0], hit[1], x, y)

    def _measure(self, kind: str, index: int, x: int, y: int,
                 frame=None) -> Optional[float]:
        vp = self.viewport
        origin, axes = frame or (self.origin, self.axes)
        if kind == "move":
            return axis_distance(vp, x, y, origin, axes[index])
        if kind == "scale":
            ox, oy = vp.project(origin)
            return math.hypot(x - ox, y - oy) or None
        # turn: the angle of the cursor round the origin, in the ring's
        # plane
        n = axes[index]
        hit = vp.plane_hit(x, y, origin, n)
        if hit is None:
            return None
        rel = tuple(hit[i] - origin[i] for i in range(3))
        u, v = axes[(index + 1) % 3], axes[(index + 2) % 3]
        return math.degrees(math.atan2(_dot(rel, v), _dot(rel, u)))

    def _report(self, what: str, kind: str, index: int, amount: float):
        cb = self.moved_cb if what == "moved" else self.finished_cb
        if cb is None:
            return
        try:
            cb(kind, index, amount)
        except Exception:                               # noqa: BLE001
            import traceback
            traceback.print_exc()


def face_frame(face) -> Tuple[Vec, Vec, Vec, Vec]:
    """A face's middle and three axes for handles on it: two along the
    face and its normal last."""
    from ..core import kernel
    centre = kernel.shape_centre(face)
    try:
        n = kernel.face_normal(face)
    except Exception:                                   # noqa: BLE001
        n = (0.0, 0.0, 1.0)
    n = _unit(n)
    helper = (0.0, 0.0, 1.0) if abs(n[2]) < 0.9 else (1.0, 0.0, 0.0)
    u = _unit(_cross(helper, n))
    v = _unit(_cross(n, u))
    return tuple(centre), u, v, n


def point_of(shape) -> Optional[Vec]:
    """The point a pick stands for: a corner itself, an edge's midpoint,
    a face's middle (a round face: its axis' middle)."""
    from ..core import kernel
    try:
        from OCP.BRep import BRep_Tool
        from OCP.TopAbs import TopAbs_VERTEX, TopAbs_EDGE
        from OCP.TopoDS import TopoDS
        kind = shape.ShapeType()
        if kind == TopAbs_VERTEX:
            p = BRep_Tool.Pnt_s(TopoDS.Vertex_s(shape))
            return (p.X(), p.Y(), p.Z())
        if kind == TopAbs_EDGE:
            from OCP.BRepAdaptor import BRepAdaptor_Curve
            c = BRepAdaptor_Curve(TopoDS.Edge_s(shape))
            p = c.Value((c.FirstParameter() + c.LastParameter()) / 2.0)
            return (p.X(), p.Y(), p.Z())
        return tuple(kernel.shape_centre(shape))
    except Exception:                                   # noqa: BLE001
        return None


class _Click:
    """A press that was a pick, not a drag: nothing follows it."""

    def move(self, x: int, y: int) -> None:
        pass

    def finish(self) -> None:
        pass


class SketchPointPicker:
    """Clicking sketch points in the view, for the features that go at a
    sketch's points (T-Bolt Pocket, Punch, Boss, Snap Fit, Twist Lock).

    While ``active``, a press near a point of any sketch that can hold one
    toggles it; ``changed(sketch_id, point_ids)`` hears the result.  The
    points picked are ringed.  A press anywhere else goes on to whatever
    grabbed presses before."""

    def __init__(self, viewport, document, changed) -> None:
        self.viewport = viewport
        self.document = document
        self.changed = changed
        self.active = False
        self.sketch_id = 0
        self.point_ids: List[int] = []
        self._drawn: List[object] = []
        self._previous = getattr(viewport, "grabber", None)
        viewport.grabber = self._grab_at

    def set(self, sketch_id: int, point_ids) -> None:
        self.sketch_id = int(sketch_id or 0)
        self.point_ids = [int(p) for p in point_ids or []]
        self.draw()

    def _candidates(self):
        from ..core.features import hole_centres
        doc = self.document
        for f in getattr(doc, "sketch_features", lambda: [])():
            if f.suppressed:
                continue
            sk = f.sketch
            for pid, kind in hole_centres(sk).items():
                if kind == "arc":
                    continue
                p = sk.points[pid]
                yield f.id, pid, tuple(sk.plane.to_3d(p.x, p.y))

    def _grab_at(self, x: int, y: int):
        if self.active:
            best = None
            for fid, pid, at in self._candidates():
                px, py = self.viewport.project(at)
                d = math.hypot(x - px, y - py)
                if d <= PICK and (best is None or d < best[0]):
                    best = (d, fid, pid)
            if best is not None:
                _d, fid, pid = best
                if fid != self.sketch_id:
                    self.sketch_id, self.point_ids = fid, []
                if pid in self.point_ids:
                    self.point_ids.remove(pid)
                else:
                    self.point_ids.append(pid)
                self.draw()
                try:
                    self.changed(self.sketch_id, list(self.point_ids))
                except Exception:                       # noqa: BLE001
                    import traceback
                    traceback.print_exc()
                return _Click()
        if self._previous is not None:
            return self._previous(x, y)
        return None

    def draw(self) -> None:
        vp = self.viewport
        if self._drawn:
            vp.remove_drawn(self._drawn)
        self._drawn = []
        spots = {(fid, pid): at for fid, pid, at in self._candidates()}
        with vp.collecting() as drawn:
            for (fid, pid), at in spots.items():
                if fid == self.sketch_id and pid in self.point_ids:
                    vp.draw_point(at, C.accent, 9.0)
                elif self.active:
                    vp.draw_point(at, C.annotation, 6.0)
        self._drawn = list(drawn)
        vp.over_all(self._drawn)
        vp.redraw()

    def close(self) -> None:
        self.active = False
        if self._drawn:
            self.viewport.remove_drawn(self._drawn)
        self._drawn = []
        if self.viewport.grabber == self._grab_at:
            self.viewport.grabber = self._previous
        try:
            self.viewport.redraw()
        except Exception:
            pass
