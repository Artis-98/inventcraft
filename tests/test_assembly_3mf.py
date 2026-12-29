"""An assembly as a 3MF: every component an object by its name, in its
colour and in its place, sub-assemblies and all; a part placed twice is
one mesh.  Read back from the zip and the XML, and by the program's own
import, and held against the assembly."""
import os
import sys
import tempfile
import zipfile
from collections import Counter
from xml.etree import ElementTree

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

import numpy as np                                                 # noqa: E402
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform            # noqa: E402
from OCP.BRepPrimAPI import (BRepPrimAPI_MakeBox,                  # noqa: E402
                             BRepPrimAPI_MakeCylinder)
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf                 # noqa: E402
from PySide6 import QtWidgets                                      # noqa: E402

from inventcraft.core import exportall, fileio, glb, kernel, meshimport  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument             # noqa: E402
from inventcraft.core.document import Document                     # noqa: E402
from inventcraft.core.features import ImportFeature                # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asm_3mf_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("the assembly")


def part(name, shape, appearance):
    """A part of this body, saved: (its path, the body, its colour)."""
    source = os.path.join(WORK, name + ".brep")
    fileio.write_brep(shape, source)
    d = Document()
    feature = ImportFeature()
    feature.path = source
    d.add_feature(feature)
    d.appearance = appearance
    d.rebuild()
    path = d.save(os.path.join(WORK, name + ".icpart"))
    return path, d.shape, d.material_appearance.colour[:7].upper() + "FF"


def boxes(*sizes):
    out = None
    for at, size in sizes:
        b = BRepPrimAPI_MakeBox(gp_Pnt(*at), *size).Shape()
        out = b if out is None else kernel.boolean(out, b, "join")
    return out


# three steps, no two alike: its mirror image is another body
handed = boxes(((0, 0, 0), (30, 20, 5)), ((0, 0, 5), (10, 20, 7)),
               ((0, 0, 12), (10, 6, 9)))
mirror = gp_Trsf()
mirror.SetMirror(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)))
rod = BRepPrimAPI_MakeCylinder(5.0, 30.0).Shape()
PARTS = {"Step & Co": part("Step & Co", handed, "Brass"),
         "Step mirrored": part("Step mirrored", BRepBuilderAPI_Transform(
             handed, mirror, True).Shape(), "Brass"),
         "Pin": part("Pin", rod, "Brass"),
         "Pin black": part("Pin black", rod, "Rubber, Black")}
check("two colours to tell apart",
      PARTS["Pin"][2] != PARTS["Pin black"][2], PARTS["Pin"][2])


def put(asm, path, at, turn=(0, 0, 0)):
    o = asm.place(path)
    o.grounded = True
    o.placement.position = list(at)
    o.placement.rotation = list(turn)
    return o


door = AssemblyDocument()
door.path = os.path.join(WORK, "Door.icasm")
inner = [(put(door, PARTS["Step & Co"][0], (3, 4, 5), (0, 0, 0.7)),
          "Step & Co"),
         (put(door, PARTS["Pin"][0], (50, 0, 0), (1.1, 0.2, 0)), "Pin")]
door.save(door.path)

asm = AssemblyDocument()
asm.path = os.path.join(WORK, "House.icasm")
want = []                       # (names from the top, part, its placements)
for name, at, turn in (("Step & Co", (0, 0, 0), (0, 0, 0)),
                       ("Pin", (100, 20, -30), (0, 0, 0)),
                       ("Pin", (-150, 1234.5678, 0), (0.3, -0.9, 0.4)),
                       ("Pin black", (0, 80, 0), (0, 1.5707963, 0)),
                       ("Step mirrored", (0, -90, 12), (0, 0.5, 0))):
    o = put(asm, PARTS[name][0], at, turn)
    want.append(([o.name], name, [o.placement]))
for at, turn in (((300, 0, 0), (0, 0, 0)), ((300, 200, 50), (0, 0.4, 1.2))):
    o = put(asm, door.path, at, turn)
    for i, name in inner:
        want.append(([o.name, i.name], name, [i.placement, o.placement]))
hidden = put(asm, PARTS["Pin"][0], (0, 0, 9000))
hidden.visible = False
away = put(asm, PARTS["Step & Co"][0], (0, 0, -9000))
away.suppressed = True
asm.save(asm.path)
asm = AssemblyDocument.load(asm.path)
asm.rebuild()
check("it is built", asm.shape is not None and len(asm.occurrences) == 9)

