"""Materials and appearances, kept apart on purpose.

A material is what a part *is*: its density, and what it would do under
load. An appearance is what it *looks like*. Keeping them separate is the
whole point, because the two do not line up one to one. ABS is one
material and comes in white, black and natural; a single "Plastic, White"
appearance sits just as well on ABS, on PLA and on nylon. Tying colour to
material would mean a new material every time somebody wanted a different
shade, and a part's mass would start depending on what colour it was
painted.

So a material *names* a default appearance and nothing more. A part can
take that default or override it, and overriding it changes not one gram.

Both live in a library. The one that ships is read-only as far as the
application is concerned, and anything the user makes or edits is written
to their own file beside it, so an update never overwrites their work.
"""

from __future__ import annotations

import copy
import json
import os

from . import prefs
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# Where a user's own materials go.  Beside the settings rather than in the
# installation, which an update replaces wholesale.
USER_FILE = "materials.json"

# g/cm3 is what a workshop actually quotes, and what every density table
# is written in, so that is what is stored and shown.  Mass in grams is
# then volume in cm3 times this, with nothing to remember.
DEFAULT_DENSITY = 1.0


def plain_colour(name: str) -> str:
    """"#rrggbb" when a name is a colour and nothing else, "" otherwise;
    "#rrggbbaa" too, a colour that is partly see-through (aa its
    opacity, ff solid), as another system's clear plastic arrives."""
    text = (name or "").strip()
    if len(text) in (7, 9) and text.startswith("#") and all(
            c in "0123456789abcdefABCDEF" for c in text[1:]):
        return text.lower()
    return ""


@dataclass
class Appearance:
    """How something looks.  Nothing here affects mass or strength."""

    name: str = "Default"
    category: str = "Misc"
    colour: str = "#d5d6d7"
    # 0 is a dead matte surface, 1 a mirror; metals want a low roughness
    # and metallic on, everything else wants metallic off
    roughness: float = 0.45
    metallic: bool = False
    opacity: float = 1.0
    # a tiling image laid over the colour, by absolute path or by a path
    # relative to the document
    texture: str = ""
    texture_scale: float = 50.0     # millimetres across one tile
    texture_rotation: float = 0.0   # degrees, anticlockwise
    texture_x: float = 0.0          # millimetres it is moved along the face
    texture_y: float = 0.0
    # relief: how deep the light and dark of a picture look, 0 for flat and
    # below 0 for dark standing proud.  The picture is the texture itself,
    # or one of its own with a size and an angle of its own
    bump: float = 0.0
    bump_map: str = ""
    bump_scale: float = 0.0         # millimetres; 0 the texture's
    bump_rotation: float = 0.0      # degrees, against the texture

    @property
    def pictured(self) -> bool:
        """Whether there is anything to lay over the faces."""
        return bool(self.texture or self.bump_map and self.bump)

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "category": self.category,
                "colour": self.colour, "roughness": self.roughness,
                "metallic": self.metallic, "opacity": self.opacity,
                "texture": self.texture,
                "texture_scale": self.texture_scale,
                **{k: getattr(self, k) for k, plain in _RELIEF.items()
                   if getattr(self, k) != plain}}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Appearance":
        base = cls()
        return cls(
            name=str(d.get("name", base.name)),
            category=str(d.get("category", base.category)),
            colour=str(d.get("colour", base.colour)),
            roughness=_clamp(d.get("roughness", base.roughness), 0.0, 1.0),
            metallic=bool(d.get("metallic", base.metallic)),
            opacity=_clamp(d.get("opacity", base.opacity), 0.0, 1.0),
            texture=str(d.get("texture", "")),
            texture_scale=max(0.1, float(d.get("texture_scale",
                                               base.texture_scale))),
            **{k: str(d.get(k, plain) or "") if isinstance(plain, str)
               else _clamp(d.get(k, plain), -1e6, 1e6)
               for k, plain in _RELIEF.items()})


# what an appearance is written with only when it has it
_RELIEF: Dict[str, Any] = {
    "texture_rotation": 0.0, "texture_x": 0.0, "texture_y": 0.0,
    "bump": 0.0, "bump_map": "", "bump_scale": 0.0, "bump_rotation": 0.0}

# how much relief a picture that ships has, by what it is of
_DEPTH = {"Brick": 0.6, "Stone": 0.5, "Rock": 0.7, "Ground": 0.6,
          "Roofing": 0.6, "Tiles": 0.4, "Wood": 0.25, "Fabric": 0.5, "Leather": 0.5,
          "Plaster": 0.4, "Concrete": 0.4, "Metal": 0.25, "Paint": 0.2}
_FLAT = ("marble", "granite")
# and what is folded or stamped is deep whatever it is of
_DEEP = ("corrugated", "shutter", "profile", "checker", "container")

