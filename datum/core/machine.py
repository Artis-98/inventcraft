"""Talking to a machine: streaming G-code, its position, jogging.

Two halves.  A *protocol* knows what a controller says and wants: how much
G-code may be sent before it has to wait, how to ask where the head is,
how to pause.  A *transport* carries the bytes: a USB serial port, a TCP
connection, a WebSocket (see ui/machine_ui.py, built on Qt's own).  They
meet through two calls, the transport's ``send(bytes)`` and the
protocol's ``feed(bytes)`` for what came back, so either half can change
without the other, and the protocols are tested here against a simulated
controller with no hardware at all.

    GRBL     GRBL 1.1 and what speaks it: grblHAL, FluidNC, most hobby
             routers, lasers and plasma tables.  Streamed by counting
             characters into its 128 byte buffer; ``?`` reports the state
             and position; ``!`` ``~`` and Ctrl-X hold, resume and reset at
             once, overrides change the feed while it runs.
    Marlin   3D printers turned CNC, and the like: one line at a time,
             each waiting for ``ok``; M114 for the position.

Machines that are run from their own software (LinuxCNC, Mach, a closed
plasma controller) are given the file instead: see ``Handoff``.

Safety: nothing here is an emergency stop.  A machine's stop is a button
on the machine, wired to cut its power; this only asks the controller.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple

IDLE = "Idle"
RUN = "Run"
HOLD = "Hold"
ALARM = "Alarm"
HOME = "Home"
JOG = "Jog"
OFFLINE = "Offline"

PROTOCOLS = ("grbl", "marlin")


@dataclass
class Status:
    """What the controller last said about itself."""

    state: str = OFFLINE
    machine: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    work: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    offset: Tuple[float, float, float] = (0.0, 0.0, 0.0)
    feed: float = 0.0
    spindle: float = 0.0
    overrides: Tuple[int, int, int] = (100, 100, 100)
    message: str = ""


def clean(line: str) -> str:
    """A G-code line as sent: comments and spaces out, upper case."""
    line = re.sub(r"\(.*?\)", "", line)
    line = line.split(";", 1)[0]
    return line.strip().upper().replace(" ", "")


@dataclass
class Job:
    """A program being sent, and how far it has got."""

    lines: List[str] = field(default_factory=list)
    sent: int = 0
    done: int = 0
    started: float = 0.0
    paused: bool = False
    stopped: bool = False

    @classmethod
    def of(cls, text: str) -> "Job":
        lines = [clean(raw) for raw in text.splitlines()]
        return cls([line for line in lines if line])

    @property
    def finished(self) -> bool:
        return self.done >= len(self.lines)

    def progress(self) -> float:
        return self.done / len(self.lines) if self.lines else 1.0


class Protocol:
    """What every controller's protocol answers to."""

    name = ""

    def __init__(self, send: Callable[[bytes], None]) -> None:
        self.send = send
        self.status = Status()
        self.job: Optional[Job] = None
        self.log: List[str] = []
        self.listeners: List[Callable[[str], None]] = []
        self._buffer = b""

    # what the controller sent back, a piece at a time
    def feed(self, data: bytes) -> None:
        self._buffer += data
        while b"\n" in self._buffer:
            raw, self._buffer = self._buffer.split(b"\n", 1)
            line = raw.decode("ascii", "replace").strip()
            if line:
                self._line(line)

    def _line(self, line: str) -> None:
        raise NotImplementedError

    def _say(self, text: str) -> None:
        self.log.append(text)
        del self.log[:-500]
        for listener in list(self.listeners):
            listener(text)

    # what can be asked of it
    def poll(self) -> None:
        """Ask where the head is; called on a timer."""

    def start(self, text: str) -> Job:
        if self.job is not None and not self.job.finished \
                and not self.job.stopped:
            raise RuntimeError("a program is running already")
        self.job = Job.of(text)
        self.job.started = time.monotonic()
        self._pump()
        return self.job

    def _pump(self) -> None:
        raise NotImplementedError

    def command(self, line: str) -> None:
        """One line typed by hand, sent when there is room."""
        raise NotImplementedError

    def pause(self) -> None:
        raise NotImplementedError

    def resume(self) -> None:
        raise NotImplementedError

    def stop(self) -> None:
        raise NotImplementedError

    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        raise NotImplementedError

    def home(self) -> None:
        self.command("$H" if self.name == "grbl" else "G28")

    def zero(self, axes: str = "XYZ") -> None:
        """Make where the head is the work origin, on these axes."""
        words = " ".join("%s0" % a for a in axes.upper() if a in "XYZ")
        self.command("G10 L20 P1 " + words if self.name == "grbl"
                     else "G92 " + words)

    def unlock(self) -> None:
        pass

    def override_feed(self, more: int) -> None:
        pass


