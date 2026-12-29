"""Telling somebody there is a new InventCraft, and putting it there if they want it.

A banner rather than a dialog.  An update is never urgent enough to take
the window away from somebody in the middle of a sketch, and a modal box
that appears while you are working is the reason people turn update checks
off.  The banner sits under the ribbon, says what is available, and waits.

Everything slow happens on a worker thread.  The check is a network round
trip and the download can be hundreds of megabytes on a dependency bump;
neither belongs on the thread that is drawing the application.
"""

from __future__ import annotations

import sys
from typing import Optional

from PySide6 import QtCore, QtGui, QtWidgets

from .. import __version__
from ..core import swap, update
from . import icons
from .theme import C

SETTINGS_FEED = "update/feed"
SETTINGS_ENABLED = "update/check_on_start"
SETTINGS_SKIPPED = "update/skipped_version"
SETTINGS_LAST = "update/last_check"

# Every start asks (the feed is one small signed file, fetched off the main
# thread); a copy left open for days asks again this often.
CHECK_INTERVAL = 6 * 60 * 60

# where a copy that cannot replace itself gets the new version by hand
RELEASE_PAGE = "https://github.com/Artis-98/inventcraft/releases/tag/v%s"


class Worker(QtCore.QThread):
    """One job, off the main thread, reporting back by signal."""

    found = QtCore.Signal(object)          # Release
    planned = QtCore.Signal(object, object)   # Release, Plan
    staged = QtCore.Signal(object)         # Plan
    progress = QtCore.Signal(int, int)
    failed = QtCore.Signal(str)

    def __init__(self, parent, job: str, feed: str = "",
                 release=None, plan=None, platform: str = "") -> None:
        super().__init__(parent)
        self.job = job
        self.feed = feed or update.DEFAULT_FEED
        self.release = release
        self.plan = plan
        self.platform = platform
        self._cancelled = False

    def cancel(self) -> None:
        self._cancelled = True

    def run(self) -> None:
        try:
            if self.job == "check":
                self._check()
            elif self.job == "download":
                self._download()
        except update.UpdateError as exc:
            self.failed.emit(str(exc))
        except Exception as exc:                      # noqa: BLE001
            # A worker thread that dies silently leaves a banner spinning
            # for ever, so anything unexpected is reported too.
            self.failed.emit("the update check failed: %s" % exc)

    def _check(self) -> None:
        release = update.check(self.feed, platform=self.platform)
        if not release.newer:
            self.found.emit(None)
            return
        self.found.emit(release)

    def _download(self) -> None:
        import json

        if self.release.package:
            # Linux: one archive, and what changed is only known once it
            # is unpacked
            self.planned.emit(self.release, None)
            plan = update.download_package(self.release,
                                           update.install_dir(),
                                           progress=self._tick)
            self.staged.emit(plan)
            return
        raw = update.fetch_signed(self.release.base, self.release.manifest)
        manifest = json.loads(raw.decode("utf-8"))
        plan = update.plan_for(manifest, update.install_dir(),
                               self.release.version)
        self.planned.emit(self.release, plan)
        if plan.empty:
            self.staged.emit(plan)
            return
        update.download(plan, self.release, progress=self._tick)
        self.staged.emit(plan)

    def _tick(self, done: int, total: int) -> bool:
        self.progress.emit(done, total)
        return not self._cancelled


