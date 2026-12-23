"""A surface's picture stays in front of the bare face when the view is ray
traced: the engine draws every body afresh for its first such frame, and
pictures left in the body's own place flickered as a part turned (MF-31)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_layers_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
os.environ["INVENTCRAFT_SETTINGS_ORG"] = "IITEG-picture-layers"
import harness  # noqa: E402,F401
from PySide6 import QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402

FAILS = []
app = QtWidgets.QApplication(sys.argv)
from inventcraft.ui.main_window import MainWindow  # noqa: E402


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=40):
    for _ in range(n):
        app.processEvents()


h = InProcessHost()
doc = h.call("new_document", {})["doc"]
h.call("build", {"doc": doc, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"circle": {"center": [0, 0], "d": 406}}]},
    {"op": "extrude", "sketch": "$s", "distance": 1275},
    {"op": "properties", "appearance": "Steel, Mill Finish"}]})
part = h.call("save_document", {
    "doc": doc, "path": os.path.join(WORK, "Drum.icpart")})["path"]
doc = h.call("new_document", {"type": "assembly"})["doc"]
path = os.path.join(WORK, "Top.icasm")
h.call("save_document", {"doc": doc, "path": path})
h.call("place_component", {"doc": doc, "file": part, "grounded": True})
h.call("save_document", {"doc": doc})

win = MainWindow()
win.resize(800, 600)
win.show()
win.open_path(path)
pump()
view = win.viewport
oid = win.assembly_ui.document.occurrences[0].id


def reach():
    """How far out the drum's picture is drawn; the drum's own is 203."""
    layer = view._texture_parts[oid][0][3][0]
    return list(layer.Presentations())[0].MinMaxValues().CornerMax().X()


check("the picture is laid off the steel", reach() > 203.05, reach())
if "realistic" in sys.argv:
    view.set_display_mode("realistic")
    pump()
    check("and still is in Realistic", reach() > 203.05, reach())
else:
    with view.stage(True) as shoot:
        shoot(os.path.join(WORK, "a.png"), 300, 200)
        check("and still is after the first ray traced picture",
              reach() > 203.05, reach())
    # only a session's first traced frame does it, so the other way there
    # is one of its own
    import subprocess
    again = subprocess.run([sys.executable, os.path.abspath(__file__),
                            "realistic"], capture_output=True, text=True)
    print(again.stdout)
    check("a session that begins with Realistic", again.returncode == 0,
          again.stderr[-300:])

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
