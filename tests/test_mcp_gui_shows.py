"""The window shows at once what an agent made with any of the calls.

A gear generated into an empty assembly left "No components yet" in the
browser until a rebuild by hand: assembly_tool and some others were not
among the calls the window refreshes after, nor saved a copy before.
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


import inspect                                               # noqa: E402

from inventcraft.bridge import ops                           # noqa: E402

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


print("generate into an empty assembly")
folder = tempfile.mkdtemp(prefix="ic_gui_shows_")
doc = rpc(client, "new_document", type="assembly")["doc"]
rpc(client, "save_document", doc=doc, path=os.path.join(
    folder, "Drive.icasm"))
check("the browser says there is nothing", any(
    "No components yet" in t for t in tree()), tree())
r = rpc(client, "assembly_tool", doc=doc, action="generate", part="gear",
        module=1, teeth=20, width=6, bore=5)
check("the gear is in the browser", any("Gear" in t for t in tree())
      and not any("No components yet" in t for t in tree()), tree())
check("a copy was saved before", r.get("autosave"), list(r))
seen = win.session.active.revision
r = rpc(client, "assembly_tool", doc=doc, action="ports",
        component="Gear m1 z20:1")
check("a question changes and saves nothing", "autosave" not in r
      and win.session.active.revision == seen, r)
r = rpc(client, "assembly_tool", doc=doc, action="stack", dry_run=True,
        component="Gear m1 z20:1", count=2)
check("nor does a trial", "autosave" not in r and sum(
    "Gear" in t for t in tree()) == 1, tree())

print("none is forgotten")
# what takes a revision changes the document; run_script answers with
# steps for script_apply, which is what changes it here
forgotten = [n for n, fn in ops.OPS.items()
             if "expected_revision" in inspect.signature(fn).parameters
             and n not in agent_bridge.MUTATING and n != "run_script"]
check("every call that takes a revision is known", not forgotten, forgotten)

core_prefs.prefs().allow_agents = False
bridge.apply_preferences()
bridge.shutdown()
print()
print("%d failure(s)" % len(FAILS))
sys.stdout.flush()
os._exit(1 if FAILS else 0)
