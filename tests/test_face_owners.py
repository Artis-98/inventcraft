"""Which feature made which face, for lighting a feature up on the model
from the tree and its row in the tree from the model (GitHub #31): right
for an ordinary part, and quick for an imported mesh of thousands of
faces, which used to freeze the window the first time the pointer crossed
it.  A mesh brought in as a mesh only is never made pickable, which used
to crash the program."""
import math
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

import numpy as np                                                 # noqa: E402

from inventcraft.core import kernel, meshimport as mi                    # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import (FilletFeature, ImportFeature,     # noqa: E402
                                       PrimitiveFeature)

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


print("an ordinary part")
doc = Document()
box = PrimitiveFeature(kind="box", a="40", b="30", c="20")
doc.add_feature(box)
fillet = FilletFeature()
fillet.radius = "3"
fillet.all_edges = True
doc.add_feature(fillet)
doc.rebuild()
rounds = doc.feature_faces(fillet.id)
check("the fillet owns its rounds", len(rounds) >= 12, len(rounds))
flat = [f for f in kernel.faces(doc.shape) if not any(
    f.IsSame(r) for r in rounds)]
check("and the box its flat faces", flat and all(
    doc.feature_owning(f) == box.id for f in flat),
    [doc.feature_owning(f) for f in flat][:6])

print("an imported mesh of thousands of faces")
n = 90
u = np.linspace(0, math.pi, n)
v = np.linspace(0, 2 * math.pi, n, endpoint=False)
U, V = np.meshgrid(u, v, indexing="ij")
pts = np.c_[(np.sin(U) * np.cos(V)).ravel(), (np.sin(U) * np.sin(V)).ravel(),
            np.cos(U).ravel()] * 50
faces = []
for i in range(n - 1):
    for j in range(n):
        a, b = i * n + j, i * n + (j + 1) % n
        faces += [(a, a + n, b), (b, a + n, b + n)]
ball = mi._welded(pts[np.array(faces)].reshape(-1, 3))
path = os.path.join(tempfile.mkdtemp(), "ball.stl")
mi.write_stl(ball, path)
mesh_doc = Document()
imp = ImportFeature(path=path)
mesh_doc.add_feature(imp)
mesh_doc.rebuild()
count = len(kernel.faces(mesh_doc.shape))
started = time.perf_counter()
owned = mesh_doc.feature_faces(imp.id)
took = time.perf_counter() - started
check("every one of its %d faces is the import's" % count,
      len(owned) == count, (len(owned), count))
check("found in a moment, not minutes", took < 3.0, round(took, 2))
face = kernel.faces(mesh_doc.shape)[count // 2]
started = time.perf_counter()
check("a face under the pointer is told the import's at once",
      mesh_doc.feature_owning(face) == imp.id
      and time.perf_counter() - started < 1.0)

print("a mesh only is never pickable")
from inventcraft.ui import viewport                                     # noqa: E402
from OCP.AIS import AIS_Shape                                            # noqa: E402
only = mi.load(path, solid=False)
check("a mesh only is seen as one", viewport._is_mesh_only(AIS_Shape(only)))
check("an ordinary body is not", not viewport._is_mesh_only(
    AIS_Shape(doc.shape)))

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
