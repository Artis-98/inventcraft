"""Symbols of one's own: a sketch kept under a name, stamped on a sheet,
turned, grown, given an arrow, saved with the drawing and drawn alike."""
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_symbols_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")

from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import drawing as dwg, hlr, symbols  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.core.sketch import Sketch, SketchPlane  # noqa: E402
from inventcraft.ui import drawing_ui, drawingexport  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
SHOTS = os.environ.get("IC_SHOT")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if not cond else ""))
    if not cond:
        FAILS.append(name)


print("kept")
check("none to begin with", symbols.kept() == {})
arrow = symbols.of_drawn([(100, 100, 120, 100), (120, 100, 110, 130),
                          (110, 130, 100, 100)], [(106, 104, 5.0, "N", True,
                                                   False, "")])
check("moved to its own middle", arrow["size"] == [20, 30]
      and arrow["lines"][0] == [-10, -15, 10, -15], arrow)
symbols.keep("  North   arrow ", arrow)
check("by its name", list(symbols.kept()) == ["North arrow"]
      and symbols.kept()["North arrow"] == symbols.clean(arrow))
for bad in (("", arrow), ):
    try:
        symbols.keep(*bad)
        check("a name is needed", False)
    except ValueError:
        check("a name is needed", True)
try:
    symbols.of_drawn([], [])
    check("an empty sketch is refused", False)
except ValueError:
    check("an empty sketch is refused", True)
with open(symbols.path(), "a") as fh:
    fh.write("{")
check("a broken file is no symbols, not a crash", symbols.kept() == {})
symbols.keep("North arrow", arrow)
check("and it is put aside, not written over",
      os.path.exists(symbols.path() + ".broken"))

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
part = Document()
part.add_feature(PrimitiveFeature(name="Block", kind="box", a="60", b="40",
                                  c="20"))
part.rebuild()
BLOCK = part.save(os.path.join(WORK, "Block"))
win = MainWindow()
win.resize(1500, 950)
win.show()


def settle(ms=200):
    end = time.monotonic() + ms / 1000.0
    while time.monotonic() < end:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


win.new_drawing(prompt=False)
settle()
win.drawing.path = os.path.join(WORK, "Block.icdraw")
win.save_document()
settle()
ui, doc = win.drawing_ui, win.drawing
sheet = doc.active()
view = ui.create_views({"path": BLOCK, "scale": 1.0, "name": "Front"},
                       *hlr.ORIENTATIONS["front"], 120.0, 180.0, [])
settle()
ui.refine_now(60)

print("from a sketch on the sheet")
drawn = Sketch(SketchPlane(), "Sketch1")
a, b, c = (30, 30), (50, 30), (40, 48)
for p, q in ((a, b), (b, c), (c, a)):
    drawn.add_line(p, q)
sheet.sketches.append(dwg.DrawingSketch(id=doc.new_id(), name="Sketch1",
                                        sketch=drawn.to_dict()))
state = {}


def use(dialog):
    dialog.keep()
    state["unnamed"] = dialog.said.text()
    dialog.name.setText("Beware")
    dialog.keep()
    state["there"] = [dialog.list.item(i).text()
                      for i in range(dialog.list.count())]
    state["picked"] = dialog.chosen()
    dialog.leader.setChecked(True)
    if SHOTS:
        dialog.show()
        settle()
        dialog.grab().save(os.path.join(SHOTS, "symbols_form.png"))
    return QtWidgets.QDialog.Accepted


drawing_ui.SymbolsDialog.exec = use
ui.own_symbols()
check("a nameless one asks for its name", "name" in state["unnamed"])
check("kept, listed and picked", state["there"] == ["Beware", "North arrow"]
      and state["picked"] == "Beware", state)
tool = ui._placer
edge = (view.x + 30.0, view.y + 10.0)
tool.move(edge, None, False)
ui.canvas.grab()
tool.press(edge, None)
first = sheet.annotations[-1]
check("stamped where the click was, its arrow on it", first.kind == dwg.OWN
      and first.view == view.id and first.points[0] == [30.0, 10.0]
      and first.shape == dwg.LED and first.offset[0] > 12, first.to_dict())
tool.press((view.x - 60, view.y), None)
check("again at the next click", len([n for n in sheet.annotations
                                      if n.kind == dwg.OWN]) == 2)
ui.end_placement()

print("on the sheet")
north = ui.stamp_symbol(sheet, "North arrow", symbols.kept()["North arrow"],
                        (320.0, 220.0), grow=1.5, turn=-30.0)
where = ui.canvas.layout().to_device(320.0 + 8, 220.0 + 8)
check("picked anywhere on it", ui.canvas.annotation_at(*where) == north.id)
ui.turn_symbol(north.id, 90.0)
ui.flip_symbol(north.id)
ui.size_symbol(north.id, 0.8)
north = next(n for n in win.drawing.active().annotations if n.id == north.id)
check("turned, flipped and made smaller", north.turn == 60.0 and north.flip
      and abs(north.scale - 1.2) < 1e-9, north.to_dict())
changed = dict(arrow, lines=arrow["lines"][:2])
other = ui.stamp_symbol(sheet, "North arrow", changed, (360.0, 220.0))
check("one changed since goes in beside the first, not over it",
      other.text == "North arrow (2)" and len(
          doc.symbols["North arrow"]["lines"]) == 3, list(doc.symbols))
symbols.forget("Beware")
win.save_document()
settle()
back = dwg.DrawingDocument.load(doc.path)
check("the drawing takes its own along", sorted(back.symbols)
      == ["Beware", "North arrow", "North arrow (2)"]
      and back.symbols["Beware"] == doc.symbols["Beware"],
      sorted(back.symbols))
back.sheets[0].annotations = []
check("and leaves behind one no sheet has", back.used_symbols() == {})
dxf = os.path.join(WORK, "s.dxf")
names = [n for n in dir(drawingexport) if "dxf" in n.lower()]
picture = ui.canvas.grab()
check("drawn", not picture.isNull())
if SHOTS:
    ui.canvas.select([])
    settle()
    ui.canvas.grab().save(os.path.join(SHOTS, "symbols_sheet.png"))

print("agents")
host = InProcessHost()
d = host.call("drawing_create", {"source": BLOCK})["doc"]
host.call("drawing_base_view", {"doc": d, "orientation": "front"})


def tool(**args):
    return host.call("drawing_tool", {"doc": d, "action": "own_symbol",
                                      "args": args})


check("told what there is", tool(do="list")["symbols"] == ["North arrow"])
host.call("drawing_tool", {"doc": d, "action": "sketch", "args": {
    "entities": [{"circle": {"center": [50, 50], "d": 12}}]}})
check("keep one drawn on the sheet", "Dot" in tool(
    do="keep", name="Dot", sketch="Sketch1")["symbols"])
got = tool(name="Dot", at=[200, 200], leader=True)
check("place it", got["annotations"][0]["text"] == "Dot", got)
try:
    tool(name="Nothing", at=[1, 1])
    check("one there is not is refused", False)
except BridgeError as exc:
    check("one there is not is refused", "Dot, North arrow" in str(exc), exc)

print("\n%s" % ("ALL PASSED" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(bool(FAILS))
