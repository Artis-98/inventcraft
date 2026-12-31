"""The drawing workspace: placing views, dimensioning them, getting output.

The counterpart to ``assembly_ui`` and ``cam_ui``.  The document says what
the drawing is, ``core.views`` works out what it looks like, ``sheetpaint``
draws it, and this decides what happens when a button is pressed.
"""

from __future__ import annotations

import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtGui, QtPrintSupport, QtWidgets

from ..core import balloons
from ..core import bom, drawing as dwg, drawunits, fileformat, hlr, kernel
from ..core import paramlink, templates, titleblocks, unsaved, viewsetup
from ..core import views as viewgen
from ..core.drawing import (
    ANGULAR, AUXILIARY, Annotation, BASE, DETAIL, DIAMETER, DrawingDocument,
    LINEAR, PROJECTED,
    RADIUS, SECTION, Sheet, View, WITH_HIDDEN,
)
from ..core.drawingstates import ASSEMBLIES, PARTS, PRIMARY, sheet_kind
from . import drawingexport, i18n, icons
from .drawing_browser import DrawingBrowser
from .drawing_forms import (                              # noqa: F401
    DimensionDialog, GENERAL_TOLERANCES, PartsListDialog,
    CentrelinesDialog, OverlayDialog, RevisionTableDialog, SheetDialog, SymbolsDialog, TableDialog,
    TablePlacer, ViewDialog,
    bottom_row,
)
from . import drawpick
from .sheetcube import OrientationCube
from .theme import C


