"""The name, light by default, and Linux updates.

InventCraft everywhere: on screen, in files, settings, the registry and
the update feed, and only the InventCraft file endings open.  The light
scheme is the default and the dark one is a choice, each with its own
colours.  A Linux copy takes its update as one archive whose hash is in
the signed feed, and puts it in place itself.
"""

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")

from PySide6 import QtGui, QtWidgets                               # noqa: E402

import inventcraft                                                       # noqa: E402
from inventcraft.core import fileformat, prefs, project, swap  # noqa: E402
from inventcraft.core import update                                      # noqa: E402
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.ui import icons, theme                                  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_batch18_")
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOTE = os.path.join(REPO, "examples", "plywood-tote")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8-sig") as handle:
        return handle.read()


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)

# ---------------------------------------------------------------- the name
print("the name")
check("InventCraft is the name", inventcraft.APP_NAME == "InventCraft")
check("and no old one is kept", not hasattr(inventcraft, "LEGACY_NAME"))
check("the preferences folder is InventCraft's",
      prefs.APP_FOLDER == "InventCraft")
check("new files say InventCraft inside", fileformat.FORMAT == "InventCraft")
check("the update feed is InventCraft's", "/datum/" not in
      update.DEFAULT_FEED and "inventcraft" in update.DEFAULT_FEED.lower())
check("the taskbar identity is InventCraft's",
      '"IITEG.InventCraft"' in read("inventcraft/app.py"))

# --------------------------------------------------------------- endings
print("file endings")
check("the endings", [fileformat.EXTENSIONS[k] for k in (
    fileformat.PART, fileformat.ASSEMBLY, fileformat.DRAWING,
    fileformat.CAM)] == [".icpart", ".icasm", ".icdraw", ".iccam"])
check("only those are documents", fileformat.is_part("a/Base.icpart")
      and not fileformat.is_part("a/Base.pdat")
      and not fileformat.is_assembly("Tote.adat"))
check("a new name gets the ending",
      fileformat.ensure_extension("x/Bracket", fileformat.PART)
      == "x/Bracket.icpart")
check("an ending of the wrong type is replaced",
      fileformat.ensure_extension("x/Bracket.icasm", fileformat.PART)
      == "x/Bracket.icpart")
check("the open dialog offers InventCraft's endings only",
      "*.icpart" in fileformat.open_filter()
      and ".pdat" not in fileformat.open_filter())
check("a project file is .icproj, nothing else",
      project.EXTENSION == ".icproj"
      and not hasattr(project, "LEGACY_EXTENSION"))
home = os.path.join(WORK, "home")
os.makedirs(home)
check("documents go under InventCraft",
      project.documents_folder(home).endswith("InventCraft"))

# -------------------------------------------------------------- documents
print("documents")
base = Document.load(os.path.join(TOTE, "Base.icpart"))
check("an example part opens and builds", base.shape is not None
      and not base.shape.IsNull())
fresh = Document()
saved = fresh.save(os.path.join(WORK, "New Part"))
check("a new part is written as .icpart", saved.endswith(".icpart"), saved)
check("and reads back", Document.load(saved) is not None)
import zipfile  # noqa: E402
with zipfile.ZipFile(saved) as z:
    marker = json.loads(z.read("manifest.json"))["format"]
check("saying InventCraft inside", marker == "InventCraft", marker)
# one written before the marker changed is still somebody's work
old = os.path.join(WORK, "Older.icpart")
with zipfile.ZipFile(saved) as zin, zipfile.ZipFile(old, "w") as zout:
    for item in zin.infolist():
        data = zin.read(item.filename)
        if item.filename == "manifest.json":
            m = json.loads(data)
            m["format"] = "DATUM"
            data = json.dumps(m).encode()
        zout.writestr(item, data)
check("a file saved before the marker changed still opens",
      Document.load(old) is not None)

# ----------------------------------------------------------------- themes
print("colour schemes")
theme.set_theme("light")
check("Midnight Navy Light is the default",
      prefs.Preferences().theme == "midnight_light")
check("the light window is near white", theme.C.window == "#f4f4f2")
check("the accent is the beaver's amber", theme.C.accent == "#d5a129")
light_css = theme.stylesheet()
check("no dark colour is left fixed in the stylesheet",
      "#5b636c" not in light_css and "#24272b" not in light_css
      and "rgba(255, 255, 255, 0.10)" not in light_css)
