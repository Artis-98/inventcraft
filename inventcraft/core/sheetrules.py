"""Sheet metal made here: the rules each material bends to, what the
workshop's machines can take, and the bend table a press brake works
from.

* ``rules_for(material)``: the least inside bend radius (a share of the
  thickness), the K-factor and the hole-to-edge and hole-to-bend
  distances a sheet of that material wants.  Rules of thumb from common
  shop practice; a test bend on your own tooling beats them.
* ``Shop``: the machines, kept in the settings folder: the plasma
  table's bed and the thickest plate it cuts, and the press brake (none,
  in this workshop, until one is bought: a part with bends then says it
  needs bending elsewhere).
* ``check(doc)``: the rules and the machines against a part: its bend
  radii, its flat against the bed, its thickness against the torch, its
  bends against the brake.
* ``bend_table(flat)``: every bend numbered, which way it goes, its
  angle and radius, in an order a brake can do them: the outermost first,
  so a finished flange never has to go back under the punch.
"""
from __future__ import annotations

import json
import math
import os
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Tuple

# material name (as the material library has it, or part of it) ->
# (least inside radius in thicknesses, K-factor)
MATERIAL_RULES: List[Tuple[str, float, float]] = [
    ("Stainless", 1.5, 0.45),
    ("Aluminium 5754", 1.0, 0.42),
    ("Aluminium 6061", 2.5, 0.42),      # T6 cracks on a tight bend
    ("Aluminium", 1.0, 0.43),           # 5052 and the soft grades
    ("Brass", 0.5, 0.45),
    ("Copper", 0.5, 0.45),
    ("Galvanised", 1.0, 0.44),
    ("Steel", 1.0, 0.44),               # mild steel, the default
]


@dataclass
class SheetRules:
    material: str
    min_radius: float          # in thicknesses
    k_factor: float
    hole_to_edge: float = 1.5  # thicknesses, hole edge to sheet edge
    hole_to_bend: float = 2.0  # thicknesses, hole edge to bend tangent
    min_hole: float = 1.0      # thicknesses: a punched hole's least width

    def lines(self) -> List[str]:
        return ["%s: bend radius at least %g t, K-factor %g" % (
            self.material or "Steel", self.min_radius, self.k_factor),
            "Holes %g t from an edge and %g t from a bend, at least %g t "
            "across" % (self.hole_to_edge, self.hole_to_bend,
                        self.min_hole)]


def rules_for(material: str) -> SheetRules:
    m = (material or "").lower()
    for key, r, k in MATERIAL_RULES:
        if key.lower() in m:
            return SheetRules(material or key, r, k)
    return SheetRules(material or "Steel", 1.0, 0.44)


# ------------------------------------------------------------ the machines

@dataclass
class Shop:
    """What the workshop's machines take."""
    table_x: float = 3000.0        # plasma bed, mm
    table_y: float = 1500.0
    max_cut: float = 12.0          # the thickest steel the torch cuts, mm
    kerf: float = 1.5              # the torch's cut width, mm
    brake_length: float = 0.0      # the press brake's bed; 0: none
    brake_max_thickness: float = 0.0
    notes: str = ("Plasma table 1.5 x 3 m; no press brake yet: bent "
                  "parts go out for bending")

    def lines(self) -> List[str]:
        out = ["Plasma table %g x %g mm, cuts up to %g mm, kerf %g mm" % (
            self.table_x, self.table_y, self.max_cut, self.kerf)]
        out.append("Press brake %g mm, up to %g mm" % (
            self.brake_length, self.brake_max_thickness)
            if self.brake_length > 0 else "No press brake")
        return out


def _shop_path() -> str:
    from .prefs import config_dir
    return os.path.join(config_dir(), "shop.json")


def load_shop() -> Shop:
    try:
        with open(_shop_path(), encoding="utf-8") as fp:
            data = json.load(fp)
        base = asdict(Shop())
        base.update({k: v for k, v in data.items() if k in base})
        return Shop(**base)
    except (OSError, ValueError, TypeError):
        return Shop()


def save_shop(shop: Shop) -> str:
    path = _shop_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fp:
        json.dump(asdict(shop), fp, indent=1)
    return path


# -------------------------------------------------------- the bend table

@dataclass
class BendRow:
    number: int            # in bending order
    flat_index: int        # its place in the flat pattern
    direction: str         # "up" or "down"
    angle: float
    radius: float
    length: float          # along the bend line
    k_factor: float
    allowance: float


