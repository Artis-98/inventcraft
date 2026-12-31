"""A drawing written in inches: every size on it turns, nothing drawn does.

One plate is drawn in millimetres and in inches and every written number is
compared; what stays in millimetres in the file is checked too, as an older
program reads that.
"""
import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import (bom, drawing as dwg, drawunits,  # noqa: E402
                              hlr, manual, sheetrules, templates)
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui import drawing_forms as forms, sheetpaint  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  %r" % (extra,)), flush=True)
    if not cond:
        FAILS.append(name)


def style(standard="ANSI", unit="in"):
    doc = dwg.DrawingDocument()
    doc.standard, doc.size_unit = standard, unit
    doc.sync_units()
    return doc.styles["dimension"]


INCH, PLAIN, MM = style(), style("ISO"), style("ISO", "mm")


def dim(size, kind=dwg.LINEAR, st=INCH, scale=1.0, **kw):
    n = dwg.Annotation(kind=kind, points=[[0, 0], [size * scale, 0]],
                       axis="x" if kind == dwg.LINEAR else "", **kw)
    return n.caption(scale, st)


def same(name, got, want):
    check(name, got == want, (got, want))


print("dimensions")
same("four inches", dim(101.6), "4.000")
same("at another scale", dim(101.6, scale=0.5), "4.000")
same("ANSI has no zero before the point", dim(12.7), ".500")
same("ISO has", dim(12.7, st=PLAIN), "0.500")
same("millimetres are as they were", dim(101.6, st=MM), "101.6")
same("a sixteenth goes up", dim(25.4 / 16), ".063")
same("radius", dim(6.35, dwg.RADIUS), "R.250")
same("diameter, counted", dim(3.175, dwg.DIAMETER, prefix="4x "),
     "4x \u2300.250")
same("a typed prefix is not touched", dim(12.7, prefix="0.5 "), "0.5 .500")
same("symmetric", dim(25.4, tolerance="symmetric", upper=0.1),
     "1.0000 \u00b1.0039")
same("a small tolerance is never nothing",
     dim(25.4, tolerance="symmetric", upper=0.001), "1.00000 \u00b1.00004")
same("deviation", dim(25.4, tolerance="deviation", upper=0.254, lower=0.127),
     "1.0000 +.0100/-.0050")
same("limits", dim(25.4, tolerance="limits", upper=0.254, lower=0.0),
     "1.0100/1.0000")
same("basic", dim(25.4, tolerance="basic"), "[1.000]")
fit = dim(25.4, tolerance="fit", fit="H7")
same("a fit is looked up at its size in millimetres", fit,
     "1.000 H7 (+.0008/0)")
same("decimals of its own", dim(25.4, precision=2), "1.00")
same("millimetres in the brackets",
     dim(101.6, second="mm"), "4.000 [101.600 mm]")
same("inches twice is once", dim(101.6, second="in"), "4.000")
angle = dwg.Annotation(kind=dwg.ANGULAR, points=[[1, 0], [0, 0], [0, 1]])
same("an angle is an angle", angle.caption(1.0, INCH), "90.0\u00b0")

print("what is read off the model")
for mm, inch in (
        ("\u00d88 THRU, M8 clearance", "\u00d8.315 THRU, M8 clearance"),
        ("4x \u00d86.35 DEPTH 12.7", "4x \u00d8.250 DEPTH .500"),
        ("\u00d84.76 THRU", "\u00d8.188 THRU"),
        ("M8x1.25 DEPTH 12 (\u00d86.8 DEPTH 16)",
         "M8x1.25 DEPTH .472 (\u00d8.268 DEPTH .630)"),
        ("1/4-20 UNC THRU (\u00d85.1)", "1/4-20 UNC THRU (\u00d8.201)"),
        ("#10-32 UNF DEPTH 10", "#10-32 UNF DEPTH .394"),
        ("1-8 UNC THRU", "1-8 UNC THRU"),
        ("G1/2 THRU", "G1/2 THRU"),
        ("\u00d85 THRU  CSK \u00d810 X 90\u00b0",
         "\u00d8.197 THRU  CSK \u00d8.394 X 90\u00b0"),
        ("\u00d8 25.4 H7 +0.021/0", "\u00d8 1.000 H7 +.0008/0"),
        ("R5 \u00b10.1", "R.197 \u00b1.0039")):
    same(mm, drawunits.words(mm, INCH), inch)
    same("  and not in millimetres", drawunits.words(mm, MM), mm)

row = sheetrules.BendRow(1, 0, "up", 90.0, 2.54, 101.6, 0.44, 0.0)
table = sheetrules.bend_table_text([row])
turned = drawunits.words(table, INCH)
check("a bend table keeps its columns and angles",
      [len(x) for x in turned.split("\n")] == [len(x) for x in
                                               table.split("\n")]
      and turned.split("\n")[1].split() ==
      ["1", "UP", "90.0\u00b0", ".100", "4.000"], turned)

