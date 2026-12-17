"""Creating a new work plane must not force hidden planes visible.

When starting the Plane tool (start_work_plane) or any Plane option
(PartWorkPick.start), only planes that are currently visible or currently
selected in the Model Tree are shown in the viewport plane picker.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.core.features import WorkPlaneFeature              # noqa: E402
from inventcraft.ui import browser as browser_mod                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def settle(ms=200):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def find_tree_item(tree, kind, ident):
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while stack:
        item = stack.pop()
        if (item.data(0, browser_mod.ROLE_KIND) == kind
                and item.data(0, browser_mod.ROLE_ID) == ident):
            return item
        for i in range(item.childCount()):
            stack.append(item.child(i))
    return None


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle(400)
win.new_document(prompt=False)
settle(300)

doc = win.document
vp = win.viewport
tree = win.browser

wp_a = WorkPlaneFeature(name="WP_A", base="XY", offset="15")
wp_b = WorkPlaneFeature(name="WP_B", base="XY", offset="35")
doc.add_feature(wp_a)
doc.add_feature(wp_b)
win.rebuild()
settle(200)

# Hide EVERY plane (origin + work planes)
for name in ("XY", "XZ", "YZ", wp_a.name, wp_b.name):
    doc.set_plane_visible(name, False)
win._draw_visible_planes()
win._refresh_trees()
tree.clearSelection()
settle(150)

# 1. All hidden, nothing selected -> neither tool shows any planes
win.start_work_plane()
settle(150)
check("start_work_plane shows no planes when all are hidden",
      not vp._plane_picker, list(vp._plane_picker))
win._end_plane_tool()
settle(100)

win.work_pick.start("plane", "offset")
settle(150)
check("work_pick offset shows no planes when all are hidden",
      not vp._plane_picker, list(vp._plane_picker))
win.work_pick.cancel(quiet=True)
settle(100)

# 2. Only visible plane (WP_A) appears when WP_A is visible and others hidden
doc.set_plane_visible(wp_a.name, True)
win._draw_visible_planes()
win._refresh_trees()
tree.clearSelection()
settle(150)

win.start_work_plane()
settle(150)
check("start_work_plane shows only the visible plane (WP_A)",
      set(vp._plane_picker.keys()) == {wp_a.name}, list(vp._plane_picker))
win._end_plane_tool()
settle(100)

win.work_pick.start("plane", "offset")
settle(150)
check("work_pick offset shows only the visible plane (WP_A)",
      set(vp._plane_picker.keys()) == {wp_a.name}, list(vp._plane_picker))
win.work_pick.cancel(quiet=True)
settle(100)

# 3. All hidden again, but WP_B is selected in the tree -> only WP_B appears
doc.set_plane_visible(wp_a.name, False)
win._draw_visible_planes()
win._refresh_trees()
settle(100)

wp_b_item = find_tree_item(tree, "feature", wp_b.id)
check("WP_B found in model tree", wp_b_item is not None)
if wp_b_item is not None:
    tree.clearSelection()
    wp_b_item.setSelected(True)
    tree.setCurrentItem(wp_b_item, 0, QtCore.QItemSelectionModel.NoUpdate)
    settle(100)

    win.start_work_plane()
    settle(150)
    check("start_work_plane shows the hidden plane selected in the tree",
          set(vp._plane_picker.keys()) == {wp_b.name}, list(vp._plane_picker))
    win._end_plane_tool()
    settle(100)

    tree.clearSelection()
    wp_b_item.setSelected(True)
    tree.setCurrentItem(wp_b_item, 0, QtCore.QItemSelectionModel.NoUpdate)
    settle(100)

    win.work_pick.start("plane", "offset")
    settle(150)
    check("work_pick offset shows the hidden plane selected in the tree",
          set(vp._plane_picker.keys()) == {wp_b.name}, list(vp._plane_picker))
    win.work_pick.cancel(quiet=True)

# 4. WorkPlaneDialog shows a draggable 3D arrow when creating and editing
win.new_feature(WorkPlaneFeature, name="WP_New", base="XY", offset="12")
settle(200)
dlg = win._active_dialog
check("new WorkPlaneDialog installs a 3D drag handle on the viewport",
      dlg is not None and vp.drag_handle is not None
      and bool(getattr(dlg, "_handle_drawn", [])),
      (type(dlg).__name__ if dlg else None, vp.drag_handle))
if dlg is not None and hasattr(dlg, "_handle_started"):
    dlg._handle_started(12.0)
    dlg._handle_moved(27.5)
    dlg._handle_finished(27.5)
    settle(200)
    check("dragging new plane arrow updates offset field and feature live",
          abs(dlg.offset.value() - 27.5) < 1e-3
          and abs(doc.planes["WP_New"].origin[2] - 27.5) < 1e-3,
          (dlg.offset.value(),
           doc.planes["WP_New"].origin if "WP_New" in doc.planes else None))
    # Dragging across 0 flips the offset direction cleanly
    dlg._handle_started(27.5)
    dlg._handle_moved(-10.0)
    dlg._handle_finished(-10.0)
    settle(200)
    check("dragging arrow past zero flips the plane to the other side",
          dlg.flip.isChecked() and abs(dlg.offset.value() - 10.0) < 1e-3
          and abs(doc.planes["WP_New"].origin[2] - (-10.0)) < 1e-3,
          (dlg.flip.isChecked(), dlg.offset.value(),
           doc.planes["WP_New"].origin if "WP_New" in doc.planes else None))
    dlg.accept()
    settle(150)
    check("closing WorkPlaneDialog removes the drag handle",
          vp.drag_handle is None and not getattr(dlg, "_handle_drawn", []))

# Editing an existing work plane also shows and drags the 3D arrow
from PySide6 import QtGui
from inventcraft.ui.theme import C

win.edit_feature(wp_a.id)
settle(200)
edlg = win._active_dialog
check("editing WorkPlaneDialog installs a 3D drag handle",
      edlg is not None and vp.drag_handle is not None
      and bool(getattr(edlg, "_handle_drawn", [])))
if edlg is not None and hasattr(edlg, "_handle_started"):
    check("idle arrow uses C.annotation colour",
          edlg._handle_color == C.annotation, edlg._handle_color)
    edlg._handle_hover_changed(True)
    check("hovered arrow changes colour to C.sketch_hover",
          edlg._handle_color == C.sketch_hover, edlg._handle_color)
    edlg._handle_hover_changed(False)

    # Dragging changes colour to C.sketch_picked and does NOT trigger full
    # document rebuilds on every move (only once on release).
    rebuild_count = [0]
    orig_rebuild = win.rebuild

    def _counted_rebuild(*args, **kwargs):
        rebuild_count[0] += 1
        return orig_rebuild(*args, **kwargs)

    win.rebuild = _counted_rebuild
    try:
        edlg._handle_started(15.0)
        check("clicked/dragged arrow changes colour to C.sketch_picked",
              edlg._handle_color == C.sketch_picked, edlg._handle_color)
        edlg._handle_moved(30.0)
        settle(50)
        edlg._handle_moved(42.0)
        settle(50)
        check("dragging uses lightweight preview with zero full rebuilds mid-drag",
              rebuild_count[0] == 0 and bool(edlg._handle_preview_drawn),
              (rebuild_count[0], len(edlg._handle_preview_drawn)))
        edlg._handle_finished(42.0)
        settle(150)
        check("releasing arrow rebuilds once and returns colour to idle",
              rebuild_count[0] == 1 and edlg._handle_color == C.annotation
              and not edlg._handle_preview_drawn,
              (rebuild_count[0], edlg._handle_color, edlg._handle_preview_drawn))
    finally:
        win.rebuild = orig_rebuild

    check("dragging arrow while editing updates offset and 3D plane live",
          abs(edlg.offset.value() - 42.0) < 1e-3
          and abs(doc.planes[wp_a.name].origin[2] - 42.0) < 1e-3,
          (edlg.offset.value(), doc.planes[wp_a.name].origin))

    # Missed mouseReleaseEvent safeguard: if a mouse move arrives with no left
    # button held while a handle drag is active, the viewport ends the drag
    # immediately so the offset stops following the cursor.
    axis, tip = edlg._handle_tip()
    vp.begin_axis_drag(axis[0], axis[1])
    vp._axis_is_handle = True
    edlg._handle_started(42.0)
    move_pos = QtCore.QPointF(vp.width() * 0.5, vp.height() * 0.5)
    move_evt = QtGui.QMouseEvent(
        QtCore.QEvent.MouseMove, move_pos, move_pos,
        QtCore.Qt.NoButton, QtCore.Qt.NoButton, QtCore.Qt.NoModifier)
    vp.mouseMoveEvent(move_evt)
    settle(100)
    released_offset = edlg.offset.value()
    check("mouse move without LeftButton ends handle drag instead of sticking",
          not vp.axis_dragging and not edlg._handle_dragging,
          (vp.axis_dragging, edlg._handle_dragging))
    # Subsequent moves must not change the offset
    move_pos2 = QtCore.QPointF(vp.width() * 0.25, vp.height() * 0.25)
    move_evt2 = QtGui.QMouseEvent(
        QtCore.QEvent.MouseMove, move_pos2, move_pos2,
        QtCore.Qt.NoButton, QtCore.Qt.NoButton, QtCore.Qt.NoModifier)
    vp.mouseMoveEvent(move_evt2)
    settle(50)
    check("after release, moving mouse does not change offset",
          abs(edlg.offset.value() - released_offset) < 1e-6,
          (released_offset, edlg.offset.value()))

    edlg.reject()
    settle(150)

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
