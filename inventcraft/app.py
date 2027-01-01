"""Application entry point."""

from __future__ import annotations

import ctypes
import os
import sys
import traceback

from PySide6 import QtCore, QtGui, QtWidgets

from . import APP_NAME, __version__


_reported = set()
_reporting = []


class GripStyle(QtWidgets.QProxyStyle):
    """Fusion, with the splitters between docked panels wide enough to
    take hold of: at Fusion's few pixels the resize cursor showed on one
    of them, and a click beside it took the panel's title bar instead and
    moved the whole panel away."""

    def pixelMetric(self, metric, option=None, widget=None):
        if metric == QtWidgets.QStyle.PM_DockWidgetSeparatorExtent:
            return 9
        return super().pixelMetric(metric, option, widget)


def _excepthook(kind, value, tb) -> None:
    """Report an unexpected error instead of vanishing.

    Each error is shown once.  One raised on every mouse move (GitHub #13)
    used to bring the box back as fast as it was closed, so the only way
    out was to kill the program.
    """
    text = "".join(traceback.format_exception(kind, value, tb))
    sys.stderr.write(text)
    app = QtWidgets.QApplication.instance()
    if app is None:
        return
    frames = traceback.extract_tb(tb)
    where = (frames[-1].filename, frames[-1].lineno) if frames else None
    key = (kind.__name__, where)
    if key in _reported or _reporting:
        return
    _reported.add(key)
    _reporting.append(key)
    try:
        _show_error(kind, value, text)
    finally:
        _reporting.pop()


def _show_error(kind, value, text) -> None:
    box = QtWidgets.QMessageBox()
    box.setIcon(QtWidgets.QMessageBox.Critical)
    box.setWindowTitle("%s - unexpected error" % APP_NAME)
    box.setText("Something went wrong, but the model is still open.\n\n%s: %s"
                % (kind.__name__, value))
    box.setDetailedText(text)
    box.exec()


def _other_studies(beam, bend, note) -> str:
    """Every other kind of simulation once, small: each brings something
    into the solver's process that nothing else does.  What went wrong, or
    nothing."""
    import math
    import tempfile
    import time

    import numpy as np

    from .core import kernel
    from .core.document import Document
    from .core.features import PrimitiveFeature
    from .simulation import airflow, live, study
    from .simulation.motion import MotionJob

    beam.material = "Steel, Mild"
    bend.fineness = 1.0
    for kind in (study.FATIGUE, study.PERMANENT, study.VIBRATION,
                 study.BUCKLING, study.SHAPE):
        bend.kind = kind
        # pushed along it, or there is nothing to buckle
        bend.items[1].direction = (-1.0, 0.0, 0.0) \
            if kind == study.BUCKLING else (0.0, 0.0, -1.0)
        study.run(beam, bend)
    face = bend.items[0].targets
    end = bend.items[1].targets
    warm = study.Study("selftest", kind=study.HEAT)
    warm.add(study.Item(kind=study.TEMPERATURE, value="20", targets=face))
    warm.add(study.Item(kind=study.HEATING, value="5", targets=end))
    study.run(beam, warm)
    note("ok  fatigue, bending, vibration, buckling, shape and heat")

    box = Document()
    for kind, a, b, c, at in (("box", 104, 64, 44, (0, 0, 0)),
                              ("box", 100, 60, 40, (2, 2, 2)),
                              ("cylinder", 12, 10, 0, (20, 32, 38)),
                              ("cylinder", 12, 10, 0, (84, 32, 38))):
        one = PrimitiveFeature()
        one.kind, one.a, one.b, one.c = kind, str(a), str(b), str(c)
        one.origin = [str(v) for v in at]
        one.operation = "cut" if box.features else "new"
        box.add_feature(one)
    box.rebuild()
    rims = {}
    for edge in kernel.edges(box.shape):
        x0, y0, z0, x1, y1, z1 = kernel.bounding_box(edge)
        if z0 > 43.9 and x1 - x0 < 30 and y1 - y0 > 10:
            rims[round((x0 + x1) / 2)] = study.capture(box, edge)
    air = airflow.AirStudy(fineness=0.06)
    air.add(airflow.Opening(airflow.BLOWER, targets=[rims[20]], flow="1"))
    air.add(airflow.Opening(airflow.OPENING, targets=[rims[84]]))
    airflow.run(box, air)
    note("ok  air went through a box")

    # one link on a pin, let go in a process that is talked to
    folder = tempfile.mkdtemp(prefix="inventcraft-selftest-live-")
    data = dict(
        bodies=[dict(mass=1, centre=[0, 0, 0], fixed=True,
                     inertia=np.eye(3).tolist()),
                dict(mass=2e-4, centre=[30, 0, 0],
                     inertia=np.diag([.004, .06, .06]).tolist())],
        rows=[], rubs=[], joined=[], gravity=[0, 0, -9810], size=60.0,
        pairs=[], bounce=0.3, slip=0.3,
        floor=dict(at=[0, 0, -900], way=[0, 0, 1]))
    np.savez(os.path.join(folder, "skins.npz"))
    going = live.Live(MotionJob(folder, data, ["", "a"], [[], []], {}, [],
                                [], {}), False, False)
    try:
        # answered by a thread, or a process that never came would hang this
        import threading
        calls = threading.Thread(target=going.connect, daemon=True)
        calls.start()
        calls.join(60)
        fell, until = 0.0, time.perf_counter() + 20
        while fell > -1.0 and time.perf_counter() < until \
                and going.line is not None:
            going.listen()
            got = going.now()
            if got is not None:
                fell = float(got[0][1][2])
            time.sleep(0.01)
    finally:
        going.close()
    if fell > -1.0 or math.isnan(fell):
        return "nothing fell in free mode"
    note("ok  a part fell in free mode")
    return ""


