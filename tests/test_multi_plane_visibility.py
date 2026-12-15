"""Multi-select plane visibility and Alt+V in a part's model tree.

When several work planes at different altitudes (or origin planes) are selected
in the model browser, right-clicking and toggling Visible hides or shows every
selected plane together rather than only the clicked row, and Inventor's Alt+V
shortcut does the same from the keyboard.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                               # noqa: E402
from PySide6.QtTest import QTest                                    # noqa: E402

from inventcraft.core.features import WorkPlaneFeature              # noqa: E402
from inventcraft.ui import browser as browser_mod                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402
from inventcraft.ui.theme import C                                  # noqa: E402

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
    """Walk the model browser tree to locate an item by (ROLE_KIND, ROLE_ID)."""
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while stack:
        item = stack.pop()
        if (item.data(0, browser_mod.ROLE_KIND) == kind
                and item.data(0, browser_mod.ROLE_ID) == ident):
            return item
        for i in range(item.childCount()):
            stack.append(item.child(i))
    return None


def select_items(tree, items):
    tree.clearSelection()
    if items:
        tree.setCurrentItem(items[0], 0, QtCore.QItemSelectionModel.NoUpdate)
    for it in items:
        it.setSelected(True)
    app.processEvents()


def trigger_visible(tree, item):
    menu = tree.menu_for(item)
    if menu is None:
        return False
    for act in menu.actions():
        if act.text() == "Visible":
            act.trigger()
            return True
    return False


def visible_action(tree, item):
    menu = tree.menu_for(item)
    if menu is None:
        return None
    for act in menu.actions():
        if act.text() == "Visible":
            return act
    return None


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
settle(400)
win.new_document(prompt=False)
settle(300)

doc = win.document
tree = win.browser

# Create multiple work planes at different altitudes above XY
sta_planes = []
for alt in (10.0, 25.0, 40.0, 60.0):
    wp = WorkPlaneFeature(
        name="WP_STA_%d" % int(alt),
        base="XY",
        offset=str(alt),
    )
    doc.add_feature(wp)
    sta_planes.append(wp)

keep_wp = WorkPlaneFeature(
    name="WP_KEEP",
    base="XY",
    offset="80",
)
doc.add_feature(keep_wp)
win.rebuild()
settle(250)

check("all created work planes start visible",
      all(doc.plane_visible(w.name) for w in sta_planes)
      and doc.plane_visible(keep_wp.name))

# 1. Context-menu Visible on multi-selected work planes hides every selected one
sta_items = [find_tree_item(tree, "feature", w.id) for w in sta_planes]
check("all WP_STA_* planes are found in the model tree",
      all(it is not None for it in sta_items))
visible_icon_key = sta_items[0].icon(0).pixmap(16, 16).toImage()
select_items(tree, sta_items)

vis_act = visible_action(tree, sta_items[0])
check("context menu has Visible action", vis_act is not None)
if vis_act is not None:
    check("context menu Visible action shows Alt+V shortcut hint",
          vis_act.shortcut().toString() == "Alt+V"
          and vis_act.isShortcutVisibleInContextMenu(),
          (vis_act.shortcut().toString(),
           vis_act.isShortcutVisibleInContextMenu()))
    vis_act.trigger()
settle(150)
check("right-click Visible hides all selected WP_STA_* planes",
      all(not doc.plane_visible(w.name) for w in sta_planes),
      [(w.name, doc.plane_visible(w.name)) for w in sta_planes])
check("unselected WP_KEEP plane stays visible",
      doc.plane_visible(keep_wp.name))

# Hidden work plane rows are grayed out (both text and icon)
hidden_item = find_tree_item(tree, "feature", sta_planes[0].id)
keep_item = find_tree_item(tree, "feature", keep_wp.id)
check("hidden work plane row has dimmed text color",
      hidden_item.foreground(0).color().name().lower()
      == C.tree_hidden.lower(),
      (hidden_item.foreground(0).color().name(), C.tree_hidden))
check("hidden work plane row has grayed-out icon",
      hidden_item.icon(0).pixmap(16, 16).toImage() != visible_icon_key)
check("hidden work plane row has no (hidden) text suffix",
      "(hidden)" not in hidden_item.text(0), hidden_item.text(0))
check("visible work plane row keeps normal text color",
      keep_item.foreground(0).color().name().lower() == C.text.lower(),
      (keep_item.foreground(0).color().name(), C.text))

# 2. Context-menu Visible again shows all selected planes together
sta_items = [find_tree_item(tree, "feature", w.id) for w in sta_planes]
select_items(tree, sta_items)
trigger_visible(tree, sta_items[-1])
settle(150)
check("right-click Visible again shows all selected WP_STA_* planes",
      all(doc.plane_visible(w.name) for w in sta_planes),
      [(w.name, doc.plane_visible(w.name)) for w in sta_planes])

# 3. Alt+V shortcut hides all selected planes and shows them again
win.activateWindow()
tree.setFocus()
sta_items = [find_tree_item(tree, "feature", w.id) for w in sta_planes]
select_items(tree, sta_items)
settle(100)

QTest.keyClick(tree, QtCore.Qt.Key_V, QtCore.Qt.AltModifier)
settle(150)
check("Alt+V hides all selected WP_STA_* planes",
      all(not doc.plane_visible(w.name) for w in sta_planes)
      and doc.plane_visible(keep_wp.name),
      [(w.name, doc.plane_visible(w.name)) for w in sta_planes])

sta_items = [find_tree_item(tree, "feature", w.id) for w in sta_planes]
select_items(tree, sta_items)
QTest.keyClick(tree, QtCore.Qt.Key_V, QtCore.Qt.AltModifier)
settle(150)
check("Alt+V again shows all selected WP_STA_* planes",
      all(doc.plane_visible(w.name) for w in sta_planes),
      [(w.name, doc.plane_visible(w.name)) for w in sta_planes])

# 4. Mixed selection of origin plane (XY) + work plane (WP_STA_10) with Alt+V
doc.set_plane_visible("XY", True)
win._refresh_trees()
settle(100)
xy_item = find_tree_item(tree, "plane", "XY")
wp0_item = find_tree_item(tree, "feature", sta_planes[0].id)
check("origin plane XY found in tree", xy_item is not None)
if xy_item is not None and wp0_item is not None:
    select_items(tree, [xy_item, wp0_item])
    QTest.keyClick(tree, QtCore.Qt.Key_V, QtCore.Qt.AltModifier)
    settle(150)
    check("Alt+V hides mixed selection of origin plane and work plane",
          not doc.plane_visible("XY")
          and not doc.plane_visible(sta_planes[0].name),
          (doc.plane_visible("XY"), doc.plane_visible(sta_planes[0].name)))

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
