"""Joint Between Parts: fingers, tabs, dovetails and a twist lock made
where two parts of an assembly meet, the parts' own files untouched
(no window)."""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import harness  # noqa: E402,F401

from inventcraft.core import asmtools, content, fileformat, kernel  # noqa
from inventcraft.core.assembly import AssemblyDocument  # noqa: E402
from inventcraft.core.document import Document  # noqa: E402

FAILS = []
WORK = tempfile.mkdtemp(prefix="ic_asmjoint_")


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + (("  " + str(extra)) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def save(doc, name):
    doc.rebuild()
    assert doc.last_report.ok, doc.last_report.message
    path = os.path.join(WORK, name + fileformat.extension_for(
        fileformat.PART))
    doc.save(path)
    return path


def plate(name, w, d, t):
    doc = Document()
    content._Part(doc).polygon("Plate", 0.0, [(0, 0), (w, 0), (w, d),
                                              (0, d)], t)
    return save(doc, name)


def disc(name, diameter, length):
    doc = Document()
    content._Part(doc).disc("Boss", 0.0, diameter, length)
    return save(doc, name)


def clash(a, b):
    try:
        return kernel.volume(kernel.boolean(a.placed(), b.placed(),
                                            "intersect"))
    except Exception:                                   # noqa: BLE001
        return 0.0


floor_path = plate("Floor", 100, 70, 5)
wall_path = plate("Wall", 5, 70, 40)
boss_path = disc("Knob", 30, 20)
part_volume = kernel.volume(Document.load(floor_path).shape)

for kind in ("finger", "tabs", "dovetail"):
    asm = AssemblyDocument()
    asm.path = os.path.join(WORK, "box_%s.icasm" % kind)
    floor = asm.place(floor_path)
    wall = asm.place(wall_path)
    asm.rebuild()
    wall.placement.position = [95.0, 0.0, 5.0]        # stood on the floor
    asm.resolve()
    check("%s: the two are found meeting" % kind,
          (floor.id, wall.id) in asmtools.meeting_parts(asm))
    vf, vw = kernel.volume(floor.shape), kernel.volume(wall.shape)
    cut = asmtools.add_joint(asm, kind=kind, count=3 if kind != "finger"
                             else 5, tab=8)
    problems = asmtools.apply_cuts(asm)
    check("%s: made" % kind, not problems, problems)
    check("%s: the floor gave some up" % kind,
          kernel.volume(floor.shape) < vf - 1, (vf,
                                                kernel.volume(floor.shape)))
    check("%s: the wall reaches into it" % kind,
          kernel.volume(wall.shape) > vw + 1, (vw, kernel.volume(wall.shape)))
    check("%s: they no longer share any volume" % kind,
          clash(floor, wall) < 1e-3, clash(floor, wall))
    asm.save(asm.path)
    again = AssemblyDocument.load(asm.path)
    again.resolve()
    held = [c for c in again.cuts if c.kind == "joint"]
    check("%s: kept in the file" % kind, len(held) == 1 and held[0].joint
          == kind and held[0].targets == [wall.id], held)
    check("%s: the floor's own file is untouched" % kind,
          abs(kernel.volume(Document.load(floor_path).shape)
              - part_volume) < 1e-6)

# a twist lock: a round knob stood on the floor
asm = AssemblyDocument()
asm.path = os.path.join(WORK, "knob.icasm")
floor = asm.place(floor_path)
knob = asm.place(boss_path)
asm.rebuild()
knob.placement.position = [50.0, 35.0, 5.0]
asm.resolve()
vf, vk = kernel.volume(floor.shape), kernel.volume(knob.shape)
cut = asmtools.add_joint(asm, floor.id, knob.id, "twist", count=3)
problems = asmtools.apply_cuts(asm)
check("twist: made", not problems, problems)
check("twist: the floor has the socket",
      kernel.volume(floor.shape) < vf - 50)
check("twist: the knob has the post and lugs",
      kernel.volume(knob.shape) > vk + 50)
check("twist: no shared volume", clash(floor, knob) < 1e-3,
      clash(floor, knob))

# moved apart: it says so rather than doing something odd
knob.placement.position = [300.0, 35.0, 5.0]
asm.resolve()
problems = asmtools.apply_cuts(asm)
check("apart: said", problems and "meet" in problems[0], problems)

asm.remove_occurrence(knob.id)
check("a part gone takes its joint", not [c for c in asm.cuts
                                          if c.kind == "joint"])

print("FAILED: %s" % FAILS if FAILS else "ALL PASS")
sys.exit(1 if FAILS else 0)
