"""Making things, through the bridge: exploded views, how each part is
made, and 3D milling toolpaths.

Exploded views live in an assembly (``core/core_explode.py``): named lists of
moves, each in a step, that pull components apart for drawings and
instruction manuals without moving anything for real. ``exploded_views``
reads them; ``explode`` makes and changes them, each call one undoable
change. A drawing then shows one with drawing_base_view(exploded=...,
step=...).

How a part is made (plasma, saw, CNC milling, 3D print, bought...) is the
part's own "Process" property, guessed from what it is built of until
someone says (``core/process.py``). ``manufacturing`` lists it for every
part of an assembly with the material, and sets either.

``mill`` makes 3D milling toolpaths for a part (``core/cam3d.py``):
roughing, waterline and raster finishing, from any side, written as
G-code.
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from ..core import bom as core_bom
from ..core import cam3d, fileformat, materials, process
from ..core import explode as core_explode
from . import ops
from .assembly_ops import (_apply, _stamped, component_file,
                           find_occurrence, need_assembly)
from .errors import BridgeError
from .workspace import Workspace

op = ops.op

AXIS_WORDS = {"+x": (1, 0, 0), "-x": (-1, 0, 0), "+y": (0, 1, 0),
              "-y": (0, -1, 0), "+z": (0, 0, 1), "-z": (0, 0, -1),
              "x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1),
              "up": (0, 0, 1), "down": (0, 0, -1)}


def _direction(value: Any) -> List[float]:
    if isinstance(value, str):
        found = AXIS_WORDS.get(value.strip().lower())
        if found is None:
            raise BridgeError("BAD_VALUE", "direction %r: give +X, -X, "
                              "+Y, -Y, +Z, -Z or [x, y, z]" % value)
        return [float(c) for c in found]
    try:
        d = [float(c) for c in value][:3]
    except Exception:
        raise BridgeError("BAD_VALUE", "direction is +X..-Z or [x, y, z]")
    if len(d) != 3 or sum(c * c for c in d) < 1e-12:
        raise BridgeError("BAD_VALUE", "direction needs three numbers, "
                          "not all zero")
    return core_explode._unit(d)


def _view_info(d, view: core_explode.ExplodedView) -> Dict[str, Any]:
    def name(oid: int) -> str:
        o = d.occurrence(oid)
        return o.name if o is not None else "#%d" % oid

    steps = []
    for n in view.steps():
        steps.append({"step": n, "title": view.titles.get(n, ""),
                      "components": [name(o) for o in view.in_step(n)]})
    moved = {o for m in view.moves for o in m.occurrences}
    base = [o.name for o in d.occurrences if o.id not in moved
            and not o.suppressed]
    return {"name": view.name, "steps": steps, "base": base,
            "trails": view.trails,
            "moves": [{"id": m.id, "step": m.step,
                       "components": [name(o) for o in m.occurrences],
                       "carried": [name(o) for o in m.carry],
                       "kind": "turn" if m.kind == core_explode.TURN else "slide",
                       "direction": [round(c, 4) for c in m.direction],
                       "distance": round(m.distance, 3),
                       **({"origin": [round(c, 3) for c in m.origin]}
                          if m.kind == core_explode.TURN else {}),
                       "trail": m.trail} for m in view.moves]}


@op
def exploded_views(ws: Workspace, doc: str = "") -> Dict[str, Any]:
    """An assembly's exploded views: steps, what goes on in each, and
    every move."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    views = [_view_info(d, v) for v in core_explode.views_of(d)]
    return {"doc": entry.handle, "revision": entry.revision,
            "exploded_views": views,
            "summary": "%d exploded view%s%s" % (
                len(views), "" if len(views) == 1 else "s",
                (": " + ", ".join("%s (%d steps)" % (v["name"],
                                                     len(v["steps"]))
                                  for v in views)) if views else "")}


