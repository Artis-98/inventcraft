"""Editable steel connection details. Dimensions are illustrative, in mm."""
from math import cos, sin, pi, isfinite, hypot, sqrt, radians

from inventcraft.plugin_api import Builder, Field, CHOICE, INTEGER, BOOL


def rect(w, d):
    return [(-w/2, -d/2), (w/2, -d/2), (w/2, d/2), (-w/2, d/2)]


def plate(profile, thickness, holes=()):
    """The first loop is the outline, inner loops are through holes."""
    def loop(shape):
        if isinstance(shape, (int, float)):
            return [{"circle": {"center": [0, 0], "r": shape/2}}]
        return [{"line": [list(a), list(b)]}
                for a, b in zip(shape, shape[1:] + shape[:1])]
    entities = loop(profile)
    for hole in holes:
        if isinstance(hole, tuple):
            x, y, dia = hole
            entities.append({"circle": {"center": [x, y], "r": dia/2}})
        else:
            entities.extend(loop(hole))
    return [{"op": "sketch", "id": "outline", "name": "Profile", "plane": "XY",
             "entities": entities},
            {"op": "extrude", "name": "Thickness", "sketch": "$outline",
             "profiles": "outer", "distance": thickness},
            {"op": "properties", "material": "Steel, Mild"}]


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Detail:
    def __init__(self, values):
        self.parts = []
        self.values = values
        self.patterns = []
        self.counts = {}
        for key, value in values.items():
            if isinstance(value, (float, int)):
                require(isfinite(value), key + " must be finite")

    def add(self, label, profile, t, at=(0, 0, 0), holes=(), turn=(0, 0, 0)):
        steps = plate(profile, t, holes)
        self.counts[label] = self.counts.get(label, 0) + 1
        self.parts.append({"name": "%s %d" % (label, self.counts[label]),
                           "part": label, "steps": steps,
                           "transform": {"position": list(at), "euler": list(turn)}})

    def done(self):
        return {"name": self.values["style"].replace("_", " ").title(),
                "require_empty_folder": True,
                "parts": self.parts, "schedule": self.counts,
                "patterns": self.patterns, "settings": dict(self.values),
                "note": "Geometric detail only. Check loads, welds, fasteners, "
                        "clearances and the supporting members separately."}


def grid(v, w, d):
    r, edge = v["hole"]/2, v["edge"]
    nx, ny = v["columns"], v["rows"]
    require(edge > r, "Hole crosses the plate edge. Increase edge.")
    def positions(length, n):
        if n == 1:
            require(length > 2*r, "Hole does not fit the plate.")
            return [0.]
        pitch = (length - 2*edge)/(n-1)
        require(pitch > 2*r, "Holes overlap. Increase size or reduce count or edge.")
        return [(i - (n-1)/2)*pitch for i in range(n)]
    return [(x, y, 2*r) for x in positions(w, nx) for y in positions(d, ny)]


def foot(v):
    a = Detail(v)
    style, w, d, t = v["style"], v["width"], v["depth"], v["thickness"]
    circular = style in ("round_base", "round_cap")
    if circular:
        d = w
    outline = w if circular else rect(w, d)
    holes = []
    if style == "round_base":
        radius = w/2 - v["edge"]
        n = v["count"]
        require(v["edge"] > v["hole"]/2 and
                2*radius*sin(pi/n) > v["hole"], "Check bolt circle and hole spacing.")
        for i in range(n):
            angle = radians(v["clock"]) + 2*pi*i/n
            holes.append((radius*cos(angle), radius*sin(angle), v["hole"]))
    elif style not in ("cap", "round_cap"):
        holes = grid(v, w, d)
    if holes:
        a.patterns.append({"part": "Foot", "xy_diameter_mm": holes})
    a.add("Foot", outline, t, holes=holes)
    if style == "ribbed_base":
        b, h, rib = v["post"], v["height"], v["rib"]
        require(b < min(w, d) and rib <= b, "Post and ribs must fit the plate.")
        for x, y, dia in holes:
            require(abs(x) > rib/2 + dia/2 and abs(y) > rib/2 + dia/2
                    and hypot(max(0, abs(x)-b/2), max(0, abs(y)-b/2)) > dia/2,
                    "Hole intersects a rib or post footprint.")
        for i, size in enumerate((w, d, w, d)):
            c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][i]
            run = (size-b)/2
            at = (c*b/2-s*rib/2, s*b/2+c*rib/2, 0)
            a.add("Rib %g" % run, [(0, -h), (run, 0), (0, 0)], rib,
                  at, turn=(90, 0, 90*i))
    return a.done()


