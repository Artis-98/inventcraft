"""An Inventor part's look and material, in InventCraft's own.

The reader gives the part's appearance as Inventor names it, with its
colour, opacity and the name of its picture if it has one, and the
material from the iProperties.  A name InventCraft knows becomes that
appearance or material, textures and all; otherwise the colour is kept,
see-through as it was.  Inventor writes American English and its own
names, so both are matched loosely and through a short list of the
common ones.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional, Tuple

# Inventor's name (normalised, see _key) -> InventCraft's appearance
APPEARANCES = {
    "clear": "Glass, Clear",
    "glass": "Glass, Clear",
    "glass clear": "Glass, Clear",
    "clear glass": "Glass, Clear",
    "chrome": "Chrome",
    "chrome polished": "Chrome",
    "steel": "Steel, Mill Finish",
    "steel satin": "Steel, Brushed",
    "steel brushed": "Steel, Brushed",
    "steel polished": "Steel, Polished",
    "stainless steel": "Steel, Brushed",
    "stainless steel brushed": "Steel, Brushed",
    "stainless steel polished": "Steel, Polished",
    "aluminium": "Aluminium, Cast",
    "aluminium cast": "Aluminium, Cast",
    "aluminium anodised": "Aluminium, Anodised",
    "aluminium anodised rough": "Aluminium, Anodised",
    "anodised black": "Anodised, Black",
    "black anodised": "Anodised, Black",
    "rubber": "Rubber, Black",
    "rubber black": "Rubber, Black",
    "black rubber": "Rubber, Black",
    "oak": "Oak",
    "wood oak": "Oak",
    "walnut": "Walnut",
    "wood walnut": "Walnut",
    "brass": "Brass",
    "brass polished": "Brass",
    "carbon fibre": "Carbon Fibre, Gloss",
    "concrete": "Concrete",
    "black": "Paint, Matte Black",
    "white": "Paint, Gloss White",
}

# Inventor's material (normalised) -> InventCraft's material
MATERIALS = {
    "steel": "Steel, Mild",
    "steel mild": "Steel, Mild",
    "mild steel": "Steel, Mild",
    "steel carbon": "Steel, Mild",
    "carbon steel": "Steel, Mild",
    "steel galvanised": "Steel, Mild",
    "galvanised steel": "Steel, Mild",
    "stainless steel": "Steel, Stainless 304",
    "stainless steel 304": "Steel, Stainless 304",
    "steel stainless": "Steel, Stainless 304",
    "aluminium 6061": "Aluminium 6061",
    "aluminium": "Aluminium 6061",
    "aluminium 6061 ahc": "Aluminium 6061",
    "abs": "ABS",
    "abs plastic": "ABS",
    "acrylic": "Acrylic (PMMA)",
    "pmma": "Acrylic (PMMA)",
    "polycarbonate": "PC",
    "pc plastic": "PC",
    "nylon": "Nylon 6/6",
    "nylon 6 6": "Nylon 6/6",
    "nylon 6/6": "Nylon 6/6",
    "rubber": "Rubber, EPDM",
    "epdm": "Rubber, EPDM",
    "glass": "Glass",
    "oak": "Oak",
    "wood oak": "Oak",
    "mdf": "MDF",
    "plywood": "Plywood, Birch",
    "brass": "Brass",
    "brass soft yellow": "Brass",
    "copper": "Copper",
    "concrete": "Concrete",
    "wood": "Timber, Pine",
    "timber": "Timber, Pine",
    "pine": "Timber, Pine",
    "spruce": "Timber, Pine",
    "softwood": "Timber, Pine",
    "pla": "PLA",
    "petg": "PETG",
    "asa": "ASA",
    "tpu": "TPU 95A",
    "acetal": "POM (Acetal)",
    "delrin": "POM (Acetal)",
}

# words in an appearance name, when nothing matches it whole: Inventor's
# "Yellow Pine - Solid Natural Low Gloss" is pine
WORDS = (
    ("pine", "Coated Pine"),
    ("spruce", "Coated Pine"),
    ("walnut", "Walnut"),
    ("oak", "Oak"),
    ("cherry", "Lacquered Cherry Wood"),
    ("birch", "Plywood, Birch"),
    ("plywood", "Plywood, Birch"),
    ("glass", "Glass, Clear"),
    ("chrome", "Chrome"),
    ("rubber", "Rubber, Black"),
    ("concrete", "Concrete"),
)

# structural steel grades, all mild steel to InventCraft
GRADES = re.compile(r"^(s|st|a|q)\s?\d{2,3}(?!\d)|^ss400")

# what Inventor calls a part with nothing chosen: no material to set
UNSET = {"generic", "default", ""}


def _key(text: str) -> str:
    """A name compared loosely: lower case, British spelling, no
    punctuation or brackets, single spaces."""
    t = (text or "").lower()
    t = (t.replace("aluminum", "aluminium").replace("anodized", "anodised")
         .replace("fiber", "fibre").replace("color", "colour")
         .replace("galvanized", "galvanised"))
    t = re.sub(r"[(),\-_/]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _library():
    from inventcraft.core import materials
    return materials.library()


def appearance(look: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    """(InventCraft appearance or colour, a report line or "")."""
    if not look:
        return "", ""
    name = str(look.get("name") or "")
    lib = _library()
    known = {_key(n): n for n in lib.appearances}
    key = _key(name)
    if key in known:
        return known[key], ""
    if key in APPEARANCES and APPEARANCES[key] in lib.appearances:
        return APPEARANCES[key], ""
    words = key.split()
    for word, ours in WORDS:
        if word in words and ours in lib.appearances:
            return ours, ""
    colour = str(look.get("color") or "").lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", colour):
        return "", ""
    opacity = look.get("opacity")
    try:
        opacity = float(opacity) if opacity is not None else 1.0
    except (TypeError, ValueError):
        opacity = 1.0
    if opacity < 0.999:
        colour += "%02x" % max(0, min(255, int(round(opacity * 255))))
    said = ""
    if look.get("texture"):
        said = ("its appearance %s has a picture that is not carried "
                "over; its colour is kept" % (name or "(unnamed)"))
    return colour, said


def material(name: str) -> Tuple[str, str]:
    """(InventCraft material, a report line or "")."""
    key = _key(name)
    if key in UNSET:
        return "", ""
    lib = _library()
    known = {_key(n): n for n in lib.materials}
    if key in known:
        return known[key], ""
    if key in MATERIALS and MATERIALS[key] in lib.materials:
        return MATERIALS[key], ""
    if GRADES.match(key) and "Steel, Mild" in lib.materials:
        return "Steel, Mild", ""
    # a family by its first word: near enough for the weight
    for head, ours in (("stainless", "Steel, Stainless 304"),
                       ("steel", "Steel, Mild"),
                       ("iron", "Steel, Mild"),
                       ("aluminium", "Aluminium 6061"),
                       ("brass", "Brass"), ("copper", "Copper")):
        if key.startswith(head) and ours in lib.materials:
            return ours, ""
    return "", ("its material %s is not one of InventCraft's; set one in "
                "the part's properties for its weight" % name)
