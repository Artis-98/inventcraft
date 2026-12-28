"""The window's side of inspect, analysis and generators (0.6.0 batch 6).

* the live readout on the status bar: what is selected, measured, with no
  command started;
* Contents: a part filled (a spool's filament) for its physical
  properties;
* Analysis: zebra, curvature, draft and wall thickness painted on the
  part, with a legend;
* Region Properties: a cut's or a flat face's area, centroid, second
  moments and moduli;
* Compare: the part against an older file, its faces new and gone shown;
* Check: the assembly checks (interference, clearance, motion sweep,
  play, order, tool access, fasteners, tip-over, thermal) as one list
  of findings, each shown in the view when clicked;
* the generators: Bolted Connection and Insert Fasteners, Bearing, Shaft,
  Spur Gears, Pulley and Spring; and the Hand Checks.

Every dialog does its work in ``apply()`` or ``run()``, so a test can fill
it in and press nothing.
"""
from __future__ import annotations

import os
import tempfile
import threading
from typing import Any, Dict, List, Optional, Sequence

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import asmcheck, generators as gen, inspection, kernel
from ..core import units as unitlib
from . import icons
from .theme import C

AXES = (("+Z", (0, 0, 1)), ("-Z", (0, 0, -1)), ("+X", (1, 0, 0)),
        ("-X", (-1, 0, 0)), ("+Y", (0, 1, 0)), ("-Y", (0, -1, 0)))
LEVEL_COLOUR = {"fault": "#d23c2a", "warning": "#d99a00", "note": "",
                "ok": "#2e9a46"}


def _num(text: Any, fallback: float = 0.0) -> float:
    try:
        return float(str(text).replace(",", ".").split()[0])
    except (ValueError, IndexError):
        return fallback


def _hex(c) -> str:
    return "#%02x%02x%02x" % tuple(int(max(0, min(1, v)) * 255)
                                   for v in c[:3])


class _Panel(QtWidgets.QDialog):
    """A tool window: a form on top, a read-out below, buttons."""

    def __init__(self, host, title: str, icon: str = "") -> None:
        super().__init__(host)
        self.host = host
        self.setWindowTitle(title)
        if icon:
            self.setWindowIcon(icons.icon(icon, 24))
        self.setWindowFlags(QtCore.Qt.Tool | QtCore.Qt.WindowTitleHint
                            | QtCore.Qt.WindowCloseButtonHint)
        self.setMinimumWidth(380)
        self.layout_ = QtWidgets.QVBoxLayout(self)
        self.form = QtWidgets.QFormLayout()
        self.layout_.addLayout(self.form)
        from .reportview import ReportView
        self.out = ReportView("", self)
        self.out.setMinimumHeight(140)
        self.layout_.addWidget(self.out, 1)
        self.buttons = QtWidgets.QHBoxLayout()
        self.layout_.addLayout(self.buttons)
        self._drawn: List = []

    def line(self, label: str, text: str = "", tip: str = ""
             ) -> QtWidgets.QLineEdit:
        w = QtWidgets.QLineEdit(str(text))
        if tip:
            w.setToolTip(tip)
        self.form.addRow(label, w)
        return w

    def combo(self, label: str, items) -> QtWidgets.QComboBox:
        w = QtWidgets.QComboBox()
        for text, data in items:
            w.addItem(text, data)
        self.form.addRow(label, w)
        return w

    def button(self, text: str, slot, tip: str = "") -> QtWidgets.QPushButton:
        b = QtWidgets.QPushButton(text)
        if tip:
            b.setToolTip(tip)

        def pressed(_checked=False, fn=slot):
            try:
                fn()
            except gen.NotSaved:
                pass                    # said already, in a message
            except Exception as exc:                    # noqa: BLE001
                self.fail(exc)
        b.clicked.connect(pressed)
        self.buttons.addWidget(b)
        return b

    def finish_buttons(self) -> None:
        self.buttons.addStretch(1)
        copy = QtWidgets.QPushButton("Copy")
        copy.clicked.connect(lambda: QtWidgets.QApplication.clipboard()
                             .setText(self.out.toPlainText()))
        self.buttons.addWidget(copy)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        self.buttons.addWidget(close)

    def say(self, lines: Sequence[str]) -> None:
        self.out.setPlainText("\n".join(str(v) for v in lines))

    def fail(self, exc: Exception) -> None:
        self.say(["Could not: %s" % exc])

    @property
    def viewport(self):
        return self.host.viewport

    def clear_drawn(self) -> None:
        self.viewport.remove_drawn(self._drawn)
        self._drawn = []
        self.viewport.redraw()

    def closeEvent(self, event) -> None:
        self.clear_drawn()
        picker = getattr(self, "picker", None)
        if picker is not None and hasattr(picker, "close"):
            picker.close()
        super().closeEvent(event)

    def unit(self) -> str:
        doc = getattr(self.host, "active_document", None)
        return unitlib.known(getattr(doc, "units", "mm") or "mm")


# ---------------------------------------------------------- 49: readout

class LiveReadout(QtWidgets.QLabel):
    """What is selected, measured, on the status bar: no command needed."""

    LIMIT = 60
    _ready = QtCore.Signal(int, str)

    def __init__(self, host) -> None:
        super().__init__("")
        self.host = host
        self._gen = 0
        self._inflight: Dict[Any, List[Any]] = {}
        self._ready.connect(self._apply_ready)
        self.setObjectName("liveReadout")
        self.setToolTip("What is selected, measured: one pick's size, two "
                        "picks' distance, a set's total")
        self.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)

    @staticmethod
    def _uncached_pieces(shapes):
        """Return ``(parts, what)`` needing measurement, or ``([], '')``."""
        from OCP.BRepAdaptor import BRepAdaptor_Surface
        from OCP.GeomAbs import (
            GeomAbs_Cone, GeomAbs_Cylinder, GeomAbs_Plane, GeomAbs_Sphere,
            GeomAbs_Torus,
        )
        from OCP.TopAbs import (
            TopAbs_COMPOUND, TopAbs_COMPSOLID, TopAbs_FACE, TopAbs_SHELL,
            TopAbs_SOLID,
        )
        from OCP.TopoDS import TopoDS
        from ..core import kernel

        analytic = (
            GeomAbs_Plane, GeomAbs_Cylinder, GeomAbs_Cone, GeomAbs_Sphere,
            GeomAbs_Torus,
        )
        if len(shapes) == 2:
            return [], ""
        if len(shapes) == 1:
            s = shapes[0]
            if s is None or s.IsNull():
                return [], ""
            st = s.ShapeType()
            if st in (TopAbs_SOLID, TopAbs_SHELL, TopAbs_COMPOUND,
                      TopAbs_COMPSOLID):
                parts = [p for p in kernel._measured_pieces(s)
                         if kernel._measured(p, "volume") is None]
                return (parts, "Body") if parts else ([], "")
            if st == TopAbs_FACE:
                if kernel._measured(s, "area") is not None:
                    return [], ""
                try:
                    if BRepAdaptor_Surface(TopoDS.Face_s(s)).GetType() not in analytic:
                        return [s], "Face"
                except Exception:                       # noqa: BLE001
                    return [s], "Face"
                return [], ""
            return [], ""
        todo = []
        for s in shapes:
            if s is None or s.IsNull() or s.ShapeType() != TopAbs_FACE:
                continue
            if kernel._measured(s, "area") is not None:
                continue
            try:
                if BRepAdaptor_Surface(TopoDS.Face_s(s)).GetType() not in analytic:
                    todo.append(s)
            except Exception:                           # noqa: BLE001
                todo.append(s)
        return (todo, "%d faces" % len(shapes)) if todo else ([], "")

    def _apply_ready(self, gen: int, text: str) -> None:
        if gen == self._gen:
            self.setText(text)

    def _measure_via_workers(self, parts, snap, unit: str, gen: int) -> bool:
        """Offload uncached BRepGProp pieces to separate worker processes so
        the GUI never contends on Python's GIL while OCP integrates.
        """
        from ..core import kernel, workers
        helpers = workers.pool()
        if helpers is None or helpers.ready < 1:
            return False
        key = tuple(hash(p) for p in parts)
        if key in self._inflight:
            # Already measuring these exact pieces in workers: attach this
            # generation to the existing batch instead of duplicating work.
            self._inflight[key].append((gen, snap, unit))
            return True
        try:
            import uuid
            from OCP.BinTools import BinTools, BinTools_FormatVersion
            from OCP.BRep import BRep_Builder
            from OCP.TopoDS import TopoDS_Compound
            from ..core.worker import _bodies_folder

            whole = TopoDS_Compound()
            builder = BRep_Builder()
            builder.MakeCompound(whole)
            for part in parts:
                builder.Add(whole, part)
            path = os.path.join(_bodies_folder(), uuid.uuid4().hex + ".bin")
            BinTools.Write_s(
                whole, path, False, False,
                BinTools_FormatVersion.BinTools_FormatVersion_CURRENT)
            # Fan out one piece per worker (up to ready count)
            ready = max(1, helpers.ready)
            shares: List[List[int]] = [[] for _ in range(min(ready, len(parts)))]
            for idx in range(len(parts)):
                shares[idx % len(shares)].append(idx)
            futures = [helpers.submit("measure", path=path, indices=share)
                       for share in shares if share]
        except Exception:                               # noqa: BLE001
            return False

        self._inflight[key] = [(gen, snap, unit)]

        def _collect() -> None:
            try:
                for fut in futures:
                    try:
                        ans = fut.result(timeout=300)
                    except Exception:                   # noqa: BLE001
                        continue
                    for index, vol, moment, area in ans.get("measures", []):
                        kernel.remember_measure(parts[index], "volume",
                                                (vol, tuple(moment)))
                        kernel.remember_measure(parts[index], "area", (area,))
            finally:
                try:
                    os.remove(path)
                except OSError:
                    pass
                waiters = self._inflight.pop(key, [])
            if not waiters:
                return
            last_gen, last_snap, last_unit = waiters[-1]
            try:
                text = inspection.readout(last_snap, last_unit)
            except Exception:                           # noqa: BLE001
                text = ""
            try:
                self._ready.emit(last_gen, text)
            except RuntimeError:
                pass

        threading.Thread(target=_collect, name="inventcraft-live-readout",
                         daemon=True).start()
        return True

    def update_from_view(self) -> None:
        self._gen += 1
        gen = self._gen
        host = self.host
        if getattr(host, "measure_dialog", None) is not None:
            self.setText("")
            return
        try:
            shapes = host.viewport.selected_shapes()
        except Exception:                               # noqa: BLE001
            shapes = []
        if not shapes or len(shapes) > self.LIMIT:
            self.setText("")
            return
        doc = getattr(host, "active_document", None)
        unit = unitlib.known(getattr(doc, "units", "mm") or "mm")
        todo, placeholder = self._uncached_pieces(shapes)
        if not todo:
            try:
                self.setText(inspection.readout(shapes, unit))
            except Exception:                           # noqa: BLE001
                self.setText("")
            return

        # Keep the GUI completely live while BRepGProp integrates uncached
        # freeform faces or multi-body solids in the background.
        self.setText("%s: measuring..." % placeholder)
        snap = list(shapes)
        if self._measure_via_workers(todo, snap, unit, gen):
            return

        def _worker() -> None:
            try:
                text = inspection.readout(snap, unit)
            except Exception:                           # noqa: BLE001
                text = ""
            try:
                self._ready.emit(gen, text)
            except RuntimeError:
                pass

        threading.Thread(target=_worker, name="inventcraft-live-readout",
                         daemon=True).start()


