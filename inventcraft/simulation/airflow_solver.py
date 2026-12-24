"""Air through a grid of cubes, in a process of its own.

A lattice Boltzmann solver: every cube holds nineteen streams of air that
move to the next cube and settle a little towards each other each step
(D3Q19, regularised, with Smagorinsky's eddies for what is finer than a
cube).  With the flow goes the age of the air: how long ago what is in a
cube came in from outside, which is what tells a corner that is flushed
from one where the same air sits.

It runs on the graphics card where that can compute (OpenGL 4.3), and in
numpy where it cannot, macOS among them, some hundred times slower.

``run(folder)`` reads job.json and grid_N.npz and leaves flow_N.npz.
"""
from __future__ import annotations

import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List

import numpy as np

FLUID, WALL, FAN, VENT = 0, 1, 2, 3
C = np.array([[0, 0, 0], [1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0],
              [0, 0, 1], [0, 0, -1], [1, 1, 0], [-1, -1, 0], [1, -1, 0],
              [-1, 1, 0], [1, 0, 1], [-1, 0, -1], [1, 0, -1], [-1, 0, 1],
              [0, 1, 1], [0, -1, -1], [0, 1, -1], [0, -1, 1]])
W = np.array([1 / 3] + [1 / 18] * 6 + [1 / 36] * 12)
OPPOSITE = np.array([0] + [i + 1 if i % 2 else i - 1 for i in range(1, 19)])
SIDES = C[1:7]
EDDIES = 0.12                       # Smagorinsky's constant
SLOW_CELLS = 2.5e5                  # more than this wants the card
SCHMIDT = 0.7                       # how air mixes against how it drags

_HEAD = """#version 430
layout(local_size_x=64) in;
layout(std430,binding=0) buffer A{float a[];};
layout(std430,binding=1) buffer B{float b[];};
layout(std430,binding=2) buffer K{uint kind[];};
layout(std430,binding=3) buffer U{vec4 u[];};
layout(std430,binding=4) buffer S{vec4 s[];};
layout(std430,binding=5) buffer V{vec4 vin[];};
uniform ivec3 n; uniform int count; uniform int groups; uniform int keep;
"""
_FLOW = _HEAD + """
uniform float power; uniform float tau; uniform float cs2; uniform vec3 push;
const ivec3 C[19]=ivec3[19](%s);
const float W[19]=float[19](%s);
const int O[19]=int[19](%s);
void main(){
 uint i=gl_GlobalInvocationID.x+gl_GlobalInvocationID.y*uint(groups)*64u;
 if(i>=uint(count)||kind[i]!=0u) return;
 ivec3 p=ivec3(int(i)/(n.y*n.z),(int(i)/n.z)%%n.y,int(i)%%n.z);
 float g[19]; vec3 old=u[i].xyz; float dr=0; vec3 m=vec3(0);
 for(int k=0;k<19;k++){
  ivec3 q=(p-C[k]+n)%%n; int j=(q.x*n.y+q.y)*n.z+q.z; uint t=kind[j];
  if(t==0u) g[k]=a[k*count+j];
  else { float r=a[O[k]*count+int(i)]; vec3 c=vec3(C[k]);
   if(t==3u){ float cu=dot(c,old); float sq=4.5*cu*cu-1.5*dot(old,old);
    // out it leaves against the pressure outside; what comes in pays for
    // its speed in pressure, or it would drive itself
    r=cu>0?W[k]*(3*cu+sq-1.5*dot(old,old)):-r+2*W[k]*sq; }
   else if(t==2u){ float cu=power*dot(c,vin[j].xyz);
    // a fan that draws takes what is there, or it would run dry
    if(cu<0){ float co=dot(c,old);
     r=W[k]*(u[i].w+3*cu+4.5*co*co-1.5*dot(old,old)); }
    else r+=6*W[k]*cu; }
   g[k]=r; }
  dr+=g[k]; m+=g[k]*vec3(C[k]); }
 float rho=1+dr; vec3 v=m/rho+0.5*push; float uu=dot(v,v); float e[19];
 float xx=0,yy=0,zz=0,xy=0,xz=0,yz=0;
 for(int k=0;k<19;k++){ vec3 c=vec3(C[k]); float cu=dot(c,v);
  e[k]=W[k]*(dr+rho*(3*cu+4.5*cu*cu-1.5*uu));
  float d=g[k]-e[k]+1.5*W[k]*dot(c,push);
  xx+=c.x*c.x*d; yy+=c.y*c.y*d; zz+=c.z*c.z*d;
  xy+=c.x*c.y*d; xz+=c.x*c.z*d; yz+=c.y*c.z*d; }
 float P=sqrt(xx*xx+yy*yy+zz*zz+2*(xy*xy+xz*xz+yz*yz));
 float te=0.5*(tau+sqrt(tau*tau+25.4558441*cs2*P));
 float w=1-1/te; float tr=(xx+yy+zz)/3;
 for(int k=0;k<19;k++){ vec3 c=vec3(C[k]);
  float q=c.x*c.x*xx+c.y*c.y*yy+c.z*c.z*zz
   +2*(c.x*c.y*xy+c.x*c.z*xz+c.y*c.z*yz)-tr;
  b[k*count+int(i)]=e[k]+w*4.5*W[k]*q+W[k]*1.5*dot(c,push); }
 u[i]=vec4(v,dr); if(keep==1) s[i]+=vec4(v,dr); }"""