class Grbl(Protocol):
    """GRBL 1.1 and its family; see the module's notes."""

    name = "grbl"
    RX = 128            # the controller's receive buffer, in characters

    def __init__(self, send: Callable[[bytes], None]) -> None:
        super().__init__(send)
        self._in_flight: List[int] = []      # sizes of lines not yet ok'd
        self._manual: List[str] = []
        self.version = ""

    def _room(self, line: str) -> bool:
        return sum(self._in_flight) + len(line) + 1 <= self.RX

    def _put(self, line: str) -> None:
        self._in_flight.append(len(line) + 1)
        self.send((line + "\n").encode("ascii"))

    def _pump(self) -> None:
        while self._manual and self._room(self._manual[0]):
            self._put(self._manual.pop(0))
        job = self.job
        if job is None or job.paused or job.stopped:
            return
        while job.sent < len(job.lines) and self._room(job.lines[job.sent]):
            self._put(job.lines[job.sent])
            job.sent += 1

    def _line(self, line: str) -> None:
        if line.startswith("<") and line.endswith(">"):
            self._status(line[1:-1])
            return
        if line == "ok" or line.startswith("error"):
            if self._in_flight:
                self._in_flight.pop(0)
                if self.job is not None and self.job.done < self.job.sent:
                    self.job.done += 1
            if line.startswith("error"):
                self._say(line)
            self._pump()
            return
        if line.startswith("Grbl") or line.startswith("[VER"):
            self.version = line
            self._in_flight.clear()
        if line.startswith("ALARM"):
            self.status.state = ALARM
        self._say(line)

    def _status(self, body: str) -> None:
        fields = body.split("|")
        s = self.status
        s.state = fields[0].split(":")[0]
        for f in fields[1:]:
            key, _, value = f.partition(":")
            numbers = [float(v) for v in value.split(",") if v]
            if key == "MPos" and len(numbers) >= 3:
                s.machine = tuple(numbers[:3])
                s.work = tuple(m - o for m, o in zip(s.machine, s.offset))
            elif key == "WPos" and len(numbers) >= 3:
                s.work = tuple(numbers[:3])
                s.machine = tuple(w + o for w, o in zip(s.work, s.offset))
            elif key == "WCO" and len(numbers) >= 3:
                s.offset = tuple(numbers[:3])
                s.work = tuple(m - o for m, o in zip(s.machine, s.offset))
            elif key == "FS" and numbers:
                s.feed = numbers[0]
                s.spindle = numbers[1] if len(numbers) > 1 else 0.0
            elif key == "Ov" and len(numbers) >= 3:
                s.overrides = tuple(int(n) for n in numbers[:3])

    def poll(self) -> None:
        self.send(b"?")

    def command(self, line: str) -> None:
        self._manual.append(clean(line))
        self._pump()

    def pause(self) -> None:
        self.send(b"!")
        if self.job is not None:
            self.job.paused = True

    def resume(self) -> None:
        self.send(b"~")
        if self.job is not None:
            self.job.paused = False
        self._pump()

    def stop(self) -> None:
        """Feed hold, then a soft reset: the controller drops what it has
        and stops at once (it keeps its position)."""
        self.send(b"!")
        self.send(b"\x18")
        if self.job is not None:
            self.job.stopped = True
        self._in_flight.clear()
        self._manual.clear()

    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        words = "".join("%s%.4f" % (a, v) for a, v in
                        (("X", dx), ("Y", dy), ("Z", dz)) if abs(v) > 1e-9)
        if words:
            self.command("$J=G91G21%sF%d" % (words, max(1, int(feed))))

    def cancel_jog(self) -> None:
        self.send(b"\x85")

    def unlock(self) -> None:
        self.command("$X")

    def override_feed(self, more: int) -> None:
        """+10, -10 or 0 (back to 100%) on the feed, while running."""
        self.send({10: b"\x91", -10: b"\x92", 0: b"\x90",
                   1: b"\x93", -1: b"\x94"}.get(more, b""))


