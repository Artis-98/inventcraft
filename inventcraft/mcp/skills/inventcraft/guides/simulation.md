# Simulation

`simulate()` sets a study up and solves it in one call; again with only what
changes keeps the rest.

```
simulate(doc=d, kind="stress",
  supports=[{"kind": "fixed", "refs": ["Base:1/Holes.wall[0]"]}],
  loads=[{"kind": "force", "refs": ["Rib:1/Extrusion1.end"],
          "value": 800, "direction": "-Z"}], gravity=true)
```

## Which kind
| kind | tells | settings |
|---|---|---|
| stress | highest stress, safety factor, how far it bends | |
| fatigue | how often the load can come and go | cycle off (on and off) or back, times, finish ground, machined, rolled, forged, welded |
| permanent | what stays bent past yield | |
| contact | parts that only touch: slip, gaps, bolts; the only kind where touching is not welded | friction 0.15 |
| drop | a fall on the floor; `gravity` or a `lands` support says on what | height mm |
| vibration | what it rings at | modes 6, speed rpm of what shakes it |
| buckling | how many times the load until it gives way sideways | modes |
| heat | how warm, once settled | air 22 C, still 10 W/m2K |
| shape | where material does little | keep 40 %, thin mm |
| airflow | flow, stale corners, how warm parts get | air 22 C |
| motion | how an assembly moves by weight, motors, springs | length s, touching, floor, drop mm, surface oiled, smooth, normal, grippy, joints none, little, dry, bounce none, some, lots, let_go [constraints] |

## Supports and loads
- fixed; pin on a round face, `holds` any of radial, axial, tangential;
  frictionless, square to its face only; glued (contact); lands (drop).
- force N, pressure MPa, moment N m, bearing N in a hole, `direction` or into
  the face, `flip`; wind m/s with `direction`, `factor` 1.3 box, 1.8 flat sign,
  1.2 pole, refs optional; water mm deep, `density` 1000; bolt kN on its shank,
  M6 9.4, M8 17.2, M10 27.3 (contact).
- heat: temperature C, heat W (`whole`: all of the part), cooling W/m2K (25 to
  100 before a fan). No supports.
- airflow: fan `value` with `unit` l/s, m3/h, cfm, `out` draws it out; vent;
  heat W. A fan's or a vent's refs are the rim edges of its hole. At least one
  fan and one vent, and an enclosure otherwise closed.
- motion: motor rpm (`most` N m) on the axle's round face, pusher mm/s (`most`
  N) on a flat one, spring N/mm between two refs (`rest`, `damp`), force N
  (`until` s). A constraint that holds what should move goes in `let_go`.

## Before it
- Give every part its material: stiffness, yield, weight and heat come from it.
- Hold it as the real thing is held: the bolt holes, not the whole bottom.
- Loads on faces. Under one on an edge the stress has no real value.
- Work one number out by hand (a beam: F L^3 / 3 E I). An answer far from it
  means the study is wrong, not the hand.

## Reading the answer
- `safety_factor` is yield over the highest stress; under 1 it yields. 1.5 to 2
  is usual for steel under a steady load, more with people under it.
- `max_stress_away_from_supports_mpa`: judge by it when there is one. A sharp
  inside corner is the same trap: its stress grows with every finer mesh.
- `stress_error_percent` over about 10: `refine=2`; `meshes` shows whether it
  settles. The other kinds: raise `fineness` and see whether the answer moves.
- `reactions_n` must add up to the loads; `connected` lists what touches (within
  0.01 mm). A pair missing there has a gap. "not held: Rib:1 can still slide
  along X": close the gap, or `leave_out`.
- `says` is the answer in words, its notes what was assumed. Pass them on.
- airflow `settled` false: do not rely on it yet. Speeds and `stale` are
  good for comparing layouts; warm air rising by itself is left out.
- motion has no picture: `track` has each part's place, speed and turning.

## What it is not
Contact is for parts that touch from the start. Printed parts are weaker
between their layers than told. A guide for a design, not a certificate: say so
when somebody's safety depends on it.
