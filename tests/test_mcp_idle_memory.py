"""A server nobody has asked for anything stays small.

Every open chat starts a server of its own. It holds the conversation, the
host process holds the geometry, and that one starts with the first real
call. One import of core.features in the server had put OpenCASCADE and
numpy into all of them, and numpy reserves memory for every processor
thread: 550 MB and more for a chat that never made a part.
"""

import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

FAILS = []


def check(name, ok, note=""):
    print("  %s %s%s" % ("ok  " if ok else "FAIL", name,
                         "" if ok else "  -- %s" % (note,)))
    if not ok:
        FAILS.append(name)


def run(code, **extra):
    env = {k: v for k, v in os.environ.items() if k != "OPENBLAS_NUM_THREADS"}
    env.update(extra)
    out = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env,
                         stdin=subprocess.DEVNULL, capture_output=True,
                         text=True, timeout=120)
    return (out.stdout.strip().splitlines() or [out.stderr[-400:]])[-1]


HEAVY = ("OCP", "numpy", "scipy", "PySide6", "vtkmodules",
         "inventcraft.core.features")

print("the server")
got = run("import sys; import inventcraft.mcp.server; "
          "print([m for m in %r if m in sys.modules])" % (HEAVY,))
check("loads no geometry, numpy or window", got == "[]", got)

print("the feature names it shows")
from inventcraft.bridge.feature_names import FEATURE_NAMES  # noqa: E402
from inventcraft.core.features import FEATURE_TYPES         # noqa: E402
check("are those of the features",
      sorted(FEATURE_NAMES) == sorted(FEATURE_TYPES),
      set(FEATURE_NAMES) ^ set(FEATURE_TYPES))
check("begin with the sketch", FEATURE_NAMES[0] == "sketch")

print("the host's maths threads")
SEEN = """
import builtins, os
from inventcraft.bridge import host
real, seen = builtins.__import__, []
def spy(name, *a, **k):
    if name == 'numpy' and not seen:
        seen.append(os.environ.get('OPENBLAS_NUM_THREADS'))
    return real(name, *a, **k)
builtins.__import__ = spy
host._load_ops()
print(seen[0], os.environ.get('OPENBLAS_NUM_THREADS'))
"""
want = str(min(4, os.cpu_count() or 1))
got = run(SEEN)
check("few while numpy loads, and nothing left for other processes",
      got == want + " None", got)
got = run(SEEN, OPENBLAS_NUM_THREADS="2")
check("the user's own number stays", got == "2 2", got)

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
