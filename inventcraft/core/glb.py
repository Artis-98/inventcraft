"""A part or an assembly as one .glb: the 3D file web pages, phones and
Office open by themselves (idea 282).

One node a component by name, one material a look (colour, roughness, metal,
see-through), a part placed forty times stored once.  glTF is in metres with
Y up, so one node on top turns and scales; the numbers under it are the
model's own millimetres.
"""
from __future__ import annotations

import json
import os
import struct
from typing import Any, Dict, List, Sequence

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.TopAbs import TopAbs_REVERSED
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS_Iterator, TopoDS_Shape

from . import kernel

QUALITY = {"coarse": (0.4, 0.6), "fine": (0.12, 0.3), "very fine": (0.03, 0.15)}


def drawn_items(document, moment=None) -> List[Dict[str, Any]]:
    """An assembly's pieces, {"name", "shape", "look"}, each with the look
    the app gives it, down to the parts inside a sub-assembly, which also
    say their own place in it: "part" is "Door:1/Hinge pin:2" where "name"
    is the assembly's own component, "Door:1".  ``moment``
    is one of an animation (core.studio)."""
    import dataclasses
    from . import fileformat, materials
    from .parts import BodyLooks
    out: List[Dict[str, Any]] = []

    def add(name, shape, look, looks=None, names=None, part=""):
        if isinstance(looks, BodyLooks) and len(looks) == 1:
            look, looks = looks[0], None
        if isinstance(looks, BodyLooks):
            look, names = looks.whole, [(n, None) for n in looks.names]
        if isinstance(looks, list):
            children = []
            it = TopoDS_Iterator(shape)
            while it.More():
                children.append(it.Value())
                it.Next()
            if len(children) == len(looks):
                if not names or len(names) != len(looks):
                    names = [("", None)] * len(looks)
                for child, own, (called, inner) in zip(children, looks,
                                                       names):
                    at = "%s/%s" % (part or name, called) if called else part
                    if isinstance(own, list):
                        add(name, child, look, own, inner, at)
                    else:
                        add(name, child, own or look, part=at)
                return
        out.append({"name": name, "shape": shape, "look": look,
                    "part": part or name})

    for o in document.active():
        if o.shape is None or not o.visible:
            continue
        solid = 1.0
        if moment is None:
            placed = o.placed()
        else:
            placed = moment.shapes.get(o.id, o.shape).Moved(
                moment.placements.get(o.id, o.placement).location())
            solid = moment.opacity.get(o.id, 1.0)
        if placed is None or placed.IsNull() or solid < 0.02:
            continue
        path = None if o.weld else document.component_path(o)
        look, looks = materials.library().appearance("Default"), None
        names = None
        if path and os.path.exists(path):
            look = document.library.appearance(path)
            if fileformat.is_assembly(path):
                looks = document.library.looks(path)
                names = document.library.called(path)
            else:
                looks = document.library.body_looks(path)
        first = len(out)
        add(o.name, placed, look, looks, names)
        if solid < 1.0:
            for item in out[first:]:
                item["look"] = dataclasses.replace(
                    item["look"], opacity=item["look"].opacity * solid)
    return out


def items(document) -> List[Dict[str, Any]]:
    """What goes in the file: an assembly's pieces, a part's solids."""
    if hasattr(document, "occurrences"):
        return drawn_items(document)
    if document.shape is None:
        return []
    whole = document.material_appearance
    hidden = getattr(document, "hidden_bodies", set())
    bodies = [b for b in document.bodies if b.valid and b.name not in hidden]
    if not bodies:
        return [{"name": document.title, "shape": document.shape,
                 "look": whole}]
    return [{"name": b.name, "shape": b.shape,
             "look": document.look_of(b.name)} for b in bodies]


def _triangles(shape: TopoDS_Shape):
    """(points, normals, indices): each face's own vertices, so a sharp
    edge stays sharp and a round one is smooth."""
    points, normals, indices, at = [], [], [], 0
    for face in kernel.faces(shape):
        where = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, where)
        if tri is None or not tri.NbTriangles():
            continue
        if not tri.HasNormals():
            tri.ComputeNormals()
        n = tri.NbNodes()
        p = np.array([(q.X(), q.Y(), q.Z()) for q in
                      (tri.Node(i) for i in range(1, n + 1))])
        v = np.array([(q.X(), q.Y(), q.Z()) for q in
                      (tri.Normal(i) for i in range(1, n + 1))])
        if not where.IsIdentity():
            m = _matrix(where)
            p = p @ m[:3, :3].T + m[:3, 3]
            v = v @ m[:3, :3].T
        t = np.array([tri.Triangle(i).Get()
                      for i in range(1, tri.NbTriangles() + 1)]) - 1
        if face.Orientation() == TopAbs_REVERSED:
            t, v = t[:, ::-1], -v
        length = np.linalg.norm(v, axis=1, keepdims=True)
        v = np.where(length > 1e-9, v / np.maximum(length, 1e-9), (0, 0, 1))
        points.append(p)
        normals.append(v)
        indices.append(t + at)
        at += n
    if not at:
        return None
    return (np.vstack(points).astype("<f4"), np.vstack(normals).astype("<f4"),
            np.vstack(indices).astype("<u4").ravel())