@op
def explode(ws: Workspace, doc: str = "", action: str = "auto",
            view: str = "", name: str = "", components: Any = None,
            direction: Any = "+Z", distance: Any = None, angle: Any = None,
            step: Any = None, trail: Optional[bool] = None,
            carry: Any = None, move: Any = None, title: str = "",
            spacing: float = 1.0, dry_run: bool = False,
            expected_revision: Optional[int] = None) -> Dict[str, Any]:
    """Make or change an exploded view; see the tool's notes."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    if d.occurrences and not any(o.shape is not None for o in d.occurrences):
        d.rebuild()
    actions = ("auto", "create", "slide", "turn", "edit_move",
               "delete_move", "title", "rename", "delete", "renumber",
               "suggest_steps")
    if action not in actions:
        raise BridgeError("BAD_VALUE", "action is one of %s"
                          % ", ".join(actions))

    def pick(text: str = "") -> core_explode.ExplodedView:
        wanted = text or view
        views = core_explode.views_of(d)
        if not views:
            raise BridgeError("NOT_FOUND", "the assembly has no exploded "
                              "view yet", ["explode(action=\"auto\") or "
                                           "\"create\" makes one."])
        if not wanted:
            if len(views) == 1:
                return views[0]
            raise BridgeError("BAD_VALUE", "say which view: %s"
                              % ", ".join(v.name for v in views))
        found = core_explode.find(d, wanted)
        if found is None:
            raise BridgeError("NOT_FOUND", "no exploded view %r" % wanted,
                              ["There are: %s." % ", ".join(
                                  v.name for v in views)])
        return found

    def ids(value: Any, what: str) -> List[int]:
        if value in (None, "", []):
            return []
        items = value if isinstance(value, (list, tuple)) else [value]
        return [find_occurrence(d, item, what).id for item in items]

    def the_move(target: core_explode.ExplodedView) -> core_explode.Move:
        try:
            wanted = int(move)
        except Exception:
            raise BridgeError("BAD_VALUE", "move is the move's id, from "
                              "exploded_views()")
        found = next((m for m in target.moves if m.id == wanted), None)
        if found is None:
            raise BridgeError("NOT_FOUND", "%s has no move %s"
                              % (target.name, wanted))
        return found

    def mutate():
        if action == "auto":
            made = core_explode.auto_explode(
                d, (name or "").strip() or core_explode.unique_name(d),
                spacing=max(0.1, float(spacing or 1.0)))
            if core_explode.find(d, made.name) is not None:
                raise BridgeError("BAD_NAME", "there is already an exploded "
                                  "view called %s" % made.name)
            d.exploded.append(made)
            return made
        if action == "create":
            label = (name or "").strip() or core_explode.unique_name(d)
            if core_explode.find(d, label) is not None:
                raise BridgeError("BAD_NAME", "there is already an exploded "
                                  "view called %s" % label)
            made = core_explode.ExplodedView(label)
            d.exploded.append(made)
            return made
        target = pick()
        if action in ("slide", "turn"):
            moving = ids(components, "components")
            if not moving:
                raise BridgeError("BAD_VALUE", "components: the ones to "
                                  "move, by name")
            amount = angle if action == "turn" else distance
            if amount is None:
                amount = 90.0 if action == "turn" else 0.0
            middles = core_explode.centres(d)
            points = [middles[i] for i in moving if i in middles]
            origin = [sum(p[k] for p in points) / len(points)
                      for k in range(3)] if points else [0.0, 0.0, 0.0]
            target.add(core_explode.Move(
                step=int(step) if step else target.last_step() + 1,
                occurrences=moving, carry=ids(carry, "carry"),
                kind=core_explode.TURN if action == "turn" else core_explode.MOVE,
                direction=_direction(direction), distance=float(amount),
                origin=origin, trail=True if trail is None else bool(trail)))
            return target
        if action == "edit_move":
            m = the_move(target)
            if step is not None:
                m.step = max(1, int(step))
            if distance is not None and m.kind == core_explode.MOVE:
                m.distance = float(distance)
            if angle is not None and m.kind == core_explode.TURN:
                m.distance = float(angle)
            if trail is not None:
                m.trail = bool(trail)
            if components not in (None, "", []):
                m.occurrences = ids(components, "components")
            if carry is not None:
                m.carry = ids(carry, "carry")
            if isinstance(direction, (list, tuple)) or (
                    isinstance(direction, str) and direction != "+Z"):
                m.direction = _direction(direction)
            return target
        if action == "delete_move":
            target.remove(the_move(target).id)
            return target
        if action == "title":
            if not step:
                raise BridgeError("BAD_VALUE", "step: which step to name")
            if title:
                target.titles[int(step)] = title
            else:
                target.titles.pop(int(step), None)
            return target
        if action == "rename":
            label = (name or "").strip()
            if not label:
                raise BridgeError("BAD_VALUE", "name: the new name")
            if core_explode.find(d, label) is not None:
                raise BridgeError("BAD_NAME", "there is already one "
                                  "called %s" % label)
            target.name = label
            return target
        if action == "renumber":
            target.renumber()
            return target
        if action == "suggest_steps":
            # the steps put in an order the parts can really go in
            target._said = core_explode.suggest_steps(d, target)
            return target
        d.exploded.remove(target)
        return None

    def finish(made, _report):
        if made is None:
            return {"summary": "deleted the exploded view | rev @REV@"}
        info = _view_info(d, made)
        if action == "suggest_steps":
            info["moved"] = list(getattr(made, "_said", []) or [])
        return {"exploded_view": info,
                "summary": "%s %s: %d moves in %d steps | rev @REV@" % (
                    action, made.name, len(made.moves),
                    len(made.steps()))}

    out = _apply(entry, mutate, finish, dry_run, "explode",
                 expected_revision)
    return _stamped(out)


@op
def manual(ws: Workspace, doc: str = "", view: str = "", path: str = "",
           pdf: str = "", parts_page: bool = True, title: str = "",
           overwrite: bool = False, layout: str = "booklet",
           style: str = "classic", fill_opacity: float = 1.0,
           font: str = "") -> Dict[str, Any]:
    """An assembly manual drawn from an exploded view; see the tool."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    if not d.path or getattr(d, "modified", False):
        raise BridgeError(
            "NOT_SAVED", "the manual is drawn from the saved assembly",
            ["save_document(doc=%r) first." % entry.handle])
    views = core_explode.views_of(d)
    chosen = core_explode.find(d, view) if view else (
        views[0] if len(views) == 1 else None)
    if chosen is None:
        raise BridgeError(
            "NOT_FOUND", "say which exploded view" if views and not view
            else "no exploded view %r" % view,
            ["There are: %s." % (", ".join(v.name for v in views)
                                 or "none; explode(action=\"auto\") "
                                 "makes one")])
    path = ops._absolute(path or os.path.join(
        os.path.dirname(d.path), "%s Manual.icdraw" % os.path.splitext(
            os.path.basename(d.path))[0]), "manual")
    if not path.lower().endswith(".icdraw"):
        raise BridgeError("BAD_PATH", "the manual is a drawing: an "
                          ".icdraw path")
    for target in [path] + ([pdf] if pdf else []):
        if os.path.exists(target) and not overwrite:
            raise BridgeError("WOULD_OVERWRITE", "%s already exists"
                              % target, ["Pass overwrite: true only if the "
                                         "user asked to replace it."])
    from ..core import manual as core_manual
    from ..core import views as viewgen
    from ..core.drawing import DrawingDocument
    if layout not in core_manual.LAYOUTS or style not in core_manual.STYLES:
        raise BridgeError("BAD_VALUE", "layout must be booklet, single_page or cards; "
                          "style must be classic, color or pastel")
    drawing = DrawingDocument()
    drawing.path = path
    stem = os.path.splitext(os.path.basename(d.path))[0]
    drawing.properties["Title"] = "%s, assembly" % stem
    try:
        sheets = core_manual.build(drawing, d.path, chosen.name,
                                   library=d.library, parts_page=parts_page,
                                   title=title or stem, layout=layout, style=style,
                                   fill_opacity=fill_opacity, font=font)
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc)) from exc
    report = viewgen.Generator().rebuild(drawing)
    drawing.save(path)
    out: Dict[str, Any] = {
        "path": path, "sheets": [s.name for s in sheets],
        "views": sum(len(s.views) for s in drawing.sheets),
        "errors": [e for e in report.errors][:10]}
    if pdf:
        pdf = ops._absolute(pdf, "manual pdf")
        from .drawing_ops import qt_application
        qt_application()
        from ..ui import drawingexport
        drawingexport.to_pdf(drawing, pdf)
        out["pdf"] = pdf
    out["summary"] = "manual of %s: %d pages (%s)%s" % (
        chosen.name, len(sheets), ", ".join(out["sheets"]),
        " | " + os.path.basename(pdf) if pdf else "")
    return out


