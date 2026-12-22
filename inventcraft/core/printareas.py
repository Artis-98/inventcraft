"""Print settings kept in the model: what a solid is to the slicer.

A solid of a part is normally plastic.  It can instead be an area the
slicer reads: where the infill is denser, where no support may go, where
some must, or what is cut away while slicing.  Such a solid is modelled
like any other, so it follows the part, but it is not of the part: it is
not in its mass, its STEP or STL, or its drawings.  The 3MF carries it, as
Bambu Studio, OrcaSlicer and the slicers made from them keep theirs.

A solid that is plastic can have an infill and walls of its own as well.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

PART, INFILL, BLOCKER, ENFORCER, CUTOUT = (
    "", "infill", "blocker", "enforcer", "cutout")

KINDS = ((PART, "Part"), (INFILL, "Infill area"),
         (BLOCKER, "Support blocker"), (ENFORCER, "Support enforcer"),
         (CUTOUT, "Cut-out"))

COLOURS = {INFILL: "#3f9be0", BLOCKER: "#d9433b", ENFORCER: "#4caf50",
           CUTOUT: "#8a8f98"}

# as the slicers' files name them
SUBTYPES = {PART: "normal_part", INFILL: "modifier_part",
            BLOCKER: "support_blocker", ENFORCER: "support_enforcer",
            CUTOUT: "negative_part"}

PATTERNS = ("grid", "gyroid", "cubic", "honeycomb", "3dhoneycomb",
            "triangles", "tri-hexagon", "line", "concentric",
            "adaptivecubic", "lightning")


def clean(given: Dict[str, Any]) -> Dict[str, Any]:
    """One solid's settings, checked; {} when there are none."""
    unknown = set(given) - {"as", "infill", "walls", "pattern"}
    if unknown:
        raise ValueError("print settings are as, infill, walls and pattern, "
                         "not %s" % ", ".join(sorted(unknown)))
    out: Dict[str, Any] = {}
    kind = str(given.get("as") or "").strip().lower()
    kind = PART if kind == "part" else kind
    if kind not in dict(KINDS):
        raise ValueError("a solid prints as part, infill, blocker, enforcer "
                         "or cutout, not %r" % kind)
    if kind:
        out["as"] = kind
    if kind in (BLOCKER, ENFORCER, CUTOUT):
        return out                      # there is nothing more to say of it
    for key, most, what in (("infill", 100, "infill is a percentage, 0 to "
                             "100"), ("walls", 50, "walls is a count")):
        text = str(given.get(key) if given.get(key) is not None
                   else "").strip().rstrip("%").strip()
        if not text:
            continue
        try:
            value = int(round(float(text.replace(",", "."))))
        except ValueError:
            raise ValueError("%s, not %r" % (what, given[key])) from None
        if not 0 <= value <= most:
            raise ValueError("%s, not %r" % (what, given[key]))
        out[key] = value
    pattern = str(given.get("pattern") or "").strip().lower()
    if pattern:
        if pattern not in PATTERNS:
            raise ValueError("no infill pattern %r: %s" % (
                pattern, ", ".join(PATTERNS)))
        out["pattern"] = pattern
    return out


def slicer_keys(settings: Dict[str, Any]) -> List[Tuple[str, str]]:
    """The settings as the slicer's own keys."""
    out = []
    if "infill" in settings:
        out.append(("sparse_infill_density", "%d%%" % settings["infill"]))
    if "pattern" in settings:
        out.append(("sparse_infill_pattern", settings["pattern"]))
    if "walls" in settings:
        out.append(("wall_loops", "%d" % settings["walls"]))
    return out


def text(settings: Dict[str, Any]) -> str:
    """One line for the tree: "Infill area, 40 %"."""
    bits = []
    if settings.get("as"):
        bits.append(dict(KINDS)[settings["as"]])
    if "infill" in settings:
        bits.append("%d %%" % settings["infill"] if settings.get("as")
                    else "infill %d %%" % settings["infill"])
    if "walls" in settings:
        bits.append("%d wall%s" % (settings["walls"],
                                   "" if settings["walls"] == 1 else "s"))
    if "pattern" in settings:
        bits.append(settings["pattern"])
    return ", ".join(bits)
