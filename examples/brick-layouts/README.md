# BrickBuilder demo models

Two models made with the BrickBuilder plugin (by Strutter_):

* **Tiny Brick House**: 20 pieces, a base plate, two wall colours and a
  ramp roof. Built in `examples/tiny-brick-house`.
* **Orbital Survey Ship**: 3,518 pieces. Built in
  `examples/orbital-survey-ship`.

Each `.json` file here is the model's layout: one record per piece with
its kind, size in studs, position in mm, colour and an optional turn.
To make a model in the app, enable BrickBuilder in
**Plugins > Manage Plugins**, choose **Brick Part Set** and paste the
layout into **Layout JSON**. To rebuild both example folders:

    python examples/build_bricks.py
