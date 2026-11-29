"""The Machine window: connect to a CNC machine, jog it, run a program,
and watch the head move in the model while it cuts.

The protocols are in core/machine.py; here are the links that carry them,
on Qt's own serial port, TCP socket and WebSocket, and a simulated GRBL
machine for trying all of it with nothing plugged in.  A machine run from
its own software is handed the file instead (a folder, OctoPrint, a
FluidNC SD card, a Duet).

The machine's own emergency stop is the one that counts.  Stop here asks
the controller to stop; it cannot cut the power.
"""

from __future__ import annotations

import os
import threading
from typing import Callable, List, Optional

from PySide6 import QtCore, QtGui, QtWidgets

from ..core import machine
from . import icons

POLL_MS = 200


# ---------------------------------------------------------------- links

class Link(QtCore.QObject):
    """A way bytes get to a machine and back."""

    received = QtCore.Signal(bytes)
    opened = QtCore.Signal()
    closed = QtCore.Signal(str)

    def open(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        raise NotImplementedError

    def send(self, data: bytes) -> None:
        raise NotImplementedError


class SerialLink(Link):
    def __init__(self, port: str, baud: int, parent=None) -> None:
        super().__init__(parent)
        from PySide6 import QtSerialPort
        self.port = QtSerialPort.QSerialPort(parent=self)
        self.port.setPortName(port)
        self.port.setBaudRate(int(baud))
        self.port.readyRead.connect(
            lambda: self.received.emit(bytes(self.port.readAll())))
        self.port.errorOccurred.connect(self._error)

    def _error(self, error) -> None:
        from PySide6 import QtSerialPort
        if error != QtSerialPort.QSerialPort.NoError:
            self.closed.emit(self.port.errorString())

    def open(self) -> None:
        if self.port.open(QtCore.QIODevice.ReadWrite):
            # most boards reset when the port opens; GRBL says hello
            self.port.setDataTerminalReady(True)
            self.opened.emit()
        else:
            self.closed.emit(self.port.errorString())

    def close(self) -> None:
        if self.port.isOpen():
            self.port.close()
        self.closed.emit("")

    def send(self, data: bytes) -> None:
        if self.port.isOpen():
            self.port.write(data)


class TcpLink(Link):
    def __init__(self, host: str, port: int, parent=None) -> None:
        super().__init__(parent)
        from PySide6 import QtNetwork
        self.host, self.port_no = host, int(port)
        self.socket = QtNetwork.QTcpSocket(self)
        self.socket.readyRead.connect(
            lambda: self.received.emit(bytes(self.socket.readAll())))
        self.socket.connected.connect(self.opened.emit)
        self.socket.disconnected.connect(lambda: self.closed.emit(""))
        self.socket.errorOccurred.connect(
            lambda _e: self.closed.emit(self.socket.errorString()))

    def open(self) -> None:
        self.socket.connectToHost(self.host, self.port_no)

    def close(self) -> None:
        self.socket.disconnectFromHost()

    def send(self, data: bytes) -> None:
        self.socket.write(data)


class WebSocketLink(Link):
    """FluidNC's WebSocket, port 81: it sends its replies as binary
    frames, and takes G-code as text."""

    def __init__(self, host: str, parent=None) -> None:
        super().__init__(parent)
        from PySide6 import QtWebSockets
        self.url = host if "://" in host else "ws://%s:81" % host
        self.socket = QtWebSockets.QWebSocket()
        self.socket.binaryMessageReceived.connect(
            lambda data: self.received.emit(bytes(data)))
        self.socket.textMessageReceived.connect(
            lambda text: self.received.emit(text.encode("ascii",
                                                        "replace")))
        self.socket.connected.connect(self.opened.emit)
        self.socket.disconnected.connect(lambda: self.closed.emit(""))

    def open(self) -> None:
        self.socket.open(QtCore.QUrl(self.url))

    def close(self) -> None:
        self.socket.close()

    def send(self, data: bytes) -> None:
        self.socket.sendBinaryMessage(QtCore.QByteArray(data))


class SimulatedLink(Link):
    """A GRBL machine in software, running in real time."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.machine: Optional[machine.SimulatedGrbl] = None
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.clock = QtCore.QElapsedTimer()

    def _reply(self, data: bytes) -> None:
        # later, as a real link would, never inside the call that sent
        QtCore.QTimer.singleShot(1, lambda d=data: self.received.emit(d))

    def open(self) -> None:
        self.machine = machine.SimulatedGrbl(self._reply)
        self.clock.start()
        self.timer.start()
        self.opened.emit()

    def _tick(self) -> None:
        seconds = self.clock.restart() / 1000.0
        if self.machine is not None:
            self.machine.tick(seconds)

    def close(self) -> None:
        self.timer.stop()
        self.machine = None
        self.closed.emit("")

    def send(self, data: bytes) -> None:
        if self.machine is not None:
            self.machine.write(data)


def link_for(connection: machine.Connection, parent=None) -> Link:
    if connection.link == "serial":
        return SerialLink(connection.port, connection.baud, parent)
    if connection.link == "tcp":
        return TcpLink(connection.host, connection.tcp_port, parent)
    if connection.link == "websocket":
        return WebSocketLink(connection.host, parent)
    return SimulatedLink(parent)


# ---------------------------------------------------- editing connections

class ConnectionDialog(QtWidgets.QDialog):
    """One machine's connection: what it speaks and how to reach it."""

    def __init__(self, parent, connection: machine.Connection) -> None:
        super().__init__(parent)
        self.setWindowTitle("Machine Connection")
        self.connection = connection
        form = QtWidgets.QFormLayout(self)
        self.name = QtWidgets.QLineEdit(connection.name)
        self.link = QtWidgets.QComboBox()
        for key, label in machine.LINKS:
            self.link.addItem(label, key)
        self.link.setCurrentIndex(max(0, self.link.findData(connection.link)))
        self.protocol = QtWidgets.QComboBox()
        self.protocol.addItem("GRBL, grblHAL, FluidNC", "grbl")
        self.protocol.addItem("Marlin", "marlin")
        self.protocol.setCurrentIndex(
            max(0, self.protocol.findData(connection.protocol)))
        self.port = QtWidgets.QComboBox()
        self.port.setEditable(True)
        try:
            from PySide6 import QtSerialPort
            for info in QtSerialPort.QSerialPortInfo.availablePorts():
                label = info.portName()
                if info.description():
                    label += "  (%s)" % info.description()
                self.port.addItem(label, info.portName())
        except Exception:
            pass
        if connection.port:
            at = self.port.findData(connection.port)
            if at < 0:
                self.port.addItem(connection.port, connection.port)
                at = self.port.count() - 1
            self.port.setCurrentIndex(at)
        self.baud = QtWidgets.QComboBox()
        for rate in (9600, 57600, 115200, 250000, 921600):
            self.baud.addItem(str(rate), rate)
        self.baud.setCurrentIndex(max(0, self.baud.findData(connection.baud)))
        self.host = QtWidgets.QLineEdit(connection.host)
        self.host.setPlaceholderText("192.168.1.50 or fluidnc.local")
        self.tcp_port = QtWidgets.QSpinBox()
        self.tcp_port.setRange(1, 65535)
        self.tcp_port.setValue(connection.tcp_port)
        self.handoff = QtWidgets.QComboBox()
        for key, label in (("folder", "A folder (USB stick, network share, "
                                      "what the machine's software reads)"),
                           ("octoprint", "OctoPrint"),
                           ("fluidnc", "FluidNC SD card, over Wi-Fi"),
                           ("duet", "Duet, RepRapFirmware")):
            self.handoff.addItem(label, key)
        self.handoff.setCurrentIndex(
            max(0, self.handoff.findData(connection.handoff)))
        self.target = QtWidgets.QLineEdit(connection.target)
        self.target.setPlaceholderText("folder, or the machine's address")
        browse = QtWidgets.QToolButton()
        browse.setIcon(icons.icon("open", 16))
        browse.clicked.connect(self._browse)
        target_row = QtWidgets.QHBoxLayout()
        target_row.addWidget(self.target, 1)
        target_row.addWidget(browse)
        self.rows = {}
        for key, label, widget in (
                ("name", "Name", self.name), ("link", "Connect by", self.link),
                ("protocol", "Controller", self.protocol),
                ("port", "Port", self.port), ("baud", "Speed", self.baud),
                ("host", "Address", self.host),
                ("tcp_port", "TCP port", self.tcp_port),
                ("handoff", "Hand over to", self.handoff),
                ("target", "Where", target_row)):
            form.addRow(label, widget)
            self.rows[key] = widget
        self.form = form
        note = QtWidgets.QLabel(
            "The machine's own emergency stop is the one that counts: "
            "Stop here only asks the controller.")
        note.setWordWrap(True)
        note.setProperty("hint", True)
        form.addRow(note)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)
        self.link.currentIndexChanged.connect(self._shown)
        self._shown()

    def _browse(self) -> None:
        folder = QtWidgets.QFileDialog.getExistingDirectory(
            self, "Folder the machine reads", self.target.text())
        if folder:
            self.target.setText(folder)

    def _shown(self) -> None:
        link = self.link.currentData()
        show = {"serial": ("protocol", "port", "baud"),
                "tcp": ("protocol", "host", "tcp_port"),
                "websocket": ("protocol", "host"),
                "simulator": (),
                "handoff": ("handoff", "target")}.get(link, ())
        for key in ("protocol", "port", "baud", "host", "tcp_port",
                    "handoff", "target"):
            widget = self.rows[key]
            visible = key in show
            label = self.form.labelForField(widget)
            if isinstance(widget, QtWidgets.QLayout):
                for i in range(widget.count()):
                    w = widget.itemAt(i).widget()
                    if w is not None:
                        w.setVisible(visible)
            else:
                widget.setVisible(visible)
            if label is not None:
                label.setVisible(visible)

    def result_connection(self) -> machine.Connection:
        return machine.Connection(
            name=self.name.text().strip() or "My machine",
            protocol=self.protocol.currentData() or "grbl",
            link=self.link.currentData() or "serial",
            port=self.port.currentData() or self.port.currentText().split(
                " ")[0],
            baud=int(self.baud.currentData() or 115200),
            host=self.host.text().strip(),
            tcp_port=self.tcp_port.value(),
            handoff=self.handoff.currentData() or "folder",
            target=self.target.text().strip())


