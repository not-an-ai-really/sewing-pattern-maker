@echo off
rem Headless self-tests (no projector needed):
rem   1. keystone: homography + inverse warp round-trip, --sides handedness, fit, tiling;
rem      a bought PDF pattern: its layers, its true size through a tilted projector
rem   2. pattern_tool: rendered skirt / vest / collar / jacket geometry vs drafted dimensions
rem   3. wardrobe: seam-length checks for every garment (no files written)
rem   4. sweep: every garment for ~50 made-up bodies (sizes, shapes, fit styles); lengths follow height
rem   4b. shapes: every neckline, leg and skirt shape on twelve bodies: seams, what its name promises, 3D
rem   5. fit: the sample measurement files pass the measurement checks
rem   6. paper: page scale 1:1, nesting without overlaps, a 2-piece PDF, a 36 in roll,
rem      the reader's 100% setting, a test page and a reprint of one tile page
rem   7. export: SVG + DXF of the shirt read back: sizes true, same layout in both;
rem      the AAMA / ASTM pattern DXF of three garments read back: layers, notches, quantities
rem   7a. pattern_doc: the common piece/garment document, curves and validation
rem   7b. freeform: custom pieces, a moved dart, a whole garment on the blank board
rem   7c. pattern_io: the files in tests\formats, every garment's own SVG / DXF / AAMA read back, broken files refused,
rem      imported pieces saved, built, printed and projected
rem   7d. pdfjoin: sheets cut into pages in eleven ways and joined again
rem   7e. seamly, measures: patterns drafted from measurements, measurement files of other programs
rem   7f. cutter, sizes: files for cutting machines and plotters, several sizes in one PDF
rem   7g. mesh: OBJ files, and a body scan as a reference
rem   7h. library, share, trust: patterns from elsewhere as they were set up, a design for a friend, what is known of a pattern
rem   7b. provenance: every bundled library's licence text, the 3D sources log
rem   8. safe output: index fit/adjust, shared measurement gate, JPG frames, import order
rem   9. app helpers: output options, fit merge/clamp, preview, projector geometry, start page
rem   9b. people: several windows saving one person's file, the versions kept from before
rem   9c. edges: whole edges and corners pulled out and in on six garments: what is sewn to them goes along
rem   9d. finished: the finished measurements follow a pulled hem or side seam
rem   9e. pockets: the garments' own pockets and buttons in other sizes and turned: pieces, words, body and sketch
rem   9f. linings: every lining of every garment on five bodies: seams, steps, the shell as without; pulled edges take it along
rem  10. design: every option combination of every garment drafts, outline edits, linked seams,
rem      the editor's model (no window), the front/back garment sketch
cd /d "%~dp0"
echo === keystone selftest ===
python tools\keystone.py selftest || goto fail
echo === a PDF pattern on the projector: layers, true size through a tilted projector ===
python tools\pdfpattern.py --selftest || goto fail
echo === pattern_tool selftest ===
python tools\pattern_tool.py selftest || goto fail
echo === wardrobe seam checks ===
python tools\wardrobe.py --check --measurements models\measurements.json || goto fail
echo === wardrobe seam checks, sample woman + sample man ===
python tools\wardrobe.py --check --measurements models\womens_sample.json || goto fail
python tools\wardrobe.py --check --measurements models\mens_sample.json || goto fail
echo === size sweep: ~50 made-up bodies x every garment x fit styles ===
python tools\sweep.py || goto fail
echo === necklines, legs and skirts: every shape on twelve bodies, measured, in 3D ===
python tools\shapes_selftest.py || goto fail
echo === lengths typed and shown in in, cm and mm ===
python tools\lengths.py --selftest || goto fail
echo === measurement checks: the three sample files ===
python tools\fit.py models\measurements.json || goto fail
python tools\fit.py models\mens_sample.json || goto fail
python tools\fit.py models\womens_sample.json || goto fail
echo === words, notches and grain arrows on the projected pieces ===
python tools\labels.py --selftest || goto fail
echo === paper selftest ===
python tools\paper.py --selftest || goto fail
echo === export selftest: SVG + DXF read back ===
python tools\export.py --selftest || goto fail
echo === common piece document: pieces and garment documents, curves, validation ===
python tools\pattern_doc.py --selftest || goto fail
echo === free-form pieces and operations: custom pieces, a moved dart, a blank board ===
python tools\freeform.py --selftest || goto fail
python tools\freeform_selftest.py || goto fail
echo === patterns from other programs: SVG, DXF and AAMA files read, our own read back, broken ones refused ===
python tools\pattern_io.py --selftest || goto fail
echo === print-at-home PDFs joined: pages in their places, the step, the joined sheet, files that cannot be joined ===
python tools\pdfjoin.py --selftest || goto fail
python tools\seamly.py --selftest || goto fail
python tools\measures.py --selftest || goto fail
python tools\cutter.py --selftest || goto fail
python tools\sizes.py --selftest || goto fail
python tools\mesh.py --selftest || goto fail
echo === the pattern library, shared projects, and what is known of a pattern ===
python tools\library.py --selftest || goto fail
python tools\share.py --selftest || goto fail
python tools\trust.py --selftest || goto fail
echo === AAMA / ASTM pattern DXF read back: layers, notches, grain, folds, quantities ===
python tools\aama.py --selftest || goto fail
echo === provenance: licences of everything bundled, the 3D sources log ===
python tools\provenance.py --selftest || goto fail
echo === 3D: every piece of fabric as cut, and the seam graph between them ===
python tools\assemble3d.py --selftest || goto fail
echo === 3D: the dress form, and a T-shirt sewn and hung on it ===
python tools\body3d.py --selftest || goto fail
python tools\drape.py --selftest || goto fail
echo === the garment on the body in the design window: the live drape, the view, pockets and buttons on it ===
python tools\live.py --selftest || goto fail
python tools\pane3d.py --selftest || goto fail
python tools\trim3d.py --selftest || goto fail
echo === pockets, buttons and zips put on by hand ===
python tools\parts.py --selftest || goto fail
echo === random design work on every garment ===
python tools\stress.py --selftest || goto fail
echo === safe output: index fit/adjust, measurement gate, JPG frames, import order ===
python tools\safe_output_selftest.py || goto fail
echo === a person's file: several windows saving in turn, the versions kept from before ===
python tools\people.py --selftest || goto fail
echo === how far a length of muslin goes ===
python tools\yards.py --selftest || goto fail
echo === a fabric tested at the kitchen table, in the 3D view ===
python tools\cloth.py --selftest || goto fail
echo === the sewn garment as an open file ===
python tools\g3d.py --selftest || goto fail
echo === what is being sewn, and the fabric on the shelf ===
python tools\projects.py --selftest || goto fail
echo === is there a newer version, and a file about a problem ===
python tools\update.py --selftest || goto fail
python tools\problem.py --selftest || goto fail
echo === a phone as the projector's remote control ===
python tools\remote.py --selftest || goto fail
echo === the body moves, and the garment with it ===
python tools\poses.py --selftest || goto fail
echo === outfits ===
python tools\outfits.py --selftest || goto fail
echo === where the app keeps its files ===
python tools\folders.py --selftest || goto fail
echo === which measurements each garment needs ===
python tools\needs.py --selftest || goto fail
echo === what was sewn, what one sees on it, and the corrections that follow ===
python tools\sewn.py --selftest || goto fail
python tools\wear.py --selftest || goto fail
echo === whole edges and corners: what is sewn to them goes along ===
python tools\edges.py --selftest || goto fail
echo === finished measurements that follow the pulled edges ===
python tools\finished.py --selftest || goto fail
echo === the garments' own pockets and buttons, larger, smaller and turned ===
python tools\pockets.py --selftest || goto fail
echo === linings: every garment that can have one, and its edges pulled ===
python tools\linings.py --selftest || goto fail
echo === app helpers: output options, fit merge, preview, projector geometry, start page ===
python tools\p2_selftest.py || goto fail
echo === design options + outline edits, and the designer's editing model ===
python tools\design.py || goto fail
python tools\designer.py --selftest || goto fail
python tools\preview.py --selftest || goto fail
echo === the app window: form read-back, units, bust-dart block, option folds (opens for about 2 s) ===
python tools\ui_selftest.py || goto fail
echo ALL SELFTESTS HEADLESS PASS
exit /b 0
:fail
echo HEADLESS FAIL
exit /b 1
