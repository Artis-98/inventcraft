# Ray tracing shaders

From Open CASCADE Technology 7.9.3 (`src/Shaders`), copyright OPEN CASCADE
SAS, under the GNU Lesser General Public License 2.1 with the Open CASCADE
exception. The engine reads them from here instead of from inside itself.

Changed by InventCraft, December 2026: `RaytraceBase.fs` reads normal maps
in `Radiance`, the quick ray tracer, as `PathtraceBase.fs` always did, and
in `SceneAnyHit` lets a decal cast no shadow and `Radiance`
see the face right under it (its material has a
shininess of 0.0123, set in `Viewport.set_decals`). The
other files are as they came. They have to match the version of the engine
in requirements: fetch them again when that changes.
