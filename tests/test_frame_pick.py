"""The frame tools with two frames and none picked: they ask for a click
on one in the view and run again on it, instead of asking for the tree
(no window)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from inventcraft.ui import frames_ui, manufacture_ui as mu  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


class _Label:
    text = ""

    def setText(self, t):                                # noqa: N802
        self.text = t

    def setStyleSheet(self, _s):                         # noqa: N802
        pass


class _View:
    picked = []

    def selected_components(self):
        return list(self.picked)


class Host:
    assembly = object()
    view_picker = None

    def __init__(self):
        self.viewport = _View()
        self.status_message = _Label()

    def _tree_frame_members(self):
        return 0, []


loaded = []


class Loaded(Exception):
    pass


def fake_load(_doc, oid):
    loaded.append(oid)
    raise Loaded()


frames_ui.frame_ids = lambda _doc: [7, 9]
frames_ui.load_frame = fake_load

host = Host()
got = mu.pipe_bends(host)
check("two frames, none picked: nothing yet", got is None and not loaded)
check("it asks for a click in the view, not the tree",
      host.view_picker is not None and "in the view"
      in host.status_message.text, host.status_message.text)
host.viewport.picked = [9]
try:
    host.view_picker()
except Loaded:
    pass
check("the frame clicked is the one it runs on", loaded == [9], loaded)
check("and the view is handed back", host.view_picker is None)

host = Host()
mu.welds(host)
host.viewport.picked = [123]
host.view_picker()
check("a click off any frame hands the view back and says so",
      host.view_picker is None and "not a frame"
      in host.status_message.text, host.status_message.text)

host = Host()
host.viewport.picked = [7]
try:
    mu.welds(host)
except Loaded:
    pass
check("a frame already picked in the view is used at once", loaded[-1] == 7)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
