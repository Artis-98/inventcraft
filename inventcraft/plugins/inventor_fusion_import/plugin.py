"""Inventor & Fusion Import: Inventor parts and assemblies, and Fusion designs,
opened as InventCraft documents.

The files are read by ``autodesk2sc``, Patrick Demichiel's open
source reader, shipped with InventCraft (see tool.py), which decodes a part's
parameters, sketches and features and the solid the file stores.  A
part comes in with its history when InventCraft rebuilds exactly that
solid from it; otherwise it comes in as the stored solid, and the import
report says why.  An assembly brings every part in where the file places
it.  Nothing is ever written back to the Autodesk file.

Not affiliated with or endorsed by Autodesk.  Autodesk, Inventor and
Fusion are trademarks of Autodesk, Inc.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional

from inventcraft.plugin_api import FileFormat

from . import tool
from . import looks
from .inventor import Unsupported, face_frames, translate

# the history is kept when what it builds is the stored solid to this
VOLUME_TOL = 1e-3          # relative
BOX_TOL = 0.05             # mm, or 1e-4 of the part's size if larger


class Opener:
    """One file opened: the parts it needs are converted once each."""

    def __init__(self, data_folder: str, ctx) -> None:
        self.ctx = ctx
        self.program = tool.ensure(data_folder, ctx)
        self.work = tempfile.mkdtemp(prefix="inventcraft-autodesk-")
        self.parts: Dict[str, str] = {}
        self.assemblies: Dict[str, str] = {}
        self.history = 0
        self.solid_only = 0

    def close(self) -> None:
        shutil.rmtree(self.work, ignore_errors=True)

    # ---------------------------------------------------------- parts
    def stored_step(self, path: str) -> str:
        """The solid the part stores, as STEP; "" when it keeps none
        the reader can write."""
        out = os.path.join(self.work, "stored-%d" % len(os.listdir(
            self.work)))
        os.makedirs(out, exist_ok=True)
        done = tool.run(self.program, [path, "--emit", "step", "-o", out])
        steps = [f for f in os.listdir(out) if f.lower().endswith(".step")]
        if done.returncode != 0 or not steps:
            return ""
        return os.path.join(out, steps[0])

    def part(self, path: str) -> str:
        key = os.path.normcase(os.path.abspath(path))
        if key in self.parts:
            return self.parts[key]
        name = os.path.splitext(os.path.basename(path))[0].strip() or "Part"
        self.source = path
        self.ctx.progress("Reading %s" % os.path.basename(path))
        stored = self.stored_step(path)
        try:
            data = tool.run_json(self.program, ["--json", path])
        except tool.ToolError as exc:
            data, reason = None, str(exc)
        out = ""
        colour = ""
        props: Dict[str, str] = {}
        self.sheet_metal = sheet_metal_of(data) if data is not None else None
        self.material = ""
        if data is not None:
            colour, said = looks.appearance(data.get("appearance"))
            self.material, said_m = looks.material(material_of(data))
            for line in (said, said_m):
                if line:
                    self.ctx.note("%s: %s" % (name, line))
            out, reason, props = self._with_history(name, data, stored,
                                                    colour)
        if out:
            self.history += 1
        else:
            if not stored:
                raise ValueError(
                    "%s: the file keeps no finished solid that can be read "
                    "(saved without it, or by an Inventor newer than the "
                    "reader knows), and its history cannot be rebuilt here "
                    "yet: %s" % (name, reason))
            out = self.ctx.part(name, step_file=stored, colour=colour,
                                properties=props, file_name=name,
                                sheet_metal=self.sheet_metal,
                                material=self.material)
            self.solid_only += 1
            self.ctx.note("%s: brought in as its solid, without its "
                          "history (%s)" % (name, reason))
        self.parts[key] = out
        return out

    def _with_history(self, name, data, stored, colour):
        """The part built from its history, if that is the stored solid:
        (path, "", properties), or ("", why not, properties)."""
        shape = None
        if stored:
            from inventcraft.core import fileio
            try:
                shape = fileio.read_shape(stored)
            except Exception:                           # noqa: BLE001
                shape = None
        faces = {}
        if any(c.get("command") == "sketch.create" and isinstance(
                (c.get("params") or {}).get("plane"), dict) and "face" in
                c["params"]["plane"] for c in data.get("commands") or []):
            try:
                doc = tool.run_json(self.program, ["--json", self.source,
                                                   "--emit", "document"])
                faces = face_frames(doc.get("document"))
            except tool.ToolError:
                faces = {}
        try:
            steps, notes, props = translate(data, shape, faces)
        except Unsupported as exc:
            return "", "it has %s" % exc, {}
        try:
            out = self.ctx.part(name, steps=steps, colour=colour,
                                properties=props, file_name=name,
                                hide_planes=True,
                                sheet_metal=self.sheet_metal,
                                material=self.material)
        except ValueError as exc:
            return "", "a feature did not build: %s" % _short(exc), props
        if shape is None:
            self.ctx.note("%s: its history could not be checked, the file "
                          "keeps no solid to check it against" % name)
            for n in notes:
                self.ctx.note("%s, %s" % (name, n))
            return out, "", props
        built = self.ctx.measure(out)
        want = self.ctx.measure(stored)
        why = _differs(built, want)
        if why:
            self.ctx.discard(out)
            return "", "its rebuilt shape %s" % why, props
        for n in notes:
            self.ctx.note("%s, %s" % (name, n))
        return out, "", props

    # ----------------------------------------------------- assemblies
    def assembly(self, path: str) -> str:
        data = tool.run_json(self.program, [path, "--occurrences"])
        root = data.get("root") or os.path.dirname(path)
        if root.startswith("\\\\?\\"):
            root = root[4:]
        by_file = {os.path.normcase(a["file"]): a
                   for a in data.get("assemblies") or []}
        top = os.path.basename(path)
        total = sum(len(a.get("occurrences") or [])
                    for a in by_file.values())
        self._done = 0
        self._total = total
        return self._assembly(top, by_file, root, os.path.dirname(path),
                              path)

    def _assembly(self, file: str, by_file, root: str, here: str,
                  disk: str) -> str:
        key = os.path.normcase(file)
        if key in self.assemblies:
            return self.assemblies[key]
        entry = by_file.get(key)
        if entry is None:
            raise ValueError("%s is not in the reader's answer" % file)
        components: List[Dict[str, Any]] = []
        number: Dict[int, int] = {}
        for occ in entry.get("occurrences") or []:
            self._done += 1
            self.ctx.progress("Placing %s" % occ.get("name", ""),
                              self._done, self._total)
            if (occ.get("flags") or {}).get("suppressed"):
                continue
            if occ.get("result") != "found":
                self.ctx.note("%s: %s" % (occ.get("name"),
                                          occ.get("reason")
                                          or "its file was not found"))
                continue
            transform = occ.get("transform") or {}
            if transform.get("mirrored"):
                self.ctx.note("%s: placed mirrored, which InventCraft "
                              "does not do; left out" % occ.get("name"))
                continue
            where = os.path.join(root, occ["path"])
            if not os.path.isfile(where):
                where = os.path.join(here, occ["path"])
            try:
                if occ.get("kind") == "part":
                    made = self.part(where)
                else:
                    made = self._assembly(occ["document"], by_file, root,
                                          here, where)
            except (ValueError, tool.ToolError) as exc:
                self.ctx.note("%s: left out, %s" % (occ.get("name"),
                                                    _short(exc)))
                continue
            number[occ.get("id")] = len(components)
            flags = occ.get("flags") or {}
            components.append({
                "file": made,
                # InventCraft numbers what it places itself: "Bracket:1"
                # would become "Bracket:1:1"
                "name": re.sub(r":\d+$", "", str(occ.get("name") or "")),
                "rotation": transform.get("rotation"),
                "position": transform.get("translation_mm") or [0, 0, 0],
                # an element of a pattern is held by it, and the pattern
                # does not come along
                "grounded": bool(flags.get("grounded_presumed", True)
                                 or flags.get("pattern_element"))})
        if not components:
            raise ValueError("%s: none of its parts could be brought in"
                             % file)
        name = os.path.splitext(file)[0]
        wanted = self._constraints(name, disk, file, by_file, number)
        if not wanted:
            for c in components:
                c["grounded"] = True
        out = self.ctx.assembly(name, components, file_name=name,
                                constraints=wanted)
        self.assemblies[key] = out
        return out


    def _constraints(self, name: str, disk: str, file: str, by_file,
                     number: Dict[int, int]) -> List[Dict[str, Any]]:
        """The assembly's own constraints, as ImportContext.assembly takes
        them."""
        try:
            data = tool.run_json(self.program, [disk, "--constraints"])
        except tool.ToolError as exc:
            self.ctx.note("%s: its constraints could not be read, %s"
                          % (name, _short(exc)))
            return []
        return [constraint_of(c, file, by_file, number)
                for c in data.get("constraints") or []
                if c.get("kind") not in NO_CONSTRAINT]


# links and add-ins' own marks: they place nothing
NO_CONSTRAINT = ("projected reference", "add-in association")


def constraint_of(c: Dict[str, Any], file: str, by_file,
                  number: Dict[int, int]) -> Dict[str, Any]:
    """One constraint of the reader's (``--constraints``), its two ends in
    the coordinates of the components of ``file`` they are on."""
    out = {"kind": c.get("kind"), "name": c.get("name") or "",
           "value": (c.get("value") or {}).get("value") or 0.0,
           "suppressed": bool(c.get("suppressed"))}
    sides = c.get("sides") or []
    if len(sides) != 2:
        out["why"] = "InventCraft has no %s like it" % c.get("kind")
        sides = (sides + [{}, {}])[:2]
    for end, side in zip("ab", sides):
        path = side.get("path") or []
        out[end] = {"component": number.get(path[0]) if path else -1}
        try:
            out[end].update(_lies(side.get("geometry") or {},
                                  _inside(path, file, by_file)))
        except ValueError as exc:
            out.setdefault("why", str(exc))
    return out


def _inside(path, file: str, by_file):
    """(rotation, move) from the document a side is in to the component of
    ``file`` it is part of."""
    turn = [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
    move = [0.0, 0.0, 0.0]
    for depth, oid in enumerate(path):
        entry = by_file.get(os.path.normcase(file)) or {}
        occ = next((o for o in entry.get("occurrences") or []
                    if o.get("id") == oid), None)
        if occ is None:
            raise ValueError("a component it holds was not found")
        if depth:
            t = occ.get("transform") or {}
            r = t.get("rotation") or [[1.0, 0, 0], [0, 1.0, 0], [0, 0, 1.0]]
            p = t.get("translation_mm") or [0.0, 0.0, 0.0]
            move = [sum(turn[i][k] * p[k] for k in range(3)) + move[i]
                    for i in range(3)]
            turn = [[sum(turn[i][k] * r[k][j] for k in range(3))
                     for j in range(3)] for i in range(3)]
        file = str(occ.get("document") or "")
    return turn, move


def _lies(geometry: Dict[str, Any], frame) -> Dict[str, Any]:
    turn, move = frame

    def way(d):
        return [sum(turn[i][k] * float(d[k]) for k in range(3))
                for i in range(3)]

    def spot(p):
        return [v + m for v, m in zip(way(p), move)]
    kind = geometry.get("kind")
    try:
        if kind == "plane":
            return {"plane": {"origin": spot(geometry["origin_mm"]),
                              "normal": way(geometry["normal"])}}
        if kind in ("line", "cylinder"):
            return {"line": {"origin": spot(geometry["point_mm"]),
                             "direction": way(geometry["direction"])}}
        if kind == "circle":
            return {"circle": {"centre": spot(geometry["centre_mm"]),
                               "normal": way(geometry["normal"]),
                               "radius": float(geometry["radius_mm"])}}
        if kind == "direction":
            return {"direction": way(geometry["direction"])}
    except KeyError:
        pass
    raise ValueError("what it holds on to (%s) is not carried over"
                     % (kind or "not read"))


def material_of(data: Dict[str, Any]) -> str:
    """The part's material as Inventor names it, "" for none."""
    for cmd in data.get("commands") or []:
        if cmd.get("command") == "component.metadata.set":
            return str((cmd.get("params") or {}).get("material") or "")
    return ""


