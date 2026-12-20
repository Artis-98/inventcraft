"""Read-only checks on saved dependencies. No active document or saved shop edits."""
from collections import Counter
from dataclasses import asdict, replace
import hashlib
import json
import math
import os
from pathlib import Path

from ..core import flat_clearance, kernel, sheetrules
from . import ops
from .errors import BridgeError
from .workspace import Workspace


def machines(overrides):
    base = sheetrules.load_shop()
    if overrides is None:
        return base, base
    allowed = set(asdict(base)) - {"notes"}
    if not isinstance(overrides, dict) or set(overrides) - allowed:
        raise BridgeError("BAD_VALUE", "Use numeric machine limits: " + ", ".join(sorted(allowed)))
    for key, value in overrides.items():
        if (type(value) not in (int, float) or not math.isfinite(value) or value < 0
                or (not value and key in ("table_x", "table_y", "max_cut"))):
            raise BridgeError("BAD_VALUE", "Invalid machine dimension: " + key)
    return base, replace(base, **overrides)


def fingerprint(source, paths, limits, equipment):
    """Cover subassemblies as well as counted parts and effective shop dimensions."""
    machine = asdict(equipment)
    del machine["notes"]
    spec = [str(source), {k: float(v) for k, v in (limits or {}).items()},
            {k: float(v) for k, v in machine.items()}]
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True).encode())
    for path in sorted(paths):
        digest.update(str(path).encode() + b"\0")
        with path.open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def match(expected, actual):
    if expected is not None and expected != actual:
        raise BridgeError("STALE_REVISION", "Saved models, limits or equipment changed. "
                          "Repeat manufacturing_preflight before continuing.")


def review(source, allowed_dirs=None, limits=None, equipment=None, start=0, count=20,
           kind="", model="", preview=False, expected_review=None):
    from .design_ops import _sheet_report
    from .drawing_package import plan

    source = Path(ops._absolute(source, "manufacturing_preflight")).resolve()
    roots = None if allowed_dirs is None else [Path(d).resolve() for d in allowed_dirs]
    if type(start) is not int or start < 0 or type(count) is not int or not 1 <= count <= 100:
        raise BridgeError("BAD_VALUE", "Use start >= 0 and count from 1 to 100")
    if kind not in ("", "edge", "bend", "web", "radius", "shop", "geometry", "rule"):
        raise BridgeError("BAD_VALUE", "Unknown finding kind")
    try:
        flat_clearance.validate(limits)
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc)) from exc
    base, selected = machines(equipment)
    paths = set()
    jobs = plan(source, True, roots, paths)
    token = fingerprint(source, paths, limits, selected)
    match(expected_review, token)
    root = Path(os.path.commonpath([str(p.parent) for p in paths]))
    names = [Path(j["source"]).relative_to(root).as_posix() for j in jobs]
    if model and model not in names:
        raise BridgeError("BAD_VALUE", "Use the relative model name from preflight")
    result = dict(review_id=token, machines=selected.lines(), dependencies=len(paths),
                  requires_review=True, findings=[], models=[], start=start)
    if equipment:
        result["configured_machines"] = base.lines()
    counts, levels = Counter(), Counter()
    dimensions = {}
    totals = Counter()

    def maximum(key, value, name):
        if key not in dimensions or value > dimensions[key]["mm"]:
            dimensions[key] = dict(mm=value, model=name)

    matched = 0
    blocked = False
    for job, name in zip(jobs, names):
        if model and model != name:
            continue
        row = dict(model=name, quantity=job["quantity"], findings=0)
        result["models"].append(row)
        totals["checked_models"] += 1
        page = result["findings"]
        first = len(page)

        def add(category, level, **detail):
            nonlocal matched, blocked
            counts[category] += 1
            levels[level] += 1
            row["findings"] += 1
            if level in ("error", "fault"):
                blocked = True
            if kind and kind != category:
                return
            if start <= matched < start + count:
                page.append(dict(model=name, index=matched, kind=category, level=level, **detail))
            matched += 1

        def violation(v):
            add(v["kind"], "warning", **{k: val for k, val in v.items() if k != "kind"})

        def inspect_flat(flat):
            dims = flat.extents()
            row.update(flat_mm=[round(v, 3) for v in dims], bends=len(flat.bends))
            maximum("blank_long", max(dims), name)
            maximum("blank_short", min(dims), name)
            maximum("cut_thickness", flat.thickness, name)
            if flat.bends:
                maximum("bend_length", max(math.dist(a, b) for a, b, _ in flat.bends), name)
                maximum("bend_thickness", flat.thickness, name)
            totals["sheet_pieces"] += row["quantity"]
            totals["bends"] += len(flat.bends) * row["quantity"]
            if equipment:
                row["configured_findings"] = [
                    f.text for f in sheetrules.check(d, shop=base, flat=flat)
                    if f.level in ("fault", "warning")]
            if preview and "png_base64" not in result:
                focus = next((f for f in page[first:] if "at" in f or "bend" in f), None)
                if focus:
                    from .flat_preview import render
                    result["png_base64"] = render(flat, focus)
                    result["preview_index"] = focus["index"]

        try:
            ws = Workspace()
            handle = ops.open_document(ws, job["source"])["doc"]
            entry = ws.get(handle)
            d = entry.document
            if d.last_report.errors or getattr(d.last_report, "missing", None):
                add("geometry", "error", message="Rebuild errors or missing components")
            body = ops.shape_of(entry)
            solids = kernel.solids(body) if body is not None else []
            row["solids"] = len(solids)
            if not solids or not all(kernel.is_valid(s) for s in solids):
                add("geometry", "error", message="Missing or invalid solids")
            if entry.doc_type != "part" or not d.sheet_metal:
                continue
            report = _sheet_report(ws, handle, limits, selected, violation, inspect_flat)
            gaps = report["clearances"]
            if gaps:
                totals["cutouts"] += gaps["cutouts"] * row["quantity"]
                row.update(cutouts=gaps["cutouts"], limits_mm=gaps["limits_mm"],
                           minima_mm={k: v["measured_mm"] for k, v in gaps["closest"].items()})
            for f in report["findings"]:
                if f["level"] == "note" or "measured_mm" in f or (
                        f["check"] == "clearance" and f["level"] == "warning"):
                    continue
                add("rule", f["level"], message=f["message"], check=f["check"])
            for finding in report["shop"]["findings"]:
                add("shop", finding["level"], message=finding["message"])
        except Exception as exc:
            add("geometry", "error", message=str(exc))
    match(token, fingerprint(source, paths, limits, selected))
    result.update(maxima=dimensions, totals=dict(totals),
                  counts=dict(counts), levels=dict(levels), matched=matched,
                  next_start=start + count if start + count < matched else None,
                  scope=model or "all", summary="%d models checked, %d findings, %d matching" %
                  (len(result["models"]), sum(counts.values()), matched))
    # Keep large assemblies bounded. Omitted rows can be queried by name
    # from drawing_package(dry_run=True) or the finding page.
    if len(result["models"]) > 25:
        visible = {f["model"] for f in result["findings"]}
        result["models"].sort(key=lambda m: (m["model"] not in visible, not m["findings"],
                                             "flat_mm" not in m))
        result["models_omitted"] = len(result["models"]) - 25
        result["models"] = result["models"][:25]
    if not model and not blocked:
        result["expected_review"] = token
    return result
