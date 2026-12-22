"""Belts round any number of pulleys and idlers, cut open where a carriage
takes hold of them, and the printed parts that hold and stretch them.

A belt is worked out along its pitch line, where it neither stretches nor
shrinks as it bends: arcs about the pulleys and straight runs between. Its
toothed side is on the left going round, and an idler the belt bends the
other way round runs on its back.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .content import BELT_IN, BELT_OUT, _GT2_GROOVE, _Part
from .document import Document
from .features import CUT
from .ports import BORE, Port

PITCH = 2.0
TOOTH = 0.75


@dataclass
class Round:
    """One thing the belt goes round."""
    centre: Tuple[float, float]
    radius: float                       # of the belt's pitch line about it
    way: int = 1                        # 1 anticlockwise, -1 on its back
    teeth: int = 0


@dataclass
class Run:
    kind: str                           # "arc" or "line"
    start: np.ndarray
    end: np.ndarray
    length: float
    centre: Optional[np.ndarray] = None
    radius: float = 0.0
    a0: float = 0.0
    sweep: float = 0.0                  # signed

    def at(self, s: float) -> Tuple[np.ndarray, np.ndarray]:
        """The point and the direction at a length along it."""
        if self.kind == "line":
            u = (self.end - self.start) / max(self.length, 1e-12)
            return self.start + u * s, u
        way = 1.0 if self.sweep > 0 else -1.0
        t = self.a0 + way * s / self.radius
        return (self.centre + self.radius * np.array([math.cos(t),
                                                      math.sin(t)]),
                way * np.array([-math.sin(t), math.cos(t)]))


def _tangent(a: Round, b: Round) -> Tuple[np.ndarray, np.ndarray]:
    """The straight run leaving ``a`` and reaching ``b``, each gone round
    its own way."""
    ca, cb = np.array(a.centre, float), np.array(b.centre, float)
    across = cb - ca
    far = float(np.linalg.norm(across))
    ra, rb = a.radius * a.way, b.radius * b.way
    if far <= abs(ra - rb) + 1e-9:
        raise ValueError("two of the pulleys run into each other")
    base = math.atan2(across[1], across[0])
    # the run's normal, on whose side both circles stand at their radius
    turn = base - math.pi / 2 + math.asin((ra - rb) / far)
    n = np.array([math.cos(turn), math.sin(turn)])
    return ca + ra * n, cb + rb * n


def path(rounds: Sequence[Round]) -> List[Run]:
    """The pitch line round them all, anticlockwise, starting where it
    leaves the last straight run and meets the first pulley."""
    n = len(rounds)
    if n < 2:
        raise ValueError("a belt goes round two pulleys or more")
    lines = [_tangent(rounds[i], rounds[(i + 1) % n]) for i in range(n)]
    out: List[Run] = []
    for i, r in enumerate(rounds):
        came, goes = lines[i - 1][1], lines[i][0]
        c = np.array(r.centre, float)
        a0 = math.atan2(*(came - c)[::-1])
        a1 = math.atan2(*(goes - c)[::-1])
        sweep = (a1 - a0) % (2 * math.pi)
        if r.way < 0:
            sweep = -((a0 - a1) % (2 * math.pi))
        if abs(sweep) > 1.75 * math.pi:
            raise ValueError("the belt does not touch number %d: put it "
                             "further into its way" % (i + 1))
        out.append(Run("arc", came, goes, abs(sweep) * r.radius, c, r.radius,
                       a0, sweep))
        p, q = lines[i]
        out.append(Run("line", p, q, float(np.linalg.norm(q - p))))
    return out


def ways(centres: Sequence[Tuple[float, float]]) -> List[int]:
    """Which way the belt bends at each centre, going round them all in
    order: -1 where the loop is bent inward, there it runs on its back."""
    n = len(centres)
    pts = [np.array(c, float) for c in centres]
    if n == 2:
        return [1, 1]
    cross = lambda u, v: float(u[0] * v[1] - u[1] * v[0])  # noqa: E731
    area = sum(cross(pts[i], pts[(i + 1) % n]) for i in range(n))
    if abs(area) < 1e-9:
        return [1] * n
    whole = 1 if area > 0 else -1
    out = []
    for i in range(n):
        bend = cross(pts[i] - pts[i - 1], pts[(i + 1) % n] - pts[i]) * whole
        out.append(-1 if bend < -1e-9 else 1)
    return out


def about(diameter: float, way: int) -> float:
    """The pitch line's radius about a smooth idler: its teeth stand on
    it, or its back lies on it."""
    return diameter / 2.0 + (BELT_OUT if way < 0 else TOOTH + BELT_IN)


def split(runs: List[Run], at: Tuple[float, float], gap: float
          ) -> Tuple[List[Run], np.ndarray]:
    """The belt cut open at the point of a straight run nearest ``at``,
    ``gap`` mm wide about it: an open belt from one end to the other."""
    p = np.array(at, float)
    best = None
    for i, r in enumerate(runs):
        if r.kind != "line" or r.length < 1e-6:
            continue
        u = (r.end - r.start) / r.length
        s = min(max(float(np.dot(p - r.start, u)), 0.0), r.length)
        off = float(np.linalg.norm(p - r.start - u * s))
        if best is None or off < best[0]:
            best = (off, i, s, u)
    _off, i, s, u = best
    r = runs[i]
    a, b = s - gap / 2.0, s + gap / 2.0
    if a < 0.5 or b > r.length - 0.5:
        raise ValueError("the straight run there is %.1f mm; a %.1f mm gap "
                         "does not fit at %.1f along it" % (r.length, gap, s))
    after = Run("line", r.start + u * b, r.end, r.length - b)
    before = Run("line", r.start, r.start + u * a, a)
    return [after] + runs[i + 1:] + runs[:i] + [before], r.start + u * s


def _offset(run: Run, off: float) -> Tuple[Any, Any, float]:
    """A run moved ``off`` to the right of its way: outward, on a loop."""
    p, u = run.at(0.0)
    q, v = run.at(run.length)
    right = lambda d: np.array([d[1], -d[0]])              # noqa: E731
    way = 1.0 if run.sweep > 0 else -1.0
    return p + right(u) * off, q + right(v) * off, (
        run.radius + way * off if run.kind == "arc" else 0.0)


def _tooth_line(runs: List[Run], count: int, pitch: float, first: float,
                closed: bool) -> List[np.ndarray]:
    """The toothed side of the belt as points: the land, and each tooth
    down from it."""
    ends = np.cumsum([0.0] + [r.length for r in runs])

    def place(s: float, off: float) -> np.ndarray:
        s = s % float(ends[-1]) if closed else \
            min(max(s, 0.0), float(ends[-1]))
        i = min(int(np.searchsorted(ends, s, "right")) - 1, len(runs) - 1)
        p, u = runs[i].at(s - float(ends[i]))
        return p + np.array([u[1], -u[0]]) * off
    # its flats are straight where the pulley is round: a hair off it
    land = BELT_IN - 0.015
    shape = [(-0.55, 0.0), (-0.36, 0.55), (0.0, 0.72), (0.36, 0.55),
             (0.55, 0.0)]
    out: List[np.ndarray] = []
    marks = [(first + k * pitch, True) for k in range(count)]
    # the land between two teeth bends too
    marks += [(first + (k + 0.5) * pitch, False) for k in range(count)]
    for s, tooth in sorted(marks):
        if tooth:
            out += [place(s + x, -land - deep) for x, deep in shape
                    if closed or 0.0 <= s + x <= ends[-1]]
        elif closed or 0.0 <= s <= ends[-1]:
            out.append(place(s, -land))
    return out


def part(rounds: Sequence[Round], width: float = 6.0, cut: Any = None,
         gap: float = 0.0, teeth: bool = False, phase: float = 0.0
         ) -> Tuple[Document, Dict[str, Any]]:
    """The belt as a part, its middle on the XY plane, and its numbers.
    ``phase`` is where on the first pulley, as an angle, a groove is."""
    runs = path(rounds)
    whole = sum(r.length for r in runs)
    n = max(int(round(whole / PITCH)), 1)
    info: Dict[str, Any] = {"length": whole, "teeth": n, "lines": []}
    mid = None
    if cut is not None:
        runs, mid = split(runs, cut, gap)
    length = sum(r.length for r in runs)
    doc = Document()
    body = _Part(doc)

    def draw(s) -> None:
        def side(off: float) -> None:
            for r in runs:
                p, q, radius = _offset(r, off)
                if r.length < 1e-7:
                    continue
                if r.kind == "line":
                    s.add_line(tuple(p), tuple(q))
                else:
                    a, b = r.a0, r.a0 + r.sweep
                    s.add_arc(tuple(r.centre), radius, min(a, b), max(a, b))
        side(BELT_OUT)
        ends = [(_offset(r, BELT_OUT)[k], _offset(r, -BELT_IN)[k])
                for r, k in ((runs[0], 0), (runs[-1], 1))]
        if not teeth:
            side(-BELT_IN)
            line = None
        else:
            closed = cut is None
            count = n if closed else int(length / PITCH)
            pitch = whole / n if closed else PITCH
            # a tooth in the first pulley's groove: the arc it starts on
            first = pitch / 2.0
            lead = next((r for r in runs if r.kind == "arc"), None)
            if lead is not None:
                step = PITCH / lead.radius
                along = ((phase - lead.a0) * (1 if lead.sweep > 0 else -1)
                         ) % step * lead.radius
                before = 0.0
                for r in runs:
                    if r is lead:
                        break
                    before += r.length
                first = (before + along) % pitch
            line = _tooth_line(runs, count + (0 if closed else 1), pitch,
                               first, closed)
            if closed:
                line.append(line[0])
            else:
                line = [ends[0][1]] + line + [ends[1][1]]
            for p, q in zip(line, line[1:]):
                if float(np.linalg.norm(q - p)) > 1e-6:
                    s.add_line(tuple(p), tuple(q))
        if cut is not None:
            for p, q in ends:
                s.add_line(tuple(p), tuple(q))
    body.extrude("Belt", -width / 2.0, draw, width)
    doc.material = "Rubber, EPDM"
    names = ["first", "second", "third", "fourth"]
    doc.ports = [Port(names[i] if i < 4 else "round %d" % (i + 1), BORE,
                      (r.centre[0], r.centre[1], width / 2.0),
                      (0.0, 0.0, 1.0),
                      2 * (r.radius - (BELT_IN if r.way > 0 else BELT_OUT)))
                 for i, r in enumerate(rounds)]
    if cut is None:
        doc.properties["Description"] = "GT2 belt, closed, %dT %g mm wide" \
            % (n, width)
        doc.properties["Stock Number"] = "GT2-%d-%g" % (n * 2, width)
        info["lines"] = ["Belt %.1f mm round %d" % (whole, len(rounds)),
                         "Nearest closed belt %d teeth (%g mm), %.1f mm %s"
                         % (n, n * PITCH, abs(whole - n * PITCH),
                            "to take up" if n * PITCH > whole else "short")]
    else:
        info["length"] = length
        info["mid"] = tuple(float(v) for v in mid)
        doc.properties["Description"] = "GT2 belt, open, %.0f mm, %g mm " \
            "wide" % (length, width)
        doc.properties["Length"] = "%.0f" % length
        info["lines"] = ["Open belt %.1f mm, cut at the carriage with %g mm "
                         "between its ends: cut it %d mm or longer"
                         % (length, gap, math.ceil(length))]
    for r in rounds:
        if r.teeth:
            run = next(x for x in path(rounds) if x.kind == "arc"
                       and math.dist(x.centre, r.centre) < 1e-9)
            held = run.length / PITCH
            if held < 6:
                info["lines"].append("! only %.1f teeth in mesh on a %dT "
                                     "pulley: 6 or more" % (held, r.teeth))
    doc.rebuild()
    return doc, info


def rounds_of(doc, occs, back: Sequence[str] = ()) -> Dict[str, Any]:
    """What placed pulleys and idlers want for a belt: each one's place in
    the belt's own plane, and where that plane is. ``back`` is the ids of
    idlers that press on the belt's back from outside."""
    from .constraints3d import Placement, rotation_vector
    seen = []
    for occ in occs:
        path_ = doc.component_path(occ)
        props = (Document.load(path_, build=False).properties
                 if path_ and path_.lower().endswith(".icpart") else {})
        if "Belt Height" not in props:
            raise ValueError("%s is not a GT2 pulley or an idler from the "
                             "library" % occ.name)
        up = float(props["Belt Height"])
        turn = occ.placement.matrix()
        seen.append((occ, props, np.array(occ.placement.apply_point(
            (0.0, 0.0, up)), float), turn[:, 2], turn[:, 0]))
    if len(seen) < 2:
        raise ValueError("around names two pulleys or more, in the order "
                         "the belt goes round them")
    _o, _p, zero, z, _x = seen[0]
    for occ, _props, at, axis, _x in seen[1:]:
        if abs(abs(float(np.dot(z, axis))) - 1.0) > 1e-6:
            raise ValueError("the pulleys' axes are not parallel")
    heights = [float(np.dot(at - zero, z)) for _o, _p, at, _a, _x in seen]
    for h, (occ, *_rest) in zip(heights, seen):
        if abs(h) > 0.5:
            raise ValueError(
                "the pulleys are %.2f mm out of line along their axes at "
                "%s: the belt would run off" % (abs(h), occ.name))
    lift = (max(heights) + min(heights)) / 2.0
    across = seen[1][2] - zero
    across = across - float(np.dot(across, z)) * z
    x = across / float(np.linalg.norm(across))
    y = np.cross(z, x)
    flat = [(float(np.dot(at - zero, x)), float(np.dot(at - zero, y)))
            for _o, _p, at, _a, _x in seen]
    area = sum(flat[i][0] * flat[(i + 1) % len(flat)][1]
               - flat[i][1] * flat[(i + 1) % len(flat)][0]
               for i in range(len(flat)))
    order = list(range(len(seen)))
    if area < -1e-9:
        order = [0] + order[:0:-1]              # anticlockwise from above
    bends = [-1 if seen[i][0].id in back else way for i, way in zip(
        order, ways([flat[i] for i in order]))]
    rounds = []
    for i, way in zip(order, bends):
        props = seen[i][1]
        if "Belt Teeth" in props:
            n = int(float(props["Belt Teeth"]))
            if way < 0:
                raise ValueError(
                    "the belt's back would run on %s, a toothed pulley: use "
                    "a smooth idler there, or name them in another order"
                    % seen[i][0].name)
            rounds.append(Round(flat[i], n * PITCH / (2 * math.pi), way, n))
        else:
            rounds.append(Round(flat[i], about(float(
                props["Belt Diameter"]), way), way))
    lead = seen[order[0]][4]
    return {"rounds": rounds,
            "width": min(float(s[1]["Belt Width"]) for s in seen),
            "phase": math.atan2(float(np.dot(lead, y)), float(np.dot(lead,
                                                                     x))),
            "origin": zero + z * lift, "x": x, "y": y,
            "placement": Placement([float(v) for v in zero + z * lift], list(
                rotation_vector(np.column_stack([x, y, z]))))}


