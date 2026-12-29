# Free-form pieces (IMPROVEMENTS.md, 59)

The design window can hold pieces that no garment builder made. They are saved with the
garment's design version, so they have undo, named versions, stamp codes, print/changed
tracking and 3D output like any other design change.

## In the window

- **Draw piece** — click the corners on the board, **Enter** to close, **Esc** to stop.
  The new piece is a polygon with 10 mm allowance, a grain arrow, one cut of main fabric,
  and edges named `edge 1`, `edge 2`, ... . Pull its edges and corners like any other piece.
- **Piece options…** — name, fabric, cut count and cutting instruction, its place in the 3D
  view, grain (lengthwise/crosswise), and a fold edge (the allowance on that edge becomes 0).
- **Add seam…** — choose two piece/edge pairs. Each becomes a sewing step with the usual
  machine-specific wording and an explicit entry in the seam graph. **Dart…** moves a
  dart to another seam as a saved operation. **Delete** removes a custom piece.
- **Import a pattern file…** (SVG, DXF, Seamly) — pieces from a file made elsewhere, on this board or a blank one. A
  window asks what the file does not say (its size, what a layer holds, the allowance) and shows
  the pieces first. One import is one step to undo. The edges are named `edge 1`, `edge 2`, ...
  from corner to corner, and **Add seam…** offers them by those names.
- **Blank board** — a `custom` garment with no builder pieces. Draw the pieces, pair their
  seams, save, and Make/Print/Project/3D see them.

## In the person's file

A version has `freeform` beside `options` and `edits`:

```json
"freeform": {
  "pieces": [ { "id": "X1", "name": "FRONT", "custom": true,
                "cuts": [{"fabric": "self", "count": 1, "how": "single"}],
                "seam": [[0,0],[400,0],[400,500],[0,500]],
                "sa": [10,10,10,10], "edges": ["waist","right","hem","left"],
                "grain": {"a": [200,100], "b": [200,400]},
                "fold": [], "notches": [], "lines": [], "place": "front" } ],
  "seams": [ {"a": {"piece":"FRONT","edge":"left"},
              "b": {"piece":"BACK","edge":"left"}, "title":"Left side"} ],
  "steps": [],
  "ops": [ {"op":"move_dart","piece":"FRONT","dart":0,"edge":"shoulder"} ],
  "auto_steps": true
}
```

`freeform.clean()` is the gate: malformed pieces, crossing outlines, missing fabric and
unknown operations are left out rather than being allowed to reach a cutting file.

## The common document

`pattern_doc.py` is the import/export-neutral layer. `piece_to_doc` / `piece_from_doc` and
`garment_to_doc` / `garment_from_doc` convert between the app's `Piece`/`Garment` and plain
JSON. A piece keeps its cut and stitch outlines, per-edge allowances, line/arc/quadratic/cubic
path (flattened only for the polyline renderer), notches, grain, folds, internal lines, text,
fabric and stable id. `validate_piece` / `validate_garment` refuse an open or crossing outline,
a fold with no fold line, a missing fabric, or a seam that names a piece/edge that is not there.

An imported piece can have a cut line of its own (`explicit_cut`, with `cut_of`: a code of the
stitching line, allowances and fold it belongs to). It goes along when the piece is moved, turned
or mirrored. Once the outline, an allowance or the fold is changed, the code no longer fits and the
cut line is worked out from the allowances like any other.

## Vector editing and pattern operations

`freeform_edit.py` works on the same piece documents: add/delete/move/smooth/corner anchors,
curve segments and handles, a smooth outline, mirror and duplicate, per-edge allowances,
notches and marks, slash-and-spread, lengthen/shorten, flare/gather, and split/join. The
window reaches them from **Edit points**, **Ops…**, **Marks…**, **Allowances…**
and **Steps…**. `freeform.KINDS` lists the saved operations; `apply_ops` replays them on the
drafted garment. **Suggest** ranks seam partners by edge length. Check the proposed edges
and click **Add seam** to accept. Direction, notch matches and layer are sewing instructions.
Opening **Steps…** leaves the design unchanged. The first edit saves the current instructions
and their order. Seams added later appear at the end.

### Cuts drawn on the piece

In **Ops...**, **Draw it on the piece...** takes two clicks; the line runs from outline to outline, at any angle, and snaps to
points and edges. It is saved as two places in the piece's own mm.

| Operation | What the line does |
|---|---|
| Open from a hinge | The cut opens by the amount at the first click and hangs together at the second. The side without the fold (else without the grain arrow, else the smaller one) turns. The opening becomes part of the edge it is in; no other seam changes its length. |
| Slash and spread, Lengthen / shorten | What lies beyond the line (right of it, or below it) moves straight away from it. |
| Split piece | Two pieces, `... A` and `... B`, left or upper one first. Each gets a notch with the same new letter at the new seam, which is named `split`. |

Marks go with the side they are on. An internal line over the cut is cut as well, or drawn on across an opening. A dart under
the cut is refused by the hinge; a split drops it and says so. Joining keeps the marks of both pieces, without the notches of
the seam that is gone. A panel that loses the fold edge becomes a mirrored pair.

### Seams in the 3D view

The 3D view meets notches with the same letter. Two edges that are sewn together and have as many notches without letters, at
the same places within 3 % of the edge, get letters when the garment is built; the saved pieces are not changed. The layer of a
seam (`shell`, `lining`) limits it to the copies cut from that fabric; without one, every layer is sewn. `facing` and
`interfacing` are words in the step only.

## What is not there yet

A seam joins whole named edges, not a stretch of one. A dart under a cut has to be moved first. Full cloth simulation
of every custom piece remains open. No garment made with these operations has been sewn yet.
