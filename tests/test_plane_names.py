"""A plane's name lies in the plane, in its top left corner as seen.

Whichever way the view is, it is never mirrored nor upside down, and it
does not hop from corner to corner when two do equally well.
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from PySide6 import QtWidgets                                    # noqa: E402

from inventcraft.core.features import PrimitiveFeature                # noqa: E402
from inventcraft.core.sketch import STANDARD_PLANES                   # noqa: E402
from inventcraft.ui.main_window import MainWindow                     # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def dot(a, b):
    return sum(p * q for p, q in zip(a, b))


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1200, 800)
win.show()
win.new_document(prompt=False)
win.document.add_feature(PrimitiveFeature())
win.rebuild()
vp = win.viewport
vp.show_planes({k: STANDARD_PLANES[k] for k in ("XY", "XZ", "YZ")}, 40.0)

wrong, corners = [], []
for turn in range(0, 360, 15):
    for tilt in (-70, -35, -5, 5, 35, 70):
        a, b = math.radians(turn + 1), math.radians(tilt)
        vp.aim((math.cos(a) * math.cos(b), math.sin(a) * math.cos(b),
                math.sin(b)), (0, 0, 1))
        right, up, _forward = vp.screen_basis()
        for text, plane, size, way in vp._plane_names:
            along, stands = way
            # how it reads on the screen: an area turned over is mirrored
            area = (dot(along, right) * dot(stands, up)
                    - dot(along, up) * dot(stands, right))
            if area < -1e-9:
                wrong.append((plane.name, turn, tilt, "mirrored"))
            if dot(along, right) + dot(stands, up) < -1e-9:
                wrong.append((plane.name, turn, tilt, "upside down"))
            at = text.Position()
            off = [p - o for p, o in zip((at.X(), at.Y(), at.Z()),
                                         plane.origin)]
            if abs(dot(off, plane.normal)) > 1e-6:
                corners.append("off its plane")
            if not (0.9 * size < -dot(off, along) < size
                    and 0.9 * size < dot(off, stands) < size):
                corners.append((plane.name, off))
check("three planes, three names", len(vp._plane_names) == 3)
check("never mirrored nor upside down", not wrong, wrong[:4])
check("always inside the top left corner", not corners, corners[:4])

plane = STANDARD_PLANES["XY"]
s = math.sqrt(0.5)


def basis(degrees):
    a = math.radians(degrees)
    return (math.cos(a), math.sin(a), 0), (-math.sin(a), math.cos(a), 0)


now = vp._reading_way(plane, *basis(40))
check("halfway between two corners it stays in the one it is in",
      vp._reading_way(plane, *basis(47), now) == now
      and vp._reading_way(plane, *basis(43), now) == now)
check("and goes once the other is clearly better",
      vp._reading_way(plane, *basis(60), now) != now)
vp.hide_planes()
check("hidden, they are gone", vp._plane_names == [])
win.document.modified = False
win.close()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
sys.exit(0)
