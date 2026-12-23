"""Hole sizes by screw: clearance, tap drill, thread forming into plastic,
heat set inserts and captive nuts, and what printing does to them.

Clearance is ISO 273 (close, normal, loose).  Tap drills are the usual
metric coarse ones.  Thread forming sizes are what a metric screw cuts its
own thread into in PLA or PETG.  Heat inserts are the common knurled brass
ones sold for printed parts (hole diameter and insert length).  Nuts are
ISO 4032: across flats and thickness.

A printed hole comes out smaller than drawn, and a printed hex pocket
tighter, so ``process="print"`` adds an allowance to those; a machined part
gets the sizes as they are.  Heat insert and thread forming sizes are
already sizes for a printed part.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

# added to a printed clearance hole and a printed nut pocket
PRINT_ALLOWANCE = 0.2


@dataclass(frozen=True)
class Screw:
    size: str
    nominal: float
    clearance: tuple          # close, normal, loose
    tap: float
    forming: float
    insert: tuple             # hole diameter, insert length
    nut: tuple                # across flats, thickness


TABLE: Dict[str, Screw] = {s.size: s for s in (
    Screw("M2", 2.0, (2.2, 2.4, 2.6), 1.6, 1.7, (3.2, 4.0), (4.0, 1.6)),
    Screw("M2.5", 2.5, (2.7, 2.9, 3.1), 2.05, 2.2, (3.6, 5.7), (5.0, 2.0)),
    Screw("M3", 3.0, (3.2, 3.4, 3.6), 2.5, 2.6, (4.0, 5.7), (5.5, 2.4)),
    Screw("M4", 4.0, (4.3, 4.5, 4.8), 3.3, 3.5, (5.6, 8.1), (7.0, 3.2)),
    Screw("M5", 5.0, (5.3, 5.5, 5.8), 4.2, 4.4, (6.4, 9.5), (8.0, 4.7)),
    Screw("M6", 6.0, (6.4, 6.6, 7.0), 5.0, 5.3, (8.0, 12.7), (10.0, 5.2)),
    Screw("M8", 8.0, (8.4, 9.0, 10.0), 6.8, 7.2, (9.7, 12.7), (13.0, 6.8)),
    Screw("M10", 10.0, (10.5, 11.0, 12.0), 8.5, 9.0, (12.0, 14.0),
          (16.0, 8.4)),
    Screw("M12", 12.0, (13.0, 13.5, 14.5), 10.2, 10.8, (14.0, 16.0),
          (18.0, 10.8)),
    # bigger ones have no heat insert, and cut no thread in plastic
    Screw("M14", 14.0, (15.0, 15.5, 16.5), 12.0, 0.0, (), (21.0, 12.8)),
    Screw("M16", 16.0, (17.0, 17.5, 18.5), 14.0, 0.0, (), (24.0, 14.8)),
    Screw("M18", 18.0, (19.0, 20.0, 21.0), 15.5, 0.0, (), (27.0, 15.8)),
    Screw("M20", 20.0, (21.0, 22.0, 24.0), 17.5, 0.0, (), (30.0, 18.0)),
    Screw("M22", 22.0, (23.0, 24.0, 26.0), 19.5, 0.0, (), (34.0, 19.4)),
    Screw("M24", 24.0, (25.0, 26.0, 28.0), 21.0, 0.0, (), (36.0, 21.5)),
    Screw("M27", 27.0, (28.0, 30.0, 32.0), 24.0, 0.0, (), (41.0, 23.8)),
    Screw("M30", 30.0, (31.0, 33.0, 35.0), 26.5, 0.0, (), (46.0, 25.6)),
)}

FITS = ("close", "normal", "loose")
# the hole types sized from a screw, and what each one is called
SCREW_TYPES = {"clearance": "Clearance", "tapped": "Tapped",
               "forming": "Thread forming", "insert": "Heat insert",
               "nut": "Captive nut"}


def sizes(hole_type: str = "") -> List[str]:
    """The screws there are, or those a hole of this type is known for."""
    return [n for n, s in TABLE.items()
            if not (hole_type == "forming" and not s.forming
                    or hole_type == "insert" and not s.insert)]


def find(size: str) -> Optional[Screw]:
    key = str(size or "").strip().upper().replace(" ", "")
    for name, screw in TABLE.items():
        if name.upper() == key:
            return screw
    return None


def clearance(screw: Screw, fit: str = "normal",
              process: str = "print",
              allowance: Optional[float] = None) -> float:
    i = FITS.index(fit) if fit in FITS else 1
    extra = (PRINT_ALLOWANCE if allowance is None else allowance) \
        if process == "print" else 0.0
    return screw.clearance[i] + extra


def sized(hole_type: str, size: str, fit: str = "normal",
          process: str = "print",
          allowance: Optional[float] = None) -> Dict[str, float]:
    """What a screw hole of this type is: its bore ``diameter``, and for
    an insert or a nut the ``head`` pocket: ``head_diameter`` (across flats
    for a nut), ``head_depth``, and ``hex`` 1 for a nut's pocket."""
    screw = find(size)
    if screw is None or screw.size not in sizes(hole_type):
        raise KeyError(size)
    extra = (PRINT_ALLOWANCE if allowance is None else allowance) \
        if process == "print" else 0.0
    if hole_type == "clearance":
        return {"diameter": clearance(screw, fit, process, allowance)}
    if hole_type == "tapped":
        return {"diameter": screw.tap}
    if hole_type == "forming":
        return {"diameter": screw.forming if process == "print"
                else screw.tap}
    if hole_type == "insert":
        return {"diameter": clearance(screw, fit, process, allowance),
                "head_diameter": screw.insert[0],
                "head_depth": screw.insert[1] + 0.5}
    if hole_type == "nut":
        return {"diameter": clearance(screw, fit, process, allowance),
                "head_diameter": screw.nut[0] + extra,
                "head_depth": screw.nut[1] + extra, "hex": 1.0}
    raise KeyError(hole_type)