# ------------------------------------------------------------ making

@op
def manufacturing(ws: Workspace, doc: str = "",
                  set_process: Optional[Dict[str, str]] = None,
                  set_material: Optional[Dict[str, str]] = None
                  ) -> Dict[str, Any]:
    """Every part of an assembly with how it is made and its material;
    optionally sets either on parts, by component or part name."""
    entry = ws.get(doc)
    d = need_assembly(entry)
    if d.occurrences and not any(o.shape is not None for o in d.occurrences):
        d.rebuild()
    base = d.base_dir
    library = d.library

    def path_of(name: str) -> str:
        # a part used several times is one file: its name, or any of its
        # occurrences, or its file name, all say which
        low = str(name).strip().lower()
        same = [o for o in d.occurrences
                if o.name.lower() == low
                or o.name.rsplit(":", 1)[0].lower() == low
                or os.path.splitext(o.ref.name)[0].lower() == low
                or o.ref.name.lower() == low]
        files = {os.path.normcase(component_file(d, o) or "") for o in same}
        o = same[0] if same and len(files) == 1 else find_occurrence(
            d, name, "component")
        path = component_file(d, o)
        if not path or not os.path.exists(path):
            raise BridgeError("NOT_FOUND", "%s has no file to change"
                              % o.name)
        if fileformat.type_for_path(path) != fileformat.PART:
            raise BridgeError("WRONG_TYPE", "%s is not a part" % o.name)
        return path

    changed = []
    known = materials.library().materials
    for name, value in (set_material or {}).items():
        if value not in known:
            raise BridgeError("BAD_VALUE", "no material %r" % value,
                              ["The library has: %s." % ", ".join(
                                  sorted(known))])
    for name, value in (set_process or {}).items():
        path = path_of(name)
        held = ws.by_path(path)
        if held is not None:
            if value:
                held.document.properties[process.PROPERTY] = value
            else:
                held.document.properties.pop(process.PROPERTY, None)
            held.document.modified = True
        else:
            core_bom.write_properties(path, {process.PROPERTY: value or ""})
        changed.append("%s: process %s" % (name, value or "guessed"))
    for name, value in (set_material or {}).items():
        path = path_of(name)
        held = ws.by_path(path)
        if held is not None:
            held.document.material = value
            if hasattr(held.document, "_density_override"):
                held.document._density_override = None
            held.document.modified = True
        else:
            core_bom.write_material(path, value)
        changed.append("%s: material %s" % (name, value))

    rows = core_bom.rows_for(d, base, library, recurse=True)
    out_rows = []
    counts: Dict[str, int] = {}
    for row in rows:
        picked = process.chosen(row.extra)
        guessed, why = ("", "") if picked else process.guess(row.path,
                                                             library)
        how = picked or guessed
        counts[how or "unknown"] = counts.get(how or "unknown", 0) + \
            row.quantity
        out_rows.append({"part": row.part_number, "qty": row.quantity,
                         "material": row.material or "Generic",
                         "process": how, "guessed": not picked,
                         **({"why": why} if why and not picked else {}),
                         "file": os.path.basename(row.path)})
    return {"doc": entry.handle, "parts": out_rows,
            "by_process": counts, "changed": changed,
            "choices": list(process.CHOICES),
            "summary": "%d lines | %s%s" % (
                len(out_rows), ", ".join("%s %d" % kv for kv in
                                         sorted(counts.items())),
                (" | changed %d" % len(changed)) if changed else "")}


