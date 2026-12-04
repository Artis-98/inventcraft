"""Tolerances: ± and deviations as typed, and ISO 286 fits, as limits.

A tolerance is text, the way a drawing writes it:

    "±0.1"        symmetric
    "+0.2/-0.1"   upper and lower deviation (mm)
    "+0.2/0"      one-sided
    "H7", "g6"    an ISO 286 tolerance class, hole (capital) or shaft
    "H7/g6"       a fit: the hole and the shaft that go in it

``limits(nominal, text)`` gives the smallest and largest size; ``fit``
gives a fit's least and greatest clearance (negative: interference).

The ISO 286-1 numbers for sizes up to 500 mm: the standard tolerance
grades IT5 to IT11 and the fundamental deviations of the classes a
workshop uses (shafts d e f g h js k m n p, holes D E F G H JS K M N P),
the holes' K to P by the standard's own rule from the shafts' (with its
Δ for grades up to 8).  Other grades come from the standard's formula.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Optional, Tuple

# the size ranges' upper ends (mm); a size goes in the first it is not over
RANGES = (3, 6, 10, 18, 30, 50, 80, 120, 180, 250, 315, 400, 500)

# standard tolerance grades, micrometres, per range
IT = {
    5: (4, 5, 6, 8, 9, 11, 13, 15, 18, 20, 23, 25, 27),
    6: (6, 8, 9, 11, 13, 16, 19, 22, 25, 29, 32, 36, 40),
    7: (10, 12, 15, 18, 21, 25, 30, 35, 40, 46, 52, 57, 63),
    8: (14, 18, 22, 27, 33, 39, 46, 54, 63, 72, 81, 89, 97),
    9: (25, 30, 36, 43, 52, 62, 74, 87, 100, 115, 130, 140, 155),
    10: (40, 48, 58, 70, 84, 100, 120, 140, 160, 185, 210, 230, 250),
    11: (60, 75, 90, 110, 130, 160, 190, 220, 250, 290, 320, 360, 400),
}
# the formula's multiples of the tolerance unit i, for the other grades
IT_FACTOR = {12: 160, 13: 250, 14: 400, 15: 640, 16: 1000}

# shafts' fundamental deviations, micrometres: d to g their upper
# deviation (es, below zero), k to p their lower one (ei, above zero)
SHAFT_ES = {
    "d": (-20, -30, -40, -50, -65, -80, -100, -120, -145, -170, -190, -210,
          -230),
    "e": (-14, -20, -25, -32, -40, -50, -60, -72, -85, -100, -110, -125,
          -135),
    "f": (-6, -10, -13, -16, -20, -25, -30, -36, -43, -50, -56, -62, -68),
    "g": (-2, -4, -5, -6, -7, -9, -10, -12, -14, -15, -17, -18, -20),
    "h": (0,) * 13,
}
SHAFT_EI = {
    # k for grades 4 to 7; from 8 up, and for any grade under 3 mm, 0
    "k": (0, 1, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4, 5),
    "m": (2, 4, 6, 7, 8, 9, 11, 13, 15, 17, 20, 21, 23),
    "n": (4, 8, 10, 12, 15, 17, 20, 23, 27, 31, 34, 37, 40),
    "p": (6, 12, 15, 18, 22, 26, 32, 37, 43, 50, 56, 62, 68),
}

_CLASS = re.compile(r"^\s*([A-Za-z]{1,2})\s*(\d{1,2})\s*$")
_DEV = re.compile(r"^\s*([+-]?\s*\d*\.?\d+)\s*/\s*([+-]?\s*\d*\.?\d+)\s*$")


class ToleranceError(ValueError):
    pass


def _range(size: float) -> int:
    if size <= 0:
        raise ToleranceError("a size must be more than 0")
    for i, top in enumerate(RANGES):
        if size <= top + 1e-9:
            return i
    raise ToleranceError("ISO 286 is covered here up to 500 mm, not %g"
                         % size)


def it_grade(grade: int, size: float) -> float:
    """A standard tolerance grade's width at a size, micrometres."""
    k = _range(size)
    if grade in IT:
        return float(IT[grade][k])
    if grade in IT_FACTOR:
        lo = RANGES[k - 1] if k else 1.0
        d = math.sqrt(lo * RANGES[k])
        i = 0.45 * d ** (1.0 / 3.0) + 0.001 * d
        return round(IT_FACTOR[grade] * i)
    raise ToleranceError("IT%d is not covered: IT5 to IT16" % grade)


def class_deviations(cls: str, size: float) -> Tuple[float, float]:
    """An ISO 286 class's (upper, lower) deviation at a size, mm."""
    m = _CLASS.match(cls)
    if not m:
        raise ToleranceError("%r is not a tolerance class like H7 or g6"
                             % cls)
    letter, grade = m.group(1), int(m.group(2))
    width = it_grade(grade, size)
    k = _range(size)
    low = letter.lower()
    hole = letter[0].isupper()
    if low == "js":
        return width / 2000.0, -width / 2000.0
    if low in SHAFT_ES:
        es = SHAFT_ES[low][k]
        upper, lower = es, es - width
    elif low in SHAFT_EI:
        ei = SHAFT_EI[low][k]
        if low == "k" and (grade > 7 or grade < 4 or size <= 3):
            ei = 0
        upper, lower = ei + width, ei
    else:
        raise ToleranceError("class %s is not covered: d e f g h js k m n p"
                             " (shafts) or their capitals (holes)" % letter)
    if not hole:
        return upper / 1000.0, lower / 1000.0
    # holes: A to H mirror the shafts (EI = -es)
    if low in SHAFT_ES:
        ei_hole = -SHAFT_ES[low][k]
        return (ei_hole + width) / 1000.0, ei_hole / 1000.0
    # K to P, up to grade 8: ES = -ei + delta, delta = IT(n) - IT(n-1)
    ei = SHAFT_EI[low][k]
    if low == "k" and size <= 3:
        ei = 0
    delta = 0.0
    if grade <= 8 and size > 3:
        delta = it_grade(grade, size) - it_grade(grade - 1, size)
    es_hole = -ei + delta
    if low == "k" and grade > 8:
        es_hole = 0.0
    return es_hole / 1000.0, (es_hole - width) / 1000.0