def splice(v):
    a = Detail(v)
    w, d, t, style = v["width"], v["depth"], v["thickness"], v["style"]
    holes = grid(v, w, d)
    a.patterns.append({"part": "Cover", "xy_diameter_mm": holes})
    gap = 0 if style == "face_pair" else v["gap"]
    if style == "web_covers":
        z = gap/2
    else:
        z = gap
    a.add("Cover", rect(w, d), t, (0, 0, z), holes)
    a.add("Cover", rect(w, d), t, (0, 0, z-gap-t), holes)
    if style == "packed_pair":
        a.add("Packer", rect(w, d), gap, holes=holes)
    if v["hardware"]:
        bolt = v["bolt"]
        require(bolt < v["hole"] < 1.5*bolt, "Check bolt and clearance hole diameters.")
        # Schematic bolt, separate unthreaded nut. No allowance for threads.
        radius = 1.5*bolt/sqrt(3)
        require(all(abs(x)+radius < w/2 and abs(y)+radius < d/2
                    for x, y, _ in holes), "Hex head extends past cover.")
        require(all(hypot(x-u, y-vv) > 2*radius
                    for i, (x, y, _) in enumerate(holes)
                    for u, vv, _ in holes[:i]), "Hex heads overlap.")
        hexagon = [(radius*cos(i*pi/3), radius*sin(i*pi/3)) for i in range(6)]
        grip = 2*t+gap
        for x, y, _ in holes:
            a.add("Bolt", bolt, grip+bolt, (x, y, z-t-gap-bolt))
            head = plate(hexagon, .65*bolt)
            head[0].update(id="head", name="Hexagon",
                           plane={"origin": [0, 0, grip+bolt],
                                  "normal": [0, 0, 1], "x": [1, 0, 0]})
            head[1].update(name="Head", sketch="$head", operation="join")
            a.parts[-1]["steps"][2:2] = head[:2]
            a.add("Nut", hexagon, .8*bolt, (x, y, z-t-gap-.8*bolt), [bolt])
    return a.done()


def cleat(v):
    a = Detail(v)
    style, w, h, t = v["style"], v["width"], v["height"], v["thickness"]
    reach = v["reach"]
    if style == "haunch":
        a.add("Backing", rect(w, h), t)
        a.add("Seat", rect(w, reach), t, (0, -h/2, t+reach/2), turn=(-90, 0, 0))
        require(h > t and w > 2*t, "Haunch needs more height and width.")
        for x in (-w/2, w/2-t):
            a.add("Haunch", [(0, 0), (reach, 0), (0, h-t)], t,
                  (x+t, -h/2+t, t), turn=(0, -90, 0))
    elif style in ("angle", "double_angle"):
        holes = grid(v, reach, h)
        a.patterns.append({"part": "Leg", "xy_diameter_mm": holes})
        for side in ([1, -1] if style == "double_angle" else [1]):
            x = side*v["gap"]/2 if style == "double_angle" else 0
            a.add("Leg", rect(reach, h), t, (x, 0, t+reach/2), holes,
                  (0, 90*side, 0))
            a.add("Heel", rect(reach, h), t, (x+side*reach/2, 0, 0), holes)
            require(all(abs(u)+dia/2 < reach/2-t for u, _, dia in holes),
                    "Holes run into angle heel.")
    else:
        holes = grid(v, reach, h)
        a.patterns.append({"part": "Fin", "xy_diameter_mm": holes})
        a.add("Backing", rect(w, h), t)
        gap = v["gap"] if style == "double_fin" else 0
        require(w >= 2*t+gap, "Fins exceed backing width.")
        for x in ([-gap/2-t, gap/2] if gap else [-t/2]):
            a.add("Fin", rect(reach, h), t, (x, 0, t+reach/2), holes,
                  (0, 90, 0))
    return a.done()


