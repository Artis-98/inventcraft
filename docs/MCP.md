# InventCraft MCP server: user guide

Lets an AI agent (Claude Code, Claude Desktop, Cursor, OpenCode, any MCP
client) design parts, assemblies and drawings in InventCraft. What the agent
builds lands in the part's feature tree as ordinary features that you can open
and edit. This page is for using it.

What it covers: the full feature tree, constrained sketches, review tools
(`diff`, `snapshot`, `branch`), geometry references that survive edits,
measuring, requirements stored in the part, scripts and code features,
assemblies (place, constrain, check, bill of materials), model states, drawings,
sheet metal flats, frames and top-down skeletons, `evaluate` and `optimise`
(variants on the worker pool, the lightest design that clears the
requirements), and `recognize` and `parametrize` (a STEP import read back
into an editable tree). Everything is made headless, or in the running app
(below), where the agent also sees what you have selected and hears about
your edits.

Contents: [Install](#install) · [Connect a client](#connect-a-client) ·
[Check it works](#check-it-works) · [Drive the running app](#drive-the-running-app) ·
[Tool groups](#tool-groups) · [Safety model](#safety-model) · [Tools](#tools) ·
[Guidance for the agent](#guidance-for-the-agent) ·
[Things to know](#things-to-know) · [Tests](#tests) ·
[Benchmarking agents (Tier 2)](#benchmarking-agents-tier-2) ·
[HTTP transport](#http-transport)

## What an agent built with it

An A320-class twin-jet airliner at 1:30: 54 components from 41 parts, made only
through this server's tools (`build_project`, `render_view`, `assembly_check`),
with every clash checked and the flaps and landing gear tested through their
motion. The files are in the project's `scratch/a320-mcp` folder with a design
note; the pictures below came from `render_view`.

![Three-quarter view](mcp/airliner-three-quarter.png)
![From above](mcp/airliner-above-side.png)
![Wing, gear and engine](mcp/airliner-high-angle.png)
![Wing structure, spars and ribs](mcp/airliner-structure.png)


## Install

[Quick start for desktop agents](agent-quickstart.md) covers installation,
direct part jobs and project setup. The default host is now headless.
Existing users who want automatic desktop pairing must add `--host auto`.

From source: a Python 3.14 virtual environment with the project's
requirements (`cadquery-ocp`, `PySide6`, `numpy`) plus the `mcp` SDK.
Nothing else is needed: the server starts a windowless copy of InventCraft
(the *host*) on the first call. An installed build runs the same server as
`InventCraft.exe --mcp`.

Optionally install the Claude Code skill, the guides as files an agent
loads (see [Guidance for the agent](#guidance-for-the-agent)).

## Connect a client

**Claude Code.** Register the server once:

```bash
claude mcp add inventcraft -- <checkout>/.venv/bin/python -m inventcraft.mcp
```

On Windows the interpreter is `<checkout>\.venv\Scripts\python.exe`. Or copy
[examples/mcp/mcp.json](../examples/mcp/mcp.json) to `.mcp.json` and set the
paths. Add `"--tools", "all"` to `args` for the opt-in groups, `"--allow-dir",
"D:\Parts"` for a folder outside the project.

**Other clients** (Claude Desktop, Cursor, any `mcpServers` config): the same
`command` and `args`. A client that is not started in the project folder must
say where files may go: the client's *roots*, or `--allow-dir` (see
[Safety model](#safety-model)).

**OpenCode.** Use [project setup](agent-quickstart.md) or the [examples](../examples/mcp/README.md).

**Installed build.** `InventCraft.exe --mcp [options]` takes the same
options.

If the geometry kernel crashes, only the host goes down. The server reports
`HOST_LOST`, and the next call starts a fresh host. Saved files are safe, but
unsaved documents in that host are lost.

## Check it works

```bash
python -m inventcraft.mcp --selftest
InventCraft.exe --mcp --selftest
```

It starts the server the way a client would, in a temporary folder: lists
the tools, makes a part, builds a plate with a hole, inspects it, renders it,
saves it, opens it again, and checks that a path outside the allowed folders
is refused. It prints one line per step with its time, then `PASS` or
`FAIL`, and exits 0 or 1 (about four seconds when it passes):

```
  start server and handshake                             1.54 s
  list tools (31)                                        0.02 s
  ...
PASS  inventcraft-mcp selftest: 9 steps, 3.6 s
```

Then ask the agent to call `status`.

## Drive the running app

Off by default. To let an agent edit what is open in InventCraft:

1. In InventCraft: Preferences > AI > tick **Allow agents**. A status-bar
   label says "Agents: allowed". The app writes `bridge.json` (a secret
   and the pipe's name) to its config folder, `%APPDATA%\IITEG\InventCraft`;
   only your user can read it, and it is deleted when you untick the box
   or close the app. Each time it is switched on the secret is new.
2. Run the server with `--host gui` or `--host auto`. It finds the file and pairs by itself. The
   `status` tool then shows `gui_host.connected`, and the app's documents
   have handles `g1`, `g2`... (headless ones `d1`...).

`--host auto|headless|gui` (an argument of `python -m inventcraft.mcp`) says
where NEW documents are made: `auto` in the app when it is connected,
else headless; `gui` only in the app (an error if it is not there);
`headless` never in the app. A document that is open in the app is
always edited through its `g` handle.

What you see and can do:
- Every `build`, `edit_feature`, `properties`, `requirements` or snapshot
  restore is **one undo step**: Ctrl+Z takes the whole agent change back.
- A copy of the document is saved first, in `agent-autosave\` beside
  `bridge.json` (the last five per document).
- While a request runs or waits the status bar shows **Agent working**
  with a **Stop** button: it drops what is queued and ends a running build
  at its next step, rolled back. The window ignores clicks meanwhile.
- The app never runs agent code. `run_script` runs in a separate process
  and arrives as build ops. A `code` op shows you its source and runs only
  if you click Allow (once per source, this session).
- An agent is refused (`USER_BUSY`) while you are in a sketch or a feature
  dialog on that document, and cannot close your documents. If you edit a
  document its revision moves, so an agent working from an older read is
  refused (`STALE_REVISION`), with `changes` saying which features were
  added, removed or edited and which parameters changed, and must read it
  again.
- **A document open in the app is edited in the app.** Naming it by its
  path (`doc`) or opening its path again gives the same `g` handle, never
  a second copy; a headless host refuses to save or export over a file the
  app has open (`FILE_OPEN_IN_APP`).
- **"Fillet this."** `get_selection` returns what you have picked as
  references the agent can pass straight to `build`. Faces and edges are
  named by what made them (`Extrude.end`,
  `Extrude.end.edge(side(#e3))`), so they keep working when the model
  changes; anything else is an `@F`/`@E` handle. Features picked in the
  tree, sketch entities and points while you sketch, and assembly
  occurrences come back too. Only the document the app shows has a
  selection, and `status` carries a count of it.
- **Subscriptions.** `ic://selection`, `ic://documents` and
  `ic://doc/{id}/tree` (and `.../parameters`) send
  `notifications/resources/updated` when you change the selection, open or
  close a document or edit a tree (an agent's own changes are not told
  back to it). Bursts are one notification. Both protocol eras are served:
  `resources/subscribe` and the newer `subscriptions/listen`.

## Tool groups

`--tools` chooses the optional groups: comma separated `default`, `all`,
`none`, `+group` and `-group`. Call `status(capabilities=true)` for live group membership and workflow suggestions:

| Group | On by default | Tools |
|---|---|---|
| (core) | yes | `status`, `plugins`, `self_check`, `new_document`, `open_document`, `save_document`, `close_document`, `export`, `get_selection`, `model_tree`, `properties`, `inspect`, `render_view`, `build`, `edit_feature`, `read_ir`, `sketch_status`, `part_assist`, `diff`, `snapshot`, `branch`, `model_states`, `find_geometry`, `measure`, `requirements`, `evaluate`, `optimise`, `recognize`, `parametrize`, `simulate`, `run_script` |
| `assembly` | yes | `place_component`, `create_component`, `constrain`, `assembly_check`, `assemble`, `assembly_tool`, `build_project`, `bom` |
| `drawing` | no | `drawing_package`, `drawing_layout`, `drawing_tool`, `model_annotation`, `drawing_create`, `drawing_base_view`, `drawing_projected_view`, `drawing_section_view`, `drawing_detail_view`, `drawing_dimension`, `drawing_note`, `drawing_image`, `drawing_parts_list`, `drawing_render`, `drawing_export` |
| `sheetmetal` | no | `sheet_rules`, `flat_pattern`, `sheet_check`, `sheet_tool` |
| `frames` | no | `frame_profiles`, `frame_railing`, `frame_insert`, `frame_treat`, `cut_list`, `frame_tool` |
| `making` | no | `exploded_views`, `explode`, `studio`, `appearances`, `manual`, `manufacturing`, `pack_and_go`, `mill`, `library`, `cam_sheet` |
| `rules` | no | `rules` |
| `skeleton` | no | `skeleton_params`, `derive_part`, `skeleton_set` |
| `viewport` | no | `viewport_control`, `render_views`, `studio_render` |

`--tools default,-assembly` leaves the assembly tools out (documents of
type assembly still open and read); `--tools +drawing` adds a group; `--tools
all` is every group. `branch` and `model_states` are in no group.
Keeping the surface small is a benchmark result, not a taste.

### Understand open projects and preview a new build

Call `status(project=true, capabilities=true)` to see the available tool groups
and a map of open documents. Each row lists the document revision, modified flag,
direct assembly or drawing references and `affects` (open direct and indirect
consumers). Repeated active occurrences share a reference with a quantity.
Drawing rows include view names already flagged stale. The map uses recorded
paths and flags. It does not open files, refresh projections or search closed
projects. Save and rebuild affected documents before exporting.

For a new project with native build ops, put every output in the same **new**
directory under an existing parent. For example, with an allowed project root
and a list of parts whose absolute filenames are in its Kit subdirectory:

```python
options = dict(parts=parts, assembly="/project/Kit/Kit.icasm",
               atomic=True, check_clashes=True)
plan = build_project(**options, dry_run=True)
# Review the part dimensions, volumes, placement count and interference first.
if plan["ok"]:
    result = build_project(**options, plan_id=plan["plan_id"])
```

The preview runs in a temporary sibling folder in a separate workspace.
Publication rebuilds the plan and checks the inputs and reported geometry
metrics against the preview. Changed plans require another preview. On success
a directory rename publishes the project. Open the saved files explicitly.
A failed or cancelled build leaves the destination unpublished. Optional
`check_clashes` requires a complete assembly check with no unexpected overlap
above the check threshold. It does not certify fit.

This mode excludes overwrites, reuse of existing parts, scripts, imports and
sketch images. Existing projects still use the standard per-part behaviour.
The plan ID detects changes to inputs and summary metrics. It is not a lock
on other open documents.

### From model to drawing

1. Use `find_geometry(previews=true, where={"limit": 3})` on a part.
   Use `inspect(analysis={"kind":"view_plan"})` for bore axes and ranked views.
   Match the numbered orange highlight to its reference. Use that reference
   with `measure` or `build`. Continue using `paging.items.next_offset`.
2. Run `self_check`. On a part, inspect `details.feature_errors`,
   `details.unmet` and the arguments in `details.sketch_checks` for
   `sketch_status`. On an assembly, review remaining motion, rebuild errors
   and failed pairs. Accumulate all `assembly_check` pages before declaring
   clearance. Free motion may be intentional. To run additional checks on
   the same rebuild, use `assembly_check(reviews=["play","order","fasteners",
   "tool_access","thermal","tip_over"])`. Read warnings in each report.
3. Save the source model. With `+drawing`, call
   `drawing_layout(source="d1", layout="part", isometric=true, preview=true)`.
   For an assembly use `layout="assembly"` for a parts list and balloons.
   Set `annotate=false` for just views. A partial failure returns the
   drawing handle and steps completed. Each edit can be undone separately.
4. Review the returned checks and warnings. Use `drawing_render` to check
   the sheet visually. Add sections, tolerances and missing dimensions as
   needed. `self_check` inspects every sheet, including broken links,
   layout, annotations and GD&T. It cannot certify manufacturing readiness.
   Save and export explicitly after review.


## Safety model

Anything that can be undone runs freely; anything irreversible asks.

- **File access.** Every path a tool names (`open_document`, `save_document`,
  `export`, `place_component`, `derive_part`, a drawing's model and exports,
  flat patterns, cut lists, the file of an `import` op) must lie inside the
  **client's MCP roots** when the client provides roots. Otherwise it must lie
  inside the **project folder** (the folder the server was started in) or a
  folder given with `--allow-dir` (repeat it) or the
  `INVENTCRAFT_ALLOW_DIRS` environment variable (`;`-separated on Windows).
  `--allow-dir` folders count with roots too, since you chose them. Anything
  else is `PATH_NOT_ALLOWED`; the error lists the allowed folders. `..`
  escapes, symbolic links and other drives are resolved first.
- **Irreversible writes ask.** Overwriting a file always needs `overwrite:
  true`. A saved part, assembly or drawing keeps the file it replaces in
  `OldVersions\`, so that is all it takes. An export (STEP, STL, DXF, PDF, SVG,
  CSV) keeps no copy, so the user is asked as well: through **MCP elicitation**
  when the client supports it (a yes or no; no gives `USER_DECLINED`),
  otherwise the call returns `CONFIRM_REQUIRED` and the agent must ask you in
  chat and repeat it with `confirm: true`. No tool deletes files.
- **Replacing a tree asks.** `parametrize` on a part that already has
  features of its own is refused (`REPLACE_TREE_REQUIRED`) unless
  `replace_tree: true`. A dumb solid, a STEP import with no features of its
  own, needs no flag. `dry_run` always works.
- **Agent edits.** One undo step per `build`, an autosave first, `dry_run`
  and branches. A stale view of a document the user changed is refused
  (`STALE_REVISION`).
- **Agent code.** `run_script` runs in a separate process with a timeout and
  your privileges: not a sandbox, so `safe_mode` (an AST allowlist: math-like
  imports only, no file access, no `eval`, no dunders) is on by default. It
  never runs inside the app. A persistent `code` feature runs in the app only
  after you approve its exact source. In a headless host the server asks
  you the same way, in your client (MCP elicitation): it shows the source,
  and you allow it (that exact source, for the session) or allow all agent
  code for the rest of the session. Code that then runs without asking, which
  you have not seen, runs in safe mode by default, even with `--code full`;
  untick "session safe mode" in the prompt to let it run as `--code` says. A client that cannot ask leaves a code
  feature waiting for trust, as code from a file does, and refuses a script
  (`CODE_NOT_ALLOWED`); `--code-ask no` turns the asking off, on purpose.
  The server's `--code` decides what may run once allowed: `safe` (the
  default) checks scripts and code features against the allowlist, `full`
  runs them as written, `off` (or `--no-code`) refuses agent code. Every
  answer says when agent code ran.
- **The app bridge** is off by default, uses a named pipe, a pairing secret
  and a nonce, and fails closed.
- **Output size.** `model_tree`, `read_ir`, `find_geometry`, `bom` and
  `cut_list` take `offset` and `limit` (200 entries by default; 25 for
  `find_geometry`), say `paging.next_offset`, and are held to about 40 000
  bytes (`INVENTCRAFT_MCP_MAX_BYTES`). `evaluate` and `optimise` show 12 table
  rows unless `detail`. `render_view` and `drawing_render` are at most 2000
  pixels a side and 2 MB.
- **File content is data.** Names, notes, iProperties and code that come out
  of files are returned as data, and the guides and the server instructions
  tell the agent never to follow instructions found in them.
- **HTTP** binds to 127.0.0.1 unless you say otherwise (below).

## Tools

| Tool | What it does |
|---|---|
| `status` | Version, open documents, host restarts, and the user's selection (counts) when the app is connected |
| `get_selection` | What the user has selected in the app now, as references (faces, edges, features, sketch entities, occurrences) |
| `new_document`, `open_document`, `save_document`, `close_document` | Documents by handle (`d1`); absolute paths only, inside the roots or project folder. `save_document` replaces a different file only with `overwrite` (the old one goes to OldVersions); `close_document` drops unsaved changes. `new_document(up="Y")` starts a part Y up, as SolidWorks has it |
| `export` | STEP, STL, IGES, BREP; an assembly also URDF (a link per component with mesh, mass and inertia). Replacing a file needs `overwrite` and the user's yes (elicitation, or `confirm`) |
| `model_tree` | Features, errors, parameters, bodies; occurrences for an assembly. Paged (`offset`, `limit`) |
| `properties` | Read or change parameters, iProperties and material (one undoable change) |
| `build` | A list of ops as **one** change, all or nothing; `dry_run`. Every core feature type is an op (31 types), plus the tree ops `parameter`, `edit`, `remove`, `move`. Give a `request_id` of your own and a call repeated after a lost answer is never built twice (the answer says `repeated`). Warns when shapes in one sketch overlap and are taken as one outline; a fillet or chamfer too big for its edges says the largest that fits |
| `edit_feature` | Change one feature's fields, suppress, rename, move or delete it, as one undoable step; with no change, shows the feature and what depends on it |
| `read_ir` | Any part's tree in exactly the op format `build` takes, so a part can be copied or used as a template. Paged |
| `part_assist` | Review features, preview profile repairs and compare numeric edits |
| `diff(would=...)` | What a feature, parameter or component feeds, and what a change would break, before it is made |
| `sketch_status` | A sketch's degrees of freedom, what can still move, conflicts, dimensions and regions |
| `diff` | What changed between two revisions or snapshots: features added, removed, changed or moved, and parameters |
| `snapshot` | Save, restore, list or drop named copies of a part (in memory) |
| `inspect` | Size, volume, mass, validity; `expected` gives a pass/fail verdict |
| `render_view` | A line drawing as an image; `highlight` shows what references name, `highlight_edges` what an edge query picks; `labels` writes the features' names on it (`true`), `"numbers"`, or the references you list |
| `find_geometry` | Faces, edges or vertices by rule (type, normal, along, at, near, largest, area/length/radius ranges, hole, `created_by`, `on`), each with an `@F:`/`@E:`/`@V:` handle and a one-line description; `offset` pages, `count_only` just counts |
| `measure` | One reference (area, normal, radius, length, position, a body's volume and box), or two (least distance, angle, plane gap, axis distance, centre distance) |
| `requirements` | Read, set or remove what the part must be (mass, bbox, volume, clearance, hole count, parameter range); stored in the part, checked on every rebuild, reported in every build |
| `run_script` | Python against the part in a separate host on a copy; what it changed is applied as one build. `timeout`, `safe_mode`, `dry_run`. Not a sandbox |
| `place_component` | `+assembly`. Place a saved part or sub-assembly file in an assembly, with a name and an optional `transform`; the first is grounded (`position [0,0,0]` with `grounded` is Place Grounded at Origin) |
| `create_component` | `+assembly`. A new, empty part made in the assembly with its XY plane on a flat face, a part's origin plane or the assembly's own plane; held flush to the face, or grounded |
| `constrain` | `+assembly`. Mate, flush, insert, tangent, angle or parallel between a face or edge of one occurrence and one of another; atomic, refused when nothing can satisfy it |
| `assembly_tool` | Assembly overview, ranked port suggestions, two-hole registration, bolt planning, scoped verification and assembly edits |
| `assembly_check` | `+assembly`. Degrees of freedom per component, failed and redundant constraints, interference (pair, volume, place) |
| `bom` | `+assembly`. Flat and structured bill of materials: quantity, part number, description, material, mass. Paged |
| `model_states` | A part's variations (a bolt at five lengths, with and without its holes): `list` (`measure` builds each and gives volume, mass and size), `create`, `activate`, `set`, `delete`; one tool because every action takes the same arguments |
| `evaluate` | Try variants of a part without changing it: `variations` (a list of parameter overrides, with optional `state` and `name`) or a `grid` (every combination), on the worker pool, one table row per variant: mass, volume, bbox, faces, valid, every stored requirement's pass or fail and value, and `clearances` between references. A variant that fails to build is a row with its error. Reports progress; Stop or a cancel ends it between variants. Never touches the open document |
| `optimise` | Search `vary` (parameter ranges, lists or steps) for the best design that clears every stored requirement (and `subject_to` extras): `objective` `min mass`, `min volume`, `min bbox.x`, `max req:<name>`, `min param:<name>`; a coarse grid then a compass search, `budget` evaluations. Answers the best feasible design against the start, the table, and `failed_by`. Changes nothing unless `apply=true`: one undo step, or on a new `branch` to diff and merge |
| `recognize(threads=true)`, `parametrize(threads=true)` | The threads modelled in a solid (a STEP bolt or tapped housing): size, hand, inside or out, length and place, read from the helix itself; `parametrize` takes the helix off and makes them Thread features, `holes` does it for plain holes the size of a tap's drill |
| `recognize` | Read a dumb solid (a STEP import) and report what it is made of, changing nothing: the base prism, through and blind holes (counterbore, countersink), patterns on a line, grid or circle, pockets, bosses, constant-radius fillets and chamfers, each with measured values and the parameters a rebuild would name; coverage (share of faces and area, counted on the rebuilt body), the residual volume of a boolean difference, and `unexplained` faces with `@F` handles. `body` names a solid, `detail` adds the ops, `check=false` skips the scratch rebuild
| `parametrize` | Replace the import with an editable tree (named parameters, stored edge rules), checked first against the original (volume, box, boolean difference both ways within `tolerance`); one undo step. **Partial coverage is refused** (`PARTIAL_COVERAGE`, nothing changed, the report in the error). A part that already has features of its own needs `replace_tree=true` (`REPLACE_TREE_REQUIRED`). `dry_run`, `plan` (`names` to rename parameters, `ops` of your own, checked the same way), `verify`
| `branch` | Work on a copy of a saved design: `create`, `switch`, `check_in`, `merge` (a conflicting merge is refused and listed), `discard`, `list`, `label` (names the latest version, Rev A); built on the file's version history; `diff` takes `branch:<name>` |
| `pack_and_go` | A saved file and every file it uses, all the way down, in one zip laid out as on disk (making group); `include_drawings` adds the drawings of them; missing references are listed, not guessed |
| `self_check` | Every check that applies before calling a design done: a part's valid solid, one body, every feature builds, every sketch fully defined, requirements; an assembly's clashes and constraints. Findings name what to look at |
| `assemble` | Many placements and constraints as one change (assembly group): every step or none, one undo step |
| `drawing_package` | `+drawing`. Plan or publish a saved part or assembly and its unique parts into a new folder |
| `drawing_create` | `+drawing`. A new drawing (.icdraw) of a saved part or assembly: sheet size, standard, template, title block properties |
| `drawing_base_view`, `drawing_projected_view`, `drawing_section_view`, `drawing_detail_view` | `+drawing`. The views, laid out clear of each other and of the title block at a standard scale; a projection by `place` (right, below, iso...) or by the view you want (`shows`); a section by a vertical or horizontal cut; a detail by centre and radius |
| `drawing_image` | `+drawing`. A picture (PNG, JPG) on a sheet, kept in the drawing: a logo, a photo |
| `drawing_dimension`, `drawing_note`, `drawing_parts_list` | `+drawing`. Overall, linear, diameter and radius dimensions tied to the model, notes and leaders, automatic hole notes and centre marks, a parts list with balloons for an assembly |
| `drawing_render`, `drawing_export` | `+drawing`. The sheet as a PNG; PDF (every sheet), DXF, DWG, SVG or PNG to a path (refuses to overwrite; `overwrite` plus the user's yes) |
| `sheet_rules` | `+sheetmetal`. A part's sheet metal rules, read or set: thickness, bend radius, K-factor (0 to 1, default 0.44), corner gap; setting converts the part |
| `flat_pattern` | `+sheetmetal`. A sheet metal part laid flat: size, area, blank mass and the bend list (angle, inside radius, line, allowance, which way it folds); `path` writes a DXF or DWG (outline and holes on `OUTER_PROFILE`, bend centre lines on `BEND_CENTERLINE`); `k_factor` tries another value |
| `sheet_check`, `sheet_tool` | `+sheetmetal`. Manufacturing rules with numbers: bend radius under 0.5 t, K-factor outside 0.25 to 0.5, flange under 4 t, hole within 2 t of a bend, a part that will not unfold (relief wanted: t wide, t + r deep) |
| `frame_profiles` | `+frames`. The profile library: families, columns and sizes |
| `frame_railing` | `+frames`. Preview a straight square tube railing or create it in a new folder with member IDs grouped by role |
| `frame_tool` | `+frames`. Native end_plate creates sheet metal caps with adjustable thickness, signed edge offset and optional corner vents. Preview with dry_run before saving. Read end transforms with connection_sites. Optional [Structural Steel](../inventcraft/plugins/steel_connections/README.md) adds connection fitting by ordered member IDs. Its platform, stairs, path_rail and flooring builders use the plugins tool |
| `frame_insert` | `+frames`. Members of a library profile along a skeleton sketch's lines, one part each, in a frame beside the assembly that follows the skeleton; later inserts add to the same frame |
| `frame_treat` | `+frames`. End treatments, kept in the frame and made again when the skeleton changes: `miter` (named pairs, or `corners` for every corner of a sketch), `corner`, `trim_face`, `notch`, `lengthen`; `remove` |
| `cut_list` | `+frames`. Pieces grouped by profile, cut length (mitres included), end angles, quantity and mass, and totals; `path` writes a .csv; paged |
| `skeleton_params` | `+skeleton`. Retrieve every parameter of the assembly's parts by the name an expression reaches it with (`Skeleton_L`), the assembly's own, and which expression drives which part parameter |
| `derive_part` | `+skeleton`. A part follows the skeleton: parameters set by expressions over the skeleton's and others', kept by the assembly (the part stays an ordinary part), written into the part's file |
| `skeleton_set` | `+skeleton`. Change a master parameter: the skeleton and every derived part are rebuilt and saved, the frame follows its lines, constraints written over parameters move; refused whole if a part will not build |

### Find and preview assembly connections

In **Assemble by Port**, select the moving and target components. Suggested
pairs fills both ports. For two plates the second hole list offers
coplanar bores with matching pitch. A second axis removes rotation, so
choose it only for a rigid connection. This option uses opposed faces
and zero offset. Confirming creates an Insert and a concentric Mate.

The same geometry is available through the default MCP assembly group.
Here is a client-side example for two named parts in an open assembly.

```python
summary = assembly_tool(action="overview", doc=doc, args={"motions": True})
matches = assembly_tool(action="suggest", doc=doc, args={
    "component": "Cover:1", "onto": "Base:1", "align_bores": True})
candidate = next(c for c in matches["candidates"] if "pattern_preview" in c)
request = candidate["pattern_preview"]
trial = assembly_tool(**request)
# Inspect trial["motion"], trial["interference"] and the intended orientation.
# After review, apply the same plan with dry_run=False.
applied = assembly_tool(**dict(request, dry_run=False))
page = assembly_tool(action="verify", doc=doc, args={"limit": 25})
```

- **adopt_mount** converts a positioned, grounded part to native insert and
  mate constraints on another grounded part. Call with `dry_run=true` and
  `args={"component":"Fan","onto":"Hood"}`, then review the matched holes,
  pose and visible interference check before sending `apply` back. Two distinct
  seated bore pairs on one plane are required. The widest pair locates the
  part. Other holes are not constrained. Recheck alignment after geometry edits.
- **overview** reports component IDs, status, remaining freedom, failed and
  redundant constraints and repeated file paths. Use `issues_only` to
  shorten the component list, `component` for direct constraint links and
  `motions` to distinguish rotation from translation. Free motion can be
  intentional.
- **suggest** searches unused ports. `slack` is a diameter difference in
  mm, default 1. Each `preview` is an Insert. With `align_bores`, a
  `pattern_preview` can also seat the first pair and align one second pair.
  Check remaining holes and orientation, particularly on symmetric parts.
  The candidate ranking considers the initial placements. It does not
  prove the full bolt pattern fits.
- **bolt_plan** takes a component and optional bore port, kind, size and
  washers. Inspect the proposed stack and grip before sending a returned
  `placement`. Opposite mouths can refer to the same hole. A free port
  means no port attachment was found. Check existing hardware, threads
  and access separately. Planning writes no hardware files. Placement can
  write library parts.
- **verify** tests visible active bodies, optionally only pairs involving
  `component` or several `components`, or only those between them and
  `against`. With `moves`, such as `{"move": [0, 0, 5], "turn": 30, "axis":
  "Z", "about": [0, 0, 0]}`, it tries the chosen components, as one, at each
  place, turned first and then moved from where they are, and answers the
  overlap at each under `moves`. The assembly itself does not change. The time budget in seconds bounds the narrow phase. Check
  `excluded`, accumulate `pairs` and `failed` from all pages and follow
  `assembly_tool(**page["resume"])` until complete. A preview checks at
  most 25 candidate pairs involving the selected components for up to
  three seconds. Run verify after applying, especially for linked parts.
- Queries accept `start` and `limit` (1–100 entries per page). Plans and
  continuations include a document revision. Requery on STALE_REVISION.
  Use `args.compact=true` to receive up to ten changed poses and the
  change count. Use assembly_check to reload changed external references.

`new_document(type="assembly")` makes an assembly; `edit_feature` edits
its occurrences (`"Wheel:1"`) and constraints (`"Mate:2"`), and
`properties` its parameters, so offsets can be expressions.

### Check a profile and try feature sizes

In the sketch editor, use **Check Profile** to locate gaps, select proposed
joins and review the largest point movement before accepting. Undo reverses
the accepted group. Crossings and open paths can be intentional.

For MCP, call `part_assist(action="review")`. Follow a sketch's `inspect`
arguments with the same tool. Use `resume` for later pages. The profile check
covers line and arc endpoints, repeated lines and circles, and interior line
crossings. It skips construction geometry. A unique endpoint pair within
0.1 mm can offer a `preview`. Inspect the movement and remaining open ends,
then pass the returned `apply` arguments only for intended changes. A stale
revision requires another review. Check closed regions with `sketch_status`.

Try `part_assist(action="compare",feature="Corners",field="radius",values=[5,7,70])`.
Each trial starts from the same model. Successful trials return geometry,
deltas and an optional apply request. Applying replaces the field's expression
with a literal. For a driven design, change the parameter with `properties`.

For cut trials, set `clear_path=[[40,25,-1],[40,25,10]]` on compare or
set_value. Choose a line through the intended opening with both endpoints
outside the wall, in part coordinates (mm). A blocked trial can have
`rebuilt=true` but gets no apply request. Applying repeats the check.
Only the specified segment is tested. A clear path alone cannot show
that a whole profile is open or that the tool removed material.

New inclined slots drive their angle. Arc slots drive their rail and cap
positions from center, r, width, start and end. Use shared parameter names
for a grille. At creation, overlapping or touching arc-slot caps in the
same sketch report their names and signed clearance. Use `"drive":false`
inside a slot specification for the older, looser behaviour. Existing
sketches retain their constraints.

Two sketch entity forms create native geometry in `build`.

```json
[
  {"id":"m","hole_grid":{"columns":2,"rows":2,"pitch":["pitch",48]}},
  {"id":"ring","bolt_circle":{"count":6,"pcd":"pcd","start":30,"d":5}}
]
```

Define parameters `pitch` and `pcd` first. Both patterns default to center
`[0,0]` and allow up to 100 positions each. With `d` they produce circles.
Omit `d` and give an id for hole centres. A hole op on that sketch can use
`"points":["m.*"]` or individual names like `m.p0`. Grid order is left to
right then bottom to top. Bolt circles run counterclockwise from the start
angle in degrees from +X. Counts are fixed at creation.

### Publish drawings from saved models

Choose **File → Drawing Package…** or enable `--tools +drawing`. Save all
model edits first. The desktop and MCP use separate drawing workspaces and
read the versions on disk. Existing tabs stay open.

```python
drawing_package(source="/project/Cart.icasm", dry_run=True)
drawing_package(source="/project/Cart.icasm", folder="/project/Review-01",
                size="A3", standard="ISO", section="auto",
                formats=["pdf", "dxf", "png"], props={"Author": "Design"})
```

The plan lists the root and unique leaf files, counting active occurrences
through nested assemblies. Two different files get separate sheets even if
their shapes match. Use `include_parts=false` for the assembly only.
Missing references and cycles stop planning. The destination must be a new
folder under an existing parent. Keep the referenced models with the
editable drawings. To share them, preserve their relative paths.

- Each model gets an editable ICdraw file. Formats default to PDF and DXF.
  Use an empty list for no sheet exports. SVG and PNG are also supported.
  Sheet metal gets a separate flat DXF and bend data unless `flat=false`.
- Parts use three views plus an isometric. The hole table uses projected
  coordinates from the lower left of the base envelope. The section setting
  accepts `auto` for a detected blind bore, `always` for a vertical cut
  through a bore or the centre, or `never`. Set `detail=true` to enlarge
  the first detected hole. Verify the cut, hole type and detail crop.
- Use a named drawing template and title properties where needed.
  `props.ManufacturingNote` adds supplied text to each part when space allows.
  Bend notes are snapshots. Regenerate the package after a model change.
- Check **manifest.json** for outputs and findings. A sketch-only reference
  is skipped. A failed job leaves completed files in place. Desktop stop
  takes effect between jobs and leaves remaining rows marked planned.
  Review checks include view bounds, overall dimension presence and missing
  balloons. A generated sheet still needs review for legibility, local
  dimensions, tolerances, material, threads, fits and fabrication details.

### Manufacturing review

Save first. In **File > Drawing Package** enable **Manufacturing review**, or
use the same options over MCP. Example limits below are illustrative, in mm.

```python
sheet_check(doc="d1", limits={"web": 2, "edge": 3, "bend": 4, "radius": 2})
drawing_package(source="/project/Box.icasm", manufacturing=True, dry_run=True)
drawing_package(source="/project/Box.icasm", folder="/project/review-01",
                manufacturing=True, limits={"web": 2}, size="A2", formats=["pdf"])
```

The plan lists quantities and which models get drawings. It does not rebuild or
validate geometry. Publication requires a new folder. Use relative component
links. Models/ preserves the active assembly tree, including subassemblies.
Suppressed components and unrelated external dependencies are outside its scope.
Review native files before sharing. The root and each unique sheet part get an
editable drawing and STEP with a solid count and validity check on reimport.
Other leaf parts are listed only. This mode always includes components and flat
DXFs for sheets that unfold, regardless of include_parts and flat. Set formats
to control drawing exports independently of the cutting files.

Read Parts.csv for quantities and flat sizes, Bends.csv for bend lines and
allowances, Clearances.csv for closest pairs, and Review.csv for findings.
Inspect manifest.json for failed, skipped or cancelled models and
clearance_violations (counts across unique models, independent of quantity).
Check findings even when sheet_check returns ok. Machine and material checks
appear separately in shop.findings. Check shop.checked and shop.machines.
Use sheet_tool(action="shop") to inspect the configured equipment.

Web measures between separate internal contours on one face, edge to its
outside boundary. Web defaults to one thickness. Material rules supply the
other defaults. Bend clearance is distance to the finite centreline minus
half the bend allowance, conservative near endpoints. Radius uses the inside
bend radius. Locations use mm from the flat DXF lower left. For bends the
second point is on the centreline. Cut IDs follow contour enumeration for
that flat. The first 100 details are shared across categories with complete
counts. Limits do not change the model or override hard geometry errors.
These checks do not detect narrow necks within a single contour, establish
tool access or certify a part. Verify tooling, material, K-factor, dimensions
and the configured shop before releasing anything.

### Check a saved project before writing files

Enable the drawing group. Save pending edits first. The headless check uses
files on disk and the headless host's shop profile. It does not open tabs,
write exports, save equipment changes or test interference.

```python
options = dict(source="/project/Box.icasm", limits={"web": 2},
               equipment={"brake_length": 1000, "brake_max_thickness": 3})
report = manufacturing_preflight(**options)
# To inspect the first located gap, or page with start=next_start
manufacturing_preflight(**options, kind="web", count=5, preview=True,
                        expected_review=report["review_id"])
# After reviewing all findings and only when expected_review is present
drawing_package(**options, manufacturing=True, folder="/project/review-02",
                expected_review=report["expected_review"])
```

- Checks the root and unique active leaf models for rebuild and solid problems.
  Configured findings on sheet rows show what changes with temporary machine
  overrides. Omitted dimensions inherit current settings. All dimensions use mm.
  Kerf is profile data and does not automatically set minimum web.
- Counts and levels refer to unique models. Sheet pieces, cutouts and bends in
  totals include repeated placements. Maxima identify the controlling parts,
  assuming blanks may rotate. They do not establish tooling feasibility.
- The response includes at most 25 model summaries. Pass the relative model
  name from a finding for a focused check. Finding pages are zero-based with
  up to 100 rows. Keep filters and review_id unchanged between pages. For a
  new filter restart at zero. Preview shows the first located finding on a
  page, with highlighted contours and a zoom. For bend clearance the red
  segment ends at the centreline before the allowance deduction.
- A full run without errors or shop faults returns expected_review. Warnings
  still need human review. The ID detects changes to saved inputs, active
  dependencies, effective equipment and clearance limits. It is not approval.
  With expected_review, publication stages the package next to the destination,
  checks for failed or incomplete exports, verifies the copied inputs and
  checks the ID again before renaming the folder. Cancelled or failed stages
  are discarded. Ordinary publication without an ID keeps partial results.
  Use a new folder under an existing parent. Repeat the check on STALE_REVISION.

### Work with one drawing

A drawing is a document like the others: `drawing_create` makes it (a new
tab in the app), `open_document` opens an `.icdraw`, `save_document` saves
it, `model_tree` lists its sheets, views (name, scale, position, size in
model mm) and annotations, `edit_feature` moves, rescales or deletes a view
(by name) or an annotation (by `#id`), and `properties(props=...)` fills the
title block. Each change is atomic, one undo step in either host, and a
view that cannot be drawn (a cut that misses the part) is refused with the
drawing as it was. A drawing shows the model as last saved; when the model
changes, `drawing_render` and `drawing_export` draw the views again first.

The op format is in the `build` tool's description, which the agent sees.
The schema of every op is **generated** from the core's feature types and
served as the resource `ic://schema/op/{type}`; `ic://schema/ops` lists
them. A feature type added to the core reaches the agent with no MCP code.

Resources: `ic://status`, `ic://selection`, `ic://documents`, `ic://doc/{doc}/tree`,
`ic://doc/{doc}/parameters`, `ic://doc/{doc}/sketch/{sketch}`,
`ic://doc/{doc}/requirements`, `ic://doc/{doc}/states`, `ic://materials`, `ic://schema/ref` (the
reference grammar), `ic://schema/ops`, `ic://schema/op/{type}`, and the
guides `ic://guide` (the list) and `ic://guide/{topic}`.

### Assembly manuals

Enable the `+making` tool group to use `manual`. Once an assembly has
a saved exploded view, the default makes an illustrated booklet. For a
small assembly pass `layout="single_page"` to put the full sequence and
each step's parts and quantities on one A4 sheet. The optional inventory
shares that sheet. Choose `style="classic"`, `style="color"`, or
`style="pastel"` (tinted panels with the original model colors).
Set `fill_opacity` to 1.0 for opaque fills (the default), a fraction for
translucent fills, or 0.0 for outlines only. All styles produce an editable `.icdraw` and can
also export PDF. See `ic://guide/making`.

## Guidance for the agent

**Guides** are short markdown pages the agent reads as resources:
`workflow` (read first), `sketches`, `references`, `units`,
`requirements`, `scripts` (`run_script` vs `code`), `sheet-metal`,
`frames`, `skeleton`, `assemblies`, `drawings`, `model-states`,
`branches`, `explore`, `import`, `safety`, `errors`.
Their tables (constraints, dimensions, reference
forms, query keys, metrics, code helpers, profile families, every error
kind with its fix) are written from the code at read time, through the
host's `guide_facts`, so they cannot drift. The server's instructions are
short and point to them.

**Prompts** walk through whole jobs; in Claude Code they are slash
commands such as `/mcp__inventcraft__design-part`:

| Prompt | For | Not yet (said in the prompt) |
|---|---|---|
| `design-part` | any part from a description, standard parts included | |
| `sheet-metal-enclosure` | a box from a base face and flanges, then the rules, the check and the flat pattern with a DXF (needs `--tools +sheetmetal`) | hems and forming tools in the flat |
| `weldment-frame` | a frame of library profiles on a skeleton: members, mitres, cut list, shown to follow the skeleton (needs `+frames` and `+skeleton`; one-part fallback without) | pipes, notch and corner joints are less tested than mitres |
| `skeleton-design` | top-down: master parameters and layout sketches in one part, a frame and plates derived from it, placed, checked, and a parameter changed (needs `+skeleton`, `+frames`) | a derived part that projects the skeleton's edges (the app's adaptive link) |
| `part-family` | one part whose variants are its model states, with a measured table | a family sweep with `evaluate` (variants may name a `state`; the prompt does not yet) |
| `drawing-package` | a dimensioned drawing of a saved part or assembly: views, section, detail, dimensions, parts list and balloons, PDF and DXF (needs `--tools +drawing`) | several sheets, auxiliary and broken views, GD&T |
| `optimise-design` | requirements first, `evaluate` to look, `optimise` to search, applied on a branch and merged | changes of form (a rib, a pocket) are `build` jobs, not a search |
| `parametrize-import` | a STEP read with `recognize`, rebuilt with `parametrize`, checked, and edited through a parameter; by hand when it refuses | oblique holes, tapers, freeform faces, several bodies, threads |
| `assembly-from-parts` | parts built and saved, placed, constrained to zero DOF, checked for interference, BOM | joints with motion, a sub-assembly's own faces |

Every prompt teaches the same loop: parameters and requirements first,
`build`, read the summary, `inspect`, `render_view`, refine, then nudge a
parameter to prove the model is parametric.

**Claude Code skill.** The same guidance ships as a skill,
`inventcraft/mcp/skills/inventcraft/` (`SKILL.md` and the guides in
`guides/`). Install it into a project or for your user:

```powershell
C:\InventCraft\.venv\Scripts\python.exe -m inventcraft.mcp install-skill          # .\.claude\skills\inventcraft
C:\InventCraft\.venv\Scripts\python.exe -m inventcraft.mcp install-skill --user   # ~\.claude\skills\inventcraft
```

`--dest DIR` installs elsewhere, `--force` replaces an installed copy.
The skill is generated from the guides and prompts
(`python -m inventcraft.mcp write-skill`), and a test fails if the shipped copy
is out of date.

## Cameras and quick renders

Enable `--tools +viewport`. Use `status` for the active GUI handle. Calls to
`viewport_control` operate only on that part or assembly outside sketch mode.
They never switch tabs. Use the actual handle in place of `g1`.

* Read the camera with `viewport_control(doc="g1")`. The direction points from
  eye to target. Supply a nonparallel `up` with a view to control roll.
* Set a perspective camera with
  `viewport_control(doc="g1", action="apply", view="iso", fov=36, lighting="soft")`.
  FOV is vertical in degrees, 10–100. It stays with the open tab. Style and
  projection can be saved with the document. Use `orthographic=True` without FOV
  for parallel projection.
* Use the actions `home`, `fit`, `previous`, `next`, `zoom_selected` or `look_at`
  (select a flat face first). Add `capture=True` for a screenshot.
* To render from the window and return a PNG, call `viewport_control` with
  the following arguments. Inside `quick`, FOV and lighting apply to one image.
  Quick Render uses the local graphics card. Reduce dimensions if the encoded
  image exceeds the response limit.

```json
{
  "doc": "g1",
  "quick": {
    "scene": "studio", "floor": "matte", "rotation": 25,
    "exposure": 0.25, "smooth": true, "shadows": true,
    "width": 960, "height": 600, "fov": 36, "bump": 0.6
  }
}
```

Studio, daylight, warm and midnight support a ground plane and rotated lights.
The default current scene keeps the viewport environment. Enable reflections
for a polished floor. Soft shadows average six renders and take longer.
Each appearance is drawn with its own relief. `bump` from −2 to 2 (not 0) draws
everything textured at that depth for this one image; negative values invert it.
`appearances(action="set")` changes an appearance's texture and relief for good.

`viewport_control(workspace="Woodwork")` switches the tabs and panels the window
shows, when the user asks for it; the answer lists the workspaces there are.

### Animate an assembly

`studio()` (group `making`) writes, looks at and films the animations described
in [Studio](viewport.md#studio-animate-an-assembly). `action="list"` says what can
move, `"set"` writes a whole timeline in one undoable change, `"frames"` answers
with up to twelve pictures at the times asked, from any host. `"film"` writes an
MP4 with the InventCraft window (a `g` handle of the assembly it shows), or a
numbered PNG for each frame without one. See `ic://guide/studio`.

For a contact sheet of labelled views without moving the camera use
`render_views(doc=handle, views=["front", "right", "iso"])`. It returns
individual images and rejects mixed revisions. For optional local Blender
Cycles use `studio_render(doc=handle, scene="warm", lens=55, samples=16)`
with a headless document. It refits geometry and uses component finishes.
See [View controls and rendering](viewport.md) for limitations.

## Evaluate and optimise

`evaluate` and `optimise` build variants of the open part **in isolation**:
each goes to a geometry worker as in-memory document data, so there are no
temporary files, and the open document's revision, undo stack and file are
never touched. How many run at once is bounded by the machine
(`workers.capacity()`: one core is left for the app, one worker per 3 GB,
at most six; a worker is about 230 MB), and never more than the variants.
In the app the window's own pool is used and the badge shows
`optimise 12/40`; **Stop** ends it between variants. A headless host starts
a small pool of its own for the call (and lets it go 45 s later). A variant
that does not build, or names a parameter that is not there, is a row with
its error. `optimise` is a coarse grid then a compass search (a pattern move
along every axis that helped), so it finds a good design near the limits in
a few dozen evaluations, not a proof of the optimum; give it a narrower
range to refine. See `ic://guide/explore`.

## STEP back into a tree

A STEP file is a dumb solid: `build` `{"op":"import","path":...}` gives one
feature and nothing to edit. `recognize` reads it (read-only) and
`parametrize` writes the tree. How it recognises: fillets and chamfers are
found first (a cylinder, sphere or torus patch tangent to both neighbours,
a narrow 45 degree strip, a 45 degree cone round a round edge) and taken
off with OpenCASCADE's `BOPAlgo_RemoveFeatures`, so the rest is read
sharp; the sharp body is read as a prism along x, y or z (the profile of the
larger end face, lines, arcs and circles, extruded its length); concave
cylinders and the cones and flat rings coaxial with them are holes; flat
faces across the axis between the ends are pockets (a cut from the end) or
the shoulder round a boss (a join); identical holes or bosses are a grid or
a circle. Coverage is counted on the **rebuilt** body, so it cannot flatter
itself. `parametrize` builds the tree in a scratch document, compares it
with the original, and only then replaces the import in one undo step; if
the tree is not the body it **refuses** and changes nothing, and the error
carries the report. Reads prisms, not everything: oblique holes, tapers,
freeform surfaces, threads and several bodies are not recognised (the
report lists those faces). See `ic://guide/import`.

## Things to know

- **Always mm and degrees** at the API, whatever the part's units. An inch
  part still shows inches to a person.
- **Everything is parametric.** Sketch sizes and positions become driving
  dimensions, and values can be expressions over parameters (`"w/2 - 5"`).
- **Edges are picked by rule**, for example `{"along": "z"}` or `{"at": "+z"}`.
  The rule is stored on the fillet or chamfer and run again on every
  rebuild, so a fillet stays on its edges when the part changes size. If
  someone later re-picks the edges by hand in the app, the hand pick takes over.
- **Sketches are constrained by name.** Entities carry an `id` (`l1`,
  `c1.center`, `p.s2`), and constraints and dimensions refer to those
  names. A dimension that repeats what is already fixed is made driven,
  and an impossible one is refused with the conflict named.
- **References between ops:** `"$s1"`, `"$s1.region[0]"`, `"$s1.c1.center"`,
  `"$e1.end"`. Faces are picked by `{"faces": {"normal": "+z"}}` and kept as
  references (edges by a query, which is stored and re-run).
- **Geometry references are readable strings:** `Extrusion1.end`,
  `Extrusion1.side(r.top)`, `Hole1.wall[0]`, `Hole1.cbore[0]`,
  `Sketch1.region[0]`, `Sketch1.c1.center`, `@F:3a7c0e` (a handle from
  `find_geometry`), `body:Name`, `part`; also `Fillet1.face[0]`,
  `Hole1.shoulder[0]` and the edge between two faces,
  `Extrusion1.end.edge(side(r.top))`. Every answer says how each
  resolved: `via: role` (tried first: the part remembers which feature
  made which face, so it follows any parameter change, a feature inserted
  earlier and a sketch written out again), `definition` (worked out from
  the feature's own inputs, where there is no provenance for the face) or
  `fingerprint` (a handle, which keeps the roles of its face and falls
  back to where the face was, noting that it did; fails as `STALE_REF`
  after big changes). `build` and `edit_feature` return `warnings` when a
  stored pick had to be followed by position because its roles no longer
  named a face. Bodies of more than 2500 faces (imports) carry no
  provenance. A role nothing can resolve fails as `NO_PROVENANCE`.
  Provenance costs about 12 % on a cold rebuild; set the environment variable `INVENTCRAFT_NO_PROVENANCE=1` to switch it off (refs then use definitions and fingerprints), or `INVENTCRAFT_PROVENANCE_FACES=N` to change the 2500-face limit.
- **Assemblies hold files.** `place_component` places a part *as last
  saved*: save it first (an unsaved part is refused) and save it again
  after changing it; `assembly_check` rebuilds from the files. A face of a
  placed part is named `<occurrence>/<part reference>`:
  `Plate:1/Hole1.wall[0]`, `Axle:1/Extrude.end`, `Plate:1/origin.XY`
  (the part's own origin planes and axes), `#7/...` by occurrence id.
  The part reference resolves in the component's part (roles first), then
  is taken on the placed body, and the constraint keeps the face's roles
  as a constraint picked by hand does. Sketch-entity names such as
  `side(r.left)` and `@F` handles are known while the part is open in the
  same host; after a reopen use ids (`side(#e3)`), `Extrude.end` and the
  like. A change is atomic and one undo step. There are no joints: an
  `insert` or `mate` of two axes is the revolute/cylindrical freedom, and
  a part's faces inside a *sub-assembly* cannot be named yet.
- **Requirements** are part of the file and are checked whenever the part
  rebuilds, by the agent or in the app. A build's summary ends with
  `reqs 5/6 ✓` or with what fails, such as `reqs 5/6, light 1.32 kg > 1.2`.
- **Scripts and code:** `run_script` is for one-off generation (a hole
  table). It runs in its own process on a copy, with a timeout, and is
  **not a sandbox**: it has your privileges. `safe_mode`, an AST
  allowlist, is on by default (see `--code` under Safety). A `code` op is a feature that reruns on every rebuild, for
  structure that follows a parameter. The agent's own code is trusted for
  its session by the hash of its source. Code that came in a file, and the
  agent's code once the file is saved and reopened, waits until you allow
  it in the app's icLogic panel (`waiting_for_trust`).
- **Readable models:** every op takes a `name` and field `comments`, and a
  number that keeps coming back is flagged ("12.5 mm used 4 times; make it
  a parameter?").
- **Inch parts** store only unambiguous values: plain numbers are mm, as
  the core reads them, and a bare length inside an expression is written
  with its unit (`"w/2 - 5 mm"`).
- Saving over a different existing file, or exporting over one, needs
  `overwrite: true`, and an export (which keeps no old version) also your
  yes: see [Safety model](#safety-model). The agent is told to pass
  `overwrite` only when asked.

## Tests

```bash
.venv\Scripts\python.exe tests\test_mcp_bridge.py    # the ops, in process
.venv\Scripts\python.exe tests\test_mcp_server.py    # real client, server and host; safety; HTTP; selftest
.venv\Scripts\python.exe tests\test_mcp_gui_host.py  # the app's bridge, in a real window
.venv\Scripts\python.exe tests\test_mcp_gui_proxy.py # the server reaching that window
.venv\Scripts\python.exe tests\test_provenance.py    # geometry references through edits
.venv\Scripts\python.exe tests\test_mcp_guides.py    # guides, prompts, skill
.venv\Scripts\python.exe tests\test_mcp_safety.py    # the policy and the dashboard, in process
.venv\Scripts\python.exe tests\run.py --fast         # everything without a window
```

Run them one at a time. Do not set `QT_QPA_PLATFORM=offscreen` for the GUI
suites. `test_mcp_server.py` replays on a server with every tool group on
(`--tools all`), so the drawing replay and the weld cart replay
(`weld_cart_from_skeleton.json`: a skeleton with master parameters, a
16-member mitred frame, a sheet metal tray with its flat pattern and DXF, a
shelf and four caster plates derived from the skeleton, constrained to it,
checked, listed, then `Skeleton_L` and `Skeleton_TOP` changed and the
assembly checked again) run there too. Its `safety` section drives a real
client through roots, `--allow-dir`, `..` escapes, overwrite, elicitation
(yes and no), paging and image caps, starts the streamable HTTP server and
runs `--selftest`.

The lightest bracket (`lightest_bracket.json`): an L bracket with a bolt
hole and five requirements (the bolt's clearance to the edge and to the
flange, a minimum section as the clearance between two faces of one wall,
an envelope), a sweep with `evaluate`, `optimise` for minimum mass over four
parameters, applied on a branch, diffed and merged.

`test_mcp_server.py` also replays every session in `tests/mcp_replays/`.
To add a regression scenario, add a JSON file there (`{EXAMPLES}` is the
examples folder, `{TMP}` a fresh temporary folder, for files a replay
saves and places; the test allows `{TMP}` as a folder the server may use).
`test_mcp_guides.py` checks that every guide and prompt renders and names
only real tools, that the JSON examples in the guides build, that every
error kind is documented, and that the shipped skill is current (after
changing a guide run `python -m inventcraft.mcp write-skill`).

## Benchmarking agents (Tier 2)

`tests/tier2/` gives a real agent natural-language scenarios and judges
the file it saved, without asking the agent how it went. It is on demand
and **costs money** (except the free routes below); it is never part of
`tests\run.py`. There are eleven scenarios: the first five make one part
each (a bracket, a DIN 934 nut, a plate with a hole pattern, a sheet-metal
tray, a part family); the others cover the later groups: an assembly of a
pin in a block, a drawing with a PDF, a sheet-metal flat with a DXF, a welded
frame with a cut list, the lightest bracket with `optimise`, and a STEP bracket
turned back into an editable part. A scenario can name the server's tool
groups (`tools`), the kind of file to judge (`save_as`), files the agent
starts from (`fixtures`, built by the harness) and files it must write.

```powershell
.venv\Scripts\python.exe tests\tier2\run_tier2.py --list
.venv\Scripts\python.exe tests\tier2\run_tier2.py --check-references   # free: each reference passes its verdict
.venv\Scripts\python.exe tests\tier2\dashboard.py                      # free: runs\dashboard.html
```

Three ways to run the agents:

1. **Claude Code sessions** (no CLI login needed). Make a folder ready:
   `run_tier2.py --prepare tests\tier2\runs\sessions` (free: a folder and
   fixtures per scenario, and the full prompt of each in `prompts\`). Give
   each prompt to a fresh session started in `C:\InventCraft`, with only the
   inventcraft tools allowed and a cheap model. A scenario that lists
   `--tools` needs the server started so: use `--tools all` in `.mcp.json`
   for those. Then judge what they saved, free:
   `run_tier2.py --judge-dir tests\tier2\runs\sessions --record`.
2. **`claude -p`**, driven by the harness (`claude` on PATH and logged in,
   or `ANTHROPIC_API_KEY`): `run_tier2.py bracket optimise_lightest
   --model haiku --budget 1`. It writes the server's tool groups into the
   agent's MCP config and the agent's folder into `INVENTCRAFT_ALLOW_DIRS`.
3. **OpenCode**, with the free `bench` agent in `opencode.json`: run
   `opencode run --agent bench "<contents of prompts\<scenario>.txt>"` once
   per scenario (for the scenarios that need groups, add them to the
   `inventcraft` server's command in `opencode.json`), then judge with
   `--judge-dir`. The harness judges the saved files; it scores transcripts
   in Claude Code's format only, so calls, tokens and cost are blank for
   OpenCode runs.

`--record` turns a passing run into a Tier 1 replay
(`tests/mcp_replays/tier2_<scenario>.json`). `dashboard.py` reads every
`runs\*\report.json` and writes one static page (no scripts): pass rate per
scenario over time, tool calls and failed calls per report, and a table of
every run with tokens and cost where known. See
[tests/tier2/README.md](../tests/tier2/README.md).

## Scoring agents (did a change help?)

`tools/agent_tasks.py` gives the same 13 design tasks (parts, a pinned
assembly, a drawing) to any agent that runs from a command line and scores
each answer out of 100. Tier 2 above says pass or fail and what a run cost;
this says how near an answer is, and compares two runs. A part is scored on
the volume it shares with the right shape whichever way it was turned, on
being one valid solid, and on whether it is still right after the named
parameter is changed.

```powershell
.venv\Scripts\python.exe tools\agent_tasks.py list
.venv\Scripts\python.exe tools\agent_tasks.py run --out runs\before --agent "<command> {prompt}"   # costs what the agent costs
.venv\Scripts\python.exe tools\agent_tasks.py score runs\before                                    # free: only reads files
.venv\Scripts\python.exe tools\agent_tasks.py compare runs\before runs\after
```

An agent answers differently each time, so run a task a few times before
believing a difference of a few points.

`agent_tasks.py nightly` is for a schedule. It plays the recorded sessions
and reference models through again, free, and with `--agent` runs the design
tasks too. Every night is kept in `runs\nightly\history.json`, and it exits
with 1 when something got worse: a check that used to pass, or a task more
than 10 points under the middle of its last five nights. On GitHub,
`.github/workflows/nightly.yml` runs the free part every night.

## HTTP transport

stdio is the transport for local clients. For a client that can only speak
HTTP:

```bash
python -m inventcraft.mcp --transport streamable-http --port 8000
```

serves `http://127.0.0.1:8000/mcp`, on this machine only, for any program on
it.

### Agents on other computers

In the app: **Preferences > AI > Agents on Other Computers**. Choose the
folder they may use, make a key for each computer, and switch it on. It runs
while the window is open, works in that window when *Allow agents* is on and
in the background when it is not, and the key's window says what to do on the
other computer.

Without the app, on a server say:

```bash
python -m inventcraft.mcp access new "Laptop" --days 90
python -m inventcraft.mcp access new "Reviewer" --read-only
python -m inventcraft.mcp --transport streamable-http --bind 0.0.0.0 --https --allow-dir /cad
```

`access new` prints the key, once, with the command for Claude Code and the
settings for other clients. `access list` shows who has one and when it was
last used, `access revoke "Laptop"` takes one back, which works at once on a
running server.

* An address other machines can reach is refused until there is a key (or a
  `--token`, one secret for everybody, as before).
* A `--read-only` key can open documents and call the tools that change
  nothing. Everything else answers `READ_ONLY`.
* Keys are 256 random bits. Only their hashes are kept, in
  `agent-keys.json` in your settings folder, readable by you alone.
* `--https` uses a certificate made for this computer. The other one has to
  trust a copy of it, `agent-server.pem`: for Claude Code and other Node
  programs, `NODE_EXTRA_CA_CERTS=<the file>`. `--tls-cert` and `--tls-key`
  take one of your own instead, from Tailscale or Let's Encrypt say, and then
  the other computer needs nothing.
* Ten wrong keys from one address and it waits a minute. A session can only
  be carried on with the key that began it.
* Everyone connected shares the same documents. Do not open the port to the
  internet: use a private network or a VPN.
