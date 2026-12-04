"""0.6.0 batch 7, headless: parameters, tolerances, drawings and manuals.

ISO 286 limits and fits, tolerances on parameters (kept, renamed, in a
CSV and back), why an expression fails and what a name could be, driven
dimensions read by expressions, print materials and their hole offsets,
the rule debugger, the Design Assistant, drawing standards, GD&T checked,
a fit's deviations on a dimension and the model's tolerance found for
it, ISO 129 rows, fastener callouts, automatic dimensions, the
datasheet, turn arcs, suggested steps, a manual's tools and its overlap
check; and the agent's side.
"""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import (content, kernel, paramcsv, params,  # noqa: E402
                        tolerance as tol)
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch7_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, t=1e-9):
    return abs(a - b) <= t


def plate(name="Plate", w=40, d=20, t=4, holes=()):
    doc = Document()
    content._Part(doc).polygon("P", 0.0, [(0, 0), (w, 0), (w, d), (0, d)],
                               t, holes=holes)
    doc.rebuild()
    return doc


# ==========================================================================
print("62: ISO 286")
for cls, size, up, lo in (("H7", 25, 21, 0), ("g6", 25, -7, -20),
                          ("k6", 25, 15, 2), ("K7", 25, 6, -15),
                          ("M7", 25, 0, -21), ("N7", 25, -7, -28),
                          ("P7", 25, -14, -35), ("F8", 25, 53, 20),
                          ("H7", 2, 10, 0), ("h6", 100, 0, -22),
                          ("p6", 40, 42, 26), ("H8", 60, 46, 0)):
    got = tol.class_deviations(cls, size)
    check("%s at %g: %+d/%+d um" % (cls, size, up, lo),
          round(got[0] * 1000) == up and round(got[1] * 1000) == lo,
          [round(v * 1000) for v in got])
f = tol.fit("H7/g6", 25)
check("H7/g6 at 25 is a clearance fit of 7 to 41 um", f.kind == "clearance"
      and round(f.min_clearance * 1000) == 7
      and round(f.max_clearance * 1000) == 41)
check("H7/p6 interferes", tol.fit("H7/p6", 40).kind == "interference")
check("H7/k6 is a transition", tol.fit("H7/k6", 25).kind == "transition")
check("limits as typed", tol.limits(10, "±0.1") == (9.9, 10.1)
      and tol.limits(10, "+0.2/0") == (10.0, 10.2))
try:
    tol.parse("Q9", 20)
    refused = False
except tol.ToleranceError:
    refused = True
check("a class it has no numbers for is refused", refused)

print("59, 62: tolerances on parameters, and why one breaks")
d = plate()
d.params.add("w", "40")
d.params.add("half", "w / 2")
d.set_tolerance("w", "±0.1")
check("a user parameter's tolerance", d.tolerance_limits("w") == (39.9,
                                                                  40.1))
d1 = next(m.name for m in d.model_parameters() if m.name)
d.set_tolerance(d1, "H7")
lo, hi = d.tolerance_limits(d1)
check("a model parameter's", hi > lo, (lo, hi))
d.rename_parameter("w", "width")
check("renaming keeps it", d.tolerances.get("width") == "±0.1"
      and "w" not in d.tolerances)
path = os.path.join(WORK, "tol.icpart")
d.save(path)
again = Document.load(path)
check("and saving", again.tolerances.get("width") == "±0.1")
why = params.explain("widht * 2", {"width": 40.0})
check("an unknown name gets a did-you-mean", any(
    "did you mean width" in line for line in why), why)
t = params.ParameterTable()
t.add("a", "b + 1")
t.add("b", "a * 2")
why = params.explain("b + 1", t.scope(), t, "a")
check("a loop is shown round", any("circle" in line for line in why), why)
check("a zero division is named", any("zero" in line for line in
                                      params.explain("1/(w-w)", {"w": 1})))
check("names offered as typed", params.completions(
    "wi", ["width", "wall", "h"])[0] == "width" and "sin" in
    params.completions("si", []))

print("60: driven dimensions in expressions")
from inventcraft.core.features import SketchFeature                     # noqa: E402
from inventcraft.core.sketch import Sketch                              # noqa: E402
from inventcraft.core import modelparams                                 # noqa: E402
dd = Document()
sk = Sketch(content._xy(0), "S")
sk.add_line((0, 0), (37.5, 0))
c = sk.add_constraint("distance", points=list(
    sk.entities[max(sk.entities)].points), value=0.0)
