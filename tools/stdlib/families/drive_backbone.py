"""What the scripts of the linear motion and drive families share: drawing a
backbone whose every size is a named parameter, and writing its table.

A backbone has to come out right for a size ten times the one it was drawn
at, so every sketch point is dimensioned from the origin by an expression.
Then the sketch has one answer only, and it does not matter where its
points were before.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "inventcraft", "stdlib", "families")

from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (CUT, JOIN, ExtrudeFeature,  # noqa: E402
                                       PatternFeature, RevolveFeature,
                                       SketchFeature, WorkPlaneFeature)
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402

Point = Tuple[str, str]

# x along the part's Z and y outwards: half sections of round parts
SECTION = SketchPlane((0.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0),
                      name="XZ Plane")


class Backbone:
    def __init__(self, params: Sequence[Tuple[str, str]]) -> None:
        self.doc = Document()
        for name, expression in params:
            self.doc.params.add(name, str(expression))
        self.doc.params.evaluate_all()
        self.planes: Dict[str, Tuple[str, str]] = {}

    def value(self, expression: str) -> float:
        return float(self.doc.params.eval(expression))

    # ------------------------------------------------------ the sketch

    def _hold(self, sketch: Sketch, pid: int, x: str, y: str) -> None:
        """A point held where the expressions say, from the origin."""
        origin = sketch.ensure_origin_point()
        for text, kind, level in ((x, "distance_x", "vertical"),
                                  (y, "distance_y", "horizontal")):
            now = self.value(text)
            if text.strip() == "0":
                sketch.add_constraint(level, points=[origin, pid])
            elif now >= 0:
                sketch.add_constraint(kind, points=[origin, pid],
                                      value=now, expression=text)
            else:
                sketch.add_constraint(kind, points=[pid, origin],
                                      value=-now,
                                      expression="-(%s)" % text)

    def _point(self, sketch: Sketch, x: str, y: str) -> int:
        if x.strip() == y.strip() == "0":
            return sketch.ensure_origin_point()
        pid = sketch.add_point(self.value(x), self.value(y))
        self._hold(sketch, pid, x, y)
        return pid

    def outline(self, sketch: Sketch, points: Sequence[Point],
                arcs: Optional[Dict[int, Tuple[str, str, bool]]] = None
                ) -> List[int]:
        """A closed outline, its edges in order.  ``arcs``: from point i to
        the next one goes an arc about (x, y), against the clock when
        True."""
        from inventcraft.core.sketch import Entity

        ids = [self._point(sketch, x, y) for x, y in points]
        edges = []
        for i, a in enumerate(ids):
            b = ids[(i + 1) % len(ids)]
            if arcs and i in arcs:
                cx, cy, ccw = arcs[i]
                centre = self._point(sketch, cx, cy)
                c, p = sketch.points[centre], sketch.points[a]
                eid = sketch._new_id()
                ends = [a, b] if ccw else [b, a]
                sketch.entities[eid] = Entity(
                    eid, "arc", [centre] + ends,
                    radius=((c.x - p.x) ** 2 + (c.y - p.y) ** 2) ** 0.5)
                edges.append(eid)
            else:
                edges.append(sketch.add_line_ids(a, b))
        return edges

    def circle(self, sketch: Sketch, x: str, y: str, diameter: str) -> None:
        eid = sketch.add_circle((self.value(x), self.value(y)),
                                self.value(diameter) / 2.0)
        sketch.add_constraint("diameter", entities=[eid],
                              value=self.value(diameter),
                              expression=diameter)
        centre = sketch.entities[eid].points[0]
        if x.strip() == y.strip() == "0":
            sketch.add_constraint("coincident", points=[
                centre, sketch.ensure_origin_point()])
        else:
            self._hold(sketch, centre, x, y)

    # ---------------------------------------------------- the features

    def plane(self, name: str, base: str, offset: str) -> str:
        feature = WorkPlaneFeature(name=name)
        feature.base, feature.offset = base, offset
        self.doc.add_feature(feature)
        self.doc.hidden_planes.add(name)
        self.doc.hidden_planes.add(name)
        self.planes[name] = (base, offset)
        return name

    def sketch(self, name: str, plane: str = "XY") -> Sketch:
        from inventcraft.core.sketch import STANDARD_PLANES

        base, offset = self.planes.get(plane, (plane, "0"))
        there = STANDARD_PLANES[base]
        d = self.value(offset)
        return Sketch(SketchPlane(
            tuple(o + n * d for o, n in zip(there.origin, there.normal)),
            there.normal, there.xdir, name=there.name), name + " Sketch")

    def _held(self, name: str, sketch: Sketch, plane: str) -> SketchFeature:
        feature = SketchFeature(name=name + " Sketch")
        feature.sketch = sketch
        feature.plane_ref = plane
        self.doc.add_feature(feature)
        return feature

    def extrude(self, name: str, sketch: Sketch, distance: str,
                plane: str = "XY", operation: str = JOIN,
                down: bool = False) -> ExtrudeFeature:
        held = self._held(name, sketch, plane)
        solid = ExtrudeFeature(name=name)
        solid.sketch_id = held.id
        solid.distance = distance
        solid.operation = operation
        solid.reversed = down
        self.doc.add_feature(solid)
        return solid

    def revolve(self, name: str, points: Sequence[Point],
                operation: str = JOIN, arcs=None,
                about: Optional[int] = None) -> RevolveFeature:
        """Turned about Z from its half section, points (z, radius).  With
        ``about`` the points are (x, z) on XZ and it is turned about that
        edge of the outline."""
        solid = RevolveFeature(name=name)
        if about is None:
            sketch = Sketch(SECTION, name + " Sketch")
            self.outline(sketch, points, arcs)
            held = self._held(name, sketch, "")
            solid.axis = "X"
        else:
            sketch = self.sketch(name, "XZ")
            edges = self.outline(sketch, points, arcs)
            held = self._held(name, sketch, "XZ")
            solid.axis, solid.axis_entity = "entity", edges[about]
        solid.sketch_id = held.id
        solid.operation = operation
        self.doc.add_feature(solid)
        return solid

    def pattern(self, name: str, of, count: str, spacing: str = "",
                direction: str = "Z", flip: bool = False) -> PatternFeature:
        """Copies in a row, or all the way round Z without a spacing."""
        feature = PatternFeature(name=name)
        feature.parents = [of.id]
        feature.count1 = count
        if spacing:
            feature.dir1, feature.spacing1 = direction, spacing
            feature.flip1 = flip
        else:
            feature.mode, feature.axis = "circular", "Z"
        self.doc.add_feature(feature)
        return feature

    def face(self, name: str, normal=(0.0, 0.0, -1.0)) -> None:
        """A mounting face at the origin given a name.  A port is saved
        where it is and does not move with a size, so only what stays put
        in every size gets one; bores and shafts are found on the solid."""
        from inventcraft.core.ports import FACE, Port

        self.doc.ports.append(Port(name, FACE, (0.0, 0.0, 0.0), normal, 0.0))

    # --------------------------------------------------------- writing

    def save(self, family: str) -> None:
        self.doc.rebuild()
        wrong = self.doc.params.errors + [
            "%s: %s" % (f.name, f.error) for f in self.doc.features if f.error]
        if wrong:
            raise SystemExit("%s: %s" % (family, "; ".join(wrong)))
        from inventcraft.ui import families_ui

        path = os.path.join(OUT, family + ".icpart")
        if os.path.exists(path):        # no OldVersions in the library
            os.remove(path)
        self.doc.save(path, thumbnail=families_ui.thumbnail(self.doc))


def _text(value) -> str:
    if isinstance(value, float):
        return "%.10g" % value
    return str(value)


def table(family: str, head: Sequence[Tuple[str, str]],
          columns: Sequence[str], rows: Sequence[Sequence]) -> None:
    lines: List[str] = ["# %s: %s" % pair for pair in
                        [("id", family)] + list(head)]
    lines.append(",".join(["size"] + list(columns)))
    for row in rows:
        if len(row) != len(columns) + 1:
            raise SystemExit("%s: %s has %d values" % (family, row[0],
                                                       len(row)))
        lines.append(",".join(_text(v) for v in row))
    with open(os.path.join(OUT, family + ".csv"), "w", encoding="utf-8",
              newline="\n") as fp:
        fp.write("\n".join(lines) + "\n")


__all__ = ["Backbone", "table", "CUT", "JOIN", "SECTION"]
