"""G-code for the workshop's table, and a look at it before it runs.

* ``PROCESSES``: how each way of cutting is set: the plasma at a few
  plate thicknesses, the 2 kW spindle with the light passes the belt
  gantry wants, the drag knife.  Each says its kerf (the width it takes
  out, which the toolpath is offset by half of), its feeds, and for the
  torch its pierce height, pierce delay and cut height.  Your own go in
  the settings folder as ``processes.json``, and replace a built-in one
  of the same name. Set "arcs": true in a process, or tick it in Sheet
  and Tool, only for controllers accepting G17 G2/G3 with incremental
  I/J. Omitted means lines only.
* ``plasma(report, process)``: a CAM sheet's compensated cuts as G-code
  for MyPlasm: millimetres, absolute, each cut a rapid to its start, the
  torch lit (M3), a pause to pierce, the cut, the torch out (M5).  The
  toolpath is already compensated, so MyPlasm's own kerf offset is off.
* ``milling(report, process, thickness)``: the same cuts with the spindle,
  taken down a light pass at a time, the way a belt driven gantry can
  stand; the last pass just through the sheet.
* ``simulate(text)``: reads G-code back, any of it, into moves; how long
  it cuts and travels, how many pierces, how long it takes at its feeds,
  where it goes; and what looks wrong (a cut with the torch out, a move
  off the table, a plunge too fast).
"""
from __future__ import annotations

import json
import math
import os
import re
from dataclasses import asdict, dataclass, field, replace
from typing import List, Optional, Tuple

PLASMA = "plasma"
SPINDLE = "spindle"
KNIFE = "knife"
WATERJET = "waterjet"
KINDS = (PLASMA, SPINDLE, KNIFE, WATERJET)


@dataclass
class Process:
    name: str
    kind: str = PLASMA
    kerf: float = 1.5               # mm the cut takes out
    feed: float = 2000.0            # mm/min cutting
    plunge_feed: float = 300.0      # mm/min down into the work
    pierce_height: float = 3.8      # torch, mm over the plate
    pierce_delay: float = 0.5       # s
    cut_height: float = 1.5         # torch, mm over the plate
    safe_z: float = 10.0            # mm, the height it travels at
    step_down: float = 0.0          # spindle: mm a pass; 0 all at once
    spindle_rpm: float = 0.0
    max_thickness: float = 0.0      # the thickest it is meant for; 0 any
    notes: str = ""
    arcs: bool = False              # true XY circles as G2/G3 with incremental I,J

    def describe(self) -> str:
        if self.kind in (PLASMA, WATERJET):
            label = "Waterjet" if self.kind == WATERJET else "Plasma"
            return (label + ", kerf %g mm, %g mm/min, pierce %g s at %g mm, "
                    "cut at %g mm" % (self.kerf, self.feed, self.pierce_delay,
                                      self.pierce_height, self.cut_height))
        if self.kind == SPINDLE:
            return ("Spindle, %g mm cutter, %g mm/min, %g mm a pass, "
                    "%g rpm" % (self.kerf, self.feed, self.step_down,
                                self.spindle_rpm))
        return "Drag knife, %g mm/min" % self.feed


BUILT_IN = [
    Process("Plasma, 1 to 3 mm steel", PLASMA, kerf=1.2, feed=3500.0,
            pierce_delay=0.2, pierce_height=3.2, cut_height=1.5,
            max_thickness=3.0),
    Process("Plasma, 4 to 6 mm steel", PLASMA, kerf=1.5, feed=1800.0,
            pierce_delay=0.6, pierce_height=3.8, cut_height=1.5,
            max_thickness=6.0),
    Process("Plasma, 8 to 12 mm steel", PLASMA, kerf=2.0, feed=900.0,
            pierce_delay=1.2, pierce_height=4.5, cut_height=2.0,
            max_thickness=12.0),
    # the belt driven gantry: slow, shallow, a small cutter
    Process("Spindle, 6 mm cutter, light passes", SPINDLE, kerf=6.0,
            feed=600.0, plunge_feed=150.0, safe_z=5.0, step_down=0.5,
            spindle_rpm=18000.0,
            notes="The belts are not built for cutting loads: plastics, "
                  "wood and aluminium only, half a millimetre a pass"),
    Process("Spindle, 3 mm cutter, light passes", SPINDLE, kerf=3.0,
            feed=500.0, plunge_feed=120.0, safe_z=5.0, step_down=0.3,
            spindle_rpm=20000.0),
    Process("Waterjet, generic example", WATERJET, kerf=1.0, feed=500.0,
            pierce_height=3.0, pierce_delay=1.0, cut_height=2.0,
            notes="Illustrative only. Check material, kerf, feed, piercing "
                  "and controller commands before use."),
    Process("Drag knife", KNIFE, kerf=0.0, feed=1500.0, safe_z=3.0),
]


