# Improvements still to make

Written 2026-11-10. Items keep the numbers they had when the list was first discussed;
1-5 are done or in hand (sew the vest, hand-test the design window, commit, paper count,
sleeves and collars following). Each item below says what is missing, where the code is,
a way to do it, and how to know it works. Run `run_selftest.bat` before every commit: it
must end with `ALL SELFTESTS HEADLESS PASS`.

A note that applies to all of them: **nothing drafted here has been sewn yet.** Whatever
the first vest teaches (ease, step order, notch positions) outranks this list. Fixes to
`drafting.body_block` carry over to every garment built on it.

## How the design code fits together

| File | What it holds |
|---|---|
| `tools/drafting.py` | `Piece` (seam, per-edge allowance, edge names, marks), `Garment` (pieces, steps, checks, `feature()` for optional details) |
| `tools/garments.py`, `coats.py`, `womens.py`, `muslin.py` | one builder per garment; each reads its switches with `design.opts(m, key)` |
| `tools/design.py` | `OPTIONS` per garment; outline edits (`apply_edits`); what follows an edit: `seam_pairs`, `layer_pairs`, `linked_edits`, `_sync_layers`, `attached_seams`, `refit_attached` |
| `tools/designer.py` | `Model` (no window: options, points, undo, save) and `open_designer` (the tk window) |
| `tools/preview.py` | flat front / back sketch built from the pieces |
| `tools/labels.py`, `paper.py` | print layout; labels placed page by page |

A person's file stores a design as `"design": {"<garment>": {"options": {...}, "edits": [...], "link": false}}`.
An edit is `{"piece", "at", "d", "r"}`: the point `at` on the drafted stitching line moves
by `d`, and the outline within `r` mm along the seam follows.

## 6. Move what is inside a piece

**Missing.** Dragging an outline point moves only the stitching line (and notches on it).
Pocket placements, flap lines, buttons, buttonholes, darts, the grain arrow and the label
anchor stay where they were drafted. A pocket cannot be dragged to a new place, and a side
seam pulled in can leave a pocket placement hanging over the edge.

**Where.** `Piece.lines`, `.texts`, `.buttons`, `.holes`, `.grain`, `.label_at` in
`drafting.py`; `design.apply_edits` only rewrites `pc.seam`, `pc.notches`, `pc.fold`.

**Direction.**
1. *Movable marks, the part worth doing first.* Give each placement a name when the
   builder draws it (for example `pc.mark("chest_pocket", lines=[...], texts=[...])`
   instead of appending to `pc.lines` directly), and add a second kind of edit:
   `{"piece", "mark", "d"}`, a plain shift of that group. In `designer.py`, pick a mark by
   clicking inside its outline and drag it; reuse `Model.push` / `set_d` for undo and
   nudging. Buttons are one mark per row: dragging the top or bottom button should respace
   the row (`np.linspace` between the ends), which is how the builders place them.
2. *Marks follow the outline.* For a mark that was not moved by hand, shift it by the
   displacement of the nearest stitching-line vertex, weighted down with distance from the
   seam (zero beyond about 80 mm), so a pocket 30 mm from a pulled side seam moves most of
   the way with it and one in the middle of the piece stays.
3. *Keep it legal.* After moving, check every mark is inside the stitching line by at
   least 10 mm (`matplotlib.path.Path.contains_points` on the seam, as `labels.py` does)
   and add a design note if not.
4. The pocket piece itself does not change when its placement moves, so no sewing step
   changes. A resized pocket is a different feature: leave it.

**Done when.** A selftest drags the vest's chest pocket 20 mm, rebuilds, and finds the
placement moved, still inside the front, the sketch (`preview.py`) showing it in the new
place, and the print labels (`labels.py`) still placed without overlap.

## 7. Linings follow the shell everywhere

**Partly done.** An edge drawn on the very same line in two layers now moves identically
(`design.layer_pairs` + `_sync_layers`): back and back lining armhole / side / shoulder,
sleeve and sleeve lining, front and facing neck. Sleeve linings and hood linings are
re-fitted with their shell twin (`refit_attached`).

