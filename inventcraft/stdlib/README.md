# InventCraft standard parts library

Bolts, screws, nuts, washers, pins, retaining rings, bearings and steel
profiles, one CSV file per family. InventCraft's Place from Library and
Frame Generator read them, and the folder stands on its own: any program
can use it.

## The files

```
fasteners/   bolts, screws, nuts, washers, pins, retaining rings, rods
bearings/    ball bearings
profiles/    steel shapes, copper tube and cable for the Frame Generator
families/    parts of any shape: a backbone .icpart and its table
LICENSES/    the licences the sources are under
```

Each file starts with a few `# key: value` lines, then a header and one
row per size:

```
# id: iso-4762
# name: Socket Head Cap Screw
# standard: ISO 4762
# category: Fasteners/Bolts/Socket Head
# kind: socket_head
# drive: hex
# source: FreeCAD Fasteners Workbench, FsData table ISO4762def
# licence: LGPL-2.1-or-later
# lengths: 2.5 3 4 5 6 8 10 12 ...
size,d,dk,k,s,t,lmin,lmax
M8,8,13,8,6.06,4,10,80
```

All sizes are millimetres, inch parts included. `kind` says how the part
is drawn and which columns it has; `lmin` and `lmax`, where present, are
the shortest and longest standard length of that size.

| kind | columns |
| --- | --- |
| hex_bolt, square_bolt | d, s across flats, k head; dc, c for a flange |
| socket_head, cheese | d, dk head, k head, s and t the drive |
| dome, pan | d, dk, k, s, t; dc, c for a collar |
| countersunk | d, dk, k, s, t, angle |
| shoulder | d thread, d1 shoulder, dk, k, lt thread length, s, t |
| set_screw | d, s, t, point (0 flat, 1 cone, 2 dog, 3 cup) |
| nut | d, s, m; dc, c for a flange |
| lock_nut | d, s, m hex, h overall, dw collar |
| cap_nut | d, s, m, h, dk |
| square_nut | d, s, m |
| washer | d1 inside, d2 outside, h |
| pin, rod | d (c chamfer) |
| taper_pin | d small end, 1:50 |
| spring_pin | d, s wall |
| headed_pin | d, dk, k |
| ring_external, ring_internal | d groove, d3 free, a, b, s |
| bearing | d bore, D outside, B width |
| slot_rail | h high, b wide, cell, slot opening, lip, cavity width, web on the diagonal, depth, core hole, vee mouth (0 for a T-slot), r corner |
| pipe | d outside, t wall, r a bend radius to start from |

The drive is `hex` (s across flats), `torx` (s across the points),
`slot` (s the width) or `cross` (s across the arms); t is its depth.

## Where the numbers come from

Every number is a dimension of a published standard. They were taken
from open sources, never from a commercial CAD program's library, and
each file says which:

* **FreeCAD Fasteners Workbench** by shaise and its contributors,
  <https://github.com/shaise/FreeCAD_FastenersWB>, commit `375a73d`,
  LGPL-2.1-or-later. The fastener tables, reshaped into the columns
  above; and its `FsData/PEMFasteners.csv` for the self-clinching
  press nuts, standoffs and studs (`tools/stdlib/build.py --pem`).
* **BOLTS** by Johannes Reinhardt and Javier Martínez García,
  <https://github.com/boltsparts/BOLTS>, commit `05a2acd`, LGPL-2.1+.
  The DIN 625-1 deep groove ball bearings above a 10 mm bore (6001 to
  6007, 6201 to 6206, 6301 to 6305, 16002 to 16007), bore, outside
  diameter and width only, from `data/bearings.blt`.
* **cq_warehouse** by Gumyr, <https://github.com/gumyr/cq_warehouse>,
  commit `a57bb7a`, Apache-2.0. Ball bearing bore, outside diameter and
  width only.
* **bd_warehouse** by Gumyr, <https://github.com/gumyr/bd_warehouse>,
  commit `27da3e2`, Apache-2.0. The V-slot extrusions, from
  `open_builds.py`.
* **FreeCAD BIM profiles** (`src/Mod/BIM/Presets/profiles.csv`),
  <https://github.com/FreeCAD/FreeCAD>, commit `e2558b1`,
  LGPL-2.1-or-later. The profiles' sizes and thicknesses; the root radii
  were added from EN 10365, DIN 1025-1 and BS 4-1.
