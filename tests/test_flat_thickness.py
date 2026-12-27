import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from inventcraft.core import inspection, kernel


def check(shape, expected):
    measured = inspection.thickness(shape, 1.6).values
    assert np.allclose(measured, expected, atol=1e-4), np.unique(measured)


tray = kernel.boolean(kernel.box(100, 60, 30),
                      kernel.box(94, 54, 30, (3, 3, 3)), "cut")
check(tray, 3)
check(kernel.box(30, 30, 2), 2)
check(kernel.box(8, 8, 8), 8)
tube = kernel.boolean(kernel.cylinder(10, 30), kernel.cylinder(8, 30), "cut")
m = inspection.mesh(tube)
values = inspection.thickness(tube, m=m).values
assert np.allclose(values[np.abs(m.normals[:, 2]) < 0.1], 2, atol=1e-4)

print('all passed')