check("the tree's mode tabs follow the scheme",
      "#BrowserModeBar { background: %s;" % theme.C.panel in light_css)
check("the light backdrop is light", min(theme.C.bg_top) > 0.8)
check("a constrained sketch line is dark ink on it",
      QtGui.QColor(theme.C.sketch_line).lightness() < 60)

theme.set_theme("dark")
check("dark is InventCraft's as it was", theme.C.window == "#1e2124"
      and theme.C.accent == "#c2ccd8"
      and theme.C.bg_top == (0.0545, 0.0648, 0.0844))
check("what a scheme shipped with follows it",
      theme.shipped("window") == "#1e2124")
check("the dark stylesheet still has its own greys",
      "#5b636c" in theme.stylesheet())
theme.set_theme("nonsense")
check("an unknown scheme falls back to Midnight Navy Light",
      theme.current_theme() == "midnight_light"
      and theme.C.window == "#f2f3f6")

theme.set_theme("dark")
theme.apply_colours({"bg_top": "#1e2530"})
check("a colour of their own goes over the dark one",
      theme.as_hex(theme.C.bg_top) == "#1e2530")
theme.set_theme("light")
theme.apply_colours({})
check("and does not follow them into the light one",
      theme.C.bg_top == theme.LIGHT["bg_top"])

data = {"theme": "dark", "colours": {"bg_top": "#1e2530"},
        "light_colours": {"sketch_free": "#00ff00", "window": "#000000"}}
loaded = prefs.Preferences.from_dict(data)
check("a dark one chosen before is Charcoal now", loaded.theme == "charcoal")
check("each scheme keeps its own colours",
      loaded.colours_for("charcoal") == {"bg_top": "#1e2530"}
      and loaded.colours_for("light") == {"sketch_free": "#00ff00"},
      (loaded.colours, loaded.light_colours))
check("and round trips", prefs.Preferences.from_dict(
    loaded.to_dict()).to_dict() == loaded.to_dict())
check("a 0.2.x file, with no scheme in it, opens Midnight Navy Light",
      prefs.Preferences.from_dict({"colours": {"bg_top": "#1e2530"}}).theme
      == "midnight_light")
check("a scheme it does not know opens Midnight Navy",
      prefs.Preferences.from_dict({"theme": "purple"}).theme == "midnight_light")
check("the old amber light one opens Midnight Navy Light",
      prefs.Preferences.from_dict({"theme": "light"}).theme == "midnight_light")
check("the four, each light and dark, Midnight Navy Light first",
      prefs.THEMES[:8] == ("midnight_light", "midnight", "copper_light",
                       "copper", "charcoal_light", "charcoal",
                       "olive_light", "olive"))
check("the beaver follows the colour", theme.THEME_BRAND["copper_light"]
      == "copper" and theme.THEME_BRAND["midnight_light"] == "")
check("each of the four stays chosen", all(
    prefs.Preferences.from_dict({"theme": t}).theme == t
    for t in prefs.THEMES))
p = prefs.Preferences()
p.set_colours_for("midnight", {"bg_top": "#101010"})
p.set_colours_for("olive", {"bg_top": "#202020"})
again = prefs.Preferences.from_dict(p.to_dict())
check("every scheme keeps its own colours, saved",
      again.colours_for("midnight") == {"bg_top": "#101010"}
      and again.colours_for("olive") == {"bg_top": "#202020"}
      and again.colours_for("light") == {})
for name in theme.THEMES:
    theme.set_theme(name)
    css = theme.stylesheet()
    check("%s: a whole stylesheet, its own accent in it" % name,
          theme.C.accent in css and name in theme.THEME_NAMES
          and name in theme.ICON_TONES)
theme.set_theme("light")

# ------------------------------------------------------------------ icons
print("icons in each scheme")


def darkest(name):
    image = icons.pixmap(name, 24, 1.0).toImage()
    best = 255
    for y in range(image.height()):
        for x in range(image.width()):
            c = image.pixelColor(x, y)
            if c.alpha() > 200:
                best = min(best, c.lightness())
    return best


# a drawn icon: the rendered ones (extrude and the other solids) carry a
# dark scheme render of their own, which test_icon_renders checks
icons.use_theme("light")
light_ink = darkest("line")
icons.use_theme("dark")
dark_ink = darkest("line")
icons.use_theme("light")
check("light icons are drawn in dark lines", light_ink < 90, light_ink)
check("dark icons in light ones", dark_ink > light_ink + 60,
      (light_ink, dark_ink))