class DrawingController(QtCore.QObject):
    """Everything the main window does while a drawing is open."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.browser = DrawingBrowser(host)
        self.generator = viewgen.Generator()
        # a part open in a tab is drawn as it is there, saved or not, as
        # Inventor's drawings follow the part in memory
        self.generator.library.provider = self._open_part_shape
        self._properties: Dict[int, Dict[str, str]] = {}
        # views being placed with the cursor, and the model boxes their
        # previews are sized from
        self._placer: Optional["ViewPlacer"] = None
        self._boxes: Dict[str, Any] = {}
        self._wire()

    @property
    def document(self) -> Optional[DrawingDocument]:
        return getattr(self.host, "drawing", None)

    @property
    def canvas(self):
        return self.host.sheet_canvas

    def _wire(self) -> None:
        b = self.browser
        b.sheet_activated.connect(self.activate_sheet)
        b.sheet_rename_requested.connect(self._commit_sheet_rename)
        b.state_requested.connect(self.state_action)
        b.view_selected.connect(self._view_selected)
        b.view_activated.connect(self.open_model)
        b.context_requested.connect(self._browser_menu)

        canvas = self.canvas
        canvas.changed.connect(self._canvas_changed)
        canvas.selection_changed.connect(self._canvas_selection)
        # a view double-clicked opens its box again, as in Inventor; the
        # model it shows is a right-click away
        canvas.view_activated.connect(self.edit_view)
        canvas.context_requested.connect(self._canvas_menu)
        canvas.placing_finished.connect(self._placing_finished)
        canvas.delete_requested.connect(self.delete_selected)
        # a dimension double-clicked opens its text; a leg dragged to
        # another point is tied to the model there
        canvas.annotation_activated.connect(self.edit_annotation)
        canvas.table_activated.connect(self.edit_table)
        canvas.title_block_activated.connect(self.edit_title_block)
        canvas.sketch_activated.connect(self.edit_drawing_sketch)
        canvas.border_activated.connect(self.edit_border)
        canvas.grip_snap = self._grip_snap
        canvas.grip_moved.connect(self._grip_moved)
        canvas.fence_moved.connect(self._fence_moved)

    # --------------------------------------------------------------- rebuild

    def rebuild(self, force: bool = False, keep_view: bool = True,
                draft: bool = False, handed=None):
        """Draw what needs drawing.  ``draft``: new plain views quick and
        rough first, the real lines put in from the workers as they come
        back, so placing a view of a big assembly does not hold the
        window up.  Inventor draws a view being placed the same way."""
        doc = self.document
        if doc is None:
            return None
        report = self.generator.rebuild(doc, force=force, draft=draft,
                                        handed=handed)
        if draft:
            self._refine_soon()
        try:
            # the next view placed finds its model already loaded
            self.generator.warm(doc)
        except Exception:
            pass
        if draft:
            # the views first: weighing a big assembly for the title block
            # is seconds, and can come a moment after the sheet is up
            QtCore.QTimer.singleShot(0, self._properties_later)
        else:
            self._refresh_properties()
        self._centres_turned()
        self.canvas.model_properties = self._sheet_properties
        self.canvas.set_document(doc, keep_view=keep_view)
        self.browser.set_document(doc)
        self.host.properties.update_from(doc)
        session = getattr(self.host, "session", None)
        entry = session.by_document(doc) if session is not None else None
        if entry is not None:
            entry.behind, entry.lost = list(report.behind), list(report.lost)
            entry.maybe = list(report.maybe)
            session.record_new_sources(entry)
        self.host.update_title()

        host = self.host
        host.status_build.setText(report.message)
        if report.missing or report.errors:
            host.status_build.setStyleSheet("color: %s;" % C.error)
        elif report.stale:
            host.status_build.setStyleSheet("color: %s;" % C.warn)
        else:
            host.status_build.setStyleSheet("color: %s;" % C.text_dim)
        # Update is always there to press: a part open in a tab can have
        # changed without being saved, which no file stamp shows
        if hasattr(host, "drawing_update_button"):
            host.drawing_update_button.setEnabled(True)
        return report

    def write_in(self, unit: str) -> bool:
        """Every size on the drawing written in millimetres or inches, as
        one step to undo.  Nothing drawn changes."""
        doc = self.document
        if doc is None or unit not in drawunits.UNITS or (
                unit == doc.size_unit and doc.units == dwg.SIZE_UNIT):
            return False
        doc.push_undo()
        drawunits.set_unit(doc, unit)
        doc.modified = True
        self.rebuild()
        self.canvas.update()
        self.host.update_title()
        said = i18n.tr("The sizes are written in inches now."
                       if unit == drawunits.INCH else
                       "The sizes are written in millimetres now.")
        own = drawunits.own_words(doc)
        if own:
            said += " " + i18n.tr(
                "Typed by hand and left as they are, look at them: %d.") % own
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(said)
        return True

    def update_views(self, message: str = "") -> None:
        """Every view drawn again from the models as they are now, with
        the window kept: a big model goes on rough at once and the real
        lines follow from the workers, view by view."""
        doc = self.document
        if doc is None:
            return None
        self.generator.forget_models(doc)
        if doc.units != dwg.SIZE_UNIT and doc.size_unit == dwg.SIZE_UNIT:
            # one from an inch template of 0.6.9 or before: its title block
            # said in, and its sizes always were millimetres
            doc.units = dwg.SIZE_UNIT
            doc.modified = True
        report = self.rebuild(force=True, draft=True)
        session = getattr(self.host, "session", None)
        entry = session.by_document(doc) if session is not None else None
        if entry is not None:
            session.record_sources(entry)
        if message:
            self.host.status_message.setStyleSheet("")
            self.host.status_message.setText(message)
        return report

    def may_update(self) -> bool:
        """Before the views are drawn again: with a file they were drawn
        from gone, its lines go too, and that is asked first."""
        doc = self.document
        lost = self.generator.gone(doc) if doc is not None else []
        return not lost or self._ask_without(lost)

    def _ask_without(self, lost) -> bool:
        box = QtWidgets.QMessageBox(self.host)
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setWindowTitle("Out of date")
        box.setText(i18n.tr("Not found: %s. Drawn again, the views lose the "
                            "lines of it.") % ", ".join(lost))
        update = box.addButton("Update", QtWidgets.QMessageBox.ActionRole)
        cancel = box.addButton(QtWidgets.QMessageBox.Cancel)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        return box.clickedButton() is update

    def update_pressed(self) -> None:
        """Update on the ribbon."""
        if self.may_update():
            self.update_views()

    def update_view(self, view_id: int) -> None:
        """One view, and what comes from it, drawn from its model as it
        is now; the rest of the sheet left as it is."""
        doc = self.document
        sheet = doc.active() if doc else None
        view = sheet.view(view_id) if sheet else None
        if view is None or not self.may_update():
            return
        self.generator.forget_models(doc)
        again = [view] + _descendants(sheet, view.id)
        report = self.generator.redraw(doc, sheet, again)
        unsaved.changed_beside(doc)
        self.canvas.update()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s updated." % view.label if report.ok else
            "%s: %s" % (view.label, "; ".join(report.errors[:2])))

    # -- drafts made real ---------------------------------------------------

    def _draft_views(self):
        doc = self.document
        if doc is None:
            return []
        return [(sheet, view) for sheet in doc.live_sheets()
                for view in sheet.views if getattr(view, "draft", False)]

    def _refine_soon(self) -> None:
        """Ask the workers for the real lines of every draft view."""
        if not self._draft_views():
            return
        jobs = {}
        try:
            jobs = self.generator.exact_jobs(self.document)
        except Exception:
            jobs = {}
        self._refining = (self.document, jobs)
        timer = getattr(self, "_refine_timer", None)
        if timer is None:
            timer = self._refine_timer = QtCore.QTimer(self)
            timer.setInterval(60)
            timer.timeout.connect(self._refine_poll)
        if jobs:
            timer.start()
        else:
            # nobody to hand them to: drawn here once the draft is up
            timer.stop()
            QtCore.QTimer.singleShot(30, self._refine_poll)

    def _refine_poll(self) -> None:
        held = getattr(self, "_refining", None)
        if held is None:
            self._refine_timer.stop()
            return
        doc, jobs = held
        if doc is not self.document:
            self._refine_timer.stop()
            self._refining = None
            return
        # each view goes in as soon as its own lines are back: one heavy
        # view no longer holds up the others
        done = {key: future for key, future in jobs.items()
                if future.done()}
        waiting = {key: future for key, future in jobs.items()
                   if not future.done()}
        if waiting and not done:
            return
        if waiting:
            self._refining = (doc, waiting)
        else:
            self._refine_timer.stop()
            self._refining = None
        drafts = self._draft_views()
        if not drafts:
            return
        if waiting:
            ready = {key[1] for key in done}
            sheets = {key[0] for key in done}
            drafts = [(sheet, view) for sheet, view in drafts
                      if view.id in ready and id(sheet) in sheets]
            if not drafts:
                return
        for _sheet, view in drafts:
            view.projection = None
        self.rebuild(handed=done)
        waiting_centres = [view for _sheet, view in drafts
                           if getattr(view, "_want_centres", False)
                           and not getattr(view, "draft", False)]
        if waiting_centres:
            self._centres_when_drawn(waiting_centres)
        self.canvas.update()

    def refine_now(self, seconds: float = 120.0) -> None:
        """Wait for the real lines.  For tests, exports and printing."""
        import time
        end = time.monotonic() + seconds
        while getattr(self, "_refining", None) is not None \
                and time.monotonic() < end:
            QtWidgets.QApplication.processEvents()
            self._refine_poll()
            time.sleep(0.02)

    def _refresh_properties(self) -> None:
        """Resolve {Model.*} once per sheet, from its first base view."""
        doc = self.document
        self._properties = {}
        if doc is None:
            return
        for sheet in doc.live_sheets():
            base = sheet.base_view()
            if base is None or not base.ref.path:
                continue
            path = base.ref.resolve(doc.base_dir) if doc.base_dir else None
            if path is None:
                continue
            try:
                shape, model = viewgen.load_model(path, self.generator.library)
            except Exception:
                shape, model = None, None
            self._properties[sheet.id] = viewgen.model_properties(
                path, shape, model, self.generator.library)

    def _properties_later(self) -> None:
        if self.document is None:
            return
        self._refresh_properties()
        self.canvas.update()

    def _sheet_properties(self, sheet: Sheet) -> Dict[str, str]:
        return self._properties.get(sheet.id, {})

    # ---------------------------------------------------------------- sheets

    def activate_sheet(self, sheet_id: int) -> None:
        doc = self.document
        if doc is None or doc.sheet(sheet_id) is None:
            return
        if doc.sheet(sheet_id).suppressed:
            self.host.status_message.setText(i18n.tr(
                "That sheet is suppressed. Right-click it, Unsuppress."))
            return
        doc.active_sheet = sheet_id
        self.canvas.set_document(doc, keep_view=False)
        self.browser.refresh()

    def new_sheet(self) -> None:
        doc = self.document
        if doc is None:
            return
        doc.push_undo()
        current = doc.active()
        sheet = doc.add_sheet(current.size if current else "A3",
                              current.orientation if current else dwg.LANDSCAPE)
        doc.active_sheet = sheet.id
        self.rebuild(keep_view=False)
        self.host.status_message.setText("%s added." % sheet.name)

    def delete_sheet(self, sheet_id: Optional[int] = None) -> None:
        doc = self.document
        if doc is None:
            return
        sheet_id = sheet_id or doc.active_sheet
        sheet = doc.sheet(sheet_id)
        if sheet is None:
            return
        if not any(s.id != sheet_id for s in doc.live_sheets()):
            QtWidgets.QMessageBox.information(
                self.host, "Delete sheet",
                "A drawing keeps at least one sheet.")
            return
        answer = QtWidgets.QMessageBox.question(
            self.host, "Delete sheet",
            "Delete %s and everything on it?" % sheet.name,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.Cancel)
        if answer != QtWidgets.QMessageBox.Yes:
            return
        doc.push_undo()
        doc.remove_sheet(sheet_id)
        self.rebuild(keep_view=False)

    # -- suppressed sheets and drawing states --------------------------------

    def suppress_sheets(self, ids, suppressed: bool = True) -> bool:
        """Suppress these sheets in the active state, or bring them back:
        one step to undo."""
        doc = self.document
        if doc is None:
            return False
        ids = [i for i in ids if doc.sheet(i) is not None
               and doc.sheet(i).suppressed != suppressed]
        if not ids:
            return False
        if suppressed and not any(s.id not in ids
                                  for s in doc.live_sheets()):
            QtWidgets.QMessageBox.information(
                self.host, i18n.tr("Suppress"),
                i18n.tr("One sheet has to stay: a drawing with every sheet "
                        "suppressed has nothing to show."))
            return False
        doc.push_undo()
        doc.suppress_sheets(ids, suppressed)
        self.rebuild(keep_view=False)
        self._say_sheets()
        return True

    def suppress_selected(self) -> None:
        """The ribbon's Suppress Sheet: the sheets picked in the tree, or
        the one in front."""
        doc = self.document
        if doc is None:
            return
        ids = self.browser.selected_sheets() or [doc.active().id]
        held = [doc.sheet(i) for i in ids]
        self.suppress_sheets(ids, not all(s.suppressed for s in held if s))

    def suppress_kind(self, kind: str) -> bool:
        """Every sheet of an assembly, or of a part, suppressed at once."""
        doc = self.document
        if doc is None:
            return False
        ids = [s.id for s in doc.live_sheets() if sheet_kind(s) == kind]
        if not ids:
            self.host.status_message.setText(i18n.tr(
                "No sheets like that are left to suppress."))
            return False
        return self.suppress_sheets(ids)

    def suppress_others(self, ids) -> bool:
        doc = self.document
        if doc is None or not ids:
            return False
        doc.push_undo()
        doc.suppress_sheets(ids, False)
        doc.suppress_sheets([s.id for s in doc.sheets if s.id not in ids])
        self.rebuild(keep_view=False)
        self._say_sheets()
        return True

    def _say_sheets(self) -> None:
        doc = self.document
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            i18n.tr("{state}: {live} of {all} sheets").format(
                state=doc.states.active, live=len(doc.live_sheets()),
                all=len(doc.sheets)))

    def state_action(self, action: str, name: str = "",
                     new: str = "") -> bool:
        """A drawing state made, copied, put on, renamed or deleted, each
        one step to undo."""
        doc = self.document
        if doc is None or (action == "activate"
                           and name == doc.states.active):
            return False
        before = doc.snapshot()
        try:
            if action == "activate":
                doc.states.activate(doc, name)
            elif action == "new":
                name = doc.states.add(doc, new)
            elif action == "copy":
                name = doc.states.add(
                    doc, doc.states.unique("%s copy" % name), name)
            elif action == "rename":
                doc.states.rename(name, new)
            elif action == "delete":
                doc.states.remove(doc, name)
            else:
                return False
        except ValueError as exc:
            QtWidgets.QMessageBox.information(
                self.host, i18n.tr("Drawing States"), str(exc))
            self.browser.refresh()
            return False
        doc.push_undo(before)
        doc.modified = True
        self.rebuild(keep_view=False)
        self._say_sheets()
        if action in ("new", "copy"):
            # ready to be given a name, as a new model state is
            self.browser.rename_state_inline(name)
        return True

    def fill_states_menu(self, menu: QtWidgets.QMenu, name: str = "") -> None:
        """What a drawing state, or the folder they are in, offers."""
        doc = self.document
        states = doc.states
        if name:
            act = menu.addAction("Activate")
            act.setEnabled(name != states.active)
            act.triggered.connect(lambda: self.state_action("activate", name))
            menu.addAction("Copy").triggered.connect(
                lambda: self.state_action("copy", name))
            self.browser.add_rename_action(
                menu, lambda: self.browser.rename_state_inline(name),
                enabled=name != PRIMARY)
            menu.addSeparator()
            delete = menu.addAction(icons.icon("delete", 16), "Delete")
            delete.setEnabled(name != PRIMARY)
            delete.triggered.connect(
                lambda: self.state_action("delete", name))
            return
        menu.addAction("New Drawing State").triggered.connect(
            lambda: self.state_action("new"))
        menu.addSeparator()
        for label, kind in (("Suppress Assembly Sheets", ASSEMBLIES),
                            ("Suppress Part Sheets", PARTS)):
            act = menu.addAction(label)
            act.setEnabled(any(sheet_kind(s) == kind
                               for s in doc.live_sheets()))
            act.triggered.connect(
                lambda _on=False, k=kind: self.suppress_kind(k))
        every = menu.addAction("Unsuppress All Sheets")
        every.setEnabled(len(doc.live_sheets()) < len(doc.sheets))
        every.triggered.connect(lambda: self.suppress_sheets(
            [s.id for s in doc.sheets], False))

    def duplicate_sheet(self, sheet_id: Optional[int] = None) -> None:
        doc = self.document
        if doc is None:
            return
        doc.push_undo()
        copied = doc.duplicate_sheet(sheet_id or doc.active_sheet)
        if copied is not None:
            doc.active_sheet = copied.id
            self.rebuild(force=False, keep_view=False)

    def rename_sheet(self, sheet_id: Optional[int] = None) -> None:
        doc = self.document
        sheet = doc.sheet(sheet_id or doc.active_sheet) if doc else None
        if sheet is None:
            return
        self.browser.rename_sheet_inline(sheet.id)

    def _commit_sheet_rename(self, sheet_id: int, new_name: str) -> None:
        doc = self.document
        sheet = doc.sheet(sheet_id) if doc else None
        if sheet is None or not new_name.strip():
            return
        doc.push_undo()
        sheet.name = new_name.strip()
        doc.modified = True
        self.rebuild()

    def sheet_setup(self) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        dialog = SheetDialog(self.host, doc, sheet)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            doc.push_undo()
            dialog.apply()
            self.rebuild(keep_view=False)

    # ----------------------------------------------------------------- views

    def place_base_view(self, model: str = "") -> None:
        """Inventor's Base View: set the view up on the sheet, then OK.

        The Drawing View box offers the parts and assemblies open in tabs,
        the last one worked on first, or any file from a folder, with its
        style, scale and name.  The view is on the sheet straight away,
        drawn, with a view cube beside it to point it by.  It can be
        dragged anywhere, and a click beside it, above or below it, or off
        a corner adds a projection, which can be dragged too.  Nothing is
        made until OK; Cancel or Esc leaves the sheet as it was.

        ``model`` is the file a drawing was just made from: its view comes
        on the cursor, and a click puts it down.
        """
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        if not doc.base_dir:
            QtWidgets.QMessageBox.information(
                self.host, "Save first",
                "Save the drawing before placing a view, so its reference to "
                "the model can be stored relative to it.")
            if not self.host.save_document():
                return
        dialog = BaseViewDialog(self.host, self, doc, sheet)
        if model:
            dialog.choose_file(model)
        session = BaseViewSession(self, sheet, dialog)
        session.carried = bool(model)
        self._start_placer(session)
        dialog.move(self.canvas.mapToGlobal(QtCore.QPoint(16, 16)))
        dialog.show()
        self.host.status_message.setStyleSheet("")
        if model:
            self.host.status_message.setText(
                "Click where the view goes. Then point it with the cube, "
                "click round it for projections, and OK.")
            return
        self.host.status_message.setText(
            "Point the view with the cube and drag it where it goes. Click "
            "round it for projections, then OK.")

    def edit_view(self, view_id: int) -> None:
        """A view double-clicked: its box again, to change it.

        A base view gets the Drawing View box and the cube, as when it was
        placed, with its projections there to drag; any other view gets
        its own smaller box, its scale the base view's unless it is given
        one of its own.
        """
        doc, sheet, view = self._selected_view(view_id)
        if view is None:
            return
        if view.kind == PROJECTED and self._turns_alone(sheet, view):
            self.end_placement()
            dialog = ViewDialog(self.host, doc, sheet, view, turns=True)
            self._start_placer(TurnViewSession(self, sheet, dialog, view))
            dialog.move(self.canvas.mapToGlobal(QtCore.QPoint(16, 16)))
            dialog.show()
            self.host.status_message.setStyleSheet("")
            self.host.status_message.setText(
                "Turn %s with the cube beside it, then OK." % view.label)
            return
        if view.kind != BASE:
            self.view_properties(view.id)
            return
        self.end_placement()
        dialog = BaseViewDialog(self.host, self, doc, sheet, editing=view)
        self._start_placer(BaseViewSession(self, sheet, dialog,
                                           editing=view))
        dialog.move(self.canvas.mapToGlobal(QtCore.QPoint(16, 16)))
        dialog.show()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Change %s with the box and the cube, drag it or its "
            "projections, then OK." % view.name)

    @staticmethod
    def _turns_alone(sheet: Sheet, view: View) -> bool:
        """Whether a projected view can look any way it likes: one off a
        corner, an isometric.  One level or in line with its parent is the
        parent turned over, as Inventor keeps it."""
        parent = sheet.view(view.parent)
        return bool(view.direction) or (
            parent is not None and abs(view.x - parent.x) > 1e-6
            and abs(view.y - parent.y) > 1e-6)

    def turn_view(self, dialog, view: View, look) -> None:
        """OK on an isometric being turned: ``look``, which way and its up,
        or None to turn with its base view."""
        doc, sheet = self.document, dialog.sheet
        doc.push_undo()
        dialog.apply()
        view.direction = [float(c) for c in look[0]] if look else []
        view.up = [float(c) for c in look[1]] if look else []
        for again in [view] + _descendants(sheet, view.id):
            again.projection = None
        doc.modified = True
        self.rebuild()

    def apply_view_edit(self, view: View, settings: Dict[str, Any],
                        direction, up, x: float, y: float,
                        children: Sequence[Sequence[float]],
                        child_ids: Sequence[int]) -> None:
        """OK on a base view being edited: change it, and its projections."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        doc.push_undo()
        path = settings.get("path") or ""
        model = doc.view_model(sheet, view)
        current = (model.ref.resolve(doc.base_dir)
                   if model is not None and model.ref.path else None)
        if path and (current is None or os.path.normcase(
                os.path.abspath(path)) != os.path.normcase(
                os.path.abspath(current))):
            view.ref = fileformat.ComponentRef(
                path=fileformat.relative_path(path, doc.base_dir),
                name=os.path.basename(path),
                label=os.path.splitext(os.path.basename(path))[0])
        view.display = settings.get("display") or WITH_HIDDEN
        view.scale = float(settings.get("scale") or view.scale)
        view.name = settings.get("name") or view.name
        view.label_visible = bool(settings.get("label_visible", False))
        view.flat = bool(settings.get("flat", False))
        view.tangents = bool(settings.get("tangents", True))
        if view.kind == BASE:
            view.exploded = str(settings.get("exploded", "") or "")
            view.step = int(settings.get("step", 0) or 0)
            view.arrows = bool(settings.get("arrows", True))
        view.projection = None
        view.direction = [float(c) for c in direction]
        view.up = [float(c) for c in up]
        view.orientation = viewgen.named_orientation(
            direction, self.setup_of(path or current or "")) or "front"

        shift = (x - view.x, y - view.y)
        view.x, view.y = x, y
        kept = {i for i in child_ids if i}
        for child in list(sheet.children_of(view.id)):
            if child.kind == PROJECTED and child.id not in kept:
                # dropped in the box, with whatever came from it
                doc.remove_view(sheet, child.id, children=True)
        moved_with_own = set()
        made = set()
        for (cx, cy), cid in zip(children, child_ids):
            if cid:
                child = sheet.view(cid)
                if child is None:
                    continue
                step = (cx - child.x, cy - child.y)
                child.x, child.y = cx, cy
                for below in _descendants(sheet, child.id):
                    below.x += step[0]
                    below.y += step[1]
                    moved_with_own.add(below.id)
                moved_with_own.add(child.id)
            else:
                diagonal = abs(cx - x) > 1e-6 and abs(cy - y) > 1e-6
                made.add(doc.add_view(sheet, View(
                    kind=PROJECTED, parent=view.id, x=float(cx),
                    y=float(cy), display="visible" if diagonal else "",
                    label_visible=False)).id)
        # sections and details of it, and anything else not in the box,
        # go where it went
        for below in _descendants(sheet, view.id):
            if below.id not in moved_with_own and below.id not in made:
                below.x += shift[0]
                below.y += shift[1]
        # everything that comes from it is drawn again, and nothing else
        for again in [view] + _descendants(sheet, view.id):
            again.projection = None
        doc.modified = True
        self.rebuild()

    def add_projected(self) -> None:
        """Projections of the selected view, placed with the cursor."""
        doc, sheet, view = self._selected_view()
        if view is None:
            self._complain("Select a view first, then add a projection of it.")
            return
        self.end_placement()
        self._start_placer(ViewPlacer(self, sheet, parent=view.id))
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Click beside, above or below %s for a projection, off a corner "
            "for an isometric. Right-click or Esc when done." % view.label)

    # -- placing views with the cursor ---------------------------------------

    def _start_placer(self, placer) -> None:
        self._placer = placer
        self.canvas.set_placer(placer)
        self.canvas.setFocus()

    def _placing_finished(self) -> None:
        placer = self._placer
        if isinstance(placer, BaseViewSession):
            # Esc in the middle of setting a base view up is Cancel
            placer.cancel()
            self.host.status_message.setStyleSheet("")
            self.host.status_message.setText(
                "View left as it was." if placer.editing is not None
                else "Base view cancelled.")
            return
        placed = len(placer.placed) if placer else 0
        self.end_placement()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Placed %d view(s)." % placed if placed else "No view placed.")

    def exploded_views(self, path: str) -> List[Tuple[str, List[int]]]:
        """An assembly's exploded views, (name, steps), from the one open
        in a tab if it is, else from its file; [] for anything else."""
        from ..core import explode
        session = getattr(self.host, "session", None)
        entry = session.by_path(path) if session is not None and path \
            else None
        document = getattr(entry, "document", None) if entry else None
        if document is not None and hasattr(document, "exploded"):
            return [(v.name, v.steps()) for v in document.exploded]
        try:
            if fileformat.peek(path).type != fileformat.ASSEMBLY:
                return []
            data = fileformat.read(path).geometry or {}
        except Exception:
            return []
        out = []
        for raw in data.get("exploded") or []:
            view = explode.ExplodedView.from_dict(raw)
            out.append((view.name, view.steps()))
        return out

    def is_sheet_metal(self, path: str) -> bool:
        """Whether a file is a sheet metal part, which can be drawn flat."""
        session = getattr(self.host, "session", None)
        entry = session.by_path(path) if session is not None else None
        document = getattr(entry, "document", None) if entry else None
        if document is None:
            try:
                if fileformat.peek(path).type != fileformat.PART:
                    return False
                from ..core.document import Document
                document = Document.load(path)
            except Exception:
                return False
        return getattr(document, "sheet_metal", None) is not None

    def _open_part_shape(self, path: str):
        """The body of a part open in a tab, as it is now; None when the
        file is not open, and the saved file is read instead."""
        session = getattr(self.host, "session", None)
        entry = session.by_path(path) if session is not None else None
        if entry is None or not getattr(entry, "is_part", False):
            return None
        shape = getattr(entry.document, "shape", None)
        return shape if shape is not None and not shape.IsNull() else None

    def end_placement(self) -> None:
        """Stop placing views, keeping whatever has been made."""
        placer = getattr(self, "_placer", None)
        self._placer = None
        if placer is not None:
            placer.close()
        if self.canvas.placer is not None:
            self.canvas.set_placer(None)

    def open_models(self) -> List[Any]:
        """The parts and assemblies open in tabs, the last one used first.

        Only saved ones: a view refers to its model by file.
        """
        from ..core import fileformat as ff

        entries = [e for e in self.host.session
                   if e.doc_type in (ff.PART, ff.ASSEMBLY) and e.path]
        last = getattr(self.host, "last_model_entry", None)
        if last in entries:
            entries.remove(last)
            entries.insert(0, last)
        return entries

    def model_box(self, path: str):
        """A model's bounding box, worked out once per file."""
        boxes = self._boxes
        stamp = paramlink.stamp(path) if os.path.exists(path) else 0.0
        held = boxes.get(path)
        if held is not None and held[0] == stamp:
            return held[1]
        box = None
        try:
            shape, _model = viewgen.load_model(path, self.generator.library)
            if shape is not None:
                box = tuple(kernel.bounding_box(shape))
        except Exception:
            box = None
        boxes[path] = (stamp, box)
        return box

    def setup_of(self, path: str):
        """The Front and Top a model file was given, or the stock ones."""
        if not path:
            return viewsetup.ViewSetup()
        doc = self.document
        if doc is not None and not os.path.isabs(path):
            path = os.path.join(doc.base_dir, path)
        return viewsetup.of_file(path)

    def setup_for(self, sheet: Sheet, view: View):
        """The Front and Top of the model a view on the sheet is of."""
        doc = self.document
        model = doc.view_model(sheet, view) if doc is not None else None
        if model is None or not model.ref.path:
            return viewsetup.ViewSetup()
        return self.setup_of(model.ref.resolve(doc.base_dir) or "")

    def fit_scale(self, path: str, sheet: Sheet) -> float:
        """The standard scale a front view of this model and two
        projections of it fit the sheet at, the way Inventor picks one."""
        box = self.model_box(path)
        if box is None:
            return 1.0
        direction, up = hlr.ORIENTATIONS["front"]
        across, upward = viewgen.outline(box, direction, up)
        depth = viewgen.outline(box, up, direction)[1]
        doc = self.document
        border = doc.borders.get(sheet.border) if doc else None
        frame = (border.frame(*sheet.extent()) if border
                 else (10.0, 10.0) + sheet.extent())
        block = doc.title_blocks.get(sheet.title_block) if doc else None
        reserve = (block.width, block.height) if block else (0.0, 0.0)
        return dwg.three_view_layout(frame, (across, depth, upward),
                                     reserve=reserve)["scale"]

    def create_views(self, settings: Dict[str, Any], direction, up,
                     x: float, y: float,
                     children: Sequence[Sequence[float]] = ()
                     ) -> Optional[View]:
        """The base view as it was set up, and its projections, made."""
        doc = self.document
        sheet = doc.active() if doc else None
        path = settings.get("path") or ""
        if sheet is None or not path:
            return None
        doc.push_undo()
        base = View(kind=BASE,
                    orientation=viewgen.named_orientation(
                        direction, self.setup_of(path)) or "front",
                    direction=[float(c) for c in direction],
                    up=[float(c) for c in up],
                    scale=float(settings.get("scale") or 1.0), x=x, y=y,
                    display=settings.get("display") or WITH_HIDDEN,
                    name=settings.get("name", ""),
                    label_visible=bool(settings.get("label_visible", False)),
                    flat=bool(settings.get("flat", False)),
                    tangents=bool(settings.get("tangents", True)),
                    exploded=str(settings.get("exploded", "") or ""),
                    step=int(settings.get("step", 0) or 0),
                    arrows=bool(settings.get("arrows", True)))
        base.ref = fileformat.ComponentRef(
            path=fileformat.relative_path(path, doc.base_dir),
            name=os.path.basename(path),
            label=os.path.splitext(os.path.basename(path))[0])
        doc.add_view(sheet, base)
        for cx, cy in children:
            diagonal = abs(cx - x) > 1e-6 and abs(cy - y) > 1e-6
            doc.add_view(sheet, View(
                kind=PROJECTED, parent=base.id, x=float(cx), y=float(cy),
                # an isometric with its hidden lines is a tangle
                display="visible" if diagonal else "",
                # Inventor names a view without writing its name on it
                label_visible=False))
        self.rebuild(draft=True)
        if settings.get("centrelines", True) \
            and not fileformat.is_assembly(path):
            # on a part, centre marks and lines go on as the views do;
            # an assembly's are too many to want without asking
            self._centres_when_drawn(
                [v for v in sheet.views if v.id == base.id
                 or (v.parent == base.id and v.display != "visible")])
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s placed%s." % (base.name, " with %d projection(s)"
                              % len(children) if children else ""))
        return base

    def create_projected(self, parent_id: int, x: float,
                         y: float) -> Optional[View]:
        """A projection of a view, here: its direction is where it sits."""
        doc = self.document
        sheet = doc.active() if doc else None
        parent = sheet.view(parent_id) if sheet else None
        if parent is None:
            return None
        doc.push_undo()
        diagonal = abs(x - parent.x) > 1e-6 and abs(y - parent.y) > 1e-6
        child = View(kind=PROJECTED, parent=parent.id, x=x, y=y,
                     # an isometric with its hidden lines is a tangle
                     display="visible" if diagonal else "",
                     label_visible=False)
        doc.add_view(sheet, child)
        self.rebuild(draft=True)
        return child

    def add_break(self) -> None:
        """Inventor's Break: a band of a long view left out."""
        self._start_tool("BreakTool")

    def _break(self, sheet, view, axis: int, lo: float, hi: float,
               gap: float = dwg.BREAK_GAP, signs: int = 1) -> bool:
        """Take a band out of a view, leaving a gap.  Too narrow a band,
        or one over another, is refused rather than drawn wrong."""
        if hi - lo <= gap:
            self._complain("That is narrower than the gap a break leaves: "
                           "drag across more of the view.")
            return False
        for b in view.breaks:
            if int(b[0]) == axis and lo < b[2] and hi > b[1]:
                self._complain("That overlaps a break already there.")
                return False
        doc = self.document
        doc.push_undo()
        band = [float(axis), float(lo), float(hi)]
        if signs > 1 or abs(gap - dwg.BREAK_GAP) > 1e-9:
            band += [float(gap), float(signs)]
        view.breaks.append(band)
        doc.modified = True
        self.canvas.update()
        self.host.update_title()
        self.host.status_message.setText(
            "%s broken: %.0f mm left out. Dimensions across it read true."
            % (view.label, (hi - lo) / (doc.view_scale(sheet, view) or 1)))
        return True

    def add_break_out(self) -> None:
        """Inventor's Break Out: an outline on a view, opened to a depth."""
        self._start_tool("BreakOutTool")

    def break_out(self, sheet, view, loop, depth=None) -> bool:
        """Open a view inside an outline, to a depth behind the front of
        the part, asked for when not given."""
        if depth is None:
            depth, ok = QtWidgets.QInputDialog.getDouble(
                self.host, "Break Out",
                "How deep behind the front of the part, mm:", 10.0, 0.1,
                1e6, 2)
            if not ok:
                return False
        doc = self.document
        doc.push_undo()
        view.breakout = [list(p) for p in loop]
        view.breakout_depth = float(depth)
        view.projection = None
        doc.modified = True
        self.rebuild(force=True)
        if view.error:
            self._complain("The break out could not be made: %s"
                           % view.error)
        return True

    def remove_breaks(self) -> None:
        """The selected view whole again."""
        doc, sheet, view = self._selected_view()
        if view is None or not (view.breaks or view.breakout or view.crop):
            self._complain("Select a broken or cropped view first.")
            return
        doc.push_undo()
        opened = bool(view.breakout or view.crop)
        view.breaks = []
        view.breakout = []
        view.crop = []
        doc.modified = True
        if opened:
            view.projection = None
            self.rebuild(force=True)
        self.canvas.update()
        self.host.update_title()

    def add_auxiliary(self) -> None:
        """Inventor's Auxiliary: an edge of a view, then where it goes."""
        self._start_tool("AuxiliaryTool")

    def create_auxiliary(self, parent_id: int, x: float, y: float,
                         angle: float, **given) -> Optional[View]:
        """A view looking square onto the face an edge of its parent is
        the side of; ``angle`` is that edge's direction on the parent, in
        degrees, turned round when the view is on the other side of it.
        ``given`` is what its window set: name, scale, display, labels."""
        doc = self.document
        sheet = doc.active() if doc else None
        parent = sheet.view(parent_id) if sheet else None
        if parent is None:
            return None
        doc.push_undo()
        child = View(kind=AUXILIARY, parent=parent.id, x=x, y=y,
                     radius=float(angle),
                     **dict({"label_visible": False}, **given))
        doc.add_view(sheet, child)
        self.rebuild(draft=True)
        return child

    def add_section(self) -> None:
        """Inventor's Section: a view, a line drawn on it, then where."""
        self._start_tool("SectionTool")

    def create_section(self, parent_id: int, a, b, x: float,
                       y: float, **given) -> Optional[View]:
        """A section of a view cut on the line from a to b, in the view's
        own millimetres, only as wide as the line, centred at (x, y)."""
        doc = self.document
        sheet = doc.active() if doc else None
        view = sheet.view(parent_id) if sheet else None
        if view is None:
            return None
        doc.push_undo()
        letter = given.pop("letter", "") or doc.next_letter()
        section = View(kind=SECTION, parent=view.id, letter=letter,
                       cut=[float(a[0]), float(a[1]), float(b[0]),
                            float(b[1])],
                       bounded=True, x=float(x), y=float(y), **given)
        doc.add_view(sheet, section)
        self.rebuild()
        if section.error:
            self._complain("That cut did not work: %s" % section.error)
        else:
            self.host.status_message.setText(
                "Section %s-%s added." % (letter, letter))
        return section

    def edit_section_line(self, section_id: Optional[int] = None) -> None:
        """Draw a section's cut line again on its view, the section
        staying where it is (suggestion #457: the line could not be
        changed once placed)."""
        doc, sheet, view = self._selected_view(section_id)
        if view is None or view.kind != SECTION:
            return
        from . import drawing_tools
        self.end_placement()
        tool = drawing_tools.SectionTool(self, sheet, editing=view)
        if tool.view is None:
            return
        self._start_placer(tool)

    def recut_section(self, section_id: int, a, b) -> bool:
        """A section's cut line moved to a to b, in its view's
        millimetres, looking the way it looked before."""
        doc = self.document
        sheet = doc.active() if doc else None
        section = sheet.view(section_id) if sheet else None
        if section is None or section.kind != SECTION:
            return False
        old = section.cut or [0.0, 0.0, 1.0, 0.0]
        old_n = (-(old[3] - old[1]), old[2] - old[0])
        new_n = (-(b[1] - a[1]), b[0] - a[0])
        if old_n[0] * new_n[0] + old_n[1] * new_n[1] < 0:
            a, b = b, a        # the same side looked at as before
        doc.push_undo()
        section.cut = [float(a[0]), float(a[1]), float(b[0]), float(b[1])]
        section.projection = None
        doc.modified = True
        self.rebuild(force=True)
        if section.error:
            self._complain("That cut did not work: %s" % section.error)
            return False
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Section %s-%s cut again." % (section.letter, section.letter))
        return True

    def add_crop(self) -> None:
        """Inventor's Crop: a rectangle on a view, and only what is in it."""
        self._start_tool("CropTool")

    def crop_view(self, sheet, view, rect) -> bool:
        doc = self.document
        doc.push_undo()
        view.crop = [float(v) for v in rect[:4]]
        view.projection = None
        doc.modified = True
        self.rebuild(force=True)
        if view.error:
            self._complain("The crop did not work: %s" % view.error)
        return True

    def positions(self, path: str) -> List[str]:
        """An assembly's positional representations besides the one it is
        saved in; [] for anything else."""
        from ..core import asmtools
        session = getattr(self.host, "session", None)
        entry = session.by_path(path) if session is not None and path \
            else None
        document = getattr(entry, "document", None) if entry else None
        try:
            if document is not None and hasattr(document, "representations"):
                names, now = (list(document.representations),
                              document.representation)
            elif fileformat.peek(path).type != fileformat.ASSEMBLY:
                return []
            else:
                data = fileformat.read(path).geometry or {}
                names, now = (list(data.get("representations") or {}),
                              data.get("representation") or "")
        except Exception:
            return []
        return [n for n in names if n != (now or asmtools.MASTER)]

    def add_overlay(self) -> None:
        """Overlay: the selected view, or the one clicked, drawn in more
        than one of its assembly's positions."""
        doc = self.document
        sheet = doc.active() if doc else None
        chosen = self.canvas.selected_views
        if sheet is not None and chosen and sheet.view(chosen[-1]):
            self.edit_overlays(chosen[-1])
        else:
            self._start_tool("OverlayTool")

    def edit_overlays(self, view_id: int) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        view = sheet.view(view_id) if sheet else None
        origin = doc.view_model(sheet, view) if view is not None else None
        path = origin.ref.resolve(doc.base_dir) \
            if origin is not None and origin.ref.path else None
        if not path or not fileformat.is_assembly(path):
            self._complain("An overlay shows an assembly in its other "
                           "positions; this view is of a part.")
            return
        names = self.positions(path)
        # one no longer there stays listed, to be taken off
        names += [n for n in origin.overlays if n not in names]
        dialog = OverlayDialog(self.host, names, origin.overlays)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        self.set_overlays(origin, dialog.chosen())

    def set_overlays(self, origin: View, names: Sequence[str]) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None or list(names) == list(origin.overlays):
            return
        doc.push_undo()
        origin.overlays = list(names)
        for again in [origin] + _descendants(sheet, origin.id):
            again.projection = None
        doc.modified = True
        self.rebuild()
        if origin.error:
            self._complain(origin.error)

    def add_detail(self) -> None:
        """Inventor's Detail: the middle and the reach are clicked on the
        view, then where the detail goes (#367: it used to be put in the
        middle of the view, with no say in it)."""
        self._start_tool("DetailTool")

    def create_detail(self, sheet, view, centre, radius: float,
                      x: float, y: float, enlarge: float = 2.0, **given):
        """A detail of ``view``: a circle about ``centre`` in the view's
        own millimetres, drawn ``enlarge`` times bigger at x, y."""
        doc = self.document
        doc.push_undo()
        detail = View(kind=DETAIL, parent=view.id,
                      letter=given.pop("letter", "") or doc.next_letter(),
                      centre=[float(centre[0]), float(centre[1])],
                      radius=max(1.0, float(radius)),
                      scale=given.pop("scale", 0.0)
                      or doc.view_scale(sheet, view) * enlarge,
                      x=float(x), y=float(y), **given)
        doc.add_view(sheet, detail)
        self.rebuild()
        if detail.error:
            self._complain("That detail did not work: %s" % detail.error)
        else:
            self.canvas.select([detail.id])
            self.host.status_message.setText(
                "Detail %s added." % detail.letter)
        return detail

    def delete_view(self, view_id: Optional[int] = None) -> None:
        doc, sheet, view = self._selected_view(view_id)
        if view is None:
            return
        children = sheet.children_of(view.id)
        take_children = True
        if children:
            answer = QtWidgets.QMessageBox.question(
                self.host, "Delete view",
                "%s has %d view(s) derived from it.\n\nDelete those as well?"
                % (view.label, len(children)),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                | QtWidgets.QMessageBox.Cancel)
            if answer == QtWidgets.QMessageBox.Cancel:
                return
            take_children = answer == QtWidgets.QMessageBox.Yes
        doc.push_undo()
        gone = doc.remove_view(sheet, view.id, children=take_children)
        self.rebuild()
        self.host.status_message.setText("Removed %d view(s)." % len(gone))

    def view_properties(self, view_id: Optional[int] = None) -> None:
        doc, sheet, view = self._selected_view(view_id)
        if view is None:
            return
        dialog = ViewDialog(self.host, doc, sheet, view)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            doc.push_undo()
            dialog.apply()
            # drawn again: the view and what comes from it, nothing else
            for again in [view] + _descendants(sheet, view.id):
                again.projection = None
            self.rebuild()

    def open_model(self, view_id: int) -> None:
        """Open the part or assembly a view is drawn from."""
        doc, sheet, view = self._selected_view(view_id)
        if view is None:
            return
        origin = doc.view_model(sheet, view)
        if origin is None or not origin.ref.path:
            return
        path = origin.ref.resolve(doc.base_dir)
        if path is None:
            self._complain("%s cannot be found." % origin.ref.name)
            return
        self.host.open_path(path)

    # ----------------------------------------------------------- dimensions

    def start_dimension(self) -> None:
        """The Dimension tool: pick on a view what to measure, then place."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        tool = DimensionTool(self, sheet)
        self._start_placer(tool)
        tool._say()

    def place_dimension(self, sheet: Sheet,
                        note: Annotation) -> Optional[Annotation]:
        """Put a dimension made with the tool on the sheet, tied to the
        model wherever its points are on it."""
        doc = self.document
        view = sheet.view(note.view)
        if doc is None or view is None:
            return None
        doc.push_undo()
        self._anchor_exact(doc, sheet, view, note)
        note.value = note.measure()
        doc.add_annotation(sheet, note)
        doc.modified = True
        self.canvas.update()
        self.browser.refresh()
        self.host.update_title()
        return note

    def _anchor_exact(self, doc, sheet, view, note: Annotation,
                      only: Optional[int] = None) -> None:
        """Tie a dimension's points to the model where they are exactly
        on it: a corner to its vertex, a diameter's centre to its circle.

        Unlike _anchor, nothing is moved to find something: a point picked
        on the view is already where it is meant to be, and one that is
        not on the model, the foot of a perpendicular, stays on the paper.
        """
        shape = self.generator.model_of(doc, sheet, view)
        if shape is None or view.projection is None:
            return
        try:
            direction, up = self.generator.orientation(doc, sheet, view)
        except Exception:
            return
        scale = doc.view_scale(sheet, view)
        middle = view.projection.centre
        anchors = list(note.anchors)[:len(note.points)]
        anchors += [None] * (len(note.points) - len(anchors))
        for index, point in enumerate(note.points):
            if only is not None and index != only:
                continue
            if note.kind in (RADIUS, DIAMETER):
                radius = (math.dist(note.points[0], note.points[1])
                          if len(note.points) >= 2 else 0.0)
                anchors[index] = (viewgen.snap_circle(
                    shape, direction, up, point, radius, middle, scale)
                    if index == 0 else None)
                continue
            _moved, ref = viewgen.snap(shape, direction, up, point, middle,
                                       scale, 0.05)
            if ref is None:
                # not a corner: perhaps the centre of a hole, tied to the
                # hole, whose middle is its centre
                found = viewgen.snap_centre(shape, direction, up, point,
                                            middle, scale)
                ref = found[1] if found is not None else None
            anchors[index] = ref
        note.anchors = anchors if any(a is not None for a in anchors) else []

    def tie_hole_note(self, view, note: Annotation, centre) -> None:
        """A hole's note tied to the hole it was put on."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None or view is None or view.projection is None:
            return
        try:
            direction, up = self.generator.orientation(doc, sheet, view)
            viewgen.tie_hole_note(
                note, self.generator.model_of(doc, sheet, view), direction,
                up, centre, view.projection.centre,
                doc.view_scale(sheet, view))
        except Exception:
            pass                    # it stays a note on the paper

    def _grip_snap(self, view_id: int, point):
        """The point on a view a dragged dimension leg lands on, if any."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return None
        tolerance = DimensionTool.PICK_PIXELS / max(
            self.canvas.layout().scale, 1e-9)
        item = drawpick.nearest(sheet, point, tolerance, only_view=view_id,
                                kinds=(drawpick.POINT,))
        return item.a if item is not None else None

    def _fence_moved(self, view_id: int, cx: float, cy: float,
                     radius: float, tall: float = 0.0) -> None:
        """A detail's circle was dragged on its parent: the detail drawn
        again from where it now is, one undo step back to where it was."""
        doc = self.document
        sheet = doc.active() if doc else None
        view = sheet.view(view_id) if sheet else None
        if view is None:
            return
        now = (list(view.centre), view.radius, view.tall)
        view.centre, view.radius, view.tall = [cx, cy], radius, tall
        doc.push_undo()
        view.centre, view.radius, view.tall = now
        view.projection = None
        doc.modified = True
        self.rebuild()
        self.canvas.update()

    def _drag_step(self) -> None:
        """The step for Ctrl+Z of what was just dragged: the drawing as it
        was when it was taken hold of."""
        self.document.push_undo(self.canvas.before_drag)
        self.canvas.before_drag = None

    def _grip_moved(self, note_id: int, index: int) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        note = next((a for a in sheet.annotations if a.id == note_id),
                    None) if sheet else None
        view = sheet.view(note.view) if note is not None else None
        if view is None:
            return
        self._drag_step()
        self._anchor_exact(doc, sheet, view, note, only=index)
        note.value = note.measure()
        doc.modified = True
        self.canvas.update()
        self.host.update_title()

    def add_dimension(self, kind: str = LINEAR) -> None:
        """Dimension the selected view's extent, as a starting point."""
        doc, sheet, view = self._selected_view()
        if view is None or view.projection is None:
            self._complain("Select a view that has been drawn.")
            return
        box = view.projection.box
        doc.push_undo()
        if kind in (RADIUS, DIAMETER):
            radius = min(box[2] - box[0], box[3] - box[1]) / 4.0
            note = Annotation(kind=kind, view=view.id,
                              points=[[0.0, 0.0], [radius, 0.0]],
                              offset=[radius, radius])
        else:
            note = Annotation(kind=kind, view=view.id,
                              points=[[box[0], box[1]], [box[2], box[1]]],
                              offset=[0.0, -14.0])
            self._anchor(doc, sheet, view, note)
        doc.add_annotation(sheet, note)
        self.rebuild()
        self.canvas.select([], [note.id])
        self.host.status_message.setText(
            "%s dimension added - drag it to place it."
            % dwg.ANNOTATION_LABELS.get(kind, "Linear"))

    def _anchor(self, doc, sheet, view, note) -> None:
        """Snap a dimension's ends to model vertices, and remember which.

        An anchored dimension is a statement about the part: change the part
        and it follows and keeps reading the truth.  One that finds nothing
        to snap to still works, it is just a note on the paper - so a miss
        is not an error, it only means less.
        """
        shape = self.generator.model_of(doc, sheet, view)
        if shape is None:
            return
        try:
            direction, up = self.generator.orientation(doc, sheet, view)
        except Exception:
            return
        scale = doc.view_scale(sheet, view)
        middle = view.projection.centre if view.projection else (0.0, 0.0)
        reach = max(4.0, min(view.projection.width, view.projection.height)
                    * 0.25) if view.projection else 6.0

        points, anchors = [], []
        for point in note.points:
            moved, ref = viewgen.snap(shape, direction, up, point, middle,
                                      scale, reach)
            points.append(moved)
            anchors.append(ref)
        if any(a is not None for a in anchors):
            note.points = points
            note.anchors = anchors

    # -- Annotate tools: each picks, places, and stays on for the next ------

    def _start_tool(self, cls) -> None:
        from . import drawing_tools
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        self._start_placer(getattr(drawing_tools, cls)(self, sheet))

    def retrieve_model_annotations(self) -> None:
        """Inventor's Retrieve: a view, then the part's own dimensions."""
        self._start_tool("RetrieveTool")

    def _view_part(self, sheet, view):
        """The part document a view is drawn from, read from its file, or
        None for an assembly or a file that cannot be found."""
        from ..core import fileformat
        from ..core.document import Document

        doc = self.document
        origin = doc.view_model(sheet, view)
        if origin is None or not origin.ref.path:
            return None
        path = origin.ref.resolve(doc.base_dir) if doc.base_dir else None
        if not path or not fileformat.is_part(path):
            return None
        live = getattr(self.host, "_live_document", None)
        held = live(path) if live is not None else None
        if held is not None and hasattr(held, "annotations"):
            return held
        try:
            return Document.load(path)
        except Exception:
            return None

    def retrieve_candidates(self, sheet, view):
        """[(model annotation, drawing annotation)] a view can show."""
        from ..core import retrieve

        doc = self.document
        part = self._view_part(sheet, view)
        shape = self.generator.model_of(doc, sheet, view)
        if part is None or shape is None or view.projection is None:
            return []
        try:
            direction, up = self.generator.orientation(doc, sheet, view)
        except Exception:
            return []
        scale = doc.view_scale(sheet, view)
        found = retrieve.candidates(part, shape, direction, up,
                                    view.projection.centre, scale)
        there = retrieve.already(sheet, view.id)
        return [(m, n) for m, n in found if m.id not in there]

    def retrieve_into(self, sheet, view, chosen=None) -> int:
        """Bring the chosen model annotations onto a view, tied to the
        model.  ``chosen`` is their ids; None brings every one."""
        found = self.retrieve_candidates(sheet, view)
        if chosen is not None:
            found = [(m, n) for m, n in found if m.id in set(chosen)]
        if not found:
            return 0
        doc = self.document
        doc.push_undo()
        for model_note, note in found:
            note.view = view.id
            note.retrieved = model_note.id
            note.read = note.text       # the part's words, not typed here
            if note.kind != "leader":
                self._anchor_exact(doc, sheet, view, note)
            note.value = note.measure()
            doc.add_annotation(sheet, note)
        doc.modified = True
        self.canvas.update()
        self.browser.refresh()
        self.host.update_title()
        return len(found)

    def add_symbol_tool(self, kind: str) -> None:
        """Surface Texture, Feature Control Frame or Datum Identifier."""
        from .drawing_tools import SymbolTool
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        self._start_placer(SymbolTool(self, sheet, kind))

    def symbol_values(self, kind: str, sheet):
        """What the symbol about to be placed says, asked for; None when
        the box is cancelled."""
        from .drawing_tools import SymbolDialog
        used = {n.text for s in self.document.sheets for n in s.annotations
                if n.kind == dwg.DATUM_ID}
        letter = next((c for c in "ABCDEFGHJKLMNPRSTUVWXYZ"
                       if c not in used), "A")
        dialog = SymbolDialog(
            self.host, kind, letter,
            style=self.document.styles.get("dimension"))
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return None
        return dialog.values()

    def add_symbol(self, sheet, view, kind: str, on, text: str = "",
                   shape: str = "", turn: float = 0.0, flip: bool = False,
                   scale: float = 1.0):
        """A symbol standing on a point of a view's edge."""
        doc = self.document
        # out from the view, never into it: off the side of the part the
        # edge is on, the way the symbol would be drawn by hand
        sx, sy = 0.0, 1.0
        if view.projection is not None:
            box = view.projection.box
            cx, cy = (box[0] + box[2]) / 2.0, (box[1] + box[3]) / 2.0
            dx = (on[0] - cx) / max(box[2] - box[0], 1e-6)
            dy = (on[1] - cy) / max(box[3] - box[1], 1e-6)
            if abs(dx) > abs(dy):
                sx, sy = (1.0 if dx >= 0 else -1.0), 0.0
            else:
                sx, sy = 0.0, (1.0 if dy >= 0 else -1.0)
        if kind == dwg.SURFACE:
            # upright on a top edge; anywhere else on a leader out, far
            # enough that the whole tick stands clear of the part
            tall = 2.0 * 1.6 * doc.styles.get("text", dwg.Style()).text_height
            if (sx, sy) == (0.0, 1.0):
                offset = [0.0, 0.0]
            elif sy < 0:
                offset = [6.0, -(6.0 + tall)]
            else:
                offset = [sx * (8.0 + tall * 0.6), 4.0]
        elif kind == dwg.DATUM_ID:
            offset = [sx * 6.0, sy * 6.0]
        elif kind == dwg.WELD:
            # the arrow comes in on a slant from the side, the reference
            # line level beside it
            offset = [(sx or 1.0) * 10.0, (sy or 1.0) * 10.0]
        else:
            offset = [sx * 10.0 + (8.0 if sy else 0.0),
                      sy * 10.0 + (8.0 if sx else 0.0)]
        note = Annotation(kind=kind, view=view.id, points=[list(on)],
                          offset=offset, text=text, shape=shape,
                          turn=float(turn), flip=bool(flip),
                          scale=float(scale or 1.0))
        doc.push_undo()
        self._anchor_exact(doc, sheet, view, note)
        doc.add_annotation(sheet, note)
        doc.modified = True
        self.canvas.update()
        self.browser.refresh()
        self.host.update_title()
        return note

    def own_symbols(self) -> None:
        """My Symbols: the ones kept, to stamp, and a sketch to keep."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        dialog = SymbolsDialog(self.host, [
            s for s in sheet.sketches if s.sketch], doc.symbols)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        name = dialog.chosen()
        symbol = dialog.all().get(name)
        if symbol is None:
            return
        from .drawing_tools import OwnSymbolTool
        self._start_placer(OwnSymbolTool(
            self, sheet, name, symbol, dialog.leader.isChecked(),
            dialog.grow.value() / 100.0))

    def stamp_symbol(self, sheet, name: str, symbol, point, led: bool = False,
                     grow: float = 1.0, turn: float = 0.0,
                     undo: bool = True):
        """A symbol put on the sheet at a point of it, kept with the view
        it is on, or with the nearest."""
        from .drawing_tools import led_offset, nearest_view
        doc = self.document
        if not sheet.views:
            self._complain("Place a view first: a symbol is kept with a "
                           "view.")
            return None
        view = nearest_view(sheet, point)
        if undo:
            doc.push_undo()
        # one of this name already on it, and looking otherwise: another name
        label, n = name, 2
        while doc.symbols.get(label, symbol) != symbol:
            label, n = "%s (%d)" % (name, n), n + 1
        doc.symbols[label] = symbol
        note = Annotation(
            kind=dwg.OWN, view=view.id, text=label,
            points=[[point[0] - view.x, point[1] - view.y]],
            offset=led_offset(symbol, grow) if led else [0.0, 0.0],
            shape=dwg.LED if led else "",
            scale=float(grow), turn=float(turn))
        doc.add_annotation(sheet, note)
        doc.modified = True
        self.canvas.update()
        self.browser.refresh()
        self.host.update_title()
        return note

    def start_dimension_set(self, kind: str) -> None:
        """Inventor's Baseline, Chain or Ordinate: the corners in turn,
        right-click Continue, then where the set goes."""
        from .drawing_tools import DimensionSetTool
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        self._start_placer(DimensionSetTool(self, sheet, kind))

    def add_note(self) -> None:
        """Inventor's Text: click where it goes, then Format Text."""
        self._start_tool("TextTool")

    def add_leader_text(self) -> None:
        """Inventor's Leader Text: what it points at, where the text goes."""
        self._start_tool("LeaderTextTool")

    def add_centre_mark(self) -> None:
        """Inventor's Center Mark: click a circle or an arc."""
        self._start_tool("CentreMarkTool")

    def add_centreline(self) -> None:
        """Inventor's Centerline: two points, a centre line between."""
        self._start_tool("CentrelineTool")

    def add_bisector(self) -> None:
        """Inventor's Centerline Bisector: two lines, the line between."""
        self._start_tool("BisectorTool")

    def start_hole_table(self) -> None:
        """Inventor's Hole Table, on the view a corner is picked on."""
        self._start_tool("HoleTableTool")

    def add_hole_table(self, sheet, view, datum):
        """A hole table for ``view``, measured from ``datum`` (in the
        view's own millimetres), put beside the view."""
        doc = self.document
        doc.push_undo()
        box = view.projection.box if view.projection else (-20, -20, 20, 20)
        table = dwg.PartsList(view=view.id, kind="holes",
                          columns=list(dwg.HOLE_COLUMNS),
                          datum=[float(datum[0]), float(datum[1])],
                          corner="top-left",
                          x=view.x + box[2] + 12.0, y=view.y + box[3])
        doc.add_parts_list(sheet, table)
        self.rebuild()
        if table.error:
            self._complain("The hole table is empty: %s" % table.error)
        else:
            self.canvas.select([], [table.id])
            self.host.status_message.setText(
                "Hole table added - %d hole(s)." % len(table.rows))
        return table

    def _view_model_path(self, doc, view) -> str:
        return view.ref.resolve(doc.base_dir) if doc.base_dir \
            else (view.ref.path or "")

    def add_bend_table(self, view_id: Optional[int] = None):
        """A sheet metal part's bend table beside its view: every bend
        numbered in the order a brake does them, which way, its angle,
        radius and length."""
        from ..core import manual, sheetmetal, sheetrules
        from ..core.document import Document
        doc, sheet, view = self._selected_view(view_id)
        if view is None or view.projection is None:
            self._complain("Pick a view of a sheet metal part first.")
            return None
        path = self._view_model_path(doc, view)
        try:
            part = Document.load(path)
            if getattr(part, "sheet_metal", None) is None:
                raise ValueError("%s is not sheet metal"
                                 % os.path.basename(path))
            if part.shape is None:
                part.rebuild()
            flat = sheetmetal.flat_pattern(part)
        except Exception as exc:                        # noqa: BLE001
            self._complain("No bend table: %s" % exc)
            return None
        k = sheetrules.rules_for(part.material).k_factor
        rows = sheetrules.bend_table(flat, k)
        if not rows:
            self._complain("%s has no bends." % os.path.basename(path))
            return None
        doc.push_undo()
        box = view.projection.box
        text = sheetrules.bend_table_text(rows)
        note = manual._note(doc, sheet, view, text,
                            view.x + box[2] + 12.0, view.y + box[3], 2.5)
        tb = manual._text_box(note, view)
        width, _h = dwg.sheet_extent(sheet.size, sheet.orientation,
                                     getattr(sheet, "custom", None))
        if tb is not None and tb[2] > width - manual.BORDER:
            # no room on the right: on the left of the view, or under it
            wide = tb[2] - tb[0]
            left = view.x + box[0] - 12.0 - wide
            if left > manual.BORDER:
                note.points[0] = [left - view.x, box[3]]
            else:
                note.points[0] = [box[0], box[1] - 10.0]
        manual.keep_on_sheet(sheet, note)
        doc.modified = True
        self.rebuild()
        self.host.status_message.setText(
            "Bend table added: %d bend(s), outermost first." % len(rows))
        return note

    def add_weld_symbols(self, view_id: Optional[int] = None) -> int:
        """A weld symbol at every bead of the assembly in a view, and at
        every joint of a frame not welded yet: sized from the thinner
        wall, all round where a tube is welded."""
        from ..core import welds as core_welds
        from ..core.assembly import AssemblyDocument
        doc, sheet, view = self._selected_view(view_id)
        if view is None or view.projection is None:
            self._complain("Pick a view of a frame or a welded assembly "
                           "first.")
            return 0
        path = self._view_model_path(doc, view)
        try:
            frame_doc = AssemblyDocument.load(path)
            frame_doc.rebuild()
            welds = core_welds.symbols(frame_doc)
            if not welds:
                raise ValueError("%s has no welds and is not a frame"
                                 % os.path.basename(path))
        except Exception as exc:                        # noqa: BLE001
            self._complain("No weld symbols: %s" % exc)
            return 0
        direction, up = self.generator.orientation(doc, sheet, view)
        camera = hlr.camera(direction, up)
        centre = view.projection.centre
        scale = doc.view_scale(sheet, view)
        seen: List[Tuple[float, float]] = []
        made = 0
        for place, text in welds:
            x, y = hlr.to_paper(place, camera, centre)
            on = (x * scale, y * scale)
            if any(math.hypot(on[0] - a, on[1] - b) < 1.0 for a, b in seen):
                continue                    # one behind another in this view
            seen.append(on)
            self.add_symbol(sheet, view, dwg.WELD, list(on), text)
            made += 1
        self.host.status_message.setText(
            "%d weld symbol(s) on %s." % (made, view.name))
        return made

    def add_hole_note(self) -> None:
        """Inventor's Hole and Thread: click a hole, then place its note."""
        self._start_tool("HoleNoteTool")

    AUTO = dwg.AUTO_CENTRES     # what Automated Centerlines put there, as its text

    def automated_centrelines(self, view_id: Optional[int] = None) -> None:
        """Inventor's Automated Centerlines, on the view right-clicked: a
        centre line down every hole and round feature seen from the side,
        so a hole through a bar shows where it goes and can be dimensioned
        to. Holes seen end on are left alone; Center Mark marks one.
        Run again, the lines follow the model."""
        doc, sheet, view = self._selected_view(view_id)
        if view is None or view.projection is None:
            self._complain("Right-click a view that has been drawn.")
            return
        doc.push_undo()
        marks, lines = self._place_centres(doc, sheet, view)
        self.canvas.update()
        self.host.status_message.setText(
            "%d centre mark(s) and %d centre line(s) on %s."
            % (marks, lines, view.name))

    def pick_centrelines(self) -> None:
        """The ribbon's Automated Centerlines: the views to do, ticked, the
        selected ones to begin with, and what on them is marked."""
        doc = self.document
        sheet = doc.active() if doc else None
        views = [v for v in sheet.views if v.projection is not None
                 and v.projection.ok] if sheet else []
        if not views:
            self._complain("The sheet has no view that has been drawn.")
            return
        dialog = CentrelinesDialog(self.host, views,
                                   self.canvas.selected_views)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        chosen, options = dialog.chosen(), dialog.options()
        if not chosen:
            self._complain("No view was ticked.")
            return
        doc.push_undo()
        marks = lines = 0
        for view in views:
            if view.id in chosen:
                m, n = self._place_centres(doc, sheet, view, **options)
                marks, lines = marks + m, lines + n
        doc.modified = True
        self.canvas.update()
        self.host.update_title()
        self.host.status_message.setText(
            "%d centre mark(s) and %d centre line(s) on %d view(s)."
            % (marks, lines, len(chosen)))

    def _place_centres(self, doc, sheet, view, holes=True, sides=True,
                       rings=False, smallest=0.0, largest=0.0, past=2.0
                       ) -> Tuple[int, int]:
        """A view's automated centre marks and lines, put there again:
        a mark on every hole and boss seen end on, a line down every one
        seen from the side.  No undo step of its own."""
        shape = self.generator.model_of(doc, sheet, view)
        try:
            direction, up = self.generator.orientation(doc, sheet, view)
        except Exception:
            return 0, 0
        sheet.annotations = [
            a for a in sheet.annotations
            if not (a.view == view.id and a.text == self.AUTO
                    and a.kind in (dwg.CENTRE_MARK, dwg.CENTRELINE))]
        view.centres = True
        marks, lines = viewgen.centre_features(
            shape, direction, up, view.projection.centre,
            doc.view_scale(sheet, view), past, smallest, largest)
        found = viewgen.bolt_circles(marks) if rings else []
        marks, lines = marks if holes else [], lines if sides else []
        for (x, y), r in found:
            doc.add_annotation(sheet, Annotation(
                kind=dwg.CENTRE_MARK, view=view.id, points=[[x, y]],
                value=float(r), shape=dwg.RING, text=self.AUTO))
        for (x, y), reach in marks:
            doc.add_annotation(sheet, Annotation(
                kind=dwg.CENTRE_MARK, view=view.id, points=[[x, y]],
                value=float(reach), text=self.AUTO))
        for start, end in lines:
            doc.add_annotation(sheet, Annotation(
                kind=dwg.CENTRELINE, view=view.id,
                points=[[start[0], start[1]], [end[0], end[1]]],
                text=self.AUTO))
        return len(marks), len(lines)

    def tie_centre(self, sheet: Sheet, note: Annotation,
                   radius: Optional[float] = None) -> None:
        """A centre mark tied to its circle, a centre line to the points
        it runs between: both follow the part, and the view turned."""
        doc = self.document
        view = sheet.view(note.view)
        if doc is None or view is None or view.projection is None:
            return
        try:
            if note.kind == dwg.CENTRE_MARK:
                direction, up = self.generator.orientation(doc, sheet, view)
                ref = viewgen.snap_circle(
                    self.generator.model_of(doc, sheet, view), direction, up,
                    note.points[0], radius, view.projection.centre,
                    doc.view_scale(sheet, view))
                note.anchors = [ref] if ref is not None else []
                return
            self._anchor_exact(doc, sheet, view, note)
        except Exception:
            note.anchors = []
        if len(note.anchors) != len(note.points) or None in note.anchors:
            note.anchors = []       # half tied, it would only be bent

    def _centres_turned(self) -> None:
        """The automated centre marks and lines of the views that look
        another way than they did, put on again for the side they show."""
        doc = self.document
        for sheet in doc.live_sheets() if doc else ():
            turned = [v for v in sheet.views
                      if getattr(v, "looks_new", False)]
            if not turned:
                continue
            for view in turned:
                view.looks_new = False
            # drawings from before a view said so itself
            auto = {a.view for a in sheet.annotations
                    if a.text == self.AUTO and a.kind in (
                        dwg.CENTRE_MARK, dwg.CENTRELINE)}
            self._centres_when_drawn(
                [v for v in turned if v.centres or v.id in auto], sheet)

    def _centres_when_drawn(self, views, sheet=None) -> None:
        """Centre marks and lines on new views of a part: now on a view
        drawn exactly, or once its real lines are in on a draft, since
        they are placed against where the lines are centred."""
        doc = self.document
        sheet = sheet or (doc.active() if doc else None)
        if sheet is None:
            return
        for view in views:
            if view.projection is None or not view.projection.ok:
                continue
            if getattr(view, "draft", False):
                view._want_centres = True
                continue
            view._want_centres = False
            try:
                ringed = any(a.view == view.id and a.text == self.AUTO
                             and a.shape == dwg.RING
                             for a in sheet.annotations)
                self._place_centres(doc, sheet, view, rings=ringed)
            except Exception:
                pass
        self.canvas.update()

    # -------------------------------------------------- balloons and lists

    def add_balloon(self) -> None:
        """One balloon on the selected view, for the part under the middle.

        A single balloon is placed rather than asked for, because picking a
        part on a drawing means picking one of its lines, and the line an
        assembly shows is shared by whichever component happens to be behind
        it.  Drag it where it belongs; Auto Balloon does the whole set.
        """
        doc, sheet, view = self._selected_view()
        if view is None or view.projection is None:
            self._complain("Select a view that has been drawn.")
            return
        targets = self.generator.balloon_targets(doc, sheet, view)
        if not targets:
            self._complain("%s is not drawn from an assembly, so there is "
                           "nothing to balloon." % view.label)
            return
        doc.push_undo()
        target = targets[0]
        seat = (target[1][0] + 14.0, target[1][1] + 14.0)
        point = viewgen.nearest_corner(target, seat)
        note = Annotation(kind=dwg.BALLOON, view=view.id,
                          points=[[point[0], point[1]]],
                          offset=[seat[0] - point[0], seat[1] - point[1]],
                          component=target[0])
        doc.add_annotation(sheet, note)
        self.rebuild()
        self.canvas.select([], [note.id])
        self.host.status_message.setText(
            "Balloon added - drag it to place it.")

    def _balloon_note(self, ident: int):
        sheet = self.document.active() if self.document else None
        return next((a for a in (sheet.annotations if sheet else ())
                     if a.id == ident and a.kind == dwg.BALLOON), None)

    def _fill_attach(self, menu, note) -> None:
        """The view's parts, to put another's balloon on this leader."""
        menu.clear()
        doc = self.document
        sheet = doc.active()
        view = sheet.view(note.view)
        have = [note.component] + list(note.attached)
        targets = self.generator.balloon_targets(doc, sheet, view) \
            if view is not None else []
        for path in sorted({t[0] for t in targets if t[0] not in have},
                           key=lambda p: doc.item_of(sheet, p)):
            item = doc.item_of(sheet, path)
            name = os.path.splitext(os.path.basename(path))[0]
            menu.addAction(
                ("%d   %s" % (item, name)) if item else name,
                lambda p=path: self.attach_balloon(note, p))
        if menu.isEmpty():
            menu.addAction("No other parts").setEnabled(False)

    def attach_balloon(self, note, component: Optional[str]) -> None:
        """Another part's balloon beside this one, on the same leader; its
        own, if it had one on the view, goes.  None takes them all off."""
        doc = self.document
        sheet = doc.active()
        doc.push_undo()
        note = self._balloon_note(note.id) or note
        if component is None:
            note.attached = []
        else:
            note.attached = note.attached + [component]
            for other in [a for a in sheet.annotations_for(note.view)
                          if a.kind == dwg.BALLOON and a.id != note.id
                          and a.component == component and not a.attached]:
                doc.remove_annotation(sheet, other.id)
        doc.modified = True
        self.canvas.update()
        self.browser.refresh()
        self.host.update_title()

    def arrange_balloons(self, view_id: Optional[int] = None) -> int:
        """Tidy a view's balloons into two straight columns, one each
        side of it, so no leader crosses another.

        Each balloon goes to the side its part is on, its leader to the
        corner of the part nearest that side, and each column is taken in
        the order its leaders arrive from top to bottom, spread evenly
        down the height of the view.  Ordered that way, leaders cannot
        cross: the trick that tidied the boom weldment drawing.
        Returns how many were moved.
        """
        doc, sheet, view = self._selected_view(view_id)
        if view is None or view.projection is None:
            self._complain("Select a view that has been drawn.")
            return 0
        notes = [a for a in sheet.annotations_for(view.id)
                 if a.kind == dwg.BALLOON and a.points]
        if not notes:
            self._complain("%s has no balloons to arrange." % view.label)
            return 0
        targets = {}
        try:
            for target in self.generator.balloon_targets(doc, sheet, view):
                targets[os.path.normcase(os.path.abspath(target[0]))] =                     target
        except Exception:
            targets = {}
        box = view.projection.box
        middle_x = (box[0] + box[2]) / 2.0
        gap = 14.0
        sides = {-1: [], 1: []}
        for note in notes:
            tip = note.points[0]
            target = targets.get(os.path.normcase(os.path.abspath(
                note.component))) if note.component else None
            side = -1 if (target[1][0] if target else tip[0]) < middle_x \
                else 1
            column = box[0] - gap if side < 0 else box[2] + gap
            if target is not None:
                tip = viewgen.nearest_corner(target, (column, target[1][1]))
                if (tip[0] < middle_x) != (side < 0):
                    # all of it that shows is on the other side
                    other = box[2] + gap if side < 0 else box[0] - gap
                    there = viewgen.nearest_corner(target,
                                                   (other, target[1][1]))
                    if (there[0] < middle_x) == (side > 0):
                        side, column, tip = -side, other, there
            sides[side].append((note, (float(tip[0]), float(tip[1])),
                                column))
        doc.push_undo()
        moved = 0
        for side, items in sides.items():
            if not items:
                continue
            top, bottom = box[3] - 4.0, box[1] + 4.0
            step = (top - bottom) / max(1, len(items) - 1) \
                if len(items) > 1 else 0.0
            # never closer than a bubble and a bit
            step = max(step, 10.0) if len(items) > 1 else 0.0
            first = (top + bottom) / 2.0 + step * (len(items) - 1) / 2.0 \
                if len(items) > 1 else (top + bottom) / 2.0
            column = items[0][2]
            seats = [(column, first - step * k) for k in range(len(items))]
            # The seats go to the leaders that make the shortest leaders
            # all told: a matching that short never has two crossing, for
            # swapping the ends of any crossing pair would make it shorter.
            order = balloons.shortest_matching(
                [[math.dist(item[1], seat) for seat in seats]
                 for item in items])
            for index, (note, tip, _column) in enumerate(items):
                seat = seats[order[index]]
                if note.points[0] != [tip[0], tip[1]] and note.anchors:
                    # the leader moves to another corner: it is no longer
                    # tied to the one it was snapped to
                    note.anchors = [None] * len(note.points)
                note.points[0] = [tip[0], tip[1]]
                note.offset = [seat[0] - tip[0], seat[1] - tip[1]]
                moved += 1
        doc.modified = True
        self.canvas.update()
        self.host.update_title()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText("%d balloon(s) arranged." % moved)
        return moved

    def auto_balloon(self) -> None:
        """A balloon on every component of the selected view's assembly:
        round the view, clear of everything else on the sheet, and small
        parts that sit together sharing one leader (core/balloons.py)."""
        doc, sheet, view = self._selected_view()
        if view is None or view.projection is None:
            self._complain("Select a view that has been drawn.")
            return
        targets = self.generator.balloon_targets(doc, sheet, view)
        if not targets:
            self._complain("%s is not drawn from an assembly, so there is "
                           "nothing to balloon." % view.label)
            return

        doc.push_undo()
        made = balloons.add(doc, sheet, view, targets)
        added = sum(1 + len(note.attached) for note in made)
        self.rebuild()
        self.host.status_message.setText(
            "%d balloon(s) added." % added if added
            else "Every component already has a balloon.")

    def revision_table(self, table_id: int = 0) -> None:
        """Inventor's Revision table: placed in the top right of the sheet
        the first time, and from then on the history edited, a row added
        for each new revision."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        pushed = False
        if not sheet.revision_tables:
            doc.push_undo()
            pushed = True
            doc.add_revision_table(sheet)
        dialog = RevisionsDialog(self.host, doc, next(
            (t for t in sheet.revision_tables if t.id == table_id),
            sheet.revision_tables[0]))
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            # cancelled: the edits go, a table just placed stays
            self.canvas.update()
            self.host.update_title()
            return
        if not pushed:
            doc.push_undo()
        dialog.apply()
        self.canvas.update()
        self.browser.refresh()
        self.host.update_title()
        self.host.status_message.setText(
            "Revision %s. The title block's REV reads it."
            % (doc.properties.get("Revision", "") or "-"))

    def place_revision_table(self) -> None:
        """The ribbon's Revision Table: how it counts, then a click where
        it goes; one already on the sheet opens to be edited."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        if sheet.revision_tables:
            self.revision_table()
            return
        first = None
        if not doc.revisions:
            dialog = RevisionTableDialog(
                self.host, doc.properties.get("Revision", "") or "")
            if dialog.exec() != QtWidgets.QDialog.Accepted:
                return
            first = dialog.first()
        self.end_placement()
        doc.push_undo()
        table = doc.add_revision_table(sheet)
        if first is not None:
            doc.revisions[0].rev = first
            doc.properties["Revision"] = first
        self.canvas.update()
        self.browser.refresh()
        self._start_placer(TablePlacer(
            self, sheet, table, "Double-click the table to add revisions."))

    def place_parts_list(self) -> None:
        """The ribbon's Parts List: the view and how it counts, then a
        click where it goes."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        sources = [v for v in sheet.views if v.kind == BASE]
        if not sources:
            self._complain("The sheet has no view to list.")
            return
        picked = self._list_source(sheet)
        table = dwg.PartsList(view=picked.id if picked else sources[0].id)
        dialog = PartsListDialog(self.host, table, sources, placing=True)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        dialog.apply()
        self.add_parts_list(table)
        if table.error:
            return
        self._start_placer(TablePlacer(
            self, sheet, table, "Parts list placed: %d item(s)."
            % len(table.rows)))

    def edit_table(self, table_id: int) -> None:
        """A table double-clicked: its own window."""
        sheet = self.document.active() if self.document else None
        if sheet is None:
            return
        if sheet.parts_list(table_id) is not None:
            self.parts_list_properties(table_id)
        elif any(t.id == table_id for t in sheet.revision_tables):
            self.revision_table(table_id)

    def place_table(self) -> None:
        """A table of anything: what it says, then a click where it goes."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self.end_placement()
        dialog = TableDialog(self.host)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        table = dialog.made()
        if not table.rows and not table.titles:
            self._complain("The table has nothing in it.")
            return
        doc.push_undo()
        width, height = sheet.extent()
        table.x, table.y = width / 3.0, height * 0.7
        doc.add_parts_list(sheet, table)
        self.canvas.update()
        self.browser.refresh()
        self._start_placer(TablePlacer(
            self, sheet, table, "Double-click the table to change it."))

    def save_table(self, list_id: int, path: str = "") -> None:
        """What a table shows, as a CSV file for a spreadsheet."""
        sheet = self.document.active() if self.document else None
        table = sheet.parts_list(list_id) if sheet else None
        if table is None:
            return
        if not path:
            path, _kind = QtWidgets.QFileDialog.getSaveFileName(
                self.host, "Save as CSV", (table.title or "Table") + ".csv",
                "CSV (*.csv)")
        if not path:
            return
        import csv
        try:
            # with the mark a spreadsheet needs to read it as UTF-8
            with open(path, "w", encoding="utf-8-sig", newline="") as fh:
                csv.writer(fh).writerows(table.cells())
        except OSError as exc:
            self._complain("It could not be saved: %s" % exc)
            return
        self.host.status_message.setText("Saved to %s." % path)

    def _list_source(self, sheet) -> Optional[View]:
        """The base view a new list is of: the selected view's, or the
        sheet's first."""
        view = sheet.view(self.canvas.selected_views[-1]) \
            if self.canvas.selected_views else sheet.base_view()
        if view is None:
            return None
        return self.document.view_model(sheet, view) or view

    def add_parts_list(self, table=None) -> None:
        """A parts list for the sheet's assembly, above the title block."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        if not isinstance(table, dwg.PartsList):
            view = self._list_source(sheet)
            if view is None:
                self._complain("The sheet has no view to list.")
                return
            table = dwg.PartsList(view=view.id)
        doc.push_undo()
        width, height = sheet.extent()
        border = doc.borders.get(sheet.border)
        block = doc.title_blocks.get(sheet.title_block)
        if border is not None:
            frame = border.frame(width, height)
            table.x, table.y = frame[2], frame[1]
            if block is not None:
                table.y += block.height
        else:
            table.x, table.y = width - 10.0, 10.0
        doc.add_parts_list(sheet, table)
        self.rebuild(force=True)
        if table.error:
            self._complain("The parts list is empty: %s" % table.error)
        else:
            self.canvas.select([], [table.id])
            self.host.status_message.setText(
                "Parts list added - %d item(s)." % len(table.rows))

    def parts_list_properties(self, list_id: int) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        table = sheet.parts_list(list_id) if sheet else None
        if table is None:
            return
        if table.kind == dwg.TABLE:
            dialog = TableDialog(self.host, table)
            if dialog.exec() == QtWidgets.QDialog.Accepted:
                doc.push_undo()
                dialog.apply(table)
                doc.modified = True
                self.canvas.update()
                self.browser.refresh()
                self.host.update_title()
            return
        if table.kind == "holes":
            # a hole table's columns are its own, so there is nothing to
            # ask: it is counted again from the model as it is
            doc.push_undo()
            table.rows = []
            self.rebuild()
            return
        dialog = PartsListDialog(self.host, table, [
            v for v in sheet.views if v.kind == BASE])
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            doc.push_undo()
            dialog.apply()
            self.rebuild(force=True)

    def delete_parts_list(self, list_id: int) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None or sheet.parts_list(list_id) is None:
            return
        doc.push_undo()
        doc.remove_parts_list(sheet, list_id)
        self.rebuild()

    def delete_annotation(self, note_id: int) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        doc.push_undo()
        doc.remove_annotation(sheet, note_id)
        self.rebuild()

    def edit_title_block(self) -> None:
        """The sheet's title block, edited; every sheet using it follows."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None or sheet.title_block not in doc.title_blocks:
            return
        # Inventor's way: the title block opened as a sketch, in place on
        # the sheet, with the whole Sketch tab; Finish Sketch puts it back
        # on every sheet using it
        from . import sheetpaint
        from .titleblock_ui import block_rect
        name = sheet.title_block
        block = doc.title_blocks[name]
        lettering = sheetpaint.drawing_font()
        sketch = block.as_sketch(lettering, sheetpaint.cap_ratio(lettering))
        origin = block_rect(doc, sheet)[:2]

        def done(finished) -> None:
            block.take_sketch(finished)
            self.host.status_message.setText(
                "Title block %s changed on every sheet using it." % name)
        self._begin_sheet_sketch(sheet, sketch, origin, done,
                                 hide_title_block=True,
                                 what="title block %s" % name)

    # -- sketches on the drawing ---------------------------------------------

    def start_sketch(self) -> None:
        """Inventor's Start Sketch: then a click says where, on a view to
        sketch on it and move with it, or anywhere on the sheet."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        from .sheet_sketch import SketchPicker
        self.end_placement()
        self._start_placer(SketchPicker(self, sheet))

    def insert_image(self) -> None:
        """Insert Image on the drawing: a picture from a file put on the
        sheet in a sketch of its own, picked to drag into place and size
        by its corners; Finish Sketch when it is where it goes. For a
        logo on every sheet, open the title block and Insert Image there."""
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        if self.sheet_sketch_active:
            self.host.insert_sketch_image()
            return
        path, _filter = QtWidgets.QFileDialog.getOpenFileName(
            self.host, "Insert Image", self.host.project_folder(),
            "Pictures (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;"
            "All files (*)")
        if not path:
            return
        self.begin_drawing_sketch(sheet, None)
        if self.host.editor.insert_image(path) is None:
            return
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Drag the picture into place, its corners to size it; "
            "double-click it for exact values. Finish Sketch when done.")

    def begin_drawing_sketch(self, sheet, view) -> None:
        """A new sketch on a view, or on the sheet when ``view`` is None."""
        from .sheet_sketch import new_sketch
        doc = self.document
        taken = {s.name for s in sheet.sketches}
        n = 1
        while "Sketch%d" % n in taken:
            n += 1
        drawn = dwg.DrawingSketch(name="Sketch%d" % n,
                                  view=view.id if view is not None else 0)

        def done(finished) -> None:
            # called once per sketch edit when the steps are laid down,
            # so it adds the sketch only the first time
            if not drawn.id:
                drawn.id = doc.new_id()
            drawn.sketch = finished.to_dict()
            if drawn not in sheet.sketches:
                sheet.sketches.append(drawn)
            self.browser.refresh()
        self._begin_sheet_sketch(sheet, new_sketch(),
                                 sheet.sketch_origin(drawn), done,
                                 view=view, what=drawn.name)

    def edit_drawing_sketch(self, sketch_id: int) -> None:
        """A drawing sketch opened again, where it is."""
        from ..core.sketch import Sketch
        doc = self.document
        sheet = doc.active() if doc else None
        drawn = next((s for s in sheet.sketches if s.id == sketch_id),
                     None) if sheet else None
        if drawn is None:
            return
        view = sheet.view(drawn.view) if drawn.view else None

        def done(finished) -> None:
            drawn.sketch = finished.to_dict()
        self._begin_sheet_sketch(sheet, Sketch.from_dict(drawn.sketch),
                                 sheet.sketch_origin(drawn), done, view=view,
                                 what=drawn.name, editing=drawn.id)

    def _begin_sheet_sketch(self, sheet, sketch, origin, done, view=None,
                            hide_title_block=False, what="sketch",
                            editing=None) -> None:
        """The part sketcher, run on the sheet: the same editor, tools and
        Sketch tab, its clicks and drawing through the sheet."""
        from ..core.params import ParameterTable
        from . import sheet_sketch
        from .main_window import TAB_SKETCH
        self.end_placement()
        host = self.host
        editor = host.editor
        surface = sheet_sketch.SheetSketchSurface(self.canvas, origin)
        if view is not None:
            # Project Geometry takes this view's lines, and no other's
            def project(uv) -> bool:
                if editor.tool != "project":
                    return False
                editor.begin_change()
                taken = sheet_sketch.project_from_view(
                    sheet, view, editor.sketch, uv,
                    8.0 / max(self.canvas.layout().scale, 1e-9))
                editor._touch()
                return True
            surface.project_hook = project
        for signal, slot in sheet_sketch.signal_pairs(surface, editor):
            signal.connect(slot)
        self._sheet_sketch = {"surface": surface, "done": done,
                              "viewport": editor.viewport,
                              "images": (editor.image_store,
                                         editor.image_adder)}
        editor.viewport = surface
        # Insert Image keeps its picture in the drawing, not in whatever
        # part was last sketched in
        editor.image_store = self.document.images
        editor.image_adder = self.document.add_image
        editor.property_fields = True
        editor.autoscale = False
        editor.set_model_shape(None)
        self.canvas.sketch_surface = surface
        self.canvas.hide_title_block = hide_title_block
        self.canvas.editing_ids = (editing,) if editing else ()
        editor.begin(sketch, ParameterTable())
        host.ribbon.set_tab_visible(TAB_SKETCH, True)
        host.ribbon.show_tab(TAB_SKETCH)
        host._sync_tool_buttons()
        self.canvas.setFocus()
        self.canvas.update()
        host.status_message.setStyleSheet("")
        host.status_message.setText(
            "Sketching %s: the Sketch tab's tools, Finish Sketch when done."
            % what)

    @property
    def sheet_sketch_active(self) -> bool:
        return getattr(self, "_sheet_sketch", None) is not None

    def finish_drawing_sketch(self) -> None:
        """Finish Sketch on the drawing: what was sketched goes where it
        belongs, and the drawing's own tabs come back."""
        from . import sheet_sketch
        from .main_window import TAB_DRAWING, TAB_SKETCH
        held = getattr(self, "_sheet_sketch", None)
        if held is None:
            return
        self._sheet_sketch = None
        editor = self.host.editor
        sketch = editor.sketch
        # the sketch as it was before each edit, oldest first: after Finish
        # Sketch, Ctrl+Z walks back through them one at a time, as in a part
        steps = list(getattr(editor, "_undo_stack", []))
        editor.end()
        for signal, slot in sheet_sketch.signal_pairs(held["surface"],
                                                      editor):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        editor.viewport = held["viewport"]
        editor.image_store, editor.image_adder = held["images"]
        editor.property_fields = False
        self.canvas.sketch_surface = None
        self.canvas.hide_title_block = False
        self.canvas.editing_ids = ()
        if sketch is not None and (sketch.entities or sketch.texts
                                   or getattr(sketch, "images", None)):
            self._lay_down_steps(held["done"], sketch, steps)
            self.document.modified = True
        host = self.host
        host.ribbon.set_tab_visible(TAB_SKETCH, False)
        host.ribbon.show_tab(TAB_DRAWING)
        self.browser.refresh()
        self.canvas.update()
        host.update_title()

    def _lay_down_steps(self, done, sketch, steps) -> None:
        """The finished sketch goes on the drawing with one undo step per
        edit made in it.  The first step is the sketch as it was opened,
        which is the drawing as it is now."""
        import json
        from ..core.sketch import Sketch
        doc = self.document
        doc.push_undo()
        final = json.loads(json.dumps(sketch.to_dict()))
        for blob in steps[1:]:
            state = json.loads(blob)
            if state == final:
                continue
            done(Sketch.from_dict(state))
            doc.push_undo()
        done(sketch)

    def edit_border(self) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None or sheet.border not in doc.borders:
            return
        from .titleblock_ui import BorderDialog
        dialog = BorderDialog(self.host, doc, sheet.border)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        doc.push_undo()
        dialog.apply()
        doc.modified = True
        self.rebuild(force=True)
        self.canvas.update()

    def edit_annotation(self, note_id: int) -> None:
        doc = self.document
        sheet = doc.active() if doc else None
        note = next((a for a in sheet.annotations if a.id == note_id),
                    None) if sheet else None
        if note is None:
            return
        view = sheet.view(note.view)
        if note.kind in dwg.SYMBOLS:
            self.edit_symbol(note.id)
            return
        if note.kind in (dwg.NOTE, dwg.LEADER):
            from .drawing_tools import FormatTextDialog
            shown = drawunits.shown(note, doc.styles.get("dimension"))
            dialog = FormatTextDialog(self.host, self, sheet, shown)
            if dialog.exec() == QtWidgets.QDialog.Accepted:
                doc.push_undo()
                if dialog.text() != shown.text:
                    note.text = dialog.text()   # typed, and stands so
                dialog.style_into(note)
                doc.modified = True
                self.canvas.update()
                self.host.update_title()
            return
        if note.kind in dwg.DIMENSIONS:
            dialog = DimensionDialog(self.host, doc, sheet, note)
            if dialog.exec() == QtWidgets.QDialog.Accepted:
                doc.push_undo()
                dialog.apply()
                doc.modified = True
                self.canvas.update()
                self.host.update_title()
            return
        text, ok = QtWidgets.QInputDialog.getText(
            self.host, "Text",
            "Text (leave empty to use the measured value):",
            QtWidgets.QLineEdit.Normal, note.text)
        if not ok:
            return
        doc.push_undo()
        note.text = text.strip()
        doc.modified = True
        self.rebuild()

    def _symbol_note(self, note_id: int):
        doc = self.document
        sheet = doc.active() if doc else None
        note = next((a for a in sheet.annotations if a.id == note_id),
                    None) if sheet else None
        return note if note is not None and note.kind in dwg.SYMBOLS \
            else None

    def edit_symbol(self, note_id: int) -> None:
        """What a placed symbol says and how it stands, changed."""
        from .drawing_tools import SymbolDialog
        note = self._symbol_note(note_id)
        if note is None:
            return
        dialog = SymbolDialog(self.host, note.kind, note.text or "A", note,
                              self.document.styles.get("dimension"))
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        values = dialog.values()
        self.document.push_undo()
        note.text = values.get("text", note.text)
        if "shape" in values:
            note.shape = values["shape"] or ""
        note.turn = values["turn"]
        note.flip = values["flip"]
        note.scale = values["scale"]
        self.document.modified = True
        self.canvas.update()
        self.host.update_title()

    def turn_symbol(self, note_id: int, degrees: float = 90.0) -> None:
        note = self._symbol_note(note_id)
        if note is None:
            return
        self.document.push_undo()
        note.turn = (note.turn + degrees) % 360.0
        self.document.modified = True
        self.canvas.update()
        self.host.update_title()

    def flip_symbol(self, note_id: int) -> None:
        note = self._symbol_note(note_id)
        if note is None:
            return
        self.document.push_undo()
        note.flip = not note.flip
        self.document.modified = True
        self.canvas.update()
        self.host.update_title()

    def size_symbol(self, note_id: int, factor: float) -> None:
        note = self._symbol_note(note_id)
        if note is None:
            return
        self.document.push_undo()
        note.scale = max(0.25, min(4.0, (note.scale or 1.0) * factor))
        self.document.modified = True
        self.canvas.update()
        self.host.update_title()

    # --------------------------------------------------------------- output

    def auto_dimension(self, view_id: int = 0):
        """Automatic dimensions on the picked view (or every base view):
        overall sizes, hole positions from the corner, a note per hole
        size."""
        from ..core import autodim
        doc = self.document
        if doc is None:
            return []
        sheet = doc.active() if hasattr(doc, "active") else None
        if sheet is None:
            return []
        wanted = [view_id] if view_id else list(
            getattr(self.canvas, "selected_views", []) or [])
        targets = [v for v in sheet.views
                   if (v.id in wanted) or (not wanted and v.kind == dwg.BASE)]
        made = []
        doc.push_undo()
        for view in targets:
            for note in autodim.for_view(doc, sheet, view, self.generator):
                doc.add_annotation(sheet, note)
                # a hole note pointing at the right edge ran off the sheet
                from ..core import manual
                manual.keep_on_sheet(sheet, note)
                made.append(note)
        if made:
            doc.modified = True
            self.canvas.update()
            self.browser.refresh()
            self.host.update_title()
        self.host.status_message.setText(
            "%d dimension(s) and note(s) added." % len(made))
        return made

    def check_layout(self):
        """Pages checked for views and notes over each other."""
        from ..core import manual
        doc = self.document
        if doc is None:
            return []
        found = manual.overlaps(doc)
        lines = ["%s: %s over %s" % f for f in found] or [
            "Nothing overlaps on any page."]
        box = QtWidgets.QMessageBox(self.host)
        box.setWindowTitle("Check Layout")
        box.setText("\n".join(lines[:30]))
        box.setModal(False)
        box.show()
        self._layout_box = box
        return found

    def check_gdt(self):
        """GD&T on the sheet checked: datums, form against size, MMC."""
        from ..core import gdt
        doc = self.document
        if doc is None:
            return None
        sheet = next((s for s in doc.sheets if s.id == doc.active_sheet),
                     doc.sheets[0] if doc.sheets else None)
        if sheet is None:
            return None

        def scale_of(view_id):
            view = sheet.view(view_id)
            return getattr(view, "scale", 1.0) or 1.0
        report = gdt.check(sheet, scale_of)
        box = QtWidgets.QMessageBox(self.host)
        box.setWindowTitle("GD&T Check")
        box.setText("\n".join(report.lines()))
        box.setStandardButtons(QtWidgets.QMessageBox.Ok)
        box.setModal(False)
        box.show()
        self._gdt_box = box
        return report

    def edit_styles(self) -> bool:
        """The Styles Editor: the drawing's line and text styles, all of
        them, changed in one place."""
        doc = self.document
        if doc is None:
            return False
        dialog = StylesEditorDialog(self.host, doc)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return False
        turned = doc.standard
        if not dialog.apply():
            return False
        if doc.standard != turned:
            self.rebuild()
        self.canvas.update()
        self.host.update_title()
        return True

    def behind(self) -> Tuple[List[str], List[str], List[str], List[str]]:
        """What the sheet does not show as it is: the files changed since
        its lines were drawn, those not there any more, the assemblies
        with changes that are not saved, and for one from before 0.6.9
        what was written after it."""
        session = getattr(self.host, "session", None)
        entry = session.by_document(self.document) if session else None
        if entry is None:
            return [], [], [], []
        lost = self.generator.gone(self.document)
        names = [n for n in (self.host._behind_names(entry)
                             if session.is_stale(entry) else [])
                 if n not in lost]
        return (names, lost, session.unsaved_models(entry),
                [n for n in entry.maybe if n not in names + lost])

    def may_go_out(self) -> bool:
        """Before the drawing is printed or written to a file: one that is
        out of date says so, and is updated, or goes out as it is."""
        found = self.behind()
        if not any(found):
            return True
        answer = self._ask_out_of_date(*found)
        if answer == "update":
            self.host.local_update()
            self.refine_now()
        return bool(answer)

    def _ask_out_of_date(self, names, lost, unsaved, maybe) -> str:
        """"update", "go on", or "" to leave it."""
        box = QtWidgets.QMessageBox(self.host)
        box.setIcon(QtWidgets.QMessageBox.Warning)
        box.setWindowTitle("Out of date")
        say = []
        if names:
            say.append(i18n.tr("This drawing is out of date: %s")
                       % ", ".join(names))
        if maybe:
            say.append(i18n.tr("This drawing may be out of date. Saved after "
                               "it: %s") % ", ".join(maybe))
        if lost:
            say.append(i18n.tr("Not found: %s. The drawing keeps the lines "
                               "it has.") % ", ".join(lost))
        if unsaved:
            say.append(i18n.tr("Not saved, so not in this drawing: %s")
                       % ", ".join(unsaved))
        box.setText("\n\n".join(say))
        update = None
        if (names or maybe) and not lost:
            update = box.addButton("Update", QtWidgets.QMessageBox.AcceptRole)
        go_on = box.addButton("Go on", QtWidgets.QMessageBox.ActionRole)
        cancel = box.addButton(QtWidgets.QMessageBox.Cancel)
        box.setDefaultButton(update or cancel)
        box.setEscapeButton(cancel)
        box.exec()
        clicked = box.clickedButton()
        if update is not None and clicked is update:
            return "update"
        return "go on" if clicked is go_on else ""

    def export_as(self, kind: str = "pdf", title: str = "",
                  native: str = "") -> bool:
        """Save a copy of the drawing as PDF, DXF, SVG or PNG, through
        the file dialog and its Options (which sheets, black lines,
        resolution).  With ``native``, the drawing's own type is offered
        first too, for Save As; choosing it returns False to say "save
        the drawing itself"."""
        from .export_dialog import (DRAWING_FORMATS, ExportFileDialog,
                                    write_drawing)
        self.refine_now()
        doc = self.document
        if doc is None or not doc.sheets:
            return True
        if not native and not self.may_go_out():
            return True
        ext = "icdraw" if native and not kind else kind
        suggested = os.path.join(doc.base_dir or self.host.project_folder(),
                                 "%s.%s" % (doc.title, ext))
        dialog = ExportFileDialog(
            self.host, title or "Export %s" % kind.upper(), suggested,
            DRAWING_FORMATS, native=native, sheet_count=len(doc.live_sheets()),
            default=kind)
        path, chosen, options = dialog.run()
        if not path:
            return True
        if not chosen:
            self._save_as_path = path
            return False
        if native and not self.may_go_out():
            return True
        try:
            written = self._in_background(
                "Writing %s" % os.path.basename(path),
                lambda: write_drawing(doc, path, chosen, options,
                                      doc.active(), self._sheet_properties))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self.host, "Export failed",
                                           str(exc))
            return True
        self.canvas.update()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Exported %s" % ", ".join(os.path.basename(w) for w in written))
        return True

    def export_pdf(self, all_sheets: bool = True) -> None:
        self.export_as("pdf")

    def export_svg(self) -> None:
        self.export_as("svg")

    def export_dxf(self) -> None:
        self.export_as("dxf")

    def print_drawing(self) -> None:
        self.refine_now()
        doc = self.document
        if doc is None or not doc.sheets or not self.may_go_out():
            return
        printer = QtPrintSupport.QPrinter(QtPrintSupport.QPrinter.HighResolution)
        sheet = doc.active()
        width, height = sheet.extent()
        printer.setPageSize(QtGui.QPageSize(
            QtCore.QSizeF(width, height), QtGui.QPageSize.Millimeter, "Sheet",
            QtGui.QPageSize.ExactMatch))
        printer.setPageMargins(QtCore.QMarginsF(0, 0, 0, 0),
                               QtGui.QPageLayout.Millimeter)
        dialog = QtPrintSupport.QPrintDialog(printer, self.host)
        if dialog.exec() != QtWidgets.QDialog.Accepted:
            return
        try:
            self._in_background(
                "Printing", lambda: drawingexport.to_printer(
                    doc, printer, None, self._sheet_properties))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self.host, "Print failed",
                                           str(exc))
            return
        self.host.status_message.setText("Sent to %s" % printer.printerName())

    def _in_background(self, label: str, work):
        """Run ``work`` on a thread of its own, the window drawing itself
        and saying what it is doing meanwhile; its answer, or its error
        raised here.  A sheet of a big assembly is seconds of painting,
        and a window that stops drawing for that long looks hung.  The
        box is modal, so nothing on the drawing changes under it."""
        import threading

        box = QtWidgets.QProgressDialog(label + "…", None, 0, 0,
                                        self.host)
        box.setWindowTitle("InventCraft")
        box.setWindowModality(QtCore.Qt.WindowModal)
        box.setMinimumDuration(400)
        box.setCancelButton(None)
        result = {}

        def run():
            try:
                result["value"] = work()
            except Exception as exc:         # handed back below
                result["error"] = exc

        thread = threading.Thread(target=run, name="inventcraft-export",
                                  daemon=True)
        thread.start()
        while thread.is_alive():
            QtWidgets.QApplication.processEvents(
                QtCore.QEventLoop.AllEvents, 50)
            thread.join(0.02)
        box.close()
        box.deleteLater()
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def thumbnail(self) -> Optional[bytes]:
        """A picture of the first sheet, for the file and the recent list."""
        doc = self.document
        if doc is None or not doc.sheets:
            return None
        try:
            pixmap = self.canvas.grab()
            if pixmap.isNull():
                return None
            scaled = pixmap.scaled(fileformat.THUMBNAIL_SIZE,
                                   fileformat.THUMBNAIL_SIZE,
                                   QtCore.Qt.KeepAspectRatio,
                                   QtCore.Qt.SmoothTransformation)
            buffer = QtCore.QBuffer()
            buffer.open(QtCore.QIODevice.WriteOnly)
            scaled.save(buffer, "PNG")
            return bytes(buffer.data())
        except Exception:
            return None

    # -------------------------------------------------------------- helpers

    def _selected_view(self, view_id: Optional[int] = None):
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return (doc, None, None)
        if view_id is None:
            chosen = (self.canvas.selected_views[-1]
                      if self.canvas.selected_views else None)
            if chosen is None:
                kind, ident = self.browser.selected_kind()
                chosen = int(ident) if kind == "view" and ident else None
            view_id = chosen
        return (doc, sheet, sheet.view(view_id) if view_id else None)

    def _complain(self, message: str) -> None:
        self.host.status_message.setStyleSheet("color: %s;" % C.warn)
        self.host.status_message.setText(message)

    def _canvas_changed(self) -> None:
        """Something on the sheet was dragged: draw again only what turned.

        Moving a view used to rebuild the whole drawing, every view of
        every sheet drawn afresh, twice over, after every drag; a view slid
        along its line has not changed what it shows, and should just be
        where it was put.  The one thing a move can change is which way a
        projected view looks, when it is dragged across to the other side
        of its parent, and only those views, and what comes from them, are
        drawn again.
        """
        doc = self.document
        sheet = doc.active() if doc else None
        if sheet is None:
            return
        self._drag_step()
        doc.modified = True
        turned = self.generator.turned(doc, sheet)
        if turned:
            self.generator.redraw(doc, sheet, turned)
            self._centres_turned()
        self.canvas.update()
        self.host.update_title()

    def _canvas_selection(self) -> None:
        if self.canvas.selected_views:
            self.browser.select_view(self.canvas.selected_views[-1])

    def _view_selected(self, view_id: int) -> None:
        self.canvas.select([view_id])

    def _canvas_menu(self, pos: QtCore.QPoint) -> None:
        menu = QtWidgets.QMenu(self.host)
        self.context_menu(menu)
        menu.exec(self.canvas.mapToGlobal(pos))

    def _browser_menu(self, pos: QtCore.QPoint) -> None:
        menu = QtWidgets.QMenu(self.host)
        kind, ident = self.browser.selected_kind()
        if kind in ("states", "state"):
            self.fill_states_menu(menu, str(ident) if kind == "state" else "")
        elif kind == "sheet":
            sheet = self.document.sheet(int(ident))
            front = menu.addAction("Activate",
                                   lambda: self.activate_sheet(int(ident)))
            front.setEnabled(not sheet.suppressed)
            self.browser.add_rename_action(
                menu, lambda: self.rename_sheet(int(ident)))
            menu.addAction("Duplicate", lambda: self.duplicate_sheet(int(ident)))
            menu.addAction("Sheet Setup...", self.sheet_setup)
            menu.addSeparator()
            picked = self.browser.selected_sheets() or [int(ident)]
            menu.addAction(icons.icon("suppress", 16),
                           "Unsuppress" if sheet.suppressed else "Suppress",
                           lambda: self.suppress_sheets(
                               picked, not sheet.suppressed))
            menu.addAction("Suppress Others",
                           lambda: self.suppress_others(picked))
            menu.addSeparator()
            menu.addAction("Delete Sheet", lambda: self.delete_sheet(int(ident)))
        elif kind == "view":
            menu.addAction("Properties...",
                           lambda: self.view_properties(int(ident)))
            doc = self.document
            shown = doc.active().view(int(ident)) if doc and doc.active() \
                else None
            if shown is not None and shown.kind == SECTION:
                menu.addAction("Edit Section Line",
                               lambda: self.edit_section_line(int(ident)))
            menu.addAction("Open Model", lambda: self.open_model(int(ident)))
            menu.addSeparator()
            menu.addAction("Delete View", lambda: self.delete_view(int(ident)))
        elif kind == "note":
            menu.addAction("Edit Text...",
                           lambda: self.edit_annotation(int(ident)))
            menu.addAction("Delete",
                           lambda: self.delete_annotation(int(ident)))
        elif kind == "parts_list":
            menu.addAction("Properties...",
                           lambda: self.parts_list_properties(int(ident)))
            menu.addAction("Delete",
                           lambda: self.delete_parts_list(int(ident)))
        else:
            self.context_menu(menu)
        menu.exec(self.browser.mapToGlobal(pos))

    def context_menu(self, menu: QtWidgets.QMenu) -> None:
        """What the sheet offers on a right-click."""
        if self.sheet_sketch_active:
            # the sketch's own menu, as in a part's sketch
            self.host.build_sketch_menu(menu)
            return
        doc, sheet, view = self._selected_view()
        notes = self.canvas.selected_annotations
        table = sheet.parts_list(notes[-1]) if (notes and sheet) else None
        if table is not None:
            change, delete = {
                "holes": ("Count the Holes Again", "Delete Hole Table"),
                dwg.TABLE: ("Edit Table...", "Delete Table")}.get(
                    table.kind, ("Parts List Properties...",
                                 "Delete Parts List"))
            menu.addAction(change,
                           lambda: self.parts_list_properties(table.id))
            menu.addAction("Save as CSV...",
                           lambda: self.save_table(table.id))
            menu.addAction(delete,
                           lambda: self.delete_parts_list(table.id))
            menu.addSeparator()
        elif notes and self._symbol_note(notes[-1]) is not None:
            ident = notes[-1]
            menu.addAction("Edit Symbol...",
                           lambda: self.edit_symbol(ident))
            menu.addAction("Rotate 90\u00b0",
                           lambda: self.turn_symbol(ident, 90.0))
            menu.addAction("Flip", lambda: self.flip_symbol(ident))
            menu.addAction("Bigger", lambda: self.size_symbol(ident, 1.25))
            menu.addAction("Smaller", lambda: self.size_symbol(ident, 0.8))
            menu.addAction("Delete Symbol",
                           lambda: self.delete_annotation(ident))
            menu.addSeparator()
        elif notes and self._balloon_note(notes[-1]) is not None:
            note = self._balloon_note(notes[-1])
            attach = menu.addMenu("Attach Balloon")
            attach.aboutToShow.connect(
                lambda: self._fill_attach(attach, note))
            if note.attached:
                menu.addAction("Remove Attached Balloons",
                               lambda: self.attach_balloon(note, None))
            menu.addAction("Edit Text...",
                           lambda: self.edit_annotation(notes[-1]))
            menu.addAction("Delete Balloon",
                           lambda: self.delete_annotation(notes[-1]))
            menu.addSeparator()
        elif notes:
            menu.addAction("Edit Text...",
                           lambda: self.edit_annotation(notes[-1]))
            menu.addAction("Delete Dimension",
                           lambda: self.delete_annotation(notes[-1]))
            menu.addSeparator()
        if view is not None:
            menu.addAction("Projected View", self.add_projected)
            menu.addAction("Section View", self.add_section)
            menu.addAction("Detail View", self.add_detail)
            menu.addSeparator()
            menu.addAction("Automated Centerlines",
                           lambda: self.automated_centrelines(view.id))
            menu.addAction("Dimension", self.start_dimension)
            menu.addSeparator()
            menu.addAction("Balloon", self.add_balloon)
            menu.addAction("Auto Balloon", self.auto_balloon)
            menu.addAction("Arrange Balloons",
                           lambda: self.arrange_balloons(view.id))
            menu.addAction("Parts List", self.add_parts_list)
            menu.addSeparator()
            if view.kind == SECTION:
                menu.addAction("Edit Section Line",
                               lambda: self.edit_section_line(view.id))
            menu.addAction("Update View",
                           lambda: self.update_view(view.id))
            menu.addAction("View Properties...", self.view_properties)
            menu.addAction("Open Model", lambda: self.open_model(view.id))
            menu.addAction("Delete View", self.delete_view)
            menu.addSeparator()
        menu.addAction("Place Base View...", self.place_base_view)
        menu.addAction("Sheet Setup...", self.sheet_setup)
        menu.addAction("Fit", self.canvas.fit)

    def on_escape(self) -> bool:
        if self._placer is not None:
            # a tool may have something of its own to let go of first
            escape = getattr(self._placer, "escape", None)
            if escape is None or not escape():
                self.end_placement()
            return True
        if self.canvas.selected_views or self.canvas.selected_annotations:
            self.canvas.select([], [])
            return True
        return False

    def delete_selected(self) -> bool:
        if self.canvas.selected_annotations:
            # the canvas keeps parts lists in the same selection as
            # annotations, so work out which one this id belongs to
            chosen = self.canvas.selected_annotations[-1]
            sheet = self.document.active() if self.document else None
            if sheet is not None and sheet.parts_list(chosen) is not None:
                self.delete_parts_list(chosen)
            else:
                self.delete_annotation(chosen)
            return True
        if self.canvas.selected_views:
            self.delete_view(self.canvas.selected_views[-1])
            return True
        return False


    # ------------------------------------------------------------ templates

    def save_as_template(self) -> None:
        """Keep this drawing as a starting point for the next one."""
        doc = self.document
        if doc is None:
            return
        folder = self.host.project_folder()
        if not folder:
            self._complain("There is no project to save the template into.")
            return
        name, ok = QtWidgets.QInputDialog.getText(
            self.host, "Save as Template", "Template name:",
            QtWidgets.QLineEdit.Normal,
            doc.properties.get("Title") or doc.title)
        if not ok:
            return
        try:
            written = templates.save_as_template(doc, name, folder)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self.host, "Save as Template",
                                          str(exc))
            return
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "Template saved as %s" % os.path.basename(written))


