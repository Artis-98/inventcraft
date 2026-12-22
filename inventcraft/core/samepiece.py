"""Whether two sawn pieces are the same piece, turned round or not.

End angles alone cannot say: 45 and 45 is a trapezoid when the cuts lean
towards each other and a parallelogram when they lean the same way, and 0
and 45 is the same piece as 45 and 0. So the bodies themselves are held
against each other: the middle of every face, and the way every flat one
looks, under each way a bar can be laid back on its own section. A mirror
image is not the same piece.
"""
from __future__ import annotations

import math
from typing import Any, List, Optional, Tuple

import numpy as np

from . import kernel

CLOSE = 0.05            # mm: two pieces no further apart than this are one
ROUND = ("round_tube", "round_bar", "pipe")


class Piece:
    """What is held against another piece, in its own middle's axes: the
    piece runs along Z, as a frame member's part does."""

    def __init__(self, shape: Any, kind: str = "") -> None:
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.BRepGProp import BRepGProp
        from OCP.GeomAbs import GeomAbs_Plane
        from OCP.GProp import GProp_GProps
        from OCP.TopAbs import TopAbs_REVERSED
        from OCP.TopoDS import TopoDS
        self.round = kind in ROUND
        self.volume = kernel.volume(shape)
        middles, tips, self.area = [], [], 0.0
        for face in kernel.faces(shape):
            props = GProp_GProps()
            BRepGProp.SurfaceProperties_s(face, props)
            self.area += props.Mass()
            c = props.CentreOfMass()
            at = np.array([c.X(), c.Y(), c.Z()])
            middles.append(at)
            surface = BRepAdaptor_Surface(TopoDS.Face_s(face))
            if surface.GetType() == GeomAbs_Plane:
                d = surface.Plane().Axis().Direction()
                n = np.array([d.X(), d.Y(), d.Z()])
                if not surface.Plane().Direct():
                    n = -n
                if face.Orientation() == TopAbs_REVERSED:
                    n = -n
                tips.append(at + 10.0 * n)
        box = kernel.exact_bounding_box(shape)
        centre = np.array([(box[k] + box[k + 3]) / 2.0 for k in range(3)])
        self.middles = np.array(middles, float).reshape(-1, 3) - centre
        self.tips = np.array(tips, float).reshape(-1, 3) - centre
        if self.round:
            # a cut leaning over moves the box's middle off the axis
            axis = kernel.shape_centre(shape)
            self.middles += centre - np.array([axis[0], axis[1], centre[2]])
            self.tips += centre - np.array([axis[0], axis[1], centre[2]])

    def _turns(self, other: "Piece"):
        quarter = [k * math.pi / 2.0 for k in range(4)]
        for flip in (False, True):
            base = np.diag([1.0, -1.0, -1.0]) if flip else np.eye(3)
            angles = list(quarter)
            if self.round and len(self.tips):
                # a round bar can lie at any angle: the ones that put its
                # furthest point off the axis on one of the other's
                mine = self.tips @ base.T
                r = np.hypot(mine[:, 0], mine[:, 1])
                k = int(np.argmax(r))
                if r[k] > CLOSE:
                    for q in other.tips:
                        if abs(math.hypot(q[0], q[1]) - r[k]) < CLOSE \
                                and abs(q[2] - mine[k, 2]) < CLOSE:
                            angles.append(math.atan2(q[1], q[0]) - math.atan2(
                                mine[k, 1], mine[k, 0]))
            for a in angles:
                c, s = math.cos(a), math.sin(a)
                yield np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]]) @ base

    def same(self, other: "Piece") -> bool:
        if (len(self.middles) != len(other.middles)
                or len(self.tips) != len(other.tips)
                or abs(self.volume - other.volume)
                > 1e-3 + abs(self.volume) * 1e-5
                or abs(self.area - other.area)
                > 1e-2 + abs(self.area) * 1e-5):
            return False
        return any(_lands(self.middles @ m.T, other.middles)
                   and _lands(self.tips @ m.T, other.tips)
                   for m in self._turns(other))


def _lands(a: np.ndarray, b: np.ndarray) -> bool:
    if not len(a):
        return True
    gap = np.linalg.norm(a[:, None, :] - b[None, :, :], axis=2)
    return bool(gap.min(axis=0).max() < CLOSE and gap.min(axis=1).max()
                < CLOSE)


def lean(first: Optional[Tuple[float, ...]],
         last: Optional[Tuple[float, ...]]) -> str:
    """How the two end cuts of a piece lie to each other, from the way each
    looks out of its end; empty when either end is square."""
    if first is None or last is None:
        return ""
    a, b = np.asarray(first, float), np.asarray(last, float)
    if min(math.hypot(a[0], a[1]), math.hypot(b[0], b[1])) < 1e-4:
        return ""
    turn = math.degrees(math.atan2(a[0] * b[1] - a[1] * b[0],
                                   a[0] * b[0] + a[1] * b[1]))
    if abs(turn) < 0.05:
        return "ends lean towards each other"
    if abs(abs(turn) - 180.0) < 0.05:
        return "ends lean the same way"
    return "ends turned %.1f degrees to each other" % abs(turn)


def grouped(pieces: List[Any], same) -> List[List[Any]]:
    """Pieces in groups, each like the first of its group."""
    out: List[List[Any]] = []
    for p in pieces:
        home = next((g for g in out if same(g[0], p)), None)
        if home is None:
            out.append([p])
        else:
            home.append(p)
    return out
