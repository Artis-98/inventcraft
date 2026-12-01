"""DWG out, by way of the ODA File Converter.

DWG is AutoCAD's own closed format, and no open library writes it well
enough to hand to someone else's AutoCAD.  So, as FreeCAD does, the DXF is
written as always and the Open Design Alliance's free File Converter turns
it into a DWG.  It is installed by the user from opendesign.com; nothing is
downloaded or bundled here.  Where it is not installed, saving a DWG says
so plainly, and the DXF, which every CAD program opens, is always there.
"""

from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile
from typing import Callable, List, Optional

DOWNLOAD = "https://www.opendesign.com/guestfiles/oda_file_converter"
# the DWG every AutoCAD since 2018 opens
VERSION = "ACAD2018"


class DwgError(RuntimeError):
    pass


def _candidates() -> List[str]:
    found: List[str] = []
    named = os.environ.get("INVENTCRAFT_ODA", "")
    if named:
        found.append(named)
    if sys.platform.startswith("win"):
        for root in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                     os.environ.get("ProgramFiles(x86)",
                                    r"C:\Program Files (x86)")):
            # the folder carries the version: ODAFileConverter 26.4.0
            found.extend(sorted(glob.glob(os.path.join(
                root, "ODA", "ODAFileConverter*", "ODAFileConverter.exe")),
                reverse=True))
    elif sys.platform == "darwin":
        found.append("/Applications/ODAFileConverter.app/Contents/MacOS/"
                     "ODAFileConverter")
    else:
        found.extend(("/usr/bin/ODAFileConverter",
                      "/usr/local/bin/ODAFileConverter"))
    on_path = shutil.which("ODAFileConverter")
    if on_path:
        found.append(on_path)
    return found


def converter() -> Optional[str]:
    """The ODA File Converter, where it is installed."""
    for path in _candidates():
        if path and os.path.isfile(path):
            return path
    return None


def missing_message() -> str:
    return ("Saving a DWG needs the free ODA File Converter, which "
            "InventCraft uses to turn its DXF into a DWG. Install it from "
            "%s and save again, or save as DXF, which AutoCAD opens too."
            % DOWNLOAD)


def dxf_to_dwg(dxf_path: str, dwg_path: str, version: str = VERSION,
               timeout: float = 120.0) -> str:
    """A DXF file converted to a DWG at ``dwg_path``."""
    tool = converter()
    if tool is None:
        raise DwgError(missing_message())
    work = tempfile.mkdtemp(prefix="ic_dwg_")
    try:
        source, target = os.path.join(work, "in"), os.path.join(work, "out")
        os.makedirs(source)
        os.makedirs(target)
        stem = "drawing"
        shutil.copyfile(dxf_path, os.path.join(source, stem + ".dxf"))
        # input folder, output folder, version, type, recurse, audit, filter
        command = [tool, source, target, version, "DWG", "0", "1", "*.DXF"]
        flags = 0
        if sys.platform.startswith("win"):
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        env = dict(os.environ)
        if sys.platform.startswith("linux") and not env.get("DISPLAY") \
                and not env.get("WAYLAND_DISPLAY"):
            env.setdefault("QT_QPA_PLATFORM", "offscreen")
        try:
            subprocess.run(command, capture_output=True, timeout=timeout,
                           creationflags=flags, env=env)
        except subprocess.TimeoutExpired:
            raise DwgError("The ODA File Converter took too long.")
        except OSError as exc:
            raise DwgError("The ODA File Converter would not start: %s"
                           % exc)
        made = [p for p in glob.glob(os.path.join(target, "*"))
                if p.lower().endswith(".dwg")]
        if not made:
            log = glob.glob(os.path.join(target, "*.err"))
            detail = ""
            if log:
                with open(log[0], encoding="utf-8", errors="replace") as h:
                    detail = " " + h.read().strip()[:300]
            raise DwgError("The ODA File Converter made no DWG." + detail)
        folder = os.path.dirname(os.path.abspath(dwg_path))
        if folder:
            os.makedirs(folder, exist_ok=True)
        shutil.move(made[0], dwg_path)
        return dwg_path
    finally:
        shutil.rmtree(work, ignore_errors=True)


def save_as(path: str, write_dxf: Callable[[str], str]) -> str:
    """Write through ``write_dxf``, which saves a DXF at the path it is
    given, and convert to DWG when ``path`` asks for one."""
    if not path.lower().endswith(".dwg"):
        return write_dxf(path)
    # say so before any work when the converter is not there
    if converter() is None:
        raise DwgError(missing_message())
    work = tempfile.mkdtemp(prefix="ic_dxf_")
    try:
        written = write_dxf(os.path.join(work, "drawing.dxf"))
        return dxf_to_dwg(written, path)
    finally:
        shutil.rmtree(work, ignore_errors=True)
