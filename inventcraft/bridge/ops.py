"""What a host can be asked to do, as plain Python over ``inventcraft.core``.

Every op takes the workspace and keyword arguments, and returns a dict
that is safe to send as JSON. A failure is raised as a :class:`BridgeError`
(or any exception, which the host classifies), never returned as a
half-answer.

Units: the API is millimetres and degrees, always. The core already
stores a bare number as millimetres whatever the part's own unit
(``core.units``: only text a *person* types into an inch part is given a
unit), so nothing an agent writes is ever read in the wrong unit, and an
inch part still shows it in inches.
"""

from __future__ import annotations

import base64
import dataclasses
import json
import os
import re
from typing import Any, Callable, Dict, List, Optional, Tuple

from OCP.TopoDS import TopoDS_Iterator

from .. import APP_NAME, __version__
from ..core import edgequery, fileformat, fileio, kernel, sections
from ..core import requirements as reqs
from ..core import rules as core_rules
from ..core.document import Document
from ..core.features import FEATURE_TYPES, SketchFeature
from . import PROTOCOL_VERSION, ir, misses, refs, render, sketchir
from .build import Build, set_properties
from .errors import BridgeError, classify
from .workspace import Entry, Workspace, same_path

OPS: Dict[str, Callable[..., Dict[str, Any]]] = {}


def op(fn):
    OPS[fn.__name__] = fn
    return fn


# ---------------------------------------------------------------- helpers


def _assembly_shape(document) -> Any:
    shapes = [o.placed() for o in getattr(document, "occurrences", [])]
    shapes = [s for s in shapes if s is not None and not s.IsNull()]
    return kernel.compound(shapes) if shapes else None


def seen_shape(entry: Entry):
    """What a picture of the document shows: a part's surfaces as well."""
    if entry.doc_type == "part" and entry.document.quilts:
        return entry.document.everything
    return shape_of(entry)


def shape_of(entry: Entry):
    if entry.doc_type == "part":
        return entry.document.shape
    if entry.doc_type == "assembly":
        return _assembly_shape(entry.document)
    return None


def metrics(shape) -> Dict[str, Any]:
    """Size and topology of a shape, the numbers a change is judged by."""
    if shape is None or shape.IsNull():
        return {"volume": 0.0, "solids": 0, "faces": 0, "edges": 0,
                "bbox": None}
    props = kernel.geometry_properties(shape)
    return {"volume": round(props["volume_mm3"], 3),
            "solids": len(kernel.solids(shape)),
            "faces": len(kernel.faces(shape)),
            "edges": len(kernel.edges(shape)),
            "bbox": [round(v, 4) for v in props["bbox"]],
            "bbox_min": [round(v, 4) for v in props["bbox_min"]]}


def _fmt(v: float) -> str:
    if abs(v - round(v)) < 1e-6:
        return "{:,}".format(int(round(v))).replace(",", " ")
    return ("%.3f" % v).rstrip("0").rstrip(".")


def _signed(v: float) -> str:
    return ("+" if v >= 0 else "-") + _fmt(abs(v))


def _units(entry: Entry) -> Dict[str, str]:
    return {"api": "mm", "document": getattr(entry.document, "units", "mm")}


def _need_part(entry: Entry) -> Document:
    if entry.doc_type != "part":
        raise BridgeError("WRONG_TYPE",
                          "%s is a %s; this works on parts"
                          % (entry.handle, entry.doc_type))
    return entry.document


def _check_revision(entry: Entry, expected: Optional[int]) -> None:
    if expected is not None and int(expected) != entry.revision:
        changes = _changes_since(entry, int(expected))
        said = (" (%s)" % changes["summary"]) if changes else ""
        extra: Dict[str, Any] = {"revision": entry.revision}
        if changes:
            extra["changes"] = changes
        raise BridgeError(
            "STALE_REVISION",
            "%s is at revision %d, not %d: it changed since it was read%s"
            % (entry.handle, entry.revision, int(expected), said),
            ["Read it again (model_tree) before changing it."
             + (" `changes` says what moved." if changes else "")],
            **extra)


def _changes_since(entry: Entry, expected: int) -> Optional[Dict[str, Any]]:
    """What moved in a document since revision ``expected``: the features
    added, removed or edited and the parameters changed, from the same
    comparison ``diff`` makes. None when that revision is no longer kept
    (or the document is not a part)."""
    if entry.doc_type != "part" or expected not in entry.history:
        return None
    try:
        got = _compare(entry, expected, "current")
    except Exception:
        return None
    if got["same"]:
        return {"summary": "nothing visible changed", "same": True}
    params = got["parameters"]
    return {
        "since_revision": expected,
        "added": [i["name"] for i in got["added"]],
        "removed": [i["name"] for i in got["removed"]],
        "edited": [{"name": c["name"], "fields": sorted(c["fields"])}
                   for c in got["changed"]],
        "moved": got["moved"],
        "parameters": params,
        "summary": got["summary"].split(" | ", 1)[-1]
        if " | " in got["summary"] else got["summary"]}


def _absolute(path: str, what: str) -> str:
    if not path or not os.path.isabs(path):
        raise BridgeError("BAD_PATH", "%s needs an absolute path, not %r"
                          % (what, path))
    return os.path.normpath(path)


# ---------------------------------------------------------------- session


@op
def ping(ws: Workspace) -> Dict[str, Any]:
    return {"ok": True}


@op
def status(ws: Workspace, project: bool = False) -> Dict[str, Any]:
    rows = ws.listing()
    if project:
        project_ops.project_rows(ws, rows)
    return {"app": APP_NAME, "version": __version__,
            "protocol": PROTOCOL_VERSION, "host": "headless",
            "pid": os.getpid(),
            "units": "API lengths are mm, angles degrees",
            "documents": rows}


@op
def new_document(ws: Workspace, type: str = "part", units: str = "mm",
                 name: str = "", up: str = "Z") -> Dict[str, Any]:
    if type not in ("part", "assembly"):
        raise BridgeError("NOT_YET", "new %s documents come in a later "
                          "phase; parts and assemblies are supported now"
                          % type)
    from ..core import units as ucore
    if type == "assembly":
        from ..core.assembly import AssemblyDocument
        doc = AssemblyDocument()
    else:
        doc = Document()
    doc.units = ucore.known(units)
    call_it(doc, name)
    if str(up).upper() not in ("Z", "Y"):
        raise BridgeError("BAD_VALUE", "up is \"Z\" or \"Y\", not %r" % up)
    if str(up).upper() == "Y":
        from ..core.project import view_for_up
        doc.view = view_for_up("Y")
    entry = ws.add(doc, type)
    return {"doc": entry.handle, "revision": entry.revision,
            "units": _units(entry), "up": str(up).upper(),
            **({"name": doc.title} if name else {})}


def call_it(doc: Any, name: str) -> None:
    """The name a new document is given: its title, and what it is shown
    as until it is saved, without what a file name cannot have."""
    name = str(name or "").strip()
    if name:
        doc.properties["Title"] = name
        doc.called = " ".join(re.sub(
            r'[\\/:*?"<>|\x00-\x1f]+', " ", name).split()).strip(" .")


def _part_warnings(entry: Entry) -> List[str]:
    if entry.doc_type != "part":
        return []
    report = getattr(entry.document, "last_report", None)
    return list(getattr(report, "warnings", ()))


@op
def open_document(ws: Workspace, path: str) -> Dict[str, Any]:
    path = _absolute(path, "open_document")
    held = ws.by_path(path)
    if held is not None:
        ws.active = held.handle
        warnings = _part_warnings(held)
        return {"doc": held.handle, "revision": held.revision,
                "already_open": True, "type": held.doc_type,
                **({"warnings": warnings} if warnings else {})}
    if not os.path.exists(path):
        raise BridgeError("NOT_FOUND", "no such file: %s" % path)
    from ..core import meshimport, plugins, stepimport
    if os.path.splitext(path)[1].lower() in stepimport.FOREIGN:
        return _open_foreign(ws, path)
    if meshimport.is_mesh(path):
        return _open_mesh(ws, path)
    if plugins.format_for(path) is not None:
        return _open_with_plugin(ws, path)
    off = plugins.registry().switched_off_for(path)
    if off is not None:
        raise BridgeError(
            "PLUGIN_OFF", "%s files are opened by the %s plugin, which is "
            "switched off" % (os.path.splitext(path)[1].lower(), off.name),
            ["Ask the user to switch it on: Plugins tab > Manage Plugins > "
             "Switch On; then call open_document again."])
    document = open_file(path)
    kind = fileformat.type_for_path(path) or "part"
    kind = {fileformat.PART: "part", fileformat.ASSEMBLY: "assembly",
            fileformat.DRAWING: "drawing"}.get(kind, kind)
    if kind == "assembly" and hasattr(document, "rebuild"):
        document.rebuild()
    entry = ws.add(document, kind)
    _foreign_code(entry)
    out = {"doc": entry.handle, "type": kind, "revision": entry.revision,
           "units": _units(entry)}
    waiting = _waiting(entry)
    if waiting:
        out["waiting_for_trust"] = waiting
        out["note"] = ("its code features do not run until the user allows "
                       "them in the app (icLogic panel); they are reported "
                       "as waiting for trust, not as broken")
    report = getattr(document, "last_report", None)
    if report is not None and getattr(report, "errors", None):
        out["rebuild_errors"] = [{"feature": fid, "error": msg}
                                 for fid, msg in report.errors]
    warnings = _link_trouble(entry) + _part_warnings(entry)
    if warnings:
        out["warnings"] = warnings
    return out


def _open_foreign(ws: Workspace, path: str) -> Dict[str, Any]:
    """A STEP, IGES or BREP file, as the app opens one: one body as a new
    part, not saved yet; several as an assembly of parts, written into a
    new folder beside the file, never over an earlier one."""
    from ..core import stepimport
    from ..core.features import ImportFeature
    placements, solids = stepimport.survey(path)
    if placements or solids > 1:
        folder = stepimport.default_folder(path)
        try:
            top = stepimport.import_assembly(path, folder)
        except Exception as exc:                        # noqa: BLE001
            raise BridgeError("IMPORT_FAILED", "%s could not be opened: %s"
                              % (os.path.basename(path), exc)) from exc
        out = open_document(ws, top)
        made = sorted(os.path.join(at, n) for at, _d, some in
                      os.walk(folder) for n in some
                      if n.lower().endswith(tuple(
                          fileformat.EXTENSIONS.values())))
        out.update(imported_from=path, folder=folder, made=len(made))
        left = stepimport.LEFT_OUT.get(os.path.abspath(path))
        if left:
            out["left_out"] = list(left)
        return out
    document = Document()
    feature = ImportFeature()
    feature.path, feature.operation = path, "new"
    feature.name = stepimport._stem(path)
    document.add_feature(feature)
    report = document.rebuild()
    if not report.ok:
        raise BridgeError("IMPORT_FAILED", "%s could not be opened: %s"
                          % (os.path.basename(path), report.message))
    entry = ws.add(document, "part")
    return {"doc": entry.handle, "type": "part", "revision": entry.revision,
            "units": _units(entry), "imported_from": path,
            "note": "a new part holding the file's one body, not saved yet: "
                    "save_document() keeps it. recognize() makes features "
                    "of it"}


def _open_mesh(ws: Workspace, path: str) -> Dict[str, Any]:
    """An STL, OBJ or 3MF as a new part: a solid, or past what the app
    advises for one the triangles only."""
    from ..core import meshimport
    from ..core.features import ImportFeature
    try:
        many = meshimport.read(path).triangles
    except Exception as exc:                            # noqa: BLE001
        raise BridgeError("IMPORT_FAILED", "%s could not be opened: %s"
                          % (os.path.basename(path), exc)) from exc
    document = Document()
    feature = ImportFeature()
    feature.path, feature.operation = path, "new"
    feature.name = os.path.splitext(os.path.basename(path))[0]
    feature.mesh_only = many > meshimport.SOLID_ADVISED
    document.add_feature(feature)
    report = document.rebuild()
    if not report.ok:
        raise BridgeError("IMPORT_FAILED", "%s could not be opened: %s"
                          % (os.path.basename(path), report.message))
    entry = ws.add(document, "part")
    warnings = misses.left_out(document, [feature.id])
    return {"doc": entry.handle, "type": "part", "revision": entry.revision,
            "units": _units(entry), "imported_from": path,
            "triangles": many,
            "note": "a new part, not saved yet: save_document() keeps it. " + (
                "Too many triangles for a solid: they are there to look at "
                "and measure, nothing can be cut. For a solid build "
                "{\"op\": \"import\", \"path\": ..., \"mesh_target\": %d} "
                "in a new part" % meshimport.SOLID_ADVISED
                if feature.mesh_only else
                "Its round holes are rings of flat facets: build "
                "{\"op\": \"convert_mesh\"} makes them round"),
            **({"warnings": warnings} if warnings else {})}


def _open_with_plugin(ws: Workspace, path: str) -> Dict[str, Any]:
    """Another system's file a plugin reads (an Inventor part, say):
    written out as InventCraft documents in a new folder beside it, and
    the top one opened.  A download the plugin needs is not asked for
    here; the person allows it in the app once."""
    from ..core import plugins, stepimport
    folder = stepimport.default_folder(path)
    try:
        done = plugins.open_foreign(path, folder, confirm=lambda q: False)
    except Exception as exc:                            # noqa: BLE001
        raise BridgeError(
            "IMPORT_FAILED", "%s could not be opened: %s"
            % (os.path.basename(path), exc),
            ["A reader a plugin downloads is allowed in the app: open one "
             "such file there once (File > Open)."]) from exc
    out = open_document(ws, done["path"])
    out.update(imported_from=path, folder=folder, made=done["made"],
               report=done["notes"])
    return out


def open_file(path: str):
    """Whichever document a file holds. ``open_any`` hands an .icdraw to
    the older drawing class that still lives in core/assembly.py (a test
    pins that), so a drawing is opened here with the real one."""
    from ..core.assembly import open_any
    if fileformat.peek(path).type == fileformat.DRAWING:
        from ..core.drawing import DrawingDocument as SheetDrawing
        return SheetDrawing.load(path)
    return open_any(path)


def _refuse_app_file(target: str, app_open: Any, what: str) -> None:
    """A headless host never writes over a file the app has open: the
    app's copy and this one would drift apart, and whichever saved last
    would win without anyone seeing it (plan section 3)."""
    for held in app_open or ():
        if isinstance(held, dict):
            where, handle = held.get("path", ""), held.get("doc", "")
        else:
            where, handle = str(held), ""
        if same_path(where, target):
            raise BridgeError(
                "FILE_OPEN_IN_APP",
                "%s is open in the app%s; %s from a headless host would "
                "leave two copies of one file" % (
                    target, " as %s" % handle if handle else "", what),
                ["Edit the app's copy%s and save it from there "
                 "(save_document with that handle)." % (
                     " (%s)" % handle if handle else ""),
                 "Or use a different path."])


@op
def save_document(ws: Workspace, doc: str = "", path: str = "",
                  overwrite: bool = False, app_open: Any = None
                  ) -> Dict[str, Any]:
    entry = ws.get(doc)
    target = _absolute(path, "save_document") if path else entry.path
    if not target:
        raise BridgeError("BAD_PATH", "this document has never been saved",
                          ["Give an absolute path ending in .icpart."])
    target = fileformat.ensure_extension(target, entry.document.doc_type)
    _refuse_app_file(target, app_open, "saving over it")
    is_own = bool(entry.path) and os.path.normcase(
        os.path.abspath(entry.path)) == os.path.normcase(target)
    if os.path.exists(target) and not is_own and not overwrite:
        raise BridgeError(
            "WOULD_OVERWRITE", "%s already exists" % target,
            ["Saving over another file cannot be undone. Pass "
             "overwrite: true only if the user asked for it."])
    written = entry.document.save(target)
    return {"doc": entry.handle, "path": written,
            "revision": entry.revision}


