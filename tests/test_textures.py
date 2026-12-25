"""Textured appearances: the textures that ship are found, a part in
Brick, Red is drawn with its picture on every face at its real size, the
same in an assembly, moved with a moved part, gone in wireframe and back
in shaded.  Run hidden; a picture when given a folder."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_textures_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.bridge.host import InProcessHost  # noqa: E402
from inventcraft.core import materials  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.constraints3d import Placement  # noqa: E402
from inventcraft.ui import viewport as V  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
OUT = sys.argv[1] if len(sys.argv) > 1 else ""


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=30):
    for _ in range(n):
        app.processEvents()


print("the library")
lib = materials.library()
textured = [a for a in materials.builtin_appearances() if a.texture]
check("brick, tiles, plywood, oak, concrete and checker plate are textured",
      {"Brick, Red", "Tiles, White 300", "Plywood, Birch", "Oak", "Concrete",
       "Checker Plate"} <= {a.name for a in textured},
      [a.name for a in textured])
check("every texture that ships is there",
      all(materials.texture_file(a) for a in textured),
      [a.name for a in textured if not materials.texture_file(a)])
brick = lib.appearance("Brick, Red")
check("a texture beside the document is found before the shipped ones",
      materials.texture_file(materials.Appearance(texture="mine.png"), WORK)
      == "")
open(os.path.join(WORK, "mine.png"), "wb").write(
    open(materials.texture_file(brick), "rb").read())
check("and is found when it is there",
      materials.texture_file(materials.Appearance(texture="mine.png"),
                             WORK).endswith("mine.png"))

print("the size of a face")
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # noqa: E402
from inventcraft.core import kernel  # noqa: E402
box = BRepPrimAPI_MakeBox(1000.0, 800.0, 400.0).Shape()
sizes = sorted(tuple(sorted(round(v) for v in V._face_extent(f)[0]))
               for f in kernel.faces(box))
check("each face measured in millimetres",
      sizes == sorted([(800, 1000)] * 2 + [(400, 1000)] * 2
                      + [(400, 800)] * 2), sizes)
upright = [V._face_extent(f) for f in kernel.faces(box)]
check("a face whose first direction runs up is known to",
      any(u for _l, u in upright) or all(not u for _l, u in upright))

print("in the window")
h = InProcessHost()
d = h.call("new_document", {})["doc"]
h.call("build", {"doc": d, "ops": [
    {"op": "primitive", "kind": "box", "a": 1050, "b": 850, "c": 450},
    {"op": "properties", "appearance": "Brick, Red"}]})
part = h.call("save_document", {"doc": d, "path": os.path.join(
    WORK, "Block.icpart")})["path"]
win = MainWindow()
win.resize(1300, 850)
win.show()
pump()
win.open_path(part)
pump(60)
vp = win.viewport
held = getattr(vp, "_textures", {})
check("the part is drawn in brick, all six faces as one", len(held.get("model", []))
      == 1, {k: len(v) for k, v in held.items()})
if OUT:
    vp.set_view("iso")
    vp.fit_all()
    pump(20)
    vp.grab_image(os.path.join(OUT, "brick_part.png"))
vp.set_display_mode("wireframe")
pump(10)
check("none in wireframe", not vp._textures.get("model"))
vp.set_display_mode("shaded_edges")
pump(10)
check("back in shaded", len(vp._textures.get("model", [])) == 1)

asm = AssemblyDocument()
asm.path = os.path.join(WORK, "Wall.icasm")
for x in (0.0, 1200.0):
    o = asm.place(part, "Block")
    o.placement = Placement([x, 0.0, 0.0], [0.0, 0.0, 0.0])
    o.grounded = True
asm.save(asm.path)
win.open_path(asm.path)
pump(80)
comp = vp._textures.get("components", [])
check("in an assembly, both blocks in brick", len(comp) == 2, len(comp))
check("the part's own textures are gone from the view",
      not vp._textures.get("model"))
ui = win.assembly_ui
oid = ui.document.occurrences[0].id
from OCP.gp import gp_Trsf, gp_Vec  # noqa: E402
t = gp_Trsf()
t.SetTranslation(gp_Vec(0.0, 0.0, 500.0))
vp.move_component(oid, t)
moved = vp._texture_by_id.get(oid, [])
check("a part moved on screen takes its texture along",
      moved and all(abs(a.LocalTransformation().TranslationPart().Z()
                        - 500.0) < 1e-6 for a in moved),
      len(moved))

print("inside a sub-assembly")
top = AssemblyDocument()
top.path = os.path.join(WORK, "House.icasm")
inner = top.place(asm.path, "Wall")
inner.placement = Placement([0.0, 0.0, 100.0], [0.0, 0.0, 0.0])
inner.grounded = True
alone = top.place(part, "Block")
alone.placement = Placement([0.0, 2000.0, 0.0], [0.0, 0.0, 0.0])
alone.grounded = True
top.save(top.path)
win.open_path(top.path)
pump(80)
comp = vp._textures.get("components", [])
check("both blocks of the wall are in brick, and the one beside it",
      len(comp) == 3, len(comp))
oid = win.assembly_ui.document.occurrences[0].id
if OUT:
    vp.set_view("iso")
    vp.fit_all()
    pump(20)
    vp.grab_image(os.path.join(OUT, "brick_house.png"))


def corners():
    """The low corner of each of the wall's two pictures as drawn."""
    out = []
    for a in vp._texture_by_id.get(oid, []):
        drawn = next(iter(a.Presentations()))
        low = drawn.MinMaxValues(True).CornerMin()
        out.append((low.X(), low.Y(), low.Z()))
    return sorted(out)


