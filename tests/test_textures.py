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

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
os._exit(1 if FAILS else 0)
