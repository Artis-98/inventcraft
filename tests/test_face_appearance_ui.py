"""Pick faces from the appearance list, then render the part and its placement."""
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: E402,F401
from PySide6 import QtCore, QtGui, QtWidgets
from inventcraft.core import kernel, materials
from inventcraft.core.features import PrimitiveFeature
from inventcraft.ui.main_window import MainWindow
from inventcraft.ui.materials_ui import MaterialEditor
from inventcraft.ui import i18n

app = QtWidgets.QApplication(sys.argv)
win = MainWindow()
win.resize(1100, 800)
win.show()
work = tempfile.mkdtemp()
vp = win.viewport


def pump():
    for _ in range(6):
        app.processEvents()


def rendered(name):
    vp.finish_animation()
    vp.view.SetProj(0., 0., 1.)
    vp.fit_all()
    vp.finish_animation()
    pump()
    image = os.path.join(work, name + ".png")
    assert vp.grab_image(image)
    im = QtGui.QImage(image)
    x, y = vp.project((15, 11, 20))
    rgb = im.pixelColor(round(x*im.width()/vp.width()),
                        round(y*im.height()/vp.height()))
    assert rgb.green() > 2 * max(rgb.red(), rgb.blue()), (image, rgb.name())


pump()
win.new_document(prompt=False)
edit = MaterialEditor(win, materials.Appearance("Test green"), True)
with patch.object(QtWidgets.QColorDialog, "getColor",
                  return_value=QtGui.QColor(12, 208, 40)):
    edit._pick_colour()
green = edit.harvest_appearance()
assert green.colour.lower() == "#0cd028"
materials.library().put_appearance(green)
win.new_document(prompt=False)
doc = win.document
doc.add_feature(PrimitiveFeature())
doc.appearance = "Plastic, Safety Orange"
win.rebuild(keep_camera=False)
pump()
faces = sorted(kernel.faces(doc.shape), key=lambda f: kernel.shape_centre(f)[2])[-2:]
with patch.object(vp, "selected_faces", return_value=faces):
    with patch.object(vp, "context") as context:
        context.HasDetectedShape.return_value = True
        context.DetectedShape.return_value = faces[0]
        vp._select_menu_target()
        context.SelectDetected.assert_not_called()
        context.DetectedShape.return_value = next(
            f for f in kernel.faces(doc.shape) if not any(f.IsSame(g) for g in faces))
        vp._select_menu_target()
        context.SelectDetected.assert_called_once()
    win.material_bar._fill_appearances("")
    combo = win.material_bar.appearance
    index = combo.findData(green.name)
    assert index > 0
    combo.setCurrentIndex(index)
    assert len(list(doc.painted_faces())) == 2
    assert doc.appearance == "Plastic, Safety Orange"
    actions = []

    def close_menu():
        for menu in win.findChildren(QtWidgets.QMenu):
            if menu.isVisible():
                actions.extend(a.text() for a in menu.actions())
                menu.close()

    QtCore.QTimer.singleShot(0, close_menu)
    win._viewport_menu(win.mapToGlobal(QtCore.QPoint(100, 100)))
    assert i18n.tr("Face Appearance...") in actions, actions
    assert i18n.tr("Clear Face Appearance") in actions
rendered("part")
from inventcraft.ui.print_ui import PrintDialog
dialog = PrintDialog(win)
target = os.path.join(work, "painted.3mf")
dialog.foot.setValue(0.2)
with patch.object(QtWidgets.QMessageBox, "warning") as warn:
    assert not dialog.export_3mf(target)
    warn.assert_called_once()
    assert not os.path.exists(target)
dialog.foot.setValue(0)
assert dialog.export_3mf(target) == [target]
path = doc.save(os.path.join(work, "green.icpart"))
win.new_assembly(prompt=False)
win.active_document.place(path)
win.assembly_ui.rebuild()
rendered("assembly")
os._exit(0)
