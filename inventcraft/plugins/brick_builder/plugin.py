"""LEGO-compatible gift box layout for InventCraft's public builder API."""
from collections import defaultdict
from itertools import groupby
import json
from math import ceil, hypot, isfinite, isqrt, tau
import re

from inventcraft.plugin_api import CHOICE, INTEGER, NUMBER, TEXT, Builder, Field

PITCH = 8
PLATE = 3.2
BRICK = 9.6
PRINT_GAP = 0.2
STUD_HEIGHT = 1.7
PRINT_LAND = 0.315
ENTRY_WIDTH = 0.1993
ENTRY_HEIGHT = 0.30
# Leave slight clearance from adjacent studs in the rigid CAD model.
TUBE_RADIUS = 3.25
BORE_RADIUS = 2.45
POST_RADIUS = 1.59
BLACK = "#292d35"
RED = "#bf282e"
WHITE = "#f1f0eb"
GREEN = "#317645"
TRACK = "#575a60"
GRAVEL = "#a0a4a8"

WALL = {8: 3008, 6: 3009, 4: 3010, 3: 3622, 2: 3004, 1: 3005}
RIM = {4: 2431, 2: 3069, 1: 3070}
STRIPS = {8: 3460, 6: 3666, 4: 3710, 3: 3623, 2: 3023, 1: 3024}
PLATES = {
    (2, 2): 3022, (4, 2): 3020, (6, 2): 3795, (8, 2): 3034,
    (2, 4): 3020, (4, 4): 3031, (6, 4): 3032, (8, 4): 3035,
}


def segments(length, sizes, first=0):
    """Cover a run by catalog lengths, optionally starting with a short part."""
    at = 0
    if first and first <= length:
        yield at, first
        at += first
    while at < length:
        span = next(size for size in sizes if size <= length - at)
        yield at, span
        at += span


def circle_steps(name, tag, xy, radius, origin, distance, bore=None,
                 normal=(0, 0, 1), horizontal=(1, 0, 0), operation="join"):
    radii = (radius,) if bore is None else (radius, bore)
    return [
        {"op": "sketch", "id": tag, "name": name + " layout",
         "plane": {"origin": list(origin), "normal": list(normal), "x": list(horizontal)},
         "entities": [{"circle": {"center": [x, y], "r": r}}
                      for x, y in xy for r in radii]},
        {"op": "extrude", "name": name, "sketch": "$" + tag,
         "profiles": "outer", "distance": distance, "operation": operation},
    ]


def profile_cut(name, tag, points, y, depth):
    """Cut an XZ profile across a part from its far side."""
    return [
        {"op": "sketch", "id": tag, "name": name + " section",
         "plane": {"origin": [0, y, 0], "normal": [0, -1, 0], "x": [1, 0, 0]},
         "entities": [{"line": [list(start), list(end)]}
                      for start, end in zip(points, points[1:] + points[:1])]},
        {"op": "extrude", "name": name, "sketch": "$" + tag,
         "profiles": "outer", "distance": depth, "operation": "cut"},
    ]


def profiled_recess(profile, a, b, run, wall, roof):
    """Follow the top while leaving the specified roof and walls."""
    left, right = wall, a - wall
    low = PLATE + 0.7
    if profile == "step":
        # Set the inside of the step back by one wall thickness.
        rise = run - wall
        ceiling = [(right, low - roof), (rise, low - roof),
                   (rise, BRICK - roof), (left, BRICK - roof)]
    else:
        slope = (BRICK - low) / (a - run)
        drop = roof * hypot(1.0, slope)
        # Intersect the inward-offset slope with the flat ceiling.
        knee = run + (roof - drop) / slope
        ceiling = [(right, BRICK - (right - run) * slope - drop),
                   (knee, BRICK - roof), (left, BRICK - roof)]
    points = [(left, -0.1), (right, -0.1), *ceiling]
    return profile_cut("Underside recess", "profile_recess", points,
                       b - wall, b - 2*wall)


