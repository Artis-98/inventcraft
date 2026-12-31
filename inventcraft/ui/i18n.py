"""The window in another language, simply.

Not a Qt translation of every string in the code, which would mean
wrapping thousands of them one by one, but a table of what is shown:
English text in, the language's text out, put on each button, label,
menu, tab and tooltip as it comes on screen. Whatever the table has not
got stays in English, so a language can be added to bit by bit and a
missing line never breaks anything.

The tables are ``assets/lang/<code>.json``:

    {"name": "Deutsch", "strings": {"Save": "Speichern", ...}}

A table entry matches the text as shown, or the text without its menu
accelerator (``&``), its shortcut (after a tab) and a trailing ``...``,
``:`` or ``…``, which are put back on the translation. A tooltip of
several paragraphs is looked up whole and then paragraph by paragraph.

A message with a number or a name in it is matched by its format string,
the way the code writes it: ``"Rebuilt %d feature(s) in %.0f ms"`` in the
table matches "Rebuilt 3 feature(s) in 12 ms" on screen, and the values
go into the translation's own ``%d`` and ``%.0f`` in the same order. A
value that is itself in the table, such as a feature type, is translated
too.

A line of several facts, "10 · 2 profiles · Join", is looked up fact by
fact, so the code writes it in English and never puts a language together
itself.

Qt's own words (OK, Cancel, the file dialogs) come from Qt's translation
for the language when Qt ships one.

``INVENTCRAFT_LANGUAGE`` overrides the preference, and ``INVENTCRAFT_I18N_RECORD`` set
to a file name writes every text that was shown without a translation to
it at exit, which is how a table is filled in.
"""
from __future__ import annotations

import atexit
import json
import os
import re
from typing import Dict, List, Optional, Pattern, Set, Tuple

from PySide6 import QtCore, QtGui, QtWidgets

ENGLISH = "en"
_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "assets", "lang")

_code = ENGLISH
_table: Dict[str, str] = {}
_reverse: Dict[str, str] = {}
# the table's format strings, as (pattern, translation), most specific
# first, and what each text that needed them came to
_templates: List[Tuple[Pattern, str]] = []
_filled: Dict[str, Optional[str]] = {}
_misses: Optional[Set[str]] = None
_filter = None
_qt_translator = None

# The font for letters the window's own has not got.  Left to itself Qt
# drew Korean on Windows in Arial Unicode MS, not in the font every Korean
# window is in.  One that is not installed changes nothing.
_LETTERS = {"ko": ("Malgun Gothic", "Apple SD Gothic Neo",
                   "Noto Sans CJK KR", "Noto Sans KR")}

# the end of a menu entry or a label that is not part of the words
_TAIL = re.compile(r"(\s*(?:\.\.\.|…|:)?\s*)$")
# a line of several facts: the tick it may start with, and what is between
_TICK = "\u2713  "
_BETWEEN = " \u00b7 "
# a value in a format string: %s, %r, %d, %.2f, %04d, %g
_SPEC = re.compile(r"%%|%[-+ 0#]*\d*(?:\.\d+)?([sdfgir])")
_NUMBER = r"(-?(?:\d+(?:\.\d*)?|\.\d+)(?:e[-+]?\d+)?|-?inf|nan)"


def _pattern(template: str) -> Optional[Pattern]:
    """A format string as a pattern that matches what it prints."""
    out, at, values = [], 0, 0
    for m in _SPEC.finditer(template):
        out.append(re.escape(template[at:m.start()]))
        at = m.end()
        kind = m.group(1)
        if kind is None:
            out.append("%")
        elif kind in "di":
            out.append(r"(-?\d+)")
            values += 1
        elif kind in "fg":
            out.append(_NUMBER)
            values += 1
        else:
            # may be empty: an English plural "s" often is
            out.append(r"(.*?)")
            values += 1
    out.append(re.escape(template[at:]))
    if not values:
        return None
    return re.compile("".join(out), re.S)