# --------------------------------------------------------- 52: contents

class ContentsDialog(_Panel):
    """What is in the part: name and mass, counted in its physical
    properties (and in an assembly's mass and centre of gravity)."""

    def __init__(self, host) -> None:
        super().__init__(host, "Contents", "contents")
        self.doc = host.document
        held = inspection.contents(self.doc)
        self.name = self.line("What", held[0] if held else "Filament",
                              "What the part holds")
        self.mass = self.line("Mass", self.doc.properties.get(
            inspection.CONTENTS_MASS, "") if held else "",
            "As typed: 1 kg, 750 g")
        self.centre = self.line("Centre", self.doc.properties.get(
            inspection.CONTENTS_CENTRE, ""),
            "x, y, z of the contents' centre; empty for the part's own")
        self.button("Apply", self.apply)
        self.button("Empty", self.empty)
        self.finish_buttons()
        self.show_numbers()

    def show_numbers(self) -> None:
        props = self.doc.mass_properties()
        unit = self.unit()
        if not props:
            self.say(["No body yet."])
            return
        lines = []
        if "contents_g" in props:
            lines += ["Empty  %s" % unitlib.mass_text(props["empty_mass_g"],
                                                      unit, 5),
                      "%s  %s" % (props["contents"], unitlib.mass_text(
                          props["contents_g"], unit, 5))]
        lines.append("Mass   %s" % unitlib.mass_text(props["mass_g"], unit,
                                                     5))
        lines.append("Centre %s" % ", ".join("%.4g" % c
                                             for c in props["centre"]))
        self.say(lines)

    def apply(self) -> None:
        mass = self.mass.text().strip()
        if mass and inspection.grams(mass) is None:
            self.say(["A mass reads like 1 kg or 750 g."])
            return
        centre = None
        if self.centre.text().strip():
            parts = [_num(v) for v in self.centre.text().replace(
                ";", ",").split(",")]
            if len(parts) == 3:
                centre = parts
        self.doc.push_undo()
        inspection.set_contents(self.doc, self.name.text().strip(), mass,
                                centre)
        self.doc.modified = True
        self._refresh()

    def empty(self) -> None:
        self.doc.push_undo()
        inspection.set_contents(self.doc, "", 0)
        self.doc.modified = True
        self.mass.setText("")
        self._refresh()

    def _refresh(self) -> None:
        self.show_numbers()
        try:
            self.host.properties.update_from(self.doc)
            self.host._update_title()
        except Exception:                               # noqa: BLE001
            pass


# ------------------------------------------------------- 54, 56: maps

class AnalysisDialog(_Panel):
    """A map painted on the part: zebra, curvature, draft, thickness."""

    KINDS = (("Zebra", "zebra"), ("Curvature", "curvature"),
             ("Draft", "draft"), ("Wall Thickness", "thickness"))

    def __init__(self, host, kind: str = "draft") -> None:
        super().__init__(host, "Analysis", "zebra")
        self.kind = self.combo("Show", self.KINDS)
        self.kind.setCurrentIndex(max(0, self.kind.findData(kind)))
        self.pull = self.combo("Pull direction", AXES)
        self.minimum = self.line("Least draft", "1", "Degrees")
        self.wall = self.line("Thinnest allowed", "1.2", "Millimetres")
        self.curve = self.combo("Curvature", (("Mean", "mean"),
                                              ("Gaussian", "gaussian")))
        self.legend = QtWidgets.QLabel("")
        self.legend.setTextFormat(QtCore.Qt.RichText)
        self.layout_.insertWidget(1, self.legend)
        self.kind.currentIndexChanged.connect(self._options)
        self.button("Show", self.run)
        self.button("Clear", self.clear_map)
        self.finish_buttons()
        self.result = None
        self._options()

    def clear_map(self) -> None:
        self.clear_drawn()
        self.viewport.set_model_shown(True)

    def closeEvent(self, event) -> None:
        self.viewport.set_model_shown(True)
        super().closeEvent(event)

    def _options(self) -> None:
        k = self.kind.currentData()
        for w, kinds in ((self.pull, ("draft",)), (self.minimum, ("draft",)),
                         (self.wall, ("thickness",)),
                         (self.curve, ("curvature",))):
            w.setVisible(k in kinds)
            label = self.form.labelForField(w)
            if label is not None:
                label.setVisible(k in kinds)

    def shape(self):
        doc = self.host.active_document
        return getattr(doc, "shape", None)

    def run(self):
        shape = self.shape()
        if shape is None:
            self.say(["There is no body to look at."])
            return None
        k = self.kind.currentData()
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            if k == "draft":
                found = inspection.draft(shape, self.pull.currentData(),
                                         _num(self.minimum.text(), 1.0))
            elif k == "thickness":
                found = inspection.thickness(shape,
                                             _num(self.wall.text(), 1.2))
            elif k == "curvature":
                found = inspection.curvature(shape, self.curve.currentData())
            else:
                found = inspection.zebra(shape, self._view_direction(),
                                         up=self._view_up())
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self.result = found
        self.clear_drawn()
        with self.viewport.collecting() as drawn:
            self.viewport.draw_colour_mesh(found.mesh.points,
                                           found.mesh.triangles,
                                           found.colours)
        self._drawn = drawn
        # the map stands in for the part's own shading while it shows
        self.viewport.set_model_shown(False)
        self.viewport.redraw()
        self.legend.setText("&nbsp;&nbsp;".join(
            "<span style='color:%s'>&#9632;</span> %s" % (_hex(c), text)
            for text, c in found.legend if text))
        self.say(found.lines())
        return found

    def _view_up(self):
        try:
            u = self.viewport.view.Camera().Up()
            return (u.X(), u.Y(), u.Z())
        except Exception:                               # noqa: BLE001
            return None

    def _view_direction(self):
        try:
            d = self.viewport.view.Camera().Direction()
            return (d.X(), d.Y(), d.Z())
        except Exception:                               # noqa: BLE001
            return (0.0, -1.0, 0.0)


# ------------------------------------------- 53: section and region

class SectionDialog(_Panel):
    """A cut through the part at a plane, or a picked flat face: area,
    centroid, second moments, principal axes, moduli."""

    def __init__(self, host) -> None:
        super().__init__(host, "Region Properties", "section_props")
        self.mode = self.combo("Of", (("A cut through the part", "section"),
                                      ("The picked flat faces", "region")))
        self.origin = self.line("Through", "0, 0, 0", "x, y, z")
        self.normal = self.combo("Facing", AXES)
        self.button("From Face", self.from_face,
                    "Put the cut on the picked flat face")
        self.button("Work Out", self.run)
        self.finish_buttons()
        self.result = None

    def from_face(self) -> None:
        faces = self.viewport.selected_faces()
        if not faces:
            self.say(["Pick a flat face first."])
            return
        n = kernel.face_normal(faces[0])
        if n is None:
            self.say(["That face is curved."])
            return
        c = kernel.shape_centre(faces[0])
        self.origin.setText(", ".join("%.4g" % v for v in c))
        best = max(range(self.normal.count()), key=lambda i: sum(
            a * b for a, b in zip(self.normal.itemData(i), n)))
        self.normal.setCurrentIndex(best)

    def run(self):
        doc = self.host.active_document
        try:
            if self.mode.currentData() == "region":
                faces = [f for f in self.viewport.selected_faces()
                         if kernel.face_normal(f) is not None]
                if not faces:
                    raise ValueError("pick one or more flat faces")
                got = inspection.region(faces)
                cut = faces
            else:
                o = [_num(v) for v in self.origin.text().split(",")[:3]]
                while len(o) < 3:
                    o.append(0.0)
                got = inspection.section(doc.shape, o,
                                         self.normal.currentData())
                cut = inspection.section_faces(doc.shape, o,
                                               self.normal.currentData())
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        self.result = got
        self.clear_drawn()
        with self.viewport.collecting() as drawn:
            for f in cut:
                self.viewport.draw_tint(f, C.highlight, preview=False)
            self.viewport.draw_point(got.centroid, C.annotation, 5.0)
        self._drawn = drawn
        self.viewport.on_top(drawn)
        self.viewport.redraw()
        self.say(got.lines(self.unit()))
        return got


# ---------------------------------------------------------- 58: compare

