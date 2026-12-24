"""Sketches as an agent writes them: named entities, constraints and
dimensions, all values numbers or expressions.

An entity can carry an ``id``; it and its parts are then named inside the
sketch (``l1``, ``l1.start``, ``c1.center``, ``r1.top``, ``p.s2``,
``p.p0``), and the constraints and dimensions refer to them by those
names. ``origin`` is the sketch's grounded origin point. The names live
as long as the host does (they are kept on the workspace entry), so a
later build can say ``$Sketch1.c1.center``; ``sketch_status`` shows them.

What a sketch says about itself afterwards, its degrees of freedom, what
is still loose and what conflicts, comes from the core solver
(``Sketch.solve``), which works it out from the null space of the
constraint Jacobian.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from ..core.sketch import CONSTRAINT_KINDS, DIMENSION_KINDS, Sketch
from .errors import BridgeError

# kind -> what its refs must be, in order: p a point, e an entity, l a line
SIGNATURES: Dict[str, Tuple[str, ...]] = {
    "coincident": ("p", "p"),
    "concentric": ("e", "e"),
    "parallel": ("l", "l"),
    "perpendicular": ("l", "l"),
    "collinear": ("l", "l"),
    "equal": ("e", "e"),
    "tangent": ("e", "e"),
    "point_on": ("p", "e"),
    "midpoint": ("p", "l"),
    "symmetric": ("p", "p", "l"),
    "radius": ("e",),
    "diameter": ("e",),
    "radial_gap": ("e", "e"),
    "distance_x": ("p", "p"),
    "distance_y": ("p", "p"),
}
# kinds whose refs may take more than one shape
FLEXIBLE = ("horizontal", "vertical", "distance", "distance_pl", "angle",
            "fix", "ground", "length")
DIMENSIONS = tuple(DIMENSION_KINDS) + ("length", "diameter_about")
KINDS = tuple(CONSTRAINT_KINDS) + ("length", "diameter_about")

ENTITY_SHAPES = ("rect", "circle", "arc", "line", "polyline", "point",
                 "polygon", "spline", "ellipse", "slot", "arc_slot",
                 "sector", "rounded_rect", "keyhole", "fill", "curve",
                 "spiral", "dxf", "svg", "text", "hole_grid", "bolt_circle",
                 "offset")


class _Read(dict):
    """What was given for a shape, minding which of it was looked at, so
    what no shape has can be refused."""

    def __init__(self, held) -> None:
        super().__init__(held)
        self.seen = set()

    def __getitem__(self, key):
        self.seen.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.seen.add(key)
        return super().get(key, default)

    def __contains__(self, key) -> bool:
        self.seen.add(key)
        return super().__contains__(key)

    def unread(self) -> List[str]:
        return [k for k in self if k not in self.seen]


class SketchBuilder:
    """Draws one sketch from an op, for one build."""

    def __init__(self, job, sketch: Sketch, names: Dict[str, Tuple[str, int]]
                 ) -> None:
        self.job = job
        self.sketch = sketch
        self.names = names
        self.origin = sketch.ensure_origin_point()
        self.names.setdefault("origin", ("point", self.origin))
        self.dimensioned = {self.origin}
        self.slot_caps = []
        self.loose = 0
        # dimensions the agent wrote out, checked for repeating others
        self.new_dims: List[int] = []

    # values -----------------------------------------------------------

    def num(self, value: Any, what: str) -> float:
        return self.job.number(value, what)

    def text(self, value: Any, angle: bool = False) -> str:
        return self.job.stored(value, "angle" if angle else "length")

    def dim(self, kind: str, points=None, entities=None, value: Any = 0,
            comment: str = "") -> int:
        cid = self.sketch.add_constraint(
            kind, points=points, entities=entities,
            value=self.num(value, kind),
            expression=self.text(value, kind == "angle"))
        if comment:
            self.sketch.constraints[cid].comment = str(comment)
        return cid

    def place(self, pid: int, x: Any, y: Any) -> None:
        """Hold a point where its coordinates say, as dimensions from the
        origin, so a parameter in them moves it."""
        if pid in self.dimensioned or self.sketch.points[pid].fixed:
            return
        self.dimensioned.add(pid)
        self.dim("distance_x", [self.origin, pid], value=x)
        self.dim("distance_y", [self.origin, pid], value=y)

    def name(self, key: Optional[str], kind: str, oid: int) -> None:
        if not key:
            return
        key = str(key)
        if key in self.names and key != "origin":
            raise BridgeError("BAD_OP", "sketch name %r is used twice" % key)
        self.names[key] = (kind, oid)

    # entities ------------------------------------------------------------

    def entity(self, ent: Dict[str, Any], n: int) -> None:
        if not isinstance(ent, dict):
            raise BridgeError("BAD_OP", "entity %d is not an object" % n)
        shapes = [k for k in ENTITY_SHAPES if k in ent]
        if len(shapes) != 1:
            raise BridgeError(
                "BAD_OP", "entity %d: give exactly one shape, not %s"
                % (n, sorted(ent)),
                ["Entities: %s." % ", ".join(ENTITY_SHAPES)])
        shape, given = shapes[0], ent[shapes[0]]
        if shape in ("polyline", "spline") and isinstance(given, dict):
            # {"points": [...], "closed": ...} is what every other shape
            # looks like, so it is taken as well as the bare list
            extra = set(given) - {"points", "closed"}
            if extra or not isinstance(given.get("points"), (list, tuple)):
                raise BridgeError(
                    "BAD_OP", "a %s takes points and closed%s" % (
                        shape, ", not %s" % ", ".join(sorted(extra))
                        if extra else ""),
                    ['{"%s": [[0, 0], [10, 5], [20, 0]], "closed": false}'
                     % shape])
            if "closed" in given:
                ent = dict(ent, closed=given["closed"])
            given = given["points"]
        elif shape == "circle" and isinstance(given, dict):
            for long, short in (("radius", "r"), ("diameter", "d")):
                if long in given and short not in given:
                    given = dict(given)
                    given[short] = given.pop(long)
        ent = _Read(ent)
        ent.seen.update((shape, "closed", "comment"))
        if isinstance(given, dict):
            given = _Read(given)
        try:
            getattr(self, "_" + shape)(ent, given,
                                       bool(ent.get("construction")),
                                       ent.get("id"))
        except (TypeError, ValueError, KeyError) as exc:
            raise BridgeError(
                "BAD_OP", "entity %d: this %s is not written as it should "
                "be (%s: %s)" % (n, shape, type(exc).__name__, exc),
                ["ic://schema/op/sketch shows how each entity is "
                 "written."]) from exc
        for held, what in ((given, "a " + shape), (ent, "an entity")):
            extra = held.unread() if isinstance(held, _Read) else []
            if extra:
                raise BridgeError(
                    "BAD_OP", "%s takes no %s here" % (what, ", ".join(
                        map(str, extra))),
                    ["It takes %s." % ", ".join(sorted(map(
                        str, held.seen)))])

    def _rect(self, ent, r, construction, key) -> None:
        if not isinstance(r, dict) or "size" not in r:
            raise BridgeError("BAD_OP", "a rect needs size and center or "
                              "corner")
        w, h = r["size"]
        t = self.job.text
        if "center" in r:
            cx, cy = r["center"]
            x0 = "(%s) - (%s) / 2" % (t(cx), t(w))
            y0 = "(%s) - (%s) / 2" % (t(cy), t(h))
        else:
            x0, y0 = r.get("corner", [0, 0])
        ax, ay = self.num(x0, "rect x"), self.num(y0, "rect y")
        ww, hh = self.num(w, "rect width"), self.num(h, "rect height")
        if ww <= 0 or hh <= 0:
            raise BridgeError("BAD_VALUE", "a rect needs a positive size")
        ids = self.sketch.add_rectangle((ax, ay), (ax + ww, ay + hh),
                                        construction)
        a, b = self.sketch.entities[ids[0]].points
        _b, c = self.sketch.entities[ids[1]].points
        _c, d = self.sketch.entities[ids[2]].points
        self.place(a, x0, y0)
        self.dimensioned.update((b, c, d))
        self.dim("distance_x", [a, b], value=w)
        self.dim("distance_y", [b, c], value=h)
        if key:
            for side, eid in zip(("bottom", "right", "top", "left"), ids):
                self.name("%s.%s" % (key, side), "entity", eid)
            for corner, pid in zip(("bl", "br", "tr", "tl"), (a, b, c, d)):
                self.name("%s.%s" % (key, corner), "point", pid)

    def _offset(self, ent, g, construction, key) -> None:
        """{"of": a shape or side drawn above, "distance", "side": out |
        in | both}: a copy of its whole loop, held at that distance"""
        sk = self.sketch
        of = str(g.get("of", "")).lstrip("$")
        ids = [i for n, (kind, i) in self.names.items() if kind == "entity"
               and (n == of or n.startswith(of + "."))]
        if not of or not ids:
            raise BridgeError(
                "BAD_REF", "offset: no shape %r above it in this sketch"
                % of, ["Give the shape an id, and that id as `of`."])
        side = str(g.get("side", "out"))
        if side not in ("out", "in", "both"):
            raise BridgeError("BAD_VALUE", "offset side is out, in or both")
        gap = self.num(g.get("distance", 0), "offset distance")
        if gap <= 0:
            raise BridgeError("BAD_VALUE", "offset needs a distance above 0; "
                              "side says which way")
        chain, closed = sk.offset_chain(ids[0])
        if not chain:
            raise BridgeError("BAD_REF", "offset works on lines, arcs and "
                              "circles")
        # out of a loop is away from its middle: to the right of a run that
        # goes round anticlockwise
        area, points = 0.0, []
        for eid, forward in chain:
            line = sk.entity_polyline(eid, 16)
            points += line if forward else list(reversed(line))
        for (x1, y1), (x2, y2) in zip(points, points[1:] + points[:1]):
            area += x1 * y2 - x2 * y1
        out = -1.0 if area > 0 else 1.0
        made = sk.add_offset(chain, closed,
                             gap * (-out if side == "in" else out),
                             side == "both")
        if made is None:
            raise BridgeError("BAD_VALUE", "offset: %g is too far in for a "
                              "copy of the same shape" % gap)
        source, copy = made["pairs"][0]
        value = g.get("distance")
        if sk.entities[source].kind == "line":
            a, b = sk.entities[source].points
            self.dim("distance_pl", [sk.entities[copy].points[0]]
                     + ([a, b] if made["signs"][0] * made["d"] > 0
                        else [b, a]), value=value)
        else:
            pair = sorted((source, copy),
                          key=lambda i: sk.entities[i].radius)
            self.dim("radial_gap", entities=pair, value=value)
        called = {i: n for n, (kind, i) in self.names.items()
                  if kind == "entity"}
        for run, pre in ((made["pairs"], ""), (made.get("other", ()),
                                               "other")):
            for k, (eid, new) in enumerate(run):
                # its own to say: real walls either side of a centre line
                sk.entities[new].construction = construction
                self.dimensioned.update(sk.entities[new].points)
                leaf = called.get(eid, "").partition(".")[2]
                if len(run) > 1 and not leaf:
                    leaf = "s%d" % k
                if key:
                    self.name(".".join(b for b in (key, pre, leaf) if b),
                              "entity", new)

    def _hole_grid(self, ent, spec, construction, key):
        self._hole_layout(spec, construction, key, circular=False)

    def _bolt_circle(self, ent, spec, construction, key):
        self._hole_layout(spec, construction, key, circular=True)

    def _hole_layout(self, spec, construction, key, circular):
        """Expand to normal, individually addressable sketch points or circles."""
        if not isinstance(spec, dict):
            raise BridgeError("BAD_OP", "Give a pattern object")
        allowed = {"center", "d"} | ({"count", "pcd", "start"} if circular
                                     else {"rows", "columns", "pitch"})
        if set(spec) - allowed:
            raise BridgeError("BAD_OP", "Pattern fields: " + ", ".join(sorted(allowed)))

        def count(field):
            value = spec.get(field)
            if type(value) is not int or not 1 <= value <= 100:
                raise BridgeError("BAD_VALUE", "%s must be an integer from 1 to 100" % field)
            return value

        def pair(value, field):
            if not isinstance(value, (tuple, list)) or len(value) != 2:
                raise BridgeError("BAD_VALUE", "%s is an [x, y] pair" % field)
            return [self.text(v) for v in value]

        cx, cy = pair(spec.get("center", [0, 0]), "center")
        if "d" not in spec and (construction or not key):
            raise BridgeError("BAD_OP", "A point pattern needs an id and no construction flag")
        positions = []
        if circular:
            n = count("count")
            if "pcd" not in spec or self.num(spec["pcd"], "pcd") <= 0:
                raise BridgeError("BAD_VALUE", "Use a positive pitch circle diameter (pcd)")
            pcd = self.text(spec["pcd"])
            start = self.text(spec.get("start", 0), angle=True)
            for i in range(n):
                theta = "((%s) + 360 * %d / %d)" % (start, i, n)
                positions.append(["(%s) + (%s) / 2 * %s%s" % (centre, pcd, fn, theta)
                                  for centre, fn in ((cx, "cos"), (cy, "sin"))])
        else:
            rows, cols = count("rows"), count("columns")
            if rows * cols > 100:
                raise BridgeError("BAD_VALUE", "Use at most 100 positions in one pattern")
            dx, dy = pair(spec.get("pitch"), "pitch")
            if any(n > 1 and self.num(step, "pitch") <= 0
                   for step, n in ((dx, cols), (dy, rows))):
                raise BridgeError("BAD_VALUE", "Use positive spacing along each repeated axis")
            for j in range(rows):
                for i in range(cols):
                    positions.append(["(%s) + (%s) * (%d) / 2" % (centre, step, 2 * k - n + 1)
                                      for centre, step, k, n in
                                      ((cx, dx, i, cols), (cy, dy, j, rows))])
        for index, position in enumerate(positions):
            name = "%s.p%d" % (key, index) if key else None
            if "d" in spec:
                self._circle({}, {"center": position, "d": spec["d"]}, construction, name)
            else:
                self._point({}, position, False, name)

    def _circle(self, ent, c, construction, key) -> None:
        cx, cy = c.get("center", [0, 0])
        if "d" in c:
            dia = c["d"]
        elif "r" in c:
            dia = "2 * (%s)" % self.job.text(c["r"])
        else:
            raise BridgeError("BAD_OP", "a circle needs d or r")
        size = self.num(dia, "circle diameter")
        if size <= 0:
            raise BridgeError("BAD_VALUE", "a circle needs a positive size")
        eid = self.sketch.add_circle((self.num(cx, "circle x"),
                                      self.num(cy, "circle y")),
                                     size / 2.0, construction)
        centre = self.sketch.entities[eid].points[0]
        self.place(centre, cx, cy)
        self.dim("diameter", entities=[eid], value=dia)
        self.name(key, "entity", eid)
        if key:
            self.name("%s.center" % key, "point", centre)

    def _arc(self, ent, a, construction, key) -> None:
        cx, cy = a.get("center", [0, 0])
        if "r" not in a:
            raise BridgeError("BAD_OP", "an arc needs center, r, start and "
                              "end (degrees, anticlockwise)")
        r = a["r"]
        start = math.radians(self.num(a.get("start", 0), "arc start"))
        end = math.radians(self.num(a.get("end", 90), "arc end"))
        eid = self.sketch.add_arc((self.num(cx, "arc x"),
                                   self.num(cy, "arc y")),
                                  self.num(r, "arc radius"), start, end,
                                  construction)
        c, p1, p2 = self.sketch.entities[eid].points
        self.place(c, cx, cy)
        self.dim("radius", entities=[eid], value=r)
        self.name(key, "entity", eid)
        if key:
            self.name("%s.center" % key, "point", c)
            self.name("%s.start" % key, "point", p1)
            self.name("%s.end" % key, "point", p2)
        # where it starts and stops is left to constraints: a sweep pinned
        # by numbers alone would fight the tangent or coincident that is
        # usually what an arc is drawn for
        self.loose += 1

    def _point(self, ent, p, construction, key) -> None:
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise BridgeError("BAD_OP", "a point is just its [x, y]%s" % (
                ", it takes no %s" % ", ".join(sorted(map(str, p)))
                if isinstance(p, dict) else ""), ['{"point": [10, 5]}'])
        x, y = p
        pid = self.sketch.add_point(self.num(x, "point x"),
                                    self.num(y, "point y"))
        self.place(pid, x, y)
        self.name(key, "point", pid)

    def _text(self, ent, t, construction, key) -> None:
        """Text, its first line starting bottom left at ``at``:
        {"text": "IITEG", "at": [x, y], "size": 5, "font": "Arial",
        "bold": false, "italic": false, "angle": 0}.  ``cap_height``
        in place of size is how tall a capital H comes out.  Emboss or engrave
        the sketch to put it on a part; its point is named ``key.at``."""
        if isinstance(t, str):
            t = {"text": t}
        if not isinstance(t, dict) or not str(t.get("text", "")).strip():
            raise BridgeError(
                "BAD_OP", "a text needs its words",
                ['{"text": {"text": "IITEG", "at": [0, 0], "size": 5, '
                 '"font": "Arial"}}'])
        extra = set(t) - {"text", "at", "size", "font", "bold", "italic",
                          "angle", "cap_height"}
        if extra:
            raise BridgeError("BAD_OP", "text: unknown key(s) %s"
                              % ", ".join(sorted(extra)))
        x, y = t.get("at", [0, 0])
        caps = "cap_height" in t
        if caps and "size" in t:
            raise BridgeError("BAD_OP", "a text takes size or cap_height, "
                              "not both")
        size = self.num(t["cap_height"] if caps else t.get("size", 5),
                        "text size")
        if size <= 0:
            raise BridgeError("BAD_VALUE", "a text needs a positive size")
        tid = self.sketch.add_text(
            self.num(x, "text x"), self.num(y, "text y"), str(t["text"]),
            str(t.get("font") or "Arial"), size,
            float(self.num(t.get("angle", 0), "text angle")),
            bool(t.get("bold", False)), bool(t.get("italic", False)), caps)
        pid = self.sketch.texts[tid].point
        self.place(pid, x, y)
        if key:
            self.name("%s.at" % key, "point", pid)

    def _polygon(self, ent, g, construction, key) -> None:
        sides = int(g.get("sides", 6))
        if sides < 3:
            raise BridgeError("BAD_VALUE", "a polygon needs 3 sides or more")
        cx, cy = g.get("center", [0, 0])
        t = self.job.text
        if "across_flats" in g:
            corners = "(%s) / cos(180 / %d)" % (t(g["across_flats"]), sides)
        elif "d" in g:
            corners = g["d"]
        elif "r" in g:
            corners = "2 * (%s)" % t(g["r"])
        else:
            raise BridgeError("BAD_OP", "a polygon needs across_flats, d "
                              "(across corners) or r")
        radius = self.num(corners, "polygon size") / 2.0
        # a flat at the bottom and top, as a nut is drawn
        rotation = math.pi / 2 - math.pi / sides if sides % 2 == 0 \
            else -math.pi / 2
        rotation = math.radians(self.num(g.get("rotation", 0), "rotation")) \
            + rotation
        ids = self.sketch.add_polygon((self.num(cx, "x"), self.num(cy, "y")),
                                      radius, sides, rotation, construction)
        ring = max(self.sketch.entities)
        centre = self.sketch.entities[ring].points[0]
        self.place(centre, cx, cy)
        self.dim("diameter", entities=[ring], value=corners)
        level = None
        for eid in ids:
            a, b = (self.sketch.points[p] for p in
                    self.sketch.entities[eid].points)
            if abs(a.y - b.y) < 1e-9:
                level = ("horizontal", eid)
                break
            if abs(a.x - b.x) < 1e-9:
                level = ("vertical", eid)
        if level and not g.get("rotation"):
            self.sketch.add_constraint(level[0], entities=[level[1]])
        else:
            self.dim("angle", entities=[ids[0]],
                     value=math.degrees(math.atan2(
                         *reversed(self._direction(ids[0])))) % 360.0)
        self.name(key, "entity", ring)
        if key:
            self.name("%s.center" % key, "point", centre)
            for i, eid in enumerate(ids):
                self.name("%s.s%d" % (key, i), "entity", eid)
                self.name("%s.p%d" % (key, i), "point",
                          self.sketch.entities[eid].points[0])

    def _direction(self, eid):
        a, b = (self.sketch.points[p] for p in self.sketch.entities[eid].points)
        return (b.x - a.x, b.y - a.y)

    # -- composite shapes (0.6.0) -----------------------------------------

    def _xy(self, g, what="center"):
        cx, cy = g.get(what, [0, 0])
        return cx, cy, self.num(cx, "x"), self.num(cy, "y")

    def _centre_point(self, ids, cx, cy, ux, uy, key):
        """A point at a composite's middle, placed, and named key.center."""
        pid = self.sketch.add_point(ux, uy)
        self.place(pid, cx, cy)
        if key:
            self.name("%s.center" % key, "point", pid)
        return pid

    def _slot(self, ent, g, construction, key) -> None:
        """{"center", "length" (centre to centre), "width", "angle"}"""
        cx, cy, ux, uy = self._xy(g)
        length = self.num(g.get("length", 20), "slot length")
        width = self.num(g.get("width", 6), "slot width")
        angle = math.radians(self.num(g.get("angle", 0), "slot angle"))
        dx, dy = math.cos(angle) * length / 2, math.sin(angle) * length / 2
        ids = self.sketch.add_slot((ux - dx, uy - dy), (ux + dx, uy + dy),
                                   width)
        if not ids:
            raise BridgeError("BAD_VALUE", "a slot needs a length")
        middle = self.sketch.slot_middle(ids)
        if middle is not None:
            self.place(middle, cx, cy)
        arcs = ids[2:4]
        self.dim("radius", entities=[arcs[0]],
                 value="(%s) / 2" % self.job.text(g.get("width", 6)))
        centres = [self.sketch.entities[a].points[0] for a in arcs]
        self.dim("distance", points=centres, value=g.get("length", 20))
        if not g.get("angle"):
            self.sketch.add_constraint("horizontal", entities=[ids[0]])
        elif g.get("drive", True):
            self.dim("angle", entities=[ids[4]], value=g["angle"])
        if key:
            self.name(key, "entity", ids[0])
            if middle is not None:
                self.name("%s.center" % key, "point", middle)

    def _arc_slot(self, ent, g, construction, key) -> None:
        """{"center", "r" (to the slot's middle), "start", "end" (deg),
        "width"}"""
        cx, cy, ux, uy = self._xy(g)
        radius, width = g.get("r", 20), g.get("width", 6)
        r, w = self.num(radius, "arc slot radius"), self.num(width, "arc slot width")
        angles = [g.get("start", 0), g.get("end", 90)]
        angles.sort(key=lambda t: self.num(t, "angle"))
        start, end = [math.radians(self.num(t, "angle")) for t in angles]
        driven = g.get("drive", True)
        if not 0 < w < 2 * r or not 0 < end - start < math.tau:
            raise BridgeError("BAD_VALUE", "Use 0 < width < diameter and a sweep under 360 degrees")
        if driven and not construction:
            label = str(key or "arc_slot %d" % (len(self.slot_caps) // 2 + 1))
            for theta in (start, end):
                cap = (ux + r * math.cos(theta), uy + r * math.sin(theta))
                for other, centre_xy, half in self.slot_caps:
                    gap = math.dist(cap, centre_xy) - w / 2 - half
                    if gap <= 1e-6:
                        raise BridgeError("BAD_VALUE", "%s and %s caps have %.6g mm clearance"
                                          % (other, label, gap),
                                          ["Increase spacing or decrease width."])
                self.slot_caps.append((label, cap, w / 2))
        ids = self.sketch.add_arc_slot((ux, uy), r, start, end, w)
        outer, inner, first, last = [self.sketch.entities[i] for i in ids]
        centre = outer.points[0]
        self.place(centre, cx, cy)
        if driven:
            self.place(inner.points[0], cx, cy)
            # Locate the cap centres and both rail ends by polar dimensions.
            # Arc radii follow from the sketch's native endpoint equations.
            mid = self.job.text(radius)
            half = "(%s) / 2" % self.job.text(width)
            for i, cap in enumerate((first, last)):
                theta = self.job.text(angles[i])
                for pid, dist in ((cap.points[0], mid),
                                  (outer.points[i+1], "(%s) + %s" % (mid, half)),
                                  (inner.points[i+1], "(%s) - %s" % (mid, half))):
                    self.place(pid, "(%s) + (%s) * cos(%s)" % (cx, dist, theta),
                               "(%s) + (%s) * sin(%s)" % (cy, dist, theta))
        if construction:
            for eid in ids:
                self.sketch.entities[eid].construction = True
        if key:
            self.name(key, "entity", ids[0])
            self.name("%s.center" % key, "point", centre)

    def _sector(self, ent, g, construction, key) -> None:
        """A ring sector: {"center", "r1" (inner, 0 for a pie slice),
        "r2" (outer), "start", "end" (deg, anticlockwise)}"""
        cx, cy, ux, uy = self._xy(g)
        r1 = self.num(g.get("r1", 0), "inner radius")
        r2 = self.num(g.get("r2", 20), "outer radius")
        a0 = math.radians(self.num(g.get("start", 0), "start"))
        a1 = math.radians(self.num(g.get("end", 90), "end"))
        if r2 <= r1 or a1 <= a0:
            raise BridgeError("BAD_VALUE", "a sector needs r2 > r1 and "
                              "end > start")
        sk = self.sketch
        outer = sk.add_arc((ux, uy), r2, a0, a1, construction)
        c_out, o0, o1 = sk.entities[outer].points
        if r1 > 1e-9:
            inner = sk.add_arc((ux, uy), r1, a0, a1, construction)
            c_in, i0, i1 = sk.entities[inner].points
            sk.add_constraint("coincident", points=[c_in, c_out])
            first = sk.add_line_ids(i0, o0, construction)
            second = sk.add_line_ids(i1, o1, construction)
            self.dim("radius", entities=[inner], value=g.get("r1", 0))
        else:
            first = sk.add_line_ids(c_out, o0, construction)
            second = sk.add_line_ids(c_out, o1, construction)
        self.place(c_out, cx, cy)
        self.dim("radius", entities=[outer], value=g.get("r2", 20))
        if r1 > 1e-9:
            # the sides held radial: each runs through the centre
            sk.add_constraint("point_on", points=[c_out], entities=[first])
            sk.add_constraint("point_on", points=[c_out], entities=[second])
        self.dim("angle", entities=[first], value=g.get("start", 0))
        self.dim("angle", entities=[second], value=g.get("end", 90))
        if key:
            self.name(key, "entity", outer)
            self.name("%s.center" % key, "point", c_out)
            self.name("%s.start_side" % key, "entity", first)
            self.name("%s.end_side" % key, "entity", second)

    def _rounded_rect(self, ent, g, construction, key) -> None:
        """{"center", "size": [w, h], "r"}: a rectangle with round
        corners, sides tangent to the corners."""
        cx, cy, ux, uy = self._xy(g)
        w, h = (self.num(v, "size") for v in g.get("size", [40, 20]))
        r = self.num(g.get("r", 3), "corner radius")
        if r <= 0 or 2 * r >= min(w, h):
            raise BridgeError("BAD_VALUE", "the corner radius must be above "
                              "0 and under half the shorter side")
        sk = self.sketch
        hw, hh = w / 2.0, h / 2.0
        corners = [((ux + hw - r, uy + hh - r), 0.0),
                   ((ux - hw + r, uy + hh - r), math.pi / 2),
                   ((ux - hw + r, uy - hh + r), math.pi),
                   ((ux + hw - r, uy - hh + r), 1.5 * math.pi)]
        arcs = [sk.add_arc(c, r, a, a + math.pi / 2, construction)
                for c, a in corners]
        sides = []
        for i in range(4):
            here = sk.entities[arcs[i]].points[2]
            there = sk.entities[arcs[(i + 1) % 4]].points[1]
            side = sk.add_line_ids(here, there, construction)
            sides.append(side)
            sk.add_constraint("tangent", entities=[arcs[i], side])
            sk.add_constraint("tangent", entities=[arcs[(i + 1) % 4], side])
        for a, b in zip(arcs, arcs[1:]):
            sk.add_constraint("equal", entities=[a, b])
        sk.add_constraint("horizontal", entities=[sides[0]])
        sk.add_constraint("vertical", entities=[sides[1]])
        sk.add_constraint("horizontal", entities=[sides[2]])
        sk.add_constraint("vertical", entities=[sides[3]])
        self.dim("radius", entities=[arcs[0]], value=g.get("r", 3))
        self.dim("distance_pl", points=[sk.entities[arcs[3]].points[0]],
                 entities=[sides[0]], value="(%s) - (%s)" % (
                     self.job.text(g.get("size", [40, 20])[1]),
                     self.job.text(g.get("r", 3))))
        self.dim("distance_pl", points=[sk.entities[arcs[0]].points[0]],
                 entities=[sides[1]], value="(%s) - (%s)" % (
                     self.job.text(g.get("size", [40, 20])[0]),
                     self.job.text(g.get("r", 3))))
        middle = sk.add_point(ux, uy)
        diagonal = sk.add_line_ids(sk.entities[arcs[0]].points[0],
                                   sk.entities[arcs[2]].points[0], True)
        sk.add_constraint("midpoint", points=[middle], entities=[diagonal])
        self.place(middle, cx, cy)
        if key:
            self.name(key, "entity", sides[0])
            self.name("%s.center" % key, "point", middle)
            for side, eid in zip(("top", "left", "bottom", "right"), sides):
                self.name("%s.%s" % (key, side), "entity", eid)

    def _keyhole(self, ent, g, construction, key) -> None:
        """{"center" (of the big hole), "d" (big hole), "width" (slot),
        "length" (centre to the slot's round end), "angle" (deg, the way
        the slot runs; 90 is up)}: hang a screw head through, slide."""
        cx, cy, ux, uy = self._xy(g)
        big = self.num(g.get("d", 10), "keyhole d") / 2.0
        half = self.num(g.get("width", 5), "keyhole width") / 2.0
        length = self.num(g.get("length", 12), "keyhole length")
        angle = math.radians(self.num(g.get("angle", 90), "keyhole angle"))
        if half >= big or length <= 0:
            raise BridgeError("BAD_VALUE", "a keyhole's slot must be "
                              "narrower than its hole, and long enough")
        sk = self.sketch
        gap = math.asin(half / big)
        ex, ey = ux + math.cos(angle) * length, uy + math.sin(angle) * length
        hole = sk.add_arc((ux, uy), big, angle + gap,
                          angle - gap + 2 * math.pi, construction)
        hc, h0, h1 = sk.entities[hole].points
        end = sk.add_arc((ex, ey), half, angle - math.pi / 2,
                         angle + math.pi / 2, construction)
        ec, e0, e1 = sk.entities[end].points
        left = sk.add_line_ids(h0, e1, construction)
        right = sk.add_line_ids(e0, h1, construction)
        for side in (left, right):
            sk.add_constraint("tangent", entities=[end, side])
        # the side that runs out from the hole to the end gives the angle
        self.dim("angle", entities=[left], value=g.get("angle", 90))
        self.place(hc, cx, cy)
        self.dim("radius", entities=[hole],
                 value="(%s) / 2" % self.job.text(g.get("d", 10)))
        self.dim("radius", entities=[end],
                 value="(%s) / 2" % self.job.text(g.get("width", 5)))
        self.dim("distance", points=[hc, ec], value=g.get("length", 12))
        if key:
            self.name(key, "entity", hole)
            self.name("%s.center" % key, "point", hc)
            self.name("%s.end" % key, "point", ec)

    def _fill(self, ent, g, construction, key) -> None:
        """Points (or holes, with "d") filling a box or a closed outline at
        a pitch, at least "margin" from its edge: {"inside": [x0, y0, x1,
        y1] or "outline": [[x, y], ...], "pitch", "margin", "hex": false,
        "d"}. Named key.0, key.1 ... for the hole op."""
        pitch = self.num(g.get("pitch", 10), "fill pitch")
        margin = self.num(g.get("margin", 0), "fill margin")
        if pitch <= 0:
            raise BridgeError("BAD_VALUE", "fill needs a positive pitch")
        if "outline" in g:
            poly = [(self.num(p[0], "x"), self.num(p[1], "y"))
                    for p in g["outline"]]
        else:
            x0, y0, x1, y1 = (self.num(v, "inside")
                              for v in g.get("inside", [0, 0, 50, 50]))
            poly = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        xs, ys = [p[0] for p in poly], [p[1] for p in poly]

        def inside(x, y):
            hit = False
            for i in range(len(poly)):
                (ax, ay), (bx, by) = poly[i], poly[(i + 1) % len(poly)]
                if (ay > y) != (by > y) and x < ax + (y - ay) * (
                        bx - ax) / (by - ay):
                    hit = not hit
            if not hit:
                return False
            for i in range(len(poly)):
                (ax, ay), (bx, by) = poly[i], poly[(i + 1) % len(poly)]
                dx, dy = bx - ax, by - ay
                t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy)
                                 / ((dx * dx + dy * dy) or 1.0)))
                if math.hypot(x - ax - t * dx, y - ay - t * dy) < margin:
                    return False
            return True

        hexed = bool(g.get("hex"))
        row_step = pitch * (math.sqrt(3) / 2 if hexed else 1.0)
        made, row = 0, 0
        y = min(ys)
        while y <= max(ys) + 1e-9:
            shift = pitch / 2 if hexed and row % 2 else 0.0
            x = min(xs) + shift
            while x <= max(xs) + 1e-9:
                if inside(x, y):
                    if "d" in g:
                        eid = self.sketch.add_circle(
                            (x, y), self.num(g["d"], "d") / 2.0,
                            construction)
                        pid = self.sketch.entities[eid].points[0]
                    else:
                        pid = self.sketch.add_point(x, y)
                    self.place(pid, x, y)
                    if key:
                        self.name("%s.%d" % (key, made), "point", pid)
                    made += 1
                x += pitch
            y += row_step
            row += 1
        if not made:
            raise BridgeError("BAD_VALUE", "nothing fits: the pitch or the "
                              "margin is too big for the region")
        self.job.notes.append("fill %s: %d %s" % (
            key or "", made, "holes" if "d" in g else "points"))

    def _curve(self, ent, g, construction, key) -> None:
        """A curve from equations in t: {"x": "40 * cos(t)", "y":
        "20 * sin(2 * t)", "t": [0, 360], "n": 48}; a spline through
        n points of it (a cam, an involute, an airfoil). Trigonometry is
        in degrees, as in every InventCraft expression; pi is there for
        the rest. Ending where it began, it is closed."""
        from ..core.params import evaluate
        t0, t1 = (self.num(v, "t") for v in g.get("t", [0, 1]))
        n = max(4, int(g.get("n", 48)))
        scope = {}
        try:
            scope.update(self.job.doc.params.scope())
        except Exception:
            pass
        pts = []
        for i in range(n):
            t = t0 + (t1 - t0) * i / (n - 1)
            scope["t"] = t
            try:
                pts.append((float(evaluate(str(g["x"]), scope)),
                            float(evaluate(str(g["y"]), scope))))
            except Exception as exc:
                raise BridgeError("BAD_EXPRESSION", "curve at t=%g: %s"
                                  % (t, exc))
        closed = math.hypot(pts[0][0] - pts[-1][0],
                            pts[0][1] - pts[-1][1]) < 1e-6
        self._spline({"closed": closed},
                     [[round(x, 6), round(y, 6)] for x, y in pts],
                     construction, key)

    def _svg(self, ent, g, construction, key) -> None:
        """An SVG's outlines into the sketch: {"file": absolute path, "at":
        [x, y]}; paths, rects, circles, ellipses and polygons in
        millimetres from the file's units, Y up, circular arcs true and
        curves as splines, ends joined. Text must be paths."""
        self._dxf(ent, g, construction, key)

    def _dxf(self, ent, g, construction, key) -> None:
        """A DXF's geometry into the sketch: {"file": absolute path, "at":
        [x, y]}; lines, arcs, circles, polylines and splines as drawn, in
        millimetres from the file's units, ends joined so an outline
        closes (a laser profile, a gasket, a panel cut-out)."""
        import os
        from ..core import dxfprofile
        path = str(g.get("file", ""))
        if not os.path.isabs(path) or not os.path.isfile(path):
            raise BridgeError("NOT_FOUND", "dxf needs an absolute path to "
                              "a file that is there, not %r" % path)
        if path.lower().endswith(".svg"):
            from ..core import svgprofile
            try:
                drawing = svgprofile.read(path)
            except Exception as exc:  # noqa: BLE001
                raise BridgeError("BAD_FILE", "%s is not an SVG that reads: "
                                  "%s" % (os.path.basename(path), exc))
        else:
            drawing = dxfprofile.read(path)
        if not drawing.count:
            raise BridgeError("BAD_FILE", "%s has no lines, arcs or circles "
                              "in it" % os.path.basename(path))
        at = g.get("at", [0, 0])
        ids = dxfprofile.into_sketch(
            self.sketch, drawing,
            (self.num(at[0], "x"), self.num(at[1], "y")), construction)
        self.job.notes.append("dxf %s: %d shape(s) from %s, %g mm a unit"
                              % (key or "", drawing.count,
                                 os.path.basename(path), drawing.scale))
        if key and ids:
            self.name(key, "entity", ids[0])

    def _spiral(self, ent, g, construction, key) -> None:
        """An Archimedean spiral: {"center", "r0", "r1", "turns", "n"}."""
        cx, cy, ux, uy = self._xy(g)
        r0 = self.num(g.get("r0", 2), "r0")
        r1 = self.num(g.get("r1", 20), "r1")
        turns = self.num(g.get("turns", 3), "turns")
        n = max(8, int(g.get("n", int(24 * max(1.0, turns)))))
        pts = []
        for i in range(n):
            f = i / (n - 1)
            a = 2 * math.pi * turns * f
            r = r0 + (r1 - r0) * f
            pts.append((ux + r * math.cos(a), uy + r * math.sin(a)))
        self._spline({"closed": False},
                     [[round(x, 6), round(y, 6)] for x, y in pts],
                     construction, key)

    def _line(self, ent, pts, construction, key) -> None:
        self._chain(ent, list(pts), False, construction, key, "line")

    def _polyline(self, ent, pts, construction, key) -> None:
        self._chain(ent, list(pts), bool(ent.get("closed", True)),
                    construction, key, "polyline")

    def _chain(self, ent, raw, closed, construction, key, shape) -> None:
        if len(raw) < 2:
            raise BridgeError("BAD_OP", "a %s needs two points or more"
                              % shape)
        pts = [tuple(self.num(v, shape) for v in p) for p in raw]
        if closed and pts[0] != pts[-1]:
            pts.append(pts[0])
            raw = raw + [raw[0]]
        # a point the same as the one before it makes no line, and a line of
        # no length would leave the profile open. The others keep the
        # numbers they were given; p2 of a doubled point is p1
        every = list(range(len(pts)))
        kept = [0]
        for i in every[1:]:
            if math.dist(pts[i], pts[kept[-1]]) > 1e-6:
                kept.append(i)
        number = {i: k for k, i in enumerate(kept)}
        for i in every:
            number.setdefault(i, number.get(i - 1, 0))
        if len(kept) < 2:
            raise BridgeError("BAD_VALUE", "every point of this %s is the "
                              "same point" % shape)
        pts, raw = [pts[i] for i in kept], [raw[i] for i in kept]
        ids = [self.sketch.add_line(p, q, construction)
               for p, q in zip(pts, pts[1:])]
        dimension = ent.get("dimension")
        if dimension is None:
            # expressions in the coordinates mean the agent wants them to
            # drive the shape; plain numbers are left to constraints
            dimension = any(isinstance(v, str) for p in raw for v in p)
        points = [self.sketch.entities[ids[0]].points[0]] + [
            self.sketch.entities[e].points[1] for e in ids]
        if dimension:
            for pid, (x, y) in zip(points, raw):
                self.place(pid, x, y)
        elif ent.get("auto_constrain", self.job_auto):
            self.sketch.auto_constrain_new(ids, angle_tol_deg=1e-6)
            self.loose += 1
        else:
            self.loose += 1
        if key:
            if shape == "line":
                self.name(key, "entity", ids[0])
                self.name("%s.start" % key, "point", points[0])
                self.name("%s.end" % key, "point", points[1])
            else:
                for i, eid in zip(kept[1:], ids):
                    self.name("%s.s%d" % (key, i - 1), "entity", eid)
                for i in every[:-1] if closed else every:
                    self.name("%s.p%d" % (key, i), "point",
                              points[number[i]])

    def _spline(self, ent, raw, construction, key) -> None:
        if not isinstance(raw, (list, tuple)) or not all(
                isinstance(p, (list, tuple)) and len(p) == 2 for p in raw):
            raise BridgeError(
                "BAD_OP", "a spline is a list of [x, y] points",
                ['{"spline": [[0, 0], [10, 5], [20, 0]], "closed": "line"}'])
        raw = list(raw)
        closed = ent.get("closed", False)
        if closed not in (False, True, "line"):
            raise BridgeError(
                "BAD_OP", "a spline's closed is true (smooth all round), "
                '"line" (shut by a straight line) or false, not %r' % closed)
        pts = [tuple(self.num(v, "spline") for v in p) for p in raw]
        if closed and len(pts) > 1 and math.dist(pts[0], pts[-1]) < 1e-6:
            pts.pop()
            raw.pop()
        if len(pts) < (3 if closed else 2):
            raise BridgeError("BAD_OP", "a spline needs two points or more, "
                              "three if it is closed")
        for i, (p, q) in enumerate(zip(pts, pts[1:])):
            if math.dist(p, q) < 1e-6:
                raise BridgeError("BAD_VALUE", "spline points %d and %d are "
                                  "the same point" % (i, i + 1))
        eid = self.sketch.add_spline(pts, construction, closed is True)
        points = list(self.sketch.entities[eid].points[:len(pts)])
        line = None
        if closed == "line":
            line = self.sketch.add_line(pts[-1], pts[0], construction)
            own = self.sketch.entities[line].points
            self.sketch.entities[line].points = [points[-1], points[0]]
            for pid in own:
                if pid not in points:
                    self.sketch.points.pop(pid, None)
        dimension = ent.get("dimension")
        if dimension is None:
            dimension = any(isinstance(v, str) for p in raw for v in p)
        if dimension:
            for pid, (x, y) in zip(points, raw):
                self.place(pid, x, y)
        else:
            self.loose += 1
        self.name(key, "entity", eid)
        if key:
            if line is not None:
                self.name("%s.chord" % key, "entity", line)
            for i, pid in enumerate(points):
                self.name("%s.p%d" % (key, i), "point", pid)

    def _ellipse(self, ent, e, construction, key) -> None:
        if not isinstance(e, dict) or "rx" not in e or "ry" not in e:
            raise BridgeError(
                "BAD_OP", "an ellipse needs rx and ry, its two half sizes",
                ['{"ellipse": {"center": [0, 0], "rx": 40, "ry": 25, '
                 '"rotation": 0}}'])
        extra = set(e) - {"center", "rx", "ry", "rotation"}
        if extra:
            raise BridgeError("BAD_OP", "ellipse: unknown key(s) %s"
                              % ", ".join(sorted(extra)))
        cx, cy = e.get("center", [0, 0])
        turn = e.get("rotation", 0)
        t = self.job.text
        rx, ry = self.num(e["rx"], "ellipse rx"), self.num(e["ry"],
                                                           "ellipse ry")
        if rx <= 0 or ry <= 0:
            raise BridgeError("BAD_VALUE", "an ellipse needs positive sizes")
        x, y = self.num(cx, "ellipse x"), self.num(cy, "ellipse y")
        angle = math.radians(self.num(turn, "ellipse rotation"))
        eid = self.sketch.add_ellipse(
            (x, y), (x + rx * math.cos(angle), y + rx * math.sin(angle)),
            ry, construction)
        centre, end = self.sketch.entities[eid].points
        self.place(centre, cx, cy)
        if isinstance(turn, str) or turn:
            ex = "(%s) + (%s) * cos(%s)" % (t(cx), t(e["rx"]), t(turn))
            ey = "(%s) + (%s) * sin(%s)" % (t(cy), t(e["rx"]), t(turn))
        else:
            ex = "(%s) + (%s)" % (t(cx), t(e["rx"]))
            ey = cy
        self.place(end, ex, ey)
        self.dim("radius", entities=[eid], value=e["ry"])
        self.name(key, "entity", eid)
        if key:
            self.name("%s.center" % key, "point", centre)
            self.name("%s.major" % key, "point", end)

    job_auto = True

    # constraints -----------------------------------------------------------

    def ref(self, name: Any) -> Tuple[str, int]:
        key = str(name)
        if key in self.names:
            return self.names[key]
        raise BridgeError(
            "BAD_REF", "the sketch has nothing named %r" % key,
            ["Names here: %s" % ", ".join(sorted(self.names))])

    def constraint(self, item: Dict[str, Any], n: int,
                   need_value: bool = False) -> int:
        if not isinstance(item, dict):
            raise BridgeError("BAD_OP", "constraint %d is not an object" % n)
        item = dict(item)
        kind = item.pop("kind", None)
        refs = item.pop("refs", None)
        if kind is None:
            named = [k for k in item if k in KINDS]
            if len(named) != 1:
                raise BridgeError(
                    "BAD_OP", "constraint %d: say which kind, e.g. "
                    '{"perpendicular": ["l1", "l2"]}' % n,
                    ["Kinds: %s" % ", ".join(KINDS)])
            kind = named[0]
            refs = item.pop(kind)
        if kind not in KINDS:
            raise BridgeError("BAD_OP", "unknown constraint %r" % kind,
                              ["Kinds: %s" % ", ".join(KINDS)])
        refs = [refs] if isinstance(refs, str) else list(refs or [])
        value = item.pop("value", None)
        comment = item.pop("comment", "")
        flip = bool(item.pop("flip", False))
        if item:
            raise BridgeError("BAD_OP", "constraint %d: unknown key(s) %s"
                              % (n, ", ".join(sorted(item))))
        is_dim = kind in DIMENSIONS
        if is_dim and value is None:
            raise BridgeError("BAD_OP", "the %s dimension needs a value"
                              % kind)
        if need_value and not is_dim:
            raise BridgeError("BAD_OP", "%s is a constraint, not a "
                              "dimension; put it in constraints" % kind)
        if not is_dim and value is not None:
            raise BridgeError("BAD_OP", "%s takes no value" % kind)
        # a point to a revolve's axis, dimensioned as the diameter it turns
        about = kind == "diameter_about"
        if about:
            kind = "distance_pl"
            # the axis and the point, in either order
            if len(refs) == 2 and self.ref(refs[0])[0] != "point":
                refs = [refs[1], refs[0]]
        resolved = [self.ref(r) for r in refs]
        points, entities = self._fit(kind, resolved, refs)
        if kind == "length":
            kind = "distance"
        if kind in ("distance_x", "distance_y", "distance_pl"):
            points = self._oriented(kind, points, self.num(value, kind))
        if is_dim:
            cid = self.dim(kind, points, entities, value, comment)
            self.new_dims.append(cid)
        else:
            cid = self.sketch.add_constraint(kind, points=points,
                                             entities=entities)
        if flip:
            self.sketch.constraints[cid].flip = True
        if about:
            self.sketch.constraints[cid].linear_diameter = True
        return cid

    def _oriented(self, kind, points, value: float) -> List[int]:
        """The solver reads these dimensions signed, the way they point; a
        value is a size, so the points are put in the order that makes it
        come out positive where they are drawn, rather than the shape
        being flipped to fit."""
        pts = self.sketch.points
        if kind == "distance_pl":
            p, a, b = (pts[i] for i in points)
            dx, dy = b.x - a.x, b.y - a.y
            signed = (p.x - a.x) * dy - (p.y - a.y) * dx
            if signed * value < 0:
                return [points[0], points[2], points[1]]
            return points
        a, b = pts[points[0]], pts[points[1]]
        measured = (b.x - a.x) if kind == "distance_x" else (b.y - a.y)
        if measured * value < 0:
            return [points[1], points[0]]
        return points

    def _fit(self, kind, resolved, refs):
        """Points and entities in the order the solver reads them."""
        def kinds():
            return "".join("p" if k == "point" else "e" for k, _ in resolved)

        def line(oid):
            ent = self.sketch.entities.get(oid)
            return ent is not None and ent.kind == "line"

        sig = SIGNATURES.get(kind)
        if sig is not None:
            if len(resolved) != len(sig):
                raise BridgeError("BAD_OP", "%s takes %d reference(s), not %d"
                                  % (kind, len(sig), len(resolved)))
            points, entities = [], []
            for (k, oid), want, label in zip(resolved, sig, refs):
                if want == "p":
                    if k != "point":
                        raise BridgeError("BAD_REF", "%s: %r is not a point"
                                          % (kind, label))
                    points.append(oid)
                else:
                    if k != "entity" or (want == "l" and not line(oid)):
                        raise BridgeError(
                            "BAD_REF", "%s: %r is not a %s" % (
                                kind, label,
                                "line" if want == "l" else "curve or line"))
                    entities.append(oid)
            return points, entities
        shape = kinds()
        if kind in ("horizontal", "vertical"):
            if shape == "e" and line(resolved[0][1]):
                return [], [resolved[0][1]]
            if shape == "pp":
                return [r[1] for r in resolved], []
        elif kind in ("distance", "length"):
            if shape == "pp":
                return [r[1] for r in resolved], []
            if shape == "e" and line(resolved[0][1]):
                return list(self.sketch.entities[resolved[0][1]].points), []
        elif kind == "distance_pl":
            if shape == "pe" and line(resolved[1][1]):
                a, b = self.sketch.entities[resolved[1][1]].points
                return [resolved[0][1], a, b], []
        elif kind == "angle":
            if shape in ("e", "ee") and all(line(o) for _k, o in resolved):
                return [], [o for _k, o in resolved]
        elif kind in ("fix", "ground"):
            return ([o for k, o in resolved if k == "point"],
                    [o for k, o in resolved if k == "entity"])
        raise BridgeError(
            "BAD_REF", "%s cannot take %s" % (kind, ", ".join(map(str, refs))),
            [USAGE.get(kind, "See the build tool's description.")])


