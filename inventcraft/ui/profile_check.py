"""Interactive profile check using the same rules as part_assist."""
import json

from PySide6 import QtCore, QtGui, QtWidgets as W

from ..core.sketch_review import inspect_profile, preview_joins


class ProfileView(W.QWidget):
    """Show the selected entity pair in context, with the gap marked."""
    def __init__(self, sketch):
        super().__init__()
        self.setMinimumSize(270, 230)
        self.bounds = sketch.bounds()
        self.paths = [(eid, sketch.entity_polyline(eid, 80))
                      for eid, e in sketch.entities.items() if not e.construction]
        self.issue = {}

    def paintEvent(self, event):
        paint = QtGui.QPainter(self)
        paint.setRenderHint(QtGui.QPainter.Antialiasing)
        paint.fillRect(self.rect(), QtGui.QColor("#172334"))
        x0, y0, x1, y1 = self.bounds
        scale = min((self.width() - 52) / max(x1 - x0, 1e-6),
                    (self.height() - 52) / max(y1 - y0, 1e-6))

        def point(x, y):
            return QtCore.QPointF(self.width() / 2 + scale * (x - (x0 + x1) / 2),
                                  self.height() / 2 - scale * (y - (y0 + y1) / 2))

        for eid, path in self.paths:
            selected = eid in self.issue.get("entities", [])
            color = "#62d9f9" if selected else "#d2dfeb"
            paint.setPen(QtGui.QPen(QtGui.QColor(color), 2.4 if selected else 1.3))
            paint.drawPolyline(QtGui.QPolygonF([point(*p) for p in path]))
        if "at" in self.issue:
            paint.setPen(QtGui.QPen(QtGui.QColor("#ffb447"), 2))
            paint.drawEllipse(point(*self.issue["at"]), 10, 10)
            if "to" in self.issue:
                paint.drawLine(point(*self.issue["at"]), point(*self.issue["to"]))
        paint.end()


class ProfileCheck(W.QDialog):
    def __init__(self, editor, parent=None):
        super().__init__(parent)
        self.editor = editor
        self.setWindowTitle("Check Sketch Profile")
        self.resize(770, 375)
        layout = W.QVBoxLayout(self)
        form = W.QFormLayout()
        self.tolerance = W.QDoubleSpinBox()
        self.tolerance.setDecimals(4)
        self.tolerance.setRange(0.0001, 1)
        self.tolerance.setSingleStep(0.05)
        self.tolerance.setValue(0.1)
        self.tolerance.setSuffix(" mm")
        form.addRow("Maximum gap", self.tolerance)
        layout.addLayout(form)
        self.table = W.QTreeWidget()
        self.table.setHeaderLabels(["Finding", "Entities", "Start (mm)", "Gap (mm)"])
        self.table.setRootIsDecorated(False)
        self.view = ProfileView(editor.sketch)
        body = W.QHBoxLayout()
        body.addWidget(self.table, 3)
        body.addWidget(self.view, 2)
        layout.addLayout(body)
        self.table.currentItemChanged.connect(self.highlight)
        self.message = W.QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        buttons = W.QDialogButtonBox(W.QDialogButtonBox.Cancel)
        self.apply = buttons.addButton("Join selected gaps", W.QDialogButtonBox.AcceptRole)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        layout.addWidget(buttons)
        self.table.itemChanged.connect(self.preview)
        self.tolerance.valueChanged.connect(self.refresh)
        self.refresh()

    def highlight(self, item, previous):
        self.view.issue = item.issue if item else {}
        self.view.update()

    def refresh(self):
        report = inspect_profile(self.editor.sketch, self.tolerance.value())
        self.table.clear()
        for row in report["issues"]:
            xy = "%.4f, %.4f" % tuple(row["at"]) if "at" in row else ""
            gap = "%.5g" % row["gap_mm"] if "gap_mm" in row else ""
            item = W.QTreeWidgetItem([row["kind"].capitalize(),
                                      ", ".join(map(str, row["entities"])), xy, gap])
            item.issue = row
            if "fix" in row:
                item.setData(0, QtCore.Qt.UserRole, row["fix"])
                item.setCheckState(0, QtCore.Qt.Unchecked)
            if "blocked" in row:
                item.setToolTip(0, row["blocked"])
            self.table.addTopLevelItem(item)
        for column in range(3):
            self.table.resizeColumnToContents(column)
            self.table.setColumnWidth(column, self.table.columnWidth(column) + 18)
        self.table.setCurrentItem(self.table.topLevelItem(0))
        self.preview()

    def preview(self):
        self.result = None
        self.apply.setEnabled(False)
        rows = [self.table.topLevelItem(i) for i in range(self.table.topLevelItemCount())]
        keys = [r.data(0, QtCore.Qt.UserRole) for r in rows
                if r.checkState(0) == QtCore.Qt.Checked]
        if not keys:
            self.message.setText("Select isolated gaps to preview coincident constraints. "
                                 "Open paths and crossings may be intentional." if rows else
                                 "No issues found in the checked line and arc ends, "
                                 "line crossings or duplicate lines and circles.")
            return
        scope = self.editor.params.scope() if self.editor.params else {}
        try:
            self.result, shift, after = preview_joins(
                self.editor.sketch, scope, self.tolerance.value(), keys)
        except ValueError as exc:
            self.message.setText(str(exc))
            return
        self.message.setText("Joins  %d   •   Largest point movement %.5g mm   •   "
                             "%d open ends remaining   •   %d DOF" %
                             (len(keys), shift, after["open_ends"], self.result.dof))
        self.apply.setEnabled(True)

    def accept(self):
        if self.result is None:
            return
        self.editor.begin_change()
        self.editor._restore(json.dumps(self.result.to_dict()))
        self.editor._commit_change()
        super().accept()
