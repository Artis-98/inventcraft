# PyInstaller build for InventCraft.  Run it through tools/release.py, not by
# hand, so the version written into the executable matches the tag.
#
# Two things here are not boilerplate and will break the build if they are
# removed.
#
# The first is the VTK bundle.  cadquery-ocp links OpenCASCADE's VTK
# bridge into one monolithic OCP.pyd, so the VTK DLLs have to be present
# even though InventCraft never imports VTK and has no use for it: with them
# absent, OCP fails at import with "DLL load failed" and the application
# does not start.  They also have to keep their folder names, because
# OCP/__init__.py calls os.add_dll_directory on vtk.libs and
# cadquery_ocp.libs by name and throws if those folders are not there.
# PyInstaller cannot see any of this, because nothing imports them: the
# dependency is a link, not an import.
#
# The second is the exclude list.  PySide6 ships around forty modules and
# InventCraft imports five of them, so most of that is dead weight worth several
# hundred megabytes.  vtkmodules is the Python half of VTK, which really
# is unused and really can go; only the DLLs are needed.

import os
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

ROOT = Path(SPECPATH).parent
SITE = Path(sys.prefix) / "Lib" / "site-packages"
VERSION = os.environ.get("INVENTCRAFT_VERSION", "0.0.0")


def dll_folder(name):
    """Every DLL in one of the wheel-repair folders, keeping the folder."""
    folder = SITE / name
    if not folder.is_dir():
        raise SystemExit(
            "%s is missing from the environment.  OCP will not load "
            "without it; install cadquery-ocp before building." % name)
    return [(str(p), name) for p in folder.glob("*.dll")]


binaries = dll_folder("vtk.libs") + dll_folder("cadquery_ocp.libs")
binaries += collect_dynamic_libs("OCP")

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

# Qt modules InventCraft actually uses: Core, Gui, Widgets, Svg, PrintSupport,
# Multimedia for writing Studio's MP4 videos (ui/video.py), and
# Network for its local pipe (the agent bridge).
# Everything else in PySide6 goes.  WebEngine alone is a few hundred
# megabytes and would be downloaded again by anybody updating.
excluded_qt = [
    "PySide6.Qt3DAnimation", "PySide6.Qt3DCore", "PySide6.Qt3DExtras",
    "PySide6.Qt3DInput", "PySide6.Qt3DLogic", "PySide6.Qt3DRender",
    "PySide6.QtBluetooth", "PySide6.QtCharts", "PySide6.QtDataVisualization",
    "PySide6.QtDBus", "PySide6.QtDesigner", "PySide6.QtHelp",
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
    "vtkmodules", "vtk",              # the DLLs stay, the Python does not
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
        # cryptography is used only through a late import when a release
        # signature is checked, so nothing static points at it
        "cryptography.hazmat.primitives.asymmetric.ed25519",
        # and the network certificate for agents (mcp/access.py)
        "cryptography.x509", "cryptography.hazmat.primitives.asymmetric.ec",
    ],
    excludes=excludes,
    noarchive=False,
)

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
    upx=False,                 # UPX changes every byte, which would make
                               # every update a full download
    console=False,
    icon=str(ROOT / "tools" / "inventcraft.ico")
    if (ROOT / "tools" / "inventcraft.ico").exists() else None,
    version=str(ROOT / "build" / "version-info.txt")
    if (ROOT / "build" / "version-info.txt").exists() else None,
)

# One directory, never one file.  A one-file build unpacks the whole
# seven hundred megabytes into the temp folder on every single launch,
# and it makes per-file updates impossible: there would be one enormous
# file, and every release would change all of it.
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="InventCraft",
)
