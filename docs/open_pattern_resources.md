# Open pattern, format and 3D resources

Reviewed 2026-12-28. These are places to learn from, exchange files with, and test against.
**A link is not permission to bundle.** Check the exact version's licence before copying code or
assets, and add a line to `docs/3d_sources.md` (and `THIRD_PARTY_LICENSES.txt` when software is
bundled). GPL/AGPL projects are references or separate tools, not code to paste into this app.
The clean-room rules in `IMPROVEMENTS_3D.md` still apply: no CLO/Style3D/Marvelous assets, code,
file formats or manual text.

## Patterns and pattern software

| Resource | What it is useful for here | Licence / caution |
|---|---|---|
| [FreeSewing](https://freesewing.eu/) and its [source on Codeberg](https://codeberg.org/freesewing/freesewing) ([GitHub mirror](https://github.com/freesewing/freesewing)) | A large parametric design catalogue, measurement-driven drafting, SVG export, and a possible source of test patterns. Also a good reference for a browser-based first-run experience. | MIT for the current monorepo; check the exact repository and any design assets before reuse. The old `joostdecock/core` repository has a different history. |
| [Seamly2D](https://github.com/seamly/Seamly2D) ([format discussion](https://github.com/FashionFreedom/Seamly2D/issues/15)) | Free desktop pattern CAD; `.val` / `.sm2d` patterns and `.vit` / `.vst` / `.smis` / `.smms` measurement files. A useful import target and source of real-world test files. | GPL-3.0-or-later for Seamly2D/SeamlyMe; SeamlyLayout has an MIT core. Do not copy GPL code into the app; implement the documented interchange ourselves. |
| [Pattern Projector](https://github.com/Pattern-Projector/pattern-projector) and its [core](https://github.com/Pattern-Projector/pattern-projector-core) | Tiled-PDF stitching (including auto stitch), layer/line-style controls, scaling and a very short browser onboarding. The best reference for making bought print-at-home PDFs easier to use. | The app repository is MIT; the core is AGPL-3.0. Study behaviour, implement our own algorithm, and do not copy the AGPL core. |
| [GarmentCode](https://github.com/maria-korosteleva/GarmentCode) ([project](https://igl.ethz.ch/projects/garmentcode/)) | A modular Python framework for parametric sewing patterns, with a different decomposition into components. Useful for free-form/component ideas and as a source of independent test cases. | MIT (`setup.cfg` and `LICENSE`). Check third-party components before bundling anything. |
| [GarmentCodeData](https://igl.ethz.ch/projects/GarmentCodeData/) ([paper](https://arxiv.org/abs/2405.17609)) | 115,000 synthetic made-to-measure garments with sewing patterns and 3D data: useful for robustness tests, pose tests and learning what a large pattern corpus looks like. | The dataset record has its own licence (reported as CC BY/CC BY-SA in different places); read the official download record and cite it before using or redistributing anything. Do not bundle by default. |
| [GitHub's sewing-patterns topic](https://github.com/topics/sewing-patterns) | Discovery of smaller open pattern projects and sample files for import tests. | Every repository has its own licence; many have none, which means no permission to copy. |

## 3D garment and cloth projects to study

These are references and interoperability targets, not new dependencies. Our 3D code stays
clean-room and the 2D drafts remain the source of truth.

| Resource | What it is useful for here | Licence / caution |
|---|---|---|
| [FashionCraft](https://github.com/opopina/fashioncraft) | Open 2D pattern drawing, sewing and GPU cloth, with a 104-bone skeleton and MakeHuman-based bodies. Useful for pose/retargeting ideas and test scenes. | MIT code; bundled MakeHuman assets keep their CC0 notice. Check its third-party notices before reusing anything. |
| [Muslin](https://github.com/opencodepers/muslin) | MIT cloth studio with rigged glTF/GLB animated drape, timeline scrubbing, fabric presets and mesh-state export. A useful reference for our pose/animation export and for testing GLB interoperability. | MIT. |
| [XRTailor](https://github.com/openxrlab/xrtailor) | GPU cloth engine with collision and automatic dressing, useful as a research reference for a future fast preview mode. | Apache-2.0. C++/CUDA, so not a drop-in replacement for the Python solver. |
| [Vitryne](https://github.com/H4kken/vitryne) ([import docs](https://docs.vitryne.app/imports_exports/imports)) | Documents how a modern tool imports Seamly/Valentina patterns and measurements; useful for understanding expected behaviour and test cases. | AGPL-3.0-or-later: reference only, not code for this app. |
| [MakeHuman assets](https://github.com/makehumancommunity/makehuman-assets) | CC0 base meshes, targets and skeletons for an optional, properly licensed avatar/body-scan experiment. | Assets CC0 since the 2020 change; MakeHuman code is AGPL. Check the exact asset version. Our v1 dress form remains our own. |
| [CMU Graphics Lab motion capture](http://mocap.cs.cmu.edu/) | Walking, sitting, reaching and other BVH motions to retarget onto our own form. Start with a few clips and our own landmark mapping. | The site says the data is free for research and may be included in commercially sold products, but not resold directly. Keep the source and permission text with any derived clips. |
| [AMASS](https://amass.is.tue.mpg.de/) and [SMPL](https://smpl.is.tue.mpg.de/) | Large motion/body-model research resources, useful for understanding the state of the art. | Non-commercial research licences. **Do not bundle or depend on them** (the decision in `docs/3d_sources.md`, 2026-12-12). |

## Formats and specifications

| Format | Reference | What to implement / watch |
|---|---|---|
| SVG 2 | [W3C SVG 2](https://www.w3.org/TR/SVG2/), [paths](https://www.w3.org/TR/SVG2/paths.html), [coordinates and units](https://www.w3.org/TR/SVG2/coords.html) | `viewBox`, physical `width`/`height`, nested transforms, `path` commands, layers/groups, style. Never guess scale: require an explicit size or calibration square. |
| DXF / AutoCAD | [Autodesk's DXF reference](https://help.autodesk.com/view/OARX/2024/ENU/?guid=GUID-7D07C886-FD1D-4A0C-A7AB-B4D21F18E484), [R12 DXF PDF](https://damassets.autodesk.net/content/dam/autodesk/www/developer-network/platform-technologies/autocad-dxf-archive/acad_r12_dxf.pdf) | Units (`$INSUNITS`), BLOCKS/INSERT, POLYLINE/LWPOLYLINE, SPLINE, ARC, CIRCLE, TEXT/MTEXT, layers and transforms. Keep R12 export; add a tested reader. |
| AAMA / ASTM D6673 | [ASTM page](https://astm.org/d6673-01.html), [layer summary used by this project](https://fabricesalvaire.github.io/Patro/resources/file-format/dxf-astm.html) | The standard was withdrawn in 2019 but is still the interchange that pattern CAD and 3D programs call AAMA/ASTM. Keep the layer mapping, document the fields we cannot verify, and test with independent readers. |
| glTF 2.0 / GLB | [Khronos glTF specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) | Units/axes, meshes, skinning and animation clips for posed garments; keep our own JSON as the source of truth. |
| PDF optional content | [pypdf writer documentation](https://pypdf.readthedocs.io/en/stable/modules/PdfWriter.html) | Size layers for multi-size PDFs. We already use pypdf to switch layers for projection; writing them is a separate, testable step. |

## Candidate libraries (only after a provenance review)

| Library | Why consider it | Licence / cost |
|---|---|---|
| [ezdxf](https://ezdxf.readthedocs.io/) | Robust DXF reading/writing across versions, including blocks, splines and units; already used once in a throwaway check for our AAMA output. | MIT. Check size and optional dependencies before adding it to the exe. |
| [svgelements](https://pypi.org/project/svgelements/) | Zero-dependency SVG path/transform parsing, useful for importing arbitrary SVG instead of writing a partial parser. | MIT. |
| [svgpathtools](https://github.com/mathandy/svgpathtools) | Alternative for Bézier path manipulation and flattening. | MIT. Choose one SVG library, not both. |

Decided 2026-12-28: neither ezdxf nor svgelements is bundled. `tools/pattern_io.py` reads both formats itself; the two
libraries were used once, in a throwaway folder, to check it against readers written by somebody else, and ezdxf wrote the
DXF files in `tests/formats`.

## A useful test corpus to assemble (with permission)

- Our own SVG, DXF and AAMA files, read back with assertions on units, layers, notches, grain and
  fold lines.
- One FreeSewing SVG with curves and a custom design; one Seamly `.val` + `.vit` pair; one plain
  DXF from a CAD program; one multi-size layered PDF; one print-at-home tiled PDF with known
  overlap; one A0/projector PDF; one raster-only PDF.
- One GarmentCode or GarmentCodeData pattern, if its licence permits, to compare the same garment
  across two independent drafting systems.
- A small set of CC0/permissively licensed motions (or our own recorded landmarks) for sitting,
  reaching and walking. Never use a dataset whose licence we cannot ship or explain.