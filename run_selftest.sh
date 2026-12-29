#!/bin/bash
# The same headless self-tests as run_selftest.bat, for a Mac (or Linux):   ./run_selftest.sh
# PYTHON=... picks the Python (default python3). Ends ALL SELFTESTS HEADLESS PASS.
set -u
cd "$(dirname "$0")"
PY="${PYTHON:-python3}"

step() {
    echo "=== $1 ==="
    shift
    "$@" || { echo "HEADLESS FAIL ($*)"; exit 1; }
}

step "keystone selftest" "$PY" tools/keystone.py selftest
step "a PDF pattern on the projector: layers, true size through a tilted projector" "$PY" tools/pdfpattern.py --selftest
step "pattern_tool selftest" "$PY" tools/pattern_tool.py selftest
step "wardrobe seam checks" "$PY" tools/wardrobe.py --check --measurements models/measurements.json
step "wardrobe seam checks, sample woman" "$PY" tools/wardrobe.py --check --measurements models/womens_sample.json
step "wardrobe seam checks, sample man" "$PY" tools/wardrobe.py --check --measurements models/mens_sample.json
step "size sweep: ~50 made-up bodies x every garment x fit styles" "$PY" tools/sweep.py
step "lengths typed and shown in in, cm and mm" "$PY" tools/lengths.py --selftest
step "measurement checks: models/measurements.json" "$PY" tools/fit.py models/measurements.json
step "measurement checks: models/mens_sample.json" "$PY" tools/fit.py models/mens_sample.json
step "measurement checks: models/womens_sample.json" "$PY" tools/fit.py models/womens_sample.json
step "words, notches and grain arrows on the projected pieces" "$PY" tools/labels.py --selftest
step "paper selftest" "$PY" tools/paper.py --selftest
step "export selftest: SVG + DXF read back" "$PY" tools/export.py --selftest
step "common piece document: pieces and garment documents, curves, validation" "$PY" tools/pattern_doc.py --selftest
step "free-form pieces and operations: custom pieces, a moved dart, a blank board" "$PY" tools/freeform.py --selftest
step "free-form vector edits, split and join, and sewing steps" "$PY" tools/freeform_selftest.py
step "patterns from other programs: SVG, DXF and AAMA files read, our own read back, broken ones refused" "$PY" tools/pattern_io.py --selftest
step "print-at-home PDFs joined: pages in their places, the step, the joined sheet, files that cannot be joined" "$PY" tools/pdfjoin.py --selftest
step "Seamly and Valentina patterns drafted from measurements" "$PY" tools/seamly.py --selftest
step "Files for cutting machines and plotters" "$PY" tools/cutter.py --selftest
step "Several sizes in one PDF, each a layer" "$PY" tools/sizes.py --selftest
step "3D files of other programs, a body scan as a reference" "$PY" tools/mesh.py --selftest
step "the pattern library: each pattern as it was set up" "$PY" tools/library.py --selftest
step "shared projects: a design without the person" "$PY" tools/share.py --selftest
step "what is known of a pattern, and what is not" "$PY" tools/trust.py --selftest
step "measurement files of other programs" "$PY" tools/measures.py --selftest
step "AAMA / ASTM pattern DXF read back" "$PY" tools/aama.py --selftest
step "provenance: licences of everything bundled, the 3D sources log" "$PY" tools/provenance.py --selftest
step "3D: every piece of fabric as cut, and the seam graph" "$PY" tools/assemble3d.py --selftest
step "3D: the dress form" "$PY" tools/body3d.py --selftest
step "3D: every garment placed, some sewn and hung on the form" "$PY" tools/drape.py --selftest
step "the design window's live drape" "$PY" tools/live.py --selftest
step "the garment on the body: drawing it, and the place under the mouse" "$PY" tools/pane3d.py --selftest
step "pockets, buttons and zips on the cloth" "$PY" tools/trim3d.py --selftest
step "pockets, buttons and zips put on by hand" "$PY" tools/parts.py --selftest
step "random design work on every garment" "$PY" tools/stress.py --selftest
step "safe output: index fit/adjust, measurement gate, JPG frames, import order" "$PY" tools/safe_output_selftest.py
step "a person's file: several windows saving in turn, the versions kept from before" "$PY" tools/people.py --selftest
step "how far a length of muslin goes" "$PY" tools/yards.py --selftest
step "a fabric tested at the kitchen table, in the 3D view" "$PY" tools/cloth.py --selftest
step "the sewn garment as an open file" "$PY" tools/g3d.py --selftest
step "what is being sewn, and the fabric on the shelf" "$PY" tools/projects.py --selftest
step "is there a newer version" "$PY" tools/update.py --selftest
step "a file about a problem, without names" "$PY" tools/problem.py --selftest
step "a phone as the projector's remote control" "$PY" tools/remote.py --selftest
step "the body moves, and the garment with it" "$PY" tools/poses.py --selftest
step "outfits" "$PY" tools/outfits.py --selftest
step "where the app keeps its files" "$PY" tools/folders.py --selftest
step "which measurements each garment needs" "$PY" tools/needs.py --selftest
step "what was sewn, what one sees on it, and the corrections that follow" "$PY" tools/sewn.py --selftest
step "whole edges and corners: what is sewn to them goes along" "$PY" tools/edges.py --selftest
step "finished measurements that follow the pulled edges" "$PY" tools/finished.py --selftest
step "the garments' own pockets and buttons, larger, smaller and turned" "$PY" tools/pockets.py --selftest
step "linings: every garment that can have one, and its edges pulled" "$PY" tools/linings.py --selftest
step "app helpers: output options, fit merge, preview, projector geometry, start page" "$PY" tools/p2_selftest.py
step "design options + outline edits" "$PY" tools/design.py
step "the designer's editing model" "$PY" tools/designer.py --selftest
step "the garment sketch" "$PY" tools/preview.py --selftest
step "the app window: form read-back, units, bust-dart block, option folds (four windows side by side, half a minute)" "$PY" tools/ui_selftest.py
echo "ALL SELFTESTS HEADLESS PASS"
