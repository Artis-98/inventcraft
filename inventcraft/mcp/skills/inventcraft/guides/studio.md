# Studio and appearances

The `+making` tool group. An animation is a timeline kept in the assembly;
playing or filming one never moves the design.

## An animation

1. `studio(action="list")` says what can move: constraints with their
   limits (the ones to drive first), parameters, exploded views. A
   mechanism needs the constraint that drives it: an angle or a distance
   with `low` and `high` (`assembly_tool(action="limits", ...)`).
2. Write it in one call. Steps on the same thing follow one another; each
   starts where the last ended unless it says `from`:

```json
studio(action="set", name="Demo", fps=30, steps=[
  {"kind":"constraint","target":"Slide","start":0,"end":3,"from":0,"to":400},
  {"kind":"constraint","target":"Slide","start":3.5,"end":6,"to":0},
  {"kind":"constraint","target":"Head:1/Tilt","start":1,"end":4,"to":35},
  {"kind":"camera","start":0,"end":6,"turns":0.25}])
```

3. Read `problems`: a value past a limit, a constraint that only follows
   another through a joint (drive that one), two steps at once.
4. `studio(action="frames", at=[0, 1.5, 3])` and look: does it go the way
   you meant, does anything pass through anything? For a clash check, run
   `assembly_tool(action="drive", collisions=true)` on the same constraint.
5. `studio(action="film", path=".../Demo.mp4")` on the g handle of the
   assembly the window shows. Without the app, a path ending in .png
   writes each frame as a picture.

Other kinds: `parameter`, `explode` (0 together to 100 apart; make the view
with explode() first), `fade` (0 gone to 100 solid, to look inside) and
`component` (slid or turned on top of where its constraints put it).
An animation that reads well: 5 to 10 s, one thing at a time, a rest of
half a second between moves, `smooth` speed, the camera moving slowly or
not at all.

## Appearances

`appearances(query="paint")` finds a look, `properties(appearance=name)`
puts it on a part (save the part; an assembly shows it as saved).
For one of your own, start from one that is close:

```json
appearances(action="set", name="Yellow Housing",
  base="Paint, Machine Yellow", values={"bump":0.8,"bump_map":"bumps/orange-peel.png","bump_scale":14})
```

Leave the ones that ship alone unless the user asks: they are used by all
their parts (`reset` puts one back). `bump_maps` in the list are the
reliefs that ship: orange peel, powder coat, cast, brushed, print layers
and more. `render_view(style="shaded")` shows colour and gloss only; for
texture and relief use `viewport_control(quick={"scene":"studio"})` on a g
handle.
