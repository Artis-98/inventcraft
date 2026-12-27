import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from inventcraft.core import edgequery, kernel

ring = BRepAlgoAPI_Cut(kernel.cylinder(85, 8),
                       kernel.cylinder(45, 10, (0, 0, -1))).Shape()
for meshed in (False, True):
    if meshed:
        BRepMesh_IncrementalMesh(ring, 0.3, False, 0.5, False)
    for end, z in (("+z", 8), ("-z", 0)):
        query = {"kind": "circle", "at": end}
        edges = edgequery.edges(ring, query)
        assert len(edges) == 2
        assert all(abs(kernel.edge_middle(e)[2] - z) < 1e-6 for e in edges)

print('all passed')