check("the window buttons follow", icons.window_glyph_colour() == "#2b3540")

# ------------------------------------------------------------ preferences
print("the Preferences window")
from inventcraft.ui.prefs_ui import PreferencesDialog                     # noqa: E402

prefs.reset()
theme.set_theme("light")
icons.use_theme("light")
before = dict(prefs.prefs().colours)
dialog = PreferencesDialog()
check("it offers every scheme, Midnight Navy first",
      dialog.theme_combo.count() == len(prefs.THEMES)
      and dialog.theme_combo.itemData(0) == "midnight_light"
      and dialog.theme_combo.currentData() == "midnight_light")
dialog.colour_buttons["sketch_free"].set_colour("#00aa00")
dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("olive"))
dialog.apply()
saved_prefs = prefs.load()
check("the choice of scheme is saved", saved_prefs.theme == "olive")
check("a colour lands in the scheme in use now",
      saved_prefs.light_colours.get("sketch_free") == "#00aa00",
      saved_prefs.light_colours)
check("and not in the other", saved_prefs.colours == before,
      saved_prefs.colours)
check("the window keeps its scheme until the next start",
      theme.current_theme() == "light")
dialog.theme_combo.setCurrentIndex(dialog.theme_combo.findData("midnight"))
dialog.reset_colours()
dialog.deleteLater()
prefs.reset()

# --------------------------------------------------------- the Linux update
print("Linux: one archive, trusted through the signed feed")
feed = {"version": "0.3.1", "notes": "Windows notes",
        "manifest": "0.3.1/manifest.json",
        "linux": {"version": "0.3.1", "sha256": "ab" * 32, "size": 1234,
                  "url": "https://github.com/x/y/releases/download/"
                         "v0.3.1/InventCraft-0.3.1-linux-x86_64.tar.gz"}}
on_linux = update.Release.from_dict(feed, "https://f/", "linux")
check("Linux reads its own entry", on_linux.version == "0.3.1"
      and on_linux.package.endswith(".tar.gz")
      and on_linux.package_sha256 == "ab" * 32
      and on_linux.package_size == 1234)
check("and the notes come along", on_linux.notes == "Windows notes")
on_windows = update.Release.from_dict(feed, "https://f/", "win32")
check("Windows ignores it", on_windows.package == ""
      and on_windows.manifest == "0.3.1/manifest.json")
del feed["linux"]
check("with no Linux entry, Linux is offered nothing",
      not update.Release.from_dict(feed, "https://f/", "linux").newer)
checked = update.check("https://f/", fetcher=lambda b, n: json.dumps(
    dict(feed, linux={"version": "9.9.9", "url": "https://x/a.tar.gz",
                      "sha256": "00"})).encode(), platform="linux")
check("check() hands the platform through", checked.version == "9.9.9")
try:
    update.fetch_to("http://example.invalid/a.tar.gz",
                    os.path.join(WORK, "nope"))
    check("a plain http archive is refused", False)
except update.UpdateError:
    check("a plain http archive is refused", True)

install = os.path.join(WORK, "install")
os.makedirs(os.path.join(install, "_internal"))
for rel, body in (("InventCraft", b"old program"),
                  ("_internal/same.txt", b"unchanged"),
                  ("_internal/gone.txt", b"dropped in 0.3.1"),
                  ("unins000.dat", b"not ours to delete")):
    with open(os.path.join(install, rel), "wb") as handle:
        handle.write(body)


def build_archive(path, files):
    with tarfile.open(path, "w:gz") as tar:
        for rel, body in files.items():
            info = tarfile.TarInfo("InventCraft/" + rel)
            info.size = len(body)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(body))
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


source = os.path.join(WORK, "built.tar.gz")
sha = build_archive(source, {"InventCraft": b"new program",
                             "_internal/same.txt": b"unchanged",
                             "_internal/new.txt": b"added in 0.3.1"})


def serve(url, path, progress=None, total=0):
    shutil.copy2(source, path)
    if progress is not None:
        progress(1, 1)
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


release = update.Release(version="0.3.1", package="https://x/a.tar.gz",
                         package_sha256=sha, package_size=10)
plan = update.download_package(release, install, fetcher=serve)
check("what changed is staged", sorted(plan.download)
      == ["InventCraft", "_internal/new.txt"], plan.download)
check("what went is marked to go",
      plan.delete == ["_internal/gone.txt"], plan.delete)
