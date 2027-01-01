"""Plugins that open other systems' files: a format a plugin adds is
listed in Open and Import and routed to it; its ImportContext writes
parts from steps or from a STEP body, places them in an assembly,
measures and discards; Inventor & Fusion Import (shipped) turns the reader's
history into a part that is the stored solid, on a standard plane and
on a face, and falls back to the stored solid for what it cannot
rebuild.  No reader is run: its answers are written here."""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_formats_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from inventcraft.core import fileformat, fileio, kernel, plugins  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


# ==========================================================================
print("a plugin's file format")
mine = os.path.join(plugins.user_folder(), "boxfmt")
os.makedirs(mine)
with open(os.path.join(mine, "plugin.json"), "w") as fh:
    json.dump({"id": "boxfmt", "name": "Box Format", "api": 1,
               "entry": "plugin.py"}, fh)
with open(os.path.join(mine, "helper.py"), "w") as fh:
    fh.write("SIZE = 20\n")
with open(os.path.join(mine, "plugin.py"), "w") as fh:
    fh.write('''
from inventcraft.plugin_api import FileFormat
from . import helper          # a plugin of several files


def open_box(path, ctx):
    size = float(open(path).read().strip() or helper.SIZE)
    ctx.progress("Reading", 1, 2)
    a = ctx.part("Box", steps=[{"op": "primitive", "kind": "box",
                                "a": size, "b": size, "c": size}])
    junk = ctx.part("Junk", steps=[{"op": "primitive", "kind": "box",
                                    "a": 1, "b": 1, "c": 1}])
    ctx.discard(junk)
    ctx.note("made a box of %g" % size)
    if ctx.measure(a)["volume"] < 1:
        raise ValueError("empty")
    return ctx.assembly("Boxes", [
        {"file": a, "name": "A", "position": [0, 0, 0]},
        {"file": a, "name": "B", "position": [100, 0, 0],
         "rotation": [[0, -1, 0], [1, 0, 0], [0, 0, 1]]}])


def setup(api):
    api.add_format(FileFormat(id="box", title="Box files",
                              extensions=["box", ".STEP"], open=open_box))
''')
from inventcraft.core import rules  # noqa: E402
rules.trust_folder(mine)
reg = plugins.reload()
p = reg.plugins["boxfmt"]
check("it loads, helper module and all", p.loaded and not p.error, p.error)
check("its format is listed with the plugin", p.formats == ["boxfmt.box"],
      p.formats)
check("found by extension, any case",
      plugins.format_for("C:/x/Thing.BOX") is not None)
check("an extension InventCraft reads itself stays InventCraft's",
      plugins.format_for("x.step") is None)
check("Open lists it, alone and among everything",
      "Box files (*.box *.step)" in fileformat.open_filter()
      and "*.box" in fileformat.open_filter().split(";;")[0],
      fileformat.open_filter())
check("Import lists it too", "*.box" in fileio.import_filter())

src = os.path.join(WORK, "thing.box")
with open(src, "w") as fh:
    fh.write("30")
out = os.path.join(WORK, "out")
said = []
done = plugins.open_foreign(src, out, progress=lambda t, d, n: said.append(t))
check("it answers with the assembly it wrote",
      done["path"].endswith("Boxes.icasm") and os.path.isfile(done["path"]),
      done)
check("progress and the report come back", said == ["Reading"]
      and done["notes"] == ["made a box of 30"], (said, done["notes"]))
check("a discarded part is gone",
      not os.path.exists(os.path.join(out, "Junk.icpart"))
      and sorted(os.listdir(out)) == ["Box.icpart", "Boxes.icasm"],
      os.listdir(out))
asm = AssemblyDocument.load(done["path"])
comps = list(asm.components) if hasattr(asm, "components") else []
check("both placed", len(comps) == 2, len(comps))
b = [c for c in comps if c.name == "B"]
if b:
    m = b[0].placement.matrix() if hasattr(b[0].placement, "matrix") \
        else None
    pos = list(getattr(b[0].placement, "position", [0, 0, 0]))
    check("placed where it was said", abs(pos[0] - 100) < 1e-6, pos)