def _file() -> str:
    from .prefs import config_dir
    return os.path.join(config_dir(), "processes.json")


def own() -> List[Process]:
    try:
        with open(_file(), encoding="utf-8") as fp:
            base = asdict(Process(""))
            out = []
            for d in json.load(fp):
                row = dict(base)
                row.update({k: v for k, v in d.items() if k in base})
                out.append(Process(**row))
            return out
    except (OSError, ValueError, TypeError):
        return []


def processes() -> List[Process]:
    mine = own()
    names = {p.name for p in mine}
    return [p for p in BUILT_IN if p.name not in names] + mine


def find(name: str) -> Optional[Process]:
    for p in processes():
        if p.name.lower() == str(name or "").lower():
            return p
    return None


def save(process: Process) -> str:
    if process.kind not in KINDS:
        raise ValueError("a process is %s" % ", ".join(KINDS))
    mine = [p for p in own() if p.name != process.name] + [process]
    path = _file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump([asdict(p) for p in mine], fp, indent=1)
    return path


def set_arcs(name: str, on: bool) -> None:
    """Real arcs on or off for one process, kept with your own.  A built-in
    one that is as it came again is no longer kept as yours."""
    found = find(name)
    if found is None or found.arcs is on:
        return
    path = _file()
    if os.path.exists(path):
        # one that own() cannot read would be written over
        with open(path, encoding="utf-8") as fp:
            if not isinstance(json.load(fp), list) or not own():
                raise ValueError("%s is not a list of processes" % path)
    changed = replace(found, arcs=on)
    if changed not in BUILT_IN:
        save(changed)
        return
    mine = [asdict(p) for p in own() if p.name != found.name]
    if mine:
        with open(path, "w", encoding="utf-8") as fp:
            json.dump(mine, fp, indent=1)
    else:
        os.remove(path)


def for_thickness(thickness: float, kind: str = PLASMA) -> Optional[Process]:
    """The thinnest process of a kind that cuts a plate that thick."""
    fits = [p for p in processes() if p.kind == kind
            and (p.max_thickness <= 0 or p.max_thickness >= thickness - 1e-9)]
    fits.sort(key=lambda p: p.max_thickness or 1e9)
    return fits[0] if fits else None


# ------------------------------------------------------ the cuts as points

