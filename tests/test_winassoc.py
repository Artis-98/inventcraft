"""Each kind of InventCraft file its own icon in Windows Explorer.

The installer registers them, but a copy that has only ever updated
itself never ran that, so the program registers them itself at start.
Tested against a throwaway key, never the real file associations: it
writes the same ProgIDs, icons and open command as the installer, a
second run writes nothing, and an extension another program owns is left
alone.
"""
import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.ui import winassoc  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


folder = winassoc.icon_folder()
check("the four file icons ship with the program",
      all(os.path.exists(os.path.join(folder, ico))
          for _t, ico in winassoc.PROGIDS.values()))
planned = dict(winassoc.plan(r"C:\Apps\InventCraft.exe", folder))
check("a part is IITEG.InventCraft.Part, the installer's ProgID",
      planned[".icpart"] == "IITEG.InventCraft.Part"
      and planned[".icpart"] == "IITEG.InventCraft.Part")
check("with the part icon",
      planned["IITEG.InventCraft.Part\\DefaultIcon"].endswith('part.ico"'))
check("and opens in InventCraft",
      planned["IITEG.InventCraft.Assembly\\shell\\open\\command"]
      == '"C:\\Apps\\InventCraft.exe" "%1"')
check("running from source registers nothing",
      winassoc.register_if_installed() == 0)

# Exercise the startup decision without touching the registry or Explorer.
def startup(label, location, files, installed, frozen=True):
    root = os.path.abspath("drive")
    directory = os.path.join(root, location)
    exe = os.path.join(directory, "InventCraft.exe")
    present = {os.path.normcase(os.path.join(directory, name)) for name in files}
    with patch.object(sys, "frozen", frozen, create=True), \
            patch.object(sys, "executable", exe), \
            patch("tempfile.gettempdir", return_value=os.path.join(root, "Temp")), \
            patch("os.listdir", return_value=list(files) + ["unins-dir.exe"]), \
            patch("os.path.isfile", side_effect=lambda p: os.path.normcase(p) in present), \
            patch.object(winassoc, "register", return_value=1) as register:
        written = winassoc.register_if_installed()
    check(label, written == int(installed) and register.call_count == int(installed))


startup("standard install", "Program Files/InventCraft", ["unins000.exe"], True)
startup("custom install", "CAD tools/InventCraft", ["UNINS001.EXE"], True)
startup("portable copy leaves Explorer alone", "Downloads/InventCraft",
        ["unins000.dat", "InventCraft.exe"], False)
startup("temp copy stays isolated", "Temp/InventCraft", ["unins000.exe"], False)
startup("source stays isolated", "Development", ["unins000.exe"], False, False)

if sys.platform == "win32":
    import winreg
    base = r"Software\IITEG-tests\Classes"

    def wipe(key):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0,
                                winreg.KEY_ALL_ACCESS) as k:
                while True:
                    try:
                        sub = winreg.EnumKey(k, 0)
                    except OSError:
                        break
                    wipe(key + "\\" + sub)
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, key)
        except OSError:
            pass

    wipe(r"Software\IITEG-tests")
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              base + r"\.iccam") as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "SomeoneElse.Cam")
        n = winassoc.register(r"C:\Apps\InventCraft.exe", folder, base)
        check("the first run writes the file types", n > 10, n)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            base + r"\IITEG.InventCraft.Drawing\DefaultIcon") as k:
            icon = winreg.QueryValueEx(k, "")[0]
        check("a drawing gets the drawing icon", icon.endswith('drawing.ico"'),
              icon)
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + r"\.iccam") as k:
            owner = winreg.QueryValueEx(k, "")[0]
        check("an extension another program has is left alone",
              owner == "SomeoneElse.Cam", owner)
        check("a second run writes nothing",
              winassoc.register(r"C:\Apps\InventCraft.exe", folder, base) == 0)

        print("the Explorer extension")
        check("its DLL ships with the program",
              os.path.isfile(winassoc.shell_dll()))
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + "\\CLSID\\"
                            + winassoc.THUMBNAIL_CLSID
                            + "\\InprocServer32") as k:
            dll = winreg.QueryValueEx(k, "")[0]
            model = winreg.QueryValueEx(k, "ThreadingModel")[0]
        check("the thumbnail class is the DLL, apartment threaded",
              dll == winassoc.shell_dll() and model == "Apartment",
              (dll, model))
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base
                            + "\\.icpart\\ShellEx\\"
                            + winassoc.THUMBNAIL_SLOT) as k:
            thumb = winreg.QueryValueEx(k, "")[0]
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base
                            + "\\IITEG.InventCraft.Drawing\\ShellEx\\"
                            + winassoc.PREVIEW_SLOT) as k:
            prev = winreg.QueryValueEx(k, "")[0]
        check("a part asks it for thumbnails, a drawing for previews",
              thumb == winassoc.THUMBNAIL_CLSID
              and prev == winassoc.PREVIEW_CLSID, (thumb, prev))
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + "\\CLSID\\"
                            + winassoc.PREVIEW_CLSID) as k:
            appid = winreg.QueryValueEx(k, "AppID")[0]
        check("previews run in Windows' own preview host",
              appid == winassoc.PREVHOST_APPID, appid)
    finally:
        wipe(r"Software\IITEG-tests")

print("Explorer is given a copy, never the installation's own DLL")
import tempfile  # noqa: E402
spot = tempfile.mkdtemp(prefix="ic_shellcopy_")
copy = winassoc.shell_copy(winassoc.shell_dll(), spot)
check("a copy outside the installation, by what is in it",
      copy and os.path.isfile(copy) and copy.startswith(spot)
      and open(copy, "rb").read() == open(winassoc.shell_dll(), "rb").read(),
      copy)
check("the same build gives the same copy",
      winassoc.shell_copy(winassoc.shell_dll(), spot) == copy)
other = os.path.join(spot, "other.dll")
with open(other, "wb") as handle:
    handle.write(b"a newer build")
newer = winassoc.shell_copy(other, spot)
check("a new build lands beside it, and the old one is cleared",
      newer != copy and os.path.isfile(newer) and not os.path.exists(copy),
      (newer, copy))

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