print("symbols")
for kind, mm, inch in (
        (dwg.FCF, "position|\u23000.254 \u24c2|A|B", "position|\u2300.010 \u24c2|A|B"),
        (dwg.FCF, "flatness|0.1\nabove: 2 SURFACES",
         "flatness|.0039\nabove: 2 SURFACES"),
        (dwg.WELD, "fillet|a5|3x50(100)|all_around",
         "fillet|a.197|3x1.969(3.937)|all_around"),
        (dwg.WELD, "v||||||||angle=60|gap=2", "v||||||||angle=60|gap=.079"),
        (dwg.SURFACE, "Ra 3.2|turned||0.5", "Ra 125|turned||.020"),
        (dwg.SURFACE, "N7", "N7")):
    same(mm, drawunits.symbol(kind, mm, INCH), inch)
    same("  left alone it is stored as it was",
         drawunits.typed(kind, inch, INCH, mm), mm)
same("typed in inches, kept in millimetres",
     drawunits.typed(dwg.FCF, "position|\u2300.010|A", INCH),
     "position|\u23000.254|A")
same("one box changed leaves the others",
     drawunits.typed(dwg.FCF, "flatness|.0039|B", INCH, "flatness|0.1|A"),
     "flatness|0.1|B")
same("and roughness", drawunits.typed(dwg.SURFACE, "63", INCH), "1.6")

