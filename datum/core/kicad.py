"""A KiCad board as a solid: outline, thickness and mounting holes.

Imported like a STEP file (Import, or a part's import feature), so an
enclosure can be drawn round the real board and its holes, and the board
updates when the .kicad_pcb file does.

Read from the board file itself:

* the outline and any cut-outs: lines, arcs, circles, rectangles and
  polygons on the Edge.Cuts layer;
* the thickness, from the board's own setup (1.6 mm when it says none);
* the holes worth drilling through: every non-plated hole, and every pad
  of a footprint whose name says it is a mounting hole.

KiCad counts Y downwards; here it is flipped, so the board reads the same
way up as in KiCad's own 3D view, with its top face at Z = thickness.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple

Point = Tuple[float, float]


# --------------------------------------------------------------------------
# S-expressions
# --------------------------------------------------------------------------

_TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def parse(text: str) -> List[Any]:
    """KiCad's S-expressions as nested lists of strings."""
    stack: List[List[Any]] = [[]]
    for token in _TOKEN.findall(text):
        if token == "(":
            stack.append([])
        elif token == ")":
            done = stack.pop()
            stack[-1].append(done)
        elif token.startswith('"'):
            stack[-1].append(token[1:-1].replace('\\"', '"'))
        else:
            stack[-1].append(token)
    return stack[0][0] if stack[0] else []


def _children(node, name: str) -> List[list]:
    return [c for c in node if isinstance(c, list) and c and c[0] == name]


def _child(node, name: str) -> Optional[list]:
    found = _children(node, name)
    return found[0] if found else None


def _xy(node) -> Point:
    return (float(node[1]), -float(node[2]))       # Y up


def _layer(node) -> str:
    layer = _child(node, "layer")
    return str(layer[1]) if layer and len(layer) > 1 else ""


# --------------------------------------------------------------------------
# the board
# --------------------------------------------------------------------------


@dataclass
class Hole:
    x: float
    y: float
    diameter: float
    plated: bool
    footprint: str


@dataclass
class Segment:
    kind: str                       # line, arc, circle
    points: Tuple[Point, ...]       # line: a, b; arc: a, mid, b; circle: c, r


@dataclass
class Board:
    thickness: float
    edges: List[Segment]
    holes: List[Hole]


def _rotate(dx: float, dy: float, degrees: float) -> Point:
    a = math.radians(degrees)
    return (dx * math.cos(a) - dy * math.sin(a),
            dx * math.sin(a) + dy * math.cos(a))


def read(path: str) -> Board:
    with open(path, encoding="utf-8") as handle:
        root = parse(handle.read())
    thickness = 1.6
    general = _child(root, "general")
    if general is not None and _child(general, "thickness"):
        thickness = float(_child(general, "thickness")[1])

    edges: List[Segment] = []
    for node in root:
        if not isinstance(node, list) or not node:
            continue
        kind = node[0]
        if kind not in ("gr_line", "gr_arc", "gr_circle", "gr_rect",
                        "gr_poly") or _layer(node) != "Edge.Cuts":
            continue
        if kind == "gr_line":
            edges.append(Segment("line", (_xy(_child(node, "start")),
                                          _xy(_child(node, "end")))))
        elif kind == "gr_arc":
            if _child(node, "mid") is not None:
                edges.append(Segment("arc", (
                    _xy(_child(node, "start")), _xy(_child(node, "mid")),
                    _xy(_child(node, "end")))))
            else:                   # KiCad 6: centre, start and angle
                centre = _xy(_child(node, "start"))
                start = _xy(_child(node, "end"))
                angle = -float(_child(node, "angle")[1])
                r = math.hypot(start[0] - centre[0], start[1] - centre[1])
                a0 = math.atan2(start[1] - centre[1], start[0] - centre[0])
                am = a0 + math.radians(angle) / 2
                a1 = a0 + math.radians(angle)
                edges.append(Segment("arc", (
                    start,
                    (centre[0] + r * math.cos(am),
                     centre[1] + r * math.sin(am)),
                    (centre[0] + r * math.cos(a1),
                     centre[1] + r * math.sin(a1)))))
        elif kind == "gr_circle":
            centre = _xy(_child(node, "center"))
            end = _xy(_child(node, "end"))
            edges.append(Segment("circle", (centre, (
                math.hypot(end[0] - centre[0], end[1] - centre[1]), 0.0))))
        elif kind == "gr_rect":
            a = _xy(_child(node, "start"))
            b = _xy(_child(node, "end"))
            corners = [a, (b[0], a[1]), b, (a[0], b[1])]
            for i in range(4):
                edges.append(Segment("line", (corners[i],
                                              corners[(i + 1) % 4])))
        elif kind == "gr_poly":
            pts = [_xy(p) for p in _child(node, "pts")[1:]
                   if isinstance(p, list) and p[0] == "xy"]
            for i in range(len(pts)):
                edges.append(Segment("line", (pts[i],
                                              pts[(i + 1) % len(pts)])))

    holes: List[Hole] = []
    for fp in _children(root, "footprint") + _children(root, "module"):
        name = str(fp[1]) if len(fp) > 1 else ""
        at = _child(fp, "at")
        fx, fy = float(at[1]), float(at[2])
        rotation = float(at[3]) if len(at) > 3 else 0.0
        mounting = "mountinghole" in name.lower().replace("_", "")
        for pad in _children(fp, "pad"):
            kind = str(pad[2]) if len(pad) > 2 else ""
            drill = _child(pad, "drill")
            if drill is None or kind not in ("np_thru_hole", "thru_hole"):
                continue
            if kind == "thru_hole" and not mounting:
                continue                # a component's leg, not a fixing
            try:
                diameter = float(next(v for v in drill[1:]
                                      if not isinstance(v, list)
                                      and v != "oval"))
            except (StopIteration, ValueError):
                continue
            pat = _child(pad, "at")
            dx, dy = float(pat[1]), float(pat[2])
            # KiCad turns footprints counter clockwise on a Y down page
            rx, ry = _rotate(dx, -dy, rotation)
            holes.append(Hole(fx + rx, -fy + ry, diameter,
                              kind == "thru_hole", name))
    return Board(thickness, edges, holes)


