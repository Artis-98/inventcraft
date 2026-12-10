"""An assembly's own work planes, axes and points (GitHub #46): made from
its origin or from a component, saved with it, and something a component
can be constrained to, as can the assembly's origin itself."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from inventcraft.core import asm_work, constraints3d                     # noqa: E402
from inventcraft.core.assembly import (AssemblyConstraint,               # noqa: E402
                                       AssemblyDocument, Attachment)
from inventcraft.core.document import Document                           # noqa: E402
from inventcraft.core.features import PrimitiveFeature                   # noqa: E402

FAILS = []


def check(name, cond, extra=""):
    print(("  PASS  " if cond else "  FAIL  ") + name
          + ("  " + str(extra) if extra and not cond else ""))
    if not cond:
        FAILS.append(name)


def near(a, b, tol=1e-6):
    return all(abs(x - y) < tol for x, y in zip(a, b))


work = tempfile.mkdtemp(prefix="ic_asm_work_")
part = Document()
part.add_feature(PrimitiveFeature(kind="box", a="40", b="30", c="10"))
part.rebuild()
box = part.save(os.path.join(work, "box"))

asm = AssemblyDocument()
asm.path = os.path.join(work, "Bench.icasm")
first = asm.place(box)          # grounded, the first one placed
second = asm.place(box)
second.placement.position = [100.0, 0.0, 0.0]
asm.save(asm.path)
asm.rebuild()

print("a work plane from the assembly's origin")
raised = asm_work.add(asm, "plane", base="XY", offset="25")
frame = asm_work.world_frame(asm, raised)
check("it stands 25 above XY, facing up",
      frame is not None and near(frame.origin, (0, 0, 25))
      and near(frame.direction, (0, 0, 1)), frame)
check("named for what it is", raised.name == "Work Plane1", raised.name)

print("one made from it")
higher = asm_work.add(asm, "plane", base="work:%d" % raised.id, offset="5")
check("stands 5 above that", near(asm_work.world_frame(asm, higher).origin,
                                  (0, 0, 30)))

print("a component's bottom face mated to the work plane")
bottom = next(f for f in __import__("inventcraft.core.kernel",
                                    fromlist=["faces"]).faces(second.shape)
              if abs(constraints3d.frame_from_shape(
                  second.unplaced(f)).direction[2] + 1) < 1e-6)
end = asm.attach(second, "face", second.unplaced(bottom))
held = AssemblyConstraint(
    kind=constraints3d.MATE, a=end,
    b=Attachment(occurrence=asm_work.ASSEMBLY, kind="face", ref=None,
                 frame=frame, text="work:%d" % raised.id))
check("an end on the assembly itself is a valid end", held.b.valid)
asm.add_constraint(held)
report = asm.rebuild()
check("it solves", not held.error, held.error)
check("the box now sits on the work plane, 25 up",
      abs(second.placement.position[2] - 25.0) < 1e-4,
      second.placement.position)

print("moving the work plane moves the box")
raised.offset = "40"
asm.rebuild()
check("40 up", abs(second.placement.position[2] - 40.0) < 1e-4,
      second.placement.position)

print("a work plane on a component follows it")
top = next(f for f in __import__("inventcraft.core.kernel",
                                 fromlist=["faces"]).faces(first.shape)
           if abs(constraints3d.frame_from_shape(
               first.unplaced(f)).direction[2] - 1) < 1e-6)
on_box = asm_work.add(asm, "plane", on=asm.attach(
    first, "face", first.unplaced(top)), offset="2")
check("2 above the box's top", abs(asm_work.world_frame(asm, on_box)
                                    .origin[2] - 12.0) < 1e-6,
      asm_work.world_frame(asm, on_box).origin)
first.placement.position = [0.0, 0.0, 7.0]
check("and 7 higher when the box is",
      abs(asm_work.world_frame(asm, on_box).origin[2] - 19.0) < 1e-6)
first.placement.position = [0.0, 0.0, 0.0]

print("the assembly's own origin in a constraint")
side = next(f for f in __import__("inventcraft.core.kernel",
                                  fromlist=["faces"]).faces(second.shape)
            if abs(constraints3d.frame_from_shape(
                second.unplaced(f)).direction[0] + 1) < 1e-6)
flush = AssemblyConstraint(
    kind=constraints3d.FLUSH,
    a=asm.attach(second, "face", second.unplaced(side)),
    b=Attachment(occurrence=asm_work.ASSEMBLY, kind="face", ref=None,
                 frame=asm_work.ORIGIN_FRAMES["YZ"], text="origin.YZ"),
    offset="-60")
asm.add_constraint(flush)
asm.rebuild()
check("its left face is held to the assembly's YZ plane",
      not flush.error
      and abs(abs(second.placement.position[0]) - 60.0) < 1e-4,
      (flush.error, second.placement.position))

print("saved and read back")
asm.save(asm.path)
back = AssemblyDocument.load(asm.path)
back.rebuild()
check("the work items come back", [w.name for w in back.work]
      == [w.name for w in asm.work], [w.name for w in back.work])
check("with what they were made from", back.work_item(on_box.id).on
      is not None and back.work_item(higher.id).base
      == "work:%d" % raised.id)
moved = back.occurrence(second.id)
check("and the box is held where it was", near(
    moved.placement.position, second.placement.position, 1e-4),
    (moved.placement.position, second.placement.position))

print("deleting a work plane")
gone = asm_work.remove(asm, raised.id)
check("takes what was made from it and what held on to it",
      asm.work_item(higher.id) is None and held not in asm.constraints,
      gone)
check("and leaves the rest", asm.work_item(on_box.id) is not None
      and flush in asm.constraints)

print()
print("FAILED: %s" % FAILS if FAILS else "ALL PASSED")
sys.exit(1 if FAILS else 0)