class StylesEditorDialog(QtWidgets.QDialog):
    """Inventor's Styles Editor, for a drawing: every line and text style
    it is drawn with, in one place, each with its line width, text
    height, arrow size and colour.  What is changed here changes every
    view, dimension and note on every sheet that uses the style."""

    # the order Inventor lists them in, near enough, and what each is for
    ORDER = (("visible", "Visible edges"), ("hidden", "Hidden edges"),
             ("smooth", "Tangent edges"), ("outline", "Outline"),
             ("centre", "Centre lines and marks"),
             ("dimension", "Dimensions"), ("text", "Text and notes"),
             ("section", "Section lines and labels"),
             ("hatch", "Hatching"), ("thread", "Threads"),
             ("border", "Border and title block"))

    def __init__(self, parent, doc) -> None:
        super().__init__(parent)
        self.doc = doc
        self.setWindowTitle("Styles Editor")
        self.setMinimumWidth(520)
        # worked on as copies: Cancel leaves the drawing as it was
        self.styles = {key: dwg.Style.from_dict(style.to_dict())
                       for key, style in doc.styles.items()}
        for key, _label in self.ORDER:
            self.styles.setdefault(key, dwg.default_styles().get(
                key, dwg.Style()))
        outer = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        from ..core import drawstd
        self.standard = QtWidgets.QComboBox()
        self.standard.setToolTip("A drawing standard's styles, built in or "
                                 "one of yours")
        self.standard.addItems(drawstd.names())
        current = getattr(doc, "standard", "ISO")
        found = self.standard.findText(getattr(doc, "style_standard", "")
                                       or current)
        self.standard.setCurrentIndex(max(0, found))
        use = QtWidgets.QPushButton("Use Standard")
        use.setToolTip("Every style as that standard has them, and its "
                       "projection")
        use.clicked.connect(self.use_standard)
        keep = QtWidgets.QPushButton("Save as Standard...")
        keep.setToolTip("These styles under a name of your own, to start "
                        "other drawings from")
        keep.clicked.connect(self.save_standard)
        self.make_default = QtWidgets.QCheckBox("New drawings start with it")
        self.make_default.setChecked(drawstd.default() ==
                                     self.standard.currentText())
        top.addWidget(QtWidgets.QLabel("Standard"))
        top.addWidget(self.standard, 1)
        top.addWidget(use)
        top.addWidget(keep)
        outer.addLayout(top)
        outer.addWidget(self.make_default)
        self.projection = getattr(doc, "standard", "ISO")
        root = QtWidgets.QHBoxLayout()
        outer.addLayout(root, 1)
        self.list = QtWidgets.QListWidget()
        self.list.setMaximumWidth(220)
        for key, label in self.ORDER:
            item = QtWidgets.QListWidgetItem(label)
            item.setData(QtCore.Qt.UserRole, key)
            self.list.addItem(item)
        root.addWidget(self.list)

        side = QtWidgets.QVBoxLayout()
        form = QtWidgets.QFormLayout()

        def number(low, high, decimals=2):
            box = QtWidgets.QDoubleSpinBox()
            box.setRange(low, high)
            box.setDecimals(decimals)
            box.setSuffix(" mm")
            box.setSingleStep(0.05 if decimals == 2 else 0.5)
            return box
        self.width = number(0.05, 3.0)
        self.width.setToolTip("How thick the line is drawn, on paper")
        self.height = number(1.0, 20.0, 1)
        self.height.setToolTip("How tall the letters are, on paper")
        self.arrow = number(0.5, 12.0, 1)
        self.arrow.setToolTip("How long the arrowheads are, on paper")
        self.colour = QtWidgets.QPushButton()
        self.colour.setToolTip("The colour it is drawn in")
        self.colour.clicked.connect(self._pick_colour)
        form.addRow("Line width", self.width)
        form.addRow("Text height", self.height)
        form.addRow("Arrow size", self.arrow)
        form.addRow("Colour", self.colour)
        side.addLayout(form)
        reset = QtWidgets.QPushButton("Back to the standard's")
        reset.setToolTip("This style as the drawing standard has it")
        reset.clicked.connect(self._reset)
        side.addWidget(reset)
        side.addStretch(1)
        bottom_row(self, side)
        root.addLayout(side, 1)

        self._key = None
        self.list.currentRowChanged.connect(self._show)
        for box in (self.width, self.height, self.arrow):
            box.valueChanged.connect(self._store)
        self.list.setCurrentRow(0)

    def _show(self, row: int) -> None:
        item = self.list.item(row)
        if item is None:
            return
        self._key = None            # nothing stored while the boxes fill
        key = item.data(QtCore.Qt.UserRole)
        style = self.styles[key]
        self.width.setValue(style.line_width)
        self.height.setValue(style.text_height)
        self.arrow.setValue(style.arrow_size)
        self._paint_colour(style.colour)
        self._key = key

    def _store(self, *_a) -> None:
        if self._key is None:
            return
        style = self.styles[self._key]
        style.line_width = self.width.value()
        style.text_height = self.height.value()
        style.arrow_size = self.arrow.value()

    def _paint_colour(self, colour: str) -> None:
        self.colour.setText(colour)
        self.colour.setStyleSheet(
            "QPushButton { background: %s; color: %s; }"
            % (colour, "#ffffff" if QtGui.QColor(colour).lightness() < 140
               else "#000000"))

    def _pick_colour(self) -> None:
        if self._key is None:
            return
        chosen = QtWidgets.QColorDialog.getColor(
            QtGui.QColor(self.styles[self._key].colour), self, "Colour")
        if chosen.isValid():
            self.styles[self._key].colour = chosen.name()
            self._paint_colour(chosen.name())

    def _reset(self) -> None:
        if self._key is None:
            return
        from ..core import drawstd
        try:
            sheet = drawstd.load(self.standard.currentText())
        except (OSError, ValueError):
            sheet = dwg.default_styles()
        standard = sheet.get(self._key, dwg.Style())
        self.styles[self._key] = dwg.Style.from_dict(standard.to_dict())
        self._show(self.list.currentRow())

    def use_standard(self) -> None:
        """Every style from the standard picked, and its projection."""
        from ..core import drawstd
        name = self.standard.currentText()
        try:
            loaded = drawstd.load(name)
        except (OSError, ValueError) as exc:
            QtWidgets.QMessageBox.warning(self, "Standard", str(exc))
            return
        for key, style in loaded.items():
            self.styles[key] = dwg.Style.from_dict(style.to_dict())
        self.projection = drawstd.projection(name)
        self._show(self.list.currentRow())

    def save_standard(self, name: str = "") -> str:
        from ..core import drawstd
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                self, "Save as Standard", "Name")
            if not ok:
                return ""
        try:
            path = drawstd.save(name, self.styles, self.projection)
        except ValueError as exc:
            QtWidgets.QMessageBox.warning(self, "Standard", str(exc))
            return ""
        if self.standard.findText(name) < 0:
            self.standard.addItem(name)
        self.standard.setCurrentText(name)
        return path

    def apply(self) -> bool:
        """The styles onto the drawing, as one undo step; False when
        nothing changed."""
        from ..core import drawstd
        if self.make_default.isChecked():
            drawstd.set_default(self.standard.currentText())
        elif drawstd.default() == self.standard.currentText():
            drawstd.set_default("")
        before = {k: v.to_dict() for k, v in self.doc.styles.items()}
        after = {k: v.to_dict() for k, v in self.styles.items()}
        turned = self.projection in dwg.STANDARDS \
            and self.projection != self.doc.standard
        if not turned and all(before.get(k) == v for k, v in after.items()):
            return False
        self.doc.push_undo()
        for key, style in self.styles.items():
            self.doc.styles[key] = style
        if self.projection in dwg.STANDARDS:
            self.doc.standard = self.projection
        self.doc.sync_units()
        self.doc.modified = True
        return True


