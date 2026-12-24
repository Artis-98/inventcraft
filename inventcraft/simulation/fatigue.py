"""How often a load can come and go before something cracks.

Taken from the stresses of a static study.  How much a material stands of
a load that is there and gone, over and over, is worked out from its
tensile strength as Shigley's Mechanical Engineering Design does it: the
stress it stands for ever, made less by a rough skin and by size, with
99 parts of 100 to last; the line from there up to what it stands a
thousand times; and Goodman's rule for a load that never pushes back.
A weld is another matter, there the plate's own strength counts for
nothing: the hot spot classes of the International Institute of Welding.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import study as st

OFF, BACK = "off", "back"
CYCLES = {OFF: "On and off", BACK: "Back and forth"}
# how the skin was made: a and b of ka = a Su^b, MPa
GROUND, MACHINED, ROLLED, FORGED, WELDED = (
    "ground", "machined", "rolled", "forged", "welded")
FINISHES = {GROUND: "Ground or polished", MACHINED: "Machined",
            ROLLED: "As it came, rolled or cut",
            FORGED: "Forged or cast", WELDED: "Welded"}
SKIN = {GROUND: (1.58, -0.085), MACHINED: (4.51, -0.265),
        ROLLED: (57.7, -0.718), FORGED: (272.0, -0.995)}
SURE = 0.814                            # 99 of 100 last at least this
# the hot spot class of a weld, MPa of range at two million times
WELD = {"steel": 90.0, "other": 36.0}
ENDLESS = 1e9                           # times: said to be for ever
FEW = 1e3                               # fewer: not what this can tell


@dataclass
class Strength:
    """What a body stands of a load that comes and goes."""

    tensile: float
    yields: float
    limit: float                        # the stress it stands ``knee`` times
    knee: float
    ends: bool                          # past the knee it lasts for ever
    first: float                        # what it stands a thousand times
    weld: float = 0.0

    def at(self, times: float) -> float:
        """The stress, to and fro, it stands so many times."""
        if self.ends and times >= self.knee:
            return self.limit
        b = math.log(self.limit / self.first) / math.log(self.knee / FEW)
        return self.first * (max(times, FEW) / FEW) ** b

    def times(self, stress: np.ndarray) -> np.ndarray:
        """How often it stands a stress, to and fro."""
        s = np.maximum(np.asarray(stress, float), 1e-9)
        b = math.log(self.limit / self.first) / math.log(self.knee / FEW)
        with np.errstate(over="ignore"):
            n = FEW * (s / self.first) ** (1.0 / b)
        if self.ends:
            n = np.where(s <= self.limit, ENDLESS, n)
        return np.clip(n, 1.0, ENDLESS)

    def weld_at(self, times: float) -> float:
        """The range a weld stands so many times; past ten million no
        lower range does harm."""
        return self.weld * (2e6 / min(times, 1e7)) ** (1 / 3)

    def weld_times(self, span: np.ndarray) -> np.ndarray:
        s = np.maximum(np.asarray(span, float), 1e-9)
        return np.where(s <= self.weld_at(1e7), ENDLESS, np.clip(
            2e6 * (self.weld / s) ** 3, 1.0, 1e7))


def family(material: str, known) -> str:
    text = ("%s %s" % (material, getattr(known, "category", ""))).lower()
    if any(w in text for w in ("steel", "stainless", "iron", "s235",
                               "s355")):
        return "steel"
    if known is not None and (known.category == "Metal"
                              or known.density > 2.5):
        return "metal"
    return "soft"


def strength(tensile: float, yields: float = 0.0, kind: str = "steel",
             finish: str = MACHINED, thick: float = 0.0,
             sure: float = SURE) -> Strength:
    """``thick``: about how thick it is, mm; 0 leaves its size out."""
    su = float(tensile)
    if kind == "steel":
        limit, knee, ends = min(0.5 * su, 700.0), 1e6, True
    elif kind == "metal":
        # no limit to be relied on: what is on record is at 5e8 times
        limit, knee, ends = min(0.4 * su, 130.0), 5e8, False
    else:
        limit, knee, ends = 0.25 * su, 1e7, False
    # the share it stands a thousand times, of its strength
    if su > 490 and kind == "steel":
        grip = su + 345.0
        b = -math.log(grip / limit) / math.log(2e6)
        share = min(0.9, grip / su * (2e3) ** b)
    else:
        share = 0.9 if kind != "soft" else 0.7
    if kind != "soft" and finish in SKIN:
        a, b = SKIN[finish]
        limit *= min(1.0, a * su ** b)
    if thick > 0 and kind != "soft":
        d = min(max(thick, 2.79), 254.0)
        limit *= min(1.0, 1.24 * d ** -0.107 if d <= 51
                     else 1.51 * d ** -0.157)
    limit *= sure
    return Strength(su, yields, limit, knee, ends, share * su,
                    WELD["steel" if kind == "steel" else "other"])


def parts_of(stress: np.ndarray, cycle: str) -> Tuple[np.ndarray, np.ndarray]:
    """How much the stress swings about its middle, and the middle, each
    as one number: a pull counts against it, a squeeze is not counted in
    its favour."""
    from .solver import _mises
    whole = _mises(np.asarray(stress, float))
    if cycle == BACK:
        return whole, np.zeros_like(whole)
    pull = np.sign(np.asarray(stress, float)[:, :3].sum(1))
    return whole / 2, np.maximum(pull, 0) * whole / 2


def spans(stress: np.ndarray, cycle: str) -> np.ndarray:
    """The range of the biggest principal stress: what opens a weld."""
    s = np.asarray(stress, float)
    full = np.empty((len(s), 3, 3))
    for k in range(3):
        full[:, k, k] = s[:, k]
    for k, (i, j) in enumerate(((0, 1), (1, 2), (0, 2)), 3):
        full[:, i, j] = full[:, j, i] = s[:, k]
    top = np.abs(np.linalg.eigvalsh(full)).max(1)
    return top * (2.0 if cycle == BACK else 1.0)


def said_times(n: float) -> str:
    """A number of times the way one says it."""
    if n >= ENDLESS * 0.999:
        return "endless"
    for size, word in ((1e9, " thousand million"), (1e6, " million"),
                       (1e3, " thousand")):
        if n >= size * 0.9995:
            return "%.3g%s" % (n / size, word)
    return "%.0f" % n


@dataclass
class FatigueResult(st.Result):
    away: Optional[np.ndarray] = None   # not at a support's edge
    times: Optional[np.ndarray] = None  # how often each place stands it
    margin: Optional[np.ndarray] = None  # by how much the load could grow
    wanted: float = 1e6
    worst: Dict[str, Any] = field(default_factory=dict)

    FIELDS = (("life", "Lasts, Times", ""),
              ("safety", "Room to Spare", "")) + tuple(
        f for f in st.Result.FIELDS if f[0] != "safety")

    def values(self, what: str) -> np.ndarray:
        if what == "life":
            return np.log10(self.times)
        if what == "safety":
            return np.minimum(self.margin, 15.0)
        return super().values(what)

    def lines(self) -> List[str]:
        w, s = self.worst, self.summary
        lasts, fine = w["times"], w["margin"] >= 1.0
        if lasts >= ENDLESS * 0.999:
            first = "It lasts: no crack is to be expected, however often"
        elif fine:
            first = "It lasts: about %s times, %s were asked for" % (
                said_times(lasts), said_times(self.wanted))
        elif lasts < FEW:
            first = "It cracks early: fewer than a thousand times"
        else:
            first = "It cracks after about %s times; %s were asked for" % (
                said_times(lasts), said_times(self.wanted))
        out = [first, "  first at (%.1f, %.1f, %.1f), in %s" % (
            tuple(w["at"]) + (w["body"],))]
        out.append("The load could be %.3g times as big and it would last "
                   "that often" % w["margin"] if fine else
                   "To last that often the load must be %.3g times what it "
                   "is" % w["margin"])
        if w["yields"]:
            out.append("The first time already bends it for good: %.4g MPa, "
                       "and it yields at %.4g" % (w["most"], w["limit"]))
        if s["peak_at_support"]:
            out.append("The edges of supports are left out: the stress "
                       "there is not to be believed")
        out.append("Highest stress %.4g MPa, moves %.4g mm at most" % (
            w["most"], s["max_displacement"]))
        for b in w["bodies"] if len(w["bodies"]) > 1 else []:
            out.append("  %s (%s): %s" % (b["name"], b["material"],
                                          said_times(b["times"])))
        out.append("%d elements, %d nodes" % (s["elements"], s["nodes"]))
        out.append("Lives scatter a lot: one that lasts twice or half as "
                   "long is nothing unusual. 99 parts of 100 should do "
                   "better than this")
        return out + ["Note: " + n for n in s["notes"]]


def judge(got: st.Result, bodies: List[Dict[str, Any]], cycle: str,
          finish: str, wanted: float) -> FatigueResult:
    """The stresses of a load, read as one that comes and goes."""
    count = len(got.x)
    times, margin = np.full(count, ENDLESS), np.full(count, 15.0)
    away = got.away if got.away is not None else np.ones(count, bool)
    if not away.any():
        away = np.ones(count, bool)
    rows = []
    for b, held in enumerate(bodies):
        on = got.body == b
        if not on.any():
            continue
        s: Strength = held["strength"]
        stress = got.stress[on]
        if finish == WELDED:
            span = spans(stress, cycle)
            times[on] = s.weld_times(span)
            margin[on] = s.weld_at(wanted) / np.maximum(span, 1e-9)
        else:
            swing, middle = parts_of(stress, cycle)
            left = np.maximum(1.0 - middle / s.tensile, 1e-6)
            times[on] = s.times(swing / left)
            margin[on] = 1.0 / np.maximum(
                swing / s.at(wanted) + middle / s.tensile, 1e-9)
        some = np.flatnonzero(on & away)
        if len(some):
            k = some[int(margin[some].argmin())]
            rows.append({"name": held["name"], "material": held["material"],
                         "times": float(times[k]), "k": int(k),
                         "margin": float(margin[k])})
    least = min(rows, key=lambda r: r["margin"])
    k = least["k"]
    limit = float(got.limits[k])
    worst = {"times": least["times"], "margin": least["margin"],
             "at": got.x[k].tolist(), "body": least["name"],
             "most": float(got.mises[away].max()), "limit": limit,
             "yields": bool(0 < limit < got.mises[k]), "bodies": rows}
    return FatigueResult(
        **{f: getattr(got, f) for f in (
            "study", "summary", "x", "u", "stress", "mises", "tris", "outer",
            "face", "body", "limits", "tried")}, away=away, times=times,
        margin=margin, wanted=wanted, worst=worst)
