"""Suppressed sheets, drawing states, what they leave out of an export and
a count, and the Modern title block with its projection symbol."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtPdf, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.core import drawing as dwg, templates, titleblocks  # noqa: E402
from inventcraft.core.drawingstates import (  # noqa: E402
    ASSEMBLIES, OTHERS, PARTS, sheet_kind)
from inventcraft.core.fileformat import ComponentRef  # noqa: E402
from inventcraft.ui import drawingexport  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:400]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


work = tempfile.mkdtemp(prefix="states")


def pages(path):
    pdf = QtPdf.QPdfDocument(None)
    pdf.load(path)
    n = pdf.pageCount()
    pdf.close()
    return n


def numbers(d, sheet):
    v = dwg.properties_for(d, sheet)
    return v["Sheet.Number"], v["Sheet.Count"]


# -- fifty sheets ------------------------------------------------------------
doc = dwg.DrawingDocument()
for i in range(50):
    sheet = doc.add_sheet("A4")
    path = "top.icasm" if i % 2 == 0 else "plate%d.icpart" % i
    if i < 48:
        doc.add_view(sheet, dwg.View(kind=dwg.BASE,
                                     ref=ComponentRef(path=path)))
s = doc.sheets
check("sheets know what they are of", [sheet_kind(x) for x in (
    s[0], s[1], s[49])] == [ASSEMBLIES, PARTS, OTHERS])
check("1 of 50", numbers(doc, s[0]) == ("1", "50"))
doc.active_sheet = s[1].id
name = doc.states.add(doc, "Assemblies")
doc.suppress_sheets([x.id for x in s if s.index(x) % 2])
check("half left", len(doc.live_sheets()) == 25)
check("1 of 25", numbers(doc, s[0]) == ("1", "25"))
check("the third sheet is 2 of 25", numbers(doc, s[2]) == ("2", "25"))
check("a suppressed one has no number", numbers(doc, s[1])[0] == "-")
check("the sheet in front moved on", doc.active() is s[2])
check("the state is there to print",
      dwg.properties_for(doc, s[0])["Drawing.State"] == "Assemblies")
try:
    doc.suppress_sheets([x.id for x in s])
    check("one sheet stays", False)
except ValueError:
    check("one sheet stays", len(doc.live_sheets()) == 25)

pdf = drawingexport.to_pdf(doc, os.path.join(work, "half.pdf"))
check("the PDF has what is there", pages(pdf) == 25, pages(pdf))

doc.states.activate(doc, "Primary")
check("Primary has them all", len(doc.live_sheets()) == 50
      and dwg.properties_for(doc, s[0])["Drawing.State"] == "")
new = doc.add_sheet()
doc.states.activate(doc, "Assemblies")
check("a new sheet is in every state", not new.suppressed
      and len(doc.live_sheets()) == 26)

# kept in the file, and undone
path = doc.save(os.path.join(work, "states.icdraw"))
back = dwg.DrawingDocument.load(path)
check("saved with the drawing", back.states.active == "Assemblies"
      and len(back.live_sheets()) == 26
      and back.states.names() == ["Primary", "Assemblies"])
back.states.activate(back, "Primary")
check("the other state too", len(back.live_sheets()) == 51)
back.push_undo()
back.states.activate(back, "Assemblies")
back.undo()
check("undone", back.states.active == "Primary"
      and len(back.live_sheets()) == 51)
back.states.rename("Assemblies", "Shop")
gone = [x.id for x in back.sheets if x.id in back.states.states["Shop"]][0]
back.remove_sheet(gone)
back.states.sync(back)
check("a deleted sheet is forgotten", gone not in back.states.states["Shop"])
back.states.activate(back, "Shop")
back.states.remove(back, "Shop")
check("deleting the active one goes to Primary",
      back.states.active == "Primary" and len(back.live_sheets()) == 50)
plain = dwg.DrawingDocument()
plain.add_sheet()
check("a plain drawing's file has none of it",
      "states" not in plain.to_dict()
      and "suppressed" not in plain.to_dict()["sheets"][0])

# -- the title block ---------------------------------------------------------
check("new drawings have Modern", plain.sheets[0].title_block == "Modern")
block = plain.title_blocks["Modern"]
again = dwg.TitleBlock.from_dict(block.to_dict())
check("saved whole", again.to_dict() == block.to_dict()
      and again.fills == block.fills)
for item in block.fields:
    inside = 0 <= item.x <= block.width and 0 <= item.y and \
        item.y + item.height <= block.height
    check("%s is in the block" % item.name, inside)
for angle in ("first", "third"):
    outline, _c = titleblocks.projection_symbol(angle, 0, 0, 10)
    cone = [ln for ln in outline[:4]]
    circles = outline[4:]
    mid = sum(ln[0] for ln in cone) / 4
    ends = sum(ln[0] for ln in circles) / len(circles)
    check("%s angle: the end view on its side" % angle,
          (ends > mid) == (angle == "first"))
    left = min(cone, key=lambda ln: ln[0] + ln[2])
    check("%s angle: the small end at the left" % angle,
          abs(abs(left[1] - left[3]) - 5.0) < 1e-9)


def picture(d, name):
    out = os.path.join(work, name)
    drawingexport.to_image(d, d.sheets[0], out, dpi=150)
    return QtGui.QImage(out)


iso = picture(plain, "iso.png")
plain.standard = "ANSI"
ansi = picture(plain, "ansi.png")
check("the symbol follows the standard", iso != ansi)
k = 150 / 25.4
x0, y0 = plain.sheets[0].extent()[0] - 190, plain.sheets[0].extent()[1] - 10
at = iso.pixelColor(int((x0 + 48) * k), int((y0 - 32) * k)).name()
check("the company's cell is dark", at == titleblocks.INK, at)
plain.properties["Title"] = "A very long title " * 6
sketch = block.as_sketch()
block.take_sketch(sketch)
check("edited as a sketch it keeps its colours and lines",
      block.looks and block.widths and block.fills)
check("and is saved so", dwg.TitleBlock.from_dict(
    block.to_dict()).widths == block.widths)
pieces, texts = block.drawn()
check("a width for each line", len(block.drawn_widths()) == len(pieces))
title = next(t for t in texts if t[3] == "<Drawing.Title>")
_x, tall, _a, _c = block.place_text(title[0], title[1], 6.4, title[3],
                                    plain.properties["Title"], True, pieces)
check("a long title still fits its cell", tall < 6.4)
drawingexport.to_dxf(plain, plain.sheets[0], os.path.join(work, "b.dxf"))
with open(os.path.join(work, "b.dxf")) as f:
    check("no placeholder in the DXF", "ProjectionSymbol" not in f.read())

company = next(f for f in dwg.DrawingDocument().title_blocks[
    "Modern"].fields if f.text == "Drawing.Company")
check("no company reads InventCraft", dwg.resolve_field(
    company, {"Drawing.Company": ""}) == "InventCraft"
      and block.words_for("<Drawing.Company>", {}) == "InventCraft")
check("the drawing's own replaces it", dwg.resolve_field(
    company, {"Drawing.Company": "Acme"}) == "Acme"
      and block.words_for("<Drawing.Company>",
                          {"Drawing.Company": "Acme"}) == "Acme")

old = dwg.standard_title_block()
for item in old.fields:
    if item.name == "sheet":
        item.kind, item.text = dwg.PROPERTY, "Sheet.Number"
check("the first Standard is known", titleblocks.is_old_standard(old))
early = dwg.DrawingDocument()
early.title_blocks = {"Standard": old}
early.sheets = [dwg.Sheet(id=1)]
mine = early.save(os.path.join(work, "ISO (mm).icdraw"))
got = templates.new_from(templates.Template(name="ISO (mm)", path=mine))
check("a template never made one's own gets Modern",
      got.sheets[0].title_block == "Modern")
early.title_blocks["Standard"].fields[0].x += 1
mine = early.save(os.path.join(work, "ISO (mm).icdraw"))
got = templates.new_from(templates.Template(name="ISO (mm)", path=mine))
check("one that was stays as it is", got.sheets[0].title_block == "Standard")

# -- by an agent -------------------------------------------------------------
host = InProcessHost()
plate = os.path.join(work, "plate.icpart")
part = host.call("new_document", {"type": "part"})["doc"]
host.call("build", {"doc": part, "ops": [
    {"op": "primitive", "kind": "box", "a": 40, "b": 30, "c": 8}]})
host.call("save_document", {"doc": part, "path": plate})
handle = host.call("drawing_create", {"source": part, "size": "A3"})["doc"]
host.call("drawing_base_view", {"doc": handle, "source": part})


def tool(**args):
    try:
        return host.call("drawing_tool", {"action": "sheet", "doc": handle,
                                          "args": args})
    except BridgeError as exc:
        return {"error": str(exc)}


held = host.workspace.get(handle).document
tool(do="new")
first, second = [x.name for x in held.sheets]
tool(do="new_state", name="Parts only")
out = tool(do="suppress", sheets=[second])
check("an agent suppresses", out.get("suppressed") == [second]
      and out.get("state") == "Parts only", out)
out = tool(do="suppress", which="parts")
check("not the last sheet", "error" in out, out)
out = host.call("drawing_export", {"doc": handle, "path": os.path.join(
    work, "agent.pdf")})
check("its PDF has the one", out.get("sheets") == 1
      and pages(os.path.join(work, "agent.pdf")) == 1, out)
out = tool(do="activate_state", name="Primary")
check("back to Primary", out.get("sheets") == [first, second], out)
tool(do="setup", title_block="Standard")
check("and picks a title block", held.active().title_block == "Standard")

# -- in the window -----------------------------------------------------------
win = MainWindow()
win.resize(1500, 950)
win.show()
path = doc.save(os.path.join(work, "shown.icdraw"))
win.open_path(path)
app.processEvents()
ui = win.drawing_ui
d = ui.document
tree = ui.browser


def find(kind, ident):
    return next(i for i in tree._walk() if i.data(0, tree_role) == kind
                and i.data(0, tree_role + 1) == ident)


from inventcraft.ui.drawing_browser import ROLE_KIND as tree_role  # noqa: E402

check("the browser lists the states", find("state", "Assemblies").font(
    0).bold())
greyed = next(x for x in d.sheets if x.suppressed)
item = find("sheet", greyed.id)
check("a suppressed sheet is struck out", item.font(0).strikeOut()
      and item.childCount() == 0)
ui.activate_sheet(greyed.id)
check("and cannot be put in front", d.active().id != greyed.id)
find("state", "Primary")
tree.itemDoubleClicked.emit(find("state", "Primary"), 0)
check("a double-click puts a state on", d.states.active == "Primary"
      and len(d.live_sheets()) == 51)
tree.clearSelection()
for x in d.sheets[:3]:
    find("sheet", x.id).setSelected(True)
ui.suppress_selected()
check("three at once from the ribbon", len(d.live_sheets()) == 48)
win.undo()
check("one step to undo", len(ui.document.live_sheets()) == 51)
d = ui.document
ui.state_action("new")
tree.closePersistentEditor(tree.currentItem())
check("a new state is on", d.states.active == "State1")
ui.suppress_kind(ASSEMBLIES)
check("every assembly sheet out", all(
    sheet_kind(x) != ASSEMBLIES for x in d.live_sheets()))
ui.state_action("rename", "State1", "Parts")
check("renamed", d.states.active == "Parts")
menu = QtWidgets.QMenu()
ui.fill_states_menu(menu)
check("the folder's menu", [a.text() for a in menu.actions()
                            if a.text()][0] == "New Drawing State")
from inventcraft.ui.drawing_ui import SheetDialog  # noqa: E402

d.title_blocks.pop("Modern")
for x in d.sheets:
    x.title_block = "Standard"
dialog = SheetDialog(win, d, d.active())
dialog.block.setCurrentIndex(dialog.block.findData("Modern"))
dialog.every.setChecked(True)
dialog.tolerances.setEditText("ISO 2768-mK")
dialog.apply()
check("Sheet Setup gives an older drawing Modern", "Modern" in d.title_blocks
      and all(x.title_block == "Modern" for x in d.sheets)
      and d.properties["Tolerances"] == "ISO 2768-mK")
ui.rebuild()
app.processEvents()
if os.environ.get("IC_SHOT"):
    d.properties.update(Title="Camera Slider", Company="IITEG",
                        Author="A. Engineer", CheckedBy="B. Checker")
    ui.browser.refresh()
    win.grab().save(os.path.join(os.environ["IC_SHOT"], "states.png"))
    dialog.show()
    app.processEvents()
    dialog.grab().save(os.path.join(os.environ["IC_SHOT"], "setup.png"))
    dialog.close()
d.modified = False
print("FAILED: %s" % FAILS if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
