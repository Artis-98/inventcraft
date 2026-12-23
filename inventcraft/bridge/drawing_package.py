"""Plan and publish editable drawing sets without touching the user's tabs."""
from collections import Counter
import filecmp
import json
import os
import tempfile
from pathlib import Path

from ..core import drawing as dwg, fileformat, views
from ..core.assembly import AssemblyDocument
from . import ops, drawing_ops as dr
from .errors import BridgeError
from .workspace import Workspace


def plan(source, include_parts, roots=None, native=None):
    """Count repeated subtrees once per occurrence, with cycle detection."""
    cache = {}

    def walk(path, parents):
        if roots is not None and not any(path.is_relative_to(r) for r in roots):
            raise BridgeError("PATH_NOT_ALLOWED", "Model outside the allowed folders")
        if native is not None:
            native.add(path)
        if path in parents or len(parents) >= 64:
            raise BridgeError("BAD_REF", "Cyclic or too deep assembly: " + str(path))
        if path in cache:
            return cache[path]
        if path.suffix.lower() == ".icpart":
            return Counter({path: 1})
        if path.suffix.lower() != ".icasm":
            raise BridgeError("BAD_FORMAT", "Expected .icpart or .icasm")
        assembly = AssemblyDocument.load(str(path))
        counts = Counter()
        for occ in assembly.active():
            ref = assembly.component_path(occ)
            if not ref:
                raise BridgeError("BAD_REF", "Missing component: " + occ.ref.path)
            if native is not None:
                stored = Path(occ.ref.path)
                if stored.anchor or Path(os.path.abspath(path.parent / stored)) != Path(ref).resolve():
                    raise BridgeError("BAD_REF", "Save relative links before packaging: " + occ.ref.path)
            counts.update(walk(Path(ref).resolve(), parents + (path,)))
        cache[path] = counts
        return counts

    parts = walk(source, ())
    jobs = {source: 1}
    if include_parts:
        jobs.update(parts)
    return [{"source": str(p), "quantity": n, "status": "planned",
             "files": [], "findings": []} for p, n in jobs.items()]


def made_how(path):
    """How a part comes to be, which says what paper it needs: "sheet"
    (a flat pattern), "machined" (or printed: a dimensioned drawing),
    "frame" (the cut list has it), "standard" or "bought" (only listed)."""
    if not str(path).lower().endswith(".icpart"):
        return "assembly"
    geometry = fileformat.read(str(path)).geometry
    if geometry.get("standard_part"):
        return "standard"
    if geometry.get("sheet_metal"):
        return "sheet"
    types = [f.get("type") for f in geometry.get("features", [])
             if not f.get("suppressed")
             and f.get("type") not in ("sketch", "workplane", "workaxis",
                                       "workpoint", "ucs")]
    if any(t in ("frame_member", "frame_ends", "pipe_run") for t in types):
        return "frame"
    if types and all(t == "import" for t in types):
        return "bought"
    return "machined" if types else "empty"


def inspect_sheet(entry):
    """Checks in addition to the native sheet review, including related views."""
    findings = []
    dr.review(entry, findings, [])
    d = entry.document
    for sh in d.live_sheets():
        boxes = []
        block = dr.block_rect(d, sh)
        if block:
            boxes.append(("title block", block))
        for table in sh.parts_lists:
            boxes.append(("table #%s" % table.id, table.box()))
            if table.kind != "holes":
                balloons = {n for a in sh.annotations
                            if a.kind == dwg.BALLOON
                            for n in d.balloon_numbers(sh, a)}
                missing = [str(row.item) for row in table.rows if row.item not in balloons]
                if missing:
                    findings.append("%s: check BOM items without balloons: %s"
                                    % (sh.name, ", ".join(missing)))
        for v in sh.views:
            box = dr.view_box(sh, v)
            if box:
                boxes.append((v.name, box))
        for i, (name, box) in enumerate(boxes):
            for other, rect in boxes[:i]:
                if dr._meets(box, rect, gap=0):
                    findings.append("%s: %s overlaps %s" % (sh.name, name, other))
        if sh.views and not any(t.kind != "holes" for t in sh.parts_lists):
            base = sh.views[0]
            axes = {(a.view, a.axis) for a in sh.annotations if a.kind == dwg.LINEAR}
            for axis in ("x", "y"):
                if (base.id, axis) not in axes:
                    findings.append("%s: check base %s dimension" % (sh.name, axis))
            if not any(view != base.id for view, axis in axes):
                findings.append("%s: check depth dimension" % sh.name)
    return list(dict.fromkeys(findings))


