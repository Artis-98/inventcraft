# Brick Lighthouse

A 36 piece lighthouse made with the BrickBuilder plugin (by Strutter_),
start to finish by an AI agent over InventCraft's MCP server. Nobody
touched the app: one idea in, an editable model, a printed manual and
STEP files out.

<img src="../../docs/readme/brick-lighthouse.jpg" alt="The brick lighthouse in InventCraft" width="420">

## What the agent was asked

> Make a small brick lighthouse on a sea plate: a striped red and white
> tower, a gallery, a yellow lantern and a red roof. Give it build steps,
> a fun manual for a kid, and STEP files I can print.

## What it did, tool by tool

1. **Layout.** It worked out the pieces itself: an 8x8 sea plate, a
   hollow 4x4 tower of six courses with the joints staggered, a 6x6
   gallery plate, four round bricks in two courses for the lantern and a
   4x4 plate with a 2x2 brick for the roof. That is the
   `Brick Lighthouse layout.json` here: one record per piece with its
   kind, size in studs, position in mm and colour.
2. **`plugins`** with `action="run"` and the builder
   `brick_builder.catalog_set` turned the layout into 13 part files (one
   per kind and colour, named like `Red Brick 4x1`) and the assembly.
3. **`explode`** made the build steps: each group of pieces slides down
   onto the model in its own step, with a title.
4. **`manual`** with `layout="single_page"`, `style="pastel"` and
   `font="Fredoka"` drew
   the instructions: all 7 steps on coloured cards, the finished model
   and the parts with counts, on one page. That is
   `Brick Lighthouse manual.pdf`.
5. **`export`** wrote a STEP file for the whole model and one for each
   part, ready to slice and print.

Everything stays editable: open `Brick Lighthouse.icasm`, change a part,
add a step in the exploded view or make the manual again in another
style.

## Try it with your own agent

Turn on BrickBuilder in **Plugins > Manage Plugins**, connect your agent
as described in [docs/MCP.md](../../docs/MCP.md) and ask for a model in
plain words. The other two brick examples,
[Tiny Brick House](../tiny-brick-house) and the 3,518 piece
[Orbital Survey Ship](../orbital-survey-ship), were made the same way;
their layouts are in [brick-layouts](../brick-layouts).
