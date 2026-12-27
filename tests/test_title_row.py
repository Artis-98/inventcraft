"""The title row left with room to drag the window by: the search folded
behind its arrow, the material and its look a ball each for who asks, and
the quick access buttons that are on the ribbon too kept in the row's own menu."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtTest, QtWidgets  # noqa: E402

from inventcraft.core import prefs  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def pump(ms=60):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win = MainWindow()
win.resize(1100, 700)
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature(kind="box", a="20", b="20", c="20"))
win.rebuild()
pump(200)
row, bar = win.ribbon, win.material_bar
search = win.command_search

print("the search")
check("starts folded", search.isHidden() and search.arrow.isVisible())
win.find_command()
pump()
check("Ctrl+F opens it for one search", search.isVisible())
QtTest.QTest.keyClick(search, QtCore.Qt.Key_Escape)
pump(400)
check("and it folds again after", search.isHidden())
search.arrow.click()
pump(400)
check("the arrow opens it to stay", search.isVisible()
      and prefs.prefs().search_open)
check("which the settings keep", prefs.Preferences.from_dict(
    prefs.prefs().to_dict()).search_open is True)
search.arrow.click()
pump()
check("and folds it", search.isHidden() and not prefs.prefs().search_open)

print("the material and its look")
check("with their names, as Inventor has them", not prefs.prefs().balls_only
      and not bar.material.ball_only and bar.width() > 200
      and not bar.material.ball.isNull(), bar.width())
from inventcraft.ui.prefs_ui import PreferencesDialog  # noqa: E402
options = PreferencesDialog(win)
options.balls_box.setChecked(True)
options.accept()
win._preferences_applied()
pump()
check("balls without them is a setting, which is kept",
      prefs.prefs().balls_only and bar.material.ball_only
      and prefs.Preferences.from_dict(prefs.prefs().to_dict()).balls_only)
check("a ball each, no wider", bar.width() < 100
      and not bar.material.ball.isNull()
      and not bar.appearance.ball.isNull(), bar.width())


def middle(picker):
    image = picker.ball.toImage()
    return image.pixelColor(image.width() // 2, image.height() // 2).name()


win.set_material("Steel, Mild")
pump()
steel = middle(bar.material)
check("the look is the material's while none is chosen",
      middle(bar.appearance) == steel)
win.set_appearance("Powder Coat, RAL 3020")
pump()
check("a look of its own changes that ball only",
      middle(bar.appearance) != steel and middle(bar.material) == steel)
check("each says what it is", "Steel, Mild" in bar.material.toolTip()
      and "RAL 3020" in bar.appearance.toolTip(),
      (bar.material.toolTip(), bar.appearance.toolTip()))
bar.material.showPopup()
check("the list is wide enough for the names",
      bar.material.count() > 10 and bar.material.view().width() >= 240,
      bar.material.view().width())
bar.material.hidePopup()

print("the quick access buttons")
menu = win.quick_menu()
ticks = {a.text(): a for a in menu.actions() if a.isCheckable()}
check("all in the menu, those on the row ticked", len(ticks) == 10
      and ticks["Save"].isChecked() and not ticks["Measure"].isChecked(),
      list(ticks))
check("with the two browsers and Adjust after them",
      [a.text() for a in menu.actions()][-3:]
      == ["Material Browser", "Appearance Browser", "Adjust"])
ticks["Measure"].setChecked(True)
ticks["Undo"].setChecked(False)
pump()
shown = [k for k, _n, on in row.quick_buttons() if on]
check("a tick puts one on the row, and off it", "measure" in shown
      and "undo" not in shown, shown)
back = prefs.Preferences.from_dict(prefs.prefs().to_dict())
check("and the settings keep it", "undo" in back.quick_off
      and "measure" not in back.quick_off, back.quick_off)
row.set_quick_off([k for k, _n, _on in row.quick_buttons()])
check("no separator is left between nothing", not any(
    not row.quick_access.itemAt(i).widget().isHidden()
    for i in range(row.quick_access.count())))
row.set_quick_off(prefs.QUICK_OFF)
pump()

if win._custom_frame:
    print("moving the window")
    from inventcraft.ui import frame
    free = sum(win.title_hit(row.qat_bar.mapToGlobal(QtCore.QPoint(x, 16)))
               == frame.HT_CAPTION for x in range(row.qat_bar.width()))
    check("over half of the row drags it, even in a small window",
          free > row.qat_bar.width() / 2, (free, row.qat_bar.width()))

print("\n%s" % ("all passed" if not FAILS else "FAILED: %s" % FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
