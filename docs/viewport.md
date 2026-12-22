# View controls and rendering

## Navigate a model

Use the View ribbon or press F5 for the previous view, Shift+F5 for the next,
F6 for Home, End for Zoom Selected or Page Up for Look At. Select a planar
face for Look At. Each open model has its own view history.

Right-click **Perspective** to set vertical field of view (10–100 degrees).
A low value flattens perspective. A wide angle emphasizes nearby features
and can crop them. Changing FOV preserves the scale at the target. Fit again
if needed. The angle lasts for the open tab.

When starting a sketch, **Perform Minimum Rotation** keeps the nearer side
and chooses the closest quarter turn. Choose **Align with Local Coordinate
System** in the sketch preferences for fixed local axes.

## Render a picture

Open **View → Render → InventCraft Quick Render**. Choose Studio and Matte
for a product shot. Rotate the light and adjust exposure in EV. Current
keeps your existing lighting. A white background overrides the gradient.
Ground is hidden when looking from underneath. For reflections on a polished
ground, check Reflections. A vertical FOV override changes only the picture.
Set it back to **As viewed** to use the viewport camera.

Smooth edges renders twice the width and height before reduction on outputs
up to 2.2 megapixels and 2048 pixels per side. Soft shadows blend six key
light directions in a preset scene. Keep them off while adjusting a shot.

### Texture relief

Every shipped appearance has a relief of its own: orange peel on paint, grain
on wood, the roll marks of bare steel. It shows in the shaded view and in Quick
Render, on flat and curved faces. It cannot change silhouettes or alter
machining geometry.

**View → Appearance → Adjust** changes the appearance of what is picked, with
the model updating as you go: the picture's size, rotation and position, and
the bump's own image, amount, scale and rotation. Cancel puts it back, Reset
goes back to the shipped values.

In Render, **Bump strength** stands at "As adjusted". Any other value applies
to every texture, for that picture only; negative reverses the relief. A
**Height map** replaces every relief map the same way: light areas are raised.

### Optional Blender Cycles

Install Blender separately to enable the second tab. Render in Blender runs
a local background job and loads its PNG. It refits the visible model with
the current viewing direction, component colours, roughness and metallic
finish. It does not transfer texture maps, per-face colours, section cuts
or temporary exploded positions. The lens setting is in millimetres and
applies in perspective. A vertical FOV overrides the lens and selects
perspective. A transparent background retains the ground unless
Floor is None. Cancel Render stops the job.

Agents can use the [viewport MCP group](MCP.md#cameras-and-quick-renders).

## Studio: animate an assembly

Agents write, look at and film the same animations with the
[studio tool](MCP.md#animate-an-assembly).

**Environments → Studio** opens the Studio tab and the Animation Timeline.
The assembly itself never moves: Finish Studio, and everything is where it was.
Animations are kept in the assembly's file.

| Command | Animates |
| --- | --- |
| Components | Components slid along, or turned about, an axis |
| Fade | How solid components look, in percent |
| Constraints | A constraint from one value to another, within its limits; whatever hangs on it, joints included, moves along. Right-click a constraint in the tree for Animate Constraint |
| Parameters | One of the assembly's parameters |
| Exploded View | An exploded view, from together (0 %) to apart (100 %) |
| Camera | To another view, or a turntable |

Each dialog asks where to start ("From previous" goes on from the move before
it), where to end, and when. **Apply** adds the move and goes on to the next
one. The Acceleration tab chooses a smooth start and stop or constant speed.
An angle may go past 360.

On the timeline, drag a bar to move it and a key to change when it starts or
ends; they catch on other keys, and Ctrl lets go. Double-click a bar to edit it,
or an empty spot on a row to add the next move, done by then. Right-click for
Copy, Mirror (back the way it came) and Delete. Space plays, Home and End go to
the ends, the arrow keys go a picture at a time, Ctrl and the wheel zoom.

**Render Animation** writes an MP4, or a PNG for each picture, up to 4K, ray
traced or as shaded in the window.
