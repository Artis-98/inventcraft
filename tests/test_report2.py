"""Five faults from making laser cut gauges out of a STEP file: patterns that
came out mirrored, letters drawn from overlapping pieces, bodies the STEP
reader made up names for, and STEP files over the bridge and at start."""
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_report2_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")

from OCP.BRepCheck import BRepCheck_Analyzer  # noqa: E402
from OCP.TopAbs import TopAbs_SOLID  # noqa: E402

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import fileio, geometry, kernel, stepimport  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:300]) if not cond else ""))
    if not cond:
        FAILS.append(name)


ws = Workspace()


def built(*steps):
    doc = ops.new_document(ws)["doc"]
    ops.OPS["build"](ws, doc=doc, ops=list(steps))
    return doc


F = [[10, 10], [14, 10], [14, 22], [22, 22], [22, 26], [14, 26], [14, 34],
     [26, 34], [26, 38], [10, 38]]


def lines(points):
    return [{"line": [a, b]} for a, b in zip(points, points[1:] + points[:1])]


def reads(path):
    """"right" or "mirrored": the F in a flat pattern, by its sides."""
    text = [t.strip() for t in open(path, errors="ignore")]
    rows, now = [], None
    for code, value in zip(text[::2], text[1::2]):
        if code == "0":
            now = {"0": value}
            rows.append(now)
        elif now is not None:
            now.setdefault(code, value)
    left = [tuple(float(e[k]) for k in ("10", "20", "11", "21"))
            for e in rows if e["0"] == "LINE" and "11" in e]
    while left:
        one = left.pop()
        chain, on = [one[:2], one[2:]], True
        while on:
            on = False
            for i, m in enumerate(left):
                for a, b in ((m[:2], m[2:]), (m[2:], m[:2])):
                    if not on and math.dist(a, chain[-1]) < 1e-3:
                        chain.append(b)
                        left.pop(i)
                        on = True
                if on:
                    break
        if len(chain) == 11:
            break
    else:
        return "no F"

    def sides(p):
        return [round(math.dist(p[i], p[(i + 1) % 10]), 1) for i in range(10)]
    p = chain[:-1]
    if sum(p[i][0] * p[(i + 1) % 10][1] - p[(i + 1) % 10][0] * p[i][1]
           for i in range(10)) < 0:
        p = p[::-1]
    want, got = sides(F), sides(p)
    turns = [want[i:] + want[:i] for i in range(10)]
    return "right" if got in turns else \
        "mirrored" if got[::-1] in turns else "?"


print("a flat pattern reads as its sketch does")
beside = {"alone": [], "a hole": [{"circle": {"center": [100, 150],
                                              "d": 20}}],
          "twelve holes": [{"circle": {"center": [60 + 20 * i, 150],
                                       "d": 7.3}} for i in range(12)]}
for plane in ("XY", "XZ", "YZ"):
    for name, more in beside.items():
        for back in (False, True):
            if plane != "XY" and more:
                continue
            doc = built(
                {"op": "parameter", "name": "Thickness", "value": 3},
                {"op": "parameter", "name": "BendRadius", "value": 3},
                {"op": "sketch", "id": "o", "plane": plane,
                 "entities": lines([[0, 0], [300, 0], [300, 200],
                                    [0, 200]])},
                {"op": "sheet_face", "id": "f", "sketch": "$o",
                 "reversed": back},
                {"op": "sketch", "id": "c", "plane": plane,
                 "entities": lines(F) + more},
                {"op": "extrude", "sketch": "$c", "distance": "Thickness",
                 "operation": "cut", "reversed": back})
            path = os.path.join(WORK, "f.dxf")
            ops.OPS["flat_pattern"](ws, doc=doc, path=path, overwrite=True)
            got = reads(path)
            check("%s, %s, %s" % (plane, name, "down" if back else "up"),
                  got == "right", got)

print("letters from pieces")
fonts = [("Arial", False), ("Stencil", False), ("Bahnschrift", True)]
for font, pieces in fonts:
    if kernel._resolve_font_path(font, False, False) is None:
        print("  no %s here" % font)
        continue
    for text in ("9", "R", "90", "R100", "0", "&"):
        raw = kernel._text_raw(text, font, 100, False, False)
        made = kernel._text_outline(text, font, 100, False, False)
        a, b = (sum(kernel.face_area(f) for f in kernel.faces(s))
                for s in (raw, made))
        fine = all(BRepCheck_Analyzer(f).IsValid()
                   for f in kernel.faces(made))
        if not pieces:
            check("%s %s as it was" % (font, text), fine
                  and abs(a - b) < 1e-9 * a, (a, b))
            continue
        doc = built({"op": "sketch", "id": "o", "plane": "XY", "entities": [
            {"text": {"text": text, "at": [0, 0], "size": 100,
                      "font": font}}]},
            {"op": "extrude", "sketch": "$o", "distance": 3})
        shape = ws.get(doc).document.shape
        solids = len(kernel.explore(shape, TopAbs_SOLID))
        check("%s %s: a solid to a letter" % (font, text), fine
              and solids == len(text)
              and BRepCheck_Analyzer(shape).IsValid()
              and abs(kernel.volume(shape) - 3 * b) < 1e-6 * b,
              (fine, solids, a, b))

# two squares overlapping, and a bow: what the font's fill makes of them
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge,  # noqa: E402
                                BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakeWire)
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # noqa: E402


def patch(points):
    wire = BRepBuilderAPI_MakeWire()
    for a, b in zip(points, points[1:] + points[:1]):
        wire.Add(BRepBuilderAPI_MakeEdge(gp_Pnt(*a, 0),
                                         gp_Pnt(*b, 0)).Edge())
    return BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)),
                                   wire.Wire(), True).Face()