part = Document.load(os.path.join(out, "Box.icpart"))
part.rebuild()
check("the part is the box", abs(plugins.measure_shape(part.shape)["volume"]
                                  - 27000) < 1e-3)

# a name ending in a space ("Blower2 .ipt"): Windows drops it from the
# folder, which must still be where the documents go
spaced = os.path.join(WORK, "spaced .box")
with open(spaced, "w") as fh:
    fh.write("10")
from inventcraft.core import stepimport  # noqa: E402
folder = stepimport.default_folder(spaced)
done = plugins.open_foreign(spaced, folder)
check("a name ending in a space opens, into a folder without it",
      os.path.isfile(done["path"]) and not folder.endswith(" "), folder)

# an agent opens it the same way
from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
ws = Workspace()
got = ops.call(ws, "open_document", {"path": src})
check("an agent's open_document reads it through the plugin",
      got.get("type") == "assembly" and got.get("report") ==
      ["made a box of 30"] and os.path.isdir(got.get("folder", "")), got)

# a STEP body brought in whole, kept beside the part
step = os.path.join(WORK, "body.step")
fileio.write_step(kernel.box(10, 20, 30), step)
if os.path.exists(step):
    runner = plugins.ImportRunner(None, os.path.join(WORK, "solid"))
    from inventcraft.bridge.workspace import Workspace  # noqa: E402
    runner.ws = Workspace()
    path = runner.part("Body", None, step, {"Description": "x"}, "#ff0000")
    check("a part from a STEP body, the STEP beside it",
          os.path.isfile(os.path.join(WORK, "solid", "Body.step")))
    moved = os.path.join(WORK, "moved")
    shutil.copytree(os.path.join(WORK, "solid"), moved)
    again = Document.load(os.path.join(moved, "Body.icpart"))
    again.rebuild()
    check("and still found when the folder moves",
          abs(plugins.measure_shape(again.shape)["volume"] - 6000) < 1e-3)
    check("its iProperties written",
          again.properties.get("Description") == "x"
          and again.properties.get("PartNumber") == "Body",
          again.properties)

# ==========================================================================
print("several solids, and a bent sheet")
from inventcraft.bridge.workspace import Workspace as _WS  # noqa: E402
two = os.path.join(WORK, "two.step")
fileio.write_step(kernel.compound([kernel.box(10, 10, 10),
                                   kernel.translate(kernel.box(5, 5, 5),
                                                    [30, 0, 0])]), two)
runner = plugins.ImportRunner(_WS(), os.path.join(WORK, "bodies"))
path = runner.part("Two", None, two, {}, "")
doc = Document.load(path)
doc.rebuild()
names = [b.name for b in doc.bodies] if hasattr(doc, "bodies") else []
check("each solid of the file is a body of its own", len(names) == 2, names)
one = runner.part("Together", None, two, {}, "", separate_bodies=False)
doc = Document.load(one)
doc.rebuild()
check("or one body holding them, when asked", len(doc.bodies) == 1,
      [b.name for b in doc.bodies])

from inventcraft.core import sheetmetal as sm  # noqa: E402
from inventcraft.core.features import (FlangeFeature,  # noqa: E402
                                       SheetFaceFeature, SketchFeature)
from inventcraft.core.naming import RefSet  # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402
bent = Document()
sm.convert(bent)
bent.params.set_expression("Thickness", "2")
sk = SketchFeature(name="Sketch1")
sk.sketch = Sketch(SketchPlane(), "Sketch1")
sk.sketch.add_rectangle((0.0, 0.0), (100.0, 60.0))
bent.add_feature(sk)
face = SheetFaceFeature()
face.sketch_id = sk.id
bent.add_feature(face)
bent.rebuild()
edge = next(e for e in kernel.edges(bent.shape)
            if all(abs(p[2] - 2.0) < 1e-4 and abs(p[1]) < 1e-4
                   for p in (kernel.bounding_box(e)[:3],
                             kernel.bounding_box(e)[3:])))
