"""An icon shown big keeps fine lines instead of growing them with it."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtWidgets

from inventcraft.ui import icons

failures = 0


def check(name, ok, got=None):
    global failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or got is None else "   got %r" % (got,)))
    failures += not ok


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def side(size, ratio=4.0):
    """How thick the left side of the rectangle tool's icon is, in pixels
    of the size it is shown at."""
    image = icons.pixmap("rect", size, ratio).toImage()
    row = image.height() // 2
    solid = 0.0
    for x in range(image.width() // 2):
        solid += image.pixelColor(x, row).alphaF()
    return solid / ratio


small, column, big = side(16), side(20), side(36)
check("at 16 it is as it was drawn", 0.9 <= small <= 1.25, small)
check("in a column of the ribbon it is little over a pixel",
      0.95 <= column <= 1.3, column)
check("on a big button too, not over two", 1.0 <= big <= 1.55, big)
check("a line already fine is left as it is",
      icons._finer(b'<path stroke-width="0.5"/>', 36)
      == b'<path stroke-width="0.500"/>')

print("%d failure(s)" % failures)
sys.stdout.flush()
os._exit(1 if failures else 0)
