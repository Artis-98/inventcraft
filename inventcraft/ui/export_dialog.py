"""Saving a copy in another format, Inventor's way: the usual file dialog,
with an Options button in it that says what goes into the file.

One dialog for every route out of a document: File > Export, Save As, and
the Export PDF, DXF and SVG buttons.  For a drawing the options are which
sheets (all, the one in front, or a range such as 1-3, 5), black lines or
the colours on screen, and how sharp a picture is; for a part or an
assembly, how finely an STL is cut into triangles.  The options are kept
for the session, so the next export starts where the last one left off.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

from PySide6 import QtCore, QtWidgets

DRAWING_FORMATS = (("pdf", "PDF document (*.pdf)"),
                   ("dxf", "AutoCAD DXF (*.dxf)"),
                   ("dwg", "AutoCAD DWG (*.dwg)"),
                   ("svg", "SVG drawing (*.svg)"),
                   ("png", "PNG picture (*.png)"))
# an assembly's Save As: as one part, each component a body of it
ASSEMBLY_AS_PART = (("icpart",
                     "InventCraft Part, each component a body (*.icpart)"),)
SHAPE_FORMATS = (("step", "STEP (*.step *.stp)"),
                 ("stl", "STL (*.stl)"),
                 ("glb", "GLB for the web, in colour (*.glb)"),
                 ("iges", "IGES (*.iges *.igs)"),
                 ("brep", "BREP (*.brep)"))


# the formats that can be written in a UCS of the part
FRAMED = ("step", "stl", "iges", "brep")


@dataclass
class ExportOptions:
    sheets: str = "all"          # all, current or range
    sheet_range: str = ""        # 1-3, 5
    black: bool = False          # every line black, for printing
    dpi: int = 300               # a picture's sharpness
    stl_quality: str = "fine"    # coarse, fine or very fine
    frame: str = ""              # the UCS its zero and axes are, "" the part's
    said: str = ""               # what a STEP took along, once written
    schema: str = ""             # a STEP's AP214 or AP242, "" as it needs

    def describe(self, kind: str) -> str:
        text = self._describe(kind)
        if self.frame and kind in FRAMED:
            text += " In %s." % self.frame
        return text

    def _describe(self, kind: str) -> str:
        if kind == "step" and self.schema:
            return "The whole model, exactly, as %s." % self.schema
        if kind in ("step", "iges", "brep"):
            return "The whole model, exactly."
        if kind == "icpart":
            return ("One part file, each component a body in its own "
                    "colours and textures: a copy, to send as one file.")
        if kind == "stl":
            return "Triangles: %s." % self.stl_quality
        if kind == "glb":
            return ("Each part in its look, for a web page, a phone or "
                    "PowerPoint. Triangles: %s." % self.stl_quality)
        which = {"all": "All sheets", "current": "The sheet in front"}.get(
            self.sheets, "Sheets %s" % (self.sheet_range or "?"))
        bits = [which]
        if self.black:
            bits.append("black lines")
        if kind == "png":
            bits.append("%d dpi" % self.dpi)
        if kind in ("dxf", "dwg", "svg", "png") and self.sheets != "current":
            bits.append("one file a sheet")
        return ", ".join(bits) + "."

    def pick(self, sheets: Sequence, current) -> List:
        """The sheets these options ask for, in order."""
        if self.sheets == "current":
            return [current] if current is not None else []
        if self.sheets == "range":
            wanted = parse_range(self.sheet_range, len(sheets))
            return [sheets[i] for i in wanted]
        return list(sheets)


_LAST = ExportOptions()


def parse_range(text: str, count: int) -> List[int]:
    """"1-3, 5" as indexes 0, 1, 2 and 4, within ``count`` sheets."""
    out: List[int] = []
    for part in re.split(r"[,\s;]+", text or ""):
        if not part:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", part)
        if not m:
            raise ValueError("%r is not a sheet number or a range" % part)
        a = int(m.group(1))
        b = int(m.group(2) or a)
        for n in range(min(a, b), max(a, b) + 1):
            if 1 <= n <= count and n - 1 not in out:
                out.append(n - 1)
    if not out:
        raise ValueError("no sheet in %r (the drawing has %d)"
                         % (text, count))
    return out


class OptionsDialog(QtWidgets.QDialog):
    """What goes into the file, for the format chosen."""

    def __init__(self, parent, kind: str, options: ExportOptions,
                 sheet_count: int = 1, frames: Sequence[str] = ()) -> None:
        super().__init__(parent)
        self.setWindowTitle("%s Options" % kind.upper())
        self.options = ExportOptions(**options.__dict__)
        form = QtWidgets.QVBoxLayout(self)
        self.kind = kind
        if kind in ("pdf", "dxf", "dwg", "svg", "png"):
            box = QtWidgets.QGroupBox("Sheets")
            v = QtWidgets.QVBoxLayout(box)
            self.all = QtWidgets.QRadioButton(
                "All sheets (%d)" % sheet_count)
            self.current = QtWidgets.QRadioButton("The sheet in front")
            row = QtWidgets.QHBoxLayout()
            self.ranged = QtWidgets.QRadioButton("Sheets")
            self.range_text = QtWidgets.QLineEdit(options.sheet_range)
            self.range_text.setPlaceholderText("1-3, 5")
            self.range_text.textEdited.connect(
                lambda _t: self.ranged.setChecked(True))
            row.addWidget(self.ranged)
            row.addWidget(self.range_text, 1)
            v.addWidget(self.all)
            v.addWidget(self.current)
            v.addLayout(row)
            {"all": self.all, "current": self.current,
             "range": self.ranged}.get(options.sheets, self.all).setChecked(
                True)
            form.addWidget(box)
            look = QtWidgets.QGroupBox("Lines")
            lv = QtWidgets.QVBoxLayout(look)
            self.black = QtWidgets.QCheckBox(
                "All black, as for a black and white printer")
            self.black.setChecked(options.black)
            lv.addWidget(self.black)
            form.addWidget(look)
            self.dpi = None
            if kind == "png":
                pic = QtWidgets.QGroupBox("Picture")
                pf = QtWidgets.QFormLayout(pic)
                self.dpi = QtWidgets.QComboBox()
                for d in (96, 150, 300, 600):
                    self.dpi.addItem("%d dpi" % d, d)
                self.dpi.setCurrentIndex(max(0, self.dpi.findData(
                    options.dpi)))
                pf.addRow("Resolution", self.dpi)
                form.addWidget(pic)
            if kind in ("dxf", "dwg", "svg", "png"):
                note = QtWidgets.QLabel(
                    "%s holds one sheet a file: more than one sheet is "
                    "written as name - Sheet 2.%s and so on."
                    % (kind.upper(), kind))
                note.setWordWrap(True)
                note.setProperty("hint", True)
                form.addWidget(note)
        elif kind in ("stl", "glb"):
            box = QtWidgets.QGroupBox("Triangles")
            v = QtWidgets.QFormLayout(box)
            self.quality = QtWidgets.QComboBox()
            for key, label in (("coarse", "Coarse, small file"),
                               ("fine", "Fine"),
                               ("very fine", "Very fine, big file")):
                self.quality.addItem(label, key)
            self.quality.setCurrentIndex(max(0, self.quality.findData(
                options.stl_quality)))
            v.addRow("Quality", self.quality)
            form.addWidget(box)
        elif kind == "step":
            box = QtWidgets.QGroupBox("Application Protocol")
            v = QtWidgets.QVBoxLayout(box)
            self.schema = QtWidgets.QComboBox()
            for key, label in (
                    ("", "Automatic"),
                    ("AP214", "AP214, shapes, names and colours"),
                    ("AP242", "AP242, with tolerances and datums")):
                self.schema.addItem(label, key)
            self.schema.setCurrentIndex(max(0, self.schema.findData(
                options.schema)))
            v.addWidget(self.schema)
            note = QtWidgets.QLabel(
                "Automatic writes AP242 when the model has dimensions, "
                "datums or tolerance frames on it, and AP214, which every "
                "program reads, when it has none.")
            note.setWordWrap(True)
            note.setProperty("hint", True)
            v.addWidget(note)
            form.addWidget(box)
        elif not (frames and kind in FRAMED):
            form.addWidget(QtWidgets.QLabel(
                "%s keeps the model exactly: nothing to choose."
                % kind.upper()))
        self.frame = None
        if frames and kind in FRAMED:
            where = QtWidgets.QGroupBox("Coordinate System")
            wf = QtWidgets.QFormLayout(where)
            self.frame = QtWidgets.QComboBox()
            self.frame.addItem("The part's origin", "")
            for name in frames:
                self.frame.addItem(name, name)
            self.frame.setCurrentIndex(max(0, self.frame.findData(
                options.frame)))
            wf.addRow("Zero and axes", self.frame)
            form.addWidget(where)
        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.Ok | QtWidgets.QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._ok)
        buttons.rejected.connect(self.reject)
        form.addWidget(buttons)

    def _ok(self) -> None:
        o = self.options
        if self.kind in ("pdf", "dxf", "dwg", "svg", "png"):
            o.sheets = ("current" if self.current.isChecked() else
                        "range" if self.ranged.isChecked() else "all")
            o.sheet_range = self.range_text.text().strip()
            o.black = self.black.isChecked()
            if self.dpi is not None:
                o.dpi = int(self.dpi.currentData())
        elif self.kind in ("stl", "glb"):
            o.stl_quality = self.quality.currentData()
        elif self.kind == "step":
            o.schema = self.schema.currentData() or ""
        if self.frame is not None:
            o.frame = self.frame.currentData() or ""
        self.accept()


class ExportFileDialog(QtWidgets.QFileDialog):
    """The file dialog with Options in it."""

    def __init__(self, parent, title: str, suggested: str,
                 formats: Sequence[Tuple[str, str]], native: str = "",
                 sheet_count: int = 1, default: str = "",
                 frames: Sequence[str] = ()) -> None:
        super().__init__(parent, title)
        self.setAcceptMode(QtWidgets.QFileDialog.AcceptSave)
        # the Options button lives in the dialog, which Windows' own one
        # cannot hold
        self.setOption(QtWidgets.QFileDialog.DontUseNativeDialog, True)
        self.formats = list(formats)
        self.native = native
        filters = ([native] if native else []) + [f for _k, f in formats]
        self.setNameFilters(filters)
        self.sheet_count = sheet_count
        self.options = ExportOptions(**_LAST.__dict__)
        # the UCS chosen last was another part's unless this one has it too
        self.frames = list(frames)
        if self.options.frame not in self.frames:
            self.options.frame = ""
        if default:
            for k, f in formats:
                if k == default:
                    self.selectNameFilter(f)
        # the usual places down the side, as Windows' own dialog has
        places = [os.path.expanduser("~")] + [
            os.path.join(os.path.expanduser("~"), name)
            for name in ("Desktop", "Documents", "Downloads")]
        folder = os.path.dirname(suggested)
        if folder:
            places.insert(0, folder)
        urls = [QtCore.QUrl.fromLocalFile(p) for p in dict.fromkeys(places)
                if os.path.isdir(p)]
        urls += [QtCore.QUrl.fromLocalFile(d.absolutePath())
                 for d in QtCore.QDir.drives()]
        self.setSidebarUrls(urls)
        self.setDirectory(os.path.dirname(suggested) or os.getcwd())
        self.selectFile(os.path.basename(suggested))
        self.filterSelected.connect(self._filter_changed)
        layout = self.layout()
        self.summary = QtWidgets.QLabel()
        self.summary.setProperty("hint", True)
        self.options_button = QtWidgets.QPushButton("Options...")
        self.options_button.setToolTip("What goes into the file: which "
                                       "sheets, black lines, resolution")
        self.options_button.clicked.connect(self._options)
        if isinstance(layout, QtWidgets.QGridLayout):
            row = layout.rowCount()
            layout.addWidget(self.summary, row, 0, 1, 2)
            layout.addWidget(self.options_button, row, 2)
        self._filter_changed(self.selectedNameFilter())

    def kind(self) -> str:
        chosen = self.selectedNameFilter()
        for k, f in self.formats:
            if f == chosen:
                return k
        return ""

    def _filter_changed(self, chosen: str) -> None:
        kind = self.kind()
        self.options_button.setEnabled(bool(kind) and kind != "icpart")
        self.summary.setText(self.options.describe(kind) if kind
                             else "Saved as it is, every sheet and view.")
        # the file name follows the type chosen
        names = self.selectedFiles()
        if names and kind:
            stem = os.path.splitext(os.path.basename(names[0]))[0]
            ext = {"iges": "igs", "brep": "brep"}.get(kind, kind)
            self.selectFile("%s.%s" % (stem, "step" if kind == "step"
                                       else ext))
        elif names and self.native:
            m = re.search(r"\*(\.\w+)", self.native)
            if m:
                stem = os.path.splitext(os.path.basename(names[0]))[0]
                self.selectFile(stem + m.group(1))

    def _options(self) -> None:
        kind = self.kind()
        dialog = OptionsDialog(self, kind, self.options, self.sheet_count,
                               self.frames)
        if dialog.exec() == QtWidgets.QDialog.Accepted:
            self.options = dialog.options
            self._filter_changed(self.selectedNameFilter())

    def run(self) -> Tuple[str, str, ExportOptions]:
        """(path, kind, options): kind "" is the document's own format;
        path "" is cancelled."""
        global _LAST
        if self.exec() != QtWidgets.QDialog.Accepted:
            return "", "", self.options
        files = self.selectedFiles()
        if not files:
            return "", "", self.options
        path = files[0]
        kind = self.kind()
        # a type typed into the name wins over the list
        typed = os.path.splitext(path)[1].lower().lstrip(".")
        if typed:
            for k, f in self.formats:
                if typed in re.findall(r"\*\.(\w+)", f):
                    kind = k
            if self.native and typed in re.findall(r"\*\.(\w+)",
                                                   self.native):
                kind = ""
        if kind:
            exts = re.findall(r"\*\.(\w+)", dict(self.formats)[kind])
            if os.path.splitext(path)[1].lower().lstrip(".") not in exts:
                path += "." + exts[0]
        elif self.native:
            m = re.search(r"\*(\.\w+)", self.native)
            if m and not path.lower().endswith(m.group(1)):
                path += m.group(1)
        _LAST = ExportOptions(**self.options.__dict__)
        return path, kind, self.options


# ---------------------------------------------------------------- writing

def numbered(path: str, sheet, index: int, many: bool) -> str:
    if not many:
        return path
    stem, ext = os.path.splitext(path)
    name = getattr(sheet, "name", "") or "Sheet %d" % (index + 1)
    safe = re.sub(r'[\\/:*?"<>|]', "_", name)
    return "%s - %s%s" % (stem, safe, ext)


def write_drawing(doc, path: str, kind: str, options: ExportOptions,
                  current, properties=None) -> List[str]:
    """The drawing out as ``kind``, as the options say; the files written."""
    from . import drawingexport
    pages = options.pick(doc.live_sheets(), current)
    if not pages:
        raise ValueError("no sheets to export")
    saved = None
    if options.black:
        # every style drawn black for the time it takes
        saved = {k: s.colour for k, s in doc.styles.items()}
        for s in doc.styles.values():
            s.colour = "#000000"
    try:
        if kind == "pdf":
            return [drawingexport.to_pdf(doc, path, pages, properties)]
        out = []
        many = len(pages) > 1
        for i, sheet in enumerate(pages):
            target = numbered(path, sheet, i, many)
            if kind in ("dxf", "dwg"):
                # a .dwg path is written as DWG by core.dwgwrite
                out.append(drawingexport.to_dxf(doc, sheet, target,
                                                properties))
            elif kind == "svg":
                out.append(drawingexport.to_svg(doc, sheet, target,
                                                properties))
            elif kind == "png":
                out.append(drawingexport.to_image(doc, sheet, target,
                                                  float(options.dpi),
                                                  properties))
            else:
                raise ValueError("a drawing cannot be written as %s" % kind)
        return out
    finally:
        if saved is not None:
            for k, colour in saved.items():
                if k in doc.styles:
                    doc.styles[k].colour = colour


def write_shape(shape, path: str, kind: str, options: ExportOptions,
                document=None) -> str:
    from ..core import fileio
    if kind == "glb":
        from ..core import glb
        glb.export(document, path, options.stl_quality)
        return path
    if os.path.splitext(path)[1].lower() in (".step", ".stp") and (
            hasattr(document, "occurrences")
            or hasattr(document, "coloured_bodies")):
        frame = None
        if options.frame:
            frame = document.coordinate_systems().get(options.frame)
            if frame is None:
                raise ValueError("%s is not in the part any more"
                                 % options.frame)
        report = fileio.write_step_document(document, path, frame,
                                            options.schema)
        options.said = report.line()
        return path
    if options.frame:
        from ..core import kernel
        frame = document.coordinate_systems().get(options.frame)
        if frame is None:
            raise ValueError("%s is not in the part any more"
                             % options.frame)
        shape = kernel.into_frame(shape, frame)
    if kind == "stl":
        deflection = {"coarse": 0.2, "fine": 0.05,
                      "very fine": 0.01}.get(options.stl_quality, 0.05)
        fileio.write_shape(shape, path, deflection=deflection,
                           angular=0.5 if deflection > 0.1 else 0.2)
        return path
    fileio.write_shape(shape, path)
    return path
