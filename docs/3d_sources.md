# 3D work: where each idea, number and file came from

This is the provenance log for the 3D fit preview (`IMPROVEMENTS_3D.md`, item 3D-0). The
clean-room rules are in that file; this log is the evidence that they were followed. Every 3D
commit that brings in an outside idea, library, number or file adds its line here, in the same
commit.

`python tools/provenance.py --selftest` (part of `run_selftest.bat`) reads the imports of every
3D module that exists (`aama`, `assemble3d`, `body3d`, `view3d`, `drape`, `live`, `pane3d`, `trim3d`, `cloth`, `g3d`, `poses`) and fails if one is
not named below, or imports a library that has no line in the Libraries table. The licence texts
of everything the app bundles are collected from the installed packages by
`tools/provenance.py --write THIRD_PARTY_LICENSES.txt`, which the build scripts run; the file
ships inside the .exe and the Mac app and opens from the Help page. After PyInstaller,
`provenance.py --check-build` stops the build if it took in any library the file doesn't cover.

## Modules this log covers

| Module | Item | What it does | Written |
|---|---|---|---|
| `tools/aama.py` | 3D-1 | The pattern pieces as an apparel pattern DXF (AAMA / ASTM D6673 layers) | 2026-12-12 |
| `tools/assemble3d.py` | 3D-2 | Instances: every piece of fabric as cut (whole pieces unfolded from the fold, mirror pairs, layers). Plane geometry only (reflection across a line, the shoelace area, segment crossings); no outside idea beyond textbook geometry and the app's own cut rules. | 2026-12-12 |
| `tools/assemble3d.py` | 3D-3 | The seam graph: edge runs (merged across a fold), roles, seams as stretches of two runs with ordered match points (ends, shared notch letters, run joins), attached chains, closed loops aligned by notches and piece joins, partial stretches and placement records. Built from the garment's sewing steps and builder hints (`G.seam3d`). Only the app's own step/edge data and textbook arc-length geometry; no outside code, format or garment program. | 2026-12-19 |

| `tools/assemble3d.py` | 3D-3 | Corrections found by draping: seams sewn end for end, loops that crossed over, bands joined at the wrong corners. Our own geometry. | 2026-12-22 |
| `tools/assemble3d.py` | 3D-3 | Chains of pieces ordered by the seams already sewn; collars between their notches; three more checks, found by comparing every seam's two lengths and neighbours. Our own geometry and the app's own notch rules. | 2026-12-25 |
| `tools/body3d.py` | 3D-5 | The dress form: superellipse sections sized to the measured girths, blended; a first-order distance grid; a surface-nets mesh. Written from scratch. | 2026-12-22 |
| `tools/drape.py` | 3D-7, 3D-8, 3D-11 | Meshing, placing, sewing and hanging (compliant position based dynamics). Written from scratch from the published method; no other program's code was read. | 2026-12-22 |
| `tools/drape.py` | 3D-13 | Every garment: cutting a piece along its own drafted lines, side panels, two-piece sleeves, a layer over another (each outer point kept outside the nearest inner one, found over a grid of cells). Our own geometry. | 2026-12-25 |
| `tools/view3d.py` | 3D-9 | One offline HTML page drawing with the browser's own WebGL 2. No 3D library. | 2026-12-22 |

