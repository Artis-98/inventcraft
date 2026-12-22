"""Home, Recent: a card's words stay inside its frame, in either theme."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.ui.startpage import StartPage  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
work = tempfile.mkdtemp(prefix="ic_recent_")
wide = os.path.join(work, "Compact rack for a very long name stand.icasm")
open(wide, "w").close()
page = StartPage()


class Held:
    name, folder = "Default", work
    recent = [{"path": os.path.join(work, "Stairs.icasm"),
               "type": "assembly"}, {"path": wide, "type": "assembly"}]


page.projects = type("P", (), {"active": staticmethod(lambda: Held)})()
page.resize(1300, 760)
page.show()
for size in (0, 13):
    if size:
        font = page.recent_list.font()
        font.setPixelSize(size + 4)
        page.recent_list.setFont(font)
        page.recent_list.setStyleSheet(
            page.recent_list.styleSheet() + "QListWidget { font-size: 17px; }")
    page.refresh()
    for _ in range(8):
        app.processEvents()
    for row in range(2):
        view = page.recent_list
        item = view.item(row)
        frame = view.visualItemRect(item).adjusted(5, 5, -5, -5)
        words = view.fontMetrics().boundingRect(
            QtCore.QRect(0, 0, frame.width() - 6, 500),
            QtCore.Qt.TextWordWrap | QtCore.Qt.AlignHCenter, item.text())
        spare = frame.height() - page.CARD - words.height()
        check("%r fits its card at %s" % (item.text(), size or "the usual"),
              spare >= 4 and words.width() <= frame.width() - 4,
              (frame, words))
    if os.environ.get("IC_SHOT"):
        page.grab().save(os.path.join(os.environ["IC_SHOT"],
                                      "recent%d.png" % size))

print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
