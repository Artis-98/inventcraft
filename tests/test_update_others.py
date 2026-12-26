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
print()
if FAILS:
    print("%d FAILURES: %s" % (len(FAILS), ", ".join(FAILS)))
    sys.exit(1)
print("all passed")