class Marlin(Protocol):
    """Marlin and controllers like it; see the module's notes."""

    name = "marlin"
    POSITION = re.compile(r"X:(-?[\d.]+)\s*Y:(-?[\d.]+)\s*Z:(-?[\d.]+)")

    def __init__(self, send: Callable[[bytes], None]) -> None:
        super().__init__(send)
        self._waiting = False
        self._manual: List[str] = []
        self._polling = False

    def _pump(self) -> None:
        if self._waiting:
            return
        if self._manual:
            self._waiting = True
            self.send((self._manual.pop(0) + "\n").encode("ascii"))
            return
        job = self.job
        if job is None or job.paused or job.stopped:
            return
        if job.sent < len(job.lines):
            self._waiting = True
            self.send((job.lines[job.sent] + "\n").encode("ascii"))
            job.sent += 1
            self.status.state = RUN

    def _line(self, line: str) -> None:
        found = self.POSITION.search(line)
        if found:
            self.status.work = tuple(float(v) for v in found.groups())
            self.status.machine = self.status.work
        if line.startswith("ok"):
            self._waiting = False
            if self._polling:
                self._polling = False
            elif self.job is not None and self.job.done < self.job.sent:
                self.job.done += 1
                if self.job.finished:
                    self.status.state = IDLE
            self._pump()
            return
        if line.startswith("start") or line.startswith("echo"):
            if self.status.state == OFFLINE:
                self.status.state = IDLE
        if line.startswith("Error") or line.startswith("!!"):
            self._say(line)
            return
        self._say(line)

    def poll(self) -> None:
        if not self._waiting:
            self._waiting = True
            self._polling = True
            self.send(b"M114\n")

    def command(self, line: str) -> None:
        self._manual.append(clean(line))
        self._pump()

    def pause(self) -> None:
        if self.job is not None:
            self.job.paused = True
        self.status.state = HOLD

    def resume(self) -> None:
        if self.job is not None:
            self.job.paused = False
        self._pump()

    def stop(self) -> None:
        """Quick stop: M410 stops the moves it has; nothing more is sent."""
        if self.job is not None:
            self.job.stopped = True
        self._manual.clear()
        self._waiting = False
        self.send(b"M410\n")
        self.status.state = IDLE

    def jog(self, dx: float, dy: float, dz: float, feed: float) -> None:
        words = " ".join("%s%.4f" % (a, v) for a, v in
                         (("X", dx), ("Y", dy), ("Z", dz)) if abs(v) > 1e-9)
        if words:
            for line in ("G91", "G0 %s F%d" % (words, max(1, int(feed))),
                         "G90"):
                self.command(line)


def protocol_for(name: str, send: Callable[[bytes], None]) -> Protocol:
    return Marlin(send) if name == "marlin" else Grbl(send)


# ---------------------------------------------------------- a fake machine

