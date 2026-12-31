"""The 3D Milling window: a part's setups and operations, the toolpaths
they make drawn on the part, played back with the cutter moving, and the
G-code saved or sent to a machine.

Setups are kept in the part (Document.machining), so they travel with it
and open again where they were left.  Each setup is one way the part is
held, top up, or turned over for the underside; each knows what the ones
before it cut, so the second does not cut air.  The engine is
core/cam3d.py.
"""

from __future__ import annotations

import math
import os
from typing import List, Optional, Tuple

import numpy as np
from PySide6 import QtCore, QtGui, QtWidgets

from ..core import cam3d
from . import icons, theme

PATH_COLOUR = "#c88a12"
RAPID_COLOUR = "#d0453a"
CUTTER_COLOUR = "#4f8fd8"
# in the light schemes, where those two are pale: what the screen shows is
# this orange and this red, 3 to 1 on any of their backdrops
PATH_ON_LIGHT = theme._screen("#994700")
RAPID_ON_LIGHT = theme._screen("#b3261e")


def path_colours() -> Tuple[str, str]:
    """The colours of the cuts and of the moves between them, for the
    scheme in use."""
    return ((PATH_COLOUR, RAPID_COLOUR) if theme.is_dark()
            else (PATH_ON_LIGHT, RAPID_ON_LIGHT))

SIDE_LABELS = (("top", "Top up"), ("bottom", "Turned over, bottom up"),
               ("front", "Front up"), ("back", "Back up"),
               ("left", "Left side up"), ("right", "Right side up"))
KINDS = (("roughing", "Roughing"), ("waterline", "Waterline"),
         ("raster", "Raster finish"))
TOOLS = (("flat", "Flat"), ("ball", "Ball"), ("bull", "Bull nose"))


def hillshade(S: np.ndarray, res: float) -> QtGui.QImage:
    """A simulated block as a picture, lit from the upper left."""
    Z = np.where(np.isfinite(S), S, np.nan)
    filled = np.where(np.isfinite(Z), Z, np.nanmin(Z) if np.isfinite(
        Z).any() else 0.0)
    gy, gx = np.gradient(filled, res)
    normal = np.dstack([-gx, -gy, np.ones_like(gx)])
    normal /= np.linalg.norm(normal, axis=2, keepdims=True)
    light = np.array([-0.5, 0.5, 0.75])
    light /= np.linalg.norm(light)
    shade = np.clip(normal @ light, 0, 1) * 0.75 + 0.25
    base = np.array([0.80, 0.68, 0.52])
    rgb = (shade[..., None] * base[None, None, :] * 255).astype(np.uint8)
    rgb[~np.isfinite(Z)] = (255, 255, 255)
    rgb = np.ascontiguousarray(rgb[::-1])         # y up
    h, w, _ = rgb.shape
    image = QtGui.QImage(rgb.data, w, h, 3 * w, QtGui.QImage.Format_RGB888)
    return image.copy()


class _Worker(QtCore.QObject):
    done = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    step = QtCore.Signal(str)

    def __init__(self, setups, tris) -> None:
        super().__init__()
        self.setups = setups
        self.tris = tris

    @QtCore.Slot()
    def run(self) -> None:
        try:
            out = cam3d.run_setups(
                self.setups, self.tris,
                progress=lambda n, s: self.step.emit(
                    "Working out %s..." % s.name))
            self.done.emit(out)
        except Exception as exc:                  # noqa: BLE001
            self.failed.emit(str(exc))


