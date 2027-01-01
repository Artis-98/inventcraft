"""Closing that could stand still, and what a hang leaves behind.

Mail from a user: the question whether to save came up, and nothing
answered any more. A question that opened while a rebuild waited for a
worker had its clicks held back, and could never be closed; a request of
more than a pipe holds stopped the window until the worker had loaded.
"""
import ctypes
import os
import sys
import tempfile
import time
from concurrent.futures import Future

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

WORK = tempfile.mkdtemp(prefix="ic_close_")
os.environ.update(INVENTCRAFT_CONFIG_DIR=os.path.join(WORK, "cfg"),
                  INVENTCRAFT_DOCUMENTS=os.path.join(WORK, "docs"),
                  INVENTCRAFT_TEMPLATES_DIR=os.path.join(WORK, "templates"),
                  INVENTCRAFT_SETTINGS_ORG="IITEG-tests-close",
                  INVENTCRAFT_LANGUAGE="cs", INVENTCRAFT_WORKERS="3")
os.environ.pop("INVENTCRAFT_NO_WORKERS", None)

from PySide6 import QtCore, QtTest, QtWidgets                   # noqa: E402

from inventcraft.core import hanglog, workers                   # noqa: E402
from inventcraft.core.features import PrimitiveFeature          # noqa: E402

FAILS = []
Box = QtWidgets.QMessageBox
later = QtCore.QTimer.singleShot


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra != "" and not cond else ""),
          flush=True)
    if not cond:
        FAILS.append(name)


def log():
    try:
        with open(hanglog.path(), encoding="utf-8") as handle:
            return handle.read()
    except OSError:
        return ""


print("the workers")
pool = workers.Pool(3)
pool.start()
began = time.monotonic()
answer = pool.submit("ping", pad="x" * 200000)
check("a long request to a worker still loading does not wait for it",
      time.monotonic() - began < 0.5, time.monotonic() - began)
held = pool._workers[0]
check("the worker is known to be at work on it",
      any(w.doing() == ["ping"] for w in pool._workers))
try:
    answer.result(60)
    said = ""
except RuntimeError as exc:         # ping takes no such argument
    said = str(exc)
check("and it arrives whole", "pad" in said, said)
pool.wait_ready()
many = [pool.submit_to("one", "ping") for _ in range(50)]
check("fifty in a row are all answered", len(
    {f.result(60)["pid"] for f in many}) == 1)
lost = pool._workers[1]
lost.process.kill()
lost.process.wait(10)
late = Future()
time.sleep(0.5)
lost.send(99999, "ping", {}, late)
check("one sent to a worker that has gone is told so",
      isinstance(late.exception(5), workers.WorkerLost))
pool.shutdown()

pool = workers.Pool(3)
pool.start()
started = list(pool._workers)
began = time.monotonic()
pool.shutdown()
took = time.monotonic() - began
check("closing does not wait for workers that are still loading",
      took < 1.5, took)
time.sleep(0.5)
check("and none is left behind",
      all(w.process.poll() is not None for w in started))

print("the window")
app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from inventcraft.ui import main_window                          # noqa: E402

win = main_window.MainWindow()
win.show()
win.new_document(prompt=False)
app.processEvents()


def put_question(over):
    box = Box(Box.Question, "t", "Save?", Box.Save | Box.Discard, over)
    box.exec()
    return box


def try_question(make, seconds=6.0):
    """Open a window while a worker is waited for, answer it with the
    mouse after the worker has, and say how long all of it took."""
    future, began = Future(), time.monotonic()
    stuck = []
    later(50, make)
    later(600, lambda: future.set_result("built"))

    def click():
        top = app.activeModalWidget()
        for button in top.findChildren(QtWidgets.QPushButton) if top else ():
            QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton)
            return

    def rescue():
        top = app.activeModalWidget()
        if top is not None:
            stuck.append(top)
            for held in app.findChildren(main_window._HoldInput):
                app.removeEventFilter(held)
            os.write(1, b"  FAIL  it cannot be answered: stuck\n")
            os._exit(1)         # nothing would get it closed
    click_at = QtCore.QTimer()
    click_at.timeout.connect(click)
    click_at.start(300)
    watch = QtCore.QTimer()
    watch.setSingleShot(True)
    watch.timeout.connect(rescue)
    watch.start(int(seconds * 1000))
    got = win._wait_responsive(future)
    return got, time.monotonic() - began


