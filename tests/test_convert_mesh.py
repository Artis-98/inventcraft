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


def imported(path, tolerance="0.01", **fields):
    doc = Document()
    doc.add_feature(F.ImportFeature(path=path, **fields))
    doc.rebuild()
    before = doc.shape
    step = meshconvert.ConvertMeshFeature(tolerance=tolerance)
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

check("recognition version is saved", step.field_dict().get("recognition") == 1)
future = step.field_dict()
future["recognition"] = 27
step.load_fields(future)
doc.rebuild()
check("unknown recognition keeps the imported facets and explains why",
      "27" in step.error and step.field_dict().get("recognition") == 27
      and len(kernel.faces(doc.shape)) == len(kernel.faces(before))
      and abs(kernel.volume(doc.shape) - kernel.volume(before)) < 1e-9)

for tilt, axis, angle, tolerance in (
        (31, (1, 2, 3), .3, ".01"), (56, (1, 2, 3), .22, ".002"),
        (44, (2, -1, 3), .3, ".01")):
    turned = kernel.rotate(true, (0, 0, 0), axis, tilt)
    trial, step, raw = imported(stl(turned, "tilt", angle), tolerance)
    check("rotated plate at %d degrees" % tilt, step.done == (4, 1, 0)
          and meshconvert._sound(trial.shape, kernel.volume(true)),
          (step.done, step.error, kernel.volume(trial.shape)))
    step.suppressed = True
    trial.rebuild()
    check("conversion never modifies the imported shape",
          len(kernel.faces(raw)) == len(kernel.faces(trial.shape))
          and abs(kernel.volume(raw) - kernel.volume(trial.shape)) < 1e-9)

# Same binary STL at 44 degrees, same triangles in reverse file order.
# A narrow triangle used as the reference plane can spoil the volume.
with open(os.path.join(folder, "tilt.stl"), "rb") as stream:
    data = stream.read()
reverse = os.path.join(folder, "reverse.stl")
with open(reverse, "wb") as stream:
    stream.write(data[:84])
    for end in range(len(data), 84, -50):
        stream.write(data[end - 50:end])
trial, step, raw = imported(reverse)
check("44 degrees with reversed STL records", step.done == (4, 1, 0)
      and meshconvert._sound(trial.shape, kernel.volume(true)),
      (step.done, step.error, kernel.volume(trial.shape)))

for radius, depth, tilt in ((6, 3, 0), (4, 1, 31), (6, 3.45, 56)):
    sink = cut(box(), cylinder(3, 10, 20, 20, 0),
               kernel.cone(3, radius, depth, (20, 20, 10 - depth), Z))
    turned = kernel.rotate(sink, (0, 0, 0), (1, 2, 3), tilt)
    trial, step, raw = imported(stl(turned, "sink"))
    check("conical entrance at %d degrees tilt" % tilt,
          step.done == (1, 0, 0) and len(kernel.faces(trial.shape)) == 8
          and meshconvert._sound(trial.shape, kernel.volume(sink)),
          (step.done, step.error, kernel.volume(trial.shape)))

print("doubtful: every facet stays")
for name, shape, rings in (
        ("a cone without a straight bore",
         cut(box(), kernel.cone(3, 6, 10, (20, 20, 0), Z)), 2),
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



def blind_prism(x, z, sides=12):
    """The facing flats leave a web even at the smaller spacing."""
    from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeFace,
                                    BRepBuilderAPI_MakePolygon)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Pnt, gp_Vec
    ring = BRepBuilderAPI_MakePolygon()
    for i in range(sides):
        a = (2 * i + 1) * math.pi / sides
        ring.Add(gp_Pnt(x + 4 * math.cos(a), 10 + 4 * math.sin(a), z))
    ring.Close()
    return BRepPrimAPI_MakePrism(
        BRepBuilderAPI_MakeFace(ring.Wire()).Face(), gp_Vec(0, 0, 6)).Shape()


print("opposite blind holes with overlapping depths")
for spacing in (7.85, 8.5):
    plate = cut(kernel.box(40, 20, 10), blind_prism(10, 0),
                blind_prism(10 + spacing, 4))
    doc, step, before = imported(stl(plate, "opposite"))
    if spacing < 8:
        check("both faceted holes and the web survive",
              abs(kernel.volume(doc.shape) - kernel.volume(before)) < 1e-9
              and len(kernel.faces(doc.shape)) == len(kernel.faces(before))
              and step.done == (0, 0, 4) and "kept their facets" in step.error,
              (step.done, step.error, kernel.volume(doc.shape)))
    else:
        check("both separated holes become round", step.done == (2, 0, 0)
              and abs(kernel.volume(doc.shape) - (8000 - 192 * math.pi)) < .001,
              (step.done, step.error, kernel.volume(doc.shape)))