USAGE = {
    "horizontal": "horizontal takes a line, or two points.",
    "vertical": "vertical takes a line, or two points.",
    "distance": "distance takes two points, or a line (its length).",
    "length": "length takes a line.",
    "distance_pl": "distance_pl takes a point and a line.",
    "angle": "angle takes one line (from horizontal) or two lines.",
}


# ---------------------------------------------------------------- status


def describe(sketch: Sketch, names: Dict[str, Tuple[str, int]]
             ) -> Dict[str, Any]:
    """What the solver says about a sketch, in the sketch's own names."""
    point_name = {oid: k for k, (kind, oid) in names.items()
                  if kind == "point"}
    entity_name = {oid: k for k, (kind, oid) in names.items()
                   if kind == "entity"}

    def ename(eid):
        return entity_name.get(eid, "#e%d" % eid)

    def pname(pid):
        return point_name.get(pid, "#p%d" % pid)

    loose = []
    for eid in sorted(sketch.entities):
        ent = sketch.entities[eid]
        if sketch.entity_constrained(eid):
            continue
        item = {"entity": ename(eid), "kind": ent.kind}
        free = [pname(p) for p in ent.points if p in sketch.free_points]
        if free:
            item["free_points"] = free
        if eid in sketch.free_radii:
            item["free_size"] = True
        if eid in sketch.free_turn:
            item["can_turn"] = True
        if ent.construction:
            item["construction"] = True
        loose.append(item)
    conflicts = []
    for cid in sketch.conflicting:
        c = sketch.constraints.get(cid)
        if c is None:
            continue
        conflicts.append(constraint_text(c, pname, ename))
    dims = []
    for cid in sorted(sketch.constraints):
        c = sketch.constraints[cid]
        if not c.is_dimension:
            continue
        item = {"name": c.name, "kind": c.kind,
                "on": [pname(p) for p in c.points]
                + [ename(e) for e in c.entities],
                "value": round(c.value, 6)}
        if c.expression:
            item["expression"] = c.expression
        if not c.driving:
            item["driven"] = True
        if c.comment:
            item["comment"] = c.comment
        dims.append(item)
    return {"dof": sketch.dof, "status": sketch.solve_message,
            "fully_constrained": sketch.dof == 0 and not sketch.conflicting,
            "entities": len(sketch.entities),
            "constraints": sum(1 for c in sketch.constraints.values()
                               if not c.is_dimension),
            "underconstrained": loose, "conflicts": conflicts,
            "dimensions": dims,
            "names": sorted(k for k in names if k != "origin")}


def constraint_text(c, pname, ename) -> str:
    on = [pname(p) for p in c.points] + [ename(e) for e in c.entities]
    head = "%s %s" % (c.kind, ", ".join(on))
    if c.is_dimension:
        head += " = %s" % (c.expression or round(c.value, 6))
    return head
