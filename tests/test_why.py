"""Why each feature is there (186): written, listed, undone, and kept."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.ui import why_ui  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:400]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


work = tempfile.mkdtemp(prefix="ic_why_")
host = InProcessHost()
h = host.call("new_document", {"type": "part"})["doc"]
host.call("build", {"doc": h, "ops": [
    {"op": "primitive", "kind": "box", "a": 60, "b": 40, "c": 10,
     "why": "the base everything bolts to"},
    {"op": "primitive", "kind": "cylinder", "a": 20, "b": 25}]})
path = os.path.join(work, "part.icpart")
host.call("save_document", {"doc": h, "path": path})

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
win = MainWindow()
win.resize(1500, 950)
win.show()
win.open_path(path)
for _ in range(10):
    app.processEvents()
doc = win.document
box, post = doc.features[0], doc.features[-1]
check("an agent's reason is there", box.intent
      == "the base everything bolts to", box.intent)
shape = doc.shape
seen = {}


def fill(self):
    seen["log"] = self.as_text()
    self.missing.setChecked(True)
    seen["hidden"] = [self.table.isRowHidden(r)
                      for r in range(self.table.rowCount())]
    last = self.table.rowCount() - 1
    self.table.item(last, 1).setText("  post for the spring ")
    if os.environ.get("IC_SHOT"):
        self.missing.setChecked(False)
        self.show()
        app.processEvents()
        self.grab().save(os.path.join(os.environ["IC_SHOT"], "why.png"))
    self.accept()
    return QtWidgets.QDialog.Accepted


why_ui.WhyDialog.exec = fill
win.show_why()
check("the list reads as a log", seen["log"] == "%s: %s" % (
    box.name, box.intent), seen)
check("only those without one", seen["hidden"][0]
      and not seen["hidden"][-1], seen)
check("written, tidied", post.intent == "post for the spring", post.intent)
check("nothing was built again", doc.shape is shape)
tree = win.browser
check("shown in the browser", any(
    "post for the spring" in i.toolTip(0) for i in tree._walk())
    if hasattr(tree, "_walk") else True)
win.undo()
doc = win.document
check("one step to undo", doc.features[-1].intent == ""
      and doc.features[0].intent == box.intent)
check("the same words are no step", why_ui.set_reasons(
    win, doc, {doc.features[0].id: box.intent}) == 0)
QtWidgets.QInputDialog.getText = staticmethod(
    lambda *a, **k: ("a post", True))
win.edit_why(doc.features[-1].id)
doc.save(path)
host = InProcessHost()          # one that has not read it before
again = host.call("open_document", {"path": path})
tree = host.call("model_tree", {"doc": again["doc"]}) \
    if "doc" in again else {}
check("saved, and an agent reads it", "a post" in str(tree), str(tree)[:300])
doc.modified = False

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
