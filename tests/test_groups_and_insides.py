"""Components fixed together, joints and checks that reach inside a
sub-assembly, reference components, equal frame members on one line, and
arguments nothing reads (ideas 245 to 251 and 255 to 257)."""
import math
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge import ops
from inventcraft.bridge.errors import BridgeError
from inventcraft.bridge.workspace import Workspace
from inventcraft.core import asmcheck, asmtools, bom, kernel, leaves, rigid
from inventcraft.core.assembly import AssemblyConstraint, AssemblyDocument
from inventcraft.core.document import Document
from inventcraft.core.content import _Part

failures = []


def check(what, ok, more=""):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what,
                          "" if ok else "  (%s)" % (more,)))
    if not ok:
        failures.append(what)


def refused(what, fn, words=""):
    try:
        fn()
    except (BridgeError, ValueError) as exc:
        said = str(exc) + " ".join(getattr(exc, "hints", None) or [])
        check(what, words in said, said)
    else:
        check(what, False, "it went through")


folder = tempfile.mkdtemp()
ws = Workspace()
call = lambda which, **kw: ops.OPS[which](ws, **kw)        # noqa: E731


def box(name, size, material="Steel, Mild"):
    doc = Document()
    _Part(doc).extrude("Body", 0.0, lambda s: s.add_rectangle(
        (0, 0), size[:2]), size[2])
    doc.material = material
    doc.rebuild()
    path = os.path.join(folder, name + ".icpart")
    doc.save(path)
    return path


cube = box("Cube", (10, 10, 10))
bar = box("Bar", (40, 10, 5), "Aluminium 6061")

# ------------------------------------------------------- a sub-assembly
print("inside a sub-assembly")
arm = AssemblyDocument()
arm.path = os.path.join(folder, "Arm.icasm")
base = arm.place(cube)
base.grounded = True
swing = arm.place(bar)
swing.placement.position = [0.0, 0.0, 10.0]
arm.save(arm.path)
h = call("open_document", path=arm.path)["doc"]
A, B = [o.name for o in ws.get(h).document.occurrences]
call("constrain", doc=h, kind="mate", a=A + "/origin.Z", b=B + "/origin.Z",
     name="Pin")
call("constrain", doc=h, kind="flush", a=A + "/origin.XY",
     b=B + "/origin.XY", offset=12, name="Height")
got = call("constrain", doc=h, kind="angle", a=A + "/origin.XZ",
           b=B + "/origin.XZ", angle=30, about=A + "/origin.Z", name="Swing")
check("constrain says where the part landed", "now at" in got["summary"]
      or "nothing moved" in got["summary"], got["summary"])
call("edit_feature", doc=h, feature="Height", params={"offset": 10})
call("save_document", doc=h)

top = AssemblyDocument()
top.path = os.path.join(folder, "Top.icasm")
post = top.place(cube)
post.grounded = True
held = top.place(arm.path)
held.grounded = True
held.placement.position = [100.0, 0.0, 0.0]
knob = top.place(cube)
knob.placement.position = [0.0, 0.0, 50.0]
top.rebuild()
steel = 1000 / 1000.0 * asmcheck.part_info(cube)["density"]
alu = 2000 / 1000.0 * asmcheck.part_info(bar)["density"]
grams, _at = asmcheck.centre_of_gravity(top)
check("each part inside weighs by its own material",
      abs(grams - (3 * steel + alu)) < 1e-6, (grams, 3 * steel + alu))
check("and agrees with the parts list", abs(grams - sum(
    bom.mass_grams(r.path, top.library) * r.quantity for r in bom.rows_for(
        top, folder, top.library, recurse=True))) < 1e-6)
seen = leaves.flat(top)
check("opened, it is four parts", len(seen.occurrences) == 4,
      [o.label for o in seen.occurrences])
inner = next(o for o in seen.occurrences if "/" in o.label
             and "Bar" in o.label)
check("one of them turned 30 as it is in there", abs(
    inner.placement.apply_direction((1, 0, 0))[0]
    - math.cos(math.radians(30))) < 1e-6)
top.save(top.path)
t = call("open_document", path=top.path)["doc"]
d = ws.get(t).document
names = [o.name for o in d.occurrences]