class UpdateBanner(QtWidgets.QFrame):
    """The strip that appears when there is something to say."""

    apply_requested = QtCore.Signal()
    download_requested = QtCore.Signal()
    page_requested = QtCore.Signal()
    dismissed = QtCore.Signal()
    skip_requested = QtCore.Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("UpdateBanner")
        self.setVisible(False)
        self.setStyleSheet(
            "#UpdateBanner { background: %s; border-bottom: 1px solid %s; }"
            % (C.panel_alt, C.accent))

        row = QtWidgets.QHBoxLayout(self)
        row.setContentsMargins(12, 7, 10, 7)
        row.setSpacing(10)

        self.mark = QtWidgets.QLabel()
        self.mark.setPixmap(icons.brand_pixmap(18,
                                               self.devicePixelRatioF()))
        self.mark.setStyleSheet("background: transparent;")
        row.addWidget(self.mark)

        self.message = QtWidgets.QLabel("")
        self.message.setStyleSheet("background: transparent; color: %s;"
                                   % C.text)
        row.addWidget(self.message, 1)

        self.bar = QtWidgets.QProgressBar()
        self.bar.setFixedWidth(150)
        self.bar.setTextVisible(False)
        self.bar.setVisible(False)
        row.addWidget(self.bar)

        self.notes_button = QtWidgets.QPushButton("What's New")
        self.notes_button.setVisible(False)
        row.addWidget(self.notes_button)

        self.action = QtWidgets.QPushButton("Update")
        self.action.setProperty("primary", True)
        self.action.clicked.connect(self._acted)
        row.addWidget(self.action)

        self.skip = QtWidgets.QPushButton("Skip")
        self.skip.setToolTip("Do not offer this version again")
        self.skip.clicked.connect(self.skip_requested.emit)
        row.addWidget(self.skip)

        close = QtWidgets.QToolButton()
        close.setText("✕")
        close.setCursor(QtCore.Qt.PointingHandCursor)
        close.setStyleSheet(
            "QToolButton { background: transparent; border: none;"
            " color: %s; font-size: 13px; padding: 2px 4px; }"
            "QToolButton:hover { color: %s; }" % (C.text_dim, C.text))
        close.clicked.connect(self._closed)
        row.addWidget(close)

        self._mode = "offer"

    # ----------------------------------------------------------- appearance

    def offer(self, version: str, notes: str = "", why: str = "") -> None:
        """``why`` this copy cannot put the version in by itself: then the
        button opens the page it is downloaded from."""
        self._mode = "page" if why else "offer"
        self.message.setText(
            "InventCraft %s is available.  You are on %s." % (version, __version__))
        self.action.setText("Download" if why else "Update")
        self.action.setToolTip("Opens the page of this version" if why
                               else "")
        self.action.setEnabled(True)
        self.action.setVisible(True)
        self.skip.setVisible(True)
        self.bar.setVisible(False)
        self.notes_button.setVisible(bool(notes))
        self.setVisible(True)

    def working(self, text: str, done: int = 0, total: int = 0) -> None:
        self._mode = "working"
        self.message.setText(text)
        self.action.setVisible(False)
        self.skip.setVisible(False)
        self.notes_button.setVisible(False)
        self.bar.setVisible(True)
        self.bar.setRange(0, total or 0)
        self.bar.setValue(done)
        self.setVisible(True)

    def ready(self, version: str) -> None:
        self._mode = "ready"
        self.message.setText(
            "InventCraft %s is ready.  Restart to finish." % version)
        self.action.setText("Restart Now")
        self.action.setToolTip("")
        self.action.setEnabled(True)
        self.action.setVisible(True)
        self.skip.setVisible(False)
        self.bar.setVisible(False)
        self.notes_button.setVisible(False)
        self.setVisible(True)

    def problem(self, text: str) -> None:
        self._mode = "problem"
        self.message.setText(text)
        self.action.setVisible(False)
        self.skip.setVisible(False)
        self.bar.setVisible(False)
        self.notes_button.setVisible(False)
        self.setVisible(True)

    # -------------------------------------------------------------- signals

    def _acted(self) -> None:
        if self._mode == "ready":
            self.apply_requested.emit()
        elif self._mode == "page":
            self.page_requested.emit()
        else:
            self.download_requested.emit()

    def _closed(self) -> None:
        self.setVisible(False)
        self.dismissed.emit()


