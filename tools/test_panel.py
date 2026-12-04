"""The Test Panel: watches every test run, with a Pause button.

    Test Panel.bat, or .venv\\Scripts\\pythonw.exe tools\\test_panel.py

tools/run_tests.py opens it whenever it runs (unless it is open), so a
run started from anywhere shows here: how far it is, what is running,
what failed.  Start begins a run of its own (all the CPU's cores, or as
many at once as set).  Pause freezes every test of the run where it is,
its processes and the windows they opened, and holds back the next, so
the computer is yours at once; Resume carries on.  A failure is run
again on its own at the end of a run, so a pause or a busy moment does
not count as one.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import psutil
from PySide6 import QtCore, QtWidgets

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import run_tests  # noqa: E402

PY = run_tests.PY


def _read():
    try:
        with open(run_tests.STATUS, encoding="utf-8") as fp:
            return json.load(fp)
    except (OSError, ValueError):
        return None


def _family(pid):
    """The run's own process and every one it started."""
    try:
        p = psutil.Process(pid)
        return [p] + p.children(recursive=True)
    except psutil.Error:
        return []


class Panel(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("InventCraft Tests")
        self.setWindowFlags(self.windowFlags()
                            | QtCore.Qt.WindowStaysOnTopHint)
        self.resize(440, 400)
        lay = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        top.addWidget(QtWidgets.QLabel("At once"))
        self.jobs = QtWidgets.QSpinBox()
        self.jobs.setRange(1, max(1, (os.cpu_count() or 4) * 2))
        self.jobs.setValue(os.cpu_count() or 4)
        top.addWidget(self.jobs)
        self.match = QtWidgets.QLineEdit()
        self.match.setPlaceholderText("all tests, or part of a name")
        top.addWidget(self.match, 1)
        lay.addLayout(top)
        row = QtWidgets.QHBoxLayout()
        self.start = QtWidgets.QPushButton("Start")
        self.start.clicked.connect(self.begin)
        self.pause = QtWidgets.QPushButton("Pause")
        self.pause.setCheckable(True)
        self.pause.toggled.connect(self.set_paused)
        self.stop = QtWidgets.QPushButton("Stop")
        self.stop.clicked.connect(self.halt)
        for b in (self.start, self.pause, self.stop):
            row.addWidget(b)
        lay.addLayout(row)
        self.bar = QtWidgets.QProgressBar()
        lay.addWidget(self.bar)
        self.status = QtWidgets.QLabel("No run yet")
        lay.addWidget(self.status)
        self.running = QtWidgets.QLabel("")
        self.running.setWordWrap(True)
        self.running.setStyleSheet("color: #7a8693;")
        lay.addWidget(self.running)
        self.fails = QtWidgets.QListWidget()
        lay.addWidget(self.fails, 1)
        self.cpu = QtWidgets.QLabel("")
        lay.addWidget(self.cpu)
        self.seen_start = None
        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(700)
        with open(run_tests.PANEL_PID, "w") as fp:
            fp.write(str(os.getpid()))
        # a Pause left over from a run that was stopped holds nothing now
        if os.path.exists(run_tests.PAUSE) and not self._alive():
            os.remove(run_tests.PAUSE)
        self.refresh()

    # ------------------------------------------------------------ the run

    def _alive(self, data=None):
        data = data if data is not None else _read()
        return bool(data and not data.get("finished")
                    and psutil.pid_exists(data.get("pid", -1)))

    def begin(self):
        if self._alive():
            return
        args = [PY, "-u", os.path.join(ROOT, "tools", "run_tests.py"),
                "--jobs", str(self.jobs.value()), "--no-panel"]
        text = self.match.text().strip()
        args += ["--match", text] if text else ["--all"]
        log = open(os.path.join(ROOT, "test-panel.log"), "w",
                   encoding="utf-8")
        subprocess.Popen(args, cwd=ROOT, stdout=log,
                         stderr=subprocess.STDOUT,
                         creationflags=getattr(subprocess,
                                               "CREATE_NO_WINDOW", 0))

    def set_paused(self, on):
        data = _read()
        if on:
            open(run_tests.PAUSE, "w").close()
        elif os.path.exists(run_tests.PAUSE):
            os.remove(run_tests.PAUSE)
        if data:
            for p in _family(data.get("pid", -1))[1:]:
                try:
                    p.suspend() if on else p.resume()
                except psutil.Error:
                    pass
        self.pause.setText("Resume" if on else "Pause")
        self.refresh()

    def halt(self):
        data = _read()
        if not data:
            return
        if self.pause.isChecked():
            self.pause.setChecked(False)
        for p in reversed(_family(data.get("pid", -1))):
            try:
                p.kill()
            except psutil.Error:
                pass
        data["finished"] = time.time()
        data["running"] = []
        data["stopped"] = True
        with open(run_tests.STATUS, "w", encoding="utf-8") as fp:
            json.dump(data, fp)
        self.refresh()

    # ----------------------------------------------------------- showing

    def refresh(self):
        self.cpu.setText("CPU %d%%" % psutil.cpu_percent())
        data = _read()
        alive = self._alive(data)
        self.start.setEnabled(not alive)
        self.pause.setEnabled(alive)
        self.stop.setEnabled(alive)
        if not data:
            return
        if data.get("started") != self.seen_start:
            # a new run: come to the front
            self.seen_start = data.get("started")
            self.showNormal()
            self.raise_()
        total = max(1, data.get("total", 1))
        self.bar.setRange(0, total)
        self.bar.setValue(data.get("done", 0))
        took = (data.get("finished") or time.time()) - data.get("started", 0)
        m, s = divmod(int(took), 60)
        failed = data.get("failed", [])
        state = ("Paused: the computer is yours" if os.path.exists(
            run_tests.PAUSE) and alive else "Running" if alive else
            "Stopped" if data.get("stopped") else "Done")
        self.status.setText("%s: %d passed, %d failed, %d of %d, "
                            "%d min %02d s, %d at once" % (
                                state, data.get("passed", 0), len(failed),
                                data.get("done", 0), total, m, s,
                                data.get("jobs", 1)))
        run = data.get("running", [])
        self.running.setText(("Running: " + ", ".join(
            n.replace("test_", "").replace(".py", "") for n in run))
            if run else "")
        names = [self.fails.item(i).text()
                 for i in range(self.fails.count())]
        if names != failed:
            self.fails.clear()
            self.fails.addItems(failed)

    def closeEvent(self, event):
        try:
            os.remove(run_tests.PANEL_PID)
        except OSError:
            pass
        super().closeEvent(event)


if __name__ == "__main__":
    app = QtWidgets.QApplication(sys.argv)
    w = Panel()
    w.show()
    sys.exit(app.exec())
