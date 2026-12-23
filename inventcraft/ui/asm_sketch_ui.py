"""Sketches and features of the assembly itself (GitHub #56).

Inventor's assembly 3D Model tab: a 2D sketch kept in the assembly, not in
any part, drawn where the parts are; and features made from it that cut
the parts where they sit, their own files untouched: an extrusion of its
closed regions, or a hole at each of its points and circle centres.

The sketch is drawn with the part sketcher, the same editor and Sketch
tab, the way a drawing's sketches are: only where it is kept differs.
The cuts are AssemblyCut records (core/asmtools.py) of kind "extrude" and
"sketch_holes", applied with the assembly's other holes and cutouts.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from PySide6 import QtCore, QtWidgets

from ..core import asmtools, kernel
from ..core.features import hole_centres, plane_from_face, reversed_plane
from ..core.params import ParameterTable
from ..core.sketch import STANDARD_PLANES, Sketch, SketchPlane
from .asm_forms import Rows, _Form, _num
from .theme import C


class AssemblySketching:
    """Starting, editing and finishing the assembly's own sketches."""

    def __init__(self, host) -> None:
        self.host = host
        self.picking = False
        # while one is being drawn: {"id": its id or 0 for a new one,
        # "plane", "camera", "images"}
        self.active: Optional[Dict[str, Any]] = None
        # the Extrude dialog, while it is open
        self.dialog = None

    # -- what there is ------------------------------------------------------

    @property
    def doc(self):
        return self.host.assembly if self.host.in_assembly else None

    @property
    def editing(self) -> bool:
        return self.active is not None

    # -- starting one -------------------------------------------------------

    def start(self) -> None:
        """2D Sketch: pick an origin or work plane, or a flat face of a
        component, to sketch on."""
        host = self.host
        if self.doc is None:
            return
        if host.editor.active:
            host.finish_sketch()
            return
        self.picking = True
        # a click picks a face, not the whole component, and does not
        # start dragging a loose one about
        host.viewport.set_selection_mode("face")
        self._drag_before = host.viewport.component_freely_movable
        host.viewport.component_freely_movable = None
        planes = dict(STANDARD_PLANES)
        for item in getattr(self.doc, "work", None) or []:
            if item.kind != "plane":
                continue
            from .assembly_ui import _sketch_plane, asm_work_frame
            frame = asm_work_frame(self.doc, item)
            if frame is not None:
                planes["work:%d" % item.id] = _sketch_plane(frame, item.name)
        host.viewport.show_plane_picker(planes, host.assembly_ui._plane_size())
        host.status_message.setStyleSheet("")
        host.status_message.setText(
            "Pick a plane to sketch on, or a flat face of a component. Esc "
            "to cancel.")

    def _end_pick(self) -> None:
        self.picking = False
        vp = self.host.viewport
        vp.hide_plane_picker()
        vp.set_selection_mode("assembly")
        vp.component_freely_movable = getattr(self, "_drag_before", None)

    def cancel_pick(self) -> bool:
        if not self.picking:
            return False
        self._end_pick()
        self.host.status_message.setText("Cancelled.")
        return True

    def on_selection(self) -> bool:
        """A pick while choosing where to sketch, or while the Extrude
        dialog is open: taken, or not ours."""
        if self.dialog is not None:
            return self.dialog.on_view_pick()
        if not self.picking:
            return False
        vp = self.host.viewport
        plane = None
        key = vp.picked_plane()
        if key:
            if key in STANDARD_PLANES:
                p = STANDARD_PLANES[key]
                plane = SketchPlane(p.origin, p.normal, p.xdir, p.name)
            elif key.startswith("work:"):
                item = next((w for w in self.doc.work
                             if "work:%d" % w.id == key), None)
                if item is not None:
                    from .assembly_ui import _sketch_plane, asm_work_frame
                    frame = asm_work_frame(self.doc, item)
                    if frame is not None:
                        plane = _sketch_plane(frame, item.name)
        else:
            try:
                picked = vp.selected_component_shapes()
            except Exception:                               # noqa: BLE001
                picked = []
            from OCP.TopAbs import TopAbs_FACE
            from OCP.TopoDS import TopoDS
            for _oid, shape in picked:
                if shape.ShapeType() == TopAbs_FACE:
                    plane = plane_from_face(TopoDS.Face_s(shape))
                    if plane is not None:
                        if vp.eye_side(plane) < 0:
                            plane = reversed_plane(plane)
                        plane.name = "Face"
                    break
            if plane is None and picked:
                self.host.status_message.setText(
                    "That is not a flat face: pick a plane or a flat face.")
                vp.clear_selection()
                return True
        if plane is None:
            return True
        self._end_pick()
        vp.clear_selection()
        self.begin(Sketch(plane, ""), 0)
        return True

    # -- drawing one --------------------------------------------------------

    def edit(self, sketch_id: int) -> None:
        held = self.doc.sketch(sketch_id) if self.doc else None
        if held is None or held.sketch is None:
            return
        if self.host.editor.active:
            self.host.finish_sketch()
        copy = Sketch.from_dict(held.sketch.to_dict())
        self.begin(copy, held.id)

    def begin(self, sketch: Sketch, sketch_id: int) -> None:
        from .main_window import TAB_SKETCH
        host = self.host
        doc = self.doc
        editor = host.editor
        images: Dict[str, Any] = {}

        def add_image(data, name=""):
            key = "img%d" % (len(images) + 1)
            images[key] = data
            return key
        self.active = {"id": sketch_id, "camera": host.viewport.camera_state(),
                       "images": (editor.image_store, editor.image_adder)}
        host.close_dialogs()
        editor.autoscale = False
        # the parts where they sit: their corners and edge middles are
        # places to snap to
        placed = [o.placed() for o in doc.active()
                  if o.shape is not None and o.visible]
        placed = [s for s in placed if s is not None and not s.IsNull()]
        editor.set_model_shape(kernel.compound(placed) if placed else None)
        editor.image_store = images
        editor.image_adder = add_image
        params = doc.parameter_view() if hasattr(doc, "parameter_view") \
            else ParameterTable()
        editor.begin(sketch, params)
        from ..core import prefs as user_prefs
        if user_prefs.prefs().sketch_look_at:
            host.viewport.look_at_plane(sketch.plane, fit=True, animate=True)
        host.viewport.refresh_grid()
        host.ribbon.set_tab_visible(TAB_SKETCH, True)
        host.ribbon.show_tab(TAB_SKETCH)
        host._sync_tool_buttons()
        host.status_message.setStyleSheet("")
        host.status_message.setText(
            "Sketching in the assembly: the Sketch tab's tools, Finish "
            "Sketch when done.")

    def finish(self) -> None:
        """Finish Sketch: the sketch goes into the assembly, one undo step,
        and the cuts made from it follow it."""
        from .main_window import TAB_ASM_MODEL, TAB_SKETCH
        host = self.host
        held = self.active
        if held is None:
            return
        self.active = None
        editor = host.editor
        sketch = editor.sketch
        editor.end()
        editor.image_store, editor.image_adder = held["images"]
        doc = self.doc
        drawn = sketch is not None and (sketch.entities or any(
            not p.origin for p in sketch.points.values()))
        if doc is not None and drawn:
            doc.push_undo()
            existing = doc.sketch(held["id"]) if held["id"] else None
            if existing is not None:
                existing.sketch = sketch
                doc.modified = True
            else:
                existing = doc.add_sketch(sketch)
            host.status_message.setText("%s is in the assembly."
                                        % existing.name)
        else:
            host.status_message.setText("Nothing was drawn, so no sketch.")
        host.ribbon.set_tab_visible(TAB_SKETCH, False)
        host.ribbon.show_tab(TAB_ASM_MODEL)
        host.ribbon.set_hint("")
        host.status_sketch.setText("")
        host.status_fix.hide()
        if held.get("camera") is not None:
            host.viewport.restore_camera(held["camera"])
        host.assembly_ui.rebuild()
        host.assembly_ui.browser.refresh()
        host.update_title()
        host._sync_tool_buttons()

    # -- the tree's choices -------------------------------------------------

    def toggle_visible(self, sketch_id: int) -> None:
        held = self.doc.sketch(sketch_id) if self.doc else None
        if held is None:
            return
        held.visible = not held.visible
        self.doc.modified = True
        self.host.assembly_ui.rebuild()
        self.host.assembly_ui.browser.refresh()

    def delete(self, sketch_id: int) -> None:
        doc = self.doc
        held = doc.sketch(sketch_id) if doc else None
        if held is None:
            return
        made = [c.name for c in doc.cuts if getattr(c, "sketch", 0) ==
                sketch_id and c.kind in ("extrude", "sketch_holes")]
        text = "Delete %s?" % held.name
        if made:
            text += "\n\nThese are made from it and go too:\n  %s" % (
                "\n  ".join(made))
        if QtWidgets.QMessageBox.question(
                self.host, "Delete", text) != QtWidgets.QMessageBox.Yes:
            return
        doc.push_undo()
        doc.remove_sketch(sketch_id)
        self.host.assembly_ui.rebuild()
        self.host.assembly_ui.browser.refresh()
        self.host.update_title()

    def action(self, what: str, item_id: int) -> None:
        """What the tree asks of a sketch or a cut made from one."""
        if what == "edit_feature":
            cut = next((c for c in self.doc.cuts if c.id == item_id), None) \
                if self.doc else None
            if cut is not None and cut.kind == "extrude" and cut.feature:
                self.extrude(item_id)
            return
        if what == "end":
            doc = self.doc
            if doc is None:
                return
            doc.push_undo()
            doc.cuts_end = None if item_id < 0 else int(item_id)
            doc.modified = True
            self.host.assembly_ui.rebuild()
            self.host.assembly_ui.browser.refresh()
            self.host.update_title()
            return
        if what == "edit":
            self.edit(item_id)
        elif what == "visible":
            self.toggle_visible(item_id)
        elif what == "delete":
            self.delete(item_id)
        elif what in ("suppress", "delete_cut"):
            doc = self.doc
            cut = next((c for c in doc.cuts if c.id == item_id), None) \
                if doc else None
            if cut is None:
                return
            doc.push_undo()
            if what == "suppress":
                cut.suppressed = not cut.suppressed
            else:
                index = doc.cuts.index(cut)
                doc.cuts.remove(cut)
                if doc.cuts_end is not None and index < doc.cuts_end:
                    doc.cuts_end -= 1
            doc.modified = True
            self.host.assembly_ui.rebuild()
            self.host.assembly_ui.browser.refresh()
            self.host.update_title()

    def lines(self):
        """Each visible assembly sketch as one compound of its lines and
        its points, where it is in the assembly, to draw."""
        from OCP.BRep import BRep_Builder
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
        from OCP.TopoDS import TopoDS_Compound
        from OCP.gp import gp_Pnt
        doc = self.doc
        out = []
        editing = self.active["id"] if self.active else None
        for held in (getattr(doc, "sketches", None) or []) if doc else []:
            if not held.visible or held.sketch is None or held.id == editing:
                continue
            sketch = held.sketch
            builder = BRep_Builder()
            compound = TopoDS_Compound()
            builder.MakeCompound(compound)
            count = 0
            for eid, entity in sketch.entities.items():
                if entity.kind == "point":
                    continue
                try:
                    edge = kernel._sketch_edge(sketch, eid)
                except Exception:                           # noqa: BLE001
                    edge = None
                if edge is not None:
                    builder.Add(compound, edge)
                    count += 1
            for pid, kind in hole_centres(sketch).items():
                if kind == "point":
                    p = sketch.points[pid]
                    builder.Add(compound, BRepBuilderAPI_MakeVertex(
                        gp_Pnt(*sketch.plane.to_3d(p.x, p.y))).Vertex())
                    count += 1
            if count:
                out.append(compound)
        return out

    # -- the features made from one -----------------------------------------

    def extrude(self, cut_id: int = 0):
        """Extrude, Inventor's assembly way: the part's Extrude, every
        extent and direction, always a cut, through whatever it meets."""
        doc = self.doc
        if doc is None:
            return None
        if not doc.sketches:
            QtWidgets.QMessageBox.information(
                self.host, "Assembly Features",
                "Make a 2D Sketch in the assembly first: this is made "
                "from one.")
            return None
        cut = next((c for c in doc.cuts if c.id == cut_id), None) \
            if cut_id else None
        self.close_dialog()
        self.dialog = AssemblyExtrudeDialog(self, cut)
        self.dialog.show()
        return self.dialog

    def hole(self):
        doc = self.doc
        if doc is None:
            return None
        if not any(held.sketch is not None and any(
                kind != "arc" for kind in hole_centres(held.sketch).values())
                for held in doc.sketches):
            # no sketch with a point to drill: the hole typed in where it goes
            return self.host.assembly_ui.tools.hole()
        dialog = SketchHoleDialog(self.host.assembly_ui.tools)
        dialog.show()
        return dialog

    def close_dialog(self) -> None:
        dialog = getattr(self, "dialog", None)
        self.dialog = None
        if dialog is not None:
            dialog.finish(False)

    def dialog_pick(self) -> bool:
        """A click in the view while the Extrude dialog is open: its."""
        dialog = getattr(self, "dialog", None)
        return dialog is not None and dialog.on_view_pick()


