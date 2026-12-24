"""Dropped on the floor: a bar on its end against the wave that runs up
it, and a box whose push on the floor has to take away all its speed."""
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import harness  # noqa: E402

harness.needs_mesher()
SRC = open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "test_simulation.py"), encoding="utf-8").read()
exec(compile(SRC[:SRC.index("\nprint(")], "test_simulation", "exec"))


def dropped(doc, study, nu=None):
    folder = tempfile.mkdtemp(prefix="ic_drop_")
    try:
        job = st.prepare(doc, study, folder)
        for b in job.data["bodies"]:
            b["nu"] = b["nu"] if nu is None else nu
        return st.solve(job, study), job
    finally:
        shutil.rmtree(folder, ignore_errors=True)


print("a bar on its end")
bar = box((10, 10, 200))
got, _ = dropped(bar, st.Study(kind=st.DROP, height="500"), 0.0)
s = got.summary
RHO = 7.85e-9
v, c = math.sqrt(2 * 9810 * 500), math.sqrt(E / RHO)
check("it comes down at 3.13 m/s", near(s["speed"], v, 1e-6))
check("weighs what it should", near(s["mass"], 200 * 100 * RHO, 1e-4))
check("the shock is density times wave speed times speed", near(
    float(np.median([f for t, f, _m in s["story"]
                     if 0.2 * 400 / c < t < 0.8 * 400 / c])) / 100,
    RHO * c * v, 0.03), RHO * c * v)
check("it touches while the shock runs up and down", near(
    s["lasts"], 400 / c, 0.1), (s["lasts"], 400 / c))
check("and jumps up about as fast as it came", 0.9 < s["rebound"] / v
      < 1.02, s["rebound"] / v)
check("the push took its speed away and gave it back", near(
    s["push"], s["mass"] * (v + s["rebound"] + 9810 * s["over"]), 5e-3),
      (s["push"], s["mass"] * (v + s["rebound"])))
mid = np.abs(got.x[:, 2] - 100) < 30
most = float(np.median(got.ever[mid]))
check("the middle had that stress, or a little over at the front of it",
      1.0 < most / (RHO * c * v) < 1.3, (most, RHO * c * v))
check("moving pictures of it", got.frames.shape[0] >= 10
      and got.frames.shape[1:] == got.x.shape and (
          np.diff(got.times) > 0).all())
print("    " + "\n    ".join(got.lines()))

print("on a corner, as clicked")
cube = box((40, 30, 20), material="ABS")
study = st.Study(kind=st.DROP, height="1000")
corner = min(kernel.explore(cube.shape, __import__(
    "OCP.TopAbs", fromlist=["x"]).TopAbs_VERTEX),
    key=lambda s: math.dist(kernel.vertex_point(s), (40, 30, 0)))
study.add(st.Item(kind=st.LANDS, targets=[st.capture(cube, corner)]))
got, job = dropped(cube, study)
want = np.array((20, 15, -10.0))
check("its weight comes down over the corner", np.allclose(
    job.data["down"], want / np.linalg.norm(want), atol=1e-6),
      job.data["down"])
at = got.x[int(got.values("ever").argmax())]
check("the corner has the worst of it", math.dist(at, (40, 30, 0)) < 8, at)
check("and it is said to be damaged", "damaged" in got.lines()[0],
      got.lines()[:3])
check("the push took its speed away", near(
    got.summary["push"], got.summary["mass"] * (
        got.summary["speed"] + got.summary["rebound"]
        + 9810 * got.summary["over"]), 5e-3), got.summary["push"]
      / got.summary["mass"] / got.summary["speed"])
flat = st.Study(kind=st.DROP, height="1000")
item(cube, flat, st.LANDS, (20, 30, 10))
got, job = dropped(cube, flat)
check("on a face it comes down flat", np.allclose(job.data["down"],
                                                  (0, 1, 0), atol=1e-9))
check("and is hurt less", got.values("ever").max() < 60, got.lines())
print("    " + "\n    ".join(got.lines()))

print("%d FAILED: %s" % (len(FAILS), FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
