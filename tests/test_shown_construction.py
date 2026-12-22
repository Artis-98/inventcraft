"""A used sketch's construction lines can stay on screen without it."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

WORK = tempfile.mkdtemp(prefix="ic_con_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtWidgets                                    # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.bridge.host import InProcessHost                # noqa: E402
from inventcraft.core.document import Document                   # noqa: E402
from inventcraft.ui.browser import ROLE_ID, ROLE_KIND          # noqa: E402
from inventcraft.ui.main_window import MainWindow                # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


host = InProcessHost()
doc = host.call("new_document")["doc"]
for k, more in enumerate(([{"line": [[-30, 0], [30, 0]],
                            "construction": True}], [])):
    host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"circle": {"center": [60 * k, 0], "d": 20}}] + more},
        {"op": "extrude", "sketch": "$s", "distance": 5}]})
path = os.path.join(WORK, "part.icpart")
host.call("save_document", {"doc": doc, "path": path})

win = MainWindow()
win.show()
win.open_path(path)
for _ in range(20):
    app.processEvents()
sketches = win.document.sketch_features()
first, second = sketches[0].id, sketches[1].id


def drawn():
    win._draw_visible_sketches()
    return len(win.viewport._overlay)


def menu_of(fid):
    tree = win.browser
    it = QtWidgets.QTreeWidgetItemIterator(tree)
    while it.value():
        item = it.value()
        if item.data(0, ROLE_ID) == fid and item.data(0, ROLE_KIND) \
                not in ("state", "states"):
            m = tree.menu_for(item)
            if m is not None and any("Sketch" in a.text()
                                     for a in m.actions()):
                return {a.text(): a for a in m.actions()}, m
        it += 1
    return {}, None


before = drawn()
acts, keep = menu_of(first)
check("offered on a sketch that has any", "Show Construction Lines" in acts,
      list(acts))
acts2, keep2 = menu_of(second)
check("not on one without", acts2 and "Show Construction Lines" not in acts2,
      list(acts2))
acts["Show Construction Lines"].setChecked(True)
check("one more line on screen, the circle still hidden",
      drawn() == before + 1, (before, drawn()))
check("the sketch itself stays hidden", win.browser.is_sketch_hidden(first))
win.document.save(path)
check("kept with the file", Document.load(path).shown_construction == {first})
win.browser.show_construction(first, False)
check("and off again", drawn() == before)

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