flange = FlangeFeature()
flange.edges = RefSet()
flange.edges.capture_from(bent.shape, "edge", [edge])
flange.height = "30"
bent.add_feature(flange)
bent.rebuild()
sheet = os.path.join(WORK, "bent.step")
fileio.write_step(bent.shape, sheet)
path = runner.part("Bent", None, sheet, {}, "", sheet_metal={"auto": True})
doc = Document.load(path)
doc.rebuild()
check("a bent sheet from another system comes in as sheet metal",
      doc.sheet_metal is not None
      and abs(doc.parameter_scope().get("Thickness", 0) - 2.0) < 1e-3,
      doc.parameter_scope())
if doc.sheet_metal is not None:
    w, l = sorted(sm.flat_pattern(doc).extents())
    check("and lays flat", abs(l - 100.0) < 0.05 and 80 < w < 95, (w, l))
check("the report says so",
      any("made sheet metal, 2 mm thick, 1 bend" in n
          for n in runner.notes), runner.notes)
block = os.path.join(WORK, "block.step")
fileio.write_step(kernel.box(40, 30, 20), block)
path = runner.part("Block", None, block, {}, "", sheet_metal={"auto": True})
doc = Document.load(path)
doc.rebuild()
check("a solid block is left a plain part", doc.sheet_metal is None
      and "Thickness" not in doc.parameter_scope())
path = runner.part("Plate", None, block, {}, "",
                   sheet_metal={"thickness": 20, "k_factor": 0.4})
doc = Document.load(path)
doc.rebuild()
check("one the file calls sheet metal takes the file's numbers",
      doc.sheet_metal is not None and doc.sheet_metal.k_factor in ("0.4",
                                                                  0.4)
      and abs(doc.parameter_scope()["Thickness"] - 20) < 1e-9,
      (doc.sheet_metal and doc.sheet_metal.k_factor,
       doc.parameter_scope()))

# ==========================================================================
print("Inventor & Fusion Import, without its reader")
reg = plugins.reload()
ad = reg.plugins.get("inventor_fusion_import")
check("shipped, and switched off until wanted",
      ad is not None and not ad.on and not ad.loaded
      and plugins.format_for("x.ipt") is None
      and "*.ipt" not in fileformat.open_filter())
check("off, it still says which files it would open",
      reg.switched_off_for("C:/a/b.IPT") is ad
      and reg.switched_off_for("b.f3d") is ad)
reg = plugins.switch("inventor_fusion_import", True)
ad = reg.plugins.get("inventor_fusion_import")
check("switched on, it loads", ad.on and ad.loaded, ad.error)
check("and stays on next time", plugins.reload().plugins[
    "inventor_fusion_import"].on)
check("it credits the reader's author, with the link",
      ad is not None and any("Patrick Demichiel" in c["name"] and
                             c["url"].startswith("https://github.com/patrickiel")
                             and "MIT" in c["licence"] for c in ad.credits),
      ad and ad.credits)
check("Inventor and Fusion listed",
      "Inventor (*.ipt *.iam)" in fileformat.open_filter()
      and "Fusion (*.f3d *.f3z)" in fileformat.open_filter())
inv = sys.modules["inventcraft_plugin_inventor_fusion_import.inventor"]