def railing(v):
    a = Detail(v)
    w, d, t = v["width"], v["depth"], v["thickness"]
    style, b, wall = v["style"], v["post"], v["wall"]
    clear, h = v["clearance"], v["height"]
    inside = b + 2*clear
    outside = inside + 2*wall
    require(outside < min(w, d), "Socket exceeds mounting plate.")
    holes = grid(v, w, d)
    a.patterns.append({"part": "Mount", "xy_diameter_mm": holes})
    for x, y, dia in holes:
        require(hypot(max(0, abs(x)-outside/2), max(0, abs(y)-outside/2)) > dia/2,
                "Mounting hole intersects socket envelope.")
    a.add("Mount", rect(w, d), t, holes=holes)
    if style == "u_shoe":
        for x in (-inside/2-wall, inside/2):
            a.add("Cheek", rect(h, outside), wall, (x, 0, -h/2),
                  [(0, 0, v["pin"])], (0, 90, 0))
        require(v["pin"] < min(h, outside), "Cross pin hole exceeds cheek.")
    else:
        round_tube = style in ("round_socket", "wall_return")
        profile = outside if round_tube else rect(outside, outside)
        void = inside if round_tube else rect(inside, inside)
        a.add("Tube", profile, h, (0, 0, -h), [void])
        if style == "wall_return":
            a.add("Pad", rect(w, d), t, (0, 0, -h-t), holes)
    return a.done()


def brace(v):
    """Orthogonal bolt rows on a right triangle, or mirrored diagonal rows."""
    a = Detail(v)
    style, r = v["style"], v["hole"]/2
    leg, edge, pitch = v["leg"], v["edge"], v["pitch"]
    require(edge > r and pitch > 2*r, "Check edge distance and hole pitch.")
    points = []
    if style.endswith("corner"):
        polygon = [(0, 0), (leg, 0), (0, leg)]
        points.append((edge, edge))
        for i in range(1, v["count"]):
            points.extend([(edge, edge+i*pitch), (edge+i*pitch, edge)])
    else:
        polygon = [(-leg, 0), (leg, 0), (leg, leg/2), (0, leg), (-leg, leg/2)]
        for i in range(v["count"]):
            advance = i*pitch/sqrt(2)
            for sign in (-1, 1):
                points.append((sign*(leg-edge-advance), edge+advance))
        require(points[-1][0] > r, "Diagonal rows meet. Reduce count or pitch.")
    for x, y in points:
        for (u, v0), (p, q) in zip(polygon, polygon[1:]+polygon[:1]):
            distance = ((p-u)*(y-v0)-(q-v0)*(x-u))/hypot(p-u, q-v0)
            require(distance > r, "Holes exceed gusset. Increase leg or reduce pitch.")
    holes = [(x, y, 2*r) for x, y in points]
    a.patterns.append({"part": "Gusset", "xy_diameter_mm": holes})
    t = v["thickness"]
    for z in ([-v["gap"]/2-t, v["gap"]/2] if style.startswith("twin") else [0]):
        a.add("Gusset", polygon, t, (0, 0, z), holes)
    return a.done()


def mm(key, label, value, low=0.1):
    return Field(key, label, default=value, low=low, high=10000)


def count(key, label, value, limit=8):
    return Field(key, label, INTEGER, value, low=1, high=limit)


