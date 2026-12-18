"""Fit connection parts to the picked members of a Frame Generator assembly."""
import numpy as np

from inventcraft.core import frames, framework, kernel
from inventcraft.core.constraints3d import Placement, rotation_vector
from . import require

PAIR = {"web_fin", "seat_angles", "haunched", "reinforced", "end_plate"}


def pick_count(family, style):
    if family in ("foot", "railing") and style != "wall_return":
        return 1
    return 2 if family == "node" and style in PAIR else 0


def plan(doc, builder, ids, values, end="start"):
    """Read only. Both the dialog and MCP call this before any file writes."""
    family = builder.id.split(".")[-1]
    require(isinstance(values, dict) and isinstance(ids, list)
            and all(type(i) is int for i in ids), "Use a list of member IDs and a settings object.")
    style = values.get("style", builder.fields[0].default)
    count = pick_count(family, style)
    require(count and len(ids) == count and len(set(ids)) == count,
            "Pick the main member first, then a different secondary if required.")
    require(end in ("start", "end"), "End must be start or end.")
    geos = framework._geos(doc)
    for mid in ids:
        require(mid in geos, "Choose straight members of the same frame.")
        require(not frames.treatments_on(doc.frame, mid),
                "Select untreated members. Existing end treatments are preserved.")
        occ = doc.occurrence(geos[mid].member.occurrence)
        require(occ is not None and not occ.suppressed, "Member unavailable.")
    main = geos[ids[0]]
    axes = frames.member_axes(doc)
    start, stop, _ = axes[ids[0]]
    if count == 1:
        direction = -1 if end == "start" else 1
        matrix = main.m @ np.diag([1, direction, direction])
        origin = start if direction == -1 else stop
        x0, y0, _, x1, y1, _ = kernel.bounding_box(main.face)
        w, d = x1-x0, y1-y0
        data = builder.values(values)
        if family == "railing" or style == "ribbed_base":
            require(abs(w-d) < .001, "This detail needs a square or round section.")
            data["post"] = round(w, 4)
        if family == "railing":
            round_section = main.fam.kind in ("round_tube", "round_bar", "pipe")
            require((style == "round_socket") == round_section or style == "u_shoe",
                    "Choose a socket that matches the post shape.")
        made = builder.result(data)
        for group in made["patterns"]:
            for x, y, dia in group["xy_diameter_mm"]:
                dx, dy = max(0, abs(x)-w/2), max(0, abs(y)-d/2)
                require(np.hypot(dx, dy) > dia/2, "Hole conflicts with member envelope.")
        return made, Placement(list(origin), list(rotation_vector(matrix))), [], None

    beam = geos[ids[1]]
    require(main.fam.id == "en-10365-heb" and beam.fam.id == "en-10365-ipe",
            "Pick an HEB column first, then an IPE beam.")
    a, b, _ = axes[ids[1]]
    z = np.asarray(main.dir)
    a, b, start = map(np.asarray, (a, b, start))
    along = float((a-start) @ z)
    origin = start+along*z
    require(abs((b-a) @ z) < .001 and 0 <= along <= main.length,
            "The secondary must meet the main at a right angle.")
    side = "a"
    if np.linalg.norm(b-origin) < np.linalg.norm(a-origin):
        a, b, side = b, a, "b"
    outward = (b-a)/beam.length
    offset = float((a-origin) @ outward)
    require(np.linalg.norm(a-origin-offset*outward) < .001 and offset >= -.001,
            "Beam centreline must meet the column axis at its near end.")
    require(abs(main.m[:, 1] @ outward) > .999999 and abs(beam.m[:, 1] @ z) > .999999,
            "Rotate the profiles so the beam meets a column flange with its web upright.")
    matrix = np.column_stack([np.cross(-outward, z), -outward, z])
    params = dict(values, column=main.member.size, beam=beam.member.size, rise=0)
    data = builder.values(params)
    setback = main.dims["h"]/2
    if style != "web_fin":
        setback += data["thickness"]
    if style in ("seat_angles", "web_fin"):
        setback += 12
    require(offset <= setback+.001, "The beam stops short of this connection.")
    delta = offset-setback
    size = beam.length+delta
    require(size >= 300, "Less than 300 mm of secondary beam remains.")
    data["length"] = min(size, 6000)
    require(style != "reinforced" or size <= 6000, "Beam exceeds reinforcement length.")
    half = beam.dims["h"]/2
    low = half+({"haunched": 170, "reinforced": 170, "seat_angles": 65}.get(style, 8))
    high = half+(65 if style == "seat_angles" else 8)
    require(along >= low and main.length-along >= high,
            "End plate would extend beyond the column. Check the column direction.")
    made = builder.result(data)
    cuts = []
    keep = []
    for part in made["parts"]:
        steps = part["steps"]
        if steps[0]["op"] != "frame_member":
            keep.append(part)
            continue
        column = part["part"] == data["column"]
        target = main.member.occurrence if column else beam.member.occurrence
        basis = np.eye(3) if column else np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]])
        rotation = matrix @ basis
        base = origin + matrix @ part["transform"]["position"]
        for sketch, cut in zip(steps, steps[1:]):
            if sketch["op"] != "sketch":
                continue
            plane = sketch["plane"]
            normal = rotation @ plane["normal"]
            x = rotation @ plane["x"]
            y = np.cross(normal, x)
            for entity in sketch["entities"]:
                circle = entity["circle"]
                u, v = circle["center"]
                point = base+rotation @ plane["origin"]+u*x+v*y
                cuts.append(dict(origin=point.tolist(), direction=normal.tolist(),
                                 diameter=2*circle["r"], depth=cut["distance"],
                                 targets=[target]))
        del made["schedule"][part["part"]]
    made["parts"] = keep
    shift = dict(member=ids[1], side=side, amount=delta)
    return made, Placement(origin.tolist(), list(rotation_vector(matrix))), cuts, shift


def apply(frame, made, placement, cuts, shift, folder):
    """Call only inside a frame undo step, after the user accepts the plan."""
    from inventcraft.bridge.workspace import Workspace
    from inventcraft.core import asmtools, plugins

    require(frame.path, "Save the frame first.")
    label = "Steel "+made["name"]
    for occ in frame.occurrences:
        if occ.label.startswith(label) and np.allclose(
                occ.placement.position, placement.position, atol=.001, rtol=0):
            raise ValueError("This connection is already at the selected location.")
    built = plugins.make_assembly(Workspace(), made, folder)
    if shift and abs(shift["amount"]) > .001:
        _, errors = frames.add_treatment(frame, "lengthen", [shift["member"]],
                                         amount=shift["amount"], side=shift["side"])
        require(not errors, str(errors))
    for hole in cuts:
        asmtools.add_hole(frame, **hole)
    occ = frame.place(built["path"], label=label)
    occ.placement = placement
    occ.grounded = True
    report = frame.rebuild()
    require(report.ok, "Frame rebuild failed: "+str(report.errors))
    frame.save(frame.path)
    return built["path"]
