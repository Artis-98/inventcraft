"""How fast InventCraft does the work people wait for, measured the same way
every time, so a change can be shown faster or slower (FreeCAD #26808).

    python tools/benchmark.py              print the table
    python tools/benchmark.py --md FILE    and write it as Markdown

Each task runs three times in a fresh body cache and the best is kept:
the first run of anything pays for imports and caches the others do not,
and the best of three is the least noisy number on a busy machine.
Headless, so nothing appears on screen.
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-bench")
# settings and the body cache in a folder of the run's own: the cold start
# empties the cache, and it must never be anybody's real one
_RUN = tempfile.mkdtemp(prefix="ic_bench_cfg_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = _RUN


def _cart(work):
    folder = os.path.join(work, "cart")
    if not os.path.exists(folder):
        shutil.copytree(os.path.join(ROOT, "examples", "weld-cart"), folder)
    return os.path.join(folder, "Welding Cart.icasm")


def open_assembly(work):
    from inventcraft.core import bodycache
    from inventcraft.core.assembly import AssemblyDocument
    shutil.rmtree(bodycache.folder(), ignore_errors=True)
    path = _cart(work)
    doc = AssemblyDocument.load(path)
    doc.rebuild(os.path.dirname(path))
    return "%d components" % len(doc.occurrences)


def reopen_assembly(work):
    from inventcraft.core.assembly import AssemblyDocument
    path = _cart(work)
    doc = AssemblyDocument.load(path)
    doc.rebuild(os.path.dirname(path))
    return "%d components, cached" % len(doc.occurrences)


def many_features(work):
    from inventcraft.bridge.host import InProcessHost
    h = InProcessHost()
    d = h.call("new_document")["doc"]
    ops = [{"op": "sketch", "name": "Base", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [200, 120]}}]},
        {"op": "extrude", "name": "Plate", "sketch": "Base",
         "distance": 10}]
    for i in range(40):
        x, y = -90 + (i % 10) * 20, -45 + (i // 10) * 30
        ops += [{"op": "sketch", "name": "H%d" % i, "plane": "XY",
                 "entities": [{"circle": {"center": [x, y], "d": 6}}]},
                {"op": "extrude", "name": "Hole%d" % i, "sketch": "H%d" % i,
                 "distance": 10, "operation": "cut"}]
    h.call("build", {"doc": d, "ops": ops})
    return "%d features" % len(ops)


def drawing(work):
    from inventcraft.bridge.host import InProcessHost
    h = InProcessHost()
    path = os.path.join(work, "cart", "Caster Plate.icpart")
    d = h.call("open_document", {"path": path})["doc"]
    dr = h.call("drawing_create", {"source": d})["doc"]
    base = h.call("drawing_base_view", {"doc": dr, "orientation": "front",
                                        "at": [100, 150]})
    parent = (base.get("view") or {}).get("name") or base.get("name", "")
    h.call("drawing_projected_view", {"doc": dr, "parent": parent,
                                      "place": "right"})
    out = os.path.join(work, "plate.pdf")
    h.call("drawing_export", {"doc": dr, "path": out, "overwrite": True})
    return "two views, exported to PDF"


def step_export(work):
    from inventcraft.core import fileio
    from inventcraft.core.assembly import AssemblyDocument
    path = _cart(work)
    doc = AssemblyDocument.load(path)
    doc.rebuild(os.path.dirname(path))
    out = os.path.join(work, "cart.step")
    fileio.write_shape(doc.shape, out)
    return "%.1f MB" % (os.path.getsize(out) / 1e6)


TASKS = (("Open the welding cart (cold)", open_assembly),
         ("Open it again (cached)", reopen_assembly),
         ("Part with 82 features", many_features),
         ("Drawing, two views, to PDF", drawing),
         ("STEP export of the cart", step_export))


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--md", default="")
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    from inventcraft import __version__
    work = tempfile.mkdtemp(prefix="ic_bench_")
    rows = []
    for name, task in TASKS:
        best, note = None, ""
        for _ in range(args.runs):
            began = time.perf_counter()
            try:
                note = task(work)
            except Exception as exc:          # noqa: BLE001
                note = "failed: %s" % exc
                break
            took = time.perf_counter() - began
            best = took if best is None else min(best, took)
        rows.append((name, best, note))
        print("%-34s %8s  %s" % (name, "%.2f s" % best if best else "-",
                                 note), flush=True)
    if args.md:
        lines = ["# InventCraft %s benchmarks" % __version__, "",
                 "%s, %s, Python %s. Best of %d runs."
                 % (platform.platform(), platform.processor() or "CPU",
                    platform.python_version(), args.runs), "",
                 "| Task | Time | |", "| --- | ---: | --- |"]
        lines += ["| %s | %s | %s |" % (n, "%.2f s" % b if b else "-", t)
                  for n, b, t in rows]
        with open(args.md, "w", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    shutil.rmtree(work, ignore_errors=True)
    shutil.rmtree(_RUN, ignore_errors=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