class CompareDialog(_Panel):
    """The part as it is against another file of it: what changed, and
    its faces new (green) and gone (red) shown."""

    def __init__(self, host) -> None:
        super().__init__(host, "Compare", "versions")
        self.file = self.line("With", "", "An older file of this part")
        self.button("Browse...", self.browse)
        self.button("Compare", self.run)
        self.finish_buttons()
        self.result = None
        self.say(["This part against an older file of it: what changed "
                  "in size and mass, and its faces new (green) and gone "
                  "(red) in the view. The last checked in version is "
                  "filled in when there is one."])
        older = self._last_old_version()
        if older:
            self.file.setText(older)

    def _last_old_version(self) -> str:
        path = getattr(self.host.document, "path", "") or ""
        folder = os.path.join(os.path.dirname(path), "OldVersions")
        if not path or not os.path.isdir(folder):
            return ""
        stem = os.path.splitext(os.path.basename(path))[0]
        found = sorted(f for f in os.listdir(folder) if f.startswith(
            stem + "."))
        return os.path.join(folder, found[-1]) if found else ""

    def browse(self) -> None:
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Compare with", os.path.dirname(self.file.text() or ""),
            "Parts (*.icpart)")
        if path:
            self.file.setText(path)

    def run(self):
        from ..core import compare
        from ..core.document import Document
        other = self.file.text().strip()
        doc = self.host.document
        if not other or not os.path.exists(other):
            self.say(["Choose the file to compare with."])
            return None
        try:
            now = os.path.join(tempfile.mkdtemp(prefix="ic_compare_"),
                               os.path.basename(doc.path or "part.icpart"))
            saved_path, saved_mod = doc.path, doc.modified
            doc.save(now)
            doc.path, doc.modified = saved_path, saved_mod
            got = compare.compare(other, now)
            before = Document.load(other)
            before.rebuild()
            faces = inspection.face_changes(before.shape, doc.shape)
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        self.result = (got, faces)
        self.clear_drawn()
        with self.viewport.collecting() as drawn:
            for f in faces["new"]:
                self.viewport.draw_tint(f, "#2e9a46", preview=False)
            for f in faces["gone"]:
                self.viewport.draw_shape(f, "#d23c2a", 2.4, dashed=True)
        self._drawn = drawn
        self.viewport.redraw()
        self.say(got.lines() + faces["lines"])
        return got


# ------------------------------------------- 93 to 101, 126: checks

class CheckDialog(_Panel):
    """The assembly checks, one at a time, as a list of findings."""

    CHECKS = (("All checks", "all"),
              ("Interference", "interference"), ("Clearance", "clearance"),
              ("Motion Sweep", "sweep"), ("Play", "play"),
              ("Assembly Order", "order"), ("Tool Access", "tool_access"),
              ("Fasteners", "fasteners"), ("Tip-over", "tip_over"),
              ("Thermal", "thermal"))

    def __init__(self, host, check: str = "interference") -> None:
        super().__init__(host, "Check", "interference")
        self.doc = host.assembly
        self.which = self.combo("Check", self.CHECKS)
        self.which.setCurrentIndex(max(0, self.which.findData(check)))
        self.threshold = self.line("Closer than", "1", "mm")
        self.axis = self.combo("Along", (("Every pair", None),) + AXES)
        self.constraint = self.combo("Drive", [
            (c.name or "#%d" % c.id, c.id) for c in self.doc.constraints])
        self.start = self.line("From", "0")
        self.end = self.line("To", "90")
        self.steps = QtWidgets.QSpinBox()
        self.steps.setRange(2, 500)
        self.steps.setValue(20)
        self.form.addRow("Steps", self.steps)
        self.down = self.combo("Down", (("-Z", "-Z"), ("+Z", "+Z"),
                                        ("-Y", "-Y"), ("+Y", "+Y"),
                                        ("-X", "-X"), ("+X", "+X")))
        self.tool = self.line("Tool length", "0",
                              "mm above the head; 0 for the screw's length "
                              "plus 40")
        self.reach = self.line("Within", "5", "mm of something hot")
        # Motion Sweep by hand: a part picked in the view and pulled with
        # arrows; what it runs into on the way is listed when let go
        self.drag = QtWidgets.QPushButton("Drag a part in the view")
        self.drag.setCheckable(True)
        self.drag.setToolTip("Click a part, then pull its arrows: it is "
                             "put back afterwards, and what it hit is "
                             "listed")
        self.drag.toggled.connect(self._drag_toggled)
        self.form.addRow("", self.drag)
        self._drag_part = 0
        self._drag_triad = None
        self.list = QtWidgets.QListWidget()
        self.list.itemClicked.connect(self.show_finding)
        self.layout_.insertWidget(1, self.list, 2)
        # both, or the text is taller than its place and lies on the buttons
        self.out.setMinimumHeight(40)
        self.out.setMaximumHeight(90)
        self.which.currentIndexChanged.connect(self._options)
        self.button("Run", self.run)
        self.finish_buttons()
        self.report = None
        self._options()

    def _options(self) -> None:
        k = self.which.currentData()
        show = {self.threshold: ("clearance",), self.axis: ("clearance",),
                self.constraint: ("sweep",), self.start: ("sweep",),
                self.end: ("sweep",), self.steps: ("sweep",),
                self.down: ("tip_over",), self.tool: ("tool_access",),
                self.reach: ("thermal",), self.drag: ("sweep",)}
        for w, kinds in show.items():
            w.setVisible(k in kinds)
            label = self.form.labelForField(w)
            if label is not None:
                label.setVisible(k in kinds)
        if k != "sweep" and self.drag.isChecked():
            self.drag.setChecked(False)

    def run(self):
        k = self.which.currentData()
        kw: Dict[str, Any] = {}
        if k == "clearance":
            kw = {"threshold": _num(self.threshold.text(), 1.0),
                  "axis": self.axis.currentData(),
                  "start": self._next_start if self._resume_ok() else 0}
            ids = self._picked()
            if ids:
                kw["ids"] = ids
        elif k == "sweep":
            if self.drag.isChecked() and self._drag_part:
                report = asmcheck.drag_sweep(self.doc, self._drag_part,
                                             self._drag_move,
                                             self.steps.value())
                return self._show_report(report)
            if self.constraint.currentData() is None:
                self.say(["Nothing to drive: add a constraint with a "
                          "value first."])
                return None
            kw = {"constraint_id": self.constraint.currentData(),
                  "start": _num(self.start.text()),
                  "end": _num(self.end.text(), 90.0),
                  "steps": self.steps.value()}
        elif k == "tip_over":
            kw = {"down": self.down.currentData()}
        elif k == "tool_access":
            kw = {"tool_length": _num(self.tool.text())}
        elif k == "thermal":
            kw = {"reach": _num(self.reach.text(), 5.0)}
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            report = asmcheck.CHECKS[k](self.doc, **kw)
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
            if k == "sweep":
                try:
                    self.host.assembly_ui.rebuild()
                except Exception:                       # noqa: BLE001
                    pass
        # a check that ran out of time goes on from there next Run
        self._next_start = report.data.get("next_start", 0) or 0
        self._resumed_for = (k, self.threshold.text())
        return self._show_report(report)

    def _show_report(self, report):
        self.report = report
        self.list.clear()
        for f in report.findings:
            item = QtWidgets.QListWidgetItem(f.text)
            colour = LEVEL_COLOUR.get(f.level)
            if colour:
                item.setForeground(QtGui.QColor(colour))
            item.setData(QtCore.Qt.UserRole, f)
            self.list.addItem(item)
        counts = {}
        for f in report.findings:
            counts[f.level] = counts.get(f.level, 0) + 1
        self.say(["%d fault(s), %d warning(s)" % (counts.get("fault", 0),
                                                  counts.get("warning", 0))])
        self.clear_drawn()
        if "cog" in report.data:
            with self.viewport.collecting() as drawn:
                self.viewport.draw_point(report.data["cog"], C.annotation,
                                         7.0)
                self.viewport.draw_text("CG", report.data["cog"],
                                        C.annotation, 14.0)
            self._drawn = drawn
            self.viewport.on_top(drawn)
            self.viewport.redraw()
        return report

    # -- Motion Sweep by dragging ---------------------------------------------

    def _drag_toggled(self, on: bool) -> None:
        host = self.host
        if on:
            picked = self._picked()
            if picked:
                self._drag_start(picked[-1])
            else:
                host.view_picker = self._drag_pick
                self.say(["Click the part to drag."])
        else:
            self._drag_stop()

    def _drag_pick(self) -> None:
        ids = self.viewport.selected_components()
        if ids:
            self.host.view_picker = None
            self._drag_start(ids[-1])

    def _drag_start(self, oid: int) -> None:
        from .triad import Triad
        occ = self.doc.occurrence(oid)
        if occ is None or occ.placed() is None:
            return
        self._drag_part = oid
        x0, y0, z0, x1, y1, z1 = kernel.bounding_box(occ.placed())
        self._drag_centre = ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2)
        self._drag_move = [0.0, 0.0, 0.0]
        self._drag_from = None
        if self._drag_triad is None:
            self._drag_triad = Triad(self.viewport, self._dragging,
                                     self._dropped)
        self._drag_triad.place(self._drag_centre)
        self.say(["Pull an arrow: %s goes with it." % occ.label])

    def _show_move(self) -> None:
        from OCP.gp import gp_Trsf, gp_Vec
        tr = gp_Trsf()
        tr.SetTranslation(gp_Vec(*self._drag_move))
        self.viewport.move_component(self._drag_part, tr)
        self._drag_triad.place(tuple(self._drag_centre[i]
                                     + self._drag_move[i]
                                     for i in range(3)))

    def _dragging(self, kind, index, amount) -> None:
        if kind != "move" or not self._drag_part:
            return
        if self._drag_from is None:
            self._drag_from = list(self._drag_move)
        self._drag_move = list(self._drag_from)
        self._drag_move[index] += amount
        self._show_move()

    def _dropped(self, kind, index, amount) -> None:
        self._dragging(kind, index, amount)
        self._drag_from = None
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            report = asmcheck.drag_sweep(self.doc, self._drag_part,
                                         self._drag_move,
                                         self.steps.value())
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        self._show_report(report)

    def _drag_stop(self) -> None:
        if getattr(self.host, "view_picker", None) == self._drag_pick:
            self.host.view_picker = None
        if self._drag_part:
            from OCP.gp import gp_Trsf
            self.viewport.move_component(self._drag_part, gp_Trsf())
        self._drag_part = 0
        if self._drag_triad is not None:
            self._drag_triad.close()
            self._drag_triad = None

    def closeEvent(self, event) -> None:
        self._drag_stop()
        super().closeEvent(event)

    _next_start = 0
    _resumed_for = None

    def _resume_ok(self) -> bool:
        return bool(self._next_start) and self._resumed_for == (
            self.which.currentData(), self.threshold.text())

    def _picked(self) -> List[int]:
        try:
            return list(self.host.assembly_ui.selected_occurrences())
        except Exception:                               # noqa: BLE001
            return []

    def show_finding(self, item) -> None:
        f = item.data(QtCore.Qt.UserRole)
        if f is None:
            return
        ids = [o.id for o in self.doc.occurrences if o.label in f.components]
        try:
            self.viewport.select_components(ids)
        except Exception:                               # noqa: BLE001
            pass
        self.clear_drawn()
        if f.at is not None:
            with self.viewport.collecting() as drawn:
                self.viewport.draw_point(f.at, C.annotation, 7.0)
            self._drawn = drawn
            self.viewport.on_top(drawn)
        self.viewport.redraw()