def _fill(translation: str, values) -> str:
    """The values into the translation's own markers, in order.  A
    ``%.0s`` takes its value and shows nothing: for an English plural
    "s" or "has"/"have" that the language says another way."""
    values = iter(values)

    def put(m):
        if m.group(1) is None:
            return "%"
        value = next(values, "")
        return "" if m.group(0) == "%.0s" else value
    return _SPEC.sub(put, translation)


def _template(text: str) -> Optional[str]:
    """The text through the table's format strings, its values kept."""
    if text in _filled:
        return _filled[text]
    hit = None
    for pattern, translation in _templates:
        m = pattern.fullmatch(text)
        if m:
            hit = _fill(translation, [tr(v, record=False)
                                      for v in m.groups()])
            break
    if len(_filled) > 5000:
        _filled.clear()
    _filled[text] = hit
    return hit


def languages() -> Dict[str, str]:
    """The languages there are tables for, code -> own name, English
    first."""
    found = {ENGLISH: "English"}
    try:
        names = sorted(os.listdir(_FOLDER))
    except OSError:
        names = []
    for name in names:
        if name.endswith(".json"):
            try:
                with open(os.path.join(_FOLDER, name), encoding="utf-8") as f:
                    found[name[:-5]] = str(json.load(f).get("name")
                                           or name[:-5])
            except (OSError, ValueError):
                pass
    return found


def system_language(wanted: Optional[List[str]] = None) -> str:
    """The table for the language the computer itself is in, English when
    there is none: what a first start begins with.  Only the language that
    comes first counts, so a second choice such as Russian on a Latvian
    computer does not take the window over."""
    if wanted is None:
        wanted = list(QtCore.QLocale.system().uiLanguages())
    names = [str(n).replace("-", "_").split("_") for n in wanted if n]
    if not names:
        return ENGLISH
    there = languages()
    first = names[0][0].lower()
    # ours is simplified; the traditional script is not read the same
    if first == "zh" and any(
            part in ("Hant", "TW", "HK", "MO")
            for name in names if name[0].lower() == first for part in name):
        return ENGLISH
    if first in there:
        return first
    # Brazil's for all Portuguese: the one table there is
    return next((c for c in there if c.split("_")[0] == first), ENGLISH)


def current() -> str:
    return _code


def load(code: str) -> None:
    """Use this language's table from now on; English needs none."""
    global _code, _table, _reverse, _templates
    _code = code or ENGLISH
    _table, _reverse, _templates = {}, {}, []
    _filled.clear()
    if _code == ENGLISH:
        return
    try:
        with open(os.path.join(_FOLDER, _code + ".json"),
                  encoding="utf-8") as f:
            strings = json.load(f).get("strings") or {}
    except (OSError, ValueError):
        strings = {}
    _table = {str(k): str(v) for k, v in strings.items() if v}
    _reverse = {v: k for k, v in _table.items()}
    for key, value in _table.items():
        for place in _PLACES.values():
            if key.endswith(place):
                _reverse[value] = key[:-len(place)]
    found = []
    for key, value in _table.items():
        if "%" not in key:
            continue
        pattern = _pattern(key)
        if pattern is not None:
            # the most words of its own first, so "%s: its sketch is gone"
            # is tried before anything as loose as "%s: %s"
            found.append((len(_SPEC.sub("", key)), pattern, value))
    found.sort(key=lambda f: -f[0])
    _templates = [(p, v) for _, p, v in found]


