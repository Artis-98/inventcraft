"""A plugin tried with this version: its builders run, its mark kept, and
the package files of a release written (ideas 277 and 281)."""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WORK = tempfile.mkdtemp(prefix="ic_pcheck_")
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(WORK, "cfg")
import harness  # noqa: E402,F401

from PySide6 import QtWidgets  # noqa: E402

from inventcraft import __version__  # noqa: E402
from inventcraft.core import plugincheck, plugins  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)[:600]) if extra != "" and not cond else ""))
    if not cond:
        FAILS.append(name)


made = plugins.create("Gate Builder", trusted=True)
seen = []
r = plugincheck.check(made.id, made=lambda b, h, w: seen.append(
    w.get(h).document.shape is not None))
check("a new plugin's builder is run", r.ok and len(r.builders) == 1
      and seen == [True], r.lines())
check("its command is only named", r.commands != [], r)
check("no mark yet", plugincheck.standing(made) == "Not tested yet.")
plugincheck.stamp(made, r)
check("then a mark", plugincheck.standing(made)
      == "Tested with this version, %s: works." % __version__,
      plugincheck.standing(made))
path = os.path.join(made.folder, plugincheck.FILE)
marks = json.load(open(path, encoding="utf-8"))
with open(path, "w", encoding="utf-8") as f:
    json.dump({"0.1.9": marks[__version__], "0.1.10": marks[__version__]}, f)
check("one from an older version says so", plugincheck.standing(made)
      == "Tested with 0.1.10, not yet with this version.",
      plugincheck.standing(made))
made.version = "2.0"
check("a mark is not for a later version of the plugin",
      plugincheck.standing(made) == "Not tested yet.")

print("a broken one")
code = os.path.join(made.folder, "plugin.py")
text = open(code, encoding="utf-8").read()
with open(code, "w", encoding="utf-8") as f:
    f.write(text.replace("def make(v):", "def make(v):\n    raise "
                         "ValueError('no such hinge')", 1))
plugins.reload()
r = plugincheck.check(made.id)
check("said, with why", not r.ok and "no such hinge" in " ".join(r.lines()),
      r.lines())
check("and in the summary", r.summary().startswith("Problems with"),
      r.summary())
r = plugincheck.check("cabinet")
check("one that is off is not tried", not r.ok and "off" in r.summary(), r)
plugins.switch("send_to_slicer", True)
r = plugincheck.check("send_to_slicer")
check("commands alone: loaded, not called working",
      r.summary().startswith("Loads with"), r.summary())

print("in Manage Plugins")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
from inventcraft.ui.main_window import MainWindow  # noqa: E402
from inventcraft.ui.plugins_ui import ManageDialog  # noqa: E402
with open(code, "w", encoding="utf-8") as f:
    f.write(text)
plugins.reload()
win = MainWindow()
dialog = ManageDialog(win)
dialog.table.setCurrentCell(dialog.ids.index(made.id), 0)
got = dialog.test()
check("the Test button", got is not None and got.ok
      and "Tested with this version" in dialog.details.toPlainText()
      and "Works with" in dialog.details.toPlainText(),
      dialog.details.toPlainText())
dialog.close()

print("winget and Homebrew")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "tools"))
import packages  # noqa: E402
base = "https://github.com/%s/releases/download/v9.8.7/InventCraft-9.8.7" \
    % packages.REPO
rel = {"tag_name": "v9.8.7", "published_at": "2027-01-02T00:00:00Z",
       "html_url": "https://example.test/r", "assets": [
           {"name": "InventCraft-9.8.7" + e, "digest": "sha256:" + d * 64,
            "browser_download_url": base + e}
           for e, d in (("-setup.exe", "a"), ("-macos-arm64.zip", "b"))]}
where = packages.winget(rel, WORK)
text = open(os.path.join(where, "IITEG.InventCraft.installer.yaml")).read()
check("the installer and its checksum", "A" * 64 in text
      and base + "-setup.exe" in text and "ReleaseDate: 2027-01-02" in text)
iss = open(os.path.join(os.path.dirname(packages.__file__),
                        "installer.iss"), encoding="utf-8").read()
check("the id Windows knows the program by", "AppId={" + packages.APP_ID[
    :-len("_is1")] in iss)
text = open(packages.cask(rel, WORK)).read()
check("the cask", 'version "9.8.7"' in text and "b" * 64 in text)
try:
    packages.asset({"tag_name": "v1", "assets": []}, "-setup.exe")
    check("a missing file is said", False)
except SystemExit:
    check("a missing file is said", True)
shutil.rmtree(WORK, ignore_errors=True)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