def edge_points(edge, tolerance: float = 0.02) -> List[Tuple[float, float]]:
    """An edge as XY points in the direction it is cut: its two ends when
    straight, else enough points to stay within ``tolerance`` of it."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line
    from OCP.TopAbs import TopAbs_REVERSED
    c = BRepAdaptor_Curve(edge)
    a, b = c.FirstParameter(), c.LastParameter()
    kind = c.GetType()
    if kind == GeomAbs_Line:
        n = 1
    elif kind == GeomAbs_Circle:
        r = c.Circle().Radius()
        sweep = abs(b - a)
        step = 2.0 * math.acos(max(-1.0, 1.0 - tolerance / max(r, 1e-9)))
        n = max(4, int(math.ceil(sweep / max(step, 1e-3))))
    else:
        n = 64
    pts = []
    for k in range(n + 1):
        p = c.Value(a + (b - a) * k / n)
        pts.append((p.X(), p.Y()))
    if edge.Orientation() == TopAbs_REVERSED:
        pts.reverse()
    return pts


def _path(cut, arcs=False):
    """Directed XY endpoints and optional (G code, centre) for the incoming move."""
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_Circle
    from OCP.TopAbs import TopAbs_REVERSED

    last = None
    for edge in cut.edges():
        curve = BRepAdaptor_Curve(edge) if arcs else None
        circle = curve.Circle() if arcs and curve.GetType() == GeomAbs_Circle else None
        if circle and abs(circle.Axis().Direction().Z()) > 1 - 1e-12:
            a, b = curve.FirstParameter(), curve.LastParameter()
            if edge.Orientation() == TopAbs_REVERSED:
                a, b = b, a
            start, end = curve.Value(a), curve.Value(b)
            pts = [(start.X(), start.Y()), (end.X(), end.Y())]
        else:
            circle = None
            pts = edge_points(edge)
        # Some wires return an edge back to front. Reverse its sweep too.
        if last and math.dist(last, pts[-1]) < math.dist(last, pts[0]) - 1e-6:
            pts.reverse()
            if circle:
                a, b = b, a
        if last is None or math.dist(last, pts[0]) > 1e-6:
            last = pts[0]
            yield last, None
        arc = None
        if circle:
            centre = circle.Location()
            code = "G3" if (b - a) * circle.Axis().Direction().Z() > 0 else "G2"
            arc = (code, centre.X(), centre.Y())
            # Split closed circles, including those closed at output precision.
            if abs(b - a) > math.pi and math.dist(*pts) < .002:
                mid = curve.Value((a + b) / 2)
                pts.insert(1, (mid.X(), mid.Y()))
        for point in pts[1:]:
            if math.dist(last, point) > 1e-6:
                yield point, arc
                last = point


def pass_points(cut) -> List[Tuple[float, float]]:
    """A toolpath pass, its leads included, as one run of points."""
    return [point for point, _ in _path(cut)]


def _program_pass(cut, process):
    points, moves = [], []
    for (x, y), arc in _path(cut, process.arcs is True):
        if points:
            xy = "X%s Y%s" % (_f(x), _f(y))
            line = "G1 " + xy
            if arc:
                code, cx, cy = arc
                # I/J are relative to the actual rounded start. A tiny edge
                # rounding to no travel must never become a full revolution.
                px, py = points[-1]
                i, j = _f(cx - float(_f(px))), _f(cy - float(_f(py)))
                if (_f(px), _f(py)) != (_f(x), _f(y)) and (i, j) != ("0", "0"):
                    line = "%s %s I%s J%s" % (code, xy, i, j)
            if not moves:
                line += " F" + _f(process.feed)
            moves.append(line)
        points.append((x, y))
    return points, moves


def _f(v: float) -> str:
    s = ("%.3f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _header(name: str, process: Process) -> List[str]:
    return ["(%s)" % name.replace("(", "[").replace(")", "]"),
            "(%s)" % process.describe().replace("(", "[").replace(")", "]"),
            "G21 (millimetres)", "G90 (absolute)", "G17"]


def plasma(report, process: Process, name: str = "InventCraft") -> str:
    """Pierce-and-cut program with M3/M5 switching."""
    if getattr(report, "lead_error", ""):
        raise ValueError(report.lead_error)
    tool = "jet" if process.kind == WATERJET else "torch"
    lines = _header(name, process)
    lines.append("G0 Z%s" % _f(process.safe_z))
    for cut in report.cuts:
        pts, moves = _program_pass(cut, process)
        if len(pts) < 2:
            continue
        lines.append("(%s: %s)" % (cut.part_name or "part",
                                   cut.label or cut.key))
        lines.append("G0 X%s Y%s" % (_f(pts[0][0]), _f(pts[0][1])))
        lines.append("G0 Z%s" % _f(process.pierce_height))
        lines.append("M3 (%s on)" % tool)
        lines.append("G4 P%s (pierce)" % _f(process.pierce_delay))
        lines.append("G1 Z%s F%s" % (_f(process.cut_height),
                                     _f(process.plunge_feed)))
        lines.extend(moves)
        lines.append("M5 (%s off)" % tool)
        lines.append("G0 Z%s" % _f(process.safe_z))
    lines.append("G0 X0 Y0")
    lines.append("M30")
    return "\n".join(lines) + "\n"


def milling(report, process: Process, thickness: float,
            name: str = "InventCraft", through: float = 0.2) -> str:
    """The cuts with the spindle, a light pass at a time down to just
    through the sheet (``through`` mm past it)."""
    if getattr(report, "lead_error", ""):
        raise ValueError(report.lead_error)
    depth = thickness + through
    step = process.step_down if process.step_down > 0 else depth
    levels = []
    z = 0.0
    while z < depth - 1e-9:
        z = min(depth, z + step)
        levels.append(-z)
    lines = _header(name, process)
    lines.append("G0 Z%s" % _f(process.safe_z))
    lines.append("M3 S%s (spindle on)" % _f(process.spindle_rpm))
    lines.append("G4 P2 (spin up)")
    for cut in report.cuts:
        pts, moves = _program_pass(cut, process)
        if len(pts) < 2:
            continue
        lines.append("(%s: %s, %d passes)" % (
            cut.part_name or "part", cut.label or cut.key, len(levels)))
        lines.append("G0 X%s Y%s" % (_f(pts[0][0]), _f(pts[0][1])))
        lines.append("G0 Z1")
        closed = math.dist(pts[0], pts[-1]) < 1e-3
        for level in levels:
            if not closed:
                lines.append("G0 Z1")
                lines.append("G0 X%s Y%s" % (_f(pts[0][0]), _f(pts[0][1])))
            lines.append("G1 Z%s F%s" % (_f(level), _f(process.plunge_feed)))
            lines.extend(moves)
        lines.append("G0 Z%s" % _f(process.safe_z))
    lines.append("M5 (spindle off)")
    lines.append("G0 X0 Y0")
    lines.append("M30")
    return "\n".join(lines) + "\n"


def write(report, process: Process, path: str, thickness: float = 0.0,
          name: str = "") -> str:
    name = name or os.path.splitext(os.path.basename(path))[0]
    text = milling(report, process, thickness, name) \
        if process.kind == SPINDLE else plasma(report, process, name)
    with open(path, "w", encoding="ascii", errors="replace",
              newline="\n") as fp:
        fp.write(text)
    return path


# ------------------------------------------------------------ simulation

@dataclass
class Move:
    line: int
    rapid: bool
    start: Tuple[float, float, float]
    end: Tuple[float, float, float]
    feed: float
    on: bool                        # the torch or spindle running

    center: Optional[Tuple[float, float]] = None
    sweep: float = 0.0              # signed radians, positive counterclockwise

    @property
    def radius(self):
        return math.dist(self.start[:2], self.center)

    @property
    def angle(self):
        return math.atan2(self.start[1] - self.center[1],
                          self.start[0] - self.center[0])

    @property
    def xy_length(self):
        if self.center:
            return self.radius * abs(self.sweep)
        return math.dist(self.start[:2], self.end[:2])

    @property
    def length(self) -> float:
        if self.center:
            return math.hypot(self.xy_length, self.end[2] - self.start[2])
        return math.dist(self.start, self.end)

    def point(self, k):
        if not self.center or k <= 0 or k >= 1:
            return tuple(a + (b - a) * k for a, b in zip(self.start, self.end))
        angle = self.angle + k * self.sweep
        return (self.center[0] + self.radius * math.cos(angle),
                self.center[1] + self.radius * math.sin(angle),
                self.start[2] + k * (self.end[2] - self.start[2]))

    def set_arc(self, i, j, direction):
        cx, cy = self.start[0] + i, self.start[1] + j
        x, y = self.end[0] - cx, self.end[1] - cy
        radius = math.hypot(i, j)
        if not radius or abs(math.hypot(x, y) - radius) > .01:
            raise ValueError("invalid I/J arc")
        self.center = (cx, cy)
        span = ((math.atan2(y, x) - self.angle) * direction) % math.tau
        self.sweep = direction * (span or math.tau)

    def extrema(self):
        """Only cardinal points actually traversed can extend the bounds."""
        for n in range(4):
            angle = n * math.pi / 2
            distance = (angle - self.angle if self.sweep > 0
                        else self.angle - angle) % math.tau
            if distance <= abs(self.sweep):
                yield (self.center[0] + self.radius * math.cos(angle),
                       self.center[1] + self.radius * math.sin(angle))


@dataclass
class Simulation:
    moves: List[Move] = field(default_factory=list)
    cut_length: float = 0.0
    rapid_length: float = 0.0
    pierces: int = 0
    dwell: float = 0.0
    seconds: float = 0.0
    bounds: Tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    problems: List[str] = field(default_factory=list)

    def lines(self) -> List[str]:
        m, s = divmod(int(round(self.seconds)), 60)
        x0, y0, x1, y1 = self.bounds
        return ["%d moves, %d pierce(s)" % (len(self.moves), self.pierces),
                "Cutting %.0f mm, travelling %.0f mm" % (
                    self.cut_length, self.rapid_length),
                "About %d min %02d s" % (m, s),
                "Over X %.1f to %.1f, Y %.1f to %.1f" % (x0, x1, y0, y1)]

    def position_at(self, t: float) -> Tuple[int, Tuple[float, float, float]]:
        """Where the tool is a share ``t`` (0 to 1) of the way through the
        program by time: the index of the move it is on, and the point."""
        if not self.moves:
            return 0, (0.0, 0.0, 0.0)
        i, fraction = self.progress_at(t)
        return i, self.moves[i].point(fraction)

    def progress_at(self, t: float) -> Tuple[int, float]:
        """Move index and fraction travelled, shared by lines and arcs."""
        goal = max(0.0, min(1.0, t)) * self._total_time()
        spent = 0.0
        for i, mv in enumerate(self.moves):
            dt = self._time(mv)
            if spent + dt >= goal:
                k = (goal - spent) / dt if dt > 0 else 1.0
                return i, k
            spent += dt
        return len(self.moves) - 1, 1.0

    RAPID = 6000.0                  # mm/min, the gantry's travel

    def _time(self, mv: Move) -> float:
        feed = self.RAPID if mv.rapid else max(mv.feed, 1.0)
        return mv.length / feed * 60.0

    def _total_time(self) -> float:
        return sum(self._time(m) for m in self.moves) or 1.0


_WORD = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")


def simulate(text: str, table: Optional[Tuple[float, float]] = None,
             plunge_limit: float = 0.0) -> Simulation:
    """Read G-code back as the machine would run it."""
    sim = Simulation()
    pos = [0.0, 0.0, 0.0]
    absolute = True
    inch = False
    mode = 0
    feed = 0.0
    on = False
    spindle = False                 # M3 with a speed: a spindle, not a torch
    xs, ys = [], []
    for n, raw in enumerate(text.splitlines(), 1):
        line = re.sub(r"\(.*?\)", "", raw.split(";", 1)[0]).strip()
        if not line:
            continue
        words = [(w.upper(), float(v)) for w, v in _WORD.findall(line)]
        target = list(pos)
        moved = False
        offsets = {}
        for w, v in words:
            if w == "G":
                g = int(round(v))
                if g in (0, 1, 2, 3):
                    mode = g
                elif g == 90:
                    absolute = True
                elif g == 91:
                    absolute = False
                elif g == 20:
                    inch = True
                elif g == 21:
                    inch = False
                elif g == 4:
                    p = next((val for ww, val in words if ww == "P"), 0.0)
                    sim.dwell += p
                    sim.seconds += p
            elif w == "M":
                m = int(round(v))
                if m in (3, 4):
                    on = True
                    spindle = any(ww == "S" for ww, _v in words)
                    sim.pierces += 1
                elif m == 5:
                    on = False
            elif w == "F":
                feed = v * (25.4 if inch else 1.0)
            elif w in "IJ":
                offsets[w] = v * (25.4 if inch else 1.0)
            elif w in "XYZ":
                k = "XYZ".index(w)
                val = v * (25.4 if inch else 1.0)
                target[k] = val if absolute else pos[k] + val
                moved = True
        if moved or (mode in (2, 3) and offsets):
            mv = Move(n, mode == 0, tuple(pos), tuple(target), feed, on)
            if mode in (2, 3):
                try:
                    mv.set_arc(offsets.get("I", 0), offsets.get("J", 0),
                               1 if mode == 3 else -1)
                except ValueError as exc:
                    sim.problems.append("Line %d: %s" % (n, exc))
                else:
                    for x, y in mv.extrema():
                        xs.append(x)
                        ys.append(y)
            sim.moves.append(mv)
            horizontal = mv.xy_length > 1e-9
            if mv.rapid:
                sim.rapid_length += mv.length
                low = min(mv.start[2], mv.end[2]) < -1e-9
                unsafe = on and horizontal and (not spindle or low)
                if unsafe and len(sim.problems) < 50:
                    sim.problems.append("Line %d: a rapid move with the "
                                        "%s on" % (n, "cutter down and the "
                                                   "spindle" if spindle
                                                   else "torch"))
            else:
                if feed <= 0 and len(sim.problems) < 50:
                    sim.problems.append("Line %d: a cut with no feed set" % n)
                if horizontal:
                    sim.cut_length += mv.xy_length
                    if not on and len(sim.problems) < 50:
                        sim.problems.append("Line %d: cutting with the torch "
                                            "or spindle off" % n)
                if plunge_limit and mv.end[2] < mv.start[2] - 1e-9 \
                        and not horizontal and feed > plunge_limit + 1e-9:
                    sim.problems.append("Line %d: plunging at %g mm/min, "
                                        "over %g" % (n, feed, plunge_limit))
            sim.seconds += sim._time(mv)
            xs += [mv.start[0], mv.end[0]]
            ys += [mv.start[1], mv.end[1]]
            pos = target
    if xs:
        sim.bounds = (min(xs), min(ys), max(xs), max(ys))
        if table is not None:
            x0, y0, x1, y1 = sim.bounds
            if x0 < -1e-6 or y0 < -1e-6 or x1 > table[0] + 1e-6 \
                    or y1 > table[1] + 1e-6:
                sim.problems.append("It goes off the %g x %g table" % table)
    if on:
        sim.problems.append("The torch or spindle is still on at the end")
    return sim