RECT = [
    {"command": "parameters.add", "params": {"name": "d0",
                                             "expression": "20 mm"}},
    {"command": "parameters.add", "params": {"name": "d1",
                                             "expression": "100 mm"}},
    {"command": "parameters.add", "params": {"name": "d2",
                                             "expression": "50 mm"}},
    {"command": "sketch.create", "params": {"name": "Sketch1", "plane": {
        "origin": [0, 0, 0], "x_dir": [-1, 0, 0], "y_dir": [0, 0, 1]}}},
    {"command": "sketch.line", "params": {"points": [[10, 50], [-10, 50]]}},
    {"command": "sketch.line", "params": {"points": ["l1.end", [-10, -50]]}},
    {"command": "sketch.line", "params": {"points": ["l2.end", [10, -50]]}},
    {"command": "sketch.line", "params": {"points": ["l3.end", "l1.start"]}},
    {"command": "sketch.line", "params": {"points": ["l1.start", "l2.end"],
                                          "construction": True}},
    {"command": "sketch.line", "params": {"points": ["l1.end", "l3.end"],
                                          "construction": True}},
    {"command": "sketch.constraint.perpendicular",
     "params": {"a": "l1", "b": "l2"}},
    {"command": "sketch.constraint.parallel", "params": {"a": "l1",
                                                         "b": "l3"}},
    {"command": "sketch.constraint.parallel", "params": {"a": "l2",
                                                         "b": "l4"}},
    {"command": "sketch.constraint.horizontal_vertical",
     "params": {"line": "l1", "mode": "horizontal"}},
    {"command": "sketch.constraint.midpoint",
     "params": {"point": "origin", "line": "l6"}},
    {"command": "sketch.constraint.midpoint",
     "params": {"point": "origin", "line": "l5"}},
    {"command": "sketch.dimension", "params": {
        "entities": ["l2.end", "l3.end"], "value": "d0",
        "type": "distance"}},
    {"command": "sketch.dimension", "params": {
        "entities": ["l3.end", "l1.start"], "value": "d1",
        "type": "distance"}},
    {"command": "sketch.finish", "params": {}},
    {"command": "solid.extrude", "params": {
        "sketch": "Sketch1", "profiles": [{"point": [0, -29]}],
        "name": "Extrusion1", "operation": "new", "distance": "d2"}},
]
steps, notes, props = inv.translate({"commands": RECT}, None)
sketch = next(s for s in steps if s["op"] == "sketch")
dims = [c for c in sketch["sketch"]["constraints"] if c["expression"]]
check("the sketch keeps its constraints and dimensions",
      len(sketch["sketch"]["constraints"]) == 8 and not notes,
      (len(sketch["sketch"]["constraints"]), notes))
check("its dimensions do not take the file's parameter names",
      sorted(c["expression"] for c in dims) == ["d0", "d1"]
      and not {c["name"] for c in dims} & {"d0", "d1", "d2"},
      [(c["name"], c["expression"]) for c in dims])
check("shared corners stay shared",
      len(sketch["sketch"]["points"]) == 5, len(sketch["sketch"]["points"]))
runner = plugins.ImportRunner(None, os.path.join(WORK, "inv"))
from inventcraft.bridge.workspace import Workspace  # noqa: E402
runner.ws = Workspace()
built = runner.part("Plate", steps, "", props, "")
m = runner.measure(built)
check("it builds the plate the file stores: 20 x 100 x 50",
      abs(m["volume"] - 100000) < 1e-3 and m["bbox"] and
      abs(m["bbox"][0][1] - 0) < 1e-6 and abs(m["bbox"][1][1] - 50) < 1e-6,
      m)
part = Document.load(built)
check("its parameters are the file's", part.params.scope().get("d1") == 100,
      part.params.scope())
part.params.set_expression("d1", "120 mm")
part.rebuild()
check("and drive it: d1 120 makes it 120 long",
      abs(plugins.measure_shape(part.shape)["volume"] - 120000) < 1e-3,
      plugins.measure_shape(part.shape)["volume"])

# named planes and a sketch on a face, with the reader's frames
face = [dict(c) for c in RECT[:3]] + [
    {"command": "sketch.create", "params": {"name": "Base", "plane": "XZ"}},
    {"command": "sketch.circle.center", "params": {"center": [0, 10],
                                                    "radius": 5}},
    {"command": "sketch.finish", "params": {}},
    {"command": "solid.extrude", "params": {
        "sketch": "Base", "profiles": [{"point": [0, 10]}],
        "name": "Pin", "operation": "new", "distance": "d0"}},
    {"command": "sketch.create", "params": {"name": "Top", "plane": {
        "face": [0, 20, -10]}, "project_edges": False}},
    {"command": "sketch.circle.center", "params": {"center": [0, -10],
                                                    "radius": 2}},
    {"command": "sketch.finish", "params": {}},
    {"command": "solid.extrude", "params": {
        "sketch": "Top", "profiles": [{"point": [0, -10]}],
        "name": "Bore", "operation": "cut", "distance": "d0",
        "direction": "negative"}},
]
frames = {"Top": {"origin": [0, 20, 0], "x_dir": [-1, 0, 0],
                  "y_dir": [0, 0, 1]}}
