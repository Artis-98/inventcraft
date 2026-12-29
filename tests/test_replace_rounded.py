import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import kernel as k, surfaces as s
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge


def sheet(points, y, depth):
    curve = k._spline_curve([(x, y, z) for x, z in points],
                            (0, 1, 0), True, False)
    return k.extrude(BRepBuilderAPI_MakeEdge(curve).Edge(), (0, 1, 0), depth)


def rounded():
    block = k.box(110, 66, 44, (-55, -33, 0))
    uprights = [e for e in k.edges(block)
                if abs(k.edge_length(e) - 44) < 1e-6]
    return k.fillet(block, uprights, 10)


def top(shape):
    return max(k.faces(shape), key=lambda f: k.shape_centre(f)[2])


skin = sheet([(-90, 38), (-45, 26), (0, 38), (45, 50), (90, 38)], -60, 120)
for block in (k.box(110, 66, 44, (-55, -33, 0)), rounded()):
    result = s.replace_faces(block, [top(block)], skin)
    assert k.is_valid(result) and not s.faults(result)
    bounds = k.exact_bounding_box(result)
    assert abs(bounds[2]) < 1e-5 and 50 < bounds[5] < 51, bounds
    # The spline is symmetric about (0,38) over either footprint.
    expected = k.volume(block) * 38 / 44
    assert abs(k.volume(result) - expected) < expected * 1e-4

print("all passed")
