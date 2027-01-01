"""InventCraft opens whatever Documents is like: gone, read only, or kept
from it by Windows' Controlled folder access; and it says where the work
goes instead."""
import os
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TOP = tempfile.mkdtemp(prefix="ic_docs_")
HOME = os.path.join(TOP, "home")
os.makedirs(HOME)
# ~ is a folder of this test's own, and so is everything kept in it
os.environ["USERPROFILE"] = os.environ["HOME"] = HOME
os.environ["INVENTCRAFT_CONFIG_DIR"] = os.path.join(TOP, "settings")
os.environ["INVENTCRAFT_SETTINGS_ORG"] = "IITEG-tests-docs-%d" % os.getpid()
GONE = os.path.join(TOP, "OneDrive", "Documents")
with open(os.path.join(TOP, "OneDrive"), "w"):
    pass                        # a file there: no folder can be made in it
os.environ["INVENTCRAFT_DOCUMENTS"] = GONE

import harness                                                     # noqa: E402

# the harness keeps templates in a folder of its own; here it is ~ that counts
os.environ.pop("INVENTCRAFT_TEMPLATES_DIR", None)

from PySide6 import QtCore, QtWidgets                              # noqa: E402

from inventcraft.core import fileformat, project as core, templates  # noqa
from inventcraft.core.project import (DictStore, Project, ProjectError,  # noqa
                                      ProjectManager)

FAILS = []
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def same(a, b):
    return os.path.normcase(os.path.abspath(a)) \
        == os.path.normcase(os.path.abspath(b))


def lock(folder):
    """Read only for real: nothing can be made or changed in it."""
    if sys.platform == "win32":
        subprocess.run(["icacls", folder, "/deny",
                        "*S-1-1-0:(OI)(CI)(WD,AD,WEA,WA)"], check=True,
                       capture_output=True)
    else:
        for root, _dirs, files in os.walk(folder):
            for name in files:
                os.chmod(os.path.join(root, name), stat.S_IRUSR)
            os.chmod(root, stat.S_IRUSR | stat.S_IXUSR)


def unlock(folder):
    if sys.platform == "win32":
        subprocess.run(["icacls", folder, "/remove:d", "*S-1-1-0"],
                       check=True, capture_output=True)
    else:
        for root, _dirs, files in os.walk(folder):
            os.chmod(root, stat.S_IRWXU)
            for name in files:
                os.chmod(os.path.join(root, name), stat.S_IRWXU)


PROFILE = os.path.join(HOME, "InventCraft")

print("Documents gone")
store = DictStore()
manager = ProjectManager(store, home=GONE)
project = manager.active()
check("the project goes in the user's own folder",
      same(project.folder, PROFILE), project.folder)
check("and its file is there", os.path.isfile(project.path))
said = manager.elsewhere()
check("it says so, and that Documents is missing", said
      and said["why"] == core.MISSING and same(said["used"], PROFILE)
      and same(said["wanted"], os.path.join(GONE, "InventCraft")), said)
later = ProjectManager(store, home=GONE)
check("the next start opens the same one and still says it",
      same(later.active().path, project.path) and later.elsewhere() == said)
later.accept_elsewhere()
check("until it has been read", later.elsewhere() is None)

print("Documents read only")
SHUT = os.path.join(TOP, "shut")
os.makedirs(SHUT)
lock(SHUT)
root = not core.write_trouble(SHUT)     # root writes everywhere
if root:
    print("  skipped: this user can write in a read only folder")
else:
    manager = ProjectManager(DictStore(), home=SHUT)
    check("the project goes in the user's own folder",
          same(manager.active().folder, PROFILE), manager.active().folder)
    check("and the reason is that it is read only",
          manager.elsewhere()["why"] == core.READ_ONLY, manager.elsewhere())
unlock(SHUT)

print("a project that exists, in a folder gone read only")
OWN = os.path.join(TOP, "own")
store = DictStore()
ProjectManager(store, home=OWN).active()
path = ProjectManager(store, home=OWN).active_path()
with open(path, "rb") as handle:
    before = handle.read()
check("nothing to say while all is well",
      ProjectManager(store, home=OWN).elsewhere() is None)
lock(OWN)
if not root:
    manager = ProjectManager(store, home=OWN)
    check("it is still the one in use", same(manager.active().path, path))
    manager.active().remember(os.path.join(OWN, "Bracket.icpart"))
    check("opening a file in it is no error, and it is on the list",
          len(manager.active().recent) == 1)
    said = manager.elsewhere()
    check("it says that nothing can be saved there",
          said and said["used"] == said["wanted"]
          and said["why"] == core.READ_ONLY, said)
