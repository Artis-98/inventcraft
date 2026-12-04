"""GitHub #35 and #36.

#35: right click a part in the assembly tree and open it in a tab of its own.
#36: a project folder moved somewhere else keeps working: its recent files,
and the parts its assemblies place, are found where they are now; and a
project's settings can be changed after it is made.
"""
import json
import os
import shutil
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                           # noqa: E402

from inventcraft.core import fileformat                               # noqa: E402
from inventcraft.core.project import DictStore, Project, ProjectManager  # noqa: E402
from inventcraft.ui import assembly_browser, projects                 # noqa: E402
from inventcraft.ui.main_window import MainWindow                    # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_gh3536_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def settle(ms=600):
    clock = QtCore.QElapsedTimer()
    clock.start()
    while clock.elapsed() < ms:
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)


# ==========================================================================
print("#36 a project folder moved as a whole")

old = os.path.join(WORK, "Jobs", "Cart")
os.makedirs(os.path.join(old, "parts"))
for name in ("parts/wheel.icpart", "frame.icasm"):
    open(os.path.join(old, name), "w").write("x")
project = Project.create("Cart", old)
project.remember(os.path.join(old, "parts", "wheel.icpart"))
project.remember(os.path.join(old, "frame.icasm"), fileformat.ASSEMBLY)
outside = os.path.join(WORK, "elsewhere.icpart")
open(outside, "w").write("x")
project.remember(outside)
raw = open(project.path, encoding="utf-8").read()
check("recent files inside the folder are written relative",
      "parts/wheel.icpart" in raw and old.replace("\\", "\\\\") + "\\\\parts"
      not in raw, raw)

new = os.path.join(WORK, "Archive", "2026", "Cart")
os.makedirs(os.path.dirname(new))
shutil.move(old, new)
moved = Project.load(os.path.join(new, "Cart.icproj"))
paths = [e["path"] for e in moved.recent]
check("and found in the new place",
      os.path.join(new, "frame.icasm") in paths
      and os.path.join(new, "parts", "wheel.icpart") in paths, paths)
check("one outside the folder keeps its own path", outside in paths, paths)

print("#36 a project file written before, with absolute paths")
legacy = os.path.join(WORK, "Legacy")
os.makedirs(legacy)
open(os.path.join(legacy, "plate.icpart"), "w").write("x")
gone = os.path.join(WORK, "OldPlace", "Legacy")
open(os.path.join(legacy, "Legacy.icproj"), "w", encoding="utf-8").write(
    json.dumps({"ic_project": 1, "name": "Legacy",
                "recent": [{"path": os.path.join(gone, "plate.icpart")}]}))
loaded = Project.load(os.path.join(legacy, "Legacy.icproj"))
check("is mended by the end of the old path",
      loaded.recent[0]["path"] == os.path.join(legacy, "plate.icpart"),
      loaded.recent)

print("#36 a part link written absolute, the folder since moved")
ref = fileformat.ComponentRef(
    path=os.path.join(old, "parts", "wheel.icpart").replace("\\", "/"),
    name="wheel.icpart")
check("found from the assembly in its new folder",
      ref.resolve(new) == os.path.join(new, "parts", "wheel.icpart"),
      ref.resolve(new))
sub = os.path.join(new, "asm")
os.makedirs(sub)
check("and from a sub-folder of it",
      ref.resolve(sub) == os.path.join(new, "parts", "wheel.icpart"),
      ref.resolve(sub))
stray = fileformat.ComponentRef(path="C:/Nowhere/At/All/wheel.icpart",
                                name="other.icpart")
check("a bare name is not hunted for in folders above",
      stray.resolve(sub) is None, stray.resolve(sub))

print("#36 a project's settings can be changed")
manager = ProjectManager(DictStore(), home=os.path.join(WORK, "home"))
manager.activate(moved.path)
manager.rename(moved.path, "Cart 2026")
check("renamed on disk",
      Project.load(moved.path).name == "Cart 2026")
check("and as the active one", manager.active().name == "Cart 2026")
window = projects.ProjectsDialog(manager)
check("the Projects window has Edit", window.edit_button.isEnabled())
edit = projects.ProjectEditDialog(Project.load(moved.path))
check("which shows the name", edit.name() == "Cart 2026")

# ==========================================================================
print("#35 Open in New Tab from the assembly tree")
cart = os.path.join(WORK, "cart")
shutil.copytree(os.path.join(REPO, "examples", "weld-cart"), cart)
win = MainWindow()
win.resize(1500, 950)
win.show()
asm_path = os.path.join(cart, "Welding Cart.icasm")
win.open_path(asm_path)
settle(3000)
tree = win.assembly_ui.browser
occurrence = win.assembly.occurrences[0]
item = None
it = QtWidgets.QTreeWidgetItemIterator(tree)
while it.value():
    if (it.value().data(0, assembly_browser.ROLE_KIND) == "occurrence"
            and it.value().data(0, assembly_browser.ROLE_ID) == occurrence.id):
        item = it.value()
    it += 1

seen = {}


class QuietMenu(QtWidgets.QMenu):
    """A menu that is read instead of shown: nothing pops up on screen."""

    def exec(self, *a, **k):
        seen["labels"] = [x.text() for x in self.actions()]
        for action in self.actions():
            if action.text() == "Open in New Tab":
                seen["open"] = action
        return None


original = QtWidgets.QMenu
QtWidgets.QMenu = QuietMenu
tree.scrollToItem(item)
tree.setCurrentItem(item)
settle(200)
spot = tree.visualItemRect(item).center()
check("the part's row is found", item is not None
      and tree.itemAt(spot) is item, (item, spot))
tree._menu(spot)
QtWidgets.QMenu = original
check("the menu offers it", "open" in seen, seen.get("labels"))
check("and Edit in Place by its own name",
      "Edit in Place" in seen.get("labels", []), seen.get("labels"))
part = win.assembly.component_path(occurrence)
seen["open"].trigger()
settle(2500)
active = win.session.active
check("the part is open in its own tab",
      active is not None and os.path.normcase(active.path or "")
      == os.path.normcase(part), getattr(active, "path", None))
check("and the assembly keeps its tab",
      win.session.by_path(asm_path) is not None)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