# the relief of the plain finishes: what they are called or, failing that,
# the category they are in, with the bump map that is drawn for it
# (tools/make_bumps.py), millimetres across its tile, and how deep
_FINISH = (
    ("print-layers", 6.4, 0.35, ("pla,", "petg,", "filament")),
    ("orange-peel", 24.0, 0.14, ("paint, gloss", "paint, machine")),
    ("paint-matte", 14.0, 0.14, ("paint, matte",)),
    ("powder-coat", 14.0, 0.24, ("powder coat",)),
    ("cast", 24.0, 0.28, (", cast",)),
    ("bead-blast", 12.0, 0.18, ("anodised", "titanium")),
    ("brushed", 30.0, 0.10, ("brass", "copper")),
    ("polished", 40.0, 0.03, ("steel, polished", "gold")),
    ("sanded", 30.0, 0.10, ("sanded",)),
    ("fibreboard", 20.0, 0.08, ("mdf",)),
    ("moulded", 10.0, 0.15, ("plastic",)),
    ("rubber", 14.0, 0.24, ("rubber",)),
    ("frosted", 8.0, 0.05, ("frosted",)),
)


def finish_of(bump: str):
    """(millimetres across, depth) a finish's bump map is laid at."""
    return next(((across, deep) for name, across, deep, _n in _FINISH
                 if name == bump), (16.0, 0.3))


def _finish(look: "Appearance") -> None:
    """A plain finish given the relief it has in the hand.  A mirror
    (chrome, clear glass) has none."""
    name = look.name.lower()
    for bump, across, deep, names in _FINISH:
        if any(n in name for n in names):
            look.bump_map = "bumps/%s.png" % bump
            look.bump_scale, look.bump = across, deep
            return


@dataclass
class Material:
    """What a part is made of.

    ``density`` is the only field the rest of the application insists on,
    because it is the one that turns a volume into a mass.  The mechanical
    numbers are carried so a part can say what it is made of properly, and
    so there is somewhere for an FEA module to read them from later.
    """

    name: str = "Generic"
    category: str = "Misc"
    density: float = DEFAULT_DENSITY        # g/cm3
    appearance: str = "Default"             # the appearance it comes in
    # mechanical, all optional and all in the units an engineer quotes
    youngs_modulus: float = 0.0             # GPa
    poisson_ratio: float = 0.0
    yield_strength: float = 0.0             # MPa
    tensile_strength: float = 0.0           # MPa
    thermal_expansion: float = 0.0          # 1e-6 / K
    conductivity: float = 0.0               # W / m K
    notes: str = ""
    # printing: how much a printed hole is opened up by to come out at
    # size (mm, 0 for the default), how much the part shrinks (percent),
    # and where it softens (deg C, the heat it stands; 0 not known)
    hole_offset: float = 0.0
    shrink: float = 0.0
    softens: float = 0.0
    printed: bool = False

    def mass_of(self, volume_mm3: float) -> float:
        """Grams, from a volume in cubic millimetres."""
        return volume_mm3 / 1000.0 * self.density

    def to_dict(self) -> Dict[str, Any]:
        return {"name": self.name, "category": self.category,
                "density": self.density, "appearance": self.appearance,
                "youngs_modulus": self.youngs_modulus,
                "poisson_ratio": self.poisson_ratio,
                "yield_strength": self.yield_strength,
                "tensile_strength": self.tensile_strength,
                "thermal_expansion": self.thermal_expansion,
                "conductivity": self.conductivity,
                "notes": self.notes, "hole_offset": self.hole_offset,
                "shrink": self.shrink, "softens": self.softens,
                "printed": self.printed}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Material":
        base = cls()
        return cls(
            name=str(d.get("name", base.name)),
            category=str(d.get("category", base.category)),
            density=max(0.0, float(d.get("density", base.density))),
            appearance=str(d.get("appearance", base.appearance)),
            youngs_modulus=float(d.get("youngs_modulus", 0.0)),
            poisson_ratio=float(d.get("poisson_ratio", 0.0)),
            yield_strength=float(d.get("yield_strength", 0.0)),
            tensile_strength=float(d.get("tensile_strength", 0.0)),
            thermal_expansion=float(d.get("thermal_expansion", 0.0)),
            conductivity=float(d.get("conductivity", 0.0)),
            notes=str(d.get("notes", "")),
            hole_offset=float(d.get("hole_offset", 0.0)),
            shrink=float(d.get("shrink", 0.0)),
            softens=float(d.get("softens", 0.0)),
            printed=bool(d.get("printed", False)))


TEXTURES = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "ui", "assets", "textures")