@op
def export(ws: Workspace, path: str, doc: str = "",
           overwrite: bool = False, app_open: Any = None,
           frame: str = "", about: str = "",
           publish: Optional[Dict[str, Any]] = None,
           schema: str = "", keep_position: bool = False
           ) -> Dict[str, Any]:
    if publish is not None:
        return _publish(ws.get(doc), path, about, overwrite, dict(publish))
    if str(path).lower().endswith(".html"):
        return _project_page(path, about, overwrite)
    entry = ws.get(doc)
    if entry.doc_type == "drawing":
        raise BridgeError("WRONG_TYPE", "%s is a drawing" % entry.handle,
                          ["drawing_export() writes it as PDF, DXF, SVG "
                           "or PNG."])
    path = _absolute(path, "export")
    _refuse_app_file(path, app_open, "exporting onto it")
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".step", ".stp", ".stl", ".iges", ".igs", ".brep",
                   ".urdf", ".3mf", ".glb"):
        raise BridgeError("BAD_FORMAT", "cannot export %r" % ext,
                          ["Formats: .step .stl .3mf .glb .iges .brep, and .urdf "
                           "for an assembly"])
    if os.path.exists(path) and not overwrite:
        raise BridgeError("WOULD_OVERWRITE", "%s already exists" % path,
                          ["Pass overwrite: true only if the user asked."])
    if ext == ".urdf":
        if entry.doc_type != "assembly":
            raise BridgeError("WRONG_TYPE", "URDF is written from an "
                              "assembly: each component a link")
        from ..core import urdf
        done = urdf.export(entry.document, path)
        return {"path": path, "bytes": os.path.getsize(path),
                "links": done["links"], "meshes": done["meshes"],
                "base": done["base"],
                "note": "meshes in the meshes folder beside it; joints are "
                        "fixed, change a joint's type in the file to move"}
    shape = shape_of(entry)
    if shape is None:
        raise BridgeError("NO_BODY", "there is nothing to export")
    system = None
    if frame:
        # written with the UCS's origin and axes for the file's own
        systems = getattr(entry.document, "coordinate_systems", dict)()
        system = systems.get(frame)
        if system is None:
            raise BridgeError("BAD_REF", "no coordinate system %r" % frame,
                              ["UCS here: %s" % (", ".join(systems)
                                                 or "none")])
        if ext in (".glb", ".3mf"):
            raise BridgeError("BAD_VALUE", "a %s file is not written in a "
                              "UCS" % ext, ["Use .step, .stl, .iges or "
                                            ".brep."])
        from ..core import kernel
        shape = kernel.into_frame(shape, system)
    if ext == ".glb":
        from ..core import glb
        done = glb.export(entry.document, path)
        return {"path": path, **done}
    coloured = getattr(entry.document, "coloured_bodies", None)
    if ext == ".3mf":
        from ..core import threemf
        if entry.doc_type == "assembly":
            threemf.write_assembly(path, entry.document, keep=keep_position)
        else:
            threemf.write(path, threemf.at_origin(
                threemf.pieces_of(entry.document), keep_position))
    elif ext in (".step", ".stp") and (coloured is not None
                                       or entry.doc_type == "assembly"):
        # a part's solids, or an assembly's parts, by name and colour
        if schema not in ("", "AP214", "AP242"):
            raise BridgeError("BAD_VALUE", "schema is AP214 or AP242")
        report = fileio.write_step_document(entry.document, path, system,
                                            schema)
        done = {"path": path, "bytes": os.path.getsize(path)}
        if report.carried or report.left_out:
            done["annotations"] = {
                "sizes": report.sizes, "datums": report.datums,
                "frames": report.frames, "left_out": report.left_out}
        return done
    else:
        fileio.write_shape(shape, path)
    out = {"path": path, "bytes": os.path.getsize(path)}
    if ext in (".stl", ".3mf"):
        out["note"] = ("Not checked for printing: inspect(printer=\"Bambu "
                       "A1\", up=\"+Z\") gives the overhangs that way up, "
                       "the steepest and where.")
    return out


def _publish(entry: Entry, path: str, about: str, overwrite: bool,
             want: Dict[str, Any]) -> Dict[str, Any]:
    """What a model site asks for, in <path>/Publish/<name>: a file for
    each part to print, pictures and the words (core.publish)."""
    from . import render, shade
    from ..core import publish
    if entry.doc_type == "drawing":
        raise BridgeError("WRONG_TYPE", "%s is a drawing" % entry.handle,
                          ["Publish the part or assembly it draws."])
    extra = set(want) - {"name", "tags", "licence", "format"}
    if extra:
        raise BridgeError("BAD_VALUE", "publish has no %s"
                          % ", ".join(sorted(extra)),
                          ["publish: {name, tags [..], licence, format "
                           "3mf|stl}; about is the description."])
    licence = want.get("licence") or publish.LICENCES[0]
    if licence not in publish.LICENCES:
        raise BridgeError("BAD_VALUE", "no licence %r" % licence,
                          ["Licences: %s" % ", ".join(publish.LICENCES)])
    folder = _absolute(path, "export")
    if not os.path.isdir(folder):
        raise BridgeError("BAD_VALUE", "there is no folder %s" % folder,
                          ["path is the folder the Publish folder goes in."])
    name = str(want.get("name") or getattr(entry.document, "title", "")
               or "Model").strip()
    target = os.path.join(folder, publish.FOLDER, publish.safe(name))
    if os.path.isdir(target) and os.listdir(target) and not overwrite:
        raise BridgeError("WOULD_OVERWRITE", "%s already exists" % target,
                          ["Pass overwrite: true only if the user asked."])
    if shape_of(entry) is None:
        raise BridgeError("NO_BODY", "there is nothing to publish")
    pictures = []
    for label, view in publish.VIEWS:
        direction, up = render.view_direction(
            view, getattr(entry.document, "view", None), None)
        pictures.append((label, shade.render_items(
            _drawn_items(entry), direction, up, (1600, 1200))[0]))
    tags = want.get("tags") or []
    try:
        done = publish.prepare(
            entry.document, folder, name, about,
            publish.split_tags(tags) if isinstance(tags, str) else tags,
            licence, str(want.get("format") or "3mf"), pictures)
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    return {"path": done.folder, "models": done.models,
            "pictures": done.pictures, "text": done.text,
            "left_out": done.skipped,
            "note": "nothing was uploaded: the user puts these on the site"}


def _project_page(path: str, about: str, overwrite: bool
                  ) -> Dict[str, Any]:
    """The folder the page goes in, on one page (core.projectpage)."""
    from ..core import project, projectpage
    path = _absolute(path, "export")
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise BridgeError("BAD_VALUE", "there is no folder %s" % folder,
                          ["A project page describes the folder it is put "
                           "in: save the documents there first."])
    if os.path.exists(path) and not overwrite:
        raise BridgeError("WOULD_OVERWRITE", "%s already exists" % path,
                          ["Pass overwrite: true only if the user asked."])
    title = ""
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(project.EXTENSION):
            try:
                held = project.Project.load(os.path.join(folder, name))
                title, about = held.name, about or held.about
                break
            except project.ProjectError:
                continue
    try:
        projectpage.write(folder, title, about, path=path)
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    return {"path": path, "bytes": os.path.getsize(path),
            "note": "made from the files as they are saved"}


@op
def pack_and_go(ws: Workspace, path: str, doc: str = "", file: str = "",
                include_drawings: bool = False, search_dir: str = "",
                overwrite: bool = False) -> Dict[str, Any]:
    """A saved file and everything it uses, in one zip (Inventor's Pack and
    Go): components, drawn models, derived and adaptive sources, followed
    all the way down, laid out as on disk."""
    from ..core import packandgo
    if file:
        source = _absolute(file, "pack_and_go")
    else:
        entry = ws.get(doc)
        source = getattr(entry.document, "path", "") or ""
        if not source:
            raise BridgeError("NOT_SAVED", "%s has never been saved"
                              % entry.handle,
                              ["save_document() it first: Pack and Go packs "
                               "files as they are on disk."])
        if getattr(entry.document, "modified", False):
            raise BridgeError("UNSAVED_CHANGES", "%s has unsaved changes"
                              % entry.handle,
                              ["save_document() first, so the zip holds "
                               "what is on screen."])
    if not os.path.isfile(source):
        raise BridgeError("NOT_FOUND", "no such file: %s" % source)
    path = _absolute(path, "pack_and_go")
    if os.path.splitext(path)[1].lower() != ".zip":
        raise BridgeError("BAD_FORMAT", "Pack and Go writes a .zip")
    if os.path.exists(path) and not overwrite:
        raise BridgeError("WOULD_OVERWRITE", "%s already exists" % path,
                          ["Pass overwrite: true only if the user asked."])
    report = packandgo.pack(source, path, include_drawings,
                            search_dir or None)
    return {"path": path, "bytes": os.path.getsize(path),
            "files": [os.path.relpath(f, report.root).replace(os.sep, "/")
                      if not f in report.outside else os.path.basename(f)
                      for f in report.files],
            "missing": report.missing, "other_drive": report.outside,
            "summary": "packed %s into %s" % (report.summary(),
                                              os.path.basename(path))}


@op
def close_document(ws: Workspace, doc: str = "",
                   discard: bool = True) -> Dict[str, Any]:
    entry = ws.get(doc)
    if not discard and getattr(entry.document, "modified", False):
        raise BridgeError("BAD_VALUE", "%s has changes that are not saved"
                          % entry.handle,
                          ["save_document first, or leave discard out."])
    ws.close(entry.handle)
    return {"closed": entry.handle,
            "unsaved_changes_dropped": bool(
                getattr(entry.document, "modified", False))}


# ---------------------------------------------------------------- reading


def _material_hints(asked: str, known) -> List[str]:
    """Close names first, then the whole list, each name quoted.

    Some names hold commas ("Steel, Mild"), so a comma-joined list read
    as more, shorter names: an agent asked for "Steel" and for
    "Aluminum 6061" before it found the real ones.
    """
    import difflib
    names = sorted(known)
    low = asked.lower()
    close = [n for n in names if n.lower().startswith(low)
             or low in n.lower().split(", ")[0]]
    close += [n for n in difflib.get_close_matches(asked, names, 3, 0.6)
              if n not in close]
    hints = []
    if close:
        hints.append("Did you mean %s?" % " or ".join('"%s"' % n
                                                     for n in close[:3]))
    hints.append("Known (ic://materials): %s" % "; ".join(
        '"%s"' % n for n in names))
    return hints


def _parameters(document: Document) -> List[Dict[str, Any]]:
    document.params.evaluate_all()
    out = []
    for name in document.params.names():
        p = document.params[name]
        item = {"name": name, "expression": p.expression,
                "value": round(p.value, 6)}
        if p.comment:
            item["comment"] = p.comment
        if p.control:
            item["control"] = p.control
        if p.link_file:
            item["linked"] = {"file": p.link_file, "name": p.link_name}
            if p.link_error:
                item["link_error"] = p.link_error
        tol = (getattr(document, "tolerances", {}) or {}).get(name)
        if tol:
            item["tolerance"] = tol
            try:
                from ..core import tolerance as tollib
                item["limits"] = [round(v, 6) for v in
                                  tollib.limits(p.value, tol)]
            except Exception:                           # noqa: BLE001
                pass
        if p.error:
            item["error"] = p.error
            from ..core.params import explain
            scope = {k: v for k, v in document.parameter_scope().items()
                     if k != name} if hasattr(document, "parameter_scope") \
                else {}
            try:
                item["why"] = explain(p.expression, scope, document.params,
                                      name)
            except Exception:                           # noqa: BLE001
                pass
        out.append(item)
    # model parameters with a tolerance: the dimensions a drawing tolerances
    for name, tol in sorted((getattr(document, "tolerances", {}) or {})
                            .items()):
        if name in document.params:
            continue
        try:
            lo, hi = document.tolerance_limits(name)
            out.append({"name": name, "model": True, "tolerance": tol,
                        "limits": [round(lo, 6), round(hi, 6)]})
        except Exception:                               # noqa: BLE001
            pass
    return out


@op
def model_tree(ws: Workspace, doc: str = "") -> Dict[str, Any]:
    entry = ws.get(doc)
    d = entry.document
    out: Dict[str, Any] = {"doc": entry.handle, "type": entry.doc_type,
                           "revision": entry.revision,
                           "units": _units(entry), "path": entry.path}
    if entry.doc_type == "part":
        errors = dict(getattr(d.last_report, "errors", []) or [])
        feats = []
        for f in d.features:
            item = {"id": f.id, "name": f.name, "type": f.type_name,
                    "summary": f.summary()}
            if getattr(f, "intent", ""):
                item["why"] = f.intent
            if f.suppressed:
                item["suppressed"] = True
            err = errors.get(f.id) or getattr(f, "error", "")
            if err and core_rules.WAITING_FOR_TRUST in err:
                item["waiting_for_trust"] = True
            elif err:
                item["error"] = err
            deps = f.depends_on()
            if deps:
                item["uses"] = deps
            feats.append(item)
        out["features"] = feats
        out["parameters"] = _parameters(d)
        out["bodies"] = [getattr(b, "name", str(i))
                         for i, b in enumerate(d.bodies)]
        if d.quilts:
            out["surfaces"] = [q.name for q in d.quilts]
        if d.requirements:
            out["requirements"] = reqs.summary(
                d.last_report.requirements or reqs.check(d))
    elif entry.doc_type == "assembly":
        out.update(assembly_ops.tree(entry))
    elif entry.doc_type == "drawing":
        out.update(drawing_ops.tree(entry))
    if entry.doc_type == "part" and len(d.model_states) > 1:
        out["model_states"] = state_ops.summary_of(d)
    return out


@op
def properties(ws: Workspace, doc: str = "",
               parameters: Optional[Dict[str, Any]] = None,
               remove: Optional[List[str]] = None,
               props: Optional[Dict[str, str]] = None,
               material: str = "",
               expected_revision: Optional[int] = None,
               appearance: str = "",
               body_colours: Optional[Dict[str, str]] = None,
               print_as: Optional[Dict[str, Any]] = None,
               section_views: Optional[Dict[str, Any]] = None,
               rename: Optional[Dict[str, str]] = None,
               update_links: bool = False) -> Dict[str, Any]:
    """Read, or change, parameters, iProperties, material, appearance,
    each solid's own colour and the section views kept in the file."""
    entry = ws.get(doc)
    if update_links:
        changed = _update_links(entry)
        out = properties(ws, doc, parameters, remove, props, material, None,
                         appearance, body_colours, print_as, section_views,
                         rename)
        out["links_updated"] = changed
        return out
    if rename:
        _check_revision(entry, expected_revision)
        _rename_parameters(entry, rename)
        expected_revision = None
    kept = _sections(entry, section_views)
    rest = (parameters, remove, props, material, appearance, body_colours,
            print_as)
    if kept is not None and not any(rest):
        _check_revision(entry, expected_revision)
    out = _properties(ws, entry, expected_revision, *rest)
    if kept is not None:
        d = entry.document
        if not any(rest):
            d.push_undo()
        for name, view in kept.items():
            if view is None:
                d.section_views.pop(name, None)
            else:
                d.section_views[name] = view
        d.modified = True
        entry.touch()
        out["revision"] = entry.revision
    if getattr(entry.document, "section_views", None):
        out["section_views"] = list(entry.document.section_views)
    return out


def _update_links(entry: Entry) -> List[str]:
    """What is taken from other files read again: parameters and, in an
    assembly, the parts. In words, what changed."""
    from ..core import paramlink
    d = entry.document
    if entry.doc_type not in ("part", "assembly"):
        raise BridgeError("WRONG_TYPE", "a drawing's views are brought up "
                          "to date with drawing_update()")
    was = {p.name: p.expression for p in d.params}
    files = d.behind() if entry.doc_type == "assembly" else []
    changed = paramlink.refresh(d)
    if files:
        d.library.forget()
    if files or changed:
        d.rebuild()
        entry.touch()
    return ["%s is %s, was %s" % (n, d.params[n].expression, was.get(n))
            for n in changed] + [
                "%s changed on disk" % os.path.basename(f) for f in files] \
        + _link_trouble(entry)


def _rename_parameters(entry: Entry, names: Dict[str, str]) -> None:
    """Parameters renamed, in every expression that reads them too."""
    d = entry.document
    if entry.doc_type not in ("part", "assembly"):
        raise BridgeError("WRONG_TYPE", "a drawing has no parameters")
    d.push_undo()
    before = d.snapshot()
    try:
        for old, new in names.items():
            d.rename_parameter(str(old), str(new))
    except Exception as exc:
        d.load_dict(json.loads(before))
        if d._undo:
            d._undo.pop()
        d.rebuild()
        raise BridgeError("BAD_NAME", str(exc), [
            "Parameters: %s" % ", ".join(p.name for p in d.params)])
    d.rebuild()
    entry.touch()


def _sections(entry: Entry, given: Optional[Dict[str, Any]]
              ) -> Optional[Dict[str, Any]]:
    """Named cuts as the file keeps them, or None for a name let go."""
    if not given:
        return None
    if not hasattr(entry.document, "section_views"):
        raise BridgeError("WRONG_TYPE", "section views are kept in a part "
                          "or an assembly",
                          ["drawing_section_view() cuts a drawing's view."])
    import numpy as np
    from . import render, shade
    towards = -np.asarray(render.view_direction(
        "iso", getattr(entry.document, "view", None), None)[0], float)
    out: Dict[str, Any] = {}
    for name, spec in given.items():
        if not spec:
            if name not in entry.document.section_views:
                raise BridgeError("BAD_REF", "no section view %r" % name,
                                  ["Kept: %s" % (", ".join(
                                      entry.document.section_views)
                                      or "none")])
            out[name] = None
            continue
        gone, at = shade.section_plane(spec, towards)
        side = min(range(3), key=lambda i: abs(gone[i]))
        across = np.cross(gone, np.eye(3)[side])
        across = across / np.linalg.norm(across)
        out[name] = {"kind": "half", "cuts": [{
            "origin": [float(c) for c in gone * at],
            "normal": [float(c) for c in gone],
            "xdir": [float(c) for c in across],
            "keep": [float(-c) for c in gone],
            "offset": 0.0, "angle": 0.0, "flipped": False}]}
    return out