print("opposite holes split across a batch of unrelated rounds")
mixed = cut(box(), blind_prism(10, 0), blind_prism(17.95, 4),
            *(cylinder(2, 10, x, 30, 0) for x in (10, 20, 30, 40)))
doc, step, original = imported(stl(mixed, "split"))
body = meshconvert._Body(original)
candidates = meshconvert._find(body, .01)
pair = [r for r in candidates if r.radius > 3]
ordinary = [r for r in candidates if r.radius < 3]
for order in (ordinary + pair, pair[:1] + ordinary + pair[1:],
              pair[1:] + ordinary + pair[:1]):
    result = meshconvert._good(body, order, kernel.volume(original))
    check("only the bad pair stays faceted", len(ordinary) == 4 and len(pair) == 2
          and result and result[1] == ordinary
          and meshconvert._no_interference(result[0]))
check("the warning counts the four retained rings", step.done == (4, 0, 4)
      and "4 round edge(s) kept" in step.summary(), step.done)


plate = cut(kernel.box(40, 20, 10), blind_prism(10, 0), blind_prism(17.62, 4, 8))
doc, step, before = imported(stl(plate, "octagon"))
check("one new cylinder cannot cut an unchanged octagonal pocket",
      "sure enough" in step.error and meshconvert._no_interference(doc.shape)
      and abs(kernel.volume(doc.shape) - kernel.volume(before)) < 1e-9, step.done)


def local_check_cost():
    # Calibrate against the same conversion on this machine. Count faces
    # too, so a fast machine cannot hide a return to a whole-body check.
    import time
    from unittest.mock import patch

    shape = kernel.boolean(kernel.box(100, 60, 20),
                           kernel.sphere(24, (28, 30, 20)), "join")
    shape = cut(shape, cylinder(2, 20, 94, 4, 0), cylinder(2, 20, 94, 56, 0))
    source = Document()
    source.add_feature(F.ImportFeature(path=stl(shape, "remote", angle=.2)))
    source.rebuild()
    solid = kernel.explore(source.shape, kernel.TopAbs_SOLID)[0]
    checked = []
    original_check = meshconvert._no_interference

    def measured(part):
        count = len(kernel.faces(part))
        start = time.process_time()
        ok = original_check(part)
        checked.append((count, time.process_time() - start))
        return ok

    with patch.object(meshconvert, "_no_interference", measured):
        start = time.process_time()
        _, made, _ = meshconvert.convert(solid)
        elapsed = time.process_time() - start
    cost = sum(t for _, t in checked)
    largest = max((n for n, _ in checked), default=0)
    check("distant sphere facets stay out of the round checks",
          len(made) == 2 and largest < 20, (len(made), largest))
    check("local checks take at most a quarter of the other work",
          cost <= max(.15, .25 * (elapsed - cost)), (cost, elapsed))


local_check_cost()


def many_rounds():
    import time
    from unittest.mock import patch

    shape = kernel.boolean_many(kernel.box(100, 100, 8),
                                [cylinder(3, 8, 5 + 10*i, 5 + 10*j, 0)
                                 for i in range(10) for j in range(10)], "cut")
    elapsed = []
    original = meshconvert._independent

    def measured(*args):
        start = time.process_time()
        result = original(*args)
        elapsed.append(time.process_time() - start)
        return result

    # Compare CPU time with the rest of the same conversion. Importing
    # and meshing the plate are excluded from both measurements.
    source = Document()
    source.add_feature(F.ImportFeature(path=stl(shape, "perforated")))
    source.rebuild()
    solid = kernel.explore(source.shape, kernel.TopAbs_SOLID)[0]
    with patch.object(meshconvert, "_independent", measured):
        start = time.process_time()
        _, made, _ = meshconvert.convert(solid)
        total = time.process_time() - start
    cost = sum(elapsed)
    check("100 separate holes convert without all-pairs overhead",
          len(made) == 100 and cost <= max(.2, .5 * (total - cost)),
          (len(made), cost, total))


many_rounds()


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
    box(), cylinder(4, 10, 10, 20, 0),
    kernel.cone(3, 6, 10, (40, 20, 0), Z)), "mixed"))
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