def texture_file(appearance, base_dir: str = "") -> str:
    """The picture an appearance lays over its faces, or "" when it has
    none or the file is not there: a whole path as given, else beside the
    document, else one of the textures that ship."""
    name = str(getattr(appearance, "texture", "") or "")
    if not name:
        return ""
    if os.path.isabs(name):
        return name if os.path.isfile(name) else ""
    for root in (base_dir, TEXTURES):
        if root:
            path = os.path.normpath(os.path.join(root, name))
            if os.path.isfile(path):
                return path
    return ""


def bump_file(appearance, base_dir: str = "") -> str:
    """The file an appearance's relief is read from: the picture of its
    own, else the heights measured with a texture that ships, else the
    texture's own light and dark."""
    own = str(getattr(appearance, "bump_map", "") or "")
    if not own:
        texture = texture_file(appearance, base_dir)
        if texture and os.path.dirname(texture) == TEXTURES:
            measured = os.path.join(TEXTURES, "bumps",
                                    os.path.basename(texture))
            if os.path.isfile(measured):
                return measured
        return texture
    return texture_file(Appearance(texture=own), base_dir)


def _clamp(value: Any, low: float, high: float) -> float:
    try:
        return max(low, min(high, float(value)))
    except (TypeError, ValueError):
        return low


# --------------------------------------------------------------- the library


def _plain_appearances() -> List[Appearance]:
    """Enough to describe most things that come out of a workshop.

    Named for what they look like rather than for what they are made of,
    which is the point of them being separate: "Plastic, White" is as
    right on PLA as it is on ABS.
    """
    return [
        Appearance("Default", "Misc", "#d5d6d7", 0.45, False),

        Appearance("Steel, Polished", "Metal", "#b9c0c7", 0.16, True),
        Appearance("Steel, Brushed", "Metal", "#9ea5ad", 0.38, True),
        Appearance("Steel, Mill Finish", "Metal", "#868d95", 0.55, True),
        Appearance("Stainless, Semi-Polished", "Metal", "#c2c8cf", 0.24,
                   True),
        Appearance("Aluminium, Anodised", "Metal", "#adb4bb", 0.34, True),
        Appearance("Aluminium, Cast", "Metal", "#9a9fa4", 0.62, True),
        Appearance("Brass", "Metal", "#c3a15a", 0.26, True),
        Appearance("Copper", "Metal", "#b5744a", 0.24, True),
        Appearance("Galvanised", "Metal", "#a8afb4", 0.52, True),

        Appearance("Plastic, White", "Plastic", "#eceeef", 0.42, False),
        Appearance("Plastic, Black", "Plastic", "#2a2d31", 0.40, False),
        Appearance("Plastic, Natural", "Plastic", "#ded8c8", 0.48, False),
        Appearance("Plastic, Grey", "Plastic", "#8d9398", 0.44, False),
        Appearance("Plastic, Safety Orange", "Plastic", "#d4601f", 0.40,
                   False),
        Appearance("Plastic, Matte Black", "Plastic", "#232528", 0.72,
                   False),
        # print filaments as they come off the bed
        Appearance("PLA, Matte Red", "Print", "#b8322c", 0.70, False),
        Appearance("PLA, Matte Blue", "Print", "#2f5fa8", 0.70, False),
        Appearance("PLA, Matte Green", "Print", "#3f8a4a", 0.70, False),
        Appearance("PLA, Matte Yellow", "Print", "#e0b52a", 0.70, False),
        Appearance("PLA, Silk Gold", "Print", "#d0a24a", 0.22, True),
        Appearance("PLA, Silk Silver", "Print", "#c4c9ce", 0.22, True),
        Appearance("PETG, Translucent Blue", "Print", "#4f86c6", 0.20, False,
                   0.55),
        Appearance("Carbon Fibre Filament", "Print", "#2b2e31", 0.58,
                   False),
        # metal finishes
        Appearance("Chrome", "Metal", "#d8dde2", 0.06, True),
        Appearance("Titanium", "Metal", "#8e8f8f", 0.36, True),
        Appearance("Gold", "Metal", "#d4af37", 0.18, True),
        Appearance("Anodised, Black", "Metal", "#2c2f33", 0.34, True),
        Appearance("Anodised, Red", "Metal", "#a3262a", 0.32, True),
        Appearance("Anodised, Blue", "Metal", "#2a4f9a", 0.32, True),
        Appearance("Anodised, Gold", "Metal", "#c09a45", 0.32, True),
        Appearance("Carbon Fibre, Gloss", "Composite", "#2a2d31", 0.14,
                   False, texture="carbon-twill.png", texture_scale=16.0),

        Appearance("Plywood, Birch", "Wood", "#d8b483", 0.58, False,
                   texture="plywood-birch.png", texture_scale=400.0),
        Appearance("Plywood, Sanded", "Wood", "#cfa876", 0.50, False),
        Appearance("Oak", "Wood", "#b98b52", 0.55, False,
                   texture="oak.png", texture_scale=500.0),
        Appearance("MDF", "Wood", "#b99a74", 0.68, False),

        Appearance("Paint, Matte Black", "Paint", "#1d1f22", 0.82, False),
        Appearance("Paint, Gloss White", "Paint", "#f2f4f5", 0.12, False),
        Appearance("Powder Coat, Grey", "Paint", "#6f757b", 0.60, False),
        Appearance("Powder Coat, RAL 3020", "Paint", "#a3161a", 0.55, False),
        # machine paint: the yellow every excavator, loader and telehandler
        # on a site is wearing, and the charcoal its undercarriage is
        Appearance("Paint, Machine Yellow", "Paint", "#e3a615", 0.44, False),
        Appearance("Paint, Machine Charcoal", "Paint", "#3a4046", 0.58, False),

        Appearance("Glass, Clear", "Glass", "#c4d9df", 0.05, False, 0.14),
        Appearance("Acrylic, Frosted", "Glass", "#dde4e7", 0.55, False, 0.62),
        Appearance("Rubber, Black", "Rubber", "#232528", 0.88, False),
        Appearance("Concrete", "Stone", "#a8a49c", 0.78, False,
                   texture="concrete.png", texture_scale=800.0),
        # textured: the picture is laid over the faces at its real size,
        # one tile being texture_scale millimetres across
        Appearance("Brick, Red", "Stone", "#8f4a35", 0.85, False,
                   texture="brick.png", texture_scale=900.0),
        Appearance("Tiles, White 300", "Stone", "#e6e6e2", 0.25, False,
                   texture="tiles-white.png", texture_scale=600.0),
        Appearance("Tiles, Terracotta 200", "Stone", "#b35f3e", 0.45, False,
                   texture="tiles-terracotta.png", texture_scale=400.0),
        Appearance("Checker Plate", "Metal", "#9aa0a5", 0.34, True,
                   texture="checker-plate.png", texture_scale=250.0),
    ]


