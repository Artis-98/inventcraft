# PyInstaller build for InventCraft on macOS (Apple Silicon and Intel).
#
# Modelled on tools/inventcraft_linux.spec: the OCCT Python module links its
# libraries with @loader_path, which PyInstaller follows the way ldd is
# followed on Linux, so no hand copying of DLL folders is needed the way
# tools/inventcraft.spec does it on Windows.  Run from the repository root:
#
#   .venv/bin/pyinstaller --noconfirm tools/inventcraft_macos.spec
#
# which lays out dist/InventCraft.app.  First launch is from a terminal
# (or `open dist/InventCraft.app`); Finder double-click on an unsigned
# build is stopped by Gatekeeper until the folder is ad-hoc signed:
#
#   codesign --deep --force -s - dist/InventCraft.app

import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs

ROOT = Path(SPECPATH).parent
VERSION = os.environ.get("INVENTCRAFT_VERSION", "0.0.0")
# made from tools/macos/inventcraft-1024.png by .github/workflows/macos.yml,
# which has iconutil; a build without it simply has the default icon
ICON = ROOT / "build" / "InventCraft.icns"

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
    # the beaver, for the window, the Dock and the start page
    (str(ROOT / "inventcraft" / "ui" / "brand"), "inventcraft/ui/brand"),
    # the guides and skill an AI agent reads through the MCP server
    (str(ROOT / "inventcraft" / "mcp" / "skills"), "inventcraft/mcp/skills"),
]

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

app = BUNDLE(
    coll,
    name="InventCraft.app",
    bundle_identifier="com.iiteg.inventcraft",
    icon=str(ICON) if ICON.exists() else None,
    info_plist={
        "CFBundleName": "InventCraft",
        "CFBundleDisplayName": "InventCraft",
        "CFBundleShortVersionString": VERSION,
        "CFBundleVersion": VERSION,
        "NSHighResolutionCapable": True,
        # PySide6's wheels need macOS 13
        "LSMinimumSystemVersion": "13.0",
        "NSHumanReadableCopyright": "SIA IITEG, MIT licence",
    },
)