def _word(text: str) -> Optional[str]:
    """The table's entry for one piece of text, trying it as it is, then
    without the accelerator and the dots or colon at its end."""
    hit = _table.get(text)
    if hit is not None:
        return hit
    if _templates:
        hit = _template(text)
        if hit is not None:
            return hit
    plain = text.replace("&&", "\0").replace("&", "").replace("\0", "&")
    tail = _TAIL.search(plain).group(1)
    core = plain[:len(plain) - len(tail)] if tail else plain
    lead = core[:len(core) - len(core.lstrip())]
    core = core.strip()
    if not core:
        return None
    hit = _table.get(core)
    if hit is None and _templates and core != text:
        hit = _template(core)
    if hit is None:
        return None
    if "&&" in text:
        hit = hit.replace("&", "&&")    # a button's own way to write one
    return lead + hit + tail


def _facts(words: str) -> Optional[str]:
    """A line of several facts, each looked up on its own; one that is not
    in the table, a size or a name, stays as it is."""
    lead = _TICK if words.startswith(_TICK) else ""
    parts = words[len(lead):].split(_BETWEEN)
    done = [_word(p) for p in parts]
    for part, found in zip(parts, done):
        if found is None:
            _missed(part)
    if all(d is None for d in done):
        return None
    return lead + _BETWEEN.join(p if d is None else d
                                for p, d in zip(parts, done))


def tr(text: str, record: bool = True) -> str:
    """The text in the language in use, or as it is when there is no
    translation for it.  ``record`` False leaves a miss off the record:
    for the values put into a message, most of which are names."""
    if not text or (not _table and _misses is None):
        return text
    if text in _reverse:
        return text
    if not record:
        hit = _word(text)
        return hit if hit is not None else text
    words, tab, keys = text.partition("\t")
    if "\n" not in words and words not in _table \
            and (words.startswith(_TICK) or _BETWEEN in words):
        # before the format strings: a loose one could take the whole line
        hit = _facts(words)
        return (hit if hit is not None else words) + tab + keys
    hit = _word(words)
    if hit is None and "\n" in words:
        parts = words.split("\n")
        done = [(_word(p) if p.strip() else p) for p in parts]
        if any(d is not None for d in done):
            hit = "\n".join(d if d is not None else p
                            for d, p in zip(done, parts))
        for p, d in zip(parts, done):
            if d is None and p.strip():
                _missed(p)
    elif hit is None:
        _missed(words)
    return (hit if hit is not None else words) + tab + keys


def english(text: str) -> str:
    """What a translated text was in English: for code that reads a label
    back to decide something."""
    words, tab, keys = text.partition("\t")
    if words in _reverse:
        return _reverse[words] + tab + keys
    return text


def _missed(text: str) -> None:
    if _misses is not None and any(c.isalpha() for c in text) \
            and text not in _reverse:
        _misses.add(text.strip())


# ------------------------------------------------------------ the widgets


# Where one English word is two in another language: Inventor's View tab is
# "Visualizar" in Portuguese, and a view on a sheet "Vista".  A table can
# have an entry for the place, "View (tab)", before the plain one.
_PLACES = {"RibbonTabButton": " (tab)", "RibbonPanelTitle": " (panel)",
           "DocumentTabs": " (start page)"}


def placed(text: str, place: str) -> str:
    """The table's word for ``text`` in this one place, or as it is."""
    return _table.get(text + place, text)


def _swap(obj, key: str, get, put) -> None:
    """Put the translation of what ``get`` returns, once: the translated
    text is remembered on the object, so seeing it again does nothing,
    while a new text set since is translated in turn."""
    try:
        text = get()
    except RuntimeError:
        return
    if not text or obj.property(key) == text:
        return
    place = _PLACES.get(obj.objectName(), "")
    new = _table.get(text + place) if place else None
    new = new or tr(text)
    if new != text:
        put(new)
        # what the widget shows, which a ribbon button may have wrapped
        try:
            new = get()
        except RuntimeError:
            return
    obj.setProperty(key, new)