_AGE = _HEAD + """
uniform float mix_;
const ivec3 C[6]=ivec3[6](ivec3(1,0,0),ivec3(-1,0,0),ivec3(0,1,0),
 ivec3(0,-1,0),ivec3(0,0,1),ivec3(0,0,-1));
void main(){
 uint i=gl_GlobalInvocationID.x+gl_GlobalInvocationID.y*uint(groups)*64u;
 if(i>=uint(count)||kind[i]!=0u) return;
 ivec3 p=ivec3(int(i)/(n.y*n.z),(int(i)/n.z)%n.y,int(i)%n.z);
 float d=1; float T=a[i];
 for(int k=0;k<6;k++){
  ivec3 q=(p+C[k]+n)%n; int j=(q.x*n.y+q.y)*n.z+q.z; uint t=kind[j];
  if(t==1u) continue;
  vec3 v=t==2u?vin[j].xyz:t==3u?u[i].xyz:0.5*(u[i].xyz+u[j].xyz);
  float Tn=t==0u?a[j]:0.0; float into=max(-dot(v,vec3(C[k])),0.0);
  d+=(into+(t==0u?mix_:0.0))*(Tn-T); }
 b[i]=T+d; if(keep==1) s[i].x+=b[i]; }"""


class NoCard(Exception):
    """No graphics card here that can compute."""


def still(u) -> np.ndarray:
    """The nineteen streams of air that moves as one, at (n, 3) speeds."""
    cu = C @ u.T
    return W[:, None] * (3 * cu + 4.5 * cu * cu - 1.5 * (u * u).sum(1))


def carried(before, grid, shape):
    """The answer of a rougher grid, on this one."""
    from scipy import ndimage
    old, u, age, kind = before
    # the nearest cube with air in it, where the old grid had a wall
    near = ndimage.distance_transform_edt(kind != FLUID, return_distances=False,
                                          return_indices=True)
    at = []
    for k in range(3):
        x = grid["low"][k] + (np.arange(shape[k]) + 0.5) * grid["h"]
        at.append(np.clip(((x - old["low"][k]) / old["h"]).astype(int), 0,
                          kind.shape[k] - 1))
    where = tuple(near[(slice(None),) + np.ix_(*at)])
    return u[where] / grid["speed"], age[where] * grid["change"]