@dataclass
class Tolerance:
    upper: float                 # mm, from the nominal
    lower: float
    text: str = ""

    def limits(self, nominal: float) -> Tuple[float, float]:
        return nominal + self.lower, nominal + self.upper

    @property
    def width(self) -> float:
        return self.upper - self.lower

    def deviation_text(self) -> str:
        def one(v):
            if abs(v) < 1e-12:
                return "0"
            return "%+.3f" % v
        if abs(self.upper + self.lower) < 1e-12 and self.upper > 0:
            return "±%.3f" % self.upper
        return "%s/%s" % (one(self.upper), one(self.lower))


def parse(text: str, nominal: float = 0.0) -> Optional[Tolerance]:
    """A tolerance as typed; None for nothing. ``nominal`` is needed for
    an ISO class."""
    t = (text or "").strip().replace("−", "-").replace(",", ".")
    if not t:
        return None
    if t.startswith("±") or t.startswith("+-") or t.startswith("+/-"):
        v = abs(float(t.lstrip("±+/-").strip()))
        return Tolerance(v, -v, text)
    m = _DEV.match(t)
    if m:
        a = float(m.group(1).replace(" ", ""))
        b = float(m.group(2).replace(" ", ""))
        return Tolerance(max(a, b), min(a, b), text)
    if "/" in t:                 # a fit: the size is the hole's
        hole = t.split("/")[0]
        up, lo = class_deviations(hole, nominal)
        return Tolerance(up, lo, text)
    if _CLASS.match(t):
        up, lo = class_deviations(t, nominal)
        return Tolerance(up, lo, text)
    raise ToleranceError("%r is not a tolerance: ±0.1, +0.2/-0.1 or an ISO "
                         "class like H7" % text)


def limits(nominal: float, text: str) -> Tuple[float, float]:
    """The smallest and the largest size a toleranced size may be."""
    tol = parse(text, nominal)
    if tol is None:
        return nominal, nominal
    return tol.limits(nominal)


@dataclass
class Fit:
    hole: str
    shaft: str
    size: float
    hole_dev: Tuple[float, float]
    shaft_dev: Tuple[float, float]

    @property
    def max_clearance(self) -> float:
        return self.hole_dev[0] - self.shaft_dev[1]

    @property
    def min_clearance(self) -> float:
        return self.hole_dev[1] - self.shaft_dev[0]

    @property
    def kind(self) -> str:
        if self.min_clearance >= 0:
            return "clearance"
        if self.max_clearance <= 0:
            return "interference"
        return "transition"

    def lines(self):
        return ["%g %s/%s, a %s fit" % (self.size, self.hole, self.shaft,
                                        self.kind),
                "Hole %s: %+.3f/%+.3f" % ((self.hole,) + self.hole_dev),
                "Shaft %s: %+.3f/%+.3f" % ((self.shaft,) + self.shaft_dev),
                "Clearance %+.3f to %+.3f mm" % (self.min_clearance,
                                                  self.max_clearance)]


def fit(text: str, size: float) -> Fit:
    """A fit like "H7/g6" at a size: its deviations and clearances."""
    parts = [p.strip() for p in (text or "").split("/")]
    if len(parts) != 2 or not parts[0][:1].isupper() \
            or not parts[1][:1].islower():
        raise ToleranceError("a fit is a hole class over a shaft class: "
                             "H7/g6")
    return Fit(parts[0], parts[1], size, class_deviations(parts[0], size),
               class_deviations(parts[1], size))


def from_model(part, size: float, rel: float = 1e-4):
    """The part's toleranced parameter whose value is this size (to
    ``rel``), as (name, tolerance text), or None: how a drawing's
    dimension takes the tolerance the model was given."""
    tols = getattr(part, "tolerances", {}) or {}
    if not tols:
        return None
    try:
        scope = part.parameter_scope()
    except Exception:                                   # noqa: BLE001
        return None
    best = None
    for name, text in tols.items():
        value = scope.get(name)
        if value is None:
            continue
        err = abs(abs(value) - size)
        if err <= rel * max(1.0, size) and (best is None or err < best[0]):
            best = (err, name, text)
    return (best[1], best[2]) if best else None


def dimension_text(nominal: float, text: str, decimals: int = 2,
                   show_limits: bool = True) -> str:
    """How a toleranced size reads on a drawing: 20 H7 (+0.021/0)."""
    size = ("%." + str(decimals) + "f") % nominal
    tol = parse(text, nominal)
    if tol is None:
        return size
    if _CLASS.match(text.strip()) or "/" in text and not _DEV.match(
            text.strip()):
        if show_limits:
            return "%s %s (%s)" % (size, text.strip(), tol.deviation_text())
        return "%s %s" % (size, text.strip())
    return "%s %s" % (size, tol.deviation_text())
