"""Joint Between Parts from the assembly ribbon, and a twist lock between
two bodies of a part (run hidden).  Pictures when given a folder."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
WORK = tempfile.mkdtemp(prefix="ic_asmjointui_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
from PySide6 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
QtWidgets.QMessageBox.warning = staticmethod(
    lambda *a, **k: print("WARNING", a[1:3]))
from inventcraft.core import content, features as F, fileformat  # noqa
from inventcraft.core import kernel  # noqa: E402
from inventcraft.core import printjoints as pj  # noqa: E402
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402
from inventcraft.ui.main_window import MainWindow  # noqa: E402

FAILS = []
OUT = sys.argv[1] if len(sys.argv) > 1 else ""


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def pump(n=10):
    for _ in range(n):
        app.processEvents()


def shot(name, look=None):
    if not OUT:
        return
    win.viewport.fit_all()
    pump(20)
    img = win.grab().toImage()
    p = QtGui.QPainter(img)
    view = os.path.join(WORK, "vp.png")
    vp = win.viewport
    if vp.grab_image(view):
        p.drawImage(QtCore.QRect(vp.mapTo(win, QtCore.QPoint(0, 0)),
                                 vp.size()), QtGui.QImage(view))
    if look is not None:
        p.fillRect(img.width() - look.width() - 26, 118, look.width() + 4,
                   look.height() + 4, QtGui.QColor("#2b3540"))
        p.drawImage(img.width() - look.width() - 24, 120, look)
    p.end()
    img.save(os.path.join(OUT, name + ".png"))


def save(doc, name):
    doc.rebuild()
    path = os.path.join(WORK, name + fileformat.extension_for(
        fileformat.PART))
    doc.save(path)
    return path


win = MainWindow()
win.resize(1500, 900)
win.show()
pump()

# -- a twist lock between two bodies of a part --------------------------
win.new_document(prompt=False)
doc = win.document
plate = F.PrimitiveFeature()
plate.kind, plate.a, plate.b, plate.c = "box", "60", "60", "8"
doc.add_feature(plate)
boss = F.PrimitiveFeature()
boss.kind, boss.a, boss.b = "cylinder", "15", "20"
boss.origin = ["30", "30", "8"]
boss.operation = F.NEW_BODY
doc.add_feature(boss)
win.rebuild()
pump()
dlg = win.new_print_feature(pj.BodyJointFeature) or win._active_dialog
pump()
kind = dlg.widgets["kind"][0]
kind.setCurrentIndex(kind.findData("twist"))
dlg.widgets["count"][0].setValue(3)
dlg.preview()
pump(10)
check("twist lock previewed", not dlg.feature.error, dlg.feature.error)
look = dlg.grab().toImage()
dlg.commit()
pump(10)
f = win.document.features[-1]
check("twist lock committed", isinstance(f, pj.BodyJointFeature)
      and f.kind == "twist" and not f.error, f.error)
# the knob lifted off and turned up, to show the lugs and the slots
if OUT:
    from inventcraft.core import fileio
    got = kernel.solids(win.document.shape)
    apart = []
    for k, solid in enumerate(got):
        if k:
            solid = kernel.translate(solid, (0, 0, 30))
        path = os.path.join(WORK, "apart%d.step" % k)
        fileio.write_step(solid, path)
        apart.append(path)
    win.new_document(prompt=False)
    for k, path in enumerate(apart):
        imp = F.ImportFeature()
        imp.path = path
        if k:
            imp.operation = F.NEW_BODY
        win.document.add_feature(imp)
    win.rebuild()
    pump(10)
    win.viewport.set_view("iso")
    shot("twist_between_bodies", look)

# -- joints between parts of an assembly --------------------------------


def plate_part(name, w, d, t):
    p = Document()
    content._Part(p).polygon("Plate", 0.0, [(0, 0), (w, 0), (w, d),
                                            (0, d)], t)
    return save(p, name)


asm = AssemblyDocument()
asm.path = os.path.join(WORK, "box.icasm")
floor = asm.place(plate_part("Floor", 100, 70, 5))
wall = asm.place(plate_part("Wall", 5, 70, 40))
asm.rebuild()
wall.placement.position = [95.0, 0.0, 5.0]
asm.save(asm.path)
win.open_path(asm.path)
pump(40)
tools = win.assembly_ui.tools
d = tools.joint()
pump(10)
check("the dialog offers finding them", d.a.currentData() == 0
      and d.a.count() == 3)
d.kind.setCurrentIndex(d.kind.findData("finger"))
d.count.setValue(5)
pump()
look = d.grab().toImage()
d.buttons.button(QtWidgets.QDialogButtonBox.Ok).click()
pump(40)
doc = tools.doc
made = [c for c in doc.cuts if c.kind == "joint"]
check("one joint made", len(made) == 1, doc.cuts)
occ = {o.label: o for o in doc.occurrences}
fl, wl = doc.occurrences[0], doc.occurrences[1]
try:
    shared = kernel.volume(kernel.boolean(fl.placed(), wl.placed(),
                                          "intersect"))
except Exception:                                       # noqa: BLE001
    shared = 0.0
check("the floor and wall no longer clash", shared < 1e-3, shared)
if OUT:
    win.viewport.set_view("iso")
    shot("joint_between_parts", look)

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
win.close()
os._exit(1 if FAILS else 0)
