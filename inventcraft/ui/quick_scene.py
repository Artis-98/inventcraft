"""Temporary OpenCASCADE studio lighting and ground for InventCraft's quick renderer."""
from contextlib import contextmanager
import math

from OCP.Graphic3d import Graphic3d_CLight
from OCP.AIS import AIS_Shape
from OCP.Aspect import Aspect_GradientFillMethod
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
from OCP.Graphic3d import Graphic3d_MaterialAspect, Graphic3d_NameOfMaterial
from OCP.V3d import V3d_AmbientLight, V3d_DirectionalLight
from OCP.gp import gp_Dir, gp_Pln, gp_Pnt

# Sky, horizon, ground, ambient, key and fill (linear RGB).
SCENES = {
    "studio": ((.57, .64, .75), (.93, .95, .99), (.47, .51, .58),
               (.37, .39, .44), (.82, .78, .72), (.29, .33, .39)),
    "daylight": ((.56, .76, .99), (.97, .99, 1), (.73, .78, .83),
                 (.47, .49, .52), (.88, .85, .79), (.27, .33, .42)),
    "midnight": ((.012, .018, .035), (.09, .14, .24), (.045, .066, .11),
                 (.17, .22, .30), (.67, .78, .98), (.14, .21, .35)),
    "warm": ((.41, .32, .25), (.96, .82, .68), (.39, .31, .26),
             (.42, .37, .32), (.97, .77, .52), (.29, .33, .38)),
}


def ground(vp, colour, polished):
    from .viewport import _col
    from OCP.Bnd import Bnd_Box
    top = vp.view_setup().top
    if sum(a*b for a, b in zip(vp.view_direction(), top)) < 0.001:
        return None
    box = Bnd_Box()
    for ais in vp._solids():
        if vp.context.IsDisplayed(ais):
            bounds = ais.BoundingBox()
            if ais.HasTransformation():
                bounds = bounds.Transformed(ais.LocalTransformation())
            box.Add(bounds)
    if box.IsVoid():
        return None
    limits = box.Get()
    span = max(math.dist(limits[:3], limits[3:]), 1.0)
    centre = [(a+b)/2 for a, b in zip(limits[:3], limits[3:])]
    reach = sum(abs(top[i]) * (limits[i+3]-limits[i])/2 for i in range(3))
    origin = [centre[i] - (reach + span * 0.0001) * top[i] for i in range(3)]
    plane = gp_Pln(gp_Pnt(*origin), gp_Dir(*top))
    r = 40 * span
    floor = AIS_Shape(BRepBuilderAPI_MakeFace(plane, -r, r, -r, r).Face())
    mat = Graphic3d_MaterialAspect(Graphic3d_NameOfMaterial.Graphic3d_NOM_PLASTER)
    mat.SetDiffuseColor(_col(colour))
    mat.SetAmbientColor(_col(colour))
    mat.SetSpecularColor(_col((.1, .1, .1) if polished else (.015, .015, .015)))
    mat.SetShininess(.85 if polished else .05)
    floor.SetMaterial(mat)
    floor.SetColor(_col(colour))
    floor.SetDisplayMode(1)
    return floor


@contextmanager
def scene(vp, name, finish, rotation, exposure):
    if name == "current":
        yield
        return
    from .viewport import _col
    sky, horizon, base, ambient, key, fill = SCENES[name]
    angle = math.radians(rotation)
    lights = iter(vp._scene_lights)
    casting = [light.ToCastShadows() for light in vp._scene_lights[1:]]
    floor = None

    def add(light):
        active = next(lights)
        active.SetIntensity(2.0 ** exposure)
        active.SetColor(light.Color())
        if isinstance(light, V3d_DirectionalLight):
            Graphic3d_CLight.SetDirection(active, light.Direction())

    try:
        add(V3d_AmbientLight(_col(ambient)))
        for x, y, z, tint in ((.46, -.88, -.55, key), (-.8, -.3, -.55, fill),
                              (.2, -.6, .82, fill)):
            dx = x * math.cos(angle) - y * math.sin(angle)
            dy = x * math.sin(angle) + y * math.cos(angle)
            add(V3d_DirectionalLight(gp_Dir(dx, dy, z), _col(tint), True))
        for i, light in enumerate(vp._scene_lights[1:]):
            light.SetCastShadows(i == 0)
        vp.view.SetBgGradientColors(_col(sky), _col(horizon),
                                    Aspect_GradientFillMethod.Aspect_GradientFillMethod_Vertical,
                                    False)
        if finish != "none":
            floor = ground(vp, base, finish == "polished")
            if floor is not None:
                vp.context.Display(floor, False)
                vp.context.Deactivate(floor)
                vp.view.ZFitAll()
        yield
    finally:
        if floor is not None:
            vp.context.Remove(floor, False)
            vp.view.ZFitAll()
        for light, value in zip(vp._scene_lights[1:], casting):
            light.SetCastShadows(value)
        vp._setup_lights()
        vp.apply_background()
        vp.redraw()


