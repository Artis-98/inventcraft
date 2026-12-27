"""The view cube beside a base view being placed, as Inventor has it.

Turning the cube is how a base view is pointed: click a face to look
straight at it, an edge to look along it, a corner for an isometric from
that corner.  The arrows round it turn the view a quarter at a time, to
the face beyond, and the curved ones roll it; the house goes back to the
isometric.  The cube is drawn exactly as the view is pointed.

It is the 3D view's own cube: the same size, colours, lettering, house and
arrows, and the same 26 places to click, all asked of the viewport.  Only
the drawing of it is done here, with QPainter, since a sheet has no 3D view
to put that one in.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui

Vec = Tuple[float, float, float]

# a face by its outward normal, the way hlr.ORIENTATIONS looks at it: the
# front view looks along +Y, so the face it sees faces -Y
FACES: Dict[str, Tuple[Vec, str]] = {
    "front": ((0.0, -1.0, 0.0), "FRONT"),
    "back": ((0.0, 1.0, 0.0), "BACK"),
    "left": ((-1.0, 0.0, 0.0), "LEFT"),
    "right": ((1.0, 0.0, 0.0), "RIGHT"),
    "top": ((0.0, 0.0, 1.0), "TOP"),
    "bottom": ((0.0, 0.0, -1.0), "BOTTOM"),
}

# the viewport's names for the faces
_OCCT = {"front": "V3d_Yneg", "back": "V3d_Ypos", "left": "V3d_Xneg",
         "right": "V3d_Xpos", "top": "V3d_Zpos", "bottom": "V3d_Zneg"}

ISO: Tuple[Vec, Vec] = ((-1.0, 1.0, -1.0), (0.0, 0.0, 1.0))


def _unit(v: Sequence[float]) -> Vec:
    n = math.sqrt(sum(float(c) * float(c) for c in v))
    if n < 1e-12:
        return (0.0, 0.0, 1.0)
    return tuple(_clean(float(c) / n) for c in v)        # type: ignore


def _clean(value: float) -> float:
    value = round(value, 12)
    return 0.0 if value == 0.0 else value


def _dot(a: Sequence[float], b: Sequence[float]) -> float:
    return sum(float(a[i]) * float(b[i]) for i in range(3))


def _cross(a: Sequence[float], b: Sequence[float]) -> Vec:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _neg(v: Sequence[float]) -> Vec:
    return (-v[0], -v[1], -v[2])


def right_of(direction: Sequence[float], up: Sequence[float]) -> Vec:
    """Across the page to the right, for a view looking this way."""
    return _unit(_cross(up, _neg(direction)))


def square_up(direction: Sequence[float], up: Sequence[float]) -> Vec:
    """``up`` made square to ``direction``, or something that is."""
    d = _unit(direction)
    u = _unit(up)
    along = _dot(u, d)
    if abs(along) > 0.999:
        u = (0.0, 1.0, 0.0) if abs(d[1]) < 0.9 else (0.0, 0.0, 1.0)
        along = _dot(u, d)
    return _unit([u[i] - along * d[i] for i in range(3)])


def looking_at(point: Sequence[float]) -> Tuple[Vec, Vec]:
    """Look from a point on the cube at its centre, Z kept up."""
    d = _unit(_neg(point))
    return (d, square_up(d, (0.0, 0.0, 1.0)))


def _upward(name: str) -> Vec:
    """Up, on a face of the cube, as its name reads."""
    return {"top": (0.0, 1.0, 0.0),
            "bottom": (0.0, -1.0, 0.0)}.get(name, (0.0, 0.0, 1.0))


def face_view(name: str) -> Tuple[Vec, Vec]:
    """Straight at a face, its name the right way up."""
    normal = FACES[name][0]
    d = _unit(_neg(normal))
    return (d, _upward(name))


def turned(direction: Sequence[float], up: Sequence[float],
           how: str) -> Tuple[Vec, Vec]:
    """The view a quarter turn on: "right", "left", "up", "down" bring the
    face that way round to the front; "cw" and "ccw" roll the page."""
    d = _unit(direction)
    u = square_up(d, up)
    r = right_of(d, u)
    if how == "right":
        return (_unit(_neg(r)), u)
    if how == "left":
        return (r, u)
    if how == "up":
        return (_unit(_neg(u)), d)
    if how == "down":
        return (u, _unit(_neg(d)))
    if how == "cw":
        return (d, _unit(_neg(r)))
    if how == "ccw":
        return (d, r)
    return (d, u)


def _areas() -> Dict[Vec, str]:
    """The 26 places to click, by the way each faces: a face, an edge or a
    corner."""
    named = {normal: name for name, (normal, _label) in FACES.items()}
    out: Dict[Vec, str] = {}
    for x in (-1.0, 0.0, 1.0):
        for y in (-1.0, 0.0, 1.0):
            for z in (-1.0, 0.0, 1.0):
                way = (x, y, z)
                sides = sum(1 for c in way if c)
                if sides == 1:
                    out[way] = named[way]
                elif sides:
                    out[way] = "%s:%s" % ("edge" if sides == 2 else "corner",
                                          _key(way))
    return out


class OrientationCube:
    """The cube, where it was last drawn, and what a click on it means.

    It is turned the way the model's own Front and Top are (Set Current
    View as Front), as the 3D view's cube is: drawn as the stock cube
    seen from the view's direction turned back into the model's frame,
    and a click on it pointing the view in that frame.
    """

    # the viewport's names for the arrows, by what they do here; not "right"
    # and "left": those are faces, and an arrow taken for the face it points
    # at only ever went one step
    BUTTONS = {"home": "home", "face_up": "turn:up", "face_down": "turn:down",
               "face_left": "turn:left", "face_right": "turn:right",
               "roll_ccw": "turn:ccw", "roll_cw": "turn:cw"}

    def __init__(self) -> None:
        from ..core.viewsetup import ViewSetup
        self.setup = ViewSetup()
        self.direction: Vec = (0.0, 1.0, 0.0)
        self.up: Vec = (0.0, 0.0, 1.0)
        self.hover: Optional[str] = None
        # the pointer is by the cube, which brings its arrows up
        self.near = False
        self.set_room(0.0)
        # filled in by draw(): what is where on the screen
        self._faces: List[Tuple[str, QtGui.QPolygonF, float]] = []
        self._areas: List[Tuple[str, QtGui.QPolygonF]] = []
        self._buttons: List[Tuple[str, QtGui.QPolygonF]] = []
        self.centre = QtCore.QPointF()

    def set_room(self, shorter: float) -> None:
        """As big as the 3D view's would be, in a window whose shorter side
        is this (Preferences may have the size follow the window)."""
        from .viewport import Viewport
        self.side = Viewport.cube_side_for(shorter)
        self._middle, self.reach, self._drawn = Viewport.cube_layout(self.side)

    def set_view(self, direction: Sequence[float],
                 up: Sequence[float]) -> None:
        self.direction = _unit(direction)
        self.up = square_up(self.direction, up)

    def set_setup(self, setup) -> None:
        """The model's Front and Top, which turn the cube."""
        from ..core.viewsetup import ViewSetup
        self.setup = setup if setup is not None else ViewSetup()

    def _world(self, view: Tuple[Vec, Vec]) -> Tuple[Vec, Vec]:
        """A view of the stock cube, in the model's frame."""
        look, up = view
        return (_unit(self.setup.turn(look)), _unit(self.setup.turn(up)))

    # -- drawing ----------------------------------------------------------

    def _camera(self) -> Tuple[Vec, Vec, Vec]:
        # straight on, the way the view itself looks: no tilt to puzzle
        # out; in the model's own frame, so the cube turns with it
        d = _unit(self.setup.local(self.direction))
        u = square_up(d, self.setup.local(self.up))
        return d, u, right_of(d, u)

    def _square(self) -> bool:
        """Looking straight at a face, the only time there are arrows."""
        look, up, _right = self._camera()
        return all(max(abs(c) for c in v) > 0.9995 for v in (look, up))

    @staticmethod
    def _lit(value: str, towards: float) -> QtGui.QColor:
        """One of the cube's colours on a face turned this far to the
        viewer: most of the light is the face's own, as in the 3D view."""
        from .theme import shown
        share = 0.73 + 0.14 * max(0.0, min(1.0, towards))
        colour = QtGui.QColor(value)
        return QtGui.QColor(shown(QtGui.QColor.fromRgbF(
            colour.redF() * share, colour.greenF() * share,
            colour.blueF() * share).name()))

    def draw(self, painter: QtGui.QPainter, centre: QtCore.QPointF) -> None:
        from .theme import C, shown, view_font
        from .viewport import Viewport
        self.centre = QtCore.QPointF(centre)
        look, cam_up, cam_right = self._camera()
        half = self.side / 2.0
        inner = 1.0 - Viewport.cube_edge(self.side) / half

        def project(p: Sequence[float]) -> QtCore.QPointF:
            return QtCore.QPointF(
                self.centre.x() + _dot(p, cam_right) * half,
                self.centre.y() - _dot(p, cam_up) * half)

        def patch(axis: int, sign: float, u: Tuple[float, float],
                  v: Tuple[float, float]) -> QtGui.QPolygonF:
            a, b = [i for i in range(3) if i != axis]
            ring = []
            for s, t in ((u[0], v[0]), (u[1], v[0]), (u[1], v[1]),
                         (u[0], v[1])):
                at = [0.0, 0.0, 0.0]
                at[axis], at[a], at[b] = sign, s, t
                ring.append(project(at))
            return QtGui.QPolygonF(ring)

        # the cube hides none of itself: each face seen is seen whole
        seen = [(name, normal, -_dot(normal, look)) for name, (normal, _label)
                in FACES.items() if _dot(normal, look) < -1e-6]
        spans = {-1.0: (-1.0, -inner), 0.0: (-inner, inner),
                 1.0: (inner, 1.0)}
        ways = _areas()
        names, height = Viewport.cube_names(self.side)
        font = QtGui.QFont(view_font(heavier=True))
        font.setPixelSize(100)
        self._faces, self._areas = [], []
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        for name, normal, towards in seen:
            axis = next(i for i in range(3) if normal[i])
            a, b = [i for i in range(3) if i != axis]
            whole = patch(axis, normal[axis], (-1.0, 1.0), (-1.0, 1.0))
            self._faces.append((name, whole, towards))
            painter.setPen(QtCore.Qt.NoPen)
            painter.setBrush(self._lit(C.cube_box, towards))
            painter.drawPolygon(whole)
            for way, element in ways.items():
                if way[axis] != normal[axis]:
                    continue
                area = patch(axis, normal[axis], spans[way[a]], spans[way[b]])
                self._areas.append((element, area))
                if element == self.hover:
                    painter.setBrush(self._lit(C.cube_hover, towards))
                    painter.drawPolygon(area)
            painter.setPen(QtGui.QPen(QtGui.QColor(shown(C.cube_line)), 1.0))
            painter.setBrush(QtCore.Qt.NoBrush)
            painter.drawPolygon(whole)
            self._label(painter, font, height / half, normal, name,
                        names[_OCCT[name]], project,
                        QtGui.QColor(shown(C.cube_text)))
        self._draw_buttons(painter)
        painter.restore()

    @staticmethod
    def _label(painter: QtGui.QPainter, font: QtGui.QFont, height: float,
               normal: Vec, name: str, text: str, project,
               colour: QtGui.QColor) -> None:
        """The name as it lies on the face, ``height`` high with the cube
        going from -1 to 1."""
        upward = _upward(name)
        across = right_of(_neg(normal), upward)
        at = project(normal)
        x = project([normal[i] + across[i] for i in range(3)]) - at
        y = at - project([normal[i] + upward[i] for i in range(3)])
        if abs(x.x() * y.y() - x.y() * y.x()) < 1e-3:
            return                              # edge on
        k = height / 100.0
        painter.save()
        painter.setTransform(QtGui.QTransform(
            x.x() * k, x.y() * k, y.x() * k, y.y() * k, at.x(), at.y()), True)
        painter.setFont(font)
        painter.setPen(colour)
        painter.drawText(QtCore.QRectF(-1000.0, -500.0, 2000.0, 1000.0),
                         QtCore.Qt.AlignCenter, text)
        painter.restore()

    def _draw_buttons(self, painter: QtGui.QPainter) -> None:
        from .theme import C, shown
        square = self._square()
        self._buttons = []
        for name, element in self.BUTTONS.items():
            if name != "home" and not square:
                continue
            (x, y), strokes = self._drawn[name]
            # placed from the 3D view's top right corner
            at = QtCore.QPointF(self.centre.x() + self._middle[0] - x,
                                self.centre.y() + y - self._middle[1])
            polygon = QtGui.QPolygonF([
                QtCore.QPointF(at.x() + px, at.y() - py)
                for px, py in strokes[0][0]])
            self._buttons.append((element, polygon))
            if name != "home" and not self.near:
                continue
            hot = shown(C.accent)
            on = self.hover == element
            painter.setPen(QtGui.QPen(QtGui.QColor(
                hot if on else shown(C.cube_icon_line)), 1.0))
            painter.setBrush(QtGui.QColor(hot if on else shown(C.cube_icon)))
            painter.drawPolygon(polygon)

    # -- clicking ----------------------------------------------------------

    def element_at(self, pos: QtCore.QPointF) -> Optional[str]:
        """What is under the cursor: a corner, an edge, a face or a button."""
        # an area of the cube first: a wide cube comes close to its arrows
        for name, polygon in self._areas:
            if polygon.containsPoint(pos, QtCore.Qt.OddEvenFill):
                return name
        for name, polygon in self._buttons:
            if polygon.boundingRect().adjusted(-4, -4, 4, 4).contains(pos):
                return name
        return None

    def view_for(self, element: str) -> Optional[Tuple[Vec, Vec]]:
        """Where a click on this element points the view."""
        if element in FACES:
            return self._world(face_view(element))
        if element.startswith("corner:") or element.startswith("edge:"):
            return self._world(looking_at(_parse(element)))
        if element == "home":
            return self._world((_unit(ISO[0]), square_up(ISO[0], ISO[1])))
        if element.startswith("turn:"):
            return turned(self.direction, self.up, element[5:])
        return None

    def contains(self, pos: QtCore.QPointF) -> bool:
        """Whether a point is on the cube or by it, where its arrows are."""
        return (abs(pos.x() - self.centre.x()) <= self.reach
                and abs(pos.y() - self.centre.y()) <= self.reach)


def _key(v: Sequence[float]) -> str:
    return ",".join("%g" % c for c in v)


def _parse(text: str) -> Vec:
    return tuple(float(c) for c in text.split(":", 1)[1].split(","))  # type: ignore
