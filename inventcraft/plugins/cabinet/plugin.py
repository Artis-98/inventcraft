"""Cabinet Builder: a simple carcass from its outside sizes.

Two sides standing full height, a top and a bottom between them, a back
let in between the sides behind the top and bottom, and shelves spaced
evenly.  Every panel is a solid of its own, named, so the parts list and
the cut list read "Left side", "Shelf 2"; the sizes are parameters (W,
H, D, T, BT), so the cabinet resizes when one changes.  With joints on,
the top and bottom are held in the sides by tabs in slots.

X across the front, Y back, Z up; the front bottom left corner on the
origin.  Only plugin_api is used, as a plugin should.
"""
from inventcraft.plugin_api import BOOL, INTEGER, NUMBER, Builder, Field


def make(v):
    steps = [
        {"op": "parameter", "name": "W", "value": v["width"],
         "comment": "outside width"},
        {"op": "parameter", "name": "H", "value": v["height"],
         "comment": "outside height"},
        {"op": "parameter", "name": "D", "value": v["depth"],
         "comment": "outside depth"},
        {"op": "parameter", "name": "T", "value": v["thickness"],
         "comment": "board thickness"},
        {"op": "parameter", "name": "BT", "value": v["back"],
         "comment": "back panel thickness"},
    ]

    def panel(name, size, at, first=False):
        step = {"op": "primitive", "kind": "box", "name": name,
                "body_name": name, "a": size[0], "b": size[1],
                "c": size[2], "origin": list(at)}
        if not first:
            step["operation"] = "new"
        return step

    steps += [
        panel("Left side", ("T", "D", "H"), (0, 0, 0), first=True),
        panel("Right side", ("T", "D", "H"), ("W - T", 0, 0)),
        panel("Bottom", ("W - 2*T", "D - BT", "T"), ("T", 0, 0)),
        panel("Top", ("W - 2*T", "D - BT", "T"), ("T", 0, "H - T")),
        panel("Back", ("W - 2*T", "BT", "H"), ("T", "D - BT", 0)),
    ]
    n = int(v["shelves"])
    if n:
        steps.append({"op": "parameter", "name": "N", "value": n,
                      "comment": "shelves"})
        steps.append({"op": "parameter", "name": "GAP",
                      "value": "(H - 2*T - N*T) / (N + 1)",
                      "comment": "clear height between shelves"})
        for i in range(1, n + 1):
            steps.append(panel(
                "Shelf %d" % i, ("W - 2*T - 1", "D - BT - 20", "T"),
                ("T + 0.5", 0, "T + %d*GAP + %d*T" % (i, i - 1))))
    if v["joints"]:
        for side in ("Left side", "Right side"):
            for board in ("Bottom", "Top"):
                steps.append({
                    "op": "body_joint", "name": "%s in %s" % (
                        board, side.lower()),
                    "kind": "tabs", "body_a": side, "body_b": board,
                    "count": 2, "tab": "min(D/5, 60)",
                    "clearance": 0.2})
    return steps


def setup(api):
    api.add_builder(Builder(
        id="carcass",
        title="Cabinet",
        description="A carcass from its outside sizes: sides, top, bottom, "
                    "back and shelves, each a solid of its own.",
        icon="box",
        make=make,
        fields=[
            Field("width", "Width", NUMBER, 600, "Outside, across the front",
                  low=100, high=3000),
            Field("height", "Height", NUMBER, 720, "Outside, floor to top",
                  low=100, high=3000),
            Field("depth", "Depth", NUMBER, 560, "Outside, front to back",
                  low=100, high=1500),
            Field("thickness", "Board", NUMBER, 18, "Sides, top, bottom "
                  "and shelves", low=6, high=50),
            Field("back", "Back panel", NUMBER, 6, "Its thickness", low=3,
                  high=25),
            Field("shelves", "Shelves", INTEGER, 1, "Spaced evenly", low=0,
                  high=10),
            Field("joints", "Tabs and slots", BOOL, False, "Top and bottom "
                  "held in the sides by tabs in slots, for CNC cut boards"),
        ]))
