"""Datums and tolerance frames on the part, and STEP AP242 carrying them
with the sizes and the material, out and back in (#478).

The numbers are read in the written file itself as well as after a round
trip: a writer and a reader wrong the same way would agree.  OpenCASCADE's
are, twice: H7 goes out as grade 9, and a lower limit loses its sign.
"""
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.core import (annotations as notes, fileio, kernel,  # noqa: E402
                              materials, stepgdt, stepimport)
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import CUT, PrimitiveFeature  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_stepgdt_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def plate(size=("80", "50", "10")):
    d = Document()
    b = PrimitiveFeature()
    b.kind = "box"
    b.a, b.b, b.c = size
    d.add_feature(b)
    for x in ("20", "60"):
        h = PrimitiveFeature()
        h.kind, h.a, h.b = "cylinder", "4", "20"
        h.origin = [x, "25", "-5"]
        h.operation = CUT
        d.add_feature(h)
    d.rebuild()
    return d


def places(shape):
    faces, at = kernel.faces(shape), kernel.shape_centre
    bores = sorted((f for f in faces if notes.kind_for([f])
                    == notes.DIAMETER), key=lambda f: at(f)[0])
    flat = [f for f in faces if not any(f.IsSame(b) for b in bores)]
    return dict(bottom=min(flat, key=lambda f: at(f)[2]),
                top=max(flat, key=lambda f: at(f)[2]),
                left=min(flat, key=lambda f: at(f)[0]),
                front=min(flat, key=lambda f: at(f)[1]), bores=bores)


def add(d, kind, picks, **more):
    refs, kinds = notes.capture(d.shape, picks)
    a = notes.ModelAnnotation(kind=kind, refs=refs, ref_kinds=kinds, **more)
    a.id = d.new_id()
    notes.evaluate(a, d.shape, d)
    a.offset = notes.default_offset(a, d.shape)
    d.annotations.append(a)
    return a


def shown(d):
    notes.evaluate_all(d)
    return sorted(a.display for a in d.annotations if not a.lost)


print("frames and datums on a part")
part = plate()
P = places(part.shape)
check("the first letter is A", notes.next_letter(part) == "A")
add(part, notes.DATUM, [P["bottom"]], text="A")
add(part, notes.DATUM, [P["left"]], text="B")
check("then C", notes.next_letter(part) == "C")
frame = notes.frame_text
position = add(part, notes.FRAME, [P["bores"][0]],
               text=frame("position", "Ø0.2(M)", ["A", "B", "C(M)"]))
check("a frame names a datum that is not there", any(
    "datum C" in line for line in notes.check_frames(part)),
    notes.check_frames(part))
add(part, notes.DATUM, [P["front"]], text="C")
check("and is content once it is", notes.check_frames(part) == [],
      notes.check_frames(part))
for wrong in (("roundness", "0.1"), ("flatness", ""), ("flatness", "0")):
    try:
        frame(*wrong)
        check("%s %r is refused" % wrong, False)
    except ValueError:
        check("%s %r is refused" % wrong, True)
spot = position.points[0]
check("its leader ends on the bore", abs(
    ((spot[0] - 20) ** 2 + (spot[1] - 25) ** 2) ** 0.5 - 4) < 1e-6, spot)
add(part, notes.FRAME, [P["top"]], text=frame("flatness", "0.05"))
add(part, notes.FRAME, [P["top"]], text=frame("parallelism", "0.1", ["A"]))
add(part, notes.FRAME, [P["left"]],
    text=frame("perpendicularity", "0.1", ["A"]))
add(part, notes.FRAME, [P["front"]],
    text=frame("perpendicularity", "0.1", ["B-A"]))
add(part, notes.LINEAR, [P["bottom"], P["top"]], tolerance="+0.2/-0.1")
add(part, notes.DIAMETER, [P["bores"][0]], tolerance="H7")
add(part, notes.DIAMETER, [P["bores"][1]], tolerance="+0.3/+0.1")
long_edge = max(kernel.edges(part.shape), key=kernel.edge_length)
add(part, notes.LINEAR, [long_edge], tolerance="-0.1/-0.4")
part.material = "Aluminium 6061"
saved = part.save(os.path.join(WORK, "Plate.icpart"))
again = Document.load(saved)
again.rebuild()
check("saved with the part", shown(again) == shown(part), shown(again))

