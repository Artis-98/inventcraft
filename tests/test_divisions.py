"""The lines between the parts of the window: under the ribbon, between its
groups, and in the status bar, in every scheme."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402,F401

from PySide6 import QtGui, QtWidgets                                # noqa: E402

from inventcraft.ui import theme                                    # noqa: E402
from inventcraft.ui.ribbon import Ribbon, RibbonPanel               # noqa: E402

failures = []


def check(name, ok, got=None):
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", name,
                          "" if ok or got is None else "  (%s)" % (got,)))
    if not ok:
        failures.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
app.setStyle("Fusion")
for key in theme.THEMES:
    theme.set_theme(key)
    app.setStyleSheet(theme.stylesheet())
    win = QtWidgets.QMainWindow()
    ribbon = Ribbon(win)
    tab = ribbon.add_tab("One")
    tab.add_panel("First").add_big("plane", "Plane")
    tab.add_panel("Second").add_big("plane", "Plane")
    win.setMenuWidget(ribbon)
    note = QtWidgets.QLabel("Ready")
    win.statusBar().addWidget(note)
    win.resize(900, 400)
    win.show()
    ribbon.show_tab("One")
    for _ in range(6):
        app.processEvents()
    image = ribbon.grab().toImage()
    ground = QtGui.QColor(theme.C.ribbon).name()
    x, y = image.width() - 40, image.height() - 1
    check("%s: a line under the ribbon" % key,
          image.pixelColor(x, y).name() != ground
          and image.pixelColor(x, y - 5).name() == ground,
          (image.pixelColor(x, y).name(), ground))
    first = tab.findChildren(RibbonPanel)[0].grab().toImage()
    check("%s: one between its groups" % key, first.pixelColor(
        first.width() - 1, first.height() // 2).name() != ground)
    bar = win.statusBar().grab().toImage()
    k = bar.width() / float(win.statusBar().width())
    inside = bar.pixelColor(int((note.x() + 1) * k),
                            int((note.y() + 1) * k)).name()
    beside = bar.pixelColor(bar.width() // 2, bar.height() // 2).name()
    check("%s: no patch behind the status bar's words" % key,
          inside == beside, (inside, beside))
    win.close()

print("%d failure(s)" % len(failures))
sys.stdout.flush()
os._exit(1 if failures else 0)
