"""Run test scripts one by one on the hidden desktop, and sum them up.

    python tools/run_tests.py test_sketching test_prefs ...
    python tools/run_tests.py --match sketch            every tests/*sketch*
    python tools/run_tests.py --all

Each script runs in its own process on the hidden desktop
(tools/hidden_run.py), so nothing appears on screen. A script passes when
it exits 0; the FAIL lines of those that do not are printed.
"""

from __future__ import annotations

import argparse
import glob
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
if not os.path.exists(PY):
    PY = sys.executable


def run(name: str, timeout: float) -> tuple:
    path = os.path.join(ROOT, "tests", name if name.endswith(".py")
                        else name + ".py")
    log = os.path.join(tempfile.gettempdir(),
                       "ic-test-%s.log" % os.path.basename(path)[:-3])
    began = time.time()
    if sys.platform == "win32":
        command = [PY, os.path.join(ROOT, "tools", "hidden_run.py"),
                   "--timeout", str(timeout), "--log", log, "--",
                   PY, "-u", path]
    else:
        command = ["xvfb-run", "-a", PY, "-u", path]
    done = subprocess.run(command, cwd=ROOT, capture_output=True,
                          text=True, errors="replace")
    text = done.stdout if sys.platform != "win32" else (
        open(log, encoding="utf-8", errors="replace").read()
        if os.path.exists(log) else done.stdout)
    fails = [line.strip() for line in text.splitlines()
             if "FAIL" in line or "Traceback" in line or "Error" in line[:40]]
    return done.returncode, time.time() - began, fails


def main() -> int:
    # a failing line may carry any character: a cp1252 pipe must not stop
    # the run over it
    try:
        sys.stdout.reconfigure(errors="replace")
    except Exception:
        pass
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="*")
    parser.add_argument("--match", default="")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--timeout", type=float, default=600)
    args = parser.parse_args()
    names = list(args.names)
    if args.match or args.all:
        pattern = "test_*%s*.py" % args.match if args.match else "test_*.py"
        names += sorted(os.path.basename(p) for p in
                        glob.glob(os.path.join(ROOT, "tests", pattern)))
    failed = 0
    for name in names:
        code, took, fails = run(name, args.timeout)
        print("%-44s %s  %5.1fs" % (name, "ok  " if code == 0 else
                                    "FAIL(%s)" % code, took), flush=True)
        if code != 0:
            failed += 1
            for line in fails[:6]:
                print("      " + line[:150])
    print("%d of %d passed" % (len(names) - failed, len(names)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
