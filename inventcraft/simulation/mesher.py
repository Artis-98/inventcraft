"""Which build of Netgen meshes here: processors without AVX2 get their own.

The ready-made Netgen is built for processors with AVX2, and on one without
it the system ends the solver at its first such instruction (GitHub #179).
A packaged InventCraft has Netgen's few built files a second time, built
from the same source without it, in the folder ``netgen_plain``
(tools/simulation_bundle.py, tools/netgen_plain.py).  They are loaded in
place of the others only where the processor asks for it, so nobody else
meshes any slower.  Everything else of Netgen, and the OpenCASCADE it uses,
is there once.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import sys
from typing import Dict, List

FOLDER = "netgen_plain"
# for a run from source, and for the tests: where such a build lies
ASKED = "INVENTCRAFT_NETGEN_PLAIN"


def has_avx2() -> bool:
    """Whether this processor, and the system on it, know AVX2."""
    if sys.platform == "win32":
        import ctypes
        try:
            return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
        except (AttributeError, OSError):
            return True
    if sys.platform == "linux":
        try:
            with open("/proc/cpuinfo", encoding="utf-8",
                      errors="replace") as fh:
                for line in fh:
                    if line.startswith("flags"):
                        return "avx2" in line.split()
        except OSError:
            pass
    return True


def folder() -> str:
    """The build without AVX2, or "" when there is none here."""
    place = os.environ.get(ASKED, "")
    if not place and getattr(sys, "frozen", False):
        place = os.path.join(getattr(sys, "_MEIPASS", ""), FOLDER)
    return place if place and os.path.isdir(place) else ""


def modules(place: str) -> Dict[str, str]:
    """The Python modules among its files: {full name: file}."""
    out = {}
    for name in ("netgen.libngpy", "pyngcore.pyngcore"):
        for end in importlib.machinery.EXTENSION_SUFFIXES:
            path = os.path.join(place, *name.split(".")) + end
            if os.path.isfile(path):
                out[name] = path
                break
    return out


class _Plain:
    """Finds those modules in that folder, before anybody else is asked."""

    def __init__(self, found: Dict[str, str]) -> None:
        self.found = found

    def find_spec(self, name, path=None, target=None):
        file = self.found.get(name)
        return importlib.util.spec_from_file_location(name, file) \
            if file else None


def _libraries(place: str) -> List[str]:
    out = []
    for base, _dirs, files in os.walk(place):
        for name in sorted(files):
            if name.endswith(".dll") or (
                    ".so" in name and not name.startswith(
                        ("libngpy", "pyngcore"))):
                out.append(os.path.join(base, name))
    return out


def _occt() -> None:
    """OpenCASCADE, which Netgen's libraries need: a packaged InventCraft
    has it in the netgen folder, the wheel netgen-occt where it says."""
    if sys.platform != "win32":
        return                  # solver._libraries has loaded it
    places = {os.path.join(getattr(sys, "_MEIPASS", ""), "netgen")} \
        if getattr(sys, "frozen", False) else set()
    if not places:
        from importlib import metadata
        places = {os.path.dirname(os.path.realpath(str(f.locate())))
                  for f in metadata.files("netgen-occt") or ()
                  if f.name.startswith("TK") and f.name.endswith(".dll")}
    for place in places:
        os.add_dll_directory(place)


_DONE = False


def prepare() -> bool:
    """Before Netgen is imported: on a processor without AVX2, load the
    other build's libraries, which then are the ones its modules find by
    name.  True when that build is the one in use."""
    global _DONE
    if not _DONE and "netgen" not in sys.modules:
        _DONE = _choose()
    return _DONE


def _choose() -> bool:
    place = "" if has_avx2() else folder()
    found = modules(place) if place else {}
    if len(found) < 2:
        return False
    import ctypes
    _occt()
    if sys.platform == "win32":
        for file in found.values():
            os.add_dll_directory(os.path.dirname(os.path.abspath(file)))
    left = _libraries(place)
    while left:
        again, why = [], None
        for path in left:       # each may need another one first
            try:
                ctypes.CDLL(os.path.abspath(path), mode=ctypes.RTLD_GLOBAL)
            except OSError as exc:
                again.append(path)
                why = exc
        if len(again) == len(left):
            raise ImportError("the mesher for this processor cannot be "
                              "loaded: %s" % why)
        left = again
    sys.meta_path.insert(0, _Plain(found))
    return True
