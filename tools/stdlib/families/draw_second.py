"""What the pneumatic and machine part families draw their backbones with:
sketches held by dimensions that are written in the part's parameters, so
putting another row in moves everything to where it belongs."""
from __future__ import annotations

import csv
import math
import os
import sys
from typing import Dict, List, Sequence, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import (  # noqa: E402
    CUT, JOIN, ExtrudeFeature, RevolveFeature, SketchFeature, WorkPlaneFeature)
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402

FOLDER = os.path.join(ROOT, "inventcraft", "stdlib", "families")
CORNERS = ((-1, -1), (1, -1), (1, 1), (-1, 1))


class Drawing(Sketch):
    """A sketch about the origin.  Sizes are expressions; where a thing is
    drawn at first only says which side of the origin it is on."""

    def __init__(self, plane: SketchPlane, name: str, part: "Backbone"):
        super().__init__(plane, name)
        self.part = part
        self.origin = self.add_point(0.0, 0.0)
        self.add_constraint("fix", points=[self.origin])

    def _at(self, point: int, x: str, y: str) -> None:
        for kind, text in (("distance_x", x), ("distance_y", y)):
            value = self.part.value(text)
            if abs(value) < 1e-9:
                self.add_constraint(
                    "vertical" if kind == "distance_x" else "horizontal",
                    points=[self.origin, point])
            else:
                size = text[1:] if text.startswith("-") else text
                # measured from the first point to the second, with its sign
                ends = [self.origin, point] if value > 0 \
                    else [point, self.origin]
                self.add_constraint(kind, points=ends,
                                    value=abs(value), expression=size)

    def point(self, x: str, y: str) -> int:
        """A point at (x, y); a leading minus is the other side."""
        pid = self.add_point(self.part.value(x), self.part.value(y))
        self._at(pid, x, y)
        return pid

    def circle(self, diameter: str, x: str = "0", y: str = "0") -> None:
        value = self.part.value(diameter)
        eid = self.add_circle((self.part.value(x), self.part.value(y)),
                              value / 2.0)
        centre = self.entities[eid].points[0]
        if x == "0" and y == "0":
            self.add_constraint("coincident", points=[self.origin, centre])
        else:
            self._at(centre, x, y)
        self.add_constraint("diameter", entities=[eid], value=value,
                            expression=diameter)

    def corners(self, spacing: str, diameter: str) -> None:
        """Four holes on a square."""
        for x, y in CORNERS:
            self.circle(diameter, ("-" if x < 0 else "") + "(%s)/2" % spacing,
                        ("-" if y < 0 else "") + "(%s)/2" % spacing)

    def outline(self, points: Sequence[Tuple[str, str]]) -> None:
        ids = [self.point(x, y) for x, y in points]
        for i, pid in enumerate(ids):
            self.add_line_ids(pid, ids[(i + 1) % len(ids)])

    def slot(self, length: str, width: str, x: str) -> None:
        """A slot along X with round ends, its middle at (x, 0)."""
        half, r = "((%s) - (%s))/2" % (length, width), "(%s)/2" % width
        value = self.part.value
        ends = []
        for sign, turn in (("-", math.pi / 2), ("+", -math.pi / 2)):
            at = "(%s) %s %s" % (x, sign, half)
            eid = self.add_arc((value(at), 0.0), value(r), turn,
                               turn + math.pi)
            centre, first, last = self.entities[eid].points
            self._at(centre, at, "0")
            for pid, up in ((first, sign == "-"), (last, sign == "+")):
                self._at(pid, at, r if up else "-" + r)
            ends.append((first, last))
        (left_up, left_low), (right_low, right_up) = ends
        self.add_line_ids(right_up, left_up)
        self.add_line_ids(left_low, right_low)

    def rectangle(self, width: str, height: str) -> None:
        w, h = "(%s)/2" % width, "(%s)/2" % height
        self.outline([("-" + w, "-" + h), (w, "-" + h), (w, h), ("-" + w, h)])


