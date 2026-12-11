"""Any part or assembly, ready for Blender: one OBJ in metres, a material
per appearance, and where the camera goes.  render_model.py lights it.

    .venv/Scripts/python.exe tools/splash/export_model.py MODEL OUTDIR

The splash's own excavator has its own export (examples/walking_excavator/
blender_export.py, posed); this is for everything else: the welding cart,
a community model sent in for the loading screen.
"""
import json
import os
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)

import numpy as np                                            # noqa: E402
from OCP.BRep import BRep_Tool                                 # noqa: E402
from OCP.BRepMesh import BRepMesh_IncrementalMesh              # noqa: E402
from OCP.TopAbs import TopAbs_REVERSED                         # noqa: E402
from OCP.TopLoc import TopLoc_Location                         # noqa: E402

from inventcraft.core import fileformat, kernel, materials     # noqa: E402


def mesh(shape):
    """(vertices, triangles) of a shape, where it sits."""
    BRepMesh_IncrementalMesh(shape, 0.3, False, 0.25, True)
    verts, tris = [], []
    for face in kernel.faces(shape):
        loc = TopLoc_Location()
        tri = BRep_Tool.Triangulation_s(face, loc)
        if tri is None:
            continue
        trsf = loc.Transformation()
        base = len(verts)
        for i in range(1, tri.NbNodes() + 1):
            p = tri.Node(i).Transformed(trsf)
            verts.append((p.X(), p.Y(), p.Z()))
        flip = face.Orientation() == TopAbs_REVERSED
        for i in range(1, tri.NbTriangles() + 1):
            a, b, c = tri.Triangle(i).Get()
            tris.append((base + a - 1, base + c - 1, base + b - 1) if flip
                        else (base + a - 1, base + b - 1, base + c - 1))
    return np.asarray(verts, float).reshape(-1, 3), tris


def pieces(path):
    """(shape, appearance) for every solid the model shows."""
    lib = materials.library()
    if fileformat.is_assembly(path):
        from inventcraft.core.assembly import AssemblyDocument
        from inventcraft.core.asm_to_part import leaves
        asm = AssemblyDocument.load(path)
        if hasattr(asm, "rebuild"):
            asm.rebuild()
        for _name, shape, look in leaves(asm):
            yield shape, look or lib.appearance("Default")
        return
    from inventcraft.core.document import Document
    doc = Document.load(path)
    hidden = getattr(doc, "hidden_bodies", set())
    for body in doc.bodies:
        if not body.valid or body.name in hidden:
            continue
        look = doc.appearance_of(body.name) or doc.material_appearance
        colour = doc.colour_of(body.name)
        if colour.lower() != look.colour.lower():
            look = materials.Appearance(name=look.name, colour=colour,
                                        roughness=look.roughness,
                                        metallic=look.metallic,
                                        opacity=look.opacity)
        yield body.shape, look


def main():
    model, dest = sys.argv[1], sys.argv[2]
    os.makedirs(dest, exist_ok=True)
    groups = defaultdict(list)
    looks = {}
    lo, hi = np.full(3, 1e18), np.full(3, -1e18)
    for shape, look in pieces(model):
        key = "m%s_%02d_%d_%03d" % (look.colour.lstrip("#").lower(),
                                    int(round(look.roughness * 99)),
                                    int(bool(look.metallic)),
                                    int(round(look.opacity * 100)))
        looks[key] = {"colour": look.colour, "roughness": look.roughness,
                      "metallic": bool(look.metallic),
                      "opacity": look.opacity, "name": look.name}
        verts, tris = mesh(shape)
        if not len(verts):
            continue
        groups[key].append((verts, tris))
        lo, hi = np.minimum(lo, verts.min(0)), np.maximum(hi, verts.max(0))
    obj = os.path.join(dest, "model.obj")
    with open(obj, "w", encoding="utf-8") as out:
        n = 1
        for key, parts in sorted(groups.items()):
            out.write("o %s\nusemtl %s\n" % (key, key))
            for verts, tris in parts:
                for v in verts * 0.001:
                    out.write("v %.5f %.5f %.5f\n" % tuple(v))
                for a, b, c in tris:
                    out.write("f %d %d %d\n" % (a + n, b + n, c + n))
                n += len(verts)
    centre = (lo + hi) / 2 * 0.001
    d = np.asarray((0.95, -0.75, 0.55))
    d /= np.linalg.norm(d)
    scene = {"obj": obj, "materials": looks, "ground_z": float(lo[2]) * 0.001,
             "target": centre.tolist(), "direction": d.tolist(),
             "radius": float(np.linalg.norm(hi - lo) / 2 * 0.001)}
    with open(os.path.join(dest, "scene.json"), "w", encoding="utf-8") as f:
        json.dump(scene, f, indent=1)
    print("exported", sum(len(v) for v in groups.values()), "solids in",
          len(groups), "appearances to", obj)


if __name__ == "__main__":
    main()
