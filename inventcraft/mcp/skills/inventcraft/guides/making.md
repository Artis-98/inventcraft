# Making: exploded views, manuals, processes, milling

The `+making` tool group (off by default: `--tools +making`) covers what
happens after a design is done.

## Exploded views and steps

An exploded view lives in the assembly: named moves that pull components
apart, each in a **step**. Steps are the order things go together, as an
instruction sheet counts them: step 1 goes on first. A component goes on
in the step of its first move; one with no move is the base. Nothing is
moved for real: placements, constraints and the parts list stay as they
are.

1. `explode(action="auto")` works a view out from the constraints: what is
   constrained to the grounded parts goes on in step 1, what is
   constrained to those in step 2, each pulled out along the face it sits
   on, taking what is fastened to it along (`carried`). Read the answer:
   steps, components and moves with ids.
2. Tidy: `explode(action="edit_move", move=id, distance=..., step=...)`,
   `explode(action="slide", components=[...], direction="+Z",
   distance=120, step=3)` (a distance of 0 just says "goes on in step 3"),
   `explode(action="turn", components=[...], direction="+Z", angle=90)`,
   `explode(action="title", step=1, title="Frame and shelves")`.
   Parts only grounded in place, with no constraints, give auto nothing
   to work from: write the steps with slide and turn instead. A later
   step's move still applies on the earlier pages, so a sub-assembly
   built in steps 3 to 5 and lowered in at step 6 (slide its base part
   with `carry=[the rest]`) is drawn beside its stand until then.
3. `save_document()` the assembly. Drawings and manuals read the saved
   file.

## Drawings and manuals

- `drawing_base_view(exploded="Exploded")` draws an assembly pulled apart
  with dashed trails; `step=n` draws one step as an instruction page does
  (earlier steps in place, that step's parts pulled out with arrows, later
  steps not there). This needs the `+drawing` group.
- `manual(pdf=<path>)` makes the whole picture manual in one call: an A4
  drawing with a parts page (counts, small bought hardware at actual size)
  and a page per step (big number, a box of what goes on, the step with
  trails and arrows), plus the PDF. Open the .icdraw to refine any page.
  For a small assembly, use `manual(layout="single_page", style="pastel", pdf=<path>)`;
  for a bigger one (more than 11 steps or 24 part types), `layout="cards"`.
  For a fun manual (bricks, toys, kids) add `font="Fredoka"`; leave font
  empty for the technical lettering of cabinets, frames and weldments.
  One A4 carries every step, a parts-and-quantity strip per step, and an
  optional inventory. Styles are `classic` (grayscale), `color` (model
  colors), and `pastel` (model colors with tinted step panels). Fills are
  opaque by default. Set `fill_opacity` from 0.0 (lines only) to 1.0
  (opaque). Use the
  booklet layout for more than 11 steps or crowded part callouts.

## How each part is made

`manufacturing()` lists every part with its count, material and process:
Plasma, Plasma + bending, Tube laser, Saw, CNC milling, Lathe, 3D print,
Bought, Weldment or Other. Unset ones are guessed (`guessed: true`, with
`why`). `set_process={"Gas Bottle": "Bought"}` and
`set_material={"Handle Gusset": "Aluminium 6061"}` write into the parts,
as the Bill of Materials does in the app.

## 3D milling

`mill(doc=<part>, operations=[...], side="top", path=<.nc>)` makes
toolpaths for a 3-axis mill and checks them with a material removal
simulation: `deepest_into_part_mm` should be 0. Operations run in order:
`roughing` (level by level, leaving `allowance`), `waterline` (constant
heights on walls steeper than `steep` degrees), `raster` (back and forth,
`stepover` apart). A part needing work from below is a second call with
`side="bottom"`, flipped in the vice between them. G-code origin is the
top of the stock at its lower left corner.
