"""What the static simulation needs in a packaged InventCraft.

Netgen brings an OpenCASCADE of its own (the netgen-occt wheel), which it
finds through that wheel's metadata: paths that point outside a packaged
program's folder. So its libraries go into the netgen folder and the
metadata stays out; simulation/solver.py loads them from there. The three
PyInstaller specs share this.
"""
import importlib.metadata as metadata
import importlib.util
import platform
import sys
from pathlib import Path

# its own window, which nothing here opens
NOT = ("nggui", "togl")


def collect():
    """(binaries, hidden imports) for the mesher and the solver."""
    if sys.platform == "linux" and platform.machine() != "x86_64":
        # Netgen has no wheels for ARM; the app then says it is not there
        return [], []
    try:
        from PyInstaller.utils.hooks import collect_submodules
        files = metadata.files("netgen-occt")
        netgen = Path(importlib.util.find_spec("netgen").origin).parent
        importlib.util.find_spec("pyamg").origin
        importlib.util.find_spec("scipy").origin
    except (metadata.PackageNotFoundError, AttributeError) as exc:
        raise SystemExit("the simulation is not in this environment (%s): "
                         "pip install netgen-mesher scipy pyamg" % exc)
    binaries = [(str(p.locate().resolve()), "netgen") for p in files
                if p.name.endswith(".dll") or p.name.startswith("libTK")]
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
    return binaries, hidden