# ----------------------------------------------------------------- mill

def _operation(spec: Dict[str, Any], n: int) -> cam3d.Operation:
    kind = str(spec.get("kind", "roughing"))
    if kind not in cam3d.OPERATIONS:
        raise BridgeError("BAD_VALUE", "operation %d: kind is one of %s"
                          % (n, ", ".join(cam3d.OPERATIONS)))
    tool = spec.get("tool") or {}
    shape = str(tool.get("kind", "flat" if kind == "roughing" else "ball"))
    if shape not in cam3d.TOOL_KINDS:
        raise BridgeError("BAD_VALUE", "operation %d: tool kind is one of "
                          "%s" % (n, ", ".join(cam3d.TOOL_KINDS)))
    diameter = float(tool.get("diameter", 6.0 if kind == "roughing"
                              else 4.0))
    if not 0.1 <= diameter <= 100:
        raise BridgeError("BAD_VALUE", "operation %d: tool diameter %g mm "
                          "is outside 0.1 to 100" % (n, diameter))
    t = cam3d.Tool(shape, diameter, float(tool.get("corner", 0.0)),
                   int(tool.get("number", n)))
    default_over = diameter * (0.45 if kind == "roughing" else 0.1)
    return cam3d.Operation(
        kind, t, stepover=float(spec.get("stepover", default_over)),
        stepdown=float(spec.get("stepdown", 2.0 if kind == "roughing"
                                else 0.4)),
        allowance=float(spec.get("allowance", 0.3 if kind == "roughing"
                                 else 0.0)),
        feed=float(spec.get("feed", 1000.0)),
        plunge=float(spec.get("plunge", 300.0)),
        spindle=float(spec.get("spindle", 18000.0)),
        angle=float(spec.get("angle", 0.0)), name=str(spec.get("name", "")),
        steep=float(spec.get("steep", 45.0 if kind == "waterline" else 0)))


