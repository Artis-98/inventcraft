# PyInstaller build for InventCraft on Linux.
#
# The Windows build (inventcraft.spec) copies the VTK and OCP DLL folders in by
# hand, because on Windows OCP's link to VTK is invisible to PyInstaller.
# On Linux the wheels are repaired by auditwheel, every library OCP needs
# sits in cadquery_ocp.libs and vtk's own folder with an RPATH pointing at
# it, and PyInstaller follows those links the way ldd does.  So this is the
# same build without the hand copying: the same data, the same excludes.
#
# Built by .github/workflows/linux.yml on an Ubuntu runner.

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

ROOT = Path(SPECPATH).parent

binaries = collect_dynamic_libs("OCP")

# the mesher and solver behind Static Simulation
import sys as _sys
_sys.path.insert(0, str(ROOT / "tools"))
import simulation_bundle
_sim_binaries, _sim_imports, _sim_datas = simulation_bundle.collect()
binaries += _sim_binaries

# the Inventor & Fusion reader (autodesk2sc, MIT or Apache-2.0) ships inside:
# this platform's pinned release fetched, its SHA-256 checked, into the
# plugin's bin folder, which the plugins entry below carries along
import importlib.util as _ilu
_reader = _ilu.spec_from_file_location(
    "ic_reader_tool", str(ROOT / "inventcraft" / "plugins"
                          / "inventor_fusion_import" / "tool.py"))
_reader_tool = _ilu.module_from_spec(_reader)
_reader.loader.exec_module(_reader_tool)
_reader_tool.bundle()

datas = [
    (str(ROOT / "inventcraft" / "templates"), "inventcraft/templates"),
    (str(ROOT / "inventcraft" / "ui" / "assets"), "inventcraft/ui/assets"),
    # the standard parts library: fasteners, bearings, profiles
    (str(ROOT / "inventcraft" / "stdlib"), "inventcraft/stdlib"),
    (str(ROOT / "inventcraft" / "plugins"), "inventcraft/plugins"),
    # the beaver, at every size the window, the taskbar and the start page
    # ask for
    (str(ROOT / "inventcraft" / "ui" / "brand"), "inventcraft/ui/brand"),
    # the guides and skill an AI agent reads through the MCP server
    (str(ROOT / "inventcraft" / "mcp" / "skills"), "inventcraft/mcp/skills"),
]

excluded_qt = [
    "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DRender",
    "PySide6.QtBluetooth", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtDesigner", "PySide6.QtHelp",
    "PySide6.QtHttpServer", "PySide6.QtLocation",
    "PySide6.QtMultimediaWidgets", "PySide6.QtNetworkAuth", "PySide6.QtNfc",
    "PySide6.QtPositioning", "PySide6.QtQml", "PySide6.QtQuick",
    "PySide6.QtQuick3D", "PySide6.QtQuickControls2", "PySide6.QtQuickWidgets",
    "PySide6.QtRemoteObjects", "PySide6.QtScxml", "PySide6.QtSensors",
    "PySide6.QtSerialBus", "PySide6.QtSpatialAudio",
    # QtSerialPort and QtWebSockets stay: the Machine panel talks to CNC
    # controllers over USB serial and FluidNC's WebSocket
    "PySide6.QtSql", "PySide6.QtStateMachine", "PySide6.QtTest",
    "PySide6.QtTextToSpeech", "PySide6.QtUiTools", "PySide6.QtWebChannel",
    "PySide6.QtWebEngineCore", "PySide6.QtWebEngineQuick",
    "PySide6.QtWebEngineWidgets",
    "PySide6.QtXml", "PySide6.QtConcurrent", "PySide6.QtGraphs",
    "PySide6.QtPdfWidgets",   # QtNetwork stays: the agent bridge (QLocalServer)
]

excludes = excluded_qt + [
    "vtkmodules", "vtk",              # the libraries stay, the Python goes
    "matplotlib", "PIL", "pandas", "IPython", "jupyter",
    "tkinter", "pytest",
    "PyInstaller", "setuptools", "pip",
]

# The MCP server (InventCraft --mcp) and its HTTP transport import much of
# what they use late, so nothing static points at it.  Left out when the
# SDK is not installed: the app then says how to get it.
try:
    from PyInstaller.utils.hooks import collect_submodules
    import mcp  # noqa: F401
    _agent_imports = (collect_submodules(
                          "mcp", filter=lambda n: not n.startswith("mcp.cli"))
                      + collect_submodules("uvicorn")
                      + collect_submodules("sse_starlette")
                      + collect_submodules("pydantic_settings")
                      # the AI Chat, and the password stores its key is in
                      + collect_submodules("anthropic")
                      + collect_submodules("keyring"))
except ImportError:
    _agent_imports = []

a = Analysis(
    [str(ROOT / "inventcraft.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas + _sim_datas,
    hiddenimports=_agent_imports + _sim_imports + [
        # imported where the Machine panel opens a link
        "PySide6.QtSerialPort", "PySide6.QtWebSockets",
        "cryptography.hazmat.primitives.asymmetric.ed25519",
        # and the network certificate for agents (mcp/access.py)
        "cryptography.x509", "cryptography.hazmat.primitives.asymmetric.ec",
    ],
    excludes=excludes,
    noarchive=False,
)

# The machine's own graphics stack, and everything a current Mesa driver
# pulls in under it, must come from the machine.  Bundled from the Ubuntu
# 22.04 builder, an older libstdc++, libdrm, zlib or zstd sits first on the
# library path, and the radeonsi or iris driver of a newer distribution
# fails to load against it: the window then has no OpenGL and the 3D view
# cannot start, which is what CachyOS reported (GitHub #3).  These are all
# present wherever there is a desktop with OpenGL, and they only ever grow
# newer symbols, never lose old ones, so the system's copy always serves.
SYSTEM_LIBS = (
    "libGL.so", "libGLX", "libGLdispatch", "libEGL", "libOpenGL",
    "libGLU", "libgbm", "libdrm", "libglapi",
    "libstdc++.so", "libgcc_s.so",
    "libz.so", "libzstd.so", "libexpat.so", "libelf",
    "libX11.so", "libX11-xcb", "libXext", "libXfixes", "libXxf86vm",
    "libXrender", "libXdamage", "libXrandr", "libxshmfence",
    "libxcb.so", "libxcb-dri", "libxcb-glx", "libxcb-present",
    "libxcb-sync", "libxcb-xfixes", "libxcb-randr", "libxcb-shm",
    "libwayland-",
    # an older fontconfig cannot read a newer system's font config, and
    # says so on every start
    "libfontconfig", "libfreetype",
)


def _from_the_system(entry) -> bool:
    """A library PyInstaller took from the build machine's own system.

    Those land at the top of the bundle.  Anything inside a package's own
    folder came with that package's wheel, renamed so nothing else can
    mistake it for the system's copy, and stays.
    """
    dest = entry[0].replace(chr(92), "/")
    return "/" not in dest and dest.startswith(SYSTEM_LIBS)


dropped = sorted(os.path.basename(e[0]) for e in a.binaries
                 if _from_the_system(e))
print("left to the system: %s" % ", ".join(dropped) if dropped
      else "left to the system: nothing was bundled")
a.binaries = [e for e in a.binaries if not _from_the_system(e)]

simulation_bundle.trim(a)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="InventCraft",
    debug=False,
    strip=False,
    upx=False,
    console=False,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="InventCraft",
)