def part_features(label, kind, w, d, h, paint, profile="reference",
                  stud_adjustment=0, grip_adjustment=0, *, wall_thickness=None,
                  roof_thickness=None, ridge_width=1.2, body_gap=None,
                  top_profile=None):
    printing = profile == "print"
    gap = (PRINT_GAP if printing else 0) if body_gap is None else body_gap
    a, b = w * PITCH - gap, d * PITCH - gap
    wall = (1.2 if printing else 1.6 - grip_adjustment / 2)
    if wall_thickness is not None:
        wall = wall_thickness
    roof = (1.6 if not printing and kind == "Brick" else 1.0)
    if roof_thickness is not None:
        roof = roof_thickness
    pocket_depth = h - roof
    support_depth = BRICK - roof if top_profile else pocket_depth
    stud_radius = ((5.0 if printing else 4.8) + stud_adjustment) / 2
    post_radius = POST_RADIUS if printing else 1.6
    steps = [
        {"op": "primitive", "kind": "box", "name": "Outer shell",
         "body_name": label, "a": a, "b": b,
         "c": BRICK if top_profile else h},
        {"op": "fillet", "name": "Rounded outer corners",
         "radius": 0.25 if printing else 0.10, "edges": {"along": "z"}},
    ]
    if top_profile:
        steps.extend(profiled_recess(top_profile, a, b, PITCH - gap, wall, roof))
    else:
        steps.append({"op": "primitive", "kind": "box", "name": "Underside recess",
                      "a": a - 2*wall, "b": b - 2*wall,
                      "c": pocket_depth + 0.1, "origin": [wall, wall, -0.1],
                      "operation": "cut"})

    def rings(name, tag, xy, radius, z, distance, bore=None):
        if xy:
            steps.extend(circle_steps(name, tag, xy, radius, (0, 0, z), distance, bore))

    if w > 1 and d > 1:
        centers = [(x*PITCH - gap/2, y*PITCH - gap/2)
                   for x in range(1, w) for y in range(1, d)]
        support_radius = TUBE_RADIUS
        rings("Underside tubes", "tubes", centers, support_radius, 0,
              support_depth + 0.1, BORE_RADIUS)
    else:
        middle = (PITCH - gap) / 2
        if w == 1:
            centers = [(middle, y*PITCH - gap/2) for y in range(1, d)]
        else:
            centers = [(x*PITCH - gap/2, middle) for x in range(1, w)]
        support_radius = post_radius
        reference_bore = 0.8 if not printing and kind == "Brick" and {w, d} == {1, 2} else None
        rings("Underside posts", "posts", centers, support_radius, 0,
              support_depth + 0.1, reference_bore)

    if printing and centers:
        perimeter = tau * support_radius
        steps.append({"op": "chamfer", "name": "Support entry chamfer",
                      "distance": ENTRY_HEIGHT, "distance2": ENTRY_WIDTH,
                      "edges": {"at": "-z", "kind": "circle",
                                "min_length": perimeter - 0.01,
                                "max_length": perimeter + 0.01}})

    if printing or kind == "Brick":
        def ledge(name, x, y, dx, dy, z):
            steps.append({"op": "primitive", "kind": "box", "name": name,
                          "origin": [x, y, z], "a": dx, "b": dy,
                          "c": pocket_depth - z + 0.1, "operation": "join"})

        if printing:
            # Positive grip adjustment widens the opening by the stated amount.
            fit_land = PRINT_LAND + 1.2 - wall - grip_adjustment / 2
            if fit_land <= 0:
                raise ValueError("The walls are too thick for the selected grip opening.")
            half_ridge = ridge_width / 2

            def land(origin, inward, normal):
                tag = "land%d" % len(steps)
                points = [(-0.1, 0), (max(0, fit_land - ENTRY_WIDTH), 0),
                          (fit_land, ENTRY_HEIGHT), (fit_land, pocket_depth),
                          (-0.1, pocket_depth)]
                steps.extend([
                    {"op": "sketch", "id": tag, "name": "Clutch land profile",
                     "plane": {"origin": origin, "normal": normal, "x": inward},
                     "entities": [{"line": [list(start), list(end)]}
                                  for start, end in zip(points, points[1:] + points[:1])]},
                    {"op": "extrude", "name": "Chamfered clutch land",
                     "sketch": "$" + tag, "profiles": "outer", "distance": ridge_width,
                     "operation": "join"},
                ])

            for i in range(w):
                x = (i + 0.5)*PITCH - gap/2
                land([x - half_ridge, wall, 0], [0, 1, 0], [1, 0, 0])
                land([x + half_ridge, b - wall, 0], [0, -1, 0], [-1, 0, 0])
            for i in range(d):
                y = (i + 0.5)*PITCH - gap/2
                land([wall, y + half_ridge, 0], [1, 0, 0], [0, -1, 0])
                land([a - wall, y - half_ridge, 0], [-1, 0, 0], [0, 1, 0])

        # Reinforce only the central cross-section across the shorter axis.
        # Keep the ribs above the stud insertion zone and outside the bores.
        rib_z = 1.95
        if pocket_depth - rib_z >= 0.7 and centers:
            across_y = w >= d
            long_axis = 0 if across_y else 1
            short_axis = 1 - long_axis
            midpoint = (a if across_y else b) / 2
            cut = sorted(p[short_axis] for p in centers
                         if abs(p[long_axis] - midpoint) < 0.01)
            if cut:
                offset = 2.85 if min(w, d) > 1 else 1.25
                starts = [wall - 0.1] + [v + offset for v in cut]
                ends = [v - offset for v in cut] + [(b if across_y else a) - wall + 0.1]
                for at, end in zip(starts, ends):
                    if across_y:
                        ledge("Center rib", midpoint - 0.4, at, 0.8, end - at, rib_z)
                    else:
                        ledge("Center rib", at, midpoint - 0.4, end - at, 0.8, rib_z)
    if kind != "Tile":
        centers = [((x + 0.5)*PITCH - gap/2, (y + 0.5)*PITCH - gap/2)
                   for x in range(w) for y in range(d)]
        rings("Top studs", "studs", centers, stud_radius, h - 0.1, STUD_HEIGHT + 0.1)
        steps.append({"op": "fillet", "name": "Rounded stud entry",
                      "radius": 0.40 if printing else 0.20,
                      "edges": {"at": "+z", "kind": "circle"}})
    steps.append({"op": "properties", "appearance": paint})
    return steps


