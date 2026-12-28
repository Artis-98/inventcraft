"""Core/Cavity headless import order and opening clearance."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Import this first, as a script using the mould API can do.
from inventcraft.core.mold import CoreCavityFeature  # noqa: E402
from inventcraft.core import features as F, kernel  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

restored = F.Feature.from_dict(CoreCavityFeature().to_dict())
print("restored", type(restored).__name__)
doc = Document()
block = F.PrimitiveFeature()
block.kind = "box"
block.a, block.b, block.c = "40", "30", "20"
doc.add_feature(block)
mould = CoreCavityFeature()
doc.add_feature(mould)
for value in ("0", "2", "1 - 3"):
    mould.opening = value
    doc.rebuild()
    if value == "1 - 3":
        assert "opening" in str(mould.error).lower(), mould.error
    else:
        assert not mould.error, mould.error
        core, cavity = doc.bodies[-2:]
        assert kernel.common_volume(core.shape, cavity.shape) < 1e-6
assert isinstance(restored, CoreCavityFeature)
print("all passed")