def _edge(segment: Segment):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GC import GC_MakeArcOfCircle, GC_MakeCircle
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def p(xy):
        return gp_Pnt(xy[0], xy[1], 0.0)
    if segment.kind == "line":
        a, b = segment.points
        if math.hypot(a[0] - b[0], a[1] - b[1]) < 1e-6:
            return None
        return BRepBuilderAPI_MakeEdge(p(a), p(b)).Edge()
    if segment.kind == "arc":
        a, m, b = segment.points
        return BRepBuilderAPI_MakeEdge(
            GC_MakeArcOfCircle(p(a), p(m), p(b)).Value()).Edge()
    centre, (r, _z) = segment.points
    circle = GC_MakeCircle(gp_Ax2(p(centre), gp_Dir(0, 0, 1)), r).Value()
    return BRepBuilderAPI_MakeEdge(circle).Edge()


def board_shape(path: str):
    """The board as a solid, in millimetres, bottom face on Z = 0."""
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
    from OCP.GProp import GProp_GProps
    from OCP.BRepGProp import BRepGProp
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds
    from OCP.TopTools import TopTools_HSequenceOfShape
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Vec

    board = read(path)
    if not board.edges:
        raise ValueError("%s has no board outline on Edge.Cuts" % path)
    edges = TopTools_HSequenceOfShape()
    for segment in board.edges:
        edge = _edge(segment)
        if edge is not None:
            edges.Append(edge)
    wires = TopTools_HSequenceOfShape()
    ShapeAnalysis_FreeBounds.ConnectEdgesToWires_s(edges, 1e-3, False,
                                                   wires)
    loops = []
    for i in range(1, wires.Length() + 1):
        wire = TopoDS.Wire_s(wires.Value(i))
        face = BRepBuilderAPI_MakeFace(wire, True)
        if not face.IsDone():
            continue
        props = GProp_GProps()
        BRepGProp.SurfaceProperties_s(face.Face(), props)
        loops.append((abs(props.Mass()), wire))
    if not loops:
        raise ValueError("the board outline on Edge.Cuts is not closed")
    loops.sort(key=lambda item: -item[0])
    # the biggest loop is the board; every other one a cut-out through it,
    # each made a solid of its own and cut, so the way round a loop was
    # drawn in KiCad cannot turn a cut-out into more board
    lift = gp_Vec(0, 0, board.thickness)
    solid = BRepPrimAPI_MakePrism(
        BRepBuilderAPI_MakeFace(loops[0][1], True).Face(), lift).Shape()
    for _area, inner in loops[1:]:
        cutter = BRepPrimAPI_MakePrism(
            BRepBuilderAPI_MakeFace(inner, True).Face(), lift).Shape()
        cut = BRepAlgoAPI_Cut(solid, cutter)
        if cut.IsDone():
            solid = cut.Shape()
    for hole in board.holes:
        tool = BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(hole.x, hole.y, -1.0), gp_Dir(0, 0, 1)),
            hole.diameter / 2.0, board.thickness + 2.0).Shape()
        cut = BRepAlgoAPI_Cut(solid, tool)
        if cut.IsDone():
            solid = cut.Shape()
    return solid
