"""Minimal DXF writer, enough to hand a flat face to a laser or router.

OpenCASCADE has no DXF exporter in these bindings, so this writes AutoCAD
R12 ASCII directly: LINE, CIRCLE, ARC and LWPOLYLINE are all a 2D profile
needs, and R12 is the dialect every CAM package still reads.

A face is flattened onto its own plane first, so the DXF comes out in true
size with the face's own origin at 0,0 - which is what you want when the
face was never parallel to a world plane.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_CurveType
from OCP.TopAbs import TopAbs_EDGE, TopAbs_REVERSED
from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Shape

from . import kernel
from .kernel import KernelError
from .sketch import SketchPlane

DEFLECTION = 0.01          # mm, how finely splines are approximated


def _pair(code: int, value: Any) -> str:
    return "%d\n%s\n" % (code, value)


# AutoCAD's own codes for the drawing symbols, which every reader and every
# font draws, where the characters themselves often come out as "?"
_SYMBOLS = {"⌀": "%%c", "°": "%%d", "±": "%%p"}


def acad_text(text: str) -> str:
    """Drawing symbols as AutoCAD writes them: %%c diameter, %%d degree,
    %%p plus or minus."""
    return "".join(_SYMBOLS.get(ch, ch) for ch in text)


def ascii_text(text: str) -> str:
    """Anything past ASCII as AutoCAD's \\U+XXXX escape, for R12 DXF."""
    return "".join(ch if ord(ch) < 128 else "\\U+%04X" % ord(ch)
                   for ch in text)


