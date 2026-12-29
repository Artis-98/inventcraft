"""InventCraft's file types in Windows Explorer: each kind its own icon.

The installer registers them (tools/installer.iss), but only when it runs,
and an installed copy updates itself without running it again.  So a copy
first installed before the file types had their own icons, or installed
with the box unticked, never got them, and Explorer showed every
InventCraft file as a blank page.  This does the same registration from
the program itself, for the current user, when it starts: the same
ProgIDs and icons as the installer, pointed at wherever this copy is.

It only ever writes under HKEY_CURRENT_USER\\Software\\Classes, and it
leaves alone an extension that some other program has been given; a
choice the user made in Explorer ("Open with... Always") is theirs and is
not touched either.
"""

from __future__ import annotations

import os
import sys
from typing import Dict, List, Tuple

PROGIDS: Dict[str, Tuple[str, str]] = {
    "IITEG.InventCraft.Part": ("InventCraft Part", "part.ico"),
    "IITEG.InventCraft.Assembly": ("InventCraft Assembly", "assembly.ico"),
    "IITEG.InventCraft.Cam": ("InventCraft CAM Sheet", "cam.ico"),
    "IITEG.InventCraft.Drawing": ("InventCraft Drawing", "drawing.ico"),
}
EXTENSIONS: Dict[str, str] = {
    ".icpart": "IITEG.InventCraft.Part", ".icasm": "IITEG.InventCraft.Assembly",
    ".iccam": "IITEG.InventCraft.Cam", ".icdraw": "IITEG.InventCraft.Drawing",
}


MIME_TYPES: Dict[str, str] = {
    "IITEG.InventCraft.Part": "application/x-inventcraft-part",
    "IITEG.InventCraft.Assembly": "application/x-inventcraft-assembly",
    "IITEG.InventCraft.Cam": "application/x-inventcraft-cam",
    "IITEG.InventCraft.Drawing": "application/x-inventcraft-drawing",
}


# ProgIDs that are this program's, under its old name too: an extension a
# DATUM copy registered is InventCraft's to take over, not "another
# program's", or the file icons stay pointed at the old copy for good
OURS = ("IITEG.InventCraft.", "IITEG.DATUM.")


# the Explorer extension (tools/shellext): a thumbnail for Large icons and
# a picture in the preview pane, both from the thumbnail.png every document
# carries.  Its classes, and the slots Windows looks them up by.
THUMBNAIL_CLSID = "{6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D01}"
PREVIEW_CLSID = "{6F2C3B9E-2D1A-4E57-9A43-1C8E5B7A1D02}"
THUMBNAIL_SLOT = "{e357fccd-a995-4576-b01f-234630154e96}"
PREVIEW_SLOT = "{8895b1c6-b41f-4c1c-a562-0d564250836f}"
# Windows' own host for preview handlers, the 64 bit one
PREVHOST_APPID = "{6d2b5079-2f0b-48dd-ab7f-97cec514d30b}"
PREVIEW_HANDLERS = r"Software\Microsoft\Windows\CurrentVersion\PreviewHandlers"


def shell_dll() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "assets", "shell", "InventCraftShell.dll")


def shell_plan(dll: str) -> List[Tuple[str, str, str]]:
    """Every (key under Software\\Classes, value name, value) the Explorer
    extension wants: its two classes, and the slots on each document kind
    that point at them."""
    out = []
    for clsid, title in ((THUMBNAIL_CLSID, "InventCraft Thumbnail"),
                         (PREVIEW_CLSID, "InventCraft Preview")):
        key = "CLSID\\" + clsid
        out.append((key, "", title))
        out.append((key + "\\InprocServer32", "", dll))
        out.append((key + "\\InprocServer32", "ThreadingModel", "Apartment"))
    out.append(("CLSID\\" + PREVIEW_CLSID, "AppID", PREVHOST_APPID))
    out.append(("CLSID\\" + PREVIEW_CLSID, "DisplayName",
                "InventCraft Preview"))
    for name in list(EXTENSIONS) + list(PROGIDS):
        out.append((name + "\\ShellEx\\" + THUMBNAIL_SLOT, "",
                    THUMBNAIL_CLSID))
        out.append((name + "\\ShellEx\\" + PREVIEW_SLOT, "", PREVIEW_CLSID))
    return out


def shell_copy(dll: str, folder: str = "") -> str:
    """The extension as Explorer is given it: a copy kept outside the
    installation, one folder per build of it.

    Explorer loads the DLL into itself and holds it as long as it runs, and
    a file held like that cannot be replaced, so an update writing a new
    one over it in the installation would fail.  The copy is named by what
    is in it, so a new build lands beside the old one and the old one is
    let go of when Explorer next starts; ones no longer registered are
    cleared away when they can be.  "" when it cannot be made.
    """
    import hashlib
    import shutil
    try:
        with open(dll, "rb") as handle:
            digest = hashlib.sha256(handle.read()).hexdigest()[:16]
    except OSError:
        return ""
    if not folder:
        from ..core import prefs
        folder = os.path.join(prefs.config_dir(), "shell")
    target = os.path.join(folder, digest, os.path.basename(dll))
    try:
        if not os.path.isfile(target):
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(dll, target + ".part")
            os.replace(target + ".part", target)
        for other in os.listdir(folder):
            if other != digest:
                shutil.rmtree(os.path.join(folder, other), ignore_errors=True)
    except OSError:
        return ""
    return target


