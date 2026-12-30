"""G-code from the CAM sheet, and a window that plays it back.

The simulation reads the program as written, any G-code file, not the
toolpath it came from, so what you watch is what the table will do: the
rapids dashed, the cuts drawn as they are made, the tool's place along a
slider, and what looks wrong listed underneath.
"""
from __future__ import annotations

import math
import os
from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import gcode
from .theme import C

GCODE_FILTER = "G-code (*.nc *.gcode *.ngc *.tap);;All files (*)"


class Plot(QtWidgets.QWidget):
    """The moves from above, drawn up to a point in the program."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.sim: Optional[gcode.Simulation] = None
        self.t = 1.0
        self.table = None
        self.setMinimumSize(420, 300)

    def set_sim(self, sim, table=None) -> None:
        self.sim, self.table = sim, table
        self.update()

    def set_t(self, t: float) -> None:
        self.t = t
        self.update()

    def _fit(self):
        x0, y0, x1, y1 = self.sim.bounds
        if self.table:
            x0, y0 = min(x0, 0.0), min(y0, 0.0)
            x1, y1 = max(x1, self.table[0]), max(y1, self.table[1])
        w, h = max(x1 - x0, 1.0), max(y1 - y0, 1.0)
        m = 14.0
        k = min((self.width() - 2 * m) / w, (self.height() - 2 * m) / h)
        ox = m + ((self.width() - 2 * m) - w * k) / 2 - x0 * k
        oy = self.height() - m - ((self.height() - 2 * m) - h * k) / 2 + y0 * k
        return lambda x, y: QtCore.QPointF(ox + x * k, oy - y * k)

    def paintEvent(self, _event) -> None:
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        p.fillRect(self.rect(), QtGui.QColor(C.panel))
        if not self.sim or not self.sim.moves:
            p.setPen(QtGui.QColor(C.text_dim))
            p.drawText(self.rect(), QtCore.Qt.AlignCenter, "No moves")
            return
        at = self._fit()
        if self.table:
            p.setPen(QtGui.QPen(QtGui.QColor(C.border), 1))
            p.drawRect(QtCore.QRectF(at(0, self.table[1]),
                                     at(self.table[0], 0)))
        index, fraction = self.sim.progress_at(self.t)
        here = self.sim.moves[index].point(fraction)
        ahead = QtGui.QPen(QtGui.QColor(C.text_dim), 1)
        ahead.setCosmetic(True)
        rapid = QtGui.QPen(QtGui.QColor("#9aa3ad"), 1, QtCore.Qt.DashLine)
        done = QtGui.QPen(QtGui.QColor("#3b82d6"), 2)
        for i, mv in enumerate(self.sim.moves):
            if mv.center:
                x, y = mv.center
                r = mv.radius
                box = QtCore.QRectF(at(x - r, y + r), at(x + r, y - r))
                start = round(math.degrees(mv.angle) * 16)
                span = round(math.degrees(mv.sweep) * 16)
                painted = span if i < index else 0
                if i == index:
                    painted = round(span * fraction)
                p.setPen(done)
                p.drawArc(box, start, painted)
                p.setPen(ahead)
                p.drawArc(box, start + painted, span - painted)
                continue
            if mv.start[:2] == mv.end[:2]:
                continue
            a, b = at(*mv.start[:2]), at(*mv.end[:2])
            if mv.rapid:
                if i < index:
                    p.setPen(rapid)
                    p.drawLine(a, b)
                continue
            if i < index:
                p.setPen(done)
                p.drawLine(a, b)
            elif i == index:
                p.setPen(done)
                p.drawLine(a, at(*here[:2]))
                p.setPen(ahead)
                p.drawLine(at(*here[:2]), b)
            else:
                p.setPen(ahead)
                p.drawLine(a, b)
        mv = self.sim.moves[index]
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor("#e8a020" if mv.on else "#9aa3ad"))
        p.drawEllipse(at(*here[:2]), 5, 5)


class SimulationDialog(QtWidgets.QDialog):
    """Plays a G-code program back."""

    def __init__(self, parent, text: str = "", title: str = "",
                 table=None, plunge_limit: float = 0.0) -> None:
        super().__init__(parent)
        self.setWindowTitle("G-code Simulation" + (": " + title
                                                   if title else ""))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setModal(False)
        self.resize(640, 560)
        self.table = table
        self.plunge_limit = plunge_limit
        root = QtWidgets.QVBoxLayout(self)
        self.plot = Plot(self)
        root.addWidget(self.plot, 1)
        row = QtWidgets.QHBoxLayout()
        self.play = QtWidgets.QPushButton("Play")
        self.play.setCheckable(True)
        self.play.toggled.connect(self._playing)
        row.addWidget(self.play)
        self.slider = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setValue(1000)
        self.slider.valueChanged.connect(
            lambda v: self.plot.set_t(v / 1000.0))
        row.addWidget(self.slider, 1)
        self.speed = QtWidgets.QComboBox()
        for label, k in (("1x", 1), ("10x", 10), ("50x", 50)):
            self.speed.addItem(label, k)
        self.speed.setCurrentIndex(1)
        row.addWidget(self.speed)
        opener = QtWidgets.QPushButton("Open...")
        opener.clicked.connect(self.open_file)
        row.addWidget(opener)
        root.addLayout(row)
        self.stats = QtWidgets.QLabel("")
        self.stats.setWordWrap(True)
        root.addWidget(self.stats)
        self.problems = QtWidgets.QListWidget()
        self.problems.setMaximumHeight(110)
        root.addWidget(self.problems)
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        if text:
            self.load_text(text)

    def load_text(self, text: str) -> gcode.Simulation:
        sim = gcode.simulate(text, self.table, self.plunge_limit)
        self.sim = sim
        self.plot.set_sim(sim, self.table)
        self.stats.setText("\n".join(sim.lines()))
        self.problems.clear()
        for line in sim.problems or ["Nothing looks wrong"]:
            self.problems.addItem(line)
        self.slider.setValue(1000)
        return sim

    def open_file(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open G-code", "", GCODE_FILTER)
        if path:
            with open(path, encoding="utf-8", errors="replace") as fp:
                self.load_text(fp.read())
            self.setWindowTitle("G-code Simulation: "
                                + os.path.basename(path))

    def _playing(self, on: bool) -> None:
        if on:
            if self.slider.value() >= 1000:
                self.slider.setValue(0)
            self.timer.start()
            self.play.setText("Pause")
        else:
            self.timer.stop()
            self.play.setText("Play")

    def _tick(self) -> None:
        total = max(getattr(self, "sim", None) and self.sim.seconds or 1.0,
                    1.0)
        # 40 ms of the clock is speed x 40 ms of the program
        step = 1000.0 * 0.04 * float(self.speed.currentData()) / total
        v = min(1000, self.slider.value() + max(1, int(round(step))))
        self.slider.setValue(v)
        if v >= 1000:
            self.play.setChecked(False)

    def closeEvent(self, event) -> None:
        self.timer.stop()
        super().closeEvent(event)


def write_gcode(controller) -> Optional[str]:
    """The CAM tab's Write G-code: the toolpath for its process, saved,
    and played back so it is seen before it is run."""
    doc = controller.document
    if doc is None:
        return None
    host = controller.host
    from .cam_ui import may_write, sheet_errors
    errors, cuts = sheet_errors(doc)
    if errors and not cuts:
        QtWidgets.QMessageBox.warning(host, "Write G-code", errors[0])
        return None
    if not cuts:
        QtWidgets.QMessageBox.information(
            host, "Write G-code",
            "There is no toolpath yet. Add a part to the sheet first.")
        return None
    force = False
    if errors:
        answer = QtWidgets.QMessageBox.warning(
            host, "Write G-code",
            "%d cut(s) could not be generated. Write the rest anyway?"
            % len(errors),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No)
        if answer != QtWidgets.QMessageBox.Yes:
            return None
        force = True
    suggested = os.path.join(doc.base_dir or host.project_folder(),
                             "%s.nc" % doc.title)
    path, _ = QtWidgets.QFileDialog.getSaveFileName(
        host, "Write G-code", suggested, GCODE_FILTER)
    if not path or not may_write(host, doc, path, "Write G-code"):
        return None
    try:
        files = doc.export_all("gcode", path, force=force)
    except Exception as exc:                            # noqa: BLE001
        QtWidgets.QMessageBox.critical(host, "Write G-code", str(exc))
        return None
    process = doc.cutting_process()
    host.status_message.setStyleSheet("")
    host.status_message.setText(
        "Wrote %s for %s, %d cut(s). MyPlasm's own kerf offset stays off: "
        "the path is already offset." % (
            ", ".join(os.path.basename(f) for f in files), process.name,
            cuts))
    # played back: the sheet being looked at
    shown = doc.sheet_file(path, doc.current)
    written = next((f for f in files if os.path.basename(f)
                    == os.path.basename(shown)), files[0])
    simulate(controller, written)
    return written


def simulate(controller, path: str = "") -> SimulationDialog:
    """Play back a program: the one given, else the sheet's own as it
    would be written now."""
    doc = controller.document
    host = controller.host
    text, title, table, limit = "", "", None, 0.0
    if doc is not None:
        stock = doc.stock()
        table = (stock.width, stock.height)
        process = doc.cutting_process()
        limit = process.plunge_feed if process.kind == gcode.SPINDLE else 0.0
        if not path and doc.last_report.toolpath.cuts:
            report = doc.last_report.toolpath
            text = gcode.milling(report, process, stock.thickness, doc.title) \
                if process.kind == gcode.SPINDLE \
                else gcode.plasma(report, process, doc.title)
            title = "%s, %s" % (doc.title, process.name)
    if path:
        with open(path, encoding="utf-8", errors="replace") as fp:
            text = fp.read()
        title = os.path.basename(path)
    dialog = SimulationDialog(host, text, title, table, limit)
    controller._sim_dialog = dialog
    dialog.show()
    dialog.raise_()
    return dialog