print("written to STEP")
step = os.path.join(WORK, "Plate.step")
report = fileio.write_step_document(part, step)
check("all of it went", (report.sizes, report.datums, report.frames,
                         report.left_out) == (4, 3, 5, []), report)
text = open(step, encoding="latin-1").read()
check("as AP242", "AP242" in text.split("ENDSEC")[0])
check("H7 is grade 7 in the file", "LIMITS_AND_FITS('H','hole','7'" in text)
said = stepgdt.said_in(step)
check("the limits in the file have their signs",
      sorted((s.nominal, s.upper, s.lower) for s in said if s.fit == "")
      == [(8.0, 0.3, 0.1), (10.0, 0.2, -0.1), (80.0, -0.1, -0.4)], said)
check("three datums, however many frames use them",
      len(re.findall(r"= DATUM\(", text)) == 3)
check("the density in grams and centimetres to the third",
      re.search(r"DERIVED_UNIT_ELEMENT\(#\d+,1\.\)", text)
      and re.search(r"DERIVED_UNIT_ELEMENT\(#\d+,-3\.\)", text))

print("and back")


def imported(path, folder):
    stepimport.import_assembly(path, os.path.join(WORK, folder))
    where = os.path.join(WORK, folder, "Parts")
    out = {}
    for name in sorted(os.listdir(where)):
        if name.endswith(".icpart"):
            d = Document.load(os.path.join(where, name))
            d.rebuild()
            out[os.path.splitext(name)[0]] = d
    return out


back = list(imported(step, "in").values())[0]
check("everything as it was", shown(back) == shown(part), shown(back))
check("made of what it was", back.material == "Aluminium 6061",
      back.material)
check("on the same faces", all(
    min(max(abs(a - b) for a, b in zip(x.anchor, n.anchor))
        for x in part.annotations if x.display == n.display) < 1e-5
    for n in back.annotations if n.kind in notes.GEOMETRIC), [(n.display, n.anchor) for n in
                                 back.annotations + part.annotations])
apart = [[a.anchor[i] + a.offset[i] for i in range(3)]
         for a in back.annotations if a.display in ("⏥ 0.05", "∥ 0.1 A")]
check("two frames on one face do not hide each other", len(apart) == 2
      and sum((p - q) ** 2 for p, q in zip(*apart)) > 1.0, apart)
fresh = Document()
from inventcraft.core.features import ImportFeature  # noqa: E402
feature = ImportFeature()
feature.path, feature.operation = step, "new"
fresh.add_feature(feature)
fresh.rebuild()
took = stepgdt.adopt(fresh, step)
check("opened as a part it has them too", shown(fresh) == shown(part)
      and took.carried == 12, (shown(fresh), took))

print("other programs' files")
inch = os.path.join(WORK, "other.step")
open(inch, "w", encoding="latin-1").write(
    text.replace("'Aluminium 6061'", "'Unobtainium'")
    .replace("SI_UNIT($,.GRAM.)", "SI_UNIT(.KILO.,.GRAM.)")
    .replace("SI_UNIT(.CENTI.,.METRE.)", "SI_UNIT($,.METRE.)")
    .replace("POSITIVE_RATIO_MEASURE(2.7)", "POSITIVE_RATIO_MEASURE(2700.)"))
other = list(imported(inch, "other").values())[0]
check("a material we do not know keeps its name and its weight",
      other.properties.get("Material") == "Unobtainium"
      and abs(other.density - 2.7) < 1e-6,
      (other.properties, other.density))
pairs = stepgdt._paired([25.4, 50.8], [
    stepgdt.Said(1.0, 0.01, -0.01), stepgdt.Said(1.5, 0.1, -0.1),
    stepgdt.Said(2.0, 0.02, 0.0)])
check("inches are matched, and one the reader left out is passed by",
      [p[0].nominal for p in pairs] == [1.0, 2.0]
      and pairs[0][1] == 25.4, pairs)

print("nothing to say, nothing changed")
bare = plate()
plain = os.path.join(WORK, "plain.step")
quiet = fileio.write_step_document(bare, plain)
head = open(plain, encoding="latin-1").read()
check("a part without any is AP214 as before",
      "AUTOMOTIVE_DESIGN" in head.split("ENDSEC")[0]
      and quiet.line() == "", quiet)
