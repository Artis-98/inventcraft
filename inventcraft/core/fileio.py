"""Reading and writing geometry: STEP, IGES, STL, BREP."""

from __future__ import annotations

import os
from collections import OrderedDict
from typing import Optional

from OCP.BRep import BRep_Builder
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepTools import BRepTools
from OCP.IFSelect import IFSelect_ReturnStatus
from OCP.IGESControl import IGESControl_Controller, IGESControl_Reader, IGESControl_Writer
from OCP.Interface import Interface_Static
from OCP.STEPControl import (
    STEPControl_AsIs, STEPControl_Reader, STEPControl_Writer,
)
from OCP.StlAPI import StlAPI_Writer
from OCP.TopoDS import TopoDS_Shape

from . import kernel
from .kernel import KernelError


def _ext(path: str) -> str:
    return os.path.splitext(path)[1].lower()


# -- reading ---------------------------------------------------------------


# Files already read this session, by path, size and time: an undo, a redo
# or reopening the part that imports one would otherwise read it again,
# and a 15 MB STEP file takes five seconds to read. Handing back the same
# shape also means the same faces, so their mesh and what is on screen
# are kept rather than made again. A handful at most: each one held here
# is a whole model kept in memory.
_READ: "OrderedDict[tuple, TopoDS_Shape]" = OrderedDict()
_READ_KEEP = 6


def _key(path: str):
    stat = os.stat(path)
    return (os.path.normcase(os.path.abspath(path)), stat.st_size,
            stat.st_mtime_ns)


def forget() -> None:
    """Let go of the files read this session; the disk cache still has them."""
    _READ.clear()


def remember(path: str, shape: TopoDS_Shape) -> None:
    """This file reads as this shape: it was just written from it."""
    try:
        _READ[_key(path)] = shape
    except OSError:
        return
    while len(_READ) > _READ_KEEP:
        _READ.popitem(last=False)


def read_shape(path: str) -> TopoDS_Shape:
    ext = _ext(path)
    if not os.path.exists(path):
        raise KernelError("file not found: %s" % path)
    key = _key(path)
    held = _READ.get(key)
    if held is not None:
        _READ.move_to_end(key)
        return held
    if ext == ".kicad_pcb":
        # a KiCad board: outline, thickness and mounting holes, read from
        # the board file itself each time, so it follows the board
        from . import kicad
        try:
            shape = kicad.board_shape(path)
        except (OSError, ValueError) as exc:
            raise KernelError(str(exc))
        _READ[key] = shape
        return shape
    if ext not in (".step", ".stp", ".iges", ".igs", ".brep", ".brp"):
        raise KernelError("unsupported import format: %s" % ext)
    shape = _from_disk_cache(path)
    if shape is None and ext not in (".brep", ".brp"):
        shape = _translate_elsewhere(path)
    if shape is None:
        if ext in (".step", ".stp"):
            shape = read_step(path)
        elif ext in (".iges", ".igs"):
            shape = read_iges(path)
        else:
            shape = read_brep(path)
        _to_disk_cache(path, shape)
    _READ[key] = shape
    while len(_READ) > _READ_KEEP:
        _READ.popitem(last=False)
    return shape


def _translate_elsewhere(path: str) -> Optional[TopoDS_Shape]:
    """Have a worker translate a file into the cache, the window live meanwhile.

    Translating a 15 MB STEP export and meshing it is nine seconds that
    the window used to spend frozen. A worker does it instead and leaves
    it in the body cache, and reading it from there takes half a second.
    Only in the window, which says how it waits (document.WAIT): a script,
    or a worker, translates for itself. None if no worker could.
    """
    from . import document, workers
    if document.WAIT is None:
        return None
    helpers = workers.pool()
    if helpers is None:
        return None
    try:
        # one still starting is worth waiting for: a second or two, against
        # the whole translation with the window frozen
        document.WAIT(helpers.submit("translate", path=os.path.abspath(path)))
    except Exception:
        return None
    return _from_disk_cache(path)