class UpdateController(QtCore.QObject):
    """Drives the check, the download and the restart."""

    def __init__(self, host) -> None:
        super().__init__(host)
        self.host = host
        self.banner = UpdateBanner(host)
        self.settings = QtCore.QSettings()
        self.release = None
        self.plan = None
        self.worker: Optional[Worker] = None
        # a copy left open for days still hears about a new version
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(CHECK_INTERVAL * 1000)
        self.timer.timeout.connect(self._periodic)

        self.banner.download_requested.connect(self.start_download)
        self.banner.apply_requested.connect(self.restart_now)
        self.banner.page_requested.connect(self.open_page)
        self.banner.skip_requested.connect(self.skip_this)
        self.banner.notes_button.clicked.connect(self.show_notes)

    # ------------------------------------------------------------- settings

    @property
    def feed(self) -> str:
        return str(self.settings.value(SETTINGS_FEED, update.DEFAULT_FEED))

    @property
    def enabled(self) -> bool:
        value = self.settings.value(SETTINGS_ENABLED, True)
        return value in (True, "true", "True", 1, "1")

    def set_enabled(self, on: bool) -> None:
        self.settings.setValue(SETTINGS_ENABLED, bool(on))

    # ---------------------------------------------------------------- start

    def on_start(self) -> None:
        """Called once the window is up.

        A staged update outranks a check: if one is sitting there waiting,
        saying so is more useful than going and asking about a newer one.
        This is also what recovers a swap that did not finish, because the
        staging folder is still there and everything in it was verified
        before it was written.
        """
        waiting = update.pending()
        if waiting:
            self.banner.ready(waiting)
            return
        if not self.enabled:
            return
        self.timer.start()
        self.check(quiet=True)

    def _periodic(self) -> None:
        """The check again while the window stays open, unless one is
        already offered, downloading or waiting for a restart: the banner
        showing it must not be cleared by a check finding nothing new."""
        if not self.enabled or self.release is not None \
            or update.pending():
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self.check(quiet=True)

    def _due(self) -> bool:
        import time
        try:
            last = float(self.settings.value(SETTINGS_LAST, 0) or 0)
        except (TypeError, ValueError):
            last = 0.0
        return (time.time() - last) > CHECK_INTERVAL

    # ---------------------------------------------------------------- check

    def check(self, quiet: bool = False) -> None:
        """Ask the feed what is out there.

        ``quiet`` is the automatic check on start-up: it says nothing when
        there is nothing to say.  Asked for from the menu it reports either
        way, because silence in answer to a direct question reads as a
        failure.

        A copy that cannot replace itself (run from source, on a Mac, in a
        folder it may not write to) is told of a new version all the same,
        with the page to get it from.
        """
        if self.worker is not None and self.worker.isRunning():
            return

        import time
        self.settings.setValue(SETTINGS_LAST, time.time())
        if not quiet:
            self.banner.working("Checking for updates...")

        # such a copy goes by the version the feed is about, whatever there
        # is of it to download for this system
        allowed, _why = update.can_update()
        self.worker = Worker(self, "check", self.feed,
                             platform="" if allowed else "files")
        self.worker.found.connect(lambda r: self._found(r, quiet))
        self.worker.failed.connect(lambda m: self._failed(m, quiet))
        self.worker.start()

    def _found(self, release, quiet: bool) -> None:
        if release is None:
            if quiet:
                self.banner.setVisible(False)
            else:
                self.banner.problem("InventCraft %s is the newest version."
                                    % __version__)
                QtCore.QTimer.singleShot(
                    6000, lambda: self.banner.setVisible(False))
            return
        if quiet and str(self.settings.value(SETTINGS_SKIPPED, "")) \
                == release.version:
            self.banner.setVisible(False)
            return
        self.release = release
        allowed, why = update.can_update()
        if sys.platform == "win32" and update.frozen() and release.needs_reinstall:
            from .winassoc import has_uninstaller
            if not has_uninstaller():
                self.banner.problem(
                    "This portable copy cannot patch to %s. Download "
                    "InventCraft-%s-windows-x64.tar.xz from ic.iiteg.com."
                    % (release.version, release.version))
                return
        if not allowed:
            self.banner.offer(release.version, release.notes, why)
            return
        if release.needs_reinstall:
            self.banner.problem(
                "InventCraft %s is available, but it is too big a jump to patch.  "
                "Download the installer from ic.iiteg.com." % release.version)
            return
        self.banner.offer(release.version, release.notes)

    def _failed(self, message: str, quiet: bool) -> None:
        if quiet:
            # Nobody asked, so nobody needs a popup about the network.
            self.banner.setVisible(False)
            self.host.status_message.setText("Update check failed: %s"
                                             % message)
            return
        self.banner.problem(message)

    def open_page(self) -> None:
        if self.release is not None:
            QtGui.QDesktopServices.openUrl(QtCore.QUrl(
                RELEASE_PAGE % self.release.version))

    # ------------------------------------------------------------- download

    def start_download(self) -> None:
        if self.release is None:
            return
        if self.worker is not None and self.worker.isRunning():
            return
        self.banner.working("Working out what has changed...")
        self.worker = Worker(self, "download", self.feed, self.release)
        self.worker.planned.connect(self._planned)
        self.worker.progress.connect(self._progress)
        self.worker.staged.connect(self._staged)
        self.worker.failed.connect(lambda m: self.banner.problem(m))
        self.worker.start()

    def _planned(self, release, plan) -> None:
        self.plan = plan
        if plan is None:
            self.banner.working("Downloading InventCraft %s (%s)" % (
                release.version, update.human(release.package_size)),
                0, max(1, release.package_size // 1024))
            return
        self.banner.working("Downloading InventCraft %s: %s"
                            % (release.version, plan.summary()),
                            0, max(1, len(plan.download)))

    def _progress(self, done: int, total: int) -> None:
        self.banner.bar.setRange(0, total)
        self.banner.bar.setValue(done)

    def _staged(self, plan) -> None:
        self.banner.ready(plan.version)

    # -------------------------------------------------------------- restart

    def restart_now(self) -> None:
        waiting = update.pending()
        if not waiting:
            self.banner.setVisible(False)
            return
        if QtWidgets.QMessageBox.question(
                self.host, "Restart InventCraft",
                "Restart now to finish updating to InventCraft %s?" % waiting,
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                ) != QtWidgets.QMessageBox.Yes:
            return
        # offers to save anything unsaved, and stops if the answer is Cancel
        if not self.host._confirm_discard():
            return
        # Anything else running from this installation holds the files the
        # update replaces: the swap waited only for this window, and an AI
        # agent's MCP server left InventCraft.exe locked (0.5.1)
        if not self._others_closed():
            return
        # If a previous attempt left a log behind, the swap did not
        # finish, and saying so beats offering the same restart again as
        # if nothing had happened.
        said = swap.last_failure()
        if said:
            QtWidgets.QMessageBox.warning(
                self.host, "The last update did not finish",
                "InventCraft tried this before and could not complete it."
                "\n\n%s\n\nThe full log is beside the installation "
                "in inventcraft-update-log.txt.  Trying again now."
                % said.splitlines()[-1][:300])
        try:
            swap.apply()
        except update.UpdateError as exc:
            self.banner.problem(str(exc))
            return
        # close() rather than quit(), so closeEvent runs and the SpaceMouse
        # gives its device back.  The swap script is sitting there watching
        # for this process to disappear, so leaving anything holding it
        # open would strand the update rather than break it.
        self.host._closing_for_update = True
        self.host.close()

    def _others_closed(self) -> bool:
        """Other InventCraft processes out of the way: an agent's server
        stopped (its client starts it again when it needs it), another
        window asked to be closed first.  False stops the restart."""
        running = swap.others()
        if not running:
            return True
        servers = [pid for pid, cmd in running if swap.is_agent_server(cmd)]
        # every window has workers of its own from the start: counted as
        # windows, they refused every restart (0.6.3 to 0.6.7)
        helpers = [pid for pid, cmd in running if swap.is_helper(cmd)]
        windows = [pid for pid, _cmd in running
                   if pid not in servers and pid not in helpers]
        if windows:
            QtWidgets.QMessageBox.information(
                self.host, "Restart InventCraft",
                "Another InventCraft window is open (%d).  Close it first, "
                "then press Restart Now again: the update cannot replace "
                "files a window still has open." % len(windows))
            return False
        if servers:
            if QtWidgets.QMessageBox.question(
                    self.host, "Restart InventCraft",
                    "InventCraft is also running as a server for an AI "
                    "agent (Codex, Claude or another MCP client), %d of "
                    "them.  It will be stopped for the update; the agent "
                    "starts it again the next time it needs InventCraft."
                    % len(servers),
                    QtWidgets.QMessageBox.Ok
                    | QtWidgets.QMessageBox.Cancel
                    ) != QtWidgets.QMessageBox.Ok:
                return False
            swap.stop(servers)
        if helpers:
            swap.stop(helpers)
        return True

    # ---------------------------------------------------------------- extras

    def skip_this(self) -> None:
        if self.release is not None:
            self.settings.setValue(SETTINGS_SKIPPED, self.release.version)
        self.banner.setVisible(False)

    def show_notes(self) -> None:
        if self.release is None:
            return
        box = QtWidgets.QMessageBox(self.host)
        box.setWindowTitle("InventCraft %s" % self.release.version)
        box.setText("<b>InventCraft %s</b>%s" % (
            self.release.version,
            ("  released %s" % self.release.released)
            if self.release.released else ""))
        box.setInformativeText(self.release.notes or "No notes were given.")
        box.setStandardButtons(QtWidgets.QMessageBox.Close)
        box.exec()

    def discard_staged(self) -> None:
        swap.discard()
        self.banner.setVisible(False)
