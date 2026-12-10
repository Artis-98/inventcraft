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

    def to_dict(self) -> Dict[str, Any]:
        out = {"id": self.id, "kind": self.kind, "name": self.name,
               "base": self.base, "offset": self.offset,
               "visible": self.visible}
        if self.on is not None:
            out["on"] = self.on.to_dict()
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
                   visible=bool(data.get("visible", True)))

    def describe(self) -> str:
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


def world_frame(doc, item: WorkItem, depth: int = 0) -> Optional[Frame]:
    """Where a work item is in the assembly, as a constraint frame."""
    from .params import ExpressionError, evaluate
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
        name: str = "") -> WorkItem:
    item = WorkItem(id=doc._new_work_id(), kind=kind,
                    name=name or next_name(doc, kind), base=base, on=on,
                    offset=str(offset or "0"))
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
            if w.id not in gone and w.base.startswith("work:") \
                    and w.base[5:].isdigit() and int(w.base[5:]) in gone:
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
