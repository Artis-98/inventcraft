"""Comments pinned to faces: what people say about a model, on the model.

A comment sits on a face, an edge or a corner of a part, or of a component
of an assembly, and follows it: what is kept is a reference to it
(naming.ShapeRef) and how far from its middle the pin was put. A comment
without a place is about the whole document. Each has replies and is open
until somebody marks it done; who said it is the name in Application
Options, or the agent's.

They are saved in the document, so they travel with the file, and through
git with everything else.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

Point = Tuple[float, float, float]
MOST = 4000             # characters in one comment


@dataclass
class Comment:
    id: int = 0
    by: str = ""
    at: float = 0.0
    text: str = ""
    refs: List[Dict[str, Any]] = field(default_factory=list)
    # which component of an assembly it is on; 0 for the document's own body
    component: int = 0
    # from the middle of what it is on to where the pin was put
    offset: List[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    done: bool = False
    done_by: str = ""
    replies: List[Dict[str, Any]] = field(default_factory=list)
    # worked out, never saved
    point: Optional[Point] = None
    lost: bool = False
    number: int = 0

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"id": self.id, "by": self.by,
                               "at": round(self.at), "text": self.text}
        if self.refs:
            out["refs"] = [dict(r) for r in self.refs]
            out["offset"] = [round(float(v), 4) for v in self.offset]
        if self.component:
            out["component"] = self.component
        if self.done:
            out["done"] = True
            out["done_by"] = self.done_by
        if self.replies:
            out["replies"] = [dict(r) for r in self.replies]
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Comment":
        return cls(
            id=int(data.get("id", 0)), by=str(data.get("by", "")),
            at=float(data.get("at", 0) or 0), text=str(data.get("text", "")),
            refs=[dict(r) for r in data.get("refs") or []],
            component=int(data.get("component", 0) or 0),
            offset=[float(v) for v in
                    (data.get("offset") or [0.0, 0.0, 0.0])][:3],
            done=bool(data.get("done", False)),
            done_by=str(data.get("done_by", "")),
            replies=[{"by": str(r.get("by", "")),
                      "at": float(r.get("at", 0) or 0),
                      "text": str(r.get("text", ""))}
                     for r in data.get("replies") or []
                     if isinstance(r, dict)])


def read(data: Any) -> List[Comment]:
    return [Comment.from_dict(c) for c in data or [] if isinstance(c, dict)]


def written(document: Any) -> Dict[str, Any]:
    """What goes in the file: nothing at all when there are none."""
    held = getattr(document, "comments", None)
    return {"comments": [c.to_dict() for c in held]} if held else {}


def _words(text: Any) -> str:
    text = str(text or "").strip()
    if not text:
        raise ValueError("a comment needs words")
    return text[:MOST]


def _near(shape: Any, point: Sequence[float]) -> Point:
    """The place on a shape nearest a point, so a pin stays on it."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape
    from OCP.gp import gp_Pnt

    probe = BRepExtrema_DistShapeShape(
        BRepBuilderAPI_MakeVertex(gp_Pnt(*point)).Vertex(), shape)
    if not probe.IsDone() or probe.NbSolution() < 1:
        return tuple(point)
    p = probe.PointOnShape2(1)
    return (p.X(), p.Y(), p.Z())


def add(document: Any, text: str, by: str = "", on: Any = None,
        component: int = 0, at: Optional[Sequence[float]] = None) -> Comment:
    """Say something: ``on`` a face, edge or corner of the body, or of the
    component's own body, ``at`` a point of it (its middle when left out)."""
    from . import kernel
    from .annotations import capture

    c = Comment(by=str(by or "").strip()[:80], at=time.time(),
                text=_words(text), component=int(component or 0))
    if on is not None:
        body = _body(document, c.component)
        c.refs, _kinds = capture(body, [on])
        if not c.refs:
            raise ValueError("a comment goes on a face, an edge or a corner")
        middle = kernel.shape_centre(on)
        if at is None:
            at = _near(on, middle)
        c.offset = [float(at[i]) - middle[i] for i in range(3)]
    c.id = document.new_id()
    document.comments.append(c)
    document.modified = True
    return c


def reply(document: Any, comment: Comment, text: str, by: str = "") -> None:
    comment.replies.append({"by": str(by or "").strip()[:80],
                            "at": float(round(time.time())),
                            "text": _words(text)})
    document.modified = True


def settle(document: Any, comment: Comment, done: bool, by: str = "") -> None:
    comment.done = bool(done)
    comment.done_by = str(by or "").strip()[:80] if done else ""
    document.modified = True


def _body(document: Any, component: int) -> Any:
    if not component:
        return getattr(document, "shape", None)
    occurrence = document.occurrence(component)
    return occurrence.shape if occurrence is not None else None


def place(document: Any) -> List[Comment]:
    """Number them and work out where each pin is now. One whose face is
    gone has no place, and says so (``lost``)."""
    from . import kernel
    from .naming import ShapeRef

    held = getattr(document, "comments", None) or []
    for i, c in enumerate(held):
        c.number, c.point, c.lost = i + 1, None, False
        if not c.refs:
            continue
        try:
            body = _body(document, c.component)
            on = ShapeRef.from_dict(c.refs[0]).rebind(body)
            middle = kernel.shape_centre(on)
            point = _near(on, [middle[k] + c.offset[k] for k in range(3)])
            if c.component:
                point = document.occurrence(
                    c.component).placement.apply_point(point)
            c.point = tuple(point)
        except Exception:                               # noqa: BLE001
            c.lost = True
    return held


def when(stamp: float) -> str:
    return time.strftime("%d %b %Y %H:%M", time.localtime(stamp)) \
        if stamp else ""
