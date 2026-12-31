"""What the sizes on a drawing are written in: millimetres, or inches.

Everything a drawing holds stays in millimetres whatever it is written in,
the texts read off the model as well: a hole's note, a hole table's rows,
a tolerance frame, a weld's size.  Only what is shown turns, here, on its
way to the sheet.  So one switch turns a whole drawing and back without a
digit lost, and a program that knows nothing of it shows the same drawing
in millimetres, with a title block that says so.
"""
from __future__ import annotations

import copy
import re
from typing import Callable, Dict, Optional

MM, INCH = "mm", "in"
UNITS = (MM, INCH)
PER_INCH = 25.4
# a decimal more or less of a millimetre is about two of an inch
MORE_PLACES = 2
NUDGE = 1e-9


def inches(style) -> bool:
    return getattr(style, "unit", MM) == INCH


def written(value: float, places: int, bare: bool = False) -> str:
    """A number to so many places; ``bare`` as ANSI has it, .500."""
    text = "%.*f" % (places, value)
    if float(text) == 0:
        text = text.lstrip("-")
    return bared(text) if bare else text


def bared(text: str) -> str:
    return re.sub(r"(?<![\d.])0(?=\.\d)", "", text)


def places_for(value: float, places: int) -> int:
    """As many places as it takes for a size not to read nothing."""
    while places < 6 and value and not float("%.*f" % (places, value)):
        places += 1
    return places


def length(mm: float, style, more: int = 0) -> str:
    """A length in millimetres as the sheet has it."""
    if not inches(style):
        return ("%.2f" % mm).rstrip("0").rstrip(".") or "0"
    # .0625 is .063, as a table of fractions has it, not .062
    value = mm / PER_INCH + (NUDGE if mm > 0 else -NUDGE if mm < 0 else 0.0)
    return written(value, places_for(value, style.places + more), style.bare)


def read_off(mm: float, style, more: int = 0) -> str:
    """A length that was written to two places of a millimetre: 4.76 was
    3/16 of an inch, so the note says .188 as a dimension beside it does."""
    near = round(mm / PER_INCH * 64.0) / 64.0 * PER_INCH
    return length(near if near and abs(near - mm) < 0.0051 else mm,
                  style, more)


# ------------------------------------------------- words read off the model

# what is no length in them: threads and fits (M8x1.25, H7, 1/4-20 UNC),
# how many (4x), angles
_WORDS = re.compile(
    r"(?P<keep>"
    r"\d+\s?-\s?\d+(?=\s*(?:UN|TPI))"
    r"|\d+(?:\s\d+)?/\d+(?:\s?-\s?\d+)?(?![\d.])"
    r"|(?!R\d)[A-Za-z#][A-Za-z]*\d[\w./-]*"
    r"|\d+\s?[x\u00d7](?![\w.])"
    r"|[-+\u00b1]?\d+(?:\.\d+)?\s?\u00b0)"
    r"|(?P<sign>[-+\u00b1])?(?P<number>\d+(?:\.\d+)?)")


def words(text: str, style) -> str:
    """The lengths in what was read off the model: 4x \u00d88 THRU."""
    if not inches(style):
        return text
    if text.startswith(("BEND  ", "POINT  ")):
        return _bends(text, style)

    def turned(found) -> str:
        if found.group("keep"):
            return found.group(0)
        number, sign = found.group("number"), found.group("sign") or ""
        if number == "0":
            return sign + number
        return sign + (length(float(number), style, 1) if sign
                       else read_off(float(number), style))
    return _WORDS.sub(turned, text)


def _bends(text: str, style) -> str:
    """A bend table: its lengths, kept in their columns, not its angles.
    A tube's has points and feeds as well."""
    out, tube = [], text.startswith("POINT")
    turning = False
    for line in text.split("\n"):
        turning = turning or line.startswith("BEND")
        cells = re.findall(r"\s*\S+", line)
        lengths = ((1,) if turning else (1, 2, 3)) if tube else (3, 4)
        for n in lengths:
            if n < len(cells) and re.fullmatch(r"\s*-?\d+(\.\d+)?",
                                               cells[n]):
                said = read_off(float(cells[n]), style)
                cells[n] = " " + said.rjust(len(cells[n]) - 1)
        out.append("".join(cells))
    return "\n".join(out)


# ----------------------------------------------------------------- symbols

SURFACE, FCF, WELD = "surface", "fcf", "weld"
_NUMBER = r"(?:\d+(?:[.,]\d+)?|[.,]\d+)"
# roughness in micrometres and the microinches a drawing in inches has
ROUGHNESS = {0.025: 1, 0.05: 2, 0.1: 4, 0.2: 8, 0.4: 16, 0.8: 32, 1.6: 63,
             3.2: 125, 6.3: 250, 12.5: 500, 25.0: 1000, 50.0: 2000}


def _value(text: str) -> float:
    return float(text.replace(",", "."))


def _rough(text: str, back: bool) -> str:
    value = _value(text)
    if back:
        near = min(ROUGHNESS, key=lambda um: abs(ROUGHNESS[um] - value))
        return "%g" % (near if ROUGHNESS[near] == value
                       else round(value * 0.0254, 4))
    near = min(ROUGHNESS, key=lambda um: abs(um - value))
    return "%g" % (ROUGHNESS[near] if abs(near - value) < 1e-9
                   else round(value / 0.0254, 1))


