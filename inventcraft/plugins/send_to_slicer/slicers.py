"""Which slicers are on this computer, and where."""
from __future__ import annotations

import glob
import os
import shutil
import sys

# name: (Windows folder and program, Mac app, Linux commands, Flatpak id)
KNOWN = {
    "OPF Slicer": (["OPF/OPF.exe"], "OPF", ["opf-slicer"], ""),
    "Bambu Studio": (["Bambu Studio/bambu-studio.exe"], "BambuStudio",
                     ["bambu-studio", "BambuStudio"],
                     "com.bambulab.BambuStudio"),
    "OrcaSlicer": (["OrcaSlicer/orca-slicer.exe"], "OrcaSlicer",
                   ["orca-slicer", "OrcaSlicer"], "io.github.softfever."
                   "OrcaSlicer"),
    "PrusaSlicer": (["Prusa3D/PrusaSlicer/prusa-slicer.exe"],
                    "PrusaSlicer", ["prusa-slicer", "PrusaSlicer"],
                    "com.prusa3d.PrusaSlicer"),
    "SuperSlicer": (["SuperSlicer/superslicer.exe"], "SuperSlicer",
                    ["superslicer"], "com.github.supermerill.SuperSlicer"),
    "Anycubic Slicer Next": (["AnycubicSlicerNext/AnycubicSlicerNext.exe"],
                             "AnycubicSlicerNext",
                             ["anycubic-slicer-next"], ""),
    "Creality Print": (["Creality/Creality Print*/CrealityPrint.exe"],
                       "Creality Print", ["creality-print"], ""),
    "Cura": (["UltiMaker Cura*/UltiMaker-Cura.exe"], "UltiMaker Cura",
             ["cura"], "com.ultimaker.cura"),
}


def _windows(places) -> str:
    roots = [os.environ.get(k, "") for k in (
        "ProgramFiles", "ProgramW6432", "ProgramFiles(x86)")]
    local = os.environ.get("LOCALAPPDATA", "")
    if local:
        roots.append(os.path.join(local, "Programs"))
    for place in places:
        for root in roots:
            if not root:
                continue
            found = sorted(glob.glob(os.path.join(
                glob.escape(root), *place.split("/"))))
            if found:
                return found[-1]            # the newest of several
    return ""


def installed() -> dict:
    """{name: the command that starts it} for the slicers found."""
    out = {}
    for name, (windows, app, commands, flatpak) in KNOWN.items():
        if sys.platform == "win32":
            found = _windows(windows)
            if found:
                out[name] = [found]
        elif sys.platform == "darwin":
            for root in ("/Applications", os.path.expanduser(
                    "~/Applications")):
                if os.path.isdir(os.path.join(root, app + ".app")):
                    out[name] = ["open", "-a", os.path.join(
                        root, app + ".app")]
                    break
        else:
            found = next((w for w in map(shutil.which, commands) if w), "")
            if found:
                out[name] = [found]
            elif flatpak and any(os.path.isdir(os.path.join(
                    root, "app", flatpak)) for root in (
                    "/var/lib/flatpak", os.path.expanduser(
                        "~/.local/share/flatpak"))):
                out[name] = ["flatpak", "run",
                             "--file-forwarding", flatpak]
    return out


def command_for(start: list, path: str) -> list:
    if start[:1] == ["flatpak"]:
        # the sandbox sees only what is handed to it
        return start + ["@@", path, "@@"]
    return start + [path]
