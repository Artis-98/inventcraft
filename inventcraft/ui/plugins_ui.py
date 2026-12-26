"""Plugins in the window: their buttons on the Plugins tab (or tabs of
their own), a builder's dialog made from its fields, commands run with a
Context, and Manage Plugins: what is installed, New Plugin, Reload,
trusting one of your own, the folder they go in and the guide."""
from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..plugin_api import BOOL, CHOICE, INTEGER, NUMBER, PLUGINS_TAB, Context

TAB_PREFIX = "Plugin: "


def _icon(name: str) -> QtGui.QIcon:
    """A plugin's own picture when it names a file, else one of ours."""
    if name and os.path.isfile(name):
        return QtGui.QIcon(name)
    from . import icons
    return icons.icon(name or "box", 26)


def logo(plugin) -> QtGui.QIcon:
    """A plugin's logo; for one that brings none, its initials on a
    colour worked out from its id, so no two look the same."""
    from . import icons, theme

    def plain(image) -> QtGui.QIcon:
        # the same in a picked row, not washed over with its colour
        icon = QtGui.QIcon(image)
        icon.addPixmap(image, QtGui.QIcon.Selected)
        return icon
    path = plugin.logo(theme.is_dark())
    if path.endswith(".png"):
        return plain(QtGui.QPixmap.fromImage(icons._tint_render(path)))
    if path:
        return plain(QtGui.QIcon(path).pixmap(128, 128))
    import hashlib
    seed = hashlib.sha1(plugin.id.encode("utf-8")).digest()
    size = 128
    image = QtGui.QPixmap(size, size)
    image.fill(QtCore.Qt.transparent)
    p = QtGui.QPainter(image)
    p.setRenderHint(QtGui.QPainter.Antialiasing)
    hue = seed[0] * 360 // 256
    p.setPen(QtCore.Qt.NoPen)
    p.setBrush(QtGui.QColor.fromHsv(hue, 150, 165))
    p.drawRoundedRect(QtCore.QRectF(6, 6, 116, 116), 26, 26)
    # a corner cut in a second colour: two plugins of the same initials
    # and a near hue still differ
    p.setClipRect(QtCore.QRectF(0, 0, size, size))
    band = QtGui.QPainterPath()
    band.addRoundedRect(QtCore.QRectF(6, 6, 116, 116), 26, 26)
    p.setClipPath(band)
    p.setBrush(QtGui.QColor.fromHsv((hue + 40 + seed[1] % 280) % 360, 130,
                                    215))
    k = 34 + seed[2] % 28
    p.drawPolygon(QtGui.QPolygonF([
        QtCore.QPointF(size - k * 1.6, size), QtCore.QPointF(size, size),
        QtCore.QPointF(size, size - k * 1.6)]))
    words = [w for w in plugin.name.replace("-", " ").replace(
        "_", " ").split() if w[:1].isalnum()]
    text = "".join(w[0] for w in words[:2]) if len(words) > 1 \
        else (words[0][:2] if words else "?")
    font = p.font()
    font.setPixelSize(56)
    font.setBold(True)
    p.setFont(font)
    p.setPen(QtGui.QColor("#ffffff"))
    p.drawText(QtCore.QRectF(6, 2, 116, 116), QtCore.Qt.AlignCenter,
               text.upper() if len(words) > 1 else text.capitalize())
    p.end()
    return plain(image)


def _item_icon(item) -> QtGui.QIcon:
    """A command's or builder's own icon, or its plugin's logo."""
    from ..core import plugins
    held = plugins.registry().plugins.get(item.plugin)
    if item.icon == "logo" and held is not None:
        return logo(held)
    return _icon(item.icon)


