"""Cabinet Builder: a simple carcass from its outside sizes.

Two sides standing full height, a top and a bottom between them, a back
let in between the sides behind the top and bottom, and shelves spaced
evenly.  By default an assembly: each panel a part of its own, so the
parts list counts them and an exploded view pulls them apart; or one
part with a solid per panel.  The sizes are parameters (W, H, D, T, BT)
in every part, so a panel resizes when one changes.  With tabs and
slots on, the top and bottom are held in the sides by tabs in slots.

X across the front, Y back, Z up; the front bottom left corner on the
origin.  Only plugin_api is used, as a plugin should.
"""
from inventcraft.plugin_api import BOOL, INTEGER, NUMBER, Builder, Field


def panels(v):
    """Every panel: (name, size, origin), sizes as expressions over the
    parameters."""
    out = [
        ("Left side", ("T", "D", "H"), (0, 0, 0)),
        ("Right side", ("T", "D", "H"), ("W - T", 0, 0)),
        ("Bottom", ("W - 2*T", "D - BT", "T"), ("T", 0, 0)),
        ("Top", ("W - 2*T", "D - BT", "T"), ("T", 0, "H - T")),
        ("Back", ("W - 2*T", "BT", "H"), ("T", "D - BT", 0)),
    ]
    n = int(v["shelves"])
    for i in range(1, n + 1):
        out.append(("Shelf %d" % i, ("W - 2*T - 1", "D - BT - 20", "T"),
                    ("T + 0.5", 0, "T + %d*GAP + %d*T" % (i, i - 1))))
    return out


def parameters(v):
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
    n = int(v["shelves"])
    if n:
        steps.append({"op": "parameter", "name": "N", "value": n,
                      "comment": "shelves"})
        steps.append({"op": "parameter", "name": "GAP",
                      "value": "(H - 2*T - N*T) / (N + 1)",
                      "comment": "clear height between shelves"})
    return steps


def box(name, size, at, new=False):
    step = {"op": "primitive", "kind": "box", "name": name,
            "body_name": name, "a": size[0], "b": size[1], "c": size[2],
            "origin": list(at)}
    if new:
        step["operation"] = "new"
    return step


def make(v):
    tab = min(v["depth"] / 5.0, 60.0)
    pairs = [(side, board) for side in ("Left side", "Right side")
             for board in ("Bottom", "Top")]
    if v["assembly"]:
        # a part per panel, each in place, so it sits at the origin of
        # the assembly as it is drawn
        return {
            "name": "Cabinet %gx%gx%g" % (v["width"], v["height"],
                                         v["depth"]),
            "parts": [{"name": name,
                       "steps": parameters(v) + [box(name, size, at)]}
                      for name, size, at in panels(v)],
            "joints": [{"kind": "tabs", "a": side, "b": board, "count": 2,
                        "tab": tab, "clearance": 0.2}
                       for side, board in pairs] if v["joints"] else []}
    steps = parameters(v)
    for k, (name, size, at) in enumerate(panels(v)):
        steps.append(box(name, size, at, new=k > 0))
    if v["joints"]:
        for side, board in pairs:
            steps.append({
                "op": "body_joint", "name": "%s in %s" % (
                    board, side.lower()),
                "kind": "tabs", "body_a": side, "body_b": board,
                "count": 2, "tab": tab, "clearance": 0.2})
    return steps


def setup(api):
    api.add_builder(Builder(
        id="carcass",
        title="Cabinet",
        description="A carcass from its outside sizes: sides, top, bottom, "
                    "back and shelves; an assembly of panels, or one part.",
        icon="cabinet.svg",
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
            Field("assembly", "Assembly of panels", BOOL, True,
                  "Each panel a part of its own, for the parts list, the "
                  "cut list and exploded views; off: one part"),
            Field("joints", "Tabs and slots", BOOL, False, "Top and bottom "
                  "held in the sides by tabs in slots, for CNC cut boards"),
        ]))
