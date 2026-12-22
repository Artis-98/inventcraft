"""Print settings in the model: infill areas, support blockers and walls
kept with the part and carried by its 3MF (idea 273)."""
import json
import os
import re
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge import ops  # noqa: E402
from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.workspace import Workspace  # noqa: E402
from inventcraft.core import kernel, printareas, threemf  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:700]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


work = os.environ.get("IC_KEEP") or tempfile.mkdtemp(prefix="ic_areas_")
ws = Workspace()
O = ops.OPS
h = O["new_document"](ws, type="part")["doc"]


def block(name, at, size, z, high):
    return [{"op": "sketch", "id": "s" + name, "plane": "XY", "entities": [
                {"rect": {"center": list(at), "size": list(size)}}]},
            {"op": "extrude", "id": name, "sketch": "$s" + name,
             "distance": high, "operation": "new", "body_name": name}]


O["build"](ws, doc=h, ops=block("Bracket", (0, 0), (60, 40), 0, 20)
           + block("Boss area", (15, 0), (14, 14), 0, 25)
           + block("No support", (-20, 0), (10, 50), 0, 8))
d = ws.get(h).document
names = [b.name for b in d.bodies]
check("three solids", len(names) == 3, names)
part, area, blocker = names
whole = kernel.volume(d.shape)

print("told what they are")
got = O["properties"](ws, doc=h, print_as={
    area: {"as": "infill", "infill": "60%", "walls": 5, "pattern": "gyroid"},
    blocker: "blocker", part: {"infill": 15}})
check("read back", got["print_as"][area] == {
    "as": "infill", "infill": 60, "walls": 5, "pattern": "gyroid"}, got)
check("the part is the plastic alone", abs(kernel.volume(d.shape)
                                           - 60 * 40 * 20) < 1e-3,
      kernel.volume(d.shape))
check("and weighs that", abs(d.mass_properties()["volume_mm3"]
                             - 48000) < 1e-3)
check("only it goes to STEP", [n for n, _s, _c in d.coloured_bodies()]
      == [part])
for bad in ({"as": "glue"}, {"infill": 140}, {"pattern": "plaid"},
            {"speed": 5}):
    try:
        O["properties"](ws, doc=h, print_as={area: bad})
        check("refused: %s" % bad, False)
    except BridgeError:
        check("refused: %s" % bad, True)
check("a refusal changes nothing", d.print_areas[area]["infill"] == 60)

print("in the 3MF")
path = os.path.join(work, "a.3mf")
O["export"](ws, path=path, doc=h)
with zipfile.ZipFile(path) as z:
    model = z.read("3D/3dmodel.model").decode()
    config = z.read(threemf.SETTINGS).decode()
check("one object of three volumes", model.count("<component ") == 3
      and model.count("<item ") == 1, model[-600:])
check("the plastic first, then its areas", re.findall(
    r'subtype="(\w+)"', config) == ["normal_part", "modifier_part",
                                    "support_blocker"], config)
check("with their settings", 'key="sparse_infill_density" value="60%"'
      in config and 'key="wall_loops" value="5"' in config
      and 'key="sparse_infill_density" value="15%"' in config
      and 'key="sparse_infill_pattern" value="gyroid"' in config, config)
xs = [float(v) for v in re.findall(r'<vertex x="([-\d.]+)"', model)]
check("the plastic's corner at zero", abs(min(xs)) < 1e-6, min(xs))
O["export"](ws, path=os.path.join(work, "a.stl"), doc=h)

print("kept, through a rebuild and the file")
d.rebuild()
check("still out of the part", abs(kernel.volume(d.shape) - 48000) < 1e-3)
again = Document()
again.load_dict(json.loads(json.dumps(d.to_dict())))
again.rebuild()
check("opened again", again.print_areas == d.print_areas
      and abs(kernel.volume(again.shape) - 48000) < 1e-3)
O["properties"](ws, doc=h, print_as={area: {}, blocker: {}, part: {}})
check("and all of it back", abs(kernel.volume(d.shape) - whole) < 1e-3
      and not d.print_areas)
O["export"](ws, path=path, doc=h, overwrite=True)
with zipfile.ZipFile(path) as z:
    check("then the 3MF is as it always was",
          threemf.SETTINGS not in z.namelist())

print("the window")
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.print_ui import PrintDialog  # noqa: E402
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.show()
file = d.save(os.path.join(work, "bracket.icpart"))
win.open_path(file)
app.processEvents()
doc = win.document
win.set_body_visibility("print:infill", area)
check("Prints As: an infill area, 40 % to start",
      doc.print_areas.get(area) == {"as": "infill", "infill": 40},
      doc.print_areas)
dialog = win.show_body_colours()
kind = dialog.findChild(QtWidgets.QComboBox, "prints_" + blocker)
kind.setCurrentIndex(kind.findData("blocker"))
kind.activated.emit(kind.currentIndex())
check("and in Body Colours", doc.print_areas.get(blocker)
      == {"as": "blocker"}, doc.print_areas)
if os.environ.get("IC_SHOT"):
    app.processEvents()
    dialog.grab().save(os.environ["IC_SHOT"] + ".dialog.png")
    win.viewport.fit_all()
    win.viewport.grab_image(os.environ["IC_SHOT"])
dialog.close()
text = []
it = QtWidgets.QTreeWidgetItemIterator(win.browser)
while it.value():
    text.append(it.value().text(0))
    it += 1
check("said in the tree", any(t.endswith("(Infill area, 40 %)")
                              for t in text), text)
prints = PrintDialog(win)
prints.copies.setValue(2)
out = prints.export_3mf(os.path.join(work, "plate.3mf"))
with zipfile.ZipFile(out[0]) as z:
    model = z.read("3D/3dmodel.model").decode()
    config = z.read(threemf.SETTINGS).decode()
check("two copies, each with its own areas", model.count("<item ") == 2
      and config.count("support_blocker") == 2
      and config.count("<object ") == 2, config)
prints.close()
win.undo()
check("undone", area in doc.print_areas and blocker not in doc.print_areas
      or blocker not in win.document.print_areas, win.document.print_areas)
check("every kind has a name for the slicer", all(
    k in printareas.SUBTYPES for k, _l in printareas.KINDS))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
