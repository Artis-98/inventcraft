"""Meshes into a part: STL, OBJ and 3MF.

A mesh is triangles and nothing else: no faces, no curves, no units.  It
comes in two ways:

* as a **solid**: the triangles stitched into a closed body that can be
  cut, drilled and mated.  Triangles that lie in one plane are merged into
  one flat face first, so a box from an STL is six faces, not twelve
  triangles, and those faces can be sketched on.  Every remaining triangle
  is a face of the body, which is why it is simplified first: a solid of a
  million faces is not something a modeller can work with.
* as a **mesh only**: one face carrying the triangles as they are, to look
  at, measure and design round.  Quick at any size, but nothing can be cut
  from it.

Simplifying is quadric edge collapse (pyfqmr, MIT): triangles on flat and
gently curved ground are merged first, edges and detail kept longest, so
a model reduced to a tenth still reads as itself.
"""
from __future__ import annotations

import os
import struct
import zipfile
from dataclasses import dataclass
from typing import Optional, Tuple
from xml.etree import ElementTree

import numpy as np

EXTENSIONS = (".stl", ".obj", ".3mf")
# a solid past this many triangles is slow to build and slower to work with
SOLID_ADVISED = 50000


class MeshError(Exception):
    """A mesh file that could not be read or made into a shape."""


@dataclass
class Mesh:
    vertices: np.ndarray            # (n, 3) float64
    faces: np.ndarray               # (m, 3) int64
    # objects of the file that are not in it (_read_3mf), to be told of
    left_out: int = 0

    @property
    def triangles(self) -> int:
        return int(len(self.faces))

    def size(self) -> Tuple[float, float, float]:
        if not len(self.vertices):
            return (0.0, 0.0, 0.0)
        span = self.vertices.max(axis=0) - self.vertices.min(axis=0)
        return tuple(float(s) for s in span)


def is_mesh(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in EXTENSIONS


# ------------------------------------------------------------------ reading

def _welded(points: np.ndarray) -> Mesh:
    """Triangle corners, three rows a triangle, made into shared vertices:
    STL repeats every corner for every triangle that meets there."""
    points = np.asarray(points, dtype=np.float64).reshape(-1, 3)
    span = float(np.ptp(points, axis=0).max()) if len(points) else 1.0
    # corners closer than a millionth of the model's size are one corner
    step = max(span, 1e-9) * 1e-6
    keys = np.round(points / step).astype(np.int64)
    unique, index = np.unique(keys, axis=0, return_inverse=True)
    index = index.reshape(-1)
    vertices = np.zeros((len(unique), 3))
    np.add.at(vertices, index, points)
    counts = np.bincount(index, minlength=len(unique)).reshape(-1, 1)
    vertices /= np.maximum(counts, 1)
    faces = index.reshape(-1, 3)
    return _clean(Mesh(vertices, faces))


def _clean(mesh: Mesh) -> Mesh:
    """Drop triangles that collapsed to a line or a point, and repeats."""
    f = mesh.faces
    keep = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    f = f[keep]
    if len(f):
        key = np.sort(f, axis=1)
        _u, first = np.unique(key, axis=0, return_index=True)
        f = f[np.sort(first)]
    return Mesh(mesh.vertices, f)


def _read_stl(path: str) -> Mesh:
    with open(path, "rb") as handle:
        data = handle.read()
    if len(data) >= 84:
        count = struct.unpack_from("<I", data, 80)[0]
        if 84 + count * 50 == len(data):
            rows = np.frombuffer(data, dtype=np.dtype([
                ("normal", "<f4", (3,)), ("corners", "<f4", (9,)),
                ("attr", "<u2")]), count=count, offset=84)
            return _welded(rows["corners"].astype(np.float64))
    # ASCII: every "vertex x y z" line, in order
    text = data.decode("latin-1", errors="replace")
    values = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[0].lower() == "vertex":
            values.append(parts[1:4])
    if not values or len(values) % 3:
        raise MeshError("%s is not an STL file this can read"
                        % os.path.basename(path))
    return _welded(np.array(values, dtype=np.float64))


def _read_obj(path: str) -> Mesh:
    vertices, faces = [], []
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        for line in handle:
            if line.startswith("v "):
                vertices.append([float(v) for v in line.split()[1:4]])
            elif line.startswith("f "):
                ids = []
                for token in line.split()[1:]:
                    n = int(token.split("/")[0])
                    ids.append(n - 1 if n > 0 else len(vertices) + n)
                # a polygon as a fan of triangles
                for k in range(1, len(ids) - 1):
                    faces.append((ids[0], ids[k], ids[k + 1]))
    if not vertices or not faces:
        raise MeshError("%s has no triangles in it" % os.path.basename(path))
    return _clean(Mesh(np.array(vertices, dtype=np.float64),
                       np.array(faces, dtype=np.int64)))


_UNITS_3MF = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0,
              "inch": 25.4, "foot": 304.8, "meter": 1000.0}