def _matrix(where: TopLoc_Location) -> np.ndarray:
    t = where.Transformation()
    m = np.eye(4)
    for r in range(3):
        for c in range(4):
            m[r, c] = t.Value(r + 1, c + 1)
    return m


def _linear(colour: str) -> List[float]:
    out = []
    for i in (1, 3, 5):
        c = int(colour[i:i + 2], 16) / 255.0
        out.append(round(c / 12.92 if c <= 0.04045
                         else ((c + 0.055) / 1.055) ** 2.4, 5))
    return out


def write(path: str, pieces: Sequence[Dict[str, Any]],
          quality: str = "fine", title: str = "") -> Dict[str, int]:
    """Write the file; {"meshes", "nodes", "triangles", "bytes"}."""
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Copy
    linear, angular = QUALITY.get(quality, QUALITY["fine"])
    blob = bytearray()
    views: List[dict] = []
    accessors: List[dict] = []
    meshes: List[dict] = []
    nodes: List[dict] = []
    materials: List[dict] = []
    look_at: Dict[Any, int] = {}
    held: Dict[int, List[Any]] = {}
    made: Dict[Any, int] = {}
    count = 0

    def store(array, target, kind, component, limits=False) -> int:
        while len(blob) % 4:
            blob.append(0)
        views.append({"buffer": 0, "byteOffset": len(blob),
                      "byteLength": array.nbytes, "target": target})
        blob.extend(array.tobytes())
        got = {"bufferView": len(views) - 1, "componentType": component,
               "count": len(array), "type": kind}
        if limits:
            got["min"] = [float(x) for x in array.min(axis=0)]
            got["max"] = [float(x) for x in array.max(axis=0)]
        accessors.append(got)
        return len(accessors) - 1

    for piece in pieces:
        shape, look = piece["shape"], piece["look"]
        bare = shape.Located(TopLoc_Location())
        bucket = held.setdefault(hash(bare), [])
        got = next((g for s, g in bucket if s.IsSame(bare)
                    and s.Orientation() == bare.Orientation()), None)
        if got is None:
            # a copy to mesh: the screen's own triangles stay as they are
            own = BRepBuilderAPI_Copy(bare, True, False).Shape()
            BRepMesh_IncrementalMesh(own, linear, False, angular, True)
            data = _triangles(own)
            got = () if data is None else (
                store(data[0], 34962, "VEC3", 5126, True),
                store(data[1], 34962, "VEC3", 5126),
                store(data[2], 34963, "SCALAR", 5125), len(data[2]) // 3)
            bucket.append((bare, got))
        if not got:
            continue
        key = (look.colour[:7], round(look.roughness, 3), look.metallic,
               round(look.opacity, 3))
        if key not in look_at:
            look_at[key] = len(materials)
            m = {"name": look.name or key[0], "pbrMetallicRoughness": {
                "baseColorFactor": _linear(key[0]) + [key[3]],
                "metallicFactor": 1.0 if key[2] else 0.0,
                "roughnessFactor": key[1]}}
            if key[3] < 1.0:
                m["alphaMode"] = "BLEND"
                m["doubleSided"] = True
            materials.append(m)
        called = piece.get("part") or piece["name"]
        mesh = made.get((got[2], key))
        if mesh is None:
            mesh = made[(got[2], key)] = len(meshes)
            meshes.append({"name": called, "primitives": [{
                "attributes": {"POSITION": got[0], "NORMAL": got[1]},
                "indices": got[2], "material": look_at[key]}]})
        node = {"name": called, "mesh": mesh}
        if not shape.Location().IsIdentity():
            node["matrix"] = [float(x) for x in
                              _matrix(shape.Location()).T.ravel()]
        nodes.append(node)
        count += got[3]
    if not nodes:
        raise ValueError("there is nothing to export")
    root = len(nodes)
    k = 0.001
    nodes.append({"name": title or "Model", "children": list(range(root)),
                  "matrix": [k, 0, 0, 0, 0, 0, -k, 0, 0, k, 0, 0,
                             0, 0, 0, 1]})
    while len(blob) % 4:
        blob.append(0)
    from .. import __version__
    head = json.dumps({
        "asset": {"version": "2.0", "generator": "InventCraft " + __version__},
        "scene": 0, "scenes": [{"nodes": [root]}], "nodes": nodes,
        "meshes": meshes, "materials": materials, "accessors": accessors,
        "bufferViews": views, "buffers": [{"byteLength": len(blob)}]},
        separators=(",", ":")).encode("utf-8")
    head += b" " * (-len(head) % 4)
    total = 12 + 8 + len(head) + 8 + len(blob)
    part = path + ".part"
    with open(part, "wb") as f:
        f.write(struct.pack("<4sII", b"glTF", 2, total))
        f.write(struct.pack("<I4s", len(head), b"JSON") + head)
        f.write(struct.pack("<I4s", len(blob), b"BIN\0") + bytes(blob))
    os.replace(part, path)
    return {"meshes": len(meshes), "nodes": root, "triangles": count,
            "bytes": total}


def export(document, path: str, quality: str = "fine") -> Dict[str, int]:
    return write(path, items(document), quality, document.title)