def sheet_metal_of(data: Dict[str, Any]) -> Dict[str, Any]:
    """How a part is sheet metal: Inventor's sheet metal part with its
    Thickness, KFactor and BendRadius, as numbers; otherwise ``auto``, so
    a plate bent in a modelled part is found by its shape."""
    from inventcraft.core.params import ParameterTable
    params, subtype = {}, ""
    for cmd in data.get("commands") or []:
        prm = cmd.get("params") or {}
        if cmd.get("command") == "parameters.add":
            params[str(prm.get("name"))] = str(prm.get("expression", ""))
        elif cmd.get("command") == "component.metadata.set":
            subtype = str((prm.get("properties") or {}).get(
                "File Subtype", ""))
    if subtype != "Sheet Metal" or "Thickness" not in params:
        return {"auto": True}
    table = ParameterTable()
    for key, expr in params.items():
        try:
            table.add(key, expr.replace(" ul", ""))
        except Exception:                               # noqa: BLE001
            pass
    scope = table.scope()
    out = {"thickness": scope.get("Thickness")}
    if "KFactor" in scope:
        out["k_factor"] = scope["KFactor"]
    if "BendRadius" in scope:
        out["bend_radius"] = scope["BendRadius"]
    return out


def _differs(built: Dict[str, Any], want: Dict[str, Any]) -> str:
    """How a rebuilt part is not the stored solid, "" when it is."""
    v0, v1 = built.get("volume") or 0.0, want.get("volume") or 0.0
    if abs(v0 - v1) > VOLUME_TOL * max(abs(v1), 1e-9):
        return "is %.4g mm3, the file's %.4g mm3" % (v0, v1)
    b0, b1 = built.get("bbox"), want.get("bbox")
    if b0 and b1:
        size = max(abs(b1[1][i] - b1[0][i]) for i in range(3))
        tol = max(BOX_TOL, 1e-4 * size)
        off = max(abs(b0[j][i] - b1[j][i]) for j in range(2)
                  for i in range(3))
        if off > tol:
            return "sits %.3g mm from where the file has it" % off
    return ""