check("and the file is not read a second time",
      not stepgdt.in_file(plain) and stepgdt.in_file(step))
asked = os.path.join(WORK, "asked.step")
fileio.write_step_document(part, asked, None, "AP214")
check("AP214 when asked for, without them",
      not stepgdt.in_file(asked))
fileio.write_step_document(bare, asked, None, "AP242")
check("AP242 when asked for", "AP242" in open(
    asked, encoding="latin-1").read().split("ENDSEC")[0])
lost = plate()
gone = add(lost, notes.FRAME, [places(lost.shape)["bores"][1]],
           text=frame("circularity", "0.1"))
gone.refs = [dict(r) for r in gone.refs]
lost.features[2].suppressed = True
lost.rebuild()
what = fileio.write_step_document(lost, asked)
check("one whose bore is gone is said, not written", what.frames == 0
      and len(what.left_out) == 1, what)

print("an assembly's parts carry theirs")
other_part = plate(("40", "30", "6"))
other_part.save(os.path.join(WORK, "Bare.icpart"))
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Both.icasm")
for path, x in ((saved, 0), (saved, 200), (os.path.join(
        WORK, "Bare.icpart"), 400)):
    asm.place(path).placement.position = [x, 0, 0]
asm.save(asm.path)
asm = AssemblyDocument.load(asm.path)
asm.rebuild()
both = os.path.join(WORK, "Both.step")
report = fileio.write_step_document(asm, both)
check("once, for the part placed twice",
      (report.sizes, report.datums, report.frames) == (4, 3, 5), report)
parts = imported(both, "asm")
check("and only on that part", sorted(
    len(d.annotations) for d in parts.values()) == [0, 12],
    {k: len(d.annotations) for k, d in parts.items()})
check("as they were", any(shown(d) == shown(part) for d in parts.values()))
check("each made of its own material", sorted(
    d.material for d in parts.values()) == ["Aluminium 6061", "Generic"],
    [d.material for d in parts.values()])

print("moved into a coordinate system")
from inventcraft.core.sketch import SketchPlane  # noqa: E402
moved = os.path.join(WORK, "moved.step")
report = fileio.write_step_document(part, moved, SketchPlane(
    (80, 0, 0), (1, 0, 0), (0, 1, 0), "UCS"))
turned = list(imported(moved, "moved").values())[0]
check("they go with it", report.carried == 12
      and shown(turned) == shown(part), (report, shown(turned)))

print("over MCP")
from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
ws = Workspace()
O = ops.OPS
bare.annotations[:] = []
handle = O["open_document"](ws, path=bare.save(
    os.path.join(WORK, "Agent.icpart")))["doc"]
note = O["model_annotation"]


def face(where):
    return O["find_geometry"](ws, doc=handle, what="face",
                              where=where)["items"][0]["ref"]


low, bore = face({"normal": [0, 0, -1]}), face({"hole": True})
got = note(ws, action="add", doc=handle, refs=[bore], datums=["A"],
           characteristic="position", tolerance="Ø0.2(M)")
check("a frame, and that its datum is missing",
      got["annotations"][0]["datums"] == ["A"]
      and any("datum A" in p for p in got.get("problems", [])), got)
got = note(ws, action="add", doc=handle, refs=[low], datum="a")
check("the datum put there", "problems" not in got
      and got["annotations"][1]["text"] == "A", got)
got = note(ws, action="edit", doc=handle, tolerance="Ø0.3",
           annotation=got["annotations"][0]["id"])
check("a frame's tolerance changed", got["annotations"][0]["text"]
      == "⌖ Ø0.3 A", got["annotations"][0])
try:
    note(ws, action="add", doc=handle, refs=[bore],
         characteristic="roundish", tolerance="0.1")
    check("no such characteristic", False)
except BridgeError as exc:
    check("no such characteristic", "flatness" in str(exc), str(exc))
got = O["export"](ws, path=os.path.join(WORK, "agent.step"), doc=handle)
check("the export says what went along", got["annotations"]["frames"] == 1
      and got["annotations"]["datums"] == 1, got)

print("on a drawing")
from inventcraft.core import drawing as dwg, retrieve  # noqa: E402
found = retrieve.candidates(part, part.shape, (0, 0, 1), (0, 1, 0),
                            (0, 0), 1.0)
kinds = [(b.kind, b.text) for _a, b in found if b.kind in (
    dwg.FCF, dwg.DATUM_ID)]