steps, notes, props = inv.translate({"commands": face}, None, frames)
built = runner.part("Pin", steps, "", {}, "")
m = runner.measure(built)
import math  # noqa: E402
want = math.pi * 25 * 20 - math.pi * 4 * 20
check("a pin from XZ toward +Y, bored from its top face",
      abs(m["volume"] - want) < 1e-2 and m["bbox"] and
      abs(m["bbox"][0][2] + 15) < 1e-6 and abs(m["bbox"][1][1] - 20) < 1e-6,
      m)

# the rest of what a part is made with, each against its size worked out
def cmd(command, /, **prm):
    return {"command": command, "params": prm}


def box_on(name, x0, y0, x1, y1, z=0.0, plane=None):
    """A sketch of one rectangle, lines l1 to l4."""
    p = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]
    return [cmd("sketch.create", name=name, plane=plane or {
                "origin": [0, 0, z], "x_dir": [1, 0, 0],
                "y_dir": [0, 1, 0]}),
            cmd("sketch.line", points=[p[0], p[1]]),
            cmd("sketch.line", points=["l1.end", p[2]]),
            cmd("sketch.line", points=["l2.end", p[3]]),
            cmd("sketch.line", points=["l3.end", "l1.start"]),
            cmd("sketch.finish")]


def round_on(name, x, y, r, z=0.0):
    return [cmd("sketch.create", name=name, plane={
                "origin": [0, 0, z], "x_dir": [1, 0, 0],
                "y_dir": [0, 1, 0]}),
            cmd("sketch.circle.center", center=[x, y], radius=r),
            cmd("sketch.finish")]


def pad(sketch, at, name, distance, operation="new", **more):
    return [cmd("solid.extrude", sketch=sketch, profiles=[{"point": at}],
                name=name, operation=operation, distance=distance, **more)]


def made(label, commands):
    got, said, _props = inv.translate({"commands": commands}, None)
    path = runner.part(label, got, "", {}, "")
    return runner.measure(path), Document.load(path), got


def sized(label, commands, volume, low=None, high=None):
    try:
        m, _doc, _steps = made(label, commands)
    except Exception as exc:                            # noqa: BLE001
        check(label, False, exc)
        return
    near = all(want is None or all(abs(a - b) < 1e-4 for a, b in
                                   zip(want, have))
               for want, have in ((low, m["bbox"][0]), (high, m["bbox"][1])))
    check(label, abs(m["volume"] - volume) < 1e-3 * volume / 100 and near, m)


PLATE = box_on("S1", 0, 0, 40, 20) + pad("S1", [20, 10], "Plate", "10 mm",
                                         body_name="Solid1")
lean = 10 * math.tan(math.radians(10))
sized("an extrusion opens with a taper above 0",
      box_on("S1", 0, 0, 20, 20) + pad("S1", [10, 10], "Lean", "10 mm",
                                       taper="10 deg"),
      ((20 + 2 * lean) ** 3 - 20 ** 3) / (6 * lean) * 10)
sized("an extrusion with a distance each way",
      box_on("S1", 0, 0, 20, 20) + pad("S1", [10, 10], "Two", "10 mm",
                                       distance2="5 mm"),
      6000, (0, 0, -5), (20, 20, 10))
sized("a circular pattern about an axis that is no axis of the part",
      PLATE + round_on("S2", 15, 10, 1) + pad("S2", [15, 10], "Bore",
                                              "10 mm", "cut")
      + [cmd("solid.pattern.circular", features=["Bore"], name="Round",
             axis={"origin": [20, 10, 0], "dir": [0, 0, 1]}, count="4")],
      8000 - 4 * math.pi * 10)