* **Typed in from the standards** (UPN channels from DIN 1026-1, the
  flat and round bar size ranges of EN 10058 and EN 10060, copper
  tube to EN 12735-1 and ASTM B280, round cable diameters as
  stockists list them, the T-slot extrusions' nominal slot 6, 8 and
  10 sizes, which makers vary by tenths): plain
  dimensions, given away as CC0-1.0.

### Part families: pneumatics and machine parts

In `families/`, a part (`.icpart`) and its table (`.csv`) each; the table's
own header says the same in full. `square` of the ISO 15552 and ISO 21287
cylinders is the largest the standards allow; a maker's may be smaller.

* **MitCad** by the MitCad contributors, <https://github.com/mitcad/Mitcad>,
  commit `7016b9d`, MIT. The cylinders ISO 15552, ISO 21287 and ISO 6432,
  the rod clevis ISO 8140 and the rod eye ISO 8139,
  each compared with the table in the standard's public preview; the
  cylinder foot, flange and rear clevis. The foot and the rear clevis are in
  no public standard: MitCad compared makers' tables for them, so check them
  against the ones you buy.
* **cadbuildr fabrication**, <https://github.com/cadbuildr/fabrication>,
  commit `f1886c9`, MIT. The DIN rail 15 high and the 5.2 mm slots.
* **build123d**, <https://github.com/build123d/build123d>, commit `a57e0e9`,
  Apache-2.0. The DIN rail 7.5 high and the 6.2 mm slots, from
  `examples/din_rail.py`.
* **BOSL2** by Revar Desmera and contributors,
  <https://github.com/BelfrySCAD/BOSL2>, commit `e3d3317`, BSD-2-Clause. The
  NEMA 34 and 42 stepper motors, from `nema_steppers.scad`.
* **DIN 705 shaft collars**: the sizes that IS 2995:1988 and
  <https://www.fasten.it/en/norms/norm/din_705> have alike; 2.5, 10 and
  36, where they differ, are left out. Plain dimensions, given away as
  CC0-1.0.

The files under LGPL-2.1-or-later stay under it, changed or not: anyone
may use, copy and change them, and a changed copy handed on is under the
same licence. The full texts are in `LICENSES/`.

### Linear motion and drives

The part families in `families/` are drawn by `tools/stdlib/families`, one
script each. Sizes of a public standard are facts, given away as CC0-1.0
where the table says so; a table's `typical` line says what no standard
fixes and `one source` what could not be checked in a second place.

