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
from inventcraft.plugin_api import BOOL, INTEGER, NUMBER, TEXT, Builder, Field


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
        # against the back, set back 20 from the front for a door
        out.append(("Shelf %d" % i, ("W - 2*T", "D - BT - 20", "T"),
                    ("T", 20, "T + %d*GAP + %d*T" % (i, i - 1))))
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


# ------------------------------------------------------------------ kitchen

# what each colour of part is made of: board, oak, steel
MATERIAL = {}
CARCASS = "#f2efe8"      # white board
FRONT = "#7f9a86"        # sage painted fronts
OAK = "#c08a55"          # the oak worktop
STEEL = "#c7ccd2"
HANDLE = "#26282b"       # black bar handles
MATERIAL.update({CARCASS: "MDF", FRONT: "MDF", OAK: "Oak",
                 STEEL: "Steel, Stainless 304",
                 HANDLE: "Steel, Stainless 304"})
BLACK = "#1d1f22"


ROLES = ("front rail", "back rail", "left side", "right side", "bottom",
         "top", "back", "shelf", "door handle", "handle", "door", "drawer")



def _role(name):
    """What a panel is, for the part it shares with its like: "Base 2
    left side" is a Side, "Wall 3 door 1" a Door."""
    low = name.lower()
    for role in ROLES:
        if low.endswith(role) or (" %s " % role) in (low + " "):
            return {"left side": "Side", "right side": "Side",
                    "front rail": "Rail", "back rail": "Rail",
                    "door handle": "Handle", "drawer": "Drawer front"
                    }.get(role, role.capitalize())
    return name


def _mm(v):
    return ("%.1f" % v).rstrip("0").rstrip(".")


def _box(name, size, at, colour, cuts=()):
    """A part: a box, any boxes cut out of it, its colour.  Drawn at its
    own corner and placed at ``at``, so panels the same size and colour
    share one part file and the parts list counts them."""
    size = [round(v, 3) for v in size]
    part = name if cuts else "%s %sx%sx%s" % (
        _role(name), _mm(size[0]), _mm(size[1]), _mm(size[2]))
    steps = [{"op": "primitive", "kind": "box", "name": part,
              "body_name": part, "a": size[0], "b": size[1], "c": size[2],
              "origin": [0, 0, 0]}]
    for n, (csize, cat) in enumerate(cuts):
        steps.append({"op": "primitive", "kind": "box",
                      "name": "%s cut %d" % (name, n + 1),
                      "a": round(csize[0], 3), "b": round(csize[1], 3),
                      "c": round(csize[2], 3),
                      "origin": [round(cat[i] - at[i], 3) for i in range(3)],
                      "operation": "cut"})
    steps.append({"op": "properties", "appearance": colour,
                  **({"material": MATERIAL[colour]} if colour in MATERIAL
                     else {})})
    return {"name": name, "part": part, "steps": steps,
            "position": [round(c, 3) for c in at]}


def _units(text):
    """ "600d, 600, 800s" : widths, and d for drawers, s for the sink."""
    out = []
    for item in str(text).replace(";", ",").split(","):
        item = item.strip().lower()
        if not item:
            continue
        kind = item[-1] if item[-1] in "ds" else ""
        width = float(item.rstrip("ds"))
        if width < 150:
            raise ValueError("a unit is at least 150 wide, not %g" % width)
        out.append((width, kind))
    if not out:
        raise ValueError("units: their widths, such as 600d, 600, 800s")
    return out


def _carcass(prefix, x, z, w, h, d, t, bt, shelf=True, rails=False,
             floor_left=0.0, floor_right=0.0):
    """Sides, bottom, top and back; a sink unit has two rails for a top,
    so the bowl drops in between.  ``floor_left`` / ``floor_right``: an
    end side carried down that far, to the floor, over the plinth."""
    parts = [
        _box("%s left side" % prefix, (t, d, h + floor_left),
             (x, 0, z - floor_left), CARCASS),
        _box("%s right side" % prefix, (t, d, h + floor_right),
             (x + w - t, 0, z - floor_right), CARCASS),
        _box("%s bottom" % prefix, (w - 2 * t, d - bt, t), (x + t, 0, z),
             CARCASS),
    ]
    if rails:
        parts += [
            _box("%s front rail" % prefix, (w - 2 * t, 60, t),
                 (x + t, 0, z + h - t), CARCASS),
            _box("%s back rail" % prefix, (w - 2 * t, 60, t),
                 (x + t, d - bt - 60, z + h - t), CARCASS)]
    else:
        parts.append(_box("%s top" % prefix, (w - 2 * t, d - bt, t),
                          (x + t, 0, z + h - t), CARCASS))
    parts += [
        _box("%s back" % prefix, (w - 2 * t, bt, h), (x + t, d - bt, z),
             CARCASS),
    ]
    if shelf:
        parts.append(_box("%s shelf" % prefix, (w - 2 * t, d - bt - 20, t),
                          (x + t, 20, z + (h - t) / 2.0), CARCASS))
    return parts


