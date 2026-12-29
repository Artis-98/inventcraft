"""Meshes into a part: STL (binary and text), OBJ and 3MF read; a mesh
simplified to the triangles asked for; a closed mesh made a solid with its
flat areas as single faces; a mesh brought in as a mesh only; the
settings kept with the part; and the import window."""
import math
import os
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np                                                 # noqa: E402
from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import fileio, kernel, meshimport as mi            # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import ImportFeature, PrimitiveFeature    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_mesh_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol):
    return abs(a - b) <= tol


def part_of(kind, a, b, c=""):
    d = Document()
    d.add_feature(PrimitiveFeature(kind=kind, a=a, b=b, c=c))
    d.rebuild()
    return d.shape


print("reading")
box_stl = os.path.join(WORK, "box.stl")
fileio.write_stl(part_of("box", "40", "30", "10"), box_stl)
m = mi.read(box_stl)
check("a binary STL box: 8 corners, 12 triangles",
      len(m.vertices) == 8 and m.triangles == 12, (len(m.vertices),
                                                   m.triangles))
check("40 by 30 by 10", np.allclose(sorted(m.size()), [10, 30, 40]))
check("closed", mi.closed(m))

text_stl = os.path.join(WORK, "box_text.stl")
with open(text_stl, "w") as out:
    out.write("solid box\n")
    for tri in m.vertices[m.faces]:
        out.write(" facet normal 0 0 0\n  outer loop\n")
        for p in tri:
            out.write("   vertex %f %f %f\n" % tuple(p))
        out.write("  endloop\n endfacet\n")
    out.write("endsolid box\n")
check("the same box as a text STL", mi.read(text_stl).triangles == 12)

obj = os.path.join(WORK, "box.obj")
with open(obj, "w") as out:
    for p in m.vertices:
        out.write("v %f %f %f\n" % tuple(p))
    for f in m.faces:
        out.write("f %d %d %d\n" % tuple(int(i) + 1 for i in f))
check("and as an OBJ", mi.read(obj).triangles == 12)

three = os.path.join(WORK, "box.3mf")
verts = "".join('<vertex x="%f" y="%f" z="%f"/>' % tuple(p / 10.0)
                for p in m.vertices)
tris = "".join('<triangle v1="%d" v2="%d" v3="%d"/>' % tuple(f)
               for f in m.faces)
model = ('<?xml version="1.0"?><model unit="centimeter" xmlns="http://'
         'schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
         '<object id="1" type="model"><mesh><vertices>%s</vertices>'
         '<triangles>%s</triangles></mesh></object></resources><build>'
         '<item objectid="1"/></build></model>' % (verts, tris))
with zipfile.ZipFile(three, "w") as z:
    z.writestr("3D/3dmodel.model", model)
got = mi.read(three)
check("and as a 3MF in centimetres, read in millimetres",
      got.triangles == 12 and np.allclose(sorted(got.size()), [10, 30, 40]),
      got.size())

# an object made of others, as an assembly or a part of several bodies is
# written: the box twice in a pair, one turned, and the pair moved
pair = model.replace('</resources>', (
    '<object id="2" type="model"><components><component objectid="1"/>'
    '<component objectid="1" transform="0 1 0 -1 0 0 0 0 1 20 0 0"/>'
    '</components></object><object id="3" type="model"><components>'
    '<component objectid="2" transform="1 0 0 0 1 0 0 0 1 0 5 0"/>'
    '</components></object></resources>')).replace(
        '<item objectid="1"/>',
        '<item objectid="3" transform="1 0 0 0 1 0 0 0 1 0 0 7"/>')
many = os.path.join(WORK, "pair.3mf")
with zipfile.ZipFile(many, "w") as z:
    z.writestr("3D/3dmodel.model", pair)
try:
    two = mi.read(many)
except mi.MeshError as exc:
    two = None
    check("a 3MF of components is read", False, exc)
if two is not None:
    one, turned = m.vertices, m.vertices @ np.array(
        [[0, 1, 0], [-1, 0, 0], [0, 0, 1]]) + (200, 0, 0)
    there = np.vstack([one, turned]) + (0, 50, 70)
    check("a 3MF of components is read, each where it is put",
          two.triangles == 24
          and np.allclose(two.vertices.min(axis=0), there.min(axis=0))
          and np.allclose(two.vertices.max(axis=0), there.max(axis=0)),
          (two.triangles, two.vertices.min(axis=0),
           two.vertices.max(axis=0)))
# a part reads its 3MF again each time it is opened: one with plain objects
# in it gives the body it always gave
mixed = os.path.join(WORK, "mixed.3mf")
with zipfile.ZipFile(mixed, "w") as z:
    z.writestr("3D/3dmodel.model", pair.replace(
        '<item objectid="3"', '<item objectid="1"/><item objectid="3"'))
same = mi.read(mixed)
check("a 3MF of plain objects and components builds as it did",
      same.triangles == 12
      and np.allclose(same.vertices.max(axis=0), m.vertices.max(axis=0)),
      (same.triangles, same.vertices.max(axis=0)))

