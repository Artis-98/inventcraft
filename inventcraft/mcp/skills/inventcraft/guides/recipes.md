# Recipes

Plans that have worked, step by step. Real features every time: a sketch
and an extrude a person can edit, never a raw script for what an op does.
Give every feature a `why`.

## Every recipe ends the same way

1. self_check(): every check that applies, findings or a pass.
2. render_view() iso and the view that shows the change; read `looking`
   and the X/Y/Z marker before judging up, front or left.
3. A finding or a picture that looks wrong: fix that one feature with a
   one-op build or edit_feature, and go back to 1. Never stack fixes.
4. Change a main parameter 30 % and back: still builds, still passes.

## Bracket (L, with holes and a gusset)

Parameters first (thickness, legs, hole size and pitch). Sketch the L
profile on a side plane, extrude its width. Holes with the hole op from
sketch points, sized for the screw (clearance, or 2.85 mm for an M3
thread-forming screw in plastic). A gusset as a triangle sketch on the
middle plane, extruded symmetric. Fillet the inside corner last.

## Electronics enclosure (box and lid)

Import the board (a .kicad_pcb comes in with its outline and holes) or
place its STEP with simplify=true. Box: rectangle round the board plus
clearance, extrude, shell open at the top, wall from a parameter.
Standoffs: circles on the board's hole centres, extruded from the floor,
with a hole for the insert. Lid: a new part sized from the box's
parameters, with a lip 0.3 mm inside the wall. Cut-outs for connectors
from the board's own geometry. Check: assemble box, board and lid, then
self_check for clashes.

## Made for a machine, printed or shared

- `inspect(analysis={"kind":"make","process":"milling"})` (moulding, laser,
  plasma, waterjet, print): which faces stop it, before the drawing.
- `inspect(analysis={"kind":"stackup","links":[...],"low":0.1})`: what a
  gap can come out as, and which size to tighten.
- `inspect(printer="all")` on an assembly: every printed part spread over
  the printers, with plates, hours and grams.
- `export(path=folder, publish={"tags":[...]}, about="...")`: files,
  pictures and text for a model site. `export(path="....html")`: a page of
  the whole project folder.

## Change a face someone points at

`get_selection()` says `driven_by`. `{"op":"press_pull","face":ref,"by":5}`
changes that size (to: the size itself), and pushes the face with a Direct
Edit only when nothing drives it, as on a STEP body.

## Bent tube, strap or wire on a path

`sketch3d` for the path (points by numbers, equations, or a helix), then a
sweep. Flat first: extrude straight, then `bend_part`, or `twist`. Holes or
dimples over a curved wall: `face_pattern`.

## Shapes a sketch cannot sweep

Skin first, then close it: `extrude` (revolve, sweep, loft) with
`operation: "surface"`, `surface_patch` over each opening, `surface_stitch`
for the solid; the build's `surfaces` lists names and open edges. Or
`surface_sculpt` into a solid, `surface_thicken` to a sheet.

## Bearing housing

Bore = bearing outside diameter plus the press allowance for the process
(printed: about +0.15). A shoulder behind it that only meets the outer
ring (outer ring diameter minus 2 to 4 mm), a lead-in chamfer at the
mouth. Two bearings side by side when the shaft is long or loaded.

## Two part spool on a stand (proven: Pallet Filament Spool v2)

Each half one revolve of its half profile (flange, core, hub), axis Z.
Join them with a sleeve 30 mm or more deep, lugs in blind L grooves (a
twist of 30 degrees), and spring tongues with a nub in a pocket for the
click. Bearings in the hubs, hex axles that drop into open V slots in
flat side plates, rails through slots in the plates, bolted with nuts in
pockets. Place it all with `assemble`, then the exploded view and the
manual (ic://guide/making).

## Welded frame

A skeleton part with the layout lines (ic://guide/skeleton), members on
them from the profile library (ic://guide/frames), mitres at the
corners, then the cut list. Base plates as sheet parts welded on.

Other guides: ic://guide/workflow, ic://guide/sketches, ic://guide/references, ic://guide/units, ic://guide/requirements, ic://guide/scripts, ic://guide/sheet-metal, ic://guide/frames, ic://guide/skeleton, ic://guide/assemblies, ic://guide/drawings, ic://guide/plugins, ic://guide/making, ic://guide/simulation, ic://guide/studio, ic://guide/model-states, ic://guide/part-families, ic://guide/branches, ic://guide/explore, ic://guide/import, ic://guide/safety, ic://guide/errors.