def _doors(prefix, x, z, w, h, t, gap=3.0, handle_low=False):
    """One door, or two on a wide unit; a bar handle on each."""
    n = 1 if w <= 600 else 2
    dw = (w - gap * (n + 1)) / n
    parts = []
    for i in range(n):
        dx = x + gap + i * (dw + gap)
        name = "%s door%s" % (prefix, " %d" % (i + 1) if n > 1 else "")
        parts.append(_box(name, (dw, t, h - 2 * gap), (dx, -t, z + gap),
                          FRONT))
        # the handle by the meeting edge, or the right edge of a single
        hx = dx + (dw - 40 if (n == 1 or i == 0) else 28)
        hz = z + gap + (40 if handle_low else h - 2 * gap - 40 - 160)
        parts.append(_box(name + " handle", (12, 22, 160), (hx, -t - 22, hz),
                          HANDLE))
    return parts


def _drawers(prefix, x, z, w, h, t, gap=3.0):
    """Three drawer fronts, the top one shallow, a long bar on each."""
    heights = [h * 0.22, h * 0.36, h * 0.42]
    parts, top = [], z + h
    for i, dh in enumerate(heights):
        fz = top - dh
        name = "%s drawer %d" % (prefix, i + 1)
        parts.append(_box(name, (w - 2 * gap, t, dh - gap),
                          (x + gap, -t, fz + gap / 2.0), FRONT))
        bar = min(w - 120, 400)
        parts.append(_box(name + " handle", (bar, 22, 12),
                          (x + (w - bar) / 2.0, -t - 22, fz + dh - 50),
                          HANDLE))
        top = fz
    return parts


