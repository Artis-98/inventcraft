"""0.6.0 Batch 1, projects and files: the project's up axis, units and own
templates, Pack and Go, git's textconv, revision names and Compare, and
the edge loop a double click picks."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from inventcraft.bridge.host import InProcessHost                       # noqa: E402
from inventcraft.core import (compare, fileformat, history, kernel,     # noqa: E402
                        packandgo, project, templates)

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch1_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


h = InProcessHost()

# ==========================================================================
print("1 the project's up axis")
p = project.Project.create("Job", os.path.join(WORK, "job"))
check("Z up to start with", p.up == "Z")
p.up = "Y"
p.units = "in"
p.save()
again = project.Project.load(p.path)
check("Y up and inches are kept in the project file",
      again.up == "Y" and again.units == "in", (again.up, again.units))
setup = project.view_for_up("Y")
check("Y up: Top along +Y, Front facing +Z",
      setup.top == (0.0, 1.0, 0.0) and setup.front == (0.0, 0.0, 1.0))
d = h.call("new_document", {"up": "Y"})
check("an agent's new part can stand Y up", d.get("up") == "Y", d)
try:
    h.call("new_document", {"up": "X"})
    bad = False
except Exception:
    bad = True
check("up=X is refused", bad)

# ==========================================================================
print("2 a project's own templates")
own = templates.project_folder(os.path.dirname(p.path))
os.makedirs(own, exist_ok=True)
t = h.call("new_document")["doc"]
h.call("save_document", {"doc": t,
                         "path": os.path.join(own, "Client part (in).icpart")})
found = templates.of_type(fileformat.PART, os.path.dirname(p.path))
check("the project's part template is offered",
      any(x.name == "Client part (in)" for x in found),
      [x.name for x in found])
check("and is the one New Part starts from in inches",
      templates.default_for(fileformat.PART, "in",
                            os.path.dirname(p.path)).name
      == "Client part (in)")

# ==========================================================================
print("3 Pack and Go")
cart = os.path.join(WORK, "cart")
shutil.copytree(os.path.join(REPO, "examples", "weld-cart"), cart)
asm = os.path.join(cart, "Welding Cart.icasm")
report = packandgo.collect(asm)
check("the whole cart is found, nothing missing",
      len(report.files) > 20 and not report.missing, report.summary())
zip_path = os.path.join(WORK, "cart.zip")
answer = h.call("pack_and_go", {"file": asm, "path": zip_path})
names = zipfile.ZipFile(zip_path).namelist()
check("the zip holds them all, laid out as on disk",
      "Welding Cart.icasm" in names and len(names) == len(report.files) + 1,
      len(names))
out = os.path.join(WORK, "unpacked")
zipfile.ZipFile(zip_path).extractall(out)
moved = h.call("open_document",
               {"path": os.path.join(out, "Welding Cart.icasm")})
check_ = h.call("assembly_check", {"doc": moved["doc"]})
check("unpacked somewhere else it opens with every part found",
      "0 failed" in check_.get("summary", ""), check_.get("summary"))
try:
    h.call("pack_and_go", {"file": asm, "path": zip_path})
    refused = False
except Exception:
    refused = True
check("an existing zip is not replaced unasked", refused)

# ==========================================================================
print("4 git: a document as text")
part = os.path.join(cart, "Caster Plate.icpart")
text = fileformat.text_dump(part)
check("the data comes out as readable JSON",
      "=== geometry.json" in text and '"features"' in text)
check("the save time is left out",
      '"modified"' not in text.split("=== geometry.json")[0])
repo = os.path.join(WORK, "repo")
os.makedirs(repo)
subprocess.run(["git", "init", "-q", repo])
lines = project.make_git_friendly(repo)
attributes = open(os.path.join(repo, ".gitattributes")).read()
check(".gitattributes names the InventCraft files",
      "*.icpart diff=inventcraft" in attributes)
command = subprocess.run(
    ["git", "-C", repo, "config", "diff.inventcraft.textconv"],
    capture_output=True, text=True).stdout.strip()
check("and the repository knows how to read them",
      command.endswith("--textconv"), command)

# ==========================================================================
print("7 revision names and Compare")
doc = h.call("new_document")["doc"]
h.call("build", {"doc": doc, "ops": [
    {"op": "parameter", "name": "w", "value": 40},
    {"op": "sketch", "name": "S", "plane": "XY",
     "entities": [{"rect": {"center": [0, 0], "size": ["w", 20]}}]},
    {"op": "extrude", "name": "Block", "sketch": "S", "distance": 10}]})
path = os.path.join(WORK, "block.icpart")
h.call("save_document", {"doc": doc, "path": path})
first = history.check_in(path, "first")
named = h.call("branch", {"doc": doc, "action": "label", "name": "Rev A"})
check("the latest version is named Rev A",
      named["version"]["label"] == "Rev A", named)
h.call("properties", {"doc": doc, "parameters": {"w": "60"}})
h.call("save_document", {"doc": doc})
result = compare.compare_version(path, first.id)
lines = result.lines()
check("Compare names the parameter that moved",
      any("w: 40 -> 60" in line for line in lines), lines)
check("and how the solid changed",
      any(line.startswith("Volume 8000 -> 12000") for line in lines), lines)
check("a file against itself is no change",
      compare.compare(path, path).lines() == ["No change."])

# ==========================================================================
print("168 the loop a double click on an edge picks")
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox                   # noqa: E402
from OCP.TopAbs import TopAbs_EDGE                                # noqa: E402

box = BRepPrimAPI_MakeBox(40, 30, 20).Shape()
edge = kernel.explore(box, TopAbs_EDGE)[0]
check("an edge of a box: the four round its face",
      len(kernel.edge_loop(box, edge)) == 4)

# ==========================================================================
print("8 settings per version")
import json as _json                                              # noqa: E402

import inventcraft                                                      # noqa: E402
from inventcraft.core import prefs                                      # noqa: E402

cfg = os.path.join(WORK, "cfg")
os.makedirs(cfg)
os.environ["INVENTCRAFT_CONFIG_DIR"] = cfg
running = inventcraft.__version__
try:
    shared = os.path.join(cfg, "preferences.json")
    with open(shared, "w") as fh:
        _json.dump({"name": "Old", "units": "in"}, fh)
    inventcraft.__version__ = "0.6.0"
    newer = prefs.load()
    check("a newer version reads what the older one wrote",
          newer.name == "Old" and newer.units == "in")
    check("and keeps it as the older version's own copy",
          os.path.exists(os.path.join(cfg, "preferences-0.5.json")))
    newer.name = "New"
    newer.save()
    inventcraft.__version__ = "0.5.5"
    older = prefs.load()
    check("going back, the older one finds its own settings",
          older.name == "Old", older.name)
    older.save()
    with open(shared) as fh:
        check("and never writes over the newer one's",
              _json.load(fh)["name"] == "New")
finally:
    inventcraft.__version__ = running
    os.environ.pop("INVENTCRAFT_CONFIG_DIR", None)

# ==========================================================================
print("160 an assembly as a URDF robot")
from inventcraft.core import urdf                                       # noqa: E402
from inventcraft.core.assembly import AssemblyDocument                  # noqa: E402

cart_doc = AssemblyDocument.load(asm)
cart_doc.rebuild(os.path.dirname(asm))
robot = os.path.join(WORK, "robot", "cart.urdf")
os.makedirs(os.path.dirname(robot))
done = urdf.export(cart_doc, robot)
import xml.dom.minidom as _xml                                    # noqa: E402

parsed = _xml.parse(robot)
links = parsed.getElementsByTagName("link")
check("a link per component, and the base",
      len(links) == done["links"] and done["links"] > 10, done)
check("its meshes beside it",
      len(os.listdir(os.path.join(WORK, "robot", "meshes")))
      == done["meshes"])
masses = [float(m.getAttribute("value"))
          for m in parsed.getElementsByTagName("mass")]
check("every link weighs something", all(m > 0 for m in masses), masses[:4])

# ==========================================================================
print("161 a KiCad board")
from inventcraft.core import kicad                                      # noqa: E402

pcb = os.path.join(WORK, "board.kicad_pcb")
with open(pcb, "w") as fh:
    fh.write("""(kicad_pcb (version 20240108) (generator "pcbnew")
  (general (thickness 1.2))
  (gr_rect (start 0 0) (end 50 30) (layer "Edge.Cuts") (width 0.1))
  (gr_circle (center 25 15) (end 29 15) (layer "Edge.Cuts") (width 0.1))
  (footprint "MountingHole:MountingHole_3.2mm_M3" (layer "F.Cu") (at 4 4)
    (pad "" np_thru_hole circle (at 0 0) (size 3.2 3.2) (drill 3.2)
      (layers "*.Cu")))
  (footprint "Resistor_THT:R_Axial" (layer "F.Cu") (at 40 20)
    (pad "1" thru_hole circle (at 0 0) (size 1.6 1.6) (drill 0.8)
      (layers "*.Cu")))
)""")
board = kicad.read(pcb)
check("thickness from the board", board.thickness == 1.2)
check("the mounting hole, not the resistor's leg",
      len(board.holes) == 1 and board.holes[0].diameter == 3.2,
      board.holes)
check("Y flipped, as KiCad's 3D view has it",
      abs(board.holes[0].y + 4.0) < 1e-9, board.holes[0])
solid = kicad.board_shape(pcb)
expected = (50 * 30 - 3.14159265 * 16 - 3.14159265 * 1.6 ** 2) * 1.2
check("the board, its cut-out and its hole",
      abs(kernel.volume(solid) - expected) < 0.5,
      (kernel.volume(solid), expected))

# ==========================================================================
print("162 a vendor model's outside only")
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder              # noqa: E402
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt                         # noqa: E402

can = BRepPrimAPI_MakeBox(42, 42, 40).Shape()
inside = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(21, 21, 5),
                                         gp_Dir(0, 0, 1)), 10, 30).Shape()
shaft = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(21, 21, 40),
                                        gp_Dir(0, 0, 1)), 2.5, 24).Shape()
_shape, kept, dropped = kernel.simplify_outside(
    kernel.compound([can, inside, shaft]))
check("the can and the shaft stay, the winding inside goes",
      (kept, dropped) == (2, 1), (kept, dropped))

# ==========================================================================
print("163 who made a STEP file, and standing it up")
from inventcraft.core import stepimport                                 # noqa: E402
from inventcraft.core.document import Document                          # noqa: E402
from inventcraft.core.features import ImportFeature                     # noqa: E402

tall = os.path.join(WORK, "tall.step")
fileio_path = tall
from inventcraft.core import fileio                                     # noqa: E402

fileio.write_shape(BRepPrimAPI_MakeBox(10, 50, 20).Shape(), tall)
with open(tall, encoding="latin-1") as fh:
    text = fh.read()
text = text.replace("'Open CASCADE STEP processor", "'SolidWorks 2024", 1)
with open(tall, "w", encoding="latin-1", newline="") as fh:
    fh.write(text)
check("a SolidWorks file is known to stand Y up",
      stepimport.made_y_up(tall) == "SolidWorks")
part_doc = Document()
feature = ImportFeature()
feature.path = tall
feature.up_from = "Y"
feature.operation = "new"
part_doc.add_feature(feature)
part_doc.rebuild()
box = kernel.bounding_box(part_doc.shape)
check("stood up, its 50 mm height is along Z",
      abs((box[5] - box[2]) - 50) < 1e-6, box)

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