# Photographic textures from ambientCG (CC0, see assets/textures/CREDITS.md):
# (appearance, category, colour, file, tile mm, roughness, metallic, whether
# it dresses an appearance that is already there).  The colour is the
# picture's own average, so a body too big to texture still reads right.
PHOTO_TEXTURES = [
    ('Steel, Brushed', 'Metal', '#939498', 'steel-brushed.jpg', 600.0, 0.30, True, True),
    ('Steel, Mill Finish', 'Metal', '#606163', 'steel-mill-scale.jpg', 800.0, 0.42, True, True),
    ('Stainless, Semi-Polished', 'Metal', '#9ca0a5', 'stainless-brushed.jpg', 600.0, 0.22, True, True),
    ('Galvanised', 'Metal', '#7d8894', 'galvanised.jpg', 1000.0, 0.48, True, True),
    ('Checker Plate', 'Metal', '#787e7f', 'diamond-plate.jpg', 600.0, 0.34, True, True),
    ('Concrete', 'Stone', '#b8b8b8', 'concrete-light.jpg', 1500.0, 0.80, False, True),
    ('Oak', 'Wood', '#683917', 'oak-photo.jpg', 800.0, 0.50, False, True),
    ('Plywood, Birch', 'Wood', '#b09065', 'birch-photo.jpg', 800.0, 0.55, False, True),
    ('Brick, Red', 'Stone', '#9f735b', 'brick-red-photo.jpg', 1500.0, 0.85, False, True),
    ('Steel, Rusty', 'Metal', '#47220f', 'steel-rusty.jpg', 1000.0, 0.80, False, False),
    ('Steel, Rusty Plates', 'Metal', '#5b5350', 'steel-rusty-plates.jpg', 1500.0, 0.70, False, False),
    ('Checker Plate, Worn', 'Metal', '#6c6c71', 'diamond-plate-worn.jpg', 600.0, 0.45, True, False),
    ('Corrugated Sheet', 'Metal', '#9a9b9e', 'corrugated-bare.jpg', 1200.0, 0.45, True, False),
    ('Corrugated Sheet, Red', 'Metal', '#a55356', 'corrugated-red.jpg', 1200.0, 0.55, False, False),
    ('Paint, Worn Red', 'Paint', '#f53d3c', 'paint-worn-red.jpg', 800.0, 0.55, False, False),
    ('Hazard Stripes, Worn', 'Paint', '#6f4e10', 'hazard-stripes-worn.jpg', 1000.0, 0.60, False, False),
    ('Steel, Dark Forged', 'Metal', '#3f3f3f', 'steel-dark-forged.jpg', 800.0, 0.55, True, False),
    ('Walnut', 'Wood', '#41342e', 'walnut.jpg', 800.0, 0.45, False, False),
    ('Wood, Mid Brown', 'Wood', '#7b634e', 'wood-mid-brown.jpg', 800.0, 0.50, False, False),
    ('Wood, Dark Varnished', 'Wood', '#593413', 'wood-dark-varnish.jpg', 800.0, 0.30, False, False),
    ('Planks, Light', 'Wood', '#503e2e', 'planks-light.jpg', 1500.0, 0.65, False, False),
    ('Planks, Dark', 'Wood', '#594f46', 'planks-dark.jpg', 1500.0, 0.65, False, False),
    ('Parquet', 'Wood', '#664625', 'parquet.jpg', 1200.0, 0.40, False, False),
    ('Floorboards', 'Wood', '#9b7b5e', 'floorboards.jpg', 1200.0, 0.45, False, False),
    ('OSB', 'Wood', '#d1a773', 'osb.jpg', 1000.0, 0.75, False, False),
    ('Chipboard', 'Wood', '#cb8c49', 'chipboard.jpg', 1000.0, 0.70, False, False),
    ('Brick, Old Red', 'Stone', '#957563', 'brick-old.jpg', 1500.0, 0.85, False, False),
    ('Brick, Grey', 'Stone', '#868685', 'brick-grey.jpg', 1500.0, 0.80, False, False),
    ('Stone Wall', 'Stone', '#8d836e', 'stone-wall.jpg', 2000.0, 0.85, False, False),
    ('Tiles, Black', 'Stone', '#1b1b1c', 'tiles-black.jpg', 1200.0, 0.20, False, False),
    ('Tiles, Chequered Marble', 'Stone', '#554b44', 'tiles-chequered-marble.jpg', 1200.0, 0.18, False, False),
    ('Concrete, Dark', 'Stone', '#64615c', 'concrete-dark.jpg', 1500.0, 0.80, False, False),
    ('Marble, White', 'Stone', '#adadb6', 'marble-white.jpg', 1500.0, 0.15, False, False),
    ('Granite', 'Stone', '#b5b1ad', 'granite.jpg', 800.0, 0.25, False, False),
    ('Asphalt', 'Stone', '#787878', 'asphalt.jpg', 2000.0, 0.90, False, False),
    ('Cobblestones', 'Stone', '#8c8a82', 'cobblestones.jpg', 1500.0, 0.85, False, False),
    ('Rock', 'Stone', '#4f4d45', 'rock.jpg', 2000.0, 0.85, False, False),
    ('Plaster, White', 'Stone', '#d7d3d0', 'plaster-white.jpg', 1500.0, 0.85, False, False),
]


