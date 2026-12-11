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
from .asm5_ui import _Form, _num
from .theme import C


class AssemblySketching:
    """Starting, editing and finishing the assembly's own sketches."""

    def __init__(self, host) -> None:
        self.host = host
        self.picking = False
        # while one is being drawn: {"id": its id or 0 for a new one,
        # "plane", "camera", "images"}
        self.active: Optional[Dict[str, Any]] = None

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
        """A pick while choosing where to sketch: taken, or not ours."""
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
                doc.cuts.remove(cut)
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

    def extrude(self):
        return self._open(ExtrudeCutDialog)

    def hole(self):
        doc = self.doc
        if doc is None:
            return None
        if not any(held.sketch is not None and any(
                kind != "arc" for kind in hole_centres(held.sketch).values())
                for held in doc.sketches):
            # no sketch with a point to drill: the hole typed in where it goes
            return self.host.assembly_ui.tools.hole()
        return self._open(SketchHoleDialog)

    def _open(self, cls):
        doc = self.doc
        if doc is None:
            return None
        if not doc.sketches:
            QtWidgets.QMessageBox.information(
                self.host, "Assembly Features",
                "Make a 2D Sketch in the assembly first: this is made "
                "from one.")
            return None
        dialog = cls(self.host.assembly_ui.tools)
        dialog.show()
        return dialog


class _FromSketch(_Form):
    """What every feature made from an assembly sketch asks."""

    def __init__(self, tools, title: str, icon: str) -> None:
        super().__init__(tools, title, icon)
        self.sketch = self.combo("Sketch", [(s.name, s.id)
                                            for s in self.doc.sketches])
        self.flip = QtWidgets.QCheckBox("Flip")
        self.flip.setToolTip("The other way from the sketch")

    def add_targets(self) -> None:
        self.form.addRow("", self.flip)
        self.target_list = QtWidgets.QListWidget()
        self.target_list.setToolTip("None ticked: every part it meets")
        picked = set(self.tools.selected())
        for o in self.doc.occurrences:
            item = QtWidgets.QListWidgetItem(o.label)
            item.setData(QtCore.Qt.UserRole, o.id)
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.Checked if o.id in picked
                               else QtCore.Qt.Unchecked)
            self.target_list.addItem(item)
        self.form.addRow("Only", self.target_list)
        self.note.setText("Cut where the parts sit; the parts' own files "
                          "are not changed.  Nothing ticked under Only cuts "
                          "every part it meets.")

    def targets(self):
        return [self.target_list.item(i).data(QtCore.Qt.UserRole)
                for i in range(self.target_list.count())
                if self.target_list.item(i).checkState()
                == QtCore.Qt.Checked]


class ExtrudeCutDialog(_FromSketch):
    """Extrude, cut: an assembly sketch's closed regions run out square
    to it, through the parts where they sit."""

    def __init__(self, tools) -> None:
        super().__init__(tools, "Assembly Extrude Cut", "extrude")
        self.regions = QtWidgets.QListWidget()
        self.regions.setToolTip("The closed regions it cuts; none ticked: "
                                "every one")
        self.form.addRow("Regions", self.regions)
        self.extent = self.combo("Extents", [("Through All", "all"),
                                             ("Distance", "distance")])
        self.depth = self.line("Distance", "10")
        self.add_targets()
        self.sketch.currentIndexChanged.connect(self._fill_regions)
        self.extent.currentIndexChanged.connect(self._sync)
        self._fill_regions()
        self._sync()

    def _sync(self) -> None:
        self.depth.setEnabled(self.extent.currentData() == "distance")

    def _fill_regions(self) -> None:
        self.regions.clear()
        held = self.doc.sketch(self.sketch.currentData())
        if held is None or held.sketch is None:
            return
        for i, region in enumerate(kernel.sketch_regions(held.sketch)):
            item = QtWidgets.QListWidgetItem(
                "Region %d   (%s mm²)" % (i + 1, "%g" % round(
                    region["area"], 1)))
            item.setData(QtCore.Qt.UserRole, region["centre"])
            item.setFlags(item.flags() | QtCore.Qt.ItemIsUserCheckable)
            item.setCheckState(QtCore.Qt.Unchecked)
            self.regions.addItem(item)

    def apply(self):
        sid = self.sketch.currentData()
        held = self.doc.sketch(sid)
        if held is None or not kernel.sketch_regions(held.sketch):
            raise ValueError("%s has no closed region to cut with"
                             % (held.name if held else "That sketch"))
        profiles = [tuple(self.regions.item(i).data(QtCore.Qt.UserRole))
                    for i in range(self.regions.count())
                    if self.regions.item(i).checkState() == QtCore.Qt.Checked]
        depth = (0.0 if self.extent.currentData() == "all"
                 else _num(self.depth.text(), 10.0))
        self.doc.push_undo()
        cut = asmtools.add_sketch_cut(
            self.doc, sid, "extrude", profiles=profiles, depth=depth,
            flip=self.flip.isChecked(), targets=self.targets())
        self.tools.rebuilt("%s cut." % cut.name)
        return cut


class SketchHoleDialog(_FromSketch):
    """Hole: one at each point and circle centre of an assembly sketch,
    square to it, through the parts where they sit."""

    def __init__(self, tools) -> None:
        super().__init__(tools, "Assembly Hole", "hole")
        self.diameter = self.line("Diameter", "5")
        self.depth = self.line("Depth", "0", "0 goes through everything")
        self.count = QtWidgets.QLabel("")
        self.form.addRow("", self.count)
        self.add_targets()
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
        cut = asmtools.add_sketch_cut(
            self.doc, sid, "sketch_holes",
            depth=_num(self.depth.text()), flip=self.flip.isChecked(),
            diameter=_num(self.diameter.text(), 5.0), targets=self.targets())
        self.tools.rebuilt("%s cut." % cut.name)
        return cut
