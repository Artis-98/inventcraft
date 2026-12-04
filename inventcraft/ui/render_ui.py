"""Render: a quick ray traced picture of the model, to look at and save.

OpenCASCADE's ray tracer runs on the graphics card, so a picture with
real shadows takes a second, not minutes.  The view is rendered as it is
framed in the window; the window only picks the size and a few looks.
"""

from __future__ import annotations

import os
import tempfile
import time

from PySide6 import QtCore, QtGui, QtWidgets

# (key, label, what it sets): a preset frames the model, sets the
# looks, renders, and puts the view back as it was
PRESETS = (("", "As it is"), ("product", "Product shot"),
           ("exploded", "Exploded"), ("section", "Section"))

SIZES = (("As the window", 0, 0), ("1920 x 1080", 1920, 1080),
         ("2560 x 1440", 2560, 1440), ("3840 x 2160 (4K)", 3840, 2160),
         ("1080 x 1080", 1080, 1080))


class RenderDialog(QtWidgets.QDialog):
    def __init__(self, viewport, parent=None) -> None:
        super().__init__(parent)
        self.viewport = viewport
        self.setWindowTitle("Render")
        self.resize(900, 640)
        self.path = ""

        self.picture = QtWidgets.QLabel()
        self.picture.setAlignment(QtCore.Qt.AlignCenter)
        self.picture.setMinimumSize(480, 320)
        self.picture.setStyleSheet("background: #ffffff;")

        self.preset = QtWidgets.QComboBox()
        for key, label in PRESETS:
            self.preset.addItem(label, key)
        self.preset.setToolTip(
            "Product shot: three-quarter view, fitted, shadows and "
            "reflections.  Exploded: the assembly's exploded view pulled "
            "all the way apart.  Section: cut through the middle.  The "
            "view is put back afterwards.")
        self.preset.currentIndexChanged.connect(self.apply_preset)
        self.size_box = QtWidgets.QComboBox()
        for label, _w, _h in SIZES:
            self.size_box.addItem(label)
        self.size_box.setCurrentIndex(0)
        self.shadows = QtWidgets.QCheckBox("Shadows")
        self.shadows.setChecked(True)
        self.reflections = QtWidgets.QCheckBox("Reflections")
        self.edges = QtWidgets.QCheckBox("Edges")
        self.white = QtWidgets.QCheckBox("White background")
        self.white.setChecked(True)
        for box in (self.shadows, self.reflections, self.edges, self.white):
            box.toggled.connect(self.start)
        self.size_box.currentIndexChanged.connect(self.start)

        self.status = QtWidgets.QLabel("")
        again = QtWidgets.QPushButton("Render Again")
        again.setToolTip("After turning the model round in the window")
        again.clicked.connect(self.start)
        self.save_btn = QtWidgets.QPushButton("Save Image...")
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self.save)
        copy = QtWidgets.QPushButton("Copy")
        copy.clicked.connect(self.copy)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)

        options = QtWidgets.QHBoxLayout()
        options.addWidget(QtWidgets.QLabel("Preset"))
        options.addWidget(self.preset)
        options.addWidget(QtWidgets.QLabel("Size"))
        options.addWidget(self.size_box)
        for box in (self.shadows, self.reflections, self.edges, self.white):
            options.addWidget(box)
        options.addStretch(1)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addWidget(self.status, 1)
        for b in (again, copy, self.save_btn, close):
            buttons.addWidget(b)

        layout = QtWidgets.QVBoxLayout(self)
        layout.addLayout(options)
        layout.addWidget(self.picture, 1)
        layout.addLayout(buttons)
        self._image = QtGui.QImage()

    def apply_preset(self, *_a) -> None:
        """Set the looks the preset asks for and render through it."""
        key = self.preset.currentData() or ""
        if not key:
            self.start()
            return
        boxes = (self.shadows, self.reflections, self.edges, self.white)
        for b in boxes:
            b.blockSignals(True)
        self.shadows.setChecked(True)
        self.reflections.setChecked(key == "product")
        self.edges.setChecked(key != "product")
        self.white.setChecked(True)
        if self.size_box.currentIndex() == 0:
            self.size_box.blockSignals(True)
            self.size_box.setCurrentIndex(1)
            self.size_box.blockSignals(False)
        for b in boxes:
            b.blockSignals(False)
        self.render_preset(key)

    def render_preset(self, key: str) -> bool:
        """The view framed for a preset, rendered, and put back."""
        vp = self.viewport
        host = self.parent()
        saved = vp.camera_state()
        undo = []
        try:
            vp.set_view("iso")
            if key == "exploded":
                undo.append(self._explode(host))
            elif key == "section":
                undo.append(self._section(host))
            vp.fit_all()
            QtWidgets.QApplication.processEvents()
            self.start()
        finally:
            for fn in reversed([u for u in undo if u]):
                try:
                    fn()
                except Exception:                       # noqa: BLE001
                    pass
            vp.restore_camera(saved)
            vp.redraw()
        return not self._image.isNull()

    def _explode(self, host):
        """The assembly's last exploded view, all the way apart; what
        puts it back."""
        ui = getattr(host, "assembly_ui", None)
        doc = getattr(host, "assembly", None)
        state = getattr(ui, "explode", None)
        if ui is None or doc is None or state is None \
                or not getattr(doc, "exploded", None):
            self.status.setText("No exploded view: Assemble > Auto Explode "
                                "makes one.")
            return None
        was = (state.name, state.step)
        state.name, state.step = doc.exploded[-1].name, 0
        ui.show_components(keep_camera=True)

        def back():
            state.name, state.step = was
            ui.show_components(keep_camera=True)
        return back

    def _section(self, host):
        """A cut through the middle, across the longest way; what takes
        it away."""
        doc = getattr(host, "active_document", None)
        shape = getattr(doc, "shape", None)
        if shape is None:
            return None
        from ..core import kernel
        box = kernel.bounding_box(shape)
        sizes = [box[k + 3] - box[k] for k in range(3)]
        k = sizes.index(max(sizes))
        normal = [0.0, 0.0, 0.0]
        normal[k] = 1.0
        middle = [(box[i] + box[i + 3]) / 2 for i in range(3)]
        self.viewport.set_clip("section", (middle, normal), True)

        def back():
            self.viewport.set_clip("section", None)
        return back

    def start(self) -> None:
        """Render the view as it is now."""
        _label, w, h = SIZES[self.size_box.currentIndex()]
        folder = os.path.join(tempfile.gettempdir(), "inventcraft-render")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "render-%d.png" % int(time.time() * 1000))
        self.status.setText("Rendering...")
        QtWidgets.QApplication.processEvents()
        started = time.perf_counter()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            ok = self.viewport.render_image(
                path, w, h, shadows=self.shadows.isChecked(),
                reflections=self.reflections.isChecked(),
                edges=self.edges.isChecked(), white=self.white.isChecked())
        except Exception as exc:                        # noqa: BLE001
            ok = False
            self.status.setText("Could not render: %s" % exc)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if not ok or not os.path.exists(path):
            if not self.status.text().startswith("Could not"):
                self.status.setText("The graphics card could not ray trace "
                                    "this view.")
            return
        self.path = path
        self._image = QtGui.QImage(path)
        self.status.setText("%d x %d, %.1f s" % (
            self._image.width(), self._image.height(),
            time.perf_counter() - started))
        self.save_btn.setEnabled(True)
        self._show()

    def _show(self) -> None:
        if self._image.isNull():
            return
        shown = QtGui.QPixmap.fromImage(self._image).scaled(
            self.picture.size(), QtCore.Qt.KeepAspectRatio,
            QtCore.Qt.SmoothTransformation)
        self.picture.setPixmap(shown)

    def resizeEvent(self, event) -> None:                # noqa: N802
        super().resizeEvent(event)
        self._show()

    def copy(self) -> None:
        if not self._image.isNull():
            QtWidgets.QApplication.clipboard().setImage(self._image)
            self.status.setText("Copied to the clipboard.")

    def save(self) -> None:
        if self._image.isNull():
            return
        window = self.parent()
        doc = getattr(window, "document", None)
        base = os.path.dirname(getattr(doc, "path", "") or "") \
            or os.path.expanduser("~")
        name = os.path.splitext(os.path.basename(
            getattr(doc, "path", "") or "render"))[0] or "render"
        path, _ = QtWidgets.QFileDialog.getSaveFileName(
            self, "Save Image", os.path.join(base, name + ".png"),
            "PNG image (*.png);;JPEG image (*.jpg)")
        if path:
            self._image.save(path)
            self.status.setText("Saved %s." % os.path.basename(path))
