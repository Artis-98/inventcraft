"""A section made over the bridge stands on the side its projection asks
for: away from where it is looked from in first angle, towards it in third
(issue 199)."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from inventcraft.bridge.host import InProcessHost             # noqa: E402
from inventcraft.bridge import drawing_ops as dr               # noqa: E402

FAILS = []
OUT = {"right": (1, 0), "left": (-1, 0), "above": (0, 1), "below": (0, -1)}


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("" if cond else "  %s" % (extra,)))
    if not cond:
        FAILS.append(name)


def looks(line):
    """Which way a section cut on this line looks: to the line's right."""
    dx, dy = line[2] - line[0], line[3] - line[1]
    return (dy, -dx)


side = dr._section_side
up, across = [0.0, -9.0, 0.0, 9.0], [-9.0, 0.0, 9.0, 0.0]
for third in (False, True):
    name = "third angle" if third else "first angle"
    for line, places in ((up, ("", "right", "left")),
                         (across, ("", "above", "below"))):
        for place in places:
            got, where = side(line, place, False, third)
            way = sum(a * b for a, b in zip(looks(got), OUT[where]))
            check("%s, %s cut, place %r" % (
                name, "vertical" if line is up else "horizontal", place),
                (way < 0) == third and (not place or where == place),
                (got, where))
    for line in (up, up[2:] + up[:2], across, across[2:] + across[:2]):
        got, where = side(line, "", True, third)
        way = sum(a * b for a, b in zip(looks(got), OUT[where]))
        check("%s, a line with ends keeps its direction" % name,
              got == line and (way < 0) == third, (got, where))
check("a side that was named stays with a line of one's own",
      side(up, "left", True, False) == (up, "left"))

# and on a sheet, as the reporter did it
h = InProcessHost()
part = h.call("new_document", {})["doc"]
h.call("build", {"doc": part, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [60, 40]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 20, "operation": "join"}]})
path = os.path.join(tempfile.mkdtemp(), "Block.icpart")
h.call("save_document", {"doc": part, "path": path})
for standard in ("ISO", "ANSI"):
    sheet = h.call("drawing_create", {"source": path,
                                      "standard": standard})["doc"]
    h.call("drawing_base_view", {"doc": sheet, "orientation": "right",
                                 "scale": "1:1", "at": [200, 150]})
    h.call("drawing_section_view", {
        "doc": sheet, "parent": "View1",
        "cut": {"direction": "vertical", "at": 0}})
    views = h.workspace.get(sheet).document.active().views
    base = views[0]
    cut = next(v for v in views if v.kind == "section")
    way = looks(cut.cut)[0] * (cut.x - base.x)
    check("%s: drawn on the right side" % standard,
          (way < 0) == (standard == "ANSI") and not cut.error,
          (cut.cut, cut.x, base.x))
print("FAILED" if FAILS else "all passed")
sys.exit(1 if FAILS else 0)