sized("a circular pattern over part of a turn",
      round_on("S1", 20, 0, 2) + pad("S1", [20, 0], "Pin", "10 mm",
                                     body_name="Solid1")
      + [cmd("solid.pattern.circular", bodies=["Solid1"], name="Part",
             axis={"origin": [0, 0, 0], "dir": [0, 0, 1]}, count="3",
             angle="90 deg")],
      3 * math.pi * 40, (-2, -2, 0), (22, 22, 10))
sized("a pattern along a slant",
      PLATE + round_on("S2", 5, 5, 1) + pad("S2", [5, 5], "Bore", "10 mm",
                                            "cut")
      + [cmd("solid.pattern.rectangular", features=["Bore"], name="Row",
             dir1=[3, 1, 0], count1="3", spacing1="10 mm")],
      8000 - 3 * math.pi * 10)
sized("a sweep round a corner",
      [cmd("sketch.create", name="P", plane="XY"),
       cmd("sketch.line", points=[[0, 0], [50, 0]]),
       cmd("sketch.line", points=["l1.end", [50, 30]]),
       cmd("sketch.finish")]
      + box_on("S1", -2, -2, 2, 2, plane={
          "origin": [0, 0, 0], "x_dir": [0, 1, 0], "y_dir": [0, 0, 1]})
      + [cmd("solid.sweep", sketch="S1", profiles=[{"point": [0, 0]}],
             path_sketch="P", path=["l1", "l2"], name="Sweep1",
             operation="new", body_name="Solid1")],
      16 * 80, (0, -2, -2), (52, 30, 2))
sized("a loft between two squares",
      box_on("S1", -10, -10, 10, 10) + box_on("S2", -5, -5, 5, 5, z=12)
      + [cmd("solid.loft", name="Loft1", operation="new", sections=[
          {"sketch": "S1", "profiles": [{"point": [0, 0]}]},
          {"sketch": "S2", "profiles": [{"point": [0, 0]}]}])],
      12 * (400 + 100 + 200) / 3.0)
sized("a solid split and one piece taken away",
      PLATE + [cmd("solid.split_body", body="Solid1", name="Split1",
                   body_name="Split1 (removed)",
                   plane={"origin": [30, 0, 0], "normal": [-1, 0, 0]}),
               cmd("solid.remove", bodies=["Split1 (removed)"],
                   name="Split1_2")],
      6000, (0, 0, 0), (30, 20, 10))
sized("a solid turned about a line beside it, and moved",
      PLATE + [cmd("solid.move", bodies=["Solid1"], name="Move1",
                   translate=["1 mm", "0 mm", "5 mm"], origin=[40, 0, 0],
                   axis=[0, 0, 1], angle="90 deg")],
      8000, (21, -40, 5), (41, 0, 15))
sized("one solid cut out of another",
      PLATE + box_on("S2", 30, 0, 50, 20)
      + pad("S2", [40, 10], "Second", "4 mm", body_name="Solid2")
      + [cmd("solid.combine", target="Solid1", tools=["Solid2"],
             operation="cut", keep_tools=False, name="Combine1")],
      8000 - 800)
sized("a face moved, and another one pushed out",
      PLATE + [cmd("solid.transform_face", face=[40, 10, 5], body="Solid1",
                   translate=[5, 0, 0], name="Move1"),
               cmd("solid.offset_face", faces=[[20, 10, 10]], body="Solid1",
                   distance="2 mm", name="Size1")],
      45 * 20 * 12, (0, 0, 0), (45, 20, 12))
sized("a ring half a turn about an edge, as much to both sides",
      box_on("S1", 10, 0, 14, 5)
      + [cmd("solid.revolve", sketch="S1", profiles=[{"point": [12, 2]}],
             name="Ring", operation="new", angle="180 deg",
             direction="symmetric", axis={"origin": [4, 0, 0],
                                          "dir": [0, 1, 0]})],
      math.pi * (100 - 36) * 5 / 2)
