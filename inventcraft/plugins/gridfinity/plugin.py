"""Gridfinity bins and baseplates.

The grid is Zack Freedman's open (MIT) Gridfinity: 42 mm squares, 7 mm steps
in height, a foot under every square that drops into the baseplate's pocket,
and a lip round the top that takes the feet of the next bin up.
"""
from inventcraft.plugin_api import (BOOL, INTEGER, NUMBER, Builder, Field)

PITCH = 42.0
UNIT = 7.0                  # one step in height
GAP = 0.5                   # a bin is this much smaller than its squares
RADIUS = 3.75               # a bin's outer corner; the grid's own is 4
# the foot, from the bottom up: lean out, straight, lean out (rise in mm)
FOOT = (0.8, 1.8, 2.15)
# the pocket it sits in, and the lip on top of a bin: the same but shallower
POCKET = (0.7, 1.8, 1.9)
MAGNET_AT = 13.0            # from a square's middle, both ways
COLOUR = "#8a94a0"


def rounded(centre, size, r):
    return {"rounded_rect": {"center": list(centre), "size": list(size),
                             "r": round(r, 4)}}


def layer(tag, name, z, height, shapes, cut=False, taper=0, up=True):
    """One flat slice of the part: outlines at a height, extruded."""
    out = {"op": "extrude", "name": name, "sketch": "$" + tag,
           "profiles": "all", "distance": round(height, 4),
           "operation": "cut" if cut else "join"}
    if taper:
        out["taper"] = taper
    if not up:
        out["reversed"] = True
    return [{"op": "sketch", "id": tag, "name": name + " outline",
             "plane": {"origin": [0, 0, round(z, 4)], "normal": [0, 0, 1],
                       "x": [1, 0, 0]}, "entities": shapes}, out]


def squares(nx, ny):
    return [((i + 0.5) * PITCH, (j + 0.5) * PITCH)
            for i in range(nx) for j in range(ny)]


def stepped(tag, name, z, rises, at, top, corner, cut):
    """Outlines that lean out, go straight up and lean out again, ending
    ``top`` in size with ``corner`` radii: a foot, a pocket or a lip."""
    low, straight, high = rises
    steps = []
    for k, (rise, inset, lean) in enumerate((
            (low, low + high, 45), (straight, high, 0), (high, high, 45))):
        steps += layer("%s%d" % (tag, k), "%s %d" % (name, k + 1), z, rise,
                       [rounded(c, (top[0] - 2 * inset, top[1] - 2 * inset),
                                corner - inset) for c in at], cut, lean)
        z += rise
    return steps


def magnets(tag, z, nx, ny, across, deep, up):
    return layer(tag, "Magnet holes", z, deep, [
        {"circle": {"center": [x + a * MAGNET_AT, y + b * MAGNET_AT],
                    "d": across}}
        for x, y in squares(nx, ny) for a in (-1, 1) for b in (-1, 1)],
        cut=True, up=up)


def make_bin(v):
    nx, ny, high = v["length"], v["width"], v["height"] * UNIT
    cols, rows, wall = v["columns"], v["rows"], v["wall"]
    size = (nx * PITCH - GAP, ny * PITCH - GAP)
    middle = (nx * PITCH / 2, ny * PITCH / 2)
    foot = sum(FOOT)
    floor = foot + v["floor"]
    if v["magnets"] and floor - v["magnet_depth"] < 0.6:
        raise ValueError("Magnet holes this deep leave no floor; make the "
                         "floor thicker.")
    lip = v["lip"]
    ledge = POCKET[0] + POCKET[2]       # how far in the lip reaches
    # under the lip the walls lean in to carry it
    top = high - (ledge - wall if lip else 0)
    if top - floor < 3:
        raise ValueError("Too low for a bin; make it at least 3 high.")
    inner = (size[0] - 2 * wall, size[1] - 2 * wall)
    room = ((inner[0] - (cols - 1) * wall) / cols,
            (inner[1] - (rows - 1) * wall) / rows)
    r = max(0.5, RADIUS - wall)
    if min(room) < 2 * r + 1:
        raise ValueError("Too many compartments: each would be only "
                         "%.1f mm wide." % min(room))

    steps = stepped("foot", "Foot", 0, FOOT, squares(nx, ny),
                    (PITCH - GAP, PITCH - GAP), RADIUS, False)
    steps += layer("body", "Body", foot,
                   high + (sum(POCKET) if lip else 0) - foot,
                   [rounded(middle, size, RADIUS)])
    cells = [(GAP / 2 + wall + room[0] / 2 + i * (room[0] + wall),
              GAP / 2 + wall + room[1] / 2 + j * (room[1] + wall))
             for i in range(cols) for j in range(rows)]
    steps += layer("inside", "Compartments", floor, top - floor,
                   [rounded(c, room, r) for c in cells], cut=True)
    if lip:
        steps += layer("under", "Under the lip", top, high - top,
                       [rounded(middle, inner, r)], cut=True, taper=-45)
        steps += stepped("lip", "Stacking lip", high, POCKET, [middle], size,
                         RADIUS, True)

    # the shelf and the scoop run along each row, across its compartments
    def along(tag, name, points, arc=None):
        shape = [{"polyline": points, "closed": arc is None}]
        if arc:
            shape.append(arc)
        return [
            {"op": "sketch", "id": tag, "name": name + " profile",
             "plane": {"origin": [GAP / 2 + wall / 2, 0, 0],
                       "normal": [1, 0, 0], "x": [0, 1, 0]},
             "entities": shape},
            {"op": "extrude", "name": name, "sketch": "$" + tag,
             "distance": round(size[0] - wall, 4), "operation": "join"}]
    for j in range(rows):
        front = GAP / 2 + wall + j * (room[1] + wall)
        back = front + room[1]
        if v["label"]:
            deep = min(v["label_depth"], room[1] * 0.6)
            thick = 1.0
            if top - floor < deep + thick + 2:
                raise ValueError("Too low for the label shelf; make the bin "
                                 "higher or the shelf narrower.")
            steps += along("label%d" % j, "Label shelf", [
                [back + wall / 2, top], [back - deep, top],
                [back - deep, top - thick],
                [back + wall / 2, top - thick - deep - wall / 2]])
        if v["scoop"]:
            curve = min(v["scoop_radius"], room[1] * 0.5, top - floor - 1)
            steps += along("scoop%d" % j, "Scoop", [
                [front, floor + curve], [front - wall / 2, floor + curve],
                [front - wall / 2, floor - 0.2],
                [front + curve, floor - 0.2], [front + curve, floor]],
                {"arc": {"center": [front + curve, floor + curve],
                         "r": curve, "start": 180, "end": 270}})
    if v["label"] or v["scoop"]:
        # their ends run into the walls, and at the round corners through
        steps += layer("trim", "Trim the corners", foot, high - foot, [
            {"rect": {"center": list(middle),
                      "size": [size[0] + 4, size[1] + 4]}},
            rounded(middle, size, RADIUS)], cut=True)
        steps[-1]["profiles"] = "outer"
    if v["magnets"]:
        steps += magnets("magnets", 0, nx, ny, v["magnet_diameter"],
                         v["magnet_depth"], True)
    steps.append({"op": "properties", "appearance": COLOUR})
    return steps


