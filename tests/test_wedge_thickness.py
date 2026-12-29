"""Keep a local thin-wall warning even when the triangle centres are thick."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
from OCP.gp import gp_Pnt

from inventcraft.core import inspection, kernel


def test_wedge():
    # The lower surface sees 0.5 mm at the narrow end. Even the nearest
    # triangle centroid sees 3.67 mm, well above the warning threshold.
    outline = BRepBuilderAPI_MakePolygon()
    for x, z in ((0, 0), (100, 0), (100, 10), (0, 0.5)):
        outline.Add(gp_Pnt(x, 0, z))
    outline.Close()
    wedge = kernel.extrude(kernel.face_from_wire(outline.Wire()), (0, 1, 0), 30)
    result = inspection.thickness(wedge, minimum=1.2)
    thin = result.values < 1.2
    assert np.isclose(result.summary["thinnest"], 0.5, atol=1e-4), result.summary
    assert result.summary["thin_faces"], result.summary
    assert np.any(thin & np.isclose(result.mesh.points[:, 0], 0))
    assert np.allclose(result.colours[thin], inspection.BAD)


if __name__ == "__main__":
    test_wedge()
    print("Thin edge detected and marked.")
