"""Standard rolling bearings by name: bore, outside diameter and width in
millimetres, and the diameters a seat or a shaft shoulder should touch.

The common deep groove series (ISO 15): 6xx miniature, 60xx, 62xx, the
thin 68xx and 69xx, and the LM linear bushings. A seat's shoulder should
bear on the outer ring only and a shaft's on the inner ring only, or the
seals rub; ``outer_land`` and ``inner_land`` are those diameters, from the
ring proportions of the series (a little inside the ring, never on the
seal).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

# name: (bore d, outside D, width B)
TABLE: Dict[str, tuple] = {
    "623": (3, 10, 4), "624": (4, 13, 5), "625": (5, 16, 5),
    "626": (6, 19, 6), "607": (7, 19, 6), "627": (7, 22, 7),
    "608": (8, 22, 7), "688": (8, 16, 5), "609": (9, 24, 7),
    "629": (9, 26, 8),
    "6000": (10, 26, 8), "6001": (12, 28, 8), "6002": (15, 32, 9),
    "6003": (17, 35, 10), "6004": (20, 42, 12), "6005": (25, 47, 12),
    "6006": (30, 55, 13),
    "6200": (10, 30, 9), "6201": (12, 32, 10), "6202": (15, 35, 11),
    "6203": (17, 40, 12), "6204": (20, 47, 14), "6205": (25, 52, 15),
    "6206": (30, 62, 16),
    "6800": (10, 19, 5), "6801": (12, 21, 5), "6802": (15, 24, 5),
    "6803": (17, 26, 5), "6804": (20, 32, 7), "6805": (25, 37, 7),
    "6806": (30, 42, 7),
    "6900": (10, 22, 6), "6901": (12, 24, 6), "6902": (15, 28, 7),
    "6903": (17, 30, 7), "6904": (20, 37, 9), "6905": (25, 42, 9),
    "6906": (30, 47, 9),
    # linear ball bushings: bore, outside, length
    "LM6UU": (6, 12, 19), "LM8UU": (8, 15, 24), "LM10UU": (10, 19, 29),
    "LM12UU": (12, 21, 30),
}


@dataclass
class Bearing:
    name: str
    bore: float
    outside: float
    width: float

    @property
    def section(self) -> float:
        return (self.outside - self.bore) / 2.0

    @property
    def outer_land(self) -> float:
        """The diameter a housing's shoulder may come in to: on the outer
        ring, short of its seal."""
        return self.outside - 2.0 * max(0.8, 0.36 * self.section)

    @property
    def inner_land(self) -> float:
        """The diameter a shaft's shoulder may go out to: on the inner
        ring, short of its seal."""
        return self.bore + 2.0 * max(0.8, 0.36 * self.section)


def find(name: str) -> Optional[Bearing]:
    """A bearing by its name: "6805", "6805-2RS", "608ZZ", "LM8UU"."""
    text = str(name).upper().strip()
    for suffix in ("-2RS", "2RS", "-ZZ", "ZZ", "-2Z", "2Z", "-RS", "RS",
                   "-Z", "Z"):
        if text.endswith(suffix) and (text[:-len(suffix)] in TABLE or
                                      text[:-len(suffix)] in
                                      library_sizes()):
            text = text[:-len(suffix)]
            break
    found = TABLE.get(text) or library_sizes().get(text)
    if found is None:
        return None
    return Bearing(text, float(found[0]), float(found[1]), float(found[2]))


def library_sizes() -> Dict[str, tuple]:
    """The standard parts library's deep groove bearings (inventcraft/stdlib),
    by designation without a shield suffix: (bore, outside, width)."""
    out: Dict[str, tuple] = {}
    try:
        from . import stdlib
        for table in stdlib.bearings():
            cols = list(table.columns)
            for row in table.rows:
                name = str(row[0]).lstrip("* ").strip()
                for suffix in ("-2Z", "-2RZ", "-2RS", "-ZZ", "-Z"):
                    if name.upper().endswith(suffix):
                        name = name[:-len(suffix)]
                        break
                got = dict(zip(cols, row[1:]))
                try:
                    out.setdefault(name, (float(got["d"]), float(got["D"]),
                                          float(got["B"])))
                except (KeyError, ValueError):
                    continue
    except Exception:                                   # noqa: BLE001
        pass
    return out


def all_sizes() -> Dict[str, tuple]:
    """Every deep groove bearing known: this table and the library's."""
    out = dict(library_sizes())
    out.update({k: v for k, v in TABLE.items() if not k.startswith("LM")})
    return out
