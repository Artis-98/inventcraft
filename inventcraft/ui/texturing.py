"""Pictures and bump maps laid over faces.

An appearance's picture and its bump each have a size and an angle of
their own.  The graphics card takes one set of coordinates for both, so
the two are made into a matching pair of tiles here once, kept in the
settings folder, and laid on with the picture's own turn put into the
face's coordinates: that way the normal view, the ray traced one and a
render all show the same thing.
"""
from __future__ import annotations

import dataclasses
import hashlib
import math
import os
from typing import Optional, Tuple

import numpy as np

SIDE = 1024                         # pixels along a tile that is made here


def is_bumped(look) -> bool:
    return abs(float(getattr(look, "bump", 0.0) or 0.0)) > 1e-3


def is_plain(look) -> bool:
    """Whether the picture can be laid on as it is, square to the face."""
    return not is_bumped(look) and not any(
        abs(float(getattr(look, k, 0.0) or 0.0)) > 1e-6
        for k in ("texture_rotation", "texture_x", "texture_y"))


def lattice(ratio: float, turn: float) -> Tuple[int, int, int]:
    """A tile that both pictures repeat across without a seam.

    ``ratio`` is how many bump tiles go across one picture tile and
    ``turn`` the bump's angle against the picture.  The answer (n, p, q)
    is n picture tiles, whose edge is p bump tiles along and q up: the
    nearest such to what was asked.
    """
    best, found = None, (1, 1, 0)
    c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
    for n in range(1, 5):
        x, y = n * ratio * c, n * ratio * s
        for p in {math.floor(x), math.ceil(x)}:
            for q in {math.floor(y), math.ceil(y)}:
                if not p and not q:
                    continue
                off = math.hypot(p - x, q - y) / (n * ratio) + 0.004 * n
                if best is None or off < best - 1e-12:
                    best, found = off, (n, p, q)
    return found


def _pixels(path: str, side: int) -> np.ndarray:
    from PySide6 import QtCore, QtGui
    image = QtGui.QImage(path)
    if image.isNull():
        raise ValueError("Unreadable picture: " + path)
    image = image.scaled(side, side, QtCore.Qt.IgnoreAspectRatio,
                         QtCore.Qt.SmoothTransformation
                         ).convertToFormat(QtGui.QImage.Format_RGB888)
    raw = np.frombuffer(image.constBits(), np.uint8)
    return raw.reshape(side, image.bytesPerLine())[:, :side * 3].reshape(
        side, side, 3).copy()


def _keep(pixels: np.ndarray, path: str) -> None:
    from PySide6 import QtGui
    pixels = np.ascontiguousarray(pixels)
    h, w = pixels.shape[:2]
    # squeezed lightly: noise hardly gets smaller, and it took most of the
    # time
    if not QtGui.QImage(pixels.data, w, h, 3 * w,
                        QtGui.QImage.Format_RGB888).save(path, "PNG", 85):
        raise OSError("could not write " + path)