class MillWindow(QtWidgets.QWidget):
    """See the module's notes.  A panel, docked beside the 3D view so the
    part and its toolpaths stay in sight."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.document = host.document
        self.setWindowTitle("3D Milling: %s" % os.path.splitext(
            os.path.basename(self.document.path or "Part"))[0])
        self.setWindowIcon(icons.icon("toolpath", 24))
        self.setMinimumWidth(430)
        self.setups: List[cam3d.Setup] = [
            cam3d.Setup.from_dict(s) for s in
            getattr(self.document, "machining", [])] or [
            cam3d.Setup.starter()]
        self.results: List[Tuple[cam3d.MillResult, np.ndarray]] = []
        self.tris: Optional[np.ndarray] = None
        self._thread = None
        self._cutter = None
        self._cutter_tool = None
        self._timeline: List[Tuple[float, np.ndarray, np.ndarray]] = []
        self._play_at = 0.0
        self._playing = QtCore.QTimer(self)
        self._playing.setInterval(30)
        self._playing.timeout.connect(self._advance)
        self._clock = QtCore.QElapsedTimer()
        self._filling = False
        self.machine_window = None

        root = QtWidgets.QVBoxLayout(self)
        # -- setups
        box = QtWidgets.QGroupBox("Setups: how the part is held, in order")
        sl = QtWidgets.QGridLayout(box)
        self.setup_list = QtWidgets.QListWidget()
        self.setup_list.setMaximumHeight(64)
        sl.addWidget(self.setup_list, 0, 0)
        side = QtWidgets.QFormLayout()
        self.side = QtWidgets.QComboBox()
        for key, label in SIDE_LABELS:
            self.side.addItem(label, key)
        self.margin = QtWidgets.QDoubleSpinBox()
        self.margin.setRange(0, 200)
        self.margin.setSuffix(" mm")
        self.top = QtWidgets.QDoubleSpinBox()
        self.top.setRange(0, 200)
        self.top.setSuffix(" mm")
        side.addRow("Up", self.side)
        side.addRow("Stock round it", self.margin)
        side.addRow("Stock above it", self.top)
        sl.addLayout(side, 1, 0)
        buttons = QtWidgets.QVBoxLayout()
        add = QtWidgets.QPushButton("Add Setup")
        add.setToolTip("Another setup, turned over for the underside")
        add.clicked.connect(self.add_setup)
        remove = QtWidgets.QPushButton("Remove")
        remove.clicked.connect(self.remove_setup)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        sl.addLayout(buttons, 0, 1, 2, 1)
        root.addWidget(box)

        # -- operations
        box = QtWidgets.QGroupBox("Operations, in order")
        ol = QtWidgets.QVBoxLayout(box)
        self.table = QtWidgets.QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["Operation", "Tool", "\u00d8 mm", "Stepover", "Stepdown",
             "Leave", "Feed", "Spindle", "Angle"])
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectRows)
        self.table.setToolTip("The paths of the operation picked here are "
                              "the ones drawn on the part")
        self.table.currentCellChanged.connect(
            lambda *_a: self.draw_paths())
        self.table.setMinimumHeight(120)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        ol.addWidget(self.table)
        row = QtWidgets.QHBoxLayout()
        for text, fn in (("Add Roughing", lambda: self.add_op("roughing")),
                         ("Add Waterline", lambda: self.add_op("waterline")),
                         ("Add Raster", lambda: self.add_op("raster")),
                         ("Remove", self.remove_op)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        row.addStretch(1)
        ol.addLayout(row)
        root.addWidget(box, 1)

        # -- results
        mid = QtWidgets.QVBoxLayout()
        left = QtWidgets.QVBoxLayout()
        self.generate_button = QtWidgets.QPushButton("Generate Toolpaths")
        self.generate_button.setIcon(icons.icon("toolpath", 20))
        self.generate_button.clicked.connect(self.generate)
        left.addWidget(self.generate_button)
        self.report = QtWidgets.QLabel("Not worked out yet.")
        self.report.setWordWrap(True)
        self.report.setAlignment(QtCore.Qt.AlignTop)
        left.addWidget(self.report, 1)
        play = QtWidgets.QHBoxLayout()
        self.play_button = QtWidgets.QPushButton("Play")
        self.play_button.clicked.connect(self.toggle_play)
        self.speed = QtWidgets.QComboBox()
        for s in (1, 5, 20, 100, 500):
            self.speed.addItem("%dx" % s, s)
        self.speed.setCurrentIndex(2)
        play.addWidget(self.play_button)
        play.addWidget(self.speed)
        left.addLayout(play)
        self.scrub = QtWidgets.QSlider(QtCore.Qt.Horizontal)
        self.scrub.setRange(0, 1000)
        self.scrub.sliderMoved.connect(self._scrubbed)
        left.addWidget(self.scrub)
        out = QtWidgets.QHBoxLayout()
        export = QtWidgets.QPushButton("Save G-code...")
        export.clicked.connect(self.export)
        send = QtWidgets.QPushButton("Machine...")
        send.setToolTip("Connect to a machine and run this setup, or hand "
                        "it the file")
        send.clicked.connect(self.open_machine)
        out.addWidget(export)
        out.addWidget(send)
        left.addLayout(out)
        mid.addLayout(left, 1)
        self.picture = QtWidgets.QLabel()
        self.picture.setMinimumSize(260, 170)
        self.picture.setAlignment(QtCore.Qt.AlignCenter)
        self.picture.setStyleSheet("background: #ffffff; border: 1px "
                                   "solid #c8c8c8;")
        self.picture.setToolTip("The block as the simulation leaves it, "
                                "seen from above")
        mid.addWidget(self.picture, 1)
        root.addLayout(mid)

        self.setup_list.currentRowChanged.connect(self._show_setup)
        self.side.currentIndexChanged.connect(self._store_setup)
        self.margin.valueChanged.connect(self._store_setup)
        self.top.valueChanged.connect(self._store_setup)
        self._fill_setups()
        self.setup_list.setCurrentRow(0)

    # -- setups -------------------------------------------------------------

    def setup(self) -> cam3d.Setup:
        return self.setups[max(0, self.setup_list.currentRow())]

    def _fill_setups(self) -> None:
        at = max(0, self.setup_list.currentRow())
        self.setup_list.blockSignals(True)
        self.setup_list.clear()
        for s in self.setups:
            self.setup_list.addItem("%s  (%s)" % (
                s.name, dict(SIDE_LABELS).get(s.side, s.side)))
        self.setup_list.setCurrentRow(min(at, len(self.setups) - 1))
        self.setup_list.blockSignals(False)

    def _show_setup(self, _row: int = 0) -> None:
        s = self.setup()
        self._filling = True
        self.side.setCurrentIndex(max(0, self.side.findData(s.side)))
        self.margin.setValue(s.margin)
        self.top.setValue(s.top)
        self._fill_ops()
        self._filling = False
        self.draw_paths()

    def _store_setup(self) -> None:
        if self._filling:
            return
        s = self.setup()
        s.side = self.side.currentData() or "top"
        s.margin = self.margin.value()
        s.top = self.top.value()
        self._fill_setups()
        self._keep()

    def add_setup(self) -> None:
        used = {s.side for s in self.setups}
        side = "bottom" if "bottom" not in used else "top"
        self.setups.append(cam3d.Setup.starter(
            "Setup %d" % (len(self.setups) + 1), side))
        self._fill_setups()
        self.setup_list.setCurrentRow(len(self.setups) - 1)
        self._keep()

    def remove_setup(self) -> None:
        if len(self.setups) <= 1:
            return
        del self.setups[self.setup_list.currentRow()]
        self._fill_setups()
        self._show_setup()
        self._keep()

    # -- operations ---------------------------------------------------------

    def _fill_ops(self) -> None:
        t = self.table
        ops = self.setup().operations
        t.setRowCount(len(ops))
        for r, op in enumerate(ops):
            kind = QtWidgets.QComboBox()
            for key, label in KINDS:
                kind.addItem(label, key)
            kind.setCurrentIndex(max(0, kind.findData(op.kind)))
            tool = QtWidgets.QComboBox()
            for key, label in TOOLS:
                tool.addItem(label, key)
            tool.setCurrentIndex(max(0, tool.findData(op.tool.kind)))
            t.setCellWidget(r, 0, kind)
            t.setCellWidget(r, 1, tool)
            for c, value, suffix, low, high, decimals in (
                    (2, op.tool.diameter, "", 0.1, 100, 2),
                    (3, op.stepover, "", 0.01, 100, 2),
                    (4, op.stepdown, "", 0.01, 100, 2),
                    (5, op.allowance, "", 0, 20, 2),
                    (6, op.feed, "", 1, 50000, 0),
                    (7, op.spindle, "", 0, 60000, 0),
                    (8, op.angle if op.kind == "raster" else op.steep,
                     "°", 0, 180, 0)):
                box = QtWidgets.QDoubleSpinBox()
                box.setRange(low, high)
                box.setDecimals(decimals)
                box.setSuffix(suffix)
                box.setValue(value)
                box.valueChanged.connect(self._store_ops)
                t.setCellWidget(r, c, box)
            kind.currentIndexChanged.connect(self._store_ops)
            tool.currentIndexChanged.connect(self._store_ops)
        t.resizeColumnsToContents()

    def _store_ops(self, *_a) -> None:
        if self._filling:
            return
        t = self.table
        ops = self.setup().operations
        for r, op in enumerate(ops):
            op.kind = t.cellWidget(r, 0).currentData()
            op.tool.kind = t.cellWidget(r, 1).currentData()
            op.tool.diameter = t.cellWidget(r, 2).value()
            op.stepover = t.cellWidget(r, 3).value()
            op.stepdown = t.cellWidget(r, 4).value()
            op.allowance = t.cellWidget(r, 5).value()
            op.feed = t.cellWidget(r, 6).value()
            op.spindle = t.cellWidget(r, 7).value()
            if op.kind == "raster":
                op.angle = t.cellWidget(r, 8).value()
            else:
                op.steep = t.cellWidget(r, 8).value()
        self._keep()

    def add_op(self, kind: str) -> None:
        tool = cam3d.Tool("flat" if kind == "roughing" else "ball",
                          6.0 if kind == "roughing" else 3.0)
        number = max((o.tool.number for o in self.setup().operations),
                     default=0) + 1
        tool.number = number
        self.setup().operations.append(cam3d.Operation(
            kind, tool, stepover=tool.diameter * (0.45 if kind == "roughing"
                                                  else 0.1),
            stepdown=2.0 if kind == "roughing" else 0.4,
            allowance=0.3 if kind == "roughing" else 0.0,
            steep=45.0 if kind == "waterline" else 0.0))
        self._filling = True
        self._fill_ops()
        self._filling = False
        self._keep()

    def remove_op(self) -> None:
        r = self.table.currentRow()
        ops = self.setup().operations
        if 0 <= r < len(ops):
            del ops[r]
            self._filling = True
            self._fill_ops()
            self._filling = False
            self._keep()

    def _keep(self) -> None:
        """Into the part, to be saved with it."""
        self.document.machining = [s.to_dict() for s in self.setups]
        self.document.modified = True
        self.results = []
        if hasattr(self.host, "update_title"):
            self.host.update_title()

    # -- working it out -----------------------------------------------------

    def generate(self) -> None:
        shape = getattr(self.document, "shape", None)
        if shape is None:
            QtWidgets.QMessageBox.information(self, "3D Milling",
                                              "The part has no body yet.")
            return
        if self._thread is not None:
            return
        self.stop_play()
        self.generate_button.setEnabled(False)
        self.report.setText("Meshing the part...")
        QtWidgets.QApplication.processEvents()
        self.tris = cam3d.triangles(shape, 0.01)
        setups = [cam3d.Setup.from_dict(s.to_dict()) for s in self.setups]
        self._thread = QtCore.QThread(self)
        self._worker = _Worker(setups, self.tris)
        self._worker.moveToThread(self._thread)
        self._thread.started.connect(self._worker.run)
        self._worker.step.connect(self.report.setText)
        self._worker.done.connect(self._generated)
        self._worker.failed.connect(self._failed)
        self._thread.start()

    def _finish_thread(self) -> None:
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait()
            self._thread = None
        self.generate_button.setEnabled(True)

    def _failed(self, message: str) -> None:
        self._finish_thread()
        self.report.setText("Could not work it out: %s" % message)

    def _generated(self, results) -> None:
        self._finish_thread()
        self.results = results
        lines = []
        total = 0.0
        for setup, (result, left) in zip(self.setups, results):
            H = result.part
            near = np.minimum.reduce([np.roll(np.roll(H, a, 0), b, 1)
                                      for a in (-1, 0, 1)
                                      for b in (-1, 0, 1)])
            gouge = float(np.nanmax(np.where(np.isfinite(left), near - left,
                                             -np.inf)))
            minutes = sum(p.machining_minutes() for p in result.toolpaths)
            total += minutes
            lines.append("<b>%s</b>, %s: %.0f min%s" % (
                setup.name, dict(SIDE_LABELS).get(setup.side),
                minutes, "" if gouge <= 0.05 else
                "  <span style='color:#c0392b'>cuts %.2f mm into the "
                "part</span>" % gouge))
            for p in result.toolpaths:
                lines.append("&nbsp;&nbsp;%s: %.1f m, %.0f min" % (
                    p.operation.label(), p.cutting_length() / 1000.0,
                    p.machining_minutes()))
        lines.append("All of it: about %.0f min of machining." % total)
        self.report.setText("<br>".join(lines))
        self.draw_paths()

    # -- the model ------------------------------------------------------------

    def _current(self):
        at = self.setup_list.currentRow()
        if not self.results or not 0 <= at < len(self.results):
            return None
        return self.results[at]

    def _part_stock(self) -> Optional[cam3d.Stock]:
        if self.tris is None:
            return None
        return cam3d.Stock.around(self.tris, side=self.setup().margin,
                                  top=self.setup().top)

    def draw_paths(self) -> None:
        viewport = self.host.viewport
        viewport.clear_preview()
        self._cutter = None
        found = self._current()
        if found is None:
            self.picture.clear()
            viewport.redraw()
            return
        result, left = found
        image = hillshade(left, result.grid.res)
        self.picture.setPixmap(QtGui.QPixmap.fromImage(image).scaled(
            self.picture.size(), QtCore.Qt.KeepAspectRatio,
            QtCore.Qt.SmoothTransformation))
        stock = self._part_stock()
        side = result.side
        # the operation picked in the table, or the first: all of them at
        # once hide the part under a mat of lines
        row = self.table.currentRow()
        shown = [result.toolpaths[row]] if 0 <= row < len(
            result.toolpaths) else result.toolpaths[:1]
        from OCP.BRep import BRep_Builder
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
        from OCP.TopoDS import TopoDS_Compound
        from OCP.gp import gp_Pnt
        cuts, moves = path_colours()
        for kinds, colour, width in ((("feed", "plunge"), cuts, 1.2),
                                     (("rapid",), moves, 1.0)):
            builder = BRep_Builder()
            compound = TopoDS_Compound()
            builder.MakeCompound(compound)
            count = 0
            for path in shown:
                for kind, pts in path.moves:
                    if kind not in kinds or len(pts) < 2:
                        continue
                    world = cam3d.unorient(pts, stock, side)
                    poly = BRepBuilderAPI_MakePolygon()
                    last = None
                    for p in world:
                        if last is not None and np.allclose(p, last):
                            continue
                        poly.Add(gp_Pnt(float(p[0]), float(p[1]),
                                        float(p[2])))
                        last = p
                    if poly.IsDone():
                        builder.Add(compound, poly.Wire())
                        count += 1
            if count:
                viewport.draw_shape(compound, colour, width, preview=True,
                                    dashed=kinds == ("rapid",))
        self._timeline = self._build_timeline(result, stock)
        self._place_cutter(self._timeline[0][1] if self._timeline
                           else None)
        viewport.redraw()

    def _build_timeline(self, result, stock):
        """Every point the cutter passes, with when it gets there, in the
        part's own coordinates."""
        out = []
        t = 0.0
        last = None
        for path in result.toolpaths:
            op = path.operation
            for kind, pts in path.moves:
                world = cam3d.unorient(pts, stock, result.side)
                speed = {"rapid": 5000.0, "plunge": op.plunge}.get(kind,
                                                                    op.feed)
                for p in world:
                    if last is not None:
                        t += float(np.linalg.norm(p - last)) / max(
                            speed / 60.0, 1e-6)
                    out.append((t, p, op.tool))
                    last = p
        return out

    def _place_cutter(self, point, tool=None) -> None:
        if point is None:
            return
        found = self._current()
        if found is None:
            return
        viewport = self.host.viewport
        tool = tool or found[0].toolpaths[0].operation.tool
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
        from OCP.AIS import AIS_Shape
        from OCP.TopLoc import TopLoc_Location
        from OCP.gp import gp_Ax1, gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
        if self._cutter is None or self._cutter_tool != (tool.kind,
                                                          tool.diameter):
            if self._cutter is not None:
                viewport.context.Remove(self._cutter, False)
            shape = BRepPrimAPI_MakeCylinder(
                gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)),
                tool.diameter / 2.0, max(20.0, tool.diameter * 5)).Shape()
            ais = AIS_Shape(shape)
            from .viewport import _col
            ais.SetColor(_col(CUTTER_COLOUR))
            ais.SetDisplayMode(1)
            self._cutter = viewport._add(ais, True)
            # finite, or OCCT draws it as an outline only
            ais.SetInfiniteState(False)
            viewport.context.Redisplay(ais, False)
            self._cutter_tool = (tool.kind, tool.diameter)
        # the spindle points up out of the stock in the setup's own frame:
        # turned back into the part's
        stock = self._part_stock()
        side = found[0].side
        up = cam3d.unorient(np.array([[0.0, 0.0, 1.0]]), stock, side)[0] - \
            cam3d.unorient(np.array([[0.0, 0.0, 0.0]]), stock, side)[0]
        trsf = gp_Trsf()
        z = gp_Dir(0, 0, 1)
        axis = gp_Dir(*[float(c) for c in up])
        if not z.IsParallel(axis, 1e-9):
            rot = gp_Trsf()
            rot.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), z.Crossed(axis)),
                            z.Angle(axis))
            trsf = rot
        elif z.IsOpposite(axis, 1e-9):
            trsf.SetRotation(gp_Ax1(gp_Pnt(0, 0, 0), gp_Dir(1, 0, 0)),
                             math.pi)
        move = gp_Trsf()
        move.SetTranslation(gp_Vec(*[float(c) for c in point]))
        viewport.context.SetLocation(self._cutter,
                                     TopLoc_Location(move.Multiplied(trsf)))
        viewport.view.Redraw()

    # -- playing it -----------------------------------------------------------

    def toggle_play(self) -> None:
        if self._playing.isActive():
            self.stop_play()
            return
        if not self._timeline:
            if not self.results:
                self.generate()
            return
        if self._play_at >= self._timeline[-1][0]:
            self._play_at = 0.0
        self._clock.start()
        self._playing.start()
        self.play_button.setText("Pause")

    def stop_play(self) -> None:
        self._playing.stop()
        self.play_button.setText("Play")

    def _advance(self) -> None:
        seconds = self._clock.restart() / 1000.0
        self._play_at += seconds * (self.speed.currentData() or 1)
        self._show_time(self._play_at)
        end = self._timeline[-1][0] if self._timeline else 0.0
        if end > 0:
            self.scrub.blockSignals(True)
            self.scrub.setValue(int(1000 * min(1.0, self._play_at / end)))
            self.scrub.blockSignals(False)
        if self._play_at >= end:
            self.stop_play()

    def _scrubbed(self, value: int) -> None:
        if not self._timeline:
            return
        self._play_at = self._timeline[-1][0] * value / 1000.0
        self._show_time(self._play_at)

    def _show_time(self, at: float) -> None:
        line = self._timeline
        if not line:
            return
        lo, hi = 0, len(line) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if line[mid][0] < at:
                lo = mid + 1
            else:
                hi = mid
        t1, p1, tool = line[lo]
        if lo > 0 and t1 > at:
            t0, p0, _tool = line[lo - 1]
            f = (at - t0) / max(t1 - t0, 1e-9)
            point = p0 + (p1 - p0) * f
        else:
            point = p1
        self._place_cutter(point, tool)

    # -- G-code -------------------------------------------------------------

    def gcode(self, at: Optional[int] = None) -> Tuple[str, str]:
        at = self.setup_list.currentRow() if at is None else at
        result = self.results[at][0]
        stem = os.path.splitext(os.path.basename(
            self.document.path or "part"))[0]
        name = "%s - %s.nc" % (stem, self.setups[at].name)
        return name, cam3d.gcode(result, title=stem)

    def export(self) -> None:
        if not self.results:
            self.generate()
            return
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Save the G-code of every setup in",
            os.path.dirname(self.document.path or ""))
        if not folder:
            return
        written = []
        for n in range(len(self.results)):
            name, text = self.gcode(n)
            path = os.path.join(folder, name)
            if os.path.exists(path):
                answer = QtWidgets.QMessageBox.question(
                    self, "Save G-code", "%s is there already. Replace it?"
                    % name)
                if answer != QtWidgets.QMessageBox.Yes:
                    continue
            with open(path, "w", encoding="ascii", newline="\n") as f:
                f.write(text)
            written.append(name)
        if written:
            self.report.setText(self.report.text() + "<br>Saved: %s" %
                                ", ".join(written))

    # -- the machine ----------------------------------------------------------

    def open_machine(self) -> None:
        from .machine_ui import MachineWindow
        if self.machine_window is None:
            self.machine_window = self.host.machine_panel()
            self.machine_window.position.connect(self._machine_at)
        if self.results:
            self.machine_window.load(*self.gcode())
        self.host.show_machine()

    def _machine_at(self, x: float, y: float, z: float) -> None:
        """The real head, where the program's coordinates put it on the
        part: the origin is the top of the stock at its lower left."""
        found = self._current()
        if found is None or self._playing.isActive():
            return
        result = found[0]
        s = result.stock
        here = np.array([[x + s.xmin, y + s.ymin, z + s.zmax]])
        point = cam3d.unorient(here, self._part_stock(), result.side)[0]
        self._place_cutter(point)

    def hideEvent(self, event) -> None:
        self.stop_play()
        self.host.viewport.clear_preview()
        self.host.viewport.redraw()
        super().hideEvent(event)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.results:
            self.draw_paths()