def region_at(sketch, u: float, v: float):
    """The closed region of a sketch a point of it lies in: the smallest,
    when regions sit one in another; None when it is in none."""
    from OCP.BRepClass import BRepClass_FaceClassifier
    from OCP.TopAbs import TopAbs_FACE, TopAbs_IN, TopAbs_ON
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Pnt
    p = gp_Pnt(*sketch.plane.to_3d(u, v))
    best = None
    for region in kernel.sketch_regions(sketch):
        face = region["face"]
        if face.ShapeType() != TopAbs_FACE:
            continue
        state = BRepClass_FaceClassifier(TopoDS.Face_s(face), p,
                                         1e-6).State()
        if state in (TopAbs_IN, TopAbs_ON) and (
                best is None or region["area"] < best["area"]):
            best = region
    return best


class AssemblyExtrudeDialog(QtWidgets.QDialog):
    """The part's Extrude, in an assembly: profiles picked in the view,
    Direction, Extents with every kind the part has, Distance B and the
    tapers.  Always a cut, and it cuts whatever it passes through; the
    parts' own files are not changed."""

    def __init__(self, owner: AssemblySketching, cut=None) -> None:
        from ..core.features import ExtrudeFeature, ProfileSelection
        from .dialogs import ExtrudeDialog
        from .widgets import SegmentedControl
        host = owner.host
        super().__init__(host)
        self.owner, self.host, self.cut = owner, host, cut
        self.doc = owner.doc
        self.setWindowTitle("Extrude" if cut is None else
                            "Edit %s" % cut.name)
        self.setWindowIcon(icons_icon("extrude"))
        f = cut.extrusion(self.doc) if cut is not None else None
        if f is None:
            f = ExtrudeFeature()
            f.extent, f.distance = "through_all", "10"
        self.feature = f
        self.profiles = ProfileSelection.from_list(f.profiles.to_list())
        self.to_on = dict(cut.to_on) if cut is not None else {}
        self.from_on = dict(cut.from_on) if cut is not None else {}
        self.picking = ""            # "profiles", "to", "from" or ""
        self._drawn = []

        layout = QtWidgets.QVBoxLayout(self)
        form = Rows()
        layout.addWidget(form)

        # Input Geometry
        self.profile_button = QtWidgets.QPushButton("Select")
        self.profile_button.setCheckable(True)
        self.profile_button.setToolTip(
            "Click closed regions of the assembly's sketches in the view; "
            "click again to take one out")
        self.profile_button.toggled.connect(
            lambda on: self._arm("profiles" if on else ""))
        self.profile_count = QtWidgets.QLabel("")
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.profile_button)
        row.addWidget(self.profile_count, 1)
        form.addRow("Profiles", row)
        self.from_button, self.from_label = self._end_row(
            form, "From", "from", "Where it starts: the sketch, or a face "
            "of a component or a plane")

        # Behavior
        self.direction = SegmentedControl(ExtrudeDialog.DIRECTIONS)
        form.addRow("Direction", self.direction)
        self.extent = QtWidgets.QComboBox()
        for text, key, tip in ExtrudeDialog.EXTENTS:
            self.extent.addItem(text, key)
            self.extent.setItemData(self.extent.count() - 1, tip,
                                    QtCore.Qt.ToolTipRole)
        self.distance = QtWidgets.QLineEdit(f.distance)
        extents = QtWidgets.QHBoxLayout()
        extents.addWidget(self.extent)
        extents.addWidget(self.distance, 1)
        form.addRow("Extents", extents)
        self.to_button, self.to_label = self._end_row(
            form, "To", "to", "What it runs to: a face of a component, or a "
            "plane")
        self.distance2 = QtWidgets.QLineEdit(f.distance2)
        form.addRow("Distance B", self.distance2)
        self.taper = QtWidgets.QLineEdit(f.taper)
        form.addRow("Taper", self.taper)
        self.taper2 = QtWidgets.QLineEdit(f.taper2)
        form.addRow("Taper B", self.taper2)
        self.form = form

        # Output: a cut, and nothing else
        out = QtWidgets.QLabel("Cut")
        out.setToolTip("An assembly Extrude only cuts")
        form.addRow("Output", out)
        self.note = QtWidgets.QLabel(
            "Cuts whatever it passes through, where the parts sit; the "
            "parts' own files are not changed.")
        self.note.setWordWrap(True)
        self.note.setProperty("hint", True)
        layout.addWidget(self.note)
        self.error = QtWidgets.QLabel("")
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: %s;" % C.error)
        layout.addWidget(self.error)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(lambda: self.finish(True))
        buttons.rejected.connect(lambda: self.finish(False))
        layout.addWidget(buttons)

        # the values, as the feature has them
        if f.extent in ("symmetric", "asymmetric"):
            self.direction.set_value(f.extent)
            extent = "distance"
        else:
            self.direction.set_value("flipped" if f.reversed else "default")
            extent = f.extent
        self.extent.setCurrentIndex(max(0, self.extent.findData(extent)))
        for w in (self.distance, self.distance2, self.taper, self.taper2):
            w.textChanged.connect(self.preview)
        self.extent.currentIndexChanged.connect(self.preview)
        self.direction.changed.connect(lambda _k: self.preview())

        # nothing picked yet: the region, when the sketch has only one
        if not self.profiles:
            regions = [(held.id, r) for held in self.doc.sketches
                       if held.visible and held.sketch is not None
                       for r in kernel.sketch_regions(held.sketch)]
            if len(regions) == 1:
                sid, region = regions[0]
                self.profiles.add(sid, region["centre"])
        vp = host.viewport
        self._movable = vp.component_freely_movable
        vp.component_freely_movable = None
        self.preview()
        if not self.profiles:
            self.profile_button.setChecked(True)

    # -- the rows -----------------------------------------------------------

    def _end_row(self, form, label, which, tip):
        button = QtWidgets.QPushButton("Select")
        button.setCheckable(True)
        button.setToolTip(tip)
        button.toggled.connect(
            lambda on, w=which: self._arm(w if on else ""))
        shown = QtWidgets.QLabel("")
        clear = QtWidgets.QToolButton()
        clear.setText("×")
        clear.setToolTip("Clear it")
        clear.clicked.connect(lambda _=False, w=which: self._clear_end(w))
        row = QtWidgets.QHBoxLayout()
        row.addWidget(button)
        row.addWidget(shown, 1)
        row.addWidget(clear)
        holder = QtWidgets.QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        form.addRow(label, holder)
        button._row = holder
        return button, shown

    def _arm(self, what: str) -> None:
        self.picking = what
        vp = self.host.viewport
        for button, key in ((self.profile_button, "profiles"),
                            (self.to_button, "to"),
                            (self.from_button, "from")):
            if button.isChecked() != (what == key):
                button.blockSignals(True)
                button.setChecked(what == key)
                button.blockSignals(False)
        vp.hide_plane_picker()
        if what in ("to", "from"):
            vp.set_selection_mode("face")
            planes = dict(STANDARD_PLANES)
            planes.update({k: p for k, p in self._planes().items()})
            vp.show_plane_picker(planes, self.host.assembly_ui._plane_size())
        else:
            vp.set_selection_mode("none" if what == "profiles"
                                  else "assembly")

    def _planes(self):
        from ..core import asmtools
        ctx = asmtools.context_of(self.doc)
        return {k: p for k, p in ctx.planes.items() if k.startswith("work:")}

    def _clear_end(self, which: str) -> None:
        if which == "to":
            self.to_on, self.feature.to_plane = {}, ""
        else:
            self.from_on, self.feature.from_plane = {}, ""
        self.preview()

    # -- picks in the view --------------------------------------------------

    def on_view_pick(self) -> bool:
        # letting go of the pick is a selection change of its own: not a
        # second pick
        if getattr(self, "_in_pick", False):
            return True
        self._in_pick = True
        try:
            return self._view_pick()
        finally:
            self._in_pick = False

    def _view_pick(self) -> bool:
        vp = self.host.viewport
        if not self.picking:
            return True
        if self.picking == "profiles":
            pos = getattr(vp, "_press_pos", None)
            if pos is None:
                return True
            for held in self.doc.sketches:
                if not held.visible or held.sketch is None:
                    continue
                uv = vp.plane_point(pos.x(), pos.y(), held.sketch.plane)
                region = region_at(held.sketch, *uv) if uv else None
                if region is None:
                    continue
                items = self.profiles.to_list()
                found = [i for i in items if i[0] == held.id and region_at(
                    held.sketch, i[1], i[2]) is not None and region_at(
                    held.sketch, i[1], i[2])["index"] == region["index"]]
                if found:
                    for item in found:
                        items.remove(item)
                    from ..core.features import ProfileSelection
                    self.profiles = ProfileSelection.from_list(items)
                else:
                    self.profiles.add(held.id, region["centre"])
                break
            vp.clear_selection()
            self.preview()
            return True
        key = vp.picked_plane()
        which = self.picking
        if key:
            name = key
            on = {}
        else:
            name, on = "", {}
            try:
                picked = vp.selected_component_shapes()
            except Exception:                               # noqa: BLE001
                picked = []
            from OCP.TopAbs import TopAbs_FACE
            for oid, shape in picked:
                if shape.ShapeType() == TopAbs_FACE:
                    attachment = self.host.assembly_ui._attachment_of(
                        oid, shape)
                    if attachment is not None:
                        on = attachment.to_dict()
                        name = "__%s" % which
                    break
            if not name:
                vp.clear_selection()
                return True
        if which == "to":
            self.to_on, self.feature.to_plane = on, name
        else:
            self.from_on, self.feature.from_plane = on, name
        vp.clear_selection()
        self._arm("")
        self.preview()
        return True

    # -- what it makes ------------------------------------------------------

    def _store(self) -> None:
        f = self.feature
        mode = self.extent.currentData()
        direction = self.direction.value()
        if mode == "distance" and direction in ("symmetric", "asymmetric"):
            f.extent, f.reversed = direction, False
        else:
            f.extent, f.reversed = mode, direction == "flipped"
        f.distance = self.distance.text()
        f.distance2 = self.distance2.text()
        f.taper = self.taper.text() or "0"
        f.taper2 = self.taper2.text() or "0"
        f.profiles = self.profiles
        f.operation = "cut"
        ids = self.profiles.sketch_ids()
        if ids:
            f.sketch_id = ids[0]

    def _record(self):
        """The cut this dialog makes, standing alone: for the preview and
        for OK."""
        from ..core import asmtools
        self._store()
        f = self.feature
        record = asmtools.AssemblyCut(
            self.cut.id if self.cut else 0,
            self.cut.name if self.cut else "Extrusion", "extrude",
            sketch=f.sketch_id, feature=f.to_dict(),
            to_on=dict(self.to_on), from_on=dict(self.from_on))
        return record

    def _sync(self) -> None:
        mode = self.extent.currentData()
        direction = self.direction.value()
        ending = mode in ("to_plane", "from_to")
        self.distance.setEnabled(mode == "distance")
        self.form.setRowVisible(self.to_button._row, ending)
        self.form.setRowVisible(self.from_button._row, mode == "from_to" or (
            mode == "distance" and direction in ("default", "flipped")))
        asym = mode == "distance" and direction == "asymmetric"
        self.form.setRowVisible(self.distance2, asym)
        self.form.setRowVisible(self.taper2, asym)
        self.taper.setEnabled(mode == "distance" and direction != "symmetric")
        n = len(self.profiles.to_list())
        self.profile_count.setText("%d picked" % n if n else
                                   "Click regions in the view")
        for label, on, name in ((self.to_label, self.to_on,
                                 self.feature.to_plane),
                                (self.from_label, self.from_on,
                                 self.feature.from_plane)):
            if on:
                occ = self.doc.occurrence(int(on.get("occurrence", 0)))
                label.setText("a face of %s" % (occ.label if occ else "?"))
            elif name:
                label.setText(name.replace("work:", "work plane "))
            else:
                label.setText("")

    def preview(self) -> None:
        self._sync()
        vp = self.host.viewport
        if self._drawn:
            vp.remove_drawn(self._drawn)
            self._drawn = []
        self.error.setText("")
        if not self.profiles:
            vp.redraw()
            return
        try:
            tools = self._record().tools(self.doc)
        except Exception as exc:                            # noqa: BLE001
            self.error.setText(str(exc))
            vp.redraw()
            return
        with vp.collecting() as drawn:
            for tool in tools:
                vp.draw_ghost(tool, "#e5484d", 0.6)
        self._drawn = list(drawn)
        vp.redraw()

    def finish(self, ok: bool) -> None:
        vp = self.host.viewport
        if ok:
            if not self.profiles:
                self.error.setText("Pick the regions it cuts first.")
                return
            record = self._record()
            try:
                record.tools(self.doc)
            except Exception as exc:                        # noqa: BLE001
                self.error.setText(str(exc))
                return
            self.doc.push_undo()
            if self.cut is None:
                count = sum(1 for c in self.doc.cuts
                            if c.kind == "extrude") + 1
                record.id = self.doc.new_id()
                record.name = "Extrusion %d" % count
                self.doc.cuts.append(record)
                end = self.doc.cuts_end
                if end is not None:
                    # a new feature goes in where the End of Features is
                    self.doc.cuts.insert(end, self.doc.cuts.pop())
                    self.doc.cuts_end = end + 1
            else:
                self.cut.sketch = record.sketch
                self.cut.feature = record.feature
                self.cut.to_on, self.cut.from_on = record.to_on, \
                    record.from_on
            self.doc.modified = True
        if self._drawn:
            vp.remove_drawn(self._drawn)
            self._drawn = []
        vp.hide_plane_picker()
        vp.set_selection_mode("assembly")
        vp.component_freely_movable = self._movable
        if self.owner.dialog is self:
            self.owner.dialog = None
        self.picking = ""
        self.close()
        if ok:
            self.host.assembly_ui.rebuild()
            self.host.assembly_ui.browser.refresh()
            self.host.update_title()
            self.host.status_message.setText("Extruded, cut.")
        else:
            vp.redraw()

    def closeEvent(self, event) -> None:
        if self.owner.dialog is self:
            self.finish(False)
        super().closeEvent(event)


