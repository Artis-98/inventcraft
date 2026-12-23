"""Fillet Weld by clicking a face on each part, Apply, undo, Edit Weld
Size, the bead report, Weld All Joints' neighbours and the drawing."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_weldui_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtWidgets                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core import (assembly, drawing, kernel,         # noqa: E402
                              welds)
from inventcraft.ui import weld_ui                               # noqa: E402
from inventcraft.ui.main_window import MainWindow                # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


host = InProcessHost()


def part(name, size):
    doc = host.call("new_document")["doc"]
    host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"corner": [0, 0], "size": size[:2]}}]},
        {"op": "extrude", "sketch": "$s", "distance": size[2]}]})
    path = os.path.join(WORK, name + ".icpart")
    host.call("save_document", {"doc": doc, "path": path})
    return path


model = assembly.AssemblyDocument()
a, b = model.place(part("Base", (200, 200, 10))), model.place(
    part("Post", (40, 40, 60)))
b.placement.position = [80, 80, 10]
b.grounded = True
path = os.path.join(WORK, "Stand.icasm")
model.save(path)

win = MainWindow()
win.show()
win.open_path(path)
for _ in range(20):
    app.processEvents()
doc = win.assembly


def face(occ, axis, value):
    """A flat face where it sits, by its place along an axis."""
    placed = doc.occurrence(occ).placed()
    for f in kernel.faces(placed):
        box = kernel.bounding_box(f)
        if abs(box[axis] - value) < 0.01 and abs(box[axis + 3] - value) \
                < 0.01:
            return f
    raise KeyError((occ, axis, value))


dialog = weld_ui.fillet_weld(win)
ok = dialog.buttons.button(QtWidgets.QDialogButtonBox.Ok)
check("asks for two faces", not ok.isEnabled()
      and win.view_picker == dialog.took)
dialog.take(a.id, face(a.id, 2, 10))
check("the same part twice is refused", not dialog.take(
    a.id, face(a.id, 2, 0)))
dialog.take(b.id, face(b.id, 0, 120))
check("both in", ok.isEnabled())
dialog.throat.setText("4")
dialog.all_round.setChecked(False)
made = dialog.another()
check("Apply lays one seam and stays open", made is not None
      and made.weld["length"] == 40.0 and dialog.isVisible()
      and not ok.isEnabled(), dialog.note.text())
if len(sys.argv) > 1:
    dialog.reject()
    win.assembly_ui.tools.solved("")
    win.viewport.fit_all()
dialog.reject()
check("the view is given back", win.view_picker is None)
brep = os.path.join(WORK, "Welds")
check("nothing in the assembly's folder before it is saved",
      not os.path.isdir(brep) and os.path.isfile(
          win.assembly.component_path(win.assembly.occurrences[-1])))
win.undo()
doc = win.assembly
check("undone, files and all", len(doc.occurrences) == 2
      and not os.path.isdir(brep))
win.assembly_ui.tools.controller.rebuild()

made = welds.add(doc, doc.occurrences[0].id, doc.occurrences[1].id, 3.0)
win.assembly_ui.rebuild()
check("a bead's size edited", weld_ui.edit_size(win, made.id, 5.0)
      and doc.occurrence(made.id).weld["size"] == 5.0)
report = weld_ui.bead_report(win)
check("the report", "a5" in report.text and "all round" in report.text
      and "160 mm" in report.text and "Weld 1,fillet,5" in report.save_text,
      report.text)
report.reject()
from inventcraft.ui import assembly_browser as AB               # noqa: E402
seen = []
real, AB.show_tree_menu = AB.show_tree_menu, lambda menu, *a, **k: \
    seen.extend(x.text() for x in (menu.actions() if menu else ()))
tree = win.assembly_ui.browser
it = QtWidgets.QTreeWidgetItemIterator(tree)
while it.value():
    node = it.value()
    if node.data(0, AB.ROLE_KIND) == "occurrence" \
            and node.data(0, AB.ROLE_ID) == made.id:
        tree.scrollToItem(node)
        tree.setCurrentItem(node)
        app.processEvents()
        tree._menu(tree.visualItemRect(node).center())
        break
    it += 1
AB.show_tree_menu = real
check("in the bead's menu", "Edit Weld Size..." in seen, seen)
doc.save(path)
if len(sys.argv) > 1:
    win.viewport.set_view("iso") if hasattr(win.viewport, "set_view") else 0
    win.viewport.fit_all()
    for _ in range(10):
        app.processEvents()
    win.viewport.grab_image(sys.argv[1])

sheet = host.call("drawing_create", {"source": path})["doc"]
view = host.call("drawing_base_view", {"doc": sheet, "orientation": "iso"})
got = host.call("drawing_tool", {
    "doc": sheet, "action": "weld_symbols",
    "view": view["view"]["id"] if isinstance(view.get("view"), dict)
    else view.get("view")})
d = host.workspace.get(sheet).document
notes = [n for n in d.active().annotations if n.kind == drawing.WELD]
check("a drawing's weld symbol reads the bead", len(notes) == 1
      and notes[0].text.startswith("fillet|a5") and "all_around"
      in notes[0].text, [n.text for n in notes])

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