* **IEC motors** (`motor-iec-60072`): feet and flanges from IEC 60072-1:2022
  tables 1 and 2, in its publisher's free sample; shaft ends, flange
  thickness and which flange a frame has from IS 1231:1974 and IS 2223:1983
  (<https://law.resource.org/pub/in/bis/S05/>), which also have the feet and
  flanges. Body diameter and length are in no standard: typical ones from
  **cad-parts** by Liwuzhan, <https://github.com/liwuzhan/cad-parts>, commit
  `e65285e`, MIT (`LICENSES/MIT cad-parts.txt`).
* **Roller chain sprockets** (`sprocket-iso-606`): chain sizes, tooth form
  and rim from ISO 606:1982, printed as IS 2403:1991
  (<https://law.resource.org/pub/in/bis/S01/is.2403.1991.pdf>), checked
  against cadbuildr's stdlib, <https://github.com/cadbuildr/stdlib>, commit
  `fd127fc`.
* **Trapezoidal screws** (`trapezoidal-screw-iso-2904`): ISO 2902:1977 and
  ISO 2904:1977, printed as IS 7008 parts 2 and 3
  (<https://law.resource.org/pub/in/bis/S01/>), checked against bd_warehouse,
  commit `27da3e2`.
* **Profiled linear guides** (`linear-guide-rail`, `linear-guide-carriage`):
  rails 15 to 25 and flanged carriages from **MitCad**, commit `7016b9d`, MIT;
  the same rails, rail 30 and the narrow blocks from **nos-modelar** by Tiago
  Marconde Chadeck, <https://github.com/warbookbr/nos-modelar>, commit
  `addf2b7`, MIT (`LICENSES/MIT nos-modelar.txt`). Rail height, carriage
  length, gap and flange thickness are typical ones of our own. Sizes 35 and
  45 and the high blocks are left out: no open source has them.
* **Ball screws** (`ball-screw-iso-3408`): the nominal diameters and leads
  that ISO 3408-2:1991, printed as IS 14872-2:2000
  (<https://law.resource.org/pub/in/bis/S01/is.14872.2.2000.pdf>), and the
  public preview of ISO 3408-2:2021 both have. A plain bar; nuts are left
  out, their sizes being in one public place only.
* **Large linear ball bearings** (`linear-ball-bearing`): **BOSL2** by Revar
  Desmera and its contributors, <https://github.com/BelfrySCAD/BOSL2>, commit
  `e3d3317`, BSD-2-Clause (`LICENSES/BSD-2-Clause BOSL2.txt`), its only source.
* **Parallel keys** (`parallel-key-iso-773`): IS 2048:1983
  (<https://law.resource.org/pub/in/bis/S01/is.2048.1983.pdf>), the same as
  BS 4235-1 at <https://roymech.org/Useful_Tables/Keyways/keyways.html>.
* **Bearing units** (`bearing-unit-pillow-iso-3228`, `-square-`, `-oval-`):
  the housings from the free samples of ISO 3228:2013 and ISO 3228:1993, the
  bearings from that of ISO 9628:1992, checked against cad-parts, commit
  `e65285e`. Lengths and widths are the largest the standard allows.
* **Timing pulleys** (`timing-pulley-straight`, `timing-pulley-round`): XL and
  L from ISO 5294:1989, printed as IS 11507:2009
  (<https://law.resource.org/pub/in/bis/S01/is.11507.2009.pdf>); T5, T10, 5M
  and 8M from **solidcraft-gear-kit** by the Gear Kit contributors,
  <https://github.com/rob089/solidcraft-gear-kit>, commit `5dd62f1`, MIT
  (`LICENSES/MIT solidcraft-gear-kit.txt`), which has them from DIN 7721-2
  and ISO 13050.
* **V-belt pulleys** (`v-belt-pulley-iso-4183`): IS 3142:1993
  (<https://law.resource.org/pub/in/bis/S01/is.3142.1993.pdf>), checked
  against mechanical-handbook-ai,
  <https://github.com/lorip01505/mechanical-handbook-ai>, commit `79439ba`.

## Rebuilding it

```
python tools/stdlib/build.py <FreeCAD_FastenersWB> <cq_warehouse> <profiles.csv>
```

with the three sources checked out at the commits above. It writes this
folder again from them.
# InventCraft standard parts library

Bolts, screws, nuts, washers, pins, retaining rings, bearings and steel
profiles, one CSV file per family. InventCraft's Place from Library and
Frame Generator read them, and the folder stands on its own: any program
can use it.

## The files

```
fasteners/   bolts, screws, nuts, washers, pins, retaining rings, rods
bearings/    ball bearings
profiles/    steel shapes, copper tube and cable for the Frame Generator
families/    parts of any shape: a backbone .icpart and its table
LICENSES/    the licences the sources are under
```

Each file starts with a few `# key: value` lines, then a header and one
row per size:

```
# id: iso-4762
# name: Socket Head Cap Screw
# standard: ISO 4762
# category: Fasteners/Bolts/Socket Head
# kind: socket_head
# drive: hex
# source: FreeCAD Fasteners Workbench, FsData table ISO4762def
# licence: LGPL-2.1-or-later
# lengths: 2.5 3 4 5 6 8 10 12 ...
size,d,dk,k,s,t,lmin,lmax
M8,8,13,8,6.06,4,10,80
```

All sizes are millimetres, inch parts included. `kind` says how the part
is drawn and which columns it has; `lmin` and `lmax`, where present, are
the shortest and longest standard length of that size.

| kind | columns |
| --- | --- |
| hex_bolt, square_bolt | d, s across flats, k head; dc, c for a flange |
| socket_head, cheese | d, dk head, k head, s and t the drive |
| dome, pan | d, dk, k, s, t; dc, c for a collar |
| countersunk | d, dk, k, s, t, angle |
| shoulder | d thread, d1 shoulder, dk, k, lt thread length, s, t |
| set_screw | d, s, t, point (0 flat, 1 cone, 2 dog, 3 cup) |
| nut | d, s, m; dc, c for a flange |
| lock_nut | d, s, m hex, h overall, dw collar |
| cap_nut | d, s, m, h, dk |
| square_nut | d, s, m |
| washer | d1 inside, d2 outside, h |
| pin, rod | d (c chamfer) |
| taper_pin | d small end, 1:50 |
| spring_pin | d, s wall |
| headed_pin | d, dk, k |
| ring_external, ring_internal | d groove, d3 free, a, b, s |
| bearing | d bore, D outside, B width |
| slot_rail | h high, b wide, cell, slot opening, lip, cavity width, web on the diagonal, depth, core hole, vee mouth (0 for a T-slot), r corner |
| pipe | d outside, t wall, r a bend radius to start from |

The drive is `hex` (s across flats), `torx` (s across the points),
`slot` (s the width) or `cross` (s across the arms); t is its depth.

## Where the numbers come from

Every number is a dimension of a published standard. They were taken
from open sources, never from a commercial CAD program's library, and
each file says which:

* **FreeCAD Fasteners Workbench** by shaise and its contributors,
  <https://github.com/shaise/FreeCAD_FastenersWB>, commit `375a73d`,
  LGPL-2.1-or-later. The fastener tables, reshaped into the columns
  above; and its `FsData/PEMFasteners.csv` for the self-clinching
  press nuts, standoffs and studs (`tools/stdlib/build.py --pem`).
* **BOLTS** by Johannes Reinhardt and Javier Martínez García,
  <https://github.com/boltsparts/BOLTS>, commit `05a2acd`, LGPL-2.1+.
  The DIN 625-1 deep groove ball bearings above a 10 mm bore (6001 to
  6007, 6201 to 6206, 6301 to 6305, 16002 to 16007), bore, outside
  diameter and width only, from `data/bearings.blt`.
* **cq_warehouse** by Gumyr, <https://github.com/gumyr/cq_warehouse>,
  commit `a57bb7a`, Apache-2.0. Ball bearing bore, outside diameter and
  width only.
* **bd_warehouse** by Gumyr, <https://github.com/gumyr/bd_warehouse>,
  commit `27da3e2`, Apache-2.0. The V-slot extrusions, from
  `open_builds.py`.
* **FreeCAD BIM profiles** (`src/Mod/BIM/Presets/profiles.csv`),
  <https://github.com/FreeCAD/FreeCAD>, commit `e2558b1`,
  LGPL-2.1-or-later. The profiles' sizes and thicknesses; the root radii
  were added from EN 10365, DIN 1025-1 and BS 4-1.
* **Typed in from the standards** (UPN channels from DIN 1026-1, the
  flat and round bar size ranges of EN 10058 and EN 10060, copper
  tube to EN 12735-1 and ASTM B280, round cable diameters as
  stockists list them, the T-slot extrusions' nominal slot 6, 8 and
  10 sizes, which makers vary by tenths): plain
  dimensions, given away as CC0-1.0.

### Part families: pneumatics and machine parts

In `families/`, a part (`.icpart`) and its table (`.csv`) each; the table's
own header says the same in full. `square` of the ISO 15552 and ISO 21287
cylinders is the largest the standards allow; a maker's may be smaller.

* **MitCad** by the MitCad contributors, <https://github.com/mitcad/Mitcad>,
  commit `7016b9d`, MIT. The cylinders ISO 15552, ISO 21287 and ISO 6432,
  the rod clevis ISO 8140 and the rod eye ISO 8139,
  each compared with the table in the standard's public preview; the
  cylinder foot, flange and rear clevis. The mounting sizes of the foot and
  the rear clevis are those of ISO 6431, below; the foot's plate thickness
  and outline are MitCad's typical ones, so check them against the ones you
  buy.
* **cadbuildr fabrication**, <https://github.com/cadbuildr/fabrication>,
  commit `f1886c9`, MIT. The DIN rail 15 high and the 5.2 mm slots.
* **build123d**, <https://github.com/build123d/build123d>, commit `a57e0e9`,
  Apache-2.0. The DIN rail 7.5 high and the 6.2 mm slots, from
  `examples/din_rail.py`.
* **BOSL2** by Revar Desmera and contributors,
  <https://github.com/BelfrySCAD/BOSL2>, commit `e3d3317`, BSD-2-Clause. The
  NEMA 34 and 42 stepper motors, from `nema_steppers.scad`.
* **DIN 705 shaft collars**: the sizes that IS 2995:1988 and
  <https://www.fasten.it/en/norms/norm/din_705> have alike; 2.5, 10 and
  36, where they differ, are left out. Plain dimensions, given away as
  CC0-1.0.
* **Pneumatics, pipe fittings and handles**: facts of public standards, each
  found alike in two public places, which the table's header links. The
  Indian Standards are at <https://law.resource.org/pub/in/bis/>.
  * Cylinder mountings: ISO 6431:1983 with IS 10143:1995, ISO 6432:1985 with
    IS 12723:1988.
  * Valve mounting surfaces ISO 5599-1 and ISO 15407-1. The surface is the
    standard's; the valve's body and the sub-base's sides are typical.
  * Threaded fittings ISO 49 with IS 1879:2010 and EN 10242: centre to end
    is the standard's; wall and band are typical.
  * Screw plugs DIN 908 with IS 12096:1987; coupling plugs ISO 6150 with
    IS 15097:2002.
  * Knobs and grips DIN 319, DIN 6335 (IS 2804:1998), DIN 6336
    (IS 2909:1998); knurled nuts DIN 466 and 467 (IS 3460:1991) and screws
    DIN 464 and 653 (IS 3726:2003).

The files under LGPL-2.1-or-later stay under it, changed or not: anyone
may use, copy and change them, and a changed copy handed on is under the
same licence. The full texts are in `LICENSES/`.

### Linear motion and drives

The part families in `families/` are drawn by `tools/stdlib/families`, one
script each. Sizes of a public standard are facts, given away as CC0-1.0
where the table says so; a table's `typical` line says what no standard
fixes and `one source` what could not be checked in a second place.

* **IEC motors** (`motor-iec-60072`): feet and flanges from IEC 60072-1:2022
  tables 1 and 2, in its publisher's free sample; shaft ends, flange
  thickness and which flange a frame has from IS 1231:1974 and IS 2223:1983
  (<https://law.resource.org/pub/in/bis/S05/>), which also have the feet and
  flanges. Body diameter and length are in no standard: typical ones from
  **cad-parts** by Liwuzhan, <https://github.com/liwuzhan/cad-parts>, commit
  `e65285e`, MIT (`LICENSES/MIT cad-parts.txt`).
* **Roller chain sprockets** (`sprocket-iso-606`): chain sizes, tooth form
  and rim from ISO 606:1982, printed as IS 2403:1991
  (<https://law.resource.org/pub/in/bis/S01/is.2403.1991.pdf>), checked
  against cadbuildr's stdlib, <https://github.com/cadbuildr/stdlib>, commit
  `fd127fc`.
* **Trapezoidal screws** (`trapezoidal-screw-iso-2904`): ISO 2902:1977 and
  ISO 2904:1977, printed as IS 7008 parts 2 and 3
  (<https://law.resource.org/pub/in/bis/S01/>), checked against bd_warehouse,
  commit `27da3e2`.
* **Large linear ball bearings** (`linear-ball-bearing`): **BOSL2** by Revar
  Desmera and its contributors, <https://github.com/BelfrySCAD/BOSL2>, commit
  `e3d3317`, BSD-2-Clause (`LICENSES/BSD-2-Clause BOSL2.txt`), its only source.
* **Parallel keys** (`parallel-key-iso-773`): IS 2048:1983
  (<https://law.resource.org/pub/in/bis/S01/is.2048.1983.pdf>), the same as
  BS 4235-1 at <https://roymech.org/Useful_Tables/Keyways/keyways.html>.

## Rebuilding it

```
python tools/stdlib/build.py <FreeCAD_FastenersWB> <cq_warehouse> <profiles.csv>
```

with the three sources checked out at the commits above. It writes this
folder again from them.