def _texture_library() -> List[Appearance]:
    """The textured appearances listed beside the textures (Poly Haven,
    CC0): name, category, colour, picture, tile size, roughness,
    metallic."""
    path = os.path.join(TEXTURES, "library.json")
    try:
        with open(path, encoding="utf-8") as handle:
            rows = json.load(handle)
    except (OSError, ValueError):
        return []
    out = []
    for row in rows:
        try:
            out.append(Appearance(
                str(row["name"]), str(row.get("category", "Misc")),
                str(row.get("colour", "#b0b0b0")),
                float(row.get("roughness", 0.6)),
                bool(row.get("metallic", False)),
                texture=str(row["file"]),
                texture_scale=float(row.get("scale", 1000.0))))
        except (KeyError, TypeError, ValueError):
            continue
    return out


def builtin_appearances() -> List[Appearance]:
    """The appearances that ship: plain finishes, and the textured ones."""
    plain = _plain_appearances()
    by_name = {a.name: a for a in plain}
    for name, cat, colour, image, scale, rough, metal, dresses in             PHOTO_TEXTURES:
        held = by_name.get(name) if dresses else None
        if held is not None:
            held.texture, held.texture_scale = image, scale
            continue
        plain.append(Appearance(name, cat, colour, rough, metal,
                                texture=image, texture_scale=scale))
        by_name[name] = plain[-1]
    for look in _texture_library():
        if look.name not in by_name:
            plain.append(look)
            by_name[look.name] = look
    for look in plain:
        if not look.texture:
            _finish(look)
        elif not any(w in look.name.lower() for w in _FLAT):
            look.bump = 0.8 if any(w in look.name.lower() for w in _DEEP) \
                else _DEPTH.get(look.category, 0.3)
    return plain


