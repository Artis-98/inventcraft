"""Part families in the library: found, placed, resized, listed in the
BOM, made by the user and by an agent, and left out when they are wrong
(core/families.py, standard_parts.py, libsearch.py, bridge)."""
import json
import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge.errors import BridgeError  # noqa: E402
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import (bom, families, kernel, libsearch,  # noqa: E402
                              prefs, standard_parts as sp)
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_famlib_")
MINE = os.path.join(WORK, "My Library")
os.makedirs(MINE)
# in this run only: nothing here saves the settings
prefs.prefs().library_folders = [MINE]


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


def refused(what, *args, **kw):
    try:
        what(*args, **kw)
    except (KeyError, ValueError, BridgeError) as exc:
        return str(exc) + " " + " ".join(getattr(exc, "hints", []) or [])
    return ""


def size_of(shape):
    b = kernel.exact_bounding_box(shape)
    return [round(b[i + 3] - b[i], 4) for i in range(3)]


host = InProcessHost()


def ram_in(doc):
    return next(o.name for o in host.workspace.get(doc).document.occurrences
                if o.name.startswith("Test Ram"))


ram = host.call("new_document")["doc"]
made = host.call("build", {"doc": ram, "ops": [
    {"op": "parameter", "name": "bore", "value": 32},
    {"op": "parameter", "name": "stroke", "value": 50},
    {"op": "sketch", "id": "s1", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": ["bore + 15", "bore + 15"]}}]},
    {"op": "extrude", "id": "e1", "sketch": "$s1", "distance": "stroke + 40",
     "name": "Barrel"},
    {"op": "sketch", "id": "s2", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": ["bore + 60", "20"]}}]},
    {"op": "extrude", "id": "e2", "sketch": "$s2", "distance": 5,
     "name": "Foot"}]})
check("the backbone builds", made["ok"], made)
RAM = os.path.join(WORK, "Ram.icpart")
host.call("save_document", {"doc": ram, "path": RAM})

TABLE = """# name: Test Ram
# category: Pneumatics/Rams
# keywords: actuator
# choose: bore, mounting
# free: stroke 10 most 5
size,bore,mounting,most,on:Foot,prop:Stock Number
32 plain,32,plain,500,0,RAM-0032
32 foot,32,foot,400,1,RAM-0132
40 plain,40,plain,500,0,RAM-0040
"""

print("filed by an agent")
said = refused(host.call, "library", {
    "action": "add_family", "doc": ram, "folder": MINE,
    "table": TABLE.replace("RAM-0132", "RAM-0032")})
check("two order numbers alike are refused, in words",
      "same order number" in said, said)
said = refused(host.call, "library", {
    "action": "add_family", "doc": ram, "folder": MINE,
    "table": TABLE.replace("40 plain,40", "40 plain,-15")})
check("a size that does not build is named", "40 plain" in said, said)
said = refused(host.call, "library", {
    "action": "add_family", "doc": ram, "folder": MINE,
    "table": TABLE.replace("on:Foot", "on:Leg")})
check("a feature that is not there is named", "Leg" in said, said)
check("nothing was filed for any of them", not families.library(True)
      or all(not f.own for f in families.library()))
got = host.call("library", {"action": "add_family", "doc": ram,
                            "folder": MINE, "table": TABLE})
check("a right one is filed", got["in_library"] and got["sizes"] == 3, got)
FID = got["family"]
check("its part beside its table", os.path.exists(got["part"])
      and os.path.splitext(got["part"])[0]
      == os.path.splitext(got["table"])[0]
      and os.path.dirname(got["part"]) == os.path.join(
          MINE, "Pneumatics", "Rams"), got)
got = host.call("library", {"action": "add_family", "doc": ram,
                            "folder": MINE, "table": TABLE})
check("filed again it is the same one", got["family"] == FID
      and len([f for f in families.library(True) if f.own]) == 1, got)

print("asked about")
got = host.call("library_family", {})
check("the families are listed", FID in [f["family"] for f in
                                         got["families"]], got)
got = host.call("library_family", {"family": FID, "choose": {"bore": 32}})
check("its columns, free values and sizes", got["total"] == 2
      and got["free"][0]["name"] == "stroke"
      and got["order_number"] == "prop:Stock Number", got)

print("found by words")
hits = libsearch.search("RAM-0132")
check("by the order number", hits and hits[0].spec["size"] == "32 foot"
      and len([h for h in hits if h.family == FID]) == 1,
      [h.description for h in hits[:4]])
hits = libsearch.search("test ram bore 32 stroke 98 foot")
check("by name, columns and a word of a column, the stroke to the next "
      "step", hits and hits[0].spec == {
          "family": FID, "size": "32 foot", "values": {"stroke": 100.0}},
      hits[:2])
check("a bore there is none of finds none", not [
    h for h in libsearch.search("test ram bore 33") if h.family == FID])
check("by its other words", any(h.family == FID for h in
                                libsearch.search("actuator")))
check("the backbone is not a part of its own there", not [
    h for h in libsearch.search("test ram") if h.path])

print("placed")
asm = host.call("new_document", {"type": "assembly"})["doc"]
check("an assembly not saved yet is asked to be", "save" in refused(
    host.call, "library_family", {"family": FID, "size": "32 foot",
                                  "place": True, "doc": asm}))
ASM = os.path.join(WORK, "Machine.icasm")
host.call("save_document", {"doc": asm, "path": ASM})
start = time.time()
got = host.call("library_family", {
    "family": FID, "size": "32 foot", "values": {"stroke": 100},
    "place": True, "doc": asm})
took = time.time() - start
print("        placed in %.2f s" % took)
name = got["placed"]["occurrence"]["name"]
path = os.path.join(WORK, "Library", "Test Ram 32 foot x 100.icpart")
check("a size with its stroke is a part in the Library folder",
      os.path.exists(path), os.listdir(os.path.join(WORK, "Library")))
one = Document.load(path)
check("of the right size", size_of(one.shape) == [92.0, 47.0, 140.0],
      size_of(one.shape))
check("with its order number, part number and description",
      one.properties["Stock Number"] == "RAM-0132"
      and one.properties["Part Number"] == "Test Ram 32 foot x 100"
      and one.properties["Description"] == "Test Ram 32 foot x 100",
      one.properties)
check("out of the limits is refused", "10 to 400" in refused(
    host.call, "library_family", {"family": FID, "size": "32 foot",
                                  "values": {"stroke": 450},
                                  "place": True, "doc": asm}))

print("Change Size keeps what holds it")
host.call("new_document", {"name": "slab"})
host.call("build", {"ops": [
    {"op": "sketch", "id": "s", "plane": "XY", "entities": [
        {"rect": {"center": [0, 0], "size": [80, 80]}}]},
    {"op": "extrude", "sketch": "$s", "distance": 10, "name": "Slab"}]})
SLAB = os.path.join(WORK, "Slab.icpart")
host.call("save_document", {"path": SLAB})
host.call("place_component", {"doc": asm, "file": SLAB, "name": "Slab"})
for a, b in (("Barrel.end", "Slab.start"),):
    got = host.call("constrain", {"doc": asm, "kind": "mate",
                                  "a": "%s/%s" % (name, a),
                                  "b": "Slab:1/%s" % b})
got = host.call("library_family", {"component": name, "size": "40 plain",
                                   "doc": asm})
check("the stroke stays as it was", got["spec"] == {
    "family": FID, "size": "40 plain", "values": {"stroke": 100.0}}, got)
check("nothing it holds by is lost", got["lost"] == 0 and got["kept"] == 1,
      (got.get("kept"), got.get("lost")))
state = host.call("assembly_check", {"doc": asm})
check("and no constraint fails", not any(
    "fail" in str(p).lower() for p in state.get("problems", [])), state)
got = host.call("library_family", {"component": ram_in(asm),
                                   "values": {"stroke": 200}, "doc": asm})
doc = host.workspace.get(asm).document
slab = next(o for o in doc.occurrences if o.name.startswith("Slab"))
check("a longer stroke carries what sits on its end",
      abs(kernel.bounding_box(slab.placed())[2] - 240.0) < 0.01,
      kernel.bounding_box(slab.placed()))
host.call("save_document", {"doc": asm})

print("in the parts list")
doc = AssemblyDocument.load(ASM)
doc.rebuild()
rows = bom.rows_for(doc, doc.base_dir)
check("the order number is a column of it", any(
    r.value("prop:Stock Number") == "RAM-0040" for r in rows),
    [r.value("prop:Stock Number") for r in rows])

print("the table changed since")
fam = families.find(FID)
spec = sp.spec(FID, "40 plain", values={"stroke": 200})
lib = os.path.join(WORK, "Library")
path = sp.write_part(spec, lib)
stamp = os.path.getmtime(path)
check("the same size again is the same file, not written again",
      sp.write_part(spec, lib) == path
      and os.path.getmtime(path) == stamp)
with open(fam.path, encoding="utf-8") as fp:
    text = fp.read()
with open(fam.path, "w", encoding="utf-8") as fp:
    fp.write(text.replace("40 plain,40", "40 plain,42"))
families.library(True)
check("a row changed is told", sp.outdated(path, spec)
      and not sp.outdated(os.path.join(
          lib, "Test Ram 32 foot x 100.icpart"),
          sp.spec(FID, "32 foot", values={"stroke": 100})))
sp.write_part(spec, lib)
check("and the size is made afresh under its name",
      size_of(Document.load(path).shape)[0] == 57.0)
other = Document.load(SLAB)
other.save(os.path.join(lib, "Test Ram 40 plain x 10.icpart"))
path = sp.write_part(sp.spec(FID, "40 plain"), lib)
check("a file of that name that is something else is left alone",
      path.endswith("(2).icpart") and "Slab" in [
          f.name for f in Document.load(os.path.join(
              lib, "Test Ram 40 plain x 10.icpart")).features], path)

print("wrong ones are left out, and say why")


def put(name, text, part=True):
    with open(os.path.join(MINE, name + ".csv"), "w",
              encoding="utf-8") as fp:
        fp.write(text)
    if part:
        with open(RAM, "rb") as src, open(os.path.join(
                MINE, name + ".icpart"), "wb") as dst:
            dst.write(src.read())


put("nosize", "# choose: bore\nbore,x\n1,2\n")
put("nopart", "size,bore\n1,2\n", part=False)
put("alike", "size,bore\n1,2\n1,3\n")
put("empty", "size,bore\n")
put("sameid", "# id: %s\nsize,bore\n1,20\n" % FID)
put("other", "name,qty\nbolt,2\n", part=False)
with open(os.path.join(MINE, "garbage.csv"), "wb") as fp:
    fp.write(b"\xff\xfe\x00size,\x00\x01")
ids = [f.id for f in sp.families(fresh=True)]
why = {os.path.basename(p): w for p, w in families.left_out.items()}
check("the library is still there", FID in ids and "iso-4762" in ids)
check("each with its reason", set(why) == {
    "nosize.csv", "nopart.csv", "alike.csv", "empty.csv", "sameid.csv"}, why)
check("the missing part is named", "nopart.icpart" in why["nopart.csv"]
      and "missing" in why["nopart.csv"], why)
check("a table that is nothing to do with it is not mentioned",
      "other.csv" not in why)
check("the agent is told as well", len(host.call(
    "library_family", {}).get("left_out", [])) == 5)
check("every family InventCraft comes with is in the library", not [
    p for p in families.left_out if "stdlib" in p], families.left_out)

print("when the family is gone")
prefs.prefs().library_folders = []
families.library(True)
path = os.path.join(lib, "Test Ram 32 foot x 100.icpart")
gone = Document.load(path)
check("its part opens as any other", gone.last_report.ok
      and size_of(gone.shape) == [92.0, 47.0, 140.0])
check("and still knows what it is", gone.standard_part["family"] == FID)
gone.save(path)
check("saved, it keeps that", Document.load(
    path, build=False).standard_part["size"] == "32 foot")
said = refused(host.call, "library_family", {
    "component": ram_in(asm), "size": "32 foot", "doc": asm})
check("Change Size says so and leaves the part", "stays" in said, said)
doc = AssemblyDocument.load(ASM)
doc.rebuild()
check("the assembly opens whole", not doc.last_report.missing
      and all(o.shape is not None for o in doc.occurrences))
index = json.load(open(os.path.join(MINE, "library.json"), encoding="utf-8"))
check("library.json lists it beside the parts", len(index["families"]) == 1)

from inventcraft.core import libsearch  # noqa: E402
check("a category stays inside the library folder", [
    libsearch.shelf(c) for c in ("../../x", "C:\\y", "", "Air/ Rams ")]
    == ["x", "C-/y", "My Parts", "Air/Rams"], libsearch.shelf("../../x"))

print("found by what is needed, as any other part is")


def first(text):
    return libsearch.search(text, limit=300)


found = first("a bearing for a 25 mm shaft under 50 OD")
check("the usual bearings first, and no family that does not fit",
      found[0].family.startswith(("din-625", "iso-15-"))
      and {h.spec["size"] for h in found
           if h.family == "linear-ball-bearing"} == {"25 mm"}
      and not [h for h in found if h.family == "iso-8139-rod-eye"],
      [h.description for h in found[:5]])
check("a rod end by its thread", first("M10 rod end")[0].spec["size"]
      == "M10x1.25" and not [h for h in first("M8 rod end")
                             if h.family == "iso-8139-rod-eye"])
found = first("sprocket 20 teeth for a 25 mm shaft")
check("a sprocket by its teeth, bored for the shaft", found and all(
    h.spec["size"].endswith("x 20") and h.spec["values"] == {"bore": 25.0}
    for h in found if h.family == "sprocket-iso-606")
      and found[0].family == "sprocket-iso-606", found[:2])
check("a key by the shafts it is for", {
    h.spec["size"] for h in first("key for a 20 mm shaft")
    if h.family == "parallel-key-iso-773"} == {"A 6x6", "B 6x6"})
check("a rail as long as asked",
      first("din rail 500 long")[0].spec["values"] == {"length": 500.0})

print("\n%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