def _place(host, place: str):
    """(panel, button or None) of a place on our own ribbon that is on show
    in this workspace and at this level; None for one that is not."""
    from ..core import prefs as user_prefs, ribbon_places, workspaces
    where = ribbon_places.read(place) if place else None
    if where is None:
        return None
    title, name, wanted = where
    tab = host.ribbon.tab(title)
    panel = tab.panel(name) if tab is not None else None
    if panel is None:
        return None
    mine = user_prefs.prefs()

    def shown(at: str) -> bool:
        return workspaces.shows(mine.workspace, at, mine.workspace_changes,
                                mine.workspaces_own, mine.level)
    here = "%s/%s" % (title, name)
    if not (shown(title) and shown(here)):
        return None
    if not wanted:
        return panel, None
    from .ribbon import _LeftOut
    for button in panel.findChildren(QtWidgets.QToolButton):
        if isinstance(button, _LeftOut) and not button.from_plugin \
                and ribbon_places.slug(button.english()) == wanted:
            return (panel, button) if shown(
                "%s/%s" % (here, button.english())) else None
    return None


def _placed(host) -> Dict[str, bool]:
    from ..core import plugins
    reg = plugins.registry()
    return {item.id: _place(host, item.place) is not None
            for item in list(reg.builders.values())
            + list(reg.commands.values()) if item.place}


def places_changed(host) -> None:
    """Another workspace or level: a plugin's button goes to the Plugins
    tab when its own place is no longer on show, and back when it is."""
    before = getattr(host, "_plugin_places", None)
    if before is not None and before != _placed(host):
        build_tabs(host)


def _take_back(host) -> None:
    """Everything plugins put on our own panels taken off."""
    for panel, button, ours in getattr(host, "_plugin_buttons", []):
        if ours:
            panel.take_off(button)
        else:
            button.drop_entries()
    host._plugin_buttons = []


def build_tabs(host) -> None:
    """The Plugins tab and every tab plugins ask for, filled; called at
    start and again on Reload."""
    from ..core import plugins
    from .main_window import TAB_PLUGINS
    r = host.ribbon
    reg = plugins.registry()
    keys = {PLUGINS_TAB: TAB_PLUGINS}
    for title in reg.tabs():
        if title == PLUGINS_TAB:
            continue
        key = TAB_PREFIX + title
        if key not in r._tabs:
            r.add_tab(key, label=title)
        keys[title] = key
    host._plugin_tabs = [k for t, k in keys.items() if t != PLUGINS_TAB]
    for key in [TAB_PLUGINS] + [k for k in r._tabs
                                if k.startswith(TAB_PREFIX)]:
        r._tabs[key].clear_panels()
    _take_back(host)
    host._plugin_places = _placed(host)
    panels: Dict[tuple, Any] = {}
    touched = set()
    items = list(reg.builders.values()) + list(reg.commands.values())
    for item in items:
        builds = item.id in reg.builders
        run = (lambda _c=False, k=item.id, go=(
            open_builder if builds else run_command): go(host, k))
        at = _place(host, item.place)
        if at is not None:
            panel, under = at
            if under is not None:
                under.add_entry(item.id, _item_icon(item), item.title,
                                item.description, run)
                host._plugin_buttons.append((panel, under, False))
            else:
                button = panel.add_small("box", item.title,
                                         item.description)
                button.from_plugin = True
                button.setIcon(_item_icon(item))
                button.clicked.connect(run)
                button.set_compact(panel.compact)
                host._plugin_buttons.append((panel, button, True))
            touched.add(panel.parentWidget())
            continue
        tab = r._tabs[keys.get(item.tab, TAB_PLUGINS)]
        where = (tab.title, item.panel)
        if where not in panels:
            panels[where] = tab.add_panel(item.panel)
        title = item.title if len(item.title) < 12 else item.title.replace(
            " ", "\n", 1)
        button = panels[where].add_big("box", title, item.description)
        button.setIcon(_item_icon(item))
        button.clicked.connect(run)
    panel = r._tabs[TAB_PLUGINS].add_panel("Plugins")
    panel.add_big("library", "Manage\nPlugins",
                  "What is installed, New Plugin, Reload, trusting one of "
                  "your own, and the guide").clicked.connect(
        lambda: manage(host))
    for key in getattr(host, "_plugin_tabs", []):
        r._tabs[key].fit()
    r._tabs[TAB_PLUGINS].fit()
    for tab in touched:
        tab.fit()
    host._command_list = None           # Search commands finds them anew
    if hasattr(host, "status_trade"):   # user commands that are plugins'
        host._show_trade()


