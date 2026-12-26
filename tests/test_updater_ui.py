"""The update banner: what it says, and what each button does."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtCore, QtWidgets                          # noqa: E402

from inventcraft import __version__                                  # noqa: E402
from inventcraft.core import update                                  # noqa: E402
from inventcraft.ui.main_window import MainWindow                    # noqa: E402
from inventcraft.ui.updater import UpdateBanner                      # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


# ==========================================================================
print("the banner keeps out of the way until it has something to say")

banner = UpdateBanner()
check("it starts hidden", not banner.isVisible())

banner.offer("0.3.0", "Hatched sections.")
check("an offer names both versions",
      "0.3.0" in banner.message.text() and __version__
      in banner.message.text(), banner.message.text())
check("the button says Update", banner.action.text() == "Update",
      banner.action.text())
check("Skip is offered", banner.skip.isVisible() or banner.skip.isEnabled())
check("What's New is offered, because there are notes",
      banner.notes_button.isVisible() or not banner.isVisible())
check("no progress bar yet", not banner.bar.isVisible()
      or not banner.isVisible())

print("an offer with no notes does not offer to show them")
quiet = UpdateBanner()
quiet.offer("0.3.0", "")
check("no What's New button", not quiet.notes_button.isVisible())


# ==========================================================================
print("while it works it shows progress instead of buttons")

banner.working("Downloading InventCraft 0.3.0", 2, 7)
check("it says what it is doing", "Downloading" in banner.message.text())
check("the bar is the one reporting", banner.bar.value() == 2
      and banner.bar.maximum() == 7,
      (banner.bar.value(), banner.bar.maximum()))
check("and there is nothing to press", not banner.action.isVisible()
      or not banner.isVisible())


# ==========================================================================
print("when it is staged the button becomes the restart")

pressed = []
banner.apply_requested.connect(lambda: pressed.append("apply"))
banner.download_requested.connect(lambda: pressed.append("download"))

banner.ready("0.3.0")
check("it says what to do next", "Restart" in banner.message.text(),
      banner.message.text())
check("the button changed", banner.action.text() == "Restart Now",
      banner.action.text())
banner.action.click()
check("and pressing it asks to apply, not to download again",
      pressed == ["apply"], pressed)

print("whereas in the offer state the same button downloads")
pressed.clear()
banner.offer("0.3.0")
banner.action.click()
check("it asks to download", pressed == ["download"], pressed)


# ==========================================================================
print("a problem is reported in the banner, not in a dialog")

banner.problem("cannot reach api.iiteg.com")
check("it says so", "api.iiteg.com" in banner.message.text())
check("with nothing to press", not banner.action.isVisible()
      or not banner.isVisible())

print("and it can be dismissed")
closed = []
banner.dismissed.connect(lambda: closed.append(True))
banner._closed()
check("it goes away", not banner.isVisible())
check("and says it was dismissed", closed == [True])


# ==========================================================================
print("the window carries one, and it costs no space when idle")

win = MainWindow()
win.resize(1400, 900)
win.show()
QtWidgets.QApplication.processEvents()

check("the window has an updater", hasattr(win, "updater"))
check("its banner is in the layout",
      win.updater.banner.parent() is not None)
check("and hidden, so it takes no room",
      not win.updater.banner.isVisible())
check("the menu offers a manual check",
      any("Check for Updates" in a.text() for a in win.file_menu.actions()),
      [a.text() for a in win.file_menu.actions()])


# ==========================================================================
print("a copy that cannot replace itself hears of a new version too")

from PySide6 import QtGui                                     # noqa: E402


def wait(until, ms=5000):
    clock = QtCore.QElapsedTimer()
    clock.start()
    while not until() and clock.elapsed() < ms:
        QtWidgets.QApplication.processEvents()


up, seen, opened = win.updater, [], []
# settings of its own, on file: with no name set they are not kept at all
up.settings = QtCore.QSettings(
    os.path.join(tempfile.mkdtemp(prefix="ic_ui_update_"), "s.ini"),
    QtCore.QSettings.IniFormat)
held_feed, held_open = update.check, QtGui.QDesktopServices.openUrl


def feed(version):
    def answer(_feed, fetcher=None, platform=""):
        seen.append(platform)
        return update.Release.from_dict({
            "version": version, "notes": "News.",
            "linux": {}, "linux_aarch64": {}}, "", platform)
    return answer


QtGui.QDesktopServices.openUrl = lambda url: opened.append(url.toString())
up.settings.setValue("update/skipped_version", "")
update.check = feed("99.1.2")
up.on_start()
wait(up.banner.isVisible)
check("the banner names it", "99.1.2" in up.banner.message.text(),
      up.banner.message.text())
check("going by the version itself, not by what this system can take",
      seen == ["files"], seen)
check("the button says Download, not Update",
      up.banner.action.text() == "Download", up.banner.action.text())
up.banner.action.click()
check("and opens the page of that version",
      opened and opened[0].endswith("/releases/tag/v99.1.2"), opened)
check("with nothing downloaded or staged", up.plan is None)
up.skip_this()
up.release = None
up.check(quiet=True)
wait(lambda: len(seen) == 2 and not up.worker.isRunning())
QtWidgets.QApplication.processEvents()
check("Skip holds here too", not up.banner.isVisible())
up.settings.setValue("update/skipped_version", "")

update.check = feed(__version__)
up.check(quiet=False)
wait(lambda: "newest" in up.banner.message.text())
check("asked for with nothing new, it says so",
      "newest" in up.banner.message.text(), up.banner.message.text())
up.banner.setVisible(False)

print("and the check at the start can be switched off")
switch = next(a for a in win.file_menu.actions()
              if a.property("command") == "Check for Updates at Start")
check("the switch is on until told otherwise", switch.isChecked())
seen.clear()
up.timer.stop()
switch.setChecked(False)
up.on_start()
QtWidgets.QApplication.processEvents()
check("off, the start asks nobody", not seen and not up.timer.isActive(),
      seen)
switch.setChecked(True)
check("on again, it is remembered", up.enabled)
update.check, QtGui.QDesktopServices.openUrl = held_feed, held_open
up.release = None

print("it knows why it cannot replace itself")
allowed, why = update.can_update()
check("it knows it cannot", not allowed)
check("and the reason mentions source", "source" in why, why)


# ==========================================================================
print("every start asks, however recently the last one did")

import time as _time                                          # noqa: E402
asked = []
held_can, held_check = update.can_update, win.updater.check
update.can_update = lambda: (True, "")
win.updater.check = lambda quiet=False: asked.append(quiet)
win.updater.settings.setValue("update/last_check", _time.time())
win.updater.on_start()
check("a check a minute after the last one still goes out", asked == [True],
      asked)
check("and it asks again while the window stays open",
      win.updater.timer.isActive())
win.updater._periodic()
check("the timer's check goes out too", asked == [True, True], asked)
win.updater.release = object()
win.updater._periodic()
check("but not over an update already offered", asked == [True, True],
      asked)
win.updater.release = None
win.updater.timer.stop()
update.can_update, win.updater.check = held_can, held_check


# ==========================================================================
print("a staged update is announced on the next start")

staged = tempfile.mkdtemp(prefix="ic_ui_update_")
plan = update.Plan(version="9.9.9", target=staged)
update.write_plan(plan)
check("it is pending", update.pending(staged) == "9.9.9")
win.updater.banner.ready(update.pending(staged))
check("the banner says so", "9.9.9" in win.updater.banner.message.text(),
      win.updater.banner.message.text())
update.clear_staging(staged)
check("and discarding it clears the flag", update.pending(staged) is None)


# ==========================================================================
print()
win.close()
if FAILS:
    print("%d FAILED" % len(FAILS))
    for name in FAILS:
        print("   - %s" % name)
    sys.exit(1)
print("all updater UI checks passed")