def builtin_materials() -> List[Material]:
    """Densities are the usual engineering values, in g/cm3."""
    return [
        Material("Generic", "Misc", 1.0, "Default"),

        Material("Steel, Mild", "Metal", 7.85, "Steel, Mill Finish",
                 youngs_modulus=210.0, poisson_ratio=0.30,
                 yield_strength=250.0, tensile_strength=400.0,
                 thermal_expansion=12.0,
                 notes="S235. The default for anything cut on the plasma "
                       "table.",
                 conductivity=50),
        Material("Steel, Stainless 304", "Metal", 8.00,
                 "Stainless, Semi-Polished",
                 youngs_modulus=193.0, poisson_ratio=0.29,
                 yield_strength=215.0, tensile_strength=505.0,
                 thermal_expansion=17.3,
                 conductivity=16.2),
        Material("Aluminium 6061", "Metal", 2.70, "Aluminium, Anodised",
                 youngs_modulus=68.9, poisson_ratio=0.33,
                 yield_strength=276.0, tensile_strength=310.0,
                 thermal_expansion=23.6,
                 conductivity=167),
        Material("Aluminium 5754", "Metal", 2.67, "Aluminium, Anodised",
                 youngs_modulus=70.0, poisson_ratio=0.33,
                 yield_strength=130.0, tensile_strength=220.0,
                 thermal_expansion=23.7,
                 notes="H22 sheet. The one to fold: 6061 cracks on a tight "
                       "bend.",
                 conductivity=132),
        Material("Aluminium 6063", "Metal", 2.70, "Aluminium, Anodised",
                 youngs_modulus=68.9, poisson_ratio=0.33,
                 yield_strength=160.0, tensile_strength=205.0,
                 thermal_expansion=23.4,
                 notes="T5. What slotted extrusions are made of.",
                 conductivity=209),
        Material("Brass", "Metal", 8.50, "Brass",
                 youngs_modulus=100.0, poisson_ratio=0.33,
                 yield_strength=200.0, tensile_strength=400.0,
                 conductivity=115),
        Material("Copper", "Metal", 8.96, "Copper",
                 youngs_modulus=117.0, poisson_ratio=0.34,
                 yield_strength=70.0, tensile_strength=220.0,
                 conductivity=390),

        Material("ABS", "Plastic", 1.04, "Plastic, White",
                 youngs_modulus=2.3, poisson_ratio=0.35,
                 yield_strength=40.0, tensile_strength=44.0,
                 thermal_expansion=90.0, hole_offset=0.25, shrink=0.7,
                 softens=95.0, printed=True,
                 conductivity=0.18),
        Material("PLA", "Plastic", 1.24, "Plastic, Natural",
                 youngs_modulus=3.5, poisson_ratio=0.36,
                 yield_strength=50.0, tensile_strength=60.0,
                 thermal_expansion=68.0,
                 notes="What most of the print farm runs.",
                 hole_offset=0.2, shrink=0.3, softens=55.0, printed=True,
                 conductivity=0.15),
        Material("PETG", "Plastic", 1.27, "Plastic, Natural",
                 youngs_modulus=2.1, poisson_ratio=0.38,
                 yield_strength=50.0, tensile_strength=53.0,
                 hole_offset=0.25, shrink=0.4, softens=75.0, printed=True,
                 conductivity=0.2),
        # more print materials: typical figures for a 0.4 mm nozzle; a
        # coupon (Manage > Coupon) finds your own printer's hole offset
        Material("ASA", "Plastic", 1.07, "Plastic, White",
                 youngs_modulus=2.0, poisson_ratio=0.35,
                 tensile_strength=45.0, hole_offset=0.25, shrink=0.6,
                 softens=95.0, printed=True,
                 conductivity=0.18),
        Material("TPU 95A", "Plastic", 1.21, "Rubber, Black",
                 youngs_modulus=0.03, poisson_ratio=0.48,
                 tensile_strength=35.0, hole_offset=0.3, shrink=0.2,
                 softens=60.0, printed=True,
                 notes="Flexible: holes close up, give them more room.",
                 conductivity=0.2),
        Material("PC", "Plastic", 1.20, "Plastic, Natural",
                 youngs_modulus=2.3, poisson_ratio=0.37,
                 tensile_strength=60.0, hole_offset=0.25, shrink=0.7,
                 softens=130.0, printed=True,
                 conductivity=0.2),
        Material("PA12 (Nylon)", "Plastic", 1.01, "Plastic, White",
                 youngs_modulus=1.7, poisson_ratio=0.4,
                 tensile_strength=48.0, hole_offset=0.3, shrink=1.0,
                 softens=70.0, printed=True,
                 conductivity=0.23),
        Material("PLA-CF", "Plastic", 1.29, "Plastic, Black",
                 youngs_modulus=5.0, poisson_ratio=0.35,
                 tensile_strength=55.0, hole_offset=0.15, shrink=0.2,
                 softens=55.0, printed=True,
                 conductivity=0.25),
        Material("PETG-CF", "Plastic", 1.30, "Plastic, Black",
                 youngs_modulus=4.0, poisson_ratio=0.36,
                 tensile_strength=50.0, hole_offset=0.2, shrink=0.3,
                 softens=75.0, printed=True,
                 conductivity=0.25),
        Material("Nylon 6/6", "Plastic", 1.14, "Plastic, Natural",
                 youngs_modulus=2.8, poisson_ratio=0.39,
                 yield_strength=82.0, tensile_strength=82.0,
                 conductivity=0.25),
        Material("POM (Acetal)", "Plastic", 1.41, "Plastic, Black",
                 youngs_modulus=3.1, poisson_ratio=0.35,
                 yield_strength=70.0, tensile_strength=70.0,
                 conductivity=0.31),
        Material("Acrylic (PMMA)", "Plastic", 1.18, "Acrylic, Frosted",
                 youngs_modulus=3.2, poisson_ratio=0.37,
                 tensile_strength=72.0,
                 conductivity=0.19),

        Material("Plywood, Birch", "Wood", 0.68, "Plywood, Birch",
                 youngs_modulus=10.0, tensile_strength=40.0,
                 notes="12 mm birch ply, the workshop default.",
                 conductivity=0.13),
        Material("MDF", "Wood", 0.75, "MDF", youngs_modulus=3.6,
                 conductivity=0.12),
        Material("Oak", "Wood", 0.74, "Oak", youngs_modulus=11.0,
                 conductivity=0.17),
        Material("Timber, Pine", "Wood", 0.51, "Coated Pine",
                 youngs_modulus=11.0,
                 notes="Softwood framing timber, pine or spruce, dried.",
                 conductivity=0.12),

        Material("Glass", "Glass", 2.50, "Glass, Clear",
                 youngs_modulus=70.0, poisson_ratio=0.22,
                 conductivity=1),
        Material("Rubber, EPDM", "Rubber", 1.15, "Rubber, Black",
                 youngs_modulus=0.01, poisson_ratio=0.49,
                 conductivity=0.25),
        Material("Elastomeric Foam", "Rubber", 0.065, "Rubber, Black",
                 notes="Closed cell pipe insulation, the ArmaFlex kind.",
                 conductivity=0.035),
        Material("Concrete", "Stone", 2.40, "Concrete",
                 youngs_modulus=30.0, poisson_ratio=0.20,
                 conductivity=1.7),
    ]


