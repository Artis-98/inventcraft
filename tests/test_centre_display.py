import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from types import SimpleNamespace
from unittest.mock import Mock
from inventcraft.ui.panels import PropertiesPanel

props = dict(centre=(1.9597e-14, -2.8587e-15, 4), bbox=(170, 170, 8),
             mass_g=1, volume_mm3=1, area_mm2=1, faces=4, edges=6)
doc = SimpleNamespace(mass_properties=lambda: props)
panel = Mock()
rows = {}
panel._row = rows.__setitem__
PropertiesPanel._fill(panel, doc)
assert rows["Centre of mass"] == "0, 0, 4 mm", rows
props["centre"] = (0.0254, -25.4, 0)
doc.units = "in"
PropertiesPanel._fill(panel, doc)
assert rows["Centre of mass"] == "0.001, -1, 0 in", rows

print('all passed')