def make(values):
    profile = values.get("profile", "reference")
    gap = PRINT_GAP if profile == "print" else 0
    stud_adjustment = values.get("stud_adjustment", 0)
    grip_adjustment = values.get("grip_adjustment", 0)
    clearance = 2 * values["clearance"]
    width = 2 + 2 * ceil((values["length"] + clearance) / (2 * PITCH))
    depth = 2 + 2 * ceil((values["width"] + clearance) / (2 * PITCH))
    courses = ceil((values["height"] + clearance + STUD_HEIGHT) / BRICK)
    parts = []
    groups = defaultdict(list)

    def add(group, kind, design, x, y, z, w, d, h, color="Black", paint=BLACK):
        label = f"{design} {color} {kind} {min(w, d)}x{max(w, d)}"
        name = f"{group} - {label} - {len(parts) + 1:03d}"
        groups[group].append(name)
        parts.append({
            "name": name,
            "part": label,
            "position": [round(x * PITCH + gap / 2, 3),
                         round(y * PITCH + gap / 2, 3), round(z, 3)],
            "steps": part_features(label, kind, w, d, h, paint,
                                   profile, stud_adjustment, grip_adjustment),
        })

    def deck(group, z, upper):
        # Offset both sets of seams. The edge strips are two studs wide.
        rows = segments(depth, (4, 2), 2 if upper else 0)
        for row, (y, d) in enumerate(rows):
            first = (2 if d == 2 else 4) if (row + upper) % 2 else 6
            for x, w in segments(width, (8, 6, 4, 2), first):
                add(group, "Plate", PLATES[w, d], x, y, z, w, d, PLATE)

    def perimeter(group, z, alternate, tile=False, stripe=False):
        catalog = RIM if tile else WALL
        kind, height = ("Tile", PLATE) if tile else ("Brick", BRICK)
        color, paint = ("Bright Red", RED) if stripe else ("Black", BLACK)
        for y in (0, depth - 1):
            for x, span in segments(width - 2*alternate, tuple(catalog),
                                    2 if tile else (3 if alternate else 0)):
                add(group, kind, catalog[span], x + alternate, y, z,
                    span, 1, height, color, paint)
        for x in (0, width - 1):
            for y, span in segments(depth - 2*(not alternate), tuple(catalog),
                                    2 if tile else (0 if alternate else 3)):
                add(group, kind, catalog[span], x, y + (not alternate), z,
                    1, span, height, color, paint)

    deck("Tray foundation", 0, False)
    deck("Tray floor", PLATE, True)
    for course in range(courses):
        perimeter(f"Wall course {course + 1:02d}", 2*PLATE + course*BRICK,
                  course % 2, stripe=course == courses - 2)

    rim_z = 2*PLATE + courses*BRICK
    perimeter("Smooth rim", rim_z, courses % 2, tile=True)
    lid_z = rim_z + PLATE
    # Four small underside stops locate the lift-off lid inside the rim.
    for x in (1, width - 3):
        for y in (1, depth - 3):
            add("Lid locators", "Plate", 3022, x, y, rim_z, 2, 2, PLATE)
    deck("Lid foundation", lid_z, False)
    deck("Lid deck", lid_z + PLATE, True)

    scenery_z = lid_z + 2*PLATE
    for x, span in segments(width, (4, 2)):
        add("Lid gravel and grass", "Tile", RIM[span], x, 0, scenery_z,
            span, 1, PLATE, "Light Bluish Gray", GRAVEL)
        for y in (1, depth - 2):
            add("Lid gravel and grass", "Plate", STRIPS[span], x, y, scenery_z,
                span, 1, PLATE, "Green", GREEN)
        color, paint = ("Bright Red", RED) if (x // 8) % 2 == 0 else ("White", WHITE)
        add("Lid racing curb", "Tile", 87079 if span == 4 else 3068,
            x, 2, scenery_z, span, 2, PLATE, color, paint)
    for row, y in enumerate(range(4, depth - 2, 2)):
        for x, span in segments(width, (4, 2), 2 if row % 2 else 0):
            add("Lid gray racing surface", "Tile", 87079 if span == 4 else 3068,
                x, y, scenery_z, span, 2, PLATE, "Dark Bluish Gray", TRACK)

    wall_y = depth - 1
    # Offset the rows to make diagonal strokes.
    # The left slash and middle flag form the F, and the right slash forms the 1.
    flag_rows = ((0, 0), (3, 2), (3, 4), (4, 5), (0, 0))
    bay_width = width // 2
    inset = (bay_width - 15) // 2
    separator_course = 3
    for course, (shift, flag_width) in enumerate(flag_rows):
        z = scenery_z + course*BRICK
        if course == separator_course:
            # Only bridge the outer strokes. The horizontal bars stay separated.
            stroke_start = inset + flag_rows[course - 1][0]
            red_spans = (stroke_start, stroke_start + 9,
                         bay_width + stroke_start, bay_width + stroke_start + 9)
            left = 0
            for red_x in (*red_spans, width):
                for x, span in segments(red_x - left, tuple(STRIPS)):
                    add("Lid logo separator", "Plate", STRIPS[span],
                        left + x, wall_y, z, span, 1, PLATE)
                if red_x < width:
                    add("Lid logo separator", "Plate", 3023, red_x, wall_y, z,
                        2, 1, PLATE, "Bright Red", RED)
                left = red_x + 2
        if course >= separator_course:
            z += PLATE
        if flag_width:
            mark = "."*(inset + shift) + "##." + "#"*flag_width
            mark += "."*(6 - flag_width) + "##"
            pixels = mark.ljust(bay_width, ".") * 2
        else:
            pixels = ""
        left = 0
        for color_run, cells in groupby(pixels.ljust(width, ".")):
            length = len(list(cells))
            color, paint = ("Bright Red", RED) if color_run == "#" else ("Black", BLACK)
            for x, span in segments(length, tuple(WALL), 2 if course == 3 else 0):
                add(f"Lid barrier course {course + 1}", "Brick", WALL[span],
                    left + x, wall_y, z, span, 1, BRICK, color, paint)
            left += length
    fence_z = scenery_z + len(flag_rows)*BRICK + PLATE
    for x, span in segments(width, tuple(STRIPS), 4):
        add("Lid barrier cap", "Plate", STRIPS[span], x, wall_y, fence_z,
            span, 1, PLATE)

    # Each eight-stud rail overlaps two adjacent two-stud posts by one stud.
    # Short end spans sit on the final post pair, including on wider presets.
    bay_count = ceil((width - 2) / 8)
    short_bay, wide_bays = divmod((width - 2)//2, bay_count)
    posts = [0]
    for bay in range(bay_count):
        posts.append(posts[-1] + 2*(short_bay + (bay < wide_bays)))
    for level in range(2):
        z = fence_z + PLATE + level*(BRICK + PLATE)
        for x in posts:
            add(f"Lid fence posts {level + 1}", "Brick", 3004, x, wall_y, z,
                2, 1, BRICK, "White", WHITE)
        rail_z = z + BRICK
        for left, right in zip(posts, posts[1:]):
            span = right - left
            add(f"Lid fence rail {level + 1}", "Plate", STRIPS[span],
                left + 1, wall_y, rail_z, span, 1, PLATE, "White", WHITE)
        for x in (0, width - 1):
            add(f"Lid fence rail {level + 1}", "Plate", 3024, x, wall_y,
                rail_z, 1, 1, PLATE, "White", WHITE)

    lid = [name for group, names in groups.items()
           if group.startswith("Lid") for name in names]
    opening = {"name": "Open the gift box", "steps": [{
        "title": "Lift the lid. Remove the carton, then replace the lid to display the car.",
        "moves": [{"parts": lid, "lift": 66}],
    }]}
    locators = groups.pop("Lid locators")
    steps = []
    for label, names in groups.items():
        moves = [{"parts": names, "lift": 14 if steps else 0}]
        if label == "Lid foundation":
            moves.append({"parts": locators, "lift": 7})
            label = "Attach the four underside lid locators"
        steps.append({"title": label, "moves": moves})
    return {
        "name": "Brick Gift Box and Display Stand",
        "parts": parts,
        "presentations": [opening, {"name": "Build the tray and lid", "steps": steps}],
    }


PART_FAMILIES = (
    ("brick", "Brick"), ("plate", "Plate"), ("tile", "Tile"),
    ("jumper", "Jumper plate"), ("ramp", "Ramp brick"),
    ("step", "Stepped brick"), ("side_stud", "Side-stud brick"),
    ("bracket", "Bracket plate"), ("pin_hole", "Pin-hole brick"),
    ("round", "Round brick"),
)


def make_catalog_part(values, *, paint=TRACK):
    family = values["family"]
    w, d = values["length_studs"], values["width_studs"]
    if family in {"jumper", "ramp", "step"} and w < 2:
        raise ValueError("This family needs at least two studs in length.")
    if family == "pin_hole" and d != 1:
        raise ValueError("A pin-hole brick is one stud wide.")
    if family == "round" and (w, d) != (1, 1):
        raise ValueError("The round brick has a one-stud footprint.")

    gap = values["body_gap"]
    a, b = w * PITCH - gap, d * PITCH - gap
    stud_radius = values["stud_diameter"] / 2
    grip = values["grip_opening"]
    wall, roof = values["wall_thickness"], values["roof_thickness"]
    label = "%s %dx%d" % (dict(PART_FAMILIES)[family], w, d)
    if family == "round":
        radius = a / 2
        if radius - wall < grip / 2:
            raise ValueError("The round brick's walls leave too little room for the grip opening.")
        steps = [
            {"op": "primitive", "kind": "cylinder", "name": "Round body",
             "body_name": label, "a": radius, "b": BRICK, "origin": [radius, radius, 0]},
            {"op": "primitive", "kind": "cylinder", "name": "Recess with a round grip",
             "operation": "cut", "a": grip / 2, "b": BRICK - roof + 0.1,
             "origin": [radius, radius, -0.1]},
            {"op": "chamfer", "name": "Round grip entry",
             "distance": ENTRY_HEIGHT, "distance2": ENTRY_WIDTH,
             "edges": {"at": "-z", "kind": "circle", "max_length": tau * grip / 2 + 0.01}},
        ]
        steps.extend(circle_steps("Stud", "round_stud", [(radius, radius)], stud_radius,
                                  (0, 0, BRICK - 0.1), STUD_HEIGHT + 0.1))
        steps.append({"op": "fillet", "name": "Rounded stud entry", "radius": 0.40,
                      "edges": {"at": "+z", "kind": "circle"}})
        steps.append({"op": "properties", "appearance": paint})
        return steps

    thin = family in {"plate", "tile", "jumper", "ramp", "step", "bracket"}
    kind = {"brick": "Brick", "plate": "Plate", "side_stud": "Brick",
            "pin_hole": "Brick", "bracket": "Plate"}.get(family, "Tile")
    steps = part_features(
        label, kind, w, d, PLATE if thin else BRICK, paint, "print",
        values["stud_diameter"] - 5, grip - (PITCH - gap - 2*1.515),
        wall_thickness=wall, roof_thickness=roof, ridge_width=values["ridge_width"],
        body_gap=gap, top_profile=family if family in {"ramp", "step"} else None,
    )

    def add_studs(coordinates, origin, normal, horizontal, side):
        steps.extend(circle_steps("Extra studs", "detail_studs", coordinates, stud_radius,
                                  origin, STUD_HEIGHT + 0.1, normal=normal,
                                  horizontal=horizontal))
        steps.append({"op": "fillet", "name": "Rounded extra studs", "radius": 0.40,
                      "edges": {"at": side, "kind": "circle"}})

    if family == "jumper":
        centers = [(x*PITCH - gap/2, (y + 0.5)*PITCH - gap/2)
                   for x in range(1, w) for y in range(d)]
        add_studs(centers, (0, 0, PLATE - 0.1), (0, 0, 1), (1, 0, 0), "+z")

    if family in {"ramp", "step"}:
        # Trim the full-height shell so the sides and rounded corners
        # run continuously from the base to the ramp or step.
        run = PITCH - gap
        low = PLATE + 0.7
        end = a + 0.1
        if family == "step":
            points = [(run, low), (end, low), (end, BRICK + 0.1),
                      (run, BRICK + 0.1)]
        else:
            end_height = low - (BRICK - low) * (end - a) / (a - run)
            points = [(run, BRICK), (end, end_height), (end, BRICK + 0.1),
                      (run, BRICK + 0.1)]
        steps.extend(profile_cut("Trim top profile", "profile_trim", points,
                                 b + 0.1, b + 0.2))
        centers = [((PITCH - gap)/2, (y + 0.5)*PITCH - gap/2) for y in range(d)]
        add_studs(centers, (0, 0, BRICK - 0.1), (0, 0, 1), (1, 0, 0), "+z")

    if family == "bracket":
        lip = max(wall, 1.45)
        steps.append({"op": "primitive", "kind": "box", "name": "Upright bracket",
                      "a": a - 0.3, "b": lip, "c": PITCH + 0.1,
                      "origin": [0.15, b - lip, PLATE - 0.1], "operation": "join"})
    if family in {"side_stud", "bracket"}:
        z = BRICK - PITCH / 2 if family == "side_stud" else PLATE + PITCH / 2
        centers = [(-(x + 0.5)*PITCH + gap/2, z) for x in range(w)]
        add_studs(centers, (0, b - 0.1, 0), (0, 1, 0), (-1, 0, 0), "+y")

    if family == "pin_hole":
        radius = values["pin_hole_diameter"] / 2
        if 2*radius + 2.0 >= PITCH:
            raise ValueError("The pin opening and its surrounding wall exceed one stud.")
        centers = [((x + 0.5)*PITCH - gap/2, -BRICK/2) for x in range(w)]
        steps.extend(circle_steps("Pin-hole sleeves", "sleeves", centers, radius + 1.0,
                                  (0, 0.15, 0), b - 0.30,
                                  normal=(0, 1, 0), horizontal=(1, 0, 0)))
        steps.extend(circle_steps("Pin openings", "pin_holes", centers, radius,
                                  (0, -0.1, 0), b + 0.20,
                                  normal=(0, 1, 0), horizontal=(1, 0, 0), operation="cut"))
    return steps


def catalog_fields():
    return [
        Field("family", "Part family", CHOICE, "brick", choices=PART_FAMILIES),
        Field("length_studs", "Length in studs", INTEGER, 2, low=1, high=12),
        Field("width_studs", "Width in studs", INTEGER, 1, low=1, high=8),
        Field("body_gap", "Body clearance per axis", NUMBER, 0.20, low=0.1, high=0.4),
        Field("stud_diameter", "Stud diameter", NUMBER, 5.00, low=4.7, high=5.2),
        Field("grip_opening", "Grip opening between opposing ridges", NUMBER, 4.77,
              low=4.55, high=5.0),
        Field("wall_thickness", "Wall thickness", NUMBER, 1.20, low=0.9, high=1.35),
        Field("roof_thickness", "Roof thickness", NUMBER, 1.0, low=0.8, high=1.5),
        Field("ridge_width", "Grip ridge width", NUMBER, 1.20, low=0.8, high=1.6),
        Field("pin_hole_diameter", "Pin opening diameter", NUMBER, 4.8, low=4.5, high=5.1),
    ]


def make_positioned_parts(values):
    try:
        layout = json.loads(values["layout"])
    except (TypeError, ValueError) as exc:
        raise ValueError("Layout must be a JSON array of part placements.") from exc
    if not isinstance(layout, list) or not layout:
        raise ValueError("Layout must contain at least one part placement.")
    fields = catalog_fields()
    names = dict(PART_FAMILIES)
    parts, recipes = [], {}
    for number, item in enumerate(layout, 1):
        if not isinstance(item, dict):
            raise ValueError("Layout entry %d must be an object." % number)
        unknown = set(item) - {"family", "length_studs", "width_studs",
                               "position", "euler", "color"}
        if unknown:
            raise ValueError("Unknown placement fields at entry %d: %s." %
                             (number, ", ".join(sorted(unknown))))
        options = dict(values)
        for key in ("family", "length_studs", "width_studs"):
            if key not in item:
                raise ValueError("Layout entry %d needs %s." % (number, key))
            options[key] = item[key]
        if any(type(options[key]) is not int for key in ("length_studs", "width_studs")):
            raise ValueError("Layout entry %d must specify whole stud dimensions." % number)
        options = {field.key: field.read(options[field.key]) for field in fields}
        pos = item.get("position")
        euler = item.get("euler", [0, 0, 0])
        for vector, name in ((pos, "position"), (euler, "euler")):
            if not isinstance(vector, list) or len(vector) != 3 or not all(
                    type(value) in (int, float) and isfinite(value) for value in vector):
                raise ValueError("Layout entry %d needs three finite %s values." %
                                 (number, name))
        paint = item.get("color", TRACK)
        if not isinstance(paint, str) or not re.fullmatch(r"#[a-fA-F0-9]{6}", paint):
            raise ValueError("Layout entry %d needs a hex color such as #AABBCC." % number)
        family, w, d = (options["family"], options["length_studs"], options["width_studs"])
        key = family, w, d, paint.lower()
        if key not in recipes:
            recipes[key] = make_catalog_part(options, paint=paint)
        label = "%s %dx%d" % (names[family], w, d)
        parts.append({"part": label, "name": "%s %04d" % (label, number),
                      "steps": recipes[key], "transform": {"position": pos, "euler": euler}})
    return {"name": "Brick Assembly", "parts": parts}


def make_catalog_set(values):
    if values.get("layout", "").strip():
        return make_positioned_parts(values)
    parts = []
    longest = 0
    part_fields = catalog_fields()
    names = dict(PART_FAMILIES)
    for entry in values["parts"].split(","):
        match = re.fullmatch(r"([a-z_]+)\s*:\s*(\d+)\s*x\s*(\d+)(?:\s*\*\s*(\d+))?",
                             entry.strip())
        if not match:
            raise ValueError("Use family:lengthxwidth*quantity, separated by commas.")
        family, w, d, quantity = match.groups()
        if family not in names:
            raise ValueError("Choose a part family from: %s." % ", ".join(names))
        count = int(quantity or "1")
        if count < 1:
            raise ValueError("Part quantities must be positive.")
        options = dict(values, family=family, length_studs=int(w), width_studs=int(d))
        part_values = {field.key: field.read(options[field.key]) for field in part_fields}
        steps = make_catalog_part(part_values)
        longest = max(longest, int(w), int(d))
        label = "%s %sx%s" % (names[family], w, d)
        parts.extend({"part": label, "steps": steps} for _ in range(count))

    columns = isqrt(len(parts) - 1) + 1
    spacing = (longest + 2) * PITCH
    for i, part in enumerate(parts):
        y, x = divmod(i, columns)
        part.update(name="%s %03d" % (part["part"], i + 1),
                    position=[x*spacing, y*spacing, 0])
    return {"name": "Brick Part Set", "parts": parts}


def setup(api):
    api.add_builder(Builder(
        id="catalog_part", title="Brick Part", make=make_catalog_part,
        description="Build an editable part with the fit dimensions you enter.",
        fields=catalog_fields(),
    ))

    api.add_builder(Builder(
        id="catalog_set", title="Brick Part Set", make=make_catalog_set,
        description="Build a parts inventory with one set of fit dimensions.",
        fields=[Field("parts", "Parts list", TEXT, "brick:2x4*4, plate:2x4*2, tile:2x2",
                      tip="Use family:lengthxwidth*quantity, separated by commas."),
                Field("layout", "Layout JSON", TEXT, "",
                      tip="Optional exact positions in millimeters and Euler angles in degrees."),
                *catalog_fields()[3:]],
    ))
    api.add_builder(Builder(
        id="gift_box",
        title="Brick Gift Box",
        description="A tray and lift-off display lid on an 8 mm stud grid.",
        make=make,
        fields=[
            Field("profile", "Dimensions", CHOICE, "reference", choices=[
                ("reference", "Reference drawings"), ("print", "Tighter-fit print")]),
            Field("stud_adjustment", "Stud diameter adjustment", NUMBER, 0,
                  low=-0.2, high=0.2),
            Field("grip_adjustment", "Grip opening adjustment", NUMBER, 0,
                  tip="Positive is looser, negative is tighter.", low=-0.2, high=0.2),
            Field("length", "Carton length", NUMBER, 262, low=230, high=320),
            Field("width", "Carton width", NUMBER, 141, low=105, high=200),
            Field("height", "Carton thickness", NUMBER, 48, low=20, high=80),
            Field("clearance", "Clearance per side", NUMBER, 1.5, low=0.5, high=5),
        ],
    ))
