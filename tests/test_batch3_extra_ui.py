"""0.6.0 batch 3's last items in the window: the tree's Group Sketches
and Work Features, Move Body's Origin, Sweep taking the only sketch that
could be its path, Loft's In Order, and the Knurl button.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401
import faulthandler  # noqa: E402
faulthandler.dump_traceback_later(600, exit=True)

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_b3x_ui_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "config")

from PySide6 import QtWidgets                                     # noqa: E402

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
for kind in ("information", "warning", "critical", "question"):
    setattr(QtWidgets.QMessageBox, kind, staticmethod(
        lambda *a, **k: QtWidgets.QMessageBox.Ok))

from inventcraft.core import kernel                                      # noqa: E402
from inventcraft.core.features import (LoftFeature, MoveFeature,        # noqa: E402
                                 SketchFeature, SweepFeature)
from inventcraft.core.sketch import STANDARD_PLANES, Sketch, SketchPlane  # noqa
from inventcraft.ui import browser as br                                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                        # noqa: E402


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=8):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
br.set_grouping(False)

print("a part with loose sketches")
win.new_document(prompt=False)
doc = win.document
for name, z in (("Low", 0.0), ("High", 40.0), ("Mid", 20.0)):
    f = SketchFeature(name=name)
    f.sketch = Sketch(SketchPlane((0.0, 0.0, z), (0.0, 0.0, 1.0)), name)
    f.sketch.add_circle((0.0, 0.0), 10.0 if name != "Mid" else 6.0)
    doc.add_feature(f)
path = SketchFeature(name="Path")
path.sketch = Sketch(STANDARD_PLANES["XZ"], "Path")
path.sketch.add_line((0.0, 0.0), (0.0, 60.0))
doc.add_feature(path)
doc.rebuild()
win.browser.refresh()
pump()

print("45: Group Sketches and Work Features")
tree = win.browser
root = tree.topLevelItem(0)
kinds = [root.child(i).data(0, br.ROLE_KIND) for i in range(root.childCount())]
check("off, the sketches stand in the history", "group_sketches" not in kinds
      and kinds.count("feature") >= 4, kinds)
menu = QtWidgets.QMenu(tree)
act = tree.add_group_action(menu)
act.setChecked(True)
pump()
root = tree.topLevelItem(0)
kinds = [root.child(i).data(0, br.ROLE_KIND) for i in range(root.childCount())]
group = next((root.child(i) for i in range(root.childCount())
              if root.child(i).data(0, br.ROLE_KIND) == "group_sketches"),
             None)
check("on, they go into a Sketches folder after Origin",
      group is not None and group.childCount() == 4
      and kinds.index("group_sketches") == kinds.index("origin") + 1, kinds)
check("and it is remembered", br.grouping())
tree.select_features([path.id])
pump()
check("a grouped sketch still selects", tree.selected_feature_ids()
      == [path.id])
act.setChecked(False)
pump()
check("off again, back in the history", br.grouping() is False and all(
    tree.topLevelItem(0).child(i).data(0, br.ROLE_KIND) != "group_sketches"
    for i in range(tree.topLevelItem(0).childCount())))

print("39: Sweep takes the only sketch that could be its path")
win.new_feature(SweepFeature)
pump()
d = win._active_dialog
low = doc.feature_by_name("Low") if hasattr(doc, "feature_by_name") else \
    next(f for f in doc.features if f.name == "Low")
for other in ("High", "Mid"):
    pass
# the dialog proposes the newest closed sketch; the profile is Low here
d.feature.profiles.items.clear()
d.feature.profiles.toggle(low.id, (0.0, 0.0))
cands = [f.name for f in d.path_candidates()]
check("the candidates are the other sketches", set(cands) == {
    "High", "Mid", "Path"}, cands)
d.path_sketch.setCurrentIndex(d.path_sketch.findData(path.id))
pump()
check("picking the Path sketch from the list makes it the path",
      d.feature.path_id == path.id and not d.feature.path)
d.commit()
pump(20)
check("and the sweep builds", doc.last_report.ok and doc.shape is not None,
      doc.last_report.message)

print("39: Loft's In Order")
win.new_feature(LoftFeature)
pump()
d = win._active_dialog
by = {f.name: f.id for f in doc.features}
for name in ("Mid", "High", "Low"):
    d.on_profile_clicked(by[name], (0.0, 0.0))
d.sort_sections()
order = [sid for sid, _u, _v in d.feature.profiles]
check("sections clicked Mid, High, Low come out Low, Mid, High or the "
      "reverse", order in ([by["Low"], by["Mid"], by["High"]],
                           [by["High"], by["Mid"], by["Low"]]), order)
d.cancel() if hasattr(d, "cancel") else d.close()
pump()

print("44: Move Body's Origin")
win.new_document(prompt=False)
win.new_primitive("box")
b = win._active_dialog
b.a.set_text("40")
b.b.set_text("20")
b.c.set_text("6")
b.commit()
pump()
win.new_feature(MoveFeature)
pump()
d = win._active_dialog
d.origin.setCurrentIndex(d.origin.findData("centre"))
pump()
d.commit()
pump(20)
bb = kernel.bounding_box(win.document.shape)
check("Origin: Centre puts the box's middle on the origin",
      all(abs(a + b) < 1e-6 for a, b in zip(bb[:3], bb[3:])),
      [round(c, 3) for c in bb])

print("41: the Knurl button")
labels = {x.text().replace("\n", " ").strip()
          for x in win.findChildren(QtWidgets.QAbstractButton)}
check("Knurl and Decal have buttons", "Knurl" in labels and "Decal" in labels)

print()
print("%d FAILURES" % len(FAILS) if FAILS else "ALL PASS")
br.set_grouping(False)
win.close()
os._exit(1 if FAILS else 0)
