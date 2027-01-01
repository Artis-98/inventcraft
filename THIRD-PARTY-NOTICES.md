# Third-party notices

The MIT licence in `LICENSE` covers InventCraft's own source. A built and
installed InventCraft also ships the libraries below, each under its own
terms, and each unmodified but for one file: OpenCASCADE's ray tracing shader
`RaytraceBase.fs` in `ui/assets/shaders`, changed so textures have relief (its
README says how).

| Library | Used for | Licence |
| --- | --- | --- |
| Qt, via **PySide6** | The interface, the drawing painter, PDF and SVG output, printing | LGPL-3.0 |
| **FFmpeg**, with Qt | Writing Studio's animations as MP4 | LGPL-2.1 |
| OpenCASCADE, via **cadquery-ocp** | The geometry kernel: every solid, boolean, fillet and hidden-line projection | LGPL-2.1 with the OCCT exception |
| **VTK** | Nothing, directly. OpenCASCADE's Python binding links it, so it has to be present or the kernel will not load at all | BSD 3-clause |
| **NumPy** | The least-squares solver behind sketches and assembly constraints | BSD 3-clause |
| **cryptography** | Verifying that an update really came from IITEG | Apache-2.0 / BSD 3-clause |
| **pyfqmr** | Simplifying STL, OBJ and 3MF meshes on import | MIT |
| **mcp** (Model Context Protocol SDK) | Optional: the MCP server that lets AI agents drive InventCraft | MIT |
| **anthropic** | The AI Chat's connection to Claude, on the person's own key | MIT |
| **keyring** | Keeping that key in the system's password store | MIT |
| **Netgen** (netgen-mesher) | Meshing for Static Simulation, in a process of its own | LGPL-2.1 |
| OpenCASCADE 7.8, via **netgen-occt** | The copy Netgen reads shapes with | LGPL-2.1 with the OCCT exception |
| **SciPy** | Solving Static Simulation's equations | BSD 3-clause |
| **PyAMG** | The same, for large models | MIT |
| **Python** | The runtime InventCraft is written in | PSF |

## On the LGPL libraries

Qt, OpenCASCADE and Netgen are LGPL, which asks that anybody who receives a binary
can replace those libraries with their own build.

A InventCraft installation is one folder, and every one of these arrives as its
own file inside it rather than being linked into `InventCraft.exe`:

```
InventCraft.exe
_internal/
    PySide6/            Qt, and FFmpeg's av*.dll and sw*.dll
    cadquery_ocp.libs/  OpenCASCADE
    vtk.libs/           VTK
    OCP/
```

Replacing any of them is a matter of swapping the files, so the
requirement is met by the layout rather than by a promise.

The exact versions are recorded in the `*.dist-info` folders under
`_internal/`. Each project publishes its own source; if you would rather
have it from us, write to <ic@iiteg.com>.

## Code ported from other projects

| Project | What came from it | Licence |
| --- | --- | --- |
| **ACadSharp** (Albert Domenech) | How a DWG is laid out: the writer in `inventcraft/core/dwgwrite.py` and the reader in `inventcraft/core/dwgread.py` are written after it, in Python | MIT |

Its licence:

> MIT License
>
> Copyright (c) 2021 Albert Domenech
>
> Permission is hereby granted, free of charge, to any person obtaining a
> copy of this software and associated documentation files (the "Software"),
> to deal in the Software without restriction, including without limitation
> the rights to use, copy, modify, merge, publish, distribute, sublicense,
> and/or sell copies of the Software, and to permit persons to whom the
> Software is furnished to do so, subject to the following conditions:
>
> The above copyright notice and this permission notice shall be included in
> all copies or substantial portions of the Software.
>
> THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
> IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
> FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
> AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
> LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING
> FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
> DEALINGS IN THE SOFTWARE.

## Fonts

| Font | Used for | Licence |
| --- | --- | --- |
| **Fredoka** (The Fredoka Project Authors) | The friendly lettering of assembly manuals for brick models and toys (`font="Fredoka"`) | SIL Open Font License 1.1 |

The font file is in `inventcraft/ui/assets/fonts`, unmodified, with its
licence beside it (`Fredoka OFL.txt`).

## The standard parts library

The fastener, bearing and profile tables in `inventcraft/stdlib` are not
InventCraft's own code and are not under its MIT licence. Each file names its
source and licence; `inventcraft/stdlib/README.md` lists them, and the full
texts are in `inventcraft/stdlib/LICENSES/`.

| Source | What came from it | Licence |
| --- | --- | --- |
| **FreeCAD Fasteners Workbench** (shaise and contributors) | Bolt, screw, nut, washer, pin and retaining ring dimensions | LGPL-2.1-or-later |
| **FreeCAD BIM profiles** (the FreeCAD project) | Steel profile sizes and thicknesses | LGPL-2.1-or-later |
| **cq_warehouse** (Gumyr) | Ball bearing bore, outside diameter and width | Apache-2.0 |
| **MitCad** (MitCad contributors) | Pneumatic cylinder, cylinder mounting, rod end and linear guide sizes | MIT |
| **nos-modelar** (Tiago Marconde Chadeck) | Linear guide sizes | MIT |
| **cadbuildr fabrication** (cadbuildr) | DIN rail sizes | MIT |
| **build123d** (its authors) | DIN rail sizes | Apache-2.0 |
| **BOSL2** (Revar Desmera and contributors) | NEMA 34 and 42 stepper motor sizes | BSD-2-Clause |
| **solidcraft-gear-kit** (Gear Kit contributors) | Timing pulley groove sizes | MIT |

The tables are plain CSV files beside the program, so they can be read,
changed or replaced like any other file. None of them was taken from a
commercial CAD program's library.

## Trademarks

Autodesk, Inventor, SolidWorks and Windows belong to their respective
owners and are referred to only to describe what InventCraft is like. InventCraft is
not affiliated with, endorsed by, or derived from any of them.