def _from_disk_cache(path: str) -> Optional[TopoDS_Shape]:
    """The model a file translated to last time, if it is the same file.

    Translating STEP is slow and the answer only depends on the file's
    bytes: five seconds for a 15 MB Inventor export, every time a part
    that imports it is opened. The translation is kept in the body cache,
    keyed on those bytes and stored with its mesh, so opening it again
    reads a binary file instead of translating and meshing.
    """
    from . import bodycache, mesh
    try:
        shape = bodycache.load(bodycache.key_for(path))
    except OSError:
        return None
    if shape is not None:
        mesh.accept_stored(shape)
    return shape


def _to_disk_cache(path: str, shape: TopoDS_Shape) -> None:
    from . import bodycache, mesh
    try:
        key = bodycache.key_for(path)
    except OSError:
        return
    # meshed first, so the copy kept carries its triangles; the viewport
    # was about to do this anyway
    mesh.mesh(shape)
    bodycache.store(key, shape)
    bodycache.housekeep()


def read_step(path: str) -> TopoDS_Shape:
    reader = STEPControl_Reader()
    if reader.ReadFile(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise KernelError("could not read STEP file")
    reader.TransferRoots()
    shapes = [reader.Shape(i) for i in range(1, reader.NbShapes() + 1)]
    shapes = [s for s in shapes if kernel.is_valid(s)]
    if not shapes:
        raise KernelError("STEP file contained no geometry")
    return shapes[0] if len(shapes) == 1 else kernel.compound(shapes)


def read_iges(path: str) -> TopoDS_Shape:
    IGESControl_Controller.Init_s()
    reader = IGESControl_Reader()
    if reader.ReadFile(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise KernelError("could not read IGES file")
    reader.TransferRoots()
    shape = reader.OneShape()
    if not kernel.is_valid(shape):
        raise KernelError("IGES file contained no geometry")
    return shape


def read_brep(path: str) -> TopoDS_Shape:
    shape = TopoDS_Shape()
    builder = BRep_Builder()
    if not BRepTools.Read_s(shape, path, builder):
        raise KernelError("could not read BREP file")
    return shape


# -- writing ---------------------------------------------------------------


def write_shape(shape: TopoDS_Shape, path: str, **kwargs) -> None:
    ext = _ext(path)
    if ext in (".step", ".stp"):
        write_step(shape, path)
    elif ext in (".iges", ".igs"):
        write_iges(shape, path)
    elif ext == ".stl":
        write_stl(shape, path, **kwargs)
    elif ext in (".brep", ".brp"):
        write_brep(shape, path)
    else:
        raise KernelError("unsupported export format: %s" % ext)


def write_step(shape: TopoDS_Shape, path: str,
               schema: str = "AP214IS") -> None:
    writer = STEPControl_Writer()
    Interface_Static.SetCVal_s("write.step.schema", schema)
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    if writer.Transfer(shape, STEPControl_AsIs) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise KernelError("STEP transfer failed")
    if writer.Write(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise KernelError("could not write STEP file")


def _write_step_xcaf(doc, path: str, schema: str,
                     tolerances: bool = False) -> None:
    from OCP.STEPCAFControl import STEPCAFControl_Writer

    # made first: the settings are only there once a writer is, and the
    # tolerances of a file in the wrong schema bring the program down
    writer = STEPCAFControl_Writer()
    Interface_Static.SetCVal_s("write.step.schema", schema)
    Interface_Static.SetCVal_s("write.step.unit", "MM")
    try:
        writer.SetColorMode(True)
        writer.SetNameMode(True)
        writer.SetMaterialMode(True)
        writer.SetDimTolMode(bool(tolerances))
        if not writer.Transfer(doc, STEPControl_AsIs):
            raise KernelError("STEP transfer failed")
        if writer.Write(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
            raise KernelError("could not write STEP file")
        _mend_density(path)
    finally:
        Interface_Static.SetCVal_s("write.step.schema", "AP214IS")


def _mend_density(path: str) -> None:
    """Grams a cubic centimetre: the writer puts the powers down as gram
    cubed centimetre squared, which another program may take at its word."""
    import re
    with open(path, "rb") as fh:
        text = fh.read()
    if b"'density measure'" not in text:
        return
    mended = re.sub(rb"(DERIVED_UNIT_ELEMENT\(#\d+,)3\.(\))", rb"\g<1>1.\2",
                    text)
    mended = re.sub(rb"(DERIVED_UNIT_ELEMENT\(#\d+,)2\.(\))",
                    rb"\g<1>-3.\2", mended)
    if mended != text:
        with open(path, "wb") as fh:
            fh.write(mended)


def write_step_parts(parts, path: str, schema: str = "AP214IS",
                     after=None) -> None:
    """A STEP of (name, shape, colour) parts that keeps each one's name and
    colour, as a coloured multi-body part or an assembly's parts open in
    another CAD program or slicer looking as they did here.  ``after`` is
    handed the document and the parts' labels before it is written, to put
    more on them; true from it means there are tolerances to write."""
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())
    labels = []
    for name, shape, colour in parts:
        label = shapes.AddShape(shape, False)
        labels.append(label)
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(str(name)))
        if colour:
            c = str(colour).lstrip("#")
            if len(c) == 3:
                c = "".join(ch * 2 for ch in c)
            r, g, b = (int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
            colours.SetColor(label, Quantity_Color(
                r, g, b, Quantity_TypeOfColor.Quantity_TOC_sRGB),
                XCAFDoc_ColorType.XCAFDoc_ColorSurf)
    more = bool(after(doc, labels)) if after is not None else False
    _write_step_xcaf(doc, path, schema, more)


def write_step_assembly(items, path: str, name: str = "Assembly",
                        schema: str = "AP214IS", after=None) -> None:
    """A STEP of an assembly's (name, placed shape, colour), one product
    with every part a named component of it in its colour.  A part placed
    many times is written once and placed that often.  ``after`` as for
    write_step_parts, handed a (label, the part's own shape) for each."""
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopLoc import TopLoc_Location
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())

    def called(label, text) -> None:
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(str(text)))
    top = shapes.NewShape()
    called(top, name)
    made = []
    for text, shape, colour in items:
        own = shape.Located(TopLoc_Location())
        called_so = str(text).rsplit("/", 1)[-1].rsplit(":", 1)[0]
        part = next((label for was, look, word, label in made
                     if look == colour and word == called_so
                     and was.IsSame(own)), None)
        if part is None:
            part = shapes.AddShape(own, False)
            called(part, called_so)
            c = str(colour or "").lstrip("#")[:6]
            c = "".join(ch * 2 for ch in c) if len(c) == 3 else c
            if len(c) == 6:
                colours.SetColor(part, Quantity_Color(
                    *[int(c[i:i + 2], 16) / 255.0 for i in (0, 2, 4)],
                    Quantity_TypeOfColor.Quantity_TOC_sRGB),
                    XCAFDoc_ColorType.XCAFDoc_ColorSurf)
            made.append((own, colour, called_so, part))
        called(shapes.AddComponent(top, part, shape.Location()), text)
    shapes.UpdateAssemblies()
    more = bool(after(doc, [(label, own) for own, _c, _w, label in made])) \
        if after is not None else False
    _write_step_xcaf(doc, path, schema, more)


def write_step_document(document, path: str, frame=None, schema: str = ""):
    """A part's or an assembly's STEP, with its names and its colours, what
    a part is made of, and its model annotations where it has any, which
    takes AP242.  ``schema`` is AP214 or AP242; "" is whichever it needs.
    Returns a stepgdt.Report of the annotations written and left out."""
    from . import glb, kernel, stepgdt
    if schema not in stepgdt.SCHEMAS:
        raise KernelError("no STEP schema %r: AP214 or AP242" % schema)
    asked = stepgdt.SCHEMAS[schema]
    report = stepgdt.Report()
    if not hasattr(document, "occurrences"):
        own = document.coloured_bodies()
        bodies = own
        if frame is not None:
            bodies = [(n, kernel.into_frame(b, frame), c)
                      for n, b, c in own]
        notes = [] if asked == stepgdt.AP214 else list(document.annotations)

        def after(doc, labels) -> bool:
            stepgdt.material(doc, labels, document.material,
                             document.density)
            report.add(stepgdt.put(
                doc, [(label, was[1], now[1]) for label, was, now
                      in zip(labels, own, bodies)],
                notes, document.shape, document))
            return bool(report.carried)
        write_step_parts(bodies, path, asked or (
            stepgdt.AP242 if notes else stepgdt.AP214), after)
        return report
    items = [(i.get("part") or i["name"], i["shape"] if frame is None
              else kernel.into_frame(i["shape"], frame),
              i["look"].colour) for i in glb.drawn_items(document)]
    if not items:
        raise KernelError("there is nothing to export")
    # moved into another frame every part is a copy, no longer the one its
    # own annotations know
    carried = [] if frame is not None else stepgdt.of_parts(document)
    if asked == stepgdt.AP214:
        carried = [(body, [], *made_of) for body, _n, *made_of in carried]

    def after_all(doc, made) -> bool:
        report.add(stepgdt.put_parts(doc, made, carried))
        return bool(report.carried)
    write_step_assembly(items, path, document.title or "Assembly", asked or (
        stepgdt.AP242 if any(c[1] for c in carried)
        else stepgdt.AP214), after_all)
    return report


def step_colours(path: str):
    """The (name, colour) of each top shape in a STEP, read back through
    XCAF: for checking that the colours went out."""
    from OCP.Quantity import Quantity_Color, Quantity_TypeOfColor
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDF import TDF_Label, TDF_LabelSequence
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import (XCAFDoc_ColorTool, XCAFDoc_ColorType,
                             XCAFDoc_DocumentTool)

    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
    reader = STEPCAFControl_Reader()
    reader.SetColorMode(True)
    reader.SetNameMode(True)
    if reader.ReadFile(path) != IFSelect_ReturnStatus.IFSelect_RetDone:
        raise KernelError("could not read STEP file")
    reader.Transfer(doc)
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    labels = TDF_LabelSequence()
    shapes.GetFreeShapes(labels)
    out = []

    def visit(label):
        name = ""
        attr = TDataStd_Name()
        if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
            name = attr.Get().ToExtString()
        c = Quantity_Color()
        hexa = ""
        for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf,
                     XCAFDoc_ColorType.XCAFDoc_ColorGen):
            if XCAFDoc_ColorTool.GetColor_s(label, kind, c):
                r, g, b = c.Values(Quantity_TypeOfColor.Quantity_TOC_sRGB)
                hexa = "#%02x%02x%02x" % tuple(
                    int(round(v * 255)) for v in (r, g, b))
                break
        out.append((name, hexa))
        kids = TDF_LabelSequence()
        shapes.GetComponents_s(label, kids, False)
        for i in range(1, kids.Length() + 1):
            target = TDF_Label()
            if shapes.GetReferredShape_s(kids.Value(i), target):
                visit(target)
    for i in range(1, labels.Length() + 1):
        visit(labels.Value(i))
    return out


