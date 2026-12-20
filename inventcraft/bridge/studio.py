"""Optional local Cycles renderer. Send only numeric geometry and appearance data."""
import json
import math
import os
from pathlib import Path
import shutil
import sys

SCENES = ("studio", "daylight", "midnight", "warm")
FLOORS = ("matte", "polished", "none")


def executable():
    if sys.platform == "win32":
        root = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Blender Foundation"
        for path in sorted(root.glob("Blender */blender.exe"), reverse=True):
            if path.is_file():
                return str(path)
    if sys.platform == "darwin":
        path = Path("/Applications/Blender.app/Contents/MacOS/Blender")
        if path.is_file():
            return str(path)
    return shutil.which("blender")


def prepare(entry, folder, direction, up, width=960, height=640, scene="studio",
            floor="matte", samples=16, lens=55, exposure=0, transparent=False,
            orthographic=False, rotation=0, fov=None):
    from . import ops, shade
    from .errors import BridgeError

    program = executable()
    if not program:
        raise BridgeError("RENDER_FAILED", "Install Blender with Cycles to use studio rendering")
    if scene not in SCENES or floor not in FLOORS:
        raise BridgeError("BAD_VALUE", "Unknown scene or ground finish")
    for value, low, high in ((width, 128, 3840), (height, 128, 3840), (samples, 1, 128),
                             (lens, 18, 200), (exposure, -5, 5), (rotation, -360, 360)):
        if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
            raise BridgeError("BAD_VALUE", "Render setting outside its supported range")
    if any(type(n) is not int for n in (width, height, samples)):
        raise BridgeError("BAD_VALUE", "Use integer output sizes and sample counts")
    if fov is not None:
        if orthographic or type(fov) not in (int, float) or not 10 <= fov <= 100:
            raise BridgeError("BAD_VALUE", "Use a perspective vertical FOV of 10 to 100 degrees")
        # Blender uses a horizontal 36 mm sensor. Match the requested vertical
        # framing even for portrait output.
        lens = 18 * height / width / math.tan(math.radians(fov / 2))
        if not 1 <= lens <= 5000:
            raise BridgeError("BAD_VALUE", "Choose a less extreme aspect ratio for this FOV")
    if entry.doc_type not in ("part", "assembly"):
        raise BridgeError("WRONG_TYPE", "Render a part or assembly")
    setup = getattr(entry.document, "view", None)
    data = dict(direction=direction, up=up, top=setup.top if setup else [0, 0, 1],
                width=width, height=height, scene=scene, floor=floor, samples=samples,
                lens=lens, exposure=exposure, transparent=transparent,
                orthographic=orthographic, rotation=rotation, objects=[])
    for item in ops._drawn_items(entry):
        shape, look = item["shape"], item["look"]
        if shape is None or shape.IsNull():
            raise BridgeError("NO_BODY", "No solid to render")
        mesh = shade.mesh(shape, 0.06, 0.18)
        if mesh is None:
            raise BridgeError("NO_BODY", "The model has no renderable faces")
        points, normals, triangles = mesh
        data["objects"].append(dict(points=points.tolist(), normals=normals.tolist(),
                                    triangles=triangles.tolist(), colour=look.colour,
                                    roughness=look.roughness, metallic=look.metallic,
                                    opacity=look.opacity))
    if not data["objects"]:
        raise BridgeError("NO_BODY", "No visible model to render")
    folder = Path(folder)
    (folder / "scene.json").write_text(json.dumps(data, allow_nan=False), encoding="utf8")
    script = folder / "studio.py"
    script.write_text(SCRIPT, encoding="utf8")
    return [program, "--background", "--factory-startup", "--disable-autoexec",
            "--python-exit-code", "1", "--python", str(script)]


