"""Inline tree renaming (no modal popup) across Part, Assembly, CAM, and Drawing trees.

Choosing Rename from the context menu or pressing F2 opens an inline editor
right on the tree row, seeded with the clean name (without display suffixes),
commits on Enter, and cancels cleanly on Escape.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

from inventcraft.core.assembly import AssemblyDocument              # noqa: E402
from inventcraft.core.cam import CamDocument, PlacedPart            # noqa: E402
from inventcraft.core.document import Document                      # noqa: E402
from inventcraft.core.drawing import DrawingDocument                # noqa: E402
from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui import assembly_browser as asm_mod              # noqa: E402
from inventcraft.ui import browser as browser_mod                   # noqa: E402
from inventcraft.ui import cam_browser as cam_mod                   # noqa: E402
from inventcraft.ui import drawing_browser as dwg_mod               # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=150):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def find_item(tree, kind_role, id_role, kind, ident):
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while stack:
        item = stack.pop()
        if item.data(0, kind_role) == kind and item.data(0, id_role) == ident:
            return item
        for i in range(item.childCount()):
            stack.append(item.child(i))
    return None


def active_line_edit(tree):
    """Return the inline QLineEdit currently open inside ``tree``, if any."""
    for child in tree.viewport().findChildren(QtWidgets.QLineEdit):
        if child.isVisible():
            return child
    return None


def type_and_finish(editor, text, accept=True):
    editor.setText(text)
    key = QtCore.Qt.Key_Return if accept else QtCore.Qt.Key_Escape
    QTest.keyClick(editor, key)
    settle(120)


# Fail fast if any modal QInputDialog pops up while testing inline rename
popups = []
_orig_get_text = QtWidgets.QInputDialog.getText


def _trap_input_dialog(*args, **kwargs):
    popups.append(args)
    return ("", False)


QtWidgets.QInputDialog.getText = staticmethod(_trap_input_dialog)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle(400)
win.new_document(prompt=False)
settle(250)

# ===================================================================== Part
print("Part ModelBrowser inline rename")
doc = win.document
tree = win.browser
box = PrimitiveFeature(kind="box", name="Box1", a="30", b="20", c="10")
doc.add_feature(box)
doc.model_states.create(doc, "Heavy")
win.rebuild()
settle(200)

feat_item = find_item(tree, browser_mod.ROLE_KIND, browser_mod.ROLE_ID,
                      "feature", box.id)
check("feature row found in part tree", feat_item is not None)
tree.setCurrentItem(feat_item)
menu = tree.menu_for(feat_item)
rename_act = next((a for a in menu.actions()
                   if a.text().startswith("Rename")), None)
check("context menu has Rename action without ellipsis",
      rename_act is not None and rename_act.text() == "Rename",
      rename_act.text() if rename_act else None)
if rename_act is not None:
    rename_act.trigger()
    settle(100)
ed = active_line_edit(tree)
check("triggering Rename opens an inline editor without a popup",
      ed is not None and not popups, (ed, popups))
if ed is not None:
    type_and_finish(ed, "Base Plate", accept=True)
    check("Enter commits inline feature rename",
          doc.feature(box.id).name == "Base Plate",
          doc.feature(box.id).name)

# Escape cancels inline rename without changing the name
feat_item = find_item(tree, browser_mod.ROLE_KIND, browser_mod.ROLE_ID,
                      "feature", box.id)
tree.setCurrentItem(feat_item)
tree.setFocus()
QTest.keyClick(tree, QtCore.Qt.Key_F2)
settle(100)
ed = active_line_edit(tree)
check("F2 opens inline editor on selected feature", ed is not None)
if ed is not None:
    type_and_finish(ed, "Should Not Stick", accept=False)
    check("Escape cancels inline rename",
          doc.feature(box.id).name == "Base Plate",
          doc.feature(box.id).name)

# Model state inline rename (with F2, verifying clean name without '(active)')
state_item = find_item(tree, browser_mod.ROLE_KIND, browser_mod.ROLE_ID,
                       "state", "Heavy")
check("model state row found in part tree", state_item is not None)
if state_item is not None:
    tree.setCurrentItem(state_item)
    QTest.keyClick(tree, QtCore.Qt.Key_F2)
    settle(100)
    ed = active_line_edit(tree)
    check("F2 opens inline editor on non-Primary model state", ed is not None)
    if ed is not None:
        type_and_finish(ed, "Light", accept=True)
        check("model state renamed inline",
              "Light" in doc.model_states.names(), doc.model_states.names())

# Solid body inline rename
body_name = doc.bodies[0].name
body_item = find_item(tree, browser_mod.ROLE_KIND, browser_mod.ROLE_ID,
                      "body", body_name)
check("solid body row found in part tree", body_item is not None)
if body_item is not None:
    tree.setCurrentItem(body_item)
    QTest.keyClick(tree, QtCore.Qt.Key_F2)
    settle(100)
    ed = active_line_edit(tree)
    check("F2 opens inline editor on solid body", ed is not None)
    if ed is not None:
        type_and_finish(ed, "Main Body", accept=True)
        check("solid body renamed inline",
              doc.solid_label(body_name) == "Main Body",
              doc.solid_label(body_name))

# ================================================================= Assembly
print("AssemblyBrowser inline rename")
W = tempfile.mkdtemp(prefix="ic_inline_ren_")
part_doc = Document()
part_doc.add_feature(PrimitiveFeature(kind="box", a="10", b="10", c="10"))
part_doc.rebuild()
part_path = part_doc.save(os.path.join(W, "block"))
asm = AssemblyDocument()
asm.path = os.path.join(W, "asm.icasm")
asm.save(asm.path)
win.open_path(asm.path)
settle(250)
win.assembly_ui.place_library_file(part_path)
settle(250)
occ = win.assembly.occurrences[0]
atree = win.assembly_ui.browser
occ_item = find_item(atree, asm_mod.ROLE_KIND, asm_mod.ROLE_ID,
                     "occurrence", occ.id)
check("occurrence row found in assembly tree", occ_item is not None)
if occ_item is not None:
    atree.setCurrentItem(occ_item)
    atree.setFocus()
    QTest.keyClick(atree, QtCore.Qt.Key_F2)
    settle(100)
    ed = active_line_edit(atree)
    check("F2 opens inline editor on assembly occurrence",
          ed is not None and not popups, (ed, popups))
    if ed is not None:
        type_and_finish(ed, "Bracket_A", accept=True)
        check("assembly occurrence renamed inline",
              occ.label == "Bracket_A", occ.label)

# ====================================================================== CAM
print("CamBrowser inline rename")
cam_doc = CamDocument()
placed = PlacedPart(id=1, name="Plate_1")
cam_doc.parts.append(placed)
ctree = cam_mod.CamBrowser()
ctree.resize(300, 400)
ctree.show()
ctree.set_document(cam_doc)
settle(100)
cam_renamed = []
ctree.part_rename_requested.connect(lambda pid, name: cam_renamed.append((pid, name)))
citem = find_item(ctree, cam_mod.ROLE_KIND, cam_mod.ROLE_ID, "part", 1)
check("part row found in CAM tree", citem is not None)
if citem is not None:
    ctree.setCurrentItem(citem)
    ctree.setFocus()
    QTest.keyClick(ctree, QtCore.Qt.Key_F2)
    settle(100)
    ed = active_line_edit(ctree)
    check("F2 opens inline editor on CAM part",
          ed is not None and not popups, (ed, popups))
    if ed is not None:
        type_and_finish(ed, "Side_Panel", accept=True)
        check("CAM part emits part_rename_requested inline",
              cam_renamed == [(1, "Side_Panel")], cam_renamed)
ctree.close()

# ================================================================== Drawing
print("DrawingBrowser inline rename")
ddoc = DrawingDocument()
sheet = ddoc.add_sheet("A3")
sheet.name = "Sheet:1"
dtree = dwg_mod.DrawingBrowser(None)
dtree.resize(300, 400)
dtree.show()
dtree.set_document(ddoc)
settle(100)
sheet_renamed = []
if hasattr(dtree, "sheet_rename_requested"):
    dtree.sheet_rename_requested.connect(
        lambda sid, name: sheet_renamed.append((sid, name)))
sitem = find_item(dtree, dwg_mod.ROLE_KIND, dwg_mod.ROLE_ID, "sheet", sheet.id)
check("sheet row found in drawing tree", sitem is not None)
if sitem is not None:
    dtree.setCurrentItem(sitem)
    dtree.setFocus()
    QTest.keyClick(dtree, QtCore.Qt.Key_F2)
    settle(100)
    ed = active_line_edit(dtree)
    check("F2 opens inline editor on drawing sheet",
          ed is not None and not popups, (ed, popups))
    if ed is not None:
        type_and_finish(ed, "Cover Sheet", accept=True)
        check("drawing sheet emits sheet_rename_requested inline",
              sheet_renamed == [(sheet.id, "Cover Sheet")], sheet_renamed)
dtree.close()

check("no modal QInputDialog popups were opened", not popups, popups)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