print("a whole drawing")
WORK = tempfile.mkdtemp(prefix="ic_inch_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="101.6", b="50.8", c="10"))
hole = PrimitiveFeature(kind="cylinder", operation="cut", a="6.35",
                        b="10", origin=("50.8", "25.4", "0"))
part.add_feature(hole)
part.rebuild()
plate = part.save(os.path.join(WORK, "Plate"))
SHOP = os.path.join(WORK, "Templates")
templates.seed(SHOP)
T = next(templates.Template("ANSI (in)", os.path.join(SHOP, n))
         for n in os.listdir(SHOP) if n.startswith("ANSI (in)"))
made = templates.new_from(T)
check("ANSI (in) starts in inches", made.size_unit == "in"
      and dwg.properties_for(made, made.active())["Drawing.Units"] == "in")
check("the ISO one and none do not", templates.new_from(None).size_unit
      == "mm")

win = MainWindow()
win.show()
win.new_drawing(template=None)
ui, doc = win.drawing_ui, win.drawing
doc.path = os.path.join(WORK, "Sheet" + os.path.splitext(T.path)[1])
if doc.size_unit != "mm":
    drawunits.set_unit(doc, "mm")
toward, up = hlr.ORIENTATIONS["top"]
ui.create_views({"path": plate, "scale": 1.0, "name": "Top"}, toward, up,
                150.0, 150.0, [])
app.processEvents()
sheet = doc.active()
view = sheet.views[0]
x0, y0, x1, y1 = view.projection.box


def add(**kw):
    return doc.add_annotation(sheet, dwg.Annotation(view=view.id, **kw))


wide = add(kind=dwg.LINEAR, axis="x", points=[[x0, y0], [x1, y0]],
           offset=[0, -12])
exact = add(kind=dwg.LINEAR, axis="y", points=[[x1, y0], [x1, y1]],
            offset=[12, 0], precision=1, tolerance="symmetric", upper=0.1)
frame = add(kind=dwg.FCF, points=[[x0, y1]], text="flatness|0.254")
note = add(kind=dwg.LEADER, points=[[0, 0]], offset=[20, 30],
           text="\u00d812.7 THRU")
note.read = note.text
mine = add(kind=dwg.NOTE, points=[[x0, y0 - 30]], text="\u00d812.7 BY HAND")
bend = manual._note(doc, sheet, view, table, 230.0, 200.0, 2.5)
parts = doc.add_parts_list(sheet, dwg.PartsList(
    view=view.id, kind="x", columns=["item", "length", "total_length"],
    rows=[bom.Row(item=1, quantity=2, extra={"Length": "508"})],
    x=20, y=280, corner="top-left"))
holes = ui.add_hole_table(sheet, view, (x0, y0))


def first(d):
    return next(a for a in d.sheets[0].annotations if a.kind == dwg.LINEAR)


def differ(a, b, at=""):
    """Where two saved drawings are not the same."""
    a, b = (json.loads(x) if isinstance(x, str) and not at else x
            for x in (a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return [d for k in sorted(set(a) | set(b))
                for d in differ(a.get(k), b.get(k), at + "/" + str(k))]
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for n, (x, y) in enumerate(zip(a, b))
                for d in differ(x, y, at + "/" + str(n))]
    return [] if a == b else [(at, a, b)]


def kept(d):
    return json.dumps(d.to_dict(), sort_keys=True, default=str)


def on_sheet():
    """Every word the sheet is painted with."""
    from PySide6 import QtGui
    said = []
    real = sheetpaint._text

    def spy(painter, layout, text, *a, **kw):
        said.append(str(text))
        return real(painter, layout, text, *a, **kw)
    image = QtGui.QImage(1200, 850, QtGui.QImage.Format_ARGB32)
    painter = QtGui.QPainter(image)
    sheetpaint._text = spy
    try:
        sheetpaint.paint(painter, doc, sheet,
                         sheetpaint.fit(*sheet.extent(), 1200, 850))
    finally:
        sheetpaint._text = real
        painter.end()
    return said


check("the units button can be pressed", win.status_units.isEnabled())
win.change_units("cm")
check("not for centimetres", doc.size_unit == "mm"
      and not win._unit_actions["cm"].isEnabled())
before = kept(doc)
old = on_sheet()
win.change_units("in")
new = on_sheet()
check("the button says in", win.status_units.text() == "in",
      win.status_units.text())
check("as many words as before", len(old) == len(new), (len(old), len(new)))
pairs = [(a, b) for a, b in zip(old, new) if a != b]
print("   ", pairs)
for a, b in (("101.6", "4.000"), ("50.8 \u00b10.1", "2.000 \u00b10.004"),
             ("\u00d812.7 THRU", "\u00d80.500 THRU"), ("508 mm", "20.000 in"),
             ("1016 mm", "40.000 in")):
    check("%s reads %s" % (a, b), any(
        p == a and q.replace(" .", " 0.").replace("\u00d8.", "\u00d80.")
        .replace("\u00b1.", "\u00b10.") == b for p, q in pairs), pairs)
check("the frame", any(q in ("0.010", ".010") for _p, q in pairs), pairs)
check("what was typed stands, and is counted", mine.text in new
      and drawunits.own_words(doc) == 1
      and "1" in win.status_message.text(), win.status_message.text())
sized = re.compile(r"(?<![\dA-Za-z.])(101\.6|50\.8|12\.7|508|2\.54)(?!\d)")
check("nothing else is left in millimetres",
      [w for w in new if sized.search(w)] == [mine.text],
      [w for w in new if sized.search(w)])
check("the hole table turned", holes.cells()[1][3].startswith(
    ("\u00d8.500", "\u00d80.500")) and holes.cells()[1][1]
    in ("2.000", "0.000", ".000"), holes.cells())
check("the title block says in",
      dwg.properties_for(doc, sheet)["Drawing.Units"] == "in")

print("the file, and an older program")
raw = doc.to_dict()
check("the texts in it are millimetres", raw["units"] == "mm"
      and note.text == "\u00d812.7 THRU" and frame.text == "flatness|0.254"
      and holes.rows[0].extra["DESCRIPTION"].startswith("\u00d812.7"))
path = doc.save(os.path.join(WORK, "Sheet"))
back = dwg.DrawingDocument.load(path)
check("opened again it is in inches", back.size_unit == "in"
      and first(back).caption(
          1.0, back.styles["dimension"]) == "4.000"
      and back.sheets[0].parts_lists[0].cells()[1][1] == "20.000 in")
raw.pop("size_unit")
elder = dwg.DrawingDocument()
elder.load_dict(raw)
check("without the entry it is millimetres, and says so",
      first(elder).caption(1.0, elder.styles["dimension"])
      == "101.6" and dwg.properties_for(elder, elder.sheets[0])
      ["Drawing.Units"] == "mm")


print("typed on the sheet")
box = forms.DimensionDialog(win, doc, sheet, exact)
check("a tolerance is shown in inches", abs(box.upper.value() - 0.00394)
      < 1e-9 and box.upper.suffix() == " in", box.upper.value())
box.apply()
check("left alone it is what it was", exact.upper == 0.1, exact.upper)
box.upper.setValue(0.01)
box.apply()
check("typed it is kept in millimetres", abs(exact.upper - 0.254) < 1e-9,
      exact.upper)
exact.upper = 0.1
box = forms.SymbolDialog(win, dwg.FCF, "A", frame, doc.styles["dimension"])
check("a frame unchanged is what it was",
      box.values()["text"] == "flatness|0.254", box.values())

print("and back")
win.undo()
check("one Undo", win.drawing.size_unit == "mm"
      and win.status_units.text() == "mm", (win.drawing.size_unit,
                                            win.status_units.text()))
check("puts every bit back", not differ(kept(win.drawing), before),
      differ(kept(win.drawing), before))
doc, sheet = win.drawing, win.drawing.active()
win.change_units("in")
win.change_units("mm")
check("and so does the button", not differ(kept(doc), before),
      differ(kept(doc), before))

print("%d failure(s)" % len(FAILS), flush=True)
sys.stdout.flush()
os._exit(1 if FAILS else 0)
