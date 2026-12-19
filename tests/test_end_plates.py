"""Profile-specific vent positions and saved native sheet-metal caps."""
import math
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inventcraft.core import end_plates, frames, kernel, sheetmetal
from inventcraft.core.document import Document


def check(kind, dims, count, mirror=False):
    face = frames.built_face(kind, dims, mirror=mirror)
    geo = SimpleNamespace(fam=SimpleNamespace(kind=kind), dims=dims, face=face,
                          member=SimpleNamespace(mirror=mirror))
    wire, centre, size, holes = end_plates.section(geo, 2, "corners", 12, 1, "top_left")
    assert len(holes) == count
    if kind == "channel":
        assert all((x > 0) == mirror for x, _ in holes)
    for x, y in holes:
        assert kernel.distance_to_point(face, (centre[0]+x, centre[1]+y, 0)) >= 6.999
    doc = end_plates.plate_part(wire, holes, 12, 4)
    path = str(folder/(kind+str(mirror)+".icpart"))
    doc.save(path)
    saved = Document.load(path)
    assert saved.rebuild().ok and saved.sheet_metal
    assert saved.features[-1].type_name == "sheet_face"
    flat = sheetmetal.flat_pattern(saved)
    area = kernel.face_area(frames._face(wire))-count*math.pi*36
    assert abs(sum(kernel.face_area(f) for f in flat.faces)-area) < .01
    saved.set_parameter("Thickness", "5")
    assert saved.rebuild().ok
    assert abs(kernel.volume(saved.shape)-5*area) < .01
    for offset, pattern, diameter in [(0, "none", 10), (0, "single", 16)]:
        _, _, _, centres = end_plates.section(geo, offset, pattern, diameter, 1, "bottom_right")
        assert len(centres) == int(pattern == "single")
        if centres:
            assert centres[0][1] < 0
    try:
        end_plates.section(geo, 0, "corners", 999, 1, "top_left")
    except ValueError:
        pass
    else:
        raise AssertionError("Oversize hole accepted")


with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    os.environ["INVENTCRAFT_CONFIG_DIR"] = tmp
    check("i_beam", frames.family("en-10365-heb").row("HEB 300"), 4)
    for flip in [False, True]:
        check("channel", frames.family("en-10365-upe").row("UPE 200"), 2, flip)
    check("round_tube", dict(d=60, t=3), 4)
    check("square_tube", dict(b=40, t=3, ro=6), 4)
    check("rect_tube", dict(b=60, h=90, t=4, ro=9), 4)
    print("PASS end plate section clearance, sheet gauge and flat areas")