# ----------------------------------------------- what holds the belt


def clamp(width: float = 6.0, teeth: int = 8) -> List[Tuple[Document, str]]:
    """A belt clamp to print, in two: a block with the belt's teeth cut in
    it, and the lid that presses the belt down with two M3 screws. The
    belt lies along X at the middle of the block's top."""
    if teeth < 4:
        raise ValueError("four teeth or more, or the belt pulls out")
    long, wide, deep = teeth * PITCH + 4.0, width + 16.0, 6.0
    slot, y = width + 0.6, (width + 0.6) / 2.0 + 3.8
    floor = BELT_IN + BELT_OUT                  # the band is let in

    def rect(a, b):
        def draw(s) -> None:
            s.add_rectangle((-a / 2, -b / 2), (a / 2, b / 2))
        return draw
    base = Document()
    b = _Part(base)
    b.extrude("Block", 0.0, rect(long, wide), deep)
    b.extrude("Belt Slot", deep, rect(long, slot), floor, CUT, down=True)

    def grooves(s) -> None:
        for k in range(teeth):
            x = (k - (teeth - 1) / 2.0) * PITCH
            pts = [(x + t, z) for t, z in _GT2_GROOVE]
            for i, p in enumerate(pts):
                s.add_line(p, pts[(i + 1) % len(pts)])
    from .motion_parts import _on
    # on the block's side, y down from the slot's floor
    _on(b, "Tooth Grooves", (0.0, -slot / 2.0, deep - floor),
        (0.0, 1.0, 0.0), (1.0, 0.0, 0.0), grooves, slot, CUT)
    b.holes("Tapped Holes", deep, [(0.0, -y), (0.0, y)], 2.5, deep)
    lid = Document()
    c = _Part(lid)
    c.extrude("Lid", 0.0, rect(long, wide), 3.0)
    c.holes("Screw Holes", 3.0, [(0.0, -y), (0.0, y)], 3.4, 3.0)
    for d, words in ((base, "GT2 belt clamp, %g mm belt" % width),
                     (lid, "GT2 belt clamp lid, %g mm belt" % width)):
        d.material = "PETG"
        d.properties["Description"] = words
        d.rebuild()
    base.ports = [Port("lid", "face", (0.0, 0.0, deep), (0.0, 0.0, 1.0), 0.0),
                  Port("back", "face", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
                       0.0)]
    lid.ports = [Port("under", "face", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0),
                      0.0)]
    return [(base, "GT2 clamp %g mm" % width),
            (lid, "GT2 clamp lid %g mm" % width)]


