"""3D milling: roughing, waterline and raster finishing for a 3-axis mill.

Everything works on height fields, which is what a 3-axis machine sees of
a part anyway: from above, one height at each point, and nothing under an
overhang reachable.  Three fields do all the work:

    the part      the highest point of the part over each cell, made by
                  laying its triangles into a grid (a z-buffer)
    the cutter    for each cell, how low the tool's tip can go there before
                  some part of the tool touches the part.  This is the
                  classic "drop cutter", done for every cell at once as a
                  grey-scale dilation of the part by the tool's shape
    the stock     what is left of the block, for the simulation and the
                  pictures: each move presses the tool's shape into it

Once the cutter field exists every strategy is short.  Waterline passes are
its contours at each depth; raster finishing reads it along lines; roughing
clears, level by level, everywhere the tip may go at that level.  The
methods are the textbook ones (drop cutter, z-level clearing, contour
following), written here from the geometry and owing nothing to any other
CAM program.  Only numpy and OpenCASCADE are used, both of which InventCraft
already ships.

Coordinates are the part's own, in millimetres.  The G-code is written
relative to a work origin, by default the top of the stock at its lower left
corner, which is where most people touch off.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import numpy as np

TOOL_KINDS = ("flat", "ball", "bull")
# which side of the part faces the spindle: a setup each, the part turned
# over in the vice between them
SIDES = ("top", "bottom", "front", "back", "left", "right")

# the turn that brings each side up, as a rotation matrix (rows are the
# new x, y and z in the old ones), about the stock's middle
_TURNS = {
    "top": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "bottom": ((1, 0, 0), (0, -1, 0), (0, 0, -1)),    # over, about X
    "front": ((1, 0, 0), (0, 0, 1), (0, -1, 0)),      # -Y comes up
    "back": ((1, 0, 0), (0, 0, -1), (0, 1, 0)),       # +Y comes up
    "left": ((0, 0, 1), (0, 1, 0), (-1, 0, 0)),       # -X comes up
    "right": ((0, 0, -1), (0, 1, 0), (1, 0, 0)),      # +X comes up
}
OPERATIONS = ("roughing", "waterline", "raster")

# the most cells a field may have; finer than this and the resolution grows
MAX_CELLS = 2_500_000


# ------------------------------------------------------------------ tools

@dataclass
class Tool:
    """An end mill: flat, ball nosed, or bull nosed (a flat end with a
    corner radius).  Sizes in millimetres."""

    kind: str = "flat"
    diameter: float = 6.0
    corner: float = 0.0            # the bull nose's corner radius
    number: int = 1
    name: str = ""

    @property
    def radius(self) -> float:
        return self.diameter / 2.0

    def label(self) -> str:
        if self.name:
            return self.name
        if self.kind == "ball":
            return "%g mm ball" % self.diameter
        if self.kind == "bull":
            return "%g mm bull R%g" % (self.diameter, self.corner)
        return "%g mm flat" % self.diameter

    def grown(self, by: float) -> "Tool":
        """The same tool, bigger all round by ``by``: touching the part
        with it is touching the part grown by ``by`` with the real one."""
        if by <= 0:
            return self
        corner = self.corner + by if self.kind == "bull" else self.corner
        return Tool(self.kind, self.diameter + 2 * by, corner, self.number,
                    self.name)

    def profile(self, d) -> np.ndarray:
        """How far above its tip the tool's surface is, at distance ``d``
        from its axis (within its radius)."""
        R = self.radius
        d = np.asarray(d, float)
        if self.kind == "ball":
            return R - np.sqrt(np.maximum(R * R - d * d, 0.0))
        if self.kind == "bull":
            rc = min(max(self.corner, 0.0), R)
            out = np.maximum(d - (R - rc), 0.0)
            return rc - np.sqrt(np.maximum(rc * rc - out * out, 0.0))
        return np.zeros_like(d)

    def to_dict(self) -> dict:
        return {"kind": self.kind, "diameter": self.diameter,
                "corner": self.corner, "number": self.number,
                "name": self.name}

    @classmethod
    def from_dict(cls, data: dict) -> "Tool":
        kind = data.get("kind", "flat")
        return cls(kind if kind in TOOL_KINDS else "flat",
                   float(data.get("diameter", 6.0)),
                   float(data.get("corner", 0.0)),
                   int(data.get("number", 1)), str(data.get("name", "")))


# ------------------------------------------------------------------ stock

@dataclass
class Stock:
    """The block the part is cut from, as a box."""

    xmin: float
    ymin: float
    zmin: float
    xmax: float
    ymax: float
    zmax: float

    @classmethod
    def around(cls, triangles: np.ndarray, side: float = 5.0,
               top: float = 2.0) -> "Stock":
        """A block round the part: ``side`` more each side, ``top`` more
        above, and its bottom at the part's bottom."""
        low = triangles.reshape(-1, 3).min(axis=0)
        high = triangles.reshape(-1, 3).max(axis=0)
        return cls(low[0] - side, low[1] - side, low[2],
                   high[0] + side, high[1] + side, high[2] + top)

    def to_dict(self) -> dict:
        return {k: getattr(self, k) for k in
                ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax")}

    @classmethod
    def from_dict(cls, data: dict) -> "Stock":
        return cls(*(float(data[k]) for k in
                     ("xmin", "ymin", "zmin", "xmax", "ymax", "zmax")))


# ------------------------------------------------------------- operations

@dataclass
class Operation:
    """One machining step with one tool.

    roughing   clears the stock level by level, leaving ``allowance`` on
               the part for finishing
    waterline  follows the part at constant heights, ``stepdown`` apart:
               the finish for steep walls
    raster     runs back and forth across the part, ``stepover`` apart,
               following its surface: the finish for gentle slopes
    """

    kind: str = "roughing"
    tool: Tool = field(default_factory=Tool)
    stepover: float = 2.5
    stepdown: float = 2.0
    allowance: float = 0.0
    feed: float = 1000.0           # mm/min
    plunge: float = 300.0          # mm/min
    spindle: float = 18000.0       # rpm
    angle: float = 0.0             # raster direction, degrees from X
    name: str = ""
    # waterline only on walls steeper than this, degrees; 0 is everywhere
    steep: float = 0.0

    def label(self) -> str:
        return self.name or "%s, %s" % (self.kind.capitalize(),
                                        self.tool.label())

    def to_dict(self) -> dict:
        return {"kind": self.kind, "tool": self.tool.to_dict(),
                "stepover": self.stepover, "stepdown": self.stepdown,
                "allowance": self.allowance, "feed": self.feed,
                "plunge": self.plunge, "spindle": self.spindle,
                "angle": self.angle, "name": self.name, "steep": self.steep}

    @classmethod
    def from_dict(cls, data: dict) -> "Operation":
        kind = data.get("kind", "roughing")
        return cls(kind if kind in OPERATIONS else "roughing",
                   Tool.from_dict(data.get("tool", {})),
                   float(data.get("stepover", 2.5)),
                   float(data.get("stepdown", 2.0)),
                   float(data.get("allowance", 0.0)),
                   float(data.get("feed", 1000.0)),
                   float(data.get("plunge", 300.0)),
                   float(data.get("spindle", 18000.0)),
                   float(data.get("angle", 0.0)), str(data.get("name", "")),
                   float(data.get("steep", 0.0)))


# --------------------------------------------------------------- the grid

@dataclass
class Grid:
    """Cell centres: x = x0 + i * res, y = y0 + j * res; fields are
    indexed [j, i]."""

    x0: float
    y0: float
    res: float
    nx: int
    ny: int

    @classmethod
    def covering(cls, xmin: float, ymin: float, xmax: float, ymax: float,
                 res: float) -> "Grid":
        area = max(xmax - xmin, res) * max(ymax - ymin, res)
        res = max(res, math.sqrt(area / MAX_CELLS))
        nx = int(math.ceil((xmax - xmin) / res)) + 1
        ny = int(math.ceil((ymax - ymin) / res)) + 1
        return cls(xmin, ymin, res, nx, ny)

    def xs(self) -> np.ndarray:
        return self.x0 + np.arange(self.nx) * self.res

    def ys(self) -> np.ndarray:
        return self.y0 + np.arange(self.ny) * self.res

    def index(self, x, y) -> Tuple[np.ndarray, np.ndarray]:
        """The nearest cell to each point, clipped to the grid."""
        i = np.clip(np.rint((np.asarray(x) - self.x0) / self.res),
                    0, self.nx - 1).astype(np.int64)
        j = np.clip(np.rint((np.asarray(y) - self.y0) / self.res),
                    0, self.ny - 1).astype(np.int64)
        return i, j

    def sample(self, values: np.ndarray, x, y) -> np.ndarray:
        """A field read between cells, bilinearly."""
        u = np.clip((np.asarray(x, float) - self.x0) / self.res,
                    0, self.nx - 1.000001)
        v = np.clip((np.asarray(y, float) - self.y0) / self.res,
                    0, self.ny - 1.000001)
        i = np.floor(u).astype(np.int64)
        j = np.floor(v).astype(np.int64)
        fu = u - i
        fv = v - j
        a = values[j, i]
        b = values[j, i + 1]
        c = values[j + 1, i]
        d = values[j + 1, i + 1]
        return (a * (1 - fu) * (1 - fv) + b * fu * (1 - fv)
                + c * (1 - fu) * fv + d * fu * fv)

    def sample_safe(self, values: np.ndarray, x, y,
                    cliff: float) -> np.ndarray:
        """Like ``sample``, except over a cliff (corners further apart in
        height than ``cliff``), where it takes the highest: between the
        cells of a vertical wall the field knows nothing, and in-between
        would put the tool into it."""
        u = np.clip((np.asarray(x, float) - self.x0) / self.res,
                    0, self.nx - 1.000001)
        v = np.clip((np.asarray(y, float) - self.y0) / self.res,
                    0, self.ny - 1.000001)
        i = np.floor(u).astype(np.int64)
        j = np.floor(v).astype(np.int64)
        corners = np.stack([values[j, i], values[j, i + 1],
                            values[j + 1, i], values[j + 1, i + 1]])
        high = corners.max(axis=0)
        smooth = self.sample(values, x, y)
        return np.where(high - corners.min(axis=0) > cliff, high, smooth)


# ------------------------------------------------------- the part's shape

def triangles(shape, deflection: float = 0.01,
              angle: float = 0.25) -> np.ndarray:
    """The part as triangles, (m, 3, 3), from a fresh mesh of a copy."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS

    work = BRepBuilderAPI_Copy(shape, True, False).Shape()
    BRepMesh_IncrementalMesh(work, max(deflection, 1e-4), False, angle, True)
    found: List[np.ndarray] = []
    explorer = TopExp_Explorer(work, TopAbs_FACE)
    while explorer.More():
        face = TopoDS.Face_s(explorer.Current())
        explorer.Next()
        loc = TopLoc_Location()
        net = BRep_Tool.Triangulation_s(face, loc)
        if net is None or not net.NbTriangles():
            continue
        move = loc.Transformation()
        pts = np.array([(q.X(), q.Y(), q.Z()) for q in
                        (net.Node(i).Transformed(move)
                         for i in range(1, net.NbNodes() + 1))])
        tri = np.array([net.Triangle(i).Get()
                        for i in range(1, net.NbTriangles() + 1)],
                       dtype=np.int64) - 1
        found.append(pts[tri])
    if not found:
        raise ValueError("the part has no faces to machine")
    return np.concatenate(found)


def height_map(tris: np.ndarray, grid: Grid, floor: float) -> np.ndarray:
    """The highest point of the part over each cell; ``floor`` where there
    is none.

    A cell is counted under a triangle when its centre is within half a
    cell of it, so a wall's edge lands in the cells either side of it: a
    little more part rather than a little less, which errs on the side of
    not cutting it.
    """
    H = np.full((grid.ny, grid.nx), float(floor))
    if not len(tris):
        return H
    r = grid.res
    u = (tris[:, :, 0] - grid.x0) / r            # in cells
    v = (tris[:, :, 1] - grid.y0) / r
    z = tris[:, :, 2]
    pad = 0.5
    i0 = np.ceil(u.min(axis=1) - pad).astype(np.int64)
    i1 = np.floor(u.max(axis=1) + pad).astype(np.int64)
    j0 = np.ceil(v.min(axis=1) - pad).astype(np.int64)
    j1 = np.floor(v.max(axis=1) + pad).astype(np.int64)
    i0 = np.maximum(i0, 0)
    j0 = np.maximum(j0, 0)
    i1 = np.minimum(i1, grid.nx - 1)
    j1 = np.minimum(j1, grid.ny - 1)
    w = i1 - i0 + 1
    h = j1 - j0 + 1
    area = ((u[:, 1] - u[:, 0]) * (v[:, 2] - v[:, 0])
            - (u[:, 2] - u[:, 0]) * (v[:, 1] - v[:, 0]))
    keep = (w > 0) & (h > 0) & (np.abs(area) > 1e-9)
    order = np.nonzero(keep)[0]
    order = order[np.argsort((w * h)[order], kind="stable")]
    cells = (w * h)[order]
    budget = 4_000_000
    flat = H.reshape(-1)
    at = 0
    while at < len(order):
        n = min(4096, len(order) - at)
        while n > 1 and cells[at + n - 1] * n > budget:
            n //= 2
        pick = order[at:at + n]
        at += n
        W = int(w[pick].max())
        Hh = int(h[pick].max())
        gi = i0[pick][:, None, None] + np.arange(W)[None, None, :]
        gj = j0[pick][:, None, None] + np.arange(Hh)[None, :, None]
        valid = ((gi <= i1[pick][:, None, None])
                 & (gj <= j1[pick][:, None, None]))
        pu = gi.astype(float)
        pv = gj.astype(float)
        ua, ub, uc = (u[pick, k][:, None, None] for k in range(3))
        va, vb, vc = (v[pick, k][:, None, None] for k in range(3))
        sign = np.sign(area[pick])[:, None, None]
        inside = valid
        for (xa, ya, xb, yb) in ((ua, va, ub, vb), (ub, vb, uc, vc),
                                 (uc, vc, ua, va)):
            ex = xb - xa
            ey = yb - ya
            length = np.sqrt(ex * ex + ey * ey)
            dist = sign * (ex * (pv - ya) - ey * (pu - xa)) / np.maximum(
                length, 1e-12)
            inside = inside & (dist >= -pad)
        # height by the triangle's plane, kept within its own corners so
        # the half cell beyond an edge cannot reach above the part
        a = area[pick][:, None, None]
        l1 = ((ub - pu) * (vc - pv) - (uc - pu) * (vb - pv)) / a
        l2 = ((uc - pu) * (va - pv) - (ua - pu) * (vc - pv)) / a
        l3 = 1.0 - l1 - l2
        za, zb, zc = (z[pick, k][:, None, None] for k in range(3))
        zz = l1 * za + l2 * zb + l3 * zc
        zz = np.clip(zz, np.minimum(np.minimum(za, zb), zc),
                     np.maximum(np.maximum(za, zb), zc))
        if not inside.any():
            continue
        np.maximum.at(flat, (gj * grid.nx + gi)[inside], zz[inside])
    return H


# -------------------------------------------------------- the drop cutter

def _offsets(tool: Tool, res: float):
    """Every cell within the tool's radius, with how far above the tip the
    tool's surface is there."""
    k = int(math.floor(tool.radius / res + 1e-9))
    d = np.arange(-k, k + 1)
    dx, dy = np.meshgrid(d, d)
    dist = np.hypot(dx, dy) * res
    inside = dist <= tool.radius + 1e-9
    return k, dx[inside], dy[inside], tool.profile(dist[inside])


def cutter_field(H: np.ndarray, grid: Grid, tool: Tool,
                 allowance: float = 0.0) -> np.ndarray:
    """How low the tool's tip may go at each cell without touching the
    part (grown by ``allowance``): the drop cutter, everywhere at once."""
    big = tool.grown(allowance)
    res = grid.res
    k, dx, dy, lift = _offsets(big, res)
    ny, nx = H.shape
    if big.kind != "flat" and ny * nx * len(dx) >= 1_500_000:
        from . import compute, gpu
        if compute.choose_backend("CAM_HEIGHTFIELD",
                                  ny * nx * len(dx)) == "gpu":
            try:
                return gpu.cutter_field_gpu(H, res, tool, allowance)
            except Exception:
                pass
    P = np.full((ny + 2 * k, nx + 2 * k), -np.inf)
    P[k:k + ny, k:k + nx] = H
    out = np.full_like(H, -np.inf)
    if big.kind == "flat":
        # a flat end is the same height everywhere under it: each row of
        # the disc is a running maximum, made from doubling tables
        tables = [P]
        span = 1
        while span * 2 <= 2 * k + 1:
            last = tables[-1]
            tables.append(np.maximum(last[:, :-span], last[:, span:]))
            span *= 2
        for row in range(-k, k + 1):
            half = int(math.floor(math.sqrt(max(
                big.radius ** 2 - (row * res) ** 2, 0.0)) / res + 1e-9))
            width = 2 * half + 1
            p = width.bit_length() - 1
            T = tables[p]
            start = k - half
            rows = slice(k + row, k + row + ny)
            a = T[rows, start:start + nx]
            b = T[rows, start + width - (1 << p):
                  start + width - (1 << p) + nx]
            np.maximum(out, a, out=out)
            np.maximum(out, b, out=out)
    else:
        for ox, oy, up in zip(dx.tolist(), dy.tolist(), lift.tolist()):
            view = P[k + oy:k + oy + ny, k + ox:k + ox + nx]
            np.maximum(out, view - up, out=out)
    return out + max(allowance, 0.0)


# ------------------------------------------------------------- contouring

# which cell edges a contour crosses, by which corners are inside
# (bits: 1 lower left, 2 lower right, 4 upper right, 8 upper left;
#  edges: 0 bottom, 1 right, 2 top, 3 left)
_CASES = {1: ((3, 0),), 2: ((0, 1),), 3: ((3, 1),), 4: ((1, 2),),
          5: ((3, 0), (1, 2)), 6: ((0, 2),), 7: ((3, 2),), 8: ((2, 3),),
          9: ((0, 2),), 10: ((0, 1), (2, 3)), 11: ((1, 2),), 12: ((1, 3),),
          13: ((0, 1),), 14: ((3, 0),)}


def contours(F: np.ndarray, grid: Grid, z: float,
             cliff: float = math.inf) -> List[np.ndarray]:
    """Where ``F`` crosses zero, as polylines (n, 3) at height ``z``.  The
    border counts as outside, so every contour closes.  Where the two
    samples differ by more than ``cliff`` the crossing is put on the
    inside one: a wall is somewhere between them, and only the inside
    one is known to be clear of it."""
    ny0, nx0 = F.shape
    G = np.full((ny0 + 2, nx0 + 2), 1.0)
    G[1:-1, 1:-1] = np.where(np.isfinite(F), F, 1e9)
    ny, nx = G.shape
    inside = G <= 0
    code = (inside[:-1, :-1] * 1 + inside[:-1, 1:] * 2
            + inside[1:, 1:] * 4 + inside[1:, :-1] * 8)
    js, is_ = np.nonzero((code > 0) & (code < 15))
    if not len(js):
        return []
    codes = code[js, is_]
    nh = ny * nx

    def edge_key(e, j, i):
        # horizontal edges keyed by their left end, vertical by their foot
        if e == 0:
            return j * nx + i
        if e == 2:
            return (j + 1) * nx + i
        if e == 3:
            return nh + j * nx + i
        return nh + j * nx + i + 1

    pairs: List[Tuple[int, int]] = []
    for c, j, i in zip(codes.tolist(), js.tolist(), is_.tolist()):
        for a, b in _CASES[c]:
            pairs.append((edge_key(a, j, i), edge_key(b, j, i)))
    lines = _chain(pairs)

    def point(key: int) -> Tuple[float, float]:
        if key < nh:
            j, i = divmod(key, nx)
            return i + where(G[j, i], G[j, i + 1]), float(j)
        j, i = divmod(key - nh, nx)
        return float(i), j + where(G[j, i], G[j + 1, i])

    def where(fa: float, fb: float) -> float:
        if abs(fa - fb) > cliff:
            return 0.0 if fa <= 0 else 1.0
        return fa / (fa - fb) if fa != fb else 0.5

    out = []
    for line in lines:
        if len(line) < 3:
            continue
        uv = np.array([point(k) for k in line]) - 1.0      # unpad
        xyz = np.empty((len(uv), 3))
        xyz[:, 0] = grid.x0 + uv[:, 0] * grid.res
        xyz[:, 1] = grid.y0 + uv[:, 1] * grid.res
        xyz[:, 2] = z
        out.append(xyz)
    return out


def _chain(pairs: Sequence[Tuple[int, int]]) -> List[List[int]]:
    """Segments joined end to end into the longest lines they make."""
    nbr: Dict[int, List[int]] = {}
    for a, b in pairs:
        nbr.setdefault(a, []).append(b)
        nbr.setdefault(b, []).append(a)
    seen = set()
    lines = []
    starts = [k for k, v in nbr.items() if len(v) == 1] + list(nbr)
    for s in starts:
        if s in seen:
            continue
        line = [s]
        seen.add(s)
        cur = s
        while True:
            nxt = next((n for n in nbr[cur] if n not in seen), None)
            if nxt is None:
                if len(line) > 2 and s in nbr[cur]:
                    line.append(s)                  # a closed loop
                break
            line.append(nxt)
            seen.add(nxt)
            cur = nxt
        lines.append(line)
    return lines


def simplify(points: np.ndarray, tolerance: float) -> np.ndarray:
    """Douglas and Peucker's: the fewest points within ``tolerance`` of
    the line through them all."""
    n = len(points)
    if n < 3:
        return points
    keep = np.zeros(n, bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        a, b = stack.pop()
        if b - a < 2:
            continue
        seg = points[b] - points[a]
        span = points[a + 1:b] - points[a]
        length = float(np.dot(seg, seg))
        if length < 1e-18:
            dist = np.linalg.norm(span, axis=1)
        else:
            t = np.clip(span @ seg / length, 0.0, 1.0)
            dist = np.linalg.norm(span - t[:, None] * seg, axis=1)
        far = int(np.argmax(dist))
        if dist[far] > tolerance:
            mid = a + 1 + far
            keep[mid] = True
            stack.append((a, mid))
            stack.append((mid, b))
    return points[keep]


# -------------------------------------------------------------- toolpaths

@dataclass
class Toolpath:
    """What one operation made: moves in order, each ("rapid" | "plunge" |
    "feed", points (n, 3)) carrying on from where the last one ended."""

    operation: Operation
    moves: List[Tuple[str, np.ndarray]] = field(default_factory=list)
    seconds: float = 0.0          # how long it took to make

    def cutting_length(self) -> float:
        total = 0.0
        for kind, pts in self.moves:
            if kind != "rapid" and len(pts) > 1:
                total += float(np.linalg.norm(np.diff(pts, axis=0),
                                              axis=1).sum())
        return total

    def machining_minutes(self, rapid: float = 5000.0) -> float:
        """A rough running time, at the feeds asked for."""
        op = self.operation
        minutes = 0.0
        for kind, pts in self.moves:
            if len(pts) < 2:
                continue
            length = float(np.linalg.norm(np.diff(pts, axis=0),
                                          axis=1).sum())
            speed = {"rapid": rapid, "plunge": op.plunge}.get(kind, op.feed)
            minutes += length / max(speed, 1.0)
        return minutes

    def points(self, kinds: Iterable[str] = ("feed", "plunge")) -> np.ndarray:
        """Every point of the moves of these kinds, for drawing."""
        wanted = set(kinds)
        parts = [p for k, p in self.moves if k in wanted]
        return np.concatenate(parts) if parts else np.zeros((0, 3))


class _Builder:
    """Moves, put together: cuts, and the safe ways between them."""

    def __init__(self, clear: float, safe: float) -> None:
        self.clear = clear          # nothing is ever above this but air
        self.safe = safe            # where a program starts and ends
        self.moves: List[Tuple[str, np.ndarray]] = []
        self.at: Optional[np.ndarray] = None

    def _add(self, kind: str, pts: np.ndarray) -> None:
        pts = np.asarray(pts, float).reshape(-1, 3)
        if self.at is not None:
            pts = np.vstack([self.at, pts])
        if len(pts) >= 2:
            self.moves.append((kind, pts))
        self.at = pts[-1].copy()

    def start(self, x: float, y: float) -> None:
        self.at = np.array([x, y, self.safe])

    def cut(self, pts: np.ndarray, link: str = "retract",
            enter: Optional[float] = None, ramp: float = 0.0,
            reach: float = 0.0) -> None:
        """A cut along ``pts``.  ``link`` is how to get to its start:
        "feed" straight there (the caller knows it is clear), or "retract"
        up to the clearance height, across and down; ``enter`` is how low
        the rapid down may go before feeding."""
        pts = np.asarray(pts, float)
        first = pts[0]
        if self.at is None:
            self.start(first[0], first[1])
        if link == "feed":
            self._add("feed", first)
        else:
            if self.at[2] < self.clear - 1e-9:
                self._add("rapid", [self.at[0], self.at[1], self.clear])
            self._add("rapid", [first[0], first[1], self.clear])
            low = self.clear if enter is None else max(enter, first[2])
            low = min(low, self.clear)
            if low < self.clear - 1e-9:
                self._add("rapid", [first[0], first[1], low])
            steps = _ramp(pts, low, ramp, reach) if ramp > 0 else None
            if steps is not None:
                # down at a gentle angle, back and forth along the cut's
                # first stretch, rather than straight down into it
                self._add("plunge", steps)
            else:
                self._add("plunge", first)
        if len(pts) > 1:
            self._add("feed", pts[1:])

    def finish(self) -> List[Tuple[str, np.ndarray]]:
        if self.at is not None and self.at[2] < self.safe - 1e-9:
            self._add("rapid", [self.at[0], self.at[1], self.safe])
        return self.moves


def _ramp(pts: np.ndarray, top: float, angle: float,
          reach: float) -> Optional[np.ndarray]:
    """Points going down from ``top`` to the cut's start at ``angle``
    degrees, to and fro along its first stretch; None where that stretch
    is too short to ramp on (a plunge it is, then)."""
    first = np.asarray(pts[0], float)
    depth = top - first[2]
    if depth <= 1e-6:
        return None
    k = 1
    while k < len(pts) and np.hypot(*(pts[k][:2] - first[:2])) < 1e-6:
        k += 1
    if k >= len(pts):
        return None
    run = np.asarray(pts[k], float)[:2] - first[:2]
    length = float(np.hypot(*run))
    length = min(length, max(reach, 1e-6) * 4.0)
    if length < max(reach * 0.5, 0.5):
        return None
    direction = run / np.hypot(*run)
    total = depth / math.tan(math.radians(angle))
    legs = max(1, int(math.ceil(total / length)))
    drop = depth / legs
    out = []
    z = top
    for n in range(legs):
        z -= drop
        far = (n % 2) == 0
        xy = first[:2] + direction * length if far else first[:2]
        out.append([xy[0], xy[1], z])
    if legs % 2:
        out.append([first[0], first[1], first[2]])
    else:
        out[-1] = [first[0], first[1], first[2]]
    return np.array(out)


def _clear_line(mask: np.ndarray, grid: Grid, a: np.ndarray,
                b: np.ndarray) -> bool:
    """Whether every cell on the straight line from a to b is in ``mask``."""
    n = max(2, int(math.ceil(np.hypot(*(b[:2] - a[:2])) / (grid.res * 0.5))))
    t = np.linspace(0.0, 1.0, n)
    i, j = grid.index(a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
    return bool(mask[j, i].all())


def _area_field(grid: Grid, stock: Stock, reach: float) -> np.ndarray:
    """Negative inside the stock's outline grown by ``reach``: where the
    tool's axis may go to cut the stock's sides."""
    X, Y = np.meshgrid(grid.xs(), grid.ys())
    return np.maximum.reduce([stock.xmin - reach - X, X - stock.xmax - reach,
                              stock.ymin - reach - Y, Y - stock.ymax - reach])


def _levels(top: float, bottom: float, step: float) -> List[float]:
    if top <= bottom + 1e-9:
        return []
    n = max(1, int(math.ceil((top - bottom) / max(step, 1e-3) - 1e-9)))
    return [top - (top - bottom) * (k + 1) / n for k in range(n)]


def roughing(op: Operation, CL: np.ndarray, grid: Grid,
             stock: Stock, floor: float, builder: _Builder,
             material=None, ramp: float = 3.0) -> None:
    """Level by level, back and forth through everywhere the tip may go,
    then once round the edge of it to leave an even wall.  ``material``,
    when an earlier setup has cut some of the block away, is how high it
    still stands at each cell: no cutting where nothing is left."""
    tool = op.tool
    area = _area_field(grid, stock, tool.radius * 0.95)
    reach = Tool("flat", tool.diameter)
    step = max(1, int(round(op.stepover / grid.res)))
    bottom = max(floor, float(np.nanmin(CL)))
    above = stock.zmax
    for z in _levels(stock.zmax, bottom, op.stepdown):
        F = np.maximum(CL - z, area)
        if material is not None:
            # material between this level and the one above, anywhere
            # under the tool: where there is none, nothing to cut
            top, bottom = material
            with np.errstate(invalid="ignore"):
                here = np.isfinite(top) & (top > z + 1e-6) & (
                    bottom < z + op.stepdown + 1e-6)
            near = cutter_field(here.astype(float), grid, reach) > 0.5
            F = np.where(near, F, np.maximum(F, grid.res))
        mask = F <= 0
        if not mask.any():
            above = z
            continue
        # rows at the stepover, starting half a step in from the bottom
        segments: List[np.ndarray] = []
        rows = range(step // 2, grid.ny, step)
        for j in rows:
            line = mask[j]
            if not line.any():
                continue
            edges = np.diff(np.concatenate([[0], line.astype(np.int8), [0]]))
            starts = np.nonzero(edges == 1)[0]
            ends = np.nonzero(edges == -1)[0] - 1
            y = grid.y0 + j * grid.res
            for s, e in zip(starts.tolist(), ends.tolist()):
                xa = grid.x0 + s * grid.res
                xb = grid.x0 + e * grid.res
                segments.append(np.array([[xa, y, z], [xb, y, z]]))
        enter = min(above, stock.zmax) + 1.0
        _link_segments(segments, mask, grid, builder, enter, ramp,
                       tool.radius)
        for ring in contours(F, grid, z, grid.res * 3):
            ring = simplify(ring, grid.res * 0.25)
            if len(ring) >= 2:
                builder.cut(ring, "retract", enter, ramp, tool.radius)
        above = z


def _link_segments(segments: List[np.ndarray], mask: np.ndarray,
                   grid: Grid, builder: _Builder, enter: float,
                   ramp: float = 0.0, reach: float = 0.0) -> None:
    """Cut the segments nearest first, either way round, feeding straight
    from one to the next where that stays inside the cleared area."""
    left = list(range(len(segments)))
    while left:
        here = builder.at
        best, flip, gap = left[0], False, math.inf
        if here is not None:
            for n in left:
                s = segments[n]
                for end, rev in ((s[0], False), (s[-1], True)):
                    d = float(np.hypot(*(end[:2] - here[:2])))
                    if d < gap:
                        best, flip, gap = n, rev, d
        left.remove(best)
        seg = segments[best][::-1] if flip else segments[best]
        link = "retract"
        if (here is not None and abs(here[2] - seg[0][2]) < 1e-6
                and _clear_line(mask, grid, here, seg[0])):
            link = "feed"
        builder.cut(seg, link, enter, ramp, reach)


def waterline(op: Operation, CL: np.ndarray, grid: Grid, stock: Stock,
              floor: float, builder: _Builder) -> None:
    """The part's outline at each height, followed round: a fine finish on
    walls.  On gentle slopes the rings get far apart, which is what the
    raster pass is for; ``steep`` keeps them to steep walls only."""
    area = _area_field(grid, stock, op.tool.radius * 0.95)
    lowest = float(np.nanmin(CL))
    bottom = max(floor, lowest)
    if op.steep > 0:
        gy, gx = np.gradient(CL, grid.res)
        slope = np.degrees(np.arctan(np.hypot(gx, gy)))
        wall = slope >= op.steep
        # a ring sits at the foot of its wall, where the field is flat:
        # widen the walls a little so it still counts as on one
        for _ in range(max(2, int(round(op.tool.radius * 0.25
                                       / grid.res)))):
            grown = wall.copy()
            grown[1:] |= wall[:-1]
            grown[:-1] |= wall[1:]
            grown[:, 1:] |= wall[:, :-1]
            grown[:, :-1] |= wall[:, 1:]
            wall = grown
    else:
        wall = None
    tops = float(np.nanmax(CL))
    for z in _levels(min(stock.zmax, tops), bottom, op.stepdown):
        if z <= bottom + 1e-6:
            continue
        F = np.maximum(CL - z, area)
        for ring in contours(F, grid, z, grid.res * 3):
            if wall is not None:
                i, j = grid.index(ring[:, 0], ring[:, 1])
                keep = wall[j, i]
                closed = np.allclose(ring[0], ring[-1])
                if closed and not keep.all() and keep.any():
                    # start the ring where it leaves a wall, so a wall
                    # across the seam comes out in one piece
                    turn = int(np.argmin(keep))
                    ring = np.vstack([ring[turn:-1], ring[:turn + 1]])
                    keep = np.concatenate([keep[turn:-1], keep[:turn + 1]])
                for piece in _runs(ring, keep):
                    if _length(piece) < op.tool.diameter * 0.5:
                        continue
                    builder.cut(simplify(piece, grid.res * 0.25),
                                "retract", z + op.stepdown + 1.0)
                continue
            # skip the stock's own outline: only the part's walls
            i, j = grid.index(ring[:, 0], ring[:, 1])
            if (np.abs(area[j, i]) < grid.res * 1.5).all():
                continue
            builder.cut(simplify(ring, grid.res * 0.25), "retract",
                        z + op.stepdown + 1.0)


def _length(points: np.ndarray) -> float:
    return float(np.linalg.norm(np.diff(points, axis=0), axis=1).sum())


def _runs(points: np.ndarray, keep: np.ndarray) -> List[np.ndarray]:
    out = []
    edges = np.diff(np.concatenate([[0], keep.astype(np.int8), [0]]))
    for s, e in zip(np.nonzero(edges == 1)[0], np.nonzero(edges == -1)[0]):
        if e - s >= 2:
            out.append(points[s:e])
    return out


def raster(op: Operation, CL: np.ndarray, grid: Grid, stock: Stock,
           floor: float, builder: _Builder) -> None:
    """Back and forth along lines ``stepover`` apart, at ``angle`` to X,
    the tip riding the cutter field.  Each line runs on into the next
    along the stock's edge, so the tool hardly ever lifts."""
    reach = op.tool.radius * 0.95
    xa, xb = stock.xmin - reach, stock.xmax + reach
    ya, yb = stock.ymin - reach, stock.ymax + reach
    a = math.radians(op.angle)
    d = np.array([math.cos(a), math.sin(a)])          # along a line
    n = np.array([-d[1], d[0]])                       # across the lines
    corners = np.array([[xa, ya], [xb, ya], [xb, yb], [xa, yb]])
    along = corners @ d
    across = corners @ n
    lo, hi = across.min(), across.max()
    count = max(1, int(math.ceil((hi - lo) / max(op.stepover, 1e-3))))
    spacing = grid.res * 0.5
    tolerance = min(0.005, grid.res * 0.05)
    previous = None
    for k in range(count + 1):
        c = lo + (hi - lo) * k / count
        s = np.arange(along.min(), along.max() + spacing, spacing)
        pts = c * n[None, :] + s[:, None] * d[None, :]
        inside = ((pts[:, 0] >= xa - 1e-9) & (pts[:, 0] <= xb + 1e-9)
                  & (pts[:, 1] >= ya - 1e-9) & (pts[:, 1] <= yb + 1e-9))
        pts = pts[inside]
        if len(pts) < 2:
            continue
        if k % 2:
            pts = pts[::-1]
        z = np.maximum(grid.sample_safe(CL, pts[:, 0], pts[:, 1],
                                        grid.res * 3), floor)
        line = _stairs(np.column_stack([pts, z]), spacing * 2)
        line = simplify(line, tolerance)
        if previous is not None:
            # to the next line's start along the edge, riding the field
            bridge = _ride(previous, line[0], CL, grid, floor, spacing)
            builder.cut(np.vstack([bridge, line]), "feed")
        else:
            builder.cut(line, "retract")
        previous = line[-1]


def _stairs(line: np.ndarray, rise: float) -> np.ndarray:
    """Up and down walls square: a straight line between a point below a
    wall and one on top would cut through its edge, so climb before
    moving over, and move over before dropping."""
    dz = np.diff(line[:, 2])
    steep = np.nonzero(np.abs(dz) > rise)[0]
    if not len(steep):
        return line
    out = []
    last = 0
    for k in steep.tolist():
        out.append(line[last:k + 1])
        a, b = line[k], line[k + 1]
        if b[2] > a[2]:
            out.append(np.array([[a[0], a[1], b[2]]]))     # climb first
        else:
            out.append(np.array([[b[0], b[1], a[2]]]))     # then drop
        last = k + 1
    out.append(line[last:])
    return np.vstack(out)


def _ride(a: np.ndarray, b: np.ndarray, CL: np.ndarray, grid: Grid,
          floor: float, spacing: float) -> np.ndarray:
    n = max(2, int(math.ceil(np.hypot(*(b[:2] - a[:2])) / spacing)))
    t = np.linspace(0.0, 1.0, n)[1:-1]
    x = a[0] + (b[0] - a[0]) * t
    y = a[1] + (b[1] - a[1]) * t
    z = np.maximum(grid.sample_safe(CL, x, y, grid.res * 3), floor)
    return _stairs(np.column_stack([x, y, z]), spacing * 2)


# ----------------------------------------------------------------- setups

def turn(side: str) -> np.ndarray:
    return np.array(_TURNS.get(side, _TURNS["top"]), float)


def orient(tris: np.ndarray, stock: "Stock", side: str
           ) -> Tuple[np.ndarray, "Stock"]:
    """The part and its block turned so ``side`` faces up, about the
    block's middle: what the machine sees after the part is flipped."""
    if side == "top":
        return tris, stock
    R = turn(side)
    middle = np.array([(stock.xmin + stock.xmax) / 2,
                       (stock.ymin + stock.ymax) / 2,
                       (stock.zmin + stock.zmax) / 2])
    moved = (tris.reshape(-1, 3) - middle) @ R.T + middle
    corners = np.array([[x, y, z] for x in (stock.xmin, stock.xmax)
                        for y in (stock.ymin, stock.ymax)
                        for z in (stock.zmin, stock.zmax)])
    corners = (corners - middle) @ R.T + middle
    low, high = corners.min(axis=0), corners.max(axis=0)
    return (moved.reshape(tris.shape),
            Stock(low[0], low[1], low[2], high[0], high[1], high[2]))


def unorient(points: np.ndarray, stock: "Stock", side: str) -> np.ndarray:
    """Points from a turned setup back into the part's own coordinates,
    for showing a flipped setup's paths on the part.  ``stock`` is the
    part's own block, unturned."""
    if side == "top":
        return points
    R = turn(side)
    middle = np.array([(stock.xmin + stock.xmax) / 2,
                       (stock.ymin + stock.ymax) / 2,
                       (stock.zmin + stock.zmax) / 2])
    return (np.asarray(points) - middle) @ R + middle


# ------------------------------------------------------------------- jobs

@dataclass
class MillJob:
    """A part, the stock round it, and the operations, in order."""

    stock: Stock
    operations: List[Operation] = field(default_factory=list)
    floor: Optional[float] = None    # lowest the tool goes; stock bottom
    clearance: float = 3.0           # above the stock, for moving across
    safe: float = 10.0               # above the stock, at start and end
    resolution: float = 0.0          # 0 picks one from the smallest tool
    side: str = "top"                # which side faces up: one setup
    name: str = ""

    def label(self) -> str:
        return self.name or "Setup, %s up" % self.side

    def to_dict(self) -> dict:
        return {"stock": self.stock.to_dict(),
                "operations": [op.to_dict() for op in self.operations],
                "floor": self.floor, "clearance": self.clearance,
                "safe": self.safe, "resolution": self.resolution,
                "side": self.side, "name": self.name}

    @classmethod
    def from_dict(cls, data: dict) -> "MillJob":
        return cls(Stock.from_dict(data["stock"]),
                   [Operation.from_dict(o) for o in data.get("operations",
                                                            [])],
                   data.get("floor"), float(data.get("clearance", 3.0)),
                   float(data.get("safe", 10.0)),
                   float(data.get("resolution", 0.0)),
                   (data.get("side") if data.get("side") in SIDES
                    else "top"), str(data.get("name", "")))


@dataclass
class Setup:
    """One way the part is held, kept with the part: which side faces
    up, how much bigger than the part the block is, and the operations.
    The block itself is worked out from the part each time, so it follows
    the part when the part changes."""

    name: str = "Setup 1"
    side: str = "top"
    margin: float = 3.0              # stock beyond the part, each side
    top: float = 1.0                 # and above it
    operations: List[Operation] = field(default_factory=list)
    resolution: float = 0.0

    def job(self, tris: np.ndarray) -> "MillJob":
        """This setup as a job on a part's triangles.  The block is
        sized on the part as it sits, before it is turned, so every setup
        of a part works one and the same block."""
        stock = Stock.around(tris, side=self.margin, top=self.top)
        return MillJob(stock, list(self.operations),
                       resolution=self.resolution, side=self.side,
                       name=self.name)

    def to_dict(self) -> dict:
        return {"name": self.name, "side": self.side,
                "margin": self.margin, "top": self.top,
                "operations": [op.to_dict() for op in self.operations],
                "resolution": self.resolution}

    @classmethod
    def from_dict(cls, data: dict) -> "Setup":
        side = data.get("side", "top")
        return cls(str(data.get("name", "Setup 1")),
                   side if side in SIDES else "top",
                   float(data.get("margin", 3.0)),
                   float(data.get("top", 1.0)),
                   [Operation.from_dict(o)
                    for o in data.get("operations", [])],
                   float(data.get("resolution", 0.0)))

    @classmethod
    def starter(cls, name: str = "Setup 1", side: str = "top") -> "Setup":
        """What a new setup starts with: rough with an 6 mm flat, finish
        the walls and the rest with a 3 mm ball."""
        return cls(name, side, operations=[
            Operation("roughing", Tool("flat", 6.0, number=1),
                      stepover=2.7, stepdown=2.0, allowance=0.3),
            Operation("waterline", Tool("ball", 3.0, number=2),
                      stepdown=0.4, steep=45.0),
            Operation("raster", Tool("ball", 3.0, number=2),
                      stepover=0.3)])


def run_setups(setups: Sequence[Setup], tris: np.ndarray,
               progress=None) -> List[Tuple["MillResult", np.ndarray]]:
    """Each setup in order, each knowing what the ones before it left;
    (result, simulated block) for each."""
    out: List[Tuple[MillResult, np.ndarray]] = []
    for n, setup in enumerate(setups):
        if progress is not None:
            progress(n, setup)
        before = out[-1] if out else None
        result = run(setup.job(tris), tris, before)
        out.append((result, simulate(result)))
    return out


@dataclass
class MillResult:
    grid: Grid
    part: np.ndarray                 # the part's height field
    toolpaths: List[Toolpath]
    seconds: float = 0.0
    stock: Optional[Stock] = None    # as the machine sees it, turned
    side: str = "top"
    # what an earlier setup left, as heights; NaN cut through; None fresh
    material: Optional[np.ndarray] = None


def pick_resolution(job: MillJob) -> float:
    if job.resolution > 0:
        return job.resolution
    smallest = min((op.tool.diameter for op in job.operations), default=6.0)
    return float(min(0.25, max(0.04, smallest / 30.0)))


def carried(before: "MillResult", left: np.ndarray, job: "MillJob",
            grid: "Grid") -> Optional[np.ndarray]:
    """What an earlier setup left of the block, as the next sees it: how
    high material stands in each cell of ``grid``, NaN where it was cut
    right through.  Only between setups turned over end to end (top and
    bottom, front and back, left and right), whose columns are the same
    columns: for any other turn there is no telling from a height field,
    and None says so."""
    pairs = {frozenset(("top", "bottom")), frozenset(("front", "back")),
             frozenset(("left", "right"))}
    if before.side == job.side:
        same = True
    elif frozenset((before.side, job.side)) in pairs:
        same = False
    else:
        return None
    stock = job.stock
    X, Y = np.meshgrid(grid.xs(), grid.ys())
    middle = np.array([(stock.xmin + stock.xmax) / 2,
                       (stock.ymin + stock.ymax) / 2,
                       (stock.zmin + stock.zmax) / 2])
    pts = np.stack([X.ravel(), Y.ravel(),
                    np.full(X.size, middle[2])], axis=1)
    # from this setup's frame to the part's, then to the earlier one's
    here = unorient(pts, stock, job.side)
    there, _s = orient(here.reshape(-1, 1, 3), stock, before.side)
    there = there.reshape(-1, 3)
    bstock = before.stock
    inside = ((there[:, 0] >= bstock.xmin) & (there[:, 0] <= bstock.xmax)
              & (there[:, 1] >= bstock.ymin) & (there[:, 1] <= bstock.ymax))
    heights = np.full(len(pts), np.nan)
    heights[inside] = before.grid.sample(
        np.nan_to_num(left, nan=bstock.zmin), there[inside, 0],
        there[inside, 1])
    turned = orient(np.zeros((1, 3, 3)), stock, job.side)[1]
    if same:
        top = heights
        bottom = np.where(np.isfinite(heights), turned.zmin, np.nan)
    else:
        # turned over: what was the cut surface is now underneath; the
        # column runs down from the untouched face, as deep as was left
        left_over = heights - bstock.zmin
        through = ~(left_over > 1e-3)
        top = np.where(through, np.nan, turned.zmax)
        bottom = np.where(through, np.nan, turned.zmax - left_over)
    return np.stack([top.reshape(X.shape), bottom.reshape(X.shape)])


def run(job: MillJob, tris: np.ndarray,
        before: Optional[Tuple["MillResult", np.ndarray]] = None
        ) -> MillResult:
    """Every operation's toolpath, in order; ``before`` is an earlier
    setup's result and what its simulation left, so this one does not
    cut air where that one cut through."""
    started = time.perf_counter()
    tris, stock = orient(tris, job.stock, job.side)
    floor = stock.zmin if job.floor is None else job.floor
    reach = max((op.tool.radius for op in job.operations), default=3.0)
    margin = reach * 2 + 1.0
    grid = Grid.covering(stock.xmin - margin, stock.ymin - margin,
                         stock.xmax + margin, stock.ymax + margin,
                         pick_resolution(job))
    H = height_map(tris, grid, floor)
    material = None
    if before is not None:
        material = carried(before[0], before[1], job, grid)
    fields: Dict[Tuple, np.ndarray] = {}
    out = []
    for op in job.operations:
        began = time.perf_counter()
        key = (op.tool.kind, op.tool.diameter, op.tool.corner, op.allowance)
        CL = fields.get(key)
        if CL is None:
            CL = fields[key] = cutter_field(H, grid, op.tool, op.allowance)
        builder = _Builder(stock.zmax + job.clearance, stock.zmax + job.safe)
        if op.kind == "roughing":
            removable = None
            if material is not None:
                # only what stands above the part is there to cut
                top, bottom = material
                keep = np.isfinite(top) & (top > H + op.allowance + 0.05)
                removable = (np.where(keep, top, np.nan),
                             np.where(keep, bottom, np.nan))
            roughing(op, CL, grid, stock, floor, builder, removable,
                     ramp=3.0 if op.tool.kind != "ball" else 0.0)
        elif op.kind == "waterline":
            waterline(op, CL, grid, stock, floor, builder)
        else:
            raster(op, CL, grid, stock, floor, builder)
        out.append(Toolpath(op, builder.finish(),
                            time.perf_counter() - began))
    result = MillResult(grid, H, out, time.perf_counter() - started, stock,
                        job.side)
    result.material = material
    return result


# --------------------------------------------------------------- simulate

def simulate(result: MillResult, stock: Optional[Stock] = None,
             upto: Optional[int] = None,
             start: Optional[np.ndarray] = None) -> np.ndarray:
    """What is left of the block after the toolpaths (all, or the first
    ``upto``), as heights on the result's grid; NaN off the block.  The
    block is the result's own unless another is given; ``start`` is what
    an earlier setup left of it, when there is one, on the same grid."""
    grid = result.grid
    stock = stock or result.stock
    X, Y = np.meshgrid(grid.xs(), grid.ys())
    on = ((X >= stock.xmin) & (X <= stock.xmax)
          & (Y >= stock.ymin) & (Y <= stock.ymax))
    S = np.where(on, stock.zmax, np.nan)
    if start is None and getattr(result, "material", None) is not None:
        start = np.where(np.isnan(result.material[0]), stock.zmin,
                         result.material[0])
    if start is not None:
        S = np.fmin(S, start)
    for path in result.toolpaths[:upto]:
        tool = path.operation.tool
        T = np.full((grid.ny, grid.nx), np.inf)
        for kind, pts in path.moves:
            if kind == "rapid" or len(pts) < 2:
                continue
            seg = np.diff(pts, axis=0)
            length = np.hypot(seg[:, 0], seg[:, 1])
            steps = np.maximum(1, np.ceil(length / (grid.res * 0.5))
                               ).astype(np.int64)
            owner = np.repeat(np.arange(len(seg)), steps)
            first = np.concatenate([[0], np.cumsum(steps)[:-1]])
            t = (np.arange(steps.sum()) - np.repeat(first, steps)
                 ) / np.repeat(steps, steps)
            p = pts[owner] + seg[owner] * t[:, None]
            p = np.vstack([p, pts[-1:]])
            i, j = grid.index(p[:, 0], p[:, 1])
            np.minimum.at(T, (j, i), p[:, 2])
        k, dx, dy, lift = _offsets(tool, grid.res)
        ny, nx = T.shape
        P = np.full((ny + 2 * k, nx + 2 * k), np.inf)
        P[k:k + ny, k:k + nx] = T
        cut = np.full_like(T, np.inf)
        for ox, oy, up in zip(dx.tolist(), dy.tolist(), lift.tolist()):
            view = P[k - oy:k - oy + ny, k - ox:k - ox + nx]
            np.minimum(cut, view + up, out=cut)
        S = np.fmin(S, np.where(on, cut, np.nan))
        S[~on] = np.nan
    return S


# ----------------------------------------------------------------- G-code

def gcode(result: MillResult, stock: Optional[Stock] = None,
          origin: Optional[Tuple[float, float, float]] = None,
          title: str = "InventCraft") -> str:
    """The toolpaths as G-code for a 3-axis mill (LinuxCNC, Mach, GRBL
    style), in millimetres, relative to ``origin``: by default the top of
    the stock at its lower left corner."""
    stock = stock or result.stock
    ox, oy, oz = origin if origin is not None else (stock.xmin, stock.ymin,
                                                   stock.zmax)
    lines = ["(%s 3D milling, %s up)" % (title.replace("(", "[").replace(
        ")", "]"), result.side),
             "(stock %.3f x %.3f x %.3f mm, origin at its top lower left)"
             % (stock.xmax - stock.xmin, stock.ymax - stock.ymin,
                stock.zmax - stock.zmin),
             "G21 G90 G17 G94"]
    tool_now = None

    def fmt(v: float) -> str:
        s = "%.4f" % v
        s = s.rstrip("0").rstrip(".")
        return "0" if s in ("-0", "") else s

    for path in result.toolpaths:
        op = path.operation
        lines.append("(%s)" % op.label().replace("(", "[").replace(")", "]"))
        if tool_now != op.tool.number:
            lines.append("M5")
            lines.append("T%d M6 (%s)" % (op.tool.number, op.tool.label()))
            tool_now = op.tool.number
        lines.append("S%d M3" % int(round(op.spindle)))
        mode = None
        feed = None
        last = None
        for kind, pts in path.moves:
            for p in pts[1:] if last is not None else pts:
                x, y, z = p[0] - ox, p[1] - oy, p[2] - oz
                axes = []
                for name, v, k in (("X", x, 0), ("Y", y, 1), ("Z", z, 2)):
                    if last is None or fmt(v) != fmt(last[k]):
                        axes.append(name + fmt(v))
                if not axes:
                    continue                # no move at this precision
                words = []
                g = "G0" if kind == "rapid" else "G1"
                if g != mode:
                    words.append(g)
                    mode = g
                words += axes
                if g == "G1":
                    want = op.plunge if kind == "plunge" else op.feed
                    if want != feed:
                        words.append("F%s" % fmt(want))
                        feed = want
                lines.append(" ".join(words))
                last = (x, y, z)
    lines += ["M5", "G0 Z%s" % fmt(stock.zmax + 10 - oz), "M30", ""]
    return "\n".join(lines)