def _short(exc) -> str:
    text = str(exc).strip().splitlines()[0] if str(exc).strip() else \
        type(exc).__name__
    return text if len(text) < 200 else text[:197] + "..."


def _summary(ctx, opener: Opener) -> None:
    if opener.history or opener.solid_only:
        ctx.note("%d part(s) with their history, %d as solids only"
                 % (opener.history, opener.solid_only))


def setup(api):
    data_folder = api.data_folder

    def open_inventor(path: str, ctx) -> str:
        opener = Opener(data_folder, ctx)
        try:
            if path.lower().endswith(".iam"):
                out = opener.assembly(path)
            else:
                out = opener.part(path)
            if opener.solid_only and path.lower().endswith(".iam"):
                _summary(ctx, opener)
            return out
        finally:
            opener.close()

    def open_fusion(path: str, ctx) -> str:
        opener = Opener(data_folder, ctx)
        try:
            ctx.progress("Reading %s" % os.path.basename(path))
            out = os.path.join(opener.work, "fusion")
            os.makedirs(out, exist_ok=True)
            done = tool.run(opener.program, [path, "--emit", "step",
                                             "-o", out])
            files = sorted(f for f in os.listdir(out)
                           if f.lower().endswith(".step"))
            if not files:
                err = done.stderr.decode("utf-8", "replace").strip()
                raise ValueError(tool._last_line(err)
                                 or "the design holds no solid that can be "
                                 "read")
            name = os.path.splitext(os.path.basename(path))[0]
            parts = []
            for f in files:
                stem = os.path.splitext(f)[0]
                parts.append(ctx.part(stem, step_file=os.path.join(out, f),
                                      file_name=stem))
            ctx.note("Fusion designs come in as their solids; the timeline "
                     "is not carried over yet")
            if len(parts) == 1:
                return parts[0]
            return ctx.assembly(name, [{"file": p} for p in parts],
                                file_name=name)
        finally:
            opener.close()

    api.add_format(FileFormat(
        id="inventor", title="Inventor",
        extensions=[".ipt", ".iam"], open=open_inventor,
        description="Inventor parts with their parameters, sketches and "
                    "features, and assemblies with every part in place"))
    api.add_format(FileFormat(
        id="fusion", title="Fusion",
        extensions=[".f3d", ".f3z"], open=open_fusion,
        description="Fusion designs as their exact solids"))
