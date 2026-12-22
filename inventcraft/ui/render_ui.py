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
        from .quick_scene import SCENES
        self.quick_scene = QtWidgets.QComboBox()
        self.quick_floor = QtWidgets.QComboBox()
        for key in ("current", *SCENES):
            self.quick_scene.addItem(key.title(), key)
        for key in ("none", "matte", "polished"):
            self.quick_floor.addItem(key.title(), key)
        self.quick_rotation = QtWidgets.QSpinBox()
        self.quick_rotation.setRange(-360, 360)
        self.quick_rotation.setSuffix("°")
        self.quick_exposure = QtWidgets.QDoubleSpinBox()
        self.quick_exposure.setRange(-3, 3)
        self.quick_exposure.setSingleStep(.25)
        self.quick_exposure.setSuffix(" EV")
        scene_row = QtWidgets.QHBoxLayout()
        for label, field in (("Scene", self.quick_scene), ("Ground", self.quick_floor),
                             ("Light rotation", self.quick_rotation), ("Exposure", self.quick_exposure)):
            scene_row.addWidget(QtWidgets.QLabel(label))
            scene_row.addWidget(field)
        self.smooth = QtWidgets.QCheckBox("Smooth edges")
        self.smooth.setToolTip("Twice the resolution on each axis up to 2.2 megapixels and 2048 per side")
        self.smooth.setChecked(True)
        self.smooth.toggled.connect(self.start)
        scene_row.addWidget(self.smooth)
        self.soft = QtWidgets.QCheckBox("Soft shadows")
        self.soft.setToolTip("Blend six key light samples. Slower than a single preview.")
        self.soft.toggled.connect(self.start)
        scene_row.addWidget(self.soft)
        self.quick_scene.currentIndexChanged.connect(self._change_scene)
        self.quick_floor.currentIndexChanged.connect(self._change_floor)
        self.quick_rotation.editingFinished.connect(self.start)
        self.quick_exposure.editingFinished.connect(self.start)
        self._change_scene(render=False)
        self.engines = QtWidgets.QTabWidget()
        quick = QtWidgets.QWidget()
        native = QtWidgets.QVBoxLayout(quick)
        native.addLayout(scene_row)
        camera = QtWidgets.QHBoxLayout()
        self.fov = QtWidgets.QDoubleSpinBox()
        self.fov.setRange(9, 100)
        self.fov.setDecimals(0)
        self.fov.setSuffix("°")
        self.fov.setSpecialValueText("As viewed")
        self.fov.setValue(9)
        self.fov.setToolTip("10–100° vertical. Temporarily use perspective for this image.")
        self.fov.editingFinished.connect(self.start)
        self.bump = QtWidgets.QDoubleSpinBox()
        self.bump.setRange(-2.1, 2)
        self.bump.setSpecialValueText("As adjusted")
        self.bump.setSingleStep(.1)
        self.bump.setValue(-2.1)
        self.bump.setToolTip("Every texture this deep, for this picture only. Negative reverses "
                             "the relief.")
        self.bump.editingFinished.connect(self.start)
        self.bump_map = QtWidgets.QLineEdit()
        self.bump_map.setPlaceholderText("Use texture brightness")
        self.bump_map.setClearButtonEnabled(True)
        self.bump_map.editingFinished.connect(self.start)
        pick = QtWidgets.QPushButton("Choose…")
        pick.clicked.connect(self._pick_height)
        for label, field in (("Vertical FOV", self.fov), ("Bump strength", self.bump),
                             ("Height map", self.bump_map)):
            camera.addWidget(QtWidgets.QLabel(label))
            camera.addWidget(field)
        camera.addWidget(pick)
        native.addLayout(camera)
        native.addLayout(options)
        self.engines.addTab(quick, "InventCraft Quick Render")
        self.engines.addTab(self._studio_options(), "Blender Cycles")
        self.engines.currentChanged.connect(lambda index: again.setVisible(index == 0))
        layout.addWidget(self.engines)
        layout.addWidget(self.picture, 1)
        layout.addLayout(buttons)
        self._image = QtGui.QImage()

    def _bump_wanted(self) -> float:
        """0 for each appearance's own; as good as nothing for flat."""
        value = self.bump.value()
        return 0.0 if value <= -2.1 else value or 1e-9

    def _pick_height(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Height map", "", "Height maps (*.png *.jpg *.jpeg *.bmp)")
        if path:
            self.bump_map.setText(path)
            if self.bump.value() <= -2.1:
                self.bump.setValue(.5)
            self.start()

    def _change_scene(self, *_a, render=True):
        enabled = self.quick_scene.currentData() != "current"
        for field in (self.quick_floor, self.quick_rotation, self.quick_exposure, self.soft):
            field.setEnabled(enabled)
        with QtCore.QSignalBlocker(self.white):
            self.white.setChecked(not enabled)
        if render:
            self.start()

    def _change_floor(self):
        if self.quick_floor.currentData() == "polished":
            with QtCore.QSignalBlocker(self.reflections):
                self.reflections.setChecked(True)
        self.start()

    def _studio_options(self):
        from ..bridge import studio

        row = QtWidgets.QHBoxLayout()

        def choice(values):
            box = QtWidgets.QComboBox()
            for value in values:
                box.addItem(value.title(), value)
            return box

        def number(low, high, value, suffix):
            field = QtWidgets.QSpinBox()
            field.setRange(low, high)
            field.setValue(value)
            field.setSuffix(suffix)
            return field

        self.scene = choice(studio.SCENES)
        self.floor = choice(studio.FLOORS)
        self.lens = number(18, 200, 55, " mm")
        self.samples = number(1, 128, 16, "")
        self.rotation = number(-360, 360, 0, "°")
        self.exposure = number(-5, 5, 0, " EV")
        for label, field in (("Scene", self.scene), ("Floor", self.floor),
                             ("Lens", self.lens), ("Samples", self.samples),
                             ("Lights", self.rotation), ("Exposure", self.exposure)):
            row.addWidget(QtWidgets.QLabel(label))
            row.addWidget(field)
        self.cycles_size = QtWidgets.QComboBox()
        for label, _, _ in SIZES:
            self.cycles_size.addItem(label)
        self.transparent = QtWidgets.QCheckBox("Transparent sky")

        self.cycles = QtWidgets.QPushButton("Render in Blender")
        self.cycles.setEnabled(bool(studio.executable()))
        self.cycles.setToolTip("Use the current model orientation and auto-fit the complete model. "
                               "Requires local Blender. Lens applies in perspective.")
        self.cycles.clicked.connect(self._render_cycles)
        group = QtWidgets.QWidget()
        form = QtWidgets.QVBoxLayout(group)
        form.addLayout(row)
        actions = QtWidgets.QHBoxLayout()
        actions.addWidget(self.cycles_size)
        actions.addWidget(self.transparent)
        self.cycles_fov = number(9, 100, 9, "°")
        self.cycles_fov.setSpecialValueText("Use lens")
        self.cycles_fov.valueChanged.connect(lambda angle: self.lens.setEnabled(angle < 10))
        actions.addWidget(QtWidgets.QLabel("Vertical FOV"))
        actions.addWidget(self.cycles_fov)
        actions.addStretch(1)
        actions.addWidget(self.cycles)
        form.addLayout(actions)
        self._process = None
        return group

    def _render_cycles(self):
        from ..bridge import studio
        from ..bridge.workspace import Workspace
        from pathlib import Path
        if self._process:
            self._process.kill()
            return
        host = self.parent()
        if not host or host.in_cam or host.in_drawing or self.viewport.plane_mode:
            self.status.setText("Open a part or assembly first.")
            return
        vp = self.viewport
        _, w, h = SIZES[self.cycles_size.currentIndex()]
        entry = Workspace().add(host._view_document(), "assembly" if host.in_assembly else "part")
        self._temp = tempfile.TemporaryDirectory()
        self._studio_path = Path(self._temp.name) / "render.png"
        try:
            cmd = studio.prepare(
                entry, self._temp.name, [-x for x in vp.view_direction()], vp.camera_state()[2],
                width=w or max(128, min(3840, vp.width())), height=h or max(128, min(3840, vp.height())),
                scene=self.scene.currentData(), floor=self.floor.currentData(),
                samples=self.samples.value(), lens=self.lens.value(), exposure=self.exposure.value(),
                transparent=self.transparent.isChecked(),
                orthographic=vp.is_orthographic() and self.cycles_fov.value() < 10,
                fov=self.cycles_fov.value() if self.cycles_fov.value() >= 10 else None,
                rotation=self.rotation.value())
        except Exception as exc:
            self._temp.cleanup()
            self.status.setText(str(exc))
            return
        self.engines.setTabEnabled(0, False)
        self._process = QtCore.QProcess(self)
        self._process.finished.connect(self._cycles_done)
        self._process.errorOccurred.connect(self._cycles_error)
        self.status.setText("Rendering full model in Blender Cycles…")
        self.cycles.setText("Cancel Render")
        self._process.start(cmd[0], cmd[1:])

    def _cycles_error(self, error):
        if error == QtCore.QProcess.FailedToStart:
            self._cycles_done(-1)

    def _cycles_done(self, code, *_args):
        self.engines.setTabEnabled(0, True)
        process = self._process
        self._process = None
        self.cycles.setText("Render in Blender")
        if not code and self._studio_path.is_file():
            self._image = QtGui.QImage(str(self._studio_path))
            self.status.setText("Cycles   %d × %d" % (self._image.width(), self._image.height()))
            self.save_btn.setEnabled(not self._image.isNull())
            self._show()
        else:
            self.status.setText("Cycles stopped or failed. Check your Blender installation.")
        self._temp.cleanup()
        process.deleteLater()

    def done(self, result):
        if self._process:
            self._process.kill()
            self._process.waitForFinished(3000)
        super().done(result)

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
                edges=self.edges.isChecked(), white=self.white.isChecked(),
                soft_shadows=self.soft.isChecked(), smooth=self.smooth.isChecked(),
                fov=self.fov.value() if self.fov.value() >= 10 else None,
                bump=self._bump_wanted(), bump_map=self.bump_map.text().strip(),
                scene=self.quick_scene.currentData(),
                floor=self.quick_floor.currentData(),
                rotation=self.quick_rotation.value(), exposure=self.quick_exposure.value())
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