def icons_icon(name: str):
    from . import icons
    return icons.icon(name, 24)


class SketchHoleDialog(_Form):
    """Hole: one at each point and circle centre of an assembly sketch,
    square to it, through whatever it meets where the parts sit."""

    def __init__(self, tools) -> None:
        super().__init__(tools, "Assembly Hole", "hole")
        self.sketch = self.combo("Sketch", [(s.name, s.id)
                                            for s in self.doc.sketches])
        self.diameter = self.line("Diameter", "5", unit="mm")
        self.depth = self.line("Depth", "0", "0 goes through everything",
                               "mm")
        self.flip = QtWidgets.QCheckBox("Flip")
        self.flip.setToolTip("The other way from the sketch")
        self.form.addRow("", self.flip)
        self.count = QtWidgets.QLabel("")
        self.form.addRow("", self.count)
        self.note.setText("Cut where the parts sit, through whatever it "
                          "meets; the parts' own files are not changed.")
        self.sketch.currentIndexChanged.connect(self._count)
        # the first sketch with somewhere to drill
        for i in range(self.sketch.count()):
            held = self.doc.sketch(self.sketch.itemData(i))
            if held is not None and held.sketch is not None and any(
                    k != "arc" for k in hole_centres(held.sketch).values()):
                self.sketch.setCurrentIndex(i)
                break
        self._count()

    def _count(self) -> None:
        held = self.doc.sketch(self.sketch.currentData())
        n = 0 if held is None or held.sketch is None else sum(
            1 for k in hole_centres(held.sketch).values() if k != "arc")
        self.count.setText("%d hole(s): at its points and circle centres"
                           % n if n else
                           "No points or circles in it to drill at")
        self.count.setStyleSheet("" if n else "color: %s;" % C.warn)

    def apply(self):
        sid = self.sketch.currentData()
        held = self.doc.sketch(sid)
        if held is None or not any(
                k != "arc" for k in hole_centres(held.sketch).values()):
            raise ValueError("Put points or circles in the sketch where the "
                             "holes go")
        self.doc.push_undo()
        count = sum(1 for c in self.doc.cuts if c.kind == "sketch_holes") + 1
        cut = asmtools.add_sketch_cut(
            self.doc, sid, "sketch_holes", name="Hole %d" % count,
            depth=_num(self.depth.text()), flip=self.flip.isChecked(),
            diameter=_num(self.diameter.text(), 5.0))
        end = self.doc.cuts_end
        if end is not None:
            self.doc.cuts.insert(end, self.doc.cuts.pop())
            self.doc.cuts_end = end + 1
        self.tools.rebuilt("%s cut." % cut.name)
        return cut