**Missing.** Lining edges that are *not* on the shell's line do not follow:
- the back lining's centre back and neck (it has a 20 mm pleat, so it is shifted 10 mm);
- the front lining's `facing seam` when the facing's `inner` edge moves only partly;
- the sport coat's side-panel and two-piece sleeve linings, whose seams are drafted
  separately from the shell's;
- lining hems (deliberately shorter: the jump pleat).
The design selftest counts these: "N of the pulls leave a note about a lining seam".

**Where.** `coats.lining_set`, the lining block in `garments.make_sport_coat`.

**Direction.** Linings are derived from the shell, so derive them again instead of
editing them. Split each lined builder into "shell" and "lining from shell": run the
shell, apply the outline edits to the shell pieces only, then build the lining pieces from
the *edited* shell outlines (copy the edited run of each shared edge, keep the lining's own
rules: pleat at CB, shorter hems, facing seam = facing inner edge). That needs
`apply_edits` to run between the two halves: let a builder register a
`G.after_edits = callable` that `wardrobe.build_garment` calls after `design.apply_edits`,
and move the lining construction into it. Piece IDs must not change, so reserve them when
the shell is built (add the lining pieces empty, fill their outlines later).

**Done when.** The "lining" count in the design selftest is 0 and a new check passes for
the winter coat and the sport coat: after any shell edit, every lining seam is within
2 mm of the shell seam it sits behind (plus the drafted pleat and hem differences).

## 8. Named versions of a design

**Missing.** One design per garment per person. Trying a second vest overwrites the first,
and there is no way to see what a saved design looked like before.

**Where.** `design.for_garment` / `design.store`; `designer.Model.load` / `commit`;
`fit.measurement_code` (the stamp); output folders in `wardrobe.py` / `paper.py`
(`out/<person>/<garment>/`).

**Direction.**
- Store `"design": {"vest": {"current": "zip, no collar", "versions": {"<name>": {options, edits, link}}}}`.
  Read the old flat form as a single version called "my design" so existing files keep
  working (`design.for_garment` is the one place that reads it).
- Designer: a version box beside the garment box with New (copy of the current one),
  Rename, Delete, and "Standard" (no stored design) always present. Unsaved changes prompt
  exactly as switching garments does now.
- Output: put the version name in the stamp and on the cover page, and write each version
  to its own folder (`.../vest/zip, no collar/`), so two prints cannot be mixed. The stamp
  code already changes with the design.
- App: the garment card shows the current version name under the title.

**Done when.** A selftest makes two vest versions, switches between them, builds both, and
finds two folders with different piece counts and different stamp codes; an old-format
person file still loads.

## 9. The sketch everywhere

**Missing.** The front / back sketch exists only in the design window.

**Where.** `preview.views(G)` returns shapes; `preview.render_png` draws them with
matplotlib. Garment cards use static `assets/thumbs/*.png` from `tools/make_assets.py`.

**Direction.**
- *Booklet* (`wardrobe.write_booklet`): render `sketch.png` beside the cover text, plus the
  list from `design.describe()` when the design is not standard.
- *PDF page 1* (`paper.draw_cover`): draw the shapes straight onto the axes (vector, no
  PNG) in the free corner beside the page map; add a `draw(ax, shapes, x, y, w, h)` helper
  to `preview.py` so the designer, the booklet and the PDF share one drawing routine.
- *App cards*: when a person has a design for a garment, render the sketch at card size
  into the person's data folder (cache by stamp code) and show it instead of the stock
  thumbnail, with a small "your design" tag. Regenerate the stock thumbnails from
  `preview.py` too, so cards and sketches look alike.
- Improve the sketch where it is weakest: sport-coat lapel and side panel, two-piece
  sleeves, hoods, cuffs, pocket flaps as filled shapes.

