"""An assembly let go for real: it moves while one watches, and a hand can
take hold of it.

The working out runs in a process of its own, so the picture never waits
for it.  It sends where every part is some sixty times a second; what is
shown is the way between the last two of those.  When there is too much to
work out it goes slower, it does not skip.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import tempfile
import time
from collections import deque
from multiprocessing.connection import Client, Listener
from typing import Any, Deque, Dict, List, Optional, Tuple

import numpy as np

from . import motion_solver as ms

STEP = 1 / 125.0                        # s
LONG = 1 / 60.0                         # s, a step when it is behind
EVERY = 1 / 60.0                        # s between two pictures sent
SETTLES = 0.35                          # of its speed is lost in a second
BEHIND = 0.05                           # s it may be late before it slows
G = 9810.0


# ------------------------------------------------------- the other process


class Engine:
    """The parts going, and what is asked of them meanwhile."""

    def __init__(self, folder: str, job: Dict[str, Any]) -> None:
        self.world = ms.World(job)
        self.world.fine = 1e-6
        self.floor, self.world.floor = self.world.floor, None
        self.all_pairs = [tuple(p) for p in job.get("pairs", [])]
        self.folder = folder
        self.paused = False
        self.weight = float(self.world.mass[~self.world.fixed].sum()) * G
        if job.get("floor_on"):
            self.set_floor(True)
        if job.get("touching"):
            self.touch(True)

    def _skins(self) -> None:
        if any(self.world.skins):
            return
        with np.load(os.path.join(self.folder, "skins.npz")) as data:
            for i in range(self.world.n):
                if "p%d" % i in data:
                    self.world.skins[i] = ms.Skin(
                        data["p%d" % i] - self.world.start[i],
                        data["t%d" % i], True)
        self.world.measure()

    def touch(self, on: bool) -> None:
        w = self.world
        w.pairs, w._seen = [], {}
        if on:
            self._skins()
            w.pairs = [p for p in self.all_pairs
                       if w.skins[p[0]] and w.skins[p[1]]]
            # what is in each other already goes on through each other
            ms._overlaps(w)

    def set_floor(self, on: bool) -> None:
        """On the side things fall to, wherever that is: beyond all there
        was at the start, and all there is now."""
        w = self.world
        pull = float(np.linalg.norm(w.g))
        if not on:
            w.floor = None
            return
        self._skins()
        if pull < 1e-9:
            return
        down = w.g / pull
        if self.floor is not None and np.dot(
                self.floor["way"], down) < -0.999:
            w.floor = self.floor
            return
        deep = -math.inf
        for i, skin in enumerate(w.skins):
            if skin is not None:
                deep = max(deep, float(
                    ((skin.points + w.start[i]) @ down).max()), float(
                    ((skin.points @ w.R[i].T + w.x[i]) @ down).max()))
        if math.isfinite(deep):
            # with room for what hangs on a joint to swing over
            deep += 0.75 * w.size
            w.floor = {"at": (deep * down).tolist(), "way": (-down).tolist()}

    def hear(self, said: Tuple) -> bool:
        """What the window says; False to end."""
        what, w = said[0], self.world
        if what == "grab":
            _w, body, on, to = said
            if not w.fixed[body]:
                on = np.array(on, float)
                w.hand = (body, on, np.array(to, float),
                          60.0 * self.weight + 5.0)
        elif what == "to" and w.hand is not None:
            w.hand = w.hand[:2] + (np.array(said[1], float), w.hand[3])
        elif what == "let":
            w.hand = None
        elif what == "gravity":
            w.g = np.array(said[1], float)
            if w.floor is not None:
                self.set_floor(True)
        elif what == "touch":
            self.touch(said[1])
        elif what == "floor":
            self.set_floor(said[1])
        elif what == "pause":
            self.paused = said[1]
        elif what == "stop":
            return False
        return True

    def step(self, behind: bool = False) -> None:
        """``behind``: it does not keep up, so longer steps while nothing
        goes fast, rather than slow motion."""
        w = self.world
        spin = float(np.linalg.norm(w.w, axis=1).max(initial=0.0))
        h = min(LONG if behind else STEP, 0.12 / max(spin, 1e-9))
        if (w.pairs or w.floor is not None) and w.near < 3 * h:
            # not through a thin one between two steps
            h = min(h, max(STEP / 6, 0.55 / max(w.rush, 1e-9)))
        h = w.go(h)
        # air and joints: it comes to rest in the end
        keep = math.exp(-SETTLES * h * (6.0 if w.hand is not None else 1.0))
        w.v, w.w = w.v * keep, w.w * keep

    def state(self, pace: float) -> bytes:
        w = self.world
        return np.concatenate([[w.t, pace], w.x.ravel(), w.v.ravel(),
                               w.R.ravel()]
                              ).astype("f4").tobytes()


def serve(folder: str, job: Dict[str, Any]) -> Dict[str, Any]:
    """Go until told to stop, or until nobody listens."""
    line = Client(job["address"], authkey=bytes.fromhex(job["key"]))
    try:
        engine = Engine(folder, job)
        line.send(("ready",))
        began, sent, pace = time.perf_counter(), 0.0, 1.0
        done = 0.0                      # of the motion, in real time
        mark = began, engine.world.t
        while True:
            while line.poll(0.1 if engine.paused else 0):
                if not engine.hear(line.recv()):
                    return {"what": "live"}
                began = time.perf_counter() - done
            if engine.paused:
                began = time.perf_counter() - done
                mark = time.perf_counter(), engine.world.t
                continue
            late = time.perf_counter() - began - done
            if late <= 0:
                time.sleep(min(-late, 0.004) or 0.0005)
            else:
                if late > BEHIND:
                    # it cannot keep up: slower, and never a jump
                    began += late - BEHIND
                was = engine.world.t
                try:
                    engine.step(late > BEHIND / 2)
                except RuntimeError:
                    engine.world.v[:] = engine.world.w[:] = 0.0
                    engine.world._K = None
                done += engine.world.t - was
            now = time.perf_counter()
            if now - mark[0] > 0.5:
                # how much of a second goes by in a second
                pace = min(1.0, (engine.world.t - mark[1]) / (now - mark[0]))
                mark = now, engine.world.t
            if now - sent >= EVERY:
                sent = now
                line.send_bytes(engine.state(pace))
    except (EOFError, OSError):
        return {"what": "live"}


# ---------------------------------------------------------- this process


class Live:
    """The other process from here: say things to it, and ask where all is."""

    def __init__(self, job, touching: bool, floor: bool) -> None:
        from .study import Solving
        self.job, self.folder = job, job.folder
        key = os.urandom(16)
        self.listener = Listener(authkey=key)
        data = dict(job.data, what="live", address=self.listener.address,
                    key=key.hex(), touching=touching, floor_on=floor)
        with open(os.path.join(self.folder, "job.json"), "w",
                  encoding="utf-8") as fh:
            json.dump(data, fh)
        self.solving = Solving(self.folder, live=True)
        self.line = None
        self.ready = False
        # when, where, how fast, which way turned
        self.states: Deque[Tuple] = deque(maxlen=60)
        self.pace, self.at, self._was = 1.0, 0.0, 0.0
        self.bodies = len(job.data["bodies"])

    def connect(self) -> None:
        """Wait for it to come up; call it off the window's thread."""
        self.line = self.listener.accept()

    def say(self, *what) -> None:
        if self.line is not None:
            try:
                self.line.send(what)
            except (OSError, EOFError):
                self.line = None

    def listen(self) -> bool:
        """Take in what has come; False when it is gone."""
        if self.line is None:
            return False
        n = self.bodies
        try:
            while self.line.poll(0):
                if not self.ready:
                    self.line.recv()
                    self.ready = True
                    continue
                got = np.frombuffer(self.line.recv_bytes(), "f4").astype(
                    float)
                self.pace = got[1]
                x, v = got[2:2 + 6 * n].reshape(2, n, 3)
                self.states.append((got[0], x, v, got[2 + 6 * n:].reshape(
                    n, 3, 3)))
        except (EOFError, OSError):
            self.line = None
            return False
        return True

    def now(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        """Where all is now: a little behind the newest, so there is always
        a place to be on the way to."""
        some = self.states
        if not some:
            return None
        clock = time.perf_counter()
        gone, self._was = min(clock - self._was, 0.1), clock
        newest = some[-1][0]
        if len(some) < 2:
            self.at = newest
            return some[-1][1], some[-1][3]
        # pulled gently to two pictures behind the newest
        want = newest - 2 * EVERY
        self.at += gone * (1.0 + max(-0.9, min(0.9, 8.0 * (want - self.at)))) \
            if abs(want - self.at) < 0.4 else want - self.at
        self.at = min(self.at, newest)
        while len(some) > 2 and some[1][0] <= self.at:
            some.popleft()
        (t0, x0, v0, R0), (t1, x1, v1, R1) = some[0], some[1]
        long = max(t1 - t0, 1e-9)
        f = min(1.0, max(0.0, (self.at - t0) / long))
        # the curve that starts and ends at their speeds, or a part that
        # swings fast is seen off its pin
        x = x0 + f * (x1 - x0) + f * (1 - f) * (
            (1 - f) * (long * v0 - (x1 - x0))
            - f * (long * v1 - (x1 - x0)))
        # straight between two turns this close, made square again
        R = R0 + f * (R1 - R0)
        u, _s, v = np.linalg.svd(R)
        return x, u @ v

    def exact(self) -> Optional[Tuple[np.ndarray, np.ndarray]]:
        """The worked out place nearest to what is shown."""
        if not self.states:
            return None
        one = min(self.states, key=lambda s: abs(s[0] - self.at))
        return one[1], one[3]

    def places(self, x: np.ndarray, R: np.ndarray) -> Dict[int, Any]:
        """Every moving component's place."""
        from ..core.constraints3d import Placement, rotation_vector
        out = {}
        for b, some in enumerate(self.job.members):
            if not b:
                continue
            start = np.array(self.job.data["bodies"][b]["centre"])
            for oid in some:
                was = self.job.places[oid]
                out[oid] = Placement(
                    list(x[b] + R[b] @ (np.array(was.position) - start)),
                    list(rotation_vector(R[b] @ was.matrix())))
        return out

    def close(self) -> None:
        self.say("stop")
        self.line = None
        self.solving.stop()
        try:
            self.listener.close()
        except OSError:
            pass
        shutil.rmtree(self.folder, ignore_errors=True)


def start(document, let_go: List[int], down, touching: bool,
          floor: bool) -> "Live":
    """Get an assembly ready to be let go (see motion.prepare)."""
    from . import motion as mo
    study = mo.MotionStudy(let_go=list(let_go), down=tuple(down),
                           floor=True, touching=True, bounce="some",
                           joints="little", length=1.0)
    folder = tempfile.mkdtemp(prefix="ic_live_")
    try:
        job = mo.prepare(document, study, folder)
        return Live(job, touching, floor)
    except Exception:
        shutil.rmtree(folder, ignore_errors=True)
        raise
