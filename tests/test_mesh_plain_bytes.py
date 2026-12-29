"""A mesh whose first triangle is all small byte values came in as nothing:
"its triangles could not be made into faces".  Written out for the kernel's
STL reader it had no byte above 126 near its start, and the reader takes
such a file for one written in text."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

import numpy as np  # noqa: E402

from inventcraft.core import kernel, meshimport  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + ascii(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


# a tetrahedron on the origin: 0, 2 and 8 have no large byte in them
points = np.array([(0, 0, 0), (8, 0, 0), (0, 8, 0), (0, 0, 8)], float)
for name, first in (("small bytes first", 1.0), ("others", 1.01)):
    mesh = meshimport.Mesh(points * first, np.array(
        [(0, 2, 1), (0, 1, 3), (1, 2, 3), (0, 3, 2)]))
    try:
        solid = meshimport.to_solid(mesh)
        want = 8 ** 3 / 6 * first ** 3
        check(name + ": a solid of its size",
              math.isclose(kernel.volume(solid), want, rel_tol=1e-5),
              kernel.volume(solid))
        check(name + ": four faces", len(kernel.faces(solid)) == 4)
    except meshimport.MeshError as exc:
        check(name + ": it comes in", False, str(exc))
sys.exit(1 if FAILS else 0)
