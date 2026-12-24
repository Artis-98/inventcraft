"""Faults found while a forestry mulcher was built over MCP, each in its
smallest case with the answer by hand.  The part on this file's command
line, "parts", "files" or "drawings", is run alone; none runs them all."""
import glob
import hashlib
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_tmulch_").replace("\\", "/")
os.environ["INVENTCRAFT_CONFIG_DIR"] = WORK + "/cfg"
import harness  # noqa: E402,F401

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import kernel  # noqa: E402

FAILS = []
h = InProcessHost()
STEEL = {"op": "properties", "material": "Steel, Mild"}
UP, DOWN = (0, 0, 1), (0, 0, -1)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def call(tool, **args):
    """A command's answer; {"error": why} when it was refused."""
    try:
        return h.call(tool, args)
    except BridgeError as exc:
        return {"error": str(exc)}


def tool(doc, action, **args):
    return call("assembly_tool", doc=doc, action=action, **args)


def near(a, b, tol=0.5):
    return isinstance(a, (int, float)) and abs(a - b) <= tol


def rect(a, b, at=(0, 0)):
    return {"rect": {"center": list(at), "size": [a, b]}}


def circle(d, at=(0, 0)):
    return {"circle": {"center": list(at), "d": d}}


def sketch(name, entities, at=(0, 0, 0), normal=UP, x=(1, 0, 0)):
    return {"op": "sketch", "id": name, "name": name, "entities": entities,
            "plane": {"origin": list(at), "normal": list(normal),
                      "x": list(x)}}


def extrude(name, entities, distance):
    return [sketch(name + "_s", entities),
            {"op": "extrude", "id": name, "name": name,
             "sketch": "$%s_s" % name, "distance": distance}]


def parameter(name, value):
    return {"op": "parameter", "name": name, "value": value}