def kitchen(v):
    units = _units(v["units"])
    t, bt = v["board"], 6.0
    plinth, h, d = v["plinth"], v["height"], v["depth"]
    top_t, door_t = 38.0, 18.0
    length = sum(w for w, _k in units)
    parts = []
    x = 0.0
    sink_at = hob_at = None
    for n, (w, kind) in enumerate(units, 1):
        prefix = "Base %d" % n
        parts += _carcass(prefix, x, plinth, w, h, d, t, bt,
                          shelf=kind == "",
                          rails=kind == "s",
                          floor_left=plinth if n == 1 else 0.0,
                          floor_right=plinth if n == len(units) else 0.0)
        if kind == "d":
            parts += _drawers(prefix, x, plinth, w, h, door_t)
            if hob_at is None:
                hob_at = x + w / 2.0
        else:
            parts += _doors(prefix, x, plinth, w, h, door_t)
        if kind == "s" and sink_at is None:
            sink_at = (x, w)
        x += w
    worktop_z = plinth + h
    front = -door_t - 22.0                  # over the doors, by 22
    cuts = []
    if sink_at is not None:
        sx, sw = sink_at
        bowl = (min(sw - 160, 700), 400)
        sink_x = sx + (sw - bowl[0]) / 2.0
        cuts.append(((bowl[0], bowl[1], top_t + 2),
                     (sink_x, 70, worktop_z - 1)))
    if v["hob"] and hob_at is not None:
        cuts.append(((560, 490, top_t + 2),
                      (hob_at - 280, 40, worktop_z - 1)))
    parts.append(_box("Worktop", (length, d - front + 20, top_t),
                      (0, front, worktop_z), OAK, cuts))
    if sink_at is not None:
        # a steel bowl let into the cut, its rim on the worktop, and a tap
        rim = (bowl[0] + 40, bowl[1] + 40, 2)
        parts.append({"name": "Sink", "steps": [
            {"op": "primitive", "kind": "box", "name": "Sink",
             "body_name": "Sink", "a": rim[0], "b": rim[1], "c": 2,
             "origin": [sink_x - 20, 50, worktop_z + top_t]},
            {"op": "primitive", "kind": "box", "name": "Bowl",
             "a": bowl[0], "b": bowl[1], "c": 180,
             "origin": [sink_x, 70, worktop_z + top_t - 178]},
            {"op": "primitive", "kind": "box", "name": "Hollow",
             "a": bowl[0] - 2, "b": bowl[1] - 2, "c": 180,
             "origin": [sink_x + 1, 71, worktop_z + top_t - 177],
             "operation": "cut"},
            {"op": "properties", "appearance": STEEL,
                     "material": "Steel, Stainless 304"}]})
        tap_x = sink_x + bowl[0] / 2.0
        parts.append({"name": "Tap", "steps": [
            {"op": "primitive", "kind": "cylinder", "name": "Tap",
             "body_name": "Tap", "a": 16, "b": 300,
             "origin": [tap_x, 520, worktop_z + top_t]},
            {"op": "primitive", "kind": "box", "name": "Spout",
             "a": 24, "b": 220, "c": 24,
             "origin": [tap_x - 12, 300, worktop_z + top_t + 276]},
            {"op": "properties", "appearance": STEEL,
                     "material": "Steel, Stainless 304"}]})
    if v["hob"] and hob_at is not None:
        hob = {"name": "Hob", "steps": [
            {"op": "primitive", "kind": "box", "name": "Hob",
             "body_name": "Hob", "a": 590, "b": 520, "c": 6,
             "origin": [hob_at - 295, 25, worktop_z + top_t]}]}
        for cx, cy, r in ((-140, 140, 95), (140, 140, 75), (-140, 370, 75),
                          (140, 370, 95)):
            hob["steps"].append({
                "op": "primitive", "kind": "cylinder",
                "name": "Ring %d" % len(hob["steps"]), "a": r, "b": 1,
                "origin": [hob_at + cx, 25 + cy, worktop_z + top_t + 6]})
        hob["steps"].append({"op": "properties", "appearance": BLACK})
        parts.append(hob)
    # the plinth under the doors, set back
    parts.append(_box("Plinth", (length - 2 * t, 16, plinth - 2),
                      (t, 50, 1), FRONT))
    if v["wall_units"]:
        wz = worktop_z + top_t + 520
        wh, wd = 720.0, 320.0
        x = 0.0
        for n, (w, kind) in enumerate(units, 1):
            prefix = "Wall %d" % n
            if kind == "d" and v["hob"]:
                # an extractor over the hob instead of a cupboard
                parts.append({"name": "Hood", "steps": [
                    {"op": "primitive", "kind": "box", "name": "Canopy",
                     "body_name": "Hood", "a": w - 6, "b": wd + 180,
                     "c": 90, "origin": [x + 3, -180, wz]},
                    {"op": "primitive", "kind": "box", "name": "Chimney",
                     "a": 260, "b": 220, "c": wh - 90,
                     "origin": [x + w / 2.0 - 130, wd - 220, wz + 90]},
                    {"op": "properties", "appearance": STEEL,
                     "material": "Steel, Stainless 304"}]})
                x += w
                continue
            parts += _carcass(prefix, x, wz, w, wh, wd, t, bt)
            parts += _doors(prefix, x, wz, w, wh, door_t, handle_low=True)
            x += w
    return {"name": "Kitchen %g" % length, "parts": parts}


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
    api.add_builder(Builder(
        id="kitchen",
        title="Kitchen",
        description="A run of kitchen units from their widths: carcasses, "
                    "doors and drawers with handles, a worktop with the "
                    "sink and hob cut out, wall units, a plinth; an "
                    "assembly, every panel a part.",
        icon="cabinet.svg",
        make=kitchen,
        fields=[
            Field("units", "Units", TEXT, "600d, 600, 800s, 600",
                  "Widths left to right; d: drawers (the hob goes over "
                  "the first), s: the sink"),
            Field("height", "Unit height", NUMBER, 720, low=300, high=1200),
            Field("depth", "Unit depth", NUMBER, 560, low=300, high=800),
            Field("plinth", "Plinth", NUMBER, 150, low=60, high=250),
            Field("board", "Board", NUMBER, 18, low=12, high=30),
            Field("wall_units", "Wall units", BOOL, True),
            Field("hob", "Hob", BOOL, True),
        ]))
