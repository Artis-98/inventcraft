"""A part made see-through in an assembly (GitHub #37): Transparent in the
component's right-click menu, kept in the file, drawn see-through, several
at once, and the same for an agent.  Run hidden; a picture when given a
folder."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_asmtransp_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.ui import assembly_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
OUT = sys.argv[1] if len(sys.argv) > 1 else ""


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


# a box with a pin inside it, the kind of thing you want to see through
h = InProcessHost()
box = h.call("new_document", {})["doc"]
h.call("build", {"doc": box, "ops": [
    {"op": "primitive", "kind": "box", "a": 40, "b": 40, "c": 40}]})
box_path = h.call("save_document", {"doc": box, "path": os.path.join(
    WORK, "Box.icpart")})["path"]
pin = h.call("new_document", {})["doc"]
h.call("build", {"doc": pin, "ops": [
    {"op": "primitive", "kind": "cylinder", "a": 5, "b": 60}]})
pin_path = h.call("save_document", {"doc": pin, "path": os.path.join(
    WORK, "Pin.icpart")})["path"]
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Box and pin.icasm")
asm.place(box_path, "Box")
asm.place(pin_path, "Pin")
asm.save(asm.path)

print("in the file")
again = AssemblyDocument.load(asm.path)
check("nothing is transparent to begin with",
      not any(o.transparent for o in again.occurrences))
again.occurrences[0].transparent = True
again.save(asm.path)
back = AssemblyDocument.load(asm.path)
check("Transparent is kept when saved and opened",
      [o.transparent for o in back.occurrences] == [True, False])
check("and said in its summary", "transparent" in back.occurrences[0].summary())
back.occurrences[0].transparent = False
back.save(asm.path)

print("in the window")
win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
win.open_path(asm.path)
pump(40)
ui = win.assembly_ui
doc = ui.document
box_occ, pin_occ = doc.occurrences
vp = win.viewport


def alpha(oid):
    ais = vp._component_ais.get(oid)
    held = vp._own_alpha.get(id(ais)) if ais is not None else None
    return held[1] if held else 0.0


check("drawn solid at first", alpha(box_occ.id) == 0.0, alpha(box_occ.id))

# the right-click menu offers it, unchecked
seen = {}
from inventcraft.ui import assembly_browser as AB  # noqa: E402
from inventcraft.ui.assembly_browser import ROLE_ID, ROLE_KIND  # noqa: E402
real_show = AB.show_tree_menu


def capture(menu, *args, **kwargs):
    for action in (menu.actions() if menu is not None else []):
        seen[action.text()] = (action.isCheckable(), action.isChecked())


AB.show_tree_menu = capture
browser = ui.browser
item = None
it = QtWidgets.QTreeWidgetItemIterator(browser)
while it.value():
    node = it.value()
    if node.data(0, ROLE_KIND) == "occurrence"             and node.data(0, ROLE_ID) == box_occ.id:
        item = node
    it += 1
check("the box is in the tree", item is not None)
if item is not None:
    browser.scrollToItem(item)
    browser.setCurrentItem(item)
    pump()
    browser._menu(browser.visualItemRect(item).center())
AB.show_tree_menu = real_show
check("the right-click menu has Transparent, a tick box, off",
      seen.get("Transparent") == (True, False), seen)

browser.transparency_toggled.emit(box_occ.id)
pump(20)
check("Transparent draws it see-through",
      abs(alpha(box_occ.id) - assembly_ui.TRANSPARENT) < 1e-6,
      alpha(box_occ.id))
check("the pin stays solid", alpha(pin_occ.id) == 0.0)
check("the assembly counts as changed", doc.modified)
if OUT:
    vp.fit_all()
    pump(20)
    vp.grab_image(os.path.join(OUT, "transparent.png"))

browser.transparency_toggled.emit(box_occ.id)
pump(20)
check("and solid again", alpha(box_occ.id) == 0.0, alpha(box_occ.id))

# several picked at once go together
ui.selected_occurrences = lambda: [box_occ.id, pin_occ.id]
ui.toggle_transparency(pin_occ.id)
pump(20)
check("several selected are made transparent together",
      box_occ.transparent and pin_occ.transparent
      and alpha(pin_occ.id) > 0 and alpha(box_occ.id) > 0)
for occ in (box_occ, pin_occ):
    occ.transparent = False
doc.modified = False

print("for an agent")
d = h.call("open_document", {"path": asm.path})["doc"]
got = h.call("edit_feature", {"doc": d, "feature": "Pin",
                         "params": {"transparent": True}})
info = h.call("edit_feature", {"doc": d, "feature": "Pin"})
check("an agent can set it", info.get("feature", {}).get("transparent")
      is True, (got.get("summary"), info.get("feature")))

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
