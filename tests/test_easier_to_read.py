"""The dark schemes' sketch colours come out as meant once the 3D view has
brightened them, and a document tab's X is there to be hit (run hidden)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                       # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui import doctabs, theme                          # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def near(a, b, by=8):
    return all(abs(int(a[i:i + 2], 16) - int(b[i:i + 2], 16)) <= by
               for i in (1, 3, 5))


print("sketch colours, as the view shows them")
for key, meant in (("sketch_free", "#a766ff"), ("sketch_dim", "#00b92f"),
                   ("sketch_projected", "#e9e900"),
                   ("sketch_line", "#ffffff")):
    seen = theme.shown(theme.DARK[key])
    check(key, near(seen, meant), "%s, meant %s" % (seen, meant))

print("a document tab's X")
tabs = doctabs.DocumentTabs()
tabs.reset([{"key": "a", "title": "Part1", "type": "part"}], "a")
x = [b for b in tabs.findChildren(QtWidgets.QToolButton)
     if b.toolTip() == "Close"]
check("there is one", len(x) == 1, len(x))
check("big enough to hit", bool(x) and x[0].width() >= 20
      and x[0].height() >= 20)
closed = []
tabs.close_requested.connect(closed.append)
if x:
    x[0].click()
check("and it closes its document", closed == ["a"], closed)

print("ALL PASS" if not FAILS else "FAILED: %s" % FAILS, flush=True)
os._exit(1 if FAILS else 0)
