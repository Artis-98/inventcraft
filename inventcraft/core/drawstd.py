"""Drawing standards: the line and text styles a standard asks for, and
your own, kept to start every drawing from.

The built-in sets follow the standards' own rules of thumb: ISO 128 and
3098 (and BS 8888 and JIS B 0001, which follow them) draw visible edges
in the 0.5 mm group with thin lines half that and 3.5 mm lettering;
ASME Y14.2 draws visible lines 0.6 mm, thin 0.3 mm, with 3 mm (0.12 in)
lettering, and projects third angle.  A standard of your own is the
styles of a drawing saved under a name, in the settings folder, and can
be made the one new drawings start with.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from .drawing import Style, default_styles

BUILT_IN = ("ISO", "ANSI", "JIS", "BS 8888")
# which way a standard projects: the drawing module's STANDARDS keys
PROJECTION = {"ISO": "ISO", "ANSI": "ANSI", "JIS": "ANSI", "BS 8888": "ISO"}


def _ansi() -> Dict[str, Style]:
    s = default_styles()
    for key, style in s.items():
        style.text_height = 3.0
        style.arrow_size = 3.0
        style.line_width = 0.6 if key in ("visible", "outline", "section") \
            else (0.7 if key == "border" else 0.3)
    return s


def _jis() -> Dict[str, Style]:
    s = default_styles()
    for style in s.values():
        style.arrow_size = 3.0
    return s


def built_in(name: str) -> Dict[str, Style]:
    if name == "ANSI":
        return _ansi()
    if name == "JIS":
        return _jis()
    return default_styles()                 # ISO, and BS 8888 with it


def _folder() -> str:
    from .prefs import config_dir
    path = os.path.join(config_dir(), "drawing standards")
    os.makedirs(path, exist_ok=True)
    return path


def _file(name: str) -> str:
    safe = "".join(c if c.isalnum() or c in " -_." else "-" for c in name)
    return os.path.join(_folder(), safe.strip() + ".json")


def names() -> List[str]:
    """The built-in standards, then yours."""
    own = []
    try:
        for f in sorted(os.listdir(_folder())):
            if f.endswith(".json") and f != "default.json":
                own.append(f[:-5])
    except OSError:
        pass
    return list(BUILT_IN) + [n for n in own if n not in BUILT_IN]


def save(name: str, styles: Dict[str, Style], projection: str = "ISO"
         ) -> str:
    name = name.strip()
    if not name:
        raise ValueError("a standard needs a name")
    if name in BUILT_IN:
        raise ValueError("%s is built in: save yours under another name"
                         % name)
    path = _file(name)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump({"name": name, "projection": projection,
                   "styles": {k: v.to_dict() for k, v in styles.items()}},
                  fp, indent=1)
    return path


def load(name: str) -> Dict[str, Style]:
    """A standard's styles, built in or yours."""
    if name in BUILT_IN:
        return built_in(name)
    with open(_file(name), encoding="utf-8") as fp:
        data = json.load(fp)
    out = default_styles()
    for k, v in (data.get("styles") or {}).items():
        out[k] = Style.from_dict(v)
    return out


def projection(name: str) -> str:
    if name in PROJECTION:
        return PROJECTION[name]
    try:
        with open(_file(name), encoding="utf-8") as fp:
            return str(json.load(fp).get("projection", "ISO"))
    except (OSError, ValueError):
        return "ISO"


def remove(name: str) -> None:
    if name in BUILT_IN:
        raise ValueError("%s is built in" % name)
    try:
        os.remove(_file(name))
    except OSError:
        pass


def set_default(name: str) -> None:
    """The standard new drawings start with."""
    with open(os.path.join(_folder(), "default.json"), "w",
              encoding="utf-8") as fp:
        json.dump({"default": name}, fp)


def default() -> Optional[str]:
    try:
        with open(os.path.join(_folder(), "default.json"),
                  encoding="utf-8") as fp:
            name = json.load(fp).get("default")
        return name if name in names() else None
    except (OSError, ValueError):
        return None


def apply_default(doc) -> bool:
    """A new drawing set to the default standard, if one was chosen."""
    name = default()
    if not name:
        return False
    try:
        doc.styles = load(name)
        doc.standard = projection(name)
        return True
    except (OSError, ValueError):
        return False
