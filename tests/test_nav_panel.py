"""The navigation bar stands on a panel of its own, see-through with a thin
edge, as Inventor's does, and not loose over the model; and between two of
its buttons there is no gap for a click to go through.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.core.features import PrimitiveFeature              # noqa: E402
from inventcraft.ui import theme                                    # noqa: E402
from inventcraft.ui.main_window import MainWindow                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
def settle(ms=300):
    loop = QtCore.QEventLoop()
    QtCore.QTimer.singleShot(ms, loop.quit)
    loop.exec()


def opened(scheme):
    theme.set_theme(scheme)
    win = MainWindow()
    win.resize(1200, 850)
    win.show()
    win.new_document(prompt=False)
    settle(600)
    return win


def picture():
    from OCP.Image import Image_AlienPixMap
    vp.view.Redraw()
    pm = Image_AlienPixMap()
    ratio = vp._occt_ratio()
    vp.view.ToPixMap(pm, int(vp.width() * ratio), int(vp.height() * ratio))

    def at(x, y):
        c = pm.PixelColor(int(x * ratio), int(y * ratio)).GetRGB()
        return (c.Red(), c.Green(), c.Blue())
    return at


def apart(a, b):
    return sum(abs(p - q) for p, q in zip(a, b))


for scheme in ("light", "midnight"):
    win = opened(scheme)
    vp = win.viewport
    left, top, right, bottom = vp._nav_panel_box()
    x0 = vp.width() - left
    at = picture()
    y = top + vp.NAV_END + 15       # between two buttons
    inside, outside = at(x0 + 5, y), at(x0 - 6, y)
    check("%s: the panel shows against the view" % scheme,
          apart(inside, outside) > 0.03, (inside, outside))
    check("%s: and has an edge" % scheme, max(
        apart(at(x0 + d / 2.0, y), inside) for d in range(-3, 4)) > 0.1)
    check("%s: the buttons over it" % scheme, any(
        apart(at(vp.width() - 24 + d, top + vp.NAV_END), inside) > 0.6
        for d in range(-8, 9)))

names = [vp.button_at(int(vp.width() - 24), int(y))
         for y in range(int(top) + 4, int(bottom) - 4)]
check("no gap from the first button to the last", None not in names, names)
check("each has its share", [n for i, n in enumerate(names)
                             if not i or names[i - 1] != n]
      == list(vp.NAV_BUTTONS), names)
check("beside the panel is the view", vp.button_at(int(x0) - 3, 200) is None)

win.document.add_feature(PrimitiveFeature())
win.rebuild()
settle(300)
vp.fit_all()
span = vp.view_span()
for ais in vp._nav_panel:
    vp.context.Erase(ais, False)
vp.fit_all()
check("a fit takes no notice of it", abs(vp.view_span() - span) < 1e-3 * span,
      (span, vp.view_span()))
count = len(vp._nav_panel)
vp._make_cube_buttons()
check("made again, there is one", count == 2 == len(vp._nav_panel))

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