def _properties(ws: Workspace, entry: Entry,
                expected_revision: Optional[int], parameters: Any,
                remove: Any, props: Any, material: str, appearance: str,
                body_colours: Any, print_as: Any) -> Dict[str, Any]:
    if entry.doc_type == "assembly":
        return assembly_ops.properties(ws, entry, parameters, remove, props,
                                       material, expected_revision,
                                       appearance)
    if entry.doc_type == "drawing":
        if appearance:
            raise BridgeError("WRONG_TYPE", "a drawing has no appearance")
        return drawing_ops.properties(ws, entry, parameters, remove, props,
                                      material, expected_revision)
    d = _need_part(entry)
    changed = bool(parameters or remove or props or material or appearance
                   or body_colours or print_as)
    sizes = bool(parameters or remove)
    said: Dict[str, Any] = {}
    if sizes:
        size, had = metrics(d.shape), set(d.params.names())
        lost, pieces = misses.lost_cuts(d), misses.pieces_of(d)
    if changed:
        _check_revision(entry, expected_revision)
        d.push_undo()
        before = d.snapshot()
        job = Build(entry)
        try:
            for name, spec in (parameters or {}).items():
                expr, comment = _given(name, spec)
                tol = spec.get("tolerance") if isinstance(spec, dict) \
                    else None
                if tol is not None and expr is None and comment is None:
                    # a tolerance alone: on a user or a model parameter
                    try:
                        d.set_tolerance(name, str(tol))
                    except ValueError as exc:
                        raise BridgeError("BAD_VALUE", str(exc))
                    continue
                if expr is not None:
                    # the same storage rule as build: nothing an inch part
                    # keeps can be read in the wrong unit
                    unit = getattr(d.params[name], "unit", "mm") \
                        if name in d.params else "mm"
                    expr = job.stored(expr, {"deg": "angle", "ul": "count"}
                                      .get(unit, "length"), name)
                if name in d.params:
                    if expr is not None:
                        d.params.set_expression(name, str(expr))
                    if comment is not None:
                        d.params[name].comment = str(comment)
                elif expr is not None:
                    d.params.add(name, str(expr), comment=comment or "")
                else:
                    raise BridgeError("BAD_VALUE", "%s needs an expression"
                                      % name)
                if tol is not None:
                    d.params.evaluate_all()
                    try:
                        d.set_tolerance(name, str(tol))
                    except ValueError as exc:
                        raise BridgeError("BAD_VALUE", str(exc))
            for name in (remove or []):
                if name in d.params:
                    d.params.remove(name)
            set_properties(d, props, material, appearance)
            names = [b.name for b in getattr(d, "bodies", []) or []]
            for name, colour in (body_colours or {}).items():
                if names and name not in names:
                    raise BridgeError("BAD_VALUE", "no solid %r: %s"
                                      % (name, ", ".join(names)))
                if colour:
                    if not (isinstance(colour, str) and colour.startswith(
                            "#") and len(colour) == 7):
                        raise BridgeError("BAD_VALUE", "%s: a colour is "
                                          "\"#rrggbb\"" % name)
                    d.body_colours[name] = colour
                else:
                    d.body_colours.pop(name, None)
            for name, settings in (print_as or {}).items():
                if names and name not in names:
                    raise BridgeError("BAD_VALUE", "no solid %r: %s"
                                      % (name, ", ".join(names)))
                if not isinstance(settings, dict):
                    settings = {"as": settings}
                try:
                    d.set_print_area(name, settings)
                except ValueError as exc:
                    raise BridgeError("BAD_VALUE", "%s: %s" % (name, exc))
            bad = [p for p in _parameters(d) if p.get("error")]
            if bad:
                raise BridgeError("BAD_EXPRESSION", "; ".join(
                    "%s: %s" % (p["name"], p["error"]) for p in bad))
            d.rebuild()
        except Exception:
            d.load_dict(json.loads(before))
            d._undo.pop() if d._undo else None
            d.rebuild()
            raise
        entry.touch()
    if sizes:
        said = _what_it_did(entry, size, had, lost, pieces)
        gone = [n for n in remove or [] if n not in had]
        if gone:
            said.setdefault("warnings", []).append(
                "no parameter %s to remove" % ", ".join(map(str, gone)))
    return {"doc": entry.handle, "revision": entry.revision, **said,
            "parameters": _parameters(d), "properties": dict(d.properties),
            "material": d.material, "appearance": d.appearance,
            "colour": d.material_appearance.colour,
            "body_colours": dict(getattr(d, "body_colours", {}) or {}),
            **({"print_as": {k: dict(v) for k, v in d.print_areas.items()}}
               if getattr(d, "print_areas", None) else {}),
            "rebuild": _report(d),
            **({"reqs": _requirements(d)["summary"]}
               if d.requirements else {})}


def _given(name: str, spec: Any) -> tuple:
    """A parameter as properties() is given it: (expression, comment)."""
    if not isinstance(spec, dict):
        return spec, None
    unknown = set(spec) - {"expression", "value", "comment", "tolerance"}
    if unknown:
        raise BridgeError("BAD_VALUE", "parameter %s: unknown field(s) %s"
                          % (name, ", ".join(sorted(map(str, unknown)))),
                          ["Known: expression, comment, tolerance."])
    return spec.get("expression", spec.get("value")), spec.get("comment")


def _what_it_did(entry: Entry, before: Dict[str, Any], names: set,
                 lost: Dict[int, str], pieces: Dict[str, int]
                 ) -> Dict[str, Any]:
    """New parameter values as build() would tell it: the summary line, the
    names made and what went wrong with the solid."""
    d = entry.document
    after = metrics(d.shape)
    now = d.params.names()
    warnings = misses.stray_parameters(d, names)
    if after["solids"]:
        # every cut may have been moved by them
        warnings += [text for fid, text in misses.lost_cuts(
            d, [f.id for f in d.features]).items() if text != lost.get(fid)]
        if after["volume"] < before["volume"]:
            warnings += misses.came_apart(pieces, misses.pieces_of(d))
    errors = d.last_report.errors
    out: Dict[str, Any] = {}
    made = [n for n in now if n not in names]
    if made:
        out["created_parameters"] = made
    if warnings:
        out["warnings"] = warnings
    bits = ["FAILED: %s" % "; ".join(str(m) for _f, m in errors)
            if errors else "ok",
            "V %s mm³ (%s) | %d solid%s" % (
                _fmt(after["volume"]),
                _signed(after["volume"] - before["volume"]),
                after["solids"], "" if after["solids"] == 1 else "s"),
            "rev %d" % entry.revision]
    if warnings:
        bits.append("WARNING: %s" % warnings[0])
    out["summary"] = " | ".join(bits)
    return out


def _requirements(d: Document) -> Dict[str, Any]:
    results = list(getattr(d.last_report, "requirements", []) or [])
    return {"results": results, "summary": reqs.summary(results)}


def _report(d: Document) -> Dict[str, Any]:
    r = d.last_report
    return {"ok": bool(r.ok), "errors": [{"feature": fid, "error": msg}
                                         for fid, msg in r.errors],
            "warnings": list(r.warnings)}


# tolerance relative to the value, for expectations
DEFAULT_TOL = 0.01
EXPECT_KEYS = {"bbox", "volume", "mass_g", "solids", "faces", "valid",
               "tolerance"}