class TemplateDialog(QtWidgets.QDialog):
    """Which template a new drawing starts from."""

    def __init__(self, parent, project_dir: str) -> None:
        super().__init__(parent)
        self.setWindowTitle("New Drawing")
        self.setMinimumWidth(380)
        self.project_dir = project_dir

        layout = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "A template is an ordinary drawing kept in the project's "
            "Templates folder. Starting from one copies its sheets, border, "
            "title block and styles.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        layout.addWidget(note)

        self.list = QtWidgets.QListWidget()
        self.list.itemDoubleClicked.connect(lambda _i: self.accept())
        layout.addWidget(self.list, 1)

        templates.ensure_builtins()
        for template in templates.available(project_dir):
            item = QtWidgets.QListWidgetItem(template.label)
            item.setData(QtCore.Qt.UserRole, template.path)
            item.setIcon(icons.icon("dimension", 20))
            self.list.addItem(item)
        blank = QtWidgets.QListWidgetItem("Blank A3")
        blank.setData(QtCore.Qt.UserRole, "")
        self.list.insertItem(0, blank)
        # A3 is the sheet most things get drawn on, so it is the one that
        # should already be chosen rather than whatever sorts first
        self.list.setCurrentRow(1 if self.list.count() > 1 else 0)
        for row in range(self.list.count()):
            if self.list.item(row).text().startswith("ISO A3"):
                self.list.setCurrentRow(row)
                break

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def chosen(self):
        item = self.list.currentItem()
        path = item.data(QtCore.Qt.UserRole) if item else ""
        if not path:
            return None
        return next((t for t in templates.available(self.project_dir)
                     if t.path == path), None)