def apply(widget) -> None:
    """Translate one widget's own words: its text, title, placeholder,
    tabs or menu entries, as fits what it is."""
    if isinstance(widget, QtWidgets.QAbstractButton):
        _swap(widget, "_i18n_text", widget.text, widget.setText)
    elif isinstance(widget, QtWidgets.QLabel):
        _swap(widget, "_i18n_text", widget.text, widget.setText)
    elif isinstance(widget, QtWidgets.QGroupBox):
        _swap(widget, "_i18n_text", widget.title, widget.setTitle)
    elif isinstance(widget, QtWidgets.QLineEdit):
        _swap(widget, "_i18n_hint", widget.placeholderText,
              widget.setPlaceholderText)
    elif isinstance(widget, (QtWidgets.QPlainTextEdit, QtWidgets.QTextEdit)):
        # a box of several lines has a grey hint too
        _swap(widget, "_i18n_hint", widget.placeholderText,
              widget.setPlaceholderText)
    elif isinstance(widget, QtWidgets.QAbstractSpinBox):
        _swap(widget, "_i18n_special", widget.specialValueText,
              widget.setSpecialValueText)
    elif isinstance(widget, QtWidgets.QTabBar):
        for i in range(widget.count()):
            _swap(widget, "_i18n_tab%d" % i,
                  lambda i=i: widget.tabText(i),
                  lambda t, i=i: widget.setTabText(i, t))
    elif isinstance(widget, QtWidgets.QMenu):
        _swap(widget, "_i18n_text", widget.title, widget.setTitle)
        for action in widget.actions():
            _swap(action, "_i18n_text", action.text, action.setText)
    if isinstance(widget, QtWidgets.QTreeWidget):
        head = widget.headerItem()
        for i in range(head.columnCount()):
            text = head.text(i)
            new = tr(text)
            if new != text:
                head.setText(i, new)
    if isinstance(widget, QtWidgets.QComboBox):
        # only a list whose every entry carries its own data: the code
        # then reads the data, never the words, so they can change
        count = widget.count()
        if count and all(widget.itemData(i) is not None
                         for i in range(count)):
            for i in range(count):
                _swap(widget, "_i18n_item%d" % i,
                      lambda i=i: widget.itemText(i),
                      lambda t, i=i: widget.setItemText(i, t))
    if isinstance(widget, QtWidgets.QDockWidget):
        _swap(widget, "_i18n_title", widget.windowTitle,
              widget.setWindowTitle)
    if isinstance(widget, QtWidgets.QDialog):
        _swap(widget, "_i18n_title", widget.windowTitle,
              widget.setWindowTitle)


class _Translator(QtCore.QObject):
    """Every widget's words, as it comes on screen, and its tooltip as
    that is about to show."""

    SHOW = QtCore.QEvent.Show
    TIP = QtCore.QEvent.ToolTip

    def eventFilter(self, obj, event) -> bool:
        kind = event.type()
        if kind == self.SHOW:
            if isinstance(obj, QtWidgets.QWidget):
                apply(obj)
        elif kind == self.TIP:
            if isinstance(obj, QtWidgets.QWidget):
                _swap(obj, "_i18n_tip", obj.toolTip, obj.setToolTip)
        return False


def lines(some) -> str:
    """A report in the language in use, line by line."""
    return "\n".join(tr(line) for line in some)


def rows(tree: QtWidgets.QTreeWidget) -> None:
    """The words in a list's rows, which no widget of their own shows.
    Names somebody gave stay as they are."""
    if not _table and _misses is None:
        return
    todo = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while todo:
        row = todo.pop()
        todo += [row.child(i) for i in range(row.childCount())]
        new = tr(row.text(0))
        if new != row.text(0):
            row.setText(0, new)


def translated_label(label: QtWidgets.QLabel) -> None:
    """A label whose text the code changes while it is on screen, the
    status bar's, translated each time it is set."""
    if not _table and _misses is None:
        return
    put = type(label).setText

    def set_text(text, label=label, put=put):
        put(label, tr(text))
    label.setText = set_text
    label.setText(label.text())


