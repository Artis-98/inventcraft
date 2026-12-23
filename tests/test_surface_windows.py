"""The surface tools in the window: made, picked, drawn, listed in the tree,
undone and changed later."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                           # noqa: E402

from inventcraft.core import kernel                                   # noqa: E402
from inventcraft.core.document import Document                        # noqa: E402
from inventcraft.core import features as F, surfaces             # noqa: E402
from inventcraft.core import surfacefeatures as sf               # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def settle(ms=200):
    end = QtCore.QTime.currentTime().addMSecs(ms)
    while QtCore.QTime.currentTime() < end:
        app.processEvents()


import math                                                       # noqa: E402

from inventcraft.bridge.host import InProcessHost                 # noqa: E402

SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
host = InProcessHost()
handle = host.call("new_document", {"type": "part"})["doc"]
host.call("build", {"doc": handle, "ops": [
    {"op": "sketch", "id": "s", "plane": "XY",
     "entities": [{"circle": {"center": [0, 0], "r": 10}}]}]})
folder = tempfile.mkdtemp()
path = os.path.join(folder, "tube.icpart")
host.workspace.get(handle).document.save(path)

from inventcraft.ui.main_window import MainWindow                 # noqa: E402

win = MainWindow()
win.resize(1300, 850)
win.show()
win.open_path(path)
settle(800)
doc = win.document


def shot(name):
    if SHOTS:
        win.viewport.fit_all()
        settle(200)
        win.viewport.grab_image(os.path.join(SHOTS, name + "_view.png"))
        if win._active_dialog is not None:
            win._active_dialog.grab().save(os.path.join(SHOTS,
                                                        name + ".png"))


def click(*shapes):
    """What the view hands a window when those are clicked."""
    win.viewport.selected_shapes = lambda: list(shapes)
    try:
        win._active_dialog.on_selection()
    finally:
        del win.viewport.selected_shapes
    settle(250)


def edge_at(z):
    return next(e for e in kernel.edges(win.pick_shape())
                if abs(kernel.bounding_box(e)[2] - z) < 0.2
                and abs(kernel.bounding_box(e)[5] - z) < 0.2)


def ok():
    dialog = win._active_dialog
    dialog.ok_button.click()
    settle(300)


print("a surface out of Extrude")
win.new_feature(F.ExtrudeFeature)
settle(300)
dialog = win._active_dialog
check("it can make a surface", dialog.surface is not None)
sid = doc.sketch_features()[0].id
dialog.feature.profiles.items = [(sid, 0.0, 0.0)]
dialog.distance.set_text("30")
dialog.surface.setChecked(True)
settle(400)
shot("extrude")
ok()
check("made", len(doc.quilts) == 1 and not doc.bodies and abs(
    surfaces.area(doc.quilts[0].shape) - 600 * math.pi) < 0.1,
    [f.error for f in doc.features])
check("it is drawn", win.viewport.has_model)
rows = win.browser.findItems("Surface1", QtCore.Qt.MatchRecursive
                             | QtCore.Qt.MatchExactly)
check("and in the tree", len(rows) == 1, len(rows))
shot("tube")

print("Patch")
win.new_feature(sf.PatchFeature)
settle(300)
dialog = win._active_dialog
check("opens ready for edges", dialog.fields["edges"].picking)
click(edge_at(30))
dialog.fields["condition"].setCurrentIndex(1)
settle(400)
check("the edge is taken", len(dialog.feature.edges) == 1
      and not dialog.feature.error, dialog.feature.error)
check("the edge clicked again is the same one",
      (click(edge_at(30)), len(dialog.feature.edges))[1] == 0)
click(edge_at(30))
shot("patch")
ok()
win.new_feature(sf.PatchFeature)
settle(300)
click(edge_at(0))
ok()
check("dome and floor", len(doc.quilts) == 3,
      [f.error for f in doc.features])

print("Stitch")
win.new_feature(sf.StitchFeature)
settle(300)
dialog = win._active_dialog
click(*[kernel.faces(q.shape)[0] for q in doc.quilts])
check("picked by their faces", len(dialog.fields["surfaces"].chosen) == 3,
      dialog.fields["surfaces"].chosen)
dialog.fields["tolerance"].set_text("0.05")
settle(500)
shot("stitch")
ok()
check("a solid", len(doc.bodies) == 1 and not doc.quilts,
      [f.error for f in doc.features])
win.undo()
settle(400)
doc = win.document
check("undo gives the surfaces back", len(doc.quilts) == 3
      and not doc.bodies)
win.browser.body_visibility_requested.emit("hide", "Surface2")
settle(300)
check("one can be hidden", len(doc.visible_quilts()) == 2)
win.browser.body_visibility_requested.emit("show", "Surface2")
settle(300)

print("every other window")
for cls in sf.SURFACE_FEATURES:
    win.new_feature(cls)
    settle(150)
    dialog = win._active_dialog
    good = dialog is not None and type(dialog.feature) is cls
    check("%s opens" % cls.__name__, good)
    if not good:
        continue
    for box in dialog.findChildren(QtWidgets.QComboBox):
        for i in range(box.count()):
            box.setCurrentIndex(i)
        box.setCurrentIndex(0)
    if SHOTS:
        dialog.grab().save(os.path.join(SHOTS, "w_%s.png" % cls.type_name))
    dialog.cancel()
    settle(100)
check("and closes leaving nothing", len(doc.quilts) == 3
      and len(doc.features) == 4, len(doc.features))

print("changed later")
step = next(f for f in doc.features if isinstance(f, sf.PatchFeature))
win.edit_feature(step.id)
settle(300)
dialog = win._active_dialog
check("opens as it was left", dialog.fields["condition"].currentData()
      == "tangent" and len(dialog.feature.edges) == 1)
dialog.fields["condition"].setCurrentIndex(0)
settle(300)
ok()
lid = next(q for q in doc.quilts if q.name == "Surface2")
check("flat now", not any(f.error for f in doc.features) and abs(
    surfaces.area(lid.shape) - 100 * math.pi) < 0.1)

print("beside a solid with a picture on it")
from inventcraft.core import materials                             # noqa: E402

wood = next((a.name for a in materials.library().appearances.values()
             if a.pictured), None) if isinstance(
    materials.library().appearances, dict) else next(
    a.name for a in materials.library().appearances if a.pictured)
block = F.PrimitiveFeature()
block.kind, block.a, block.b, block.c = "box", "40", "30", "20"
block.x = "60"
doc.add_feature(block)
doc.appearance = wood
win.rebuild(keep_camera=True)
settle(400)
check("a solid and three surfaces", len(doc.bodies) == 1
      and len(doc.quilts) == 3, [f.error for f in doc.features])
laid = win._body_textures()
check("the solid keeps its texture", len(laid) == 1
      and laid[0][1].name == wood
      and len(kernel.solids(laid[0][0])) == 1, laid)
win.browser.body_visibility_requested.emit("others", "Surface2")
settle(300)
check("Hide Others leaves the one", [q.name for q in doc.visible_quilts()]
      == ["Surface2"] and doc.visible_shape() is None)
win.browser.body_visibility_requested.emit("all", "Surface2")
settle(200)

print("saved and opened again")
again = os.path.join(folder, "again.icpart")
doc.save(again)
back = Document.load(again)
back.rebuild()
check("the same surfaces", [q.name for q in back.quilts]
      == [q.name for q in doc.quilts] and not any(
          f.error for f in back.features)
      and all(abs(surfaces.area(a.shape) - surfaces.area(b.shape)) < 0.01
              for a, b in zip(back.quilts, doc.quilts)))

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
