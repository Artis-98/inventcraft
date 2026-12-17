# BrickBuilder

By Strutter_.

Open **Plugins > Manage Plugins**, enable **BrickBuilder**, and choose **Brick Gift Box**. Enter the size of what the box should hold; measure it before ordering pieces. The defaults produce a 34 x 20 stud footprint and six brick courses. Dimensions in the dialog are in millimeters.

The generated assembly includes a two-layer tray floor, staggered wall courses, a smooth rim, and a removable two-layer lid. Four plates under the lid locate it on the rim.

## Build individual parts or an inventory

Enable **BrickBuilder** in **Plugins > Manage Plugins**, then pick
**Brick Part** to build an editable part. It supports bricks, plates,
tiles, jumper plates, ramp and stepped bricks, side-stud bricks, bracket
plates, pin-hole bricks, and round 1×1 bricks.

Enter the fit dimensions directly. You can set body clearance, stud
diameter, grip opening, wall and roof thickness, and grip ridge width.
Pin-hole bricks have a separate opening diameter. Round bricks use a
circular grip opening, with wall thickness as a minimum wall requirement.
Ramp and stepped bricks are hollow beneath their full top profile.
Their clutch tubes or posts join the roof, with the same openings and
entry chamfers at the bottom.

Use **Brick Part Set** to apply those settings to a full parts list,
for example "brick:4x2*12, side_stud:2x1*4, tile:2x2". The builder places
the pieces in an inventory grid and saves each distinct editable part.
Omit the quantity to make one. The MCP builder IDs are
"brick_builder.catalog_part" and "brick_builder.catalog_set".

To make a positioned model, give **Brick Part Set** a JSON array in
**Layout JSON**. Each record places one part. The builder applies the same
fit dimensions to the entire model and shares a file across repeated parts
with the same geometry and color. Positions are in millimeters. The
optional "euler" array gives X, Y, Z angles in degrees.

~~~json
[
  {"family":"brick","length_studs":4,"width_studs":2,"position":[0,0,0]},
  {"family":"plate","length_studs":4,"width_studs":2,"position":[16,0,9.6],
   "euler":[0,0,90],"color":"#3685AD"}
]
~~~

These are original CAD recipes with interchangeable stud spacing.
The generated files still need a printed fit test for the chosen
printer, material, and connection type.

## Gift box dimensions

Choose **Reference drawings** for the measured dimensions of the 1x1,
1x2 and 1x4 bricks. The pitch is 8.00 mm, the body height is 9.60 mm, and the
studs are 4.80 mm in diameter. The supplied reference archive does not
contain the plates and tiles in this build. Those use the nominal
8.00 mm grid and 3.20 mm body thickness in this preset.

Choose **Tighter-fit print** for the red print set: 0.20 mm body clearance
per axis, 5.00 mm stud diameter, a 0.40 mm stud-top radius, and a 4.77 mm
grip opening on one-stud-wide pieces. Its underside lands and center
supports have entry chamfers. The two adjustment fields change the
stud diameter and grip opening by the amount entered. A negative grip
adjustment tightens the fit. Check a printed specimen against a mating
piece before printing a full assembly.

In MCP, preview the selected dimensions with
`plugins(action="steps", builder="brick_builder.gift_box", values={"profile":"print"})`.
Use `reference` for the default preset. The optional fields
`stud_adjustment` and `grip_adjustment` are in millimeters.

The output uses ordinary editable InventCraft parts, named by colour,
kind and size.

Each generated assembly includes **Build the tray and lid** and **Open the gift box** in the Exploded View controls. Select the build view and choose **Make Manual** for an editable assembly drawing.
