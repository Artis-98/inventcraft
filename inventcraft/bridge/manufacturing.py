"""Manufacturing review files for a saved drawing package."""
import csv
import os
from pathlib import Path
import shutil

from ..core import fileio, kernel
from . import ops
from .workspace import Workspace


def copy_models(paths, out):
    """Preserve relative assembly links and check that they resolve inside the copy."""
    from ..core.assembly import AssemblyDocument

    root = Path(os.path.commonpath([str(p.parent) for p in paths]))
    copies = {}
    for path in sorted(paths):
        dest = out / "Models" / path.relative_to(root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, dest)
        copies[str(path)] = dest
    allowed = {p.resolve() for p in copies.values()}
    for path in copies.values():
        if path.suffix.lower() == ".icasm":
            assembly = AssemblyDocument.load(str(path))
            for occ in assembly.active():
                link = assembly.component_path(occ)
                if not link or Path(link).resolve() not in allowed:
                    raise ValueError("Non-portable assembly link: " + occ.ref.path)
    return copies


def prepare(row, target, limits, equipment=None):
    """Keep cut data independent of whether the drawing renderer succeeds."""
    source = row["source"]
    ws = Workspace()
    handle = ops.open_document(ws, source)["doc"]
    entry = ws.get(handle)
    d = entry.document
    body = ops.shape_of(entry)
    solids = kernel.solids(body) if body is not None else []
    row["solids"] = len(solids)
    if not solids or not all(kernel.is_valid(s) for s in solids):
        row["findings"].append("Missing or invalid solids")
        return
    if d.last_report.errors or getattr(d.last_report, "missing", None):
        row["findings"].append("Rebuild problems. Check the saved model.")
        return
    step = str(target) + ".step"
    ops.export(ws, doc=handle, path=step)
    row["files"].append(Path(step).name)
    check = kernel.solids(fileio.read_step(step))
    row["step_solids"] = len(check)
    row["step_valid"] = len(check) == len(solids) and all(kernel.is_valid(s) for s in check)
    if not row["step_valid"]:
        row["findings"].append("STEP reimport has missing or invalid solids")
    if entry.doc_type != "part" or not d.sheet_metal:
        return
    from .design_ops import _sheet_report
    report = _sheet_report(ws, handle, limits, shop=equipment)
    row["clearances"] = report["clearances"]
    row["findings"].extend(f["message"] for f in report["findings"] if f["level"] != "note")
    if not report["relief"]["unfolds"]:
        return
    row["shop"] = report["shop"]
    row["findings"].extend(f["message"] for f in report["shop"]["findings"])
    path = str(target) + "-flat.dxf"
    info = ops.call(ws, "flat_pattern", {"doc": handle, "path": path})
    row["files"].append(Path(path).name)
    row["flat_pattern"] = {key: info[key] for key in (
        "thickness", "extent_xy", "k_factor", "bends", "holes", "mass_g", "material", "layers")}
    row["findings"].extend(info.get("warnings", []))
    if report["clearances"] and report["clearances"]["cutouts"] != info["holes"]:
        row["findings"].append("Flat contour count changed between check and export")


def _csv(path, headers, rows):
    def safe(value):
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        for row in rows:
            writer.writerow([safe(v) for v in row])


def tables(out, result):
    parts, bends, gaps, issues = [], [], [], []
    totals = dict.fromkeys(('web', 'edge', 'bend', 'radius'), 0)
    for row in result["models"]:
        name = row["native"]
        qty = row["quantity"]
        flat = row.get("flat_pattern", {})
        parts.append([name, qty, row["status"], flat.get("material"), flat.get("thickness"),
                      *flat.get("extent_xy", [None, None]), flat.get("mass_g"), flat.get("holes"),
                      len(flat["bends"]) if flat else None, row.get("solids"), row.get("step_solids")])
        for bend in flat.get("bends", []):
            bends.append([name, qty, bend["bend"], bend["toward"], bend["angle"], bend["radius"],
                          bend["length"], bend["allowance"], flat["k_factor"], *bend["line"][0],
                          *bend["line"][1]])
        for key, v in (row.get("clearances") or {}).get("closest", {}).items():
            gaps.append([name, key, v["measured_mm"], v["minimum_mm"], v.get("cut"),
                         v.get("other_cut"), v.get("bend"), *v.get("at", [None, None]),
                         *v.get("nearest", [None, None])])
        checks = row.get("clearances") or {}
        for key, count in checks.get("violation_counts", {}).items():
            totals[key] += count
        issues.extend([name, f] for f in dict.fromkeys(row["findings"]))
    _csv(out / "Parts.csv", ["Model", "Qty", "Status", "Sheet material", "Thickness mm",
         "Flat X mm", "Flat Y mm", "Mass each g", "Inner contours", "Bends", "Solids",
         "STEP solids"], parts)
    _csv(out / "Bends.csv", ["Model", "Qty", "Bend ID", "Toward", "Angle deg", "Inside R mm",
         "Length mm", "Allowance mm", "K", "X1 mm", "Y1 mm", "X2 mm", "Y2 mm"], bends)
    _csv(out / "Clearances.csv", ["Model", "Check", "Smallest mm", "Limit mm", "Cut", "Other cut",
         "Bend", "X1 mm", "Y1 mm", "X2 mm", "Y2 mm"], gaps)
    _csv(out / "Review.csv", ["Model", "Finding"], issues)
    result["clearance_violations"] = totals
    result["review_items"] = len(issues)
    result["tables"] = ["Parts.csv", "Bends.csv", "Clearances.csv", "Review.csv"]
    result["summary"] += " %d distinct findings. See Review.csv." % len(issues)
