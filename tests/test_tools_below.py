"""The title bar's buttons in a row of their own under it, for who asks:
the title bar is then free from end to end to move the window by."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.core import prefs  # noqa: E402
from inventcraft.ui import frame  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.prefs_ui import PreferencesDialog  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=250):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump(600)
win.new_document(prompt=False)          # what the settings repaint is there
pump(600)
ribbon, mine = win.ribbon, prefs.prefs()


def top(widget):
    return widget.mapTo(win, QtCore.QPoint(0, 0)).y()


def free():
    """How much of the title bar moves the window."""
    y = ribbon.title_bar.mapToGlobal(
        QtCore.QPoint(0, ribbon.title_bar.height() // 2)).y()
    left = win.mapToGlobal(QtCore.QPoint(0, 0)).x()
    at = range(4, win.width(), 8)
    return sum(win.title_hit(QtCore.QPoint(left + x, y)) == frame.HT_CAPTION
               for x in at) / len(at)


check("off until asked for", not mine.tools_below
      and ribbon.title_bar is ribbon.qat_bar)
high = ribbon.height()
if not win._custom_frame:
    mine.tools_below = True
    win._place_tools()
    check("off Windows the system's title bar is there, and nothing moves",
          ribbon.title_bar is ribbon.qat_bar)
else:
    before = free()
    mine.tools_below = True
    win._preferences_applied()
    pump()
    check("asked for, the buttons are a row under the title",
          top(win.qat_undo) >= top(ribbon.document_label)
          + ribbon.title_bar.height(),
          (top(win.qat_undo), top(ribbon.document_label)))
    check("  the search with them, or the arrow it is folded behind",
          win.command_search.arrow.isVisible()
          and top(win.command_search.arrow) >= 32)
    check("  the tabs still under both", top(ribbon.strip)
          > top(win.qat_undo))
    check("  one row more, and no more than that",
          ribbon.height() - high == 32, ribbon.height() - high)
    check("the window's own buttons stay in the title bar, at its end",
          ribbon.window_buttons.isVisible()
          and top(ribbon.window_buttons) == 0
          and ribbon.window_buttons.mapTo(
              win, ribbon.window_buttons.rect().topRight()).x()
          >= win.width() - 2)
    middle = ribbon.document_label.geometry().center().x()
    check("the title is in the middle", ribbon.document_label.isVisible()
          and abs(middle - win.width() / 2) < 3, middle)
    check("the title bar moves the window nearly from end to end",
          free() > 0.85 > before, (before, free()))
    button = win.qat_undo
    check("a button under it does not",
          win.title_hit(button.mapToGlobal(button.rect().center()))
          == frame.HT_CLIENT)
    size = win.size()
    for wide, tall in ((800, 600), (3840, 2160)):
        win.resize(wide, tall)
        pump(400)
        across = sorted(
            (c.x(), c.x() + c.width()) for c in ribbon.qat_bar.findChildren(
                QtWidgets.QWidget, options=QtCore.Qt.FindDirectChildrenOnly)
            if c.isVisible())
        check("%d wide: the title whole, the bar free" % win.width(),
              ribbon.document_label.text() == ribbon._title_text
              and free() > 0.8, (ribbon.document_label.text(), free()))
        check("  and nothing over another, or past the edge",
              all(b[0] >= a[1] - 1 for a, b in zip(across, across[1:]))
              and across[-1][1] <= win.width() + 1, across)
    win.resize(size)
    pump(400)
    mine.tools_below = False
    win._preferences_applied()
    pump()
    check("switched off, all is one row again", ribbon.height() == high
          and top(win.qat_undo) < 32 and top(ribbon.logo) < 32
          and ribbon.logo.x() < button.x(), (ribbon.height(), high))
    check("  with the same room to move it by", abs(free() - before) < 0.02,
          (before, free()))

mine.tools_below = False
dialog = PreferencesDialog()
dialog.tools_below_box.setChecked(True)
dialog.gather()
check("the settings window sets it", dialog.prefs.tools_below)
check("and it is kept", prefs.Preferences.from_dict(
    dialog.prefs.to_dict()).tools_below)

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