class Backbone:
    def __init__(self) -> None:
        self.doc = Document()

    def param(self, name: str, value: object, comment: str = "") -> None:
        self.doc.params.add(name, str(value), comment=comment)

    def value(self, text: str) -> float:
        return float(self.doc.params.eval(text))

    def plane(self, name: str, offset: str, base: str = "XY") -> str:
        self.doc.add_feature(WorkPlaneFeature(name=name, base=base,
                                              offset=offset))
        return name

    def drawing(self, name: str, plane: str = "XY") -> Drawing:
        """``plane``: XY, XZ, YZ, or a work plane made before."""
        from inventcraft.core.features import STANDARD_PLANES
        here = STANDARD_PLANES.get(plane)
        if here is None:
            work = next(f for f in self.doc.features if f.name == plane)
            base = STANDARD_PLANES[work.base]
            d = self.value(work.offset)
            here = SketchPlane(tuple(o + n * d for o, n in zip(
                base.origin, base.normal)), base.normal, base.xdir, plane)
        out = Drawing(SketchPlane(here.origin, here.normal, here.xdir,
                                  here.name), name + " Sketch", self)
        out.key = plane
        return out

    def extrude(self, name: str, drawing: Drawing, distance: str,
                operation: str = JOIN, down: bool = False,
                both: bool = False) -> None:
        held = SketchFeature(name=name + " Sketch")
        plain = Sketch.from_dict(drawing.to_dict())
        held.sketch, held.plane_ref = plain, drawing.key
        self.doc.add_feature(held)
        solid = ExtrudeFeature(name=name)
        solid.sketch_id = held.id
        solid.distance = distance
        solid.operation = operation
        solid.reversed = down
        if both:
            solid.extent = "symmetric"
        self.doc.add_feature(solid)

    def revolve(self, name: str, drawing: Drawing) -> None:
        """A half section on XZ, all of it at X above 0, turned about Z."""
        held = SketchFeature(name=name + " Sketch")
        held.sketch = Sketch.from_dict(drawing.to_dict())
        held.plane_ref = drawing.key
        self.doc.add_feature(held)
        solid = RevolveFeature(name=name)
        solid.sketch_id = held.id
        solid.axis = "Y"
        self.doc.add_feature(solid)

    def cut(self, name: str, drawing: Drawing, distance: str,
            down: bool = False, both: bool = False) -> None:
        self.extrude(name, drawing, distance, CUT, down, both)

    def save(self, family_id: str, notes: Dict[str, str],
             columns: List[str], rows: List[list],
             free: Sequence[str] = ()) -> None:
        report = self.doc.rebuild()
        if not report.ok:
            raise SystemExit("%s: %s" % (family_id, report.errors))
        # helpers of the drawing, no use to whoever places the part
        for f in self.doc.features:
            if f.type_name == "workplane":
                self.doc.set_plane_visible(f.name, False)
        os.makedirs(FOLDER, exist_ok=True)
        stem = os.path.join(FOLDER, family_id)
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6 import QtWidgets
        from inventcraft.ui import families_ui
        app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        # a fresh file: saving over one keeps the old beside it
        if os.path.exists(stem + ".icpart"):
            os.remove(stem + ".icpart")
        self.doc.save(stem + ".icpart",
                      thumbnail=families_ui.thumbnail(self.doc))
        del app
        with open(stem + ".csv", "w", encoding="utf-8", newline="") as fp:
            fp.write("# id: %s\n" % family_id)
            for key, text in notes.items():
                fp.write("# %s: %s\n" % (key, text))
            for line in free:
                fp.write("# free: %s\n" % line)
            out = csv.writer(fp, lineterminator="\n")
            out.writerow(["size"] + columns)
            for row in rows:
                if len(row) != len(columns) + 1:
                    raise SystemExit("%s: %s" % (family_id, row))
                out.writerow([("%g" % v) if isinstance(v, (int, float))
                              else v for v in row])
        print(stem, len(rows), "sizes")


def numbers(part: Backbone, columns: Sequence[str], row: Sequence) -> None:
    """A row's numbers as the part's parameters."""
    for name, value in zip(columns, row):
        if not isinstance(value, str) and ":" not in name:
            part.param(name, value)
