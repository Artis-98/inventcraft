"""Linear ball bearings above a 12 mm shaft: writes linear-ball-bearing.icpart
and .csv.

    python tools/stdlib/families/linear-ball-bearing.py

One end is on XY, the axis is Z.  Without the grooves for retaining rings:
there is no open source for where they are.
"""
from drive_backbone import Backbone, table

FAMILY = "linear-ball-bearing"

# shaft: outside diameter, length
SIZES = {13: (23, 32), 16: (28, 37), 20: (32, 42), 25: (40, 59),
         30: (45, 64), 35: (52, 70), 40: (60, 80), 50: (80, 100),
         60: (90, 110), 80: (120, 140), 100: (150, 175)}


def backbone() -> None:
    b = Backbone([("d", "20"), ("D", "32"), ("L", "42")])
    s = b.sketch("Bearing")
    b.circle(s, "0", "0", "D")
    b.extrude("Bearing", s, "L")
    s = b.sketch("Bore")
    b.circle(s, "0", "0", "d")
    b.extrude("Bore", s, "L", operation="cut")
    b.doc.material = "Steel"
    b.face("end")
    b.save(FAMILY)


if __name__ == "__main__":
    backbone()
    table(FAMILY, [
        ("name", "Linear Ball Bearing, Large"),
        ("standard", "Asian series"),
        ("category", "Motion/Linear Guides"),
        ("source", "BOSL2, https://github.com/BelfrySCAD/BOSL2 commit "
         "e3d33174a6c971cccd78fd3d7913c18387b89a43, linear_bearings.scad, "
         "function lmXuu_info"),
        ("one source", "every size rests on BOSL2 alone; the European series "
         "has other outside sizes"),
        ("keywords", "linear bushing ball bushing shaft guide LM UU"),
        ("licence", "BSD-2-Clause, BSD-2-Clause BOSL2.txt"),
        ("choose", "d"),
    ], ["d", "D", "L"], [["%d mm" % d, d, D, L]
                         for d, (D, L) in SIZES.items()])