unlock(OWN)
with open(path, "rb") as handle:
    check("the project file was not touched", handle.read() == before)

print("a damaged project file in Documents")
BAD = os.path.join(TOP, "bad")
os.makedirs(os.path.join(BAD, "InventCraft"))
damaged = os.path.join(BAD, "InventCraft", "Default.icproj")
with open(damaged, "w") as handle:
    handle.write("{ not a project")
manager = ProjectManager(DictStore(), home=BAD)
check("another folder is used", same(manager.active().folder, PROFILE),
      manager.active().folder)
check("the reason is the file, not the folder",
      manager.elsewhere()["why"] == core.DAMAGED, manager.elsewhere())
with open(damaged) as handle:
    check("and the file is left as it is", handle.read() == "{ not a project")

print("Controlled folder access: file not found for a folder that is there")
KEPT = os.path.join(TOP, "Kept")
os.makedirs(KEPT)
real = os.makedirs


def guarded(name, *args, **kwargs):
    if same(os.path.dirname(name), KEPT):
        raise FileNotFoundError(2, "The system cannot find the file", name)
    return real(name, *args, **kwargs)


os.makedirs = guarded
try:
    why = core.write_trouble(os.path.join(KEPT, "InventCraft"))
    check("it is told apart from a folder that is gone", why == (
        core.PROTECTED if sys.platform == "win32" else core.READ_ONLY), why)
    manager = ProjectManager(DictStore(), home=KEPT)
    check("and the project goes in the user's own folder",
          same(manager.active().folder, PROFILE))
finally:
    os.makedirs = real
from inventcraft.ui.projects import trouble_text                   # noqa: E402
check("the words name it", "Controlled folder access"
      in trouble_text(core.PROTECTED, KEPT))

print("no folder at all")


def nothing(self):
    raise ProjectError("could not write")


held, Project.save = Project.save, nothing
try:
    EMPTY = os.path.join(TOP, "empty")
    folders = core.default_folders
    core.default_folders = lambda home=None: [EMPTY]
    manager = ProjectManager(DictStore(), home=EMPTY)
    check("there is a project all the same", manager.active().name == "Default"
          and manager.active() is manager.active())
    manager.active().remember(os.path.join(TOP, "Bracket.icpart"))
    check("it says that no folder was found",
          manager.elsewhere()["used"] == "", manager.elsewhere())
finally:
    Project.save = held
    core.default_folders = folders
manager.use_folder(os.path.join(TOP, "chosen"))
check("a folder chosen then is used",
      same(manager.active().folder, os.path.join(TOP, "chosen"))
      and manager.elsewhere() is None)

print("templates")
documents = os.path.join(HOME, "Documents")
with open(documents, "w"):
    pass                        # no Documents here either
folder = templates.shared_folder()
check("the standard templates go in the user's own folder",
      same(folder, os.path.join(PROFILE, "Templates")), folder)
check("and are offered", templates.default_for(fileformat.PART).name
      == "Standard (mm)")

print("the program itself")
from inventcraft.ui.main_window import MainWindow                  # noqa: E402
window = MainWindow()
window.show()
app.processEvents()
page = window.start_page
check("the window opens", window.isVisible())
check("the home page has the note", page.elsewhere.isVisibleTo(page))
check("with the folder in use and the one that is gone",
      PROFILE in page.elsewhere.text.text()
      and GONE in page.elsewhere.text.text(), page.elsewhere.text.text())
if os.environ.get("IC_SHOT"):
    window.resize(1400, 850)
    app.processEvents()
    page.grab().save(os.environ["IC_SHOT"])
harness.reset()
page.elsewhere.again_button.click()
check("Try Again says it is still missing",
      "cannot be made" in harness.text("warning"), harness.shown)
MINE = os.path.join(TOP, "mine")
os.makedirs(MINE)
harness.directory(MINE)
page.elsewhere.choose_button.click()
check("Choose Folder uses the folder", same(window.project_folder(), MINE),
      window.project_folder())
check("and the note goes", not page.elsewhere.isVisibleTo(page))
settings = page.projects.store._settings
settings.clear()
settings.sync()

print()
if FAILS:
    print("%d FAILED: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.stdout.flush()
    os._exit(1)
print("all passed")
sys.stdout.flush()
os._exit(0)