def write_iges(shape: TopoDS_Shape, path: str) -> None:
    IGESControl_Controller.Init_s()
    writer = IGESControl_Writer("MM", 0)
    writer.AddShape(shape)
    writer.ComputeModel()
    if not writer.Write(path):
        raise KernelError("could not write IGES file")


def write_stl(shape: TopoDS_Shape, path: str, deflection: float = 0.05,
              angular: float = 0.3, ascii_mode: bool = False) -> None:
    BRepMesh_IncrementalMesh(shape, deflection, False, angular, True)
    writer = StlAPI_Writer()
    writer.ASCIIMode = ascii_mode
    if not writer.Write(shape, path):
        raise KernelError("could not write STL file")


def write_brep(shape: TopoDS_Shape, path: str) -> None:
    if not BRepTools.Write_s(shape, path):
        raise KernelError("could not write BREP file")


def import_filter() -> str:
    """IMPORT_FILTER with the formats plugins add."""
    from .fileformat import plugin_patterns
    added = plugin_patterns()
    if not added:
        return IMPORT_FILTER
    head, rest = IMPORT_FILTER.split(";;", 1)
    head = head[:-1] + "".join(" " + p for _t, p in added) + ")"
    return ";;".join([head] + ["%s (%s)" % (t, p) for t, p in added]
                     + [rest])


IMPORT_FILTER = (
    "CAD files (*.step *.stp *.iges *.igs *.brep *.kicad_pcb "
    "*.stl *.obj *.3mf);;"
    "STEP (*.step *.stp);;IGES (*.iges *.igs);;BREP (*.brep);;"
    "Meshes (*.stl *.obj *.3mf);;"
    "KiCad board (*.kicad_pcb);;All files (*)"
)
EXPORT_FILTER = (
    "STEP (*.step);;STL (*.stl);;IGES (*.iges);;BREP (*.brep);;All files (*)"
)
