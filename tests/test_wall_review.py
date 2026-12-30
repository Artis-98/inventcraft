"""An older wall must not take later picks with it silently."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_wall_pockets import wall, downstream, kernel, Document


def legacy():
    doc, step = wall([8], height=16)
    step.thin_version = 1
    doc.rebuild()
    downstream(doc, 6)
    return doc


if __name__ == "__main__":
    doc = legacy()
    old = kernel.volume(doc.shape)
    doc.push_undo()
    step, fillet = doc.features[1:]
    doc.upgrade_wall(step)
    doc.rebuild()
    assert not fillet.error
    assert fillet.refs.refs[0].centre == (6, 6, 5)
    assert "Check this step" in str(doc.last_report.warnings)
    path = doc.save(os.path.join(tempfile.mkdtemp(), "edited.icpart"))
    other = Document.load(path)
    other.rebuild()
    assert other.features[2].check_wall
    assert "Check this step" in str(other.last_report.warnings)
    assert doc.undo()
    doc.rebuild()
    assert not doc.features[2].check_wall and doc.features[1].thin_version == 1
    assert abs(kernel.volume(doc.shape) - old) < 1e-6

    # A missing edge must not be reattached by proximity or index.
    doc, step = wall([10])
    downstream(doc, 6)
    picked = doc.features[-1]
    picked.check_wall = True
    step.thickness = "1.5"
    doc.rebuild()
    assert picked.error and "pick" in picked.error.lower(), picked.error
    assert picked.refs.refs[0].centre == (6, 6, 5)

    # A shorter feature name must not hide a changed wall's warning.
    doc = legacy()
    sketch, step, fillet = doc.features
    sketch.name = "Stock"
    step.name = "Stock: Rim"
    doc.rebuild()
    assert fillet in doc.wall_dependents(step)
    doc.upgrade_wall(step)
    assert fillet.check_wall
