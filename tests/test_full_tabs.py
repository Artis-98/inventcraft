"""More tabs than fit: their names can still be read, and the arrows that go
through them are clear of the tabs' X."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                        # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.doctabs import DocumentTabs                     # noqa: E402
from inventcraft.ui.theme import C                                  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


NAMES = ["Mould base, lower half", "Plate", "Long guide pin", "Mould",
         "Cavity", "Ejector", "Bush", "Drawing of the cavity", "Spring",
         "Side support, right hand"]


def arrows():
    return [b for b in tabs.findChildren(QtWidgets.QToolButton)
            if b.objectName().startswith("Scroll")]


tabs = DocumentTabs()
tabs.show()


def fill(wide, current):
    tabs.setFixedWidth(wide)
    tabs.reset([{"key": "d%d" % i, "title": n, "type": "part"}
                for i, n in enumerate(NAMES)], "d%d" % current)
    app.processEvents()


def room(index):
    """What a tab leaves for its name, its own trimmings aside."""
    metrics = tabs.fontMetrics()
    extra = tabs.tabSizeHint(index).width() \
        - metrics.horizontalAdvance(tabs.tabText(index))
    return tabs.tabRect(index).width() - extra


print("names")
fill(500, 1)
metrics = tabs.fontMetrics()
short = [tabs.tabText(i) for i in range(tabs.count())
         if room(i) < min(metrics.horizontalAdvance(tabs.tabText(i)),
                          metrics.horizontalAdvance("Mould base"))]
check("ten letters of each are there, or all it has", not short, short)
check("cut at the end, which keeps the start",
      tabs.elideMode() == QtCore.Qt.ElideRight)

print("the arrows")


def showing_through():
    """Whether anything but the strip's own colour is at an arrow's sides,
    where the arrow itself does not reach."""
    picture = tabs.grab()
    seen, scale = picture.toImage(), picture.devicePixelRatio()
    plain = QtGui.QColor(C.ribbon_tab).lightness()
    for arrow in arrows():
        if not arrow.isVisible():
            continue
        box = arrow.geometry()
        for y in range(box.top() + 6, box.bottom() - 5):
            for x in (box.left() + 1, box.left() + 2, box.right() - 2):
                at = seen.pixelColor(int(x * scale), int(y * scale))
                if abs(at.lightness() - plain) > 25:
                    return True
    return False


under = []
for wide in range(300, 700, 20):
    for current in (0, 3, 6, 9):
        fill(wide, current)
        if showing_through():
            under.append((wide, current))
check("are there", all(a.isVisible() for a in arrows())
      and len(arrows()) == 2)
check("and no tab's X shows through them, at any width", not under, under)
fill(3000, 0)
check("gone when everything fits",
      not any(a.isVisible() for a in arrows()))
check("with every name whole", all(
    room(i) >= tabs.fontMetrics().horizontalAdvance(tabs.tabText(i))
    or tabs.tabRect(i).width() >= 250 for i in range(tabs.count())))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
