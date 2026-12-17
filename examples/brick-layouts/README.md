# BrickBuilder demo models

Models made with the BrickBuilder plugin (by Strutter_):

* **Tiny Brick House**: 20 pieces, a base plate, two wall colours and a
  ramp roof. Built in `examples/tiny-brick-house`.
* **Orbital Survey Ship**: 3,518 pieces. Built in
  `examples/orbital-survey-ship`.
* **Brick Lighthouse**: 36 pieces, made start to finish by an AI agent
  over MCP, with build steps, a manual and STEP files. It lives in
  `examples/brick-lighthouse` with its own layout and README.

Each `.json` file here is the model's layout: one record per piece with
its kind, size in studs, position in mm, colour and an optional turn.
To make a model in the app, enable BrickBuilder in
**Plugins > Manage Plugins**, choose **Brick Part Set** and paste the
layout into **Layout JSON**. To rebuild both example folders:

    python examples/build_bricks.py