def bend_table(flat, k_factor: float = 0.44) -> List[BendRow]:
    """The bends of a flat pattern in the order a brake does them: the one
    furthest from the middle of the flat first, working inwards, so no
    bend ever has a finished flange to clear that is not already up."""
    if flat is None or not flat.bends:
        return []
    x0, y0, x1, y1 = flat.box()
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    rows = []
    for i, (a, b, angle) in enumerate(flat.bends):
        info = flat.bend_info[i] if i < len(flat.bend_info) else {}
        mid = ((a[0] + b[0]) / 2.0, (a[1] + b[1]) / 2.0)
        rows.append((math.dist(mid, (cx, cy)), i, BendRow(
            0, i, "up" if info.get("toward", "front") == "front"
            else "down", float(info.get("angle", angle)),
            float(info.get("radius", 0.0)), math.dist(a, b), k_factor,
            float(info.get("allowance", 0.0)))))
    rows.sort(key=lambda r: (-r[0], r[1]))
    out = []
    for n, (_d, _i, row) in enumerate(rows, 1):
        row.number = n
        out.append(row)
    return out


def bend_table_text(rows: List[BendRow]) -> str:
    """The table as a drawing note: monospaced columns."""
    lines = ["BEND  DIR   ANGLE   RADIUS  LENGTH"]
    for r in rows:
        lines.append("%-4d  %-4s  %5.1f°  %6.2f  %6.1f" % (
            r.number, r.direction.upper(), r.angle, r.radius, r.length))
    return "\n".join(lines)


# ------------------------------------------------------------ the check

@dataclass
class Finding:
    level: str
    text: str


def check(doc, shop: Optional[Shop] = None, flat=None) -> List[Finding]:
    """The material's rules and the machines against a sheet metal part.
    ``flat`` the part's flat pattern when it is at hand."""
    from . import sheetmetal
    shop = shop or load_shop()
    out: List[Finding] = []
    rules = rules_for(getattr(doc, "material", ""))
    sm = getattr(doc, "sheet_metal", None)
    if sm is None:
        return [Finding("note", "Not a sheet metal part.")]
    scope = doc.parameter_scope()
    from .params import evaluate
    try:
        t = float(evaluate(sm.thickness, scope))
        r = float(evaluate(sm.bend_radius, scope))
        k = float(evaluate(sm.k_factor, scope))
    except Exception as exc:                            # noqa: BLE001
        return [Finding("fault", "Its sheet rules do not work out: %s"
                        % exc)]
    out.append(Finding("note", rules.lines()[0]))
    if r < rules.min_radius * t - 1e-9:
        out.append(Finding("fault" if r < 0.5 * rules.min_radius * t
                           else "warning",
                           "Bend radius %.2f mm is under %g t = %.2f mm for "
                           "%s: it may crack on the outside of the bend"
                           % (r, rules.min_radius, rules.min_radius * t,
                              rules.material)))
    if abs(k - rules.k_factor) > 0.06:
        out.append(Finding("note", "K-factor %.2f; %s usually bends at "
                           "about %.2f" % (k, rules.material,
                                           rules.k_factor)))
    if t > shop.max_cut + 1e-9:
        out.append(Finding("fault", "%.1f mm is thicker than the plasma "
                           "cuts (%g mm)" % (t, shop.max_cut)))
    if flat is None:
        try:
            flat = sheetmetal.flat_pattern(doc)
        except Exception as exc:                        # noqa: BLE001
            out.append(Finding("fault", "It does not unfold: %s" % exc))
            flat = None
    if flat is not None:
        w, h = flat.extents()
        big, small = max(w, h), min(w, h)
        if big > max(shop.table_x, shop.table_y) + 1e-6 \
                or small > min(shop.table_x, shop.table_y) + 1e-6:
            out.append(Finding("fault", "The flat, %.0f x %.0f mm, is "
                               "bigger than the plasma table (%g x %g)"
                               % (w, h, shop.table_x, shop.table_y)))
        else:
            out.append(Finding("ok", "The flat, %.0f x %.0f mm, fits the "
                               "table" % (w, h)))
        if flat.bends:
            longest = max(math.dist(a, b) for a, b, _ang in flat.bends)
            if shop.brake_length <= 0:
                out.append(Finding("warning", "%d bend(s), and no press "
                                   "brake here: they go out for bending"
                                   % len(flat.bends)))
            else:
                if longest > shop.brake_length + 1e-6:
                    out.append(Finding("fault", "A bend %.0f mm long is "
                                       "longer than the brake (%g mm)"
                                       % (longest, shop.brake_length)))
                if shop.brake_max_thickness and \
                        t > shop.brake_max_thickness + 1e-9:
                    out.append(Finding("fault", "%.1f mm is thicker than "
                                       "the brake bends (%g mm)" % (
                                           t, shop.brake_max_thickness)))
    return out
