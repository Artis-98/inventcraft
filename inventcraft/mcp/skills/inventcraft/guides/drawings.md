# Drawings

An `.icdraw` references a saved model and caches projected lines for offline
printing. drawing_render() and drawing_export() refresh changed views.
Start the server with `--tools +drawing` to enable these tools.

## Quick layouts

Plan with `drawing_package(source=path, dry_run=True)`. For manufacturing run
`manufacturing_preflight(source=path, preview=True)` and inspect findings.
For staged STEP, drawings, flats, native copies and CSVs pass manufacturing=True,
expected_review from preflight, the same limits and equipment and a new folder
to drawing_package. Check Review.csv and manifest.json before release.
`drawing_layout(source="d1", layout="part", isometric=True)` creates
three aligned views, a corner iso, base annotations and side depth.
By default it ranks directions by end-on bore candidates then projected
box area. Inspect the same ranking and bore axes before drawing with
`inspect(analysis={"kind":"view_plan"})`. Concave fillets can also
appear. Set `preview=True` to include a picture. To force a top view,
set `front="top"` to look down the bores.
`layout="assembly"` makes an iso with a live parts list and balloons.
Use `annotate=False` for a bare layout or `standard="ANSI"` for third angle.
Use the returned doc for self_check and drawing_render. Check warnings,
legibility, depth, holes, tolerances and missing dimensions before saving.
An error after creation includes the partial drawing handle and completed
steps. Continue there with the individual tools below.

## The loop

1. Build the part, set its Part Number, description and material with
   properties(), and save_document() it. A drawing cannot show an unsaved
   part, and a part edited after saving must be saved again.
2. `drawing_create(source=<path or handle>, size="A3")`. It answers with
   the sheet's frame and title block rectangle, in sheet mm from the
   bottom left. `props={"Title":..., "Author":...}` fills the title block.
3. `drawing_base_view(orientation="front")`: the largest standard scale at
   which it, a view beside it and one below it fit clear of the title
   block, placed top left. Its answer has `box_mm` and `extent_mm`.
4. `drawing_projected_view(parent="View1", shows="top")` (below the base),
   `place="right"` (beside it) and `shows="iso"` for the corner. `place` says
   where it stands; `shows` says which view you want and the standard decides
   where it goes (ISO, first angle: the view of the left side stands on the
   RIGHT of the base). Read the answer's `looks`.
5. `drawing_section_view(parent=..., cut={"direction":"vertical","at":0})`,
   `drawing_detail_view(parent=..., centre=[x, y], radius=r)`.
6. `drawing_dimension(view=..., kind="overall")` (width and height), kind
   `diameter` for every round hole (`4x` for equal ones), `linear` between
   two points. `drawing_note(kind="hole_notes")` and `"centre_marks"` are
   automatic; a tapped Hole reads `M8x1.25 DEPTH 12 (Ø6.8 DEPTH 16)`, from
   its size and `thread_depth`. For an assembly: `drawing_parts_list(balloons=true)`.
   `drawing_tool(action=...)` has the rest: auto_dimension, hole_table,
   bend_table, weld_symbols, symbol, revision, table, own_symbol, sheet,
   size_unit, dimension_style, break, crop, auxiliary, check_layout, gdt_check.
   `drawing_image(file=<absolute .png/.jpg>, at=[x, y], width=mm)` puts a logo on.
7. **drawing_render()** and look at it; model_tree() has every view's
   position and size as numbers, and warns of overlaps and overflow.
8. save_document(path=...) writes the .icdraw;
   `drawing_export(path=...pdf)` or `.dxf`, `.dwg` (AutoCAD 2000 DWG,
   written by InventCraft, nothing to install), `.svg`, `.png`.

## Coordinates (all mm)

- On the **sheet**: a view's `at` is its centre from the bottom left corner.
- In a **view**: model mm at 1:1 whatever the scale, x right, y up, the
  origin the middle of the view's box. A point near a model corner snaps
  to it, and the dimension then follows the model.
- Sheets: A4 (297 x 210), A3 (420 x 297), A2 (594 x 420), A1 (841 x 594), A0 (1189 x 841), Letter (279.4 x 215.9), Legal (355.6 x 215.9), Tabloid (431.8 x 279.4), ANSI C (558.8 x 431.8), ANSI D (863.6 x 558.8), ANSI E (1117.6 x 863.6). Scales: 10:1, 5:1, 2:1, 1:1, 1:2, 1:5, 1:10, 1:20, 1:50, 1:100.

## Editing

Every call is atomic (a view that cannot be drawn is `VIEW_FAILED` and the
drawing is as it was) and one undo step in either host. Views are
named (`View1`, `Section1`), annotations and parts lists by `#id`
(model_tree() lists them): `edit_feature(feature="View2",
params={"x": 150, "y": 90, "scale": "1:2"})` moves or rescales it (what
stands on it moves too), `delete=true` removes it (`delete_dependents`
when views come from it), and `properties(props={"Revision": "B"})`
changes the title block's fields. A `dry_run` shows what would happen.

## Know

- Dimensions anchored to missing vertices or circles stay on the drawing
  in red and appear as `sick` in model_tree().
- A drawing shows the part as saved, in the state it was saved in
  (ic://guide/model-states): save the part in the state you want drawn.
- `drawing_tool(action="size_unit", args={"unit":"in"})` or "mm" switches sheet text.
  `model_tree()` gives `size_unit`, `value_mm` and `value_deg`. Check typed notes.
- Millimetres with inches, tolerances and sizes to be inspected:
  `dimension_style` for all, edit_feature() for one. `table`, `own_symbol`.
