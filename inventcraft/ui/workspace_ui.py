"""The Workspace button on Fabricate and View, the User Commands panels,
and Customize: Inventor's own window for putting commands on the ribbon,
with the tabs and panels a workspace shows beside it."""
from __future__ import annotations

from typing import Any, Dict, List

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import prefs as user_prefs, workspaces
from . import icons
from .ribbon import (RibbonButton, RibbonPanel, RibbonSmallButton,
                     RibbonSplitButton)
from .theme import C


def _flat(text: str) -> str:
    return " ".join(text.split())


def catalogue(ribbon) -> Dict[str, Dict[str, Any]]:
    """Every command by a key that stays the same in any language and
    between releases: its tab, its panel and its English name."""
    out: Dict[str, Dict[str, Any]] = {}
    for tab_key, tab in ribbon._tabs.items():
        label = ribbon._buttons[tab_key].text()
        for panel in tab.panels:
            if panel.title in (workspaces.USER_PANEL, "Workspace"):
                continue
            for b in panel.findChildren(QtWidgets.QToolButton):
                where = {"button": b, "tab": tab_key, "tab_label": label,
                         "panel": panel.title}
                if isinstance(b, RibbonSplitButton):
                    for key, icon_name, head, sub, *_w in b.options:
                        out["%s|%s|#%s" % (tab_key, panel.title, key)] = \
                            dict(where, name=_flat("%s %s" % (head, sub)),
                                 icon=icons.icon(icon_name, 26), option=key,
                                 tip="%s - %s" % (head, sub))
                elif isinstance(b, (RibbonButton, RibbonSmallButton)):
                    name = _flat(b.command)
                    if name:
                        out["%s|%s|%s" % (tab_key, panel.title, name)] = \
                            dict(where, name=name, icon=b.icon(), option="",
                                 tip=b.toolTip())
    return out


class _Follow(QtCore.QObject):
    """A user command's button greyed whenever the command itself is."""

    def __init__(self, source, button, tab) -> None:
        super().__init__(button)
        self.source, self.button, self.tab = source, button, tab
        source.installEventFilter(self)
        self.match()
        if source.isCheckable() and button.isCheckable():
            button.setChecked(source.isChecked())
            source.toggled.connect(button.setChecked)

    def match(self) -> None:
        # up to its tab only: at the home page the whole ribbon is grey
        self.button.setEnabled(self.source.isEnabledTo(self.tab))

    def eventFilter(self, obj, event) -> bool:            # noqa: N802
        if event.type() == QtCore.QEvent.EnabledChange:
            self.match()
        return False


def fill_user_panels(win) -> None:
    """Each tab's User Commands panel made as this workspace has it."""
    mine = user_prefs.prefs()
    now = workspaces.current(mine.workspace, mine.workspaces_own)
    wanted = mine.workspace_commands.get(now, {})
    known = catalogue(win.ribbon) if wanted else {}
    for key, tab in win.ribbon._tabs.items():
        for panel in [p for p in tab.panels
                      if p.title == workspaces.USER_PANEL]:
            tab.panels.remove(panel)
            tab._layout.removeWidget(panel)
            panel.hide()
            panel.deleteLater()
        rows = [(r, known[r["command"]]) for r in wanted.get(key, ())
                if r["command"] in known]
        if rows:
            panel = tab.add_panel(workspaces.USER_PANEL)
            for row, found in rows:
                _add(win, panel, row, found)
        tab.fit()


def _add(win, panel: RibbonPanel, row: Dict[str, Any],
         found: Dict[str, Any]) -> None:
    source = found["button"]
    checkable = source.isCheckable() and not found["option"]
    make = panel.add_big if row["large"] else panel.add_small
    button = make("box", found["name"], found["tip"], checkable)
    button.setIcon(found["icon"])
    if not row["text"]:
        button.textless = True
        button.setToolButtonStyle(QtCore.Qt.ToolButtonIconOnly)
        if row["large"]:
            button.setMinimumWidth(38)
    _Follow(source, button, win.ribbon.tab(found["tab"]))

    def run(_checked=False):
        if checkable:
            button.setChecked(source.isChecked())
        run_command(win, found)
    button.clicked.connect(run)


