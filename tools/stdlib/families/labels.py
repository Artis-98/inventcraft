"""What the columns of the shipped families are called on screen.

    python tools/stdlib/families/labels.py

Writes the ``# labels:`` line into every table; run it after a family's own
script.  Columns without a label are how the part is drawn, and are not
shown when a size is picked.
"""
import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..",
                   "..", "inventcraft", "stdlib", "families")

_CYLINDER = ("bore = Bore, stroke = Stroke, extension = Extension, "
             "rod = Rod diameter")
_PULLEY = ("profile = Profile, belt = Belt width, z = Teeth, bore = Bore, "
           "p = Pitch, od = Outside diameter")
LABELS = {
    "bearing-unit-pillow-iso-3228": "d = Shaft diameter, H = Axis height, "
                                    "L = Length, A = Width, "
                                    "J = Hole spacing",
    "bearing-unit-square-iso-3228": "d = Shaft diameter, L = Width, "
                                    "J = Hole spacing, N = Hole diameter, "
                                    "A = Height",
    "bearing-unit-oval-iso-3228": "d = Shaft diameter, H = Length, "
                                  "L = Width, J = Hole spacing, "
                                  "N = Hole diameter, A = Height",
    "timing-pulley-straight": _PULLEY,
    "timing-pulley-round": _PULLEY,
    "v-belt-pulley-iso-4183": "section = Cross section, "
                              "dp = Pitch diameter, grooves = Grooves, "
                              "bore = Bore, od = Outside diameter",
    "ball-screw-iso-3408": "d = Diameter, lead = Lead, L = Length",
    "din-705-collar": "bore = Bore, width = Width, "
                      "outside = Outside diameter",
    "en-60715-rail": "profile = Profile, slots = Slots, length = Length, "
                     "width = Width, height = Height",
    "iso-15552-cylinder": _CYLINDER + ", square = Body width, "
                          "spacing = Hole spacing, "
                          "length = Length without stroke",
    "iso-21287-cylinder": _CYLINDER + ", square = Body width, "
                          "spacing = Hole spacing, "
                          "length = Length without stroke",
    "iso-6432-cylinder": _CYLINDER + ", tube = Tube diameter, "
                         "pin = Pin diameter, eye_width = Eye width",
    "iso-15552-flange": "bore = Bore, width = Width, square = Height, "
                        "thickness = Thickness, "
                        "flange_spacing = Hole spacing, "
                        "flange_hole = Hole diameter",
    "iso-15552-foot": "bore = Bore, axis_height = Axis height, "
                      "thickness = Thickness, foot_spacing = Hole spacing, "
                      "foot_hole = Hole diameter",
    "iso-15552-rear-clevis": "bore = Bore, pin = Pin diameter, gap = Gap, "
                             "reach = Pin height, width = Width",
    "iso-8139-rod-eye": "rod_thread = Rod thread, bore = Bore, "
                        "width = Width, eye_height = Pin height",
    "iso-8140-clevis": "rod_thread = Rod thread, pin = Pin diameter, "
                       "gap = Gap, width = Width, pin_height = Pin height",
    "linear-ball-bearing": "d = Shaft diameter, D = Outside diameter, "
                           "L = Length",
    "linear-guide-carriage": "guide = Size, rail_width = Rail width, "
                             "form = Form, "
                             "width = Width, height = Height, "
                             "length = Length",
    "linear-guide-rail": "guide = Size, width = Rail width, "
                         "length = Length, "
                         "height = Height, pitch = Hole spacing, "
                         "hole = Hole diameter",
    "motor-iec-60072": "frame = Frame size, mounting = Mounting, "
                       "L = Body length, H = Axis height, "
                       "D = Shaft diameter, E = Shaft length, "
                       "body = Body diameter",
    "nema-stepper": "frame = Frame size, body_length = Body length, "
                    "shaft_length = Shaft length, square = Body width, "
                    "spacing = Hole spacing, hole = Hole diameter, "
                    "shaft = Shaft diameter, pilot = Spigot diameter",
    "parallel-key-iso-773": "form = Form, section = Cross section, L = Length, "
                            "b = Width, h = Height, t1 = Depth in shaft, "
                            "t2 = Depth in hub",
    "sprocket-iso-606": "chain = Chain, teeth = Teeth, bore = Bore, "
                        "p = Pitch, d1 = Roller diameter, b1 = Inner width",
    "trapezoidal-screw-iso-2904": "d = Diameter, pitch = Pitch, L = Length, "
                                  "core = Core diameter",
}


def main() -> None:
    for name in sorted(os.listdir(OUT)):
        stem, extension = os.path.splitext(name)
        if extension != ".csv":
            continue
        path = os.path.join(OUT, name)
        with open(path, encoding="utf-8", newline="") as fp:
            lines = [line for line in fp.read().splitlines()
                     if not line.startswith("# labels:")]
        at = next(i for i, line in enumerate(lines)
                  if line.startswith("# choose:"))
        lines.insert(at + 1, "# labels: " + LABELS[stem])
        with open(path, "w", encoding="utf-8", newline="\n") as fp:
            fp.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