def file_types(filters: str) -> str:
    """A file dialog's types, "STL (*.stl);;All files (*)", with the names
    in the language in use and the patterns as they are."""
    done = []
    for one in filters.split(";;"):
        whole = tr(one, record=False)
        name, gap, patterns = one.rpartition(" (")
        if whole == one and gap:
            whole = tr(name) + gap + patterns
        done.append(whole)
    return ";;".join(done)


def _file_dialogs() -> None:
    """The system's file dialogs, which are no widgets of ours to
    translate as they come: their title and types put into the language on
    the way in, and the type picked put back into English on the way out,
    for the code that reads it."""
    dialog = QtWidgets.QFileDialog

    def wrap(name):
        ask = getattr(dialog, name)

        def asked(parent=None, caption="", dir="", filter="",
                  selectedFilter="", *more, **named):
            shown = file_types(filter)
            back = dict(zip(shown.split(";;"), filter.split(";;")))
            start = next((s for s, f in back.items()
                          if f == selectedFilter), selectedFilter)
            paths, chosen = ask(parent, tr(caption), dir, shown, start,
                                *more, **named)
            return paths, back.get(chosen, chosen)
        setattr(dialog, name, staticmethod(asked))

    for name in ("getSaveFileName", "getOpenFileName", "getOpenFileNames"):
        wrap(name)
    folder = dialog.getExistingDirectory

    def asked_folder(parent=None, caption="", *more, **named):
        return folder(parent, tr(caption), *more, **named)
    dialog.getExistingDirectory = staticmethod(asked_folder)


def _labels() -> None:
    """Labels that change while they are on screen, translated as they
    are set; one that is not there yet is seen when it comes."""
    label = QtWidgets.QLabel
    put = label.setText

    def set_text(self, text):
        put(self, tr(text) if text and self.isVisible() else text)
    label.setText = set_text


def letter_fonts(code: str) -> None:
    """Have the window's fonts take the language's letters from the font
    they are at home in."""
    there = set(QtGui.QFontDatabase.families())
    found = [f for f in _LETTERS.get(code, ()) if f in there]
    if found:
        for family in ("Segoe UI", "Segoe UI Semibold", "Inter", "Arial"):
            QtGui.QFont.insertSubstitutions(family, found)


def install(app: Optional[QtWidgets.QApplication] = None,
            code: Optional[str] = None) -> None:
    """Start translating, in the language asked for, the preference's, or
    INVENTCRAFT_LANGUAGE's; once per run, and nothing at all for English unless
    a record of the missing words is being kept."""
    global _filter, _misses, _qt_translator
    app = app or QtWidgets.QApplication.instance()
    if app is None or _filter is not None:
        return
    if code is None:
        code = os.environ.get("INVENTCRAFT_LANGUAGE", "")
    if not code:
        try:
            from ..core import prefs
            code = prefs.prefs().language
        except Exception:
            code = ENGLISH
    record = os.environ.get("INVENTCRAFT_I18N_RECORD", "")
    if record and _misses is None:
        _misses = set()
        atexit.register(_write_misses, record)
    load(code)
    if not _table and _misses is None:
        return
    _labels()
    _file_dialogs()
    letter_fonts(_code)
    if _code != ENGLISH:
        _qt_translator = QtCore.QTranslator(app)
        where = QtCore.QLibraryInfo.path(
            QtCore.QLibraryInfo.LibraryPath.TranslationsPath)
        if _qt_translator.load("qtbase_" + _code, where):
            app.installTranslator(_qt_translator)
    _filter = _Translator(app)
    app.installEventFilter(_filter)


def _write_misses(path: str) -> None:
    """This run's untranslated texts, beside the record file."""
    # one file a process, since test suites run side by side
    try:
        with open("%s.%d" % (path, os.getpid()), "w",
                  encoding="utf-8") as f:
            json.dump(sorted(_misses or set()), f, ensure_ascii=False,
                      indent=0)
    except OSError:
        pass
