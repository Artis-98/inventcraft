"""The window an STL, OBJ or 3MF opens in on import: how many triangles to
keep, as a solid or as a mesh only, and in what unit.

The slider is a share of the triangles, read on a log scale so the low
end, where a big scan wants to be, is not crammed into the first pixel.
The preview is the simplified mesh itself, shaded, so what the slider
costs can be seen before anything is built.
"""
from __future__ import annotations

import math
import os
from typing import Optional

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import meshimport
from .theme import C, qcolor

UNITS = (("Millimetres", 1.0), ("Centimetres", 10.0), ("Metres", 1000.0),
         ("Inches", 25.4))
PREVIEW_MAX = 60000         # more than this is drawn from a coarser copy


class MeshPreview(QtWidgets.QWidget):
    """The mesh, shaded and seen from the three quarter view."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 280)
        self.mesh: Optional[meshimport.Mesh] = None

    def set_mesh(self, mesh: Optional[meshimport.Mesh]) -> None:
        self.mesh = mesh
        self.update()

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        p.fillRect(self.rect(), qcolor(C.bg_bottom))
        mesh = self.mesh
        if mesh is None or not mesh.triangles:
            p.end()
            return
        v = mesh.vertices
        az, el = math.radians(45.0), math.radians(32.0)
        right = np.array([-math.sin(az), math.cos(az), 0.0])
        look = np.array([math.cos(el) * math.cos(az),
                         math.cos(el) * math.sin(az), math.sin(el)])
        up = np.cross(look, right)
        x, y, depth = v @ right, v @ up, v @ look
        w, h = self.width() - 24, self.height() - 24
        span = max(float(np.ptp(x)), float(np.ptp(y)), 1e-9)
        scale = min(w, h) / span
        cx, cy = (x.min() + x.max()) / 2.0, (y.min() + y.max()) / 2.0
        sx = self.width() / 2.0 + (x - cx) * scale
        sy = self.height() / 2.0 - (y - cy) * scale
        f = mesh.faces
        normals = np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]])
        lengths = np.linalg.norm(normals, axis=1)
        lengths[lengths == 0] = 1.0
        normals /= lengths[:, None]
        facing = normals @ look
        light = np.clip(np.abs(normals @ (look * 0.8 + up * 0.6)), 0, 1)
        order = np.argsort(depth[f].mean(axis=1))
        base = QtGui.QColor(C.accent)
        edge = len(f) < 4000
        pen = QtGui.QPen(QtGui.QColor(0, 0, 0, 60), 0.6) if edge \
            else QtCore.Qt.NoPen
        p.setPen(pen)
        for k in order:
            if facing[k] < -0.02:
                continue            # facing away
            shade = 0.45 + 0.55 * float(light[k])
            p.setBrush(QtGui.QColor(int(base.red() * shade),
                                    int(base.green() * shade),
                                    int(base.blue() * shade)))
            a, b, c = f[k]
            p.drawPolygon(QtGui.QPolygonF([
                QtCore.QPointF(sx[a], sy[a]), QtCore.QPointF(sx[b], sy[b]),
                QtCore.QPointF(sx[c], sy[c])]))
        p.end()


class MeshImportDialog(QtWidgets.QDialog):
    """How a mesh comes in.  Read ``target()``, ``mesh_only()`` and
    ``scale()`` after it is accepted."""

    def __init__(self, parent, path: str, mesh: meshimport.Mesh) -> None:
        super().__init__(parent)
        self.path, self.mesh = path, mesh
        self.setWindowTitle("Import %s" % os.path.basename(path))
        self.resize(720, 520)
        layout = QtWidgets.QHBoxLayout(self)
        self.preview = MeshPreview(self)
        layout.addWidget(self.preview, 1)
        side = QtWidgets.QVBoxLayout()
        layout.addLayout(side)

        total = mesh.triangles
        heading = QtWidgets.QLabel(os.path.basename(path))
        heading.setStyleSheet("font-weight: 600; font-size: 14px;")
        side.addWidget(heading)
        sx, sy, sz = mesh.size()
        self.size_label = QtWidgets.QLabel()
        side.addWidget(self.size_label)
        self.left_out = QtWidgets.QLabel()
        self.left_out.setWordWrap(True)
        self.left_out.setStyleSheet("color: %s;" % C.warn)
        side.addWidget(self.left_out)
        self.left_out.setVisible(bool(mesh.left_out))
        if mesh.left_out:
            self.left_out.setText(
                "%d object(s) of this file are not imported: they are made "
                "of other objects, and it has plain ones as well."
                % mesh.left_out)

        side.addSpacing(8)
        side.addWidget(QtWidgets.QLabel("Quality"))
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, 1000)
        side.addWidget(self.slider)
        self.count = QtWidgets.QLabel()
        self.count.setStyleSheet("font-size: 13px;")
        side.addWidget(self.count)
        if not meshimport.can_simplify():
            self.slider.setEnabled(False)
            self.count.setText("%s triangles (simplifying is not "
                               "installed)" % format(total, ","))

        side.addSpacing(8)
        side.addWidget(QtWidgets.QLabel("Import as"))
        self.as_solid = QtWidgets.QRadioButton(
            "Solid: can be cut, drilled and mated")
        self.as_mesh = QtWidgets.QRadioButton(
            "Mesh only: to look at, measure and design round")
        self.as_solid.setChecked(True)
        side.addWidget(self.as_solid)
        side.addWidget(self.as_mesh)

        side.addSpacing(8)
        side.addWidget(QtWidgets.QLabel("Its numbers are in"))
        self.units = QtWidgets.QComboBox()
        for label, factor in UNITS:
            self.units.addItem(label, factor)
        if path.lower().endswith(".3mf"):
            # 3MF says its own unit, already applied
            self.units.setEnabled(False)
            self.units.setToolTip("A 3MF file says its own unit")
        side.addWidget(self.units)

        self.note = QtWidgets.QLabel()
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color: %s;" % C.text_dim)
        side.addWidget(self.note)
        side.addStretch(1)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.button(QtWidgets.QDialogButtonBox.Ok).setText("Import")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        side.addWidget(buttons)

        # a solid of more than this is slow to build and to work with:
        # big files start there, small ones whole
        start = total if total <= meshimport.SOLID_ADVISED \
            else meshimport.SOLID_ADVISED // 2
        self.slider.setValue(self._position(start))
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(220)
        self._timer.timeout.connect(self._refresh_preview)
        self.slider.valueChanged.connect(self._moved)
        self.as_solid.toggled.connect(self._moved)
        self.as_mesh.toggled.connect(self._moved)
        self.units.currentIndexChanged.connect(self._moved)
        self._moved()
        self._refresh_preview()

    # the slider, on a log scale from a few hundred to all of them
    def _low(self) -> int:
        return min(self.mesh.triangles, 200)

    def _position(self, target: int) -> int:
        lo, hi = math.log(self._low()), math.log(max(self.mesh.triangles, 2))
        if hi - lo < 1e-9:
            return 1000
        return int(round(1000 * (math.log(max(target, 1)) - lo) / (hi - lo)))

    def target(self) -> int:
        """Triangles to keep; 0 when it is all of them."""
        total = self.mesh.triangles
        if not self.slider.isEnabled():
            return 0
        lo, hi = math.log(self._low()), math.log(max(total, 2))
        t = int(round(math.exp(lo + (hi - lo) * self.slider.value() / 1000.0)))
        return 0 if t >= total else max(t, 4)

    def mesh_only(self) -> bool:
        return self.as_mesh.isChecked()

    def scale(self) -> float:
        return float(self.units.currentData() or 1.0)

    def _moved(self, *_args) -> None:
        total = self.mesh.triangles
        keep = self.target() or total
        if self.slider.isEnabled():
            self.count.setText(
                "%s triangles" % format(total, ",") if keep >= total else
                "%s  →  %s triangles  (%d%%)"
                % (format(total, ","), format(keep, ","),
                   max(1, round(100.0 * keep / total))))
        sx, sy, sz = (s * self.scale() for s in self.mesh.size())
        self.size_label.setText("%.1f × %.1f × %.1f mm"
                                % (sx, sy, sz))
        if not self.mesh_only() and keep > meshimport.SOLID_ADVISED:
            self.note.setText(
                "A solid of more than %s triangles is slow to build and "
                "slow to work with: lower the quality, or bring it in as "
                "a mesh only." % format(meshimport.SOLID_ADVISED, ","))
            self.note.setStyleSheet("color: %s;" % C.warn)
        elif self.mesh_only():
            self.note.setText("A mesh only is shown and measured, and "
                              "parts can be designed round it, but "
                              "nothing can be cut from it.")
            self.note.setStyleSheet("color: %s;" % C.text_dim)
        else:
            self.note.setText("Flat areas become single faces, so they "
                              "can be sketched on and mated.")
            self.note.setStyleSheet("color: %s;" % C.text_dim)
        self._timer.start()

    def _refresh_preview(self) -> None:
        keep = min(self.target() or self.mesh.triangles, PREVIEW_MAX)
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            shown = meshimport.simplify(self.mesh, keep)
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.preview.set_mesh(shown)


def ask(parent, path: str):
    """The import window for a mesh file: (target, mesh_only, scale), or
    None when it was cancelled or could not be read."""
    QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
    try:
        mesh = meshimport.read(path)
    except meshimport.MeshError as exc:
        QtWidgets.QApplication.restoreOverrideCursor()
        QtWidgets.QMessageBox.warning(parent, "Import", str(exc))
        return None
    QtWidgets.QApplication.restoreOverrideCursor()
    dialog = MeshImportDialog(parent, path, mesh)
    if dialog.exec() != QtWidgets.QDialog.Accepted:
        return None
    return dialog.target(), dialog.mesh_only(), dialog.scale()
