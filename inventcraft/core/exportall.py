"""Everything a part or an assembly goes out as, in one action: STEP with
colours, STL, 3MF with colours, a DXF of a flat plate's profile, and the
parts list as CSV, all into one folder named after the document.

A format that does not apply is skipped with a reason rather than an
error: an assembly has no single profile to cut, a bent bracket is not a
plate.  :func:`export_all` returns what it wrote and what it skipped.
"""

from __future__ import annotations

import csv
import os
from typing import Dict, List, Sequence, Tuple

from . import kernel

KINDS = ("step", "stl", "3mf", "dxf", "bom")
LABELS = {"step": "STEP with colours", "stl": "STL",
          "3mf": "3MF with colours", "dxf": "DXF of a plate's profile",
          "bom": "Parts list (CSV)"}


def _parts(document) -> List[Tuple[str, object, str]]:
    coloured = getattr(document, "coloured_bodies", None)
    if coloured is not None:
        parts = [p for p in coloured() if p[1] is not None]
        if parts:
            return parts
    shape = getattr(document, "shape", None)
    if shape is None:
        return []
    look = getattr(document, "material_appearance", None)
    return [(getattr(document, "title", "Part") or "Part", shape,
             getattr(look, "colour", "") if look is not None else "")]


def _largest_flat_face(shape):
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    best, area = None, 0.0
    for f in kernel.faces(shape):
        if BRepAdaptor_Surface(f).GetType() != GeomAbs_Plane:
            continue
        a = kernel.surface_area(f)
        if a > area:
            best, area = f, a
    return best


def export_all(document, folder: str, kinds: Sequence[str] = KINDS,
               name: str = "", stl_deflection: float = 0.05,
               keep: bool = False) -> Dict[str, List]:
    """Write each of ``kinds`` into ``folder``; {"written": [paths],
    "skipped": [(kind, why)]}.  ``keep`` leaves the 3MF where the model
    is, not moved to the corner of a plate."""
    from . import fileio, process, threemf
    os.makedirs(folder, exist_ok=True)
    name = name or getattr(document, "title", "") or "Part"
    base = os.path.join(folder, name)
    written: List[str] = []
    skipped: List[Tuple[str, str]] = []
    parts = _parts(document)
    shape = getattr(document, "shape", None)
    is_assembly = hasattr(document, "occurrences")
    for kind in kinds:
        if kind != "bom" and shape is None:
            skipped.append((kind, "there is no body"))
            continue
        if kind == "step":
            path = base + ".step"
            if is_assembly:
                fileio.write_step_document(document, path)
            else:
                fileio.write_step_parts(parts, path)
            written.append(path)
        elif kind == "stl":
            path = base + ".stl"
            fileio.write_stl(shape, path, deflection=stl_deflection)
            written.append(path)
        elif kind == "3mf":
            path = base + ".3mf"
            if is_assembly:
                threemf.write_assembly(path, document, stl_deflection, keep)
            else:
                threemf.write(path, threemf.at_origin(
                    threemf.pieces_of(document), keep), stl_deflection)
            written.append(path)
        elif kind == "dxf":
            if is_assembly:
                skipped.append((kind, "an assembly has no single profile; "
                                "export its plates from their parts"))
                continue
            plates = [(n, s) for n, s, _c in parts if process.is_plate(s)]
            if not plates:
                skipped.append((kind, "not a flat plate"))
                continue
            from . import dxf
            for i, (n, s) in enumerate(plates):
                path = base + (".dxf" if len(plates) == 1
                               else " %s.dxf" % n)
                face = _largest_flat_face(s)
                if face is None:
                    continue
                written.append(dxf.face_to_dxf(face, path))
        elif kind == "bom":
            from . import bom
            path = base + " BOM.csv"
            library = getattr(document, "library", None)
            if library is None:
                from .parts import PartLibrary
                library = PartLibrary()
            rows = bom.rows_for(document, os.path.dirname(
                getattr(document, "path", "") or ""), library, mass=True)
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                w = csv.writer(f)
                w.writerow(["Item", "Qty", "Part Number", "Description",
                            "Material", "Mass"])
                for r in rows:
                    w.writerow([r.item, r.quantity, r.part_number,
                                r.description, r.material, r.mass])
            written.append(path)
        else:
            skipped.append((kind, "not a format this exports"))
    return {"written": written, "skipped": skipped}