class DxfDocument:
    """Accumulates R12 entities, then renders the whole file."""

    def __init__(self, units: str = "mm") -> None:
        self.entities: List[str] = []
        self.units = units
        self.min = [1e18, 1e18]
        self.max = [-1e18, -1e18]
        # every layer written has to be declared, or strict readers reject
        # the file rather than inventing the layer
        self.layers: List[str] = ["0"]
        # the same entities as plain tuples, for the DWG writer
        self.items: List[tuple] = []

    def _layer(self, name: str) -> str:
        if name not in self.layers:
            self.layers.append(name)
        return name

    # -- bookkeeping --------------------------------------------------------

    def _touch(self, x: float, y: float) -> None:
        self.min[0] = min(self.min[0], x)
        self.min[1] = min(self.min[1], y)
        self.max[0] = max(self.max[0], x)
        self.max[1] = max(self.max[1], y)

    # -- entities -----------------------------------------------------------

    def line(self, a: Sequence[float], b: Sequence[float],
             layer: str = "0") -> None:
        self._touch(*a)
        self._touch(*b)
        self.items.append(("line", layer, (a[0], a[1]), (b[0], b[1])))
        self.entities.append(
            _pair(0, "LINE") + _pair(8, self._layer(layer))
            + _pair(10, "%.6f" % a[0]) + _pair(20, "%.6f" % a[1])
            + _pair(30, "0.0")
            + _pair(11, "%.6f" % b[0]) + _pair(21, "%.6f" % b[1])
            + _pair(31, "0.0"))

    def text(self, at: Sequence[float], height: float, content: str,
             layer: str = "0", align: str = "left",
             turn: float = 0.0) -> None:
        """An R12 TEXT entity, placed by its baseline, ``turn`` degrees
        anticlockwise.

        Written as one entity per line: R12 has no multi-line text, and a
        reader that meets a newline inside a TEXT string does something
        different in every application.
        """
        content = (content or "").replace(chr(13), "")
        if not content:
            return
        justify = {"left": 0, "centre": 1, "center": 1, "right": 2}.get(
            align, 0)
        down = (math.sin(math.radians(turn)), -math.cos(math.radians(turn)))
        for index, piece in enumerate(content.split(chr(10))):
            if not piece:
                continue
            step = index * height * 1.6
            x, y = at[0] + down[0] * step, at[1] + down[1] * step
            piece = acad_text(piece)
            self._touch(x, y)
            self._touch(x + height * 0.7 * len(piece), y + height)
            body = (_pair(0, "TEXT") + _pair(8, self._layer(layer))
                    + _pair(10, "%.6f" % x) + _pair(20, "%.6f" % y)
                    + _pair(30, "0.0") + _pair(40, "%.6f" % height)
                    + _pair(1, ascii_text(piece)))
            if turn:
                body += _pair(50, "%.6f" % (turn % 360.0))
            if justify:
                # a justified TEXT needs its alignment point as well, or the
                # code 72 is quietly ignored
                body += (_pair(72, justify)
                         + _pair(11, "%.6f" % x) + _pair(21, "%.6f" % y)
                         + _pair(31, "0.0"))
            self.entities.append(body)
            self.items.append(("text", layer, (x, y), height, piece,
                               justify, math.radians(turn % 360.0)))

    def solid(self, points: Sequence[Sequence[float]],
              layer: str = "0") -> None:
        """A filled triangle or four sided shape: an arrowhead, say."""
        pts = [(p[0], p[1]) for p in points][:4]
        if len(pts) < 3:
            return
        for p in pts:
            self._touch(*p)
        # SOLID's corners run 1, 2, 4, 3: a quad is given as a bow tie
        corners = (pts + [pts[2]])[:4] if len(pts) == 3 else [
            pts[0], pts[1], pts[3], pts[2]]
        body = _pair(0, "SOLID") + _pair(8, self._layer(layer))
        for i, p in enumerate(corners):
            body += _pair(10 + i, "%.6f" % p[0]) + _pair(20 + i,
                                                         "%.6f" % p[1])
            body += _pair(30 + i, "0.0")
        self.entities.append(body)
        self.items.append(("solid", layer, corners))

    def circle(self, centre: Sequence[float], radius: float,
               layer: str = "0") -> None:
        self._touch(centre[0] - radius, centre[1] - radius)
        self._touch(centre[0] + radius, centre[1] + radius)
        self.items.append(("circle", layer, (centre[0], centre[1]), radius))
        self.entities.append(
            _pair(0, "CIRCLE") + _pair(8, self._layer(layer))
            + _pair(10, "%.6f" % centre[0]) + _pair(20, "%.6f" % centre[1])
            + _pair(30, "0.0") + _pair(40, "%.6f" % radius))

    def arc(self, centre: Sequence[float], radius: float,
            start_deg: float, end_deg: float, layer: str = "0") -> None:
        self._touch(centre[0] - radius, centre[1] - radius)
        self._touch(centre[0] + radius, centre[1] + radius)
        self.items.append(("arc", layer, (centre[0], centre[1]), radius,
                           start_deg, end_deg))
        self.entities.append(
            _pair(0, "ARC") + _pair(8, self._layer(layer))
            + _pair(10, "%.6f" % centre[0]) + _pair(20, "%.6f" % centre[1])
            + _pair(30, "0.0") + _pair(40, "%.6f" % radius)
            + _pair(50, "%.6f" % (start_deg % 360.0))
            + _pair(51, "%.6f" % (end_deg % 360.0)))

    def ellipse(self, centre: Sequence[float], rx: float, ry: float,
                turn_deg: float, start_deg: float, end_deg: float,
                layer: str = "0") -> None:
        """An ELLIPSE: its long axis rx turned turn_deg, from its own
        parameter start_deg to end_deg."""
        reach = max(rx, ry)
        self._touch(centre[0] - reach, centre[1] - reach)
        self._touch(centre[0] + reach, centre[1] + reach)
        t = math.radians(turn_deg)
        whole = abs(end_deg - start_deg) >= 360.0 - 1e-9
        a = 0.0 if whole else math.radians(start_deg) % (2 * math.pi)
        b = 2 * math.pi if whole else math.radians(end_deg) % (2 * math.pi)
        self.items.append(("ellipse", layer, (centre[0], centre[1]),
                           (rx * math.cos(t), rx * math.sin(t)),
                           ry / rx if rx else 1.0, a, b))
        self.entities.append(
            _pair(0, "ELLIPSE") + _pair(8, self._layer(layer))
            + _pair(100, "AcDbEntity") + _pair(100, "AcDbEllipse")
            + _pair(10, "%.6f" % centre[0]) + _pair(20, "%.6f" % centre[1])
            + _pair(30, "0.0")
            + _pair(11, "%.6f" % (rx * math.cos(t)))
            + _pair(21, "%.6f" % (rx * math.sin(t))) + _pair(31, "0.0")
            + _pair(40, "%.6f" % (ry / rx if rx else 1.0))
            + _pair(41, "%.6f" % a) + _pair(42, "%.6f" % b))

    def polyline(self, points: Sequence[Sequence[float]], closed: bool = False,
                 layer: str = "0") -> None:
        points = [p for p in points]
        if len(points) < 2:
            return
        for p in points:
            self._touch(p[0], p[1])
        self.items.append(("lwpolyline", layer,
                           [(p[0], p[1]) for p in points], closed))
        body = (_pair(0, "LWPOLYLINE") + _pair(8, self._layer(layer))
                + _pair(100, "AcDbEntity") + _pair(100, "AcDbPolyline")
                + _pair(90, len(points)) + _pair(70, 1 if closed else 0))
        for p in points:
            body += _pair(10, "%.6f" % p[0]) + _pair(20, "%.6f" % p[1])
        self.entities.append(body)

    # -- output -------------------------------------------------------------

    def render(self) -> str:
        if self.min[0] > self.max[0]:
            self.min, self.max = [0.0, 0.0], [0.0, 0.0]

        header = (
            _pair(0, "SECTION") + _pair(2, "HEADER")
            + _pair(9, "$ACADVER") + _pair(1, "AC1009")
            + _pair(9, "$INSUNITS") + _pair(70, 4)          # 4 = millimetres
            + _pair(9, "$EXTMIN") + _pair(10, "%.6f" % self.min[0])
            + _pair(20, "%.6f" % self.min[1]) + _pair(30, "0.0")
            + _pair(9, "$EXTMAX") + _pair(10, "%.6f" % self.max[0])
            + _pair(20, "%.6f" % self.max[1]) + _pair(30, "0.0")
            + _pair(0, "ENDSEC"))

        colours = [7, 1, 3, 5, 2, 4, 6]
        entries = "".join(
            _pair(0, "LAYER") + _pair(2, name) + _pair(70, 0)
            + _pair(62, colours[i % len(colours)]) + _pair(6, "CONTINUOUS")
            for i, name in enumerate(self.layers))
        tables = (
            _pair(0, "SECTION") + _pair(2, "TABLES")
            + _pair(0, "TABLE") + _pair(2, "LAYER")
            + _pair(70, len(self.layers)) + entries
            + _pair(0, "ENDTAB") + _pair(0, "ENDSEC"))

        body = (_pair(0, "SECTION") + _pair(2, "ENTITIES")
                + "".join(self.entities) + _pair(0, "ENDSEC"))

        return header + tables + body + _pair(0, "EOF")

    def save(self, path: str) -> str:
        """Written as DXF; a path ending .dwg is written as an AutoCAD 2000
        DWG, see core.dwgwrite."""
        if path.lower().endswith(".dwg"):
            from . import dwgwrite
            return dwgwrite.write(self, path)
        if not path.lower().endswith(".dxf"):
            path += ".dxf"
        with open(path, "w", encoding="ascii", errors="replace",
                  newline="\r\n") as handle:
            handle.write(self.render())
        return path


