"""GD&T checked against itself and against the sizes it controls.

A feature control frame on a drawing is only as good as what it refers
to.  This reads a sheet's frames, datums and dimensions and says:

* a frame naming a datum the sheet never identifies;
* a datum letter identified twice;
* a form tolerance (flatness, straightness, circularity, cylindricity)
  larger than the size tolerance of the feature it sits on, which the
  size already limits (ISO 8015's envelope, ASME's Rule #1);
* a position at maximum material (Ⓜ) on a toleranced hole or pin: the
  bonus it gets as the feature departs from its MMC size, up to the size
  tolerance, so the frame's real allowance is said in full;
* an orientation or location tolerance with no datum.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import List, Optional

from . import drawing as dwg

FORM = ("straightness", "flatness", "circularity", "cylindricity")
NEEDS_DATUM = ("parallelism", "perpendicularity", "angularity", "position",
               "concentricity", "symmetry", "runout", "total_runout")
MMC = ("Ⓜ", "(M)", "MMC")


@dataclass
class Finding:
    level: str
    text: str
    note: int = 0


@dataclass
class GdtReport:
    findings: List[Finding] = field(default_factory=list)

    def lines(self) -> List[str]:
        return [("! " if f.level == "warning" else "x " if f.level == "fault"
                 else "  ") + f.text for f in self.findings] or [
            "Every frame's datums are there and nothing contradicts a "
            "size."]


def _number(text: str) -> Optional[float]:
    m = re.search(r"(\d+(?:[.,]\d+)?)", text or "")
    return float(m.group(1).replace(",", ".")) if m else None


def _parts(note):
    parts = [p.strip() for p in (note.text or "").split("|")]
    return parts[0] if parts else "", parts[1] if len(parts) > 1 else "", \
        [p for p in parts[2:] if p]


def _nearest_size(note, sheet):
    """The toleranced dimension nearest a frame, in the same view."""
    if not note.points:
        return None
    x, y = note.points[0][:2]
    best, found = 1e18, None
    for other in sheet.annotations:
        if other.view != note.view or other.kind not in dwg.DIMENSIONS:
            continue
        if not other.tolerance or not other.points:
            continue
        ox, oy = other.points[0][:2]
        d = math.hypot(ox - x, oy - y)
        if d < best:
            best, found = d, other
    return found


def check(sheet, scale_of=None) -> GdtReport:
    report = GdtReport()
    datums = {}
    for note in sheet.annotations:
        if note.kind == dwg.DATUM_ID:
            letter = (note.text or "").strip().upper()
            if not letter:
                continue
            if letter in datums:
                report.findings.append(Finding(
                    "fault", "Datum %s is identified twice" % letter,
                    note.id))
            datums[letter] = note
    for note in sheet.annotations:
        if note.kind != dwg.FCF:
            continue
        key, tol_text, refs = _parts(note)
        name = dict((k, n) for k, n, _g in dwg.GDT).get(key, key)
        tol = _number(tol_text)
        letters = [re.sub(r"[^A-Z]", "", r.upper()) for r in refs]
        for letter in letters:
            for single in letter:
                if single not in datums:
                    report.findings.append(Finding(
                        "fault", "%s refers to datum %s, which this sheet "
                        "does not identify" % (name, single), note.id))
        if key in NEEDS_DATUM and not letters and key != "position":
            report.findings.append(Finding(
                "warning", "%s needs a datum to be measured from" % name,
                note.id))
        size = _nearest_size(note, sheet)
        scale = scale_of(note.view) if scale_of else 1.0
        limits = size.size_limits(scale) if size is not None else None
        if limits is None or tol is None:
            continue
        size_tol = limits[1] - limits[0]
        if key in FORM and tol > size_tol + 1e-9:
            report.findings.append(Finding(
                "warning", "%s %.3f is more than the size tolerance %.3f "
                "of the feature it controls: the size already holds it "
                "tighter" % (name, tol, size_tol), note.id))
        if key == "position" and any(m in tol_text for m in MMC):
            internal = size.kind in (dwg.DIAMETER, dwg.RADIUS)
            report.findings.append(Finding(
                "note", "Position %.3f at MMC: up to %.3f more as the "
                "feature departs from its maximum material size (%.3f), "
                "%.3f in all at least material" % (
                    tol, size_tol, limits[0] if internal else limits[1],
                    tol + size_tol), note.id))
    return report
