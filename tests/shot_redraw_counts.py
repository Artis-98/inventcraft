"""How many times each feature dialog redraws the view and rebuilds the
part, for a preview and for its OK.  Not a pass or fail test: a table,
to find a command that does its work over and over (run hidden)."""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
for kind in ("information", "warning", "critical", "question"):
    setattr(QtWidgets.QMessageBox, kind, staticmethod(
        lambda *a, **k: QtWidgets.QMessageBox.Ok))

from inventcraft.core import features as F  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.core.sketch import SketchPlane, Sketch  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402


def pump(n=6):
    for _ in range(n):
        app.processEvents()


win = MainWindow()
win.resize(1400, 900)
win.show()
pump()
vp = win.viewport
counts = {"redraw": 0, "rebuild": 0, "set_shape": 0}
real_redraw, real_rebuild, real_set = vp.redraw, Document.rebuild, \
    vp.set_shape


def c_redraw(*a, **k):
    if not getattr(vp, "_frame_depth", 0):
        counts["redraw"] += 1
        if TRACE_OPEN:
            import traceback
            print("".join(traceback.format_stack(limit=7)[:-1]))
    return real_redraw(*a, **k)


TRACE = []
TRACE_OPEN = []


def c_rebuild(self, *a, **k):
    counts["rebuild"] += 1
    if TRACE:
        import traceback
        print("".join(traceback.format_stack(limit=9)[:-1]))
    return real_rebuild(self, *a, **k)


def c_set(*a, **k):
    counts["set_shape"] += 1
    return real_set(*a, **k)


vp.redraw = c_redraw
Document.rebuild = c_rebuild
vp.set_shape = c_set


def fresh_block():
    win.new_document(prompt=False)
    win.new_primitive("box")
    d = win._active_dialog
    d.a.set_text("60")
    d.b.set_text("40")
    d.c.set_text("20")
    d.commit()
    pump()
    doc = win.document
    pts = F.SketchFeature(name="Pts")
    pts.sketch = Sketch(SketchPlane((0.0, 0.0, 20.0), (0.0, 0.0, 1.0)), "P")
    pts.sketch.add_point(15, 20)
    pts.sketch.add_point(45, 20)
    doc.add_feature(pts)
    win.rebuild()
    pump()
    return doc


def measure(label, open_dialog):
    fresh_block()
    for k in counts:
        counts[k] = 0
    t = time.time()
    if os.environ.get("TRACE_OPEN") == label:
        TRACE_OPEN.append(1)
    d = open_dialog()
    pump()
    TRACE_OPEN.clear()
    if d is None:
        print("%-22s no dialog" % label)
        return
    opened = dict(counts)
    for k in counts:
        counts[k] = 0
    d.preview()
    pump()
    prev = dict(counts)
    for k in counts:
        counts[k] = 0
    t2 = time.time()
    if os.environ.get("TRACE_OK") == label:
        TRACE.append(1)
    d.commit()
    pump()
    ok = dict(counts)
    TRACE.clear()
    print("%-22s open %s | preview %s | OK %s  (%.2f s)" % (
        label, _f(opened), _f(prev), _f(ok), time.time() - t2))


def _f(c):
    return "rb %d draw %d shape %d" % (c["rebuild"], c["redraw"],
                                       c["set_shape"])


def edges_of_top():
    shape = win.document.shape
    return [e for e in kernel.edges(shape)
            if kernel.bounding_box(e)[2] > 19.9][:2]


def with_edges(cls):
    def go():
        win.new_feature(cls)
        d = win._active_dialog
        try:
            d.feature.refs.capture_from(win.document.shape, "edge",
                                        edges_of_top())
        except Exception:                               # noqa: BLE001
            pass
        return d
    return go


def simple(cls, **preset):
    def go():
        win.new_feature(cls, **preset)
        return win._active_dialog
    return go


from inventcraft.core.printjoints import KnurlFeature, DecalFeature  # noqa
from inventcraft.core.punches import PunchFeature  # noqa: E402

measure("Hole", simple(F.HoleFeature))
measure("Fillet", with_edges(F.FilletFeature))
measure("Chamfer", with_edges(F.ChamferFeature))
measure("Shell", simple(F.ShellFeature))
measure("Move Body", simple(F.MoveFeature))
measure("Pattern", lambda: (win.new_feature(
    F.PatternFeature, parents=[win.document.features[-1].id]),
    win._active_dialog)[1])
measure("Mirror", simple(F.MirrorFeature))
measure("Punch", lambda: win.new_punch())
measure("Extrude", simple(F.ExtrudeFeature))
print("done")
win.close()
os._exit(0)
