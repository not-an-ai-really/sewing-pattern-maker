# Files for the import tests

Read by `tools/pattern_io_selftest.py`; `expected.json` says what must come of each. The shapes are our own, laid
out the way other programs write their files, so nothing here is anybody's pattern.

| File | Written like |
|---|---|
| `inkscape_layers.svg` | Inkscape: mm, named layers, one moved, one hidden |
| `illustrator_points.svg` | Illustrator: no real size (72 per inch), entities, ids for layers |
| `sizes_in_layers.svg`, `sizes_on_one_layer.svg` | a pattern in three sizes, one inside the other |
| `freesewing_style.svg` | a FreeSewing 4 export: its groups, classes, markers, an allowance left open at the fold |
| `crosswise_fold.svg` | pieces on the fold: a grain line a little off it, and one across it |
| `crossed_outline.svg`, `picture_only.svg` | what has to be refused |
| `cad_lines_r12.dxf` | an old CAD drawing: loose lines and arcs, one drawn twice, no units |
| `cad_blocks_mm.dxf` | a newer one: blocks turned and mirrored, bulges, a spline, a layer switched off |
| `aama_inches.dxf` | an apparel CAD's AAMA / ASTM DXF in inches |

The DXF files were written with ezdxf 1.4.5 (MIT), so that the reader is not tested on this app's own writer. It is not
needed to run the tests.
