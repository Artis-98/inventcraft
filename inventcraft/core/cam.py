"""The CAM sheet: flat parts laid out on stock, offset, and sent to DXF.

A CAM document is a sheet of material, a tool, and a list of parts laid on
it.  The parts are *referenced*, never copied - each one keeps a relative
path to its .icpart, and every rebuild re-reads that file, re-finds the cut
face and regenerates the profile.  Edit the part, reopen the sheet, and the
toolpath has changed with it.  That link is the whole point of the module
and it deliberately owes nothing to the assembly editor.

Two things are remembered rather than recomputed, because recomputing them
would throw away decisions the user made:

    the cut face      a persistent named reference, the same mechanism a
                      fillet uses.  Re-detection only happens when it fails
                      to rebind, and then it says so.
    the layout        positions and rotations belong to the placement, not
                      to the geometry, so regenerating never moves a part
                      the user put somewhere on purpose.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from OCP.TopoDS import TopoDS, TopoDS_Face, TopoDS_Shape

from . import (fileformat, kernel, nesting, sheet as sheetlib, toolpath,
               undostep, unsaved)
from .fileformat import CAM, PART, BrokenLink, ComponentRef, FileFormatError
from .naming import ShapeRef
from .params import ExpressionError, ParameterTable, evaluate
from .rules import RuleSet
from .parts import PartLibrary
from .sheet import OUTER_KEY, Detection, Profile
from .toolpath import INSIDE, OUTSIDE, Job, Sheet, Tool, ToolpathReport

# a gap of this many tool diameters between parts, so the cutter never runs
# through one part on its way round another
GAP_DIAMETERS = 1.5
# and this many millimetres where the tool has no width, a drag knife's
KNIFE_GAP = 2.0

# how a nest may turn a part: a step in degrees, nought for not at all
NEST_TURNS = {"none": 0.0, "180": 180.0, "90": 90.0, "45": 45.0, "15": 15.0}
TRUE_SHAPE, STRAIGHT_CUTS = "shape", "straight"
# a part left out of the nest is on no sheet
NO_SHEET = -1


def _number(expression: str, scope: Dict[str, float], default: float) -> float:
    try:
        return evaluate(str(expression), scope)
    except ExpressionError:
        return default


@dataclass
class CutFace:
    """Which face of a part is the one lying on the sheet."""

    ref: Optional[ShapeRef] = None
    thickness: float = 0.0
    flip: bool = False
    manual: bool = False        # the user picked it; detection stays away
    # filled in by a rebuild
    warning: str = ""
    error: str = ""
    face: Optional[TopoDS_Face] = None

    @property
    def known(self) -> bool:
        return self.ref is not None

    def describe(self) -> str:
        if self.error:
            return self.error
        if not self.known:
            return "not found yet"
        return "%.2f mm thick%s%s" % (
            self.thickness, ", flipped" if self.flip else "",
            ", picked by hand" if self.manual else "")

    def to_dict(self) -> Dict[str, Any]:
        return {"ref": self.ref.to_dict() if self.ref else None,
                "thickness": self.thickness, "flip": self.flip,
                "manual": self.manual}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "CutFace":
        raw = data.get("ref")
        return cls(ref=ShapeRef.from_dict(raw) if raw else None,
                   thickness=float(data.get("thickness", 0.0)),
                   flip=bool(data.get("flip", False)),
                   manual=bool(data.get("manual", False)))


@dataclass
class PlacedPart:
    """One part lying on the sheet."""

    id: int = 0
    ref: ComponentRef = field(default_factory=ComponentRef)
    name: str = ""
    position: List[float] = field(default_factory=lambda: [0.0, 0.0])
    rotation: float = 0.0                       # degrees
    mirror: bool = False
    manual: bool = False                        # moved by hand
    laid_out: bool = False                      # has ever been given a spot
    suppressed: bool = False
    sheet: int = 0                              # NO_SHEET: did not fit
    turns: str = ""                             # NEST_TURNS; "": the nest's
    cut_face: CutFace = field(default_factory=CutFace)
    sides: Dict[str, str] = field(default_factory=dict)
    # filled in by a rebuild
    shape: Optional[TopoDS_Shape] = None
    profile: Optional[Profile] = None
    error: str = ""

    @property
    def label(self) -> str:
        return self.name or self.ref.label or self.ref.name or "Part"

    @property
    def icon(self) -> str:
        return "box"

    def side_for(self, key: str, default: str) -> str:
        return self.sides.get(key, default)

    def set_side(self, key: str, side: str) -> None:
        self.sides[key] = side

    def summary(self) -> str:
        if self.error:
            return self.error
        bits = ["at %.1f, %.1f" % (self.position[0], self.position[1])]
        if abs(self.rotation) > 1e-9:
            bits.append("%.4g deg" % self.rotation)
        if self.mirror:
            bits.append("mirrored")
        if self.manual:
            bits.append("placed by hand")
        if self.profile is not None:
            bits.append("%.1f x %.1f mm" % (self.profile.width,
                                            self.profile.height))
        return "%s  -  %s" % (self.ref.name or self.ref.path, ", ".join(bits))

    def to_dict(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "ref": self.ref.to_dict(),
                "position": [float(c) for c in self.position],
                "rotation": float(self.rotation), "mirror": self.mirror,
                "manual": self.manual, "laid_out": self.laid_out,
                "suppressed": self.suppressed,
                **({"sheet": self.sheet} if self.sheet else {}),
                **({"turns": self.turns} if self.turns else {}),
                "cut_face": self.cut_face.to_dict(), "sides": dict(self.sides)}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "PlacedPart":
        return cls(id=int(data.get("id", 0)),
                   ref=ComponentRef.from_dict(data.get("ref", {})),
                   name=str(data.get("name", "")),
                   position=[float(c) for c in
                             data.get("position", (0.0, 0.0))][:2],
                   rotation=float(data.get("rotation", 0.0)),
                   mirror=bool(data.get("mirror", False)),
                   manual=bool(data.get("manual", False)),
                   laid_out=bool(data.get("laid_out", True)),
                   suppressed=bool(data.get("suppressed", False)),
                   sheet=int(data.get("sheet", 0)),
                   turns=str(data.get("turns", "")),
                   cut_face=CutFace.from_dict(data.get("cut_face", {})),
                   sides={str(k): str(v)
                          for k, v in (data.get("sides") or {}).items()})


@dataclass
class UsedSheet:
    """One sheet of the job.  A size of its own, or the document's."""

    size: Optional[Tuple[float, float]] = None
    # straight cuts, and the biggest piece left whole, as the nest left them
    cuts: List[Tuple[float, float, float, float]] = field(
        default_factory=list)
    offcut: Optional[Tuple[float, float, float, float]] = None
    # Only a new nest may establish the geometry behind these saw lines.
    saw_signature: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        if self.size:
            out["size"] = list(self.size)
        if self.cuts:
            out["cuts"] = [list(c) for c in self.cuts]
            out["saw_signature"] = self.saw_signature
        if self.offcut:
            out["offcut"] = list(self.offcut)
        return out

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "UsedSheet":
        def of(row):
            return tuple(float(v) for v in row) if row else None
        signature = data.get("saw_signature")
        if data.get("cuts") and not signature:
            # Older files cannot prove which linked geometry was nested.
            return cls(size=of(data.get("size")))
        return cls(size=of(data.get("size")), offcut=of(data.get("offcut")),
                   cuts=[of(c) for c in data.get("cuts", [])],
                   saw_signature=signature or "")


