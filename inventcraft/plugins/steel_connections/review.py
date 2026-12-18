"""Read-only, bounded checks on saved assemblies and native frames."""
import json
from time import monotonic

from inventcraft.core import frames, framework, kernel
from inventcraft.core.assembly import AssemblyDocument
from . import require


def inspect(doc):
    from inventcraft.bridge import ops, assembly_ops
    rebuilt = doc.rebuild()
    result = dict(rebuilt=rebuilt.ok, errors=list(rebuilt.errors), missing=list(rebuilt.missing))
    if not rebuilt.ok:
        return result
    clashes = assembly_ops.find_interference(doc, budget=4)
    result["interference"] = clashes
    shapes = {o.name: o.placed() for o in doc.active() if o.shape is not None and o.visible}
    boxes = {k: kernel.bounding_box(v) for k, v in shapes.items()}
    isolated = []
    until = monotonic()+4
    for name, a in boxes.items():
        for other, b in boxes.items():
            if monotonic() > until:
                result["contact_scan"] = "incomplete"
                break
            if name == other or any(a[i+3]+.01 < b[i] or b[i+3]+.01 < a[i] for i in range(3)):
                continue
            if kernel.distance_between(shapes[name], shapes[other]) <= .01:
                break
        else:
            isolated.append(name)
        if "contact_scan" in result:
            break
    result.setdefault("contact_scan", "complete")
    result["isolated"] = isolated
    if doc.frame is not None:
        ids = [m.id for m in doc.frame.members]
        if len(ids) <= 150:
            result["suggestions"] = [dict(kind=j.kind, members=j.members, others=j.others,
                                          reason=j.why) for j in framework.corners_by_intent(doc, ids)]
        else:
            result["suggestions_skipped"] = "More than 150 members"
    return result


def review(ctx):
    require(ctx.kind == "assembly" and ctx.path, "Save and open the intended assembly first.")
    doc = AssemblyDocument.load(ctx.path)
    reports = {"assembly": inspect(doc)}
    if not doc.frame:
        for occ in doc.active():
            path = doc.component_path(occ)
            if path and path.lower().endswith(".icasm") and frames.is_frame(path):
                reports[occ.name] = inspect(AssemblyDocument.load(path))
    note = ("Saved geometry only. Isolation checks visible components within 0.01 mm. "
            "Suggestions describe member ends. Check load paths, welds and fasteners separately.")
    if not ctx.interactive:
        ctx.say(json.dumps(dict(note=note, reports=reports)))
        return
    from PySide6 import QtWidgets as W
    lines = [note]
    for name, report in reports.items():
        lines.append("\n"+name)
        if not report["rebuilt"]:
            lines.append(str(report["errors"]+report["missing"]))
            continue
        hits = report["interference"]
        lines.append("%d overlaps%s" % (hits["count"], "" if hits["complete"] else " (partial)"))
        lines.extend("%s / %s" % (p["a"], p["b"]) for p in hits["pairs"])
        lines.append("No contact (%s): %s" % (report["contact_scan"],
                                              ", ".join(report["isolated"]) or "none found"))
        lines.extend("%s %s — %s" % (j["kind"], j["members"]+j["others"], j["reason"])
                     for j in report.get("suggestions", []))
        if "suggestions_skipped" in report:
            lines.append(report["suggestions_skipped"])
    dlg = W.QDialog(ctx.window)
    dlg.setWindowTitle("Review saved steel layout")
    layout = W.QVBoxLayout(dlg)
    text = W.QPlainTextEdit("\n".join(lines))
    text.setReadOnly(True)
    layout.addWidget(text)
    dlg.resize(620, 420)
    dlg.exec()