def _read_3mf(path: str) -> Mesh:
    """Every object's mesh in a 3MF, each placed by the build's transform,
    in millimetres (3MF says its own unit).  An object made of others, an
    assembly or a part of several bodies, is all of them where it has
    them."""
    try:
        with zipfile.ZipFile(path) as archive:
            name = next((n for n in archive.namelist()
                         if n.lower().endswith(".model")
                         and n.lower().startswith("3d/")), None)
            if name is None:
                raise MeshError("%s has no 3D model in it"
                                % os.path.basename(path))
            root = ElementTree.fromstring(archive.read(name))
    except zipfile.BadZipFile:
        raise MeshError("%s is not a 3MF file" % os.path.basename(path))
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""
    scale = _UNITS_3MF.get(root.get("unit", "millimeter"), 1.0)
    meshes, made_of = {}, {}
    for obj in root.iter(ns + "object"):
        mesh = obj.find(ns + "mesh")
        if mesh is None:
            made_of[obj.get("id")] = [
                (c.get("objectid"), c.get("transform"))
                for c in obj.iter(ns + "component")]
            continue
        vs = [(float(v.get("x")), float(v.get("y")), float(v.get("z")))
              for v in mesh.iter(ns + "vertex")]
        ts = [(int(t.get("v1")), int(t.get("v2")), int(t.get("v3")))
              for t in mesh.iter(ns + "triangle")]
        meshes[obj.get("id")] = (np.array(vs), np.array(ts, dtype=np.int64))
    items = [(i.get("objectid"), i.get("transform"))
             for i in root.iter(ns + "item")] or [(k, None) for k in meshes]
    left_out = 0
    if any(oid in meshes for oid, _at in items):
        # a file that was read before objects made of others were: a part
        # reads it again when opened, and has to get the body it had.  The
        # import window says how many it leaves out
        left_out = sum(1 for oid, _at in items if made_of.get(oid))
        made_of = {}

    def pieces(oid, transform, inside=()):
        """(points, triangles) of an object's meshes, where it is put."""
        if oid in meshes:
            found = [meshes[oid]]
        elif oid in inside:
            return              # made of itself: not a file to follow
        else:
            found = (piece for part, at in made_of.get(oid, ())
                     for piece in pieces(part, at, inside + (oid,)))
        for v, f in found:
            if transform:
                m = [float(x) for x in transform.split()]
                rot = np.array([m[0:3], m[3:6], m[6:9]])
                v = v @ rot + np.array(m[9:12])
            yield v, f
    all_v, all_f, base = [], [], 0
    for oid, transform in items:
        for v, f in pieces(oid, transform):
            all_v.append(v)
            all_f.append(f + base)
            base += len(v)
    if not all_v:
        raise MeshError("%s has no triangles in it" % os.path.basename(path))
    out = _clean(Mesh(np.vstack(all_v) * scale, np.vstack(all_f)))
    out.left_out = left_out
    return out


def read(path: str) -> Mesh:
    """A mesh file as shared vertices and triangles."""
    if not os.path.exists(path):
        raise MeshError("file not found: %s" % path)
    ext = os.path.splitext(path)[1].lower()
    reader = {".stl": _read_stl, ".obj": _read_obj, ".3mf": _read_3mf}.get(ext)
    if reader is None:
        raise MeshError("not a mesh file: %s" % os.path.basename(path))
    mesh = reader(path)
    if mesh.triangles == 0:
        raise MeshError("%s has no triangles in it" % os.path.basename(path))
    return mesh


# -------------------------------------------------------------- simplifying

def can_simplify() -> bool:
    try:
        import pyfqmr  # noqa: F401
        return True
    except ImportError:
        return False


def simplify(mesh: Mesh, target: int) -> Mesh:
    """Down to about ``target`` triangles; as it is when it has fewer, or
    when the simplifier is not installed."""
    if target <= 0 or mesh.triangles <= target or not can_simplify():
        return mesh
    import pyfqmr
    s = pyfqmr.Simplify()
    s.setMesh(mesh.vertices, mesh.faces.astype(np.int32))
    s.simplify_mesh(target_count=int(target), aggressiveness=7,
                    preserve_border=True, verbose=False)
    v, f, _n = s.getMesh()
    return _clean(Mesh(np.asarray(v, dtype=np.float64),
                       np.asarray(f, dtype=np.int64)))