# --------------------------------------------------------------- window

class MachineWindow(QtWidgets.QWidget):
    """Connect, jog, run.  ``position`` says where the head is, in the
    program's own coordinates, for the model to show it."""

    position = QtCore.Signal(float, float, float)
    running = QtCore.Signal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Machine")
        self.setWindowIcon(icons.icon("machine", 24))
        self.setMinimumWidth(400)
        self.link: Optional[Link] = None
        self.protocol: Optional[machine.Protocol] = None
        self.program = ""
        self.program_name = ""
        self.connections: List[machine.Connection] = \
            machine.load_connections() or [machine.Connection(
                "Simulated machine", "grbl", "simulator")]
        self.poll = QtCore.QTimer(self)
        self.poll.setInterval(POLL_MS)
        self.poll.timeout.connect(self._poll)

        root = QtWidgets.QVBoxLayout(self)
        top = QtWidgets.QHBoxLayout()
        self.chooser = QtWidgets.QComboBox()
        self._fill_chooser()
        edit = QtWidgets.QToolButton()
        edit.setText("Edit...")
        edit.clicked.connect(self._edit)
        add = QtWidgets.QToolButton()
        add.setText("New...")
        add.clicked.connect(self._new)
        self.connect_button = QtWidgets.QPushButton("Connect")
        self.connect_button.clicked.connect(self.toggle_connection)
        top.addWidget(self.chooser, 1)
        top.addWidget(edit)
        top.addWidget(add)
        top.addWidget(self.connect_button)
        root.addLayout(top)

        status = QtWidgets.QGroupBox("Machine")
        grid = QtWidgets.QGridLayout(status)
        self.state = QtWidgets.QLabel("Offline")
        font = self.state.font()
        font.setPointSizeF(font.pointSizeF() * 1.4)
        font.setBold(True)
        self.state.setFont(font)
        grid.addWidget(self.state, 0, 0, 1, 4)
        self.readouts = []
        for col, axis in enumerate("XYZ"):
            label = QtWidgets.QLabel("%s  0.000" % axis)
            mono = QtGui.QFontDatabase.systemFont(
                QtGui.QFontDatabase.FixedFont)
            mono.setPointSizeF(mono.pointSizeF() * 1.3)
            label.setFont(mono)
            grid.addWidget(label, 1, col)
            self.readouts.append(label)
        self.feed_label = QtWidgets.QLabel("")
        grid.addWidget(self.feed_label, 1, 3)
        root.addWidget(status)

        jog = QtWidgets.QGroupBox("Jog")
        jg = QtWidgets.QGridLayout(jog)
        self.jog_buttons = []

        def jbutton(text, dx, dy, dz, r, c):
            b = QtWidgets.QPushButton(text)
            b.setMinimumWidth(48)
            b.clicked.connect(lambda: self._jog(dx, dy, dz))
            jg.addWidget(b, r, c)
            self.jog_buttons.append(b)
        jbutton("Y+", 0, 1, 0, 0, 1)
        jbutton("X-", -1, 0, 0, 1, 0)
        jbutton("X+", 1, 0, 0, 1, 2)
        jbutton("Y-", 0, -1, 0, 2, 1)
        jbutton("Z+", 0, 0, 1, 0, 3)
        jbutton("Z-", 0, 0, -1, 2, 3)
        self.step = QtWidgets.QComboBox()
        for s in (0.1, 1.0, 10.0, 50.0):
            self.step.addItem("%g mm" % s, s)
        self.step.setCurrentIndex(1)
        self.jog_feed = QtWidgets.QSpinBox()
        self.jog_feed.setRange(10, 20000)
        self.jog_feed.setValue(1500)
        self.jog_feed.setSuffix(" mm/min")
        jg.addWidget(QtWidgets.QLabel("Step"), 0, 4)
        jg.addWidget(self.step, 0, 5)
        jg.addWidget(QtWidgets.QLabel("Speed"), 1, 4)
        jg.addWidget(self.jog_feed, 1, 5)
        lower = QtWidgets.QHBoxLayout()
        for text, fn in (
                ("Home", lambda: self.protocol and self.protocol.home()),
                ("Unlock", lambda: self.protocol and self.protocol.unlock()),
                ("Zero X Y", lambda: self.protocol
                 and self.protocol.zero("XY")),
                ("Zero Z", lambda: self.protocol
                 and self.protocol.zero("Z"))):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(fn)
            lower.addWidget(b)
            self.jog_buttons.append(b)
        jg.addLayout(lower, 3, 0, 1, 6)
        root.addWidget(jog)

        run = QtWidgets.QGroupBox("Program")
        rg = QtWidgets.QGridLayout(run)
        self.program_label = QtWidgets.QLabel("No program loaded")
        rg.addWidget(self.program_label, 0, 0, 1, 4)
        self.start_button = QtWidgets.QPushButton("Start")
        self.start_button.clicked.connect(self.start)
        self.pause_button = QtWidgets.QPushButton("Pause")
        self.pause_button.clicked.connect(self.pause_or_resume)
        self.stop_button = QtWidgets.QPushButton("Stop")
        self.stop_button.clicked.connect(self.stop)
        self.send_button = QtWidgets.QPushButton("Hand Over File")
        self.send_button.clicked.connect(self.hand_over)
        rg.addWidget(self.start_button, 1, 0)
        rg.addWidget(self.pause_button, 1, 1)
        rg.addWidget(self.stop_button, 1, 2)
        rg.addWidget(self.send_button, 1, 3)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setRange(0, 1000)
        self.progress.setFormat("%p%")
        rg.addWidget(self.progress, 2, 0, 1, 4)
        over = QtWidgets.QHBoxLayout()
        over.addWidget(QtWidgets.QLabel("Feed"))
        for text, step in (("-10%", -10), ("100%", 0), ("+10%", 10)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(lambda _=False, s=step: self.protocol
                              and self.protocol.override_feed(s))
            over.addWidget(b)
        over.addStretch(1)
        rg.addLayout(over, 3, 0, 1, 4)
        root.addWidget(run)

        self.console = QtWidgets.QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(800)
        root.addWidget(self.console, 1)
        line = QtWidgets.QHBoxLayout()
        self.command = QtWidgets.QLineEdit()
        self.command.setPlaceholderText("Send a line of G-code, $$ for "
                                        "GRBL's settings")
        self.command.returnPressed.connect(self._send_line)
        line.addWidget(self.command)
        root.addLayout(line)
        warn = QtWidgets.QLabel("Keep a hand near the machine's own "
                                "emergency stop. Stop here only asks the "
                                "controller.")
        warn.setProperty("hint", True)
        warn.setWordWrap(True)
        root.addWidget(warn)
        self._sync()

    # -- connections --------------------------------------------------------

    def _fill_chooser(self) -> None:
        self.chooser.clear()
        for c in self.connections:
            self.chooser.addItem(c.label())

    def current(self) -> machine.Connection:
        at = max(0, self.chooser.currentIndex())
        return self.connections[at]

    def _edit(self) -> None:
        at = max(0, self.chooser.currentIndex())
        dialog = ConnectionDialog(self, self.connections[at])
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.connections[at] = dialog.result_connection()
            machine.save_connections(self.connections)
            self._fill_chooser()
            self.chooser.setCurrentIndex(at)
            self._sync()

    def _new(self) -> None:
        dialog = ConnectionDialog(self, machine.Connection())
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.connections.append(dialog.result_connection())
            machine.save_connections(self.connections)
            self._fill_chooser()
            self.chooser.setCurrentIndex(len(self.connections) - 1)
            self._sync()

    def connected(self) -> bool:
        return self.protocol is not None

    def toggle_connection(self) -> None:
        if self.connected():
            self.disconnect_machine()
            return
        c = self.current()
        if c.link == "handoff":
            self._say("%s takes the file: Hand Over File sends it." % c.name)
            self._sync()
            return
        self.link = link_for(c, self)
        self.protocol = machine.protocol_for(c.protocol, self.link.send)
        self.protocol.listeners.append(self._say)
        self.link.received.connect(self.protocol.feed)
        self.link.opened.connect(self._opened)
        self.link.closed.connect(self._closed)
        self._say("Connecting to %s..." % c.label())
        self.link.open()
        self._sync()

    def _opened(self) -> None:
        self._say("Connected.")
        self.poll.start()
        self._sync()

    def _closed(self, why: str) -> None:
        if why:
            self._say("Connection lost: %s" % why)
        self.poll.stop()
        self.protocol = None
        self.link = None
        self._sync()

    def disconnect_machine(self) -> None:
        if self.link is not None:
            self.link.close()
        self._closed("")

    # -- running ------------------------------------------------------------

    def load(self, name: str, text: str) -> None:
        self.program = text
        self.program_name = name
        count = sum(1 for line in text.splitlines()
                    if machine.clean(line))
        self.program_label.setText("%s, %d lines" % (name, count))
        self._sync()

    def start(self) -> None:
        if not self.connected() or not self.program:
            return
        answer = QtWidgets.QMessageBox.question(
            self, "Start",
            "Run %s on %s now?  Check the tool, the stock and the work "
            "origin (top of the stock, lower left corner) first."
            % (self.program_name, self.current().name))
        if answer != QtWidgets.QMessageBox.Yes:
            return
        try:
            self.protocol.start(self.program)
        except RuntimeError as exc:
            self._say(str(exc))
            return
        self.running.emit(True)
        self._sync()

    def pause_or_resume(self) -> None:
        job = self.protocol.job if self.protocol else None
        if job is None:
            return
        if job.paused:
            self.protocol.resume()
        else:
            self.protocol.pause()
        self._sync()

    def stop(self) -> None:
        if self.protocol is not None:
            self.protocol.stop()
            self.running.emit(False)
        self._sync()

    def hand_over(self) -> None:
        c = self.current()
        if not self.program:
            return
        handoff = machine.Handoff(c.handoff, c.target)
        name = self.program_name or "program.nc"

        def work():
            try:
                where = handoff.send(name, self.program)
                QtCore.QMetaObject.invokeMethod(
                    self, "_handed", QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, "Sent to %s" % where))
            except Exception as exc:
                QtCore.QMetaObject.invokeMethod(
                    self, "_handed", QtCore.Qt.QueuedConnection,
                    QtCore.Q_ARG(str, "Could not send it: %s" % exc))
        threading.Thread(target=work, daemon=True).start()
        self._say("Sending %s..." % name)

    @QtCore.Slot(str)
    def _handed(self, text: str) -> None:
        self._say(text)

    def _jog(self, dx: float, dy: float, dz: float) -> None:
        if self.protocol is None:
            return
        s = self.step.currentData() or 1.0
        self.protocol.jog(dx * s, dy * s, dz * s, self.jog_feed.value())

    def _send_line(self) -> None:
        text = self.command.text().strip()
        if text and self.protocol is not None:
            self._say("> " + text)
            self.protocol.command(text)
        self.command.clear()

    def _poll(self) -> None:
        if self.protocol is None:
            return
        self.protocol.poll()
        s = self.protocol.status
        self.state.setText(s.state)
        colour = {machine.ALARM: "#c0392b", machine.RUN: "#2e8b57",
                  machine.HOLD: "#b9820f", machine.JOG: "#2e8b57"}.get(
            s.state, "")
        self.state.setStyleSheet("color: %s;" % colour if colour else "")
        for label, axis, value in zip(self.readouts, "XYZ", s.work):
            label.setText("%s %8.3f" % (axis, value))
        self.feed_label.setText("F %d  %d%%" % (s.feed, s.overrides[0]))
        self.position.emit(*s.work)
        job = self.protocol.job
        if job is not None:
            self.progress.setValue(int(job.progress() * 1000))
            self.progress.setFormat("%.1f%%  (%d of %d lines)" % (
                job.progress() * 100, job.done, len(job.lines)))
            if job.finished and s.state == machine.IDLE:
                self.running.emit(False)
        self._sync()

    def _say(self, text: str) -> None:
        self.console.appendPlainText(text)

    def _sync(self) -> None:
        on = self.connected()
        handoff = self.current().link == "handoff" if self.connections \
            else False
        self.connect_button.setText("Disconnect" if on else "Connect")
        self.connect_button.setEnabled(not handoff)
        job = self.protocol.job if self.protocol else None
        busy = job is not None and not job.finished and not job.stopped
        self.start_button.setEnabled(on and bool(self.program) and not busy)
        self.pause_button.setEnabled(on and busy)
        self.pause_button.setText("Resume" if busy and job.paused
                                  else "Pause")
        self.stop_button.setEnabled(on)
        self.send_button.setEnabled(handoff and bool(self.program))
        for b in self.jog_buttons:
            b.setEnabled(on and not busy)
        self.command.setEnabled(on)

    def shutdown(self) -> None:
        self.disconnect_machine()
