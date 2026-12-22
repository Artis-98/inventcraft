"""Camera controls for the active model tab. No geometry edits or tab switching."""
from ..bridge.errors import BridgeError
from ..bridge.render import view_direction


def _workspace():
    from ..core import prefs, workspaces
    mine = prefs.prefs()
    return workspaces.current(mine.workspace, mine.workspaces_own)


def control(window, entry, action="state", view=None, up=None, lighting=None,
            style=None, orthographic=None, shadows=None, capture=False, clean=True, quick=None, fov=None,
            workspace=None, separate=None):
    vp = window.viewport
    tab = window.session.active
    if (not tab or tab.document is not entry.document or window.in_cam
            or window.in_drawing or vp.plane_mode or not vp.camera_state()):
        raise BridgeError("BAD_VIEW", "Use the active model tab outside sketch mode")
    if action not in ("state", "apply", "previous", "next", "home", "fit",
                      "zoom_selected", "look_at"):
        raise BridgeError("BAD_VIEW", "Unknown viewport command")
    if action != "apply" and any(v is not None for v in (
            view, up, lighting, style, orthographic, shadows, fov, separate)):
        raise BridgeError("BAD_VALUE", "Use action=apply to change camera or appearance")
    from ..core import prefs, workspaces
    names = workspaces.names(prefs.prefs().workspaces_own)
    if workspace is not None:
        found = next((n for n in names
                      if n.lower() == str(workspace).strip().lower()), None)
        if found is None:
            raise BridgeError("BAD_VALUE", "Unknown workspace. Use "
                              + ", ".join(names))
        window.set_trade(found)
    if lighting not in (None, "default", "soft", "contrast"):
        raise BridgeError("BAD_VALUE", "Unknown lighting style")
    if separate is not None:
        from ..core import separate as apart
        try:
            separate = apart.check(separate)
        except ValueError as exc:
            raise BridgeError("BAD_VALUE", str(exc))
    if style not in (None, "shaded", "shaded_edges", "wireframe", "xray", "realistic"):
        raise BridgeError("BAD_VALUE", "Unknown visual style")
    if any(v is not None and type(v) is not bool for v in (orthographic, shadows)):
        raise BridgeError("BAD_VALUE", "orthographic and shadows must be booleans")
    if up is not None and view is None:
        raise BridgeError("BAD_VIEW", "Supply a view with up")

    def valid_fov(value):
        return value is None or (type(value) in (float, int) and 10 <= value <= 100)

    if not valid_fov(fov) or (fov is not None and orthographic is True):
        raise BridgeError("BAD_VALUE", "Use a perspective vertical FOV between 10 and 100 degrees")
    if quick is not None:
        from .quick_scene import SCENES
        allowed = {"scene", "floor", "rotation", "exposure", "edges", "reflections",
                   "shadows", "white", "smooth", "soft_shadows", "width", "height", "bump", "fov"}
        if (not isinstance(quick, dict) or set(quick) - allowed
                or quick.get("scene", "current") not in ("current", *SCENES)
                or quick.get("floor", "none") not in ("none", "matte", "polished")
                or not valid_fov(quick.get("fov"))
                or any(type(quick[k]) is not int or not 128 <= quick[k] <= 2000
                       for k in ("width", "height") if k in quick)
                or any(type(quick[k]) not in (int, float) or not abs(quick[k]) <= bound
                       for k, bound in (("rotation", 360), ("exposure", 3), ("bump", 2)) if k in quick)
                or any(type(quick[k]) is not bool for k in
                       ("edges", "reflections", "shadows", "white", "smooth", "soft_shadows") if k in quick)):
            raise BridgeError("BAD_VALUE", "Invalid quick render settings")
    if action == "apply":
        frame = view_direction(view, vp.view_setup(), up) if view is not None else None
        vp.finish_animation()
        window._remember_view()
        if fov is not None:
            window.set_view_fov(fov)
        elif orthographic is not None:
            window.ortho_btn.setChecked(orthographic)
        if lighting is not None:
            window._lighting(lighting)
        if shadows is not None:
            window.shadow_btn.setChecked(shadows)
        if separate is not None:
            window.set_separate_colours(separate)
        if style is not None:
            window.set_visual_style(style)
        if frame:
            vp.aim(*frame)
    elif action != "state":
        if action == "look_at":
            from ..core.features import plane_from_face
            faces = vp.selected_faces()
            if not faces or plane_from_face(faces[0]) is None:
                raise BridgeError("BAD_VIEW", "Select a planar face first")
        if not window.navigate_view(action):
            raise BridgeError("BAD_VIEW", "Unavailable in this view: " + action)
        vp.finish_animation()
    eye, centre, vertical, scale, ortho = vp.camera_state()
    result = dict(doc=entry.handle, revision=entry.revision, eye=eye, centre=centre,
                  direction=[-x for x in vp.view_direction()], up=vertical, scale=scale,
                  orthographic=ortho, fov=vp.view.Camera().FOVy(), lighting=vp.lighting, style=vp.display_mode,
                  shadows=vp.object_shadows, workspace=_workspace(), workspaces=names, section=window.section_btn.isChecked())
    if capture or quick is not None:
        import base64
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "model.png"
            if quick is not None:
                ok = vp.render_image(str(image), **quick)
                result["quick"] = quick
            else:
                ok = vp.grab_image(str(image), clean=clean)
            if not ok:
                raise BridgeError("RENDER_FAILED", "Could not capture viewport")
            result["png_base64"] = base64.b64encode(image.read_bytes()).decode("ascii")
    return result
