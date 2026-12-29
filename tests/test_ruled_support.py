import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import kernel as k, surfaces as s


def rounded():
    block = k.box(110, 66, 44, (-55, -33, 0))
    uprights = [e for e in k.edges(block)
                if abs(k.edge_length(e) - 44) < 1e-6]
    return k.fillet(block, uprights, 10)


def top(shape):
    return max(k.faces(shape), key=lambda f: k.shape_centre(f)[2])


block = rounded()
lid = top(block)
edges = [e for e in k.edges(block) if abs(k.shape_centre(e)[2] - 44) < 1e-6]
assert len(edges) == 8
for order in (edges, edges[::-1]):
    band = s.ruled(block, order, 26, "normal", 0)
    assert k.is_valid(band) and len(k.faces(band)) == 8
    for face in k.faces(band):
        bounds = k.exact_bounding_box(face)
        assert abs(bounds[2] - 44) < 1e-5 and abs(bounds[5] - 70) < 1e-5, bounds

edge = min(edges, key=lambda e: k.shape_centre(e)[0])
wall = next(f for f in s.faces_of_edge(block, edge) if not f.IsSame(lid))
explicit = s.ruled(block, [edge], 26, faces=[wall])
assert abs(k.exact_bounding_box(explicit)[0] + 81) < 1e-5

print("all passed")