def reload_plugins(host) -> None:
    from ..core import plugins
    plugins.reload()
    build_tabs(host)
    host._sync_plugin_tabs()


# -------------------------------------------------------------- running

class WindowRunner:
    """A Context in the window: the open document, dialogs, the status
    bar."""

    def __init__(self, host) -> None:
        self.host = host

    def kind(self) -> str:
        h = self.host
        if getattr(h, "on_start_page", False):
            return ""
        if h.in_drawing:
            return "drawing"
        if h.in_assembly:
            return "assembly"
        return "part" if h.in_part else ""

    def path(self) -> str:
        doc = getattr(self.host, "active_document", None)
        return getattr(doc, "path", "") or ""

    def parameters(self) -> Dict[str, float]:
        doc = getattr(self.host, "active_document", None)
        try:
            return dict(doc.parameter_scope())
        except Exception:                               # noqa: BLE001
            return {}

    def build(self, steps, new: bool = False) -> str:
        from ..bridge import ops
        from ..bridge.workspace import Workspace
        host = self.host
        if new or self.kind() != "part":
            host.new_document(prompt=False)
        ws = Workspace()
        entry = ws.add(host.document, "part")
        result = ops.call(ws, "build", {"doc": entry.handle, "ops": steps})
        host.rebuild()
        try:
            host.viewport.fit_all()
        except Exception:                               # noqa: BLE001
            pass
        return result.get("summary", "")

    interactive = True

    def export(self, path: str, up: str = "", keep: bool = False) -> str:
        from ..core import plugins
        if self.kind() not in ("part", "assembly"):
            raise ValueError("open a part or an assembly first")
        return plugins.export_document(self.host.active_document, path, up,
                                       keep)

    def run_builder(self, builder: str, values) -> Any:
        return run_builder(self.host, builder, values)

    def ask(self, title, fields, given) -> Optional[Dict[str, Any]]:
        dlg = FieldsForm(self.host, title, fields, "")
        if dlg.exec() != QtWidgets.QDialog.Accepted:
            return None
        return dlg.values()

    def say(self, text: str) -> None:
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(text)


def ask_fields(host, title, fields, given=None
               ) -> Optional[Dict[str, Any]]:
    """A plugin's questions in a dialog; None when cancelled."""
    dlg = FieldsForm(host, title, fields, "")
    if dlg.exec() != QtWidgets.QDialog.Accepted:
        return None
    return dlg.values()


def _folder_for(host, name: str) -> str:
    from ..core import plugins
    base = ""
    try:
        base = host.project_folder()
    except Exception:                                   # noqa: BLE001
        base = ""
    if not base or not os.path.isdir(base):
        base = os.path.join(os.path.expanduser("~"), "Documents",
                            "InventCraft")
    return plugins.unique_folder(base, name)


def run_builder(host, builder_id: str, values: Dict[str, Any],
                folder: str = ""):
    """A part: built into the open part when it is empty, else a new
    one, as one undoable change.  An assembly: its parts and the
    assembly saved in a folder of their own, then opened."""
    from ..core import plugins
    builder = plugins.registry().builder(builder_id)
    made = builder.result(values)
    if isinstance(made, dict):
        from ..bridge.workspace import Workspace
        folder = folder or _folder_for(host, made.get("name") or
                                       builder.title)
        out = plugins.make_assembly(Workspace(), made, folder)
        host.open_path(out["path"])
        try:
            host.viewport.fit_all()
        except Exception:                               # noqa: BLE001
            pass
        host.status_message.setText("%s made: %d parts in %s" % (
            builder.title, len(out["parts"]), folder))
        return out
    doc = getattr(host, "document", None)
    runner = WindowRunner(host)
    fresh = not (getattr(host, "in_part", False) and doc is not None
                 and not getattr(doc, "features", None))
    summary = runner.build(made, new=fresh)
    host.status_message.setText("%s made: %s" % (
        builder.title, summary.split(" | ")[0]))
    return {"summary": summary}


