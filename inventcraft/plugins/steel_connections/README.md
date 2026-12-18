# Structural Steel

Enable **Structural Steel** under Plugins → Manage Plugins. Open the
**Structural Steel** tab and choose **Connections**. Filter by family,
search, or favorite a detail. **New example** builds an editable assembly
in a new folder. It can be opened without this plugin.

## Access layouts

This is one optional plugin. Its registered ID stays `steel_connections`
so existing connection calls and enablement settings keep working.

| Access tool | MCP builder | Inputs and output |
| --- | --- | --- |
| Platform | `steel_connections.platform` | Deck length, depth, height, floor type, optional stairs, guard height and spacing. Includes columns, base plates, knee braces, joists and guardrails. |
| Stairs | `steel_connections.stairs` | Landing height, maximum rise, going and overall width. Rounds the riser count up and divides height evenly. The landing is the last rise. |
| Path railing | `steel_connections.path_rail` | Enter XYZ stations in mm, for example `0,0,0;2400,0,0;2400,1800,900`. Each segment runs along X or Y and may slope in Z. Post pitch is measured in plan. |
| Flooring | `steel_connections.flooring` | Deck dimensions and plate or grating. Grating uses individual bearing and cross bars. |

Open the saved top-level assembly and select **Revise layout** to change
the inputs and build a separate copy. The copy starts from the generator
inputs. Later manual edits stay in the original. For MCP, read the JSON
string `properties(doc=...).properties.InventCraftRecipe`, adjust its
values, preview via plugins plan, then run in a new folder.

**Review saved layout** examines the last saved geometry. It checks
visible components for overlap and isolation, and suggests end treatments
for native Frame Generator members (up to 150). It also checks directly
placed frames. Scans may report partial results. A contact alone does not
establish support. Save edits first. The same report is available through
`plugins(action="command", command="steel_connections.review", doc=...)`
as JSON in said[0].

Layouts are regular grounded assemblies, not Frame Generator skeletons.
Review self-crossing paths, clearances and all connection details.
Section sizes are illustrative. No load or regulatory checks are made.

## Connections

For **Fit to frame**, save a Frame Generator assembly and choose a detail.
Pick the member in the viewport, then Start or End. For a beam joint,
pick the HEB column first and the IPE beam second. Swap order or clear a
pick if necessary. Set dimensions and review the number of holes and
shortening before confirming. Fitting saves the frame files.

| Builder under steel_connections | Styles | Pick existing members |
| --- | --- | --- |
| foot | base, ribbed_base, round_base, cap, round_cap | One |
| railing | square_socket, round_socket, u_shoe, wall_return | One except wall_return |
| node | end_plate, web_fin, seat_angles, haunched, reinforced | Two |
| node | cross_braced, three_way, k_braces, four_braces, beam_splice | Examples |
| brace | corner, twin_corner, chevron, twin_chevron | Examples |
| cleat | fin, double_fin, angle, double_angle, haunch | Examples |
| splice | face_pair, packed_pair, web_covers | Examples |

## MCP workflow

Start with `--tools +frames`. The built-in straight railing tool needs
no plugin. Use millimetres. Replace paths with new absolute folders.

```python
frame_railing(length=3000, height=1100, bays=3, rail_count=1, pickets=2, dry_run=True)
rail = frame_railing(folder="/project/rail", bays=3, pickets=2)
frame_tool(doc=rail["doc"], action="connection_sites", args={"end":"start", "members":rail["ids"]["posts"]})
```

Ask the user to enable Structural Steel in Manage Plugins if absent
from `plugins(action="list")`. Check settings and quantities before writing.

```python
plugins(action="plan", builder="steel_connections.node", values={"style":"four_braces"})
plugins(action="run", builder="steel_connections.node", values={"style":"four_braces"}, folder="/project/node")
args = {"builder":"steel_connections.foot", "members":rail["ids"]["posts"][:1], "values":{"style":"base"}, "end":"start"}
frame_tool(doc=rail["doc"], action="connection_plan", args=args)
# Review the plan before applying
frame_tool(doc=rail["doc"], action="fit_connection", args=args)
assembly_check(doc=rail["doc"])
```

For a paired fit, use `{"builder":"steel_connections.node","members":[1,2],"values":{"style":"end_plate"}}`
with real IDs from the same frame. Check placement in frame coordinates,
assembly hole targets and length_change. The optional offset and roll in
connection_sites apply only to manual placement in the parent assembly.
Use a dedicated frame folder under the saved parent for MCP fitting.

## Scope

* Built-in railing uses one square tube size (30 × 30 × 2 or 40 × 40 × 3),
  with optional pickets in the upper openings. Up to 100 members.
* Fit uses straight, untreated members. Pair fitting requires an upright
  web meeting a column flange at 90 degrees, centred axes, HEB 300/340/400
  and IPE 200/240/300/330. Sloped haunches are standalone examples.
* Connections are placed statically. Review after moving or resizing
  members. Drilling uses assembly cuts. Check manufacturing drawings
  separately from individual member files. Hardware is schematic.
* These are geometric examples. No load capacity, bolt grade, welding,
  anchorage, accessibility or building code checks are performed.