def tensioner(bore: float = 5.0, outside: float = 17.0, width: float = 8.5
              ) -> Document:
    """A fork to print that carries an idler and is pulled by an M4 screw:
    the idler's axle along Z through the origin, the screw along +X into a
    heat-set insert."""
    arm, back = 4.0, outside / 2.0 + 2.0
    half, wide = width / 2.0 + 0.5, max(bore + 7.0, 13.0)
    doc = Document()
    b = _Part(doc)

    def fork(s) -> None:
        pts = [(0.0, -wide / 2), (back + 12.0, -wide / 2),
               (back + 12.0, wide / 2), (0.0, wide / 2)]
        for p, q in zip(pts, pts[1:]):
            s.add_line(p, q)
        s.add_arc((0.0, 0.0), wide / 2.0, math.pi / 2, 1.5 * math.pi)
    tall = 2 * (half + arm)
    b.extrude("Fork", -tall / 2.0, fork, tall)
    b.extrude("Idler Space", -half, lambda s: s.add_rectangle(
        (-wide, -wide), (back, wide)), 2 * half, CUT)
    b.holes("Axle Hole", tall / 2.0, [(0.0, 0.0)], bore + 0.2, tall)
    from .motion_parts import _on
    _on(b, "Insert Hole", (back + 12.0, 0.0, 0.0), (1.0, 0.0, 0.0),
        (0.0, 1.0, 0.0), lambda s: s.add_circle((0.0, 0.0), 2.8), 9.1, CUT,
        True)
    doc.material = "PETG"
    doc.properties["Description"] = "Belt tensioner fork, M4 screw"
    doc.rebuild()
    doc.ports = [
        Port("axle", BORE, (0.0, 0.0, -half), (0.0, 0.0, 1.0), bore + 0.2),
        Port("screw", BORE, (back + 12.0, 0.0, 0.0), (1.0, 0.0, 0.0), 5.6)]
    return doc