def arrange(entry, base, side, below, iso, detail):
    """Reserve a right column for hole coordinates and the pictorial view."""
    d = entry.document
    sh = d.active()
    left, bottom, right, top = dr.frame_of(d, sh)
    block = dr.block_rect(d, sh)
    floor = (block[3] if block else bottom) + 10
    ceiling = top - 6
    for table in sh.parts_lists:
        table.corner = "top-right"
        table.x, table.y = right - 6, ceiling
        ceiling = table.box()[1] - 8
    if iso:
        width = right - (base.x + base.projection.box[2] + 36 +
                         side.projection.box[2] - side.projection.box[0]) - 30
        b = iso.projection.box
        current = d.view_scale(sh, iso)
        limit = min(width / max(b[2] - b[0], 1),
                    (ceiling - floor) / max(b[3] - b[1], 1), 1.0) * current
        iso.scale = next((s for s in dwg.SCALES if s <= limit), dwg.SCALES[-1])
        iso.scale_visible = iso.label_visible = iso.scale != current
        if iso.scale != current:
            iso.projection = None
            dr._rebuild(entry)
        box = dr.view_box(sh, iso)
        if box:
            iso.x += right - 10 - box[2]
            iso.y += (floor + ceiling - box[1] - box[3]) / 2
    if detail:
        box = dr.view_box(sh, detail)
        if box:
            detail.x += left + 10 - box[0]
            detail.y += bottom + 12 - box[1]
    # Give the depth dimension and the section label their own lanes.
    side.x = base.x + base.projection.box[2] + 36 - side.projection.box[0]
    below.y = base.y + base.projection.box[1] - 40 - below.projection.box[3]
    # Share spare width between the left margin, projection group and iso.
    # Moving only the iso horizontally preserves its projection quadrant.
    limit = min([t.box()[0] for t in sh.parts_lists] + [right])
    if iso and iso.projection:
        iso_left = dr.view_box(sh, iso)[0]
        spare = min(limit, iso_left) - dr.view_box(sh, side)[2] - 30
        shift = max(0, spare / 3)
        for v in (base, side, below):
            v.x += shift
        iso.x -= shift
    if detail is None:
        low = dr.view_box(sh, below)[1]
        reserve = floor if block and dr.view_box(sh, below)[2] >= block[0] else bottom
        delta = max(0, (low - reserve - 32) / 2)
        for v in (base, side, below):
            v.y -= delta
        if iso and iso.y >= base.y:
            iso.y = base.y - 1


def populate(ws, doc, assembly, section, detail, row):
    entry = ws.get(doc)
    d = entry.document
    sh = d.active()
    dr.drawing_base_view(ws, doc=doc, orientation="iso" if assembly else "auto",
                         layout="single" if assembly else "dimensioned",
                         display="visible" if assembly else "hidden")
    base = sh.views[0]
    name = base.name
    if assembly:
        dr.drawing_parts_list(ws, doc=doc, view=name)
        return
    holes = []
    views.hole_notes(*dr._snap_view(entry, sh, base), centres_out=holes)
    row["holes_on_base"] = len(holes)
    scale = d.view_scale(sh, base)
    blind = [xy for xy, label in holes if "THRU" not in label.upper()]
    focus = min(blind or [xy for xy, label in holes], key=lambda p: p[0]**2 + p[1]**2,
                default=(0, 0))
    if section == "always" or (section == "auto" and blind):
        dr.drawing_section_view(ws, doc=doc, parent=name,
                                cut={"direction": "vertical", "at": focus[0] / scale})
    else:
        dr.drawing_projected_view(ws, doc=doc, parent=name, place="right")
    side = sh.views[-1]
    dr.drawing_projected_view(ws, doc=doc, parent=name, place="below")
    below = sh.views[-1]
    dr.drawing_projected_view(ws, doc=doc, parent=name, place="iso", scale=scale)
    iso = sh.views[-1]
    enlarged = None
    if holes:
        dr.drawing_tool(ws, doc=doc, action="hole_table", view=name,
                        args={"infer_fasteners": False})
        dr.drawing_note(ws, doc=doc, view=name, kind="centre_marks")
        if detail:
            # a hole wider than the circle is taken at its edge: round its
            # middle there is nothing to see
            at = [x / scale for x in holes[0][0]]
            half = views.hole_size(holes[0][1]) / 2.0
            if half * scale > 15:
                at[0] += half
            try:
                dr.drawing_detail_view(ws, doc=doc, parent=name, centre=at,
                                       radius=21 / scale, scale=scale * 2)
                enlarged = sh.views[-1]
            except dr.BridgeError as exc:
                row["findings"].append("No detail view: %s" % exc)
    elif detail:
        row["findings"].append("No end-on hole for a detail view")
    arrange(entry, base, side, below, iso, enlarged)
    dr.drawing_dimension(ws, doc=doc, view=name, offset=[14, 22])
    dr.drawing_dimension(ws, doc=doc, view=below.name, axis="y")


