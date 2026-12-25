"""How a large assembly behaves in the window: opened, turned, a part
picked and moved, listed, saved.

    python tools/bench_assembly.py 500 [--different 40] [--shot DIR]

A made-up machine: ``--different`` different parts (plates with holes,
flanges, brackets), placed until there are as many as asked for.  Or
an assembly of one's own, which is read and never written:

    python tools/bench_assembly.py --file "Machine yard.icasm"

One size
per run, so that memory is that size's own.  On Windows run it through
tools/hidden_run.py and it stays off the desktop."""
import argparse
import ctypes
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tests"))
ap = argparse.ArgumentParser()
ap.add_argument("count", type=int, nargs="?", default=0)
ap.add_argument("--file", default="")
ap.add_argument("--config", default="", help="keep what is built here")
ap.add_argument("--different", type=int, default=40)
ap.add_argument("--shot", default="")
args = ap.parse_args()
WORK = tempfile.mkdtemp(prefix="ic_bench_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = args.config or os.path.join(WORK, "cfg")
# as the program runs: the test tools would switch the other cores off
os.environ["INVENTCRAFT_NO_WORKERS"] = ""
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtWidgets  # noqa: E402

from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import constraints3d as c3  # noqa: E402

TIMES = {}


class timed:
    def __init__(self, name):
        self.name = name

    def __enter__(self):
        self.t = time.perf_counter()

    def __exit__(self, *exc):
        TIMES[self.name] = round(time.perf_counter() - self.t, 3)
        print("%-34s %8.3f s" % (self.name, TIMES[self.name]), flush=True)


def memory_mb():
    if sys.platform != "win32":
        return 0

    class Counters(ctypes.Structure):
        _fields_ = [("cb", ctypes.c_ulong), ("faults", ctypes.c_ulong)] + [
            (n, ctypes.c_size_t) for n in (
                "peak", "now", "a", "b", "c", "d", "page", "peakpage")]
    c = Counters()
    c.cb = ctypes.sizeof(c)
    k = ctypes.windll.kernel32
    k.GetCurrentProcess.restype = ctypes.c_void_p
    k.K32GetProcessMemoryInfo(ctypes.c_void_p(k.GetCurrentProcess()),
                              ctypes.byref(c), c.cb)
    return round(c.now / 1e6)


h = InProcessHost()


def made_up() -> str:
    files = []
    with timed("different parts made"):
        for i in range(args.different):
            d = h.call("new_document", {})["doc"]
            w, t = 40 + 3 * (i % 13), 5 + i % 9
            holes = [{"circle": {"center": [x * w / 4, y * w / 4], "d": 4 + i % 4}}
                     for x in (-1, 0, 1) for y in (-1, 1)]
            outline = {"rect": {"center": [0, 0], "size": [w, w]}} if i % 2 \
                else {"circle": {"center": [0, 0], "d": w}}
            r = h.call("build", {"doc": d, "ops": [
                {"op": "sketch", "id": "s", "plane": "XY",
                 "entities": [outline] + holes},
                {"op": "extrude", "name": "Body", "sketch": "$s", "distance": t},
                {"op": "properties", "appearance": "#%02x%02x%02x" % (
                    90 + i * 37 % 150, 90 + i * 59 % 150, 90 + i * 83 % 150)}]})
            assert r["ok"], r
            path = os.path.join(WORK, "Part %02d.icpart" % i)
            h.call("save_document", {"doc": d, "path": path})
            h.call("close_document", {"doc": d})
            files.append(path)
    a = h.call("new_document", {"type": "assembly"})["doc"]
    doc = h.workspace.get(a).document
    side = max(1, round(args.count ** (1 / 3)))
    with timed("all placed"):
        for n in range(args.count):
            occ = doc.place(files[n % len(files)])
            occ.placement = c3.Placement(
                [90.0 * (n % side), 90.0 * (n // side % side),
                 30.0 * (n // side // side)])
            occ.grounded = True
    asm = os.path.join(WORK, "Big.icasm")
    h.call("save_document", {"doc": a, "path": asm})
    h.call("close_document", {"doc": a})
    return asm


asm = os.path.abspath(args.file) if args.file else made_up()
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.theme import stylesheet  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
app.setStyle("Fusion")
app.setStyleSheet(stylesheet())
win = MainWindow()
win.resize(1600, 1000)
win.show()


def events(ms=0):
    t = QtCore.QElapsedTimer()
    t.start()
    while True:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 10)
        if t.elapsed() >= ms:
            return


events(500)
with timed("opened"):
    win.open_path(asm)
    vp = win.viewport
    end = time.perf_counter() + 600
    while win.assembly is None or len(vp._component_ais) < len(
            win.assembly.occurrences):
        assert time.perf_counter() < end, "never opened"
        events(20)
events(1500)
vp.fit_all()
events(300)
frames = []
for _ in range(40):
    t = time.perf_counter()
    vp.view.Turn(0.05, 0.03, 0.0, False)
    vp.view.Redraw()
    frames.append(time.perf_counter() - t)
frames.sort()
TIMES["turning, pictures a second"] = round(1 / frames[len(frames) // 2], 1)
TIMES["turning, slowest picture"] = round(frames[-1], 3)
print("turning: %.1f pictures a second, slowest %.3f s" % (
    1 / frames[len(frames) // 2], frames[-1]))
some = next(iter(vp._component_ais))
with timed("a part picked"):
    vp.select_components([some])
    events()
with timed("a part moved"):
    held = win.assembly.occurrences[1].placement
    win.assembly.occurrences[1].placement = c3.Placement(
        [held.position[0] - 200.0] + list(held.position[1:]),
        list(held.rotation))
    win.assembly_ui.resolve()
    events()
with timed("the whole assembly shown again"):
    win.assembly.occurrences[1].placement = held
    win.assembly_ui.rebuild()
    events()
if args.shot:
    vp.fit_all()
    events(300)
    vp.grab_image(os.path.join(args.shot, "big %s.png" % (args.count or os.path.splitext(
        os.path.basename(asm))[0])))
with timed("saved"):
    win.assembly.save(asm if not args.file else os.path.join(
        os.path.dirname(asm), "speed test.icasm"))
if args.file:
    os.remove(os.path.join(os.path.dirname(asm), "speed test.icasm"))
o = h.call("open_document", {"path": asm})["doc"]
with timed("parts list"):
    h.call("bom", {"doc": o})
with timed("weighed and measured"):
    h.call("inspect", {"doc": o})
TIMES["memory, MB"] = memory_mb()
print("RESULT " + json.dumps(dict(TIMES, parts=args.count,
                             file=os.path.basename(asm))))
sys.stdout.flush()
os._exit(0)
