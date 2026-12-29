"""Only an installed Windows build should suggest the installer."""
import os
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import harness  # noqa: F401
from inventcraft.ui import updater


def banner(files, allowed=True, jump=True):
    controller = SimpleNamespace(banner=Mock())
    release = SimpleNamespace(version="7.8.9", needs_reinstall=jump, notes="")
    with patch.object(sys, "platform", "win32"), \
            patch.object(sys, "frozen", True, create=True), \
            patch.object(updater.update, "can_update", return_value=(allowed, "locked")), \
            patch("os.listdir", return_value=files), patch("os.path.isfile", return_value=True):
        updater.UpdateController._found(controller, release, False)
    return controller.banner


for allowed in (True, False):
    message = banner(["InventCraft.exe", "unins000.dat"], allowed)
    message.problem.assert_called_once()
    text = message.problem.call_args.args[0]
    assert "InventCraft-7.8.9-windows-x64.tar.xz" in text and "installer" not in text, text
installed = banner(["UNINS003.EXE"])
assert "Download the installer" in installed.problem.call_args.args[0]
banner([], jump=False).offer.assert_called_once_with("7.8.9", "")
banner(["unins000.exe"], allowed=False).offer.assert_called_once_with("7.8.9", "", "locked")
print("Portable and installed update messages passed")