import numpy as np  # noqa: E402
for about, angle in (((1, 2, 3), 40), ((0, 1, 0), 90), ((0, -1, 0), 90),
                     ((1, 0, 0), 200), ((-1, 1, 0), 180)):
    turn, back = inv._turn(about, (3, -2, 7), angle)
    c, s = np.cos(np.radians(turn)), np.sin(np.radians(turn))
    r = (np.array([[c[2], -s[2], 0], [s[2], c[2], 0], [0, 0, 1]])
         @ np.array([[c[1], 0, s[1]], [0, 1, 0], [-s[1], 0, c[1]]])
         @ np.array([[1, 0, 0], [0, c[0], -s[0]], [0, s[0], c[0]]]))
    k = np.array(about) / np.linalg.norm(about)
    p, o = np.array([5.0, 1.0, -4.0]), np.array([3.0, -2.0, 7.0])
    q, a = p - o, math.radians(angle)
    want = o + q * math.cos(a) + np.cross(k, q) * math.sin(a) \
        + k * (k @ q) * (1 - math.cos(a))
    check("a turn of %s about %s is the same in three" % (angle, about),
          np.abs(r @ p + np.array(back) - want).max() < 1e-9, (turn, back))

# a sketch that says something its own drawing does not: that is left out,
# and the rest kept
wrong = box_on("S1", 0, 0, 40, 20)
wrong[5:5] = [cmd("sketch.constraint.parallel", a="l1", b="l3"),
              cmd("sketch.constraint.parallel", a="l1", b="l2")]
m, doc, got = made("Wrong", wrong + pad("S1", [20, 10], "Plate", "10 mm"))
kinds = [c["kind"] for s in got if s["op"] == "sketch"
         for c in s["sketch"]["constraints"]]
check("only the constraint the drawing contradicts is left out",
      kinds.count("parallel") == 1 and abs(m["volume"] - 8000) < 1e-3,
      (kinds, m["volume"]))

# edges projected from the part as it stands, twice: it is carried on with,
# not built again from nothing
twice = PLATE + [
    cmd("sketch.create", name="S2", plane={
        "origin": [0, 0, 10], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]}),
    cmd("sketch.project", refs=[{"edge": [20, 0, 10]}]),
    cmd("sketch.circle.center", center=[10, 10], radius=3),
    cmd("sketch.finish")] + pad("S2", [10, 10], "Boss", "5 mm", "join") + [
    cmd("sketch.create", name="S3", plane={
        "origin": [0, 0, 15], "x_dir": [1, 0, 0], "y_dir": [0, 1, 0]}),
    cmd("sketch.project", refs=[{"edge": [13, 10, 15]}]),
    cmd("sketch.finish")] + pad("S3", [10, 10], "Top", "5 mm", "join")
sized("edges projected from the part as it is by then", twice,
      8000 + math.pi * 90, (0, 0, 0), (40, 20, 20))

# looks and materials, in InventCraft's own
from inventcraft.core import materials as mats  # noqa: E402
looks = sys.modules["inventcraft_plugin_inventor_fusion_import.looks"]
check("Inventor's pine timber is InventCraft's, texture and weight",
      looks.appearance({"name": "Yellow Pine - Solid Natural Low Gloss",
                        "color": "#d07a00"})[0] == "Coated Pine"
      and looks.material("Wood")[0] == "Timber, Pine"
      and abs(mats.library().material("Timber, Pine").density - 0.51) < 1e-9)
check("American names and steel grades find theirs",
      [looks.material(n)[0] for n in ("Aluminum 6061", "S235JR",
                                      "ABS Plastic", "Stainless Steel")]
      == ["Aluminium 6061", "Steel, Mild", "ABS", "Steel, Stainless 304"])
check("Inventor's Clear is glass", looks.appearance(
    {"name": "Clear", "color": "#ecf1ef", "opacity": 0.66})[0]
    == "Glass, Clear")