class MakeDialog(_Panel):
    """Can It Be Made?: the part against one process, each finding shown
    on the part when it is clicked (core/makeable)."""

    # which process a part's own Process property means
    FROM_PROPERTY = {"CNC milling": "milling", "3D print": "print",
                     "Plasma": "plasma", "Plasma + bending": "plasma",
                     "Lathe": "milling"}

    def __init__(self, host) -> None:
        super().__init__(host, "Can It Be Made?", "make_check")
        from ..core import makeable
        self.doc = host.document
        self.process = self.combo("By", [(name, key) for key, name
                                         in makeable.PROCESSES])
        self.pull = self.combo("Mould opens", (
            ("The way that suits it best", None), ("Along X", "+X"),
            ("Along Y", "+Y"), ("Along Z", "+Z")))
        self.draft = self.line("Least draft", "1", "degrees")
        self.list = QtWidgets.QListWidget()
        self.list.setWordWrap(True)
        self.list.setMinimumHeight(180)
        self.list.itemClicked.connect(self.show_finding)
        self.list.currentItemChanged.connect(
            lambda item, _old: item is not None and self.show_finding(item))
        self.layout_.insertWidget(1, self.list, 3)
        self.out.setMinimumHeight(40)
        self.out.setMaximumHeight(60)
        self.button("Check", self.run)
        self.finish_buttons()
        self.report = None
        self.process.setCurrentIndex(max(0, self.process.findData(
            self._likely())))
        self.process.currentIndexChanged.connect(lambda _i: self._changed())
        self.pull.currentIndexChanged.connect(lambda _i: self.run())
        self._changed()

    def _likely(self) -> str:
        """The process the part says it is made by, or looks made for."""
        from ..core import process
        said = process.chosen(getattr(self.doc, "properties", None))
        if said in self.FROM_PROPERTY:
            return self.FROM_PROPERTY[said]
        if process.is_plate(self.doc.shape):
            return "laser"
        return "milling"

    def _changed(self) -> None:
        on = self.process.currentData() == "moulding"
        for w in (self.pull, self.draft):
            w.setVisible(on)
            self.form.labelForField(w).setVisible(on)
        self.run()

    def run(self):
        from ..core import makeable
        self.clear_drawn()
        self.list.clear()
        self.shape = self.doc.shape
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            self.report = makeable.check(
                self.shape, self.process.currentData(),
                pull=self.pull.currentData(),
                draft=_num(self.draft.text(), 1.0))
        except Exception as exc:                        # noqa: BLE001
            self.report = None
            self.fail(exc)
            return None
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        for f in self.report.findings:
            item = QtWidgets.QListWidgetItem(f.text)
            colour = LEVEL_COLOUR.get(f.level)
            if colour:
                item.setForeground(QtGui.QColor(colour))
            if f.faces:
                item.setToolTip("Click to see where on the part")
            item.setData(QtCore.Qt.UserRole, f)
            self.list.addItem(item)
        self.say([self.report.verdict])
        return self.report

    def show_finding(self, item) -> None:
        f = item.data(QtCore.Qt.UserRole)
        self.clear_drawn()
        if f is None or not f.faces:
            return
        if self.shape is not self.doc.shape:
            self.run()                  # the part changed since: again
            return
        pool = kernel.faces(self.shape)
        found = [pool[i] for i in f.faces if i < len(pool)]
        with self.viewport.collecting() as drawn:
            ais = self.viewport.draw_tint(
                kernel.compound(found) if len(found) > 1 else found[0],
                LEVEL_COLOUR.get(f.level) or C.highlight, preview=False)
            # filled: an overlay is drawn as infinite, an outline only
            ais.SetDisplayMode(1)
            ais.SetInfiniteState(False)
            self.viewport.context.SetTransparency(ais, 0.35, False)
            self.viewport.context.Redisplay(ais, False)
        self._drawn = drawn
        self.viewport.redraw()


# ------------------------------------------------------- generators

class _Generator(_Panel):
    """A generator: inputs, its numbers worked out as they change, and
    Create, which writes the part to the assembly's Library folder and
    places it."""

    def __init__(self, host, title: str, icon: str = "") -> None:
        super().__init__(host, title, icon)
        self.doc = host.assembly
        self.made: List[Any] = []

    def place(self, part_doc, name: str):
        try:
            folder = gen._library_folder(self.doc)
        except gen.NotSaved:
            QtWidgets.QMessageBox.information(
                self, self.windowTitle(), "Save the assembly first: the "
                "parts made for it go in a Library folder beside it.")
            raise
        path = gen.save(part_doc, folder, name)
        self.doc.push_undo()
        o = self.doc.place(path)
        self.made.append(o)
        return o

    def placed_note(self, text: str) -> None:
        self.host.assembly_ui.rebuild()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(text)

    def components(self, label: str, none: str = "(nowhere)"
                   ) -> QtWidgets.QComboBox:
        return self.combo(label, [(none, 0)] + [
            (o.label, o.id) for o in self.doc.occurrences
            if not o.suppressed])

    def ports_of(self, combo: QtWidgets.QComboBox, oid: int,
                 kinds=("bore", "shaft")) -> None:
        from ..core import asmtools
        combo.clear()
        occ = self.doc.occurrence(oid) if oid else None
        for p in asmtools.ports_of(self.doc, occ) if occ else []:
            if p.kind in kinds:
                combo.addItem(p.describe(), p.name)


def port_at_pick(doc, oid: int, shape, kinds=("bore",), facing=None,
                 near_face=None) -> Optional[str]:
    """The port a click on a component's face stands for: the hole or
    shaft whose axis the round face is on.  Of its two ends the one on
    ``near_face`` (a flat face picked first), else the one whose mouth
    faces ``facing`` (the eye: the end being looked at)."""
    from ..core import asmtools
    from ..core.features import _line_of
    occ = doc.occurrence(oid)
    if occ is None:
        return None
    local = occ.unplaced(shape)
    line = _line_of(local)
    ports = [p for p in asmtools.ports_of(doc, occ) if p.kind in kinds]
    if not ports:
        return None
    if line is not None:
        q, d = line

        def off_axis(p):
            v = [p.origin[k] - q[k] for k in range(3)]
            t = sum(v[k] * d[k] for k in range(3))
            return sum((v[k] - d[k] * t) ** 2 for k in range(3)) ** 0.5
        ports = sorted(ports, key=off_axis)
        best = off_axis(ports[0])
        ports = [p for p in ports if off_axis(p) < best + 1e-3]
    if len(ports) > 1 and near_face is not None:
        plane = occ.unplaced(near_face)
        n = kernel.face_normal(plane) or (0.0, 0.0, 1.0)
        c = kernel.shape_centre(plane)
        ports.sort(key=lambda p: abs(sum((p.origin[k] - c[k]) * n[k]
                                         for k in range(3))))
    elif len(ports) > 1 and facing is not None:
        # facing is in the world; the ports are in the part's own axes
        rot = occ.placement.location().Transformation()
        from OCP.gp import gp_Dir

        def towards(p):
            g = gp_Dir(*p.direction).Transformed(rot)
            # a mouth points out of the part, the eye into the screen
            return (g.X() * facing[0] + g.Y() * facing[1]
                    + g.Z() * facing[2])
        ports.sort(key=towards)
    return ports[0].name


def face_port_at_pick(doc, oid: int, shape) -> Optional[str]:
    """The face port a click on a flat face of a component stands for:
    on that face's plane, the nearest its middle."""
    from ..core import asmtools
    occ = doc.occurrence(oid)
    if occ is None:
        return None
    local = occ.unplaced(shape)
    n = kernel.face_normal(local)
    if n is None:
        return None
    c = kernel.shape_centre(local)
    best = None
    for p in asmtools.ports_of(doc, occ):
        if p.kind not in ("face", "connector"):
            continue
        off = abs(sum((p.origin[k] - c[k]) * n[k] for k in range(3)))
        par = abs(sum(p.direction[k] * n[k] for k in range(3)))
        if off > 0.05 or par < 0.999:
            continue
        d = sum((p.origin[k] - c[k]) ** 2 for k in range(3))
        if best is None or d < best[0]:
            best = (d, p.name)
    return best[1] if best else None


class _PartPick:
    """A "Pick in view" button for a component: ``took(id)`` gets the one
    clicked, and says whether that is all that was wanted."""

    def __init__(self, panel, took) -> None:
        self.panel, self.took = panel, took
        self.button = QtWidgets.QPushButton("Pick in view")
        self.button.setCheckable(True)
        self.button.setToolTip("Click the component in the view")
        self.button.toggled.connect(self._toggled)
        panel.form.addRow("", self.button)

    def _toggled(self, on: bool) -> None:
        host = self.panel.host
        if on:
            host.view_picker = self._picked
            host.viewport.clear_selection()
            host.viewport.set_selection_mode("face")
        elif getattr(host, "view_picker", None) == self._picked:
            host.view_picker = None
            host.viewport.set_selection_mode("assembly")

    def _picked(self) -> None:
        host = self.panel.host
        got = host.viewport.selected_component_shapes()
        if not got or getattr(self, "_busy", False):
            return
        self._busy = True       # clearing says "selection changed" again
        try:
            host.viewport.clear_selection()
        finally:
            self._busy = False
        if self.took(got[-1][0]):
            self.button.setChecked(False)

    def close(self) -> None:
        self.button.setChecked(False)


