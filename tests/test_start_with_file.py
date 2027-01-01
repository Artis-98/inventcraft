"""InventCraft started with a file, as Windows' Open With does.

Each start opens the real window, with a QApplication of its own."""
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import harness  # noqa: E402,F401  keeps out of the real settings

if len(sys.argv) > 1:
    # one start: whichever file the window is left with is printed
    from PySide6 import QtCore, QtWidgets
    from inventcraft.ui import main_window
    from inventcraft import app
    real = main_window.MainWindow.open_path
    seen = []

    def watched(self, path):
        ok = real(self, path)
        seen.append(path)
        shape = self.document.shape
        print("OPENED|%s|%s|%s" % (path, ok, shape is not None), flush=True)
        os._exit(0)

    main_window.MainWindow.open_path = watched
    app.main(["InventCraft", sys.argv[1]])
    os._exit(1)

WORK = tempfile.mkdtemp(prefix="ic_start_")
env = dict(os.environ, INVENTCRAFT_NO_SPLASH="1",
           INVENTCRAFT_CONFIG_DIR=os.path.join(WORK, "cfg"))
os.environ["INVENTCRAFT_CONFIG_DIR"] = env["INVENTCRAFT_CONFIG_DIR"]
from inventcraft import app  # noqa: E402
from inventcraft.core import fileio, geometry  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import ImportFeature  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[-600:]) if not cond else ""))
    if not cond:
        FAILS.append(name)


some = [os.path.join(WORK, n) for n in ("a disc.stp", "disc.step",
                                        "disc.icpart")]
for path in some[:2]:
    fileio.write_step(geometry.cylinder(10, 3).shape, path)
part = Document()
feature = ImportFeature()
feature.path, feature.operation = some[1], "new"
part.add_feature(feature)
part.rebuild()
part.save(some[2])
runs = [(p, subprocess.Popen(
    [sys.executable, os.path.abspath(__file__), p], env=env, text=True,
    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
    stderr=subprocess.STDOUT)) for p in some]
for path, run in runs:
    try:
        said = run.communicate(timeout=150)[0]
    except subprocess.TimeoutExpired:
        run.kill()
        said = "nothing in time"
    check("started with %s" % os.path.basename(path),
          "OPENED|%s|True|True" % path in said, said)
check("Fusion and Inventor files are taken too",
      app.opens("x.ipt") and app.opens("x.F3D") and app.opens("x.stl"))
check("and a picture is not", not app.opens("x.png"))
print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "ALL PASSED")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
