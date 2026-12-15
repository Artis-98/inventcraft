# Inventor & Fusion Import

Opens Autodesk Inventor and Fusion files in InventCraft.

The files are read by **autodesk2sc**, part of
[Autodesk Import for SolidCraft](https://github.com/patrickiel/solidcraft-autodesk-import)
by Patrick Demichiel, licensed MIT or Apache-2.0. It ships inside
InventCraft with its licence files (`bin/`): every build fetches one
pinned release (v0.4.0) from the author's GitHub and checks its SHA-256.
Run from source without a build, the first file that needs it asks and
fetches the same release. Its decoding of the formats, described in that
project's `docs/` (CC BY 4.0), is what this plugin's translation in
`inventor.py` follows.

Not affiliated with or endorsed by Autodesk. Autodesk, Inventor and
Fusion are trademarks of Autodesk, Inc.