# ------------------------------------------------------------------ dialogs


# ISO 2768's classes, fine to very coarse, with the letter for geometry
class BaseViewDialog(QtWidgets.QDialog):
    """Inventor's Drawing View box: which model, how it is drawn, how big.

    Modeless, so the sheet behind it stays live while it is open: the view
    it describes is there, drawn, and pointed with the cube beside it.  It
    stays open until OK makes the views or Cancel drops them.
    """

    changed = QtCore.Signal()
    place_requested = QtCore.Signal()

    def __init__(self, parent, controller: DrawingController,
                 doc: DrawingDocument, sheet: Sheet,
                 editing: Optional[View] = None) -> None:
        super().__init__(parent)
        self.controller = controller
        self.doc = doc
        self.sheet = sheet
        self.editing = editing
        self.setWindowTitle("Drawing View (%s)" % editing.name
                            if editing is not None else "Drawing View")
        self.setModal(False)
        self.setMinimumWidth(520)
        # a scale picked or typed is the user's; until then it follows the
        # model, the way Inventor's does.  A view being edited has one.
        self._scale_chosen = editing is not None

        # Laid out as Inventor's Drawing View box: a Component tab with the
        # file, the sheet metal view, the style and the label, and a
        # Display Options tab
        root = QtWidgets.QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        from .cadform import heading
        root.addLayout(heading(
            self.windowTitle(), "dv_base",
            "Point the view with the cube beside it, and drag it "
            "where it goes. Click beside, above or below it for projections, "
            "off a corner for an isometric; drag those too, right-click one "
            "to drop it."))
        tabs = QtWidgets.QTabWidget()
        root.addWidget(tabs)
        component = QtWidgets.QWidget()
        tabs.addTab(component, "Model")
        grid = QtWidgets.QVBoxLayout(component)

        files = QtWidgets.QGroupBox("File")
        row = QtWidgets.QHBoxLayout(files)
        self.file = QtWidgets.QComboBox()
        self.file.setMinimumWidth(300)
        for entry in controller.open_models():
            self.file.addItem(entry.label, os.path.abspath(entry.path))
        self.browse = QtWidgets.QToolButton()
        self.browse.setIcon(icons.icon("open", 16))
        self.browse.setToolTip("Pick a part or assembly from a folder")
        row.addWidget(self.file, 1)
        row.addWidget(self.browse)
        grid.addWidget(files)

        columns = QtWidgets.QHBoxLayout()
        grid.addLayout(columns)
        left = QtWidgets.QVBoxLayout()
        right = QtWidgets.QVBoxLayout()
        columns.addLayout(left, 1)
        columns.addLayout(right, 1)

        # Inventor's Sheet Metal View: there, and greyed out, for a part
        # that is not sheet metal
        self.sheet_metal = QtWidgets.QGroupBox("Sheet Metal View")
        sm = QtWidgets.QVBoxLayout(self.sheet_metal)
        self.folded = QtWidgets.QRadioButton("Folded Model")
        self.flat = QtWidgets.QRadioButton("Flat Pattern")
        self.folded.setChecked(True)
        sm.addWidget(self.folded)
        sm.addWidget(self.flat)
        left.addWidget(self.sheet_metal)

        # an assembly's exploded views, the same way: there, and greyed
        # out, when the model has none
        self.explode_box = QtWidgets.QGroupBox("Assembly View")
        ex = QtWidgets.QFormLayout(self.explode_box)
        self.exploded = QtWidgets.QComboBox()
        self.exploded.setToolTip("Assembled, or one of the exploded views "
                                 "the assembly holds")
        self.step = QtWidgets.QComboBox()
        self.step.setToolTip("All of it pulled apart, or one step: what "
                             "went on before in place, that step's parts "
                             "pulled out, nothing of the steps after")
        self.arrows = QtWidgets.QCheckBox("Arrows")
        self.arrows.setChecked(True)
        self.arrows.setToolTip("In a step, arrows showing which way each "
                               "part goes on")
        ex.addRow("View", self.exploded)
        ex.addRow("Step", self.step)
        ex.addRow("", self.arrows)
        left.addWidget(self.explode_box)
        self._explosions: Dict[str, List[int]] = {}
        self.exploded.currentIndexChanged.connect(
            lambda _i: (self._fill_steps(), self.changed.emit()))
        self.step.currentIndexChanged.connect(lambda _i: self.changed.emit())
        left.addStretch(1)

        style_box = QtWidgets.QGroupBox("Style")
        style_row = QtWidgets.QHBoxLayout(style_box)
        self.style_buttons = QtWidgets.QButtonGroup(self)
        for key, tip in ((WITH_HIDDEN, "Hidden Line"),
                         (dwg.VISIBLE_ONLY, "Hidden Line Removed"),
                         (dwg.SHADED, "Shaded: visible lines over flat "
                          "greys, as an instruction sheet")):
            button = QtWidgets.QToolButton()
            button.setCheckable(True)
            button.setIcon(icons.icon(
                {WITH_HIDDEN: "view_hidden",
                 dwg.SHADED: "shaded"}.get(key, "view_visible"), 22))
            button.setIconSize(QtCore.QSize(22, 22))
            button.setToolTip(tip)
            button.setProperty("style_key", key)
            self.style_buttons.addButton(button)
            style_row.addWidget(button)
        style_row.addStretch(1)
        self._set_style(WITH_HIDDEN)
        right.addWidget(style_box)

        label_box = QtWidgets.QGroupBox("Label")
        form = QtWidgets.QFormLayout(label_box)
        self.name = QtWidgets.QLineEdit(doc.unique_view_name(sheet, BASE))
        self.name.setMinimumWidth(120)
        self.show_label = QtWidgets.QToolButton()
        self.show_label.setCheckable(True)
        self.show_label.setChecked(False)
        self.show_label.setIcon(icons.icon("view_label", 18))
        self.show_label.setToolTip("Show the view identifier on the sheet; "
                                   "off, as Inventor has a base view")
        name_row = QtWidgets.QHBoxLayout()
        name_row.addWidget(self.name, 1)
        name_row.addWidget(self.show_label)
        form.setRowWrapPolicy(QtWidgets.QFormLayout.WrapAllRows)
        form.addRow("View Identifier", name_row)
        self.scale = QtWidgets.QComboBox()
        self.scale.setEditable(True)
        for value in dwg.SCALES:
            self.scale.addItem(dwg.scale_text(value), value)
        self._set_scale(1.0)
        form.addRow("Scale", self.scale)
        right.addWidget(label_box)
        right.addStretch(1)

        options = QtWidgets.QWidget()
        tabs.addTab(options, "Appearance")
        opts = QtWidgets.QVBoxLayout(options)
        self.tangents = QtWidgets.QCheckBox("Tangent Edges")
        self.tangents.setChecked(True)
        opts.addWidget(self.tangents)
        self.centrelines = QtWidgets.QCheckBox(
            "Centre marks and centre lines")
        self.centrelines.setToolTip(
            "On a part's views: a mark on every hole seen end on, a line "
            "down every one seen from the side")
        self.centrelines.setChecked(True)
        opts.addWidget(self.centrelines)
        opts.addStretch(1)

        buttons = bottom_row(self, root)
        if editing is None:
            buttons.button(QtWidgets.QDialogButtonBox.Ok).setText(
                "Place views")
        for box in self.findChildren(QtWidgets.QGroupBox):
            box.setObjectName("FlatGroup")
        # OK makes the views, then closes
        buttons.accepted.disconnect(self.accept)
        buttons.accepted.connect(self.place_requested)

        self.browse.clicked.connect(self._browse)
        self.file.currentIndexChanged.connect(lambda _i: self._model_changed())
        self.style_buttons.buttonClicked.connect(
            lambda _b: self.changed.emit())
        self.scale.editTextChanged.connect(self._scale_edited)
        self.name.textChanged.connect(lambda _t: self.changed.emit())
        self.flat.toggled.connect(lambda _on: self.changed.emit())
        self.tangents.toggled.connect(lambda _on: self.changed.emit())
        if editing is not None:
            self._show_view(editing)
        self._model_changed()

    def _set_style(self, key: str) -> None:
        for button in self.style_buttons.buttons():
            button.setChecked(button.property("style_key") == key)

    def _style(self) -> str:
        for button in self.style_buttons.buttons():
            if button.isChecked():
                return button.property("style_key")
        return WITH_HIDDEN

    def _show_view(self, view: View) -> None:
        """Fill the box in from a view on the sheet, to change it."""
        model = self.doc.view_model(self.sheet, view)
        resolved = (model.ref.resolve(self.doc.base_dir)
                    if model is not None and model.ref.path else None)
        if resolved:
            self.choose_file(resolved)
        self._set_style(self.doc.view_display(self.sheet, view))
        self._set_scale(self.doc.view_scale(self.sheet, view))
        self.name.setText(view.name)
        self.show_label.setChecked(view.label_visible)
        self.flat.setChecked(view.flat)
        self.folded.setChecked(not view.flat)
        self.tangents.setChecked(view.tangents)
        base = model if model is not None else view
        self._fill_explosions(getattr(base, "exploded", ""),
                              getattr(base, "step", 0))
        self.arrows.setChecked(getattr(base, "arrows", True))

    # -- reading it -----------------------------------------------------------

    def path(self) -> str:
        return self.file.currentData() or ""

    def scale_value(self) -> float:
        return dwg.parse_scale(self.scale.currentText()) or 1.0

    def settings(self) -> Dict[str, Any]:
        return {"path": self.path(),
                "display": self._style(),
                "scale": self.scale_value(),
                "name": self.name.text().strip(),
                "label_visible": self.show_label.isChecked(),
                "flat": (self.flat.isChecked()
                         and self.sheet_metal.isEnabled()),
                "tangents": self.tangents.isChecked(),
                "centrelines": self.centrelines.isChecked(),
                "exploded": (self.exploded.currentData() or ""
                             if self.explode_box.isEnabled() else ""),
                "step": (self.step.currentData() or 0
                         if self.explode_box.isEnabled() else 0),
                "arrows": self.arrows.isChecked()}

    def _fill_explosions(self, chosen: str = "", step: int = 0) -> None:
        path = self.path()
        found = self.controller.exploded_views(path) if path else []
        self._explosions = dict(found)
        was = self.exploded.blockSignals(True)
        self.exploded.clear()
        self.exploded.addItem("Assembled", "")
        for name, _steps in found:
            self.exploded.addItem(name, name)
        at = self.exploded.findData(chosen) if chosen else 0
        self.exploded.setCurrentIndex(max(0, at))
        self.exploded.blockSignals(was)
        self.explode_box.setEnabled(bool(found))
        self._fill_steps(step)

    def _fill_steps(self, step: int = 0) -> None:
        name = self.exploded.currentData() or ""
        was = self.step.blockSignals(True)
        self.step.clear()
        self.step.addItem("All, pulled apart", 0)
        for n in self._explosions.get(name, []):
            self.step.addItem("Step %d" % n, n)
        at = self.step.findData(step) if step else 0
        self.step.setCurrentIndex(max(0, at))
        self.step.setEnabled(bool(name))
        self.arrows.setEnabled(bool(name))
        self.step.blockSignals(was)

    # -- keeping up -----------------------------------------------------------

    def choose_file(self, path: str) -> None:
        """Offer a file, from a folder, and pick it."""
        path = os.path.abspath(path)
        index = self.file.findData(path)
        if index < 0:
            self.file.addItem(os.path.basename(path), path)
            index = self.file.count() - 1
        self.file.setCurrentIndex(index)

    def _browse(self) -> None:
        start = self.doc.base_dir or self.controller.host.project_folder()
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Pick a part or assembly", start,
            "Parts and assemblies (%s);;%s;;%s;;All files (*)" % (
                fileformat.patterns(fileformat.PART, fileformat.ASSEMBLY),
                fileformat.type_filter(fileformat.PART),
                fileformat.type_filter(fileformat.ASSEMBLY)))
        if path:
            self.choose_file(path)

    def _model_changed(self) -> None:
        path = self.path()
        if path and not self._scale_chosen:
            self._set_scale(self.controller.fit_scale(path, self.sheet))
        # Flat Pattern only for a sheet metal part, as Inventor greys it
        sheet_metal = bool(path) and self.controller.is_sheet_metal(path)
        self.sheet_metal.setEnabled(sheet_metal)
        if not sheet_metal:
            self.folded.setChecked(True)
        self._fill_explosions(self.exploded.currentData() or "",
                              self.step.currentData() or 0)
        self.changed.emit()

    def _set_scale(self, value: float) -> None:
        was = self.scale.blockSignals(True)
        text = dwg.scale_text(value)
        index = self.scale.findText(text)
        if index >= 0:
            self.scale.setCurrentIndex(index)
        else:
            self.scale.setEditText(text)
        self.scale.blockSignals(was)

    def _scale_edited(self, _text: str) -> None:
        self._scale_chosen = True
        self.changed.emit()

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        # Enter is OK here as in any dialog, but OK is place_requested,
        # not accept, so it is wired by hand
        if event.key() in (QtCore.Qt.Key_Return, QtCore.Qt.Key_Enter):
            self.place_requested.emit()
            return
        super().keyPressEvent(event)