class SimulatedGrbl:
    """A GRBL controller in software: it buffers, acknowledges, runs the
    moves at their feeds as time passes and reports its position.  For
    trying a program with no machine, and for the tests.

    ``reply`` is called with what the controller sends back; ``write`` is
    what a transport hands it; ``tick(seconds)`` lets time pass.
    """

    def __init__(self, reply: Callable[[bytes], None],
                 rapid: float = 5000.0) -> None:
        self.reply = reply
        self.rapid = rapid
        self.position = [0.0, 0.0, 0.0]
        self.offset = [0.0, 0.0, 0.0]
        self.queue: List[Tuple[List[float], float]] = []   # targets, mm/min
        self.planner = 15
        self.rx: List[str] = []
        self._partial = ""
        self.state = IDLE
        self.held = False
        self.modal_g = 0
        self.relative = False
        self.feed = 1000.0
        self.feed_override = 100
        self.ran: List[str] = []
        reply(b"\r\nGrbl 1.1h ['$' for help]\r\n")

    # bytes in
    def write(self, data: bytes) -> None:
        for byte in data:
            ch = chr(byte)
            if ch == "?":
                self._report()
            elif ch == "!":
                if self.state in (RUN, JOG):
                    self.held = True
                    self.state = HOLD
            elif ch == "~":
                if self.held:
                    self.held = False
                    self.state = RUN if self.queue else IDLE
            elif byte == 0x18:
                self.queue.clear()
                self.rx.clear()
                self._partial = ""
                self.held = False
                self.state = IDLE
                self.reply(b"\r\nGrbl 1.1h ['$' for help]\r\n")
            elif byte in (0x90, 0x91, 0x92, 0x93, 0x94):
                step = {0x90: None, 0x91: 10, 0x92: -10, 0x93: 1,
                        0x94: -1}[byte]
                self.feed_override = 100 if step is None else max(
                    10, min(200, self.feed_override + step))
            elif byte == 0x85:
                if self.state == JOG:
                    self.queue.clear()
                    self.state = IDLE
            elif ch == "\n":
                self.rx.append(self._partial)
                self._partial = ""
                self._accept()
            elif ch != "\r":
                self._partial += ch

    def _accept(self) -> None:
        # a line is taken from the buffer when the planner has room
        while self.rx and len(self.queue) < self.planner:
            line = self.rx.pop(0)
            self._execute(line)
            self.reply(b"ok\r\n")

    def _execute(self, line: str) -> None:
        self.ran.append(line)
        if line.startswith("$J="):
            line = line[3:]
            jog = True
        else:
            jog = False
        if line in ("$H",):
            self.position = [0.0, 0.0, 0.0]
            return
        if line.startswith("$"):
            return
        words = dict((m.group(1), float(m.group(2))) for m in
                     re.finditer(r"([A-Z])(-?[\d.]+)", line))
        gs = [int(float(v)) for v in re.findall(r"G(-?[\d.]+)", line)]
        relative = self.relative
        for g in gs:
            if g == 90:
                relative = self.relative = False
            elif g == 91:
                relative = True
                if not jog:
                    self.relative = True
            elif g in (0, 1):
                self.modal_g = g
        if 10 in gs and words.get("L") == 20:
            for k, axis in enumerate("XYZ"):
                if axis in words:
                    self.offset[k] = self.position[k] - words[axis]
            return
        if "F" in words:
            self.feed = words["F"]
        if not any(a in words for a in "XYZ"):
            return
        start = self.queue[-1][0] if self.queue else self.position
        target = list(start)
        for k, axis in enumerate("XYZ"):
            if axis in words:
                target[k] = (start[k] + words[axis]) if relative else \
                    words[axis] + self.offset[k]
        speed = self.rapid if self.modal_g == 0 and not jog else self.feed
        self.queue.append((target, speed))
        if self.state == IDLE:
            self.state = JOG if jog else RUN

    def tick(self, seconds: float) -> None:
        """Let ``seconds`` of machine time pass."""
        left = seconds
        while left > 1e-9 and self.queue and not self.held:
            target, speed = self.queue[0]
            speed = speed * (self.feed_override / 100.0 if speed !=
                             self.rapid else 1.0)
            d = math.dist(self.position, target)
            reach = speed / 60.0 * left
            if reach >= d:
                self.position = list(target)
                left -= d / (speed / 60.0) if speed > 0 else left
                self.queue.pop(0)
                self._accept()
            else:
                self.position = [p + (t - p) * reach / d
                                 for p, t in zip(self.position, target)]
                left = 0.0
        if not self.queue and not self.held and not self.rx:
            self.state = IDLE

    def _report(self) -> None:
        work = [p - o for p, o in zip(self.position, self.offset)]
        self.reply(("<%s|MPos:%.3f,%.3f,%.3f|FS:%d,0|WCO:%.3f,%.3f,%.3f|"
                    "Ov:%d,100,100>\r\n" % (
                        self.state, *self.position, int(self.feed),
                        *self.offset, self.feed_override)).encode("ascii"))
        del work


# ------------------------------------------------------- handing it over

HANDOFFS = ("folder", "octoprint", "fluidnc", "duet")


