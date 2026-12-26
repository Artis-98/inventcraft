"""Built in graphics told from a card by name, and Windows not made to
wait for the screen before each frame."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.ui import viewport  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


for name, light in (
        ("ATI Technologies Inc. AMD Radeon(TM) Graphics 4.6.14761 "
         "Compatibility Profile Context", True),
        ("ATI Technologies Inc. AMD Radeon 780M Graphics 4.6.0", True),
        ("Intel Intel(R) Iris(R) Xe Graphics 4.6.0 - Build 31.0", True),
        ("Intel Intel(R) UHD Graphics 620 4.6.0", True),
        ("Intel Intel(R) Arc(TM) A770 Graphics 4.6.0", False),
        ("ATI Technologies Inc. AMD Radeon RX 6600 4.6.0", False),
        ("ATI Technologies Inc. AMD Radeon Pro W6600 4.6.0", False),
        ("NVIDIA Corporation NVIDIA GeForce RTX 3050 Laptop GPU/PCIe/SSE2",
         False), ("", False)):
    check("%s: %s" % (name[:52] or "no name", "light" if light else "full"),
          viewport.light_graphics(name) == light)
for forced, waits in (("1", True), ("0", False),
                      ("", sys.platform != "win32")):
    os.environ["INVENTCRAFT_VSYNC"] = forced
    check("INVENTCRAFT_VSYNC=%r" % forced,
          viewport._waits_for_screen() == waits)

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.main_window import MainWindow  # noqa: E402
win = MainWindow()
win.show()
win.new_document(prompt=False)      # the start page hides the 3D view
app.processEvents()
told = win.viewport.graphics()
print("  drawn by", told)
samples = win.viewport.view.ChangeRenderingParams().NbMsaaSamples
check("the view knows what draws it, and is eased to suit",
      bool(told) and samples <= (4 if viewport.light_graphics(told) else 8),
      samples)
if sys.platform == "win32":
    check("no waiting for the screen",
          win.viewport._driver.ChangeOptions().swapInterval == 0)

print()
print("all passed" if not FAILS else "%d FAILED: %s" % (len(FAILS), FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