| `tools/live.py` | item 30 | The process that keeps the garment on the body while it is edited: which drape to make when, what is sent. Standard library processes and pipes. Its reshaping (`Drape.reshape`) moves an outline and fills the inside with the Laplace equation on the mesh, a textbook method. | 2026-12-25 |
| `tools/pane3d.py` | item 30 | The view in the window: camera, shading (the web page's own), a z-buffer in numpy, the place under the mouse read from a second picture whose colours are places on the flat piece, a grid of cells to find a triangle. Written from scratch. | 2026-12-25 |
| `tools/cloth.py` | 3D-12 | What a cloth weighs, how far it stretches and how stiff it is, from three tests at the kitchen table. The stiffness test is Peirce's (below); the stretch test is our own. No value from another program. | 2026-12-27 |
| `tools/g3d.py` | 3D-4 | The sewn garment as an open JSON file. The format is our own; no other program's was looked at. Standard library `json` and `hashlib`. | 2026-12-27 |
| `tools/poses.py` | 3D-17 | The form cut at shoulder, elbow, hip and knee into stiff parts that turn. Joints from the form's own sections; the poses and the limits of the joints are our own round numbers. No SMPL, MakeHuman, motion clip or other program was used or looked at. | 2026-12-28 |
| `tools/trim3d.py` | item 30, 32 | Pockets, flaps, buttons and zips painted on the cloth from the drafts' own marks, and those put on by hand (`tools/parts.py`, our own drafting). | 2026-12-25 |

Our own geometry, added 2026-12-26: a firm band pressing the form in and leaning it (`body3d.Form.pressed`), the bust height
solved from the measured bust depth, a waistband's way round the trousers (`assemble3d`), gathering a casing by
shortening both its stretch and its bending springs (`drape.Drape._gathers`).

Our own (2026-12-27): the stretch test (5 cm strip, 500 g), and bending as points of a mesh edge and of the line across it drawn together
(`drape.Plates`), its strength worked out for a triangular grid. No fabric value was taken from another program or from a table.

Our own as well (2026-12-26): collars, lapels and hoods placed from the drafts' own lines (`drape.place_collar`, `Lapel`, `place_hood`),
the neck as a tube of its own (`body3d.Form._torso`), a head sized from the height with round-number proportions of our own.

## Papers and books

| Citation | What was taken | Used in |
|---|---|---|
| Müller, Heidelberger, Hennix, Ratcliff, "Position based dynamics", 2007 | Moving points straight to where a constraint holds, velocity from the change in position; distance constraints between the two points opposite an edge as simple bending | `drape.py` |
| Macklin, Müller, Chentanez, "XPBD", 2016 | Compliance divided by the time step squared, so stiffness is in N/m and does not depend on the step | `drape.py` |
| Macklin et al., "Small steps in physics simulation", 2019 | One pass per small step instead of many passes per large one | `drape.py` |
| Fritsch and Carlson, "Monotone piecewise cubic interpolation", 1980 | Interpolating between body sections without overshoot | `body3d.py` |
| Peirce, "The handle of cloth as a measurable quantity", 1930; the cantilever test of ASTM D1388 | A strip pushed over an edge until its tip lies on a line 41.5 degrees down; stiffness = weight x (half of what sticks out) cubed | `cloth.py`, `drape.Plates` |
| Gibson, "Constrained elastic surface nets", 1998 | A vertex per cell the surface passes through | `body3d.py` |

These are cited from general knowledge of the methods; the papers were not opened while writing.

## Standards and formats

| Standard | What was taken | Where it was read | Used in |
|---|---|---|---|
| ASTM D6673-10, *Standard Practice for Sewn Products Pattern Data Interchange - Data Format* (withdrawn 2019; the format is still what pattern CAD and 3D programs import as "AAMA" or "ASTM" DXF) | The layer numbers and what each holds: 1 piece boundary, 2 turn points, 3 curve points, 4 notches, 6 mirror line, 7 grain line, 8 internal lines, 13 drill holes, 14 sew line, 15 annotation text; layers are numbered, not named; one DXF block per piece. | The layer table as summarised in the documentation of the Patro project, https://fabricesalvaire.github.io/Patro/resources/file-format/dxf-astm.html (read 2026-12-12; documentation only, no code). The standard itself was not bought. Copies of the standard found on the web were not used: they were not ASTM's. | `aama.py` |
| Same | The piece text fields (`Piece Name:`, `Size:`, `Quantity:`, `Material:`, `Annotation:`) and style text fields (`Style Name:`, `Creation Date:`, `Author:`, `Sample Size:`, `Grading Rule Table:`, `Units:`) as TEXT on layer 1. | General knowledge of the format; the page above does not list them. **To check against the standard before anyone relies on them commercially.** | `aama.py` |
| AutoCAD DXF R12 (AC1009) | The file structure (HEADER, TABLES, BLOCKS, ENTITIES; POLYLINE / VERTEX / POINT / LINE / TEXT / INSERT). | Autodesk's published DXF reference; the same writer as `export.py`'s DXF, which predates the 3D work. | `aama.py` via `export._Dxf` |
| glTF 2.0 (Khronos Group, an open format) | The binary file (`.glb`): header, JSON chunk, one buffer; meshes with positions, normals and a plain colour | From general knowledge of the format; checked by reading the file back with our own reader only | `view3d.glb`, `read_glb` |
| Not done: the 2010 revision's quality-validation layers 84-87 | - | - | the file says so in `aama.py`'s docstring |

Checked independently on 2026-12-12: ezdxf 1.4.5 (MIT, installed in a throwaway environment, not
bundled) opened the skirt, shirt and sport coat files with no errors and no fixes, every layer
and block intact.

## Libraries

The first column is the name a 3D module imports. A library that 3D code imports must be here
before the commit that imports it.

| Import | Package | Licence | Why |
|---|---|---|---|
| `numpy` | numpy | BSD-3-Clause | Arrays and geometry; already used by the whole app |
| `matplotlib` | matplotlib | Matplotlib licence (PSF-style, BSD-compatible) | Paths and pictures; already used by the whole app |

| `contourpy` | contourpy (comes with matplotlib) | BSD-3-Clause | The outline of a slice through the form, to measure it like a tape |
| `moderngl` | moderngl, with glcontext | MIT, MIT | Drawing with the graphics card, off screen, for the design window; without it `pane3d.py` draws with numpy |
| `PIL` | pillow | MIT-CMU (HPND) | The drawn picture into the window; already used by the whole app |

## Data

Anthropometric tables, fabric numbers and anything else measured. Who measured what, when and how.

| What | Source | Licence or permission | Used in |
|---|---|---|---|
| Body proportions the tape does not give (depth for girth, back curve, nape height, thigh, knee, calf, ankle, elbow) | Round-number estimates chosen by eye while writing `body3d.py`; not taken from any dataset. **To replace with published summary figures or the person's own depth readings.** | ours | `body3d.py` |
| Fabric weight, stretch and bending (`drape.FABRICS`) | Round-number guesses; no swatch has been measured and no other program's values were used. **To replace by 3D-12.** | ours | `drape.py` |

## Assets

| What | Made by | With |
|---|---|---|
| (none yet for 3D. The app's existing pictures in `assets/` are drawn by `tools/make_assets.py` from this app's own drafts.) | | |

## Decisions

| Date | Decision | Why |
|---|---|---|
| 2026-12-12 | No Triangle (Shewchuk's mesher), SMPL / SMPL-X / STAR, CGAL, MakeHuman code or FBX SDK | Their licences: non-commercial, GPL / AGPL, or proprietary (IMPROVEMENTS_3D.md, licence traps) |
| 2026-12-12 | The AAMA export is DXF R12 like `export.py`, not R13 | One writer for both DXF files, and R12 is what LibreCAD and the older pattern programs read. Revisit if a 3D program refuses it. |
| 2026-12-12 | Each piece's size is the person's name and there is no grading | Every pattern here is made for one person |
| 2026-12-19 | Seam graph hints are `G.seam3d(...)` calls in the builders, read only by `assemble3d` | The steps alone cannot say left/right layer, a closed band loop, a partial seam or a placement; the builder is where that knowledge belongs, and the 2D draft is untouched |
| 2026-12-19 | Interfacing runs have the extra role `bonded` (not `sewn` or `free`), and placements are part of shell connectivity | Interfacing is fused to its shell piece, and a patch pocket, flap, welt, belt loop or placket binding is held to its host by placement, not a stitched seam |
| 2026-12-28 | Posed 3D (3D-17) starts with our own joint landmarks and skin weights; the neutral form is unchanged. BVH motion may be imported from a file whose permission is recorded (CMU allows inclusion, not resale); AMASS/SMPL remain excluded, and MakeHuman code remains excluded (CC0 assets only after checking the exact version) | Range of motion without taking on a body-model or motion-data licence the app cannot meet. `docs/open_pattern_resources.md` lists the candidates and their terms. |
| 2026-12-28 | A person's own scan (OBJ, PLY) is read as a reference only: measured beside the typed numbers, never drafted from, dressed, kept or sent | Phone scans are a centimetre or two off and hold clothes and hair. Fitting our landmarks to a scan is the later option of phase 6, after the sewn muslin (3D-16). The readers are our own, from the published descriptions of both formats; no scan dataset is used, the tests use our own dress form |
