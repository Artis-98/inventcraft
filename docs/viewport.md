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

Apply a textured appearance such as checker plate. Try a bump strength of
0.5. Leave Height map empty to derive height from texture brightness, or
choose a matching grayscale image with the same tile layout. Light areas
appear raised. Use a negative strength for recessed details or zero to turn
it off. The map applies across the render's visible planar textures, so use
a separate map when those faces share a pattern. The preview bakes key-light
shading into the colour tile. It cannot change silhouettes, cast new shadows
or alter machining geometry. Curved faces retain their usual texture.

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
