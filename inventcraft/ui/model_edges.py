"""The model's edges as they look from the sketch plane, to dimension to.

A dimension can run to an edge of the part without that edge being
projected first, as in SolidWorks: the Dimension tool asks here which edge
is under the pointer, and the sketch keeps an unseen shadow of it to
measure to (core/sketch.py, Projection.unseen).
"""

from __future__ import annotations

import math
from typing import List, Optional, Sequence, Tuple

import numpy as np

from ..core import kernel

STEPS = 48


class ModelEdges:
    """One body's edges, flattened along the line of sight."""

    def __init__(self, shape) -> None:
        from OCP.BRep import BRep_Tool
        from OCP.BRepAdaptor import BRepAdaptor_Curve
        from OCP.GeomAbs import GeomAbs_Line
        self.shape = shape
        self.edges: List = []
        starts, ends, owner = [], [], []
        for edge in kernel.edges(shape):
            try:
                if BRep_Tool.Degenerated_s(edge):
                    continue
                curve = BRepAdaptor_Curve(edge)
                a, b = curve.FirstParameter(), curve.LastParameter()
                steps = 1 if curve.GetType() == GeomAbs_Line else STEPS
                points = []
                for i in range(steps + 1):
                    p = curve.Value(a + (b - a) * i / steps)
                    points.append((p.X(), p.Y(), p.Z()))
            except Exception:                           # noqa: BLE001
                continue
            starts += points[:-1]
            ends += points[1:]
            owner += [len(self.edges)] * steps
            self.edges.append(edge)
        self.a = np.array(starts, dtype=float).reshape(-1, 3)
        self.b = np.array(ends, dtype=float).reshape(-1, 3)
        self.owner = np.array(owner, dtype=int)
        self._flat: Optional[Tuple] = None

    def _on_plane(self, plane, sight) -> Tuple:
        """Every piece where the eye sees it on the sketch plane."""
        key = (plane.origin, plane.normal, plane.xdir,
               tuple(round(c, 9) for c in sight))
        if self._flat is not None and self._flat[0] == key:
            return self._flat[1:]
        o, n, x, y, d = (np.array(v, dtype=float) for v in (
            plane.origin, plane.normal, plane.xdir, plane.ydir, sight))
        out = []
        for p in (self.a, self.b):
            q = p - o
            q = q - np.outer(q @ n / float(d @ n), d)
            out.append(np.stack([q @ x, q @ y], axis=1))
        self._flat = (key, out[0], out[1])
        return self._flat[1:]

    def at(self, plane, u: float, v: float, tol: float,
           sight: Optional[Sequence[float]] = None):
        """The nearest edge to be seen within ``tol`` of (u, v), or None.
        ``sight`` points from the model to the eye."""
        if not len(self.a):
            return None
        sight = tuple(sight or plane.normal)
        across = sum(a * b for a, b in zip(sight, plane.normal))
        if abs(across) < 0.05:          # the sketch is seen on its edge
            return None
        a, b = self._on_plane(plane, sight)
        run = b - a
        span = np.einsum("ij,ij->i", run, run)
        here = np.array([u, v], dtype=float)
        t = np.einsum("ij,ij->i", here - a, run) / np.where(
            span > 1e-18, span, 1.0)
        t = np.clip(t, 0.0, 1.0)
        near = np.hypot(*(a + run * t[:, None] - here).T)
        # an edge seen end on is a point, and has no direction to measure to
        near[span <= 1e-12] = math.inf
        order = [i for i in np.argsort(near) if near[i] <= tol]
        if not order:
            return None
        spots = self.a[order] + (self.b - self.a)[order] * t[order][:, None]
        height = (spots - np.array(plane.origin)) @ np.array(plane.normal)
        # one behind another looks the same: the one nearer the sketch wins
        slack = tol * 0.05
        ranked = sorted(range(len(order)), key=lambda k: (
            round(near[order[k]] / slack), abs(height[k])))
        for k in ranked[:12]:
            if not self._hidden(spots[k], sight):
                return self.edges[self.owner[order[k]]]
        return None

    def _hidden(self, spot, sight) -> bool:
        """Is there material between a spot and the eye?"""
        try:
            from OCP.gp import gp_Dir, gp_Lin, gp_Pnt
            from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector
            if getattr(self, "_rays", None) is None:
                self._rays = IntCurvesFace_ShapeIntersector()
                self._rays.Load(self.shape, 1e-6)
            size = float(np.ptp(np.concatenate([self.a, self.b]), axis=0
                                ).max()) or 1.0
            self._rays.Perform(gp_Lin(gp_Pnt(*map(float, spot)),
                                      gp_Dir(*map(float, sight))),
                               size * 1e-4, size * 4.0)
            return self._rays.IsDone() and self._rays.NbPnt() > 0
        except Exception:                               # noqa: BLE001
            return False