got, took = try_question(lambda: put_question(win))
check("a question over a rebuild can be answered", got == "built", got)


def plain_dialog():
    dialog = QtWidgets.QDialog(win)
    button = QtWidgets.QPushButton("OK", dialog)
    button.clicked.connect(dialog.accept)
    dialog.exec()


got, took = try_question(plain_dialog)
check("and so can any other window that has to be", got == "built", got)

# what could change the model is held back as before
future, seen = Future(), []
button = QtWidgets.QPushButton("x", win)
button.show()
button.clicked.connect(lambda: seen.append("clicked"))
main_window._HoldInput.LONG, before = 0.1, main_window._HoldInput.LONG
later(300, lambda: QtTest.QTest.mouseClick(button, QtCore.Qt.LeftButton))
later(400, lambda: seen.append("closed") if win.close() else None)
later(600, lambda: future.set_result(1))
win._wait_responsive(future)
main_window._HoldInput.LONG = before
check("a click in the window, and closing it, still wait", seen == [], seen)
check("and a click held back for long is in the log",
      "a click was held back" in log() and "_wait_responsive" in log(), log())
button.deleteLater()

print("closing")
feature = PrimitiveFeature()
feature.kind, feature.a, feature.b, feature.operation = (
    "cylinder", "20", "40", "new")
win.document.add_feature(feature)
win.document.modified = True
win.rebuild()
asked = []


def question(names):
    asked.append(names)
    if len(asked) == 1:
        win.close()                     # asked to close once more
        win.recovery.tick()             # and the unsaved work is written
    return Box.Cancel


win._save_question = question
check("told not to, it stays open", not win.close() and win.isVisible())
check("closed twice, it asks once", len(asked) == 1, asked)
check("and can be closed again after", not win.close() and len(asked) == 2,
      asked)
del win._save_question

# the real question, in Czech, while every worker is still loading
workers.pool().shutdown()
workers.pool().start()
titles = []


def discard():
    top = app.activeModalWidget()
    if isinstance(top, Box):
        titles.append(top.text())
        QtTest.QTest.mouseClick(top.button(Box.Discard), QtCore.Qt.LeftButton)


later(400, discard)
later(8000, lambda: win.isVisible() and os._exit(1))
began = time.monotonic()
check("the real question, answered, closes it", win.close(), titles)
check("in Czech", titles and "Save changes" not in titles[0], titles)
check("at once, with the workers still loading",
      time.monotonic() - began < 3, time.monotonic() - began)
check("nothing is left to bring back after a proper closing",
      not win.recovery.keeper.folder
      or not os.path.exists(win.recovery.keeper.folder))
began = time.monotonic()
workers.pool().shutdown()
check("and the workers go with it", time.monotonic() - began < 3)

print("the log of a hang")
os.remove(hanglog.path())
hanglog.HUNG, hanglog.LOOK, hanglog.LOCKED = 0.6, 0.2, 1.0
pool = workers._POOL
pool.start(1)
watch = hanglog.Watch()
watch.start()


def standing_still(seconds):
    time.sleep(seconds)


def turning_over(seconds):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        watch.beat()
        time.sleep(0.05)


turning_over(1.5)
check("nothing is written while all is well", log() == "", log())
standing_still(1.5)
text = log()
check("a window that stands still is written down, once",
      text.count("has not answered") == 1, text)
check("with where it stood", "standing_still" in text, text)
check("and the workers, what they hold and do", "worker " in text
      and "still loading" in text or "loaded" in text, text)
turning_over(1.0)
check("and that it came back", "it answers again" in log(), log())
check("no folder or name of the user's is in it", WORK not in log())

# one call that holds Python's lock: the thread cannot run
if sys.platform == "win32":
    nap = ctypes.PyDLL("kernel32").Sleep
    nap(2500)
else:
    nap = ctypes.PyDLL(None).usleep
    nap(2500000)
turning_over(0.5)
with open(hanglog.path() + ".locked", encoding="utf-8") as handle:
    locked = handle.read()
check("one that holds everything is written down as well",
      "test_close_hang.py" in locked, locked)
watch.stop()
size = len(locked)
time.sleep(1.5)
with open(hanglog.path() + ".locked", encoding="utf-8") as handle:
    check("and nothing after it was stopped", len(handle.read()) == size)
pool.shutdown()

print("%d failed" % len(FAILS) if FAILS else "all passed")
sys.stdout.flush()
os._exit(1 if FAILS else 0)
