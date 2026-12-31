"""Run test scripts one by one on the hidden desktop, and sum them up.

    python tools/run_tests.py test_sketching test_prefs ...
    python tools/run_tests.py --match sketch            every tests/*sketch*
    python tools/run_tests.py --all
    python tools/run_tests.py --all --jobs 8      eight at a time
    python tools/run_tests.py --all --after test_slot   resume a run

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
sys.path.insert(0, os.path.join(ROOT, "tools"))
import test_folders                                     # noqa: E402

PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")
if not os.path.exists(PY):
    PY = sys.executable


# scripts that use the clipboard, keyboard focus, worker processes or time
# things: with others running beside them they fail for no fault of the
# code, so --jobs runs them one at a time, after the rest
ALONE = ("test_assembly_tools", "test_copy_paste", "test_clipboard",
         "test_paste", "test_dpi_scale", "test_remote_rebuild",
         "test_batch13", "test_batch20", "test_batch21", "test_batch22",
         "test_view_timing", "test_benchmark", "test_stress",
         "test_free_window", "test_live", "test_guided_window",
         "test_airflow_window", "test_airflow_heat_window", "test_contact",
         "test_groups_and_insides")


def alone(name: str) -> bool:
    return any(os.path.basename(name).startswith(a) for a in ALONE)


# -- the Test Panel's side: what is running, and the Pause it can ask for
STATUS = os.path.join(ROOT, ".test-status.json")
PAUSE = os.path.join(ROOT, ".test-pause")
PANEL_PID = os.path.join(ROOT, ".test-panel.pid")


class Status:
    """What the run is doing, written for the Test Panel to show."""

    def __init__(self, names, jobs):
        import threading
        self.lock = threading.Lock()
        self.data = {"pid": os.getpid(), "total": len(names), "done": 0,
                     "passed": 0, "failed": [], "running": [],
                     "jobs": jobs, "started": time.time(), "finished": 0,
                     "again": []}
        self.write()

    def write(self):
        import json
        tmp = STATUS + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(self.data, fp)
        try:
            os.replace(tmp, STATUS)
        except OSError:
            pass

    def start(self, name):
        with self.lock:
            self.data["running"].append(name)
            self.write()

    def end(self, name, code, retry=False):
        with self.lock:
            if name in self.data["running"]:
                self.data["running"].remove(name)
            if retry:
                if code == 0 and name in self.data["failed"]:
                    self.data["failed"].remove(name)
                    self.data["passed"] += 1
                self.data["again"].append(name)
            else:
                self.data["done"] += 1
                if code == 0:
                    self.data["passed"] += 1
                else:
                    self.data["failed"].append(name)
            self.write()

    def finish(self):
        with self.lock:
            self.data["finished"] = time.time()
            self.data["running"] = []
            self.write()


def wait_while_paused():
    while os.path.exists(PAUSE):
        time.sleep(0.5)


def show_panel():
    """The Test Panel, opened to watch this run unless it is open."""
    try:
        import psutil
        pid = int(open(PANEL_PID).read().strip())
        if psutil.pid_exists(pid):
            return
    except Exception:                                   # noqa: BLE001
        pass
    pyw = os.path.join(ROOT, ".venv", "Scripts", "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = PY
    try:
        subprocess.Popen([pyw, os.path.join(ROOT, "tools", "test_panel.py")],
                         cwd=ROOT, close_fds=True,
                         creationflags=getattr(subprocess,
                                               "DETACHED_PROCESS", 0))
    except OSError:
        pass


def _windows_environment() -> dict:
    """One workspace per attempt, even for retries and concurrent workers."""
    folder = tempfile.mkdtemp(prefix="ic-run-")
    env = os.environ.copy()
    env.update(TEMP=folder, TMP=folder,
               INVENTCRAFT_SETTINGS_ORG=os.path.basename(folder))
    for key, name in (("INVENTCRAFT_CONFIG_DIR", "config"),
                      ("INVENTCRAFT_DOCUMENTS", "documents"),
                      ("INVENTCRAFT_TEMPLATES_DIR", "templates"),
                      ("APPDATA", "app"), ("LOCALAPPDATA", "local")):
        env[key] = os.path.join(folder, name)
        os.mkdir(env[key])
    return env


def run(name: str, timeout: float) -> tuple:
    path = os.path.join(ROOT, "tests", name if name.endswith(".py")
                        else name + ".py")
    began = time.time()
    env = None
    if sys.platform == "win32":
        env = _windows_environment()
        log = os.path.join(env["TEMP"], os.path.basename(path)[:-3] + ".log")
        command = [PY, os.path.join(ROOT, "tools", "hidden_run.py"),
                   "--timeout", str(timeout), "--log", log, "--",
                   PY, "-u", path]
    else:
        command = ["xvfb-run", "-a", PY, "-u", path]
    try:
        done = subprocess.run(command, cwd=ROOT, env=env, capture_output=True,
                              text=True, errors="replace")
    except BaseException:
        if env is not None:
            test_folders.clear(env["TEMP"])
        raise
    text = done.stdout
    if env is not None:
        if os.path.exists(log):
            with open(log, encoding="utf-8", errors="replace") as stream:
                text = stream.read()
        else:
            with open(log, "w", encoding="utf-8") as stream:
                stream.write(text)
        if done.stderr:
            with open(log, "a", encoding="utf-8") as stream:
                stream.write(done.stderr)
            text += done.stderr
    fails = [line.strip() for line in text.splitlines()
             if "FAIL" in line or "Traceback" in line or "Error" in line[:40]]
    if done.returncode and env is not None:
        fails.insert(0, "Log: " + log)
    if env is not None:
        test_folders.clear(env["TEMP"], log if done.returncode else "")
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
    parser.add_argument("--jobs", type=int, default=0,
                        help="how many scripts at once; all the CPU's "
                        "cores unless said")
    parser.add_argument("--no-panel", action="store_true",
                        help="do not open the Test Panel")
    parser.add_argument("--after", default="",
                        help="skip the scripts up to and including this")
    args = parser.parse_args()
    names = list(args.names)
    if args.match or args.all:
        pattern = "test_*%s*.py" % args.match if args.match else "test_*.py"
        names += sorted(os.path.basename(p) for p in
                        glob.glob(os.path.join(ROOT, "tests", pattern)))
    if args.after:
        cut = [i for i, n in enumerate(names) if n.startswith(args.after)]
        if cut:
            names = names[cut[-1] + 1:]
    failed = []
    gone = test_folders.clear_old()
    if gone:
        print("%d folders older tests had left are gone" % gone, flush=True)
    began = time.time()
    jobs = args.jobs or (os.cpu_count() or 4)
    status = Status(names, jobs)
    if not args.no_panel and sys.platform == "win32":
        show_panel()

    def one(name, retry=False):
        wait_while_paused()
        status.start(name)
        code, took, fails = run(name, args.timeout)
        status.end(name, code, retry)
        print("%-44s %s  %5.1fs%s" % (
            name, "ok  " if code == 0 else "FAIL(%s)" % code, took,
            "  (again, on its own)" if retry else ""), flush=True)
        if code != 0:
            for line in fails[:6]:
                print("      " + (line if line.startswith("Log: ") else line[:150]))
        return code

    together = [n for n in names if not alone(n)] if jobs > 1 else names
    by_itself = [n for n in names if alone(n)] if jobs > 1 else []
    if jobs > 1:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for name, code in zip(together, pool.map(one, together)):
                if code:
                    failed.append(name)
    else:
        for name in together:
            if one(name):
                failed.append(name)
    for name in by_itself:
        if one(name):
            failed.append(name)
    # each failure once more, on its own: a busy moment or a pause is not
    # a fault in the code
    still = [name for name in failed if one(name, retry=True)]
    status.finish()
    print("%d of %d passed in %.0f s%s" % (
        len(names) - len(still), len(names), time.time() - began,
        " (%d passed on a second go)" % (len(failed) - len(still))
        if len(failed) > len(still) else ""))
    return 1 if still else 0


if __name__ == "__main__":
    sys.exit(main())