@op
def inspect(ws: Workspace, doc: str = "",
            expected: Optional[Dict[str, Any]] = None, printer: str = "",
            up: str = "+Z", filament: str = "PLA",
            analysis: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    entry = ws.get(doc)
    shape = shape_of(entry)
    if entry.doc_type == "assembly":
        from ..core import bom as core_bom
        core_bom.weigh_together(shape)
    m = metrics(shape)
    out: Dict[str, Any] = {"doc": entry.handle, "revision": entry.revision,
                           "units": _units(entry)}
    out.update(m)
    valid = shape is not None and not shape.IsNull()
    if valid:
        valid = kernel.sound(shape)
    out["valid"] = valid
    if entry.doc_type == "assembly" and shape is not None:
        # each part by its own material
        from ..core.asmcheck import centre_of_gravity
        try:
            grams, at = centre_of_gravity(entry.document)
            out["mass_g"] = round(grams, 3)
            out["centre_of_mass"] = [round(float(c), 4) for c in at]
        except ValueError:
            pass
    if entry.doc_type == "part" and shape is not None:
        mp = entry.document.mass_properties()
        out["mass_g"] = round(mp.get("mass_g", 0.0), 3)
        out["material"] = entry.document.material
        if out["material"] in ("", "Generic"):
            out["mass_note"] = ("no material is set: the mass is for 1 "
                                "g/cm3. properties(material=...) sets one")
        out["centre_of_mass"] = [round(c, 4) for c in mp.get("centre", ())]
        if "contents_g" in mp:
            out["contents"] = {"name": mp["contents"],
                               "g": round(mp["contents_g"], 3),
                               "empty_mass_g": round(mp["empty_mass_g"], 3)}
        if m["solids"] > 1:
            shared, _groups, whole = _overlaps(entry.document, shape, 5.0)
            if shared:
                out["overlaps"] = shared[:20]
                out["overlap_note"] = (
                    "%s: the volume and the mass count it twice%s" % (
                        _pairs_said(shared), "" if whole else
                        " (not every pair was looked at)"))
        out["rebuild"] = _report(entry.document)
    if printer and shape is not None:
        out["print"] = (_print_plan(entry, printer, up, filament)
                        if printer == "all" or "," in printer
                        else _print_check(entry, shape, printer, up,
                                          filament))
    if expected:
        out["verdict"] = _verdict(out, expected)
    if analysis and shape is not None:
        out["analysis"] = _analysis(entry, shape, dict(analysis))
    return out


def _analysis(entry, shape, a: Dict[str, Any]) -> Dict[str, Any]:
    """Part analysis by kind: draft, thickness, curvature, section,
    region, contents, compare."""
    from ..core import inspection
    kind = str(a.pop("kind", ""))
    try:
        if kind == "view_plan":
            from .drawing_ops import view_plan
            return {"kind": kind, **view_plan(shape, a.get("offset", 0),
                                             a.get("limit", 30))}
        if kind == "draft":
            m = inspection.draft(shape, tuple(a.get("pull", (0, 0, 1))),
                                 float(a.get("minimum", 1.0)))
        elif kind == "thickness":
            m = inspection.thickness(shape, float(a.get("minimum", 1.2)))
        elif kind == "stackup":
            from ..core import stackup
            doc = entry.document
            if not a.get("links"):
                kept = stackup.stacks_of(doc)
                name = str(a.get("name", ""))
                if name:
                    kept = [s for s in kept if s.name == name]
                    if not kept:
                        raise ValueError("no stack-up called %r" % name)
                elif not kept:
                    raise ValueError("no stack-ups kept here: give links")
            else:
                kept = [stackup.Stack.from_dict(a)]
            rows = []
            for s in kept:
                stackup.refresh(s, doc)
                got = stackup.analyse(s)
                rows.append({"name": s.name, **got.to_dict(), "links": [
                    k.to_dict() for k in s.links], "lines": got.lines()})
            return {"kind": kind, **(rows[0] if a.get("links")
                                     else {"stackups": rows})}
        elif kind == "make":
            from ..core import makeable
            from . import refs
            rep = makeable.check(
                shape, str(a.get("process", "milling")), pull=a.get("pull"),
                draft=a.get("draft", 1.0), sheet=a.get("sheet"),
                printer=a.get("printer"), up=a.get("up"))
            pool = kernel.faces(shape)
            # a handle for each face, the first few of a long list
            return {"kind": kind, "process": rep.process,
                    "verdict": rep.verdict, **rep.data, "findings": [
                        {"level": f.level, "kind": f.kind, "text": f.text,
                         **({"faces": [refs.handle_for(
                             entry, pool[i], "face", shape)
                             for i in f.faces[:12]],
                             "face_count": len(f.faces)} if f.faces else {})}
                        for f in rep.findings]}
        elif kind == "curvature":
            m = inspection.curvature(shape, str(a.get("type", "mean")))
        elif kind in ("section", "region"):
            if kind == "section":
                got = inspection.section(
                    shape, tuple(a.get("origin", (0, 0, 0))),
                    tuple(a.get("normal", (0, 0, 1))))
            else:
                from . import refs
                res = refs.resolver_for(entry)
                faces = []
                for r in (a.get("faces") or [a.get("face")]):
                    faces += list(res.resolve(r, "face", ("face",)).shapes)
                got = inspection.region(faces)
            return {"kind": kind, **{k: (round(v, 5) if isinstance(
                v, float) else [round(c, 5) for c in v] if isinstance(
                v, (list, tuple)) else v) for k, v in got.to_dict().items()},
                "lines": got.lines()}
        elif kind == "contents":
            entry.document.push_undo()
            inspection.set_contents(entry.document, str(a.get("name", "")),
                                    a.get("mass", 0),
                                    a.get("centre"))
            mp = entry.document.mass_properties()
            return {"kind": kind, "mass_g": round(mp.get("mass_g", 0), 3),
                    "empty_mass_g": round(mp.get("empty_mass_g",
                                                 mp.get("mass_g", 0)), 3)}
        elif kind == "compare":
            from ..core import compare
            other = _absolute(str(a.get("file", "")), "compare")
            if not entry.path:
                raise BridgeError("BAD_VALUE", "save the part first")
            got = compare.compare(other, entry.path)
            from ..core.document import Document
            before = Document.load(other)
            before.rebuild()
            faces = inspection.face_changes(before.shape, shape)
            return {"kind": kind, **got.to_dict(),
                    "faces": {"new": len(faces["new"]),
                              "gone": len(faces["gone"]),
                              "same": len(faces["same"])}}
        else:
            raise BridgeError("BAD_VALUE", "no analysis %r" % kind, [
                "analysis kind: view_plan {offset, limit}, draft {pull, minimum}, "
                "thickness {minimum}, "
                "curvature {type mean|gaussian}, section {origin, normal}, "
                "region {face}, contents {name, mass}, compare {file}, "
                "make {process: milling|moulding|laser|plasma|waterjet|"
                "print, pull, draft, sheet}: can it be made that way"])
    except (ValueError, KeyError) as exc:
        raise BridgeError("BAD_VALUE", str(exc))
    return {"kind": kind, "lines": m.lines(),
            **{k: v for k, v in m.summary.items() if k != "lines"}}


def _print_plan(entry: Entry, printers: str, up: str, filament: str
                ) -> Dict[str, Any]:
    """Every part to print spread over the printers, so the last one is
    done as early as it can be."""
    from ..core import kernel, printing, publish
    names = [n.strip() for n in printers.split(",") if n.strip()]
    made, skipped = publish.pieces(entry.document)
    if not made:
        raise BridgeError("BAD_PRINT", "there is nothing to print in this",
                          ["Left out: %s" % (", ".join(skipped) or "none")])
    try:
        jobs = []
        for piece in made:
            shape = kernel.compound([s[1] for s in piece.solids if not (
                len(s) > 3 and s[3].get("as"))])
            way = up
            if entry.doc_type == "assembly":
                ways = printing.suggest(shape)
                way = ways[0].up if ways else up
            jobs.append(printing.Job(piece.name, shape, piece.quantity, way))
        plans = printing.plan(jobs, None if names == ["all"] else names,
                              filament)
    except (KeyError, ValueError) as exc:
        raise BridgeError("BAD_PRINT", "cannot plan this: %s" % exc,
                          ["Printers: all, or some of %s"
                           % ", ".join(printing.PRINTERS)])
    return {"printers": [{"printer": p.printer, "copies": p.copies,
                          "plates": len(p.plates),
                          "minutes": round(p.minutes),
                          "grams": round(p.grams), "summary": p.text()}
                         for p in plans],
            "done_in_minutes": round(max(p.minutes for p in plans)),
            "up": {j.name: j.up for j in jobs}, "left_out": skipped}


def _steepest(entry: Entry, shape, up: str) -> List[Dict[str, Any]]:
    """The steepest overhangs, each with where it is and its face."""
    from ..core import kernel, printing
    from . import refs
    pool = kernel.faces(shape)
    rows = []
    for r in printing.steepest(shape, up):
        row = {"angle_deg": round(r["angle"], 1),
               "at": [round(c, 2) for c in r["at"]],
               "height_mm": round(r["height"], 2),
               "area_past_limit_mm2": round(r["area"], 1)}
        if entry.doc_type == "part":
            row["face"] = refs.handle_for(entry, pool[r["face"]], "face",
                                          shape)
        rows.append(row)
    return rows


def _print_check(entry: Entry, shape, printer: str, up: str, filament: str
                 ) -> Dict[str, Any]:
    from ..core import printing
    try:
        rep = printing.check(shape, printer, up)
        est = printing.estimate(shape, printer, up, filament, report=rep)
        ways = printing.suggest(shape, printer)
        steep = _steepest(entry, shape, up)
    except (KeyError, ValueError) as exc:
        raise BridgeError("BAD_PRINT", "cannot check for %r: %s"
                          % (printer, exc),
                          ["Printers: %s" % ", ".join(printing.PRINTERS),
                           "up: +Z -Z +X -X +Y -Y"])
    return {"printer": rep.printer, "up": up,
            "fits": rep.fits is not None,
            "findings": [{"kind": f.kind, "ok": f.ok, "text": f.text}
                         for f in rep.findings],
            "estimate": {"minutes": round(est.minutes, 1),
                         "grams": round(est.grams, 1),
                         "metres": round(est.metres, 2)},
            "steepest": steep, "steepest_limit_deg": printing.OVERHANG_DEG,
            "best_up": ways[0].up, "best_up_why": ways[0].reasons}


def _verdict(found: Dict[str, Any], expected: Dict[str, Any]
             ) -> Dict[str, Any]:
    unknown = set(expected) - EXPECT_KEYS
    if unknown:
        # an expectation that cannot be checked must not quietly pass
        raise BridgeError(
            "BAD_EXPECTATION", "cannot check: %s" % ", ".join(sorted(unknown)),
            ["Checkable: %s" % ", ".join(sorted(EXPECT_KEYS))])
    tol = float(expected.get("tolerance", DEFAULT_TOL))
    checks = []

    def near(a, b):
        return abs(a - b) <= max(tol * abs(b), 1e-6)

    for key, want in expected.items():
        if key == "tolerance":
            continue
        got = found.get(key)
        if key == "bbox":
            have = sorted(got or [0, 0, 0])
            ok = got is not None and all(near(a, b) for a, b in
                                         zip(have, sorted(want)))
            note = "compared sorted, so orientation does not matter"
        elif isinstance(want, bool):
            ok, note = got is want, ""
        elif isinstance(want, int) and key in ("solids", "faces"):
            ok, note = got == want, ""
        else:
            ok, note = got is not None and near(float(got), float(want)), ""
        item = {"check": key, "expected": want, "found": got, "pass": ok}
        if note:
            item["note"] = note
        checks.append(item)
    return {"pass": all(c["pass"] for c in checks), "checks": checks,
            "tolerance": tol}


def _last_words(said: Any) -> List[str]:
    """The end of what a program wrote before it failed."""
    lines = [s.strip() for s in (said or b"").decode("utf-8", "replace").splitlines()
             if s.strip()]
    return ["Blender said: " + " | ".join(lines[-6:])[-600:]] if lines else []


@op
def studio_render(ws: Workspace, doc: str, view="iso", up=None, **options):
    """Render a copy of the active geometry with local Blender Cycles."""
    import subprocess
    import tempfile
    from pathlib import Path
    from . import studio, render
    entry = ws.get(doc)
    if entry.doc_type not in ("part", "assembly"):
        raise BridgeError("WRONG_TYPE", "Use a part or assembly")
    direction, vertical = render.view_direction(view, getattr(entry.document, "view", None), up)
    with tempfile.TemporaryDirectory() as folder:
        cmd = studio.prepare(entry, folder, direction, vertical, **options)
        try:
            # its own empty input: Blender handed the server's, which is a
            # pipe the agent holds, waited on it until the time ran out
            run = subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, timeout=300, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired as exc:
            raise BridgeError("RENDER_FAILED", "Blender was not done in 5 minutes",
                              ["Fewer samples or a smaller picture is quicker."]
                              + _last_words(exc.stdout)) from exc
        except OSError as exc:
            raise BridgeError("RENDER_FAILED", str(exc)) from exc
        image = Path(folder) / "render.png"
        if run.returncode or not image.is_file():
            raise BridgeError("RENDER_FAILED", "Blender Cycles failed to render this model",
                              _last_words(run.stdout))
        return dict(doc=entry.handle, revision=entry.revision, direction=direction, up=vertical,
                    png_base64=base64.b64encode(image.read_bytes()).decode("ascii"),
                    engine="Blender Cycles", settings=options)


@op
def render_view(ws: Workspace, doc: str = "", view: Any = "iso",
                width: int = 800, height: int = 600, hidden: bool = True,
                highlight_edges: Any = None, highlight: Any = None,
                style: str = "lines", section: Any = None, focus: Any = None,
                up: Any = None, lighting: str = "default",
                labels: Any = None, separate: str = "") -> Dict[str, Any]:
    entry = ws.get(doc)
    if entry.doc_type == "drawing":
        raise BridgeError("WRONG_TYPE", "%s is a drawing" % entry.handle,
                          ["drawing_render() shows a drawing's sheet."])
    if separate:
        from ..core import separate as apart
        try:
            separate = apart.check(separate)
        except ValueError as exc:
            raise BridgeError("BAD_VALUE", str(exc))
    if (labels or separate) and style == "lines":
        style = "shaded_edges"          # names go on a shaded picture
    if style not in ("lines", "shaded", "shaded_edges"):
        raise BridgeError("BAD_VALUE", "unknown style %r" % style,
                          ["Use lines, shaded or shaded_edges."])
    if style == "lines" and (section or focus):
        raise BridgeError("BAD_VALUE", "section and focus are for shaded "
                          "views", ['Add style="shaded".'])
    shape = seen_shape(entry)
    if shape is None:
        raise BridgeError("NO_BODY", "there is nothing to draw yet")
    width = max(64, min(int(width), 2000))
    height = max(64, min(int(height), 2000))
    lit = list(edgequery.edges(shape, highlight_edges)) \
        if highlight_edges else []
    resolved = []
    if highlight:
        res = refs.resolver_for(entry)
        for ref in (highlight if isinstance(highlight, list)
                    else [highlight]):
            r = res.resolve(ref, "highlight", ("face", "edge", "vertex",
                                               "region", "body"))
            lit += r.shapes
            resolved.append(r.describe())
    lit = lit or None
    direction, up = render.view_direction(view, getattr(entry.document, "view", None), up)
    if lighting not in ("default", "soft", "contrast") or (style == "lines" and lighting != "default"):
        raise BridgeError("BAD_VALUE", "Use default, soft or contrast lighting on shaded views")
    if style == "lines":
        png, info = render.render_shape(shape, view, (width, height), hidden,
                                        lit, orientation=(direction, up))
    else:
        from . import shade
        items = apart.drawn(entry.document, separate) if separate \
            else _drawn_items(entry)
        box = _focus_box(items, focus, entry) if focus else None
        kept = getattr(entry.document, "section_views", {})
        if isinstance(section, str) and section in kept:
            origin, keep = sections.frame(kept[section]["cuts"][0])
            section = {"origin": list(origin), "normal": [-c for c in keep]}
            section["flip"] = sum(
                a * b for a, b in zip(section["normal"], direction)) > 0
        if isinstance(section, dict) and section.get("through"):
            # a cut through the middle of a named feature
            through = feature_box(entry, str(section["through"]))
            if through is None:
                raise BridgeError("BAD_REF", "no feature %r to cut through"
                                  % section["through"])
            section = {k: v for k, v in section.items() if k != "through"}
            section["origin"] = [(through[i] + through[i + 3]) / 2.0
                                 for i in range(3)]
        png, info = shade.render_items(
            items, direction, up, (width, height),
            edges=style == "shaded_edges", section=section, highlight=lit,
            focus=box, lighting=lighting, decals=_drawn_decals(entry),
            tags=_picture_tags(entry, items, labels) if labels else None)
        info["view"] = view if isinstance(view, str) else list(view)
    info.update(direction=list(direction), up=list(up), lighting=lighting)
    info["style"] = style
    if style == "lines" and _drawn_decals(entry):
        info["note"] = "decals are drawn with style shaded, not in lines"
    info["png_base64"] = base64.b64encode(png).decode("ascii")
    info["doc"] = entry.handle
    info["revision"] = entry.revision
    if lit:
        info["highlighted"] = len(lit)
    if resolved:
        info["refs"] = resolved
    return info


def _drawn_decals(entry: Entry, moment=None) -> List[Tuple[Any, str]]:
    """The pictures stuck on what is shown: (face where it sits, file).
    ``moment`` is one of an animation, as for ``_drawn_items``; one on a
    part that moves inside a sub-assembly is left out, as where that part
    is then is not known by its file."""
    d = entry.document
    try:
        if entry.doc_type != "assembly":
            return [(f.patch, f.image_path)
                    for f in d.features[:d.rollback_index]
                    if getattr(f, "type_name", "") == "decal"
                    and not f.suppressed and f.patch is not None
                    and f.image_path]
        out = []
        for o in d.active():
            path = d.component_path(o) if o.visible else None
            if path and moment is not None and (
                    o.id in moment.shapes
                    or moment.opacity.get(o.id, 1.0) < 0.5):
                continue            # and not on what is faded away
            if path:
                where = (moment.placements.get(o.id, o.placement)
                         if moment is not None else o.placement).location()
                out += [(face.Moved(where), image)
                        for face, image in d.library.decals(path)]
        return out
    except Exception:                                   # noqa: BLE001
        return []


def _drawn_items(entry: Entry, moment=None) -> List[Dict[str, Any]]:
    """What a shaded view draws: shapes, each with the look the app would
    give it, down to the parts inside a sub-assembly. ``moment`` is one of
    an animation (core.studio): where things are then, and how solid."""
    d = entry.document
    from ..core import glb
    if entry.doc_type != "assembly":
        if getattr(d, "body_appearances", None) or getattr(
                d, "body_colours", None):
            # solids with a colour of their own are drawn in it
            seen_shape(entry)
            return glb.items(d)
        return [{"name": entry.handle, "shape": seen_shape(entry),
                 "look": d.material_appearance}]
    out = glb.drawn_items(d, moment)
    if not out:
        raise BridgeError("NO_BODY", "there is nothing to draw yet")
    return out


MOST_NAMES = 40         # past this many, numbers are written instead


def _picture_tags(entry: Entry, items, labels: Any) -> List[Dict[str, Any]]:
    """What to write on a picture. True or "names": an assembly's
    components, a part's solids, or a part of one solid's features;
    "numbers": the same, numbered; or a list of references."""
    if isinstance(labels, (list, tuple)):
        res = refs.resolver_for(entry)
        out = []
        for ref in labels:
            if any(it["name"] == ref for it in items):
                out.append({"name": ref, "items": [
                    n for n, it in enumerate(items) if it["name"] == ref]})
                continue
            faces = _feature_faces(entry, str(ref))
            if not faces:
                faces = res.resolve(ref, "labels", ("face", "body")).shapes
            out.append({"name": str(ref), "shapes": faces})
        return out
    if labels not in (True, "names", "numbers"):
        raise BridgeError("BAD_VALUE", "labels is true, \"numbers\" or a "
                          "list of components, features or face references")
    out = []
    if entry.doc_type == "assembly":
        for name in dict.fromkeys(it["name"] for it in items):
            out.append({"name": name, "items": [
                n for n, it in enumerate(items) if it["name"] == name]})
    else:
        d = entry.document
        solids = [b for b in d.bodies if getattr(b, "shape", None)
                  is not None]
        if len(solids) > 1:
            out = [{"name": b.name, "shapes": [b.shape]} for b in solids]
        else:
            for f in d.features:
                faces = _feature_faces(entry, f.name)
                if faces:
                    out.append({"name": f.name, "shapes": faces})
    if labels == "numbers" or len(out) > MOST_NAMES:
        for n, tag in enumerate(out, 1):
            tag["text"] = str(n)
    return out


def _feature_faces(entry: Entry, name: str) -> List[Any]:
    """The faces of a part that a feature, by its name, made."""
    from ..core import provenance
    if entry.doc_type != "part":
        return []
    d = entry.document
    feature = next((f for f in d.features if f.name == name), None)
    shape = d.shape
    if feature is None or shape is None:
        return []
    mark = "%d:" % feature.id
    return [f for f in kernel.faces(shape)
            if any(r.startswith(mark)
                   for r in provenance.roles_of(shape, f))]


def feature_box(entry: Entry, name: str) -> Optional[List[float]]:
    """The box round the faces a feature of a part made, found by the
    feature's name: what "show me the bearing seat" zooms to."""
    faces = _feature_faces(entry, name)
    if not faces:
        return None
    box = kernel.exact_bounding_box(kernel.compound(faces))
    return list(box)


def _focus_box(items: List[Dict[str, Any]], focus: Any,
               entry: Optional[Entry] = None) -> List[float]:
    """A box to zoom to: given outright, round named components, or in a
    part round the faces a named feature made."""
    if (isinstance(focus, (list, tuple)) and len(focus) == 6
            and all(isinstance(v, (int, float)) for v in focus)):
        return ([min(focus[i], focus[i + 3]) for i in range(3)]
                + [max(focus[i], focus[i + 3]) for i in range(3)])
    names = [focus] if isinstance(focus, str) else focus
    if not isinstance(names, (list, tuple)) or not all(
            isinstance(n, str) for n in names):
        raise BridgeError("BAD_VALUE", "focus is component name(s) or a box "
                          "[x0, y0, z0, x1, y1, z1]")
    found = [it for it in items if it["name"] in names]
    missing = set(names) - {it["name"] for it in found}
    feature_boxes = []
    if missing and entry is not None:
        for name in sorted(missing):
            box = feature_box(entry, name)
            if box is not None:
                feature_boxes.append(box)
                missing.discard(name)
    if missing:
        raise BridgeError(
            "BAD_REF", "no component %s to focus on"
            % ", ".join(sorted(missing)),
            ["Here: %s" % ", ".join(sorted({it["name"] for it in items}))])
    boxes = [kernel.bounding_box(it["shape"]) for it in found]
    boxes += feature_boxes
    return ([min(b[i] for b in boxes) for i in range(3)]
            + [max(b[i] for b in boxes) for i in range(3, 6)])


# ---------------------------------------------------------------- build


def _counts(shape) -> Tuple[int, int, int]:
    if shape is None or shape.IsNull():
        return 0, 0, 0
    return (len(kernel.solids(shape)), len(kernel.faces(shape)),
            len(kernel.edges(shape)))


def _same_shape(before, after) -> bool:
    """Whether a step left the body as it was. Measuring a body with
    freeform faces takes seconds and nearly every step that did something
    shows in the number of faces or edges, so only one that left those
    alone is measured."""
    if _counts(before) != _counts(after):
        return False
    if not _unchanged(metrics(before), metrics(after)):
        return False
    # a twist, or a body moved, leaves all of those as they were
    a, b = kernel.geometry_properties(before), \
        kernel.geometry_properties(after)
    near = 1e-4 * max(1.0, *a["bbox"])
    if abs(a["area_mm2"] - b["area_mm2"]) > 1e-6 * max(1.0, a["area_mm2"]) \
            or any(abs(p - q) > near for key in ("centre", "bbox", "bbox_min")
                   for p, q in zip(a[key], b[key])):
        return False
    return _face_kinds(before) == _face_kinds(after)


def _face_kinds(shape) -> List[int]:
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    return sorted(int(BRepAdaptor_Surface(f).GetType())
                  for f in kernel.faces(shape))


@op
def build(ws: Workspace, ops: List[Dict[str, Any]], doc: str = "",
          dry_run: bool = False, keep_partial: bool = False,
          expected_revision: Optional[int] = None, clear_path=None) -> Dict[str, Any]:
    """Apply a list of ops as one change."""
    entry = ws.get(doc)
    d = _need_part(entry)
    _check_revision(entry, expected_revision)
    if not isinstance(ops, list) or not ops:
        raise BridgeError("BAD_OP", "ops must be a non-empty list")
    before_state = d.snapshot()
    before = metrics(d.shape)
    known_errors = {fid for fid, _ in d.last_report.errors}
    known_warnings = set(d.last_report.warnings)
    known_lost = misses.lost_cuts(d)
    known_pieces = misses.pieces_of(d)
    known_names = set(d.params.names())
    path_check = None
    job = Build(entry)
    waiting: Dict[int, str] = {}
    failure: Optional[Dict[str, Any]] = None
    done = 0
    no_effect: List[Dict[str, Any]] = []
    strays: List[str] = []
    last = d.shape
    for i, spec in enumerate(ops):
        try:
            if ws.should_cancel():
                raise BridgeError(
                    "CANCELLED", "stopped by the user before op %d" % i,
                    ["The user pressed Stop in the app. Nothing was kept "
                     "of this build; ask what they want before trying "
                     "again."])
            if not isinstance(spec, dict):
                raise BridgeError("BAD_OP", "op %d is not an object" % i)
            job.run(spec, i)
            if (not keep_partial and i + 1 < len(ops)
                    and _needs_no_body(d, spec)
                    and _needs_no_body(d, ops[i + 1])):
                # a run of parameters and sketch rewrites is rebuilt once:
                # six sections rewritten under a heavy body rebuilt it six
                # times over, which is what ran a script out of its 120 s
                done += 1
                continue
            d.rebuild()
            new_errors = [(fid, msg) for fid, msg in d.last_report.errors
                          if fid not in known_errors]
            for fid, msg in new_errors:
                if core_rules.WAITING_FOR_TRUST in msg:
                    waiting[fid] = msg
            new_errors = [(fid, msg) for fid, msg in new_errors
                          if fid not in waiting]
            if new_errors:
                fits = getattr(d.feature(new_errors[0][0]), "largest", None)
                said = new_errors[0][1]
                got = classify(RuntimeError(said))
                if got["kind"] == "PROFILE_NOT_CLOSED":
                    # where: a gap of a hair is not to be seen in a picture
                    sid = getattr(d.feature(new_errors[0][0]), "sketch_id", 0)
                    held = d.all_sketches().get(sid)
                    where = job.gap_words(held, sid) if held else []
                    if where:
                        said += ": " + "; ".join(where[:4])
                failed = d.feature(new_errors[0][0])
                if getattr(failed, "type_name", "") == "convert_mesh":
                    got["hints"] = got["hints"] \
                        or misses.why_not_round(d, failed)
                raise BridgeError(
                    "FEATURE_FAILED", said, got["hints"],
                    **({"largest_mm": round(fits, 6)} if fits else {}))
            # a feature meant to change the solid that left it exactly as
            # it was is reported, never passed off as done (agents' tools
            # elsewhere report success on a cut that cut nothing)
            now = d.shape
            if (spec.get("op") in SHAPE_OPS
                    and not (spec["op"] == "thread"
                             and not spec.get("modelled"))
                    and spec.get("operation") not in ("new", "intersect",
                                                      "surface")
                    and not spec.get("suppressed")
                    and not spec.get("suppress_if")
                    and _same_shape(last, now)):
                no_effect.append({"index": i, "op": spec.get("op"),
                                  "name": spec.get("name") or spec.get("id")})
            said = _join_went(d, job, spec)
            if said:
                strays.append("op %d: %s" % (i, said))
            if clear_path is not None and i == len(ops) - 1:
                path_check = part_assist.check_path(d.shape, clear_path)
                if not path_check["clear"]:
                    raise BridgeError("FEATURE_FAILED", "Rebuilt but the requested path is blocked")
            last = now
            done += 1
        except Exception as exc:
            failure = classify(exc)
            failure["at"] = {"index": i, "op": spec.get("op")
                             if isinstance(spec, dict) else None,
                             "id": spec.get("id")
                             if isinstance(spec, dict) else None}
            break

    after = metrics(d.shape)
    roll_back = dry_run or (failure is not None and not keep_partial)
    kept = done if not roll_back else 0
    result: Dict[str, Any] = {
        "ok": failure is None, "doc": entry.handle,
        "applied": kept, "of": len(ops), "dry_run": bool(dry_run),
        "created": job.created if not roll_back else [],
        "changed": job.changed if not roll_back else [],
        "removed": job.removed if not roll_back else [],
        "before": before, "after": after,
        "delta": _delta(before, after),
        "notes": job.notes, "units": _units(entry),
    }
    if d.quilts and not roll_back:
        from ..core import surfaces
        result["surfaces"] = [
            {"name": q.name, "area": round(surfaces.area(q.shape), 3),
             "faces": len(kernel.faces(q.shape)),
             "open_edges": len(surfaces.free_edges(q.shape))}
            for q in d.quilts if q.valid]
    if path_check is not None:
        result["path_check"] = path_check
    if job.vias:
        result["refs"] = job.vias
    if getattr(job, "sketch_dof", None) and not roll_back:
        result["sketches"] = job.sketch_dof
    # a dry run is asked to learn just this, so it says it too
    tell = not roll_back or (dry_run and failure is None)
    if tell:
        made = {int(c["id"]) for c in job.created + job.changed}
        strays += [text for fid, text in misses.lost_cuts(d, made).items()
                   if text != known_lost.get(fid)]
        strays += misses.stray_parameters(d, known_names)
        strays += misses.left_out(d, made)
        job.notes.extend(misses.made_round(d, made))
        if after["volume"] < before["volume"]:
            strays += misses.came_apart(known_pieces, misses.pieces_of(d))
    if (strays or job.warnings) and tell:
        result.setdefault("warnings", []).extend(strays + job.warnings)
    if no_effect and tell:
        result["no_effect"] = no_effect
        result.setdefault("warnings", [])
        for item in no_effect:
            result["warnings"].append(
                "op %d (%s %s) did not change the solid: %s"
                % (item["index"], item["op"], item["name"] or "",
                   NO_EFFECT_HINTS.get(item["op"], "check that it reaches "
                                       "the body")))
    # what the rebuild noticed: a pick found by where it was and not by the
    # feature that made it, an edge that could not be found
    fresh = [w for w in d.last_report.warnings if w not in known_warnings]
    if fresh and tell:
        result["warnings"] = fresh + result.get("warnings", [])
    still = {f.id: f.name for f in d.features}
    waiting_names = [still[fid] for fid in waiting if fid in still]
    if waiting_names and not roll_back:
        result["waiting_for_trust"] = waiting_names
    if dry_run:
        result["preview_report"] = _report(d)
        result["would_create"] = job.created
        result["would_change"] = job.changed
        result["would_remove"] = job.removed
    if failure is None:
        lint = job.lint()
        if lint:
            result["lint"] = lint
    else:
        result["error"] = failure
    if roll_back:
        d.load_dict(json.loads(before_state))
        d.rebuild()
        if failure is not None and not dry_run:
            result["rolled_back"] = True
    else:
        # one undo step for the whole build, as a person's edit would be
        d._undo.append(before_state)
        d._redo.clear()
        job.commit()
        entry.touch()
    result["revision"] = entry.revision
    got = _requirements(d)
    if got["results"]:
        result["requirements"] = got["results"]
        result["reqs"] = got["summary"]
    result["summary"] = _summary(result, d)
    return result


# ops that exist to change the solid: one that leaves it as it was failed
SHAPE_OPS = {"extrude", "revolve", "sweep", "loft", "hole", "fillet",
             "chamfer", "shell", "face_draft", "core_cavity", "pattern",
             "mirror", "coil", "thread",
             "emboss", "combine", "split", "flange", "hem", "fold",
             "contour_flange", "corner_seam", "direct", "move",
             "bend_part", "twist"}
NO_EFFECT_HINTS = {
    "extrude": "a cut or join that misses the body, or a join wholly "
               "inside it; check the sketch's plane and the direction",
    "revolve": "the profile may lie inside the body already, or miss it",
    "hole": "the hole may miss the body: check the points and the face",
    "fillet": "the edges may not be on the body any more",
    "chamfer": "the edges may not be on the body any more",
    "pattern": "the copies may overlap the original or miss the body",
    "mirror": "the mirror may land on top of the original",
    "combine": "the tool body may not touch the target",
}


def _join_went(d: Document, job, spec: Dict[str, Any]) -> str:
    """What to say of a join in a part with several solids that may have
    gone where the caller did not mean: nothing when it is plain."""
    if not job.created or job.created[-1].get("op_id") != spec.get("id") \
            or spec.get("op") not in SHAPE_OPS | {"primitive"}:
        return ""
    f = d.feature(job.created[-1]["id"])
    if f is None or f.solids or f.suppressed \
            or getattr(f, "operation", "") not in ("join", "cut"):
        return ""
    if f.operation == "cut" and len(d.bodies) < 2:
        return ""
    parts = d.preview_parts(f.id)
    if not parts or not parts["before"] or not parts["tool"]:
        return ""
    before = dict(parts["before"])
    held = d._built[f.id][0][1].tool_bodies.get(f.id)
    if f.operation == "cut":
        from ..core.features import _overlaps
        tool = parts["tool"][0]         # with it, the word for what it did
        whole = [n for n, s in before.items() if n != held
                 and _overlaps(s, tool)]
        if not whole:
            return ""
        return ("%s cut only %s and passes through %s too: a cut works on "
                "one solid unless told; say solids: %s" % (
                    f.name, held, ", ".join(whole[:6]),
                    json.dumps([held] + whole[:6])))
    named = str(getattr(f, "body_name", "") or "")
    if named in before and named != held:
        return ("%s joined the solid %s, not %s: body_name only names a new "
                "solid; say solids: [\"%s\"] to choose the one it joins"
                % (f.name, held, named, named))
    if len(before) < 2 or held not in before:
        return ""
    try:
        from ..core.requirements import min_distance
        apart = min_distance(before[held], parts["tool"][0])["distance"]
    except Exception:                                   # noqa: BLE001
        return ""
    if apart > 1e-6:
        return ("%s touches no solid, so it went into the first, %s, as a "
                "loose piece; say solids: [...] to choose, or operation "
                "\"new\" for a solid of its own" % (f.name, held))
    return ""


def _unchanged(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    """The solid exactly as it was: same volume, faces and edges."""
    if not b.get("solids"):
        return False
    return (abs(a["volume"] - b["volume"]) <= 1e-6 * max(1.0, a["volume"])
            and a["faces"] == b["faces"] and a["edges"] == b["edges"])


def _needs_no_body(d: Document, spec: Any) -> bool:
    """An op that reads nothing a rebuild makes."""
    if not isinstance(spec, dict):
        return False
    if spec.get("op") == "parameter":
        return True
    if spec.get("op") != "edit":
        return False
    fields = set(spec.get("set") or {}) | (
        set(spec) - {"op", "id", "feature", "set"})
    if not fields or fields - {"entities", "constraints", "dimensions",
                               "auto_constrain", "sketch", "comments"}:
        return False
    which = spec.get("feature")
    if isinstance(which, int):
        target = d.feature(which)
    else:
        target = next((f for f in d.features if f.name == which), None)
    return target is not None and target.type_name == "sketch"


def _delta(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    return {k: round(b[k] - a[k], 3) for k in ("volume", "solids", "faces",
                                                 "edges")}


def _summary(r: Dict[str, Any], d: Document) -> str:
    head = ("dry run" if r["dry_run"] else "build ok") if r["ok"] else \
        "build FAILED at op %d (%s): %s" % (
            r["error"]["at"]["index"], r["error"]["kind"],
            r["error"]["message"])
    new = ["+%s" % c["name"] for c in r["created"] or r.get("would_create")
           or []]
    if len(new) > 8:
        new = ["+%d features (%s ... %s)" % (
            len(new), " ".join(new[:3]), new[-1])]
    made = " ".join(
        new
        + ["~%s" % c["name"] for c in r["changed"] or r.get("would_change")
           or []]
        + ["-%s" % c["name"] for c in r["removed"] or r.get("would_remove")
           or []])
    a, dl = r["after"], r["delta"]
    geo = "V %s mm³ (%s) | F %d E %d | %d solid%s" % (
        _fmt(a["volume"]), _signed(dl["volume"]), a["faces"], a["edges"],
        a["solids"], "" if a["solids"] == 1 else "s")
    bits = [head]
    if r.get("no_effect"):
        bits.append("NO EFFECT: %s" % ", ".join(
            str(x["name"] or x["op"]) for x in r["no_effect"]))
    if made:
        bits.append(made)
    if r.get("surfaces"):
        geo += " | surfaces: %s" % ", ".join(
            "%s %s mm²" % (s["name"], _fmt(s["area"]))
            for s in r["surfaces"])
    bits += [geo, "rev %d" % r["revision"]]
    if r.get("rolled_back"):
        bits.append("rolled back")
    if r.get("reqs"):
        bits.append(r["reqs"])
    if r.get("waiting_for_trust"):
        bits.append("waiting for trust: %s" % ", ".join(
            r["waiting_for_trust"]))
    if r.get("lint"):
        n = len(r["lint"])
        bits.append("%d number%s written out in several places (lint)"
                    % (n, "" if n == 1 else "s"))
    if r.get("warnings"):
        # in words: "warnings: 1" told nobody that a cut had cut nothing
        first = str(r["warnings"][0])
        bits.append("WARNING: %s%s" % (
            first if len(first) < 260 else first[:257] + "...",
            " (and %d more in warnings)" % (len(r["warnings"]) - 1)
            if len(r["warnings"]) > 1 else ""))
    return " | ".join(bits)


# ---------------------------------------------------------------- the tree


def _find(entry: Entry, ref: Any):
    job = Build(entry)
    return entry.document.feature(job.feature_id(ref, "feature"))


@op
def edit_feature(ws: Workspace, feature: Any, doc: str = "",
                 params: Optional[Dict[str, Any]] = None,
                 suppress: Optional[bool] = None, move_to: Any = None,
                 delete: bool = False, delete_dependents: bool = False,
                 rename: str = "", dry_run: bool = False,
                 expected_revision: Optional[int] = None, clear_path=None) -> Dict[str, Any]:
    """Change one feature: its fields, suppression, place or existence.

    With nothing to change it reports the feature, as the op ``build``
    takes, and what depends on it. A delete of a feature others use is
    refused, naming them, unless ``delete_dependents``."""
    entry = ws.get(doc)
    if entry.doc_type == "assembly":
        return assembly_ops.edit_item(
            ws, entry, feature, params, suppress, delete, delete_dependents,
            rename, dry_run, expected_revision)
    if entry.doc_type == "drawing":
        return drawing_ops.edit_item(
            ws, entry, feature, params, suppress, delete, delete_dependents,
            rename, dry_run, expected_revision)
    d = _need_part(entry)
    f = _find(entry, feature)
    job = Build(entry)
    deps = job.dependents(f.id)
    dep_list = [{"id": g.id, "name": g.name, "type": g.type_name}
                for g in deps]
    ops: List[Dict[str, Any]] = []
    if delete:
        if deps and not delete_dependents:
            raise BridgeError(
                "HAS_DEPENDENTS", "%s is used by %s" % (
                    f.name, ", ".join(g.name for g in deps)),
                ["Pass delete_dependents: true to delete them as well, or "
                 "change them to use something else first."],
                dependents=dep_list)
        ops.append({"op": "remove", "feature": f.id,
                    "dependents": "remove" if delete_dependents
                    else "refuse"})
    else:
        changes: Dict[str, Any] = dict(params or {})
        if suppress is not None:
            changes["suppressed"] = bool(suppress)
        if rename:
            changes["name"] = rename
        if changes:
            ops.append({"op": "edit", "feature": f.id, "set": changes})
        if move_to is not None:
            ops.append(_move_op(f.id, move_to))
    if not ops:
        read = ir.to_ir(d, [f.id], parameters=False)
        return {"doc": entry.handle, "revision": entry.revision,
                "feature": read[0] if read else None,
                "dependents": dep_list, "summary": f.summary()}
    result = build(ws, ops=ops, doc=entry.handle, dry_run=dry_run,
                   expected_revision=expected_revision, clear_path=clear_path)
    result["dependents"] = dep_list
    return result


def _move_op(fid: int, where: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {"op": "move", "feature": fid}
    if isinstance(where, dict):
        out.update({k: v for k, v in where.items()
                    if k in ("before", "after", "to")})
    elif isinstance(where, int) or where in ("end", "start"):
        out["to"] = where
    elif isinstance(where, str) and ":" in where:
        side, _sep, target = where.partition(":")
        if side not in ("before", "after"):
            raise BridgeError("BAD_OP", "move_to: before:<feature>, "
                              "after:<feature>, an index, end or start")
        out[side] = target
    else:
        out["before"] = where
    return out


@op
def read_ir(ws: Workspace, doc: str = "",
            features: Optional[List[Any]] = None,
            parameters: Optional[bool] = None) -> Dict[str, Any]:
    """A part's tree as the ops build takes, so it can be built again."""
    entry = ws.get(doc)
    d = _need_part(entry)
    ids = None
    if features:
        ids = [_find(entry, ref).id for ref in features]
    if parameters is None:
        parameters = ids is None
    out = {"doc": entry.handle, "revision": entry.revision,
           "units": _units(entry), "material": d.material,
           "ops": ir.to_ir(d, ids, parameters=bool(parameters))}
    if d.sheet_metal is not None:
        out["note"] = ("the part's sheet metal rules (thickness, bend "
                       "radius, K-factor) are not ops: sheet_rules() "
                       "reads and sets them (+sheetmetal group)")
    return out


@op
def op_schema(ws: Workspace, type: str = "") -> Dict[str, Any]:
    """The JSON schema of one op, or the list of every op."""
    if not type:
        return {"ops": ir.index()}
    try:
        return ir.step_schema(type)
    except KeyError as exc:
        raise BridgeError("UNKNOWN_OP", "no op %r" % type,
                          ["Ops: %s" % ", ".join(
                              list(FEATURE_TYPES) + [
                                  n for n in ir.TREE_OPS
                                  if n not in FEATURE_TYPES])]) from exc


# ---------------------------------------------------------------- sketches


@op
def sketch_status(ws: Workspace, sketch: Any, doc: str = ""
                  ) -> Dict[str, Any]:
    """Degrees of freedom, what is loose, conflicts and regions."""
    entry = ws.get(doc)
    d = _need_part(entry)
    f = _find(entry, sketch)
    if not isinstance(f, SketchFeature):
        raise BridgeError("WRONG_TYPE", "%s is a %s, not a sketch"
                          % (f.name, f.type_name))
    names = dict(entry.sketch_names.get(f.id) or {})
    sk = d.all_sketches().get(f.id) or f.sketch
    sk.solve(d.parameter_scope())
    out = sketchir.describe(sk, names)
    job = Build(entry)
    try:
        regions = job.regions(f.id)
    except Exception:
        regions = []
    out["regions"] = [{"index": i, "area": round(r["area"], 4),
                       "centre": [round(c, 4) for c in r["centre"]]}
                      for i, r in enumerate(regions)]
    out["open_ends"] = job.gaps(sk, f.id)
    out.update({"doc": entry.handle, "revision": entry.revision,
                "sketch": f.name, "id": f.id,
                "plane": {"origin": list(sk.plane.origin),
                          "normal": list(sk.plane.normal),
                          "xdir": list(sk.plane.xdir)}})
    return out


# ---------------------------------------------------------------- history


@op
def snapshot(ws: Workspace, action: str = "list", name: str = "",
             doc: str = "", expected_revision: Optional[int] = None
             ) -> Dict[str, Any]:
    """Named copies of a document, in memory: save, restore, list, drop."""
    entry = ws.get(doc)
    d = _need_part(entry)
    if action == "save":
        name = name or "s%d" % (len(entry.snapshots) + 1)
        entry.snapshots[name] = {"state": d.snapshot(),
                                 "revision": entry.revision,
                                 "features": len(d.features)}
        return {"doc": entry.handle, "saved": name,
                "revision": entry.revision}
    if action == "list":
        return {"doc": entry.handle, "revision": entry.revision,
                "snapshots": [{"name": k, "revision": v["revision"],
                               "features": v["features"]}
                              for k, v in entry.snapshots.items()]}
    if action in ("restore", "drop"):
        held = entry.snapshots.get(name)
        if held is None:
            raise BridgeError("NOT_FOUND", "no snapshot %r" % name,
                              ["Snapshots: %s" % (", ".join(entry.snapshots)
                                                  or "none")])
        if action == "drop":
            del entry.snapshots[name]
            return {"doc": entry.handle, "dropped": name}
        _check_revision(entry, expected_revision)
        d.push_undo()
        d.load_dict(json.loads(held["state"]))
        d.rebuild()
        entry.touch()
        return {"doc": entry.handle, "restored": name,
                "revision": entry.revision, "from_revision": held["revision"],
                "rebuild": _report(d), "after": metrics(d.shape)}
    raise BridgeError("BAD_VALUE", "action is save, restore, list or drop")


def _state(entry: Entry, which: Any) -> Tuple[str, Dict[str, Any]]:
    if which in (None, "", "current"):
        return "current (rev %d)" % entry.revision, json.loads(
            entry.document.snapshot())
    if isinstance(which, int) or (isinstance(which, str) and
                                  which.lstrip("-").isdigit()):
        rev = int(which)
        if rev < 0:
            rev = entry.revision + rev
        if rev == entry.revision:
            return _state(entry, "current")
        held = entry.history.get(rev)
        if held is None:
            raise BridgeError(
                "NOT_FOUND", "revision %d is not kept" % rev,
                ["Kept revisions: %s" % ", ".join(
                    str(r) for r in sorted(entry.history))])
        return "rev %d" % rev, json.loads(held)
    name = str(which)
    if name.startswith(("branch:", "version:")):
        return branch_ops.state_of(entry, name)
    if name.startswith("snapshot:"):
        name = name[len("snapshot:"):]
    held = entry.snapshots.get(name)
    if held is None:
        raise BridgeError("NOT_FOUND", "no revision or snapshot %r" % which,
                          ["Give a revision number, a snapshot name or "
                           "\"current\"."])
    return "snapshot %s" % name, json.loads(held["state"])


def _short_value(v: Any) -> Any:
    text = json.dumps(v)
    return v if len(text) <= 120 else text[:117] + "..."


def _sketch_diff(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for key in ("entities", "constraints", "points"):
        na, nb = len(a.get(key, [])), len(b.get(key, []))
        if na != nb:
            out[key] = [na, nb]
    dims_a = {c.get("name"): c for c in a.get("constraints", [])
              if c.get("name")}
    dims_b = {c.get("name"): c for c in b.get("constraints", [])
              if c.get("name")}
    changed = {}
    for n in sorted(set(dims_a) | set(dims_b)):
        ca, cb = dims_a.get(n), dims_b.get(n)
        va = (ca.get("expression") or ca.get("value")) if ca else None
        vb = (cb.get("expression") or cb.get("value")) if cb else None
        if va != vb:
            changed[n] = [va, vb]
    if changed:
        out["dimensions"] = changed
    if a.get("plane") != b.get("plane"):
        out["plane"] = "moved"
    if not out and a != b:
        out["geometry"] = "changed"
    return out


@op
def diff(ws: Workspace, doc: str = "", from_: Any = None, to: Any = None,
         **kw) -> Dict[str, Any]:
    """What changed between two revisions or snapshots of a part."""
    if "from" in kw:
        from_ = kw.pop("from")
    if kw:
        raise BridgeError("BAD_VALUE", "unknown argument(s) %s"
                          % ", ".join(kw))
    entry = ws.get(doc)
    _need_part(entry)
    if from_ is None:
        from_ = entry.revision - 1 if entry.revision > 1 else entry.revision
    return _compare(entry, from_, to)


def _compare(entry: Entry, from_: Any, to: Any) -> Dict[str, Any]:
    la, a = _state(entry, from_)
    lb, b = _state(entry, to)
    fa = {f["id"]: f for f in a.get("features", [])}
    fb = {f["id"]: f for f in b.get("features", [])}
    order_a = [f["id"] for f in a.get("features", [])]
    order_b = [f["id"] for f in b.get("features", [])]
    added = [{"id": i, "name": fb[i]["name"], "type": fb[i]["type"]}
             for i in order_b if i not in fa]
    removed = [{"id": i, "name": fa[i]["name"], "type": fa[i]["type"]}
               for i in order_a if i not in fb]
    changed = []
    for i in order_b:
        if i not in fa or fa[i] == fb[i]:
            continue
        x, y = fa[i], fb[i]
        fields: Dict[str, Any] = {}
        for k in sorted(set(x) | set(y)):
            if x.get(k) == y.get(k) or k in ("param_names",):
                continue
            if k == "sketch":
                fields[k] = _sketch_diff(x.get(k) or {}, y.get(k) or {})
            else:
                fields[k] = [_short_value(x.get(k)), _short_value(y.get(k))]
        changed.append({"id": i, "name": y["name"], "type": y["type"],
                        "fields": fields})
    common_a = [i for i in order_a if i in fb]
    common_b = [i for i in order_b if i in fa]
    moved = [fb[i]["name"] for n, i in enumerate(common_b)
             if common_a[n] != i]
    pa = {p["name"]: p for p in a.get("parameters", [])}
    pb = {p["name"]: p for p in b.get("parameters", [])}
    params = {"added": {n: pb[n]["expression"] for n in pb if n not in pa},
              "removed": sorted(n for n in pa if n not in pb),
              "changed": {n: [pa[n]["expression"], pb[n]["expression"]]
                          for n in pb if n in pa
                          and pa[n].get("expression") != pb[n].get("expression")
                          }}
    other = sorted(k for k in set(a) | set(b)
                   if k not in ("features", "parameters", "next_id", "view")
                   and a.get(k) != b.get(k))
    same = not (added or removed or changed or moved or params["added"]
                or params["removed"] or params["changed"] or other)
    bits = ["%s -> %s" % (la, lb)]
    if same:
        bits.append("no change")
    for label, items in (("+", added), ("-", removed), ("~", changed)):
        if items:
            bits.append(" ".join(label + it["name"] for it in items))
    if moved:
        bits.append("moved " + ", ".join(moved))
    pchanges = (len(params["added"]) + len(params["removed"])
                + len(params["changed"]))
    if pchanges:
        bits.append("%d parameter change(s)" % pchanges)
    return {"doc": entry.handle, "from": la, "to": lb, "same": same,
            "added": added, "removed": removed, "changed": changed,
            "moved": moved, "parameters": params, "document": other,
            "summary": " | ".join(bits)}


# ---------------------------------------------------------------- code trust


def _foreign_code(entry: Entry) -> None:
    """Remember the code an opened file brought, so that writing the same
    source in a build is not a way round the user's trust."""
    from ..core.features import CodeFeature
    for f in getattr(entry.document, "features", []) or []:
        if isinstance(f, CodeFeature) and not core_rules.code_trusted(
                f.source):
            entry.foreign_code.add(core_rules.code_hash(f.source))


def _waiting(entry: Entry) -> List[str]:
    if entry.doc_type != "part":
        return []
    return [f.name for f in core_rules.code_waiting(entry.document)]


# ---------------------------------------------------------------- geometry


@op
def find_geometry(ws: Workspace, doc: str = "", what: str = "face",
                  where: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Faces, edges or vertices by rule, each with an @ handle."""
    entry = ws.get(doc)
    if entry.doc_type == "assembly":
        from . import assembly_ops
        out = assembly_ops.find_geometry(entry, what, where or {})
    else:
        _need_part(entry)
        if "component" in (where or {}):
            raise BridgeError("BAD_QUERY", "component is for an assembly; "
                              "this is a part")
        out = refs.find(entry, what, where or {})
    out["summary"] = "%d %s(s) matched%s" % (
        out["matched"], out["kind"],
        "" if out["found"] == out["matched"]
        else ", %d kept" % out["found"])
    return out


@op
def measure(ws: Workspace, a: Any, b: Any = None, doc: str = ""
            ) -> Dict[str, Any]:
    """Sizes of one reference, or how two relate."""
    from . import measure as measure_mod
    entry = ws.get(doc)
    if entry.doc_type != "assembly":
        _need_part(entry)
    return measure_mod.measure(entry, a, b)


@op
def ref_schema(ws: Workspace) -> Dict[str, Any]:
    return dict(refs.GRAMMAR)


@op
def guide_facts(ws: Workspace) -> Dict[str, Any]:
    """The tables the guides (ic://guide/...) are written from, read from
    the code itself, so a guide cannot say what the code no longer does:
    op types, sketch vocabulary, the ref grammar, query keys, requirement
    metrics, code-feature helpers, units, profile families and the error
    kinds with their hints."""
    import inspect as pyinspect
    from ..core import constraints3d as c3
    from ..core import frames, geometry, units
    from ..core.params import CONSTANTS, FUNCTIONS
    from . import errors as errors_mod
    from .build import FACE_KEYS

    def signature(fn):
        try:
            parts = []
            for p in pyinspect.signature(fn).parameters.values():
                text = ("*" if p.kind == p.VAR_POSITIONAL else "") + p.name
                if p.default is not p.empty:
                    text += "=%r" % (p.default,)
                parts.append(text)
            return "%s(%s)" % (fn.__name__, ", ".join(parts))
        except (TypeError, ValueError, AttributeError):
            return getattr(fn, "__name__", "?")

    helpers = {name: signature(fn) for name, fn in geometry.namespace().items()
               if callable(fn) and not isinstance(fn, type)
               and name not in ("math",)}
    def methods(cls):
        return [signature(getattr(cls, n)).replace("(self, ", "(")
                .replace("(self)", "()") for n in sorted(vars(cls))
                if not n.startswith("_") and callable(getattr(cls, n))]

    solid_methods = methods(geometry.Solid)
    profile_methods = methods(geometry.Profile)
    sheet = [name for name in FEATURE_TYPES
             if "Thickness" in str(ir.defaults(name).get("thickness", ""))]
    return {
        "ops": ir.index(),
        "sheet_metal_ops": sheet,
        "sketch": {"entities": list(sketchir.ENTITY_SHAPES),
                   "constraints": sorted(set(sketchir.KINDS)
                                         - set(sketchir.DIMENSIONS)),
                   "dimensions": list(sketchir.DIMENSIONS),
                   "signatures": {k: list(v) for k, v in
                                  sketchir.SIGNATURES.items()},
                   "usage": dict(sketchir.USAGE)},
        "refs": dict(refs.GRAMMAR),
        "find_keys": list(refs.FIND_KEYS),
        "face_types": list(refs.FACE_TYPES),
        "edge_types": list(refs.EDGE_TYPES),
        "face_query_keys": list(FACE_KEYS),
        "edge_query_keys": list(edgequery.KNOWN),
        "requirements": {"metrics": list(reqs.METRICS),
                         "keys": list(reqs.KEYS),
                         "default_tolerance": reqs.DEFAULT_TOLERANCE},
        "code_helpers": helpers,
        "solid_methods": solid_methods,
        "solid_operators": {"+": "union", "-": "difference",
                            "&": "intersection"},
        "profile_methods": profile_methods,
        "units": {"api": "mm", "angles": "deg",
                  "documents": dict(units.LABELS)},
        "expressions": {"constants": sorted(CONSTANTS),
                        "functions": sorted(FUNCTIONS)},
        "profile_families": [
            {"family": f.id, "kind": f.kind, "columns": list(f.columns),
             "sizes": f.sizes()[:4] + (["..."] if len(f.sizes()) > 4
                                       else [])}
            # the ones that ship: a user's own are theirs, and would make
            # the skill differ per machine (frame_profiles() lists them)
            for f in frames.builtin_families()],
        # those that two picks are enough to make
        "assembly": {"kinds": {k: c3.KIND_HINTS[k] for k in c3.KINDS}},
        "drawing": drawing_ops.facts(),
        "errors": {k: {"means": v[0], "fix": v[1]}
                   for k, v in errors_mod.KINDS.items()},
        "materials": sorted(_materials_lib().materials),
    }


def _materials_lib():
    from ..core import materials
    return materials.library()


@op
def materials(ws: Workspace) -> Dict[str, Any]:
    from ..core import materials as mat
    lib = mat.library().materials
    return {"materials": [{"name": n, "density_g_cm3": round(m.density, 4)}
                          for n, m in sorted(lib.items())]}


# ---------------------------------------------------------------- requirements


@op
def requirements(ws: Workspace, doc: str = "",
                 set: Optional[List[Dict[str, Any]]] = None,
                 remove: Optional[List[str]] = None, check: bool = False,
                 expected_revision: Optional[int] = None) -> Dict[str, Any]:
    """Read, set or remove a part's requirements; they are checked on
    every rebuild. Setting one of an existing name replaces it."""
    from . import measure as measure_mod
    entry = ws.get(doc)
    d = _need_part(entry)
    changing = bool(set or remove)
    if changing:
        _check_revision(entry, expected_revision)
        parsed = []
        for spec in set or []:
            if not isinstance(spec, dict):
                raise BridgeError("BAD_REQUIREMENT", "a requirement is an "
                                  "object")
            spec = dict(spec)
            if spec.get("metric") == "clearance":
                for end in ("a", "b"):
                    if end in spec:
                        spec[end] = measure_mod.capture_end(entry, spec[end])
            try:
                parsed.append(reqs.Requirement.from_dict(spec))
            except reqs.RequirementError as exc:
                raise BridgeError(exc.kind, str(exc), exc.hints) from exc
        missing = [n for n in (remove or []) if d.requirements.get(n) is None]
        if missing:
            raise BridgeError("NOT_FOUND", "no requirement %s" % ", ".join(
                missing), ["Requirements: %s" % (", ".join(
                    r.name for r in d.requirements) or "none")])
        before = d.snapshot()
        for r in parsed:
            d.requirements.put(r)
        for name in remove or []:
            d.requirements.remove(name)
        d.rebuild()
        d._undo.append(before)
        d._redo.clear()
        d.modified = True
        entry.touch()
    elif check:
        d.rebuild()
    results = reqs.check(d) if (check or not changing) else \
        list(d.last_report.requirements or [])
    return {"doc": entry.handle, "revision": entry.revision,
            "requirements": d.requirements.to_list(), "results": results,
            "summary": reqs.summary(results) or "no requirements"}


# ---------------------------------------------------------------- scripts

SCRIPT_TIMEOUT = 60.0
SCRIPT_TIMEOUT_MAX = 240.0


@op
def script_exec(ws: Workspace, data: Dict[str, Any], code: str,
                path: str = "", safe_mode: bool = False,
                trusted: bool = False, trusted_code: Any = (),
                sketch_names: Any = None) -> Dict[str, Any]:
    """Run a script on a copy (in the child host run_script starts)."""
    from . import script
    return script.execute(ws, data, code, path=path, safe_mode=safe_mode,
                          trusted=trusted, trusted_code=trusted_code,
                          sketch_names=sketch_names)


def _script_child(data: Dict[str, Any], path: str, code: str,
                  timeout: float, safe_mode: bool, trusted: bool,
                  trusted_code: Any, sketch_names: Any) -> Dict[str, Any]:
    """Run ``code`` in a child host on ``data``; its answer, or a
    BridgeError. The one place a script is ever run."""
    from . import safemode
    from .client import HostClient, HostLost, RemoteError
    if not isinstance(code, str) or not code.strip():
        raise BridgeError("BAD_VALUE", "code is empty")
    if safe_mode:
        try:
            safemode.check(code)
        except safemode.SafeModeViolation as exc:
            raise BridgeError("SAFE_MODE", "line %d: %s" % (exc.line, exc),
                              ["safe_mode refuses this; use the helpers, "
                               "or run without safe_mode if the user "
                               "agrees."], line=exc.line) from exc
    else:
        try:
            compile(code, "<script>", "exec")
        except SyntaxError as exc:
            raise BridgeError("SCRIPT_FAILED", "line %d: %s" % (
                exc.lineno or 0, exc.msg), line=exc.lineno or 0) from exc
    timeout = max(1.0, min(float(timeout or SCRIPT_TIMEOUT),
                           SCRIPT_TIMEOUT_MAX))
    child = HostClient(timeout=timeout)
    try:
        answer = child.call("script_exec", {
            "data": data, "code": code, "path": path or "",
            "safe_mode": bool(safe_mode), "trusted": bool(trusted),
            "trusted_code": list(trusted_code or ()),
            "sketch_names": sketch_names or {}})
    except HostLost as exc:
        if "did not answer" in str(exc):
            raise BridgeError(
                "TIMEOUT", "the script ran past %g s and was stopped"
                % timeout, ["Nothing was changed. Give a longer timeout "
                            "(up to %g s) or do less per call."
                            % SCRIPT_TIMEOUT_MAX]) from exc
        raise BridgeError("SCRIPT_CRASHED", "the script's host died: %s"
                          % exc, ["Nothing was changed; the document is "
                                  "as it was."]) from exc
    except RemoteError as exc:
        raise BridgeError(exc.data.get("kind", "SCRIPT_FAILED"),
                          exc.data.get("message", "failed"),
                          exc.data.get("hints", [])) from exc
    finally:
        child.stop()
    if not answer.get("ok"):
        err = answer.get("error") or {}
        raise BridgeError(err.get("kind", "SCRIPT_FAILED"),
                          err.get("message", "the script failed"),
                          err.get("hints", []), line=err.get("line", 0),
                          output=answer.get("output", ""))
    return answer


def _script_plan(before: Document, answer: Dict[str, Any]) -> Dict[str, Any]:
    """What a script left, as the build ops that make it so: plain data,
    which any host may apply (the app applies it, never the script)."""
    from . import script
    ops_list, origin, notes = script.tree_ops(before, answer["data"])
    plan: Dict[str, Any] = {
        "ops": ops_list, "origin": origin, "notes": notes,
        "output": answer.get("output", ""),
        "sketch_names": answer.get("sketch_names") or {}}
    if answer.get("result") is not None:
        plan["result"] = answer["result"]
    return plan


def _script_apply(ws: Workspace, entry: Entry, plan: Dict[str, Any],
                  dry_run: bool) -> Dict[str, Any]:
    """Apply a plan as one build, the way run_script always did."""
    ops_list = plan.get("ops") or []
    notes = list(plan.get("notes") or [])
    base = {"output": plan.get("output", ""), "script_ops": len(ops_list)}
    if plan.get("result") is not None:
        base["result"] = plan["result"]
    if not ops_list:
        m = metrics(entry.document.shape)
        out = {"ok": True, "doc": entry.handle, "applied": 0, "of": 0,
               "dry_run": bool(dry_run), "created": [], "changed": [],
               "removed": [], "before": m, "after": m,
               "delta": _delta(m, m), "notes": notes, "units": _units(entry),
               "revision": entry.revision}
        out.update(base)
        out["summary"] = "run_script ok | no change to the model | rev %d" \
            % entry.revision
        return out
    result = build(ws, ops=ops_list, doc=entry.handle, dry_run=dry_run)
    result.update(base)
    result["notes"] = list(result.get("notes") or []) + notes
    if result["ok"] and not dry_run:
        names = plan.get("sketch_names") or {}
        origin = plan.get("origin") or {}
        for made in result.get("created", []):
            old = origin.get(made.get("op_id") or "")
            if old is not None and str(old) in names:
                entry.sketch_names[made["id"]] = {
                    n: tuple(v) for n, v in names[str(old)].items()}
    if dry_run:
        result["ops"] = ops_list
    result["summary"] = "run_script: " + result["summary"]
    return result


@op
def run_script(ws: Workspace, code: str, doc: str = "",
               timeout: float = SCRIPT_TIMEOUT, safe_mode: bool = False,
               dry_run: bool = False,
               expected_revision: Optional[int] = None,
               code_allowed: bool = False) -> Dict[str, Any]:
    """Python against inventcraft.core, in a separate host on a copy; what it
    changed comes back as build ops and is applied as one build.
    ``code_allowed``: the user read and allowed this script, so the code
    features it makes run without asking again."""
    from . import codepolicy
    entry = ws.get(doc)
    d = _need_part(entry)
    _check_revision(entry, expected_revision)
    with codepolicy.allowing(code_allowed):
        answer = _script_child(
            d.to_dict(), d.path or "", code, timeout, safe_mode,
            core_rules.document_trusted(d), core_rules.trusted_code_in(d),
            {str(k): {n: list(v) for n, v in m.items()}
             for k, m in entry.sketch_names.items()})
        return _script_apply(ws, entry, _script_plan(d, answer), dry_run)


@op
def script_prepare(ws: Workspace, doc: str = "") -> Dict[str, Any]:
    """Everything a script needs to run on a copy of this document,
    elsewhere: the app's run_script is done by the server in a headless
    host, with this, and applied back with script_apply."""
    entry = ws.get(doc)
    d = _need_part(entry)
    return {"doc": entry.handle, "revision": entry.revision,
            "data": d.to_dict(), "path": d.path or "",
            "trusted": core_rules.document_trusted(d),
            "trusted_code": core_rules.trusted_code_in(d),
            "sketch_names": {str(k): {n: list(v) for n, v in m.items()}
                             for k, m in entry.sketch_names.items()}}


@op
def script_plan(ws: Workspace, data: Dict[str, Any], code: str,
                path: str = "", timeout: float = SCRIPT_TIMEOUT,
                safe_mode: bool = False, trusted: bool = False,
                trusted_code: Any = (), sketch_names: Any = None
                ) -> Dict[str, Any]:
    """Run a script on ``data`` and say what it changed, as build ops.
    Headless hosts only: it is what keeps the app from running code."""
    answer = _script_child(data, path, code, timeout, safe_mode, trusted,
                           trusted_code, sketch_names)
    before = Document()
    before.path = path or ""
    before.load_dict(data)
    return _script_plan(before, answer)


@op
def script_apply(ws: Workspace, plan: Dict[str, Any], doc: str = "",
                 dry_run: bool = False,
                 expected_revision: Optional[int] = None) -> Dict[str, Any]:
    """Apply a script's plan (ops, as data) to a document as one build."""
    entry = ws.get(doc)
    _need_part(entry)
    _check_revision(entry, expected_revision)
    return _script_apply(ws, entry, plan, dry_run)


# ---------------------------------------------------------------- dispatch


ANSWERS_KEPT = 30       # changes a host can still answer again


def _asked(ws: Workspace, method: str, params: Dict[str, Any]
           ) -> Tuple[Optional[Entry], str]:
    """The document a request is about, and the request itself as a key."""
    entry = None
    if ws.entries:
        try:
            entry = ws.get(params.get("doc") or None)
        except BridgeError:
            pass
    said = {k: v for k, v in params.items()
            if k not in ("doc", "expected_revision", "app_open")}
    return entry, json.dumps([method, entry.handle if entry else "", said],
                             sort_keys=True, default=str)


def _answered(ws: Workspace, method: str, params: Dict[str, Any], entry,
              key: str, request_id: str, unanswered: bool
              ) -> Optional[Dict[str, Any]]:
    """What a change that was already made answered, when this request is
    that one sent again because its answer got lost; else None.

    It is the same request when it carries the same request_id; when the
    server knows nobody got the answer; when it expects the revision the
    first one started from; or when it is a build that added features and
    nothing has happened since (the same ops twice in a row are a retry:
    they would lay the same solid on itself)."""
    held = getattr(ws, "answers", {}).get(request_id or key)
    if held is None and request_id:
        return None
    if held is None or (request_id and held["key"] != key):
        if held is not None:
            raise BridgeError(
                "BAD_VALUE", "request_id %r was another request"
                % request_id, ["Use a new request_id for a new request, and "
                               "the same one only to repeat it."])
        return None
    if not request_id:
        if entry is None or held["doc"] != entry.handle \
                or held["after"] != entry.revision:
            return None
        expected = params.get("expected_revision")
        if not (unanswered or (expected is not None
                               and int(expected) == held["before"])
                or (method == "build" and held["result"].get("created"))):
            return None
    again = dict(held["result"], repeated=True)
    if entry is not None and held["doc"] == entry.handle:
        again["revision"] = entry.revision
    again["notes"] = list(again.get("notes") or []) + [
        "this same request was already done, so nothing was done twice: "
        "this is its answer. To really do it again, change something in it "
        "(a name)"]
    return again


def _keep_answer(ws, key, request_id, doc, before, after, result) -> None:
    from collections import OrderedDict
    answers = getattr(ws, "answers", None)
    if answers is None:
        answers = ws.answers = OrderedDict()
    held = {"key": key, "doc": doc, "before": before, "after": after,
            "result": result}
    for name in filter(None, (key, request_id)):
        answers[name] = held
        answers.move_to_end(name)
    while len(answers) > ANSWERS_KEPT:
        answers.popitem(last=False)


def call(ws: Workspace, method: str, params: Dict[str, Any]
         ) -> Dict[str, Any]:
    fn = OPS.get(method)
    if fn is None:
        raise BridgeError("UNKNOWN_METHOD", "no method %r" % method,
                          ["Methods: %s" % ", ".join(sorted(OPS))])
    params = dict(params or {})
    request_id = str(params.pop("request_id", "") or "")
    unanswered = bool(params.pop("unanswered", False))
    dry = bool(params.get("dry_run"))
    entry, key = _asked(ws, method, params)
    before = entry.revision if entry is not None else None
    if not dry:
        again = _answered(ws, method, params, entry, key, request_id,
                          unanswered)
        if again is not None:
            return again
    result = _call(ws, method, fn, params)
    if not dry and isinstance(result, dict) and result.get("ok", True) \
            and "png_base64" not in result:
        if entry is not None and ws.entries.get(entry.handle) is entry \
                and entry.revision != before:
            _keep_answer(ws, key, request_id, entry.handle, before,
                         entry.revision, result)
        elif request_id:
            _keep_answer(ws, key, request_id, "", None, None, result)
    return result


# what only looks at a document, and so has to see it as it is now
READS = {"inspect", "measure", "render_view", "studio_render", "bom",
         "self_check", "export", "find_geometry", "properties",
         "model_tree", "ports"}


def _catch_up(ws: Workspace, params: Dict[str, Any]) -> List[str]:
    """A document whose linked parameters, or whose parts, were changed in
    their own files is rebuilt before it is looked at. What changed."""
    if params.get("expected_revision") is not None:
        return []
    from ..core import paramlink
    try:
        entry = ws.get(params.get("doc") or "")
    except BridgeError:
        return []
    d = entry.document
    if entry.doc_type not in ("part", "assembly"):
        return []
    was = {p.name: p.expression for p in d.params}
    files = d.behind() if entry.doc_type == "assembly" else []
    if not files and not paramlink.stale(d):
        return []
    paramlink.refresh(d)
    d.rebuild()
    entry.touch()
    return ["%s is %s, was %s (from %s)" % (
        p.name, p.expression, was.get(p.name),
        os.path.basename(p.link_file)) for p in d.params
        if p.link_file and p.expression != was.get(p.name)] + [
            "%s changed on disk" % os.path.basename(f) for f in files]


def _link_trouble(entry: Entry) -> List[str]:
    """Linked parameters that no longer find what they link to, in the
    document and in every file placed in it."""
    from ..core import paramlink
    d = entry.document
    if entry.doc_type not in ("part", "assembly"):
        return []
    out = [s for s in paramlink.problems(d)]
    if entry.doc_type == "assembly":
        for path in d.files_under():
            out += ["%s: %s, so it keeps its last value" % (
                os.path.basename(path), s) for s in paramlink.trouble_in(path)]
    return out


def _call(ws: Workspace, method: str, fn, params: Dict[str, Any]
          ) -> Dict[str, Any]:
    from . import codepolicy
    del codepolicy.pending[:]
    # update_links does it itself, and says what changed as its answer
    caught_up = _catch_up(ws, params) if method in READS \
        and not params.get("update_links") else []
    result = fn(ws, **params)
    if caught_up and isinstance(result, dict):
        result["brought_up_to_date"] = caught_up
    # agent code this call left waiting for the user, for the server to
    # ask about (codepolicy, "asking first"); a dry run kept nothing
    if codepolicy.pending and isinstance(result, dict) and             not result.get("dry_run"):
        seen: Dict[str, Dict[str, Any]] = {}
        for item in codepolicy.pending:
            seen.setdefault(item["hash"], item)
        result["code_to_allow"] = list(seen.values())
    del codepolicy.pending[:]
    # documents closed to keep the host under its limit: said, not hidden
    closed = getattr(ws, "closed_for_room", None)
    if closed and isinstance(result, dict):
        result["closed_to_make_room"] = list(closed)
        result.setdefault("warnings", []).append(
            "closed %s (saved, unchanged) to keep under %d open documents; "
            "open_document() brings one back" % (", ".join(closed),
                                                 ws.MAX_OPEN))
        del closed[:]
    return result


@op
def code_allow(ws: Workspace, hashes: Any = (), session: bool = False,
               doc: str = "", before: Optional[Dict[str, Any]] = None,
               session_safe: bool = True) -> Dict[str, Any]:
    """The user allowed these sources (by hash), or all agent code for the
    rest of the session (in safe mode unless ``session_safe`` is false);
    ``doc`` is rebuilt so what waited runs now, and
    ``before`` (the build's own) gives the delta."""
    from . import codepolicy
    core_rules.trust_code_hashes(hashes)
    if session:
        codepolicy.set_session_allowed(session_safe)
    out: Dict[str, Any] = {"ok": True, "trusted": len(list(hashes or ())),
                           "session": bool(session)}
    if doc:
        entry = ws.get(doc)
        d = entry.document
        if entry.doc_type == "part":
            d.rebuild()
            after = metrics(d.shape)
            if before:
                out["delta"] = _delta(before, after)
            out.update({"doc": entry.handle, "revision": entry.revision,
                        "after": after,
                        "waiting_for_trust": _waiting(entry),
                        "rebuild": _report(d)})
    return out


# assemblies: place_component, constrain, assembly_check, bom, and the
# assembly branches of model_tree, properties, edit_feature, measure
from . import assembly_ops, part_assist  # noqa: E402,F401
# drawings (the +drawing group), model states, branches
from . import drawing_ops, state_ops  # noqa: E402,F401
from . import branch_ops  # noqa: E402,F401
from . import design_ops  # noqa: E402,F401
# the assembly tools and the library by need (batch 5)
from . import assembly5_ops  # noqa: E402,F401
# evaluate and optimise: variants on the worker pool
from . import explore_ops  # noqa: E402,F401
# build_project: many parts and their assembly in one call
from . import project_ops  # noqa: E402,F401
from . import import_ops  # noqa: E402,F401
from . import make_ops  # noqa: E402,F401
from . import plugin_ops  # noqa: E402,F401
from . import impact_ops  # noqa: E402,F401
from . import thread_ops  # noqa: E402,F401
from . import studio_ops  # noqa: E402,F401
from . import simulation_ops  # noqa: E402,F401


# ---------------------------------------------------------------- self check


def _assembly_review(check, findings, passed):
    """Report partial searches separately from clean ones."""
    inter = check.get("interference") or {}
    rebuild = check["rebuild"]
    detail = {"dof": check["dof"], "free": check.get("free", {}),
              "redundant": check["redundant"], "rebuild": rebuild,
              "failed": check["failed"], "clashes": inter.get("count"),
              "untested": inter.get("not_tested", 0),
              "failed_pairs": inter.get("failed", [])}
    if not rebuild["ok"] or rebuild.get("missing"):
        findings.append("Assembly rebuild failed. Review missing files and errors.")
    if check["failed"]:
        findings.append("Failed constraints: %s" % ", ".join(
            c["name"] for c in check["failed"]))
    elif rebuild["ok"]:
        passed.append("every constraint holds")
    findings.extend(check.get("broken_links") or ())
    if inter.get("count"):
        findings.append("%d clash(es) between components: assembly_check "
                        "lists them" % inter["count"])
    if not inter.get("complete"):
        findings.append("Incomplete interference search. Continue with assembly_check.")
        detail["resume"] = {"doc": check["doc"], "start": inter.get("next_start", 0)}
    if inter.get("failed"):
        findings.append("Some interference pairs could not be tested.")
    if check["ok"] and inter.get("complete") and not inter.get("failed") \
            and not inter.get("count") and not rebuild.get("missing"):
        passed.append("no clashes")
    if not check["ok"] and not findings:
        findings.append("Review assembly_check for unresolved errors.")
    return detail


def _overlaps(d: Document, shape, seconds: float
              ) -> Tuple[List[Dict[str, Any]], int, bool]:
    """Which solids of a part share room and how much, how many groups the
    solids are in when those that meet count as one, and whether every pair
    was looked at in the time there was."""
    import time
    found = kernel.solids(shape)
    names = []
    for body in d.bodies:
        own = kernel.solids(body.shape) if body.valid else []
        names += [(s, body.name) for s in own]
    called = [next((n for s, n in names if s.IsSame(one)),
                   "solid %d" % (i + 1)) for i, one in enumerate(found)]
    boxes = [kernel.bounding_box(s) for s in found]
    group = list(range(len(found)))

    def root(i):
        while group[i] != i:
            i = group[i]
        return i

    # along X, so solids far apart in a long row are never compared
    order = sorted(range(len(found)), key=lambda i: boxes[i][0])
    pairs = []
    for n, i in enumerate(order):
        a = boxes[i]
        for j in order[n + 1:]:
            b = boxes[j]
            if b[0] > a[3] + 1e-3:
                break
            if all(a[k] <= b[k + 3] + 1e-3 and b[k] <= a[k + 3] + 1e-3
                   for k in (1, 2)):
                pairs.append((min(i, j), max(i, j)))
    out, until, whole = [], time.monotonic() + seconds, True
    for i, j in sorted(pairs):
        if time.monotonic() > until:
            whole = False
            break
        try:
            shared = kernel.overlap(found[i], found[j])[1]
        except kernel.KernelError:
            shared = 0.0
        if shared > 0.01:
            out.append({"a": called[i], "b": called[j],
                        "volume": round(shared, 3)})
        if shared > 0.01 or root(i) != root(j) and \
                kernel.distance_between(found[i], found[j]) < 1e-4:
            group[root(i)] = root(j)
    out.sort(key=lambda o: -o["volume"])
    return out, len({root(i) for i in range(len(found))}), whole


def _pairs_said(overlaps) -> str:
    return "; ".join("%s and %s share %s mm³" % (
        o["a"], o["b"], _fmt(o["volume"])) for o in overlaps[:4]) + (
            " and %d more" % (len(overlaps) - 4) if len(overlaps) > 4 else "")


def _solids_said(d: Document, shape) -> List[str]:
    """What there is to say about a part of several solids, looked at."""
    solids = len(kernel.solids(shape))
    overlaps, groups, whole = _overlaps(d, shape, 20.0)
    said = []
    if overlaps:
        said.append("solids run into each other: %s. The volume and the "
                    "mass count that twice; join them, or cut one with the "
                    "other" % _pairs_said(overlaps))
    if not whole:
        said.append("%d separate solids, too many that come close to look "
                    "at every pair: some may touch or overlap" % solids)
    elif groups > 1:
        said.append("%d separate solids: something does not touch, unless "
                    "several bodies were meant" % solids)
    elif not overlaps:
        said.append("%d solids that touch and are not joined, unless "
                    "several bodies were meant" % solids)
    return said


def _only_hinges(d: Document) -> List[str]:
    """The print-in-place hinges a part's bodies come from, when every
    one is a leaf of such a hinge and whole: those are apart on purpose.
    Any other body, or a leaf in pieces, and there are none."""
    makers = []
    for body in d.bodies:
        f = d.feature(body.made) if body.made else None
        if getattr(f, "type_name", "") != "hinge" \
                or len(kernel.solids(body.shape)) != 1:
            return []
        if f.name not in makers:
            makers.append(f.name)
    return makers


@op
def self_check(ws: Workspace, doc: str = "") -> Dict[str, Any]:
    """Everything worth checking before calling a design done, in one call:
    for a part, a valid solid, one body unless it was meant, features that
    failed, sketches left free, the requirements; for an assembly, its own
    check (failed constraints, clashes, what is still free). Findings
    name what to look at; an empty list is a pass."""
    entry = ws.get(doc)
    findings: List[str] = []
    passed: List[str] = []
    detail = {}
    if entry.doc_type == "part":
        d = entry.document
        shape = d.shape
        if shape is None or shape.IsNull():
            findings.append("there is no solid yet")
        else:
            if kernel.sound(shape):
                passed.append("the solid is valid")
            else:
                findings.append("the solid is not valid: a feature left "
                                "bad geometry (check the last few)")
            solids = len(kernel.solids(shape))
            hinges = _only_hinges(d) if solids > 1 else []
            if hinges:
                passed.append("%d solids, the leaves of %s"
                              % (solids, ", ".join(hinges)))
            elif solids > 1:
                findings.extend(_solids_said(d, shape))
            else:
                passed.append("one solid")
        crossing = [w for w in getattr(d.last_report, "warnings", [])
                    if "runs into itself" in w]
        findings.extend(crossing)
        failed = [f.name for f in d.features if getattr(f, "error", "")]
        if failed:
            findings.append("features with errors: %s" % ", ".join(failed))
        else:
            passed.append("every feature builds")
        free = []
        for f in d.features:
            sketch = getattr(f, "sketch", None)
            if sketch is not None and getattr(sketch, "dof", 0):
                free.append("%s (%d DOF)" % (f.name, sketch.dof))
        if free:
            findings.append("sketches not fully defined: %s; sketch_status "
                            "says what can move" % ", ".join(free))
        else:
            passed.append("every sketch fully defined")
        got = _requirements(d)
        if got["results"]:
            bad = [r for r in got["results"] if not r.get("pass")]
            if bad:
                findings.append("requirements not met: %s" % ", ".join(
                    str(r.get("name", "?")) for r in bad))
            else:
                passed.append("requirements met (%s)" % got["summary"])
        detail = {
            "feature_errors": [{"feature": f.name, "error": str(f.error)}
                               for f in d.features if getattr(f, "error", "")],
            "sketch_checks": [{"doc": entry.handle, "sketch": f.name}
                              for f in d.features
                              if getattr(getattr(f, "sketch", None), "dof", 0)],
            "unmet": [r for r in got["results"] if not r.get("pass")]}
    elif entry.doc_type == "assembly":
        from .assembly_ops import assembly_check
        detail = _assembly_review(assembly_check(ws, doc=entry.handle),
                                  findings, passed)
    elif entry.doc_type == "drawing":
        from .drawing_ops import review
        detail = review(entry, findings, passed)
    else:
        passed.append("nothing to check for a %s yet" % entry.doc_type)
    if entry.doc_type == "part":
        from ..core import paramlink
        paramlink.refresh(entry.document)
        findings.extend(_link_trouble(entry))
    return {"doc": entry.handle, "revision": entry.revision,
            "ok": not findings, "findings": findings, "passed": passed,
            "details": detail,
            "summary": ("self check: all %d passed" % len(passed))
            if not findings else "self check: %d to look at | %s"
            % (len(findings), findings[0])}


# --------------------------------------------- dimensions and notes on the 3D


def _comments(ws: Workspace, action: str, doc: str, refs: Any, which: Any,
              text: Any, by: Any, expected_revision: Any) -> Dict[str, Any]:
    """What people say about a part or an assembly, pinned to its faces."""
    from ..core import comments
    entry = ws.get(doc)
    d = entry.document
    if not hasattr(d, "comments"):
        raise BridgeError("BAD_VALUE", "comments are on parts and assemblies")

    def answer() -> Dict[str, Any]:
        out = []
        for c in comments.place(d):
            row = {"id": c.id, "number": c.number, "by": c.by,
                   "when": comments.when(c.at), "text": c.text,
                   "done": c.done, "on": (c.refs[0].get("kind") or "face")
                   if c.refs else None,
                   "at": [round(v, 3) for v in c.point] if c.point else None}
            if c.component:
                row["component"] = d.occurrence(c.component).name \
                    if d.occurrence(c.component) else c.component
            if c.replies:
                row["replies"] = [dict(r, at=comments.when(r["at"]))
                                  for r in c.replies]
            if c.lost:
                row["lost"] = True
            out.append(row)
        return {"doc": entry.handle, "revision": entry.revision,
                "open": sum(not c.done for c in d.comments), "comments": out}

    if action == "comments":
        return answer()
    _check_revision(entry, expected_revision)
    by = str(by or "Agent")
    chosen = None
    if action != "comment":
        chosen = next((c for c in comments.place(d)
                       if str(c.id) == str(which)), None)
        if chosen is None:
            raise BridgeError("NOT_FOUND", "no comment %r; ids: %s" % (
                which, ", ".join(str(c.id) for c in d.comments) or "none"))
    d.push_undo()
    try:
        if action == "comment":
            on, component = None, 0
            if refs:
                from .refs import resolver_for
                ref = refs[0] if isinstance(refs, list) else refs
                res = resolver_for(entry)
                if hasattr(d, "occurrences"):
                    held = res.locate(ref, "refs[0]")
                    component, on = held.occurrence.id, held.local
                    if on is None:
                        raise BridgeError("BAD_REF", "refs[0]: name a face "
                                          "or an edge of the component")
                else:
                    got = res.resolve(ref, "refs[0]")
                    if len(got.shapes) != 1:
                        raise BridgeError("BAD_REF", "refs[0] names %d "
                                          "things, not one" % len(got.shapes))
                    on = got.shapes[0]
            comments.add(d, text, by, on, component)
        elif action == "reply":
            comments.reply(d, chosen, text, by)
        elif action == "delete_comment":
            d.comments.remove(chosen)
            d.modified = True
        else:
            comments.settle(d, chosen, action == "resolve", by)
    except ValueError as exc:
        d._undo.pop()
        raise BridgeError("BAD_VALUE", str(exc))
    except BridgeError:
        d._undo.pop()
        raise
    entry.touch()
    return answer()


@op
def model_annotation(ws: Workspace, action: str = "list", doc: str = "",
                     refs: Any = None, annotation: Any = "",
                     text: Optional[str] = None,
                     tolerance: Optional[str] = None,
                     name: Optional[str] = None,
                     offset: Any = None, visible: Optional[bool] = None,
                     hole_note: bool = False, datum: str = "",
                     characteristic: str = "", datums: Any = None,
                     expected_revision: Optional[int] = None
                     ) -> Dict[str, Any]:
    """Dimensions and hole notes on the model itself (the part's Annotate
    tab): list; add {refs: one round edge or face (a diameter), a
    straight edge (its length), or two (the distance between); hole_note
    true on a hole's bore gives its note, as a drawing does}, or on one face
    or edge datum "A", or characteristic with tolerance and datums [..] for
    a feature control frame; edit {annotation, text?, tolerance?, name?, offset?};
    remove {annotation}; show / hide them all (visible)."""
    if action in ("comments", "comment", "reply", "resolve", "reopen",
                  "delete_comment"):
        return _comments(ws, action, doc, refs, annotation, text, name,
                         expected_revision)
    from ..core import annotations as core
    entry = ws.get(doc)
    d = _need_part(entry)

    def info(a) -> Dict[str, Any]:
        out = {"id": a.id, "name": a.label(), "kind": a.kind,
               "text": a.display, "value": round(a.value, 4),
               "lost": a.lost, "hidden": a.hidden}
        if a.kind == core.FRAME:
            key, zone, on = core.frame_parts(a.text)
            out.update(characteristic=key, tolerance=zone, datums=on)
        return out

    def answer() -> Dict[str, Any]:
        core.evaluate_all(d)
        out = {"doc": entry.handle, "revision": entry.revision,
               "visible": d.annotations_visible,
               "annotations": [info(a) for a in d.annotations]}
        wrong = core.check_frames(d)
        if wrong:
            out["problems"] = wrong
        return out

    def frame(key, zone, on) -> str:
        try:
            return core.frame_text(key, zone, on if isinstance(
                on, (list, tuple)) else [on] if on else [])
        except ValueError as exc:
            raise BridgeError("BAD_VALUE", str(exc))

    def find(ref) -> Any:
        for a in d.annotations:
            if str(a.id) == str(ref) or a.label() == str(ref):
                return a
        raise BridgeError("NOT_FOUND", "no annotation %r" % ref)

    if action == "list":
        return answer()
    _check_revision(entry, expected_revision)
    d.push_undo()
    if action in ("show", "hide"):
        d.annotations_visible = action == "show"
    elif action == "remove":
        a = find(annotation)
        d.annotations.remove(a)
    elif action == "add":
        if d.shape is None:
            raise BridgeError("NO_BODY", "there is no solid to annotate")
        from .refs import resolver_for
        res = resolver_for(entry)
        picks = []
        for n, ref in enumerate(refs if isinstance(refs, list)
                                else [refs]):
            got = res.resolve(ref, "refs[%d]" % n)
            if len(got.shapes) != 1:
                raise BridgeError("BAD_REF", "refs[%d]: %s names %d "
                                  "things, not one" % (n, ref,
                                                       len(got.shapes)))
            picks.append(got.shapes[0])
        said = ""
        if datum or characteristic:
            from OCP.TopAbs import TopAbs_VERTEX
            if len(picks) != 1 or picks[0].ShapeType() == TopAbs_VERTEX:
                raise BridgeError("BAD_REF", "a datum or a frame is on one "
                                  "face or one edge")
            kind = core.DATUM if datum else core.FRAME
            said = str(datum).strip().upper() if datum else frame(
                characteristic, tolerance, datums)
            tolerance = text = None
        else:
            kind = core.kind_for(picks)
        if kind is None:
            raise BridgeError("BAD_REF", "these cannot be dimensioned: one "
                              "round or straight edge, a round face or a "
                              "bore, or two things")
        if hole_note:
            if len(picks) != 1:
                raise BridgeError("BAD_REF", "a hole note is on one bore")
            kind = core.HOLE
        held, kinds = core.capture(d.shape, picks)
        a = core.ModelAnnotation(kind=kind, refs=held, ref_kinds=kinds,
                                 text=said)
        core.evaluate(a, d.shape, d)
        if a.lost:
            raise BridgeError("BAD_REF", "those cannot be measured against "
                              "each other")
        a.id = d.new_id()
        a.offset = core.default_offset(a, d.shape)
        core.evaluate_all(d)
        core.clear_of(a, d.annotations)
        if text is not None:
            a.text = str(text)
        if tolerance is not None:
            a.tolerance = str(tolerance)
        if name:
            a.name = str(name)
        d.annotations.append(a)
        d.annotations_visible = True
    elif action == "edit":
        a = find(annotation)
        if a.kind == core.FRAME and (characteristic or datums is not None
                                     or tolerance is not None):
            key, zone, on = core.frame_parts(a.text)
            a.text = frame(characteristic or key,
                           zone if tolerance is None else tolerance,
                           on if datums is None else datums)
            tolerance = text = None
        elif a.kind == core.DATUM and datum:
            a.text = str(datum).strip().upper()
        elif a.kind == core.FRAME:
            text = None
        if text is not None:
            a.text = str(text)
        if tolerance is not None:
            a.tolerance = str(tolerance)
        if name is not None:
            a.name = str(name)
        if offset is not None:
            a.offset = [float(v) for v in offset][:3]
        if visible is not None:
            a.hidden = not bool(visible)
    else:
        raise BridgeError("BAD_VALUE", "action is list, add, edit, remove, "
                          "show or hide")
    d.modified = True
    entry.touch()
    return answer()
