"""Tolerance frames of several rows with words over and under them, all a
weld symbol can say, a surface's two limits, and symbols kept by name."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtGui, QtWidgets  # noqa: E402

from inventcraft.core import drawing as dwg  # noqa: E402
from inventcraft.ui import drawing_forms, sheetpaint  # noqa: E402

FAILS = []
SHOTS = os.environ.get("IC_SHOT")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("what is stored")
old = "position|Ø0.1|A|B"
check("a frame from before reads as it did", dwg.fcf_cells(old)
      == ["⌖", "Ø0.1", "A", "B"] and dwg.fcf_text([old.split("|")]) == old)
text = dwg.fcf_text([["position", "Ø0.5", "A", "B"], ["position", "Ø0.1",
                                                      "A"],
                     ["perpendicularity", "0.05", "A"]],
                    "4x ⌀8", "Between A and B", True)
said = dwg.fcf_sheet(text)
check("rows, words and all round come back", len(said["rows"]) == 3
      and said["above"] == "4x ⌀8" and said["below"] == "Between A and B"
      and said["around"], said)
for weld in ("fillet|a4||", "fillet|a5|100|all_around,field",
             "v_butt|z6|50|both|fillet|a3|40"):
    kind, size, length, flags = dwg.weld_parts(weld)
    check("a weld from before reads as it did: " + weld,
          dwg.weld_more(weld) == {}, dwg.weld_more(weld))
more = {"contour": "flat", "angle": "60°", "tail": "135"}
weld = dwg.weld_text("v_butt", "6", "100", ["all_around"], None, more)
check("the rest of a weld comes back", dwg.weld_more(weld) == more
      and dwg.weld_parts(weld)[:3] == ("v_butt", "6", "100")
      and dwg.weld_other(weld) == ("v_butt", "6", "100"), weld)
for args in (("Ra 3.2",), ("Ra 3.2", "ground", "=", "0.5", "0.8")):
    check("a surface from before is stored as it was: %s" % (args,),
          dwg.surface_text(*args) == "|".join(args))
check("two limits and all round", dwg.surface_more(dwg.surface_text(
    "Ra 0.8", second="Ra 3.2", around=True)) == ("Ra 3.2", True))
for kind, _label in dwg.WELDS:
    pts = [p for line in dwg.weld_strokes(kind) for p in line]
    if min(p[1] for p in pts) < -0.45 or max(p[1] for p in pts) > 1.001 \
            or max(abs(p[0]) for p in pts) > 0.65:
        check("the mark of %s keeps to its square" % kind, False, pts)
check("every weld has a mark of its own", len({
    str(dwg.weld_strokes(k)) for k, _l in dwg.WELDS}) == len(dwg.WELDS))

print("the frame's window")
box = drawing_forms.SymbolDialog(None, dwg.FCF)
box._put_back({"text": text})
check("opened on it, it has its rows", len(box.rows) == 3
      and box.values()["text"] == text, box.values()["text"])
box._drop_row(box.rows[1])
box.above.clear()
box.all_round.setChecked(False)
check("a row taken out", dwg.fcf_sheet(box.values()["text"])["rows"]
      == [["position", "Ø0.5", "A", "B"], ["perpendicularity", "0.05",
                                           "A"]], box.values()["text"])
box.more_rows.click()
check("a new one starts as the last", box.rows[-1].cells()
      == ["perpendicularity", "0.05", "A"])
for _ in range(9):
    box.more_rows.click()
check("no more than fit", len(box.rows) == box.MOST_ROWS
      and not box.more_rows.isEnabled())

print("kept by name")
for name in list(box.saved.all()):
    box.saved.drop(name)
box._put_back({"text": text, "scale": 1.5})
box.saved.keep("Bolt holes")
fresh = drawing_forms.SymbolDialog(None, dwg.FCF)
check("another window has it", "Bolt holes" in fresh.saved.all())
fresh.saved.use("Bolt holes")
check("and puts it back whole", fresh.values()["text"] == text
      and fresh.values()["scale"] == 1.5, fresh.values())
check("a weld's window has its own", "Bolt holes" not in
      drawing_forms.SymbolDialog(None, dwg.WELD).saved.all())
fresh.saved.drop("Bolt holes")
check("and it can be forgotten", not box.saved.all())

print("the weld's window")
w = drawing_forms.SymbolDialog(None, dwg.WELD)
for stored in (weld, "u_butt|8|50|other||||contour=convex|gap=2|tail=ISO",
               "fillet|a4|3x50|both,stagger|bevel|5|3x50|contour=concave|"
               "contour2=flat|angle2=45°"):
    w._put_back({"text": stored})
    back = w.values()["text"]
    check("in and out: " + stored, dwg.weld_parts(back)
          == dwg.weld_parts(stored) and dwg.weld_more(back)
          == dwg.weld_more(stored) and (
              "both" not in stored or dwg.weld_other(back)
              == dwg.weld_other(stored)), back)
w._put_back({"text": "fillet|a4||"})
check("a plain one is stored as it always was",
      w.values()["text"] == "fillet|a4||", w.values()["text"])
s = drawing_forms.SymbolDialog(None, dwg.SURFACE)
s._put_back({"text": "Ra 0.8|ground|=|0.5|0.8|Ra 3.2|around",
             "shape": "removal"})
check("a surface in and out", s.values()["text"]
      == "Ra 0.8|ground|=|0.5|0.8|Ra 3.2|around", s.values()["text"])

print("drawn")
doc = dwg.DrawingDocument()
sheet = doc.active() or doc.add_sheet()
view = doc.add_view(sheet, dwg.View(kind=dwg.BASE, x=60, y=250))
at = 0


def put(kind, text, x, y, **kw):
    global at
    kw.setdefault("offset", [10.0, 10.0])
    return doc.add_annotation(sheet, dwg.Annotation(
        kind=kind, view=view.id, points=[[x, y]], text=text, **kw))


def ink(note):
    """The box of sheet millimetres a note's strokes cover."""
    image = QtGui.QImage(1680, 1188, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor("#ffffff"))
    layout = sheetpaint.exact(297.0, 4.0)
    p = QtGui.QPainter(image)
    held, sheet.annotations = sheet.annotations, [note]
    sheetpaint._annotation(p, doc, sheet, note, layout)
    sheet.annotations = held
    p.end()
    import numpy as np
    raw = np.frombuffer(image.constBits(), np.uint32).reshape(1188, 1680)
    rows, cols = np.nonzero((raw & 0xffffff) != 0xffffff)
    return cols.min() / 4, 297 - rows.max() / 4, cols.max() / 4, \
        297 - rows.min() / 4


