"""Tolerance stack-up: what a gap can come out as, from the sizes that make
it.

A stack is a chain walked from one side of the gap to the other: each size
adds to the gap (+) or takes from it (-).  A size is typed, or is a
parameter of the part, or of a part in the assembly (``Box_d2``), and then
its value and its tolerance are read from there every time, so the stack
follows the model.

Two answers.  Worst case: every size at its worst at once; it cannot be
outside that.  Statistical (root sum square): what 99.73 % come out within
when each size is spread normally over its tolerance, three sigma each
way, about its middle.  With limits on the gap, the share that will miss
them follows from the second.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from . import tolerance


@dataclass
class Link:
    """One size in the chain."""

    name: str = ""
    sign: int = 1
    nominal: float = 0.0
    tol: str = ""
    param: str = ""              # read from the model when set
    times: float = 1.0
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"name": self.name, "sign": self.sign,
                               "nominal": self.nominal, "tol": self.tol}
        if self.param:
            out["param"] = self.param
        if self.times != 1.0:
            out["times"] = self.times
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Link":
        sign = d.get("sign", 1)
        if isinstance(sign, str):
            sign = -1 if sign.strip().startswith("-") else 1
        return cls(str(d.get("name", "") or ""), -1 if sign < 0 else 1,
                   float(d.get("nominal", 0.0) or 0.0),
                   str(d.get("tol", d.get("tolerance", "")) or ""),
                   str(d.get("param", "") or ""),
                   float(d.get("times", 1) or 1))


@dataclass
class Stack:
    name: str = "Stack 1"
    links: List[Link] = field(default_factory=list)
    low: Optional[float] = None      # what the gap may be
    high: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"name": self.name,
                               "links": [k.to_dict() for k in self.links]}
        if self.low is not None:
            out["low"] = self.low
        if self.high is not None:
            out["high"] = self.high
        return out

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Stack":
        def limit(key):
            v = d.get(key)
            return None if v is None or v == "" else float(v)
        return cls(str(d.get("name") or "Stack 1"),
                   [Link.from_dict(k) for k in d.get("links") or []],
                   limit("low"), limit("high"))


@dataclass
class Result:
    nominal: float
    worst: Tuple[float, float]
    likely: Tuple[float, float]
    shares: List[Tuple[str, float]]     # of the spread, biggest first
    missed: Optional[float] = None      # share outside the limits, 0 to 1
    worst_ok: Optional[bool] = None
    likely_ok: Optional[bool] = None
    loose: List[str] = field(default_factory=list)  # with no tolerance
    low: Optional[float] = None
    high: Optional[float] = None

    def lines(self, scale: float = 1.0, unit: str = "mm") -> List[str]:
        def n(v):
            return "%.4g" % (v / scale) if abs(v) < 1e-9 \
                else "%.3f" % (v / scale)
        out = ["Gap %s %s" % (n(self.nominal), unit),
               "Worst case: %s to %s" % (n(self.worst[0]), n(self.worst[1])),
               "Statistical: %s to %s, 99.73 %% of them"
               % (n(self.likely[0]), n(self.likely[1]))]
        if self.worst_ok is not None:
            wanted = ("%s to %s" % (n(self.low), n(self.high))
                      if None not in (self.low, self.high)
                      else "at least %s" % n(self.low)
                      if self.high is None else "at most %s" % n(self.high))
            if self.worst_ok:
                out.append("OK: always %s." % wanted)
            else:
                out.append("%s: wanted %s; about %s would miss it."
                           % ("Warning" if self.likely_ok else "Problem",
                              wanted, share_text(self.missed or 0.0)))
        if self.shares:
            out.append("")
            out.append("What the spread comes from:")
            out += ["  %s  %.0f %%" % (name, 100 * part)
                    for name, part in self.shares]
        if self.loose:
            out.append("")
            out.append("No tolerance, so counted as exact: %s"
                       % ", ".join(self.loose))
        return out

    def to_dict(self) -> Dict[str, Any]:
        out = {"nominal": round(self.nominal, 6),
               "worst_case": [round(v, 6) for v in self.worst],
               "statistical": [round(v, 6) for v in self.likely],
               "shares": [{"name": k, "share": round(v, 4)}
                          for k, v in self.shares]}
        if self.worst_ok is not None:
            out.update({"worst_case_ok": self.worst_ok,
                        "statistical_ok": self.likely_ok,
                        "misses": round(self.missed or 0.0, 7)})
        if self.loose:
            out["no_tolerance"] = list(self.loose)
        return out


def share_text(p: float) -> str:
    if p < 1e-6:
        return "fewer than one in a million"
    if p < 0.001:
        return "%.0f in a million" % (p * 1e6)
    return "%.2g %%" % (100 * p)


def _outside(mean: float, sigma: float, low, high) -> float:
    if sigma < 1e-12:
        return float((low is not None and mean < low - 1e-9)
                     or (high is not None and mean > high + 1e-9))
    out = 0.0
    if low is not None:
        out += 0.5 * math.erfc((mean - low) / sigma / math.sqrt(2))
    if high is not None:
        out += 0.5 * math.erfc((high - mean) / sigma / math.sqrt(2))
    return min(1.0, out)


def model_sizes(document, read=None) -> Dict[str, Tuple[float, str, str]]:
    """The sizes a chain can use: name to (value mm, tolerance, whose).
    An assembly's are its parts', named as its Parameters table does."""
    out: Dict[str, Tuple[float, str, str]] = {}
    if hasattr(document, "occurrences"):
        from .assembly_params import AssemblyParameters
        table = AssemblyParameters(document, read or document._read_part)
        for p in document.params:
            if not p.error and getattr(p, "unit", "mm") == "mm":
                out[p.name] = (float(p.value), "", "")
        for r in table.rows():
            if r.error or r.unit != "mm":
                continue
            tols = getattr(r.component.document, "tolerances", {}) or {}
            out[r.qualified] = (float(r.value), tols.get(r.name, ""),
                                r.component.label)
        return out
    tols = getattr(document, "tolerances", {}) or {}
    for p in document.params:
        if not p.error and getattr(p, "unit", "mm") == "mm":
            out[p.name] = (float(p.value), tols.get(p.name, ""), "")
    for m in document.model_parameters():
        if not m.error and m.unit == "mm":
            out[m.name] = (float(m.value), tols.get(m.name, ""), m.owner)
    return out


def refresh(stack: Stack, document, read=None) -> None:
    """The model's sizes and tolerances read into the chain.  A tolerance
    typed in the chain wins over the model's when the model has none."""
    if not any(k.param for k in stack.links):
        return
    sizes = model_sizes(document, read)
    for k in stack.links:
        k.error = ""
        if not k.param:
            continue
        got = sizes.get(k.param)
        if got is None:
            k.error = "no size called %s" % k.param
            continue
        k.nominal = got[0]
        if got[1]:
            k.tol = got[1]