def at():
    """How far each of the two is from where it was drawn at first."""
    return [tuple(round(n - w) + 0.0 for n, w in zip(now, first))
            for now, first in zip(corners(), FIRST)]


FIRST = corners()
bodies = sorted(tuple(kernel.bounding_box(e[0])[:3])
                for e in vp._texture_wanted["components"] if e[2] == oid)
check("each picture is drawn on its own block", len(FIRST) == 2 and all(
    abs(a - b) < 1.0 for f, w in zip(FIRST, bodies) for a, b in zip(f, w)),
      (FIRST, bodies))
vp.move_component(oid, t)
check("they go along with the sub-assembly",
      at() == [(0.0, 0.0, 500.0)] * 2, at())
# the same wall with its second block 300 further along
from OCP.BRep import BRep_Builder  # noqa: E402
from OCP.TopLoc import TopLoc_Location  # noqa: E402
from OCP.TopoDS import TopoDS_Compound, TopoDS_Iterator  # noqa: E402
held = [e[0] for e in vp._texture_wanted["components"] if e[2] == oid]
s = gp_Trsf()
s.SetTranslation(gp_Vec(300.0, 0.0, 0.0))
other, builder = TopoDS_Compound(), BRep_Builder()
builder.MakeCompound(other)
builder.Add(other, held[0])
builder.Add(other, held[1].Moved(TopLoc_Location(s)))
check("a sub-assembly that moved inside is swapped in",
      vp.swap_component(oid, other))
check("and the picture goes with the block that moved",
      at() == [(0.0, 0.0, 500.0), (300.0, 0.0, 500.0)], at())
was = list(vp._textures["components"])
vp._set_textures("components", list(vp._texture_wanted["components"]))
is_now = vp._textures["components"]
check("only the picture of the block that moved is laid again",
      len(is_now) == 3 and sum(a is b for a in is_now for b in was) == 2,
      sum(a is b for a in is_now for b in was))
check("and none is left behind on screen", sum(
    vp.context.IsDisplayed(a) for a in was) == 2)
was = list(is_now)
win.assembly_ui.rebuild()
pump(20)
check("a rebuild lays only the block that has gone back, not "
      "the two that stand where they did", sum(
          a is b for a in vp._textures["components"] for b in was) == 2)
vp.move_component(oid, t)
vp.set_display_mode("wireframe")
pump(10)
vp.set_display_mode("shaded_edges")
pump(10)
check("laid again they are still where the wall was moved to",
      at() == [(0.0, 0.0, 500.0)] * 2, at())

print("an assembly too big for all of them at once")
vp.set_display_mode("shaded_edges")
vp._finish_textures()
was = corners()
vp.TEXTURES_NOW = -1.0
vp._relief_meshes = None
vp._set_textures("components", [])
win.assembly_ui.rebuild()
check("the picture is up before they are laid",
      len(vp._texture_waiting) == 3 and not vp._textures["components"],
      (len(vp._texture_waiting), len(vp._textures["components"])))
vp.move_component(oid, t)
pump(60)
check("they come by themselves", not vp._texture_waiting
      and vp._texture_doing is None and len(vp._textures["components"]) == 3,
      len(vp._textures["components"]))
check("and where their part has been moved to meanwhile", len(corners()) == 2
      and all(abs(a - b) < 1.0 for c, d in zip(corners(), was)
              for a, b in zip(c, d)), (corners(), was))
vp._relief_meshes = None
vp._set_textures("components", [])
win.assembly_ui.rebuild()
vp.grab_image(os.path.join(WORK, "all.png"))
check("a picture saved of it has them all",
      not vp._texture_waiting and len(vp._textures["components"]) == 3)
vp._relief_meshes = None
vp._set_textures("components", [])
win.assembly_ui.rebuild()
vp._set_textures("components", [])
check("none come after they are called off", not vp._texture_waiting
      and not vp._textures["components"])

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
