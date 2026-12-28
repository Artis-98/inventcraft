import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import kernel as k, surfaces as s
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge


def sheet(points, y, depth):
    curve = k._spline_curve([(x, y, z) for x, z in points],
                            (0, 1, 0), True, False)
    return k.extrude(BRepBuilderAPI_MakeEdge(curve).Edge(), (0, 1, 0), depth)


skin = sheet([(-70, 0), (-40, 22), (0, 4), (46, 14)], 0, 80)
bounds = k.exact_bounding_box(skin)
edges = k.edges(skin)
assert len(edges) == 4
for edge in edges:
    grown = s.extend(skin, [edge], 50)
    assert k.is_valid(grown)
    before = k.exact_bounding_box(edge)
    after = k.exact_bounding_box(grown)
    axis = 0 if before[3] - before[0] < 1e-5 else 1
    end = axis if abs(before[axis] - bounds[axis]) < 1e-5 else axis + 3
    assert abs(after[end] - bounds[end]) > 1, (end, after)
    assert abs(after[(end + 3) % 6] - bounds[(end + 3) % 6]) < 1e-4
    added = k.surface_area(grown) - k.surface_area(skin)
    assert abs(added / k.edge_length(edge) - 50) < 0.1, added

print("all passed")
