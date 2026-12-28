"""Keep a test run from ever stopping to ask a question.

A test that puts a modal on screen stops being a test: it sits there waiting
for a human to click Save, Discard or Cancel, and the run is stuck until
somebody does.  Importing this module replaces every modal the application
can raise with one that answers itself and writes down what it was asked.

    import harness            # noqa: F401  - installs on import

Nothing else is needed for a test to be safe.  The defaults are chosen to be
the least destructive thing that keeps going:

    question        Discard if it is offered, else Yes, else Ok
    warning /
    information /
    critical        Ok
    file dialogs    cancelled, so nothing is read or written by accident
    input dialogs   cancelled
    modal exec()    rejected rather than shown

A test that cares about the answer sets it, and can read back what was
asked:

    harness.answer(question=QtWidgets.QMessageBox.Yes)
    harness.saving("C:/tmp/part.icpart")
    harness.opening([a, b])
    ...
    assert "cannot place itself" in harness.text("warning")

A test that stubs one of these itself still wins - it simply replaces what
was installed here, and restoring it afterwards restores this rather than
the blocking original.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from PySide6 import QtWidgets

# ---------------------------------------------------------------- recording

#: every modal that was raised, in order: (kind, title, text)
shown: List[Tuple[str, str, str]] = []

_answers: Dict[str, Any] = {}
_files: Dict[str, Any] = {}

KINDS = ("question", "warning", "information", "critical", "about")


def reset() -> None:
    """Forget what was asked, and go back to the default answers."""
    shown.clear()
    _answers.clear()
    _files.clear()


def answer(**kwargs) -> None:
    """Set the reply to a kind of message box, e.g. ``question=...``."""
    _answers.update(kwargs)


def saving(path: str = "", selected: str = "") -> None:
    """What the next Save As dialog returns.  Empty means cancelled."""
    _files["save"] = (path, selected)


def opening(paths, selected: str = "") -> None:
    """What the next Open dialog returns - one path or a list of them."""
    if isinstance(paths, (list, tuple)):
        _files["open_many"] = (list(paths), selected)
        _files["open_one"] = (paths[0] if paths else "", selected)
    else:
        _files["open_one"] = (paths, selected)
        _files["open_many"] = ([paths] if paths else [], selected)


def directory(path: str = "") -> None:
    _files["directory"] = path


def typing(text: str = "", accepted: bool = True) -> None:
    """What the next text-input dialog returns."""
    _files["text"] = (text, accepted and bool(text))


def of_kind(kind: str) -> List[str]:
    """Every message of one kind that has been raised, oldest first."""
    return [text for seen, _title, text in shown if seen == kind]


def text(kind: Optional[str] = None) -> str:
    """The most recent message, of one kind or of any."""
    for seen, _title, body in reversed(shown):
        if kind is None or seen == kind:
            return body
    return ""


def asked(kind: Optional[str] = None) -> bool:
    return bool(of_kind(kind) if kind else shown)


class answering:
    """Answer one way for the length of a ``with`` block, then go back."""

    def __init__(self, **kwargs) -> None:
        self._wanted = kwargs
        self._before: Dict[str, Any] = {}

    def __enter__(self) -> "answering":
        self._before = dict(_answers)
        _answers.update(self._wanted)
        return self

    def __exit__(self, *_exc) -> None:
        _answers.clear()
        _answers.update(self._before)


# ------------------------------------------------------------- the answers


def _default_question(buttons) -> Any:
    """The least destructive reply that still lets the run carry on."""
    box = QtWidgets.QMessageBox
    if buttons is None:
        return box.Yes
    for wanted in (box.Discard, box.Yes, box.Ok, box.Close):
        if buttons & wanted:
            return wanted
    return box.Ok


def _record(kind: str, args) -> Tuple[str, str]:
    """Message boxes are called (parent, title, text, buttons, ...)."""
    title = str(args[1]) if len(args) > 1 else ""
    body = str(args[2]) if len(args) > 2 else ""
    shown.append((kind, title, body))
    return (title, body)


def _make(kind: str):
    def handler(*args, **kwargs):
        _record(kind, args)
        if kind in _answers:
            return _answers[kind]
        if kind == "question":
            buttons = args[3] if len(args) > 3 else kwargs.get("buttons")
            return _default_question(buttons)
        return QtWidgets.QMessageBox.Ok

    return staticmethod(handler)


def install() -> None:
    """Replace every modal with one that answers itself.

    And keep the run out of the real projects. A test opens and saves
    files, and every one lands in the active project's recent list; run
    against the real Documents folder that list filled with temp files
    and pushed out what somebody had actually been working on.
    """
    import os
    import tempfile

    os.environ.setdefault("INVENTCRAFT_SETTINGS_ORG", "IITEG-tests")
    # The window's tests run everything in their own process, as they
    # always have, so what they check is the model and not the timing of
    # other processes. The workers have tests of their own.
    os.environ.setdefault("INVENTCRAFT_NO_WORKERS", "1")
    # the standard templates go to a folder of the run's own, never into
    # the Documents of whoever runs the tests
    import tempfile as _tempfile
    os.environ.setdefault("INVENTCRAFT_TEMPLATES_DIR", os.path.join(
        _tempfile.gettempdir(), "ic-test-templates"))
    os.environ.setdefault("INVENTCRAFT_DOCUMENTS",
                          tempfile.mkdtemp(prefix="ic_documents_"))
    # and out of the real configuration: preferences, trusted folders, the
    # body cache, and beside them the deploy login and the release key.
    # Read from the real folder, a test inherited whatever the person had
    # chosen, and default units of inches turned six suites' millimetres
    # into failures.
    os.environ.setdefault("INVENTCRAFT_CONFIG_DIR",
                          tempfile.mkdtemp(prefix="ic_config_"))

    box = QtWidgets.QMessageBox
    for kind in KINDS:
        setattr(box, kind, _make(kind))

    dialog = QtWidgets.QFileDialog

    def as_qt(args, kwargs):
        """Refuse what the real dialog refuses: a title, a place to start
        or a filter that is not text."""
        for given in list(args[1:4]) + [kwargs[k] for k in (
                "caption", "dir", "filter") if k in kwargs]:
            if not isinstance(given, str):
                raise TypeError("a file dialog was given %r" % (given,))

    def save_name(*args, **kwargs):
        as_qt(args, kwargs)
        return _files.get("save", ("", ""))

    def open_name(*args, **kwargs):
        as_qt(args, kwargs)
        return _files.get("open_one", ("", ""))

    def open_names(*args, **kwargs):
        as_qt(args, kwargs)
        return _files.get("open_many", ([], ""))

    def existing(*_args, **_kwargs):
        return _files.get("directory", "")

    dialog.getSaveFileName = staticmethod(save_name)

    def run_dialog(self, *_args, **_kwargs):
        # a file dialog opened as an object (the save dialog with
        # Options): it answers what the next Save As is set to
        path = _files.get("save", ("", ""))[0]
        if not path:
            return QtWidgets.QDialog.Rejected
        self.selectFile(path)
        return QtWidgets.QDialog.Accepted

    dialog.exec = run_dialog
    dialog.getOpenFileName = staticmethod(open_name)
    dialog.getOpenFileNames = staticmethod(open_names)
    dialog.getExistingDirectory = staticmethod(existing)

    def get_text(*_args, **_kwargs):
        return _files.get("text", ("", False))

    QtWidgets.QInputDialog.getText = staticmethod(get_text)

    # A dialog that runs its own event loop would hang the run outright.
    # The application's own feature dialogs are shown, not exec'd, so this
    # only catches the ones that would otherwise block - and rejecting is
    # the same as the user closing them.
    QtWidgets.QDialog.exec = lambda self, *a, **k: QtWidgets.QDialog.Rejected
    QtWidgets.QDialog.exec_ = QtWidgets.QDialog.exec

    # A message box put together by hand, for a checkbox under it, is a
    # question all the same: answered and recorded as one, its checkbox
    # left as the program set it
    def box_exec(self, *_a, **_k):
        shown.append(("question", self.windowTitle(), self.text()))
        if "question" in _answers:
            return _answers["question"]
        return _default_question(self.standardButtons())

    box.exec = box_exec
    box.exec_ = box_exec


def shot_theme() -> None:
    """Screenshots in the colour scheme the program ships with.

    The module starts in the old light scheme, which is what every picture
    came out in while nothing chose one.  INVENTCRAFT_SHOT_THEME names one (or
    "default" for the shipped default); set before the window is built,
    as the application does at start.
    """
    import os
    name = os.environ.get("INVENTCRAFT_SHOT_THEME")
    if not name:
        return
    from inventcraft.ui import icons, theme
    theme.set_theme(theme.DEFAULT_THEME if name == "default" else name)
    icons.use_theme(theme.current_theme())
    theme.apply_colours()


install()
shot_theme()


# A test ends with os._exit, which skips the application's own wait for a
# SpaceMouse scan in progress (spacemouse._wait_for_scans, run at exit):
# leaving while the scan thread is inside hidapi crashed one run in three
# with an access violation, after every check had passed.  So os._exit
# waits for it first, as the application does.
import os  # noqa: E402
import sys  # noqa: E402

_real_exit = os._exit


def _exit_after_scans(code=0):
    try:
        import sys as _sys
        scanner = _sys.modules.get("inventcraft.ui.spacemouse")
        if scanner is not None:
            scanner._wait_for_scans()
    except Exception:                                   # noqa: BLE001
        pass
    if sys.platform == "win32":
        # Ended without the DLLs being told: with two 3D views open (a part
        # in a tab of its own) the graphics driver's unload crashed the
        # exit one run in two, after every check had passed and been
        # printed.  Everything the test wrote is flushed by now.
        try:
            import ctypes
            sys.stdout.flush()
            sys.stderr.flush()
            from ctypes import wintypes
            k32 = ctypes.windll.kernel32
            # a HANDLE is 64 bits: left as a C int it was cut short and
            # TerminateProcess refused it
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
            k32.TerminateProcess(k32.GetCurrentProcess(), int(code) & 0xFFFFFFFF)
        except Exception:                               # noqa: BLE001
            pass
    _real_exit(code)


os._exit = _exit_after_scans


# ---------------------------------------------------------------- clipboard
#
# Copy and paste are tested through the Windows clipboard when it can be
# reached.  Sometimes it cannot: a test run started from a tool that runs
# in a restricted session (an agent's sandbox, a service) is refused it,
# and every copy test fails although copying works.  Then the clipboard is
# an in-memory one for this process: what the application puts on it and
# reads back off it is still checked; only the hand over to Windows is
# not.  INVENTCRAFT_TEST_CLIPBOARD=real or =memory decides it outright.

class _MemoryClipboard:
    """Enough of QClipboard for the application: text, mime data, an
    image, kept in this process."""

    def __init__(self) -> None:
        self._data = None

    def setMimeData(self, data, mode=None) -> None:     # noqa: N802
        self._data = data

    def mimeData(self, mode=None):                      # noqa: N802
        from PySide6 import QtCore
        if self._data is None:
            self._data = QtCore.QMimeData()
        return self._data

    def setText(self, text, mode=None) -> None:         # noqa: N802
        from PySide6 import QtCore
        data = QtCore.QMimeData()
        data.setText(str(text))
        self._data = data

    def text(self, mode=None) -> str:
        return self._data.text() if self._data is not None else ""

    def setImage(self, image, mode=None) -> None:       # noqa: N802
        from PySide6 import QtCore
        data = QtCore.QMimeData()
        data.setImageData(image)
        self._data = data

    def image(self, mode=None):
        from PySide6 import QtGui
        held = self._data.imageData() if self._data is not None else None
        return held if held is not None else QtGui.QImage()

    def clear(self, mode=None) -> None:
        self._data = None


_CLIPBOARD = {"chosen": None}


def _clipboard_reachable(real) -> bool:
    import uuid
    token = "inventcraft-test-%s" % uuid.uuid4().hex[:8]
    try:
        before = real.mimeData()
        real.setText(token)
        ok = real.text() == token
        if ok and before is not None:
            real.clear()
        return ok
    except Exception:                                   # noqa: BLE001
        return False


def _install_clipboard() -> None:
    from PySide6 import QtGui
    original = QtGui.QGuiApplication.clipboard

    def clipboard():
        if _CLIPBOARD["chosen"] is None:
            wanted = os.environ.get("INVENTCRAFT_TEST_CLIPBOARD", "")
            real = original()
            if wanted == "memory" or (wanted != "real"
                                      and not _clipboard_reachable(real)):
                print("  (the Windows clipboard cannot be reached from "
                      "here: copy and paste are checked on an in-memory "
                      "clipboard)", flush=True)
                _CLIPBOARD["chosen"] = _MemoryClipboard()
            else:
                _CLIPBOARD["chosen"] = real
        return _CLIPBOARD["chosen"]

    QtGui.QGuiApplication.clipboard = staticmethod(clipboard)
    QtWidgets.QApplication.clipboard = staticmethod(clipboard)


_install_clipboard()


def needs_mesher() -> None:
    """Ends the test, passed, where the simulation cannot run: there is no
    mesher to install on some computers (Linux on ARM)."""
    sys.path.insert(0, os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    from inventcraft.simulation import study
    if study.available():
        print("not here: " + study.available())
        sys.exit(0)