def add_notes(entry, row, note):
    """Fit user instructions and measured bend data in unused paper space."""
    from ..core import manual

    d = entry.document
    sh = d.active()
    flat = row.get("flat_pattern")
    lines = str(note).splitlines()
    if flat:
        lines.append("SHEET   %g mm     K = %g" % (flat["thickness"], flat["k_factor"]))
        for bend in flat["bends"]:
            lines.append("B%d    %g°    R%g    %s    L%g" %
                         (bend["bend"], bend["angle"], bend["radius"],
                          bend["toward"], bend["length"]))
    if not lines:
        return
    width = max(map(len, lines)) * 2.2 + 8
    height = len(lines) * 5 + 6
    left, bottom, right, top = dr.frame_of(d, sh)
    boxes = [dr.block_rect(d, sh)] + [t.box() for t in sh.parts_lists]
    for v in sh.views:
        bounds = dr.view_box(sh, v)
        if bounds:
            x0, y0, x1, y1 = bounds
            # Reserve space on the dimensioned sides only.
            base = v is sh.views[0]
            boxes.append((x0, y0 - (23 if base else 0), x1 + 16, y1))
    for y in range(int(bottom + height + 6), int(top - 5), 5):
        for x in range(int(left + 6), int(right - width - 5), 5):
            box = (x, y - height, x + width, y)
            if all(not b or not dr._meets(box, b, gap=7) for b in boxes):
                manual._note(d, sh, sh.views[0], "\n".join(lines), x, y, 3)
                return
    row["findings"].append("No clear space for note: " + " / ".join(lines))


def publish(row, target, size, standard, template, props, section, detail, formats, flat):
    ws = Workspace()
    source = row["source"]
    assembly = Path(source).suffix.lower() == ".icasm"
    geometry = {} if assembly else fileformat.read(source).geometry
    features = [f for f in geometry.get("features", []) if not f.get("suppressed")]
    if features and all(f.get("type") == "sketch" for f in features):
        row["status"] = "skipped"
        row["findings"].append("Sketch-only reference, no solid to draw")
        return
    sheet_metal = geometry.get("sheet_metal")
    doc = dr.drawing_create(ws, source=source, path=str(target) + ".icdraw",
                            size=size, standard=standard, template=template, props=props)["doc"]
    populate(ws, doc, assembly, section, detail, row)
    entry = ws.get(doc)
    if sheet_metal and flat:
        part = ops.open_document(ws, source)["doc"]
        path = str(target) + "-flat.dxf"
        try:
            info = ops.call(ws, "flat_pattern", {"doc": part, "path": path})
            row["files"].append(Path(path).name)
            row["flat_pattern"] = {key: info[key] for key in
                                   ("thickness", "extent_xy", "k_factor", "bends")}
            row["findings"].extend(info.get("warnings", []))
        except Exception as exc:
            row["findings"].append("Check flat pattern: " + str(exc))
    if not assembly:
        add_notes(entry, row, (props or {}).get("ManufacturingNote", ""))
    row["findings"].extend(inspect_sheet(entry))
    row["views"] = [v.kind for v in entry.document.active().views]
    ops.save_document(ws, doc=doc)
    row["files"].append(target.name + ".icdraw")
    for fmt in formats:
        path = str(target) + "." + fmt
        dr.drawing_export(ws, doc=doc, path=path)
        row["files"].append(Path(path).name)
    row["status"] = "review" if row["findings"] else "generated"