# The worker is bundled with the app. No executable source comes from a model
# or an MCP request. Blender reads only the handoff in its temporary directory.
SCRIPT = r"""
import bpy
import json
import math
from mathutils import Vector, Matrix, Quaternion
from pathlib import Path

root = Path(__file__).parent
cfg = json.loads((root / "scene.json").read_text(encoding="utf8"))
bpy.ops.wm.read_factory_settings(use_empty=True)
s = bpy.context.scene
s.render.engine = "CYCLES"
s.cycles.samples = cfg["samples"]
s.cycles.use_denoising = True
s.cycles.max_bounces = 7
s.render.resolution_percentage = 100
w, h = cfg["width"], cfg["height"]
s.render.resolution_x, s.render.resolution_y = w, h
s.render.image_settings.file_format = "PNG"
s.render.image_settings.color_mode = "RGBA"
s.render.film_transparent = cfg["transparent"]
s.render.filepath = str(root / "render.png")
s.view_settings.exposure = cfg["exposure"]
s.view_settings.view_transform = "AgX"

def material(rgb, rough, metallic, opacity=1):
    m = bpy.data.materials.new("Finish")
    m.use_nodes = True
    node = m.node_tree.nodes.get("Principled BSDF")
    node.inputs["Base Color"].default_value = (*rgb, 1)
    node.inputs["Roughness"].default_value = rough
    node.inputs["Metallic"].default_value = float(metallic)
    node.inputs["Transmission Weight"].default_value = 1 - opacity
    return m

def add(name, data):
    obj = bpy.data.objects.new(name, data)
    s.collection.objects.link(obj)
    return obj

normal = Vector(cfg["top"]).normalized()
back = -Vector(cfg["direction"]).normalized()
right = Vector(cfg["up"]).cross(back).normalized()
up = back.cross(right).normalized()
all_points = []
for item in cfg["objects"]:
    mesh = bpy.data.meshes.new("CAD")
    pts = [Vector(p) * 0.001 for p in item["points"]]
    all_points.extend(pts)
    mesh.from_pydata(pts, [], item["triangles"])
    mesh.update()
    mesh.shade_smooth()
    mesh.normals_split_custom_set_from_vertices(item["normals"])
    colour = item["colour"].lstrip("#")
    rgb = [(int(colour[i:i+2],16)/255)**2.2 for i in (0,2,4)]
    mesh.materials.append(material(rgb, item["roughness"], item["metallic"], item["opacity"]))
    add("Model", mesh)

def extent(axis):
    values = [p.dot(axis) for p in all_points]
    return min(values), max(values)

centre = sum((axis * (sum(extent(axis))/2) for axis in (right, up, back)), Vector())
points = [p - centre for p in all_points]
diam = max(p.length for p in points) * 2
cam = add("Camera", bpy.data.cameras.new("Camera"))
s.camera = cam
cam.data.lens = cfg["lens"]
cam.data.sensor_fit = "HORIZONTAL"
cam.rotation_euler = Matrix((right, up, back)).transposed().to_euler()
span = lambda p: max(abs(p.dot(right)), abs(p.dot(up))*w/h)*2.22
if cfg["orthographic"]:
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = max(map(span, points))
    distance = 2*diam
else:
    distance = max(p.dot(back) + span(p)*cfg["lens"]/36 for p in points)
cam.location = centre + back*distance
cam.data.clip_start = max(0.00001, diam/10000)
cam.data.clip_end = max(100, distance+diam*10)
floor, sky, key, fill = {
    "studio": ((0.43,0.48,0.55), (0.50,0.55,0.64), (1,0.94,0.86), (0.76,0.89,1)),
    "daylight": ((0.75,0.78,0.80), (0.8,0.91,1), (1,0.95,0.87), (0.8,0.88,1)),
    "midnight": ((0.015,0.021,0.04), (0.04,0.06,0.10), (0.66,0.82,1), (0.4,0.6,1)),
    "warm": ((0.30,0.21,0.16), (0.48,0.4,0.34), (1,0.76,0.52), (0.95,0.91,1)),
}[cfg["scene"]]
s.world = bpy.data.worlds.new("Sky")
s.world.color = sky
if cfg["floor"] != "none" and back.dot(normal) >= 0:
    pos = centre + normal*(extent(normal)[0] - centre.dot(normal) - diam*0.0001)
    bpy.ops.mesh.primitive_plane_add(size=diam*100, location=pos)
    plane = bpy.context.object
    plane.rotation_euler = normal.to_track_quat("Z", "Y").to_euler()
    plane.data.materials.append(material(floor, 0.17 if cfg["floor"]=="polished" else 0.75, 0))
turn = Quaternion(normal, math.radians(cfg["rotation"]))
for x,y,z,power,size,rgb in [
        (-1.0,1.3,1.0,85,1.35,key), (1.3,0.5,0.9,40,1.1,fill),
        (0.1,1.2,-1.3,100,0.9,fill)]:
    light = add("Softbox", bpy.data.lights.new("Softbox", "AREA"))
    light.location = centre + (turn @ (x*right + y*up + z*back))*diam
    light.rotation_euler = (centre-light.location).to_track_quat("-Z","Y").to_euler()
    light.data.energy = power*diam**2
    light.data.size = size*diam
    light.data.color = rgb
bpy.ops.render.render(write_still=True)
"""