check("from above: the bore's frame, and the sides seen edge on",
      (dwg.DATUM_ID, "B") in kinds and (dwg.DATUM_ID, "C") in kinds
      and (dwg.DATUM_ID, "A") not in kinds
      and (dwg.FCF, position.text) in kinds
      and (dwg.FCF, "flatness|0.05") not in kinds, kinds)

print("in the window")
from inventcraft.ui.annotate3d import card  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=8):
    for _ in range(n):
        app.processEvents()


def click(shape):
    held = [shape]
    win.viewport.selected_shapes = lambda: [held.pop()] if held else []
    win._on_viewport_selection()
    del win.viewport.selected_shapes
    pump(2)


pump()
Document.save(bare, os.path.join(WORK, "Window.icpart"))
win.open_path(os.path.join(WORK, "Window.icpart"))
pump()
doc = win.document
Q = places(doc.shape)
offered = []
answers = iter(["A", "", None])


def ask(kind, text):
    offered.append((kind, text))
    return next(answers) or ""


tool = win.model_annotate
real_ask, tool.ask = tool.ask, ask
tool.start("datum")
click(Q["bottom"])
check("a datum on the face clicked", len(doc.annotations) == 1
      and doc.annotations[0].display == "A" and offered[0][1] == "A",
      offered)
click(Q["left"])
check("the next is offered B, and cancelling makes none",
      offered[-1][1] == "B" and len(doc.annotations) == 1, offered)
tool.start("frame")
click(Q["bores"][0])
check("a bore is offered its position to the datums there",
      offered[-1][1] == "position|Ø0.1|A", offered[-1])
answers = iter(["position|Ø0.2|A", "flatness|0.05", "position|Ø0.3|A"])
click(Q["bores"][0])
click(Q["top"])
check("two frames", [a.display for a in doc.annotations[1:]]
      == ["⌖ Ø0.2 A", "⏥ 0.05"], [a.display for a in doc.annotations])
tool.action("text", doc.annotations[1].id)
check("one edited", doc.annotations[1].text == "position|Ø0.3|A")
win.undo()
pump()
check("and undone", win.document.annotations[1].text == "position|Ø0.2|A",
      win.document.annotations[1].text)
tool.ask = real_ask
from inventcraft.ui.drawing_tools import SymbolDialog  # noqa: E402
seen = {}


def run(dialog):
    seen["rows"] = [dialog._form.isRowVisible(w)
                    for w in (dialog.turn, dialog.flip, dialog.grow)
                    if dialog._form.indexOf(w) >= 0]
    seen["words"] = dialog.values()["text"]
    return QtWidgets.QDialog.Accepted


kept, SymbolDialog.exec = SymbolDialog.exec, run
said = tool.ask(notes.FRAME, "position|Ø0.2Ⓜ|A|B")
SymbolDialog.exec = kept
check("the drawing's own window asks, without the sheet's rows",
      said == "position|Ø0.2Ⓜ|A|B" and not any(seen["rows"]),
      (said, seen))
data, size = card(["⌖", "Ø0.2Ⓜ", "A"], "#000000", "#ffffff")
check("a frame's boxes are a picture of its own size",
      data[:4] == b"\x89PNG" and size[0] > size[1] * 3, size)
drawn = []
real = win.viewport.draw_card
win.viewport.draw_card = lambda *a, **k: drawn.append(real(*a, **k)) \
    or drawn[-1]
win._draw_visible_sketches()
win.viewport.draw_card = real
check("all three drawn on the model", len(drawn) == 3
      and all(d is not None for d in drawn), drawn)
shots = os.environ.get("IC_SHOT")
if shots:
    os.makedirs(shots, exist_ok=True)
    from inventcraft.ui.main_window import TAB_MODEL_ANNOTATE
    win.ribbon.show_tab(TAB_MODEL_ANNOTATE)
    win.document.annotations[:] = back.annotations
    win.viewport.set_view("iso")
    win.viewport.fit_all()
    win._draw_visible_sketches()
    win._refresh_trees()
    pump(60)
    win.grab().save(os.path.join(shots, "window.png"))
    pump(20)
    win.viewport.grab_image(os.path.join(shots, "gdt3d.png"))

print("ALL PASSED" if not FAILS else "FAILED: %d" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
