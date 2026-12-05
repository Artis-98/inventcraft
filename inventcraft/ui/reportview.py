"""A report laid out to read: the column aligned text the tools write
(a cut list, a bend table, welds, a check) shown as tables with a heading
row, headings for its sections, and OK, WARN and FAIL in colour.  The
text itself is kept as it was, for Copy, Save and the agent.
"""
from __future__ import annotations

import html
import re
from typing import List, Optional

from PySide6 import QtWidgets

from .theme import C

_SPLIT = re.compile(r"\s{2,}")
_NUMBER = re.compile(r"[-+]?[\d.,]+\s*(°|mm|%|x|kg|g)?")
MARKS = {"OK": "ok", "PASS": "ok", "WARN": "warn", "NOTE": "text_dim",
         "FAIL": "error", "FAULT": "error"}


def _cells(line: str) -> List[str]:
    return [c for c in _SPLIT.split(line.strip()) if c]


def _is_header(cells: List[str]) -> bool:
    """A table's first row names its columns: no numbers in it, and not
    a status line."""
    return (cells[0].upper() not in MARKS
            and not any(re.search(r"\d", c) for c in cells))


def _heading(line: str) -> bool:
    s = line.strip()
    if not s or len(s) > 70:
        return False
    word = s.split()[0]
    return s.endswith(":") or (len(word) >= 3 and word.isupper()
                               and word.isalpha() and len(_cells(s)) < 4)


def _numeric(run: List[List[str]], col: int) -> bool:
    """Whether a column's values are mostly numbers, to set them right."""
    got = [r[col].strip() for r in run[1:] if col < len(r)]
    nums = [g for g in got if _NUMBER.fullmatch(g)]
    return bool(got) and len(nums) * 2 > len(got)


def _cell(text: str, head: bool = False, right: bool = False,
          span: int = 1) -> str:
    key = MARKS.get(text.strip().upper())
    body = html.escape(text)
    if key and not head:
        body = "<b style='color:%s'>%s</b>" % (getattr(C, key), body)
    tag = "th" if head else "td"
    attrs = (" align='right'" if right else
             " align='left'" if head else "") + (
        " colspan='%d'" % span if span > 1 else "")
    return "<%s%s>%s</%s>" % (tag, attrs, body, tag)


def to_html(text: str, colours: Optional[dict] = None) -> str:
    """The report's text laid out: runs of two or more lines in columns
    become a table, a line of capitals or ending in a colon a heading,
    anything else a paragraph.  ``colours`` border, dim and shade, to
    suit the window it is shown in."""
    colours = colours or {"border": C.border, "dim": C.text_dim,
                          "shade": C.panel_alt}
    lines = text.splitlines()
    out = ["<style>table{border-collapse:collapse;margin:2px 0 8px 0;}"
           "th{padding:3px 12px 3px 4px;"
           "border-bottom:1px solid %s;color:%s;}"
           "td{padding:2px 12px 2px 4px;}"
           "h4{margin:8px 0 2px 0;}p{margin:2px 0;}</style>"
           % (colours["border"], colours["dim"])]
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        run: List[List[str]] = []
        j = i
        while j < len(lines) and len(_cells(lines[j])) >= 2 \
                and not (run and _heading(lines[j])
                         and _is_header(_cells(lines[j]))
                         and len(_cells(lines[j])) < len(run[0])):
            run.append(_cells(lines[j]))
            j += 1
        if len(run) >= 2 or (run and run[0][0].upper() in MARKS):
            width = max(len(r) for r in run)
            right = [_numeric(run, col) for col in range(width)]
            rows = []
            for k, cells in enumerate(run):
                head = k == 0 and len(run) > 1 and _is_header(cells)
                tds = []
                for n, c in enumerate(cells):
                    last = n == len(cells) - 1
                    span = width - len(cells) + 1 if last else 1
                    tds.append(_cell(c, head, right[n] and span == 1,
                                     span))
                shade = "" if head or k % 2 else \
                    " style='background:%s'" % colours["shade"]
                rows.append("<tr%s>%s</tr>" % (shade, "".join(tds)))
            out.append("<table>%s</table>" % "".join(rows))
            i = j
            continue
        if _heading(line):
            out.append("<h4>%s</h4>" % html.escape(line.strip().rstrip(":")))
        else:
            out.append("<p>%s</p>" % html.escape(line.strip()))
        i += 1
    return "".join(out)


class ReportView(QtWidgets.QTextBrowser):
    """Shows a report's text laid out, and gives the text back as it
    was: ``setPlainText`` and ``toPlainText`` keep the original."""

    def __init__(self, text: str = "", parent: Optional[QtWidgets.QWidget]
                 = None):
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self._text = ""
        self.setPlainText(text)

    def _colours(self) -> dict:
        pal = self.palette()
        base, ink = pal.base().color(), pal.text().color()

        def mix(t: float) -> str:
            return "#%02x%02x%02x" % tuple(
                int(round(getattr(base, k)() * (1 - t)
                          + getattr(ink, k)() * t))
                for k in ("red", "green", "blue"))
        return {"border": mix(0.3), "dim": mix(0.6), "shade": mix(0.07)}

    def setPlainText(self, text: str) -> None:            # noqa: N802
        self._text = text or ""
        self.setHtml(to_html(self._text, self._colours()))

    def appendPlainText(self, text: str) -> None:         # noqa: N802
        self.setPlainText((self._text + "\n" if self._text else "") + text)

    def toPlainText(self) -> str:                          # noqa: N802
        return self._text