class PreviewProjections(QtCore.QObject):
    """Views worked out for a preview, in the background where possible.

    Hidden line removal on a big model takes seconds, and a preview that
    froze the window every time the cube was clicked would be worse than
    none.  So each is asked of a worker and shown when it comes back;
    until then the view shows as the box it will fill.

    A preview is a draft, as Inventor's is: worked out on the tessellation
    (hlr.project fast), rough round the curves and many times quicker on
    a big assembly.  The real lines are made once OK is pressed.
    """

    FAST = True

    ready = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._done: Dict[Any, hlr.Projection] = {}
        self._pending: Dict[Any, Any] = {}
        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(40)
        self._timer.timeout.connect(self._poll)
        self.library = None

    def get(self, path: str, direction, up,
            hidden: bool) -> Optional[hlr.Projection]:
        stamp = paramlink.stamp(path) if os.path.exists(path) else 0.0
        key = (os.path.abspath(path), stamp,
               tuple(round(float(c), 9) for c in direction),
               tuple(round(float(c), 9) for c in up), bool(hidden))
        if key not in self._done and key not in self._pending:
            self._start(key, path, direction, up, hidden)
        return self._done.get(key)

    @property
    def busy(self) -> bool:
        return bool(self._pending)

    def wait(self, seconds: float = 60.0) -> None:
        """Until every preview asked for is back.  For tests and shots."""
        import time
        end = time.monotonic() + seconds
        while self._pending and time.monotonic() < end:
            self._poll()
            QtWidgets.QApplication.processEvents()
            time.sleep(0.02)

    def _start(self, key, path, direction, up, hidden) -> None:
        from ..core import rules, workers

        helpers = workers.pool()
        if helpers is not None:
            try:
                self._pending[key] = helpers.submit(
                    "project", trusted=sorted(rules.trusted_paths()),
                    path=os.path.abspath(path), direction=list(direction),
                    up=list(up), hidden=bool(hidden), fast=self.FAST)
                self._timer.start()
                return
            except Exception:
                pass
        # no workers to hand it to: worked out here, now
        try:
            if self.library is None:
                from ..core.parts import PartLibrary
                self.library = PartLibrary()
            shape, _model = viewgen.load_model(path, self.library)
            self._done[key] = hlr.project(shape, tuple(direction), tuple(up),
                                          hidden=hidden, fast=self.FAST)
        except Exception as exc:
            self._done[key] = hlr.Projection(error=str(exc))

    def _poll(self) -> None:
        arrived = False
        for key, future in list(self._pending.items()):
            if not future.done():
                continue
            del self._pending[key]
            try:
                self._done[key] = hlr.Projection.from_dict(future.result())
            except Exception as exc:
                self._done[key] = hlr.Projection(error=str(exc))
            arrived = True
        if not self._pending:
            self._timer.stop()
        if arrived:
            self.ready.emit()

    def close(self) -> None:
        self._timer.stop()
        self._pending.clear()


