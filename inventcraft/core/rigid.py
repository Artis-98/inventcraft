"""Components fixed together: several parts that move as one.

A group keeps where its members sit against each other. The solver sees
one of them, the first that is in; a constraint on any member holds the
whole group, and the rest are put where the first one leaves them.
Moving any member moves them all, and grounding one grounds them all.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from .constraints3d import Placement
from .leaves import compose, inverse


@dataclass
class RigidGroup:
    id: int = 0
    name: str = ""
    # each member and where it sits in the group's own space
    poses: Dict[int, Placement] = field(default_factory=dict)

    @property
    def members(self) -> List[int]:
        return list(self.poses)

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name,
                "poses": {str(k): p.to_dict() for k, p in
                          self.poses.items()}}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "RigidGroup":
        return cls(int(d.get("id", 0)), str(d.get("name", "")),
                   {int(k): Placement.from_dict(p) for k, p in
                    (d.get("poses") or {}).items()})


def group_of(doc, oid: int) -> Optional[RigidGroup]:
    return next((g for g in doc.rigid if oid in g.poses), None)


def fix_together(doc, ids: Sequence[int], name: str = "") -> RigidGroup:
    """Fix components to each other as they stand now. One that is in a
    group already brings that whole group along."""
    wanted: List[int] = []
    for oid in ids:
        held = group_of(doc, oid)
        for one in (held.members if held else [oid]):
            if one not in wanted:
                wanted.append(one)
    occs = [doc.occurrence(i) for i in wanted]
    if any(o is None for o in occs):
        raise ValueError("no such component")
    if len(occs) < 2:
        raise ValueError("pick two components or more to fix together")
    if any(o.follows or o.pattern for o in occs):
        raise ValueError("a frame that follows its skeleton, or a copy in "
                         "a pattern, already has something placing it")
    doc.rigid = [g for g in doc.rigid
                 if not any(i in g.poses for i in wanted)]
    group = RigidGroup(doc.new_id(), name or _name(doc),
                       {o.id: o.placement.copy() for o in occs})
    still = any(o.grounded for o in occs)
    for o in occs:
        o.grounded = still
    doc.rigid.append(group)
    doc.__dict__.setdefault("_rigid_at", {})[occs[0].id] = \
        occs[0].placement.copy()
    doc.modified = True
    return group


def _name(doc) -> str:
    n, taken = 1, {g.name for g in doc.rigid}
    while "Fixed Together:%d" % n in taken:
        n += 1
    return "Fixed Together:%d" % n


def release(doc, group: RigidGroup) -> None:
    doc.rigid = [g for g in doc.rigid if g is not group]
    doc.modified = True


def forget(doc, oid: int) -> None:
    """A component is going: its group goes on without it."""
    for g in list(doc.rigid):
        g.poses.pop(oid, None)
        if len(g.poses) < 2:
            doc.rigid.remove(g)


def holds(doc) -> Dict[int, Tuple[int, Placement]]:
    """member -> (the member the solver moves, where it sits from that
    one), for every member but those the solver moves themselves."""
    out: Dict[int, Tuple[int, Placement]] = {}
    for g in doc.rigid:
        live = [i for i in g.poses if doc.occurrence(i) is not None
                and not doc.occurrence(i).suppressed]
        for i in live[1:]:
            out[i] = (live[0], compose(inverse(g.poses[live[0]]),
                                       g.poses[i]))
    return out


def _same(a: Placement, b: Placement) -> bool:
    return float(np.abs(np.subtract(a.position, b.position)).max()) < 1e-6 \
        and float(np.abs(a.matrix() - b.matrix()).max()) < 1e-7


def follow_moves(doc) -> None:
    """Before a solve: a member that was put somewhere else takes the
    group with it."""
    last = doc.__dict__.setdefault("_rigid_at", {})
    taken = set()
    for i, (lead, pose) in holds(doc).items():
        head, one = doc.occurrence(lead), doc.occurrence(i)
        if one.grounded != head.grounded:
            head.grounded = one.grounded = head.grounded or one.grounded
        if lead in last and lead not in taken and _same(last[lead], head.placement) \
                and not _same(compose(head.placement, pose), one.placement):
            head.placement = compose(one.placement, inverse(pose))
            last[lead] = head.placement.copy()
            taken.add(lead)


def place(doc) -> None:
    """After a solve: the rest of each group goes where its first is."""
    last = doc.__dict__.setdefault("_rigid_at", {})
    for i, (lead, pose) in holds(doc).items():
        head = doc.occurrence(lead)
        doc.occurrence(i).placement = compose(head.placement, pose)
        last[lead] = head.placement.copy()


def redirect(doc, resolved: List[Any]) -> List[Any]:
    """Constraints on members, said of the member the solver moves. One
    between two of a group has nothing to do."""
    held = holds(doc)
    if not held:
        return resolved

    def said(frame, pose: Placement):
        return replace(frame, origin=pose.apply_point(frame.origin),
                       direction=pose.apply_direction(frame.direction))
    def turned(c, side: int, pose: Placement):
        """A joint's own directions, the one on this side said again."""
        if c.across is None:
            return None
        ways = list(c.across)
        ways[side] = tuple(pose.apply_direction(ways[side]))
        return tuple(ways)
    out = []
    for c in resolved:
        a, b = held.get(c.occ_a), held.get(c.occ_b)
        if a:
            c = replace(c, occ_a=a[0], frame_a=said(c.frame_a, a[1]),
                        about=tuple(a[1].apply_direction(c.about))
                        if c.about else None, across=turned(c, 0, a[1]))
        if b:
            c = replace(c, occ_b=b[0], frame_b=said(c.frame_b, b[1]),
                        across=turned(c, 1, b[1]))
        if c.occ_a != c.occ_b:
            out.append(c)
    return out