# --------------------------------------------------------------------------
# faces
# --------------------------------------------------------------------------


def plane_of_face(face: TopoDS_Face) -> SketchPlane:
    """The face's own coordinate system, used to flatten it."""
    from .features import plane_from_face

    plane = plane_from_face(face)
    if plane is None:
        raise KernelError("that face is not flat, so it cannot go to DXF")
    # put the origin at the middle of the face, so the DXF is centred
    centre = kernel.shape_centre(face)
    u, v = plane.to_2d(centre)
    origin = plane.to_3d(u, v)
    return SketchPlane(origin, plane.normal, plane.xdir, "Face")


def face_to_dxf(face: TopoDS_Face, path: str,
                plane: Optional[SketchPlane] = None) -> str:
    """Flatten one planar face onto its own plane and write it out."""
    plane = plane or plane_of_face(face)
    document = DxfDocument()

    for edge in kernel.edges(face):
        _write_edge(document, TopoDS.Edge_s(edge), plane)

    if not document.entities:
        raise KernelError("that face produced no curves to export")
    return document.save(path)


def _write_edge(document: DxfDocument, edge, plane: SketchPlane,
                layer: str = "0") -> None:
    """Emit one edge, keeping circles and arcs as true DXF primitives."""
    try:
        curve = BRepAdaptor_Curve(edge)
        kind = curve.GetType()
    except Exception:
        return

    def flat(point) -> Tuple[float, float]:
        return plane.to_2d((point.X(), point.Y(), point.Z()))

    first, last = curve.FirstParameter(), curve.LastParameter()

    if kind == GeomAbs_CurveType.GeomAbs_Line:
        document.line(flat(curve.Value(first)), flat(curve.Value(last)),
                      layer)
        return

    if kind == GeomAbs_CurveType.GeomAbs_Circle:
        circle = curve.Circle()
        axis = circle.Axis().Direction()
        # only a circle lying in the face's plane can stay a DXF circle
        if abs(abs(axis.X() * plane.normal[0] + axis.Y() * plane.normal[1]
                   + axis.Z() * plane.normal[2]) - 1.0) < 1e-6:
            centre = flat(circle.Location())
            radius = circle.Radius()
            if abs((last - first) - 2 * math.pi) < 1e-6:
                document.circle(centre, radius, layer)
            else:
                start = flat(curve.Value(first))
                end = flat(curve.Value(last))
                a0 = math.degrees(math.atan2(start[1] - centre[1],
                                             start[0] - centre[0]))
                a1 = math.degrees(math.atan2(end[1] - centre[1],
                                             end[0] - centre[0]))
                # A DXF arc always runs anticlockwise, so an arc that runs
                # clockwise in the plane is written with its ends the other
                # way round.  Which way it runs is the circle's axis against
                # the plane's normal, not the edge's orientation in its
                # wire: going by that turned every arc whose circle faces
                # down inside out.  Its middle says it either way.
                middle = flat(curve.Value((first + last) / 2.0))
                am = math.degrees(math.atan2(middle[1] - centre[1],
                                             middle[0] - centre[0]))
                if (am - a0) % 360.0 > (a1 - a0) % 360.0:
                    a0, a1 = a1, a0
                document.arc(centre, radius, a0, a1, layer)
            return

    # anything else - splines, ellipses, skewed circles - is approximated
    try:
        sampler = GCPnts_QuasiUniformDeflection(curve, DEFLECTION)
        if sampler.IsDone() and sampler.NbPoints() >= 2:
            points = [flat(sampler.Value(i))
                      for i in range(1, sampler.NbPoints() + 1)]
            document.polyline(points, layer=layer)
            return
    except Exception:
        pass

    document.line(flat(curve.Value(first)), flat(curve.Value(last)), layer)


