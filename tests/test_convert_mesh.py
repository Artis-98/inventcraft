"""Convert Mesh: round holes and posts of an imported mesh become round,
what is doubtful keeps its facets, and the step is kept in the file."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.BRepMesh import BRepMesh_IncrementalMesh  # noqa: E402
from OCP.StlAPI import StlAPI_Writer  # noqa: E402

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel, meshconvert, rescale  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
Z = (0, 0, 1)
folder = tempfile.mkdtemp()


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def cut(shape, *tools):
    for tool in tools:
        shape = kernel.boolean(shape, tool, "cut")
    return shape


def cylinder(r, h, *at):
    return kernel.cylinder(r, h, at, Z)


def stl(shape, name, angle=0.3, off=0.05):
    BRepMesh_IncrementalMesh(shape, off, False, angle, True)
    path = os.path.join(folder, name + ".stl")
    writer = StlAPI_Writer()
    writer.ASCIIMode = False
    writer.Write(shape, path)
    return path


def imported(path, **fields):
    doc = Document()
    doc.add_feature(F.ImportFeature(path=path, **fields))
    doc.rebuild()
    before = doc.shape
    step = meshconvert.ConvertMeshFeature()
    doc.add_feature(step)
    doc.rebuild()
    return doc, step, before


def box():
    return kernel.box(60, 40, 10)


print("a plate with holes, a counterbore, a blind hole and a post")
true = cut(kernel.boolean(box(), cylinder(5, 12, 45, 20, 10), "join"),
           cylinder(4, 10, 10, 10, 0), cylinder(3, 6, 25, 10, 4),
           cylinder(3, 10, 10, 30, 0), cylinder(6, 4, 10, 30, 6))
path = stl(true, "plate")
doc, step, before = imported(path)
check("no error", not step.error, step.error)
check("four bores and a post", step.done == (4, 1, 0), step.done)
check("as many faces as it had before it was a mesh",
      len(kernel.faces(doc.shape)) == len(kernel.faces(true)),
      len(kernel.faces(doc.shape)))
check("as big too", abs(kernel.volume(doc.shape) - kernel.volume(true))
      < 1e-3 < abs(kernel.volume(before) - kernel.volume(true)),
      kernel.volume(doc.shape) - kernel.volume(true))
check("sound", BRepCheck_Analyzer(doc.shape).IsValid())
rims = [e for e in kernel.edges(doc.shape) if len(kernel.vertices(e)) == 1]
check("its rims are circles: ten of them", len(rims) == 10, len(rims))
drill = kernel.boolean(doc.shape, cylinder(4.5, 10, 10, 10, 0), "cut")
check("one can be drilled wider", abs(
    kernel.volume(doc.shape) - kernel.volume(drill)
    - 10 * math.pi * (4.5 ** 2 - 4 ** 2)) < 1e-2)

print("kept")
saved = doc.save(os.path.join(folder, "p"))
again = Document.load(saved)
check("after saving and opening", again.features[-1].type_name
      == "convert_mesh" and len(kernel.faces(again.shape))
      == len(kernel.faces(true)))
check("its tolerance goes with the units",
      rescale.length_attrs("convert_mesh") == ["tolerance"],
      rescale.length_attrs("convert_mesh"))
alone, _one, _b = imported(path)
alone.features[-1].suppressed = True
alone.rebuild()
check("left out, the import is what it was",
      len(kernel.faces(alone.shape)) == len(kernel.faces(before))
      and abs(kernel.volume(alone.shape) - kernel.volume(before)) < 1e-9)

print("doubtful: every facet stays")
for name, shape, rings in (
        ("a countersunk hole", cut(box(), cylinder(3, 10, 20, 20, 0),
                                   kernel.cone(3, 6, 3, (20, 20, 7), Z)), 2),
        ("a drill's tip", cut(box(), cylinder(4, 5, 20, 20, 5),
                              kernel.cone(0.0, 4, 2, (20, 20, 3), Z)), 1),
        ("two that cross", cut(box(), cylinder(3, 10, 20, 20, 0),
                               kernel.cylinder(2, 60, (0, 20, 5),
                                               (1, 0, 0))), 4),
        ("two that run together", cut(box(), cylinder(4, 10, 20, 20, 0),
                                      cylinder(4, 10, 25, 20, 0)), 0),
        ("half a hole at the edge", cut(box(), cylinder(4, 10, 20, 0, 0)), 0),
        ("a sloping one", cut(box(), kernel.cylinder(
            3, 40, (20, 20, -10), (0.2, 0, 1))), 0)):
    doc, step, before = imported(stl(shape, "doubt"))
    check(name, "sure enough" in step.error
          and len(kernel.faces(doc.shape)) == len(kernel.faces(before))
          and abs(kernel.volume(doc.shape) - kernel.volume(before)) < 1e-9,
          (step.error, len(kernel.faces(doc.shape))))
    solid = kernel.explore(before, kernel.TopAbs_SOLID)[0]
    check("  its rings are counted", meshconvert.convert(solid)[2] == rings,
          meshconvert.convert(solid)[2])


def prism(sides):
    """A plate with a hole of that many flat sides, drawn that way."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    ring = BRepBuilderAPI_MakePolygon()
    for i in range(sides):
        a = 2 * math.pi * i / sides
        ring.Add(gp_Pnt(20 + 4 * math.cos(a), 20 + 4 * math.sin(a), 0))
    ring.Close()
    return cut(box(), BRepPrimAPI_MakePrism(
        BRepBuilderAPI_MakeFace(ring.Wire()).Face(), gp_Vec(0, 0, 10)).Shape())


for sides, made in ((6, 0), (8, 0), (11, 0), (12, 1), (24, 1)):
    _doc, step, _b = imported(stl(prism(sides), "prism"))
    check("%d sides: %s" % (sides, "round" if made else "meant"),
          step.done[0] == made, (step.done, step.error))

print("some of them sure, some not")
doc, step, before = imported(stl(cut(
    box(), cylinder(4, 10, 10, 20, 0), cylinder(3, 10, 40, 20, 0),
    kernel.cone(3, 6, 3, (40, 20, 7), Z)), "mixed"))
check("the plain one only, and it says so", step.done == (1, 0, 2)
      and "2 round edge(s) kept" in step.summary()
      and any("kept their facets" in w for w in doc.last_report.warnings),
      (step.done, step.summary()))
check("sound", BRepCheck_Analyzer(doc.shape).IsValid())

print("nothing to work on")
doc, step, before = imported(path, mesh_only=True)
check("triangles only", "as a solid" in step.error
      or "sure enough" in step.error, step.error)
sys.exit(1 if FAILS else 0)
