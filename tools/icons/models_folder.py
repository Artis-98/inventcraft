# The library's folders as 3D renders (0.6.0), run inside render3d.py after
# the other model files, so its helpers (box_object, place, material, MATS,
# model) are to hand.
#
# A file folder standing up, a little turned: its back with the tab, a
# sheet showing over the front, and the front leaning open towards you.
# Three colourings were rendered to choose from; steel blue was picked
# (2026-12-10) and is "folder", the library's folders.


def _folder(colour, tint):
    """A folder in ``colour``, its inside a shade ``tint``."""
    outer = material("Folder", colour, metallic=0.05, roughness=0.55,
                     coat=0.3)
    inner = material("Folder inside", tint, metallic=0.05, roughness=0.6)
    paper = material("Paper", "#f4f6f8", roughness=0.7)
    MATS["folder_outer"], MATS["folder_inner"] = outer, inner
    MATS["paper"] = paper
    parts = []
    # the back, with its tab along the top on the left
    parts.append(box_object("Back", 2.3, 0.08, 1.6, (0, -0.16, 0),
                            mat="folder_inner", bevel=0.03))
    parts.append(box_object("Tab", 0.85, 0.08, 0.24, (-0.62, -0.16, 1.55),
                            mat="folder_inner", bevel=0.03))
    # two sheets in it, showing over the front
    parts.append(box_object("Sheet", 2.0, 0.03, 1.5, (0.04, -0.08, 0.12),
                            mat="paper", bevel=0.0))
    parts.append(box_object("Sheet 2", 1.9, 0.03, 1.42, (-0.06, -0.03, 0.2),
                            mat="paper", bevel=0.0))
    # the front, hinged at the bottom, leaning open towards the viewer
    front = box_object("Front", 2.3, 0.08, 1.32, (0, 0.0, 0),
                       mat="folder_outer", bevel=0.03)
    front.data.transform(Matrix.Translation((0, 0.04, 0)))
    place(front, (0, 0.0, 0.0), (-14, 0, 0))
    parts.append(front)
    # the whole folder turned to face the three quarter view a little
    # more from the front than the side
    for ob in parts:
        ob.location = Matrix.Rotation(math.radians(-38), 4, "Z") \
            @ ob.location
        ob.rotation_euler.z += math.radians(-38)


@model("folder_manila")
def _folder_manila():
    _folder("#d9a43a", "#c08a26")


@model("folder_steel")
def _folder_steel():
    _folder("#6f97cf", "#5a7fb6")


@model("folder")
def _folder_icon():
    _folder("#6f97cf", "#5a7fb6")


@model("folder_navy")
def _folder_navy():
    _folder("#3a5a96", "#2c4677")
