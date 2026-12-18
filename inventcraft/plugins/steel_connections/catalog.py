"""Connection catalog and ordered member picker. Loaded only by the GUI command."""
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets as W
from inventcraft.core import plugins
from inventcraft.ui import frames_ui
from inventcraft.ui.plugins_ui import FieldsForm, run_builder
from . import fit

FAVORITES = "steel_connections/favorites"


class Catalog(frames_ui.PickingDialog):
    def __init__(self, host, builders):
        super().__init__(host)
        self.setWindowTitle("Steel Connections")
        self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
        self.original = self.doc
        self.entries = []
        self.keys = []
        self.settings = QtCore.QSettings()
        self.stars = set(self.settings.value(FAVORITES, [], type=list))
        self.search = W.QLineEdit()
        self.search.setPlaceholderText("Find a connection")
        self.categories = W.QComboBox()
        self.categories.addItems(["All connections", "Favorites"])
        for builder in reversed(builders):
            self.categories.addItem(builder.title)
            for style, name in builder.fields[0].choices:
                self.entries.append((builder, style, name))
        self.listing = W.QListWidget()
        self.listing.setMinimumWidth(166)
        self.preview = W.QLabel()
        self.preview.setFixedSize(336, 264)
        self.star = W.QPushButton()
        self.status = W.QLabel()
        self.status.setWordWrap(True)
        self.status.setFixedWidth(336)
        self.end = W.QComboBox()
        self.end.addItems(["Start", "End"])
        self.swap = W.QPushButton("Swap order")
        self.clear = W.QPushButton("Clear picks")
        self.apply = W.QPushButton("Fit to frame…")
        self.example = W.QPushButton("New example…")
        left, right = W.QVBoxLayout(), W.QVBoxLayout()
        for w in (self.search, self.categories, self.listing, self.star):
            left.addWidget(w)
        right.addWidget(self.preview)
        right.addWidget(self.status)
        row = W.QHBoxLayout()
        for w in (self.end, self.swap, self.clear):
            row.addWidget(w)
        right.addLayout(row)
        right.addWidget(self.apply)
        right.addWidget(self.example)
        layout = W.QHBoxLayout(self)
        layout.addLayout(left)
        layout.addLayout(right)
        self.categories.currentIndexChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.listing.currentRowChanged.connect(self.update_choice)
        self.star.clicked.connect(self.favorite)
        self.swap.clicked.connect(self.reverse)
        self.clear.clicked.connect(self.reset)
        self.example.clicked.connect(lambda: self.configure(False))
        self.apply.clicked.connect(lambda: self.configure(True))
        if self.doc is not None:
            self._member_segments()
        self._listen()
        self.refresh()

    def refresh(self):
        self.listing.clear()
        group = self.categories.currentText()
        text = self.search.text().lower()
        for i, (builder, style, title) in enumerate(self.entries):
            if group not in ("All connections", "Favorites", builder.title):
                continue
            if group == "Favorites" and style not in self.stars:
                continue
            if text not in (title+" "+builder.title+" "+style).lower():
                continue
            item = W.QListWidgetItem(title, self.listing)
            item.setData(QtCore.Qt.UserRole, i)
        self.listing.setCurrentRow(0)
        self.update_choice()

    def favorite(self):
        self.stars.symmetric_difference_update([self.style])
        self.settings.setValue(FAVORITES, sorted(self.stars))
        if self.categories.currentIndex() == 1:
            self.refresh()
        else:
            self.update_choice()

    def update_choice(self):
        item = self.listing.currentItem()
        self.count = 0
        self.preview.clear()
        self.star.setEnabled(bool(item))
        self.example.setEnabled(bool(item))
        if item:
            self.builder, self.style, title = self.entries[item.data(QtCore.Qt.UserRole)]
            self.count = fit.pick_count(self.builder.id.split(".")[-1], self.style)
            path = Path(__file__).parent/"previews"/(self.style+".png")
            self.preview.setPixmap(QtGui.QPixmap(str(path)).scaled(
                self.preview.size(), QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation))
            self.star.setText("Remove favorite" if self.style in self.stars else "Add favorite")
        self.keys = self.keys[:self.count]
        self.changed()

    def clicked(self, key, pos):
        if self.doc is not self.original:
            self.reject()
            return
        if not key or not self.count:
            return
        if key in self.keys:
            self.keys.remove(key)
        elif self.keys and self.keys[0][1] != key[1]:
            self.status.setText("Pick members in the same frame.")
            return
        elif len(self.keys) < self.count:
            self.keys.append(key)
        else:
            self.keys[-1] = key
        self.changed()

    def picked_keys(self):
        return self.keys

    def reverse(self):
        self.keys.reverse()
        self.changed()

    def reset(self):
        self.keys.clear()
        self.changed()

    def changed(self):
        self._redraw()
        self.swap.setVisible(self.count == 2)
        self.swap.setEnabled(len(self.keys) == 2)
        self.end.setVisible(self.count == 1)
        self.clear.setVisible(bool(self.count))
        self.apply.setEnabled(bool(self.count) and len(self.keys) == self.count)
        if not self.listing.currentItem():
            prompt = "No matching connections."
        elif not self.count:
            prompt = "Example assembly only. Choose a foot or beam detail to fit a frame."
        elif not self._lines:
            prompt = "Open a Frame Generator assembly to select members."
        elif self.count == 1:
            prompt = "Pick a member and choose its end."
        else:
            prompt = "Pick the main HEB column, then the secondary IPE beam."
        for label, key in zip(("Main", "Secondary"), self.keys):
            prompt += "  %s #%d." % (label, key[2])
        self.status.setText(prompt)

    def configure(self, install):
        fields = self.builder.fields[1:]
        if install:
            fields = [f for f in fields if f.key not in
                      ("beam", "column", "length", "post", "rise")]
        form = FieldsForm(self, self.listing.currentItem().text(), fields,
                          "Geometry only. Verify loads, fasteners and welds separately.")
        if not form.exec():
            return
        values = dict(form.values(), style=self.style)
        try:
            if not install:
                run_builder(self.host, self.builder.id, values)
                self.accept()
                return
            if self.doc is not self.original or not self.keys:
                raise ValueError("Reopen the catalog on the intended frame.")
            fid = self.keys[0][1]
            frame = frames_ui.load_frame(self.doc, fid)
            if not frame.path:
                raise ValueError("Save the frame first.")
            if frame is not self.doc and frame.modified:
                raise ValueError("Save the open frame before fitting.")
            plan = fit.plan(frame, self.builder, [k[2] for k in self.keys],
                            values, self.end.currentText().lower())
            made, _, cuts, shift = plan
            prompt = ("Add %d parts and %d assembly holes. Shorten secondary by "
                      "%.2f mm. This saves the frame. Placement is static. Continue?"
                      % (len(made["parts"]), len(cuts), -shift["amount"] if shift else 0))
            if W.QMessageBox.question(self, "Fit connection", prompt) != W.QMessageBox.Yes:
                return
            folder = plugins.unique_folder(frame.base_dir, made["name"])
            frames_ui.frame_step(self.doc, fid, new_folders=[folder])
            try:
                fit.apply(frame, *plan, folder)
            except Exception:
                self.doc.undo()
                self.host.assembly_ui.rebuild()
                raise
            frames_ui.frame_changed(self.host, frame)
            self.accept()
        except Exception as exc:
            W.QMessageBox.warning(self, "Steel Connections", str(exc))


def show(host, builders):
    old = getattr(host, "frame_dialog", None)
    if old is not None:
        try:
            if old.isVisible():
                old.reject()
        except RuntimeError:
            pass
    dialog = Catalog(host, builders)
    host.frame_dialog = dialog
    dialog.show()
    return dialog