PREVIEW = "#3d5a80"
PREVIEW_HIDDEN = "#8fa3ba"


class BaseViewSession(QtCore.QObject):
    """A base view and its projections, set up on the sheet before they are
    made, the way Inventor's Drawing View box works.

    The base view starts in the middle of the sheet, drawn, with the view
    cube beside it.  Clicking the cube points the view; dragging the view
    moves it, and its projections with it.  A click beside the view, above
    or below it adds a projection there, level or in line with it, and a
    click off a corner an isometric; each can be dragged along its line,
    an isometric anywhere, and a right-click on one drops it.  OK makes
    them all, Cancel or Esc none.
    """

    def __init__(self, controller: DrawingController, sheet: Sheet,
                 dialog: BaseViewDialog,
                 editing: Optional[View] = None) -> None:
        super().__init__(controller)
        self.controller = controller
        self.sheet = sheet
        self.dialog: Optional[BaseViewDialog] = dialog
        self.editing = editing
        self.setup = controller.setup_of(dialog.path())
        self._setup_path = dialog.path()
        self.direction, self.up = self.setup.orientation("front")
        self.x, self.y = self._middle()
        self.children: List[List[float]] = []
        # which view on the sheet each child is, 0 for one not made yet
        self.child_ids: List[int] = []
        # views on the sheet left out while their preview stands in
        self.hidden: set = set()
        if editing is not None:
            doc = controller.document
            pd, pu = controller.generator.orientation(doc, sheet, editing)
            self.direction = tuple(float(c) for c in pd)
            self.up = tuple(float(c) for c in pu)
            self.x, self.y = editing.x, editing.y
            for child in sheet.children_of(editing.id):
                if child.kind == PROJECTED:
                    self.children.append([child.x, child.y])
                    self.child_ids.append(child.id)
            self.hidden = {editing.id} | set(self.child_ids)
        self.cube = OrientationCube()
        self.cube.set_setup(self.setup)
        self.cube.set_view(self.direction, self.up)
        self.cursor: Optional[Tuple[float, float]] = None
        self.placed: List[int] = []
        self._press = None
        self._dragged = False
        # on the cursor until a click puts it down
        self.carried = False
        self._last_scale = dialog.scale_value()
        self._paths: Dict[int, Tuple[QtGui.QPainterPath,
                                     QtGui.QPainterPath]] = {}
        self.projections = PreviewProjections(self)
        self.projections.ready.connect(self._refresh)
        dialog.changed.connect(self._settings_changed)
        dialog.place_requested.connect(self.commit)
        dialog.finished.connect(self._dialog_closed)

    def _middle(self) -> Tuple[float, float]:
        doc = self.controller.document
        border = doc.borders.get(self.sheet.border) if doc else None
        width, height = self.sheet.extent()
        frame = (border.frame(width, height) if border
                 else (0.0, 0.0, width, height))
        return ((frame[0] + frame[2]) / 2.0, (frame[1] + frame[3]) / 2.0)

    # -- the views as they stand ----------------------------------------------

    def settings(self) -> Dict[str, Any]:
        return self.dialog.settings() if self.dialog is not None else {}

    def _scale(self) -> float:
        return float(self.settings().get("scale") or 1.0)

    def set_orientation(self, direction, up) -> None:
        """Point the base view; its projections turn with it."""
        self.direction = tuple(float(c) for c in direction)
        self.up = tuple(float(c) for c in up)
        self.cube.set_view(self.direction, self.up)
        self._refresh()

    def _child_view(self, cx: float, cy: float):
        doc = self.controller.document
        dx, dy = cx - self.x, cy - self.y
        if abs(dx) > 1e-6 and abs(dy) > 1e-6:
            direction, up = viewgen.iso_orientation(self.direction, self.up,
                                                    dx, dy)
            return direction, up, "Isometric", True
        direction, up = viewgen.projected_orientation(
            self.direction, self.up, dx, dy, doc.angle if doc else
            dwg.FIRST_ANGLE)
        name = viewgen.named_orientation(direction, self.setup)
        return (direction, up,
                hlr.ORIENTATION_LABELS.get(name, "Projected View"), False)

    def views(self) -> List[Dict[str, Any]]:
        """Every view being set up: where, which way, and its lines."""
        settings = self.settings()
        path = settings.get("path") or ""
        hidden = settings.get("display") == WITH_HIDDEN
        out = [{"key": "base", "x": self.x, "y": self.y,
                "direction": self.direction, "up": self.up,
                "hidden": hidden,
                "label": "%s (%s)" % (settings.get("name") or "Base View",
                                      dwg.scale_text(self._scale()))}]
        for i, (cx, cy) in enumerate(self.children):
            direction, up, label, diagonal = self._child_view(cx, cy)
            out.append({"key": i, "x": cx, "y": cy, "direction": direction,
                        "up": up, "hidden": hidden and not diagonal,
                        "label": label})
        for view in out:
            view["projection"] = (self.projections.get(
                path, view["direction"], view["up"], view["hidden"])
                if path else None)
        return out

    def _size(self, view: Dict[str, Any]) -> Tuple[float, float]:
        scale = self._scale()
        projection = view.get("projection")
        if projection is not None and projection.ok and projection.box:
            box = projection.box
            return ((box[2] - box[0]) * scale, (box[3] - box[1]) * scale)
        path = self.settings().get("path") or ""
        box = self.controller.model_box(path) if path else None
        if box is None:
            return (40.0, 30.0)
        across, upward = viewgen.outline(box, view["direction"], view["up"])
        return (across * scale, upward * scale)

    def _box(self, view: Dict[str, Any]):
        return _box_at((view["x"], view["y"]), self._size(view))

    def _view_at(self, point) -> Optional[Any]:
        if point is None:
            return None
        for view in reversed(self.views()):
            x0, y0, x1, y1 = self._box(view)
            if x0 - 2.0 <= point[0] <= x1 + 2.0 and \
                    y0 - 2.0 <= point[1] <= y1 + 2.0:
                return view["key"]
        return None

    def _spot(self, point):
        base = self.views()[0]
        return dwg.projected_spot((self.x, self.y), self._size(base), point)

    # -- the canvas asks ------------------------------------------------------

    def press(self, point, device: QtCore.QPointF) -> None:
        if self.carried:
            self.x, self.y = point[0], point[1]
            self.carried, self._press = False, None
            return
        element = self.cube.element_at(device)
        if element or self.cube.contains(device):
            # by the cube is the cube's: a click just off an arrow never
            # lands on the sheet behind
            view = self.cube.view_for(element) if element else None
            if view is not None:
                self.set_orientation(*view)
            self._press = None
            return
        self._press = (self._view_at(point), (point[0], point[1]),
                       (self.x, self.y), [list(c) for c in self.children])
        self._dragged = False

    def move(self, point, device: QtCore.QPointF, held: bool) -> None:
        self.cursor = (point[0], point[1])
        if self.carried:
            self.x, self.y = self.cursor
            return
        if self._press is not None and held:
            key, start, base_at, children_at = self._press
            dx, dy = point[0] - start[0], point[1] - start[1]
            if abs(dx) + abs(dy) > 1e-9:
                self._dragged = True
            if key == "base":
                self.x, self.y = base_at[0] + dx, base_at[1] + dy
                self.children = [[c[0] + dx, c[1] + dy] for c in children_at]
            elif isinstance(key, int) and key < len(self.children):
                cx, cy = children_at[key]
                level = abs(cy - base_at[1]) <= 1e-6
                in_line = abs(cx - base_at[0]) <= 1e-6
                if level:
                    self.children[key] = [cx + dx, cy]
                elif in_line:
                    self.children[key] = [cx, cy + dy]
                else:
                    self.children[key] = [cx + dx, cy + dy]
            return
        self.cube.hover = self.cube.element_at(device)

    def release(self, point, device: QtCore.QPointF) -> None:
        press, self._press = self._press, None
        if press is None or press[0] is not None or self._dragged:
            return
        spot = self._spot(point)
        if spot is not None:
            self.children.append([spot[0], spot[1]])
            self.child_ids.append(0)

    def right_click(self, point, device: QtCore.QPointF) -> bool:
        key = self._view_at(point)
        if isinstance(key, int) and key < len(self.children):
            del self.children[key]
            del self.child_ids[key]
        return True

    def cursor_shape(self, point, device: QtCore.QPointF):
        if self.carried:
            return QtCore.Qt.SizeAllCursor
        if self.cube.element_at(device):
            return QtCore.Qt.PointingHandCursor
        if self.cube.contains(device):
            return QtCore.Qt.ArrowCursor
        if self._view_at(point) is not None:
            return QtCore.Qt.SizeAllCursor
        return QtCore.Qt.CrossCursor

    # -- painting ---------------------------------------------------------------

    def paint(self, painter: QtGui.QPainter, layout) -> None:
        views = self.views()
        for view in views:
            self._paint_view(painter, layout, view)
        over = self._view_at(self.cursor)
        on_cube = (self.cursor is not None and self.cube.contains(
            QtCore.QPointF(*layout.to_device(*self.cursor))))
        if self.cursor is not None and over is None and self._press is None \
            and not on_cube:
            spot = self._spot(self.cursor)
            if spot is not None:
                direction, up, label, _diagonal = self._child_view(*spot)
                ghost = {"x": spot[0], "y": spot[1], "direction": direction,
                         "up": up, "projection": None}
                paint_boxes(painter, layout,
                            [(self._box(ghost), label)])
        # Off the view's top right corner, clear of where a side view or a
        # top view goes.  Measured from the model's whole size, which no
        # turn changes, not from the view as it is now: a cube that jumped
        # every time it was clicked would leave the cursor off the arrow
        # that was being clicked through the faces.
        reach_mm = self._radius()
        corner_x, corner_y = layout.to_device(self.x + reach_mm,
                                              self.y + reach_mm)
        canvas = self.controller.canvas
        self.cube.set_room(min(canvas.width(), canvas.height()))
        self.cube.near = on_cube
        reach = self.cube.reach
        # near the top of the window it cannot go up out of the way: beside
        # the view then, not over it
        aside = 0.6 if corner_y - reach * 0.6 >= reach else 1.0
        centre = QtCore.QPointF(
            max(reach, min(canvas.width() - reach, corner_x + reach * aside)),
            max(reach, min(canvas.height() - reach, corner_y - reach * 0.6)))
        self.cube.draw(painter, centre)

    def _radius(self) -> float:
        """Half the model's diagonal on the sheet: as big as any view of
        it can be, whichever way it is turned."""
        path = self.settings().get("path") or ""
        box = self.controller.model_box(path) if path else None
        if box is None:
            return 20.0
        diagonal = math.sqrt(sum((box[i + 3] - box[i]) ** 2
                                 for i in range(3)))
        return diagonal / 2.0 * self._scale()

    def _paint_view(self, painter: QtGui.QPainter, layout,
                    view: Dict[str, Any]) -> None:
        box = self._box(view)
        projection = view.get("projection")
        scale = self._scale()
        if projection is not None and projection.ok:
            visible, hidden = self._path_for(projection)
            s = layout.scale
            painter.save()
            painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
            painter.setTransform(QtGui.QTransform(
                scale * s, 0.0, 0.0, -scale * s,
                layout.offset_x + view["x"] * s,
                layout.offset_y + (layout.height - view["y"]) * s))
            painter.setBrush(QtCore.Qt.NoBrush)
            pen = QtGui.QPen(QtGui.QColor(PREVIEW), 1.3)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPath(visible)
            pen = QtGui.QPen(QtGui.QColor(PREVIEW_HIDDEN), 1.0,
                             QtCore.Qt.DashLine)
            pen.setCosmetic(True)
            painter.setPen(pen)
            painter.drawPath(hidden)
            painter.restore()
            label = view["label"]
        else:
            label = (view["label"] + "  (drawing...)" if projection is None
                     else view["label"])
        # the box it fills, faint, so it is plain it can be taken hold of
        paint_boxes(painter, layout, [(box, label)], faint=True)

    def _path_for(self, projection: hlr.Projection):
        held = self._paths.get(id(projection))
        if held is not None and held[0] is projection:
            return held[1], held[2]
        visible = QtGui.QPainterPath()
        hidden = QtGui.QPainterPath()
        for line in projection.lines:
            if len(line.points) < 2:
                continue
            path = hidden if line.kind == hlr.HIDDEN else visible
            first = line.points[0]
            path.moveTo(first[0], first[1])
            for x, y in line.points[1:]:
                path.lineTo(x, y)
        self._paths[id(projection)] = (projection, visible, hidden)
        return visible, hidden

    # -- keeping up, and ending ------------------------------------------------

    def _settings_changed(self) -> None:
        # a new scale spreads the projections out, or in, with it, so they
        # keep the gaps they were given instead of landing on each other
        scale = self._scale()
        if self._last_scale and abs(scale - self._last_scale) > 1e-12:
            ratio = scale / self._last_scale
            self.children = [[self.x + (c[0] - self.x) * ratio,
                              self.y + (c[1] - self.y) * ratio]
                             for c in self.children]
        self._last_scale = scale
        # another model, with a Front of its own: a view still on the old
        # one's Front moves to the new one's
        path = self.dialog.path() if self.dialog is not None else ""
        if path != self._setup_path:
            before = self.setup.orientation("front")
            self._setup_path = path
            self.setup = self.controller.setup_of(path)
            self.cube.set_setup(self.setup)
            if self.editing is None and all(
                    abs(self.direction[i] - before[0][i]) < 1e-9
                    for i in range(3)):
                self.direction, self.up = self.setup.orientation("front")
                self.cube.set_view(self.direction, self.up)
        self._refresh()

    def _refresh(self) -> None:
        self.controller.canvas.update()

    def commit(self) -> None:
        """OK: make the base view and its projections, as set up."""
        settings = self.settings()
        if not settings.get("path"):
            self.controller._complain(
                "Pick a part or assembly to draw first.")
            return
        if self.editing is not None:
            self.controller.apply_view_edit(
                self.editing, settings, self.direction, self.up, self.x,
                self.y, [tuple(c) for c in self.children], self.child_ids)
            self.controller.end_placement()
            return
        base = self.controller.create_views(
            settings, self.direction, self.up, self.x, self.y,
            [tuple(c) for c in self.children])
        if base is None:
            return
        self.placed = [base.id] + [v.id for v in
                                   self.sheet.children_of(base.id)]
        self.controller.end_placement()

    def cancel(self) -> None:
        self.controller.end_placement()

    def _dialog_closed(self, _result: int) -> None:
        # closed by its own Cancel or its X, not by OK
        if self.dialog is not None:
            self.dialog = None
            self.controller.end_placement()

    def close(self) -> None:
        dialog, self.dialog = self.dialog, None
        self.projections.close()
        if dialog is not None:
            dialog.close()