class CardFlow:
    """The flow on the graphics card."""

    def __init__(self, kind, vin, nu, eddies=EDDIES, push=(0, 0, 0)) -> None:
        from PySide6 import QtGui, QtOpenGL
        if sys.platform.startswith("linux") and not any(
                os.environ.get(name) for name in (
                    "DISPLAY", "WAYLAND_DISPLAY", "QT_QPA_PLATFORM")):
            # Qt ends the whole process where there is no screen
            raise NoCard("no screen to reach the graphics card by")
        self._qt = QtOpenGL
        # Qt has to go on being held for as long as the context is
        self.app = QtGui.QGuiApplication.instance() \
            or QtGui.QGuiApplication([])
        want = QtGui.QSurfaceFormat()
        want.setVersion(4, 3)
        want.setProfile(QtGui.QSurfaceFormat.CoreProfile)
        self.context = QtGui.QOpenGLContext()
        self.context.setFormat(want)
        if not self.context.create() or \
                self.context.format().version() < (4, 3):
            raise NoCard("no OpenGL 4.3")
        self.surface = QtGui.QOffscreenSurface()
        self.surface.setFormat(self.context.format())
        self.surface.create()
        if not self.context.makeCurrent(self.surface):
            raise NoCard("no OpenGL context")
        profile = QtOpenGL.QOpenGLVersionProfile()
        profile.setVersion(4, 3)
        profile.setProfile(QtGui.QSurfaceFormat.CoreProfile)
        gl = self.gl = QtOpenGL.QOpenGLVersionFunctionsFactory.get(
            profile, self.context)
        if gl is None:
            raise NoCard("no OpenGL 4.3")
        gl.initializeOpenGLFunctions()
        self.name = str(gl.glGetString(0x1F01))
        if any(w in self.name.lower() for w in ("llvmpipe", "softpipe",
                                                "gdi generic")):
            raise NoCard("only a drawn-by-processor OpenGL")
        self.shape, self.count = kind.shape, kind.size
        self.time = self.kept = 0
        zero = np.zeros(self.count * 19, "f4")
        zero4 = np.zeros((self.count, 4), "f4")
        at = np.zeros((self.count, 4), "f4")
        if vin is not None:
            at[:, :3] = np.asarray(vin).reshape(-1, 3)
        self.buffers = [self._buffer(x) for x in (
            zero, zero, kind.astype("u4").ravel(), zero4, zero4, at)]
        if gl.glGetError():
            raise NoCard("not enough memory on the card")
        self.age = None
        self.groups = min(self.count // 64 + 1, 60000)
        self.rows = (self.count // 64 + self.groups) // self.groups
        self.aged = self._program(_AGE)
        gl.glUniform1f(self.aged.uniformLocation("mix_"), nu / SCHMIDT)
        self.flow = self._program(_FLOW % (
            ",".join("ivec3(%d,%d,%d)" % tuple(c) for c in C),
            ",".join("%.10f" % w for w in W),
            ",".join(str(o) for o in OPPOSITE)))
        where = self.flow.uniformLocation
        gl.glUniform1f(where("tau"), 3 * nu + 0.5)
        gl.glUniform1f(where("cs2"), eddies ** 2)
        gl.glUniform3f(where("push"), *push)

    def begin(self, u) -> None:
        """Off from a flow already known, instead of from still air."""
        f = still(u.reshape(-1, 3)).astype("f4").ravel()
        self.buffers[0] = self._buffer(f)
        self.buffers[1] = self._buffer(f)

    def _program(self, source: str):
        qt = self._qt
        out = qt.QOpenGLShaderProgram()
        if not out.addShaderFromSourceCode(qt.QOpenGLShader.Compute, source) \
                or not out.link():
            raise NoCard(out.log())
        out.bind()
        where, gl = out.uniformLocation, self.gl
        gl.glUniform3i(where("n"), *map(int, self.shape))
        gl.glUniform1i(where("count"), self.count)
        gl.glUniform1i(where("groups"), self.groups)
        return out

    def _buffer(self, x):
        qt = self._qt
        out = qt.QOpenGLBuffer(qt.QOpenGLBuffer.VertexBuffer)
        out.create()
        out.setUsagePattern(qt.QOpenGLBuffer.DynamicCopy)
        out.bind()
        data = np.ascontiguousarray(x).tobytes()
        out.allocate(data, len(data))
        return out

    def start_age(self, value) -> None:
        full = np.broadcast_to(np.asarray(value, "f4"), self.shape).ravel()
        self.age = [self._buffer(full), self._buffer(full),
                    self._buffer(np.zeros((self.count, 4), "f4"))]

    def _bind(self, slot: int, buffer) -> None:
        self.gl.glBindBufferBase(0x90D2, slot, buffer.bufferId())

    def run(self, steps: int, keep: bool = False, power: float = 1.0
            ) -> None:
        gl = self.gl
        for program in (self.aged, self.flow):
            program.bind()
            gl.glUniform1i(program.uniformLocation("keep"), int(keep))
        gl.glUniform1f(self.flow.uniformLocation("power"), power)
        for slot in (2, 3, 5):
            self._bind(slot, self.buffers[slot])
        for k in range(steps):
            i = self.time % 2
            self.flow.bind()
            self._bind(0, self.buffers[i])
            self._bind(1, self.buffers[1 - i])
            self._bind(4, self.buffers[4])
            gl.glDispatchCompute(self.groups, self.rows, 1)
            gl.glMemoryBarrier(0x2000)
            if self.age:
                self.aged.bind()
                self._bind(0, self.age[i])
                self._bind(1, self.age[1 - i])
                self._bind(4, self.age[2])
                gl.glDispatchCompute(self.groups, self.rows, 1)
                gl.glMemoryBarrier(0x2000)
            self.time += 1
            # little at a time, so the screen stays alive beside it
            if k % 20 == 19:
                gl.glFinish()
        gl.glFinish()
        self.kept += steps if keep else 0

    def _read(self, buffer) -> np.ndarray:
        import shiboken6
        qt = self._qt
        buffer.bind()
        at = buffer.map(qt.QOpenGLBuffer.ReadOnly)
        out = np.frombuffer(shiboken6.VoidPtr(
            int(at), self.count * 16, False), "f4").copy()
        buffer.unmap()
        return out.reshape(*self.shape, 4)

    def speed(self) -> np.ndarray:
        """The mean over the steps kept, or the last."""
        if self.kept:
            return self._read(self.buffers[4])[..., :3] / self.kept
        return self._read(self.buffers[3])[..., :3]

    def ages(self) -> np.ndarray:
        return self._read(self.age[2])[..., 0] / max(self.kept, 1)


class SlowFlow:
    """The same in numpy, over the cubes that hold air."""

    name = "the processor"

    def __init__(self, kind, vin, nu, eddies=EDDIES, push=(0, 0, 0)) -> None:
        self.shape = kind.shape
        flat = kind.ravel()
        self.cells = np.flatnonzero(flat == FLUID)
        number = np.zeros(kind.size, "i8")
        number[self.cells] = np.arange(len(self.cells))
        at = np.array(np.unravel_index(self.cells, kind.shape))
        size = np.array(kind.shape)[:, None]
        vin = np.zeros((kind.size, 3)) if vin is None \
            else np.asarray(vin, float).reshape(-1, 3)
        self.links: List[Any] = []
        n = len(self.cells)
        # where each number comes from: next door, or its own cube when a
        # wall sends it back
        self.take = np.empty((19, n), np.intp)
        for k in range(19):
            j = np.ravel_multi_index((at - C[k][:, None]) % size, kind.shape)
            t = flat[j]
            solid, vents = np.flatnonzero(t != FLUID), \
                np.flatnonzero(t == VENT)
            driven = (vin[j] @ C[k]) * (t == FAN)
            drawn = np.flatnonzero(driven < 0)
            self.take[k] = k * n + number[j]
            self.take[k][solid] = OPPOSITE[k] * n + solid
            self.links.append((
                np.flatnonzero(driven),
                (6 * W[k] * driven[driven != 0]).astype("f4"),
                vents, drawn, driven[drawn].astype("f4")))
        self.sides = []
        for c in SIDES:
            j = np.ravel_multi_index((at + c[:, None]) % size, kind.shape)
            t = flat[j]
            wall = np.where(t == FLUID, 1, 0).astype("f4")
            self.sides.append((number[j], t, (vin[j] @ c).astype("f4"),
                               c.astype("f4"), wall))
        self.f = np.zeros((19, len(self.cells)), "f4")
        self.u = np.zeros((len(self.cells), 3), "f4")
        self.dense = np.zeros(len(self.cells), "f4")
        self.total, self.kept, self.age = np.zeros_like(self.u), 0, None
        self.aged = np.zeros(len(self.cells), "f4")
        self.tau, self.cs2, self.nu = 3 * nu + 0.5, eddies ** 2, nu
        self.push = np.array(push, "f4")

    def begin(self, u) -> None:
        self.u = u.reshape(-1, 3)[self.cells].astype("f4")
        self.f = still(self.u).astype("f4")

    def start_age(self, value) -> None:
        self.age = np.broadcast_to(np.asarray(value, "f4"), self.shape
                                   ).ravel()[self.cells].copy()

    def run(self, steps: int, keep: bool = False, power: float = 1.0
            ) -> None:
        c, w = C.astype("f4"), W.astype("f4")
        pairs = np.stack([c[:, a] * c[:, b] for a, b in (
            (0, 0), (1, 1), (2, 2), (0, 1), (1, 2), (2, 0))], 1)
        twice = pairs * np.array((1, 1, 1, 2, 2, 2), "f4")
        pushed = (1.5 * w * (c @ self.push))[:, None]
        n = len(self.cells)
        # in pieces that stay close to the processor, a few at once
        cut = [slice(k, min(k + 4096, n)) for k in range(0, n, 4096)]
        g, after = np.empty_like(self.f), np.empty_like(self.f)
        self.f = np.ascontiguousarray(self.f)
        whole = self.f.ravel()                      # a view, not a copy

        def fetch(s) -> None:
            np.take(whole, self.take[:, s], out=g[:, s], mode="clip")

        def collide(s) -> None:
            x = g[:, s]
            dr = x.sum(0)
            v = (x.T @ c) / (1 + dr)[:, None] + 0.5 * self.push
            cu = c @ v.T
            e = 4.5 * cu
            e += 3
            e *= cu
            e -= 1.5 * (v * v).sum(1)
            e *= 1 + dr
            e += dr
            e *= w[:, None]
            # the stress: xx yy zz, then xy yz zx, which count twice
            p = pairs.T @ (x - e + pushed)
            size = np.sqrt((p[:3] * p[:3]).sum(0)
                           + 2 * (p[3:] * p[3:]).sum(0))
            te = 0.5 * (self.tau + np.sqrt(
                self.tau ** 2 + 25.4558441 * self.cs2 * size))
            q = twice @ p
            q -= p[:3].sum(0) / 3
            q *= 4.5 * w[:, None]
            q *= 1 - 1 / te
            q += e
            q += pushed
            after[:, s] = q
            self.u[s], self.dense[s] = v, dr

        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            self._steps(steps, keep, power, c, w, g, after, cut, pool,
                        fetch, collide)

    def _steps(self, steps, keep, power, c, w, g, after, cut, pool,
               fetch, collide) -> None:
        for _ in range(steps):
            f, u = self.f, self.u
            list(pool.map(fetch, cut))
            uu = (u * u).sum(1)
            for k, (blown, moved, vents, drawn, pull) in enumerate(
                    self.links):
                if len(blown):
                    g[k][blown] += moved * power
                if len(vents):
                    cu = u[vents] @ c[k]
                    square = 4.5 * cu * cu - 1.5 * uu[vents]
                    g[k][vents] = np.where(
                        cu > 0, w[k] * (3 * cu + square - 1.5 * uu[vents]),
                        2 * w[k] * square - f[OPPOSITE[k]][vents])
                if len(drawn):
                    cu = u[drawn] @ c[k]
                    g[k][drawn] = w[k] * (self.dense[drawn] + 3 * pull * power
                                          + 4.5 * cu * cu - 1.5 * uu[drawn])
            list(pool.map(collide, cut))
            # the same place in memory, so the pieces go on fitting
            f[:] = after
            v = self.u
            if self.age is not None:
                t = self.age
                d = np.ones_like(t)
                t = t.astype("f4")
                for j, what, driven, c6, fluid in self.sides:
                    mine = v @ c6
                    along = np.where(what == FAN, driven, np.where(
                        what == VENT, mine, 0.5 * (mine + v[j] @ c6)))
                    into = np.maximum(-along, 0) + fluid * (
                        self.nu / SCHMIDT)
                    d += np.where(what == WALL, 0, into * (fluid * t[j] - t))
                self.age = (t + d).astype("f4")
            if keep:
                self.total += v
                self.kept += 1
                if self.age is not None:
                    self.aged += self.age

    def _whole(self, x) -> np.ndarray:
        out = np.zeros((int(np.prod(self.shape)),) + x.shape[1:], "f4")
        out[self.cells] = x
        return out.reshape(self.shape + x.shape[1:])

    def speed(self) -> np.ndarray:
        return self._whole(self.total / self.kept if self.kept else self.u)

    def ages(self) -> np.ndarray:
        return self._whole(self.aged / max(self.kept, 1))


def flow(kind, vin, nu, slow: bool = False, **more):
    if not slow:
        try:
            return CardFlow(kind, vin, nu, **more)
        except (NoCard, ImportError, AttributeError) as exc:
            if kind.size > SLOW_CELLS:
                raise NoCard(str(exc)) from None
    return SlowFlow(kind, vin, nu, **more)


def _settle(going, grid, shape, before, say):
    """One grid run to its mean; None when the numbers ran away."""
    change = grid["change"]                 # steps to change the air once
    parts = 40
    whole, aged, meant = 9.0, 2.0, 6.0
    if before is not None:
        whole, aged, meant = 5.0, 0.0, 2.0
        u, age = carried(before, grid, shape)
        going.begin(u)
    else:
        age = change
    each = max(1, int(round(whole * change / parts)))
    for part in range(parts):
        if part == round(parts * aged / whole):
            going.start_age(age)
        # a fan starts gently: a blow of pressure can break the flow up
        going.run(each, keep=part >= round(parts * meant / whole),
                  power=1.0 if before is not None
                  else min(1.0, (part + 1) / 6))
        say(100 * (part + 1) // parts)
    u, age = going.speed(), going.ages() / change
    if not (np.isfinite(u).all() and np.isfinite(age).all()
            and np.abs(u).max() < 1):
        return None, None, 0
    return u, age, each * parts


def _heat(job, grid, kind, vin, body, u):
    """How warm it gets with this flow."""
    from . import air_heat
    parts = job["parts"]
    h = grid["h"]
    count = np.bincount(body[body >= 0], minlength=len(parts) + 1)
    # a fin thinner than a cube is drawn a cube thick: it may carry no more
    # than there is of it
    carries = [p["conductivity"] * min(1.0, p["volume"] / max(
        count[k] * h ** 3, 1e-9)) for k, p in enumerate(parts)]
    fans, vents = kind == FAN, kind == VENT
    moving = u + np.where(fans[..., None], vin * grid["speed"], 0)
    got = air_heat.temperatures(
        kind == FLUID, body, fans, vents, moving, h,
        carries + [air_heat.AIR],
        [p["power"] for p in parts] + [0.0], job["air"])
    if not (got["left"] < 1e-3 and np.isfinite(got["vented"])):
        raise FloatingPointError("the heat did not settle: try another "
                                 "fineness")
    for k, part in enumerate(parts):
        if part["power"] > 0 and not count[k]:
            raise FloatingPointError("%s is too small for the grid: raise "
                                     "the fineness" % part["name"])
    return got["t"].astype("f4"), {
        k: got[k] for k in ("vented", "shed", "leaves")}


def run(folder: str, job: Dict[str, Any], say=lambda text: None
        ) -> Dict[str, Any]:
    """Each grid in turn, the coarse one first: fans on until the air has
    changed twice, four more for its age to settle, three to take the mean
    over.  The next starts from there, and only settles into its own."""
    began, out, before = time.time(), [], None
    for number, grid in enumerate(job["grids"]):
        with np.load(os.path.join(folder, grid["file"])) as held:
            kind, vin = held["kind"], held["vin"]
            body = held["body"] if "body" in held.files else None
        words = "A rough look first" if number + 1 < len(job["grids"]) \
            else "The air"
        for eddies in (EDDIES, 2 * EDDIES):
            going = flow(kind, vin, grid["nu"], slow=bool(job.get("slow")),
                         eddies=eddies)
            u, age, steps = _settle(going, grid, kind.shape, before,
                                    lambda n: say("%s, %d%%" % (words, n)))
            if u is not None:
                break
        else:
            raise FloatingPointError("the flow did not settle: try a finer "
                                     "grid or less air")
        u = (u * grid["speed"]).astype("f4")
        more, warm = {}, None
        if body is not None:
            say("The heat")
            more["t"], warm = _heat(job, grid, kind, vin, body, u)
        np.savez(os.path.join(folder, "flow_%d.npz" % number), u=u,
                 age=age.astype("f4"), **more)
        before = (grid, u, age, kind)
        out.append({"on": going.name, "steps": steps,
                    "calmed": eddies != EDDIES, "heat": warm})
    return {"runs": out, "seconds": round(time.time() - began, 1)}


if __name__ == "__main__":                              # pragma: no cover
    with open(os.path.join(sys.argv[1], "job.json"), encoding="utf-8") as fh:
        print(run(sys.argv[1], json.load(fh), print))
