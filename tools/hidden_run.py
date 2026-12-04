"""Run a command on a hidden Windows desktop, so nothing pops up on screen.

GUI tests open real windows: the 3D view needs a real window for OpenGL,
which rules out Qt's offscreen platform. A second desktop in the same
window station gives them real windows with the graphics card behind them,
on a desktop nobody is looking at. Screenshots taken by the program itself
(QWidget.grab, the 3D view's own framebuffer) work as usual.

    python tools/hidden_run.py [--timeout S] [--log FILE] -- <command...>

Output is written to the log file (default: a temp file), printed when the
command ends, and the command's exit code is passed on.
"""

from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import tempfile
from ctypes import wintypes

DESKTOP = "InventCraftHidden"

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

GENERIC_ALL = 0x10000000
CREATE_UNICODE_ENVIRONMENT = 0x00000400
INFINITE = 0xFFFFFFFF
WAIT_TIMEOUT = 0x00000102


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", wintypes.DWORD), ("lpReserved", wintypes.LPWSTR),
                ("lpDesktop", wintypes.LPWSTR), ("lpTitle", wintypes.LPWSTR),
                ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
                ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
                ("dwXCountChars", wintypes.DWORD),
                ("dwYCountChars", wintypes.DWORD),
                ("dwFillAttribute", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("wShowWindow", wintypes.WORD),
                ("cbReserved2", wintypes.WORD),
                ("lpReserved2", ctypes.c_void_p),
                ("hStdInput", wintypes.HANDLE),
                ("hStdOutput", wintypes.HANDLE),
                ("hStdError", wintypes.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
                ("dwProcessId", wintypes.DWORD),
                ("dwThreadId", wintypes.DWORD)]


user32.CreateDesktopW.restype = wintypes.HANDLE
user32.CreateDesktopW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                                  ctypes.c_void_p, wintypes.DWORD,
                                  wintypes.DWORD, ctypes.c_void_p]
kernel32.CreateProcessW.argtypes = [
    wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
    wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
    ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)]


def run_hidden(command, log_path: str, timeout: float = 0) -> int:
    desk = user32.CreateDesktopW(DESKTOP, None, None, 0, GENERIC_ALL, None)
    if not desk:
        raise OSError(ctypes.get_last_error(), "CreateDesktopW failed")
    # the shell does the redirection, so output lands in the log however the
    # program writes it
    line = 'cmd.exe /c "%s > "%s" 2>&1"' % (
        subprocess.list2cmdline(command), log_path)
    si = STARTUPINFOW()
    si.cb = ctypes.sizeof(si)
    si.lpDesktop = "WinSta0\\" + DESKTOP
    pi = PROCESS_INFORMATION()
    buf = ctypes.create_unicode_buffer(line)
    ok = kernel32.CreateProcessW(None, buf, None, None, False,
                                 CREATE_UNICODE_ENVIRONMENT, None,
                                 os.getcwd(), ctypes.byref(si),
                                 ctypes.byref(pi))
    if not ok:
        user32.CloseDesktop(desk)
        raise OSError(ctypes.get_last_error(), "CreateProcessW failed")
    wait = INFINITE if not timeout else int(timeout * 1000)
    if kernel32.WaitForSingleObject(pi.hProcess, wait) == WAIT_TIMEOUT:
        kernel32.TerminateProcess(pi.hProcess, 124)
        kernel32.WaitForSingleObject(pi.hProcess, 5000)
    code = wintypes.DWORD()
    kernel32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
    kernel32.CloseHandle(pi.hThread)
    kernel32.CloseHandle(pi.hProcess)
    user32.CloseDesktop(desk)
    return code.value


def main() -> int:
    if sys.platform != "win32":
        print("hidden_run is for Windows; elsewhere use xvfb-run")
        return 2
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=float, default=0)
    parser.add_argument("--log", default="")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = [c for c in args.command if c != "--"]
    if not command:
        parser.error("give a command after --")
    # tests end with os._exit, which drops whatever Python still holds
    # in its output buffer when that goes to a file
    os.environ.setdefault("PYTHONUNBUFFERED", "1")
    log = args.log or os.path.join(tempfile.gettempdir(),
                                   "inventcraft-hidden-%d.log" % os.getpid())
    code = run_hidden(command, log, args.timeout)
    try:
        # a pipe on Windows is cp1252: a test that prints a diameter sign
        # must not turn a pass into a failure here
        sys.stdout.reconfigure(errors="replace")
        sys.stdout.write(open(log, encoding="utf-8", errors="replace").read())
    except OSError:
        pass
    return code


if __name__ == "__main__":
    sys.exit(main())