h = doc.styles["text"].text_height
one = put(dwg.FCF, old, 0, 0)
three = put(dwg.FCF, text, 90, 0)
a, b = ink(one), ink(three)
check("three rows and two lines of words are that much taller",
      b[3] - b[1] > a[3] - a[1] + 2 * h * 2.4, (a, b))
turned = put(dwg.FCF, text, 180, -60, turn=180.0, offset=[-10.0, 10.0])
put(dwg.FCF, text, 260, 0, flip=True, offset=[-10.0, 10.0])
x = 0
for n, (kind, _l) in enumerate(dwg.WELDS):
    put(dwg.WELD, "%s|6|50|" % kind, (n % 8) * 42, -70 - 30 * (n // 8))
put(dwg.WELD, weld, 0, -140)
put(dwg.WELD, "fillet|a4|3x50|both,stagger|bevel|5|3x50|contour=concave|"
    "contour2=flat|angle2=45°|gap2=2|tail=135", 80, -140)
put(dwg.WELD, "v_butt|8||other,field||||contour=convex|angle=60°|gap=2|"
    "tail=ISO 5817-C", 200, -140, offset=[-14.0, 12.0])
put(dwg.SURFACE, "Ra 0.8|ground|=|0.5||Ra 3.2|around", 0, -190,
    shape="removal")
put(dwg.SURFACE, "Ra 0.8|||||Ra 3.2", 80, -190)
put(dwg.SURFACE, "Ra 3.2", 150, -190, shape="removal")
for note in sheet.annotations:
    ink(note)
check("each is drawn", True)
if SHOTS:
    doc.title_block = ""
    image = QtGui.QImage(2520, 1782, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor("#ffffff"))
    p = QtGui.QPainter(image)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    for note in sheet.annotations:
        sheetpaint._annotation(p, doc, sheet, note,
                               sheetpaint.exact(297.0, 6.0))
    p.end()
    image.save(os.path.join(SHOTS, "symbols_drawn.png"))
    from inventcraft.ui import theme
    theme.set_theme("dark")
    app.setStyleSheet(theme.stylesheet())
    fresh, w, s = (drawing_forms.SymbolDialog(None, k)
                   for k in (dwg.FCF, dwg.WELD, dwg.SURFACE))
    fresh._put_back({"text": text})
    w._put_back({"text": "v_butt|6|3x50|both,stagger|bevel|5|3x50|"
                 "contour=flat|contour2=convex|angle=60°|tail=135"})
    for name, form in (("sym_fcf", fresh), ("sym_weld", w),
                       ("sym_surface", s)):
        form.show()
        app.processEvents()
        form.adjustSize()
        app.processEvents()
        form.grab().save(os.path.join(SHOTS, name + ".png"))

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