def selftest(report_path: str = "") -> int:
    """Prove a built copy actually works, without opening a window.

    This exists because of one specific failure.  OpenCASCADE arrives as a
    single compiled module that links VTK, so a build that quietly leaves
    the VTK DLLs out still produces a perfectly good looking InventCraft.exe
    that dies on the first import with "DLL load failed".  A build that is
    never started before it is published is a build that ships that.

    The result goes to a file rather than to the console, because a
    windowed build has no console to write to: printing from one goes
    nowhere, which is no use to whoever is trying to find out why the
    build is broken.  Each step is written as it finishes, so a run that
    hangs still says how far it got.
    """
    import tempfile

    path = report_path or os.path.join(tempfile.gettempdir(),
                                       "inventcraft-selftest.txt")
    steps = []

    def note(text):
        steps.append(text)
        try:
            with open(path, "w", encoding="utf-8") as handle:
                handle.write(os.linesep.join(steps) + os.linesep)
        except OSError:
            pass
        if sys.stdout is not None:
            try:
                print(text, flush=True)
            except (ValueError, OSError):
                pass

    try:
        note("selftest %s starting" % __version__)
        from .core import hlr, kernel
        from .core.document import Document
        from .core.features import PrimitiveFeature
        note("ok  imported the kernel (OpenCASCADE loaded)")

        document = Document()
        for kind, a, b, c, operation in (("box", 40, 30, 10, "new"),
                                         ("cylinder", 5, 40, 0, "cut")):
            feature = PrimitiveFeature()
            (feature.kind, feature.a, feature.b, feature.c,
             feature.operation) = kind, str(a), str(b), str(c), operation
            document.add_feature(feature)
        document.rebuild()
        if document.shape is None or document.shape.IsNull():
            note("FAIL  the kernel built nothing")
            return 1
        volume = kernel.volume(document.shape)
        note("ok  built a solid, volume %.1f mm3" % volume)

        # The workers are this same program started again with --worker,
        # so a build that bundles everything the window needs can still
        # leave out something only a worker imports. One is started, and
        # the same solid is built in it and brought back.
        from .core import workers
        if workers.ENABLED:
            helpers = workers.Pool(size=1)
            try:
                helpers.start()
                if not helpers.wait_ready(timeout=90):
                    raise RuntimeError("a worker process did not start")
                answer = helpers.submit("ping").result(timeout=30)
                note("ok  a worker process answered (pid %s)"
                     % answer.get("pid"))
                there = Document()
                there.load_dict(document.to_dict())
                request = there.remote_request()
                result = helpers.submit_to(there.remote_key, "rebuild",
                                           **request).result(timeout=120)
                there.apply_remote(result, request)
                if there.shape is None or abs(
                        kernel.volume(there.shape) - volume) > 1e-6:
                    note("FAIL  a worker built something else")
                    return 1
                note("ok  a worker built the same solid and sent it back")
                # and read a STEP file, which is what opening one does now
                from .core import fileio
                folder = tempfile.mkdtemp(prefix="inventcraft-selftest-step-")
                step = os.path.join(folder, "t.step")
                fileio.write_shape(document.shape, step)
                helpers.submit("translate", path=step).result(timeout=120)
                read = fileio._from_disk_cache(step)
                import shutil as _shutil
                _shutil.rmtree(folder, ignore_errors=True)
                if read is None or abs(kernel.volume(read) - volume) > 1e-3:
                    note("FAIL  a worker could not translate a STEP file")
                    return 1
                note("ok  a worker translated a STEP file")
            finally:
                helpers.shutdown()

        # the mesher and solver are libraries nothing else touches, one
        # with an OpenCASCADE of its own: a beam, bent
        from .simulation import study
        import platform
        absent = study.available()
        if absent and not (sys.platform == "linux"
                           and platform.machine() != "x86_64"):
            note("FAIL  %s" % absent)
            return 1
        beam = Document()
        bar = PrimitiveFeature()
        bar.kind, bar.a, bar.b, bar.c, bar.operation = (
            "box", "100", "10", "10", "new")
        beam.add_feature(bar)
        beam.rebuild()
        faces = sorted(kernel.faces(beam.shape),
                       key=lambda f: sum(kernel.bounding_box(f)[::3]))
        bend = study.Study("selftest")
        bend.add(study.Item(kind=study.FIXED, targets=[
            study.capture(beam, faces[0])]))
        bend.add(study.Item(kind=study.FORCE, value="100",
                            direction=(0.0, 0.0, -1.0), targets=[
                                study.capture(beam, faces[-1])]))
        # coarse, and fine enough for the other solver, for large models
        for bend.fineness in () if absent else (1.0, 3.0):
            told = study.run(beam, bend).summary
            bent = told["max_displacement"]
            if not 0.17 < bent < 0.21:
                note("FAIL  the simulation bent a beam %.4f mm, not 0.19"
                     % bent)
                return 1
            note("ok  a static simulation of %d nodes bent a beam %.4f mm"
                 % (told["nodes"], bent))
        if absent:
            note("note  %s" % absent)
        else:
            wrong = _other_studies(beam, bend, note)
            if wrong:
                note("FAIL  %s" % wrong)
                return 1

        projection = hlr.project(document.shape, *hlr.ORIENTATIONS["front"])
        if not projection.ok or not projection.lines:
            note("FAIL  nothing projected: %s" % projection.error)
            return 1
        note("ok  projected %d line(s)" % len(projection.lines))

        from PySide6 import QtWidgets as _widgets
        application = (_widgets.QApplication.instance()
                       or _widgets.QApplication([]))
        from .ui import icons
        from .ui.main_window import MainWindow          # noqa: F401
        icons.app_icon()
        note("ok  Qt started and the interface imported")

        # Export really is exercised, not just imported.  The build's
        # exclude list is what keeps PySide6 from adding hundreds of
        # megabytes, and the way it goes wrong is by dropping a module
        # that only one feature needs: QtSvg for SVG, QtPrintSupport for
        # PDF and printing.  Importing them proves they are bundled;
        # writing a file with them proves they work.
        import tempfile as _temp

        from .core import drawing as _dwg
        from .ui import drawingexport

        sheet_doc = _dwg.DrawingDocument()
        sheet = sheet_doc.add_sheet("A4")
        folder = _temp.mkdtemp(prefix="inventcraft-selftest-")
        pdf = drawingexport.to_pdf(sheet_doc, os.path.join(folder, "t.pdf"))
        svg = drawingexport.to_svg(sheet_doc, sheet,
                                   os.path.join(folder, "t.svg"))
        if os.path.getsize(pdf) < 500 or os.path.getsize(svg) < 200:
            note("FAIL  export produced an empty file")
            return 1
        note("ok  wrote a PDF (%d bytes) and an SVG (%d bytes)"
             % (os.path.getsize(pdf), os.path.getsize(svg)))
        # the MP4 writer lives in a Qt plugin and libraries of its own,
        # which nothing else would miss
        from PySide6 import QtGui as _gui
        from .ui.video import VideoWriter
        try:
            film = VideoWriter(os.path.join(folder, "t.mp4"), 320, 180, 30)
            frame = _gui.QImage(320, 180, _gui.QImage.Format_RGB32)
            frame.fill(0xff8a7f)
            for _i in range(5):
                film.add(frame)
            note("ok  wrote an MP4 (%d bytes)"
                 % os.path.getsize(film.close()))
        except ValueError as exc:
            if sys.platform == "win32":
                raise
            # a Linux without a codec still has everything else
            note("note  no MP4 here: %s" % exc)
        assets = os.path.join(os.path.dirname(icons.__file__), "assets")
        if not all(os.path.exists(os.path.join(assets, *there)) for there in (
                ("shaders", "RaytraceBase.fs"), ("textures", "bumps"))):
            note("FAIL  the shaders or the bump maps are missing")
            return 1
        note("ok  the shaders and bump maps are there")
        import shutil as _shutil
        _shutil.rmtree(folder, ignore_errors=True)

        application.quit()

        note("PASS  %s %s is a working build" % (APP_NAME, __version__))
        return 0
    except Exception as exc:                            # noqa: BLE001
        import traceback
        note("FAIL  %s: %s" % (type(exc).__name__, exc))
        note(traceback.format_exc())
        return 1