def generate(source, folder="", include_parts=True, size="A3", standard="ISO",
             template="", props=None, section="auto", detail=False, formats=None,
             flat=True, dry_run=False, allowed_dirs=None, progress=None,
             manufacturing=False, limits=None, equipment=None, expected_review=None):
    source = Path(ops._absolute(source, "drawing_package")).resolve()
    formats = ["pdf", "dxf"] if formats is None else formats
    if not isinstance(formats, list) or any(
            x not in ("pdf", "dxf", "svg", "png") for x in formats):
        raise BridgeError("BAD_FORMAT", "Use a list of pdf, dxf, svg or png")
    if section not in ("auto", "always", "never"):
        raise BridgeError("BAD_VALUE", "section is auto, always or never")
    roots = None if allowed_dirs is None else [Path(p).resolve() for p in allowed_dirs]
    if roots is not None and not any(source.is_relative_to(r) for r in roots):
        raise BridgeError("PATH_NOT_ALLOWED", "Model outside the allowed folders")
    if not source.is_file():
        raise BridgeError("NOT_FOUND", str(source))
    if size not in dwg.SHEET_SIZES or standard not in dwg.STANDARDS:
        raise BridgeError("BAD_VALUE", "Use a supported sheet size and ISO or ANSI")
    from ..core import flat_clearance
    from . import preflight
    if not manufacturing and any(x is not None for x in (limits, equipment, expected_review)):
        raise BridgeError("BAD_VALUE", "Use manufacturing=true with preflight options")
    selected = preflight.machines(equipment)[1] if manufacturing else None
    try:
        flat_clearance.validate(limits)
    except ValueError as exc:
        raise BridgeError("BAD_VALUE", str(exc)) from exc
    native = set()
    rows = plan(source, include_parts or manufacturing, roots, native if manufacturing else None)
    if manufacturing:
        for i, row in enumerate(rows):
            row["made"] = made_how(row["source"])
            row["sheet_metal"] = row["made"] == "sheet"
            # what is made in the shop gets a drawing; what is bought, or
            # sawn to the cut list, is listed
            row["draw"] = i == 0 or row["made"] in ("sheet", "machined")
    result = {"dry_run": dry_run, "models": rows, "requires_review": True,
              "summary": "%d drawings planned. Verify dimensions, fits and notes." % len(rows)}
    if manufacturing:
        result["manufacturing"] = True
        result["summary"] = "%d models, %d drawings with STEP and review tables" % (
            len(rows), sum(row["draw"] for row in rows))
    if expected_review is not None:
        preflight.match(expected_review, preflight.fingerprint(source, native, limits, selected))
    if dry_run:
        return result
    out = Path(ops._absolute(folder, "drawing_package"))
    if roots is not None and not any(out.resolve().is_relative_to(r) for r in roots):
        raise BridgeError("PATH_NOT_ALLOWED", "Output outside the allowed folders")

    def publish_to(directory):
        return _publish_set(directory, result, rows, native, size, standard, template, props,
                            section, detail, formats, flat, progress, manufacturing, limits, selected)

    if expected_review is None:
        return publish_to(out)
    if out.exists() or out.is_symlink():
        raise BridgeError("WOULD_OVERWRITE", "Choose a new folder")
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".ic-review-") as tmp:
        stage = Path(tmp) / "package"
        publish_to(stage)
        if result.get("cancelled"):
            raise BridgeError("CANCELLED", "Staged package discarded")
        for row in rows:
            if row["draw"] and (row["status"] not in ("generated", "review")
                                or not row.get("step_valid")
                                or (row["sheet_metal"] and not row.get("flat_pattern"))):
                reason = " / ".join(row["findings"]) or "Incomplete output"
                raise BridgeError("BUILD_FAILED", row["source"] + ": " + reason)
        # Recheck the bytes actually packaged as well as the live inputs.
        # A source may have been saved and reverted mid-copy.
        root = Path(os.path.commonpath([str(p.parent) for p in native]))
        for path in native:
            if not filecmp.cmp(path, stage / "Models" / path.relative_to(root), shallow=False):
                raise BridgeError("STALE_REVISION", "Packaged model changed: " + path.name)
        current = preflight.machines(equipment)[1]
        preflight.match(expected_review, preflight.fingerprint(source, native, limits, current))
        result.update(folder=str(out), review_id=expected_review)
        (stage / "manifest.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        if out.exists() or out.is_symlink():
            raise BridgeError("WOULD_OVERWRITE", "Choose a new folder")
        stage.rename(out)
    return result


def _publish_set(out, result, rows, native, size, standard, template, props, section, detail,
                 formats, flat, progress, manufacturing, limits, selected):
    from . import manufacturing as shop
    try:
        out.mkdir(exist_ok=False)
    except FileExistsError:
        raise BridgeError("WOULD_OVERWRITE", "Choose a new folder")
    result["folder"] = str(out)
    if manufacturing:
        copies = shop.copy_models(native, out)
        for row in rows:
            row["native"] = copies[row["source"]].relative_to(out).as_posix()
    for i, row in enumerate(rows, 1):
        if progress and not progress(i, len(rows), row["source"]):
            result["cancelled"] = True
            break
        target = out / ("%03d-%s" % (i, Path(row["source"]).stem))
        try:
            if manufacturing:
                if not row["draw"]:
                    row["status"] = "listed"
                    continue
                row["source"] = str(out / row["native"])
                shop.prepare(row, target, limits, selected)
            publish(row, target, size, standard, template, props, section,
                    detail, list(dict.fromkeys(formats)), flat and not manufacturing)
        except Exception as exc:
            row["status"] = "failed"
            row["findings"].append(str(exc))
    result["counts"] = dict(Counter(r["status"] for r in rows))
    result["summary"] = "Drawing package %s. Verify dimensions, fits and notes." % result["counts"]
    if manufacturing:
        for row in rows:
            row["source"] = row["native"]
            if row["status"] == "planned":
                row["status"] = "cancelled"
                row["findings"].append("Cancelled before review")
        result["counts"] = dict(Counter(r["status"] for r in rows))
        result["summary"] = "Manufacturing review %s." % result["counts"]
        shop.tables(out, result)
    (out / "manifest.json").write_text(json.dumps(result, indent=2), encoding="utf8")
    return result
