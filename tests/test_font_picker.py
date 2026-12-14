"""Scrollable font picker with live text preview in Sketch and Drawing text dialogs.

Both SketchTextDialog (part sketches, emboss, title blocks) and FormatTextDialog
(drawing notes) offer a searchable, scrollable list of fonts stacked below the
text editor, previewing the user's own text in each font with Bold and Italic
applied live.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# the real platform, as every window test here: Qt's offscreen platform
# has no fonts at all on Windows, and the list came up empty
import harness  # noqa: E402,F401

from PySide6 import QtCore, QtWidgets                               # noqa: E402

from inventcraft.core import drawing as dwg                         # noqa: E402
from inventcraft.core import kernel                                 # noqa: E402
from inventcraft.ui.dialogs import SketchTextDialog                 # noqa: E402
from inventcraft.ui.drawing_tools import FormatTextDialog           # noqa: E402
from inventcraft.ui.font_picker import scalable_families            # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])

print("SketchTextDialog font picker")
dlg = SketchTextDialog(units="mm")
dlg.show()
app.processEvents()

picker = dlg.font
has_search = hasattr(picker, "search") and isinstance(
    picker.search, QtWidgets.QLineEdit)
has_list = hasattr(picker, "list") and isinstance(
    picker.list, QtWidgets.QAbstractItemView)
check("sketch dialog exposes a searchable font list",
      has_search and has_list, type(picker).__name__)

if has_search and has_list:
    model = picker.list.model()
    total = model.rowCount() if model is not None else 0
    check("font list is populated with installed fonts", total > 0, total)

    families = [model.data(model.index(i, 0), QtCore.Qt.DisplayRole)
                for i in range(total)]
    check("font families are deduplicated",
          len(families) == len(set(families)),
          (len(families), len(set(families))))
    check("font families have no [foundry] brackets",
          all("[" not in f and "]" not in f for f in families),
          [f for f in families if "[" in f][:5])

    # Search filtering narrows the list and clearing restores it
    if total > 1:
        target = families[-1]
        needle = target[:4]
        picker.search.setText(needle)
        app.processEvents()
        filtered = model.rowCount()
        check("search filter narrows the font list",
              0 < filtered < total or all(
                  needle.lower() in f.lower() for f in families),
              (needle, filtered, total))
        picker.search.clear()
        app.processEvents()
        check("clearing search restores all fonts",
              model.rowCount() == total, (model.rowCount(), total))

    # Selecting another row updates values()["font"]
    if total > 1:
        pick_index = 1 if families[0] == dlg.values()["font"] else 0
        expected = families[pick_index]
        picker.list.setCurrentIndex(model.index(pick_index, 0))
        app.processEvents()
        check("selecting a row updates dialog.values()['font']",
              dlg.values()["font"] == expected,
              (dlg.values()["font"], expected))

    # Live preview text and style follow the text editor and B/I buttons
    check("empty text falls back to a non-empty preview sample",
          bool(picker.preview_text().strip()), picker.preview_text())
    dlg.text.setPlainText("INVENTCRAFT 42")
    app.processEvents()
    check("typing updates the font list preview text",
          picker.preview_text() == "INVENTCRAFT 42", picker.preview_text())

    dlg.bold.setChecked(True)
    dlg.italic.setChecked(True)
    app.processEvents()
    check("bold and italic toggles update the font list preview style",
          picker.preview_bold() and picker.preview_italic(),
          (picker.preview_bold(), picker.preview_italic()))

    # Stacked layout: font picker sits below the text editor
    text_bottom = dlg.text.geometry().bottom()
    picker_top = picker.geometry().top()
    check("font picker is stacked below the text editor",
          picker_top >= text_bottom, (picker_top, text_bottom))

    # Editing an existing text pre-selects its font (including legacy [foundry])
    if total > 1:
        chosen = families[-1]
        edit_dlg = SketchTextDialog(
            current={"text": "Hello", "font": chosen + " [urw]",
                     "size": 8.0, "bold": True, "italic": False},
            units="mm")
        edit_dlg.show()
        app.processEvents()
        check("editing pre-selects the existing font even with [foundry] tag",
              edit_dlg.values()["font"] == chosen,
              (edit_dlg.values()["font"], chosen))
        check("editing seeds the preview with the existing text and style",
              edit_dlg.font.preview_text() == "Hello"
              and edit_dlg.font.preview_bold()
              and not edit_dlg.font.preview_italic())
        edit_dlg.close()

dlg.close()

print("FormatTextDialog font picker")
doc = dwg.DrawingDocument()
sheet = doc.add_sheet("A3")
note = dwg.Annotation(kind=dwg.NOTE, text="REV A", size=3.5)
fdlg = FormatTextDialog(None, None, sheet, note=note)
fdlg.show()
app.processEvents()

fpicker = fdlg.font
f_has_search = hasattr(fpicker, "search") and isinstance(
    fpicker.search, QtWidgets.QLineEdit)
f_has_list = hasattr(fpicker, "list") and isinstance(
    fpicker.list, QtWidgets.QAbstractItemView)
check("drawing FormatTextDialog uses the searchable font list",
      f_has_search and f_has_list, type(fpicker).__name__)

if f_has_search and f_has_list:
    fmodel = fpicker.list.model()
    ftotal = fmodel.rowCount() if fmodel is not None else 0
    check("drawing font list is populated", ftotal > 0, ftotal)
    check("drawing preview starts with the note's text",
          fpicker.preview_text() == "REV A", fpicker.preview_text())

    fdlg.edit.setPlainText("NOTE 1")
    fdlg.bold.setChecked(True)
    app.processEvents()
    check("typing in drawing dialog updates preview text and style",
          fpicker.preview_text() == "NOTE 1" and fpicker.preview_bold(),
          (fpicker.preview_text(), fpicker.preview_bold()))

    if ftotal > 1:
        chosen = fmodel.data(fmodel.index(ftotal - 1, 0), QtCore.Qt.DisplayRole)
        fpicker.list.setCurrentIndex(fmodel.index(ftotal - 1, 0))
        app.processEvents()
        fdlg.style_into(note)
        check("style_into writes the chosen clean font family onto the note",
              note.font == chosen and "[" not in note.font,
              (note.font, chosen))

    check("drawing font picker is stacked below the text editor",
          fpicker.geometry().top() >= fdlg.edit.geometry().bottom(),
          (fpicker.geometry().top(), fdlg.edit.geometry().bottom()))

fdlg.close()

print("SketchTextDialog live changed signal")
live_dlg = SketchTextDialog(
    current={"text": "LIVE", "font": "Arial", "size": 5.0},
    units="mm")
has_changed = hasattr(live_dlg, "changed")
check("SketchTextDialog exposes a changed signal for live preview",
      has_changed)
if has_changed:
    seen = []
    live_dlg.changed.connect(seen.append)
    live_dlg.text.setPlainText("UPDATED")
    live_dlg.size.setValue(9.0)
    live_dlg.bold.setChecked(True)
    app.processEvents()
    check("editing controls emits changed with updated values",
          len(seen) >= 3 and seen[-1]["text"] == "UPDATED"
          and abs(seen[-1]["size"] - 9.0) < 1e-6 and seen[-1]["bold"],
          seen[-1] if seen else seen)
live_dlg.close()

print("kernel font resolution for selected fonts")
installed = set(scalable_families())
# Fonts that OCCT registers under a style-suffixed name (e.g. 'Z003 Medium'
# or 'URW Bookman Light') used to silently fall back to the default font.
fallback_probe = [f for f in ("Z003", "URW Bookman", "Usuzi Bold")
                  if f in installed]
if fallback_probe:
    default_sh = kernel._text_raw("ABC", "__NoSuchFont__", 5.0, False, False)
    default_bb = kernel.bounding_box(default_sh) if default_sh else None
    for fam in fallback_probe:
        sh = kernel._text_raw("ABC", fam, 5.0, False, False)
        bb = kernel.bounding_box(sh) if sh else None
        check("kernel renders '%s' instead of falling back to default" % fam,
              bb is not None and bb != default_bb, (bb, default_bb))

print()
print("all passed" if not FAILS else "FAILED: %s" % FAILS)
sys.exit(1 if FAILS else 0)