print("read back")
NS = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"


def matrix(text):
    """A 3MF's transform as one that is multiplied from the left."""
    out = np.eye(4)
    if text:
        m = np.array([float(v) for v in text.split()]).reshape(4, 3)
        out[:3, :3], out[:3, 3] = m[:3].T, m[3]
    return out


class Read:
    """A 3MF taken apart: its meshes, and every component as
    ([names from the top], mesh, matrix)."""

    def __init__(self, path):
        with zipfile.ZipFile(path) as z:
            self.names = z.namelist()
            self.root = ElementTree.fromstring(z.read("3D/3dmodel.model"))
        self.colours = [b.get("displaycolor")
                        for b in self.root.iter(NS + "base")]
        self.meshes, self.others, self.wrong = {}, {}, []
        for o in self.root.iter(NS + "object"):
            number, mesh = o.get("id"), o.find(NS + "mesh")
            if number in self.meshes or number in self.others:
                self.wrong.append("id %s twice" % number)
            if mesh is not None:
                self.meshes[number] = (
                    o.get("name"), self.colours[int(o.get("pindex"))],
                    np.array([[float(v.get(k)) for k in "xyz"]
                              for v in mesh.iter(NS + "vertex")]),
                    np.array([[int(t.get(k)) for k in ("v1", "v2", "v3")]
                              for t in mesh.iter(NS + "triangle")]))
                continue
            if o.get("pid") or o.get("pindex"):
                self.wrong.append("a colour on components")
            parts = [(c.get("objectid"), matrix(c.get("transform")))
                     for c in o.iter(NS + "component")]
            for n, _m in parts:
                if n not in self.meshes and n not in self.others:
                    self.wrong.append("%s named before it is there" % n)
            self.others[number] = (o.get("name"), parts)
        self.placed = []
        self.items = [(i.get("objectid"), matrix(i.get("transform")))
                      for i in self.root.iter(NS + "item")]
        for number, at in self.items:
            self._walk(number, at, [])

    def _walk(self, number, at, names):
        if number in self.meshes:
            self.placed.append((names, number, at))
            return
        name, parts = self.others[number]
        for n, m in parts:
            self._walk(n, at @ m, names + [name])

    def measure(self, number, at):
        """(volume, centre, low corner, high corner) of a mesh there."""
        _n, _c, points, tris = self.meshes[number]
        p = points @ at[:3, :3].T + at[:3, 3]
        a, b, c = (p[tris[:, i]] for i in range(3))
        each = np.einsum("ij,ij->i", a, np.cross(b, c)) / 6.0
        return each.sum(), ((a + b + c) / 4.0 * each[:, None]).sum(axis=0) \
            / each.sum(), p.min(axis=0), p.max(axis=0)


def compare(label, path, moved):
    """Every component of the file against the assembly's."""
    got = Read(path)
    check(label + ": millimetres, and in order",
          got.root.get("unit") == "millimeter" and not got.wrong,
          (got.root.get("unit"), got.wrong))
    check(label + ": the components by name, those inside another too, "
          "without the hidden and the suppressed one",
          Counter(tuple(p[0]) for p in got.placed)
          == Counter(tuple(w[0]) for w in want), [p[0] for p in got.placed])
    low = np.min([got.measure(n, at)[2] for _p, n, at in got.placed], axis=0)
    check(label + (": the lowest corner at zero" if moved else
                   ": where the assembly has it"),
          (np.abs(low) < 1e-3).all() == moved, str(low))
    off = np.zeros(3)
    if moved:
        off = np.min([kernel.bounding_box(body(w))[:3] for w in want],
                     axis=0)
    bad = []
    for names, name, places in want:
        found = next((p for p in got.placed if p[0] == names), None)
        if found is None:
            bad.append((names, "not there"))
            continue
        volume, centre, lo, hi = got.measure(found[1], found[2])
        shape = body((names, name, places))
        v, c = kernel.volume_and_centre(shape)
        bb = np.array(kernel.bounding_box(shape))
        if abs(volume - v) > 0.02 * v \
                or np.abs(centre + off - c).max() > 0.05 \
                or np.abs(lo + off - bb[:3]).max() > 0.12 \
                or np.abs(hi + off - bb[3:]).max() > 0.12:
            bad.append((names, volume, v, centre + off, c))
        if got.meshes[found[1]][1] != PARTS[name][2]:
            bad.append((names, got.meshes[found[1]][1], PARTS[name][2]))
    check(label + ": volume, place and colour of each", not bad, bad)
    return got


