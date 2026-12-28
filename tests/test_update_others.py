"""Restarting to update with other InventCraft copies running from the
same installation (0.5.1): an AI agent's MCP server held InventCraft.exe
open and the update could not replace it.  The updater now finds them,
stops the agent servers, and asks for other windows to be closed."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import swap  # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


check("an MCP server is an agent's",
      swap.is_agent_server('"C:\P\InventCraft.exe" --mcp'))
check("so is one with more after it",
      swap.is_agent_server('"C:\P\InventCraft.exe" --mcp --tools all'))
check("a window is not",
      not swap.is_agent_server('"C:\P\InventCraft.exe" part.icpart'))
check("nor is a file that has mcp in its name",
      not swap.is_agent_server('"C:\P\InventCraft.exe" C:\mcp\a.icpart'))
empty = tempfile.mkdtemp(prefix="ic_noinstall_")
found = swap.others(empty)
check("nothing runs from an empty folder", found == [], found)
here = swap.others(os.path.dirname(sys.executable))
check("this process is never among the others",
      all(pid != os.getpid() for pid, _c in here))
import subprocess  # noqa: E402
real = subprocess.run
subprocess.run = lambda *a, **k: real(
    [sys.executable, "-c", "import sys; sys.stdout.buffer.write(b'7 \x84\x81')"],
    **k)
try:
    swap.others(os.getcwd())
    read = True
except Exception as exc:                                # noqa: BLE001
    read = exc
finally:
    subprocess.run = real
check("a program with odd letters in its name is no trouble", read is True,
      read)
check("the swap tries a held file for ten seconds", "/R:10 /W:1" in
      swap.script_for("C:\I", "C:\I\.staging", "C:\I\I.exe", 1))
# Every window has rebuild workers of its own from the start. Counted as
# windows, they refused every Restart Now from 0.6.3 to 0.6.7.
EXE = '"C:\\P\\InventCraft.exe" '
check("a worker, a solver and an agent's host are helpers",
      all(swap.is_helper(EXE + a) for a in
          ("--worker", "--simulate C:\\t\\job", "--headless --serve")))
check("a window and an agent's server are not",
      not any(swap.is_helper(EXE + a) for a in
              ("", "C:\\--worker\\a.icpart", "--mcp")))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6 import QtWidgets  # noqa: E402
from inventcraft.ui import updater  # noqa: E402

said, ended = [], []
QtWidgets.QMessageBox.information = lambda *a: said.append(a[2])
QtWidgets.QMessageBox.question = lambda *a: (
    said.append(a[2]), QtWidgets.QMessageBox.Ok)[1]
swap.stop = lambda pids: ended.extend(pids)


def restart(*running):
    """Whether the restart may go on, with these beside this window."""
    said.clear(), ended.clear()
    swap.others = lambda target=None: [
        (i + 1, EXE + a) for i, a in enumerate(running)]
    held = updater.UpdateController.__new__(updater.UpdateController)
    held.host = None
    return updater.UpdateController._others_closed(held)


check("this window's own workers do not stop the restart",
      restart(*["--worker"] * 8) and not said and len(ended) == 8,
      (said, ended))
check("another window does, and nothing is ended",
      not restart("--worker", "a.icpart", "--mcp") and not ended
      and "(1)" in said[0], (said, ended))
check("an agent's server is asked about, and goes with the workers",
      restart("--mcp", "--worker") and len(said) == 1
      and sorted(ended) == [1, 2], (said, ended))

print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
