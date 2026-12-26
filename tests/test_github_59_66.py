"""Unlisted35's second round (GitHub #59 to #66), the bugs:

#61  a sketch tool's lit button, clicked again, goes back to Select and
     goes out; Escape puts it out too
#64  drawing tools snap onto a line anywhere along it, not only to its
     points, and the point drawn there stays on the line
#65  an appearance picked with a solid picked in the tree goes on that
     solid only
#60  a part edited in place shows its Origin in the assembly's tree
#53  and its End of Part, dragged to roll the part back
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1300, 850)
win.show()


def pump(n=10):
    for _ in range(n):
        app.processEvents()


win.new_document(prompt=False)
pump()
win.start_sketch_on_plane("XY")
pump(20)

print("#61 the tool's button")
button = win.tool_buttons["dimension"]
QTest.mouseClick(button, QtCore.Qt.LeftButton)
pump()
check("clicked: the tool is up, the button lit",
      win.editor.tool == "dimension" and button.isChecked())
QTest.mouseClick(button, QtCore.Qt.LeftButton)
pump()
check("clicked again: Select, and the button out",
      win.editor.tool == "select" and not button.isChecked())
QTest.mouseClick(button, QtCore.Qt.LeftButton)
pump()
QTest.keyClick(win.viewport, QtCore.Qt.Key_Escape)
pump()
check("Escape puts it out too", win.editor.tool == "select"
      and not button.isChecked())
line_button = win.tool_buttons["line"]
# on its icon: the words under it open the list
icon = QtCore.QPoint(line_button.width() // 2, 12)
QTest.mouseClick(line_button, QtCore.Qt.LeftButton, pos=icon)
QTest.mouseClick(line_button, QtCore.Qt.LeftButton, pos=icon)
pump()
check("the same for Line", win.editor.tool == "select"
      and not line_button.isChecked())

print("#64 snapping onto a line")
sketch = win.editor.sketch
lid = sketch.add_line((0.0, 0.0), (40.0, 0.0))
tol = 8 * win.viewport.pixel_scale()
u, v = win.editor._snap(13.0, tol * 0.3)
check("near the line, away from its ends and middle: onto it",
      abs(v) < 1e-9 and abs(u - 13.0) < 1e-6, (u, v))
target = win.editor._snap_target(13.0, tol * 0.3)
check("and it is the line that is held to", target is not None
      and target[0] == "entity" and target[1] == lid, target)
u, v = win.editor._snap(0.0 + tol * 0.2, tol * 0.2)
check("near an end, the end still wins", (u, v) == (0.0, 0.0), (u, v))
win.finish_sketch()
pump()

print("#65 an appearance on one solid")
doc = win.document
one = PrimitiveFeature(kind="box", a="20", b="20", c="5")
two = PrimitiveFeature(kind="box", a="20", b="20", c="5")
two.operation = "new"
two.origin = ("40", "0", "0")
doc.add_feature(one)
doc.add_feature(two)
win.rebuild()
pump()
names = [b.name for b in doc.bodies]
check("two solids", len(names) == 2, names)
from inventcraft.ui.browser import ROLE_ID, ROLE_KIND  # noqa: E402
tree = win.browser
rows = [it for it in tree.findItems("", QtCore.Qt.MatchContains
                                    | QtCore.Qt.MatchRecursive)
        if it.data(0, ROLE_KIND) == "body"]
tree.clearSelection()
second = next(r for r in rows if r.data(0, ROLE_ID) == names[1])
second.setSelected(True)
before = doc.appearance
from inventcraft.core import materials  # noqa: E402
looks = list(materials.library().appearances) \
    if hasattr(materials.library(), "appearances") else ["Orange"]
look = "Orange" if "Orange" in looks else looks[0]
win.set_appearance(look)
pump()
check("the picked solid takes it", doc.body_appearances.get(names[1]) == look,
      doc.body_appearances)
check("the other keeps the part's", names[0] not in doc.body_appearances
      and doc.appearance == before, (doc.body_appearances, doc.appearance))
tree.clearSelection()
win.set_appearance(look)
pump()
check("nothing picked: the whole part", doc.appearance == look)

print("#60 and #53: a part edited in place")
import tempfile  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
work = tempfile.mkdtemp(prefix="ic_inplace_tree_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="30", b="20", c="10"))
cut = PrimitiveFeature(kind="cylinder", a="4", b="30", c="0")
cut.operation = "cut"
cut.name = "Bore"
part.add_feature(cut)
part.rebuild()
path_part = part.save(os.path.join(work, "block.icpart"))
asm = AssemblyDocument()
asm.place(path_part)
path_asm = asm.save(os.path.join(work, "holder.icasm"))
win.open_assembly(path_asm)
pump()
occ = win.assembly.occurrences[0]
win.edit_in_place(occ.id)
pump()
tree = win.assembly_ui.browser
tree.set_mode("modeling")
pump()
from inventcraft.ui.assembly_browser import ROLE_KIND as AK  # noqa: E402


def rows(kind):
    return [it for it in tree._all_items() if it.data(0, AK) == kind]


check("an Origin folder for the part", len(rows("part_origin")) == 1)
check("its three planes, three axes and centre",
      len(rows("part_plane")) == 3 and len(rows("part_axis")) == 3
      and len(rows("part_origin_point")) == 1)
win.assembly_ui.browser.part_plane_requested.emit("visible", "XY")
pump()
check("Visibility shows the part's XY plane",
      win.document.plane_visible("XY"))
ends = rows("part_end")
check("an End of Part", len(ends) == 1)
volume = lambda: __import__("inventcraft.core.kernel",  # noqa: E731
                            fromlist=["x"]).volume(win.document.shape)
full = volume()
tree.part_rollback_requested.emit(1)
pump()
check("rolled back above the bore: the block whole",
      win.document.rollback_index == 1 and volume() > full + 1,
      (win.document.rollback_index, volume(), full))
check("the bore is shown below the End of Part",
      [it.data(0, AK) for it in tree._all_items()
       if it.data(0, AK) in ("part_end", "feature")][-2:]
      == ["part_end", "feature"])
tree.part_rollback_requested.emit(-1)
pump()
check("rolled to the end again", win.document.rollback_index is None
      and abs(volume() - full) < 1e-6)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