class TurnViewSession(BaseViewSession):
    """An isometric being turned: the view cube beside it, as a base view
    has, and its own small box.  Nothing round it can be placed or moved,
    and OK there turns it."""

    def __init__(self, controller: DrawingController, sheet: Sheet,
                 dialog: ViewDialog, view: View) -> None:
        QtCore.QObject.__init__(self, controller)
        doc = controller.document
        self.controller, self.sheet = controller, sheet
        self.dialog, self.editing = dialog, view
        model = doc.view_model(sheet, view)
        self._path = (model.ref.resolve(doc.base_dir) or ""
                      if model is not None and model.ref.path else "")
        self.setup = controller.setup_of(self._path)
        self.x, self.y = view.x, view.y
        self.children, self.child_ids, self.placed = [], [], []
        self.hidden = {view.id}
        self.cube = OrientationCube()
        self.cube.set_setup(self.setup)
        self.cursor = None
        self.carried = self._dragged = False
        self._press = None
        self._paths = {}
        self.projections = PreviewProjections(self)
        self.projections.ready.connect(self._refresh)
        direction, up = controller.generator.orientation(doc, sheet, view)
        super().set_orientation(direction, up)
        dialog.changed.connect(self._settings_changed)
        dialog.finished.connect(self._dialog_closed)

    def settings(self) -> Dict[str, Any]:
        if self.dialog is None:
            return {}
        return {"path": self._path, "scale": self.dialog.shown_scale(),
                "display": self.dialog.shown_style(),
                "name": self.editing.label}

    def set_orientation(self, direction, up) -> None:
        self.dialog.follows.setChecked(False)
        super().set_orientation(direction, up)

    def _settings_changed(self) -> None:
        if self.dialog.follows.isChecked():
            parent = self.sheet.view(self.editing.parent)
            pd, pu = self.controller.generator.orientation(
                self.controller.document, self.sheet, parent)
            super().set_orientation(*viewgen.iso_orientation(
                pd, pu, self.x - parent.x, self.y - parent.y))
        self._refresh()

    def _spot(self, point):
        return None

    def _view_at(self, point):
        return None

    def cursor_shape(self, point, device: QtCore.QPointF):
        return (QtCore.Qt.PointingHandCursor if self.cube.element_at(device)
                else QtCore.Qt.ArrowCursor)

    def _dialog_closed(self, result: int) -> None:
        dialog = self.dialog
        if dialog is None:
            return
        look = None if dialog.follows.isChecked() \
            else (self.direction, self.up)
        self.dialog = None
        self.controller.end_placement()
        if result == QtWidgets.QDialog.Accepted:
            self.controller.turn_view(dialog, self.editing, look)
        dialog.deleteLater()


class ViewPlacer:
    """Projections of a view on the sheet, placed with the cursor.

    Projected with a view picked: each click places one, level beside it a
    side view, in line above or below a top or bottom view, off a corner
    an isometric, each shown as the box it will fill before it is placed.
    A right-click or Esc ends it.
    """

    def __init__(self, controller: DrawingController, sheet: Sheet,
                 parent: int) -> None:
        self.controller = controller
        self.sheet = sheet
        self.parent = parent
        self.cursor: Optional[Tuple[float, float]] = None
        self.placed: List[int] = []

    def hover(self, point: Sequence[float]) -> None:
        self.cursor = (float(point[0]), float(point[1]))

    def click(self, point: Sequence[float]) -> None:
        self.hover(point)
        spot = self.spot()
        if spot is None:
            return
        view = self.controller.create_projected(self.parent, *spot[0])
        if view is not None:
            self.placed.append(view.id)

    # the canvas's side of it
    def press(self, point, device) -> None:
        self.click(point)

    def move(self, point, device, held: bool) -> None:
        self.hover(point)

    def release(self, point, device) -> None:
        pass

    def right_click(self, point, device) -> bool:
        return False

    def cursor_shape(self, point, device):
        return QtCore.Qt.CrossCursor

    def paint(self, painter: QtGui.QPainter, layout) -> None:
        paint_boxes(painter, layout, self.preview())

    def preview(self) -> List[Tuple[Tuple[float, float, float, float], str]]:
        """The box the next projection will fill, named."""
        spot = self.spot()
        if spot is None:
            return []
        (x, y), direction, up, label = spot
        return [(_box_at((x, y), self._child_size(direction, up)), label)]

    def spot(self):
        """Where the next projection goes, which way it looks, and its name.

        ((x, y), direction, up, label), or None over the parent itself.
        """
        doc = self.controller.document
        parent = self.sheet.view(self.parent) if self.parent else None
        if doc is None or parent is None or self.cursor is None:
            return None
        if parent.projection is not None and parent.projection.box:
            box = parent.projection.box
            size = (box[2] - box[0], box[3] - box[1])
        else:
            pd, pu = self.controller.generator.orientation(doc, self.sheet,
                                                           parent)
            size = self._child_size(pd, pu)
        spot = dwg.projected_spot((parent.x, parent.y), size, self.cursor)
        if spot is None:
            return None
        dx, dy = spot[0] - parent.x, spot[1] - parent.y
        pd, pu = self.controller.generator.orientation(doc, self.sheet, parent)
        if abs(dx) > 1e-6 and abs(dy) > 1e-6:
            direction, up = viewgen.iso_orientation(pd, pu, dx, dy)
            return (spot, direction, up, "Isometric")
        direction, up = viewgen.projected_orientation(pd, pu, dx, dy,
                                                      doc.angle)
        name = viewgen.named_orientation(
            direction, self.controller.setup_for(self.sheet, parent))
        return (spot, direction, up,
                hlr.ORIENTATION_LABELS.get(name, "Projected View"))

    def _child_size(self, direction, up):
        doc = self.controller.document
        parent = self.sheet.view(self.parent)
        model = doc.view_model(self.sheet, parent) if parent else None
        path = (model.ref.resolve(doc.base_dir)
                if model is not None and model.ref.path else None)
        box = self.controller.model_box(path) if path else None
        if box is None:
            return (40.0, 40.0)
        across, upward = viewgen.outline(box, direction, up)
        scale = doc.view_scale(self.sheet, parent)
        return (across * scale, upward * scale)

    def close(self) -> None:
        pass


class DimensionTool:
    """Inventor's General Dimension, on a drawing.

    Pick what to measure on a view, then click clear of it to place the
    dimension.  One line is its length; one circle its diameter, an arc
    its radius; two points the distance between them; a point and a line
    how far the point is from the line; two lines how far apart they are
    when they are parallel and the angle between them when they are not.
    A distance goes across the page or up it when it is placed above or
    beside what it measures, and along it anywhere else.  The tool stays
    on for the next one; Esc lets go of a half made one, and then of the
    tool, as does a right-click.
    """

    PICK_PIXELS = 8.0

    def __init__(self, controller: DrawingController, sheet: Sheet) -> None:
        self.controller = controller
        self.sheet = sheet
        self.picks: List[drawpick.Item] = []
        self.hot: Optional[drawpick.Item] = None
        self.cursor: Optional[Tuple[float, float]] = None
        self.placed: List[int] = []
        self._scale = 1.0

    # -- what is under the cursor --------------------------------------------

    def _tolerance(self) -> float:
        return self.PICK_PIXELS / max(self._scale, 1e-9)

    def _under(self, point) -> Optional[drawpick.Item]:
        only = self.picks[0].view if self.picks else None
        return drawpick.nearest(self.sheet, point, self._tolerance(),
                                only_view=only)

    def _local(self, point) -> Tuple[float, float]:
        view = self.sheet.view(self.picks[0].view) if self.picks else None
        if view is None:
            return (point[0], point[1])
        return (point[0] - view.x, point[1] - view.y)

    # -- the canvas asks ------------------------------------------------------

    def press(self, point, device) -> None:
        self._scale = self.controller.canvas.layout().scale
        item = self._under(point)
        ready = self.target(self._local(point)) if self.picks else None
        if len(self.picks) >= 2 or (ready is not None and item is None):
            if ready is not None:
                self.place(ready)
            return
        if item is None:
            return
        if any(item.same(p) for p in self.picks):
            return
        self.picks.append(item)
        self._say()

    def move(self, point, device, held: bool) -> None:
        self._scale = self.controller.canvas.layout().scale
        self.cursor = (point[0], point[1])
        self.hot = self._under(point) if len(self.picks) < 2 else None

    def release(self, point, device) -> None:
        pass

    def right_click(self, point, device) -> bool:
        if self.picks:
            self.picks = []
            self._say()
            return True
        return False

    def escape(self) -> bool:
        """Esc: let go of what is half picked; with nothing, the tool."""
        if self.picks:
            self.picks = []
            self._say()
            self.controller.canvas.update()
            return True
        return False

    def cursor_shape(self, point, device):
        return QtCore.Qt.CrossCursor

    def _say(self) -> None:
        host = self.controller.host
        host.status_message.setStyleSheet("")
        if not self.picks:
            host.status_message.setText(
                "Dimension: pick a line, a circle, or a point to measure "
                "from. Esc when done.")
        elif self.picks[0].kind == drawpick.POINT and len(self.picks) == 1:
            host.status_message.setText(
                "Dimension: now the point or line to measure to.")
        else:
            host.status_message.setText(
                "Dimension: click clear of it to place it, above or beside "
                "for across or up the page; or pick one more thing.")

    # -- what it would make ---------------------------------------------------

    def target(self, c) -> Optional[Annotation]:
        """The dimension the picks and the cursor make, not yet placed."""
        picks = self.picks
        if not picks:
            return None
        if len(picks) == 1:
            only = picks[0]
            if only.kind == drawpick.LINE:
                return self._distance(only.a, only.b, c)
            if only.kind == drawpick.CIRCLE:
                return self._radial(only, c)
            return None
        first, second = picks[0], picks[1]
        kinds = {first.kind, second.kind}
        # a circle measured to or from is measured at its centre
        a_pt = first.a if first.kind != drawpick.LINE else None
        b_pt = second.a if second.kind != drawpick.LINE else None
        if a_pt is not None and b_pt is not None:
            return self._distance(a_pt, b_pt, c)
        if kinds == {drawpick.LINE}:
            if drawpick.parallel(first, second):
                return self._to_line(first.a, second, c)
            return self._angle(first, second, c)
        line = first if first.kind == drawpick.LINE else second
        point = b_pt if first.kind == drawpick.LINE else a_pt
        return self._to_line(point, line, c)

    def _note(self, kind: str, points, offset, axis: str = "") -> Annotation:
        return Annotation(kind=kind, view=self.picks[0].view,
                          points=[[float(p[0]), float(p[1])] for p in points],
                          offset=[float(offset[0]), float(offset[1])],
                          axis=axis)

    def _distance(self, a, b, c, axis: str = "") -> Annotation:
        """From a to b: across the page, up it, or along, by where it is
        put, unless ``axis`` says which."""
        dx, dy = b[0] - a[0], b[1] - a[1]
        low_x, high_x = sorted((a[0], b[0]))
        low_y, high_y = sorted((a[1], b[1]))
        beside = c[0] < low_x or c[0] > high_x
        above = c[1] < low_y or c[1] > high_y
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        if axis == "x" or (not axis and (
                abs(dy) < 1e-6 or (above and not beside and abs(dx) > 1e-6))):
            return self._note(LINEAR, (a, b), (c[0] - mid[0], c[1] - a[1]),
                              "x")
        if axis == "y" or (not axis and (abs(dx) < 1e-6
                                         or (beside and not above))):
            return self._note(LINEAR, (a, b), (c[0] - a[0], c[1] - mid[1]),
                              "y")
        length = math.hypot(dx, dy)
        ux, uy = dx / length, dy / length
        push = (c[0] - a[0]) * -uy + (c[1] - a[1]) * ux
        along = (c[0] - mid[0]) * ux + (c[1] - mid[1]) * uy
        return self._note(dwg.ALIGNED, (a, b), (along, push), "aligned")

    def _to_line(self, point, line: drawpick.Item, c) -> Annotation:
        """How far a point, or a parallel line, is from a line, square on."""
        # to a line up the page it is measured across, from the line's own
        # end, so both ends are on the model and the dimension follows it
        axis = drawpick.axis_of(line)
        if axis == "y":
            return self._distance(point, line.a, c, axis="x")
        if axis == "x":
            return self._distance(point, line.a, c, axis="y")
        return self._distance(point, drawpick.foot(point, line.a, line.b), c)

    def _angle(self, first: drawpick.Item, second: drawpick.Item,
               c) -> Annotation:
        points = (first.a, first.b, second.a, second.b)
        found = dwg.between_lines(points, (1.0, 0.0))
        vertex = found[0] if found else first.a
        return self._note(ANGULAR, points,
                          (c[0] - vertex[0], c[1] - vertex[1]))

    def _radial(self, circle: drawpick.Item, c) -> Annotation:
        dx, dy = c[0] - circle.a[0], c[1] - circle.a[1]
        length = math.hypot(dx, dy) or 1.0
        rim = (circle.a[0] + dx / length * circle.radius,
               circle.a[1] + dy / length * circle.radius)
        kind = DIAMETER if circle.closed else RADIUS
        return self._note(kind, (circle.a, rim),
                          (c[0] - rim[0], c[1] - rim[1]))

    def place(self, note: Annotation) -> None:
        made = self.controller.place_dimension(self.sheet, note)
        if made is not None:
            self.placed.append(made.id)
        self.picks = []
        self.hot = None
        self._say()

    # -- painting ---------------------------------------------------------------

    def paint(self, painter: QtGui.QPainter, layout) -> None:
        from . import sheetpaint

        self._scale = layout.scale
        for item in self.picks:
            self._paint_item(painter, layout, item, "#3b82d6", 2.4)
        if self.hot is not None and not any(self.hot.same(p)
                                            for p in self.picks):
            self._paint_item(painter, layout, self.hot, "#e08a1e", 2.0)
        if self.picks and self.cursor is not None:
            note = self.target(self._local(self.cursor))
            if note is not None:
                doc = self.controller.document
                sheetpaint._annotation(painter, doc, self.sheet, note,
                                       layout, selected=True)

    def _paint_item(self, painter: QtGui.QPainter, layout,
                    item: drawpick.Item, colour: str, width: float) -> None:
        view = self.sheet.view(item.view)
        if view is None:
            return
        at = lambda p: QtCore.QPointF(*layout.to_device(  # noqa: E731
            view.x + p[0], view.y + p[1]))
        painter.save()
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        pen = QtGui.QPen(QtGui.QColor(colour), width)
        painter.setPen(pen)
        painter.setBrush(QtCore.Qt.NoBrush)
        if item.kind == drawpick.LINE:
            painter.drawLine(at(item.a), at(item.b))
        elif item.kind == drawpick.CIRCLE:
            r = item.radius * layout.scale
            painter.drawEllipse(at(item.a), r, r)
        else:
            painter.setBrush(QtGui.QColor(colour))
            painter.drawEllipse(at(item.a), 3.5, 3.5)
        painter.restore()

    def close(self) -> None:
        pass


def paint_boxes(painter: QtGui.QPainter, layout, boxes,
                faint: bool = False) -> None:
    """Boxes on the sheet, in sheet millimetres, each with its name under it:
    where a view will land, or the room a view being set up takes."""
    from . import sheetpaint

    colour = QtGui.QColor(sheetpaint.SELECTED)
    painter.save()
    for box, label in boxes:
        x0, y0 = layout.to_device(box[0], box[3])
        x1, y1 = layout.to_device(box[2], box[1])
        rect = QtCore.QRectF(QtCore.QPointF(x0, y0),
                             QtCore.QPointF(x1, y1)).normalized()
        pen = QtGui.QPen(colour, 1.0 if faint else 1.6, QtCore.Qt.DashLine)
        if faint:
            pen.setColor(QtGui.QColor("#a9b4c1"))
        painter.setPen(pen)
        fill = QtGui.QColor(colour)
        fill.setAlpha(0 if faint else 22)
        painter.setBrush(fill)
        painter.drawRect(rect)
        painter.setPen(colour)
        painter.drawText(rect.adjusted(-80, 0, 80, 18),
                         QtCore.Qt.AlignHCenter | QtCore.Qt.AlignBottom,
                         label)
    painter.restore()


def _box_at(centre: Sequence[float], size: Sequence[float]
            ) -> Tuple[float, float, float, float]:
    half_w, half_h = size[0] / 2.0, size[1] / 2.0
    return (centre[0] - half_w, centre[1] - half_h,
            centre[0] + half_w, centre[1] + half_h)


def _descendants(sheet: Sheet, view_id: int) -> List[View]:
    """Every view that comes from this one, however indirectly."""
    out: List[View] = []
    queue = [view_id]
    while queue:
        current = queue.pop()
        for child in sheet.children_of(current):
            out.append(child)
            queue.append(child.id)
    return out


class RevisionsDialog(QtWidgets.QDialog):
    """The drawing's revision history, as a table to edit, with Add
    Revision for the next one: dated today, and the drawing's REV with
    it."""

    COLUMNS = dwg.REVISION_COLUMNS

    def __init__(self, parent, doc, place=None) -> None:
        super().__init__(parent)
        self.doc = doc
        self.place = place
        self.changed = False
        self.setWindowTitle("Revision Table")
        self.resize(640, 380)
        layout = QtWidgets.QVBoxLayout(self)
        self.table = QtWidgets.QTableWidget(0, len(self.COLUMNS), self)
        self.table.setHorizontalHeaderLabels([h for _k, h, _w
                                              in self.COLUMNS])
        self.table.horizontalHeader().setStretchLastSection(False)
        self.table.horizontalHeader().setSectionResizeMode(
            1, QtWidgets.QHeaderView.Stretch)
        for row in doc.revisions:
            self._append(row)
        layout.addWidget(self.table)
        buttons = QtWidgets.QHBoxLayout()
        add = QtWidgets.QPushButton("Add Revision", self)
        add.clicked.connect(self.add_revision)
        remove = QtWidgets.QPushButton("Delete Row", self)
        remove.clicked.connect(self.delete_row)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        if place is not None:
            self._look(layout, place)
        bottom_row(self, layout, "Every sheet's table shows these rows, and "
                   "the title block's REV reads the newest")

    def _look(self, layout, place) -> None:
        """How this sheet's table shows them."""
        line = QtWidgets.QHBoxLayout()
        line.addWidget(QtWidgets.QLabel("Shows"))
        self.shows = {}
        for key, head, _w in self.COLUMNS:
            box = QtWidgets.QCheckBox(head.capitalize())
            box.setChecked(key in place.columns)
            self.shows[key] = box
            line.addWidget(box)
        line.addStretch(1)
        layout.addLayout(line)
        line = QtWidgets.QHBoxLayout()
        self.title = QtWidgets.QLineEdit(place.title)
        self.title.setPlaceholderText("None")
        self.wide = QtWidgets.QDoubleSpinBox()
        self.wide.setRange(20.0, 250.0)
        self.wide.setSuffix(" mm")
        self.wide.setValue(place.description)
        self.newest = QtWidgets.QCheckBox("Newest on top")
        self.newest.setChecked(place.newest_first)
        for name, widget in (("Title", self.title),
                             ("Description width", self.wide)):
            line.addWidget(QtWidgets.QLabel(name))
            line.addWidget(widget)
        line.addWidget(self.newest)
        layout.addLayout(line)

    def _append(self, row) -> None:
        index = self.table.rowCount()
        self.table.insertRow(index)
        for column, (key, _head, _w) in enumerate(self.COLUMNS):
            self.table.setItem(index, column, QtWidgets.QTableWidgetItem(
                str(getattr(row, key, ""))))

    def add_revision(self) -> None:
        last = ""
        if self.table.rowCount():
            item = self.table.item(self.table.rowCount() - 1, 0)
            last = item.text() if item is not None else ""
        import time
        self._append(dwg.RevisionRow(rev=dwg.next_revision(last),
                                     date=time.strftime("%Y-%m-%d")))
        self.changed = True
        self.table.setCurrentCell(self.table.rowCount() - 1, 1)

    def delete_row(self) -> None:
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.changed = True

    def rows(self):
        out = []
        for index in range(self.table.rowCount()):
            values = {}
            for column, (key, _head, _w) in enumerate(self.COLUMNS):
                item = self.table.item(index, column)
                values[key] = item.text().strip() if item is not None else ""
            out.append(dwg.RevisionRow(**values))
        return out

    def apply(self) -> None:
        """Write the table back: the drawing's history, and its REV the
        newest row's."""
        if self.place is not None:
            self.place.columns = [k for k, b in self.shows.items()
                                  if b.isChecked()] or ["rev", "description"]
            self.place.title = self.title.text().strip()
            self.place.description = self.wide.value()
            self.place.newest_first = self.newest.isChecked()
        self.doc.revisions = self.rows()
        if self.doc.revisions:
            self.doc.properties["Revision"] = self.doc.revisions[-1].rev
        self.doc.modified = True