def glcheck(app, window_class, report_path: str = "") -> int:
    """Open the real window and say whether the 3D view got OpenGL.

    The self test proves the build runs; this proves it can draw.  A
    Linux build carrying its own copies of the system's graphics
    libraries, or of the C++ runtime under them, starts, works headless,
    and then cannot get an OpenGL window on any desktop newer than the
    one it was built on.  Run on a current distribution, this catches
    that before anyone downloads it.
    """
    import time

    errors = []
    sys.excepthook = lambda kind, value, tb: errors.append(
        "%s: %s" % (kind.__name__, value))
    window = window_class()
    window.resize(1200, 800)
    window.show()
    app.processEvents()
    # the start page hides the 3D view: a new part puts it on screen
    window.new_document(prompt=False)
    deadline = time.monotonic() + 4.0
    while time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)
    drawn = bool(getattr(window.viewport, "_ready", False))
    ok = drawn and not errors
    lines = ["glcheck %s" % __version__,
             "platform %s, session %s" % (app.platformName(),
                                          os.environ.get("XDG_SESSION_TYPE",
                                                         "?")),
             "3D view ready: %s" % drawn,
             "drawn by %s" % (window.viewport.graphics() if drawn else "?")]
    lines += errors
    lines.append("PASS" if ok else "FAIL")
    text = "".join(line + chr(10) for line in lines)
    if report_path:
        with open(report_path, "w", encoding="utf-8") as handle:
            handle.write(text)
    else:
        sys.stdout.write(text)
    return 0 if ok else 1


