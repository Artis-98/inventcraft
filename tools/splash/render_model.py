"""Render a model export_model.py wrote, in Blender's Cycles, on a
transparent background with its shadow: a picture for the loading screen.

    "C:/Program Files/Blender Foundation/Blender 5.2/blender.exe" --background
        --factory-startup --python tools/splash/render_model.py --
        OUTDIR [width] [samples]

OUTDIR is where export_model.py put scene.json; the picture is written
beside it as splash.png.  The lighting is the excavator's
(examples/walking_excavator/blender_render.py), so two models side by side
look like one set.
"""
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1:]
DEST = Path(args[0])
WIDTH = int(args[1]) if len(args) > 1 else 2400
SAMPLES = int(args[2]) if len(args) > 2 else 192
scene_info = json.loads((DEST / "scene.json").read_text(encoding="utf-8"))

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)
scene = bpy.context.scene
root = scene.collection
bpy.ops.wm.obj_import(filepath=scene_info["obj"], forward_axis="Y", up_axis="Z")
for o in bpy.context.selected_objects:
    for poly in o.data.polygons:
        poly.use_smooth = True


def linear(hex_colour):
    h = hex_colour.lstrip("#")
    out = []
    for i in (0, 2, 4):
        c = int(h[i:i + 2], 16) / 255.0
        out.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return out


for mat in bpy.data.materials:
    look = scene_info["materials"].get(mat.name.split(".")[0])
    if look is None:
        continue
    mat.use_nodes = True
    b = mat.node_tree.nodes.get("Principled BSDF")
    b.inputs["Base Color"].default_value = (*linear(look["colour"]), 1.0)
    b.inputs["Roughness"].default_value = max(0.05, float(look["roughness"]))
    b.inputs["Metallic"].default_value = 1.0 if look["metallic"] else 0.0
    if float(look["opacity"]) < 0.95:
        b.inputs["Transmission Weight"].default_value = 1.0
        b.inputs["Roughness"].default_value = 0.0
        b.inputs["IOR"].default_value = 1.5
    elif not look["metallic"] and "Coat Weight" in b.inputs:
        # painted steel and plastic: a little clear coat, as the excavator
        b.inputs["Coat Weight"].default_value = 0.4
        b.inputs["Coat Roughness"].default_value = 0.1

bpy.ops.mesh.primitive_plane_add(size=60, location=(0, 0, scene_info["ground_z"]))
bpy.context.active_object.is_shadow_catcher = True

target = Vector(scene_info["target"])
direction = Vector(scene_info["direction"])
cam_data = bpy.data.cameras.new("Camera")
cam_data.lens = 60
cam = bpy.data.objects.new("Camera", cam_data)
root.objects.link(cam)
# room round it for the shadow to fade out in, rather than run off the edge
distance = scene_info["radius"] / math.sin(math.atan(18 / cam_data.lens)) * 1.6
cam.location = target + direction * distance
cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam
r = scene_info["radius"]


def area(name, loc, power, size, colour=(1, 1, 1)):
    d = bpy.data.lights.new(name, "AREA")
    d.energy = power * r * r
    d.size = size * r
    d.color = colour
    o = bpy.data.objects.new(name, d)
    root.objects.link(o)
    o.location = target + Vector(loc) * r
    o.rotation_euler = (target - o.location).to_track_quat("-Z", "Y").to_euler()


# the excavator's lights, sized to the model (it was about 2 m across)
area("Key", (3, -2.5, 3.5), 800, 2.5)
area("Fill", (2, 3.5, 1.5), 225, 3.5, (0.9, 0.95, 1.0))
area("Rim", (-3.5, -1, 3), 650, 2)
world = bpy.data.worlds.new("World")
scene.world = world
world.use_nodes = True
bg = world.node_tree.nodes["Background"]
bg.inputs["Color"].default_value = (0.8, 0.84, 0.9, 1)
bg.inputs["Strength"].default_value = 0.25

scene.render.engine = "CYCLES"
scene.cycles.samples = SAMPLES
scene.cycles.use_denoising = True
prefs = bpy.context.preferences.addons["cycles"].preferences
for kind in ("OPTIX", "CUDA"):
    try:
        prefs.compute_device_type = kind
        prefs.get_devices()
        if any(d.type == kind for d in prefs.devices):
            for d in prefs.devices:
                d.use = d.type == kind
            scene.cycles.device = "GPU"
            print("rendering on", kind)
            break
    except Exception:
        continue
scene.render.film_transparent = True
scene.view_settings.view_transform = "Standard"
scene.view_settings.exposure = -0.2
scene.render.resolution_x = WIDTH
scene.render.resolution_y = WIDTH
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.filepath = str(DEST / "splash.png")
bpy.ops.render.render(write_still=True)
print("rendered", scene.render.filepath)
