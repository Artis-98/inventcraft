"""An extrude's taper: every side at the angle asked for, holes and all."""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.bridge.host import InProcessHost                # noqa: E402

FAILS = []
host = InProcessHost()
D = 10.0


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if not cond else ""))
    if not cond:
        FAILS.append(name)


def rect(w, h, x=0, y=0):
    return {"rect": {"center": [x, y], "size": [w, h]}}


def circle(d, x=0, y=0):
    return {"circle": {"center": [x, y], "d": d}}


def build(entities, taper, **more):
    doc = host.call("new_document", {})["doc"]
    return host.call("build", {"doc": doc, "ops": [
        {"op": "sketch", "id": "s", "plane": "XY", "entities": entities},
        dict({"op": "extrude", "sketch": "$s", "distance": D,
              "taper": taper}, **more)]})


def cone(d, g):
    e = d + g
    return math.pi / 12 * D * (d * d + d * e + e * e)


def frustum(a, b, g):
    return D / 6 * (a * b + 4 * (a + g / 2) * (b + g / 2)
                    + (a + g) * (b + g))


for angle in (10, -10, 3, 30):
    g = 2 * D * math.tan(math.radians(angle))
    print("%g degrees" % angle)
    for name, entities, want, size in (
            ("a square", [rect(40, 40)], frustum(40, 40, g), 40),
            ("a long rectangle", [rect(80, 20)], frustum(80, 20, g), 80),
            ("a circle", [circle(20)], cone(20, g), 20),
            ("a plate with a hole", [rect(40, 40), circle(20)],
             frustum(40, 40, g) - cone(20, -g), 40),
            ("a tube", [circle(40), circle(20)],
             cone(40, g) - cone(20, -g), 40)):
        got = build(entities, angle)
        ok = got["ok"] and abs(got["after"]["volume"] - want) < 0.01 * abs(
            want) ** 0.5 and got["after"]["solids"] == 1
        check(name, ok, (got.get("error"), want,
                         got.get("after", {}).get("volume")))
        if ok:
            check("  its widest is right", abs(
                got["after"]["bbox"][0] - size - max(g, 0)) < 0.01,
                got["after"]["bbox"])

print("other outlines")
g = 2 * D * math.tan(math.radians(10))
for name, e in (
        ("rounded", {"rounded_rect": {"center": [0, 0], "size": [40, 30],
                                      "r": 5}}),
        ("an L", {"polyline": [[0, 0], [40, 0], [40, 15], [15, 15],
                               [15, 40], [0, 40]], "closed": True}),
        ("a slot", {"slot": {"center": [0, 0], "length": 30, "width": 10}}),
        ("an ellipse", {"ellipse": {"center": [0, 0], "rx": 20, "ry": 10}})):
    got = build([e], 10)
    check(name, got["ok"] and abs(
        got["after"]["bbox"][0] - 40 - g) < 0.02, got.get("error")
        or got["after"]["bbox"])

print("the other way round it widens too, as Inventor's does")
up = build([rect(40, 40)], 10)["after"]
down = build([rect(40, 40)], 10, reversed=True)["after"]
check("the same size below as above", abs(
    up["volume"] - down["volume"]) < 1e-3, (up["volume"], down["volume"]))

print("too much")
got = build([rect(10, 10)], -45)
check("an outline that closes on the way is said, not guessed",
      not got["ok"], got.get("after"))

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