def opens(path: str) -> bool:
    """Whether File > Open takes this kind of file: our own, STEP and its
    like, meshes, and what a plugin reads."""
    from .core import fileformat, meshimport, plugins, stepimport
    kind = os.path.splitext(path)[1].lower()
    return kind in tuple(fileformat.EXTENSIONS.values()) \
        or kind in stepimport.FOREIGN or meshimport.is_mesh(path) \
        or plugins.format_for(path) is not None \
        or plugins.registry().switched_off_for(path) is not None


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)

    # before anything reads a setting
    from .core import portable
    portable.use()

    if "--check" in argv:
        # a folder rebuilt and self checked without a window (batch.py)
        from . import batch
        return batch.main(argv[1:])
    if "--git-sync" in argv:
        # a project's files and their text folders brought to agree, from
        # a git hook or a build machine (core/gittree.py)
        from .core import gittree
        return gittree.main([a for a in argv[1:] if a != "--git-sync"])
    if "--textconv" in argv:
        # git's textconv: a document as text for `git diff` (see
        # core.fileformat.text_dump and Projects, Edit, Git)
        from .core import fileformat
        paths = [a for a in argv[1:] if a != "--textconv"]
        for path in paths:
            sys.stdout.write(fileformat.text_dump(path))
        return 0
    if "--mcp" in argv:
        # the MCP server an agent talks to; it starts headless hosts
        # (below) for the geometry and never touches it itself
        from .mcp.server import main as mcp_main
        return mcp_main([a for a in argv[1:] if a != "--mcp"])
    if "--headless" in argv and "--serve" in argv:
        # a copy of InventCraft with no window, serving bridge ops on
        # stdin and stdout for the MCP server (see bridge/host.py)
        from .bridge import host
        return host.serve()
    if "--worker" in argv:
        # a copy of InventCraft doing geometry for the window: no Qt, no window,
        # just requests on stdin (see core/worker.py)
        from .core import worker
        return worker.serve()
    if "--simulate" in argv:
        # a static study worked out in a process of its own: the mesher
        # brings its own OpenCASCADE (see simulation/solver.py)
        from .simulation import solver
        return solver.main(argv[argv.index("--simulate") + 1:])
    if "--selftest" in argv:
        where = argv.index("--selftest")
        report = argv[where + 1] if len(argv) > where + 1 else ""
        return selftest(report)
    if "--version" in argv:
        print(__version__)
        return 0
    if "--checkupdate" in argv:
        # ask the update feed, as the program does, and say what it said:
        # the Linux build runs this on other distributions (GitHub #7)
        from .core import update
        try:
            release = update.check()
        except Exception as exc:
            print("FAIL %s: %s" % (type(exc).__name__, exc))
            return 1
        print("PASS the feed offers %s" % release.version)
        return 0
    if "--finish-update" in argv:
        # Linux: this same program, started by the one that is closing,
        # to put the staged update in place once it has gone
        where = argv.index("--finish-update")
        folder, pid, then = (argv[where + 1:where + 4] + ["", "0", ""])[:3]
        from .core import swap
        new = os.path.join(folder, os.path.basename(sys.executable))
        return 0 if swap.finish(folder, int(pid or 0), new,
                                relaunch=(then == "relaunch")) else 1

    QtCore.QCoreApplication.setAttribute(
        QtCore.Qt.AA_UseHighDpiPixmaps, True)

    if sys.platform.startswith("linux"):
        # OpenCASCADE draws into an X11 window, so on a Wayland desktop
        # InventCraft runs through XWayland.  Forced, not defaulted: a desktop
        # that sets QT_QPA_PLATFORM=wayland for everything left the 3D view
        # with a window it cannot draw in.  INVENTCRAFT_QT_PLATFORM overrides it
        # for anyone who knows better.
        os.environ["QT_QPA_PLATFORM"] = (
            os.environ.get("INVENTCRAFT_QT_PLATFORM") or "xcb")

    # The size of text and buttons.  Qt takes it only as it starts, and only
    # from here, so it is taken away again after: a program started from
    # InventCraft, or InventCraft restarted, is not to be sized by it.
    from .core import prefs as user_prefs
    bigger = user_prefs.prefs().ui_scale
    # asked before anything writes them
    first_start = not user_prefs.kept()
    sized = bigger != 100 and not os.environ.get("QT_SCALE_FACTOR")
    if sized:
        os.environ["QT_SCALE_FACTOR"] = "%g" % (bigger / 100.0)
    app = QtWidgets.QApplication(argv)
    if sized:
        os.environ.pop("QT_SCALE_FACTOR", None)
    # what it was started with: Preferences asks for a restart by it
    app.setProperty("ui_scale", bigger if sized else 100)
    # stored under the old name, shown under the new one: Qt keeps the
    # settings in a place named after the application name
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    # the menu entry tools/linux/install.sh writes, so a Linux desktop
    # puts the window under InventCraft's icon
    app.setDesktopFileName("inventcraft")
    app.setApplicationVersion(__version__)
    app.setOrganizationName("IITEG")

    if sys.platform == "win32":
        try:
            # No version in the id.  Windows keys taskbar pins and jump
            # lists off this string, so putting the version in it would
            # quietly break somebody's pinned shortcut on every update.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "IITEG.InventCraft")
        except Exception:
            pass

    # the first start ever is in the computer's own language, when there is
    # a table for it (GitHub #193); Quick Setup shows it, to be changed
    if first_start:
        from .ui import i18n
        user_prefs.prefs().language = i18n.system_language()

    # The colour scheme, and the user's own colours in it, go on before
    # anything is built with them: a few modules take a colour as they load.
    from .ui import icons, theme
    theme.set_theme(user_prefs.prefs().theme)
    icons.use_theme(theme.current_theme())
    theme.apply_colours()

    # the splash goes up before the modeller loads, so the wait has
    # something on screen and something to say
    splash = None
    if "--glcheck" not in argv and not os.environ.get("INVENTCRAFT_NO_SPLASH"):
        try:
            from .ui.splash import Splash
            splash = Splash(__version__)
            splash.show()
            splash.keep_moving()
            splash.message("Loading the modeller")
        except Exception:
            splash = None

    from .ui.main_window import MainWindow
    from .ui.theme import stylesheet

    app.setWindowIcon(icons.app_icon())
    app.setStyleSheet(stylesheet())
    app.setStyle(GripStyle("Fusion"))
    app.setStyleSheet(stylesheet())

    if "--glcheck" in argv:
        where = argv.index("--glcheck")
        report = argv[where + 1] if len(argv) > where + 1 else ""
        return glcheck(app, MainWindow, report)

    sys.excepthook = _excepthook

    if splash is not None:
        splash.message("Building the workspace")
    window = MainWindow()
    # should it ever stop answering, where it stood is in hang.log
    from .core import hanglog
    watch = hanglog.Watch()
    alive = QtCore.QTimer(window)
    alive.timeout.connect(watch.beat)
    alive.start(1000)
    watch.start()
    # start maximised, like every other CAD package - and it avoids the
    # viewport being sized before the window manager has settled
    window.showMaximized()
    if splash is not None:
        splash.finish(window)

    # After the window is up, never before: a staged update or a check is
    # not worth delaying the thing the person actually asked for.
    QtCore.QTimer.singleShot(1200, window.updater.on_start)
    window.news.on_start()
    # agents may drive the open documents, if the user allowed it last time
    QtCore.QTimer.singleShot(0, window.agent_bridge.apply_preferences)
    # each kind of file its own icon in Explorer, also for a copy that
    # has only ever updated itself and so never ran the installer's
    # registration (ui/winassoc.py)
    from .ui import winassoc
    QtCore.QTimer.singleShot(3500, winassoc.register_if_installed)

    # the first start ever: the mouse and the look, tried on a part
    if first_start and len(argv) < 2:
        QtCore.QTimer.singleShot(400, window.quick_setup)

    # what a crash left unsaved, once the window has drawn itself
    QtCore.QTimer.singleShot(700, window.recovery.on_start)

    from .core import fileformat

    for arg in argv[1:]:
        if os.path.isfile(arg) and opens(arg):
            if arg.lower().endswith(tuple(fileformat.EXTENSIONS.values())):
                window.open_path(arg)
            else:
                # another system's file may ask something: the window first
                QtCore.QTimer.singleShot(
                    0, lambda path=os.path.abspath(arg):
                    window.open_path(path))
            break

    try:
        return app.exec()
    finally:
        watch.stop()


if __name__ == "__main__":
    sys.exit(main())