@dataclass
class Handoff:
    """A program given to a machine that runs it itself.

    folder      written to a folder: a USB stick, a network share, the
                folder a plasma table's software watches
    octoprint   uploaded to OctoPrint (``host``, ``key`` its API key)
    fluidnc     uploaded to a FluidNC controller's SD card over Wi-Fi
    duet        uploaded to a Duet board running RepRapFirmware
    """

    kind: str = "folder"
    target: str = ""            # the folder, or the machine's address
    key: str = ""               # OctoPrint's API key

    def send(self, name: str, text: str, timeout: float = 30.0) -> str:
        data = text.encode("ascii", "replace")
        name = os.path.basename(name) or "program.nc"
        if self.kind == "folder":
            if not self.target or not os.path.isdir(self.target):
                raise OSError("no such folder: %s" % (self.target or "(none)"))
            path = os.path.join(self.target, name)
            with open(path, "wb") as handle:
                handle.write(data)
            return path
        base = self.target if "://" in self.target else \
            "http://" + self.target
        base = base.rstrip("/")
        if self.kind == "octoprint":
            body, ctype = _multipart("file", name, data)
            request = urllib.request.Request(
                base + "/api/files/local", data=body, method="POST",
                headers={"X-Api-Key": self.key, "Content-Type": ctype})
        elif self.kind == "fluidnc":
            body, ctype = _multipart("myfile[]", name, data)
            request = urllib.request.Request(
                base + "/upload", data=body, method="POST",
                headers={"Content-Type": ctype})
        elif self.kind == "duet":
            request = urllib.request.Request(
                base + "/rr_upload?name=" + urllib.request.quote(
                    "0:/gcodes/" + name), data=data, method="POST")
        else:
            raise ValueError("no way to hand over %r" % self.kind)
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            answer.read()
        return "%s/%s" % (base, name)

    def to_dict(self) -> Dict[str, str]:
        return {"kind": self.kind, "target": self.target}


def _multipart(field_name: str, name: str, data: bytes):
    boundary = "----InventCraft%x" % int(time.time() * 1000)
    head = ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; "
            "filename=\"%s\"\r\nContent-Type: application/octet-stream"
            "\r\n\r\n" % (boundary, field_name, name)).encode("ascii")
    tail = ("\r\n--%s--\r\n" % boundary).encode("ascii")
    return head + data + tail, "multipart/form-data; boundary=" + boundary


# ---------------------------------------------------------- connections

@dataclass
class Connection:
    """How to reach a machine, as kept in the user's settings."""

    name: str = "My machine"
    protocol: str = "grbl"
    link: str = "serial"        # serial, tcp, websocket, simulator, handoff
    port: str = ""              # COM3, /dev/ttyUSB0
    baud: int = 115200
    host: str = ""              # 192.168.1.50 or fluidnc.local
    tcp_port: int = 23
    handoff: str = "folder"     # see Handoff
    target: str = ""

    def to_dict(self) -> Dict[str, object]:
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data: Dict[str, object]) -> "Connection":
        out = cls()
        for key, value in (data or {}).items():
            if hasattr(out, key):
                setattr(out, key, type(getattr(out, key))(value))
        return out

    def label(self) -> str:
        where = {"serial": self.port, "tcp": "%s:%s" % (self.host,
                                                        self.tcp_port),
                 "websocket": self.host, "simulator": "simulated",
                 "handoff": self.handoff}.get(self.link, "")
        return "%s (%s, %s)" % (self.name, self.protocol.upper()
                                if self.link != "handoff" else "file",
                                where)


LINKS = (("serial", "USB cable (serial port)"),
         ("tcp", "Network, raw TCP / telnet (grblHAL, FluidNC, ESP3D)"),
         ("websocket", "Network, WebSocket (FluidNC)"),
         ("simulator", "Simulated GRBL machine, to try it out"),
         ("handoff", "Hand over the file (folder, OctoPrint, FluidNC SD, "
                     "Duet)"))


def connections_path() -> str:
    from . import prefs
    return prefs.config_path("machines.json")


def load_connections(path: Optional[str] = None) -> List[Connection]:
    path = path or connections_path()
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except Exception:
        return []
    return [Connection.from_dict(c) for c in raw if isinstance(c, dict)]


def save_connections(items: Sequence[Connection],
                     path: Optional[str] = None) -> None:
    path = path or connections_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump([c.to_dict() for c in items], handle, indent=1)