class _ViewPick:
    """A "Pick in view" button for a part and port pair of combos: one
    click on a hole (or a flat face and then the hole) fills both."""

    def __init__(self, panel, part, port, kinds, after=None,
                 text="Pick in view", flat_ports: bool = False,
                 ended=None) -> None:
        self.panel = panel
        # a third pick after the hole: the face it ends at (Bolted
        # Connection's nut side); ``ended(point)`` gets its middle
        self.ended = ended
        self.waiting_end = False
        self.part = part
        self.port = port
        self.kinds = kinds
        self.after = after
        # a flat face clicked is a face port of its own (Assemble by Port),
        # rather than the side a screw goes in from
        self.flat_ports = flat_ports
        self.face = None
        self.button = QtWidgets.QPushButton(text)
        self.button.setCheckable(True)
        self.button.setToolTip("Click the hole in the view, or the face it "
                               "goes in from and then the hole")
        self.button.toggled.connect(self._toggled)
        panel.form.addRow("", self.button)

    def _toggled(self, on: bool) -> None:
        host = self.panel.host
        self.face = None
        if not on:
            self.waiting_end = False
        if on:
            host.view_picker = self.took
            host.viewport.clear_selection()
            host.viewport.set_selection_mode("face")
            self.panel.say(["Click the hole (or the face it goes in from, "
                            "then the hole)."])
        else:
            if getattr(host, "view_picker", None) == self.took:
                host.view_picker = None
            host.viewport.set_selection_mode("assembly")

    def took(self) -> None:
        # clearing the selection below says "selection changed" again
        if getattr(self, "_busy", False):
            return
        self._busy = True
        try:
            self._took()
        finally:
            self._busy = False

    def _took(self) -> None:
        host = self.panel.host
        got = host.viewport.selected_component_shapes()
        if not got:
            return
        oid, shape = got[-1]
        from ..core.features import _line_of
        if self.waiting_end:
            host.viewport.clear_selection()
            if kernel.face_normal(shape) is None:
                self.panel.say(["Click a flat face: where it ends."])
                return
            self.waiting_end = False
            self.button.setChecked(False)
            self.ended(tuple(kernel.shape_centre(shape)))
            return
        if _line_of(shape) is None and self.flat_ports:
            name = face_port_at_pick(self.panel.doc, oid, shape)
            host.viewport.clear_selection()
            if name is None:
                self.panel.say(["That face is not a port of its part."])
                return
            self._fill(oid, name)
            return
        if _line_of(shape) is None:
            # a flat face first: the side it goes in from
            self.face = (oid, shape)
            host.viewport.clear_selection()
            self.panel.say(["Now the hole."])
            return
        near = self.face[1] if self.face and self.face[0] == oid else None
        eye = None
        try:
            ray = host.viewport.ray_at(host.viewport.width() // 2,
                                       host.viewport.height() // 2)
            eye = ray[1] if ray else None
        except Exception:                               # noqa: BLE001
            eye = None
        name = port_at_pick(self.panel.doc, oid, shape, self.kinds,
                            facing=eye, near_face=near)
        host.viewport.clear_selection()
        if name is None:
            self.panel.say(["That is not a hole of a component."])
            return
        self._fill(oid, name)

    def _fill(self, oid: int, name: str) -> None:
        self.part.setCurrentIndex(max(0, self.part.findData(oid)))
        index = self.port.findData(name)
        if index < 0:
            self.panel.ports_of(self.port, oid, self.kinds)
            index = self.port.findData(name)
        self.port.setCurrentIndex(max(0, index))
        if self.ended is not None:
            # the hole is in: last, the face where it ends
            self.waiting_end = True
            self.panel.say(["Last, click the face it ends at (the nut's "
                            "side), or leave it: it goes through "
                            "everything."])
        else:
            self.button.setChecked(False)
        if self.after is not None:
            self.after(oid, name)

    def close(self) -> None:
        if self.button.isChecked():
            self.button.setChecked(False)


class BoltedDialog(_Generator):
    """A bolted connection at a hole: three picks in the view, the face
    the screw goes in from, the hole, and the face it ends at."""

    def __init__(self, host, occurrence: int = 0, insert: bool = False):
        super().__init__(host, "Insert Fasteners" if insert else
                         "Bolted Connection", "bolted")
        self.part = self.components("Into")
        if occurrence:
            self.part.setCurrentIndex(max(0, self.part.findData(
                occurrence)))
        self.port = self.combo("At the hole", [])
        self.kind = self.combo("Screw", (
            ("Socket head cap screw", "socket_head"),
            ("Hex bolt", "hex_bolt"), ("Button head", "button"),
            ("Countersunk", "countersunk")))
        self.size = self.combo("Size", [("From the hole", "")] + [
            (s, s) for s in gen.SIZES])
        self.washers = QtWidgets.QCheckBox("Washers")
        self.washers.setChecked(True)
        self.form.addRow("", self.washers)
        self.every = QtWidgets.QCheckBox("Every hole like it on this part")
        self.every.setChecked(insert)
        self.form.addRow("", self.every)
        self.end_at = None
        self.ends = QtWidgets.QLabel("Through everything the hole goes "
                                     "through")
        self.ends.setWordWrap(True)
        self.form.addRow("Ends at", self.ends)
        self.part.currentIndexChanged.connect(self._ports)
        self.picker = _ViewPick(self, self.part, self.port, ("bore",),
                                ended=self._ended)
        self.picker.button.setToolTip(
            "Click the face it goes in from, then the hole, then the face "
            "it ends at")
        for w in (self.port, self.kind, self.size):
            w.currentIndexChanged.connect(self.preview)
        self.washers.toggled.connect(self.preview)
        self.button("Create", self.apply)
        self.finish_buttons()
        self._ports()
        QtCore.QTimer.singleShot(0, lambda: self.picker.button.setChecked(
            not self.part.currentData()))

    def _ports(self) -> None:
        self.ports_of(self.port, self.part.currentData(), ("bore",))
        self.preview()

    def _ended(self, point) -> None:
        self.end_at = point
        self.ends.setText("The face picked (%.0f, %.0f, %.0f)" % point)
        self.preview()

    def preview(self):
        if not self.part.currentData() or self.port.currentData() is None:
            self.say(["Pick the part and the hole the screw goes in at."])
            return None
        try:
            j = gen.plan_bolted(self.doc, self.part.currentData(),
                                self.port.currentData(),
                                self.kind.currentData(),
                                self.size.currentData() or "",
                                self.washers.isChecked(),
                                end_at=self.end_at)
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        self.say(j.lines())
        return j

    def apply(self):
        if not self.part.currentData() or self.port.currentData() is None:
            return None
        self.doc.push_undo()
        try:
            if self.every.isChecked():
                got = gen.insert_fasteners(
                    self.doc, self.part.currentData(),
                    self.port.currentData(), self.kind.currentData(),
                    self.size.currentData() or "", self.washers.isChecked(),
                    end_at=self.end_at)
            else:
                got = gen.bolted(
                    self.doc, self.part.currentData(),
                    self.port.currentData(), self.kind.currentData(),
                    self.size.currentData() or "", self.washers.isChecked(),
                    end_at=self.end_at)
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        joints = got if isinstance(got, list) else [got]
        self.placed_note("%d bolted connection(s): %s" % (
            len(joints), joints[0].lines()[0] if joints else ""))
        self.say(sum((j.lines() for j in joints), []))
        return joints


class SlotBoltDialog(_Generator):
    """A plate lying on a slotted extrusion held to it: a slot nut and the
    longest screw that fits, in every free hole over a slot."""

    def __init__(self, host, occurrence: int = 0):
        super().__init__(host, "Bolt to Slot", "bolt_to_slot")
        from ..core import slots
        self.part = self.components("Plate or bracket", "(pick a part)")
        if occurrence:
            self.part.setCurrentIndex(max(0, self.part.findData(
                occurrence)))
        self.rail = self.combo("Onto the rail", [
            (o.label, o.id) for o in self.doc.occurrences
            if not o.suppressed and slots.slots_in(self.doc, o)])
        self.kind = self.combo("Screw", (
            ("Socket head cap screw", "socket_head"),
            ("Button head", "button"), ("Hex bolt", "hex_bolt")))
        self.size = self.combo("Size", [("From the hole", "")] + [
            (s, s) for s in ("M3", "M4", "M5", "M6", "M8")])
        self.washers = QtWidgets.QCheckBox("Washers")
        self.form.addRow("", self.washers)
        self.picker = _PartPick(self, self._clicked)
        self.part.currentIndexChanged.connect(self._lies_on)
        self.rail.currentIndexChanged.connect(self.preview)
        self.button("Create", self.apply)
        self.finish_buttons()
        self._lies_on()
        if not occurrence:
            # armed, as Inventor's pick buttons are when a window opens
            QtCore.QTimer.singleShot(
                0, lambda: self.picker.button.setChecked(self.isVisible()))

    def _clicked(self, oid: int) -> bool:
        """A component clicked: the plate, or once there is one the rail."""
        rail = self.rail.findData(oid)
        if rail >= 0:
            self.rail.setCurrentIndex(rail)
            return bool(self.part.currentData())
        self.part.setCurrentIndex(max(0, self.part.findData(oid)))
        return True

    def _lies_on(self) -> None:
        """The rail the plate lies on, found, unless the one chosen has
        its holes over it already."""
        from ..core import slots
        plate = self.doc.occurrence(self.part.currentData() or 0)
        if plate is not None and not self.preview():
            over = [(len(slots.holes_over(self.doc, plate, rail)), -i)
                    for i in range(self.rail.count())
                    for rail in [self.doc.occurrence(self.rail.itemData(i))]
                    if rail is not None and rail is not plate]
            if over and max(over)[0]:
                self.rail.setCurrentIndex(-max(over)[1])
        self.preview()

    def preview(self):
        from ..core import slots
        plate, rail = (self.doc.occurrence(w.currentData() or 0)
                       for w in (self.part, self.rail))
        if rail is None:
            self.say(["There is no slotted extrusion in this assembly."])
        elif plate is None or plate is rail:
            self.say(["Pick the part that lies on the rail."])
        else:
            n = len(slots.holes_over(self.doc, plate, rail))
            self.say(["%d hole%s over a slot" % (n, "" if n == 1 else "s")
                      if n else "None of its holes opens over a slot: lay "
                      "it on the rail first."])
            return n
        return 0

    def apply(self):
        from ..core import slots
        if not self.preview():
            return None
        self.doc.push_undo()
        try:
            made = slots.bolt_to_slot(
                self.doc, self.part.currentData(), self.rail.currentData(),
                "", self.kind.currentData(), self.size.currentData() or "",
                self.washers.isChecked())
        except Exception as exc:                        # noqa: BLE001
            self.doc.undo()
            self.fail(exc)
            return None
        self.placed_note("%d screw(s) and slot nut(s)." % len(made))
        self.say(sum((j.lines() for j in made), []))
        return made


class HeatInsertDialog(_Generator):
    """Heat-set inserts in a printed part: at a hole, and every hole like
    it, the hole cut to what the insert wants in the part's own file."""

    def __init__(self, host, occurrence: int = 0):
        super().__init__(host, "Heat-Set Insert", "heat_set_insert")
        from ..core import standard_parts as sp
        self.part = self.components("Into", "(pick a part)")
        if occurrence:
            self.part.setCurrentIndex(max(0, self.part.findData(
                occurrence)))
        self.port = self.combo("At the hole", [])
        self.size = self.combo("Size", [("From the hole", "")] + [
            (s, s) for s in sp.family("heat-insert").sizes()])
        self.every = QtWidgets.QCheckBox("Every hole like it on this part")
        self.form.addRow("", self.every)
        self.part.currentIndexChanged.connect(self._ports)
        self.picker = _ViewPick(self, self.part, self.port, ("bore",))
        self.button("Create", self.apply)
        self.finish_buttons()
        self._ports()

    def _ports(self) -> None:
        self.ports_of(self.port, self.part.currentData(), ("bore",))
        self.say(["The hole is cut wider and deeper in the part's own "
                  "file, for the insert to melt into."])

    def apply(self):
        from ..core import slots
        occ = self.doc.occurrence(self.part.currentData() or 0)
        if occ is None or self.port.currentData() is None:
            self.say(["Pick the part and the hole."])
            return None
        path = self.doc.component_path(occ)
        if path and self.host.session.by_path(path) is not None:
            # its tab would go on showing the part without the holes
            self.say(["%s is open in a tab of its own: save and close it "
                      "first, its file is about to change." % occ.label])
            return None
        self.doc.push_undo()
        try:
            made = slots.set_inserts(
                self.doc, occ.id, self.port.currentData(),
                self.size.currentData() or "", self.every.isChecked())
        except Exception as exc:                        # noqa: BLE001
            self.doc.undo()
            self.fail(exc)
            return None
        self.placed_note("%d insert(s) in %s." % (len(made), occ.label))
        self._ports()
        return made


class BearingDialog(_Generator):
    """A bearing for a shaft, the smallest that lasts, with its life."""

    def __init__(self, host) -> None:
        super().__init__(host, "Bearing", "bearing")
        self.shaft = self.line("Shaft", "8", "mm")
        self.radial = self.line("Radial load", "200", "N")
        self.axial = self.line("Axial load", "0", "N")
        self.rpm = self.line("Speed", "1000", "rpm")
        self.hours = self.line("Life wanted", "20000", "hours")
        self.choice = self.combo("Bearing", [])
        self.onto = self.components("Onto")
        self.onto_port = self.combo("Its shaft or hole", [])
        self.onto.currentIndexChanged.connect(
            lambda: self.ports_of(self.onto_port, self.onto.currentData(),
                                  ("shaft", "bore")))
        self.picker = _ViewPick(self, self.onto, self.onto_port,
                                ("shaft", "bore"), self._picked)
        for w in (self.shaft, self.radial, self.axial, self.rpm, self.hours):
            w.editingFinished.connect(self.find)
        self.choice.currentIndexChanged.connect(self.show_choice)
        self.button("Find", self.find)
        self.button("Create", self.apply)
        self.finish_buttons()
        self.found: List[Any] = []
        self.find()

    def _picked(self, oid: int, port_name: str) -> None:
        """A hole picked: the bearing whose outside is nearest it; a
        shaft: the bearings for its diameter."""
        from ..core import asmtools, bearings
        from ..core.ports import find as find_port
        occ = self.doc.occurrence(oid)
        p = find_port(asmtools.ports_of(self.doc, occ), port_name)
        if p is None:
            return
        self.housing = p.diameter if p.kind == "bore" else 0.0
        if p.kind == "shaft":
            self.shaft.setText("%g" % p.diameter)
            self.find()
            return
        sizes = [(abs(o - p.diameter), b, name) for name, (b, o, _w)
                 in bearings.all_sizes().items()
                 if not name.startswith("LM")]
        if not sizes:
            return
        _gap, bore, _name = min(sizes)
        self.shaft.setText("%g" % bore)
        self.find()

    def find(self):
        self.found = gen.choose_bearing(
            _num(self.shaft.text()), _num(self.radial.text()),
            _num(self.axial.text()), _num(self.rpm.text(), 100),
            _num(self.hours.text(), 20000))
        housing = getattr(self, "housing", 0.0)
        if housing:
            # the hole picked: the ones that fit it first
            self.found.sort(key=lambda b: abs(b.outside - housing))
        self.choice.blockSignals(True)
        self.choice.clear()
        want = _num(self.hours.text(), 20000)
        for b in self.found:
            self.choice.addItem("%s  %gx%gx%g  %s" % (
                b.name, b.bore, b.outside, b.width,
                "lasts" if b.hours >= want else "too short"), b.name)
        self.choice.blockSignals(False)
        if not self.found:
            self.say(["No deep groove bearing in the table for a %g mm "
                      "shaft." % _num(self.shaft.text())])
        self.show_choice()
        return self.found

    def show_choice(self) -> None:
        name = self.choice.currentData()
        if not name:
            return
        b = gen.bearing_life(name, _num(self.radial.text()),
                             _num(self.axial.text()),
                             _num(self.rpm.text(), 100))
        self.say(b.lines())

    def apply(self):
        name = self.choice.currentData()
        if not name:
            return None
        o = self.place(gen.bearing_part(name), "Bearing %s" % name)
        self.doc.rebuild()
        if self.onto.currentData() and self.onto_port.currentData():
            from ..core import asmtools
            from ..core.ports import find as find_port
            occ = self.doc.occurrence(self.onto.currentData())
            target = find_port(asmtools.ports_of(self.doc, occ),
                               self.onto_port.currentData())
            # on a shaft by its bore, in a hole by its outside
            mine = "outside" if target is not None \
                and target.kind == "bore" else "bore"
            asmtools.connect(self.doc, o.id, mine, self.onto.currentData(),
                             self.onto_port.currentData())
        self.placed_note("Placed bearing %s." % name)
        return o


class ShaftDialog(_Generator):
    """A stepped shaft: its sections, and its stress on two bearings."""

    def __init__(self, host) -> None:
        super().__init__(host, "Shaft", "shaft_gen")
        self.sections = self.line("Sections", "20 x 17, 80 x 20, 20 x 17",
                                  "length x diameter, from one end")
        self.chamfer = self.line("Chamfer", "0.5")
        self.material = self.line("Material", "Steel, Mild")
        self.supports = self.line("Bearings at", "10, 110", "mm from the "
                                  "start")
        self.loads = self.line("Loads", "60: 0, -500",
                               "at: Fy, Fz (N); several by ;")
        self.torque = self.line("Torque", "0", "N m")
        self.span = self.line("Carried from", "", "start, end (mm); empty: "
                              "between the bearings")
        self.into = self.components("Into")
        self.into_port = self.combo("At the hole", [])
        self.into.currentIndexChanged.connect(
            lambda: self.ports_of(self.into_port, self.into.currentData(),
                                  ("bore",)))
        self.picker = _ViewPick(self, self.into, self.into_port, ("bore",),
                                text="Pick the hole it goes in")
        self.button("Check", self.check)
        self.button("Create", self.apply)
        self.finish_buttons()
        self.check()

    def shaft(self) -> gen.Shaft:
        sections = []
        for piece in self.sections.text().split(","):
            if "x" in piece.lower():
                L, d = piece.lower().split("x")[:2]
                sections.append((_num(L), _num(d)))
        if not sections:
            raise ValueError("sections read like 20 x 17, 80 x 20")
        return gen.Shaft(sections, _num(self.chamfer.text(), 0.5),
                         self.material.text().strip() or "Steel, Mild")

    def check(self):
        try:
            sh = self.shaft()
            sup = [_num(v) for v in self.supports.text().split(",")[:2]]
            loads = []
            for piece in self.loads.text().split(";"):
                if ":" in piece:
                    at, f = piece.split(":", 1)
                    fs = [_num(v) for v in f.split(",")] + [0.0, 0.0]
                    loads.append((_num(at), fs[0], fs[1]))
            span = None
            if self.span.text().strip():
                s = [_num(v) for v in self.span.text().split(",")[:2]]
                span = (s[0], s[1])
            got = sh.check((sup[0], sup[1]), loads,
                           _num(self.torque.text()), span)
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        self.say(["Length %g mm" % sh.length] + got["lines"])
        return got

    def apply(self):
        try:
            sh = self.shaft()
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        o = self.place(sh.part(), "Shaft %s" % "-".join(
            "%gx%g" % (d, L) for L, d in sh.sections))
        if self.into.currentData() and self.into_port.currentData():
            from ..core import asmtools
            self.doc.rebuild()
            ends = [p for p in asmtools.ports_of(self.doc, o)
                    if p.kind == "shaft"]
            if ends:
                try:
                    asmtools.connect(self.doc, o.id, ends[0].name,
                                     self.into.currentData(),
                                     self.into_port.currentData())
                except ValueError as exc:
                    self.fail(exc)
        self.placed_note("Placed the shaft.")
        return o


class GearDialog(_Generator):
    """Spur gears: one, or a pair meshed at their centre distance."""

    def __init__(self, host) -> None:
        super().__init__(host, "Spur Gears", "spur_gears")
        self.module = self.line("Module", "1")
        self.z1 = self.line("Teeth", "20")
        self.z2 = self.line("Mating teeth", "40", "0 for one gear")
        self.width = self.line("Face width", "6")
        self.bore = self.line("Bore", "5")
        self.pressure = self.line("Pressure angle", "20")
        self.backlash = self.line("Backlash", "0",
                                  "mm of play; 0.1 to 0.2 printed")
        for w in (self.module, self.z1, self.z2, self.pressure,
                  self.backlash):
            w.editingFinished.connect(self.numbers)
        self.button("Create", self.apply)
        self.finish_buttons()
        self.numbers()

    def numbers(self):
        m, z1, z2 = _num(self.module.text(), 1), int(_num(self.z1.text(),
                                                          20)), \
            int(_num(self.z2.text()))
        lines = ["Pitch diameter %g, outside %g" % (m * z1, m * (z1 + 2))]
        if z2:
            lines += gen.gear_pair(m, z1, z2, _num(self.width.text(), 6),
                                   _num(self.pressure.text(), 20),
                                   _num(self.backlash.text()))["lines"]
        self.say(lines)
        return lines

    def apply(self):
        import math
        m = _num(self.module.text(), 1)
        z1, z2 = int(_num(self.z1.text(), 20)), int(_num(self.z2.text()))
        w, bore = _num(self.width.text(), 6), _num(self.bore.text())
        pa = _num(self.pressure.text(), 20)
        play = _num(self.backlash.text())
        if not 0.0 <= play < m:
            self.say(["Backlash is from 0 to under the module"])
            return None
        self.place(gen.spur_gear(m, z1, w, bore, pa, backlash=play),
                   "Gear m%g z%d" % (m, z1))
        if z2:
            pair = gen.gear_pair(m, z1, z2, w, pa)
            o = self.place(gen.spur_gear(m, z2, w, bore, pa,
                                         backlash=play),
                           "Gear m%g z%d" % (m, z2))
            o.placement.position = [pair["centre_distance"], 0.0, 0.0]
            o.placement.rotation = [0.0, 0.0, math.radians(
                pair["second_turn_deg"])]
        self.placed_note("Placed %s." % ("the gear pair" if z2 else "the gear"))
        return self.made


class PulleyDialog(_Generator):
    """A GT2 pulley, and the belt round two of them."""

    def __init__(self, host) -> None:
        super().__init__(host, "Pulley", "pulley")
        self.teeth = self.line("Teeth", "20")
        self.bore = self.line("Bore", "5")
        self.width = self.line("Belt width", "6")
        self.teeth2 = self.line("Other pulley", "20", "teeth; for the belt")
        self.centre = self.line("Centres", "150", "mm apart")
        for w in (self.teeth, self.teeth2, self.centre):
            w.editingFinished.connect(self.numbers)
        self.button("Create", self.apply)
        self.finish_buttons()
        self.numbers()

    def numbers(self):
        got = gen.belt(int(_num(self.teeth.text(), 20)),
                       int(_num(self.teeth2.text(), 20)),
                       _num(self.centre.text(), 100))
        self.say(got["lines"])
        return got

    def apply(self):
        t, b = int(_num(self.teeth.text(), 20)), _num(self.bore.text(), 5)
        o = self.place(gen.pulley(t, b, _num(self.width.text(), 6)),
                       "GT2 %dT %g bore" % (t, b))
        self.placed_note("Placed the pulley.")
        return o


class SpringDialog(_Generator):
    """A compression spring: its rate, solid length and stress."""

    def __init__(self, host) -> None:
        super().__init__(host, "Spring", "spring_gen")
        self.wire = self.line("Wire", "1")
        self.outside = self.line("Outside diameter", "10")
        self.free = self.line("Free length", "30")
        self.active = self.line("Active coils", "8")
        self.working = self.line("Working length", "20")
        for w in (self.wire, self.outside, self.free, self.active,
                  self.working):
            w.editingFinished.connect(self.numbers)
        self.button("Create", self.apply)
        self.finish_buttons()
        self.numbers()

    def spring(self) -> gen.Spring:
        return gen.Spring(_num(self.wire.text(), 1),
                          _num(self.outside.text(), 10),
                          _num(self.free.text(), 30),
                          _num(self.active.text(), 8))

    def numbers(self):
        got = self.spring().report(_num(self.working.text()))
        self.say(got["lines"])
        return got

    def apply(self):
        s = self.spring()
        o = self.place(s.part(), "Spring %g x %g x %g" % (
            s.wire, s.outside, s.free_length))
        self.placed_note("Placed the spring.")
        return o


# --------------------------------------------------- 124: hand checks

class HandChecksDialog(_Panel):
    """The sums an engineer does on paper: a snap fit, a beam, bolts in
    shear, a bearing's life."""

    def __init__(self, host) -> None:
        super().__init__(host, "Hand Checks", "hand_checks")
        self.tabs = QtWidgets.QTabWidget()
        self.layout_.insertWidget(0, self.tabs)
        self.fields: Dict[str, Dict[str, QtWidgets.QLineEdit]] = {}
        self._tab("snap", "Snap Fit", (
            ("length", "Arm length", "15"), ("thickness", "Thickness",
                                             "1.5"),
            ("deflection", "Hook depth", "1"), ("width", "Width", "5"),
            ("material", "Material", "PLA")))
        self._tab("beam", "Beam", (
            ("length", "Length", "100"), ("load", "Load (N)", "100"),
            ("support", "cantilever or simply", "cantilever"),
            ("kind", "point or spread", "point"),
            ("section", "rect, round or tube", "rect"),
            ("a", "Width or diameter", "10"), ("b", "Height", "10"),
            ("t", "Wall", "1"), ("material", "Material", "Steel, Mild")))
        self._tab("bolt", "Bolt Shear", (
            ("force", "Force (N)", "2000"), ("size", "Size", "M6"),
            ("count", "Bolts", "2"), ("grade", "Grade", "8.8")))
        self._tab("fit", "Fit", (
            ("fit", "Fit (ISO 286)", "H7/g6"), ("size", "Size (mm)", "20")))
        self._tab("bearing", "Bearing Life", (
            ("bearing", "Bearing", "608"), ("radial", "Radial (N)", "200"),
            ("axial", "Axial (N)", "0"), ("rpm", "Speed (rpm)", "1000"),
            ("rating", "C (N), 0 to estimate", "0")))
        self.button("Work Out", self.run)
        self.finish_buttons()
        self.tabs.currentChanged.connect(lambda _i: self.run())
        self.run()

    def _tab(self, key: str, title: str, rows) -> None:
        page = QtWidgets.QWidget()
        form = QtWidgets.QFormLayout(page)
        held = {}
        for name, label, value in rows:
            w = QtWidgets.QLineEdit(value)
            w.editingFinished.connect(self.run)
            form.addRow(label, w)
            held[name] = w
        self.fields[key] = held
        self.tabs.addTab(page, title)

    def value(self, key: str, name: str) -> str:
        return self.fields[key][name].text().strip()

    def run(self):
        key = list(self.fields)[self.tabs.currentIndex()]
        v = lambda n, d=0.0: _num(self.value(key, n), d)     # noqa: E731
        try:
            if key == "snap":
                got = gen.snap_fit(v("length", 15), v("thickness", 1.5),
                                   v("deflection", 1), v("width", 5),
                                   self.value(key, "material") or "PLA")
            elif key == "beam":
                got = gen.beam(v("length", 100), v("load", 100),
                               self.value(key, "support") or "cantilever",
                               self.value(key, "kind") or "point",
                               self.value(key, "section") or "rect",
                               v("a", 10), v("b", 10), v("t", 1),
                               self.value(key, "material") or "Steel, Mild")
            elif key == "bolt":
                got = gen.bolt_shear(v("force"), self.value(key, "size"),
                                     int(v("count", 1)),
                                     self.value(key, "grade") or "8.8")
            elif key == "fit":
                from ..core import tolerance as tollib
                got = {"lines": tollib.fit(self.value(key, "fit"),
                                           v("size", 20)).lines()}
            else:
                b = gen.bearing_life(self.value(key, "bearing"),
                                     v("radial"), v("axial"),
                                     v("rpm", 100), v("rating"))
                got = {"lines": b.lines()}
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        self.say(got["lines"])
        return got


class StackupDialog(_Panel):
    """Tolerance Stack-up: the sizes from one side of a gap to the other,
    and what the gap can come out as (core/stackup.py)."""

    def __init__(self, host) -> None:
        super().__init__(host, "Tolerance Stack-up", "stackup")
        from ..core import stackup
        self.lib = stackup
        self.doc = host.active_document
        self.was = ""
        self._filling = False
        self.setMinimumWidth(620)
        row = QtWidgets.QHBoxLayout()
        self.kept = QtWidgets.QComboBox()
        self.kept.setEditable(True)
        self.kept.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        self.kept.setToolTip("Type to rename; pick another to open it")
        row.addWidget(self.kept, 1)
        for text, slot in (("New", self.new), ("Delete", self.delete)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(slot)
            row.addWidget(b)
        self.form.addRow("Name", row)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["Gap", "Size", "Value", "Tolerance", "Times"])
        self.table.verticalHeader().setVisible(False)
        self.table.setMinimumHeight(170)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(1, QtWidgets.QHeaderView.Stretch)
        self.table.setColumnWidth(0, 60)
        self.table.setColumnWidth(4, 60)
        self.layout_.insertWidget(1, self.table, 1)
        self.low = self.line("Smallest it may be", "",
                             "Empty: it does not matter")
        self.high = self.line("Largest it may be", "",
                              "Empty: it does not matter")
        self.low.setPlaceholderText("any")
        self.high.setPlaceholderText("any")
        self.button("Add Size", self.add_row)
        self.button("Remove Size", self.remove_row)
        self.finish_buttons()
        self.low.editingFinished.connect(self.run)
        self.high.editingFinished.connect(self.run)
        self.table.itemChanged.connect(lambda _i: self.run())
        self.sizes = self.lib.model_sizes(self.doc, self._reader())
        self.kept.activated.connect(self.open_kept)
        self.kept.lineEdit().editingFinished.connect(self.run)
        if self.doc.stackups:
            self.show_stack(self.lib.stacks_of(self.doc)[0])
        else:
            self.new()

    def _reader(self):
        return getattr(self.doc, "component_reader", None)

    def _scale(self) -> float:
        return unitlib.to_mm(1.0, self.unit())

    # -- the rows

    def _names(self) -> List[str]:
        return [str(d.get("name")) for d in self.doc.stackups]

    def new(self) -> None:
        n = 1
        while "Stack %d" % n in self._names():
            n += 1
        self.show_stack(self.lib.Stack("Stack %d" % n))
        self.was = ""
        self.say(["Walk from one side of the gap to the other: + for a "
                  "size that makes it bigger, - for one that takes from "
                  "it. Pick a size of the model, or type a name and a "
                  "value of your own."])

    def delete(self) -> None:
        name = self.kept.currentText().strip()
        if name in self._names():
            self.doc.push_undo()
            self.lib.drop(self.doc, name)
            self.host._update_title()
        if self.doc.stackups:
            self.show_stack(self.lib.stacks_of(self.doc)[0])
        else:
            self.new()

    def open_kept(self, _index: int = 0) -> None:
        for s in self.lib.stacks_of(self.doc):
            if s.name == self.kept.currentText():
                self.show_stack(s)
                return

    def show_stack(self, stack) -> None:
        self._filling = True
        try:
            self.kept.clear()
            names = self._names()
            self.kept.addItems(names)
            self.kept.setEditText(stack.name)
            self.was = stack.name if stack.name in names else ""
            self.table.setRowCount(0)
            self.lib.refresh(stack, self.doc, self._reader())
            for k in stack.links:
                self._row(k)
            s = self._scale()
            for w, v in ((self.low, stack.low), (self.high, stack.high)):
                w.setText("" if v is None else "%.6g" % (v / s))
        finally:
            self._filling = False
        if stack.links:
            self.run()

    def _row(self, k) -> None:
        row = self.table.rowCount()
        self.table.insertRow(row)
        sign = QtWidgets.QComboBox()
        sign.addItems(["+", "-"])
        sign.setCurrentIndex(0 if k.sign > 0 else 1)
        sign.currentIndexChanged.connect(lambda _i: self.run())
        self.table.setCellWidget(row, 0, sign)
        size = QtWidgets.QComboBox()
        size.setEditable(True)
        size.setInsertPolicy(QtWidgets.QComboBox.NoInsert)
        for name, (value, tol, whose) in self.sizes.items():
            size.addItem("%s  =  %.6g%s%s" % (
                name, value / self._scale(), "  " + tol if tol else "",
                "   (%s)" % whose if whose else ""), name)
        at = size.findData(k.param) if k.param else -1
        size.setCurrentIndex(at)
        if at < 0:
            size.setEditText(k.name or k.param)
        size.activated.connect(lambda _i, w=size: self._chosen(w))
        size.lineEdit().editingFinished.connect(self.run)
        self.table.setCellWidget(row, 1, size)
        for column, text in ((2, "%.6g" % (k.nominal / self._scale())),
                             (3, k.tol), (4, "%g" % k.times)):
            item = QtWidgets.QTableWidgetItem(text)
            if column == 2 and at >= 0:
                # the model's own: changed there, not here
                item.setFlags(item.flags() & ~QtCore.Qt.ItemIsEditable)
            self.table.setItem(row, column, item)

    def _chosen(self, size) -> None:
        """A size of the model picked: its value and tolerance come too."""
        for row in range(self.table.rowCount()):
            if self.table.cellWidget(row, 1) is size:
                value, tol, _w = self.sizes[size.currentData()]
                self._filling = True
                self.table.item(row, 2).setText(
                    "%.6g" % (value / self._scale()))
                self.table.item(row, 2).setFlags(
                    self.table.item(row, 2).flags()
                    & ~QtCore.Qt.ItemIsEditable)
                self.table.item(row, 3).setText(tol)
                self._filling = False
        self.run()

    def add_row(self) -> None:
        self._filling = True
        self._row(self.lib.Link("Size %d" % (self.table.rowCount() + 1)))
        self._filling = False
        self.table.setCurrentCell(self.table.rowCount() - 1, 1)

    def remove_row(self) -> None:
        row = self.table.currentRow()
        self.table.removeRow(row if row >= 0 else self.table.rowCount() - 1)
        self.run()

    # -- the answer

    def stack(self):
        s = self._scale()
        links = []
        for row in range(self.table.rowCount()):
            size = self.table.cellWidget(row, 1)
            at = size.currentIndex()
            # typed over, a picked size is one of your own again
            param = size.itemData(at) if at >= 0 and size.itemText(
                at) == size.currentText() else ""
            links.append(self.lib.Link(
                param or size.currentText().strip(),
                1 if self.table.cellWidget(row, 0).currentIndex() == 0
                else -1, _num(self.table.item(row, 2).text(), 0.0) * s,
                self.table.item(row, 3).text().strip(), param or "",
                _num(self.table.item(row, 4).text(), 1.0) or 1.0))

        def limit(w):
            t = w.text().strip()
            return _num(t, 0.0) * s if t else None
        return self.lib.Stack(self.kept.currentText().strip() or "Stack 1",
                              links, limit(self.low), limit(self.high))

    def run(self):
        """Worked out as you type, and kept with the document."""
        if self._filling or not self.table.rowCount():
            return None
        stack = self.stack()
        try:
            got = self.lib.analyse(stack)
        except Exception as exc:                        # noqa: BLE001
            self.fail(exc)
            return None
        self.say(got.lines(self._scale(), self.unit()))
        kept = next((d for d in self.doc.stackups
                     if d.get("name") == (self.was or stack.name)), None)
        if kept != stack.to_dict():
            self.doc.push_undo()
            self.lib.keep(self.doc, stack, self.was)
            self.was = stack.name
            self._filling = True
            self.kept.clear()
            self.kept.addItems(self._names())
            self.kept.setEditText(stack.name)
            self._filling = False
            self.doc.modified = True
            self.host._update_title()
        return got


# ------------------------------------------------------- the controller

class Inspect6:
    """What the ribbon calls."""

    def __init__(self, host) -> None:
        self.host = host
        self.open: Dict[str, QtWidgets.QDialog] = {}

    def _show(self, key: str, make):
        old = self.open.get(key)
        if old is not None:
            try:
                old.close()
            except RuntimeError:
                pass
        dialog = make()
        self.open[key] = dialog
        try:
            self.host._position_dialog(dialog)
        except Exception:                               # noqa: BLE001
            pass
        dialog.show()
        dialog.raise_()
        return dialog

    def _part(self) -> bool:
        if not self.host.in_part or self.host.document.shape is None:
            QtWidgets.QMessageBox.information(
                self.host, "Inspect", "This works on a part with a body.")
            return False
        return True

    def _assembly(self) -> bool:
        if not self.host.in_assembly or self.host.assembly is None:
            QtWidgets.QMessageBox.information(
                self.host, "Inspect", "This works in an assembly.")
            return False
        return True

    def contents(self):
        if self._part():
            return self._show("contents", lambda: ContentsDialog(self.host))

    def analysis(self, kind: str = "draft"):
        if self._part():
            return self._show("analysis",
                              lambda: AnalysisDialog(self.host, kind))

    def section(self):
        if self._part():
            return self._show("section", lambda: SectionDialog(self.host))

    def compare(self):
        if self._part():
            return self._show("compare", lambda: CompareDialog(self.host))

    def check(self, which: str = "interference"):
        if self._assembly():
            return self._show("check", lambda: CheckDialog(self.host,
                                                           which))

    def make(self):
        if self._part():
            return self._show("make", lambda: MakeDialog(self.host))

    def hand_checks(self):
        return self._show("hand", lambda: HandChecksDialog(self.host))

    def stackup(self):
        doc = self.host.active_document
        if not hasattr(doc, "stackups"):
            self.host.status_message.setText(
                "A tolerance stack-up is worked out in a part or an "
                "assembly.")
            return None
        return self._show("stackup", lambda: StackupDialog(self.host))

    def bolted(self, insert: bool = False):
        if not self._assembly():
            return None
        picked = []
        try:
            picked = self.host.assembly_ui.selected_occurrences()
        except Exception:                               # noqa: BLE001
            pass
        return self._show("bolted", lambda: BoltedDialog(
            self.host, picked[0] if picked else 0, insert))

    def _picked_one(self) -> int:
        try:
            picked = self.host.assembly_ui.selected_occurrences()
        except Exception:                               # noqa: BLE001
            picked = []
        return picked[0] if picked else 0

    def bolt_to_slot(self):
        if self._assembly():
            return self._show("slot_bolt", lambda: SlotBoltDialog(
                self.host, self._picked_one()))

    def heat_insert(self):
        if self._assembly():
            return self._show("heat_insert", lambda: HeatInsertDialog(
                self.host, self._picked_one()))

    def generator(self, kind: str):
        if not self._assembly():
            return None
        make = {"bearing": BearingDialog, "shaft": ShaftDialog,
                "gear": GearDialog, "pulley": PulleyDialog,
                "spring": SpringDialog}[kind]
        return self._show(kind, lambda: make(self.host))