def save(doc, name):
    path = "%s/%s" % (WORK, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h.call("save_document", {"doc": doc, "path": path, "overwrite": True})
    return path


def part(ops, name=""):
    doc = h.call("new_document", {"type": "part"})["doc"]
    said = call("build", doc=doc, ops=ops)
    if "error" in said:
        print("    build:", said["error"][:300])
    if name:
        save(doc, name)
    return doc


def put(file, name=None, at=(0, 0, 0), turn=(0, 0, 0), grounded=True):
    return {"place_component": {
        "file": "%s/%s" % (WORK, file), "grounded": grounded,
        **({"name": name} if name else {}),
        "transform": {"position": list(at), "euler": list(turn)}}}


def assembly(name, steps):
    doc = h.call("new_document", {"type": "assembly"})["doc"]
    save(doc, name)
    said = call("assemble", doc=doc, steps=steps)
    if "error" in said:
        print("    assemble:", said["error"][:300])
    save(doc, name)
    return doc


def volume(doc):
    return call("inspect", doc=doc).get("volume")


def occurrences(doc):
    return h.call("model_tree", {"doc": doc})["occurrences"]


def circles(path):
    """The radii of the whole circles in a DXF."""
    with open(path, errors="replace") as f:
        t = [line.strip() for line in f]
    out = []
    for i, word in enumerate(t):
        if word == "CIRCLE":
            out.append(round(float(t[t.index("40", i) + 1]), 2))
    return sorted(out)


# ------------------------------------------------------------------ parts


def parts():
    doc = part([{"op": "primitive", "kind": "box", "a": 60, "b": 40, "c": 10,
                 "id": "Bx", "name": "Bx"}, {"op": "move", "dx": 50}])
    low = call("inspect", doc=doc).get("bbox_min")
    check("Move Body moves the body (MF-5)", low and near(low[0], 50, .01),
          low)

    for size, d in (("M12", 13.5), ("M16", 17.5), ("M20", 22.0)):
        doc = part(extrude("P", [rect(100, 100)], 10) + [
            STEEL, sketch("h", [{"point": [0, 0], "id": "p"}], (0, 0, 10)),
            {"op": "hole", "sketch": "$h", "hole_type": "clearance",
             "size": size, "through": True}])
        check("a clearance hole for %s in steel is %g (MF-8)" % (size, d),
              near(volume(doc), 100000 - math.pi * d * d / 4 * 10, 1),
              volume(doc))

    for wrap in (False, True):
        doc = part(extrude("C", [circle(100)], 80) + [
            sketch("e", [rect(10, 10, (0, 40))], (0, 0, 0), (0, -1, 0)),
            {"op": "emboss", "sketch": "$e", "depth": 1, "wrap": wrap}])
        got = call("inspect", doc=doc)
        check("an emboss from the axis is one patch, in front, wrap %s "
              "(MF-9)" % wrap,
              near(got.get("volume", 0) - math.pi * 2500 * 80, 100.6, 1.5)
              and near(got["bbox_min"][1], -51, .05), got)

    for kind, want in (("countersink", 34691.0),
                       ("counterbore", 36000 - math.pi * 25 * 10
                        - math.pi * 75 * 4)):
        doc = part(extrude("P", [rect(60, 60)], 10) + [
            sketch("h", [{"point": [0, 0], "id": "p"}], (0, 0, 10), DOWN),
            {"op": "hole", "sketch": "$h", "diameter": 10, "through": True,
             "hole_type": kind, "cb_diameter": 20, "cb_depth": 4,
             "cs_angle": 90, "flip": True}])
        check("a flipped %s keeps its head (MF-17)" % kind,
              near(volume(doc), want, 1), (volume(doc), want))

    # the head circle must never be what is cut
    heads = {"top": [((0, 0, 10), UP, 0)], "bottom": [((0, 0, 0), DOWN, 0)],
             "both": [((0, 0, 10), UP, -30), ((0, 0, 0), DOWN, 30)]}
    for side, holes in heads.items():
        ops = extrude("Pl", [rect(120, 60)], 10)
        for n, (at, normal, x) in enumerate(holes):
            ops += [sketch("h%d" % n, [circle(11, (x, 0))], at, normal),
                    {"op": "hole", "sketch": "$h%d" % n, "diameter": 11,
                     "through": True, "hole_type": "countersink",
                     "cb_diameter": 22.4, "cs_angle": 90}]
        name = "cs_" + side
        doc = part(ops, name + ".icpart")
        call("sheet_rules", doc=doc, thickness=10, bend_radius=10)
        flat = call("flat_pattern", doc=doc, path="%s/%s.dxf" % (WORK, name))
        check("a flat pattern cuts the bore, head %s (MF-16)" % side,
              "error" not in flat and circles("%s/%s.dxf" % (WORK, name))
              == [5.5] * len(holes), flat)
        sheet = "%s/%s.iccam" % (WORK, name)
        for action, args in (
                ("create", {"width": 300, "height": 300, "thickness": 10}),
                ("add_part", {"file": "%s/%s.icpart" % (WORK, name)}),
                ("dxf", {"out": "%s/%s_cam.dxf" % (WORK, name)})):
            said = call("cam_sheet", action=action, path=sheet, args=args)
        # the path of a 6 mm cutter in an 11 mm hole
        check("a cutting sheet cuts the bore, head %s (MF-16)" % side,
              "error" not in said and circles("%s/%s_cam.dxf" % (WORK, name))
              == [2.5] * len(holes), said)

    doc = part(extrude("A", [rect(20, 20)], 20) + [
        sketch("b", [rect(20, 20, (40, 0))]),
        {"op": "extrude", "sketch": "$b", "distance": 20,
         "operation": "new"}])
    bodies = [b.name for b in h.workspace.get(doc).document.bodies]
    call("properties", doc=doc, appearance="#f6b800",
         body_colours={bodies[-1]: "#111111"})
    from inventcraft.bridge import ops as bridge_ops
    looks = [i["look"].colour[:7].lower() for i in
             bridge_ops._drawn_items(h.workspace.get(doc))]
    check("a shaded picture has each body's own colour (MF-26)",
          looks == ["#f6b800", "#111111"], looks)

    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

    def rod(d, z, long):
        return BRepPrimAPI_MakeCylinder(
            gp_Ax2(gp_Pnt(0, 0, z), gp_Dir(0, 0, 1)), d / 2, long).Shape()
    ring = kernel.boolean(rod(18, 0, 28), rod(14, -1, 30), "cut")
    check("a rod in a bore of its own size is no clash (MF-22)",
          kernel.overlap(ring, rod(14, -5, 40))[1] < 1e-6)
    check("one a little bigger is (MF-22)", near(
        kernel.overlap(ring, rod(14.1, -5, 40))[1],
        math.pi / 4 * (14.1 ** 2 - 14 ** 2) * 28, 1))


# ------------------------------------------------- assemblies and their files


def snapshot(folder):
    out = {}
    for path in glob.glob(folder + "/**/*", recursive=True):
        if os.path.isfile(path):
            with open(path, "rb") as f:
                out[os.path.relpath(path, folder)] = hashlib.md5(
                    f.read()).hexdigest()
    return out


def set_width(path, width):
    doc = h.call("open_document", {"path": path})["doc"]
    h.call("properties", {"doc": doc, "parameters": {"W": width}})
    h.call("save_document", {"doc": doc})
    h.call("close_document", {"doc": doc})


def bead_box(path):
    """Where the bead is of an assembly opened, looked at and closed."""
    doc = h.call("open_document", {"path": path})["doc"]
    call("assembly_check", doc=doc)
    bead = next(o for o in h.workspace.get(doc).document.occurrences
                if o.weld)
    box = [round(v, 1) for v in kernel.bounding_box(bead.placed())]
    call("close_document", doc=doc, discard=True)
    return box


def files():
    # one skeleton, two parts on it, a weld where they meet
    home = WORK + "/w"
    docs = [part([parameter("W", 1350)] + extrude("Z", [rect(5, 5)], 5),
                 "w/M.icpart")]
    link = [{"op": "parameter", "link": home + "/M.icpart", "names": ["W"]}]
    docs.append(part(link + extrude("P", [rect("W", 100)], 10),
                     "w/Plate.icpart"))
    docs.append(part(link + [
        sketch("Q_s", [rect(10, 100, ("W/2-10", 0))], (0, 0, 10)),
        {"op": "extrude", "sketch": "$Q_s", "distance": 60}],
        "w/Post.icpart"))
    doc = assembly("w/A.icasm", [put("w/Plate.icpart"),
                                 put("w/Post.icpart")])
    tool(doc, "weld", components=["Plate:1", "Post:1"], throat=5)
    check("a weld writes nothing before the assembly is saved (MF-15)",
          not os.path.exists(home + "/Welds"))
    call("save_document", doc=doc)
    check("and its file when it is (MF-15)", os.path.isdir(home + "/Welds"))
    for d in docs + [doc]:
        call("close_document", doc=d, discard=True)
    wide = bead_box(home + "/A.icasm")
    beads = snapshot(home + "/Welds")
    set_width(home + "/M.icpart", 1200)
    before = snapshot(home)
    narrow = bead_box(home + "/A.icasm")
    check("a bead follows the skeleton (MF-15)",
          near(wide[3] - narrow[3], 75, .2), (wide, narrow))
    check("looking writes no file (MF-15)", snapshot(home) == before)
    set_width(home + "/M.icpart", 1350)
    check("and the bead is back where it was (MF-15)",
          bead_box(home + "/A.icasm") == wide)
    copy = home + "/copy"
    os.makedirs(copy)
    for path in glob.glob(home + "/*.ic*"):
        shutil.copy(path, copy)
    set_width(copy + "/M.icpart", 1200)
    doc = h.call("open_document", {"path": copy + "/A.icasm"})["doc"]
    call("save_document", doc=doc)
    call("close_document", doc=doc)
    check("a saved copy has beads of its own (MF-15)",
          os.path.isdir(copy + "/Welds")
          and snapshot(home + "/Welds") == beads)

    # an open part, its mirrored copy and the weights after the skeleton
    m = part([parameter("W", 100), parameter("H", 10)]
             + extrude("Z", [rect(5, 5)], 5), "l/M.icpart")
    c = part([{"op": "parameter", "link": WORK + "/l/M.icpart",
               "names": ["W", "H"]}]
             + extrude("Pl", [rect("W", 50)], "H") + [
                 sketch("c", [rect(10, 10, (20, 10))]),
                 {"op": "extrude", "sketch": "$c", "distance": 5,
                  "operation": "cut"}, STEEL], "l/C.icpart")
    a = assembly("l/A.icasm", [put("l/C.icpart", "C")])
    tool(a, "mirror", components=["C:1"], normal="X")
    call("save_document", doc=a)
    call("properties", doc=m, parameters={"W": 200})
    call("save_document", doc=m)
    check("status says what is behind its skeleton (MF-3)",
          "behind" in str(call("status", project=True)))
    got = call("inspect", doc=c)
    check("an open part catches up with its skeleton and says so (MF-3)",
          near(got.get("volume"), 99500) and got.get("brought_up_to_date"),
          got)
    call("assembly_check", doc=a)
    check("a mirrored part follows its original (MF-12)",
          near(volume(a), 199000), volume(a))
    rows = call("bom", doc=a)["flat"]
    check("the parts list has the new weight (MF-11)", near(
        sum(r["mass_g"] * r["qty"] for r in rows), 199 * 7.85, 1), rows)
    call("properties", doc=m, parameters={"Width": 300}, remove=["W"])
    call("save_document", doc=m)
    call("close_document", doc=c, discard=True)
    c = h.call("open_document", {"path": WORK + "/l/C.icpart"})["doc"]
    for command, doc in (("self_check", c), ("assembly_check", a)):
        got = call(command, doc=doc)
        check("%s finds a broken parameter link (MF-4)" % command,
              got.get("ok") is False or any(
                  "parameter" in str(f) for f in got.get("findings", [])),
              got)

    part(extrude("B", [rect(20, 20)], 10), "b.icpart")
    a = assembly("pat.icasm", [put("b.icpart", "B")])
    call("properties", doc=a, parameters={"N": 4})
    tool(a, "pattern", components=["B:1"], kind="rect", direction="+X",
         count="N", spacing=80)
    was = len(occurrences(a))
    call("properties", doc=a, parameters={"N": 6})
    check("a pattern's count follows an expression (MF-6)",
          (was, len(occurrences(a))) == (4, 6))

    part(extrude("B", [rect(10, 10)], 10), "box.icpart")
    a = assembly("mea.icasm", [put("box.icpart", "P")])
    got = call("measure", doc=a, a="P:1", b=[0, 0, 50])
    check("a component is measured to a point (MF-13)",
          "error" not in got and "40" in str(got), got)

    part(extrude("T", [circle(406), circle(374)], 100), "tube.icpart")
    part(extrude("D", [circle(374), circle(60)], 12), "disc.icpart")
    lengths = []
    for turn in ((0, 0, 0), (0, 0, 180), (180, 0, 0), (0, 0, 37)):
        a = assembly("round.icasm", [put("tube.icpart", "A"),
                                     put("disc.icpart", "B", (0, 0, 40),
                                         turn)])
        tool(a, "weld", components=["A:1", "B:1"], throat=5)
        got = tool(a, "weld_report")
        lengths.append(round(float(got.get("result", got)["length"])))
    check("a round weld is as long whichever way the part is turned "
          "(MF-14)", len(set(lengths)) == 1, lengths)

    part(extrude("P", [rect(60, 60)], 10) + [STEEL], "pl.icpart")
    a = assembly("wm.icasm", [put("pl.icpart", "A"), put(
        "pl.icpart", "B", (0, 5, 10), (90, 0, 0))])
    plain = call("inspect", doc=a)["mass_g"]
    tool(a, "weld", components=["A:1", "B:1"], throat=4)
    call("save_document", doc=a)
    check("inspect weighs the beads too (MF-23)",
          call("inspect", doc=a)["mass_g"] > plain + 5)
    top = assembly("wt.icasm", [put("wm.icasm", "S")])
    got = tool(top, "weld_report")
    check("a top assembly reports the beads inside it (MF-24)",
          float(got.get("result", got)["length"]) > 100, got)

    part(extrude("P", [rect(20, 20)], 10), "one.icpart")
    part(extrude("P", [rect(20, 20, (50, 0))], 10), "two.icpart")
    a = assembly("rep.icasm", [
        put("one.icpart", "Base"),
        put("one.icpart", "X", grounded=False)] + [
        {"constrain": {"kind": "flush", "a": "Base:1/origin." + q,
                       "b": "X:1/origin." + q,
                       **({"offset": 100} if q == "XY" else {})}}
        for q in ("XY", "XZ", "YZ")])
    was = occurrences(a)[-1]["position"]
    tool(a, "replace", component="X:1", file=WORK + "/two.icpart")
    now = occurrences(a)[-1]["position"]
    check("replace leaves an origin constraint on the origin (MF-19)",
          all(near(x, y, .01) for x, y in zip(was, now)), (was, now))

    part(extrude("B", [rect(10, 10)], 100), "arm.icpart")
    a = assembly("sw.icasm", [
        put("arm.icpart", "Base", (200, 0, 0)),
        put("arm.icpart", "Arm", grounded=False),
        {"constrain": {"kind": "insert", "a": "Base:1/origin.X",
                       "b": "Arm:1/origin.X"}},
        {"constrain": {"kind": "angle", "a": "Base:1/origin.XY",
                       "b": "Arm:1/origin.XY", "angle": 0, "name": "Turn",
                       "about": "Base:1/origin.X"}}])
    got = tool(a, "check", check="sweep", constraint="Turn", start=0, end=90,
               steps=2)
    check("a sweep that starts in a clash says so (MF-18)",
          got.get("faults") and "already" in str(got.get("lines")), got)

    # bolts taken apart: head and washer one way, nut and washer the other
    plates = []
    for thick in (12, 10):
        plates.append("e%d.icpart" % thick)
        part(extrude("P", [rect(100, 60)], thick) + [
            sketch("h", [circle(13.5, (-30, 0)), circle(13.5, (30, 0))]),
            {"op": "hole", "sketch": "$h", "diameter": 13.5, "through": True,
             "flip": True}], plates[-1])
    a = assembly("ex.icasm", [put(plates[0], "A"),
                              put(plates[1], "B", (0, 0, 12))])
    ports = call("ports", doc=a, component="B:1").get("ports") \
        or tool(a, "ports", component="B:1")["ports"]
    port = next((p for p in ports if (p.get("facing") or p.get("direction")
                                      or [0, 0, 0])[2] > .5), ports[0])
    tool(a, "insert_fasteners", component="B:1", size="M12",
         port=port.get("name") or port.get("port"))
    moves = call("explode", doc=a, action="auto")["exploded_view"]["moves"]
    way = {}
    for move in moves:
        for name in move["components"]:
            way.setdefault(name.split(":")[0], set()).add(
                round(move["direction"][2]))
    screw = next((w for n, w in way.items() if "4762" in n), None)
    nut = next((w for n, w in way.items() if "4032" in n), None)
    check("a screw and its nut come out opposite ways (MF-2)",
          screw and nut and len(screw) == len(nut) == 1 and screw != nut
          and way.get("ISO 7089 M12") == screw | nut, moves)

    a = assembly("fit.icasm", [put(plates[0], "P")])
    call("library_search", text="hex head bolt M12 x 60 long", place=1,
         doc=a)
    bolt = occurrences(a)[-1]["name"]
    got = tool(a, "fit", component=bolt, onto="P:1")
    check("an M12 bolt fits its 13.5 hole (MF-10)",
          bolt != "P:1" and "error" not in got, got)

    # names all the way down, in both kinds of file
    part(extrude("B", [rect(10, 10)], 10), "n/Pin.icpart")
    part(extrude("B", [rect(20, 10)], 10), "n/Leaf.icpart")
    assembly("n/Hinge.icasm", [put("n/Pin.icpart", "Pin"),
                               put("n/Leaf.icpart", "Leaf", (40, 0, 0))])
    assembly("n/Door.icasm", [put("n/Hinge.icasm", "Hinge"),
                              put("n/Hinge.icasm", "Hinge", (0, 90, 0))])
    a = assembly("n/Top.icasm", [put("n/Door.icasm", "Door"),
                                 put("n/Pin.icpart", "Pin", (0, -90, 0))])
    want = ["Door:1/Hinge:1/Leaf:1", "Door:1/Hinge:1/Pin:1",
            "Door:1/Hinge:2/Leaf:1", "Door:1/Hinge:2/Pin:1", "Pin:1"]
    call("export", doc=a, path=WORK + "/n/a.glb")
    with open(WORK + "/n/a.glb", "rb") as f:
        raw = f.read()
    scene = json.loads(raw[20:20 + struct.unpack("<I", raw[12:16])[0]])
    names = [n["name"] for n in scene["nodes"] if "mesh" in n]
    check("a GLB names the parts inside a group (MF-33)",
          sorted(names) == want, names)
    call("export", doc=a, path=WORK + "/n/a.step")
    with open(WORK + "/n/a.step", errors="replace") as f:
        text = f.read()
    names = re.findall(
        r"NEXT_ASSEMBLY_USAGE_OCCURRENCE\('[^']*','([^']*)'", text)
    check("and so does a STEP (MF-25)", sorted(names) == want, names)
    check("whose products have the files' names (MF-25)",
          {"Pin", "Leaf"} <= set(re.findall(r"PRODUCT\('([^']*)'", text)))


# --------------------------------------------------------------- drawings


def drawings():
    # a bend in a hollow hose was drawn as a whole ellipse
    ends = [[-195, -38, 762], [120, -38, 762], [290, -155, 726.039000519],
            [495, -155, 726.039000519]]
    part([sketch("p", [circle(28), circle(19)], ends[0], (1, 0, 0),
                 (0, 0, 1)),
          {"op": "sketch3d", "id": "r",
           "curves": [{"line": ends, "bend": 245}]},
          {"op": "sweep", "sketch": "$p", "path_id": "$r"}], "hose.icpart")
    for side, wide, high in (("back", 690, 64), ("left", 145, 64),
                             ("front", 690, 64)):
        doc = h.call("drawing_create", {"source": WORK + "/hose.icpart",
                                        "size": "A3"})["doc"]
        view = call("drawing_base_view", doc=doc, orientation=side,
                    scale="1:5", at=[150, 180], display="visible")
        extent = view.get("view", {}).get("extent_mm") or [0, 0]
        check("a hose from the %s is its own size (MF-30)" % side,
              near(extent[0], wide, 1.5) and near(extent[1], high, 1.5),
              extent)

    part(extrude("P", [rect(80, 50)], 8), "P1.icpart")
    part(extrude("P", [rect(80, 8)], 40), "P2.icpart")
    a = assembly("We.icasm", [put("P1.icpart"),
                              put("P2.icpart", None, (0, 0, 8))])
    tool(a, "weld", components=["P1:1", "P2:1"], throat=4)
    call("save_document", doc=a)
    doc = h.call("drawing_create", {"source": WORK + "/We.icasm",
                                    "size": "A4"})["doc"]
    call("drawing_base_view", doc=doc, orientation="iso", scale="1:1",
         at=[215, 75], display="visible")
    call("drawing_parts_list", doc=doc, balloons=True)
    sheet = h.workspace.get(doc).document.active()
    balloons = [n for n in sheet.annotations if "alloon" in str(n.kind)]
    check("a weld bead gets no balloon (MF-27)", len(balloons) == 2,
          [vars(b) for b in balloons])
    got = call("drawing_tool", action="check_layout", doc=doc)
    check("the layout check sees a parts list over a view (MF-28)",
          "parts list" in str(got).lower() and got.get("overlaps"), got)

    # a title in its box, on a preview too: bold grew a pixel a letter
    from inventcraft.bridge.drawing_ops import qt_application
    qt_application()
    from PySide6 import QtGui
    from inventcraft.ui import sheetpaint
    text = "Housing, welded with bolted parts"
    room = 102.0
    for dpi in (33, 66, 200):
        scale = dpi / 25.4
        height = min(6.4, 6.4 * room
                     / (sheetpaint.text_width(text, 6.4, True) * 1.04))
        picture = QtGui.QImage(int(160 * scale), int(20 * scale),
                               QtGui.QImage.Format.Format_RGB32)
        picture.fill(QtGui.QColor("white"))
        painter = QtGui.QPainter(picture)
        painter.setFont(QtGui.QFont(sheetpaint.drawing_font()))
        painter.setPen(QtGui.QColor("black"))

        class Layout:
            pass
        layout = Layout()
        layout.scale = scale
        layout.to_device = lambda x, y: (x * scale, (20 - y) * scale)
        sheetpaint._text(painter, layout, text, 0, 6, height, bold=True)
        painter.end()
        last = max(x for x in range(picture.width())
                   for y in range(picture.height())
                   if QtGui.QColor(picture.pixel(x, y)).lightness() < 128)
        check("a long title keeps to its box at %d dpi (MF-32)" % dpi,
              last / scale <= room + max(0.5, 2 / scale), last / scale)


if __name__ == "__main__":
    PARTS = {"parts": parts, "files": files, "drawings": drawings}
    for one in [n for n in sys.argv[1:] if n in PARTS] or list(PARTS):
        PARTS[one]()
    print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
    sys.exit(1 if FAILS else 0)
