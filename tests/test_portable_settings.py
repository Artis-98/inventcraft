"""A copy with a settings folder beside it keeps everything there, an
update leaves that folder alone, and any other copy is as it was."""
import os
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import harness  # noqa: E402,F401
from inventcraft.core import portable, update  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


stick = tempfile.mkdtemp(prefix="ic_portable_")
exe = os.path.join(stick, "InventCraft.exe")
open(exe, "w").close()


def asked(platform="win32", frozen=True):
    with patch.object(sys, "platform", platform), \
            patch.object(sys, "executable", exe), \
            patch.object(sys, "frozen", frozen, create=True):
        return portable.folder()


check("a copy without the folder is as it was", asked() == "")
mine = os.path.join(stick, "settings")
os.mkdir(mine)
check("with it, that is the place", asked() == mine, asked())
check("not when run from source", asked(frozen=False) == "")
check("nor on another system", asked(platform="linux") == "")
open(os.path.join(stick, "unins000.exe"), "w").close()
check("nor for an installed copy", asked() == "")
os.remove(os.path.join(stick, "unins000.exe"))

# a whole start, in a process of its own: what is written lands there
code = r"""
import os, sys
sys.path.insert(0, %r)
import inventcraft.app as app
sys.executable, sys.frozen, sys.platform = %r, True, "win32"
app.main(["InventCraft", "--version"])
from PySide6 import QtCore
QtCore.QCoreApplication.setOrganizationName("IITEG")
QtCore.QCoreApplication.setApplicationName(app.APP_NAME)
from inventcraft.core import prefs
from inventcraft.ui import browser, projects
QtCore.QSettings().setValue("one", 1)
browser._settings().setValue("two", 2)
projects.SettingsStore().set("three", 3)
s = QtCore.QSettings()
s.sync()
print("AT", prefs.config_dir())
print("INI", s.fileName())
print("ALL", sorted(k for k in s.allKeys() if k in ("one", "two", "three")))
""" % (ROOT, exe)
if sys.platform == "win32":
    env = {k: v for k, v in os.environ.items()
           if k not in ("INVENTCRAFT_CONFIG_DIR", "INVENTCRAFT_SETTINGS_ORG")}
    ran = subprocess.run([sys.executable, "-c", code], env=env, text=True,
                         capture_output=True, timeout=120)
    said = dict(line.split(" ", 1) for line in ran.stdout.splitlines()
                if line.split(" ", 1)[0] in ("AT", "INI", "ALL"))
    check("preferences are read there", said.get("AT") == mine,
          ran.stdout + ran.stderr[-600:])
    ini = said.get("INI", "").replace("/", os.sep)
    check("and Qt's settings are a file there, not the registry",
          ini.startswith(mine + os.sep) and os.path.isfile(ini), ini)
    check("all three ways of asking are one place",
          said.get("ALL") == "['one', 'three', 'two']", said.get("ALL"))

check("an update leaves the folder alone",
      update._keep("settings/preferences.json")
      and update._keep("settings/IITEG/InventCraft.ini"))
check("  but not one of the same name inside the program",
      not update._keep("_internal/settings/old.txt"))

print("%d failure(s)" % len(FAILS))
sys.exit(1 if FAILS else 0)
