"""What the static simulation needs in a packaged InventCraft.

Netgen brings an OpenCASCADE of its own (the netgen-occt wheel), which it
finds through that wheel's metadata: paths that point outside a packaged
program's folder. So its libraries go into the netgen folder and the
metadata stays out; simulation/solver.py loads them from there. The three
PyInstaller specs share this.
"""
import importlib.metadata as metadata
import importlib.util
import os
import platform
import sys
from pathlib import Path

# its own window, which nothing here opens
NOT = ("nggui", "togl")


def _occ(name):
    return name.startswith(("TK", "libTK")) and not name.endswith(".lib")


def trim(analysis):
    """Out of what PyInstaller found by itself: that wheel's metadata,
    which without its file list stops Netgen from starting, and second
    copies of the libraries collect() put in the netgen folder."""
    analysis.datas = [d for d in analysis.datas
                      if not d[0].startswith("netgen_occt")]
    if sys.platform == "darwin":
        return
    ours = {Path(d[0]).name for d in analysis.binaries
            if Path(d[0]).parent.name == "netgen"}
    for name in ("binaries", "datas"):
        setattr(analysis, name, [
            d for d in getattr(analysis, name)
            if not (_occ(Path(d[0]).name) and Path(d[0]).name in ours
                    and Path(d[0]).parent.name != "netgen")])


def plain():
    """Netgen's built files for processors without AVX2, as data: they are
    only looked at where they are wanted (inventcraft/simulation/mesher.py).
    INVENTCRAFT_NETGEN_PLAIN names their folder, which tools/netgen_plain.py
    makes."""
    top = os.environ.get("INVENTCRAFT_NETGEN_PLAIN", "")
    if not top or not os.path.isdir(top):
        if sys.platform != "darwin":
            print("NOTE: no mesher for processors without AVX2 in this "
                  "build: INVENTCRAFT_NETGEN_PLAIN names none")
        return []
    return [(str(p), str(Path("netgen_plain")
                         / p.relative_to(top).parent))
            for p in sorted(Path(top).rglob("*")) if p.is_file()]


def collect():
    """(binaries, hidden imports, data files) for the mesher and the solver."""
    if sys.platform == "linux" and platform.machine() != "x86_64":
        # Netgen has no wheels for ARM; the app then says it is not there
        return [], [], []
    try:
        from PyInstaller.utils.hooks import collect_submodules, copy_metadata
        files = metadata.files("netgen-occt")
        netgen = Path(importlib.util.find_spec("netgen").origin).parent
        importlib.util.find_spec("pyamg").origin
        importlib.util.find_spec("scipy").origin
    except (metadata.PackageNotFoundError, AttributeError) as exc:
        raise SystemExit("the simulation is not in this environment (%s): "
                         "pip install netgen-mesher scipy pyamg" % exc)
    # on a Mac PyInstaller follows the links itself, and rewrites them, to
    # the top folder. Netgen for Intel Macs names no OpenCASCADE library it
    # needs, so there they are handed over, to that same folder
    folder = "netgen"
    if sys.platform == "darwin":
        folder = "." if platform.machine() == "x86_64" else None
    binaries = [(str(p.locate().resolve()), folder)
                for p in files if _occ(p.name) and folder]
    for p in netgen.iterdir():
        if (p.suffix in (".dll", ".dylib") or ".so" in p.name) \
                and not any(n in p.name for n in NOT) \
                and not p.name.startswith("libngpy"):
            binaries.append((str(p), "netgen"))
    repaired = netgen.parent / "netgen_mesher.libs"
    if repaired.is_dir():
        binaries += [(str(p), repaired.name) for p in repaired.iterdir()]
    hidden = ["netgen.occ", "netgen.meshing", "netgen.libngpy", "pyngcore"]
    hidden += collect_submodules("pyamg", filter=lambda n: "test" not in n)
    # PyAMG asks its own metadata for its version when it is imported
    return binaries, hidden, copy_metadata("pyamg") + plain()
