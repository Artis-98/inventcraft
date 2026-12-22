"""Section View's menu, as Inventor's button has it: Half, Quarter and
Three Quarter Section View and End Section View, with the sections kept
under names between them.  A kept section goes into the part or assembly's
file, so it is there tomorrow and for whoever opens it next.
"""
from __future__ import annotations

from typing import Any, Dict

from PySide6 import QtWidgets

from ..core.sketch import SketchPlane

KINDS = (("half", "Half Section View", "One cut: a side taken away"),
         ("quarter", "Quarter Section View",
          "Two cuts: only the corner between them is left"),
         ("three_quarter", "Three Quarter Section View",
          "Two cuts: only the corner between them is taken away"))


def dress(win) -> None:
    """The arrow beside Section View and its menu."""
    button = win.section_btn
    menu = QtWidgets.QMenu(button)
    menu.aboutToShow.connect(lambda: fill(win, menu))
    button.setMenu(menu)
    button.setPopupMode(QtWidgets.QToolButton.MenuButtonPopup)


def fill(win, menu) -> None:
    menu.clear()
    menu.setToolTipsVisible(True)
    for kind, name, tip in KINDS:
        act = menu.addAction(name)
        act.setToolTip(tip)
        act.triggered.connect(lambda _c=False, k=kind: start(win, k))
    held = getattr(win.active_document, "section_views", None)
    on = getattr(win, "_section", None) is not None
    if held is not None:
        menu.addSeparator()
        for name in held:
            act = menu.addAction(name)
            act.setCheckable(True)
            act.setChecked(on and win._section.get("name") == name)
            act.triggered.connect(lambda _c=False, n=name: show(win, n))
        keep = menu.addAction("Save Section View...")
        keep.setToolTip("Keep this section in the file, by name")
        keep.setEnabled(on)
        keep.triggered.connect(lambda: ask_name(win))
        if held:
            away = menu.addMenu("Delete Saved")
            for name in held:
                away.addAction(name).triggered.connect(
                    lambda _c=False, n=name: forget(win, n))
        menu.addSeparator()
    end = menu.addAction("End Section View")
    end.setEnabled(on)
    end.triggered.connect(lambda: win.section_btn.setChecked(False))


def start(win, kind: str) -> None:
    """A new section of a kind: the button pressed, whatever it was on."""
    if win.section_btn.isChecked():
        win.section_btn.setChecked(False)
    win._section_kind = kind
    win.section_btn.setChecked(True)


# ---------------------------------------------------------- kept by name


def live(win) -> Dict[str, Any]:
    """The cut the toolbar moves, as it stands."""
    plane, bar = win._section["plane"], win.section_bar
    return {"origin": list(plane.origin), "normal": list(plane.normal),
            "xdir": list(plane.xdir), "keep": list(win._section["keep"]),
            "offset": bar.offset, "angle": bar.angle,
            "flipped": bar.flipped}


def state(win) -> Dict[str, Any]:
    """The section on now, as it is kept."""
    second = win._section.get("second")
    return {"kind": win._section.get("kind", "half"),
            "cuts": [live(win)] + ([dict(second)] if second else [])}


def ask_name(win) -> None:
    held = win.active_document.section_views
    n = 1
    while "Section %d" % n in held:
        n += 1
    name, ok = QtWidgets.QInputDialog.getText(
        win, "Save Section View", "Name", text="Section %d" % n)
    if ok and name.strip():
        save(win, name.strip())


def save(win, name: str) -> None:
    document = win.active_document
    document.section_views[name] = state(win)
    document.modified = True
    win._section["name"] = name
    win.status_message.setText("Section View %s is kept with the file."
                               % name)


def forget(win, name: str) -> None:
    document = win.active_document
    if document.section_views.pop(name, None) is not None:
        document.modified = True


def show(win, name: str) -> None:
    kept = win.active_document.section_views.get(name)
    if not kept:
        return
    if win.section_busy():
        win._end_section(keep=False)
    first = kept["cuts"][0]
    bar = win._section_toolbar()
    bar.offset, bar.angle, bar.flipped = (first["offset"], first["angle"],
                                          first["flipped"])
    bar.set_offset(bar.offset)
    win._section = {"plane": SketchPlane(
        tuple(first["origin"]), tuple(first["normal"]),
        tuple(first["xdir"]), "Section"), "keep": tuple(first["keep"]),
        "kind": kept["kind"], "name": name}
    if len(kept["cuts"]) > 1:
        win._section["second"] = dict(kept["cuts"][1])
    win._section_carry = None
    win.section_btn.blockSignals(True)
    win.section_btn.setChecked(True)
    win.section_btn.blockSignals(False)
    win._apply_section()
    win.status_message.setText("Section View %s. Click the button to take "
                               "it off." % name)
