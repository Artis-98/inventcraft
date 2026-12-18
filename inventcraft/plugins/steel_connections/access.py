"""Parametric access assemblies. All distances in millimetres, Z up."""
from dataclasses import replace
import json
from math import ceil, hypot, isfinite

from inventcraft.plugin_api import Builder, Command, Field, BOOL, CHOICE, TEXT
from . import mm, rect, plate, require
from .nodes import Node, STEEL

RAIL = "#f4b527"
DECK = "#889cab"
BASE = "#364d60"
NOTE = ("Layout geometry only. Review openings, clearances, loads, guarding, "
        "welds and fixings before fabrication. Run assembly_check on the result.")


class Layout(Node):
    def __init__(self, key, values):
        super().__init__(dict(values, style=key))
        self.info = {}

    def block(self, name, x, y, z, w, d, h, color=STEEL):
        self.item(name, plate(rect(w, d), h), (x+w/2, y+d/2, z), paint=color)

    def shs(self, label, width, wall, length, at, turn=(0, 0, 0)):
        self.item(label, [dict(op="frame_member", kind="square_tube",
                               dims=dict(b=width, t=wall, ro=wall*1.5),
                               length=length)], at, turn, STEEL)

    def done(self):
        made = super().done()
        key = made["settings"].pop("style")
        made.update(note=NOTE, layout=self.info,
                    recipe=dict(builder="steel_connections."+key, values=made["settings"]))
        return made


def rails(model, points, height, pitch, toe=False):
    """Split runs before generating geometry. A vertex owns exactly one post."""
    require(2 <= len(points) <= 64, "Use 2 to 64 path points.")
    posts = set()
    bays = 0
    previous = None
    for a, b in zip(points, points[1:]):
        x, y, z = a
        dx, dy, dz = (u-v for u, v in zip(b, a))
        length = hypot(dx, dy)
        require((dx == 0 or dy == 0) and length >= 100,
                "Use X or Y runs of at least 100 mm. Z may change on each run.")
        require(abs(dz) <= length*1.5, "Use a shallower railing slope.")
        require(previous is None or dx*previous[0]+dy*previous[1] >= 0,
                "Path cannot reverse along the previous run.")
        previous = dx, dy
        n = ceil(length/pitch)
        bays += n
        require(bays <= 100, "Split paths longer than 100 bays.")
        for i in range(n):
            start = tuple(v+(u-v)*i/n for v, u in zip(a, b))
            stop = tuple(v+(u-v)*(i+1)/n for v, u in zip(a, b))
            require(start not in posts, "Path repeats a vertex.")
            posts.add(start)
            # Use positive station along the run, including reversed runs.
            axis = 0 if dx else 1
            if start[axis] > stop[axis]:
                start, stop = stop, start
            span = length/n
            slope = (stop[2]-start[2])/span
            w = span-40
            x0, y0, z0 = start
            at = (x0+20, y0+20, z0+20*slope) if dx else (x0-20, y0+20, z0+20*slope)
            for name, level, depth, width in [
                    ("Handrail", height, 40, 40), ("Mid rail", height/2+20, 40, 40),
                    ("Toe board", 140, 140, 8)]:
                if name == "Toe board" and not toe:
                    continue
                pos = (at[0] if dx else x0-width/2, y0+width/2 if dx else at[1], at[2]+level)
                section = [(0, -depth), (w, slope*w-depth), (w, slope*w), (0, 0)]
                model.item(name, plate(section, width), pos, (90, 0, 0 if dx else 90), RAIL)
    require(points[-1] not in posts or points[-1] == points[0], "Path doubles back.")
    posts.add(points[-1])
    for x, y, z in sorted(posts):
        model.block("Guard post", x-20, y-20, z, 40, 40, height, RAIL)
    model.info.update(bays=bays, posts=len(posts))


def path_rail(v):
    model = Layout("path_rail", v)
    try:
        pts = [tuple(map(float, s.split(","))) for s in v["path"].split(";")]
    except ValueError:
        raise ValueError("Use x,y,z triples separated by semicolons.") from None
    require(all(len(p) == 3 and all(isfinite(x) and abs(x) <= 1e6 for x in p)
                for p in pts), "Give finite x,y,z points in mm.")
    rails(model, pts, v["guard"], v["pitch"], v["toe"])
    return model.done()


def floor(model, length, width, z, kind):
    if kind == "plate":
        n = ceil(length/600)
        for i in range(n):
            model.block("Deck panel", i*length/n, 0, z-10, length/n, width, 10, DECK)
    else:
        n = ceil((length-6)/40)
        require(n <= 240, "Split grating into shorter panels.")
        for i in range(n+1):
            model.block("Bearing bar", i*(length-6)/n, 0, z-30, 6, width, 25, DECK)
        m = ceil((width-10)/200)
        for i in range(m+1):
            model.block("Cross bar", 0, i*(width-10)/m, z-5, length, 10, 5, BASE)
    model.info["flooring"] = kind


def flooring(v):
    model = Layout("flooring", v)
    floor(model, v["length"], v["depth"], 30 if v["floor"] == "grating" else 10, v["floor"])
    return model.done()