def angle_inside():
    sub = d.occurrences[1]
    part = next(o for o in leaves.flat(d).occurrences if "Bar" in o.label)
    x = part.placement.apply_direction((1, 0, 0))
    return math.degrees(math.atan2(x[1], x[0])), sub.state_key


steps = call("assembly_tool", doc=t, action="drive",
             constraint=names[1] + "/Swing", start=0, end=90, steps=3)
check("a constraint in there can be driven from here",
      len(steps["steps"]) == 4, steps["steps"])
check("and is put back after", abs(angle_inside()[0] - 30) < 1e-6
      and not d.occurrences[1].flexible, angle_inside())
swept = call("assembly_tool", doc=t, action="check", check="sweep",
             constraint=names[1] + "/Swing", start=0, end=90, steps=3)
check("a sweep of it runs", swept.get("lines"), swept)
call("constrain", doc=t, kind="mate", a=names[0] + "/origin.Z",
     b=names[2] + "/origin.Z")
call("constrain", doc=t, kind="flush", a=names[0] + "/origin.XY",
     b=names[2] + "/origin.XY", offset=50)
call("constrain", doc=t, kind="angle", a=names[0] + "/origin.XZ",
     b=names[2] + "/origin.XZ", angle=10, about=names[0] + "/origin.Z",
     name="Knob")
call("assembly_tool", doc=t, action="joint", kind="gear", driver="Knob",
     driven=names[1] + "/Swing", ratio="2")
check("a joint reaches in: the knob at 10 turns it 20",
      abs(abs(angle_inside()[0]) - 20) < 1e-4, angle_inside())
call("edit_feature", doc=t, feature="Knob", params={"angle": 35})
check("and follows when the knob is turned",
      abs(abs(angle_inside()[0]) - 70) < 1e-4, angle_inside())
again = AssemblyDocument()
again.load_dict(d.to_dict())
check("kept in the file", again.motions[0].inside == "Swing"
      and again.motions[0].within == d.occurrences[1].id)
refused("a name that is not in there is refused", lambda: call(
    "assembly_tool", doc=t, action="drive",
    constraint=names[1] + "/Nope", start=0, end=9), "Swing")

# ------------------------------------------------------ fixed together
print("fixed together")
g = AssemblyDocument()
g.path = os.path.join(folder, "Group.icasm")
root = g.place(cube)
root.grounded = True
a, b, c = g.place(cube), g.place(bar), g.place(cube)
a.placement.position = [50.0, 0.0, 0.0]
b.placement.position = [50.0, 0.0, 10.0]
c.placement.position = [70.0, 5.0, 15.0]
g.rebuild()
rigid.fix_together(g, [a.id, b.id, c.id])


def apart():
    return [tuple(round(q - p, 6) for p, q in zip(
        a.placement.position, o.placement.position)) for o in (b, c)]


was = apart()
check("three as one have six motions between them",
      g.freedom().dof[a.id] == 6 and g.freedom().dof[c.id] == 6)
b.placement.position[0] += 25.0
g.resolve()
check("moving any one moves them all", abs(a.placement.position[0] - 75)
      < 1e-6 and apart() == was, a.placement.position)
frame = lambda doc, o, w: doc.attach(o, "face", kernel.faces(  # noqa: E731
    o.shape)[w])
top_face = max(range(6), key=lambda i: kernel.shape_centre(
    kernel.faces(root.shape)[i])[2])
low_face = min(range(6), key=lambda i: kernel.shape_centre(
    kernel.faces(c.shape)[i])[2])
g.add_constraint(AssemblyConstraint(kind="mate", a=frame(g, root, top_face),
                                    b=frame(g, c, low_face), offset="3"))
report = g.resolve()
check("a constraint on one of them carries the rest", report.ok
      and abs(c.placement.position[2] - 13) < 1e-5 and apart() == was,
      (c.placement.position, apart()))
check("and holds all of them", g.freedom().dof[b.id] == 3,
      g.freedom().dof)