def run_command(win, found: Dict[str, Any]) -> bool:
    """The command run where it lives, or why it cannot be here."""
    from .command_search import Command
    b = found["button"]
    why = win._command_usable(Command(
        found["name"], found["tab"], found["tab_label"], found["panel"],
        "", b, found["option"]))
    if why:
        win.status_message.setText("%s works %s." % (found["name"], why)
                                   if why != "not now" else
                                   "%s cannot be used just now."
                                   % found["name"])
        return False
    if found["option"]:
        b._pick(found["option"])
    else:
        b.click()
    return True


# ---------------------------------------------------- the Workspace button


def add_button(win, tab) -> None:
    panel = tab.add_panel("Workspace")
    button = panel.add_big(
        "box", "Workspace", "Which tools the ribbon shows: pick a trade's, "
        "or make your own with the commands you choose")
    button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
    menu = QtWidgets.QMenu(button)
    menu.aboutToShow.connect(lambda: fill_menu(win, menu))
    button.setMenu(menu)
    if not hasattr(win, "_workspace_buttons"):
        win._workspace_buttons = []
    win._workspace_buttons.append(button)


def show_current(win) -> None:
    mine = user_prefs.prefs()
    own = mine.workspaces_own
    now = workspaces.current(mine.workspace, own)
    for button in getattr(win, "_workspace_buttons", ()):
        button.setIcon(icons.icon(workspaces.icon(now, own), 26))
        button.setText(now)


def fill_menu(win, menu) -> None:
    """The workspaces as pictures, then New and Customize."""
    mine = user_prefs.prefs()
    own = mine.workspaces_own
    now = workspaces.current(mine.workspace, own)
    menu.clear()
    sheet = QtWidgets.QWidget()
    sheet.setStyleSheet(
        "QToolButton { border: 1px solid transparent; border-radius: 4px; "
        "padding: 6px 4px; color: %s; } QToolButton:hover { border-color: "
        "%s; } QToolButton:checked { background: %s; border-color: %s; }"
        % (C.text, C.border, C.accent_soft, C.accent))
    grid = QtWidgets.QGridLayout(sheet)
    grid.setContentsMargins(8, 8, 8, 6)
    grid.setSpacing(4)
    for i, name in enumerate(workspaces.names(own)):
        tile = QtWidgets.QToolButton()
        tile.setObjectName("WorkspaceTile")
        tile.setIcon(icons.icon(workspaces.icon(name, own), 40))
        tile.setIconSize(QtCore.QSize(40, 40))
        tile.setToolButtonStyle(QtCore.Qt.ToolButtonTextUnderIcon)
        tile.setText(name)
        tile.setToolTip(workspaces.describe(name, own))
        tile.setCheckable(True)
        tile.setChecked(name == now)
        tile.setFixedSize(124, 78)
        tile.clicked.connect(lambda _c=False, n=name: (
            menu.close(), win.set_trade(n)))
        grid.addWidget(tile, i // 3, i % 3)
    action = QtWidgets.QWidgetAction(menu)
    action.setDefaultWidget(sheet)
    menu.addAction(action)
    win._fill_levels(menu)
    menu.addSeparator()
    menu.addAction("New Workspace...").triggered.connect(
        lambda: new_workspace(win))
    menu.addAction("Customize...").triggered.connect(
        lambda: customize(win))


class NewDialog(QtWidgets.QDialog):
    """A name, a picture and which workspace it starts as."""

    def __init__(self, parent, name: str = "", icon: str = "",
                 rename: bool = False) -> None:
        super().__init__(parent)
        mine = user_prefs.prefs()
        own = mine.workspaces_own
        self.setWindowTitle("Workspace" if rename else "New Workspace")
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(name)
        self.name.setPlaceholderText("My tools")
        form.addRow("Name", self.name)
        self.like = QtWidgets.QComboBox()
        for n in workspaces.names(own):
            self.like.addItem(icons.icon(workspaces.icon(n, own), 20), n)
        self.like.setCurrentText(workspaces.current(mine.workspace, own))
        if not rename:
            form.addRow("Start from", self.like)
        self.icons = QtWidgets.QListWidget()
        self.icons.setViewMode(QtWidgets.QListView.IconMode)
        self.icons.setIconSize(QtCore.QSize(32, 32))
        self.icons.setGridSize(QtCore.QSize(44, 44))
        self.icons.setMovement(QtWidgets.QListView.Static)
        self.icons.setResizeMode(QtWidgets.QListView.Adjust)
        self.icons.setFixedSize(374, 146)
        for n in workspaces.OWN_ICONS:
            item = QtWidgets.QListWidgetItem(icons.icon(n, 32), "")
            item.setData(QtCore.Qt.UserRole, n)
            self.icons.addItem(item)
        self.icons.setCurrentRow(workspaces.OWN_ICONS.index(icon)
                                 if icon in workspaces.OWN_ICONS else 0)
        form.addRow("Icon", self.icons)
        self.said = QtWidgets.QLabel("")
        self.said.setStyleSheet("color: %s;" % C.warn)
        form.addRow(self.said)
        row = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok
            | QtWidgets.QDialogButtonBox.Cancel)
        row.accepted.connect(self.accept)
        row.rejected.connect(self.reject)
        form.addRow(row)
        self._others = {n: v for n, v in own.items()
                        if not rename or n != name}

    def icon_name(self) -> str:
        return self.icons.currentItem().data(QtCore.Qt.UserRole)

    def accept(self) -> None:
        why = workspaces.problem(self.name.text(), self._others)
        if why:
            self.said.setText(why)
            return
        super().accept()