check("the uninstaller's file is never marked",
      "unins000.dat" not in plan.delete)
check("the staged files are there", os.path.exists(os.path.join(
    install, update.STAGING, "_internal", "new.txt")))
check("the unpacked archive is cleared away",
      not os.path.exists(os.path.join(install, update.UNPACK)))
check("and it is pending", update.pending(install) == "0.3.1")

bad = update.Release(version="0.3.1", package="https://x/a.tar.gz",
                     package_sha256="00" * 32)
try:
    update.download_package(bad, install, fetcher=serve)
    check("an archive the feed did not describe is refused", False)
except update.UpdateError:
    check("an archive the feed did not describe is refused", True)
check("and leaves nothing staged", update.pending(install) is None)

update.download_package(release, install, fetcher=serve)
gone = subprocess.Popen([sys.executable, "-c", "pass"])
gone.wait()
check("the swap puts it in place", swap.finish(install, gone.pid,
                                               relaunch=False, timeout=5))
with open(os.path.join(install, "InventCraft"), "rb") as handle:
    check("the program is the new one", handle.read() == b"new program")
check("the new file arrived",
      os.path.exists(os.path.join(install, "_internal", "new.txt")))
check("the dropped one went",
      not os.path.exists(os.path.join(install, "_internal", "gone.txt")))
check("the uninstaller's file stayed",
      os.path.exists(os.path.join(install, "unins000.dat")))
check("staging is cleared", not os.path.exists(
    os.path.join(install, update.STAGING)))

update.download_package(update.Release(
    version="0.3.1", package="https://x/a.tar.gz", package_sha256=sha),
    install, fetcher=serve)
check("nothing to stage when it is already current",
      update.read_plan(install)["download"] == [])
update.clear_staging(install)

# the command line the closing window starts
with open(os.path.join(install, "InventCraft"), "wb") as handle:
    handle.write(b"older again")
update.download_package(release, install, fetcher=serve)
from inventcraft import app as entry                                     # noqa: E402

code = entry.main(["InventCraft", "--finish-update", install,
                   str(gone.pid), "stay"])
with open(os.path.join(install, "InventCraft"), "rb") as handle:
    check("--finish-update does the same from the command line",
          code == 0 and handle.read() == b"new program", code)

# ---------------------------------------------------------- the packaging
print("the build, the installer and the Linux archive")
spec = read("tools/inventcraft.spec")
check("the Windows build is InventCraft.exe, with the beaver",
      'name="InventCraft"' in spec and "inventcraft.ico" in spec
      and '"inventcraft/ui/brand"' in spec)
check("the Linux build carries the beaver too",
      '"inventcraft/ui/brand"' in read("tools/inventcraft_linux.spec"))
release_py = read("tools/release.py")
check("a release carries InventCraft.exe and no other name",
      'EXE_NAME = "InventCraft.exe"' in release_py
      and "LEGACY_EXE_NAME" not in release_py)
iss = read("tools/installer.iss")
check("the installer keeps its AppId, so it installs over an older copy",
      "{{8C4E2F6A-9D1B-4E57-B3A2-7F0C5D8E1A94}" in iss)
check("and opens both sets of endings", all(
    ending in iss for ending in (".icpart", ".icasm", ".icdraw", ".iccam",
                                 ".icpart", ".icasm", ".icdraw", ".iccam")))
check("and clears InventCraft's old shortcuts", r"{autodesktop}\InventCraft.lnk" in iss)
workflow = read(".github/workflows/linux.yml")
check("the Linux archive is no longer a preview",
      "InventCraft-${{ steps.version.outputs.version }}-linux-${{ matrix.arch }}.tar.gz"
      in workflow and '"arch":"x86_64"' in workflow
      and "preview.tar.gz" not in workflow)
check("and its name is the one the release step fetches",
      'LINUX_ARCHIVE = "InventCraft-%s-linux-x86_64.tar.gz"' in release_py)
script = read("tools/linux/install.sh")
check("the install script registers every ending", all(
    "*" + ending in script for ending in (
        ".icpart", ".icasm", ".icdraw", ".iccam",
        ".icpart", ".icasm", ".icdraw", ".iccam")))
check("and is plain LF, as a shell wants it", "\r\n" not in open(
    os.path.join(REPO, "tools", "linux", "install.sh"), "rb").read()
    .decode("utf-8"))

shutil.rmtree(WORK, ignore_errors=True)
print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all batch 18 tests passed")
sys.exit(0)