def soft_render(vp, path, render):
    """Sample a small disc of key-light directions. Keep one running RGB sum."""
    import os
    import tempfile
    import numpy as np
    from PySide6.QtGui import QImage

    light = vp._scene_lights[1]
    normal = gp_Dir(*light.Direction().Coord())
    axis = gp_Dir(0, 0, 1) if abs(normal.Z()) < 0.9 else gp_Dir(1, 0, 0)
    right = normal.Crossed(axis)
    up = right.Crossed(normal)
    samples = 6
    total = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            sample = os.path.join(tmp, "studio.png")
            for i in range(samples):
                angle = i * 2.39996323
                radius = 0.065 * math.sqrt((i + 0.5) / samples)
                direction = gp_Dir(*(n + radius * (r * math.cos(angle) + u * math.sin(angle))
                                     for n, r, u in zip(normal.Coord(), right.Coord(), up.Coord())))
                Graphic3d_CLight.SetDirection(light, direction)
                if not render(sample):
                    return False
                image = QImage(sample).convertToFormat(QImage.Format_RGB32)
                if image.isNull():
                    return False
                pixels = np.frombuffer(image.constBits(), dtype=np.uint8)
                if total is None:
                    total = np.zeros(pixels.size, np.uint16)
                total += pixels
            data = ((total + samples//2) // samples).astype(np.uint8)
            return QImage(data.data, image.width(), image.height(), image.bytesPerLine(),
                          QImage.Format_RGB32).save(path)
    finally:
        Graphic3d_CLight.SetDirection(light, normal)


@contextmanager
def perspective(vp, fov):
    if fov is None:
        yield
        return
    from OCP.Graphic3d import Graphic3d_Camera
    cam = vp.view.Camera()
    saved = Graphic3d_Camera(cam)
    try:
        cam.SetProjectionType(Graphic3d_Camera.Projection_Perspective)
        cam.SetFOVy(fov)
        cam.SetScale(saved.Scale())
        vp.view.ZFitAll()
        yield
    finally:
        cam.Copy(saved)
        vp.redraw()


def relief(source, height, strength, light, target):
    """Bake tangent-space height gradients into the render's colour tile."""
    import numpy as np
    from PySide6.QtGui import QImage
    from PySide6.QtCore import Qt

    def pixels(path):
        image = QImage(path)
        if image.isNull():
            raise ValueError("Unreadable texture: " + path)
        if max(image.width(), image.height()) > 1536:
            image = image.scaled(1536, 1536, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        return image.convertToFormat(QImage.Format_RGBA8888)

    tile = pixels(source)
    raw = np.frombuffer(tile.bits(), np.uint8).reshape(tile.height(), tile.width(), 4)
    if height:
        image = pixels(height).scaled(tile.size(), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
        values = np.frombuffer(image.constBits(), np.uint8).reshape(raw.shape)
    else:
        values = raw
    z = values[:, :, :3].astype(np.float32) @ np.array([.213, .715, .072], np.float32)
    # Wrap at seams. Negative strength inverts recessed and raised detail.
    dx, dy = [(np.roll(z, 1, axis) - np.roll(z, -1, axis)) * (strength / 128)
              for axis in (1, 0)]
    x, y, n = light
    diffuse = (dx*x + dy*y + n) / np.sqrt(1 + dx*dx + dy*dy)
    gain = (0.45 + np.maximum(0, diffuse)) / (0.45 + max(0, n))
    raw[:, :, :3] = np.clip(raw[:, :, :3] * gain[:, :, None], 0, 255)
    if not tile.save(target):
        raise OSError("Unable to write the bump preview")


@contextmanager
def textures(vp, strength, height):
    """Ray tracing ignores polygon offset. Separate coincident planar overlays
    for this picture only. Never move or retessellate the underlying CAD face.
    """
    import os
    import tempfile
    from OCP.BRepAdaptor import BRepAdaptor_Surface
    from OCP.GeomAbs import GeomAbs_Plane
    from OCP.TCollection import TCollection_AsciiString
    from OCP.TopLoc import TopLoc_Location as _location
    from OCP.TopAbs import TopAbs_REVERSED
    from OCP.TopoDS import TopoDS
    from OCP.gp import gp_Trsf, gp_Vec
    from .viewport import _face_extent, _turned_texture

    overlays = [ais for group in getattr(vp, "_textures", {}).values()
                for ais in group if vp.context.IsDisplayed(ais)]
    if not overlays:
        yield
        return
    cam = vp.view.Camera()
    up = cam.Up()
    right = cam.Direction().Crossed(up)
    key = vp._scene_lights[1].Direction().Coord()
    light = gp_Dir(*(-key[0]*x - key[1]*y + key[2]*z for x, y, z in
                     zip(right.Coord(), up.Coord(), cam.Direction().Coord())))
    saved, cache = [], {}
    with tempfile.TemporaryDirectory() as tmp:
        try:
            for ais in overlays:
                face = TopoDS.Face_s(ais.Shape())
                surface = BRepAdaptor_Surface(face)
                if surface.GetType() != GeomAbs_Plane:
                    continue
                axes = surface.Plane().Position()
                normal = axes.Direction()
                if face.Orientation() == TopAbs_REVERSED:
                    normal.Reverse()
                original = ais.TextureFile()
                transform = gp_Trsf()
                transform.SetTranslation(gp_Vec(normal).Multiplied(max(.0001, cam.Scale()*1e-5)))
                old = gp_Trsf().Multiplied(ais.LocalTransformation())
                saved.append((ais, original, old))
                vp.context.SetLocation(ais, _location(old.Multiplied(transform)))
                if strength:
                    lighting = tuple(round(light.Dot(axis), 3) for axis in
                                     (axes.XDirection(), axes.YDirection().Reversed(), normal))
                    custom = _turned_texture(height) if height and _face_extent(face)[1] else height
                    key = (original, custom, lighting)
                    if key not in cache:
                        path = os.path.join(tmp, str(len(cache)) + ".png")
                        relief(original, custom, strength, lighting, path)
                        cache[key] = path
                    ais.SetTextureFileName(TCollection_AsciiString(cache[key]))
                    vp.context.Redisplay(ais, False)
            yield
        finally:
            for ais, original, old in saved:
                vp.context.SetLocation(ais, _location(old))
                if strength:
                    ais.SetTextureFileName(TCollection_AsciiString(original))
                    vp.context.Redisplay(ais, False)
            vp.redraw()
