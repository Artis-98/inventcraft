"""Customize: the few values of a model anybody may change, as a panel.

A user parameter carries how it is asked for (Parameter.control): a slider
between two values, a number, a list of named choices, or yes and no.  The
panel is made of the ones that do.  In a model nobody set up, every user
parameter that is a plain number is offered, with limits guessed from the
value it has, so the panel is never empty for want of preparation.

A rule that builds its own form (rules.py) is for more than this: forms
that decide.  This is only data in the file, and runs nothing.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from .rules import Control

KINDS = ("slider", "number", "choice", "switch")
MOST_STEPS = 100000


def _plain(param: Any) -> Optional[float]:
    """The number a parameter is, when it is only that: one written in
    terms of others follows them, and a linked one is changed elsewhere."""
    if param.link_file:
        return None
    try:
        value = float(param.expression)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def name_of(param: Any) -> str:
    """Words for a parameter's name: wall_thickness is Wall thickness."""
    words = param.name.replace("_", " ").strip()
    return (words[:1].upper() + words[1:]) or param.name


def _round(value: float, up: bool) -> float:
    """To two digits, outwards."""
    if not value:
        return 0.0
    size = 10.0 ** (math.floor(math.log10(abs(value))) - 1)
    ticks = value / size
    return float("%.12g" % ((math.ceil(ticks - 1e-9) if up
                             else math.floor(ticks + 1e-9)) * size))


def guess(param: Any) -> Dict[str, Any]:
    """A control for a parameter nobody described: half to double."""
    value = _plain(param) or 0.0
    whole = param.unit in ("ul", "") and value == round(value)
    if whole:
        if value in (0.0, 1.0):
            return {"kind": "switch"} if value == 0.0 else {
                "kind": "slider", "low": 1.0, "high": 10.0, "step": 1.0}
        return {"kind": "slider", "step": 1.0,
                "low": min(1.0, value), "high": max(value * 2, 4.0)}
    if param.unit == "deg":
        return {"kind": "slider", "low": min(0.0, value), "step": 1.0,
                "high": next((a for a in (45.0, 90.0, 180.0)
                              if value <= a), 360.0)}
    if value == 0.0:
        return {"kind": "number"}
    low, high = sorted((_round(value / 2, value < 0),
                        _round(value * 2, value > 0)))
    span = high - low
    step = 10.0 ** math.floor(math.log10(span / 40.0))
    for times in (5.0, 2.0):
        if span / (step * times) >= 30:
            step *= times
            break
    return {"kind": "slider", "low": low, "high": high,
            "step": float("%.6g" % step)}


def check(control: Any) -> Dict[str, Any]:
    """A control as it is kept, or ValueError saying what is wrong with it.

    {label?, kind: slider | number | choice | switch, low?, high?, step?,
    options?: [value or [words, value]]}; the kind follows from the rest
    when it is left out.
    """
    if not isinstance(control, dict):
        raise ValueError("a control is {label?, kind?, low?, high?, step?, "
                         "options?}")
    extra = set(control) - {"label", "kind", "low", "high", "step",
                            "options"}
    if extra:
        raise ValueError("a control has no %s" % ", ".join(sorted(extra)))
    kind = control.get("kind") or (
        "choice" if control.get("options") is not None else
        "slider" if "low" in control and "high" in control else "number")
    if kind not in KINDS:
        raise ValueError("a control's kind is one of %s" % ", ".join(KINDS))
    out: Dict[str, Any] = {"kind": kind}
    label = str(control.get("label") or "").strip()
    if label:
        out["label"] = label[:80]
    if kind == "choice":
        options = []
        for one in control.get("options") or []:
            words, value = one if isinstance(one, (list, tuple)) \
                and len(one) == 2 else (None, one)
            value = _number(value, "an option")
            options.append([str(words or "%g" % value)[:60], value])
        if not options:
            raise ValueError("a choice needs options: [20, 30] or "
                             "[[\"Small\", 20], [\"Large\", 30]]")
        out["options"] = options
    elif kind in ("slider", "number"):
        for key in ("low", "high", "step"):
            if control.get(key) is not None:
                out[key] = _number(control[key], key)
        if kind == "slider" and not ("low" in out and "high" in out):
            raise ValueError("a slider needs low and high")
        if "low" in out and "high" in out and out["low"] >= out["high"]:
            raise ValueError("low has to be under high")
        if "step" in out and out["step"] <= 0:
            raise ValueError("step has to be more than 0")
        if kind == "slider" and (out["high"] - out["low"]) / out.get(
                "step", 1.0) > MOST_STEPS:
            raise ValueError("the step is too small for that range")
    return out


def _number(value: Any, what: str) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError("%s has to be a number, not %r" % (what, value))
    if not math.isfinite(value):
        raise ValueError("%s has to be a number" % what)
    return value


def candidates(document: Any) -> List[Any]:
    """The user parameters a panel can hold."""
    return [p for p in document.params if _plain(p) is not None]


def is_set_up(document: Any) -> bool:
    return any(p.control for p in candidates(document))


def controls(document: Any) -> List[Control]:
    """What the panel shows, in the order of the parameters."""
    ready = is_set_up(document)
    out = []
    for p in candidates(document):
        if ready and not p.control:
            continue
        c = p.control or guess(p)
        kind = c["kind"]
        options = c.get("options", [])
        out.append(Control(
            kind=kind, param=p.name, label=c.get("label") or name_of(p),
            low=c.get("low", 0.0 if kind == "slider" else -1e6),
            high=c.get("high", 1e6), step=c.get("step", 1.0),
            options=[words for words, _value in options],
            values=[value for _words, value in options],
            unit={"ul": "", "deg": "°"}.get(p.unit, p.unit),
            hint=p.comment, limited=True))
    return out