def cleaned(*some):
    made = kernel.faces(kernel._clean_letters(kernel.compound(some)))
    return len(made), sum(kernel.face_area(f) for f in made)


n, area = cleaned(patch([(0, 0), (10, 0), (10, 10), (0, 10)]),
                  patch([(5, 5), (15, 5), (15, 15), (5, 15)]))
check("overlapping pieces become one", n == 1 and abs(area - 175) < 1e-6,
      (n, area))
n, area = cleaned(patch([(0, 0), (10, 10), (10, 0), (0, 10)]))
check("a crossed outline is two", n == 2 and abs(area - 50) < 1e-6,
      (n, area))

print("a STEP product with stray edges in it")
from OCP.gp import gp_Trsf, gp_Vec  # noqa: E402
from OCP.Quantity import (Quantity_Color,  # noqa: E402
                          Quantity_TypeOfColor)
from OCP.STEPCAFControl import STEPCAFControl_Writer  # noqa: E402
from OCP.STEPControl import STEPControl_StepModelType  # noqa: E402
from OCP.TCollection import TCollection_ExtendedString  # noqa: E402
from OCP.TDataStd import TDataStd_Name  # noqa: E402
from OCP.TDocStd import TDocStd_Document  # noqa: E402
from OCP.TopLoc import TopLoc_Location  # noqa: E402
from OCP.XCAFDoc import (XCAFDoc_ColorType,  # noqa: E402
                         XCAFDoc_DocumentTool)


def place(x=0.0):
    t = gp_Trsf()
    t.SetTranslation(gp_Vec(x, 0, 0))
    return TopLoc_Location(t)


tdoc = TDocStd_Document(TCollection_ExtendedString("XmlOcaf"))
shapes = XCAFDoc_DocumentTool.ShapeTool_s(tdoc.Main())
paints = XCAFDoc_DocumentTool.ColorTool_s(tdoc.Main())


def named(label, text):
    TDataStd_Name.Set_s(label, TCollection_ExtendedString(text))
    return label


def edges(x):
    return kernel.compound([BRepBuilderAPI_MakeEdge(
        gp_Pnt(x, 0, 0), gp_Pnt(x, 9 + i, 5)).Edge() for i in range(3)])


def group(name, *members):
    out = named(shapes.NewShape(), name)
    for label, x in members:
        shapes.AddComponent(out, label, place(x))
    return out


block = named(shapes.AddShape(geometry.box(40, 30, 10).shape, False),
              "SOLID")
paints.SetColor(block, Quantity_Color(
    1, 0, 0, Quantity_TypeOfColor.Quantity_TOC_sRGB),
    XCAFDoc_ColorType.XCAFDoc_ColorSurf)
stray = named(shapes.AddShape(edges(0), False), "COMPOUND")
pin = named(shapes.AddShape(geometry.cylinder(4, 40).shape, False), "Pin")
cube = named(shapes.AddShape(geometry.box(7, 7, 7).shape, False), "SOLID")
rod = named(shapes.AddShape(geometry.cylinder(2, 9).shape, False), "SOLID")
frame = group("Frame", (block, 25), (stray, 0))
holder = group("Holder", (pin, 0))
pair = group("Pair", (cube, 0), (rod, 20), (stray, 0))
group("Machine", (frame, 100), (frame, 300), (holder, 0), (pair, 500))
shapes.UpdateAssemblies()
step = os.path.join(WORK, "Machine.stp")
writer = STEPCAFControl_Writer()
writer.Transfer(tdoc, STEPControl_StepModelType.STEPControl_AsIs)
writer.Write(step)

root, = stepimport.read(step)
kids = {c.name: c for c, _w, _l in root.children}
check("one body and some edges is a part of its own name",
      not kids["Frame"].is_assembly and kids["Frame"].colour == "#ff0000",
      (list(kids), kids["Frame"].children))
check("a part somebody named stays in its assembly",
      kids["Holder"].is_assembly
      and kids["Holder"].children[0][0].name == "Pin")
check("two bodies are called after the product", [
    c.name for c, _w, _l in kids["Pair"].children]
    == ["Pair Body 1", "Pair Body 2"],
    [c.name for c, _w, _l in kids["Pair"].children])
left = stepimport.LEFT_OUT.get(os.path.abspath(step), [])
check("what was left out is said", len(left) == 1 and "Frame" in left[0]
      and "Pair" in left[0], left)

print("STEP files over the bridge")
got = ops.open_document(ws, step)
asm = ws.get(got["doc"]).document
check("several parts open as an assembly", got["type"] == "assembly"
      and os.path.isdir(got["folder"]) and got["left_out"] == left, got)
flat = fileio.read_step(step)
(va, ca), (vf, cf) = (kernel.volume_and_centre(s) for s in (asm.shape, flat))
check("everything where it was", abs(va - vf) < 1e-6 * vf
      and math.dist(ca, cf) < 1e-6, (va, vf, ca, cf))
again = ops.open_document(ws, step)
check("a second time goes beside, not over", again["folder"]
      != got["folder"] and os.path.isdir(got["folder"]), again)
one = os.path.join(WORK, "disc.step")
fileio.write_step(geometry.cylinder(10, 3).shape, one)
got = ops.open_document(ws, one)
check("one body opens as a part", got["type"] == "part" and abs(
    kernel.volume(ws.get(got["doc"]).document.shape)
    - 300 * math.pi) < 0.01, got)
bad = os.path.join(WORK, "bad.step")
open(bad, "w").write("not a STEP file")
try:
    ops.open_document(ws, bad)
    said = ""
except BridgeError as exc:
    said = exc.kind
check("a broken one is said to be", said == "IMPORT_FAILED", said)

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
