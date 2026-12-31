"""A new document is shown by the name it is given.

new_document(name="Bearing Housing") opened a tab called Part1, and the
answer said nothing of the name.
"""
import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401  every modal answers itself

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except Exception:
        pass

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

from inventcraft.bridge import pairing  # noqa: E402
from inventcraft.bridge.client import RemoteError  # noqa: E402
from inventcraft.bridge.gui_client import GuiClient, GuiUnavailable, _Pipe  # noqa: E402
from inventcraft.core import prefs as core_prefs  # noqa: E402
from inventcraft.core import rules  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.features import PrimitiveFeature  # noqa: E402
from inventcraft.ui import agent_bridge  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_gui_host_")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1200, 800)
win.show()
app.processEvents()
bridge = win.agent_bridge


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pumped(fn, *args, timeout=120, **kwargs):
    """Run ``fn`` in a thread (a client blocks on the pipe) while this
    thread turns the event loop, as the running app does."""
    box = {}

    def work():
        try:
            box["result"] = fn(*args, **kwargs)
        except BaseException as exc:                   # noqa: BLE001
            box["error"] = exc

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    end = time.monotonic() + timeout
    while thread.is_alive() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)
    if thread.is_alive():
        raise TimeoutError("the call did not finish")
    if "error" in box:
        raise box["error"]
    return box["result"]


def spin(seconds=0.2):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.002)


def rpc(client, method, **params):
    return pumped(client.call, method, params)


core_prefs.prefs().allow_agents = True
bridge.apply_preferences()
client = GuiClient()


def tree():
    out = []

    def walk(item):
        out.append(item.text(0))
        for i in range(item.childCount()):
            walk(item.child(i))
    for t in win.findChildren(QtWidgets.QTreeWidget):
        if t.isVisible():
            for i in range(t.topLevelItemCount()):
                walk(t.topLevelItem(i))
    return out


from inventcraft.bridge.host import InProcessHost            # noqa: E402

print("in the window")
r = rpc(client, "new_document", name="Bearing Housing")
check("the answer says it", r.get("name") == "Bearing Housing", r)
entry = win.session.active
check("the tab says it", entry.label.startswith("Bearing Housing."),
      entry.label)
check("it is the title too",
      entry.document.properties.get("Title") == "Bearing Housing")
rpc(client, "build", doc=r["doc"], ops=[
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"circle": {"center": [0, 0], "d": 20}}]},
    {"op": "extrude", "sketch": "$s", "distance": 5}])
check("after a build as well", entry.label.startswith("Bearing Housing."),
      entry.label)
path = os.path.join(WORK, "Housing 2.icpart")
rpc(client, "save_document", doc=r["doc"], path=path)
check("a file's own name comes first once it is saved",
      entry.label == "Housing 2.icpart", entry.label)
r = rpc(client, "new_document", type="assembly", name="Drive: 1/2")
check("an assembly, without what a file cannot be called",
      win.session.active.label == "Drive 1 2.icasm", win.session.active.label)
r = rpc(client, "new_document")
check("without a name it is counted as ever",
      win.session.active.label.startswith("Part") and "name" not in r,
      win.session.active.label)

print("without one")
r = InProcessHost().call("new_document", {"name": "Bearing Housing"})
check("the answer says it there too", r.get("name") == "Bearing Housing", r)

core_prefs.prefs().allow_agents = False
bridge.apply_preferences()
bridge.shutdown()
print()
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
