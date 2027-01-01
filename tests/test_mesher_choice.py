"""The mesher goes by the processor: one without AVX2 gets the build that
does not need it (GitHub #179), everybody else the fast one as before.

Here the second folder is made from the mesher that is installed, so what is
tried is which files are loaded and that they mesh, not their instructions;
tools/netgen_plain.py looks at those."""
import json
import os
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

if len(sys.argv) > 1:           # a solver of its own, for one case
    from inventcraft.simulation import mesher, solver
    mesher.has_avx2 = lambda: sys.argv[2] == "new"
    m = solver.make_mesh(sys.argv[1], {"size": 6.0})
    import netgen.libngpy
    import pyngcore.pyngcore
    used = [netgen.libngpy.__file__, pyngcore.pyngcore.__file__]
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        k.GetModuleHandleW.restype = wintypes.HMODULE
        k.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR,
                                         wintypes.DWORD]
        for name in ("ngcore.dll", "nglib.dll"):
            text = ctypes.create_unicode_buffer(1000)
            k.GetModuleFileNameW(k.GetModuleHandleW(name), text, 1000)
            used.append(text.value)
    else:
        with open("/proc/self/maps") as fh:
            used += sorted({line.split()[-1] for line in fh
                            if "libngcore" in line or "libnglib" in line})
    print("USED" + json.dumps([used, len(m["tets"]),
                               float(m["x"].sum())]), flush=True)
    os._exit(0)

import harness  # noqa: E402

harness.needs_mesher()

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # noqa: E402
from OCP.BRepTools import BRepTools  # noqa: E402

from inventcraft.core import kernel  # noqa: E402
from inventcraft.simulation import mesher  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  " + ascii(extra)), flush=True)
    if not cond:
        FAILS.append(name)


if sys.platform == "darwin":
    print("no second build on a Mac")
    sys.exit(0)

work = tempfile.mkdtemp(prefix="ic_mesher_")
BRepTools.Write_s(BRepAlgoAPI_Cut(
    kernel.box(40, 30, 10, (0, 0, 0)),
    kernel.cylinder(6, 40, (20, 15, -5))).Shape(),
    os.path.join(work, "shape.brep"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))
import netgen_plain  # noqa: E402

plain = os.path.join(work, "netgen_plain")
import importlib.util  # noqa: E402
site = os.path.dirname(os.path.dirname(
    importlib.util.find_spec("netgen").origin))
netgen_plain.take(site, plain)
check("only what is built is there twice",
      sorted(mesher.modules(plain)) == ["netgen.libngpy",
                                        "pyngcore.pyngcore"]
      and not [n for _b, _d, fs in os.walk(plain) for n in fs
               if n.endswith(".py") or "TK" in n])


def run(age, place):
    env = dict(os.environ)
    env.pop(mesher.ASKED, None)
    if place:
        env[mesher.ASKED] = place
    got = subprocess.run([sys.executable, os.path.abspath(__file__), work,
                          age], capture_output=True, text=True, env=env,
                         encoding="utf-8", errors="replace", timeout=120)
    said = [line for line in got.stdout.splitlines()
            if line.startswith("USED")]
    return json.loads(said[0][4:]) if said else [[], 0, got.stderr[-600:]]


def within(path):
    return os.path.normcase(os.path.realpath(path)).startswith(
        os.path.normcase(os.path.realpath(plain)) + os.sep)


new, old, none = run("new", plain), run("old", plain), run("old", "")
check("with AVX2, none of the second build is loaded",
      len(new[0]) >= 4 and not any(map(within, new[0])), new)
check("without it, all of it and nothing of the first",
      len(old[0]) >= 4 and all(map(within, old[0])), old)
check("both mesh, and alike", new[1] > 50 and new[1:] == old[1:],
      (new[1:], old[1:]))
check("no second build there: the first, as before",
      len(none[0]) >= 4 and none[1] == new[1], none)
broken = os.path.join(work, "broken")
shutil.copytree(plain, broken)
for base, _dirs, files in os.walk(broken):
    for name in files:
        if "nglib" in name:
            with open(os.path.join(base, name), "wb") as fh:
                fh.write(b"no library")
said = run("old", broken)
check("one that cannot be loaded says so", not said[1]
      and "the mesher for this processor cannot be loaded" in str(said[2]),
      said)
check("this processor is asked without trouble",
      mesher.has_avx2() in (True, False))

print("%d failure(s)" % len(FAILS), flush=True)
sys.exit(1 if FAILS else 0)