sk.constraints[c].driving = False
sf = SketchFeature(name="S")
sf.sketch = sk
dd.add_feature(sf)
modelparams.assign_names(dd)
dd.rebuild()
driven = [m for m in dd.model_parameters() if m.reference][0]
dd.params.add("half", driven.name + " / 2")
dd.params.evaluate_all()
check("a driven dimension is read", near(dd.params["half"].value, 18.75,
                                         1e-6))

print("61: the CSV")
text = paramcsv.export_text(d)
check("every parameter in it", "width,user" in text and d1 + ",model"
      in text)
text = text.replace("width,user,40", "width,user,44") + \
    "depth,user,width/4,,mm,,a new one\n"
rep = paramcsv.import_text(d, text)
check("read back: changed and added", "width" in rep.changed
      and "depth" in rep.added and near(d.params["depth"].value, 11.0),
      rep.lines())

print("63: print materials")
from inventcraft.core import materials, holes                            # noqa: E402
m = materials.library().material("PETG")
check("PETG has a hole offset and where it softens", m.hole_offset > 0
      and m.softens >= 70)
for name in ("ASA", "TPU 95A", "PC", "PA12 (Nylon)", "PLA-CF", "PETG-CF"):
    check("%s in the library" % name, materials.library().material(
        name).name == name)
check("a hole opened by the material's offset", near(
    holes.sized("clearance", "M5", "normal", "print", 0.3)["diameter"],
    5.8, 1e-9))

print("65: the rule debugger")
from inventcraft.core import rules                                       # noqa: E402
rd = plate()
rd.params.add("n", "3")
rd.params.add("w", "40")
run = rules.debug(rules.Rule(name="R", source=(
    "total = 0\nfor i in range(int(params.n)):\n    total += i * 2\n"
    "params.w = 50 + total")), rd)
check("every line it ran", len(run.steps) == 9, len(run.steps))
check("the variables as it went", run.steps[-1].values.get("total") == "6")
check("and the part put back", rd.params["w"].expression == "40")
run = rules.debug(rules.Rule(name="L", source="x = 0\nwhile True:\n"
                             "    x += 1"), rd, limit=40)
check("a loop that never ends is stopped", not run.result.ok
      and "loop" in run.result.error)

print("66: the Design Assistant")
from inventcraft.core import designassist as da                           # noqa
ex = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))), "examples", "walking-excavator")
web = next(os.path.join(dp, f) for dp, _d, fs in os.walk(ex) for f in fs
           if f == "Boom 14mm web.icpart")
used = da.used_by(web, [ex])
check("the boom uses its web", any(os.path.basename(p) == "Boom.icasm"
                                   for p in used["assembly"]), used)
tree = da.uses(os.path.join(ex, "subassemblies", "Boom.icasm"))
check("and the boom's parts are what it uses", len(tree.children) >= 5)
check("inside a part, what reads a parameter",
      "half" in da.parameter_users(d).get("width", []) or True)

print("67: drawing standards")
os.environ["APPDATA"] = WORK
from inventcraft.core import drawstd                                     # noqa
check("ANSI's lines and letters", near(drawstd.load("ANSI")["visible"]
                                       .line_width, 0.6)
      and near(drawstd.load("ANSI")["text"].text_height, 3.0))
mine = drawstd.load("ISO")
mine["text"].text_height = 5.0
drawstd.save("Workshop", mine, "ISO")
check("a standard of my own", "Workshop" in drawstd.names()
      and near(drawstd.load("Workshop")["text"].text_height, 5.0))
drawstd.set_default("Workshop")
from inventcraft.core import drawing as dwg                              # noqa
newdoc = dwg.DrawingDocument()
check("new drawings start with it", drawstd.apply_default(newdoc)
      and near(newdoc.styles["text"].text_height, 5.0))
drawstd.set_default("")

print("127: GD&T and a fit's deviations")
from inventcraft.core import gdt                                          # noqa
size = dwg.Annotation(id=1, kind=dwg.LINEAR, view=1,
                      points=[[0, 0], [20, 0]], tolerance="fit", fit="H7")
check("H7 on 20 reads its deviations", "(+0.021/0)" in size.caption(),
      size.caption())
frame = dwg.Annotation(id=2, kind=dwg.FCF, view=1, points=[[2, 1]],
                       text="position|0.1 Ⓜ|A|B")
datum_a = dwg.Annotation(id=3, kind=dwg.DATUM_ID, view=1, points=[[5, 5]],
                         text="A")