def new_workspace(win, then_customize: bool = True) -> str:
    dialog = NewDialog(win)
    if not dialog.exec():
        return ""
    mine = user_prefs.prefs()
    name = workspaces.make(mine, dialog.name.text(), dialog.icon_name(),
                           dialog.like.currentText())
    win.set_trade(name)
    if then_customize:
        customize(win)
    return name


def customize(win) -> "Customize":
    held = getattr(win, "_customize", None)
    if held is None:
        held = win._customize = Customize(win)
    held.fill()
    held.show()
    held.raise_()
    return held


class Customize(QtWidgets.QDialog):
    """Inventor's Customize, Ribbon: commands on the left, the chosen tab's
    User Commands on the right, >> and << between.  What is changed is on
    the ribbon at once."""

    def __init__(self, win) -> None:
        super().__init__(win)
        self.win = win
        self.setWindowTitle("Customize")
        self.resize(820, 560)
        layout = QtWidgets.QVBoxLayout(self)

        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("Workspace"))
        self.which = QtWidgets.QComboBox()
        self.which.setMinimumWidth(200)
        self.which.textActivated.connect(self._pick)
        top.addWidget(self.which)
        self.buttons: Dict[str, QtWidgets.QPushButton] = {}
        for text, slot in (("New...", self.new), ("Edit...", self.edit),
                           ("Delete", self.delete)):
            b = QtWidgets.QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(lambda _c=False, f=slot: f())
            top.addWidget(b)
            self.buttons[text] = b
        top.addStretch(1)
        layout.addLayout(top)

        pages = self.pages = QtWidgets.QTabWidget()
        layout.addWidget(pages, 1)

        # -- the commands
        page = QtWidgets.QWidget()
        row = QtWidgets.QHBoxLayout(page)
        left = QtWidgets.QVBoxLayout()
        left.addWidget(QtWidgets.QLabel("Choose commands from"))
        self.source = QtWidgets.QComboBox()
        self.source.currentIndexChanged.connect(lambda _i: self._list())
        left.addWidget(self.source)
        self.search = QtWidgets.QLineEdit()
        self.search.setPlaceholderText("Search")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _t: self._list())
        left.addWidget(self.search)
        self.commands = QtWidgets.QListWidget()
        self.commands.setIconSize(QtCore.QSize(22, 22))
        self.commands.setSelectionMode(
            QtWidgets.QAbstractItemView.ExtendedSelection)
        self.commands.itemDoubleClicked.connect(lambda _i: self.add())
        left.addWidget(self.commands, 1)
        row.addLayout(left, 1)

        between = QtWidgets.QVBoxLayout()
        between.addStretch(1)
        for text, tip, slot in (
                (">>", "Add to the tab", self.add),
                ("<<", "Take off the tab", self.take),
                ("Up", "Further left on the panel", lambda: self.shift(-1)),
                ("Down", "Further right on the panel",
                 lambda: self.shift(1))):
            b = QtWidgets.QPushButton(text)
            b.setToolTip(tip)
            b.setAutoDefault(False)
            b.setFixedWidth(64)
            b.clicked.connect(lambda _c=False, f=slot: f())
            between.addWidget(b)
            self.buttons[text] = b
        between.addStretch(1)
        row.addLayout(between)

        right = QtWidgets.QVBoxLayout()
        right.addWidget(QtWidgets.QLabel("Choose tab to add commands to"))
        self.target = QtWidgets.QComboBox()
        self.target.currentIndexChanged.connect(lambda _i: self._chosen())
        right.addWidget(self.target)
        self.chosen = QtWidgets.QTreeWidget()
        self.chosen.setHeaderLabels(["Command", "Large", "Text"])
        self.chosen.setRootIsDecorated(False)
        self.chosen.setIconSize(QtCore.QSize(22, 22))
        head = self.chosen.header()
        head.setStretchLastSection(False)
        head.setSectionResizeMode(0, QtWidgets.QHeaderView.Stretch)
        for c in (1, 2):
            head.setSectionResizeMode(c, QtWidgets.QHeaderView.Fixed)
            head.resizeSection(c, 56)
        self.chosen.itemChanged.connect(self._ticked)
        self.chosen.itemDoubleClicked.connect(
            lambda _i, c: self.take() if c == 0 else None)
        right.addWidget(self.chosen, 1)
        row.addLayout(right, 1)
        pages.addTab(page, "Commands")

        # -- what shows
        self.places = QtWidgets.QTreeWidget()
        self.places.setHeaderHidden(True)
        self.places.itemChanged.connect(self._shown)
        pages.addTab(self.places, "Tabs and Panels")

        foot = QtWidgets.QHBoxLayout()
        self.reset = QtWidgets.QPushButton("Reset")
        self.reset.setToolTip("This workspace as it comes: every tab and "
                              "panel back, its User Commands taken off")
        self.reset.setAutoDefault(False)
        self.reset.clicked.connect(lambda _c=False: self._reset())
        foot.addWidget(self.reset)
        foot.addStretch(1)
        close = QtWidgets.QPushButton("Close")
        close.setAutoDefault(False)
        close.clicked.connect(self.close)
        foot.addWidget(close)
        layout.addLayout(foot)
        self._filling = False

    # -- what it shows

    @property
    def mine(self):
        return user_prefs.prefs()

    @property
    def name(self) -> str:
        return workspaces.current(self.mine.workspace,
                                  self.mine.workspaces_own)

    def fill(self) -> None:
        self._filling = True
        own = self.mine.workspaces_own
        ribbon = self.win.ribbon
        self.known = catalogue(ribbon)
        self.which.clear()
        for n in workspaces.names(own):
            self.which.addItem(icons.icon(workspaces.icon(n, own), 20), n)
        self.which.setCurrentText(self.name)
        for text in ("Edit...", "Delete"):
            self.buttons[text].setEnabled(self.name in own)
        source, target = self.source.currentData(), self.target.currentData()
        self.source.clear()
        self.source.addItem("All Commands", "")
        self.target.clear()
        used = {c["tab"] for c in self.known.values()}
        for key, button in ribbon._buttons.items():
            label = self._label(key)
            if key in used:
                self.source.addItem(label, key)
            self.target.addItem(label, key)
        self.source.setCurrentIndex(max(0, self.source.findData(source)))
        first = target or ribbon.current_tab()
        self.target.setCurrentIndex(max(0, self.target.findData(first)))
        self.places.clear()
        for key, tab in ribbon._tabs.items():
            top = self._place(self.places, self._label(key), key)
            for panel in tab.panels:
                if panel.title == workspaces.USER_PANEL:
                    continue
                self._place(top, panel.title, "%s/%s" % (key, panel.title))
        self._filling = False
        self._list()
        self._chosen()

    def _label(self, key: str) -> str:
        """The tab's words, told apart where two tabs read the same."""
        text = self.win.ribbon._buttons[key].text()
        same = [k for k, b in self.win.ribbon._buttons.items()
                if b.text() == text]
        if len(same) > 1 and key != text:
            return "%s (%s)" % (text, key)
        return text

    def _place(self, parent, text, place):
        item = QtWidgets.QTreeWidgetItem(parent, [text])
        item.setData(0, QtCore.Qt.UserRole, place)
        item.setCheckState(0, QtCore.Qt.Checked if workspaces.shows(
            self.name, place, self.mine.workspace_changes,
            self.mine.workspaces_own, self.mine.level) else QtCore.Qt.Unchecked)
        if place in workspaces.KEPT:
            item.setFlags(item.flags() & ~QtCore.Qt.ItemIsUserCheckable)
            item.setToolTip(0, "Always there")
        return item

    def _list(self) -> None:
        if self._filling:
            return
        self.commands.clear()
        want = self.source.currentData()
        words = self.search.text().lower().split()
        for key, c in self.known.items():
            if want and c["tab"] != want:
                continue
            text = ("%s %s %s" % (c["name"], c["tab_label"],
                                  c["panel"])).lower()
            if not all(w in text for w in words):
                continue
            item = QtWidgets.QListWidgetItem(c["icon"], c["name"])
            item.setData(QtCore.Qt.UserRole, key)
            item.setToolTip("%s > %s\n%s" % (c["tab_label"], c["panel"],
                                             c["tip"]))
            self.commands.addItem(item)

    def rows(self) -> List[Dict[str, Any]]:
        return self.mine.workspace_commands.get(self.name, {}).get(
            self.target.currentData(), [])

    def _chosen(self, pick: int = -1) -> None:
        if self._filling:
            return
        self._filling = True
        self.chosen.clear()
        for r in self.rows():
            c = self.known.get(r["command"])
            item = QtWidgets.QTreeWidgetItem(
                self.chosen, [c["name"] if c else
                              r["command"].split("|")[-1] + " (not here now)"
                              ])
            if c:
                item.setIcon(0, c["icon"])
            item.setCheckState(1, QtCore.Qt.Checked if r["large"]
                               else QtCore.Qt.Unchecked)
            item.setCheckState(2, QtCore.Qt.Checked if r["text"]
                               else QtCore.Qt.Unchecked)
        if 0 <= pick < self.chosen.topLevelItemCount():
            self.chosen.setCurrentItem(self.chosen.topLevelItem(pick))
        self._filling = False

    # -- what it does

    def _keep(self, rows: List[Dict[str, Any]]) -> None:
        held = self.mine.workspace_commands
        tabs = held.setdefault(self.name, {})
        tab = self.target.currentData()
        if rows:
            tabs[tab] = rows
        else:
            tabs.pop(tab, None)
        if not tabs:
            held.pop(self.name, None)
        self.win._keep_prefs(self.mine)
        fill_user_panels(self.win)

    def add(self) -> None:
        rows = list(self.rows())
        have = {r["command"] for r in rows}
        for item in self.commands.selectedItems():
            key = item.data(QtCore.Qt.UserRole)
            if key not in have:
                rows.append({"command": key, "large": True, "text": True})
        self._keep(rows)
        self._chosen(len(rows) - 1)

    def take(self) -> None:
        at = self.chosen.indexOfTopLevelItem(self.chosen.currentItem()) \
            if self.chosen.currentItem() else -1
        rows = list(self.rows())
        if 0 <= at < len(rows):
            del rows[at]
            self._keep(rows)
            self._chosen(min(at, len(rows) - 1))

    def shift(self, by: int) -> None:
        at = self.chosen.indexOfTopLevelItem(self.chosen.currentItem()) \
            if self.chosen.currentItem() else -1
        rows = list(self.rows())
        if 0 <= at < len(rows) and 0 <= at + by < len(rows):
            rows.insert(at + by, rows.pop(at))
            self._keep(rows)
            self._chosen(at + by)

    def _ticked(self, item, column: int) -> None:
        if self._filling or column == 0:
            return
        rows = [dict(r) for r in self.rows()]
        at = self.chosen.indexOfTopLevelItem(item)
        rows[at]["large" if column == 1 else "text"] = \
            item.checkState(column) == QtCore.Qt.Checked
        self._keep(rows)

    def _shown(self, item, _column: int) -> None:
        if self._filling:
            return
        # not filled again from under the box being ticked
        self._filling = True
        self.win.show_place(item.data(0, QtCore.Qt.UserRole),
                            item.checkState(0) == QtCore.Qt.Checked)
        self._filling = False

    def _pick(self, name: str) -> None:
        self.win.set_trade(name)

    def _reset(self) -> None:
        self.win.reset_trade()
        self.fill()

    def new(self) -> None:
        if new_workspace(self.win, then_customize=False):
            self.fill()

    def edit(self) -> None:
        name, own = self.name, self.mine.workspaces_own
        if name not in own:
            return
        dialog = NewDialog(self, name, own[name]["icon"], rename=True)
        if dialog.exec():
            new = workspaces.rename(self.mine, name, dialog.name.text())
            self.mine.workspaces_own[new]["icon"] = dialog.icon_name()
            self.win.set_trade(new)

    def delete(self) -> None:
        name = self.name
        if name not in self.mine.workspaces_own:
            return
        if QtWidgets.QMessageBox.question(
                self, "Delete Workspace", "Delete %s? The commands "
                "themselves stay in InventCraft." % name) \
                != QtWidgets.QMessageBox.Yes:
            return
        workspaces.remove(self.mine, name)
        self.win.set_trade(self.mine.workspace)
