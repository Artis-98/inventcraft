# Part families

A family is one part and a table of its sizes. List with
`assembly_tool("library", args={"families": true})`, look at one with
`{"family": "id"}`, place with `{"family": "id", "size": "32", "values":
{"stroke": 100}, "place": true}`, change a placed one with
`{"component": "Cylinder:1", "size": "40"}`.

Make one: draw the part with parameters for what varies, save it, then
`library("add_family", doc, name="Block", table=...)`:

    # choose: bore, mounting
    # free: stroke 10 most 5
    size,bore,mounting,most,on:Foot,prop:Stock Number
    32 plain,32,plain,500,0,B-0032
    32 foot,32,foot,400,1,B-0132

`size` is first and each its own. A column is a parameter of the part,
`on:<feature>` (1 there, 0 suppressed), `prop:<property>` (Stock Number is
the order number, in the BOM and the search), or words to choose by. `free`
is a value given when placing: least, most (numbers or columns) and step.
Keep a feature in every size where you can: constraints hold on to faces
by the feature that made them.