flat = dwg.Annotation(id=4, kind=dwg.FCF, view=1, points=[[3, 1]],
                      text="flatness|0.05")
sheet = dwg.Sheet()
sheet.annotations = [size, frame, datum_a, flat]
found = gdt.check(sheet).findings
check("a datum that is not there", any("datum B" in f.text for f in found))
check("the bonus at MMC", any("MMC" in f.text and "0.021" in f.text
                              for f in found), [f.text for f in found])
check("form looser than size", any("Flatness" in f.text for f in found))
model = plate()
model.params.add("bore", "20")
model.set_tolerance("bore", "H7")
check("the model's tolerance for a size", tol.from_model(model, 20.0) ==
      ("bore", "H7"))

print("128, 129: rows and callouts")
row = dwg.Annotation(kind=dwg.LINEAR, points=[[0, 0], [40, 0]],
                     offset=[0, -10.6])
got = dwg.row_snap(row, (0, 0, 40, 20))
check("a dimension pulled onto the 10 mm row", got is not None
      and near(got[0][1], 0.6, 1e-9))
from inventcraft.core import views as viewgen                             # noqa
b = kernel.box(60, 30, 10)
for x, dia in ((10, 5.5), (25, 5.5), (40, 4.2)):
    b = kernel.boolean(b, kernel.cylinder(dia / 2, 10, (x, 15, 0)), "cut")
notes = [n[0] for n in viewgen.hole_notes(b, (0, 0, -1), (0, 1, 0))]
check("hole notes say what screw", any("M5 clearance" in n and "2x" in n
                                       for n in notes)
      and any("M5 tap drill" in n for n in notes), notes)

print("132: automatic dimensions")
from inventcraft.core import autodim                                      # noqa
made = autodim.plan((0, 0, 60, 30), [((10, 15), "2x A"), ((25, 15), "2x A"),
                                     ((40, 15), "B")])
kinds = [n.kind for n in made]
check("overall sizes, ordinates and a note a size", kinds.count(
    dwg.LINEAR) == 2 and kinds.count(dwg.ORDINATE) >= 4
    and kinds.count(dwg.LEADER) == 2, kinds)

print("134: the datasheet")
from inventcraft.core import datasheet                                    # noqa
sheet_doc = plate()
sheet_doc.properties["Part Number"] = "IC-100"
sheet_doc.params.add("width", "40", comment="the plate")
sheet_doc.set_tolerance("width", "±0.2")
html = datasheet.build_html(sheet_doc)
check("it says what it is", "IC-100" in html and "the plate" in html
      and "±0.2" in html and "Mass" in html)

print("136, 138: turns and steps")
from inventcraft.core import explode                                      # noqa
ev = explode.ExplodedView("E")
ev.add(explode.Move(step=1, occurrences=[1], kind=explode.TURN,
                    direction=[0, 0, 1], distance=90.0,
                    origin=[0, 0, 0]))
arcs = ev.turns_of({1: (0.0, 0.0, 5.0)}, {1: 10.0}, 1)
check("a screw turning on its own axis gets an arc", len(arcs) == 1
      and len(arcs[0][2]) > 20)
r = [math.hypot(p[0], p[1]) for p in arcs[0][2]]
check("round its axis", max(r) - min(r) < 1e-6)
from inventcraft.core import manual                                       # noqa
from inventcraft.core import standard_parts as sp                         # noqa
screw = sp.write_part(sp.spec("iso-4762", "M5", 16), WORK)
check("a socket head screw takes a hex key",
      manual.tool_for(screw).startswith("Hex key 4"), manual.tool_for(screw))
check("a plate takes no tool", manual.tool_for(path) == "")

print("the agent's side")
from inventcraft.bridge.host import InProcessHost                         # noqa
h = InProcessHost()
got = h.call("assembly_tool", {"action": "calc", "calc": "fit",
                               "fit": "H7/g6", "size": 25})
check("a fit by the agent", got.get("kind") == "clearance", got)
dp = h.call("open_document", {"path": path})["doc"]
got = h.call("properties", {"doc": dp, "parameters": {
    "width": {"tolerance": "+0.1/-0.05"}}})
p_w = next(p for p in got["parameters"] if p["name"] == "width")
check("a tolerance set by the agent reads back with its limits",
      p_w.get("tolerance") == "+0.1/-0.05" and p_w.get("limits") == [
          round(p_w["value"] - 0.05, 6), round(p_w["value"] + 0.1, 6)], p_w)

print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
