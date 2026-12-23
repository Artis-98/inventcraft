# Static simulation

`simulate()` answers whether a part or an assembly holds. One call sets the
study up and solves it:

```
simulate(doc=d,
  supports=[{"kind": "fixed", "refs": ["Base:1/Holes.wall[0]",
                                       "Base:1/Holes.wall[1]"]}],
  loads=[{"kind": "force", "refs": ["Rib:1/Extrusion1.end"],
          "value": 800, "direction": "-Z"}],
  gravity=true)
```

## Before it
- Give every part its material (`properties`): stiffness and yield strength
  come from there. Without a stiffness steel's is used, and a note says so.
- Find faces with `find_geometry()` or by definition ("Extrusion1.end").
- Hold it as the real thing is held: the bolt holes, not the whole bottom.
  A support stiffer than the real one hides stress.
- Put loads on faces. Under one on an edge the stress has no real value.
- Work out one number by hand first (a beam: F L^3 / 3 E I). An answer far
  from it means the study is wrong, not the hand.

## Kinds
| support | holds |
|---|---|
| fixed | everything |
| pin | a round face, as a pin in its hole: `holds` any of radial, axial, tangential |
| frictionless | square to the face only; three of them let a part grow freely |

| load | value |
|---|---|
| force | N, shared over what it is on; into the face, or `direction` |
| pressure | MPa, square to the face; `flip` pulls |
| moment | N m, about the face's axis, or `direction` |
| bearing | N, a shaft pressing on one side of its hole |

`simulate()` again with only what changes keeps the rest of the study.

## Reading the answer
- `safety_factor`: yield strength over the highest stress. Under 1 it
  yields. For steel under a known steady load 1.5 to 2 is usual, more when
  people are under it, much more when the load comes and goes: fatigue is
  not looked at.
- `max_stress_at` tells where. `max_stress_away_from_supports_mpa` is there
  when the peak is at the edge of a support: judge by that one. A sharp
  inside corner is the same trap: its stress grows with every finer mesh.
  Model the fillet or the weld if that is where it breaks.
- `stress_error_percent` over about 10, or before trusting a number:
  `refine=2` solves again on finer meshes; `meshes` shows whether the
  stress settles.
- `reactions_n` must add up to the loads. If not, a load is not where you
  think it is.
- Look at the picture: does it bend the way it should?

## Assemblies
- What touches (within 0.01 mm) is one piece, as if fully welded. `connected`
  lists the pairs. A pair missing there has a gap, whatever it looks like.
- "not held: Rib:1 can still slide along X" means that part touches nothing
  that is held. Close the gap, or put it in `leave_out`.
- Bolts, slip, lift-off and part welds are not modelled: check a weld's or a
  bolt's own strength by hand from the reactions.

## What it does not do
Small movements only; nothing yields, buckles, vibrates or cracks. A slender
column can buckle far below the stress shown. Printed parts are weaker
between their layers than the numbers say. It is a guide for a design, not a
certificate: say so when somebody's safety depends on it.