class MaterialLibrary:
    """Every material and appearance the application knows about.

    Two tiers: what ships, and what the user has added or changed. Only
    the second is ever written, so an update brings new built-ins without
    trampling anything somebody made.
    """

    def __init__(self) -> None:
        self.materials: Dict[str, Material] = {}
        self.appearances: Dict[str, Appearance] = {}
        self._builtin_materials: set = set()
        self._builtin_appearances: set = set()
        self.path = ""
        # counted up with every change, for whoever keeps looks they read
        self.version = 0
        self.load_builtins()

    # ------------------------------------------------------------ loading

    def load_builtins(self) -> None:
        for appearance in builtin_appearances():
            self.appearances[appearance.name] = appearance
            self._builtin_appearances.add(appearance.name)
        for material in builtin_materials():
            self.materials[material.name] = material
            self._builtin_materials.add(material.name)

    def load_user(self, path: str) -> None:
        """Merge the user's own file over the built-ins."""
        self.path = path
        if not os.path.exists(path):
            return
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return
        self.version += 1
        for raw in data.get("appearances", []):
            appearance = Appearance.from_dict(raw)
            if appearance.name:
                self.appearances[appearance.name] = appearance
        for raw in data.get("materials", []):
            material = Material.from_dict(raw)
            # one kept from before these were on record
            was = self.materials.get(material.name)
            if was is not None and "conductivity" not in raw:
                material.conductivity = was.conductivity
            if material.name:
                self.materials[material.name] = material

    def save_user(self, path: str = "") -> str:
        """Write only what is not a built-in, or differs from one."""
        target = path or self.path
        if not target:
            return ""
        builtin_m = {m.name: m for m in builtin_materials()}
        builtin_a = {a.name: a for a in builtin_appearances()}

        materials = [m.to_dict() for name, m in sorted(self.materials.items())
                     if name not in builtin_m
                     or m.to_dict() != builtin_m[name].to_dict()]
        appearances = [a.to_dict() for name, a
                       in sorted(self.appearances.items())
                       if name not in builtin_a
                       or a.to_dict() != builtin_a[name].to_dict()]

        os.makedirs(os.path.dirname(os.path.abspath(target)), exist_ok=True)
        with open(target, "w", encoding="utf-8") as handle:
            json.dump({"materials": materials, "appearances": appearances},
                      handle, indent=1)
        return target

    # ------------------------------------------------------------ lookups

    def material(self, name: str) -> Material:
        """The named material, or a Generic stand-in rather than nothing."""
        found = self.materials.get(name)
        if found is not None:
            return found
        return self.materials.get("Generic") or Material()

    def appearance(self, name: str) -> Appearance:
        found = self.appearances.get(name)
        if found is not None:
            return found
        colour = plain_colour(name)
        if colour:
            # A colour on its own, "#83807d", as a part from another CAD
            # system arrives with: what it looked like there, without
            # adding a library entry for every shade of grey in the file.
            opacity = int(colour[7:9], 16) / 255.0 if len(colour) == 9 \
                else 1.0
            return Appearance(name=colour, category="Imported",
                              colour=colour[:7], roughness=0.5,
                              opacity=opacity)
        return self.appearances.get("Default") or Appearance()

    def appearance_for(self, material_name: str) -> Appearance:
        """What the named material looks like, unless told otherwise."""
        return self.appearance(self.material(material_name).appearance)

    def is_builtin(self, name: str, appearance: bool = False) -> bool:
        return name in (self._builtin_appearances if appearance
                        else self._builtin_materials)

    def categories(self, appearance: bool = False) -> List[str]:
        pool = self.appearances if appearance else self.materials
        return sorted({item.category for item in pool.values()})

    def in_category(self, category: str,
                    appearance: bool = False) -> List[Any]:
        pool = self.appearances if appearance else self.materials
        return sorted((item for item in pool.values()
                       if not category or item.category == category),
                      key=lambda i: i.name)

    def search(self, text: str, appearance: bool = False) -> List[Any]:
        pool = self.appearances if appearance else self.materials
        needle = (text or "").strip().lower()
        out = [item for item in pool.values()
               if not needle or needle in item.name.lower()
               or needle in item.category.lower()]
        return sorted(out, key=lambda i: (i.category, i.name))

    # ------------------------------------------------------------ editing

    def put_material(self, material: Material) -> Material:
        self.materials[material.name] = material
        return material

    def put_appearance(self, appearance: Appearance) -> Appearance:
        self.appearances[appearance.name] = appearance
        self.version += 1
        return appearance

    def shipped(self, name: str) -> Optional[Appearance]:
        """An appearance as it came with InventCraft; None for the user's
        own."""
        if not hasattr(self, "_shipped"):
            self._shipped = {a.name: a for a in builtin_appearances()}
        return self._shipped.get(name)

    def is_adjusted(self, name: str) -> bool:
        """Whether one that ships has been changed here."""
        was, now = self.shipped(name), self.appearances.get(name)
        return was is not None and now is not None \
            and was.to_dict() != now.to_dict()

    def reset_appearance(self, name: str) -> Optional[Appearance]:
        """One that ships, as it came."""
        was = self.shipped(name)
        return self.put_appearance(copy.deepcopy(was)) if was else None

    # a file carries the looks it uses that are not as they ship, so that
    # it looks the same on another computer

    def to_carry(self, names) -> Dict[str, Any]:
        out = {}
        for name in names:
            look = self.appearances.get(name)
            if look is not None and (self.shipped(name) is None
                                     or self.is_adjusted(name)):
                out[name] = look.to_dict()
        return out

    def carried(self, name: str, looks) -> Appearance:
        """The named appearance: this library's, unless it does not have
        it or has it only as it ships and the file came with another."""
        raw = (looks or {}).get(name)
        if isinstance(raw, dict) and (
                name not in self.appearances
                or self.shipped(name) is not None
                and not self.is_adjusted(name)):
            return Appearance.from_dict(raw)
        return self.appearance(name)

    def remove(self, name: str, appearance: bool = False) -> bool:
        """Drop a user-made entry.  Built-ins are never removed."""
        if self.is_builtin(name, appearance):
            return False
        pool = self.appearances if appearance else self.materials
        return pool.pop(name, None) is not None

    def unique_name(self, base: str, appearance: bool = False) -> str:
        pool = self.appearances if appearance else self.materials
        if base not in pool:
            return base
        i = 2
        while "%s %d" % (base, i) in pool:
            i += 1
        return "%s %d" % (base, i)

    def duplicate(self, name: str, appearance: bool = False):
        """A copy of something, ready to be edited without touching it."""
        pool = self.appearances if appearance else self.materials
        source = pool.get(name)
        if source is None:
            return None
        made = copy.deepcopy(source)
        made.name = self.unique_name(name, appearance)
        pool[made.name] = made
        return made


# One library for the whole application: a material named on a part has to
# mean the same thing in the assembly it sits in and the drawing of it.
_LIBRARY: Optional[MaterialLibrary] = None


def library() -> MaterialLibrary:
    global _LIBRARY
    if _LIBRARY is None:
        _LIBRARY = MaterialLibrary()
        # the user's own materials sit beside their preferences, outside
        # the installation, so an update cannot take them away
        _LIBRARY.load_user(prefs.config_path(USER_FILE))
    return _LIBRARY


def reset_library() -> None:
    """Forget the shared library.  For tests, so they do not leak into each
    other through it."""
    global _LIBRARY
    _LIBRARY = None
