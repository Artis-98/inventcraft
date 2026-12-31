"""Rod end with a spherical eye, ISO 8139, for the rods of ISO 15552 and
ISO 21287 cylinders.

The face against the rod's nut is the XY plane, the rod screws in up Z and
the eye's bore lies along X.  The ball is drawn standing straight."""
from draw_second import Backbone, numbers

FAMILY = "iso-8139-rod-eye"
NOTES = {
    "name": "Spherical Rod Eye",
    "standard": "ISO 8139",
    "category": "Pneumatics/Rod Ends",
    "source": "ISO 8139:1991 Table 1, as its public preview prints it, "
              "https://cdn.standards.iteh.ai/samples/15221/"
              "8f3918ee944a4a84b92c506b08852f34/ISO-8139-1991.pdf; found the "
              "same in MitCad, "
              "https://github.com/mitcad/Mitcad commit 7016b9d, "
              "tools/libraries/pneumatic-cylinders, MIT. The outside of the "
              "eye is MitCad's own shape, inside the standard's largest; "
              "tap_depth is the standard's alone, tap the thread less its "
              "pitch",
    "licence": "MIT",
    "keywords": "rod end heim joint ball spherical bearing cylinder pneumatic AP6",
    "choose": "rod_thread",
}
COLUMNS = ["rod_thread", "thread", "tap", "tap_depth", "bore", "width",
           "eye_height"]
#        KK                core   AX  CN  EN  CE
ROWS = [
    ["M10x1.25", 10, 8.75, 20, 10, 14, 43],
    ["M12x1.25", 12, 10.75, 22, 12, 16, 50],
    ["M16x1.5", 16, 14.5, 28, 16, 21, 64],
    ["M20x1.5", 20, 18.5, 33, 20, 25, 77],
    ["M27x2", 27, 25, 51, 30, 37, 110],
]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    b.param("head", "2.2*bore")
    b.param("housing", "0.6*width", "the eye beside the ball")
    b.param("clear", "1.2*bore + 4", "from the shank to the eye's middle")
    s = b.drawing("Shank")
    s.circle("1.6*thread")
    b.extrude("Shank", s, "eye_height - clear")
    s = b.drawing("Neck", b.plane("Shank Top", "eye_height - clear"))
    s.rectangle("housing", "thread")
    b.extrude("Neck", s, "clear")
    s = b.drawing("Eye", "YZ")
    s.circle("head", "0", "eye_height")
    b.extrude("Eye", s, "housing", both=True)
    s = b.drawing("Ball", "YZ")
    s.circle("1.45*bore", "0", "eye_height")
    b.extrude("Ball", s, "width", both=True)
    s = b.drawing("Bore", "YZ")
    s.circle("bore", "0", "eye_height")
    b.cut("Bore", s, "2*width", both=True)
    s = b.drawing("Rod Thread")
    s.circle("tap")
    b.cut("Rod Thread", s, "tap_depth")
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS, [[r[0]] + r for r in ROWS])