odd, said = looks.appearance({"name": "Plastic - Matte (Blue)",
                              "color": "#1060C0", "opacity": 0.5,
                              "texture": "blue.png"})
check("a look it does not know keeps its colour, see-through as it was",
      odd == "#1060c080" and "picture" in said, (odd, said))
seen = mats.library().appearance(odd)
check("and shows so", seen.colour == "#1060c0"
      and abs(seen.opacity - 128 / 255.0) < 1e-6, seen)
check("an unset material sets none, an unknown one says so",
      looks.material("Generic") == ("", "")
      and looks.material("Unobtainium")[0] == ""
      and "weight" in looks.material("Unobtainium")[1])
path = runner.part("Looks", steps, "", {}, "#1060c080", material="Oak")
doc = Document.load(path)
check("a part takes the look and the material it is given",
      doc.appearance == "#1060c080" and doc.material == "Oak",
      (doc.appearance, doc.material))

# what it cannot rebuild
try:
    inv.translate({"commands": RECT + [{"command": "solid.emboss",
                                        "params": {}}]}, None)
    check("an emboss is said, not guessed", False)
except inv.Unsupported as exc:
    check("an emboss is said, not guessed", "emboss" in str(exc), exc)

# the reader's download is pinned
tool = sys.modules["inventcraft_plugin_inventor_fusion_import.tool"]
check("the reader is pinned to one release with hashes",
      tool.VERSION and all(len(a[2]) == 64 for a in tool.ASSETS.values()))
base = os.path.join(tool.BUNDLED, tool.platform_key())
shipped = tool._in(base) if tool._stamp(base) == tool.VERSION else ""
check("a build carries the reader; from source it is found or asked for",
      tool.find(os.path.join(WORK, "nothing")) == (
          shipped or os.environ.get("INVENTCRAFT_AUTODESK2SC", "")),
      (shipped, tool.find(os.path.join(WORK, "nothing"))))

# an older release left by an earlier build is fetched again, not shipped
keep = tool.BUNDLED, tool.fetch
tool.BUNDLED = os.path.join(WORK, "bin")
old = os.path.join(tool.BUNDLED, tool.platform_key())
fetched = []


def fetch(target, progress=None):
    fetched.append(target)
    os.makedirs(target)
    with open(os.path.join(target, tool.EXE), "w") as fh:
        fh.write("new")
    return os.path.join(target, tool.EXE)


try:
    os.makedirs(old)
    with open(os.path.join(old, tool.EXE), "w") as fh:
        fh.write("old")
    tool.fetch = fetch
    if tool.platform_key() in tool.ASSETS:
        first, second = tool.bundle(), tool.bundle()
        check("a build never ships an older release it finds lying there",
              fetched == [old] and first == second
              and open(first).read() == "new", fetched)
finally:
    tool.BUNDLED, tool.fetch = keep


class No:
    def confirm(self, q):
        self.asked = q
        return False

    def progress(self, *a):
        pass


no = No()
if tool.describe() == "":
    # no reader built for this computer (Linux on ARM): nothing is asked,
    # and it says so
    try:
        tool.ensure(os.path.join(WORK, "nothing"), No())
        check("with no reader for this computer, it says so", False)
    except tool.ToolError as exc:
        check("with no reader for this computer, it says so",
              "no build" in str(exc), exc)
elif not os.environ.get("INVENTCRAFT_AUTODESK2SC") and not shipped:
    try:
        tool.ensure(os.path.join(WORK, "nothing"), no)
        check("declined, nothing is downloaded", False)
    except tool.ToolError:
        check("declined, nothing is downloaded",
              not os.path.exists(os.path.join(WORK, "nothing",
                                              "autodesk2sc-" + tool.VERSION)))
    check("the question names the source, size and licence",
          "github.com/patrickiel" in no.asked and "MB" in no.asked
          and "MIT" in no.asked and "not affiliated" in no.asked, no.asked)

shutil.rmtree(WORK, ignore_errors=True)
print()
print("FAILED: %s" % FAILS if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
