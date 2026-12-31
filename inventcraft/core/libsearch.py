"""Finding a library part by what it has to do, and your own parts in it.

``search("a bearing for a 25 mm shaft under 40 mm OD")`` reads the
sentence for what kind of part it is and the sizes it has to meet, and
gives back every size in the library that meets them, best first: the
bore that fits the shaft, an outside under 40.

The words it reads:

    the kind        bearing, screw, bolt, nut, washer, pin, circlip,
                    motor, pulley, lead screw, extrusion, O-ring, spring,
                    board, Arduino, Raspberry, ESP32, OLED, beam, tube
    M8, NEMA 17     a size by its name
    for a 25 shaft, bore 25, 25 ID, inside 25
                    what goes through it
    40 OD, outside 40, outer 40
                    how big it is outside
    30 long, length 30, x 30
                    how long
    20 teeth, 20T   a pulley's teeth
    8 wide, width 8 how wide
    under, below, less than, at most, max, up to
                    the next number is the most it can be
    over, above, at least, min, more than
                    the next number is the least

Part families (families.py) are found by the words of their names, the
values of their columns, "cylinder bore 32 stroke 100", and their order
numbers.

Your own parts are in it as well: ``promote`` files one of your parts in
a library folder of yours with a category and words to find it by, kept
in that folder's library.json, and ``search`` looks there too.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import families as tables
from . import standard_parts as sp

# what a word says the part is: words, and the families' kinds or ids or
# category stems they mean
KINDS: Sequence[Tuple[Tuple[str, ...], Tuple[str, ...]]] = (
    (("bearing",), ("bearing",)),
    (("screw", "bolt", "cap screw"), ("hex_bolt", "socket_head", "countersunk",
                                      "dome", "pan", "cheese", "set_screw",
                                      "shoulder", "square_bolt")),
    (("nut",), ("nut", "lock_nut", "square_nut", "cap_nut", "lead-nut")),
    (("washer",), ("washer",)),
    (("pin", "dowel"), ("pin", "taper_pin", "spring_pin", "headed_pin")),
    (("circlip", "retaining ring", "snap ring"), ("ring_external",
                                                 "ring_internal")),
    (("motor", "stepper", "nema"), ("nema-motor",)),
    (("pulley", "gt2", "belt"), ("gt2-pulley",)),
    (("lead screw", "leadscrew", "acme", "trapezoidal", "tr8"),
     ("lead-screw", "lead-nut")),
    (("v-wheel", "v wheel", "v-slot wheel", "v slot wheel", "slot wheel"),
     ("v-wheel",)),
    (("heat set insert", "heat-set insert", "heat insert", "brass insert",
      "threaded insert", "melt-in insert"), ("heat-insert",)),
    (("t-nut", "t nut", "slot nut", "tee nut", "drop-in nut"), ("t-nut",)),
    (("corner bracket", "angle bracket", "bracket"), ("corner-bracket",)),
    (("end cap", "extrusion cap"), ("end-cap",)),
    (("joining plate", "joiner plate", "flat plate", "t plate", "l plate"),
     ("joining-plate",)),
    (("gusset", "corner plate"), ("extrusion-gusset",)),
    (("hinge", "hinge leaf"), ("hinge-leaf",)),
    (("levelling foot", "leveling foot", "foot", "feet"),
     ("levelling-foot",)),
    (("eccentric spacer", "eccentric nut", "eccentric"),
     ("eccentric-spacer",)),
    (("smooth idler", "smooth belt idler"), ("belt-idler",)),
    (("idler", "belt idler"), ("belt-idler", "gt2-pulley")),
    (("linear rail", "linear guide", "mgn", "mgn7", "mgn9", "mgn12",
      "mgn15"), ("linear-rail",)),
    (("carriage", "linear block", "mgn7c", "mgn7h", "mgn9c", "mgn9h",
      "mgn12c", "mgn12h", "mgn15c", "mgn15h"), ("rail-carriage",)),
    (("smooth rod", "linear rod", "ground rod", "linear shaft"),
     ("smooth-rod",)),
    (("linear bearing", "ball bushing", "linear ball bearing", "lm6uu",
      "lm8uu", "lm10uu", "lm12uu"), ("ball-bushing",)),
    (("camera", "dslr", "mirrorless", "camera stand-in"), ("camera",)),
    (("load", "load stand-in", "weight stand-in", "dead weight"),
     ("load",)),
    (("extrusion", "2020", "3030", "4040", "v-slot", "t-slot"),
     ("slot-extrusion",)),
    (("o-ring", "oring", "o ring", "seal"), ("o-ring",)),
    (("spring",), ("compression-spring",)),
    (("board", "arduino", "raspberry", "esp32", "oled", "pcb"), ("board",)),
    (("beam", "profile", "channel", "angle", "tube", "pipe", "rhs", "shs",
      "chs", "flat bar"), ("profile",)),
)

# what these words name is that and nothing the words in them mean
WHOLE = (("v-wheel",), ("t-nut",), ("heat-insert",), ("corner-bracket",),
         ("end-cap",), ("joining-plate",), ("extrusion-gusset",),
         ("hinge-leaf",), ("levelling-foot",), ("eccentric-spacer",),
         ("belt-idler",), ("belt-idler", "gt2-pulley"), ("linear-rail",), ("rail-carriage",),
         ("smooth-rod",), ("ball-bushing",), ("camera",), ("load",))

# the sizes people mean when they do not say: the plain hex nut, the
# socket head cap screw, the hex bolt and set screw, the plain washer
COMMON = ("iso-4032", "iso-4762", "iso-4017", "iso-4014", "iso-7089",
          "iso-4026", "iso-2338", "din-471", "din-472",
          "iso-15-deep-groove-2z")

# which column of a family says what goes through it, and how big outside
INNER = {"bearing": "d", "gt2-pulley": "bore", "o-ring": "id",
         "lead-nut": "d", "lead-screw": "d", "nut": "d", "lock_nut": "d",
         "square_nut": "d", "cap_nut": "d", "washer": "d1",
         "compression-spring": "od"}
OUTER = {"bearing": "D", "gt2-pulley": "teeth", "o-ring": "id",
         "compression-spring": "od", "washer": "d2",
         "nema-motor": "a", "slot-extrusion": "a"}
WIDTH = {"bearing": "B", "gt2-pulley": "width"}

# words that say nothing about which part
STOP = {"for", "the", "and", "with", "under", "over", "below", "above",
        "long", "length", "wide", "width", "bore", "inside", "outside",
        "outer", "inner", "less", "than", "more", "least", "most", "max",
        "min", "maximum", "minimum", "into", "that", "fits", "fit", "one",
        "shaft", "rod", "axle", "hole", "teeth", "thick"}

_NUM = r"(\d+(?:[.,]\d+)?)"
_UNIT = r"\s*(?:mm)?"


@dataclass
class Want:
    """What a sentence asks for."""

    kinds: List[str] = field(default_factory=list)
    words: List[str] = field(default_factory=list)
    size: str = ""
    # column role -> (low, high); exact is low == high
    limits: Dict[str, Tuple[float, float]] = field(default_factory=dict)
    length: Optional[Tuple[float, float]] = None


@dataclass
class Hit:
    spec: Dict[str, Any]
    description: str
    family: str
    category: str
    why: str = ""
    score: float = 0.0
    path: str = ""                  # your own part's file, when it is one


def _num(text: str) -> float:
    return float(text.replace(",", "."))


def _bound(before: str, value: float, loose: float = 0.0
           ) -> Tuple[float, float]:
    before = before.lower()
    if re.search(r"(under|below|less than|at most|max(imum)?|up to|<|"
                 r"no more than|smaller than)\s*$", before):
        return (0.0, value)
    if re.search(r"(over|above|at least|min(imum)?|more than|>|"
                 r"bigger than|larger than)\s*$", before):
        return (value, float("inf"))
    return (value - loose, value + loose)


def read(text: str) -> Want:
    """What a sentence asks for: the kind of part, a size, and limits."""
    want = Want()
    low = " " + text.lower().replace("ø", " ").replace("⌀", " ") + " "
    # a slot nut is not a nut, nor a V-slot wheel a length of V-slot
    named = low
    for words, kinds in KINDS:
        if kinds in WHOLE:
            for w in words:
                if re.search(r"\b%s\b" % re.escape(w), low):
                    want.kinds += [k for k in kinds if k not in want.kinds]
                    named = " "
    for words, kinds in KINDS:
        if any(re.search(r"\b%s\b" % re.escape(w), named) for w in words):
            for k in kinds:
                if k not in want.kinds:
                    want.kinds.append(k)
    m = re.search(r"\bnema\s*(\d+)\b", low)
    if m:
        want.size = "NEMA %s" % m.group(1)
    m = re.search(r"\b(m\d+(?:\.\d+)?)(?:\s*x\s*%s)?\b" % _NUM, low)
    if m and not want.size:
        want.size = m.group(1).upper()
        if m.group(2):
            v = _num(m.group(2))
            want.length = (v, v)
    m = re.search(r"\b(\d{1,3})\s*(?:t\b|teeth)", low)
    if m:
        v = float(m.group(1))
        want.limits["teeth"] = (v, v)

    def take(pattern: str, role: str, loose: float = 0.0) -> None:
        for m in re.finditer(pattern, low):
            before = low[max(0, m.start() - 16):m.start()]
            value = _num(m.group("n"))
            want.limits[role] = _bound(before, value, loose)

    # what goes through it
    take(r"(?:for an?|fits?(?: an?)?|on an?)\s+(?P<n>%s)%s\s*(?:shaft|"
         r"rod|bolt|axle)" % (_NUM, _UNIT), "inner")
    take(r"(?P<n>%s)%s\s*(?:shaft|rod|axle)" % (_NUM, _UNIT), "inner")
    take(r"(?:bore|id|inner|inside|inside diameter|hole)\s*(?:of\s*)?"
         r"(?P<n>%s)" % _NUM, "inner")
    take(r"(?P<n>%s)%s\s*(?:bore|id\b|inside|inner)" % (_NUM, _UNIT),
         "inner")
    # how big outside
    take(r"(?P<n>%s)%s\s*(?:od|outside|outer|across|square|frame)\b"
         % (_NUM, _UNIT), "outer")
    take(r"\b(?:od|outside|outer|outside diameter)\s*(?:of\s*)?"
         r"(?P<n>%s)" % _NUM, "outer")
    # how wide
    take(r"(?P<n>%s)%s\s*(?:wide|width|thick)\b" % (_NUM, _UNIT), "width")
    take(r"(?:wide|width|thick(?:ness)?)\s*(?:of\s*)?(?P<n>%s)" % _NUM,
         "width")
    # how long
    for m in re.finditer(r"(?P<n>%s)%s\s*(?:long|length)\b|(?:length|long)"
                         r"\s*(?:of\s*)?(?P<m>%s)" % (_NUM, _UNIT, _NUM),
                         low):
        before = low[max(0, m.start() - 16):m.start()]
        value = _num(m.group("n") or m.group("m"))
        want.length = _bound(before, value)
    # "under 40 mm OD": the bound word is before the number
    for m in re.finditer(r"(?P<w>under|below|less than|at most|max|up to|"
                         r"over|above|at least|min|more than)\s+(?P<n>%s)"
                         r"%s\s*(?P<r>od|outside|outer|wide|long|bore|id)\b"
                         % (_NUM, _UNIT), low):
        role = {"od": "outer", "outside": "outer", "outer": "outer",
                "wide": "width", "long": "length", "bore": "inner",
                "id": "inner"}[m.group("r")]
        bound = _bound(m.group("w") + " ", _num(m.group("n")))
        if role == "length":
            want.length = bound
        else:
            want.limits[role] = bound
    want.words = [w for w in re.findall(r"[a-z][a-z0-9-]+", low)
                  if len(w) > 2 and w not in STOP]
    return want


def _names(low: str, size: str) -> bool:
    """Whether a sentence, lower-cased and spaced, names a size: the
    whole name ("m5", "2020"), a number of three figures or more in it
    ("608" in "E2.608-2Z"), or every word of a name of words ("Raspberry
    Pi 4")."""
    whole = " ".join(re.sub(r"[^a-z0-9.]+", " ", size.lower()).split())
    if not whole:
        return False
    if re.search(r"[a-z]|\d{3}", whole) and " %s " % whole in low:
        return True
    tokens = re.split(r"[^a-z0-9]+", size.lower())
    if any(re.fullmatch(r"\d{3,}", t) and " %s " % t in low
           for t in tokens):
        return True
    words = [t for t in tokens if re.fullmatch(r"[a-z]{2,}", t)]
    if tokens[0][:1].isdigit():
        # "20T 5 mm 10 wide" is its numbers; "mm" and "wide" are anyone's
        return False
    return len(words) >= 2 and all(" %s " % w in low for w in words)


def _matches_kind(fam: sp.Family, kinds: Sequence[str]) -> bool:
    if not kinds:
        return True
    return fam.kind in kinds or fam.id in kinds or (
        "profile" in kinds and fam.kind == sp.PROFILE)


def _column(fam: sp.Family, role: str) -> str:
    table = {"inner": INNER, "outer": OUTER, "width": WIDTH}.get(role, {})
    for key in (fam.id, fam.kind):
        if key in table and table[key] in fam.columns:
            return table[key]
    if role == "inner" and "d" in fam.columns:
        return "d"
    if role == "teeth" and "teeth" in fam.columns:
        return "teeth"
    return ""


def _within(value: float, bound: Tuple[float, float], loose: float) -> bool:
    lo, hi = bound
    if lo == hi:
        return abs(value - lo) <= max(loose, 1e-6)
    return lo - 1e-6 <= value <= hi + 1e-6


# which column of a part family a need is about, by its name or its label
_ROLES = {"inner": ("bore", "shaft", "shaft diameter", "diameter",
                    "rod thread"),
          "outer": ("outside", "outside diameter", "body width",
                    "body diameter", "tube diameter"),
          "width": ("width",), "teeth": ("teeth",), "length": ("length",)}


def _family_column(fam: Any, role: str) -> str:
    """The column of a part family that says how big it is there."""
    names = {c: (c.lower(), fam.label(c).lower())
             for c in [f.name for f in fam.free] + fam.columns
             if not c.startswith((tables.ON, tables.PROP))}
    return next((c for word in _ROLES.get(role, ()) for c, said
                 in names.items() if word in said), "")


def _family_fits(fam: Any, row: Dict[str, Any], column: str, role: str,
                 bound: Tuple[float, float], values: Dict[str, float]
                 ) -> bool:
    """Whether a size does what is needed of one column; a free value is
    set to it."""
    free = next((f for f in fam.free if f.name == column), None)
    if free is not None:
        least, most = free.limits(row)
        if bound[0] > most + 1e-6 or bound[1] < least - 1e-6:
            return False
        if column not in values and bound[0] > least:
            values[column] = min(most, least + free.step * math.ceil(
                (bound[0] - least) / free.step - 1e-9)) \
                if free.step else bound[0]
        return True
    value = row.get(column)
    if isinstance(value, str):          # a thread, M10x1.25, or 17 to 22
        m = re.fullmatch(r"\D*?%s\s*(?:to|-)\s*%s\D*" % (_NUM, _NUM),
                         value.lower())
        if m:
            return _num(m.group(1)) <= bound[1] + 1e-6 \
                and _num(m.group(2)) >= bound[0] - 1e-6
        m = re.match("m" + _NUM, value.lower())
        value = _num(m.group(1)) if m else None
    return isinstance(value, float) \
        and _within(value, bound, 0.05 if role == "inner" else 0.0)


def _family_hits(text: str, want: Want) -> List[Hit]:
    """The sizes of part families that the words ask for: an order number
    by itself, or the family by a word of its name with the values of its
    columns, "cylinder bore 32 stroke 100 foot"."""
    low = " ".join(text.lower().split())
    bare = " %s " % re.sub(r"[^\w.]+", " ", low)
    tokens = set(bare.split())
    # a plain "bearing" is the ball bearing before it is a linear one
    plain = {w for words, kinds in KINDS for w in words
             if set(kinds) & set(want.kinds)}
    out: List[Hit] = []
    for listed in sp.part_families():
        fam = listed.table
        about = " ".join((fam.name, fam.standard, fam.category, fam.keywords,
                          fam.id)).lower()
        words = set(re.findall(r"\w+", about))
        named = [w for w in want.words if w in words or any(
            v.startswith(w) or (len(v) > 3 and w.startswith(v))
            for v in words)]
        # "ISO 15552" is that standard and not the next one
        standard = [n for n in re.findall(r"\d{3,}", low)
                    if n in re.findall(r"\d+", fam.standard + " " + fam.id)]
        order = fam.order_column()
        ordered = []
        for row in fam.rows if order else ():
            number = str(row[order]).lower()
            squeezed = " %s " % re.sub(r"[^\w.]+", " ", number)
            if number and len(number) > 2 and (
                    low == number or squeezed in bare):
                ordered.append(row["size"])
        if not named and not ordered:
            continue
        # "bore 32" and "32 mm bore": what a column has to be
        asked: Dict[str, float] = {}
        for column in [f.name for f in fam.free] + fam.columns:
            if column.startswith((tables.ON, tables.PROP)):
                continue
            # by its label, "body length 200", or by the column's own name
            name = "(?:%s)" % "|".join(re.escape(n.lower()) for n in {
                column, fam.label(column)})
            m = re.search(r"\b%s\s*(?:of\s*)?%s" % (name, _NUM), low) \
                or re.search(r"%s%s\s*%s\b" % (_NUM, _UNIT, name), low)
            if m:
                asked[column] = _num(m.group(1))
        frees = {f.name: f for f in fam.free}
        # "for a 25 mm shaft under 50 OD", as of any other part; what is
        # asked of a column by its name is settled there
        needs = {role: (bound, _family_column(fam, role))
                 for role, bound in want.limits.items()}
        long = _family_column(fam, "length")
        if want.length and long in frees:
            needs["length"] = (want.length, long)
        if not ordered and any(not column and role != "width" for
                               role, (_b, column) in needs.items()):
            continue
        # another kind of part than the one asked for comes after it, and
        # a word that is only one to find it by does not lift it
        title = set(re.findall(r"\w+", ("%s %s" % (fam.name, fam.id)).lower()))
        score_named = 10.0 * len(named) if not want.kinds else 10.0 * sum(
            any(v.startswith(w) for v in title) for w in named) - 3.0
        for row in fam.rows:
            if ordered and row["size"] not in ordered:
                continue
            if any(k in row and k not in frees and row[k] != v
                   and not (isinstance(row[k], str) and _family_fits(
                       fam, row, k, "", (v, v), {}))
                   for k, v in asked.items()):
                continue
            values, fits, why = {}, True, []
            for free in fam.free:
                if free.name in asked:
                    least, most = free.limits(row)
                    value = asked[free.name]
                    if free.step and least <= value <= most:
                        # the next one there is, never a shorter one
                        value = min(most, least + free.step * math.ceil(
                            (value - least) / free.step - 1e-9))
                    fits = fits and least <= value <= most
                    values[free.name] = value
            if not ordered and not all(
                    _family_fits(fam, row, column, role, bound, values)
                    for role, (bound, column) in needs.items()
                    if column and column not in asked):
                continue
            if not fits:
                continue
            score = score_named + (100.0 if ordered else 0.0) \
                + (0.0 if want.kinds else 5.0 * len(asked)) \
                + 20.0 * len(standard)
            if named and plain.issuperset(named):
                score -= 5.0
            for column in fam.choices():
                value = row.get(column)
                if isinstance(value, str) and column != "size":
                    if value.lower() in tokens:
                        score += 5.0
                    why.append("%s %s" % (column, value))
                elif column in asked:
                    why.append("%s %g" % (column, value))
            # "25 mm" said of the shaft does not name the size again
            if not (want.kinds and needs) and (
                    _names(bare, str(row["size"]))
                    or str(row["size"]).lower() in tokens):
                score += 5.0
            if ordered:
                why.insert(0, "%s %s" % (order[len(tables.PROP):],
                                         row[order]))
            try:
                spec = sp.spec(fam.id, row["size"], values=values)
            except (KeyError, ValueError):
                continue
            out.append(Hit(spec, sp.description(spec), fam.id,
                           listed.category, ", ".join(why),
                           score - 0.01 * len(out)))
    return out


def search(text: str, limit: int = 30, own: Optional[Sequence[str]] = None
           ) -> List[Hit]:
    """Every library size that does what the sentence asks, best first."""
    want = read(text)
    hits: List[Hit] = []
    low = " %s " % re.sub(r"[^a-z0-9.]+", " ", text.lower())
    for fam in sp.families(fresh=True):
        if fam.table is not None:
            continue                    # by its own columns, below
        if not _matches_kind(fam, want.kinds):
            continue
        if not want.kinds and not want.size and not want.limits:
            continue
        # a size the sentence names by its own name, "2020", "Raspberry
        # Pi 4": that size of this family and no other
        named_rows = [str(r[0]) for r in fam.rows
                      if _names(low, str(r[0]))]
        # "20T 5 mm idler" names that one, not the plain "20T 5 mm" in it
        named_rows = [n for n in named_rows
                      if not any(n != o and n in o for o in named_rows)]
        for row in fam.rows:
            size = str(row[0])
            if named_rows and size not in named_rows:
                continue
            if want.size and size.upper() != want.size.upper() \
                    and not size.upper().startswith(want.size.upper() + " "):
                continue
            dims = {c: float(v) for c, v in zip(fam.columns, row[1:])
                    if isinstance(v, (int, float))}
            why, ok, closeness = [], True, 0.0
            for role, bound in want.limits.items():
                column = _column(fam, role)
                if not column or column not in dims:
                    if role in ("inner", "outer", "teeth"):
                        ok = False
                    continue
                value = dims[column]
                # "for a 25 shaft": a bearing's bore is the shaft
                loose = 0.05 if role == "inner" else 0.0
                if not _within(value, bound, loose):
                    ok = False
                    break
                why.append("%s %g" % (column, value))
                if bound[0] == bound[1]:
                    closeness += abs(value - bound[0])
                elif bound[1] != float("inf"):
                    closeness += value / max(bound[1], 1e-6)
            if not ok:
                continue
            length = 0.0
            if fam.needs_length:
                choices = fam.lengths_for(size)
                if want.length:
                    fit = [v for v in choices
                           if _within(v, want.length, 0.0)]
                    if not fit:
                        continue
                    length = fit[0] if want.length[0] == want.length[1] \
                        or want.length[1] == float("inf") else fit[-1]
                else:
                    length = fam.default_length_for(size) \
                        if hasattr(fam, "default_length_for") \
                        else fam.default_length
            spec = {"family": fam.id, "size": size}
            if fam.needs_length:
                spec["length"] = float(length)
            # a family named by the words outranks one only in the kind
            named = sum(1 for w in want.words
                        if w in fam.name.lower() or w in fam.id)
            score = 10.0 * named + (5.0 if fam.id in COMMON else 0.0) \
                - closeness - 0.01 * len(hits)
            hits.append(Hit(spec, sp.description(spec), fam.id,
                            fam.category, ", ".join(why), score))
    hits += _family_hits(text, want)
    for hit in _own_hits(want, own):
        hits.append(hit)
    hits.sort(key=lambda h: -h.score)
    return hits[:limit]


# ------------------------------------------------------------ your own

INDEX = "library.json"


def _index(folder: str) -> Dict[str, Any]:
    try:
        with open(os.path.join(folder, INDEX), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def shelf(category: str) -> str:
    """A category as folders inside a library folder and nowhere else: no
    "..", no "C:"."""
    return "/".join(p for p in (
        re.sub(r'[<>:"|?*]+', "-", part).strip(" .")
        for part in re.split(r"[\\/]", category or "")) if p) or "My Parts"


def promote(part_path: str, folder: str, category: str = "My Parts",
            keywords: str = "", description: str = "",
            copy: bool = True) -> str:
    """One of your parts filed in a library folder of yours: copied into
    the category's folder (unless it is in it already), and listed in the
    folder's library.json with the words to find it by and its ports.
    Returns the part's path in the library."""
    from .document import Document

    category = shelf(category)
    target_dir = os.path.join(folder, *category.split("/"))
    os.makedirs(target_dir, exist_ok=True)
    target = os.path.join(target_dir, os.path.basename(part_path))
    if copy and os.path.normcase(os.path.abspath(part_path)) \
            != os.path.normcase(os.path.abspath(target)):
        shutil.copy2(part_path, target)
    doc = Document.load(target)
    ports = [p.name for p in doc.ports]
    if not description:
        description = doc.properties.get("Description") or \
            os.path.splitext(os.path.basename(target))[0]
    index = _index(folder)
    parts = index.setdefault("parts", {})
    key = os.path.relpath(target, folder).replace(os.sep, "/")
    parts[key] = {"category": category, "keywords": keywords,
                  "description": description,
                  "part_number": doc.properties.get("Part Number", ""),
                  "ports": ports}
    with open(os.path.join(folder, INDEX), "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=1, sort_keys=True)
    return target


def list_family(folder: str, fam: Any, table: str) -> None:
    """A family filed in a library folder, written in its library.json
    beside the parts.  A version that knows no families reads past it."""
    index = _index(folder)
    key = os.path.relpath(table, folder).replace(os.sep, "/")
    index.setdefault("families", {})[key] = {
        "id": fam.id, "name": fam.name, "category": fam.category,
        "keywords": fam.keywords, "sizes": len(fam.rows)}
    with open(os.path.join(folder, INDEX), "w", encoding="utf-8") as fh:
        json.dump(index, fh, indent=1, sort_keys=True)


def own_parts(folders: Optional[Sequence[str]] = None
              ) -> List[Tuple[str, Dict[str, Any]]]:
    """Every promoted part in your library folders: (path, its entry)."""
    if folders is None:
        from . import prefs
        folders = list(prefs.prefs().library_folders)
    out = []
    for folder in folders:
        for key, entry in (_index(folder).get("parts") or {}).items():
            path = os.path.join(folder, *key.split("/"))
            if os.path.exists(path):
                out.append((path, dict(entry)))
    return out


def _own_hits(want: Want, folders) -> List[Hit]:
    out = []
    # filed as a part first and as a family since: it is found as that
    backbones = {os.path.normcase(fam.backbone) for fam in tables.library()}
    for path, entry in own_parts(folders):
        if os.path.normcase(os.path.abspath(path)) in backbones:
            continue
        text = " ".join(str(entry.get(k, "")) for k in
                        ("category", "keywords", "description",
                         "part_number")).lower() + " " + \
            os.path.basename(path).lower()
        named = sum(1 for w in want.words if w in text)
        if not named:
            continue
        out.append(Hit({"file": path}, entry.get("description") or
                       os.path.basename(path), "", entry.get("category", ""),
                       "your part: " + ", ".join(
                           w for w in want.words if w in text),
                       10.0 * named + 1.0, path))
    return out