def toolpath_to_dxf(report, path: str,
                    saw_cuts: Sequence[Tuple[float, float, float, float]] = ()) -> str:
    """Write compensated outlines followed by optional straight saw cuts.

    The geometry is already compensated, already in millimetres and already
    in the XY plane, so this is a straight transcription.  Entities are
    emitted in cutting order - holes before the outline that frees the part
    - because entity order is the only sequencing a DXF carries, and MyPlasm
    follows it.
    """
    from .sketch import STANDARD_PLANES

    plane = STANDARD_PLANES["XY"]
    document = DxfDocument()

    if getattr(report, "lead_error", ""):
        raise KernelError(report.lead_error)
    for cut in sorted(report.cuts, key=lambda c: c.order):
        layer = "CUT_%s" % ("OUTER" if cut.outer else "INNER")
        for edge in cut.edges():
            _write_edge(document, TopoDS.Edge_s(edge), plane, layer)

    if not document.entities:
        raise KernelError("this toolpath produced no curves to export")
    for x0, y0, x1, y1 in saw_cuts:
        document.line((x0, y0), (x1, y1), "SAW_CUTS")
    return document.save(path)


def sketch_to_dxf(sketch, path: str) -> str:
    """Write a whole sketch out flat, for when the profile is 2D already."""
    document = DxfDocument()
    for eid, entity in sketch.entities.items():
        if entity.construction:
            continue
        if entity.kind == "line":
            a = sketch.points[entity.points[0]]
            b = sketch.points[entity.points[1]]
            document.line((a.x, a.y), (b.x, b.y))
        elif entity.kind == "circle":
            c = sketch.points[entity.points[0]]
            document.circle((c.x, c.y), entity.radius)
        elif entity.kind == "arc":
            c = sketch.points[entity.points[0]]
            a0, a1 = sketch.arc_angles(eid)
            document.arc((c.x, c.y), entity.radius,
                         math.degrees(a0), math.degrees(a1))
        elif entity.kind == "ellipse":
            # R12 has no ellipse; a fine closed polyline is what every
            # cutting program reads
            document.polyline(sketch.entity_polyline(eid, 144)[:-1],
                              closed=True)
        else:
            document.polyline(sketch.entity_polyline(eid, 64))
    if not document.entities:
        raise KernelError("the sketch has nothing to export")
    return document.save(path)


DXF_FILTER = "DXF (*.dxf);;AutoCAD DWG (*.dwg);;All files (*)"
