"""A study says what it is doing while it is solved, and can be stopped.

Over MCP it was silent until it was done, up to four minutes: longer than
many clients wait, and when they gave up it went on all the same.
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402

harness.needs_mesher()

from inventcraft.bridge import ops, simulation_ops           # noqa: E402
from inventcraft.bridge.errors import BridgeError            # noqa: E402
from inventcraft.bridge.workspace import Workspace           # noqa: E402

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


class Told(Workspace):
    """A host that keeps what it is told, and says stop after a while."""

    def __init__(self, beside, stop_after=None):
        super().__init__()
        self.BESIDE, self.after = beside, stop_after
        self.said, self.threads = [], set()

    def progress(self, done, total, message=""):
        self.said.append((done, total, message))
        self.threads.add(threading.current_thread())

    def should_cancel(self):
        self.threads.add(threading.current_thread())
        return self.after is not None and any(
            self.after in words for _d, _t, words in self.said)


def beam(ws):
    doc = ops.OPS["new_document"](ws)["doc"]
    ops.OPS["build"](ws, doc=doc, ops=[
        {"op": "sketch", "id": "s", "plane": "XY", "entities": [
            {"rect": {"center": [0, 0], "size": [100, 20]}}]},
        {"op": "extrude", "sketch": "$s", "distance": 10}])
    ws.get(doc).document.material = "Steel, Mild"
    face = [ops.OPS["find_geometry"](ws, doc=doc, what="face", where={
        "normal": n})["items"][0]["ref"] for n in ("-X", "+X")]
    return dict(doc=doc, supports=[{"kind": "fixed", "refs": [face[0]]}],
                loads=[{"kind": "force", "refs": [face[1]], "value": 100,
                        "direction": "-Z"}], picture_too=False)


simulation_ops_every = getattr(simulation_ops, "_Watch", None)
if simulation_ops_every is not None:
    simulation_ops_every.EVERY = 0.02      # a quick machine is done in 0.5

for beside, name in ((True, "a host of its own"), (False, "in the window")):
    print(name)
    ws = Told(beside)
    got = ops.OPS["simulate"](ws, **beam(ws))
    check("solved as before", got["result"]["max_displacement_mm"] > 0, got)
    check("it said what it was doing", len(ws.said) >= 2
          and any(w for _d, _t, w in ws.said), ws.said)
    check("how far never falls back, nor reaches the end",
          [d for d, _t, _w in ws.said] == sorted(d for d, _t, _w in ws.said)
          and all(d < t for d, t, _w in ws.said), ws.said)
    if not beside:
        check("only from the thread that asked",
              ws.threads == {threading.current_thread()}, ws.threads)

    ws = Told(beside, stop_after="")
    args = beam(ws)
    began, said = time.monotonic(), ""
    try:
        ops.OPS["simulate"](ws, fineness=3, refine=4, **args)
    except BridgeError as exc:
        said = "%s: %s" % (exc.kind, exc)
    check("stopped when asked", said.startswith("CANCELLED"), said)
    check("soon", time.monotonic() - began < 30, time.monotonic() - began)
    kept = ops.OPS["simulate"](ws, action="list", doc=args["doc"])
    check("the study is kept", "force" in str(kept), kept)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