@op
def mill(ws: Workspace, doc: str = "", operations: Any = None,
         side: str = "top", stock: Any = None, path: str = "",
         overwrite: bool = False, resolution: float = 0.0
         ) -> Dict[str, Any]:
    """3D milling toolpaths for a part; see the tool's notes."""
    entry = ws.get(doc)
    if entry.doc_type != "part":
        raise BridgeError("WRONG_TYPE", "mill works on a part; open the "
                          "part to machine")
    shape = entry.document.shape
    if shape is None:
        raise BridgeError("NO_BODY", "the part has no body to machine")
    if side not in cam3d.SIDES:
        raise BridgeError("BAD_VALUE", "side is one of %s"
                          % ", ".join(cam3d.SIDES))
    specs = operations or [{"kind": "roughing"}, {"kind": "raster"}]
    if not isinstance(specs, list) or not specs:
        raise BridgeError("BAD_VALUE", "operations is a list of "
                          "{kind, tool, ...}")
    ops_list = [_operation(s if isinstance(s, dict) else {"kind": s}, n)
                for n, s in enumerate(specs, 1)]
    tris = cam3d.triangles(shape, 0.01)
    margins = stock or {}
    if not isinstance(margins, dict):
        raise BridgeError("BAD_VALUE", "stock is {side, top} margins in mm")
    block = cam3d.Stock.around(tris, side=float(margins.get("side", 3.0)),
                               top=float(margins.get("top", 1.0)))
    if path:
        path = ops._absolute(path, "mill")
        if os.path.exists(path) and not overwrite:
            raise BridgeError("WOULD_OVERWRITE", "%s already exists" % path,
                              ["Pass overwrite: true only if the user "
                               "asked to replace it."])
    job = cam3d.MillJob(block, ops_list, resolution=float(resolution or 0),
                        side=side)
    result = cam3d.run(job, tris)
    left = cam3d.simulate(result)
    import numpy as np
    # a cell of sideways slack: the simulation rounds the tool to its grid
    H = result.part
    near = np.minimum.reduce([np.roll(np.roll(H, a, 0), b, 1)
                              for a in (-1, 0, 1) for b in (-1, 0, 1)])
    gouge = float(np.nanmax(np.where(np.isfinite(left), near - left,
                                     -np.inf)))
    paths = [{"operation": p.operation.label(),
              "cut_mm": round(p.cutting_length(), 1),
              "minutes": round(p.machining_minutes(), 1),
              "moves": len(p.moves)} for p in result.toolpaths]
    out: Dict[str, Any] = {
        "doc": entry.handle, "side": side,
        "stock": {k: round(v, 3) for k, v in result.stock.to_dict().items()},
        "grid_mm": round(result.grid.res, 3), "toolpaths": paths,
        "minutes": round(sum(p["minutes"] for p in paths), 1),
        "deepest_into_part_mm": round(max(gouge, 0.0), 3),
        "seconds": round(result.seconds, 2)}
    if path:
        code = cam3d.gcode(result, title=os.path.splitext(
            os.path.basename(entry.document.path or "part"))[0] or "part")
        with open(path, "w", encoding="ascii", newline="\n") as f:
            f.write(code)
        out["gcode"] = path
        out["lines"] = code.count("\n")
    warns = []
    if gouge > 0.05:
        warns.append("the simulation shows cuts into the part up to %.2f "
                     "mm: check it before cutting, or pass a finer "
                     "resolution" % gouge)
    if warns:
        out["warnings"] = warns
    out["summary"] = "%d operation%s from the %s | about %.0f min%s" % (
        len(paths), "" if len(paths) == 1 else "s", side, out["minutes"],
        (" | %s" % os.path.basename(path)) if path else "")
    return out


