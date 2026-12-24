# Assemblies

Start with `assembly_tool(action="overview")`, then suggest with args.component.
With align_bores a clearance hole pairs with one tapped for its screw (`screw`: M8).
Run a candidate's preview, check motion, repeat with dry_run=False, then verify.
Follow resume. bolt_plan before hardware; adopt_mount for grounded bore pairs.

## The loop

1. Build each part with build(), give it a Part Number, a description and
   a material with properties(), and **save_document() it**: an assembly
   places the file as last saved (an unsaved part is refused, and a part
   edited after saving must be saved again).
2. `new_document(type="assembly")`, then place_component(file=...) for
   each part. The first is **grounded** (fixed); later ones start at the
   origin or at `transform` and are free (6 degrees of freedom).
3. constrain() parts to the grounded one. Leave only intended motion.
4. **assembly_check()**: DOF per component, failing or redundant
   constraints, interference (volume and the pair). Then bom(). List the
   overlaps that are meant in `allow`, never a moving part against what it
   clears. Not `complete`? Go on from `next_start` before saying no clash.
5. render_view(style="shaded") shows it in colour; render_view(highlight=[...]) and
   measure() take occurrence references too (measure the gap you meant).

A new part in place: create_component(file=<new .icpart>, on=<face, part
origin plane or "XY">), flush there; then sketch it on XY and save it.

Batch checks with `assembly_check(reviews=["play","order","fasteners","tool_access"])`.
Also available are `thermal` and `tip_over`. Read warnings and check
assumptions about materials and loads even when the verdict passes.

## Occurrence references

`<occurrence>/<reference in that part>`, in the grammar of
ic://guide/references, resolved *in the component's part* (by the roles
of its features, so they survive changes to the part), then taken on the
placed body:

- `Plate:1/Hole1.wall[0]`, `Axle:1/Extrude.end`, `Axle:1/Extrude.side(#e1)`
  (the feature names are the part's own: model_tree on the part lists
  them), `Plate:1/@F:3a7c0e` (a handle from find_geometry on that part
  while it is open).
- `Plate:1/origin.XY` (also XZ, YZ planes; X, Y, Z axes; `origin.point`):
  the part's own origin. A plane's normal is +Z (XY), -Y (XZ), +X (YZ), so
  `mate` flips a part onto it: use `flush` to keep it upright.
- The occurrence is its name, `#7` (its id), or the part's name while one
  occurrence has it. A whole component (`Plate:1`) is for measure() and
  render_view(), not constraints.
- A hole in a part is a cylinder wall: `insert` or `mate` it to a shaft
  wall to make them concentric.

## Constraint kinds

| kind | does |
|---|---|
| `mate` | Faces turned towards each other, axes made collinear. |
| `flush` | Faces turned the same way, lying in one plane. |
| `angle` | A fixed angle between two faces or axes. |
| `tangent` | A round face touching a flat or round one. |
| `insert` | Axes collinear and the two circles a set distance apart. |
| `parallel` | Two faces or axes kept parallel, free to slide apart. |
| `rigid` | Fixed together: nothing between the two moves. |
| `hinge` | Turns round one axis and does nothing else, like a door. |
| `slider` | Slides along one line and does not turn, like a drawer. |
| `cylinder` | Turns and slides along one axis, like a rod in a tube. |
| `planar` | Slides about on a flat face and turns on it, like a plate on a table. |
| `ball` | Turns every way round one point, like a ball in its socket. |

`offset` is mm (or an expression over the assembly's parameters,
set with properties(parameters={...}); `angle` for kind angle).
`flip` reverses the facing (insert, parallel, tangent). Geometry that is
not a plane, cylinder, cone, line or circle (a spline) cannot be used.
There are no joints (revolute, slider): an `insert` or `mate` on two
axes leaves the part free to turn and slide, which is the same freedom.

## Editing

There is no feature tree: **edit_feature(feature="Mate:2", params={"offset":5})**
changes a constraint (offset, angle, flip, kind, a, b), `"Wheel:1"` an
occurrence (transform, grounded, visible, transparent, model_state); suppress,
rename and delete work on both (deleting an occurrence needs
delete_dependents while constraints use it). properties() sets the
assembly's parameters. Every change is atomic and one undo step; a
constraint nothing can satisfy is refused (`CONSTRAINT_FAILED`) and the
assembly stays as it was.

## Reading the checks

- DOF 0 and `fully_constrained` = every free part is held. A part that
  only slides along an axle is 1 or 2: constrain it, or accept it.
- `redundant` constraints repeat others (consistent, but pointless).
- Touching faces are not interference; overlapping volume is.
- bom(): `flat` counts every part through sub-assemblies, `structured`
  keeps them under their sub-assembly; mass is grams from volume and the
  material's density, so set materials first.
