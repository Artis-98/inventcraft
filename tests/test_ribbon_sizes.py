"""The ribbon's pictures are big enough to tell apart, near the size
Inventor's come to, and nothing under them is cut off."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6 import QtGui, QtWidgets

from inventcraft.ui import icons
from inventcraft.ui.ribbon import RibbonPanel, RibbonTab
from inventcraft.ui.theme import stylesheet

failures = 0


def check(name, ok, got=None):
    global failures
    print(("  ok    " if ok else "  FAIL  ") + name
          + ("" if ok or got is None else "   got %r" % (got,)))
    failures += not ok


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyleSheet(stylesheet())
panel = RibbonPanel("Create")
big = panel.add_big("extrude", "Extrude")
two = panel.add_big("project", "Project\nGeometry")
small = [panel.add_small(n, n.title()) for n in ("fillet", "chamfer", "shell")]
panel.show()
app.processEvents()


def ink(button):
    """How much of a button's picture is drawn on, its longer side."""
    size = button.iconSize()
    picture = button.icon().pixmap(size)
    box = QtGui.QRegion(picture.mask()).boundingRect()
    return max(box.width(), box.height()) / picture.devicePixelRatio()


check("a big button's drawing is about as big as Inventor's",
      24 <= ink(big) <= 36, ink(big))
check("and a small one's", all(13 <= ink(b) <= 20 for b in small),
      [ink(b) for b in small])
lines = QtGui.QFontMetrics(two.font()).lineSpacing() * 2
check("two lines of words fit under the picture",
      two.height() >= two.iconSize().height() + lines + 8,
      (two.height(), two.iconSize().height(), lines))
check("three small ones fit beside a big one",
      sum(b.height() for b in small) + 2 <= big.height(),
      ([b.height() for b in small], big.height()))
check("every small one shows its picture whole",
      all(b.iconSize().height() + 4 <= b.height() for b in small))

print("%d failure(s)" % failures)
sys.stdout.flush()
os._exit(1 if failures else 0)
