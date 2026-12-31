"""Rod clevis, ISO 8140, for the rods of ISO 15552 and ISO 21287 cylinders.

The face against the rod's nut is the XY plane, the rod screws in up Z and
the pin lies along X."""
from draw_second import Backbone, numbers

FAMILY = "iso-8140-clevis"
NOTES = {
    "name": "Rod Clevis",
    "standard": "ISO 8140",
    "category": "Pneumatics/Rod Ends",
    "source": "ISO 8140:2018 Table 1, as its public preview prints it, "
              "https://cdn.standards.iteh.ai/samples/72169/"
              "e9bfd016ccf5477aab6f78096769e174/ISO-8140-2018.pdf; found the "
              "same in MitCad, "
              "https://github.com/mitcad/Mitcad commit 7016b9d, "
              "tools/libraries/pneumatic-cylinders, MIT. width is "
              "the largest the standard allows, tap the thread less its "
              "pitch",
    "licence": "MIT",
    "keywords": "fork head yoke pin rod end cylinder pneumatic AP2",
    "choose": "rod_thread",
}
COLUMNS = ["rod_thread", "thread", "tap", "pin", "gap", "width",
           "pin_height", "slot"]
#        KK                core  CK  CM  CL  CE   LE
ROWS = [
    ["M10x1.25", 10, 8.75, 10, 10, 20, 40, 20],
    ["M12x1.25", 12, 10.75, 12, 12, 24, 48, 24],
    ["M16x1.5", 16, 14.5, 16, 16, 32, 64, 32],
    ["M20x1.5", 20, 18.5, 20, 20, 40, 80, 40],
    ["M27x2", 27, 25, 30, 30, 55, 110, 54],
]


def build() -> Backbone:
    b = Backbone()
    numbers(b, COLUMNS, ROWS[0])
    # inside the standard's largest radius about the pin at every size
    b.param("top", "pin_height + 0.6*width")
    b.param("corner", "0.2*width")
    s = b.drawing("Fork", "YZ")
    s.outline([("-width/2", "0"), ("width/2", "0"),
               ("width/2", "top - corner"), ("width/2 - corner", "top"),
               ("-(width/2 - corner)", "top"), ("-width/2", "top - corner")])
    b.extrude("Fork", s, "width", both=True)
    s = b.drawing("Slot", b.plane("Slot Floor", "pin_height - slot"))
    s.rectangle("gap", "2*width")
    b.cut("Slot", s, "2*slot + width")
    s = b.drawing("Pin Hole", "YZ")
    s.circle("pin", "0", "pin_height")
    b.cut("Pin Hole", s, "2*width", both=True)
    s = b.drawing("Rod Thread")
    s.circle("tap")
    b.cut("Rod Thread", s, "pin_height - slot")
    return b


if __name__ == "__main__":
    build().save(FAMILY, NOTES, COLUMNS, [[r[0]] + r for r in ROWS])
