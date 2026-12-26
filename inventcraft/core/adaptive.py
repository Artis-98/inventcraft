"""Adaptive parts: a sketch that follows another part's geometry.

Edited in place, a part can project an edge of the part beside it onto one
of its sketches, the way Inventor does.  The part stays a part: its sketch
holds the projected lines as ordinary geometry, and opened on its own it
shows them where they last were.  What ties them to the other part lives in
the assembly, which is the only place both parts and where each one sits
are known: an AdaptiveLink names the sketch's projection, the part it came
from, and the edge on that part.

Every time the assembly is built, each live link finds its edge on the
source part again, carries it from where that part sits to where the
target part sits, flattens it onto the sketch, and moves the projected
lines there.  The target part is then built again, so a hole projected off
a plate follows the plate.  Turning a link's adaptive flag off freezes it
where it is, as does deleting the source: nothing breaks, the geometry
simply stops moving.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

# the projection record's source, as the part file stores it: the link it
# belongs to is in the assembly, so a part opened on its own keeps the
# lines where they are rather than looking for an edge it cannot reach
ADAPTIVE_KEY = "adaptive"


@dataclass
class AdaptiveLink:
    """One sketch projection in one part, following an edge of another."""

    id: int = 0
    target: int = 0          # the occurrence whose part holds the sketch
    feature: int = 0         # the sketch feature, in that part
    record: int = 0          # its projection record
    source: int = 0          # the occurrence the edge belongs to
    ref: Dict[str, Any] = field(default_factory=dict)   # ShapeRef, part frame
    adaptive: bool = True
    # "sketch": a projection follows an edge; "extent": an extrusion's To
    # follows a face (GitHub #49), and ``record`` is unused; "next": its
    # To Next stops at the parts round it, and ``source`` and ``ref`` are
    # unused; "derive": a derived part is the source as it stands there,
    # ``record`` and ``ref`` unused
    kind: str = "sketch"
    # filled in by an update
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "target": self.target, "feature": self.feature,
                "record": self.record, "source": self.source,
                "ref": dict(self.ref), "adaptive": self.adaptive,
                **({"kind": self.kind} if self.kind != "sketch" else {})}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "AdaptiveLink":
        return cls(id=int(data.get("id", 0)),
                   target=int(data.get("target", 0)),
                   feature=int(data.get("feature", 0)),
                   record=int(data.get("record", 0)),
                   source=int(data.get("source", 0)),
                   ref=dict(data.get("ref") or {}),
                   adaptive=bool(data.get("adaptive", True)),
                   kind=str(data.get("kind", "sketch")))


def is_adaptive_source(source: Optional[Dict[str, Any]]) -> bool:
    return bool(source) and ADAPTIVE_KEY in source


def to_part_frame(picked, source_placement, target_placement):
    """An edge as drawn in the target part's frame, back in the source
    part's own frame, where it can be found on that part's body."""
    there = target_placement.location().Inverted().Multiplied(
        source_placement.location())
    return picked.Located(there.Inverted().Multiplied(picked.Location()))


def in_target_frame(edge, source_placement, target_placement):
    """An edge of the source part, carried to where the target part sees
    it."""
    there = target_placement.location().Inverted().Multiplied(
        source_placement.location())
    return edge.Moved(there)


def _snapshot(sketch, record) -> List[float]:
    out: List[float] = []
    for eid in record.entities:
        entity = sketch.entities.get(eid)
        if entity is None:
            continue
        for pid in entity.points:
            point = sketch.points.get(pid)
            if point is not None:
                out += [point.x, point.y]
        out.append(float(getattr(entity, "radius", 0.0) or 0.0))
    return out


def update(assembly, open_part: Callable[[str], Any]) -> List[Any]:
    """Bring every live link up to date.  Returns the part documents that
    changed, built again, for the assembly to place afresh."""
    from . import kernel
    from .features import SketchFeature, _reshape
    from .naming import ShapeRef

    changed: List[Any] = []
    gone: List[Any] = []
    for link in getattr(assembly, "adaptive", None) or []:
        link.error = ""
        if not link.adaptive:
            continue
        target = assembly.occurrence(link.target)
        source = assembly.occurrence(link.source)
        if target is None or target.suppressed:
            continue
        if link.kind != "next" and (source is None or source.suppressed
                                    or source.shape is None):
            link.error = "its source is gone; frozen where it was"
            continue
        path = assembly.component_path(target)
        if not path:
            continue
        try:
            document = open_part(path)
        except Exception as exc:
            link.error = "cannot open %s: %s" % (target.label, exc)
            continue
        feature = document.feature(link.feature) \
            if document is not None and hasattr(document, "feature") else None
        if link.kind == "next":
            outcome = _update_next(link, assembly, target, document, feature)
            if outcome == "gone":
                gone.append(link)
            elif outcome == "changed" and document not in changed:
                document.modified = True
                changed.append(document)
            continue
        if link.kind == "derive":
            outcome = _update_derive(link, assembly, feature, document,
                                     source, target)
            if outcome == "gone":
                gone.append(link)
            elif outcome == "changed" and document not in changed:
                document.modified = True
                changed.append(document)
            continue
        if link.kind == "extent":
            outcome = _update_extent(link, feature, source, target)
            if outcome == "gone":
                gone.append(link)
            elif outcome == "changed" and document not in changed:
                document.modified = True
                changed.append(document)
            continue
        if not isinstance(feature, SketchFeature):
            gone.append(link)       # the sketch was deleted: nothing to move
            continue
        sketch = feature.sketch
        record = next((r for r in sketch.projections
                       if r.id == link.record), None)
        if record is None:
            gone.append(link)       # the lines were deleted, or undone
            continue
        try:
            reference = ShapeRef.from_dict(link.ref)
            edge = reference.rebind(source.shape)
        except Exception:
            edge = None
        if edge is None:
            link.error = ("the edge on %s cannot be found; frozen where it "
                          "was" % source.label)
            record.stale = True
            continue
        link.ref = reference.to_dict()
        try:
            cast = kernel.project_to_plane(
                in_target_frame(edge, source.placement, target.placement),
                sketch.plane)
        except Exception:
            cast = None
        before = _snapshot(sketch, record)
        if not cast or not _reshape(sketch, record, cast):
            link.error = "the edge no longer projects the same way"
            record.stale = True
            continue
        record.stale = False
        after = _snapshot(sketch, record)
        if len(before) == len(after) and all(
                math.isclose(a, b, abs_tol=1e-9)
                for a, b in zip(before, after)):
            continue
        document.modified = True
        if document not in changed:
            changed.append(document)
    if gone:
        assembly.adaptive = [link for link in assembly.adaptive
                             if link not in gone]
    for document in changed:
        document.rebuild()
    return changed


def _update_extent(link: AdaptiveLink, feature, source, target) -> str:
    """An extrusion's To on another part's face, brought up to date:
    "gone" when the extrusion or its To went, "changed" when the face
    moved or changed, "" otherwise."""
    from .naming import ShapeRef

    if feature is None or not hasattr(feature, "set_outside_face") \
            or not feature.to_outside:
        return "gone"
    try:
        reference = ShapeRef.from_dict(link.ref)
        face = reference.rebind(source.shape)
    except Exception:                                       # noqa: BLE001
        face = None
    if face is None:
        link.error = ("the face on %s cannot be found; frozen where it was"
                      % source.label)
        return ""
    link.ref = reference.to_dict()
    there = in_target_frame(face, source.placement, target.placement)
    before = feature.outside_face()
    if before is not None and _same_place(before, there):
        return ""
    feature.set_outside_face(there, source.label)
    return "changed"


def _update_derive(link: AdaptiveLink, assembly, feature, document, source,
                   target) -> str:
    """A derived part brought up to date with the part it comes from, as
    that is now and where it stands: "gone" when the feature went or its
    link was broken, "changed" when anything moved, "" otherwise."""
    from . import derive

    if getattr(feature, "type_name", "") != "derive" or not feature.source:
        return "gone"
    if feature.held or feature.suppressed:
        return ""
    path = assembly.component_path(source)
    if not path:
        return ""
    try:
        return "changed" if derive.from_occurrence(
            feature, document, source, target, path) else ""
    except Exception as exc:                                # noqa: BLE001
        link.error = "%s; left as it was" % exc
        return ""


def next_obstacles(assembly, target, document, feature):
    """The parts round ``target`` an extrusion's To Next could run into,
    moved into its frame, as one compound; None when there are none.

    Those beside the sketch's outline, carried both ways along its normal:
    a box test, so a part only near the line may come along too, which
    costs a little file and nothing else."""
    from . import kernel

    sketches = document.all_sketches() if hasattr(document,
                                                  "all_sketches") else {}
    sketch = sketches.get(feature.sketch_id)
    if sketch is None:
        made = document.feature(feature.sketch_id)
        sketch = getattr(made, "sketch", None)
    if sketch is None or not sketch.points:
        return None
    n = sketch.plane.normal
    far = 1.0e5
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for point in sketch.points.values():
        p = sketch.plane.to_3d(point.x, point.y)
        for k in (-far, far):
            for i in range(3):
                v = p[i] + n[i] * k
                lo[i], hi[i] = min(lo[i], v), max(hi[i], v)
    found = []
    for occurrence in assembly.occurrences:
        if occurrence.id == target.id or occurrence.suppressed \
                or not occurrence.visible or occurrence.shape is None:
            continue
        shape = in_target_frame(occurrence.shape, occurrence.placement,
                                target.placement)
        try:
            box = kernel.bounding_box(shape)
        except Exception:                                   # noqa: BLE001
            continue
        if all(box[i] <= hi[i] + 1e-6 and box[i + 3] >= lo[i] - 1e-6
               for i in range(3)):
            found.extend(kernel.explore(shape, kernel.TopAbs_SOLID))
    return kernel.compound(found) if found else None


def _update_next(link: AdaptiveLink, assembly, target, document,
                 feature) -> str:
    """An extrusion's To Next brought up to date with the parts round it."""
    if feature is None or not getattr(feature, "next_others", False):
        return "gone"
    shape = next_obstacles(assembly, target, document, feature)
    before = feature.next_obstacles()
    if shape is None and before is None:
        return ""
    if shape is not None and before is not None and _same_place(
            shape, before) and len(_solids(shape)) == len(_solids(before)):
        return ""
    feature.set_next_obstacles(shape)
    return "changed"


def _solids(shape):
    from . import kernel
    return kernel.explore(shape, kernel.TopAbs_SOLID)


def _same_place(a, b) -> bool:
    """Two faces where nothing tells them apart: the same size, the same
    middle and the same box."""
    from . import kernel
    try:
        box_a, box_b = kernel.bounding_box(a), kernel.bounding_box(b)
        mid_a, mid_b = kernel.shape_centre(a), kernel.shape_centre(b)
    except Exception:                                       # noqa: BLE001
        return False
    return all(math.isclose(x, y, abs_tol=1e-7)
               for x, y in zip(list(box_a) + list(mid_a),
                               list(box_b) + list(mid_b)))


def links_for(assembly, occurrence_id: int) -> List[AdaptiveLink]:
    """The links a component takes part in, either end."""
    return [link for link in getattr(assembly, "adaptive", None) or []
            if occurrence_id in (link.target, link.source)]