def make_plate(v):
    nx, ny = v["length"], v["width"]
    margin = [0.0, 0.0]
    for k, (key, had) in enumerate((("drawer_length", nx),
                                    ("drawer_width", ny))):
        if v[key] > 0:
            n = int(v[key] // PITCH)
            if n < 1:
                raise ValueError("A drawer needs at least 42 mm each way.")
            margin[k] = v[key] - n * PITCH
            nx, ny = (n, ny) if k == 0 else (nx, n)
    if nx * ny > 144:
        raise ValueError("That is %d squares; make it in pieces of up to "
                         "144." % (nx * ny))
    below = v["magnet_depth"] + 0.8 if v["magnets"] else 0.0
    size = (nx * PITCH + margin[0], ny * PITCH + margin[1])
    middle = (nx * PITCH / 2, ny * PITCH / 2)
    steps = layer("plate", "Plate", 0, below + sum(POCKET),
                  [rounded(middle, size, 4.0)])
    # the pocket stops short of the full 42 mm, so the ridges between the
    # squares have a flat top a printer can lay
    steps += stepped("pocket", "Pocket", below, POCKET, squares(nx, ny),
                     (PITCH - GAP, PITCH - GAP), RADIUS, True)
    if v["magnets"]:
        steps += magnets("magnets", below, nx, ny, v["magnet_diameter"],
                         v["magnet_depth"], False)
    steps.append({"op": "properties", "appearance": COLOUR})
    return steps


def magnet_fields():
    return [
        Field("magnets", "Magnet holes", BOOL, False,
              tip="Four holes under every square"),
        Field("magnet_diameter", "Magnet hole diameter", NUMBER, 6.5,
              low=2, high=9, tip="6.5 for the usual 6 mm magnets"),
        Field("magnet_depth", "Magnet hole depth", NUMBER, 2.4,
              low=0.5, high=5),
    ]


def setup(api):
    api.add_builder(Builder(
        id="bin", title="Gridfinity Bin", make=make_bin,
        description="A storage bin that drops into a Gridfinity baseplate, "
                    "with compartments, a scoop and a label shelf.",
        fields=[
            Field("length", "Length in squares", INTEGER, 2, low=1, high=8),
            Field("width", "Width in squares", INTEGER, 1, low=1, high=8),
            Field("height", "Height in steps of 7 mm", INTEGER, 6, low=2,
                  high=30),
            Field("columns", "Compartments along", INTEGER, 1, low=1,
                  high=16),
            Field("rows", "Compartments across", INTEGER, 1, low=1, high=16),
            Field("lip", "Stacking lip", BOOL, True,
                  tip="Another bin can stand on top"),
            Field("scoop", "Scoop", BOOL, True,
                  tip="A curve at the front, to slide small parts out"),
            Field("scoop_radius", "Scoop radius", NUMBER, 12, low=2,
                  high=60),
            Field("label", "Label shelf", BOOL, True,
                  tip="A flat ledge at the back for a label"),
            Field("label_depth", "Label shelf depth", NUMBER, 12, low=5,
                  high=30),
            Field("wall", "Wall thickness", NUMBER, 1.2, low=0.8, high=2.5),
            Field("floor", "Floor thickness", NUMBER, 1.2, low=0.6, high=10),
            *magnet_fields()],
    ))
    api.add_builder(Builder(
        id="baseplate", title="Gridfinity Baseplate", make=make_plate,
        description="The plate bins drop into, by squares or to fill a "
                    "drawer.",
        fields=[
            Field("length", "Length in squares", INTEGER, 4, low=1, high=12),
            Field("width", "Width in squares", INTEGER, 3, low=1, high=12),
            Field("drawer_length", "Drawer length", NUMBER, 0, low=0,
                  high=1000, tip="Above 0: as many squares as fit, and a "
                                 "border to fill the rest"),
            Field("drawer_width", "Drawer width", NUMBER, 0, low=0,
                  high=1000),
            *magnet_fields()],
    ))
