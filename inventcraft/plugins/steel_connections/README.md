# Steel Connections

Enable **Steel Connections** under Plugins → Manage Plugins. Open the
**Steel Connections** tab and choose **Connections**. Filter by family,
search, or favorite a detail. **New example** builds an editable assembly
in a new folder. It can be opened without this plugin.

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

Ask the user to enable Steel Connections in Manage Plugins if absent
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