def setup(api):
    from inventcraft.plugin_api import Command
    from . import fit
    from . import access
    access.setup(api)
    builders = []

    def browse(ctx):
        if not ctx.interactive:
            ctx.say("Use plugins action plan to preview a detail, or frame_tool connection_plan.")
            return
        from .catalog import show
        return show(ctx.window, builders)

    api.add_command(Command("catalog", "Connections", browse, tab="Structural Steel",
                            panel="Browse", description="Choose a detail and pick frame members."))

    def register(key, title, make, styles, fields):
        builder = Builder(
            id=key, title=title, make=make, tab="Structural Steel",
            panel="Examples", frame_plan=fit.plan, frame_apply=fit.apply,
            description="Editable connection geometry. Example sizes only. "
                        "Use a new folder for each assembly.",
            fields=[Field("style", "Detail", CHOICE, styles[0], choices=[
                (s, s.replace("_", " ").title()) for s in styles]), *fields])
        api.add_builder(builder)
        builders.append(builder)

    t = mm("thickness", "Plate thickness", 10)
    w = mm("width", "Plate width / diameter", 200)
    d = mm("depth", "Plate depth", 160)
    h = mm("height", "Height", 100)
    gap = mm("gap", "Clear gap / packer", 12)
    post = mm("post", "Post width / diameter", 60)
    pattern = [mm("hole", "Hole diameter", 18), mm("edge", "Edge to centre", 30),
               count("columns", "Columns", 2), count("rows", "Rows", 2)]
    register("foot", "Bases and caps", foot,
             ["base", "ribbed_base", "round_base", "cap", "round_cap"],
             [w, d, t, *pattern, post, h, mm("rib", "Rib thickness", 8),
              Field("count", "Circle holes", INTEGER, 4, low=2, high=32),
              Field("clock", "Circle start angle", default=45, unit="deg",
                    low=-360, high=360)])
    register("splice", "Splice plates", splice,
             ["face_pair", "packed_pair", "web_covers"],
             [w, d, t, gap, *pattern, Field("hardware", "Show schematic bolts",
                                            BOOL, True),
              mm("bolt", "Shank diameter", 16)])
    register("cleat", "Fins and seats", cleat,
             ["fin", "double_fin", "angle", "double_angle", "haunch"],
             [w, h, t, mm("reach", "Projection", 120), gap, *pattern])
    register("railing", "Railing details", railing,
             ["square_socket", "round_socket", "u_shoe", "wall_return"],
             [w, d, t, h, post, mm("clearance", "Clearance per side", 1, 0),
              mm("wall", "Tube wall / cheek", 5),
              mm("pin", "Cross hole diameter", 14), *pattern])
    register("brace", "Brace gussets", brace,
             ["corner", "twin_corner", "chevron", "twin_chevron"],
             [mm("leg", "Leg / chevron half width", 240), t, gap,
              mm("hole", "Hole diameter", 18), mm("edge", "Edge to centre", 30),
              mm("pitch", "Line pitch", 60),
              Field("count", "Holes per line", INTEGER, 3, low=2, high=16)])
    from . import nodes
    register("node", "Beam to column", nodes.make,
             ["cross_braced", "three_way", "four_braces", "k_braces", "web_fin", "seat_angles",
              "haunched", "reinforced", "end_plate", "beam_splice"],
             [Field("column", "Column", CHOICE, "HEB 300",
                    choices=["HEB 300", "HEB 340", "HEB 400"]),
              Field("beam", "Beam", CHOICE, "IPE 240",
                    choices=["IPE 200", "IPE 240", "IPE 300", "IPE 330"]),
              Field("length", "Beam length", default=560, low=300, high=6000),
              Field("thickness", "Plate thickness", default=12, low=6, high=16),
              Field("bolt", "Bolt diameter", default=16, low=12, high=20),
              Field("clearance", "Diametral clearance", default=2, low=0.5, high=4),
              Field("gauge", "Column bolt gauge", default=124, low=100, high=150),
              Field("pitch", "Vertical pitch", default=60, low=40, high=85),
              Field("rise", "Haunched beam slope", default=9, unit="deg", low=0, high=20),
              Field("stiffeners", "Stiffen one-sided joint", BOOL, True)])
