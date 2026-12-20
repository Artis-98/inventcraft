"""Bounded profile diagnostics and native feature experiments for an open part."""
import math
from typing import Union

from ..core import sketch_review
from ..core.features import SketchFeature
from . import ops
from .errors import BridgeError
from .workspace import Workspace


def _request(entry, action, feature, **kw):
    return dict(doc=entry.handle, action=action, feature=feature.id,
                revision=entry.revision, **kw)


def _solved(doc, feature):
    # Rebuild can restore geometry without the transient solver diagnostics.
    sketch = sketch_review.Sketch.from_dict(feature.sketch.to_dict())
    sketch.solve(doc.parameter_scope())
    return sketch


def _review(entry, start, limit):
    doc = entry.document
    job = ops.Build(entry)
    rows = []
    for f in doc.features[start:start + limit]:
        row = dict(id=f.id, name=f.name, type=f.type_name, suppressed=f.suppressed)
        if f.error:
            row["error"] = f.error
        if isinstance(f, SketchFeature):
            row["dof"] = _solved(doc, f).dof
            row["inspect"] = _request(entry, "profile", f)
        rows.append(row)
    errors = [f for f in doc.features if f.error and not f.suppressed]
    out = dict(features=rows, total=len(doc.features),
               errors=len(errors), geometry=ops.metrics(doc.shape))
    if errors:
        root = errors[0]
        out["first_error"] = dict(feature=root.name, error=root.error,
                                   dependents=[f.name for f in job.dependents(root.id)][:limit])
    return out


def _profile(entry, f, tolerance, start, limit):
    report = sketch_review.inspect_profile(f.sketch, tolerance)
    issues = report["issues"]
    rows = issues[start:start + limit]
    for row in rows:
        if "fix" in row:
            row["preview"] = _request(entry, "join", f, fixes=[row["fix"]],
                                      tolerance=tolerance, dry_run=True)
    return dict(feature=f.name, dof=_solved(entry.document, f).dof, open_ends=report["open_ends"],
                tolerance=tolerance, issues=rows, total=len(issues),
                scope="Non-construction line and arc ends, line crossings, repeated lines and circles")



def check_path(shape, path):
    """Test a closed segment, including a segment wholly inside material."""
    from ..core import kernel
    from OCP.BRepClass3d import BRepClass3d_SolidClassifier
    from OCP.TopAbs import TopAbs_OUT

    if (not isinstance(path, list) or len(path) != 2 or any(
            not isinstance(p, list) or len(p) != 3 or any(
                type(x) not in (int, float) or not math.isfinite(x) for x in p)
            for p in path)):
        raise BridgeError("BAD_VALUE", "clear_path needs two XYZ points in mm")
    a, b = path
    length = math.dist(a, b)
    if not math.isfinite(length) or length < 1e-5:
        raise BridgeError("BAD_VALUE", "Use distinct finite path endpoints")
    if shape is None or shape.IsNull() or not kernel.solids(shape):
        raise BridgeError("NO_BODY", "A clearance check needs a solid")
    unit = [(y-x)/length for x, y in zip(a, b)]
    hits = [t for t in kernel.ray_hits(shape, a, unit) if t <= length + 1e-7]
    outside = all(BRepClass3d_SolidClassifier(shape, kernel.pnt(p), 1e-6).State()
                  == TopAbs_OUT for p in path)
    return dict(segment_mm=path, clear=outside and not hits,
                first_contact_mm=hits[0] if hits else None, endpoints_outside=outside)


def _trial(ws, entry, f, field, values, clear_path):
    fields = {
        "extrude": ("distance",), "fillet": ("radius",), "shell": ("thickness",),
        "chamfer": ("distance",), "hole": ("diameter", "depth"),
        "revolve": ("angle",),
    }
    allowed = fields.get(f.type_name, ())
    if field not in allowed or field not in f.to_dict():
        raise BridgeError("BAD_VALUE", "Choose a numeric field on this feature",
                          ["Supported fields: " + ", ".join(allowed)])
    if not isinstance(values, list) or not 1 <= len(values) <= 12 or any(
            type(x) not in (int, float) or not math.isfinite(x) for x in values):
        raise BridgeError("BAD_VALUE", "Give 1 to 12 finite numeric alternatives")
    previous = f.to_dict()[field]
    rows = []
    for index, value in enumerate(values):
        if ws.should_cancel():
            break
        ws.progress(index + 1, len(values), f.name)
        result = ops.edit_feature(ws, f.id, doc=entry.handle, params={field: value},
                                  dry_run=True, expected_revision=entry.revision, clear_path=clear_path)
        report = result["preview_report"]
        row = dict(value=value, ok=result["ok"] and report["ok"])
        if "path_check" in result:
            row["path_check"] = result["path_check"]
            row["rebuilt"] = report["ok"]
        if report["warnings"]:
            row["warnings"] = report["warnings"]
        if row["ok"]:
            row.update(after=result["after"], delta=result["delta"],
                       apply=_request(entry, "set_value", f, field=field,
                                      values=[value], dry_run=False, clear_path=clear_path))
        else:
            row["error"] = result.get("error", report["errors"])
        rows.append(row)
    return dict(field=field, previous=previous, trials=rows,
                complete=len(rows) == len(values),
                note="Each alternative starts at the same revision. Review the geometry before applying.")