def body(row):
    shape = PARTS[row[1]][1]
    for p in row[2]:
        shape = shape.Moved(p.location())
    return shape


from inventcraft.bridge import ops                                 # noqa: E402
from inventcraft.bridge.workspace import Workspace                 # noqa: E402

ws = Workspace()
handle = ops.OPS["open_document"](ws, path=asm.path)["doc"]
there = os.path.join(WORK, "there.3mf")
ops.OPS["export"](ws, path=there, doc=handle, keep_position=True)
got = compare("an agent's export, kept in place", there, False)
corner = os.path.join(WORK, "corner.3mf")
ops.OPS["export"](ws, path=corner, doc=handle)
compare("and moved to the corner", corner, True)

check("as many components as the STEP has",
      len(got.placed) == len(glb.drawn_items(asm)), len(got.placed))
meshes = Counter((m[0], m[1]) for m in got.meshes.values())
check("a part placed many times is one mesh, another colour its own",
      meshes == Counter((n, p[2]) for n, p in PARTS.items()), meshes)
check("one thing to place for each component of the assembly itself",
      len(got.items) == 7, len(got.items))
open_edges = []
for name, _c, _p, tris in got.meshes.values():
    ways = Counter((int(t[i]), int(t[(i + 1) % 3]))
                   for t in tris for i in range(3))
    if any(n != 1 or ways.get((b, a)) != 1 for (a, b), n in ways.items()):
        open_edges.append(name)
check("every mesh closed, its triangles facing out",
      not open_edges and all(got.measure(n, np.eye(4))[0] > 0
                             for n in got.meshes), open_edges)
check("nothing in the file but the model", sorted(got.names) == [
    "3D/3dmodel.model", "[Content_Types].xml", "_rels/.rels"], got.names)

try:
    back = meshimport.read(there)
except meshimport.MeshError as exc:
    back = None
    check("the program's own import reads it", False, exc)
if back is not None:
    a, b, c = (back.vertices[back.faces[:, i]] for i in range(3))
    volume = np.einsum("ij,ij->i", a, np.cross(b, c)).sum() / 6.0
    all_of = sum(kernel.volume(body(w)) for w in want)
    check("the program's own import reads it, all of it",
          abs(volume - all_of) < 0.02 * all_of
          and back.triangles == sum(len(got.meshes[n][3])
                                    for _p, n, _m in got.placed),
          (volume, all_of))

print("the other ways out")
done = exportall.export_all(asm, os.path.join(WORK, "all"), ("3mf",))
compare("Export All", done["written"][0], True)
from inventcraft.ui import export_dialog as ed                     # noqa: E402
from inventcraft.ui.main_window import MainWindow                  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
win.open_path(asm.path)
app.processEvents()
target = os.path.join(WORK, "window.3mf")
offered = []


def chosen(self):
    offered.append([k for k, _f in self.formats])
    return target, "3mf", ed.ExportOptions(stl_quality="very fine")


ed.ExportFileDialog.run = chosen
win.export_geometry()
app.processEvents()
check("File, Export offers it for an assembly",
      offered and "3mf" in offered[0], offered)
if os.path.exists(target):
    fine = compare("File, Export", target, True)
    check("as finely as asked", sum(
        len(m[3]) for m in fine.meshes.values()) > sum(
        len(m[3]) for m in got.meshes.values()))
else:
    check("File, Export writes it", False)
target = os.path.join(WORK, "copy.3mf")
win.save_document(as_new=True)
app.processEvents()
check("and Save As", "3mf" in offered[-1] and os.path.exists(target)
      and win.assembly.path == asm.path, offered[-1])
win.open_path(PARTS["Pin"][0])
app.processEvents()
win.export_geometry()
check("a part's list is as it was", offered[-1] == [
    k for k, _f in ed.SHAPE_FORMATS] and "3mf" not in offered[-1],
    offered[-1])

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