# ------------------------------------------------- plasma CAM sheets, by file

CAM_ACTIONS = {
    "create": "{width?, height?, thickness?, margin?, process?}: a new "
              "sheet at path (refused if the file is there, unless "
              "overwrite)",
    "info": "what is on the sheet, its settings and the toolpath; read only",
    "settings": "{width?, height?, thickness?, margin?, process?, "
                "lead_length?, material?}",
    "add_part": "{file (absolute .icpart), count?, label?}: laid out with "
                "the rest",
    "remove_part": "{part (its name or id)}",
    "move": "{part, position [x, y], rotation?, mirror?}: by hand",
    "arrange": "every part laid out again, by box, rows across the sheet",
    "nest": "{mode? (shape: by outline, or straight: cuts from edge to "
            "edge), turns? (none, 180, 90, 45, 15), gap?, seconds? (15), "
            "count? (of the sheet's own size), sizes? ([[width, height, "
            "count or \"\"]]), keep_manual?}: laid out close together on as "
            "few sheets as will do; add_part's count sets how many",
    "dxf": "{out (absolute .dxf)}: the cut paths, a file a sheet, numbered "
           "when there are several",
    "gcode": "{out (absolute path)}: G-code for the sheet's process, a file "
             "a sheet",
}


@op
def cam_sheet(ws: Workspace, action: str, path: str,
              args: Optional[Dict[str, Any]] = None,
              overwrite: bool = False) -> Dict[str, Any]:
    """A plasma or laser sheet (.iccam), changed in its file: see
    CAM_ACTIONS.  Every change is saved; the old file is kept in
    OldVersions as any save keeps it."""
    from ..core import cam
    from ..core.params import ExpressionError, evaluate
    args = dict(args or {})
    if action not in CAM_ACTIONS:
        raise BridgeError("BAD_VALUE", "no cam action %r" % action, [
            "%s %s" % kv for kv in CAM_ACTIONS.items()])
    if not path or not os.path.isabs(path):
        raise BridgeError("BAD_VALUE", "path: the sheet's absolute .iccam "
                          "path")
    keys = {"width": "sheet_width", "height": "sheet_height",
            "thickness": "sheet_thickness", "margin": "margin",
            "lead_length": "lead_length"}

    def settle(sheet, given) -> None:
        for key, value in given.items():
            if key in keys:
                least = key in ("margin", "lead_length")
                try:
                    size = evaluate(str(value), sheet.scope())
                except ExpressionError as exc:
                    raise BridgeError("BAD_VALUE", "%s: %s" % (key, exc))
                if size < 0 or (size == 0 and not least):
                    raise BridgeError("BAD_VALUE", "%s must be %s, not %g mm"
                                      % (key, "0 or more" if least else
                                         "above 0", size))
                setattr(sheet, keys[key], str(value))
            elif key == "process":
                if not sheet.apply_process(str(value)):
                    from ..core import gcode
                    raise BridgeError("BAD_VALUE", "no process %r; there "
                                      "are %s" % (value, "; ".join(
                                          '"%s"' % p.name
                                          for p in gcode.processes())))
            elif key == "material":
                sheet.material = str(value)
            else:
                raise BridgeError("BAD_VALUE", "a sheet has no %s" % key)

    if action == "create":
        if os.path.exists(path) and not overwrite:
            raise BridgeError("WOULD_OVERWRITE", "%s is there already" % path,
                              ["overwrite=true replaces it."])
        sheet = cam.CamDocument()
        settle(sheet, args)
        sheet.path = path
        sheet.save(path)
    else:
        try:
            sheet = cam.CamDocument.load(path)
        except Exception as exc:                        # noqa: BLE001
            raise BridgeError("NOT_FOUND", "cannot open %s: %s"
                              % (path, exc))

    def find(ref):
        for p in sheet.parts:
            if str(p.id) == str(ref) or p.name == str(ref):
                return p
        raise BridgeError("NOT_FOUND", "no part %r on the sheet; there are "
                          "%s" % (ref, ", ".join(p.name
                                                 for p in sheet.parts)))

    changed = action not in ("info", "dxf", "gcode", "create")
    if action == "settings":
        settle(sheet, args)
    elif action == "add_part":
        file = str(args.get("file", ""))
        if not os.path.isfile(file):
            raise BridgeError("NOT_FOUND", "file: no part at %r" % file)
        count = args.get("count", 1)
        try:
            many = int(count)
            if many != float(count) or many < 1:
                raise ValueError
        except (TypeError, ValueError):
            raise BridgeError("BAD_VALUE", "count is a whole number of "
                              "pieces from 1, not %r" % (count,))
        for _n in range(many):
            sheet.add_part(file, str(args.get("label", "") or ""))
        sheet.rebuild()
        sheet.auto_arrange(only_new=True)
    elif action == "remove_part":
        sheet.remove_part(find(args.get("part")).id)
    elif action == "move":
        placed = find(args.get("part"))
        sheet.move_part(placed.id, args.get("position"),
                        args.get("rotation"), args.get("mirror"))
    elif action == "arrange":
        sheet.rebuild()
        sheet.auto_arrange()
    elif action == "nest":
        known = set(sheet.nest.to_dict())
        for key in args:
            if key not in known:
                raise BridgeError("BAD_VALUE", "a nest has no %s; it has %s"
                                  % (key, ", ".join(sorted(known))))
        given = {**sheet.nest.to_dict(), **args}
        if str(given["turns"]) not in cam.NEST_TURNS:
            raise BridgeError("BAD_VALUE", "turns: one of %s"
                              % ", ".join(cam.NEST_TURNS))
        sheet.nest = cam.NestSettings.from_dict(given)
        sheet.rebuild()
        try:
            sheet.run_nest()
        except ValueError as exc:
            raise BridgeError("BAD_VALUE", str(exc))
    report = sheet.rebuild()
    out: Dict[str, Any] = {"path": path, "report": report.message,
                           "parts": [{"id": p.id, "name": p.name,
                                      "position": list(p.position),
                                      "rotation": p.rotation,
                                      "sheet": p.sheet + 1}
                                     for p in sheet.parts],
                           "settings": {"width": sheet.sheet_width,
                                        "height": sheet.sheet_height,
                                        "thickness": sheet.sheet_thickness,
                                        "margin": sheet.margin,
                                        "process": sheet.process,
                                        "tool": sheet.tool_diameter}}
    if len(sheet.sheets) > 1 or sheet.left_out():
        out["sheets"] = [
            {"size": list(s.size or sheet.own_size()),
             "parts": len(sheet.on_sheet(i)),
             "used": round(sheet.used_share(i), 4),
             **({"offcut": list(s.offcut)} if s.offcut else {})}
            for i, s in enumerate(sheet.sheets)]
        out["did_not_fit"] = [p.name for p in sheet.left_out()]
    if report.errors:
        out["errors"] = list(report.errors)
    if report.warnings:
        out["warnings"] = list(report.warnings)
    if changed:
        sheet.save(path)
    if action in ("dxf", "gcode"):
        target = str(args.get("out", ""))
        if not os.path.isabs(target):
            raise BridgeError("BAD_VALUE", "out: an absolute path")
        try:
            there = sheet.already_there(target)
        except fileformat.FileFormatError as exc:
            raise BridgeError("BAD_VALUE", str(exc)) from exc
        if there and not overwrite:
            raise BridgeError("WOULD_OVERWRITE", "%s is there already"
                              % ", ".join(there),
                              ["overwrite=true replaces it."])
        try:
            written = sheet.export_all(action, target)
            out["written"] = written[0] if len(written) == 1 else written
        except Exception as exc:                        # noqa: BLE001
            raise BridgeError("BAD_VALUE", str(exc))
    out["summary"] = "%s: %s" % (action, report.message)
    return out