@ops.op
def part_assist(ws: Workspace, action: str = "review", doc: str = "",
                feature: Union[str, int] = "", tolerance: float = 0.1, fixes=None,
                field: str = "", values=None, dry_run: bool = True,
                revision=None, start: int = 0, limit: int = 20,
                expected_revision=None, clear_path=None):
    entry = ws.get(doc)
    d = ops._need_part(entry)
    if type(dry_run) is not bool:
        raise BridgeError("BAD_VALUE", "Use a boolean dry_run")
    if revision is not None and type(revision) is not int:
        raise BridgeError("BAD_VALUE", "Use an integer revision")
    ops._check_revision(entry, revision)
    ops._check_revision(entry, expected_revision)
    if type(start) is not int or type(limit) is not int or start < 0 or not 1 <= limit <= 100:
        raise BridgeError("BAD_VALUE", "Use start >= 0 and limit 1 to 100")
    if action not in ("review", "profile", "join", "compare", "set_value"):
        raise BridgeError("BAD_VALUE", "Use review, profile, join, compare or set_value")
    if not dry_run and action in ("join", "set_value") and revision is None:
        raise BridgeError("BAD_VALUE", "Use the revision from a preview")
    if clear_path is not None and action not in ("compare", "set_value"):
        raise BridgeError("BAD_VALUE", "Use clear_path with compare or set_value")
    if action == "review":
        out = _review(entry, start, limit)
    else:
        f = ops._find(entry, feature)
        if action in ("profile", "join"):
            if not isinstance(f, SketchFeature):
                raise BridgeError("WRONG_TYPE", "Choose a 2D sketch")
            if type(tolerance) not in (int, float):
                raise BridgeError("BAD_VALUE", "Use a gap tolerance in mm")
            try:
                if action == "profile":
                    out = _profile(entry, f, tolerance, start, limit)
                else:
                    if (not isinstance(fixes, list) or not all(isinstance(k, str) for k in fixes)
                            or len(fixes) > 100):
                        raise BridgeError("BAD_VALUE", "Choose up to 100 join IDs")
                    updated, movement, after = sketch_review.preview_joins(
                        f.sketch, d.parameter_scope(), tolerance, fixes)
                    out = ops.edit_feature(ws, f.id, doc=entry.handle,
                                           params={"sketch": updated.to_dict()},
                                           dry_run=dry_run, expected_revision=entry.revision)
                    if out["ok"]:
                        out.update(max_movement_mm=movement, open_ends=after["open_ends"],
                                   dof=updated.dof)
                        if dry_run:
                            out["apply"] = _request(entry, action, f, fixes=fixes,
                                                    tolerance=tolerance, dry_run=False)
            except ValueError as exc:
                raise BridgeError("BAD_VALUE", str(exc)) from exc
        else:
            if action == "set_value" and (not isinstance(values, list) or len(values) != 1):
                raise BridgeError("BAD_VALUE", "Choose one value from compare")
            out = _trial(ws, entry, f, field, values, clear_path)
            if action == "set_value" and not dry_run:
                if not out["complete"] or not out["trials"][0]["ok"]:
                    raise BridgeError("FEATURE_FAILED", "Trial failed or was cancelled. No edit applied.",
                                      trials=out["trials"])
                out = ops.edit_feature(ws, f.id, doc=entry.handle, params={field: values[0]},
                                       expected_revision=revision, clear_path=clear_path)
    if start + limit < out.get("total", 0):
        out["resume"] = dict(doc=entry.handle, action=action, feature=feature,
                             tolerance=tolerance, start=start + limit, limit=limit,
                             revision=entry.revision)
    return dict(out, doc=entry.handle, revision=entry.revision, action=action)
