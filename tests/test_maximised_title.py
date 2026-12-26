"""Maximised, the title bar starts at the top of the screen, whichever way
the window was maximised: it used to slide off it by the width of the
resizing frame when Windows did it."""
import ctypes
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

if sys.platform != "win32":
    print("only on Windows")
    sys.exit(0)

from ctypes import wintypes  # noqa: E402

from PySide6 import QtCore, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
MAXIMIZE, MINIMIZE, RESTORE = 3, 6, 9
user = ctypes.windll.user32


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(ms=500):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


win = MainWindow()


def handle():
    return wintypes.HWND(int(win.winId()))


def tops():
    """The top of what is drawn, and of the window with its frame."""
    point, rect = wintypes.POINT(0, 0), wintypes.RECT()
    user.ClientToScreen(handle(), ctypes.byref(point))
    user.GetWindowRect(handle(), ctypes.byref(rect))
    return point.y, rect.top


def maximised(how):
    pump()
    inside, outside = tops()
    check("%s: the title bar is all on the screen" % how,
          user.IsZoomed(handle()) and inside >= 0 > outside,
          (inside, outside))


win.showMaximized()
pump(1000)
maximised("started maximised")
win.showNormal()
pump()
inside, outside = tops()
check("an ordinary window is drawn up to its own top", inside == outside,
      (inside, outside))
user.ShowWindow(handle(), MAXIMIZE)
maximised("maximised by Windows")
user.ShowWindow(handle(), RESTORE)
pump()
inside, outside = tops()
check("put back, it is again", inside == outside, (inside, outside))
user.ShowWindow(handle(), MINIMIZE)
pump()
user.ShowWindow(handle(), MAXIMIZE)
maximised("from the taskbar")

print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