@dataclass
class NestSettings:
    """What a nest is asked for."""

    mode: str = TRUE_SHAPE
    turns: str = "90"
    gap: str = ""                       # between parts; "" works it out
    keep_manual: bool = False           # leave what was placed by hand
    seconds: float = 15.0
    # how many of the document's own sheet there are, "" for any number
    count: str = ""
    # more sizes: width, height, how many
    sizes: List[List[str]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {"mode": self.mode, "turns": self.turns, "gap": self.gap,
                "keep_manual": self.keep_manual, "seconds": self.seconds,
                "count": self.count, "sizes": [list(r) for r in self.sizes]}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NestSettings":
        turns = str(data.get("turns", "90"))
        return cls(mode=(STRAIGHT_CUTS if data.get("mode") == STRAIGHT_CUTS
                         else TRUE_SHAPE),
                   turns=turns if turns in NEST_TURNS else "90",
                   gap=str(data.get("gap", "")),
                   keep_manual=bool(data.get("keep_manual", False)),
                   seconds=float(data.get("seconds", 15.0)),
                   count=str(data.get("count", "")),
                   sizes=[([str(v) for v in row] + ["", "", ""])[:3]
                          for row in data.get("sizes", [])])


@dataclass
class NestJob:
    """A nest ready to be worked out, away from the document it is for."""

    search: Any = None
    origin: float = 0.0
    sizes: List[Optional[Tuple[float, float]]] = field(default_factory=list)
    stocks: List[nesting.Stock] = field(default_factory=list)
    gap: float = 0.0
    straight: bool = False


@dataclass
class CamReport:
    ok: bool = True
    placed: int = 0
    missing: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    duration: float = 0.0
    toolpath: ToolpathReport = field(default_factory=ToolpathReport)

    @property
    def message(self) -> str:
        if self.missing:
            return "%d part(s) missing - %s" % (len(self.missing),
                                                self.missing[0])
        if self.errors:
            return "%d problem(s) - %s" % (len(self.errors), self.errors[0])
        if self.warnings:
            return self.warnings[0]
        if not self.placed:
            return "Empty sheet - add a part to lay out"
        return "%d part(s), %s" % (self.placed, self.toolpath.message)


class CamDocument:
    """A sheet of stock with parts laid out on it, ready to cut."""

    doc_type = CAM

    def __init__(self) -> None:
        self.parts: List[PlacedPart] = []
        self.params = ParameterTable()
        self.rules = RuleSet()

        # everything the operator sets, as expressions so the parameter
        # table drives a sheet the same way it drives a part
        self.sheet_width = "1500"
        self.sheet_height = "3000"
        self.sheet_thickness = "3"
        self.margin = "15"
        self.tool_diameter = "6"
        self.tool_name = ""
        self.tool_plunge = True
        self.lead_length = "0"
        # how it is cut (gcode.PROCESSES): its kerf sets the tool diameter
        self.process = ""

        self.units = "mm"
        self.path = ""
        self.created = fileformat.now()
        self.modified = False
        self.thumbnail: Optional[bytes] = None
        self.migrated_from: Optional[int] = None
        self.material = "Generic"
        self.density = 1.0

        self.library = PartLibrary()
        self.shape: Optional[TopoDS_Shape] = None
        self.last_report = CamReport()

        # the sheets it takes, and which of them is being looked at
        self.sheets: List[UsedSheet] = [UsedSheet()]
        self.current = 0
        self.nest = NestSettings()

        self._next_id = 1
        self._undo: List[str] = []
        self._redo: List[str] = []

    # ------------------------------------------------------------ identity

    @property
    def title(self) -> str:
        if self.path:
            return os.path.splitext(os.path.basename(self.path))[0]
        return "Sheet%d" % getattr(self, "untitled", 1)

    @property
    def base_dir(self) -> str:
        return os.path.dirname(os.path.abspath(self.path)) if self.path else ""

    def new_id(self) -> int:
        i = self._next_id
        self._next_id += 1
        return i

    def unique_name(self, base: str) -> str:
        taken = {p.name for p in self.parts}
        i = 1
        while "%s:%d" % (base, i) in taken:
            i += 1
        return "%s:%d" % (base, i)

    # ------------------------------------------------- settings, evaluated

    def scope(self) -> Dict[str, float]:
        return self.params.scope()

    def stock(self) -> Sheet:
        """The sheet being looked at."""
        scope = self.scope()
        size = self.sheets[self.current].size or self.own_size()
        return Sheet(width=size[0], height=size[1],
                     thickness=_number(self.sheet_thickness, scope, 3.0),
                     margin=_number(self.margin, scope, 15.0))

    def own_size(self) -> Tuple[float, float]:
        """The size set in Sheet and Tool, whatever sheet is looked at."""
        scope = self.scope()
        return (_number(self.sheet_width, scope, 1500.0),
                _number(self.sheet_height, scope, 3000.0))

    def tool(self) -> Tool:
        return Tool(diameter=_number(self.tool_diameter, self.scope(), 6.0),
                    plunge=self.tool_plunge, name=self.tool_name)

    def cutting_process(self):
        """The process the sheet is cut with: the one picked, else the
        plasma for its thickness, its kerf the tool's diameter either
        way, since that is what the toolpath was offset by."""
        from dataclasses import replace
        from . import gcode
        found = gcode.find(self.process) or gcode.for_thickness(
            self.stock().thickness) or gcode.BUILT_IN[0]
        return replace(found, kerf=self.tool().diameter)

    def apply_process(self, name: str) -> bool:
        """Cut with a process: its kerf becomes the tool diameter, none
        for a knife, which takes nothing out."""
        from . import gcode
        found = gcode.find(name)
        if found is None:
            self.process = ""
            return False
        self.process = found.name
        self.tool_diameter = "%g" % max(found.kerf, 0.0)
        self.modified = True
        return True

    def export_gcode(self, path: str, force: bool = False) -> str:
        """The toolpath as G-code for the process, refusing an incomplete
        nest the way the DXF does."""
        return self._write_gcode(self.sheet_toolpath(), path, force)

    def _write_gcode(self, report: ToolpathReport, path: str, force: bool) -> str:
        from . import gcode
        if report.lead_error:
            raise FileFormatError(report.lead_error)
        if not report.cuts:
            raise FileFormatError("there is no toolpath to write - lay out "
                                  "at least one part that generates a cut")
        if not force and report.errors:
            raise FileFormatError(
                "%d cut(s) could not be generated, so this nest is "
                "incomplete:\n\n  %s"
                % (len(report.errors), "\n  ".join(report.errors[:6])))
        return gcode.write(report, self.cutting_process(), path,
                           self.stock().thickness, self.title)

    def leads(self) -> float:
        return max(0.0, _number(self.lead_length, self.scope(), 0.0))

    # ------------------------------------------------------------ contents

    @property
    def components(self) -> List[ComponentRef]:
        return [p.ref for p in self.parts]

    def part(self, part_id: int) -> Optional[PlacedPart]:
        return next((p for p in self.parts if p.id == part_id), None)

    def add_part(self, target_path: str, label: str = "",
                 base_dir: Optional[str] = None) -> PlacedPart:
        """Reference a .icpart file and lay it on the sheet."""
        base = base_dir if base_dir is not None else self.base_dir
        stem = os.path.splitext(os.path.basename(target_path))[0]
        ref = ComponentRef(
            path=(fileformat.relative_path(target_path, base) if base
                  else os.path.abspath(target_path).replace(os.sep, "/")),
            name=os.path.basename(target_path),
            label=label or stem)
        placed = PlacedPart(id=self.new_id(), ref=ref,
                            name=self.unique_name(label or stem),
                            sheet=self.current)
        self.parts.append(placed)
        self.modified = True
        return placed

    def remove_part(self, part_id: int) -> None:
        for placed in self.parts:
            if placed.id == part_id:
                self._disturbed(placed.sheet)
        self.parts = [p for p in self.parts if p.id != part_id]
        self.modified = True

    def active(self) -> List[PlacedPart]:
        return [p for p in self.parts if not p.suppressed]

    # -------------------------------------------------------------- sheets

    def on_sheet(self, index: Optional[int] = None) -> List[PlacedPart]:
        """What lies on a sheet: the one looked at, unless told which."""
        index = self.current if index is None else index
        return [p for p in self.active() if p.sheet == index]

    def left_out(self) -> List[PlacedPart]:
        """What the last nest found no room for."""
        return [p for p in self.active() if p.sheet == NO_SHEET]

    def show_sheet(self, index: int) -> bool:
        """Look at another sheet."""
        index = max(0, min(int(index), len(self.sheets) - 1))
        if index == self.current:
            return False
        self.current = index
        return True

    def send_to_sheet(self, part_id: int, index: int) -> bool:
        """Put a part on another sheet, or on a new one after the last."""
        placed = self.part(part_id)
        if placed is None or not 0 <= index <= len(self.sheets):
            return False
        self._disturbed(placed.sheet)
        if index == len(self.sheets):
            self.sheets.append(UsedSheet())
        self._disturbed(index)
        placed.sheet = index
        placed.manual = True
        if not placed.laid_out:
            stock = self.sheets[index].size or self.own_size()
            placed.position = [stock[0] / 2.0, stock[1] / 2.0]
            placed.laid_out = True
        self.modified = True
        return True

    def _disturbed(self, index: int) -> None:
        """A sheet no longer lies as the nest left it."""
        if 0 <= index < len(self.sheets):
            self.sheets[index].cuts = []
            self.sheets[index].offcut = None
            self.sheets[index].saw_signature = ""

    def _saw_signature(self, index: int, items=None) -> str:
        """Fingerprint the actual nest inputs, independent of file names.

        At layout time use the search's original rings. On rebuild compare
        them with the newly flattened profiles, even on first open.
        """
        sheet = self.sheets[index]
        parts = []
        for p in self.on_sheet(index):
            if items is None:
                if p.profile is None or p.profile.outer is None:
                    return ""
                item = self.nest_item(p, self.nest.turns)
            else:
                item = items.get(p.id)
                if item is None:
                    return ""
            parts.append((p.id, p.position, float(p.rotation), p.mirror,
                          p.cut_face.flip, item.rings, item.slack))
        if not parts:
            return ""
        layout = (sheet.size or self.own_size(),
                  _number(self.margin, self.scope(), 15.0), self.tool().diameter,
                  parts, sheet.cuts, sheet.offcut)
        encoded = json.dumps(layout, separators=(",", ":")).encode("ascii")
        return hashlib.sha256(encoded).hexdigest()

    def _check_saw_layout(self, index: int) -> None:
        sheet = self.sheets[index]
        if sheet.cuts and (not sheet.saw_signature or
                           sheet.saw_signature != self._saw_signature(index)):
            self._disturbed(index)

    def part_path(self, placed: PlacedPart,
                  base_dir: Optional[str] = None) -> Optional[str]:
        base = base_dir if base_dir is not None else self.base_dir
        if not base:
            candidate = placed.ref.path
            return candidate if candidate and os.path.exists(candidate) else None
        return placed.ref.resolve(base)

    def broken_links(self, base_dir: Optional[str] = None) -> List[BrokenLink]:
        base = base_dir if base_dir is not None else self.base_dir
        if not base:
            return []
        # a CAM sheet cuts parts; an assembly is not a flat thing
        return fileformat.check_links(self.components, base, allowed=(PART,))

    # --------------------------------------------------------------- rebuild

    def rebuild(self, base_dir: Optional[str] = None) -> CamReport:
        """Re-read every part, re-find its cut face, and regenerate the path."""
        started = time.perf_counter()
        report = CamReport()
        base = base_dir if base_dir is not None else self.base_dir

        for placed in self.parts:
            placed.error = ""
            placed.shape = None
            placed.profile = None
            placed.cut_face.warning = ""
            placed.cut_face.error = ""
            placed.cut_face.face = None
            if placed.suppressed:
                continue

            path = self.part_path(placed, base)
            if path is None:
                placed.error = ("file not found: %s"
                                % (placed.ref.path or "(no path)"))
                report.missing.append(placed.label)
                continue
            try:
                placed.shape = self.library.shape(path)
            except FileFormatError as exc:
                placed.error = str(exc)
                report.errors.append("%s: %s" % (placed.label, exc))
                continue
            except Exception as exc:
                placed.error = "could not build %s: %s" % (
                    os.path.basename(path), exc)
                report.errors.append(placed.error)
                continue
            if placed.shape is None:
                placed.error = "%s has no body to cut" % placed.label
                report.errors.append(placed.error)
                continue

            self._resolve_cut_face(placed, report)

        for index in range(len(self.sheets)):
            self._check_saw_layout(index)
        report.toolpath = self.sheet_toolpath()
        report.warnings.extend(report.toolpath.warnings)
        from . import gcode
        picked, sheet = gcode.find(self.process), self.stock().thickness
        if picked is not None and 0 < picked.max_thickness < sheet - 1e-9:
            report.warnings.append(
                "%s is meant for up to %g mm but the sheet is %g mm - pick "
                "another process" % (picked.name, picked.max_thickness,
                                     sheet))
        report.errors.extend(e for e in report.toolpath.errors
                             if e not in report.errors)
        missed = self.left_out()
        if missed:
            report.warnings.insert(0, "%d part(s) did not fit on the sheets "
                                      "there are" % len(missed))

        self.shape = self.preview_shape()
        report.placed = sum(1 for p in self.on_sheet()
                            if p.profile is not None)
        report.ok = not report.missing and not report.errors
        report.duration = time.perf_counter() - started
        self.last_report = report
        return report

    def sheet_toolpath(self) -> ToolpathReport:
        """The cuts of the sheet being looked at, from the parts as they
        were last read."""
        jobs = [Job(part_id=p.id, name=p.label, profile=p.profile,
                    position=(p.position[0], p.position[1]),
                    rotation=p.rotation, mirror=p.mirror, sides=dict(p.sides))
                for p in self.on_sheet() if p.profile is not None]
        lead = _number(self.lead_length, self.scope(), float("nan")) \
            if str(self.lead_length).strip() else 0.0
        if lead < 0:
            lead = 0.0
        report = toolpath.generate(jobs, self.tool(), self.stock(), lead)
        # A failed part never reaches generate(). Keep it in the export
        # checks so writing only the remaining cuts needs explicit consent.
        for part in self.on_sheet():
            if part.profile is None:
                error = part.error or "no cutting profile"
                if part.label not in error:
                    error = "%s: %s" % (part.label, error)
                report.errors.append(error)
                if lead and not report.lead_error:
                    report.lead_error = "Cannot check lead clearance: " + error
                    report.errors.append(report.lead_error)
        return report

    def _resolve_cut_face(self, placed: PlacedPart, report: CamReport) -> None:
        """Rebind the stored face, or detect one and say that is what happened.

        The stored reference is trusted first and only re-detected when it
        genuinely cannot be found, because silently moving to a different
        face is the sort of thing that gets discovered after the material is
        cut backwards.
        """
        shape = placed.shape
        cut = placed.cut_face
        face: Optional[TopoDS_Face] = None

        if cut.ref is not None:
            try:
                found = cut.ref.rebind(shape)
            except Exception:
                found = None
            if found is not None and cut.ref.resolved:
                try:
                    candidate = TopoDS.Face_s(found)
                except Exception:
                    candidate = None
                if candidate is not None and sheetlib._plane_of(candidate):
                    face = candidate
            if face is None:
                cut.warning = (
                    "the cut face this sheet remembered is no longer on %s, "
                    "so it has been found again - check it is the right one"
                    % placed.label)

        if face is None:
            detection = sheetlib.detect_cut_face(shape)
            if not detection.ok:
                cut.error = detection.reason
                placed.error = detection.reason
                report.errors.append("%s: %s" % (placed.label,
                                                 detection.reason))
                return
            face = detection.face
            cut.ref = self._capture(shape, face)
            if cut.manual:
                # it was hand picked and that pick is gone; do not pretend
                # the new one was chosen on purpose
                cut.manual = False

        opposite = sheetlib.opposite_face(shape, face)
        if cut.flip and opposite is not None:
            # Flip is applied when the face is read, never written back into
            # the reference.  Storing the flipped face would make the toggle
            # flip again next rebuild and land back where it started.
            face, opposite = opposite, face

        cut.face = face
        cut.thickness = sheetlib.thickness_between(face, opposite)
        if cut.thickness <= 0:
            cut.thickness = sheetlib.detect_cut_face(shape).thickness

        try:
            placed.profile = sheetlib.flatten(shape, face, cut.thickness)
        except Exception as exc:
            cut.error = str(exc)
            placed.error = str(exc)
            report.errors.append("%s: %s" % (placed.label, exc))
            return

        if cut.warning:
            report.warnings.append(cut.warning)
        if placed.profile.pockets:
            report.warnings.append(
                "%s: %d pocket%s not go through, and %s not cut" % (
                    placed.label, placed.profile.pockets,
                    " does" if placed.profile.pockets == 1 else "s do",
                    "is" if placed.profile.pockets == 1 else "are"))
        self._prune_sides(placed)

    @staticmethod
    def _capture(shape: TopoDS_Shape, face: TopoDS_Face) -> ShapeRef:
        pool = kernel.faces(shape)
        index = next((i for i, candidate in enumerate(pool)
                      if candidate.IsSame(face)), 0)
        return ShapeRef.capture(face, "face", index)

    @staticmethod
    def _prune_sides(placed: PlacedPart) -> None:
        """Forget cut sides for loops the part no longer has."""
        if placed.profile is None:
            return
        keys = {loop.key for loop in placed.profile.loops}
        placed.sides = {k: v for k, v in placed.sides.items() if k in keys}

    def set_cut_face(self, placed: PlacedPart, face: TopoDS_Face) -> bool:
        """Take a face the user picked as the cut face from now on."""
        if placed.shape is None or sheetlib._plane_of(face) is None:
            return False
        placed.cut_face.ref = self._capture(placed.shape, face)
        placed.cut_face.manual = True
        placed.cut_face.flip = False
        self.modified = True
        return True

    # ---------------------------------------------------------------- layout

    def gap(self) -> float:
        # a knife is no width at all, and parts edge to edge are one part
        return GAP_DIAMETERS * self.tool().diameter or KNIFE_GAP

    def auto_arrange(self, only_new: bool = False) -> int:
        """Lay parts out on a grid by bounding box.

        Rows are filled left to right and wrap at the sheet width, keeping
        one and a half tool diameters between boxes so the cutter never
        crosses a neighbour, plus the clamp margin at the edges.

        ``only_new`` walks the same grid but assigns a slot only to parts
        that have never been positioned, so adding a part to a sheet that
        was already laid out by hand does not rearrange the whole thing.
        """
        stock = self.stock()
        gap = self.gap()
        # the clamp margin has to be clear of the *tool*, not just of the
        # part, and an outside cut runs a radius wider than the outline
        radius = self.tool().radius
        x0, y0, x1, _y1 = stock.inner()
        x0, y0, x1 = x0 + radius, y0 + radius, x1 - radius

        cursor_x, cursor_y, row_height, arranged = x0, y0, 0.0, 0
        self._disturbed(self.current)
        for placed in self.on_sheet():
            if placed.profile is None:
                continue
            bx0, by0, bx1, by1 = sheetlib.placed_bbox(
                placed.profile, (0.0, 0.0), placed.rotation, placed.mirror)
            width, height = bx1 - bx0, by1 - by0

            if cursor_x > x0 and cursor_x + width > x1:
                cursor_x = x0
                cursor_y += row_height + gap
                row_height = 0.0

            if not (only_new and placed.laid_out):
                placed.position = [cursor_x - bx0, cursor_y - by0]
                placed.laid_out = True
                if not only_new:
                    placed.manual = False
                arranged += 1

            cursor_x += width + gap
            row_height = max(row_height, height)

        self.modified = True
        return arranged

    def move_part(self, part_id: int, position, rotation=None,
                  mirror=None) -> None:
        """Put a part somewhere by hand, and remember that it was by hand."""
        placed = self.part(part_id)
        if placed is None:
            return
        if position is not None:
            placed.position = [float(position[0]), float(position[1])]
            placed.laid_out = True
        if rotation is not None:
            placed.rotation = float(rotation) % 360.0
        if mirror is not None:
            placed.mirror = bool(mirror)
        placed.manual = True
        self._disturbed(placed.sheet)
        self.modified = True

    # --------------------------------------------------------------- nesting

    def copies(self, placed: PlacedPart) -> List[PlacedPart]:
        """The part and every other laid down just like it."""
        def like(p: PlacedPart):
            return (p.ref.path, p.mirror, p.cut_face.flip, p.suppressed,
                    json.dumps(p.cut_face.to_dict(), sort_keys=True),
                    sorted(p.sides.items()))
        wanted = like(placed)
        return [p for p in self.parts if like(p) == wanted]

    def set_quantity(self, placed: PlacedPart, count: int) -> None:
        """How many there are of a part, copies added or the last taken."""
        there = self.copies(placed)
        count = max(1, int(count))
        for extra in there[count:]:
            self.remove_part(extra.id)
        at = self.parts.index(there[min(count, len(there)) - 1]) + 1
        base = placed.name.rsplit(":", 1)[0] or placed.label
        for _ in range(count - len(there)):
            copy = PlacedPart.from_dict(json.loads(json.dumps(
                placed.to_dict())))
            copy.id = self.new_id()
            copy.name = self.unique_name(base)
            copy.sheet, copy.manual, copy.laid_out = NO_SHEET, False, False
            copy.shape, copy.profile = placed.shape, placed.profile
            copy.cut_face.face = placed.cut_face.face
            self.parts.insert(at, copy)
            at += 1
            self.modified = True

    def nest_gap(self, settings: Optional[NestSettings] = None) -> float:
        """The gap of a nest: what was asked for, else room for the cutter
        and its lead.  Never less than the cutter, which has to go through
        it; between straight cuts that is all there need be."""
        settings = settings or self.nest
        width = self.tool().diameter
        if settings.gap.strip():
            return max(width, _number(settings.gap, self.scope(), width))
        if settings.mode == STRAIGHT_CUTS:
            return width
        return max(self.gap(), width + self.leads())

    def nest_item(self, placed: PlacedPart, turns: str) -> nesting.Item:
        """A part as the nest sees it."""
        profile = placed.profile
        off = min(0.25, max(0.02, math.hypot(profile.width,
                                             profile.height) / 800.0))
        rings, curved = [], False
        for loop in [profile.outer] + profile.holes:
            points, bent = sheetlib.loop_points(loop.wire, placed.mirror,
                                                off)
            curved = curved or bent
            # a hole cut round the outside of its line leaves no room in it
            if loop.outer or placed.side_for(
                    loop.key, loop.default_side) == INSIDE:
                rings.append(points)
        step = NEST_TURNS.get(placed.turns or turns, 0.0)
        many = int(round(360.0 / step)) if step else 1
        return nesting.Item(
            key=placed.id, rings=rings, slack=off if curved else 0.0,
            turns=sorted((placed.rotation + k * step) % 360.0
                         for k in range(many)),
            shape=tuple(tuple((round(x, 4), round(y, 4)) for x, y in ring)
                        for ring in rings))

    def nest_job(self, settings: Optional[NestSettings] = None) -> NestJob:
        """Everything the nest needs, so it can be worked out on a thread of
        its own with ``job.search.run``.  The parts must have been built."""
        settings = settings or self.nest
        scope = self.scope()
        straight = settings.mode == STRAIGHT_CUTS
        job = NestJob(gap=self.nest_gap(settings), straight=straight)
        margin = max(0.0, _number(self.margin, scope, 15.0))
        job.origin = margin + self.tool().radius
        own = self.own_size()
        for width, height, count, size in [
                (own[0], own[1], settings.count, None)] + [
                (_number(w, scope, 0.0), _number(h, scope, 0.0), c, True)
                for w, h, c in settings.sizes]:
            many = int(_number(count, scope, 0.0)) if count.strip() else None
            inner = (width - 2.0 * job.origin, height - 2.0 * job.origin)
            if min(inner) <= 0 or (many is not None and many <= 0):
                continue
            job.stocks.append(nesting.Stock(inner[0], inner[1], many))
            job.sizes.append((width, height) if size else None)
        if not job.stocks:
            raise ValueError("there is no sheet to lay the parts on")

        parts = [p for p in self.active() if p.profile is not None
                 and p.profile.outer is not None]
        if not parts:
            raise ValueError("there is no part to lay out")
        kept, opened = [], []
        if settings.keep_manual and not straight:
            by_hand = [p for p in parts if p.manual and p.laid_out
                       and 0 <= p.sheet < len(self.sheets)]
            for old in sorted({p.sheet for p in by_hand}):
                size = self.sheets[old].size
                stock = next((i for i, s in enumerate(job.sizes)
                              if s == size), None)
                if stock is None:       # a size no longer in the list
                    width, height = size or own
                    stock = len(job.stocks)
                    job.stocks.append(nesting.Stock(
                        width - 2.0 * job.origin, height - 2.0 * job.origin,
                        opened.count(stock) + 1))
                    job.sizes.append(size)
                kept.extend(nesting.Placed(
                    p.id, len(opened), p.position[0] - job.origin,
                    p.position[1] - job.origin, p.rotation)
                    for p in by_hand if p.sheet == old)
                opened.append(stock)
        items = [self.nest_item(p, settings.turns) for p in parts]
        job.search = (nesting.StraightCuts(items, job.stocks, job.gap)
                      if straight else nesting.TrueShape(
                          items, job.stocks, job.gap, kept=kept,
                          opened=opened))
        return job

    def apply_nest(self, job: NestJob, layout: nesting.Layout) -> None:
        """Lay the parts out as a nest found."""
        def moved(box):
            return tuple(float(v) + job.origin for v in box)

        self.sheets = [UsedSheet(size=job.sizes[s]) for s in layout.sheets]
        for index, cuts in enumerate(layout.cuts):
            self.sheets[index].cuts = [moved(c) for c in cuts]
        if layout.offcut is not None:
            self.sheets[layout.offcut[0]].offcut = moved(layout.offcut[1:])
        self.sheets = self.sheets or [UsedSheet()]
        for p in getattr(job.search, "kept", ()):
            self.part(p[0].key).sheet = p[0].sheet
        for p in layout.placed:
            placed = self.part(p.key)
            if placed is None:
                continue
            placed.sheet = p.sheet
            placed.position = [p.x + job.origin, p.y + job.origin]
            placed.rotation = p.turn
            placed.laid_out, placed.manual = True, False
        for key in layout.left_out:
            placed = self.part(key)
            if placed is not None:
                placed.sheet, placed.manual = NO_SHEET, False
        # suppressed, or with nothing to cut: it was in no nest
        for placed in self.parts:
            if placed.sheet >= len(self.sheets):
                placed.sheet = NO_SHEET
        self.current = min(self.current, len(self.sheets) - 1)
        if job.straight:
            items = {item.key: item for item in job.search.items}
            for index, sheet in enumerate(self.sheets):
                if sheet.cuts:
                    sheet.saw_signature = self._saw_signature(index, items)
                    if not sheet.saw_signature:
                        self._disturbed(index)
        self.modified = True

    def run_nest(self, seconds: Optional[float] = None, progress=None,
                 cancelled=None, tries: Optional[int] = None
                 ) -> nesting.Layout:
        """Nest the parts as ``self.nest`` asks, start to finish."""
        job = self.nest_job()
        layout = job.search.run(
            self.nest.seconds if seconds is None else seconds,
            progress, cancelled, tries)
        self.apply_nest(job, layout)
        return layout

    def used_share(self, index: Optional[int] = None) -> float:
        """How much of a sheet the parts on it take, from nought to one;
        with no index, of all of them together."""
        own = self.own_size()
        which = range(len(self.sheets)) if index is None else (index,)
        area = sum(w * h for w, h in (self.sheets[i].size or own
                                      for i in which))
        used = sum(p.profile.outer.area - sum(h.area
                                              for h in p.profile.holes)
                   for i in which for p in self.on_sheet(i)
                   if p.profile is not None and p.profile.outer is not None)
        return used / area if area else 0.0

    # -------------------------------------------------------------- preview

    def sheet_outline(self):
        """The stock, and the clamp margin inside it, as wires to draw."""
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon
        from OCP.gp import gp_Pnt

        stock = self.stock()
        out = []
        for x0, y0, x1, y1 in ((0.0, 0.0, stock.width, stock.height),
                               stock.inner()):
            builder = BRepBuilderAPI_MakePolygon()
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                builder.Add(gp_Pnt(x, y, 0.0))
            builder.Close()
            if builder.IsDone():
                out.append(builder.Wire())
        return out

    def part_wires(self) -> List[Tuple[int, Any]]:
        """Every part outline where it lies, for drawing under the toolpath."""
        out: List[Tuple[int, Any]] = []
        for placed in self.on_sheet():
            if placed.profile is None:
                continue
            for loop in placed.profile.loops:
                if loop.wire is None:
                    continue
                out.append((placed.id, sheetlib.place(
                    loop.wire, placed.position, placed.rotation,
                    placed.mirror)))
        return out

    def preview_shape(self) -> Optional[TopoDS_Shape]:
        """One compound of everything on the sheet, for fitting the view."""
        shapes = [wire for _pid, wire in self.part_wires()]
        shapes.extend(self.sheet_outline())
        return kernel.compound(shapes) if shapes else None

    def mass_properties(self) -> Dict[str, Any]:
        """A sheet has no solid, so it has no mass properties."""
        return {}

    def property_rows(self) -> List[Tuple[str, str]]:
        """What the properties panel should show instead of mass and volume."""
        stock, tool = self.stock(), self.tool()
        report = self.last_report
        many = len(self.sheets) > 1
        return ([("Sheets", "%d of %d" % (self.current + 1,
                                          len(self.sheets)))]
                if many else []) + [
            ("Sheet", "%.0f x %.0f mm" % (stock.width, stock.height)),
            ("Thickness", "%.2f mm" % stock.thickness),
            ("Clamp margin", "%.1f mm" % stock.margin),
            ("Tool", tool.label()),
            ("Lead in / out", "%.2f mm" % self.leads()),
            ("Parts", str(len(self.on_sheet()))),
            ("Cuts", str(len(report.toolpath.cuts))),
            ("Sheet used", "%.1f %%" % (100.0 * self.used_share(
                self.current))),
        ] + ([("All sheets used", "%.1f %%" % (100.0 * self.used_share()))]
             if many else [])

    # ---------------------------------------------------------------- export

    def export_dxf(self, path: str, force: bool = False) -> str:
        """Write the toolpath out, refusing a nest that is not sound.

        A sheet with a failed cut would export as the cuts that *did* work,
        which on the machine looks like a part that was never freed from the
        stock.  Better to refuse and say which one, unless the operator has
        deliberately asked for the rest anyway.
        """
        return self._write_dxf(self.sheet_toolpath(), path, force)

    def _write_dxf(self, report: ToolpathReport, path: str, force: bool) -> str:
        from . import dxf
        if report.lead_error:
            raise FileFormatError(report.lead_error)
        if not report.cuts:
            raise FileFormatError(
                "there is no toolpath to export - lay out at least one part "
                "that generates a cut")
        if not force and report.errors:
            raise FileFormatError(
                "%d cut(s) could not be generated, so this nest is "
                "incomplete:\n\n  %s"
                % (len(report.errors), "\n  ".join(report.errors[:6])))
        self._check_saw_layout(self.current)
        saw = self.sheets[self.current].cuts if (
            self.nest.mode == STRAIGHT_CUTS and not report.errors) else ()
        return dxf.toolpath_to_dxf(report, path, saw)

    def all_toolpaths(self) -> List[ToolpathReport]:
        """The cuts of every sheet, in turn."""
        looked_at, out = self.current, []
        try:
            for index in range(len(self.sheets)):
                self.current = index
                # show_sheet can change current without rebuilding the
                # cached report. Generate each sheet from its own parts.
                out.append(self.sheet_toolpath())
        finally:
            self.current = looked_at
        return out

    def sheet_file(self, path: str, index: int) -> str:
        """Where a sheet is written: numbered, when there are several."""
        if len(self.sheets) < 2:
            return path
        stem, end = os.path.splitext(path)
        return "%s-%d%s" % (stem, index + 1, end)

    def already_there(self, path: str) -> List[str]:
        """The files that writing every sheet would write over."""
        existing_targets = [self.sheet_file(path, i) for i in range(len(self.sheets))]
        existing = [f for f in existing_targets if os.path.exists(f)]
        if existing and len(self.sheets) > 1:
            self._check_skipped(existing_targets, self.all_toolpaths())
        return existing

    @staticmethod
    def _check_destinations(paths):
        """Probe existing outputs without creating or truncating any file."""
        import stat
        seen = set()
        for path in paths:
            try:
                try:
                    info = os.stat(path)
                except FileNotFoundError:
                    parent = os.path.dirname(path) or "."
                    if (os.path.lexists(path) or not os.path.isdir(parent)
                            or not os.access(parent, os.W_OK)):
                        raise FileFormatError("Cannot create output file %s" % path)
                    continue
                if not stat.S_ISREG(info.st_mode):
                    raise FileFormatError("Output is not a regular file: %s" % path)
                identity = (info.st_dev, info.st_ino)
                if info.st_ino and identity in seen:
                    raise FileFormatError("Two sheets would overwrite the same "
                                          "file: %s" % path)
                seen.add(identity)
                # No O_TRUNC or O_CREAT. This also checks Windows sharing locks.
                os.close(os.open(path, os.O_WRONLY))
            except OSError as exc:
                raise FileFormatError("Cannot write %s: %s" % (path, exc)) from exc

    def _check_skipped(self, targets, reports):
        """Refuse a mixed batch of old and new sheet files before writing."""
        if len(reports) > 1:
            for index, report in enumerate(reports):
                target = targets[index]
                if not report.cuts and os.path.exists(target):
                    raise FileFormatError(
                        "Sheet %d has no cuts. The old file %s would remain. "
                        "Choose a new name for this export." % (index + 1, target))

    def export_all(self, kind: str, path: str, force: bool = False
                   ) -> List[str]:
        """Preflight the whole batch. A later I/O failure can still interrupt it."""
        reports = self.all_toolpaths()
        for number, report in enumerate(reports, 1):
            if report.lead_error:
                raise FileFormatError("Sheet %d: %s" % (number, report.lead_error))
        targets = [self.sheet_file(path, i) for i in range(len(reports))]
        if kind == "dxf":
            # DxfDocument.save adds the extension after sheet numbering.
            targets = [p if p.lower().endswith((".dxf", ".dwg")) else p + ".dxf"
                       for p in targets]
        self._check_skipped(targets, reports)
        wrong = ["sheet %d: %s" % (i + 1, e) for i, r in enumerate(reports)
                 for e in r.errors]
        if wrong and not force and len(reports) > 1:
            raise FileFormatError(
                "%d cut(s) could not be generated, so this nest is "
                "incomplete:\n\n  %s" % (len(wrong), "\n  ".join(wrong[:6])))
        looked_at, out = self.current, []
        self._check_destinations(target for target, report in zip(targets, reports)
                                 if report.cuts)
        write = self._write_dxf if kind == "dxf" else self._write_gcode
        try:
            for index, report in enumerate(reports):
                if not report.cuts and len(reports) > 1:
                    continue
                self.current = index
                out.append(write(report, targets[index], force))
        finally:
            self.current = looked_at
        return out

    # ------------------------------------------------------------ edit stack

    def snapshot(self) -> str:
        return json.dumps(self.to_dict())

    def push_undo(self) -> None:
        state = self.snapshot()
        before = undostep.Before(self, state)
        self._undo.append(state)
        del self._undo[:-60]
        self._redo.clear()
        unsaved.step_kept(self, state)
        undostep.pushed(self, before)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo:
            return False
        self._redo.append(self.snapshot())
        self.load_dict(json.loads(self._undo.pop()))
        self.modified = True
        return True

    def redo(self) -> bool:
        if not self._redo:
            return False
        self._undo.append(self.snapshot())
        self.load_dict(json.loads(self._redo.pop()))
        self.modified = True
        return True

    # ------------------------------------------------------- serialisation

    def to_dict(self) -> Dict[str, Any]:
        return {
            "units": self.units,
            "rules": self.rules.to_list(),
            "next_id": self._next_id,
            "parameters": self.params.to_list(),
            "sheet": {"width": self.sheet_width, "height": self.sheet_height,
                      "thickness": self.sheet_thickness,
                      "margin": self.margin},
            "tool": {"diameter": self.tool_diameter, "name": self.tool_name,
                     "plunge": self.tool_plunge,
                     "lead_length": self.lead_length,
                     **({"process": self.process} if self.process else {})},
            **({"sheets": [s.to_dict() for s in self.sheets]}
               if [s.to_dict() for s in self.sheets] != [{}] else {}),
            **({"nest": self.nest.to_dict()}
               if self.nest != NestSettings() else {}),
            "parts": [p.to_dict() for p in self.parts],
            "material": self.material,
            # the plain reference list, so anything that only wants to know
            # what this file depends on can read it without the rest
            "components": [p.ref.to_dict() for p in self.parts],
        }

    def load_dict(self, data: Dict[str, Any]) -> None:
        self.units = data.get("units", "mm")
        trusted = self.rules.trusted
        self.rules.load(data.get("rules"))
        self.rules.trusted = trusted
        self.material = data.get("material", "Generic")
        self.params = ParameterTable()
        self.params.load(data.get("parameters", []))

        stock = data.get("sheet", {})
        self.sheet_width = str(stock.get("width", "1500"))
        self.sheet_height = str(stock.get("height", "3000"))
        self.sheet_thickness = str(stock.get("thickness", "3"))
        self.margin = str(stock.get("margin", "15"))

        tool = data.get("tool", {})
        self.tool_diameter = str(tool.get("diameter", "6"))
        self.tool_name = str(tool.get("name", ""))
        self.tool_plunge = bool(tool.get("plunge", True))
        self.lead_length = str(tool.get("lead_length", "0"))
        self.process = str(tool.get("process", ""))

        self.sheets = [UsedSheet.from_dict(s)
                       for s in data.get("sheets", [])] or [UsedSheet()]
        # which one is looked at is no part of the file, and Undo keeps it
        self.current = min(self.current, len(self.sheets) - 1)
        self.nest = NestSettings.from_dict(data.get("nest", {}))

        self.parts = [PlacedPart.from_dict(p) for p in data.get("parts", [])]
        for placed in self.parts:
            if not placed.name:
                placed.name = self.unique_name(
                    placed.ref.label
                    or os.path.splitext(placed.ref.name)[0] or "Part")

        known = [p.id for p in self.parts]
        self._next_id = max(int(data.get("next_id", 1)),
                            (max(known) + 1) if known else 1)
        for placed in self.parts:
            if not placed.id:
                placed.id = self.new_id()

    def save(self, path: Optional[str] = None,
             thumbnail: Optional[bytes] = None) -> str:
        from .. import APP_NAME, __version__

        path = path or self.path
        if not path:
            raise ValueError("no path given")

        previous = self.base_dir
        written_path = fileformat.ensure_extension(path, CAM)
        new_base = os.path.dirname(os.path.abspath(written_path))
        if not previous:
            self._make_relative(new_base)
        elif os.path.normcase(previous) != os.path.normcase(new_base):
            self._rebase(previous, new_base)

        written = fileformat.write(
            path, CAM, self.to_dict(), units=self.units, thumbnail=thumbnail,
            created=self.created,
            application="%s %s" % (APP_NAME, __version__),
            references=[{"path": c.path, "name": c.name}
                        for c in self.components])
        self.path = written
        self.modified = False
        unsaved.note_saved(self)
        return written

    def _rebase(self, old_base: str, new_base: str) -> None:
        """Save As into another folder must not break the part links."""
        for ref in self.components:
            if not ref.path or os.path.isabs(ref.path):
                continue
            absolute = os.path.normpath(os.path.join(old_base, ref.path))
            ref.path = fileformat.relative_path(absolute, new_base)

    def _make_relative(self, base: str) -> None:
        for ref in self.components:
            if ref.path and os.path.isabs(ref.path):
                ref.path = fileformat.relative_path(ref.path, base)

    @classmethod
    def load(cls, path: str) -> "CamDocument":
        opened = fileformat.read(path, expected_type=CAM)
        doc = cls()
        doc.path = path
        doc.load_dict(opened.geometry)
        doc.units = opened.manifest.units or doc.units
        doc.created = opened.manifest.created or doc.created
        doc.thumbnail = opened.thumbnail
        doc.migrated_from = opened.migrated_from
        doc.modified = opened.migrated_from is not None
        return doc