print("simplifying")
n = 120
u = np.linspace(0, math.pi, n)
v = np.linspace(0, 2 * math.pi, n, endpoint=False)
U, V = np.meshgrid(u, v, indexing="ij")
pts = np.c_[(np.sin(U) * np.cos(V)).ravel(), (np.sin(U) * np.sin(V)).ravel(),
            np.cos(U).ravel()] * 50
faces = []
for i in range(n - 1):
    for j in range(n):
        a, b = i * n + j, i * n + (j + 1) % n
        faces += [(a, a + n, b), (b, a + n, b + n)]
sphere = mi._welded(pts[np.array(faces)].reshape(-1, 3))
check("a dense sphere is closed", mi.closed(sphere), sphere.triangles)
small = mi.simplify(sphere, 2000)
check("simplified to about 2000 triangles",
      1800 <= small.triangles <= 2000, small.triangles)
check("still its size", np.allclose(small.size(), sphere.size(), atol=1.0),
      small.size())
check("asking for more than it has leaves it as it is",
      mi.simplify(sphere, 10 ** 7).triangles == sphere.triangles)

print("as a solid")
solid = mi.load(box_stl)
check("the box is a solid", solid.ShapeType().name == "TopAbs_SOLID",
      solid.ShapeType())
check("of six flat faces, not twelve triangles",
      len(kernel.faces(solid)) == 6, len(kernel.faces(solid)))
check("its volume exact", near(kernel.volume(solid), 12000.0, 1e-3))
ball = mi.to_solid(small)
check("the simplified sphere is a solid near the sphere's volume",
      ball.ShapeType().name == "TopAbs_SOLID"
      and near(kernel.volume(ball), 4 / 3 * math.pi * 50 ** 3,
               0.03 * 4 / 3 * math.pi * 50 ** 3), kernel.volume(ball))
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut                       # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder              # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt                         # noqa: E402
tool = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(20, 15, -5), gp_Dir(0, 0, 1)),
                                4, 30).Shape()
cut = BRepAlgoAPI_Cut(solid, tool)
check("and a hole can be cut through it", cut.IsDone() and near(
    kernel.volume(cut.Shape()), 12000 - math.pi * 16 * 10, 1.0))

print("as a mesh only")
only = mi.load(box_stl, solid=False)
check("one face carrying the triangles", only.ShapeType().name
      == "TopAbs_FACE")

print("in a part, and kept with it")
doc = Document()
feat = ImportFeature(path=box_stl, mesh_target=8, scale=2.0)
doc.add_feature(feat)
doc.rebuild()
check("the import builds", not feat.error and doc.shape is not None,
      feat.error)
saved = doc.save(os.path.join(WORK, "meshpart"))
back = Document.load(saved)
f2 = next(f for f in back.features if isinstance(f, ImportFeature))
check("its quality and scale are saved", f2.mesh_target == 8
      and abs(f2.scale - 2.0) < 1e-9, (f2.mesh_target, f2.scale))
keep = ImportFeature(path=box_stl, simplify=True, up_from="Y",
                     mesh_only=True)
check("and so are outside only, Y up and mesh only, which were lost",
      ImportFeature.from_dict(keep.to_dict()).simplify
      and ImportFeature.from_dict(keep.to_dict()).up_from == "Y"
      and ImportFeature.from_dict(keep.to_dict()).mesh_only)

print("the window")
from inventcraft.ui import mesh_import_ui                               # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
sphere_stl = os.path.join(WORK, "sphere.stl")
mi.write_stl(sphere, sphere_stl)
dialog = mesh_import_ui.MeshImportDialog(None, sphere_stl,
                                         mi.read(sphere_stl))
check("a mesh under the solid limit starts whole", dialog.target() == 0,
      dialog.target())
dialog.slider.setValue(300)
check("the slider down asks for fewer", 0 < dialog.target()
      < sphere.triangles, dialog.target())
check("and says how many", "→" in dialog.count.text(),
      dialog.count.text())
check("nothing was left out of it, and nothing says so",
      dialog.left_out.isHidden())
told = mesh_import_ui.MeshImportDialog(None, mixed, mi.read(mixed))
check("a 3MF of both kinds: it says what does not come in",
      not told.left_out.isHidden()
      and told.left_out.text().startswith("1 object(s) of this file"),
      told.left_out.text())
told = mesh_import_ui.MeshImportDialog(None, many, mi.read(many))
check("one read whole says nothing", told.left_out.isHidden())
dialog.units.setCurrentIndex(1)
check("centimetres scale it ten times", dialog.scale() == 10.0)

win = MainWindow()
win.resize(1300, 850)
win.show()
answers = [(500, False, 1.0)]
real_ask = mesh_import_ui.ask
mesh_import_ui.ask = lambda parent, path: answers[0]
win.new_document(prompt=False)
made = win.import_mesh(sphere_stl)
check("Import brings the sphere in as a solid",
      made is not None and not made.error and win.document.shape is not None
      and made.mesh_target == 500, made and made.error)
answers[0] = (0, True, 1.0)
win.new_document(prompt=False)
made = win.import_mesh(sphere_stl)
check("and as a mesh only, shown", made is not None and not made.error
      and win.document.shape is not None, made and made.error)
win.new_document(prompt=False)
answers[0] = (0, False, 1.0)
check("opening an STL makes a part of it", win.open_path(box_stl)
      and win.document.shape is not None)
mesh_import_ui.ask = real_ask

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