def _cell(kind: str, line: str, n: int) -> Optional[Callable]:
    """How a symbol's n-th cell is turned: (pattern, by what), or None for
    one that holds no length."""
    if kind == SURFACE:
        # value, method, lay, allowance, sampling length, second value
        return (r"(?<![\d.,N])%s" % _NUMBER if n in (0, 5) else
                r"(?<![\w.,])%s" % _NUMBER, n in (0, 5)) \
            if n in (0, 3, 4, 5) else None
    if kind == FCF:
        # each row: what it is, its tolerance, the datums
        if n != 1 or line.startswith(("above:", "below:")):
            return None
        return r"(?<![\d.,A-Za-z])%s" % _NUMBER, False
    if kind == WELD:
        # a5, 50, 3x50(100): how many is no length; then name=value
        cell = line.split("|")[n]
        if "/" in cell and "=" not in cell:
            return None
        if n in (1, 2, 5, 6) and "=" not in cell \
                or cell.startswith(("gap=", "gap2=")):
            return (r"(?<![\d.,])(?!\d+\s?[x\u00d7*]\s?\d)%s" % _NUMBER,
                    False)
    return None


def _turn(kind: str, text: str, style, back: bool) -> str:
    more = 1 if kind == FCF else 0

    def one(found) -> str:
        number = found.group(0)
        if back:
            return "%g" % round(_value(number) * PER_INCH, 5)
        if not _value(number):
            return number
        said = length(_value(number), style, more)
        head, _dot, tail = said.partition(".")
        # .010, not .0100: the last place only where it says something
        while more and len(tail) > style.places and tail.endswith("0"):
            tail = tail[:-1]
        return head + "." + tail if tail else head

    lines = []
    for line in text.split("\n"):
        cells = line.split("|")
        for n, cell in enumerate(cells):
            how = _cell(kind, line, n)
            if how is not None:
                pattern, rough = how
                cells[n] = re.sub(
                    pattern, (lambda m: _rough(m.group(0), back))
                    if rough else one, cell)
        lines.append("|".join(cells))
    return "\n".join(lines)


def symbol(kind: str, text: str, style) -> str:
    """A symbol's stored text as the sheet has it."""
    if not inches(style) or kind not in (SURFACE, FCF, WELD):
        return text
    return _turn(kind, text, style, False)


def typed(kind: str, text: str, style, was: str = "") -> str:
    """A symbol's text as typed on the sheet, to be stored.  A box left as
    it was keeps the very number it had (``was``, as stored)."""
    if not inches(style) or kind not in (SURFACE, FCF, WELD):
        return text
    kept: Dict[tuple, str] = {}
    for a, b in zip(symbol(kind, was, style).split("\n"), was.split("\n")):
        for n, (seen, stored) in enumerate(zip(a.split("|"), b.split("|"))):
            kept[n, seen] = stored
    out = []
    for line in text.split("\n"):
        turned = _turn(kind, line, style, True).split("|")
        out.append("|".join(kept.get((n, cell), turned[n])
                            for n, cell in enumerate(line.split("|"))))
    return "\n".join(out)


# ------------------------------------------------------ what a sheet shows

def text_of(note, style) -> str:
    """An annotation's text as the sheet has it.  Words somebody typed
    stand as they were typed; the ones read off the model turn."""
    if note.kind in (SURFACE, FCF, WELD):
        return symbol(note.kind, note.text, style)
    if note.text and note.read == note.text:
        return words(note.text, style)
    return note.text


def shown(note, style):
    """The annotation to draw: itself, or a copy with its text turned."""
    said = text_of(note, style)
    if said == note.text:
        return note
    out = copy.copy(note)
    out.text = said
    return out


def own_words(doc) -> int:
    """How many annotations say a size somebody typed, which no switch
    turns: somebody has to look at them."""
    from .drawing import DIMENSIONS, LEADER, NOTE
    return sum(1 for s in doc.sheets for n in s.annotations
               if n.text and n.read != n.text and (
                   n.kind in DIMENSIONS and re.search(r"\d", n.text)
                   or n.kind in (LEADER, NOTE) and re.search(
                       "[\u00d8\u2300]\\s?[\\d.]|\\bR\\d|DEPTH|\\d\\s?mm\\b"
                       "|^BEND  DIR|^POINT  ", n.text)))


def set_unit(doc, unit: str) -> bool:
    """The whole drawing written in millimetres or in inches."""
    if unit not in UNITS:
        raise ValueError("a drawing is written in mm or in")
    # an inch template of 0.6.9 or before left "in" here, over millimetres
    doc.units = MM
    if unit == doc.size_unit:
        return False
    more = MORE_PLACES if unit == INCH else -MORE_PLACES
    from .drawing import ANGULAR, DIMENSIONS
    for sheet in doc.sheets:
        for note in sheet.annotations:
            if note.kind in DIMENSIONS and note.kind != ANGULAR \
                    and note.precision >= 0:
                note.precision = max(0, min(6, note.precision + more))
    style = doc.styles.get("dimension")
    if style is not None and style.second == unit:
        # the other one in the brackets now: 4.000 [101.6 mm]
        style.second = doc.size_unit
        style.second_places = max(0, min(6, style.second_places - more + (
            1 if unit == INCH else -1)))
    doc.size_unit = unit
    doc.modified = True
    doc.sync_units()
    return True