def register_shell(dll: str = "", base: str = r"Software\Classes") -> int:
    """Put the Explorer extension in place for the current user, when the
    DLL is there.  How many values it wrote."""
    if sys.platform != "win32":
        return 0
    import winreg
    dll = dll or shell_dll()
    if not os.path.isfile(dll):
        return 0
    if base == r"Software\Classes":
        dll = shell_copy(dll) or dll
    written = 0
    for key, name, value in shell_plan(dll):
        path = base + "\\" + key
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                if winreg.QueryValueEx(k, name)[0] == value:
                    continue
        except OSError:
            pass
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0,
                                winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, value)
        written += 1
    # Windows runs a thumbnail provider in a separate process of its own,
    # which does not see classes registered for one user only, so every
    # thumbnail came back "class not registered".  In Explorer's own
    # process it is found; the provider reads only the picture out of the
    # document (tools/shellext), so it is safe to have there.
    path = base + "\\CLSID\\" + THUMBNAIL_CLSID
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
            try:
                have = winreg.QueryValueEx(k, "DisableProcessIsolation")[0]
            except OSError:
                have = None
            if have != 1:
                winreg.SetValueEx(k, "DisableProcessIsolation", 0,
                                  winreg.REG_DWORD, 1)
                written += 1
    except OSError:
        pass
    if base == r"Software\Classes":
        # the preview pane lists the handlers it may use here
        try:
            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,
                                    PREVIEW_HANDLERS, 0,
                                    winreg.KEY_READ | winreg.KEY_SET_VALUE
                                    ) as k:
                try:
                    have = winreg.QueryValueEx(k, PREVIEW_CLSID)[0]
                except OSError:
                    have = None
                if have != "InventCraft Preview":
                    winreg.SetValueEx(k, PREVIEW_CLSID, 0, winreg.REG_SZ,
                                      "InventCraft Preview")
                    written += 1
        except OSError:
            pass
    return written


def icon_folder() -> str:
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "assets", "filetypes")


def plan(exe: str, folder: str) -> List[Tuple[str, str]]:
    """Every (key under Software\\Classes, value) this copy wants."""
    out = []
    for progid, (title, ico) in PROGIDS.items():
        out.append((progid, title))
        out.append((progid + "\\DefaultIcon",
                    '"%s"' % os.path.join(folder, ico)))
        out.append((progid + "\\shell\\open\\command",
                    '"%s" "%%1"' % exe))
    for ext, progid in EXTENSIONS.items():
        out.append((ext, progid))
    return out


def register(exe: str = "", folder: str = "",
             base: str = r"Software\Classes") -> int:
    """Write what is missing or out of date.  Returns how many values it
    wrote; 0 when everything was already in place, or off Windows."""
    if sys.platform != "win32":
        return 0
    import winreg
    exe = exe or sys.executable
    folder = folder or icon_folder()
    if not all(os.path.exists(os.path.join(folder, ico))
               for _t, ico in PROGIDS.values()):
        return 0
    written = 0
    for key, value in plan(exe, folder):
        path = base + "\\" + key
        current = None
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path) as k:
                current = winreg.QueryValueEx(k, "")[0]
        except OSError:
            current = None
        if key.startswith(".") and current and not current.startswith(
                OURS):
            continue        # another program's: leave it be
        if current == value:
            continue
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, path, 0,
                                winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, value)
        written += 1
    # the MIME type of each ending InventCraft owns, as Linux has them, so
    # a browser or mail program knows what it is handed (FreeCAD #17727)
    for ext, progid in EXTENSIONS.items():
        path = base + "\\" + ext
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0,
                                winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                if winreg.QueryValueEx(k, "")[0] != progid:
                    continue
                mime = MIME_TYPES[progid]
                try:
                    have = winreg.QueryValueEx(k, "Content Type")[0]
                except OSError:
                    have = None
                if have != mime:
                    winreg.SetValueEx(k, "Content Type", 0, winreg.REG_SZ,
                                      mime)
                    written += 1
        except OSError:
            continue
    try:
        written += register_shell(base=base)
    except OSError:
        pass
    if written and base == r"Software\Classes":
        # Explorer redraws file icons only once it is told they changed
        try:
            import ctypes
            ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None,
                                                 None)
        except Exception:  # noqa: BLE001
            pass
    return written


def has_uninstaller() -> bool:
    """Inno Setup leaves an uninstaller beside the executable, even in a custom folder."""
    folder = os.path.dirname(os.path.abspath(sys.executable))
    try:
        return any(name.lower().startswith("unins") and name.lower().endswith(".exe")
                   and os.path.isfile(os.path.join(folder, name))
                   for name in os.listdir(folder))
    except OSError:
        return False


def register_if_installed() -> int:
    """On start, in an installed (frozen) copy only: running from the
    source tree must not point Explorer at a Python interpreter."""
    if not getattr(sys, "frozen", False):
        return 0
    # nor a copy run from the temp folder, an unpacked archive or a test,
    # which would point every file's icon at a folder about to be deleted
    import tempfile
    here = os.path.normcase(os.path.abspath(sys.executable))
    temp = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
    if here.startswith(temp + os.sep):
        return 0
    try:
        if not has_uninstaller():
            return 0
        return register()
    except Exception:  # noqa: BLE001
        return 0
