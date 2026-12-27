import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import generators, kernel

doc = generators.Spring(2, 20, 50, 8).part()
z = kernel.bounding_box(doc.shape)[5]
doc.params.set_expression("free", "60")
doc.rebuild()
assert abs(kernel.bounding_box(doc.shape)[5] - z - 10) < 0.1
volume = kernel.volume(doc.shape)
doc.params.set_expression("pitch", "8")
doc.rebuild()
assert kernel.volume(doc.shape) < 0.9 * volume
assert abs(kernel.bounding_box(doc.shape)[5] - 60) < 0.1

print('all passed')
