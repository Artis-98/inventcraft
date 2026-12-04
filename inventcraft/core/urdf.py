"""URDF: an assembly as a robot description, for ROS, Gazebo and Isaac.

Every component becomes a link with its part's mesh (one STL per part
file, in the part's own coordinates, so a part used twice is meshed once),
its mass and inertia from the part's material, and a fixed joint that puts
it where it sits in the assembly. The first grounded component is the base
link the others hang from.

URDF counts in metres and kilograms, InventCraft in millimetres and grams:
the mesh is scaled 0.001 in the file, positions are written in metres and
inertia in kg m2. Rotations are URDF's roll, pitch and yaw about the fixed
X, Y and Z axes.

Joints are fixed for now: a revolute or prismatic joint needs to know the
axis and limits the mechanism means, which an assembly's constraints only
imply. Change a joint's type in the file, or in a later version from the
assembly's joints.
"""

from __future__ import annotations

import math
import os
import re
from typing import Dict, List, Tuple
from xml.sax.saxutils import quoteattr

import numpy as np


def _rpy(matrix: np.ndarray) -> Tuple[float, float, float]:
    """Roll, pitch and yaw (fixed X, then Y, then Z) of a rotation."""
    r = matrix
    pitch = math.asin(max(-1.0, min(1.0, -float(r[2, 0]))))
    if abs(math.cos(pitch)) > 1e-9:
        roll = math.atan2(float(r[2, 1]), float(r[2, 2]))
        yaw = math.atan2(float(r[1, 0]), float(r[0, 0]))
    else:                       # looking straight up or down: roll is free
        roll = math.atan2(-float(r[1, 2]), float(r[1, 1]))
        yaw = 0.0
    return roll, pitch, yaw


def _name(text: str, taken: Dict[str, int]) -> str:
    base = re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_") or "link"
    taken[base] = taken.get(base, 0) + 1
    return base if taken[base] == 1 else "%s_%d" % (base, taken[base])


def _num(value: float) -> str:
    return "%.6g" % value


def _inertial(shape, density_g_cm3: float) -> Tuple[float, List[float],
                                                    List[float]]:
    """Mass in kg, centre of mass in m and the inertia tensor about it in
    kg m2 (ixx, ixy, ixz, iyy, iyz, izz) of a solid in mm."""
    from OCP.BRepGProp import BRepGProp
    from OCP.GProp import GProp_GProps
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    volume_mm3 = props.Mass()
    density = density_g_cm3 or 1.0
    # mass in kg: mm3 -> cm3 (1e-3), g -> kg (1e-3)
    mass = volume_mm3 * 1e-3 * density * 1e-3
    centre = props.CentreOfMass()
    m = props.MatrixOfInertia()
    # the matrix is volume times mm2: times density in kg/mm3, then mm2->m2
    k = density * 1e-6 * 1e-6
    tensor = [m.Value(1, 1) * k, m.Value(1, 2) * k, m.Value(1, 3) * k,
              m.Value(2, 2) * k, m.Value(2, 3) * k, m.Value(3, 3) * k]
    return mass, [centre.X() / 1000.0, centre.Y() / 1000.0,
                  centre.Z() / 1000.0], tensor


def export(assembly, path: str, name: str = "") -> Dict:
    """Write ``path`` (.urdf) and a meshes folder beside it. Returns what
    was written."""
    from . import fileio
    from .document import Document

    folder = os.path.dirname(os.path.abspath(path))
    meshes = os.path.join(folder, "meshes")
    os.makedirs(meshes, exist_ok=True)
    robot = name or os.path.splitext(os.path.basename(path))[0]
    taken: Dict[str, int] = {}
    meshed: Dict[str, Tuple[str, Tuple]] = {}
    links, joints = [], []

    occurrences = [o for o in assembly.occurrences
                   if not o.suppressed and o.shape is not None]
    if not occurrences:
        raise ValueError("the assembly has no placed components")
    base = next((o for o in occurrences if o.grounded), occurrences[0])
    base_link = "base_link"
    links.append('  <link name="%s"/>' % base_link)

    for occurrence in occurrences:
        part_path = assembly.component_path(occurrence)
        key = os.path.normcase(os.path.abspath(part_path or occurrence.name))
        if key not in meshed:
            mesh_name = _name(os.path.splitext(
                os.path.basename(part_path or occurrence.name))[0],
                {k: 0 for k in []}) + ".stl"
            while any(m[0] == mesh_name for m in meshed.values()):
                mesh_name = mesh_name[:-4] + "_.stl"
            # the part in its own coordinates: what a component places
            shape = occurrence.shape
            fileio.write_shape(shape, os.path.join(meshes, mesh_name))
            density = 1.0
            try:
                part = Document.load(part_path)
                density = float(part.density or 1.0)
            except Exception:
                pass
            meshed[key] = (mesh_name, _inertial(shape, density))
        mesh_name, (mass, com, tensor) = meshed[key]
        link = _name(occurrence.name, taken)
        links.append("""  <link name="{link}">
    <visual>
      <geometry><mesh filename="meshes/{mesh}" scale="0.001 0.001 0.001"/></geometry>
    </visual>
    <collision>
      <geometry><mesh filename="meshes/{mesh}" scale="0.001 0.001 0.001"/></geometry>
    </collision>
    <inertial>
      <origin xyz="{cx} {cy} {cz}" rpy="0 0 0"/>
      <mass value="{mass}"/>
      <inertia ixx="{t[0]}" ixy="{t[1]}" ixz="{t[2]}" iyy="{t[3]}" iyz="{t[4]}" izz="{t[5]}"/>
    </inertial>
  </link>""".format(link=link, mesh=mesh_name, cx=_num(com[0]),
                    cy=_num(com[1]), cz=_num(com[2]), mass=_num(mass),
                    t=[_num(v) for v in tensor]))
        placement = occurrence.placement
        roll, pitch, yaw = _rpy(placement.matrix())
        x, y, z = (float(c) / 1000.0 for c in placement.position)
        joints.append("""  <joint name="{link}_joint" type="fixed">
    <parent link="{parent}"/>
    <child link="{link}"/>
    <origin xyz="{x} {y} {z}" rpy="{r} {p} {w}"/>
  </joint>""".format(link=link, parent=base_link, x=_num(x), y=_num(y),
                     z=_num(z), r=_num(roll), p=_num(pitch), w=_num(yaw)))

    text = ('<?xml version="1.0"?>\n'
            "<!-- written by InventCraft: metres, kilograms, radians -->\n"
            "<robot name=%s>\n" % quoteattr(robot)
            + "\n".join(links + joints) + "\n</robot>\n")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return {"path": path, "links": len(occurrences) + 1,
            "meshes": len(meshed), "base": base.name}