def analyse(stack: Stack) -> Result:
    """The gap of a chain; ValueError says which size is wrong."""
    if not stack.links:
        raise ValueError("a stack needs at least one size")
    nominal = low = high = mean = var = 0.0
    parts: List[Tuple[str, float]] = []
    loose: List[str] = []
    for i, k in enumerate(stack.links):
        name = k.name or k.param or "size %d" % (i + 1)
        if k.error:
            raise ValueError("%s: %s" % (name, k.error))
        try:
            tol = tolerance.parse(k.tol, abs(k.nominal) or 1.0)
        except ValueError as exc:
            raise ValueError("%s: %s" % (name, exc)) from None
        lo, up = (tol.lower, tol.upper) if tol is not None else (0.0, 0.0)
        if tol is None:
            loose.append(name)
        by = k.sign * k.times
        ends = sorted((by * (k.nominal + lo), by * (k.nominal + up)))
        nominal += by * k.nominal
        low += ends[0]
        high += ends[1]
        mean += (ends[0] + ends[1]) / 2
        # ``times`` separate pieces of one size vary each on their own
        n = abs(k.times)
        spread = (up - lo) / 6
        own = spread ** 2 * (n if n == int(n) and n >= 1 else n * n)
        var += own
        parts.append((name, own))
    sigma = math.sqrt(var)
    shares = sorted(((n, v / var) for n, v in parts if v > 0),
                    key=lambda p: -p[1]) if var > 0 else []
    out = Result(nominal, (low, high), (mean - 3 * sigma, mean + 3 * sigma),
                 shares, loose=loose, low=stack.low, high=stack.high)
    if stack.low is not None or stack.high is not None:
        def inside(a, b):
            return ((stack.low is None or a >= stack.low - 1e-9)
                    and (stack.high is None or b <= stack.high + 1e-9))
        out.worst_ok = inside(low, high)
        out.likely_ok = inside(*out.likely)
        out.missed = 0.0 if out.worst_ok else _outside(
            mean, sigma, stack.low, stack.high)
    return out


def stacks_of(document) -> List[Stack]:
    return [Stack.from_dict(d) for d in
            getattr(document, "stackups", None) or []]


def keep(document, stack: Stack, was: str = "") -> None:
    """The stack saved with the document, in place of the one it was."""
    rows = [dict(d) for d in document.stackups]
    at = next((i for i, d in enumerate(rows)
               if d.get("name") == (was or stack.name)), None)
    if at is None:
        rows.append(stack.to_dict())
    else:
        rows[at] = stack.to_dict()
    document.stackups = rows


def drop(document, name: str) -> None:
    document.stackups = [d for d in document.stackups
                         if d.get("name") != name]