g.begin_drag(b.id)
want = b.placement.copy()
want.position[1] += 40
went = g.drag_to(b.id, want)
g.end_drag()
check("dragging one drags the group", went and apart() == was
      and abs(c.placement.position[2] - 13) < 1e-5, (went, apart()))
copy = AssemblyDocument()
copy.load_dict(g.to_dict())
check("a group is kept in the file", copy.rigid[0].members
      == [a.id, b.id, c.id])
g.ground(b.id, True)
check("grounding one grounds them", a.grounded and c.grounded)
g.ground(a.id, False)
g.remove_occurrence(a.id)
g.resolve()
check("without its first it goes on", len(g.rigid[0].members) == 2
      and g.freedom().dof[c.id] == 3)
refused("one alone is no group", lambda: rigid.fix_together(g, [root.id]))

# ------------------------------------------------------------ reference
print("reference components")
n = len(bom.rows_for(d, folder, d.library))
w0 = asmcheck.centre_of_gravity(d)[0]
call("edit_feature", doc=t, feature=names[2], params={"reference": True})
check("a reference part has no weight", abs(
    w0 - asmcheck.centre_of_gravity(d)[0] - steel) < 1e-6)
check("nor a place in the parts list", sum(
    r.quantity for r in bom.rows_for(d, folder, d.library, recurse=True))
    == 3 and "Cube" in str(call("bom", doc=t)))
check("and it is kept", AssemblyDocument.load(call(
    "save_document", doc=t).get("path", d.path)).occurrences[2].reference)

# ------------------------------------------------- arguments not read
print("arguments nothing reads")
refused("assembly_tool says which", lambda: call(
    "assembly_tool", doc=t, action="stack", component=names[0], cuont=3),
    "cuont")
refused("so does a calculation", lambda: call(
    "assembly_tool", action="calc", calc="belt", teeth1=20, teeth2=20,
    center=100), "center")
from inventcraft.bridge import assembly5_ops as a5       # noqa: E402
source = open(a5.__file__, encoding="utf-8").read()
from inventcraft.bridge import assembly_assist             # noqa: E402
source += open(assembly_assist.__file__, encoding="utf-8").read()
read = set(re.findall(r"""args(?:\.get\(|\[)\s*["'](\w+)""", source)) | set(
    re.findall(r"""\b(?:f\(|args, )["'](\w+)""", source))
known = set(a5._ANY_ARGS)
for words in list(a5.ACTIONS.values()) + [a5._CALC_ARGS, a5._GENERATE_ARGS]:
    known |= set(re.findall(r"\w+", words))
for words in a5._ALSO_ARGS.values():
    known |= words
check("everything the tools read is said or known", not read - known,
      read - known)
p = call("new_document")["doc"]


def built(**entity):
    got = call("build", doc=p, ops=[{"op": "sketch", "plane": "XY",
                                     "entities": [entity]}])
    if not got["ok"]:
        raise ValueError(got["error"]["message"])


refused("a rect with w and h says size", lambda: built(
    rect={"w": 10, "h": 5}), "size")
refused("a key no circle has is refused", lambda: built(
    circle={"center": [0, 0], "d": 5, "colour": 1}), "colour")
refused("nor one beside it", lambda: built(
    circle={"d": 5}, constrution=True), "constrution")
built(circle={"diameter": 5, "center": [1, 2]}, construction=False, id="c")
check("what a circle has goes through", True)

# ------------------------------------------------- booleans on gears
print("booleans on a gear")
from inventcraft.core import generators                   # noqa: E402
gear = generators.spur_gear(1.0, 72, 6.0, 5.0)
import time                                               # noqa: E402
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder      # noqa: E402
boss = BRepPrimAPI_MakeCylinder(15.0, 12.0).Shape()
began = time.time()
whole, history = kernel.boolean_h(gear.shape, boss, "join")
took = time.time() - began
check("a boss on a 72 tooth gear is sound", kernel.sound(whole)
      and len(kernel.faces(whole)) > 1000)
# the borrowed machines of a test run are slower than a desk's
check("in under three seconds", took < (
    6.0 if os.environ.get("CI") else 3.0), "%.1f s" % took)

print("%d failures" % len(failures))
sys.exit(1 if failures else 0)