def _sample(tile: np.ndarray, u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """A repeating picture read between its pixels; v up, 0 to 1 a tile."""
    n = tile.shape[0]
    x, y = u * n - 0.5, (1.0 - v) * n - 0.5
    x0, y0 = np.floor(x).astype(int), np.floor(y).astype(int)
    fx, fy = x - x0, y - y0
    at = lambda i, j: tile[(y0 + j) % n, (x0 + i) % n]     # noqa: E731
    return ((at(0, 0) * (1 - fx) + at(1, 0) * fx) * (1 - fy)
            + (at(0, 1) * (1 - fx) + at(1, 1) * fx) * fy)


def height(path: str, side: int = SIDE) -> np.ndarray:
    """A picture's light and dark as heights 0 to 1."""
    return _pixels(path, side).astype(np.float32) @ np.array(
        [.213, .715, .072], np.float32) / 255.0


def normals(h: np.ndarray, strength: float) -> np.ndarray:
    """Heights as a normal map, wrapped at its edges: as steep whatever
    number of pixels it is made of."""
    strength *= h.shape[0] / SIDE
    dx = (np.roll(h, -1, 1) - np.roll(h, 1, 1)) * (strength * 8.0)
    # rows run down the picture and v runs up it
    dy = (np.roll(h, 1, 0) - np.roll(h, -1, 0)) * (strength * 8.0)
    n = np.dstack([-dx, -dy, np.ones_like(h)])
    n /= np.linalg.norm(n, axis=2)[:, :, None]
    return np.clip(n * 127.5 + 128.0, 0, 255).astype(np.uint8)


def folder() -> str:
    from ..core import prefs
    path = os.path.join(prefs.config_dir(), "textures")
    if path != _FOLDER[0] or not os.path.isdir(path):
        os.makedirs(path, exist_ok=True)
        _FOLDER[0] = path
    return path


_FOLDER = [""]


def tiles(look, base: str = "") -> Optional[Tuple[str, str, float]]:
    """(picture, normal map or "", millimetres across the pair) for an
    appearance; None when there is nothing to lay on."""
    from ..core import fileformat
    return fileformat.looked_up(
        ("tiles", dataclasses.astuple(look), base),
        lambda: _tiles(look, base))


def _tiles(look, base: str) -> Optional[Tuple[str, str, float]]:
    from ..core import materials
    colour = materials.texture_file(look, base)
    bump = materials.bump_file(look, base) if is_bumped(look) else ""
    if not colour and not bump:
        return None
    size = max(0.1, float(look.texture_scale))
    if not bump:
        return colour, "", size
    own = bool(look.bump_map)
    across = max(0.1, float(look.bump_scale)) if own and look.bump_scale > 0 \
        else size
    turn = float(look.bump_rotation) if own else 0.0
    if not colour:
        size, (n, p, q) = across, (1, 1, 0)
        # nothing to turn against: the caller turns the whole
    else:
        n, p, q = lattice(size / across, turn)
    stamp = "|".join("%s:%d" % (f, os.stat(f).st_mtime_ns)
                     for f in (colour, bump) if f)
    key = hashlib.sha1(("5|%s|%d|%d|%d|%.3f" % (
        stamp, n, p, q, look.bump)).encode("utf-8")).hexdigest()[:20]
    flat = os.path.join(folder(), key + ".bump.png")
    # with no picture of its own the finish's colour is on the surface, and
    # the tile over it is white
    painted = os.path.join(folder(), "white.png") if not colour else \
        colour if n == 1 else os.path.join(folder(), key + ".tile.png")
    if not os.path.isfile(flat):
        # the pictures that ship are half as many pixels as a tile
        h = height(bump, SIDE // 2 if (n, p, q) == (1, 1, 0) else SIDE)
        if (n, p, q) != (1, 1, 0):
            at = (np.arange(SIDE) + 0.5) / SIDE
            u, v = np.meshgrid(at, at[::-1])
            h = _sample(h, u * p + v * q, v * p - u * q)
        # as steep on a fine tile as on a coarse one
        _keep(normals(h, float(look.bump)), flat)
    if painted != colour and not os.path.isfile(painted):
        if colour:
            tile = _pixels(colour, SIDE // n)
            _keep(np.tile(tile, (n, n, 1)), painted)
        else:
            _keep(np.full((8, 8, 3), 255, np.uint8), painted)
    return painted, flat, size * n


# ------------------------------------------------------------- on a face


def _nodes(face, look, size: float, extent):
    """One face for the graphics card: its corners and triangles, with
    coordinates on the tile, turned, moved and in millimetres."""
    from OCP.BRep import BRep_Tool
    from OCP.BRepLib import BRepLib_ToolTriangulatedShape
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepTools import BRepTools
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    place = TopLoc_Location()
    tri = BRep_Tool.Triangulation_s(face, place)
    if tri is None:
        BRepMesh_IncrementalMesh(face, 0.1, False, 0.3, False)
        tri = BRep_Tool.Triangulation_s(face, place)
    if tri is None or not tri.HasUVNodes():
        return None
    if not tri.HasNormals():
        BRepLib_ToolTriangulatedShape.ComputeNormals_s(face, tri)
    (lu, lv), upright = extent
    u0, u1, v0, v1 = BRepTools.UVBounds_s(face)
    turn = math.radians(float(look.texture_rotation)
                        if look.texture or not look.bump_map
                        else float(look.bump_rotation))
    c, s = math.cos(turn) / size, math.sin(turn) / size
    ku, kv = lu / (u1 - u0), lv / (v1 - v0)
    moved = not place.IsIdentity()
    move = place.Transformation()
    back = face.Orientation() == TopAbs_REVERSED
    # a hair in front of the body's own face, which a ray would else meet
    # at the very same place
    lift = max(lu, lv) * 1e-4
    dx, dy = look.texture_x, look.texture_y
    corners = []
    for i in range(1, tri.NbNodes() + 1):
        p, n, w = tri.Node(i), tri.Normal(i), tri.UVNode(i)
        x, y = (w.X() - u0) * ku, (w.Y() - v0) * kv
        if upright:
            x, y = lv - y, x        # stood up: the first direction is up
        x, y = x - dx, y - dy
        if moved:
            p.Transform(move)
            n.Transform(move)
        nx, ny, nz = n.X(), n.Y(), n.Z()
        if back:
            nx, ny, nz = -nx, -ny, -nz
        corners.append((p.X() + nx * lift, p.Y() + ny * lift,
                        p.Z() + nz * lift, nx, ny, nz,
                        x * c + y * s, y * c - x * s))
    corner = []
    for i in range(1, tri.NbTriangles() + 1):
        a, b, d = tri.Triangle(i).Get()
        corner.append((a, d, b) if back else (a, b, d))
    return corners, corner


def lifted(face, far: float):
    """The same face a hair off the part's own, its triangles moved out
    along their normals.  Two faces in one place are told apart by an
    offset when they are drawn, but a ray meets whichever rounding says."""
    from OCP.BRep import BRep_Builder, BRep_Tool
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    from OCP.BRepLib import BRepLib_ToolTriangulatedShape
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopLoc import TopLoc_Location
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt
    place = TopLoc_Location()
    if BRep_Tool.Triangulation_s(face, place) is None:
        BRepMesh_IncrementalMesh(face, 0.1, False, 0.3, False)
    own = TopoDS.Face_s(BRepBuilderAPI_Copy(face, False, True).Shape())
    tri = BRep_Tool.Triangulation_s(own, place)
    if tri is None:
        return face
    tri = tri.Copy()
    if not tri.HasNormals():
        BRepLib_ToolTriangulatedShape.ComputeNormals_s(own, tri)
    out = -far if own.Orientation() == TopAbs_REVERSED else far
    for i in range(1, tri.NbNodes() + 1):
        p, n = tri.Node(i), tri.Normal(i)
        tri.SetNode(i, gp_Pnt(p.X() + n.X() * out, p.Y() + n.Y() * out,
                              p.Z() + n.Z() * out))
    BRep_Builder().UpdateFace(own, tri)
    return own


def mesh_steps(faces, look, size: float, extents):
    """Faces as one lot of triangles, stopping for breath after each;
    comes to None when there are none."""
    from OCP.Graphic3d import Graphic3d_ArrayOfTriangles
    parts = []
    for face, extent in zip(faces, extents):
        if extent is None:
            continue
        try:
            part = _nodes(face, look, size, extent)
        except Exception:                               # noqa: BLE001
            continue                # a face without a proper surface
        if part is not None and part[1]:
            parts.append(part)
        yield
    if not parts:
        return None
    out = Graphic3d_ArrayOfTriangles(
        sum(len(p[0]) for p in parts), 3 * sum(len(p[1]) for p in parts),
        True, False, True)
    start = 0
    for corners, triangles in parts:
        for corner in corners:
            out.AddVertex(*corner)
        for a, b, d in triangles:
            out.AddEdges(a + start, b + start, d + start)
        start += len(corners)
    return out


def whole(steps):
    """What a thing done in steps comes to, done in one go."""
    while True:
        try:
            next(steps)
        except StopIteration as end:
            return end.value


def mesh(faces, look, size: float, extents):
    return whole(mesh_steps(faces, look, size, extents))


def _image(path: str, normal: bool, cache: dict):
    from OCP.Graphic3d import Graphic3d_Texture2D, Graphic3d_TextureUnit
    from OCP.TCollection import TCollection_AsciiString
    from OCP.Graphic3d import Graphic3d_TypeOfTextureFilter as F
    held = cache.get((path, normal))
    if held is None:
        held = Graphic3d_Texture2D(TCollection_AsciiString(path))
        if normal:
            held.SetColorMap(False)
        params = held.GetParams()
        params.SetRepeat(True)
        params.SetFilter(F.Graphic3d_TOTF_TRILINEAR)
        params.SetModulate(True)
        params.SetTextureUnit(
            Graphic3d_TextureUnit.Graphic3d_TextureUnit_Normal if normal else
            Graphic3d_TextureUnit.Graphic3d_TextureUnit_BaseColor)
        cache[(path, normal)] = held
    return held


def lay(context, shape, triangles, pair, material, colour, cache: dict):
    """A body's triangles drawn with a pair of tiles, displayed and not
    pickable."""
    from OCP.AIS import AIS_Shape
    from OCP.Aspect import Aspect_PolygonOffsetMode
    from OCP.Graphic3d import Graphic3d_TextureSet
    picture, flat, _size = pair
    # displaying it draws the plain body, only to be cleared below: a
    # corner of it is as good, and costs nothing
    ais = AIS_Shape(_corner(shape))
    drawer = ais.Attributes()
    drawer.SetupOwnShadingAspect()
    drawer.SetFaceBoundaryDraw(False)
    drawer.SetAutoTriangulation(False)
    ais.SetMaterial(material)
    ais.SetColor(colour)
    aspect = drawer.ShadingAspect().Aspect()
    textures = Graphic3d_TextureSet(2 if flat else 1)
    textures.SetValue(0, _image(picture, False, cache))
    if flat:
        textures.SetValue(1, _image(flat, True, cache))
    aspect.SetTextureSet(textures)
    aspect.SetTextureMapOn()
    aspect.SetPolygonOffsets(
        Aspect_PolygonOffsetMode.Aspect_POM_Fill, -1.0, -1.0)
    context.Display(ais, 1, -1, False)
    drawn = next(iter(ais.Presentations()))
    drawn.Clear()
    group = drawn.NewGroup()
    group.SetGroupPrimitivesAspect(aspect)
    group.AddPrimitiveArray(triangles.Type(), triangles.Indices(),
                            triangles.Attributes(), triangles.Bounds(), True)
    # clearing it lost how big it is, and without that it was taken to be
    # out of the picture whenever it was looked at square on
    drawn.CalculateBoundBox()
    # up to date as it is: left marked, the next change of anything had
    # the engine draw the bare face again in its place
    drawn.SetUpdateStatus(False)
    context.Deactivate(ais)
    # and it is the body from here on, for whoever has it drawn again
    ais.SetShape(shape)
    drawn.SetUpdateStatus(False)
    return ais


def _corner(shape):
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    first = TopExp_Explorer(shape, TopAbs_FACE)
    return first.Current() if first.More() else shape


def use_shaders() -> None:
    """The ray tracer's shaders from here: OpenCASCADE's own, with normal
    maps read by the quick tracer as well as by the path tracer.  To be
    called before the first view is made; a folder somebody set by hand
    is left."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "assets", "shaders")
    if os.path.isdir(path):
        os.environ.setdefault("CSF_ShadersDirectory", path)