def run_command(host, command_id: str):
    from ..core import plugins
    command = plugins.registry().command(command_id)
    try:
        return command.run(Context(WindowRunner(host)))
    except Exception as exc:                            # noqa: BLE001
        QtWidgets.QMessageBox.warning(host, command.title, "%s: %s" % (
            type(exc).__name__, exc))
        return None


# --------------------------------------------------------------- dialogs

class FieldsForm(QtWidgets.QDialog):
    """Questions from fields; OK when they are answered."""

    def __init__(self, host, title: str, fields, description: str = ""):
        super().__init__(host)
        self.host, self.fields = host, list(fields)
        self.setWindowTitle(title)
        layout = QtWidgets.QVBoxLayout(self)
        if description:
            note = QtWidgets.QLabel(description)
            note.setWordWrap(True)
            note.setProperty("hint", True)
            layout.addWidget(note)
        form = QtWidgets.QFormLayout()
        layout.addLayout(form)
        self.widgets: Dict[str, QtWidgets.QWidget] = {}
        for f in self.fields:
            if f.kind == BOOL:
                w = QtWidgets.QCheckBox()
                w.setChecked(bool(f.default))
            elif f.kind == CHOICE:
                w = QtWidgets.QComboBox()
                for c in f.choices:
                    value, label = (c if isinstance(c, (list, tuple))
                                    else (c, str(c)))
                    w.addItem(str(label), value)
                w.setCurrentIndex(max(0, w.findData(f.default)))
            elif f.kind == INTEGER:
                w = QtWidgets.QSpinBox()
                w.setRange(int(f.low if f.low is not None else -10 ** 6),
                           int(f.high if f.high is not None else 10 ** 6))
                w.setValue(int(f.default))
            elif f.kind == NUMBER:
                w = QtWidgets.QDoubleSpinBox()
                w.setDecimals(2)
                w.setRange(float(f.low if f.low is not None else -1e7),
                           float(f.high if f.high is not None else 1e7))
                w.setValue(float(f.default))
                if f.unit:
                    w.setSuffix(" " + f.unit)
            else:
                w = QtWidgets.QLineEdit(str(f.default))
            if f.tip:
                w.setToolTip(f.tip)
            form.addRow(f.label, w)
            self.widgets[f.key] = w
        self.message = QtWidgets.QLabel("")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.ok)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def values(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for f in self.fields:
            w = self.widgets[f.key]
            if isinstance(w, QtWidgets.QCheckBox):
                out[f.key] = w.isChecked()
            elif isinstance(w, QtWidgets.QComboBox):
                out[f.key] = w.currentData()
            elif isinstance(w, (QtWidgets.QSpinBox,
                                QtWidgets.QDoubleSpinBox)):
                out[f.key] = w.value()
            else:
                out[f.key] = w.text()
        return out

    def ok(self) -> None:
        self.accept()


class BuilderDialog(FieldsForm):
    """A builder's questions; OK builds."""

    def __init__(self, host, builder) -> None:
        super().__init__(host, builder.title, builder.fields,
                         builder.description)
        if os.path.isfile(builder.icon):
            self.setWindowIcon(QtGui.QIcon(builder.icon))
        self.builder = builder
        self.result_value = None

    def ok(self) -> None:
        self.build()

    def build(self) -> None:
        try:
            self.result_value = run_builder(self.host, self.builder.id,
                                            self.values())
        except Exception as exc:                        # noqa: BLE001
            self.message.setText(str(exc))
            return
        self.accept()


def open_builder(host, builder_id: str) -> BuilderDialog:
    from ..core import plugins
    dlg = BuilderDialog(host, plugins.registry().builder(builder_id))
    host._plugin_dialog = dlg
    dlg.show()
    return dlg


class ManageDialog(QtWidgets.QDialog):
    """Every plugin found: shipped or yours, loaded or why not."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.setWindowTitle("Manage Plugins")
        self.resize(900, 620)
        layout = QtWidgets.QVBoxLayout(self)
        note = QtWidgets.QLabel(
            "Plugins add builders, commands and file types for a kind of "
            "work. The ones built in start switched off: pick one and "
            "Switch On to use it. New Plugin writes a working one to start "
            "from; change its plugin.py and press Reload. Yours run Python "
            "on this computer, so one from anyone else waits until you "
            "trust it.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        layout.addWidget(note)
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setIconSize(QtCore.QSize(36, 36))
        from .theme import C
        self.table.setStyleSheet("QTableWidget::item:selected { color: %s; "
                                 "}" % C.text)
        self.table.verticalHeader().setDefaultSectionSize(44)
        self.table.setHorizontalHeaderLabels(["Plugin", "Version", "From",
                                              "Author", "State"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectRows)
        self.table.setEditTriggers(
            QtWidgets.QAbstractItemView.NoEditTriggers)
        layout.addWidget(self.table, 1)
        # the picked plugin: what it does, who made it, and whose work it
        # is built on, with their links
        self.details = QtWidgets.QTextBrowser()
        self.details.setOpenExternalLinks(True)
        self.details.setMinimumHeight(130)
        about = QtWidgets.QHBoxLayout()
        self.picture = QtWidgets.QLabel()
        self.picture.setFixedSize(104, 104)
        self.picture.setAlignment(QtCore.Qt.AlignCenter)
        about.addWidget(self.picture, 0, QtCore.Qt.AlignTop)
        about.addWidget(self.details, 1)
        layout.addLayout(about)
        self.table.currentCellChanged.connect(
            lambda *_a: self.show_details())
        row = QtWidgets.QHBoxLayout()
        self.switch_button = QtWidgets.QPushButton("Switch On")
        self.switch_button.clicked.connect(lambda _c=False: self.toggle())
        row.addWidget(self.switch_button)
        for text, slot in (("New Plugin...", self.new_plugin),
                           ("Reload", self.reload),
                           ("Trust and Load", self.trust),
                           ("Test", self.test),
                           ("Open Plugins Folder", self.open_folder),
                           ("Guide", self.show_guide)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _c=False, f=slot: f())
            row.addWidget(b)
        row.addStretch(1)
        close = QtWidgets.QPushButton("Close")
        close.clicked.connect(self.close)
        row.addWidget(close)
        layout.addLayout(row)
        self.fill()

    def fill(self) -> None:
        from ..core import plugins
        reg = plugins.registry()
        self.ids: List[str] = list(reg.plugins)
        self.table.setRowCount(len(self.ids))
        for r, pid in enumerate(self.ids):
            p = reg.plugins[pid]
            names = [reg.builders[b].title for b in p.builders] + [
                reg.commands[c].title for c in p.commands] + [
                "opens " + reg.formats[f].title for f in p.formats
                if f in reg.formats]
            state = ("off" if not p.on
                     else "on: %s" % ", ".join(names) if p.loaded
                     else p.error if p.error
                     else "waiting for you to trust it")
            for c, text in enumerate((p.name, p.version,
                                      "built in" if p.shipped else "yours",
                                      p.author, state)):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(p.description or p.folder)
                if c == 0:
                    item.setIcon(logo(p))
                self.table.setItem(r, c, item)
        self.table.resizeColumnsToContents()
        if self.ids and self.table.currentRow() < 0:
            self.table.setCurrentCell(0, 0)
        self.show_details()

    def show_details(self) -> str:
        """The picked plugin's description, author and credits."""
        import html
        from ..core import plugins
        r = self.table.currentRow()
        if r < 0 or r >= len(self.ids):
            self.details.setHtml("")
            return ""
        p = plugins.registry().plugins[self.ids[r]]
        self.switch_button.setText("Switch Off" if p.on else "Switch On")
        self.picture.setPixmap(logo(p).pixmap(96, 96))

        def link(text, url):
            text = html.escape(text)
            return '<a href="%s">%s</a>' % (html.escape(url), text) \
                if url.startswith(("https://", "http://")) else text

        parts = ["<b>%s</b> %s" % (html.escape(p.name),
                                   html.escape(p.version))]
        if p.description:
            parts.append(html.escape(p.description))
        from ..core import plugincheck
        parts.append(html.escape(plugincheck.standing(p)))
        if p.author or p.homepage:
            parts.append("By " + link(p.author or p.homepage,
                                      p.homepage))
        if p.credits:
            items = []
            for c in p.credits:
                line = link(c["name"], c["url"])
                if c["what"]:
                    line += ": " + html.escape(c["what"])
                if c["licence"]:
                    line += " (%s)" % html.escape(c["licence"])
                items.append("<li>%s</li>" % line)
            parts.append("Built on the work of:<ul>%s</ul>" % "".join(items))
        text = "<p>" + "</p><p>".join(parts[:-1] if p.credits else parts) \
            + "</p>" + (parts[-1] if p.credits else "")
        self.details.setHtml(text)
        return text

    def toggle(self) -> None:
        """The picked plugin switched on, or off."""
        from ..core import plugins
        r = self.table.currentRow()
        if r < 0:
            return
        p = plugins.registry().plugins[self.ids[r]]
        plugins.switch(p.id, not p.on)
        build_tabs(self.host)
        self.host._sync_plugin_tabs()
        self.fill()
        self.table.setCurrentCell(r, 0)
        self.show_details()
        self.host.status_message.setStyleSheet("")
        self.host.status_message.setText(
            "%s switched %s." % (p.name, "off" if p.on else "on"))

    def new_plugin(self, name: str = "") -> Optional[str]:
        from ..core import plugins
        if not name:
            name, ok = QtWidgets.QInputDialog.getText(
                self, "New Plugin", "What it is called (Gate Builder, say):")
            if not ok or not name.strip():
                return None
        try:
            made = plugins.create(name.strip(), trusted=True)
        except FileExistsError as exc:
            QtWidgets.QMessageBox.information(self, "New Plugin", str(exc))
            return None
        build_tabs(self.host)
        self.host._sync_plugin_tabs()
        self.fill()
        from .desktop import open_path
        open_path(made.folder)
        self.host.status_message.setText(
            "%s made: change plugin.py, then Reload." % made.name)
        return made.folder

    def reload(self) -> None:
        reload_plugins(self.host)
        self.fill()
        self.host.status_message.setText("Plugins reloaded.")

    def trust(self) -> None:
        from ..core import plugins
        r = self.table.currentRow()
        if r < 0:
            return
        p = plugins.registry().plugins[self.ids[r]]
        if p.shipped or p.loaded:
            return
        answer = QtWidgets.QMessageBox.question(
            self, "Trust %s" % p.name,
            "%s runs Python from\n%s\non this computer, with your rights. "
            "Trust it only if you know where it came from." % (
                p.name, p.folder))
        if answer != QtWidgets.QMessageBox.Yes:
            return
        plugins.trust(p.id)
        build_tabs(self.host)
        self.host._sync_plugin_tabs()
        self.fill()

    def test(self):
        """Every builder of the picked plugin run with its defaults, and
        the outcome kept with it (core/plugincheck.py)."""
        from ..core import plugincheck, plugins
        r = self.table.currentRow()
        if r < 0:
            return None
        p = plugins.registry().plugins[self.ids[r]]
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            report = plugincheck.check(p.id, progress=lambda text: (
                self.details.setPlainText("Trying %s..." % text),
                self.details.repaint()))
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if p.loaded:
            try:
                plugincheck.stamp(p, report)
            except OSError:
                pass        # one that ships, where programs are kept
        self.show_details()
        import html
        self.details.append("<p><b>%s</b></p><p>%s</p>" % (
            html.escape(report.summary()),
            "<br>".join(html.escape(k) for k in report.lines())))
        return report

    def open_folder(self) -> str:
        from ..core import plugins
        folder = plugins.user_folder()
        os.makedirs(folder, exist_ok=True)
        from .desktop import open_path
        open_path(folder)
        return folder

    def show_guide(self) -> QtWidgets.QDialog:
        from ..core import plugins
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle("Making a plugin")
        dlg.resize(720, 640)
        lay = QtWidgets.QVBoxLayout(dlg)
        view = QtWidgets.QTextBrowser()
        view.setMarkdown(plugins.guide())
        lay.addWidget(view)
        self._guide = dlg
        dlg.show()
        return dlg


def manage(host) -> ManageDialog:
    dlg = ManageDialog(host)
    host._plugin_dialog = dlg
    dlg.show()
    return dlg
