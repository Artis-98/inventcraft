"""Machine output contracts for opt-in XY arcs."""
import hashlib
import math
import os
import sys
import tempfile
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeWire
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Elips, gp_Pnt
from OCP.TopoDS import TopoDS
from inventcraft.core import gcode, sheet, toolpath


def ring(radius, normal, outer):
    wire = sheet._circle(gp_Pnt(25.1234, 30.4567, 0), gp_Dir(0, 0, normal), radius)
    wire, error = toolpath.offset_wire(wire, 0.75, outer)
    assert not error
    entry, exit_ = toolpath.lead_edges(wire, 2)
    return toolpath.Pass(wire=wire, outer=outer, lead_in=entry, lead_out=exit_)


report = toolpath.ToolpathReport([ring(6, -1, False), ring(15, 1, True)])
torch = gcode.Process("Torch")
mill = gcode.Process("Mill", gcode.SPINDLE, step_down=1, spindle_rpm=8000)


def programs():
    return gcode.plasma(report, torch), gcode.milling(report, mill, 1.8)


# Complete programs captured before arc support.
assert [hashlib.sha256(s.encode()).hexdigest() for s in programs()] == [
    "2628b7344164b6fab29e22628248a8e9381168c94cae8182226e24cb899c626d",
    "45d462b259b3a3618f9f2d266c469befa6144d2d6241cb300b815b8b7ddde7eb"]
assert torch.arcs is mill.arcs is False
with tempfile.TemporaryDirectory() as folder, patch.object(
        gcode, "_file", return_value=os.path.join(folder, "processes.json")):
    with open(gcode._file(), "w") as fp:
        fp.write('[{"name":"old","feed":123}]')
    assert gcode.find("old").arcs is False
    torch.arcs = mill.arcs = True
    gcode.save(torch)
    assert gcode.find("Torch").arcs and gcode.find("old").feed == 123

for text, passes in zip(programs(), (1, 2)):
    sim = gcode.simulate(text, (60, 60))
    assert not sim.problems, sim.problems
    arcs = [m for m in sim.moves if m.center]
    assert len(arcs) == 4 * passes
    assert text.count("G1 X") == 4 * passes  # two straight leads per pass
    for i, move in enumerate(arcs):
        outer = i >= 2 * passes
        radius = 15.75 if outer else 5.25
        assert math.dist(move.center, (25.1234, 30.4567)) < .001
        assert abs(move.sweep - (math.pi if outer else -math.pi)) < .001
        assert move.feed == 2000
        for k in range(101):
            xy = move.point(k / 100)[:2]
            assert abs(math.dist(xy, (25.1234, 30.4567)) - radius) < .01
    assert abs(sim.cut_length - passes * (2 * math.pi * 21 + 8)) < .01

# Endpoints fit, the middle of the clockwise half does not.
sim = gcode.simulate("M3\nG2 X10 Y0 I5 J0 F60\nM5", (10, 4))
assert any("off the" in p for p in sim.problems)
assert math.dist(sim.position_at(.5)[1], (5, 5, 0)) < 1e-8
assert abs(sim.seconds - math.pi * 5) < 1e-8
assert gcode.simulate("M3\nG3 X10 I2 F60\nM5").problems
# A reversed quarter circle must take the short way. An ellipse stays lines.
axes = gp_Ax2(gp_Pnt(20, 20, 0), gp_Dir(0, 0, 1))
edge = BRepBuilderAPI_MakeEdge(gp_Circ(axes, 10), 0, math.pi / 2).Edge()
quarter = BRepBuilderAPI_MakeWire(TopoDS.Edge_s(edge.Reversed())).Wire()
ellipse = BRepBuilderAPI_MakeWire(
    BRepBuilderAPI_MakeEdge(gp_Elips(axes, 8, 4)).Edge()).Wire()
mixed = toolpath.ToolpathReport([toolpath.Pass(wire=quarter),
                                 toolpath.Pass(wire=ellipse)])
text = gcode.plasma(mixed, torch)
assert [s for s in text.splitlines() if s.startswith(("G2 ", "G3 "))] == [
    "G2 X30 Y20 I0 J-10 F2000"]
assert text.count("G1 X") == 64
print("all passed")
