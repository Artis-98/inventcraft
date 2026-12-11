"""Work planes, axes and points of an assembly itself (GitHub #46).

A part has had its own for a long time; an assembly had only its origin.
These sit in the assembly, not in any part: an offset from the assembly's
origin planes, or from a face, edge or corner of a placed component, which
they then follow wherever that component goes and however its part is
remodelled (the component end is an ordinary constraint Attachment, found
again the same way a constraint's is).

A constraint can hold a component to one, or to the assembly's own origin.
Its other end then names occurrence 0, the assembly itself, which never
moves: the solver is handed a fixed placement under that id, so nothing
else in it had to change.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from .constraints3d import AXIS, PLANE, POINT, Frame, Placement

PLANE_KIND, AXIS_KIND, POINT_KIND = "plane", "axis", "point"
KINDS = (PLANE_KIND, AXIS_KIND, POINT_KIND)

ORIGIN_FRAMES = {
    "XY": Frame(PLANE, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, "XY plane"),
    "XZ": Frame(PLANE, (0.0, 0.0, 0.0), (0.0, -1.0, 0.0), 0.0, "XZ plane"),
    "YZ": Frame(PLANE, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 0.0, "YZ plane"),
    "X": Frame(AXIS, (0.0, 0.0, 0.0), (1.0, 0.0, 0.0), 0.0, "X axis"),
    "Y": Frame(AXIS, (0.0, 0.0, 0.0), (0.0, 1.0, 0.0), 0.0, "Y axis"),
    "Z": Frame(AXIS, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0, "Z axis"),
    "Center": Frame(POINT, (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), 0.0,
                    "center point"),
}
FRAME_KIND = {PLANE_KIND: PLANE, AXIS_KIND: AXIS, POINT_KIND: POINT}

# the occurrence id that means the assembly itself in a constraint end
ASSEMBLY = 0

# How a work item is made, as a part's work plane and axis are:
#   "offset"        off one base (its ``base`` or ``on``), by ``offset``
#   plane:  "two_lines", "three_points", "line_point" (square to a line,
#           through a point), "line_plane" (through a line, at ``angle``
#           to a plane it runs alongside)
#   axis:   "two_planes" (where they meet), "two_points"
# With any but "offset", ``refs`` are the picks, in order, each one of
#   {"origin": "XY"}            the assembly's own origin plane, axis, centre
#   {"work": 3}                 another of its work items
#   {"part_origin": [5, "XZ"]}  a component's own origin plane or axis
#   {"on": {...}}               a face, edge or corner of a component
# so the item follows them wherever the components go.
OFFSET = "offset"
PLANE_MODES = ("two_lines", "three_points", "line_point", "line_plane")
AXIS_MODES = ("two_planes", "two_points")
MADE_FROM = {"two_lines": "two lines", "three_points": "three points",
             "line_point": "square to a line, through a point",
             "line_plane": "a line, at an angle to a plane",
             "two_planes": "where two planes meet",
             "two_points": "two points",
             "fixed": "a place of its own"}
# a work item set free of what it was made from keeps where it was:
#   "fixed"         refs [{"frame": {...}}], the frame it had


@dataclass
class WorkItem:
    """One work plane, axis or point of the assembly."""

    id: int = 0
    kind: str = PLANE_KIND
    name: str = "Work Plane"
    # what it is made from: one of the assembly's origin planes, axes or
    # its centre ("XY", "Z", "Center"), another work item ("work:3"), or,
    # with ``on`` set, a face, edge or corner of a component
    base: str = "XY"
    on: Any = None                      # an assembly Attachment, or None
    # how far along the base's normal (a plane, a point) it stands; an
    # expression, so it can name a parameter
    offset: str = "0"
    visible: bool = True
    error: str = ""
    mode: str = OFFSET
    refs: List[Dict[str, Any]] = field(default_factory=list)
    angle: str = "0"

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": self.id, "kind": self.kind, "name": self.name,
               "base": self.base, "offset": self.offset,
               "visible": self.visible}
        if self.on is not None:
            out["on"] = self.on.to_dict()
        if self.mode != OFFSET:
            out["mode"] = self.mode
            out["angle"] = self.angle
        if self.refs:
            # an offset off one pick keeps it too: a component's edge, say
            out["refs"] = [dict(r) for r in self.refs]
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "WorkItem":
        on = None
        if data.get("on"):
            from .assembly import Attachment
            on = Attachment.from_dict(data["on"])
        kind = str(data.get("kind", PLANE_KIND))
        return cls(id=int(data.get("id", 0)),
                   kind=kind if kind in KINDS else PLANE_KIND,
                   name=str(data.get("name", "Work Plane")),
                   base=str(data.get("base", "XY")), on=on,
                   offset=str(data.get("offset", "0") or "0"),
                   visible=bool(data.get("visible", True)),
                   mode=str(data.get("mode", OFFSET) or OFFSET),
                   refs=[dict(r) for r in (data.get("refs") or [])],
                   angle=str(data.get("angle", "0") or "0"))

    def describe(self) -> str:
        if self.mode != OFFSET:
            off = self.offset.strip()
            return "%s from %s%s" % (
                self.kind.capitalize(), MADE_FROM.get(self.mode, self.mode),
                "" if off in ("", "0") else ", " + off)
        what = ("%s of %s" % (self.on.text or self.on.kind, "a component")
                if self.on is not None else self.base)
        off = self.offset.strip()
        return "%s from %s%s" % (self.kind.capitalize(), what,
                                 "" if off in ("", "0") else ", " + off)


def _moved(frame: Frame, distance: float) -> Frame:
    o, d = frame.origin, frame.direction
    return Frame(frame.kind, tuple(o[i] + d[i] * distance for i in range(3)),
                 tuple(d), frame.radius, frame.label)


def base_frame(doc, item: WorkItem, depth: int = 0) -> Optional[Frame]:
    """What a work item stands on, where the assembly has it now."""
    if item.refs and item.mode == OFFSET:
        # an offset off one pick: off a component's origin plane, say, which
        # ``base`` and ``on`` cannot name
        return ref_frame(doc, item.refs[0], depth)
    if item.on is not None:
        occurrence = doc.occurrence(item.on.occurrence)
        if (occurrence is None or occurrence.suppressed
                or occurrence.shape is None):
            return None
        local = doc._frame_for(item.on, occurrence.shape)
        if local is None:
            return None
        placement = occurrence.placement
        return Frame(local.kind, placement.apply_point(local.origin),
                     placement.apply_direction(local.direction),
                     local.radius, local.label)
    if item.base.startswith("work:") and depth < 16:
        try:
            other = doc.work_item(int(item.base[5:]))
        except ValueError:
            other = None
        return world_frame(doc, other, depth + 1) if other else None
    return ORIGIN_FRAMES.get(item.base)


def ref_frame(doc, ref: Dict[str, Any], depth: int = 0) -> Optional[Frame]:
    """One pick a work item is made from, where the assembly has it now."""
    if "frame" in ref:
        return Frame.from_dict(ref["frame"])
    if "origin" in ref:
        return ORIGIN_FRAMES.get(str(ref["origin"]))
    if "work" in ref and depth < 16:
        other = doc.work_item(int(ref["work"]))
        return world_frame(doc, other, depth + 1) if other else None
    if "part_origin" in ref:
        oid, key = ref["part_origin"]
        occurrence = doc.occurrence(int(oid))
        local = ORIGIN_FRAMES.get(str(key))
        if occurrence is None or occurrence.suppressed or local is None:
            return None
        placement = occurrence.placement
        return Frame(local.kind, placement.apply_point(local.origin),
                     placement.apply_direction(local.direction), 0.0,
                     local.label)
    if "on" in ref:
        from .assembly import Attachment
        holder = WorkItem(on=Attachment.from_dict(ref["on"]))
        return base_frame(doc, holder, depth)
    return None


def ref_label(doc, ref: Dict[str, Any]) -> str:
    """What a pick is, said as the tree says it."""
    if "origin" in ref:
        frame = ORIGIN_FRAMES.get(str(ref["origin"]))
        return "the assembly's %s" % (frame.label if frame else ref["origin"])
    if "work" in ref:
        other = doc.work_item(int(ref["work"]))
        return other.name if other else "a work item that is gone"
    if "part_origin" in ref:
        oid, key = ref["part_origin"]
        occurrence = doc.occurrence(int(oid))
        frame = ORIGIN_FRAMES.get(str(key))
        return "%s %s" % (occurrence.label if occurrence else "?",
                          frame.label if frame else key)
    if "on" in ref:
        on = ref["on"]
        occurrence = doc.occurrence(int(on.get("occurrence", -1)))
        return "%s %s" % (occurrence.label if occurrence else "?",
                          on.get("text") or on.get("kind") or "")
    return "?"


def _unit(v):
    n = math.sqrt(sum(c * c for c in v))
    if n < 1e-9:
        raise ValueError("no direction")
    return tuple(c / n for c in v)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _from_picks(kind: str, mode: str, frames: List[Frame],
                angle_deg: float) -> Frame:
    """The plane or axis the picks make.  ValueError says why not."""
    kinds = [("plane" if f.kind == PLANE else
              "point" if f.kind == POINT else "line") for f in frames]
    if mode == "fixed" and len(frames) == 1:
        return frames[0]
    if kind == PLANE_KIND:
        if mode == "two_lines" and kinds == ["line", "line"]:
            a, b = frames
            d1, d2 = _unit(a.direction), _unit(b.direction)
            across = _cross(d1, d2)
            if math.sqrt(_dot(across, across)) < 1e-9:
                try:
                    n = _unit(_cross(d1, _sub(b.origin, a.origin)))
                except ValueError:
                    raise ValueError("the two lines are one line: pick "
                                     "another")
            else:
                n = _unit(across)
                if abs(_dot(_sub(b.origin, a.origin), n)) > 1e-6:
                    raise ValueError("the two lines do not lie in one plane")
            return Frame(PLANE, a.origin, n, 0.0, "")
        if mode == "three_points" and kinds == ["point"] * 3:
            p = [f.origin for f in frames]
            try:
                n = _unit(_cross(_sub(p[1], p[0]), _sub(p[2], p[0])))
            except ValueError:
                raise ValueError("the three points are in a line")
            return Frame(PLANE, p[0], n, 0.0, "")
        if mode == "line_point" and sorted(kinds) == ["line", "point"]:
            line = frames[kinds.index("line")]
            point = frames[kinds.index("point")]
            return Frame(PLANE, point.origin, _unit(line.direction), 0.0, "")
        if mode == "line_plane" and sorted(kinds) == ["line", "plane"]:
            line = frames[kinds.index("line")]
            base = frames[kinds.index("plane")]
            d, m = _unit(line.direction), _unit(base.direction)
            if abs(_dot(d, m)) > 1e-6:
                raise ValueError("the line does not run alongside the "
                                 "plane, so there is no angle to it")
            t = math.radians(angle_deg)
            c = _cross(d, m)
            n = _unit(tuple(m[i] * math.cos(t) + c[i] * math.sin(t)
                            for i in range(3)))
            return Frame(PLANE, line.origin, n, 0.0, "")
        raise ValueError("those picks do not make a plane")
    if kind == AXIS_KIND:
        if mode == "two_planes" and kinds == ["plane", "plane"]:
            a, b = frames
            n1, n2 = _unit(a.direction), _unit(b.direction)
            d = _cross(n1, n2)
            if math.sqrt(_dot(d, d)) < 1e-9:
                raise ValueError("the two planes are parallel, so they "
                                 "never meet")
            d = _unit(d)
            # the point on the line nearest the first plane's origin
            h1, h2 = _dot(n1, a.origin), _dot(n2, b.origin)
            k = _dot(n1, n2)
            det = 1 - k * k
            c1, c2 = (h1 - h2 * k) / det, (h2 - h1 * k) / det
            o = tuple(c1 * n1[i] + c2 * n2[i] for i in range(3))
            return Frame(AXIS, o, d, 0.0, "")
        if mode == "two_points" and kinds == ["point", "point"]:
            a, b = frames
            try:
                d = _unit(_sub(b.origin, a.origin))
            except ValueError:
                raise ValueError("the two points are the same point")
            return Frame(AXIS, a.origin, d, 0.0, "")
        raise ValueError("those picks do not make an axis")
    raise ValueError("a work point is made from one pick")


def world_frame(doc, item: WorkItem, depth: int = 0) -> Optional[Frame]:
    """Where a work item is in the assembly, as a constraint frame."""
    from .params import ExpressionError, evaluate
    if item.mode != OFFSET:
        return _picked_frame(doc, item, depth)
    base = base_frame(doc, item, depth)
    if base is None:
        item.error = "what it was made from is gone"
        return None
    item.error = ""
    try:
        distance = evaluate(item.offset or "0", doc.params.scope())
    except ExpressionError as exc:
        distance = 0.0
        item.error = "offset %s: %s" % (item.offset, exc)
    frame = Frame(FRAME_KIND[item.kind], base.origin, base.direction,
                  0.0, item.name)
    if item.kind == AXIS_KIND:
        if base.kind == PLANE:
            item.error = item.error or "an axis is made from an edge or a " \
                "round face, not a flat one"
        return frame
    return _moved(frame, distance)


def _picked_frame(doc, item: WorkItem, depth: int) -> Optional[Frame]:
    from .params import ExpressionError, evaluate
    frames = [ref_frame(doc, r, depth) for r in item.refs]
    if not frames or any(f is None for f in frames):
        item.error = "what it was made from is gone"
        return None
    scope = doc.params.scope()
    item.error = ""
    try:
        angle = evaluate(item.angle or "0", scope)
    except ExpressionError as exc:
        angle = 0.0
        item.error = "angle %s: %s" % (item.angle, exc)
    try:
        made = _from_picks(item.kind, item.mode, frames, angle)
    except ValueError as exc:
        item.error = str(exc)
        return None
    try:
        distance = evaluate(item.offset or "0", scope)
    except ExpressionError as exc:
        distance = 0.0
        item.error = item.error or "offset %s: %s" % (item.offset, exc)
    frame = Frame(FRAME_KIND[item.kind], made.origin, made.direction, 0.0,
                  item.name)
    return _moved(frame, distance) if item.kind == PLANE_KIND else frame


def followed(item: WorkItem) -> List[int]:
    """The components a work item follows: where its relationship to them
    is listed, under each."""
    out: List[int] = []
    if item.on is not None:
        out.append(int(item.on.occurrence))
    for ref in item.refs:
        if "on" in ref:
            out.append(int(ref["on"].get("occurrence", -1)))
        elif "part_origin" in ref:
            out.append(int(ref["part_origin"][0]))
    return [o for i, o in enumerate(out) if o > 0 and o not in out[:i]]


def set_free(doc, item: WorkItem) -> bool:
    """Keep the item where it is now, following nothing any more."""
    frame = world_frame(doc, item)
    if frame is None:
        return False
    item.mode, item.on, item.base = "fixed", None, "XY"
    item.refs = [{"frame": frame.to_dict()}]
    item.offset, item.angle = "0", "0"
    world_frame(doc, item)
    return True


def assembly_frame(doc, attachment) -> Optional[Frame]:
    """The frame a constraint end on the assembly itself holds: one of its
    origin's planes, axes or centre, or one of its work items, by the name
    written in the end ("origin.XY", "work:3")."""
    text = attachment.text or ""
    if text.startswith("work:"):
        try:
            item = doc.work_item(int(text[5:]))
        except ValueError:
            item = None
        return world_frame(doc, item) if item is not None else None
    if text.startswith("origin."):
        return ORIGIN_FRAMES.get(text[7:])
    return attachment.frame


def fixed_placements(placements: Dict[int, Placement],
                     resolved) -> Dict[int, Placement]:
    """The assembly itself, at rest, among the placements the solver sees,
    when a constraint holds on to it."""
    if any(ASSEMBLY in (c.occ_a, c.occ_b) for c in resolved):
        placements[ASSEMBLY] = Placement()
    return placements


def next_name(doc, kind: str) -> str:
    title = {"plane": "Work Plane", "axis": "Work Axis",
             "point": "Work Point"}[kind]
    taken = {w.name for w in doc.work}
    n = 1
    while "%s%d" % (title, n) in taken:
        n += 1
    return "%s%d" % (title, n)


def add(doc, kind: str, base: str = "XY", on=None, offset: str = "0",
        name: str = "", mode: str = OFFSET, refs=None,
        angle: str = "0") -> WorkItem:
    item = WorkItem(id=doc._new_work_id(), kind=kind,
                    name=name or next_name(doc, kind), base=base, on=on,
                    offset=str(offset or "0"), mode=mode,
                    refs=[dict(r) for r in (refs or [])],
                    angle=str(angle or "0"))
    doc.work.append(item)
    world_frame(doc, item)
    return item


def remove(doc, item_id: int) -> List[str]:
    """Take a work item out, and what holds on to it: the constraints to it
    and the work items made from it.  Their names."""
    gone = {item_id}
    changed = True
    while changed:
        changed = False
        for w in doc.work:
            if w.id in gone:
                continue
            on_gone = (w.base.startswith("work:") and w.base[5:].isdigit()
                       and int(w.base[5:]) in gone)
            on_gone = on_gone or any(
                "work" in r and int(r["work"]) in gone for r in w.refs)
            if on_gone:
                gone.add(w.id)
                changed = True
    names = [w.name for w in doc.work if w.id in gone and w.id != item_id]
    doc.work = [w for w in doc.work if w.id not in gone]
    tags = {"work:%d" % g for g in gone}
    kept = []
    for c in doc.constraints:
        if any(end.occurrence == ASSEMBLY and end.text in tags
               for end in (c.a, c.b)):
            names.append(c.name)
            continue
        kept.append(c)
    doc.constraints = kept
    return names
