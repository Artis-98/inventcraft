"""The arrow of a button with a list stands by its caption, as Inventor's:
after the last line, or under a caption of one.  A press on it opens the
list, as one on the words over it does; the icon is the command.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets                    # noqa: E402
from PySide6.QtTest import QTest                                  # noqa: E402

from inventcraft.ui import theme                                      # noqa: E402
from inventcraft.ui.ribbon import (                                   # noqa: E402
    RibbonButton, RibbonSmallButton, RibbonSplitButton)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyleSheet(theme.stylesheet())
host = QtWidgets.QWidget()
row = QtWidgets.QHBoxLayout(host)


def listed(button):
    button.setMenu(QtWidgets.QMenu(button))
    button.menu().addAction("One")
    button.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)
    return button


two = listed(RibbonButton("sketch", "Start\n2D Sketch"))
one = listed(RibbonButton("sketch", "Plane"))
small = listed(RibbonSmallButton("sketch", "Section View"))
bare = RibbonSplitButton([("line", "sketch", "Line", ""),
                          ("mid", "sketch", "Line", "Midpoint")])
long = RibbonButton("sketch", "Arredondamento")
for button in (two, one, small, bare, long):
    row.addWidget(button)
host.show()
app.processEvents()

_, x, _ = two._words_at()[0][-1]
ends = x + two.fontMetrics().horizontalAdvance("2D Sketch")
gap = two.arrow_at().x() - two.ARROW - ends
check("just after the last line", 2 <= gap <= 8, gap)
check("inside the button", two.arrow_at().x() + two.ARROW < two.width())
for name, button in (("a caption of one line", one), ("an empty second", bare)):
    check(name + " has it underneath, in the middle",
          abs(button.arrow_at().x() - button.width() / 2.0) <= 1
          and button.arrow_at().y() > button.height() * 0.75,
          button.arrow_at())
check("no caption is left off", not any(
    b.squeezed() for b in (two, one, small, bare, long)),
    [(b.text(), b.width(), b.sizeHint().width(), b.maximumWidth())
     for b in (two, one, small, bare, long) if b.squeezed()])

for name, button in (("large", two), ("one line", one), ("small", small)):
    ran, opened = [], []
    button.clicked.connect(lambda _=False, r=ran: r.append(1))
    button.showMenu = lambda o=opened: o.append(1)
    QTest.mouseClick(button, QtCore.Qt.LeftButton,
                     pos=button.arrow_at().toPoint())
    check(name + ": the arrow opens the list, no more",
          (ran, opened) == ([], [1]), (ran, opened))
    # the last where the style would keep a strip for its own arrow
    side = 10 if button is small else button.width() - 4
    for at in (QtCore.QPoint(10, 10), QtCore.QPoint(side, 10)):
        QTest.mouseClick(button, QtCore.Qt.LeftButton, pos=at)
    check(name + ": elsewhere it is the command", (ran, opened)
          == ([1, 1], [1]), (ran, opened))
    check(name + ": and keeps its list", button.has_list())
two.setCheckable(True)
words = two.arrow_room()
check("the words are the list's half, the icon the command's",
      words.contains(QtCore.QPoint(8, two.height() - 25))
      and 30 <= words.top() <= 42, words)


def far(icon):
    """How far the icon is from the scheme's colour, on the whole."""
    image = icon.pixmap(26, 26).toImage()
    want = QtGui.QColor(theme.C.accent)
    seen = [image.pixelColor(x, y) for x in range(image.width())
            for y in range(image.height())]
    seen = [c for c in seen if c.alpha() > 128]
    return sum(abs(c.red() - want.red()) + abs(c.green() - want.green())
               + abs(c.blue() - want.blue()) for c in seen) / len(seen)


def spare(button, part):
    """The room left around what is drawn in one part of a button:
    (left, right, above, below), in the button's own pixels."""
    whole = button.grab().toImage()
    ratio = whole.devicePixelRatio()
    x0, y0 = int((part.left() + 4) * ratio), int((part.top() + 3) * ratio)
    x1 = int((part.right() - 3) * ratio)
    y1 = int((part.bottom() - 2) * ratio)
    ground = whole.pixelColor(x0, y0)
    seen = [(x, y) for x in range(x0, x1) for y in range(y0, y1)
            if sum(abs(a - b) for a, b in zip(
                whole.pixelColor(x, y).getRgb()[:3],
                ground.getRgb()[:3])) > 90]
    xs, ys = [x for x, _ in seen], [y for _, y in seen]
    return [v / ratio for v in (
        min(xs) - part.left() * ratio, (part.right() + 1) * ratio - max(xs),
        min(ys) - part.top() * ratio, (part.bottom() + 1) * ratio - max(ys))]


for name, button in (("two lines", two), ("one line", bare)):
    words = button.arrow_room()
    icon = QtCore.QRect(0, 0, button.width(), words.top())
    for what, part in (("icon", icon), ("words", words)):
        left, right, above, below = spare(button, part)
        check("%s: the %s in the middle, side to side" % (name, what),
              abs(left - right) <= 2, (left, right))
        check("%s: the %s in the middle, up and down" % (name, what),
              abs(above - below) <= 3, (above, below))
        check("%s: the %s clear of the edges" % (name, what),
              min(left, right, above, below) >= 4,
              (left, right, above, below))

theme.set_theme("midnight")
app.setStyleSheet(theme.stylesheet())
before = two.grab().toImage()
two.setChecked(True)
check("the tool in use has its icon in the scheme's colour",
      far(two._lit_icon()) < far(two.icon()) * 0.5
      and two.grab().toImage() != before,
      (far(two._lit_icon()), far(two.icon())))
host.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