# ----------------------------------------------------------------- shapes

def closed(mesh: Mesh) -> bool:
    """Whether every edge is shared by exactly two triangles: a mesh with
    no holes, which makes a solid."""
    f = mesh.faces
    if not len(f):
        return False
    edges = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]],
                                    f[:, [2, 0]]]), axis=1)
    _u, counts = np.unique(edges, axis=0, return_counts=True)
    return bool(np.all(counts == 2))


def write_stl(mesh: Mesh, path: str) -> None:
    """A mesh as a binary STL, written in one go."""
    corners = mesh.vertices[mesh.faces].astype("<f4").reshape(-1, 9)
    rows = np.zeros(len(corners), dtype=np.dtype([
        ("normal", "<f4", (3,)), ("corners", "<f4", (9,)), ("attr", "<u2")]))
    rows["corners"] = corners
    with open(path, "wb") as handle:
        # the kernel's reader takes a file for text when nothing near its
        # start is past "~": the first triangle alone need not have that
        handle.write(b"InventCraft mesh \xff".ljust(80, b" "))
        handle.write(struct.pack("<I", len(rows)))
        handle.write(rows.tobytes())


def to_solid(mesh: Mesh):
    """The triangles stitched into a body, coplanar ones merged into flat
    faces.  A closed mesh gives a solid; one with holes gives a shell.

    The faces are made by OpenCASCADE's own STL reader, from the mesh
    written out again: making them one by one from Python took five
    times as long."""
    import tempfile
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid
    from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
    from OCP.StlAPI import StlAPI_Reader
    from OCP.TopAbs import TopAbs_FACE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS_Shape, TopoDS_Shell

    handle, path = tempfile.mkstemp(suffix=".stl")
    os.close(handle)
    try:
        write_stl(mesh, path)
        read = TopoDS_Shape()
        if not StlAPI_Reader().Read(read, path) or read.IsNull():
            raise MeshError("its triangles could not be made into faces")
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    shell = TopoDS_Shell()
    builder = BRep_Builder()
    builder.MakeShell(shell)
    explorer = TopExp_Explorer(read, TopAbs_FACE)
    while explorer.More():
        builder.Add(shell, explorer.Current())
        explorer.Next()
    shape = shell
    if closed(mesh):
        # every edge between exactly two triangles: a watertight body.
        # Told from the mesh, at once; the kernel's own check of fifty
        # thousand faces took most of the import.
        shell.Closed(True)
        try:
            solid = BRepBuilderAPI_MakeSolid(shell).Solid()
            from OCP.BRepGProp import BRepGProp
            from OCP.GProp import GProp_GProps
            props = GProp_GProps()
            BRepGProp.VolumeProperties_s(solid, props)
            if props.Mass() < 0:
                solid.Reverse()         # wound inside out: turned round
            shape = solid
        except Exception:                               # noqa: BLE001
            pass
    try:
        unify = ShapeUpgrade_UnifySameDomain(shape, True, True, False)
        unify.Build()
        merged = unify.Shape()
        if merged is not None and not merged.IsNull():
            shape = merged
    except Exception:                                   # noqa: BLE001
        pass
    return shape


def to_mesh_shape(mesh: Mesh):
    """One face carrying the triangles as they are: shown and measured,
    nothing cut from it."""
    from OCP.BRep import BRep_Builder
    from OCP.Poly import Poly_Triangle, Poly_Triangulation
    from OCP.TopoDS import TopoDS_Face
    from OCP.gp import gp_Pnt

    tri = Poly_Triangulation(len(mesh.vertices), len(mesh.faces), False)
    for i, p in enumerate(mesh.vertices.tolist(), 1):
        tri.SetNode(i, gp_Pnt(p[0], p[1], p[2]))
    for i, (a, b, c) in enumerate(mesh.faces.tolist(), 1):
        tri.SetTriangle(i, Poly_Triangle(a + 1, b + 1, c + 1))
    face = TopoDS_Face()
    BRep_Builder().MakeFace(face, tri)
    return face


def load(path: str, target: int = 0, solid: bool = True):
    """A mesh file as a shape, simplified to ``target`` triangles first
    (0 keeps them all)."""
    mesh = simplify(read(path), target)
    return to_solid(mesh) if solid else to_mesh_shape(mesh)