def flight(model, v):
    h, width, going = v["height"], v["width"], v["going"]
    n = ceil(h/v["max_rise"])
    rise = h/n
    run = going*(n-1)
    model.info.update(risers=n, rise_mm=rise, run_mm=run, treads=n-1)
    slope = rise/going
    for y in (52, width-40):
        section = [(-run, 0), (-run, rise+25), (0, h+25), (0, h-rise-55),
                   (-(h-rise-55)/slope, 0)]
        model.item("Stringer", plate(section, 12), (0, y, 0), (90, 0, 0), STEEL)
    for i in range(n-1):
        x, z = -run+i*going, (i+1)*rise
        model.block("Tread", x, 52, z-10, going, width-104, 10, DECK)
        model.block("Nosing", x, 52, z-55, 10, width-104, 45, RAIL)
    for y in (20, width-20):
        rails(model, [(-run+20, y, rise+20*slope), (-20, y, h-20*slope)],
              v["guard"], v["pitch"])
    model.info["posts"] *= 2
    model.info["bays"] *= 2


def stairs(v):
    model = Layout("stairs", v)
    flight(model, v)
    return model.done()


def platform(v):
    model = Layout("platform", v)
    l, d, h = v["length"], v["depth"], v["height"]
    underside = h-(30 if v["floor"] == "grating" else 10)
    bottom = underside-190
    for x in (100, l-100):
        for y in (100, d-100):
            holes = [(u, w, 22) for u in (-92, 92) for w in (-92, 92)]
            model.item("Base plate", plate(rect(250, 250), 16, holes), (x, y, 0), paint=BASE)
            model.shs("Column", 140, 6, bottom-26, (x, y, 16))
            model.block("Bearing plate", x-90, y-90, bottom-10, 180, 180, 10, BASE)
    for y in (100, d-100):
        model.shs("Girder", 190, 8, l, (0, y, underside-95), (0, 90, 0))
        for x, sign in ((170, 1), (l-170, -1)):
            knee = [(0, -400), (400, 0), (310, 0), (0, -310)]
            model.item("Knee brace", plate(knee, 16), (x, y+sign*8, bottom),
                       (90, 0, 0 if sign == 1 else 180), STEEL)
    n = ceil((l-200)/600)
    for i in range(n+1):
        model.shs("Joist", 140, 6, d-390, (100+i*(l-200)/n, 195, underside-70), (-90, 0, 0))
    floor(model, l, d, h, v["floor"])
    start = (20, 20, h)
    end = start
    if v["stair"]:
        require(v["width"] <= d-100, "Leave at least 100 mm beside the stair opening.")
        flight(model, v)
        model.info["stair_posts"] = model.info["posts"]
        end = (20, v["width"]-20, h)
    rails(model, [start, (l-20, 20, h), (l-20, d-20, h), (20, d-20, h), end],
          v["guard"], v["pitch"], True)
    return model.done()


def setup(api):
    from .review import review
    api.add_command(Command("review", "Review saved layout", review, tab="Structural Steel",
                            panel="Review", description="Find overlaps, isolated parts and frame joints."))
    library = {}
    guard = [mm("guard", "Guard height", 1100, 500), mm("pitch", "Maximum post spacing", 1250, 150)]
    deck = [mm("length", "Deck length", 2400, 1300), mm("depth", "Deck depth", 1800, 700),
            Field("floor", "Flooring", CHOICE, "plate", choices=["plate", "grating"])]
    stair = [Field("height", "Landing height", default=1800, low=600, high=6000),
             mm("width", "Stair width overall", 1120, 400),
             Field("max_rise", "Maximum rise", default=180, low=100, high=250),
             Field("going", "Going", default=280, low=180, high=600)]

    def add(key, title, make, fields):
        builder = Builder(id=key, title=title, make=make, fields=fields,
                          tab="Structural Steel", panel="Access", description=NOTE)
        api.add_builder(builder)
        library["steel_connections."+key] = builder

    add("stairs", "Stairs", stairs, stair+guard)
    add("path_rail", "Path railing", path_rail, [
        Field("path", "XYZ path (mm)", TEXT, "0,0,0;2400,0,0;2400,1800,900",
              tip="X or Y runs. Separate x,y,z triples with semicolons."),
        Field("toe", "Toe board", BOOL, False), *guard])
    add("flooring", "Flooring", flooring, deck)
    add("platform", "Platform", platform, [*deck, Field("stair", "Include stairs", BOOL, True),
                                           *stair, *guard])

    def revise(ctx):
        if not ctx.interactive:
            ctx.say("Read InventCraftRecipe with properties, then plan and run with updated values.")
            return
        doc = ctx.window.assembly
        require(doc and "InventCraftRecipe" in doc.properties, "Open a generated access assembly.")
        recipe = json.loads(doc.properties["InventCraftRecipe"])
        builder = library.get(recipe["builder"])
        require(builder, "Choose a Structural Steel access assembly.")
        saved = builder.values(recipe["values"])
        fields = [replace(f, default=saved[f.key]) for f in builder.fields]
        values = ctx.ask("Regenerate "+builder.title+" as a new assembly", fields)
        if values is not None:
            ctx.run_builder(recipe["builder"], values)

    api.add_command(Command("revise", "Revise layout", revise, tab="Structural Steel",
                            panel="Access", description="Edit the saved inputs and build a new copy."))
