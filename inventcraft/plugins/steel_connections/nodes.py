"""Bolted beam-to-column study assemblies, using the installed profile tables."""
from math import cos, sin, pi, radians, sqrt, tan

from inventcraft.plugin_api import frame_profile
from . import Detail, plate, rect, require

STEEL = "#739ac5"
PLATE = "#e88c32"
BOLT = "#f3bd33"


def member(size, length):
    family = "en-10365-" + size.split()[0].lower()
    dims = frame_profile(family, size)
    return dims, [{"op": "frame_member", "family": family, "size": size,
                   "length": length}]


def drill(steps, origin, normal, axis, points, depth, diameter):
    tag = "drill%d" % len(steps)
    steps.extend([
        {"op": "sketch", "id": tag, "name": "Hole pattern",
         "plane": {"origin": list(origin), "normal": list(normal), "x": list(axis)},
         "entities": [{"circle": {"center": list(p), "r": diameter/2}} for p in points]},
        {"op": "extrude", "name": "Through holes", "sketch": "$"+tag,
         "profiles": "outer", "operation": "cut", "distance": depth}])


class Node(Detail):
    def item(self, label, steps, pos, rotation=(0, 0, 0), paint=PLATE):
        if steps[-1]["op"] == "properties":
            steps = steps[:-1]
        steps = steps + [{"op": "properties", "material": "Steel, Mild",
                          "appearance": paint}]
        self.counts[label] = self.counts.get(label, 0)+1
        self.parts.append({"part": label, "name": "%s %d" % (label, self.counts[label]),
                           "steps": steps, "transform": {
                               "position": list(pos), "euler": list(rotation)}})

    def bolt(self, start, axis, turn, grip):
        """Start is the inner bearing face. Axis points towards the head."""
        b = self.values["bolt"]
        radius = 1.5*b/sqrt(3)
        polygon = [(radius*cos(i*pi/3), radius*sin(i*pi/3)) for i in range(6)]
        steps = plate(b, grip+b)[:-1]
        head = plate(polygon, .65*b)
        head[0].update(id="head", name="Hexagon",
                       plane={"origin": [0, 0, grip+b], "normal": [0, 0, 1],
                              "x": [1, 0, 0]})
        head[1].update(name="Bolt head", sketch="$head", operation="join")
        steps += head[:2]

        def at(delta):
            return [x-delta*u for x, u in zip(start, axis)]
        self.item("Bolt %g grip %g" % (b, grip), steps, at(b), turn, BOLT)
        self.item("Nut %g" % b, plate(polygon, .8*b, [b]), at(.8*b), turn, BOLT)

    def assemble(self):
        v = self.values
        style = v["style"]
        length, t, b = v["length"], v["thickness"], v["bolt"]
        hole = b + v["clearance"]
        symmetric = style in ("four_braces", "k_braces")
        c, column = member(v["column"], 1200 if symmetric else 840)
        beam, main = member(v["beam"], length)
        half, web, flange = beam["h"]/2, beam["tw"], beam["tf"]
        face = c["h"]/2
        gauge = v["gauge"]/2
        pitch = v["pitch"]
        require(gauge > c["tw"]/2+c["r"]+b and
                gauge+b < min(c["b"]/2, face-c["tf"]-c["r"]),
                "Bolt lines conflict with column roots or flange edges.")
        require(pitch > 2*b and pitch+b < half-flange-beam["r"],
                "Change pitch or bolt diameter to clear the beam flanges.")
        width = max(beam["b"]+12, 2*gauge+50)
        require(width < 2*(face-c["tf"]-c["r"]), "Reduce gauge or increase column.")
        seat = style == "seat_angles"
        fin = style in ("web_fin", "seat_angles")
        deep = style in ("haunched", "reinforced")
        slope = v["rise"] if style == "haunched" else 0
        alpha = radians(slope)
        if slope:
            # Local +Z runs along the beam. Extend the stock through the
            # mounting face, then saw it plumb in the member coordinate system.
            main[0].update(extend_a=half*tan(alpha)+1,
                           cuts=[[0, 0, 0, 0, sin(alpha), -cos(alpha)]])
            half /= cos(alpha)
        levels = [-pitch, 0, pitch]
        turn = (90-slope, 0, 0)

        def mount(label, normal, angle, reach, backing, low, high, rows):
            """Cut the same pattern through the plate and supporting section."""
            centre = (low+high)/2
            xdir = (-normal[1], normal[0], 0)
            pattern = [(x, z-centre) for x in (-gauge, gauge) for z in rows]
            rot = (90, 0, angle)

            def at(x, z, depth):
                return [normal[i]*depth+xdir[i]*x for i in (0, 1)] + [z]
            self.item(label, plate(rect(width, high-low), t,
                                    [(x, y, hole) for x, y in pattern]),
                      at(0, centre, reach), rot)
            drill(column, at(0, centre+600, reach+1), [-u for u in normal],
                  [-u for u in xdir], pattern, backing+2, hole)
            self.patterns.append({"part": label, "xy_diameter_mm":
                                  [(x, y, hole) for x, y in pattern]})
            for x, z in pattern:
                self.bolt(at(x, z+centre, reach-backing), normal, rot, t+backing)

        if style != "web_fin":
            bottom = -half-170 if deep else -half-8
            rows = levels + ([-half-75] if deep else [])
            top = half+8
            if seat:
                bottom, top = -half-65, half+65
                rows = [-half-38, half+38]
            mount("End plate", (0, -1, 0), 0, face, c["tf"], bottom, top, rows)

        base = face+(0 if style == "web_fin" else t)
        gap = 12 if fin else 0
        if fin:
            # The single shear tab touches the negative-X face of the beam web.
            run = 120
            height = 2*pitch+46
            require(height/2 < half-flange-beam["r"], "Fin runs into the root fillet.")
            self.item("Shear tab", plate(rect(run, height), t,
                      [(0, z, hole) for z in levels]), (-web/2, -base-run/2, 0),
                      (90, 0, -90))
            drill(main, (-web/2-1, 0, run/2-gap), (1, 0, 0), (0, 0, 1),
                  [(0, z) for z in levels], web+2, hole)
            for z in levels:
                self.bolt((web/2, -base-run/2, z), (-1, 0, 0), (0, -90, 0), t+web)
        if seat:
            for sign in (-1, 1):
                y = -base-75
                spacing = beam["b"]/2-20
                require(spacing-b > web/2+beam["r"], "Seat nuts hit the beam root.")
                self.item("Seat", plate(rect(beam["b"], 150), t,
                          [(x, 0, hole) for x in (-spacing, spacing)]),
                          (0, y, half if sign > 0 else -half-t))
                drill(main, (0, sign*(half+1), 75-gap), (0, -sign, 0),
                      (1, 0, 0), [(x, 0) for x in (-spacing, spacing)], flange+2, hole)
                for x in (-spacing, spacing):
                    self.bolt((x, y, sign*(half-flange)), (0, 0, sign),
                              (0, 0, 0) if sign > 0 else (180, 0, 0), flange+t)
        if deep:
            run = min(260, length*cos(alpha)-half*sin(alpha)-5) if style == "haunched" else length
            drop = 140
            # A web below the lower flange and a separate sloping or flat chord.
            tip = run*tan(alpha) if style == "haunched" else -drop
            points = [(0, -drop), (run, tip), (run, 0), (0, 0)]
            if style == "haunched":
                points.pop(2)
            self.item("Lower web", plate(points, t), (t/2, -base, -half),
                      (90, 0, -90))
            chord = [(0, -drop-t), (run, tip-t), (run, tip), (0, -drop)]
            self.item("Lower chord", plate(chord, beam["b"]),
                      (beam["b"]/2, -base, -half), (90, 0, -90))
        if style == "beam_splice":
            split = length*.43
            main[0]["length"] = split
            _, tail = member(v["beam"], length-split-2*t)
            self.item(v["beam"]+" extension", tail, (0, -base-split-2*t, 0),
                      turn, STEEL)
            grid = [(x, z, hole) for x in (-gauge, gauge) for z in levels]
            for i in range(2):
                self.item("Splice", plate(rect(width, 2*half+16), t, grid),
                          (0, -base-split-i*t, 0), turn)
            self.patterns.append({"part": "Splice", "xy_diameter_mm": grid})
            for x, z, _ in grid:
                self.bolt((x, -base-split, z), (0, -1, 0), turn, 2*t)
        self.item(v["beam"], main, (0, -base-gap, 0), turn, STEEL)

        if symmetric:
            mount("End plate", (0, 1, 0), 180, face, c["tf"], -half-8, half+8, levels)
            self.item(v["beam"], main, (0, base, 0), (90, 0, 180), STEEL)
        elif style in ("cross_braced", "three_way"):
            for normal, angle, reach, backing in [
                    ((0, 1, 0), 180, face, c["tf"]),
                    ((-1, 0, 0), -90, c["tw"]/2, c["tw"])]:
                mount("End plate", normal, angle, reach, backing, -half-8, half+8, levels)
                self.item(v["beam"], main,
                          [u*(reach+t) for u in normal], (90, 0, angle), STEEL)
        elif v["stiffeners"]:
            # Split the diaphragms around the web and clip all four root corners.
            reach = (c["b"]-c["tw"])/2
            y, r = face-c["tf"], c["r"]+2
            poly = [(0, -y+r), (r, -y), (reach, -y), (reach, y), (r, y), (0, y-r)]
            for z in (-half, half-t):
                for sign in (-1, 1):
                    self.item("Diaphragm", plate(poly, t), (sign*c["tw"]/2, 0, z),
                              (0, 0, 0 if sign > 0 else 180))
        if style == "cross_braced" or symmetric:
            for side in ([1, -1] if style == "four_braces" else [1]):
                for vertical in ([-1, 1] if symmetric else [-1]):
                    z = vertical*(half+30)
                    normal = (0, -side, 0)
                    edge = z+vertical*220
                    mount("Brace base", normal, 0 if side == 1 else 180,
                          face, c["tf"], min(z, edge), max(z, edge),
                          [z+vertical*q for q in (35, 110, 185)])
                    self.diagonal(side, vertical, z, base, hole, t)
        self.item(v["column"], column, (0, 0, -600), paint=STEEL)
        return self.done()

    def diagonal(self, side, vertical, z, base, hole, t):
        turn = (90, 0, -90*side)
        bolt_line = [(q, vertical*q, hole) for q in (90, 145)]
        gusset = [(0, 220), (140, 220), (210, 150), (210, 0), (0, 0)]
        strap = [(30, 70), (360, 400), (400, 360), (70, 30)]

        def outline(points):
            return [(x, y*vertical) for x, y in points]

        label = "Upper" if vertical == 1 else "Lower"
        self.item(label+" gusset", plate(outline(gusset), t, bolt_line),
                  (side*t/2, -side*base, z), turn)
        for x in (-t/2, 1.5*t):
            self.item(label+" flat", plate(outline(strap), t, bolt_line),
                      (side*x, -side*base, z), turn, STEEL)
        for q in (90, 145):
            self.bolt((side*1.5*t, -side*(base+q), z+vertical*q),
                      (-side, 0, 0), (0, -90*side, 0), 3*t)


def make(values):
    return Node(values).assemble()