**Done when.** The booklet and page 1 of the PDF of an edited vest show the edited
silhouette (selftest: sketch extent differs from the standard vest's), and
`preview.py --selftest` still passes for all garments.

## 10. Reprint only what changed

**Missing.** After a small edit the whole garment is re-nested and every page reprints.
`paper.py --pieces V2 V4` exists, but you have to know which pieces changed, and their
pages are a new layout, not replacements for the old ones.

**Where.** `paper.make_pdf`, `paper.shelf_pack`; the stamp from `fit.stamp`.

**Direction.**
- Write a manifest next to each PDF: stamp code, and per piece a hash of its cut line and
  marks plus the pages it occupied.
- On the next build, compare: list the pieces whose hash changed. Offer "print only the
  changed pieces" (a PDF with just those, nested on their own, cover page naming the
  pieces to throw away) alongside the full PDF.
- Do not try to patch pages into the old taped sheet: a changed outline moves its
  neighbours in the nest. Separate small sheets per changed piece are simpler and honest.
- In the designer, mark changed pieces on the board (a dot beside the name) using the same
  hash against the last *printed* manifest, so you can see what a change will cost in paper.

**Also here (was item 4): fewer pages.** `shelf_pack` places big pieces first, upright,
"as high as it fits". Try each piece at 0 and 180 degrees (and 90 for pieces without a
nap constraint; labels are placed by `labels.py`, so rotation no longer breaks them), run
a few orderings, and keep the shortest sheet. The button-front vest (9 rows, 6 blank
pages) is the test case.

**Done when.** Changing the vest's chest pocket option reports exactly the front and the
pocket piece as changed and produces a PDF with only those; the page count of the
button-front vest drops.

## 11. Guard the measurements

**Missing.** `fit.check_measurements` catches impossible values and wrong units, but a
plausible wrong number (chest taken over a jumper, inseam to the wrong point) passes, and
that is the usual reason a home-drafted pattern fails.

**Where.** `fit.py` (`check_measurements`, `ADJUSTMENTS`), the Measure page in `app.py`,
`compare.py` (compare with a garment you own), `muslin.py`.

**Direction.**
- *Measure twice.* Store a second reading per measurement (`"_second": {...}`); the form
  asks for it on a later day and flags any pair that differs by more than about 2%.
  Draft from the mean.
- *Proportion check.* Flag measurements more than about 2 standard deviations from what
  the others predict (chest from neck and shoulder, inseam from height, and so on). The
  amber notes exist; add the predicted value and the question to ask ("was this over
  clothing?").
- *A garment that fits is the best evidence.* Before the first build of a garment, the app
  offers the existing compare dialog and shows the finished chest / waist / length next to
  the favourite garment's. Make skipping it a deliberate click, not the default.
- *Record what was verified.* Stamp "measured twice", "compared with a garment",
  "muslin made" on the cover page, so a pattern says how far to trust it.

**Done when.** A person file with one measurement 6% off its second reading is flagged in
the form and on the cover page; the selftest's sample people still pass.

## 12. Fabric awareness

**Missing.** Layouts know width, nap and yardage (`wardrobe.layout_fabric`), nothing about
stripes, plaids, large prints, or how much a knit stretches.

**Where.** `wardrobe.layout_fabric` / `pack`, `Garment.fabrics`, the Output card in
`app.py`, the tee builder (`neckband = 85% of the neckline`, `ease=90`).

**Direction.**
- *Stripes and plaids.* Options: repeat along the length, repeat across the width, and
  "balanced or uneven". In the layout, snap each piece's position so its matching point
  falls on the same phase of the repeat as the piece it is sewn to: side-seam notch A on
  front and back, the armhole notch on the sleeve, centre front on a line. `seam_pairs`
  already says which pieces meet. Add the extra yardage this costs to the shopping list
  and print a MATCH line on each piece at the matching point (a new `STYLE` entry).
- *Knit stretch.* One number: how far 100 mm stretches comfortably. Scale the tee's
  neckband ratio and negative ease from it (85% suits about 30-40% stretch; a stable knit
  wants about 90%, a very stretchy one about 80%), refuse the tee below about 20% stretch,
  and print the assumed stretch on the cover with the "stretch 100 mm to here" gauge that
  commercial patterns carry.
- *One-way prints* are covered by the nap option; say so beside it.

**Done when.** A layout with a 50 mm stripe repeat puts the A notches of the vest front
and back on the same stripe (selftest on notch y modulo the repeat), and the tee's
neckband length changes with the stretch number.
