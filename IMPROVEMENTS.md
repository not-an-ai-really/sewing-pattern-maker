# Improvements still to make

Written 2026-11-10. Items keep the numbers they had when the list was first discussed;
1-5 are done or in hand (sew the vest, hand-test the design window, commit, paper count,
sleeves and collars following). Each item below says what is missing, where the code is,
a way to do it, and how to know it works. Run `run_selftest.bat` before every commit: it
must end with `ALL SELFTESTS HEADLESS PASS`.

Items 13-24 were added 2026-11-27 after a review of the app against other pattern tools:
FreeSewing (made-to-measure in the browser), Pattern Projector (projecting PDFs), Bootstrap
Fashion / Lekala (custom-fit patterns to order), Seamly2D / Valentina (parametric pattern
CAD), CLO3D (3D fit) and Tailornova (designs from a library of parts). The same review
found that garment lengths did not follow height; that is fixed (commit 753fc93).
Items 25-28 were added 2026-11-28 (PDF patterns on the projector, shrinkage and saved
fabrics, four more garments, steps for the machine you have). Item 29 (a 3D fit preview,
2026-12-12) has its own file, `IMPROVEMENTS_3D.md`. Items 30-32 were added 2026-12-25: the
design screen with the flat pieces and the garment on the body side by side, moving seams on
either, and pockets, buttons and zips by drag and drop. Items 33-45 were added 2026-12-26 after a
review of the whole app. Items 46-51 are what the user asked for on 2026-12-26: whole edges, scaling and turning,
linings, more drag and drop in both views, a whole outfit from body measurements alone, muslins for ten yards.

A note that applies to all of them: **the vest has been sewn and worked (2026-11-28); the rest
of the wardrobe has not been sewn yet.** Whatever the next garment teaches (ease, step order,
notch positions) outranks this list. Fixes to `drafting.body_block` carry over to every garment
built on it.

## What is next (2026-12-27)

The five steps planned on 2026-12-25 are done: every garment in 3D (3D-13), the design screen with the flat pieces and the
garment on the body (30), moving seams on either (31), pockets, buttons and zips by drag and drop (32), and the visible
details in 3D: darts, waistbands, collars, lapels, hoods, cuffs, storm flaps, belt loops (3D-13).

**Now it is the sewing's turn.** The top muslin (`muslin_top`), compared with its drape (3D-16), is the only real test of the
block and of the 3D view, and it outranks everything below. What it teaches (ease, neckline, shoulder) carries over to
every garment built on the block.

**Asked for by the user on 2026-12-26: items 46-51** (at the end of this file). All done on 2026-12-27.
Ten yards of muslin are on the way: sew the muslins first.

From the review of the whole app on 2026-12-26: items 33-45, all done (45 but for the chest pocket's place). The 3D list went on from there: a fabric tested at the
kitchen table hangs that way (3D-12), every 3D view says whether it was ever compared with a sewn garment (3D-16), the sewn garment as an open file (3D-4).

**What is still open, and what it waits for:**

| What | Item | Waits for |
|---|---|---|
| Sew the top muslin, the T-shirt and the skirt, and compare them with the 3D view | 3D-16, `docs/3d_validation.md` | sewing |
| Test the trousers' crotch on a sewn `muslin_pants` | 45 | sewing |
| Weigh, stretch and bend real swatches of calico, shirting, denim, jersey, rib and fleece, for presets that are not guesses | 3D-12 | swatches and a kitchen scale |
| Where the shirt's chest pocket belongs | 45 | the user's decision |
| The Mac version | - | on hold, see below |
| Three friends try it, and a real phone as the projector's remote | 61, 63, `docs/friends_test.md` | people, a phone |
| A certificate that signs the .exe; the first release on GitHub | 63, `docs/release.md` | the user (it costs money, and it is public) |
| Translation; labels for screen readers | 63 | which language; another window toolkit |
| Sample patterns of other designers | 60 | their permission |
| Short films of calibrating and of moving a dart | 63 | a projector to film; not begun |
| Calibrate the projector from a photo; split `app.gui()` | 13.6, 23 | put off by the user, see below |
| Sew an armhole without a sleeve (T-shirt's band, blouse's bias tape): how far in the shoulder ends and how long the band is are worked out, not tried | 49 | sewing |

**Decided by the user and done 2026-12-26:** the women's fitting bodice's side seam runs straight to the hem; the sport coat's
side panel and its lining have the full 15 mm at the sharp tip (`drafting._square_tip`, which holds for tips that a pull
makes too); the crotch of all trousers was checked and corrected (`drafting.crotch_room` for seats over 1020 mm,
`garments.square_to` for the join at the inseam). All of it is tested in `p2_selftest.py`, the allowance on every piece
without exceptions. The crotch is worked out from the ANSUR II survey and still wants a test sew (`muslin_pants`).

**On hold:** the Mac version, until there is feedback from Anika. The Mac disk images are from
2026-11-29 and have none of the work since. New code keeps to what runs on a Mac too, but
nothing is built or tested there meanwhile. **Put off as before:** calibrating the projector
from a photo (13.6) and splitting `app.gui()` (23).

## Faults in the patterns, seen in 3D: corrected 2026-12-26

The jeans' back pockets (marked at the crotch), the jeans' coin pocket (marked outside the pocket opening, sewn on too late, its
switch without effect) and the left waistband of all trousers (not mirrored). The change log in `README.md` names the
pieces to reprint; `p2_selftest.py` checks all three on three bodies.

## Review follow-up, 2026-12-03

Done from the code review: `output_safety.py` is the shared gate for wardrobe, paper and export
(failed seam checks are not written; `--force` stamps every piece); wardrobe output is staged
and promoted only when complete; non-finite second readings are refused; corrupt app settings
and person files are moved aside and logged; the app builds each garment once for pieces, PDF
and SVG/DXF; opening a PDF no longer silently updates the print baseline; `app.py --help` and
`--version` work; `--width` errors are friendly; roll `--printed`, stale per-piece SVG exports
and empty `--only` are fixed. `keystone.py` takes an independent `--check` centre or a sixth
`d24` tape length, and refuses a pattern PNG with no dpi metadata. The main line is Windows:
`.github/workflows/windows.yml` runs the suite and builds the .exe; the Mac workflow (`mac.yml`)
runs only for a tag `mac-*` or by hand.

Still to do: the physical fit testing above (the biggest remaining risk), and splitting
`app.gui()` into page classes (item 23). The new one-build pipeline is the place to start that
split.

## How the design code fits together

| File | What it holds |
|---|---|
| `tools/drafting.py` | `Piece` (seam, per-edge allowance, edge names, marks), `Garment` (pieces, steps, checks, `feature()` for optional details) |
| `tools/garments.py`, `coats.py`, `womens.py`, `muslin.py` | one builder per garment; each reads its switches with `design.opts(m, key)` |
| `tools/pattern_doc.py`, `tools/freeform.py` | the import/export-neutral piece/garment document; custom pieces, their seam steps and saved operations |
| `tools/pattern_io.py`, `tools/import_window.py` | SVG / DXF / AAMA files made elsewhere read into such documents; the window that asks what the file does not say |
| `tools/design.py` | `OPTIONS` per garment; outline edits (`apply_edits`); what follows an edit: `seam_pairs`, `layer_pairs`, `linked_edits`, `_sync_layers`, `attached_seams`, `refit_attached` |
| `tools/designer.py` | `Model` (no window: options, points, undo, save) and `open_designer` (the tk window) |
| `tools/preview.py` | flat front / back sketch built from the pieces |
| `tools/labels.py`, `paper.py` | print layout; labels placed page by page |

A person's file stores a design as `"design": {"<garment>": {"options": {...}, "edits": [...], "link": false}}`.
An edit is `{"piece", "at", "d", "r"}`: the point `at` on the drafted stitching line moves
by `d`, and the outline within `r` mm along the seam follows.

## 6. Move what is inside a piece

**Done 2026-11-27.** As planned, with these differences: marks are found from the drawing
(`design.marks`: placement / pocket / slit lines that lie within 16 mm of each other, the
words inside them or nearest to them, and each piece's buttons and buttonholes as one row)
instead of being named by every builder, so no builder had to change for it; lines drawn
on the outline itself (slant pocket openings, slits, zip ends) are not marks. Placements
are kept 6 mm inside (not 10), the value the drafts already used. Building it showed that
many placements did not fit their piece at all on small or short bodies (and the sport
coat's chest welt crossed the armhole even on the reference body), so builders now place
pockets with `drafting.fit_inside` and the sweep checks every placement on every body.
The rest of this item is the original plan, kept for reference.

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

**Done 2026-11-27**, more simply than planned below: linings and facings are drafted in the
same coordinates as the shell piece they sit behind, so instead of re-deriving them from the
edited shell, every lining point takes the displacement of the matching point of its shell
twin (`design._sync_linings`: same edge name, within 30 mm), and every facing point drawn on
the shell's outline moves with it (`design._sync_facings`). The drafted pleat and hem
differences are kept exactly; the selftest pulls every shell edge of the winter coat and
sport coat and finds every lining point within 0.02 mm of its drafted place. A lining cut on
the fold cannot follow the shell across the fold: its pleat takes that up, with a note. No
builder changed.

**Was partly done.** An edge drawn on the very same line in two layers now moves identically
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

**Done 2026-11-27**, as planned. A version you named is kept even when it is reset to the
standard design (only the unnamed "my design" disappears then), and a file with only that
one design is written in the old form, so existing files and their stamp codes do not change.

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

**Done 2026-11-27**; the last bullet done 2026-11-28: the sport coat's lapel folds back on
its roll line with the collar rising from the notch; its side panel shows in both views
(bent onto the panel seam, so the waist shaping shows) and its shaped centre back is drawn
straight; sleeves take the body's armhole as their cap (no more gap under the arm) and
their size from all their pieces (a two-piece sleeve was drawn half as wide; from the back
it shows its back seam and vent buttons); cuffs are bands the sleeve gathers into; hoods
are drawn up, with the face opening; flaps, welts and storm flaps are filled. The sketch
found a drafting fault, fixed with it: the sport coat's pocket mouth ran across the side
panel seam by the block, so sewn it was the waist shaping shorter (or longer) than its
170 mm flap; it now runs 170 mm as sewn (a check in every build), shorter (flap, jetting
and bag with it) on the smallest coats, whose side panel is too narrow there. `preview.draw` /
`draw_views` / `sketch_png` are the one drawing routine; page 1 has the sketch at the top
right (under the 4 in square there was no room on Letter paper); the app draws a person's
own design for its card in a background thread, cached by stamp code in
`Documents\Sewing Patterns\cache`.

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

**Done 2026-11-27**, as planned, with one addition: "changed" is measured against the print
you have, not the previous build (`.printed.json`: the first build, then whatever you last
opened from the app's print buttons or marked with `paper.py --printed`), so two builds in a
row do not hide a change. Pieces are compared by name (ids can shift). Fewer pages: each
piece may take any quarter turn (on paper the grain arrow shows the grain) and three orders
are tried (`paper.best_pack`); packing takes ~8 s per garment instead of ~0.5 s.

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

**Done 2026-11-27**, as planned. "A fitting muslin" counts as done once corrections have
been recorded on the Fit page; "compared" once the compare dialog has run for a garment
(`"_checks"` in the person's file). Proportion notes use the existing ratio ranges (not
standard deviations) and add the predicted value and the question to ask.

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

**Done 2026-11-27.** Stripes and plaids as planned (one matching notch per piece: a rigid
piece can match one point, so a sleeve matches the front armhole notch, not the back one).
Knit stretch is a T-shirt design option rather than a fabric setting, so it is saved with
the person's design; it sets the neckband only (the T-shirt has positive ease, so there is
no negative ease to scale), and the option's lower limit (20%) is the refusal.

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

## 13. Projector: steer from the viewer

**Partly done 2026-11-27.** Done: 1 (one viewer: `keystone.Viewer`, used by `show` and the
app), 2 (calibrate on the mat: `keystone.py matcal`, a `--calib` file for gauge / tile; the
selftest recovers a tilted projector's quad exactly from the four nudged corners), 5 (switch
the room light live: L; frames are made in the classic style, `frames.json` beside them
gives their scale), and a mirror image of every piece (`tile --mirror`, made before the warp
so it is true on the fabric). 2026-11-28: the mat calibration is in the app (aiming "On a
cutting mat", `keystone.MatCal` as a window of the app's); 3 (`keystone.LiveModel`: pieces
kept at their own scale and warped as shown, in stops with overlap like tiles; arrows move
the pattern 50 mm on the floor, R turns, M mirrors, C puts back, +/- line weight; the app
shows pieces this way, `keystone.py live` too); 4 (`layout_item`: the cutting layout of
every fabric, "Show the cutting layout" in the app, stepped along the fabric, each step
drawing the last one's edge). Found on the way and fixed: corners measured with y toward
you (the app's own example) and every mat calibration projected a mirror image
(`floor_frame`). Still to do: 6 (calibrate from a photo); it wants real phone photos of a
projected sheet on a mat to tune the bracket and grid detection against, and the mat
calibration already removes the tape.

**Missing.** The viewer goes next / back / first / last / blank and nothing else. A tilted
projector is calibrated by tape-measuring five lengths and typing them in. Frames are made
piece by piece; a big piece is tiled and the fabric slid to chalked marks. There is no
mirror, so the second of a pair cut from a single layer (plaids, one-way prints) cannot be
projected. The viewer exists twice. Pattern Projector shows what is possible: the projected
grid's corners are nudged with the arrow keys until they sit on a cutting mat's grid, and
the pattern can be rotated, flipped, re-centred and measured with a line tool.

**Where.** `keystone.cmd_show` (keystone.py:1018) and `showp` in `app.py` (1693); the
four-corner homography (`--corners`) in `keystone.py`; `wardrobe.layout_fabric`.

**Direction.**
1. *One viewer*, in `keystone.py` (or a new `projector_view.py`), used by both.
2. *Calibrate on the mat.* Project a 1 in / 5 cm grid with four corner handles; Tab picks a
   corner, arrows move it 1 px (Shift 10 px), the grid is redrawn through the homography on
   each key. When the projected grid lies on the mat's printed grid, the four display
   corners and the mat spacing give the same homography `--corners` does, with no tape and
   no typing. Keep the tape method as the fallback for a floor without a mat.
3. *Warp at show time.* Render each piece once at a known mm scale and warp it through the
   current homography in the viewer, so recalibrating never rebuilds a frame folder. Then:
   arrows pan the pattern by a set step (shown on screen, so the fabric can be slid the
   same amount), R rotates 90 degrees, M mirrors, C re-centres, +/- line weight.
4. *Project the cutting layout.* `layout_fabric` already places every piece across the
   fabric width; show it as one strip and step along it by the frame height less an
   overlap, each step showing the previous step's edge so the fabric can be slid to it.
5. *Switch the room light live.* The three styles (lights on: yellow lines on black; dim
   room: lines on a grey glow; dark room: white pieces) are the same pixels recoloured, so
   the viewer can recolour the current frame on a key (L cycles them) instead of the
   frames being rebuilt per style; remember the last one used.
6. *Calibrate from a photo.* Take a phone photo of the projected calibration sheet lying on
   a cutting mat (or with a printed check square beside it); find the four numbered corner
   brackets and the mat grid in the photo, solve both homographies, and write a `--calib`
   file that `tile` and the viewer read instead of typed sides or corners. Report the
   residual and refuse a photo taken too obliquely to trust.

**Done when.** A headless selftest of the viewer model: four nudged corners give the same
homography as the equivalent `--corners` (within 0.5 mm across the frame); after mirror
and rotate a 100 mm square is still 100 mm; the shirt's layout steps cover every point of
the layout with overlap.

## 14. Start from a standard size

**Done 2026-11-27**, as planned. The size tables are approximate ready-to-wear chests / busts
(`fit.SIZES`); the body proportions are the sweep's made-up man and woman.

**Missing.** A new person starts from an empty form, so someone who has not measured yet
(or is sewing a present) gets nothing. FreeSewing offers standard sizes without an account.

**Where.** `do_new` in `app.py` (845); `sweep.man` / `sweep.woman` already make a full body
that passes `fit.check_measurements` from chest (or bust) and height.

**Direction.** Move `man` / `woman` into `fit.py` (sweep imports them from there). New
person offers "Start from a size": men XS-4XL or women US 2-24, plus height. The form is
filled, the values are listed as estimated in the person's file (`"_estimated": [...]`),
shown in amber, and the cover page and stamp say "from a standard size" until each is
replaced by a measured value (ties in with item 11, "record what was verified"). Ask for
the measurements that matter most first: chest / bust, waist, back length, shoulder.

**Done when.** A person from "men L, 1780 mm" passes the measurement checks and builds
every garment with "from a standard size" on the cover; typing a chest measurement takes
"chest" off the estimated list.

## 15. Figure variations up front

**Partly done 2026-11-27.** Shoulders, tummy, seat and upper arms are chosen on the
Measurements page (`fit.FIGURES`, `"figure"` in the person's file), preset existing
corrections, add to what is typed on the Fit page (which says what comes from the shape),
are part of the stamp code, and the sweep drafts every garment with all of them at their
extremes. **The rest done 2026-11-28:** each choice is a picture (`make_assets.draw_figure`,
`assets/figures/`; front view for shoulders and arms, side view for the back, tummy and
seat, the part in question in the accent colour). Two new corrections with their shapes:
`upper_back` (Upper back: erect / average / rounded; `drafting.round_back`) is the classic
slash from the centre back neck to the shoulder point, spread at CB: the back's neck and
shoulder turn about the shoulder point, so every top is longer at the centre back above the
chest line and not at the armhole, while the neckline (so the collar) and the shoulder seam
keep their length; the backs now take the back's own HPS (`b["hps_b"]`). A first try that
only raised the nape changed the neckline, so the collar ease swung 8 mm either way.
`seat_shape` (Seat: flat / full,
which before only changed the ease and the rise) raises and slants the back's centre seam
and lengthens the back crotch point in `trouser_draft` and `pull_on_pants`, the inseams and
side seams still trued.

**Missing.** The 15 corrections are numbers learned from a muslin. Common figure
differences (sloping or square shoulders, a rounded upper back, an erect posture, a flat
or prominent seat, a belly) are known before any muslin, and custom-fit sellers such as
Bootstrap Fashion / Lekala ask for them with the measurements.

**Where.** `fit.ADJUSTMENTS` (fit.py:55); the Measurements page in `app.py`; pictures from
`tools/make_assets.py`.

**Direction.** A "Your shape" card after the measurements: a few rows of three small
pictures (shoulders: sloping / average / square, and so on), each presetting corrections.
Store the choices on their own (`"figure": {...}`) and add them to the corrections, so a
number typed on the Fit page after a muslin refines the preset instead of replacing it.
Sloping shoulders and a belly map onto existing corrections; a rounded upper back (extra
length at centre back above the chest) and a prominent seat (seat angle, crotch extension)
need new ones.

**Done when.** Choosing "sloping shoulders" changes the shoulder slope of every top by the
preset, the Fit page shows it as "from your shape", and the sweep passes with every figure
choice at its extreme.

## 16. Change a finished measurement directly

**Done 2026-11-27** in the app's Preview window (`wardrobe.set_finished`, per-garment
corrections in `"adjust_garment"`, the chest ease shown); 2026-11-28 also in the design
window: a "Finished" list under the sketch (`designer.Model.set_finished`, on the design as
shown even before it is saved, undoable, saved with the design).

**Missing.** To make a shirt 2 in looser you translate that into "room at chest" or a fit
style. The preview already lists the finished measurements. Seamly2D and Valentina drive a
pattern from formulas over the measurements; the home-sewing form of that is typing the
finished number you want.

**Where.** `G.finished` in each builder; `fit.ADJUSTMENTS` (`g:ease`, `x:top_length`, ...);
`open_preview` in `app.py` (1032); the designer's side panel.

**Direction.** Make chest, waist, hip, length and sleeve length editable in the preview
and the designer. Store an edit as the correction that produces it, for that garment only:
finished chest minus drafted chest becomes that garment's `g:ease`, a length becomes its
`top_length`. That needs per-garment corrections (today corrections apply to every garment,
while fit styles can already be set per garment: follow that). Show the resulting ease
(finished minus body) beside the number and warn below the garment's `BLOCK_FLOOR`.

**Done when.** Typing a finished chest 50 mm larger for the shirt rebuilds the shirt with
its finished chest 50 mm (within 2 mm) larger and leaves the tee unchanged.

## 17. Seam allowance choice

**Done 2026-11-27**, as planned (`wardrobe.set_seam_allowance`; the main allowance is the
biggest one on a garment's main seams; scaled allowances are rounded to 0.5 mm and the
steps' numbers to whole mm).

**Missing.** Seam allowances are fixed in each builder (`SA, NSA, HEM` at the top of each,
for example garments.py:110: 10-15 mm, hems 10-50 mm). Overlocker users want 6-10 mm,
people tracing from a projector often want the stitching line only, and some want 5/8 in
to match commercial patterns.

**Where.** The builders' `SA` / `NSA` / `HEM` constants; the per-edge allowance on `Piece`;
`drafting.offset_outline`.

**Direction.** One setting per person on the Output card: as drafted / 6 mm / 1 cm /
1.5 cm / 5/8 in / none. Apply it as a rule over the edges after a garment is built instead
of editing every builder: edges at the builder's main SA get the new value; narrower ones
(necklines) scale down with it but never above it; hems, folds (SA 0) and fly or welt
allowances keep theirs. Check the step texts that quote an allowance. Layouts and yardage
follow on their own.

**Done when.** The shirt at 1 cm has 10 mm on every side, shoulder and sleeve seam, hems
unchanged and the seam checks passing; at "none" the cut line is the stitching line on
every edge except hems.

## 18. Lengthen / shorten lines

**Done 2026-11-27** (`wardrobe.add_adjust_lines`, added to every build, no builder changed).
A pair may cross a row of buttons or a zip line (respace / buy longer, as on commercial
patterns); short sleeves and shorts legs get none (too short to need them). **Skirts done
2026-12-12:** a piece whose side seam runs more than 400 mm below the waist (the skirt, and
the dress's skirt; no top or coat comes near it) gets a second pair between the hip and the
hem, a third of the way up (`G.adjust_lines_skirt`); the dress's front and back at the same
height above the hem.

**Missing.** Commercial patterns carry a pair of parallel lines on the bodice, sleeve and
leg where length is added or taken out on paper. There are none here, so a length change
after printing means a rebuild and a reprint.

**Where.** `Piece.lines` and their styles (`wardrobe.STYLE`, the dash table in export.py:38);
`body_block` (`wy`, `sd`), `sleeve_base`, the trouser builder.

**Direction.** A new line style, "adjust": two thin lines 6 mm apart labelled LENGTHEN OR
SHORTEN HERE. Bodies between the underarm and the waist, sleeves between bicep and elbow,
legs between knee and hem; at the same distance from the hem on pieces sewn together, so a
paper change keeps the notches matched; never through a pocket placement or a dart.

**Done when.** Every front / back pair has its adjust lines at the same height above the
hem (selftest), and none crosses a placement mark.

## 19. Dimensions on the pieces ("paperless")

**Done 2026-11-27**, in the booklet (`wardrobe.paperless`): rectangles as W x H, other
straight-edged pieces (up to 8 corners, gentle curves as short straight runs within 1 mm) as
corner coordinates, the rest "trace it". **Curves done 2026-11-28:** "Draw these with a ruler
and a curve" (`wardrobe._curved_outline`): the sharp corners, and more points where a curve has
to be split, each edge straight or a shallow curve (never steeper than 55 degrees to its line)
given as whole-mm offsets square to the line between its points, every 50 mm, else 25 (25 or
10 on a line under 60 mm). What a person draws from the printed words (a natural spline through
the marks: a flexible curve) must be within 1.5 mm of the cut line both ways, and a piece takes
at most 12 points and 40 offsets. 98 curved pieces of the reference wardrobe's 145 qualify; the
trouser fronts and backs, the sport coat front and a few busy bodices are traced.

**Missing.** There are three ways onto fabric: projector, printed pages, 1:1 PNGs.
FreeSewing's "paperless" option prints the dimensions on each piece so it can be drawn
straight onto fabric with a ruler: no printer, no projector. It suits the simple pieces
best (pockets, waistbands, cuffs, bands, facings, skirt panels).

**Where.** `export.py` (vector output); the booklet in `wardrobe.py`; `Piece.seam` and its
edges.

**Direction.** A drafting sheet per garment in the booklet: each piece drawn small, not to
scale, with its corner coordinates from one corner, straight edges as lengths, and curves
as offsets from their chord every 50 mm. Pieces with more than a set number of measured
points are marked "trace this one" instead.

**Done when.** Rebuilding every rectangular piece from its printed numbers gives the
drafted outline within 1 mm (a selftest parses the numbers back).

## 20. See sizes and options side by side

**Done 2026-11-27** for sizes and heights (`sweep.py --sample`, `nest_problems`); 2026-11-28
one option across its values in the designer too ("Compare...": `designer.Model.compare`,
each value built with the rest of the design as shown, the pieces whose outline changes
overlaid at their top point, one colour each).

**Missing.** `sweep.py` drafts about 50 bodies but only checks that nothing breaks; nobody
looks at them. FreeSewing's lab can draw one pattern for a range of sizes, or for the
values of one option, on top of each other, which shows at a glance when something does not
grow the way it should. The fixed-length bug fixed on 2026-11-27 would have shown up as
nested hems going the wrong way.

**Where.** `sweep.bodies`; `preview.py`; the piece rendering in `wardrobe.py`.

**Direction.** `python tools\sweep.py --sample shirt --piece FRONT` writes one PNG with
the front for every size nested at the neck point, one colour each, and a second for the
heights. The designer gets the same for one option across its values.

**Done when.** The PNGs exist for every garment, and a nesting check in the sweep passes
(each larger size outside the smaller one at chest, waist and hem).

## 21. Ease on the sketch

**Done 2026-11-27** for the chest, waist and (women's garments) hip, in the design window
(`preview.ease_bands`): the builder's finished chest is the baseline, the pieces' geometry
gives what changed since. **The rest done 2026-11-28:** an upper-arm band across each sleeve
(the width across the cap's ends, summed over a two-piece sleeve; judged against the sleeve as
drafted less the upper-arm correction, since the fit style does not change sleeves; drawn on
the sketch's own upper-arm line, `_sleeve`'s "mark"), a seat band on trousers (judged against
the seat ease the draft is designed with, `G.ease_ref`), and the bands on the booklet's sketch
with their numbers under it. The chest / waist / hip bands now cross the body only. Thigh: not
measured, so no band; the seat stands in. Fixed on the way: the women's waist and hip bands
measured nothing when notch A sat on a vertex of the seam (`hline_inside` misses a crossing
exactly at a vertex). **The sport coat done 2026-12-12:** its chest and waist are measured
across the front, the side panel and the back. That showed the waist bands were off wherever
the builder's finished waist differs from the outline: the coat's fish dart is drawn inside
the front (120 mm too roomy on the women's sample), and the women's tops measure the bust below
the band's chest line (-23 to +44 mm). A band now starts from the builder's own finished value
at its level when there is one, plus what the outline has changed since; all five tops that
give a finished waist match it exactly.

**Missing.** Ease (garment minus body) decides how a garment feels, and the app shows it
only as numbers in the preview. CLO3D colours fit on an avatar; a flat sketch can do the
2D version.

**Where.** `preview.views` (preview.py:295); `G.finished`; the person's measurements.

**Direction.** Tint bands across the front sketch at chest, waist, hip, bicep and thigh:
blue for a lot of ease, green for normal for this garment, red for little or negative, with
the number beside each. Take "normal" from the garment's `GARMENT_BLOCK` ease.

**Done when.** On the shirt, slim fit makes the chest band at least one step tighter than
relaxed, and the bands follow a pulled side seam in the designer.

## 22. App polish

**Done 2026-11-27**, as planned, except that the printer margin stays in mm (it is a printer
setting, now under "Advanced print options"). `tools/ui_selftest.py` drives the real window
(the SPM_UITEST hook) since the checks need it.

**Missing** (seen in screenshots, 2026-11-27):
- Measurements: a man sees the women's fields (high bust, bust depth, ...) among his own,
  empty. Inches show as 18.11 or 14.1; tape measures read in eighths.
- Fit page: corrections are typed in inches but their ranges show in mm (app.py:1437).
- Make page: the Output card fills the top third before any garment; Women's always comes
  first; "Printer margin (mm)" stays in mm in inch mode (916); "Nap" is cut off at the
  right edge at the default window size; "Trim page margins (old way)" and "Pages across"
  are expert options.
- The garment cards show flat pattern pieces rather than the garment (item 9).

**Direction.** A per-person choice, "pattern block: with bust darts / without", that hides
the women's fields and puts the matching garments first. In inch mode show eighths and
accept fractions ("18 1/8", "18-1/8"). Every field and range in the chosen unit. Garments
first, with the Output card under a "Print and fabric options" fold that remembers whether
it was open. An "advanced" switch for trim, pages across and margin (FreeSewing hides
expert options behind an experience level).

**Done when.** `p2_selftest`: "18 1/8" reads as 460.4 mm; a person without bust fields
shows none of them; the fit ranges read in inches in inch mode.

## 23. Code health

**Partly done 2026-11-27.** No generated output is tracked (`out/` is ignored;
`out/xxl wardrob/` was untracked, not deleted); `wardrobe.py` takes its ruler helpers from the
new `tools/rulers.py`, so `pattern_tool.py` stays only for its own selftest and is not in the
.exe; the viewer exists once (item 13); the .exe builds (47.6 MB), runs a tool and opens its
window. Still to do: splitting `app.gui()` into page classes. (2026-12-26: it is 2,900 lines by now, and
item 33 is a fault of the kind this invites: pages sharing one dict of the person's data. Correct 33 first, on its own.)

**Missing.**
- `app.py`: `gui()` is one 1,500-line function of closures (406-1933), so `p2_selftest`
  can only reach the helpers outside it.
- The projector viewer exists twice (item 13).
- `out/xxl wardrob/` (about 100 tracked PNGs) is superseded by `out/wardrobe/`, as the
  README says.
- `pattern_tool.py` (1,445 lines, the older standalone skirt / waistband / vest tool) is
  still in the selftest and the exe.

**Direction.** Split each app page into a class with its own state, so a page can be built
and driven headless in a test. Remove `out/xxl wardrob/` from git. Keep from
`pattern_tool.py` only what the selftest needs, or move it to a `legacy/` folder outside
the build.

**Done when.** `run_selftest.bat` passes, the exe builds and starts, and no generated
output is tracked.

## 24. Mix and match details across garments

**Done 2026-11-28** (sleeves 2026-11-27, the rest below). The T-shirt, blouse, dress and pajamas
all offer short / three-quarter / long (`design.SLEEVE_KINDS`), sized by one rule
(`drafting.sleeve_size`: three-quarter = 72% of the arm) with each garment's own hem widths;
the defaults draft exactly as before. 2026-11-28: the sleeve ends too: the shirt's buttoned
cuff (placket, pleats, CUFF) and a SLEEVE BAND (woven: slips over the hand, the sleeve
gathered into it; knit: 80% of the sleeve end, sized to the knit's stretch) are drafted once,
with their steps (`garments.sleeve_with_end`, `sleeve_end_steps`); the shirt uses the shared
cuff and is unchanged to the last step. The tops declare the sleeves they take
(`design.PARTS`, `design.TAKES`, `design.takes()` builds their option): the blouse, dress and
pajamas add long with cuffs and long with a band, the T-shirt a knit band. Collars the same
way (2026-11-28): `PARTS["collar"]` (stand-up, point, none, collar on a stand, band) and each
garment's `TAKES`; the summer jacket now takes the stand-up collar too (`garments.stand_collar`,
the vest's steps: outer collar on the jacket, inner on the facings, the zip up the collar). The
point collars of the vest / jacket and of the coats differ by under 0.5 mm and stay two
functions, so no printed collar changes. Pockets: the patch pocket and the added patch pocket
were shared already; the pocket flap is now drafted once (`garments.pocket_flap`, `FLAP_HOW`)
for the vest, winter coat and work coat, and the chore jacket offers flaps on its lower
pockets with it. Every default pattern is unchanged (57 builds hashed before and after). More
combinations (a collar on the pajamas, hoods on the jackets) wait for someone to want them.

**Missing.** Design options belong to one garment each (`design.OPTIONS`): the tee has
short / long sleeves, the blouse short / three-quarter, the shirt cuffs. All the tops share
one body block and `sleeve_base`, so a sleeve, collar or pocket drafted for one could be
offered on all. Tailornova builds designs from a library of necklines, sleeves and collars.

**Where.** `design.OPTIONS`; `drafting.sleeve_base` / `one_piece_sleeve`;
`coats.point_collar`; `garments.patch_pocket`.

**Direction.** A library of parts, each with its own pieces, steps and seam checks: sleeve
(short / three-quarter / long with cuff / long with band), collar (none / band / point /
collar on a stand / hood), pocket (none / patch / patch with flap / welt). A builder says
which parts it accepts. Start with sleeves on the tee, blouse, dress and pajamas.

**Done when.** Every option combination in `design.py`'s selftest drafts, including the
new sleeves on those four garments.

## 25. Project any PDF pattern

**Done 2026-11-28** (`tools/pdfpattern.py`): the app's Projector page has **Show a PDF
pattern...** (a dialog lists the file's layers as checkboxes, and takes the pages), and
`keystone.py live pattern.pdf --layer NAME --pages 1-3`; `keystone.live_items` gives one
LiveModel item per page, so the calibration, stops, keys and room light are the pieces' own.
pypdfium2 draws each page at 5 px/mm (inverted, thin lines strengthened); pypdf rewrites the
default layer configuration (/D /ON, /OFF, BaseState ON, /AS dropped) in memory before drawing.
pypdf 7.2 was installed for it (`pip install pypdfium2 pypdf`, in build_exe.bat too). One
change from the plan: pages of a print-at-home file are shown one by one, not joined edge to
edge, because their overlap margins differ from one designer to the next; the projector / A0
file is the one to use. The selftest writes a two-layer PDF, shows each layer alone, and finds
its 100 mm square 100.8 mm (with the 0.7 mm line) on the floor through a tilted projector;
the window test opens it in the app's dialog and live viewer.

**Missing.** The projector shows only the pieces this app drafts. Most patterns people buy
come as PDFs, many with a projector or A0 file, and Pattern Projector's main job is showing
such a file at true size with its size layers switched on and off. A friend with a bought
pattern cannot use the projector half of the app for it.

**Where.** `keystone.LiveModel` (pieces kept at their own scale, warped through the
calibration as they are shown, in stops with overlap; move, turn, mirror); the app's
Projector page; `keystone.py live`.

**Direction.** A PDF page has its size in points (1/72 in), so it can be drawn at a known
px/mm and handed to LiveModel as one big piece; a page range of a tiled (Letter / A4) file
is joined edge to edge by page size. Its layers (optional content) are listed with
checkboxes, so one size can be shown alone. Black lines on white are inverted to the
projector's white on black, and the room-light styles apply. pypdfium2 (Apache / BSD)
renders; layers are switched by rewriting the file's default layer configuration before
rendering. PyMuPDF does both, but it is AGPL, which matters for an exe sent to friends.

**Done when.** A selftest writes a PDF with a 100 mm square on each of two layers, opens it,
and finds the square 100 mm on the floor through a tilted calibration with each layer shown
alone; the app's Projector page opens a PDF.

## 26. Fabric shrinkage and saved fabrics

**Done 2026-11-28**, with two changes from the plan. (1) Shrinkage is applied to what is cut,
not to what is designed: `wardrobe.add_shrinkage(G, along, across)` scales every main-fabric
piece about its middle by 1 / (1 - s) along its own grain arrow and across it, called by
`wardrobe.py`, `paper.py` and `export.py` (`--shrink 4` or `4x1`, from the app's *Shrinkage
(%)* field) and the app's preview and live cutting layout, but not by `build_garment`: the design
window's edits are anchored to the drafted outline (STALE = 30 mm, and a 4% stretch moves a
hem 30 mm), so it keeps the drafted size. Its "changed since your print" dots stay right: a
PDF's manifest records the shrinkage, and the window compares a shrunk copy. A test square
(250 mm, washed, measured again) gives the %, `wardrobe.shrink_from_square`. Before the first
wash an edge along the grain is longer than one across it by the difference; the booklet's
"before you sew" says to ease it on (a waistband, cuffs). (2) Saved fabrics live in the app's
settings, not in the person's file: the fabric shelf belongs to whoever sews at this computer,
not to a body (`app.fabric_save / fabric_get / fabric_delete`; the Make page's *Saved fabric*,
*Save as...*, *Delete*). They keep the width, nap, stripes and shrinkage.

**Missing.** Shrinkage is only in the shopping list's extra 10% (`wardrobe.py` yardage); the
pieces are cut at their drafted size. Unwashed denim, linen or wool that shrinks 3-5% after
cutting makes the garment that much smaller. And each fabric's properties (width, nap,
stripe repeat, knit stretch) are typed again for every build, and only for the main fabric.

**Where.** `wardrobe.py` `--width`, `--nap`, `--repeat`, `--uneven`; the T-shirt's knit
stretch option; the fabric fields on the app's Make page; the cutting layouts.

**Direction.** Shrinkage in % along and across the grain, from a test square (wash a 250 mm
square, measure it again; the app works out the %). Every piece of that fabric is scaled by
1 / (1 - s) along its grain arrow and across it before layout, so the garment comes out at
its drafted size after washing, and the yardage follows. A fabric record in the person's
file (`"fabrics"`: name, width, nap, repeat, stretch, shrinkage), picked per garment on the
Make page instead of typed each time.

**Done when.** 4% lengthwise shrinkage makes every main-fabric piece 4.17% longer along its
grain and no wider, the seam checks still pass, the yardage grows, and a saved fabric fills
the Make page's fields.

## 27. More garments from the shared parts

**Done 2026-11-28** (`tools/more_garments.py`, and the jeans in `garments.make_pants(jeans=True)`).
The sweatshirt is the T-shirt's body block with more ease, the shared rib neckband, rib cuffs
(`sleeve_with_end`) and a rib hem band; the hoodie adds the work coat's hood (`coats.hood_piece`,
lined) and a kangaroo pocket. The women's shirt is the bust-darted block with the shirt's collar
on a stand, placket binding and cuffs, drafted by the same shared parts. Jeans are the trouser
draft at a 35 mm seat ease with no slant pockets: the front is cut with a scoop opening, a coin
pocket piece and placement are added, and the back is cut in two at a yoke seam (the yoke
carries the dart, 110 mm long) with patch back pockets and flat-felled side and inseam steps.
All four register in `BUILDERS`, have design options, card pictures, sketches, steps and seam
checks like the rest; the sweep drafts them for every body.

**Was missing.** Garments people ask for that are mostly parts already drafted here: a
sweatshirt and a hoodie (the T-shirt body, a hood, knit bands), a women's button-up shirt
(the bust-darted block with the shirt's collar, front band and cuffs) and jeans (the trouser
draft with a back yoke, patch back pockets, scooped front pockets and a coin pocket).

**Where.** `garments.make_tee`; the knit band in `garments.sleeve_with_end`;
`coats.hood_piece`; `womens.make_blouse` and the bust-darted block; `garments.make_shirt`,
`stand_collar`; `garments.make_pants`; `design.PARTS` / `TAKES` (item 24).

**Direction.** Each a builder in `BUILDERS`, made from the shared parts rather than copied.
Sweatshirt: the tee body with more ease, a ribbed hem band and cuffs. Hoodie: the same with a
lined hood and a kangaroo pocket. Women's shirt: the blouse body with a button band, a collar
on a stand and the shirt's cuffs. Jeans: the trouser draft with less ease, a yoke cut from
the back, front scoop pockets with facings and bags, flat-felled seams in the steps. Each
with a card picture, a sketch, steps and seam checks like the rest.

**Done when.** The four build for every body in the sweep and pass their seam checks, and
their shared parts (hood, collar, cuffs, bands) are drafted by the same code as in the
garments they come from.

## 28. Steps for the machine you have

**Done 2026-11-28.** `fit.MACHINE_DEFAULT` / `fit.machine()` hold the choices ("machine" in the
person's file); `drafting.finish(m, kind)` gives one phrase per kind of seam ("overlock" or
"zigzag and trim", "a serger" or "a narrow zigzag (0.5 x 2.5 mm)", "overlock" or "flat-fell",
"coverstitch" or "a twin needle ...", "the one-step buttonhole foot" or "the four-step
buttonhole"). Every builder and shared step helper uses it, so no step or piece note says
"or a serger" any more; `wardrobe.build_garment` asserts that when there is no serger, and adds
the "no overlocker" and "coverstitch" notes to the booklet. The Make page has the three
controls beside the fabric fields. A person who has said they have no serger gets flat-felled
insides on the unlined garments, and jeans always flat-fell their side and inseam seams.

**Was missing.** The sewing steps say "zigzag or a serger", "a stretch stitch or a serger": they
are written for every machine at once. Without a serger, a seam that shows inside an
unlined jacket is better French-seamed or flat-felled; a knit hem without a coverstitch
machine wants a twin needle; a buttonhole without a one-step foot needs its own words.

**Where.** The step text in `garments.py`, `coats.py`, `womens.py` and `muslin.py`; the
booklet in `wardrobe.py`; the person's file and the app's Make page.

**Direction.** A "your machine" choice saved with the person: serger yes / no, coverstitch
yes / no, buttonholes one-step / four-step. The seam-finish words come from one helper
instead of being typed in each builder, so a step names one method. Without a serger, the
exposed seams of unlined garments are French-seamed (straight seams) or flat-felled (shirt
and jeans side seams), and the allowance they need is checked (a French seam wants 10 mm).

**Done when.** No step says "or a serger" once the person has said what they have; the
unlined chore jacket with no serger French-seams its side seams; a French seam on less than
10 mm of allowance is flagged.

## 29. A 3D fit preview

**Planned 2026-12-12; phase 0 done the same day** (3D-0: the sources log and the licences of
everything bundled; 3D-1: the AAMA / ASTM pattern DXF), 3D-2 (every piece of fabric as cut) and
3D-3 (the seam graph between the cut pieces, 2026-12-19). The drafted pieces sewn onto a dress form built from the
person's measurements, draped, and coloured where tight or loose, without copying CLO or any
other 3D garment program. It is too big for this list: the plan, the clean-room rules and the
to-do (3D-0 to 3D-16, in phases with stop/go gates) are in `IMPROVEMENTS_3D.md`. The first two
items (a provenance log, and an AAMA/ASTM DXF export for CLO and pattern CAD) are worth doing
even if the rest never is.

## 30. The design screen: the flat pieces and the garment on the body, side by side

**Done 2026-12-25**, as planned below, in `design_window.py` (the window in parts), `pane3d.py` (the view),
`live.py` (its drape process) and `trim3d.py` (pockets, buttons and zips on the cloth). Differences: the finished
measurements stay under the view, both views share the window at any width, and there is an *Arms* switch (a
garment without sleeves is shown on a form without arms). First answers to an edit come in 0.2-0.5 s, also while
the mouse is still moving; a garment is sewn in 3-6 s the first time (the drape needs 40% fewer steps than it took, with
the same stretch figures); a mouse step costs 60-100 ms. Redrafting one edit takes 10-77 ms (was 10-228): `plen` in
numpy, bit for bit the same, and the unedited draft kept. Every seam of the 145 compared builds is unchanged.

**Missing.** The design window shows the flat pieces and a flat sketch. 3D is a separate page in
the browser, made from the Make page in 10-20 s, for five garments, from the saved design.

**Where.** `designer.open_designer` (the board `cv`, the sketch pane `pvf`, the panel `side`) and
`designer.Model`; `drape.Drape`; `body3d.Form`. New: `tools/pane3d.py`.

**Measured first (2026-12-25, throwaway scripts, on this PC).** These decided the direction:
- *Drawing.* moderngl (MIT, 0.4 MB with glcontext) draws off screen and the picture is copied into
  a Tk canvas: 900 x 900 with 4x smoothing at 100-170 frames a second, also from a PyInstaller
  .exe. Without OpenGL a numpy z-buffer does 13 a second at 450 px, 4 at 900.
- *What is under the mouse.* The same drawing with (piece, flat x, flat y) as its colours, one
  pixel read back: 0.1 ms. This is what links the two views.
- *Cloth that follows an edit.* Keep the mesh, move its flat outline with the edit, fill the
  inside smoothly (0.1 s) and let the hung cloth go on from where it is: a first answer in 0.2 s,
  after 0.5 s within 3 mm (median) of a drape from scratch, 95% of it within 9 mm (T-shirt) or
  17 mm (woven top, whose folds can fall another way). A drape from scratch takes 12 s.
- *Redrafting* takes 10-230 ms per change (skirt 10, shirt 94, winter coat 228): too slow for a
  smooth drag of the bigger garments.

**Direction.**
1. *Split the window first.* `open_designer` is one function of about 800 lines. Give the board, the
   sketch, the panel and (new) the 3D pane a class each, with no change in what they do; the UI
   test passes before and after.
2. *Layout.* Board on the left, body on the right, a divider to drag (its place is remembered).
   The sketch with its ease bands becomes a second tab of the right side ("Body | Sketch") and is
   what a garment without a drape shows. The finished measurements move into the panel. Under
   about 1,100 px the two views are tabs.
3. *`pane3d.py`.* The off-screen drawing, the fallback, turn / zoom / pan and the front, side and
   back buttons, the 50 mm grid, piece colours the same as on the board, and the room and stretch
   colours. `at(x, y)` gives (piece, side, flat x, flat y) or None. Drawn only when something changed.
4. *One place, two views.* What the mouse is on, and what is selected, is marked in both.
5. *Live cloth.* One worker process for as long as the window is open (`--tool drape --live`). It gets
   the design, rebuilds, moves the mesh and settles it as measured above; an edit that comes in
   meanwhile replaces the one before. After 2 s without an edit a full drape runs and replaces
   the quick one. A change of pieces (collar, sleeve length) always takes the full drape, with
   the old picture greyed until then. The pane says "settling" or "settled", and room and stretch
   are only shown from a settled drape.
6. *Redraft in under 60 ms.* Keep the unedited draft of the garment and options, copy it and apply
   only the edits; do `drafting.plen` (half of the time) in numpy.
7. *Say what is left out* for the garment shown ("Not shown: collar, pockets, lining").

"See in 3D" on the Make page stays: it needs no graphics driver and its page can be sent to someone.

**Done when.** For every garment with a recipe the window opens with both views; a side seam
moved 20 mm on the board shows on the body within 0.5 s, and the full drape afterwards is within
20 mm of it at 95% of the cloth. A point on the body picked with `at()` is the point on the board
within 1 mm. Closing the window leaves no process behind. With OpenGL switched off every test
passes on the fallback (GitHub's Windows machine probably has none). moderngl and glcontext are in
`requirements.txt`, `docs/3d_sources.md` and the licence file; the .exe grows by under 2 MB. No printed
pattern changes.

## 31. Move a seam, on the flat pieces or on the body

**Done 2026-12-25** (`design.seam_links`, `followed`, `Model.is_seam`, `design_window.Body`). Every seam between two
shapes of the 23 garments moves together, found through the 3D seam graph; a pull fades out round a corner in the
same way on both pieces. More than planned: a sleeve in its armhole can be moved as a line too (the cap takes what
the front gives), a two-piece sleeve is re-drafted to a changed armhole, and so are a sweatshirt's rib neckband and a
storm flap. An edit saved before then has no `"move"` and is linked as it was. **Corrected 2026-12-26** after a survey of
random pulls: a front and a back drafted on the same place were taken for two layers of one line, so a shoulder seam moved as a
line made both longer (`_neighbours`); a move is carried over place by place in the seam's own directions (`_follow_to`,
"field") and only once (it came by two seams); a sleeve's underarm seam links its own two edges; a yoke seam slides along
under a pull beside it; a facing or pocket side piece runs out smoothly where it leaves the other's line (`_run_out`); an
outline that folds over itself is named and held back (`folded_over`); the notches on a sleeve's cap go on meeting the armhole's
and the shoulder seam (`meet_armhole`, `meet_shoulder`). `stress.py seams SEED` counts it: 4 % of random designs
have a word about a seam, 20 % had. What stays: on a strongly curved
stretch (the trousers' hip beside the pocket) the two edges change length by up to 8 mm for a 12 mm move, and a note says so.

**Missing.**
- Pulling a point on a seam takes the garment in or lets it out: the edge it is sewn to moves
  outward or inward with it. There is no way to move the seam *line* and keep the fit: the side
  seam forward, the shoulder seam back, the yoke lower.
- Nothing can be moved on the body.
- Some seams do not move together at all, because the links come from the sewing steps and those
  list more than two edges (checked 2026-12-25 for every garment): the side seam of the trousers,
  jeans and shorts; the yoke seam of the shirt and the jeans; the sport coat's two-piece sleeve; a
  shirt collar on its stand; the right half of a waistband.

**Where.** `design.clean_edits`, `seam_pairs`, `linked_edits`, `apply_edits`; `assemble3d.seam_graph`;
`designer.Model`.

**Direction.**
1. *Links from the seam graph.* It knows which stretch of which edge is sewn to which, on which
   side (3-153 ms per garment, 10 for most; it only changes with the options, so it is kept). `seam_pairs`
   stays as the fallback. Each edge above gets its partner.
2. *Two kinds of move.* An edit gets `"move": "fit"` (as now, and what old files mean) or `"line"`: the partner's
   outward part is turned round, so one piece gives what the other takes. Tested with pulls of 15
   and 30 mm: the two edges still fit within 0.1 mm (side seams of the T-shirt, shirt and vest,
   the shoulder), 1.5 mm (dress) and 2 mm (trouser inseam), and the girth is the same to the
   millimetre above, at and below the pull. At most 60 mm, and never leaving the giving piece
   narrower than 40 mm. Only between two shell pieces; facings and linings follow as they do now.
3. *On the board* a switch in the panel says what a pull on a seam does: "Moves the seam" or "Takes in / lets
   out". Hems, necklines and front edges have no partner: a pull reshapes them, as now.
4. *On the body* the direction of the pull says it: along the cloth moves the seam, away from the
   body or toward it lets out or takes in. The first few pixels decide, words beside the mouse say
   which and by how much ("side seam 12 mm forward", "let out 8 mm"), Shift gives the other one.
5. *From the body to the flat piece.* Each triangle knows how its flat shape became its shape on the
   body (`Drape._strain` works it out); turned round, it makes flat millimetres of the pull. They go
   into the same `Model.add_point` / `drag_to`, so reach, undo, notes, versions and Save are shared.
6. *While pulling* the new seam line is drawn on the cloth at once and the board follows; the cloth
   settles when the mouse rests or lets go.
7. An armhole, neckline or waist is pulled as now, and the sleeve, collar or band is re-drafted to
   it. Left and right stay alike: a pull on one side moves both.

**Done when.** The side seam pulled 20 mm forward on the body takes 20 mm from the front and gives
it to the back (within 0.5), the girth and the seam checks unchanged; the same pull on the board gives
the same edit. Pulled away from the body, both pieces grow. After settling, the seam lies within
10 mm of where the mouse let go. Every seam between two shell edges of the 23 garments moves
together. Every design saved before this builds the same patterns (hashes).

## 32. Drag and drop: pockets, buttons and zips

**Mostly done 2026-12-26** (`parts.py`; `Model.add_part`, `carry`, `take_off`, `closing`; `design_window.Tray`). Points
1, 2, 4, 5 and 7 below work, for patch pockets with or without a flap, welt pockets, zip pockets, buttons, buttonholes and snaps.
Differences from the plan: a part is an entry in the design's `"edits"` (with `"part"`), so undo, versions, the stamp and
Delete needed nothing new; no builder was touched, the sewing step goes in before the first one that sews its
piece to another, found by itself; the pockets a garment comes with stay options (point 3), and one dragged off the
garment switches its option off. Checked: 5 kinds at 3 places on every body piece of 23 garments, 835 builds.

A zip goes into a side, inside leg, panel or centre back seam, notched on both pieces, 4 to 24 in long, and stays on the seam
when that is moved. The chore jacket's front closes with buttons or a separating zip, as the vest's does.

The summer jacket, the winter coat and the work coats close with their zip or with snaps, and both shirts have a number of front buttons (2026-12-26).

A buttonhole is a part of its own, level or upright; the flap of a pocket can have one with its button (2026-12-26).

**Missing.** Since item 6 the pockets and button rows a garment has can be dragged on the flat pieces.
They cannot be added where you want one, taken off by dragging, or resized, and there is nothing
for zips: a zip is an option on the vest and fixed everywhere else.

**Where.** `design.py` (the design's data, `marks`, `_follow`), the builders, `garments.patch_pocket`,
`pocket_flap`, `added_patch_pockets`, `stock_zip`, `coats.welt_pocket_set`, `drafting.fit_inside`; the design
window. New: `tools/parts.py`.

**Direction.**
1. *A part is data in the design*, so it is saved with the version, undone, and in the stamp:
   `"parts": [{"kind": "patch_pocket", "piece": "FRONT", "at": [180, 420], "w": 130, "h": 150, "flap": false,
   "side": "both"}]`. `at` is on the drafted piece and follows a reshaped outline as marks do. `side` is both, left
   or right as worn; both is the default.
2. *Drafted once.* `parts.py` takes over the shared pocket, flap, welt and zip drafting. Each builder says in one
   line where parts belong in its sewing order (`G.parts_here()`: after the interfacing, before the
   seams close). A part brings its placement marks, pieces, interfacing, step, notions, seam checks
   and place in the cutting layout with it.
3. *The pockets a garment comes with become parts* with a standard place. Its checkboxes stay and say
   the same thing; designs saved with them keep working; every default pattern stays the same to
   the last point (hashes).
4. *The tray.* A strip of small pictures: patch pocket, pocket with flap, welt pocket, zip pocket,
   button, snap, zip. Drag one onto a flat piece or onto the body: its outline at true size under
   the mouse, green where it fits, red where it does not (6 mm inside the stitching line, not over a
   dart, a seam or another part). It catches on the height and distance from the centre front of
   the parts already there, and on the centre line (Alt: free). Corners to drag for the size. Dragged off
   the garment, or Delete: gone.
5. *Buttons.* Dropped on a button row: one more, the row respaced; one dragged off: one fewer. A button on its
   own (a pocket flap, a tab) is a part, with a buttonhole or without, 11 to 22 mm. The notions count them.
6. *Zips*, by where one is dropped:
   - on a front opening: the garment closes with a zip instead of buttons, or the other way round, with
     its facings, allowances and steps. The vest has both already; its drafting becomes a shared part
     for the jackets, coats and pajama top;
   - on a seam: a zip in it from its end, the seam sewn below. Drag its lower end: the length goes in
     steps of zips you can buy, with the Z notch, 15 mm allowances and the facing step. The dress's back zip
     becomes this part;
   - on a piece: a zip pocket, from the welt pocket's pieces.
   A trouser fly is part of the front's draft and is not moved; the window says so.
7. *On the body* parts are drawn on the cloth from their flat place (outline, flap, buttons, the zip as a band)
   and picked with the same `at()`. Pockets as real layers of cloth come later (3D-13).

Order: the data and patch pockets on the board; the same on the body; buttons; zips.

**Done when.** Each kind dropped at three places on every body piece of every garment builds with its
seam checks passing, its piece, step and notions there, or is refused with the reason. A drop on the
body and one on the board at the same place give the same part within 1 mm. Added and dragged off
again, the pattern is the standard one (hash). A design file from before opens and builds the same.
Zip lengths are ones in the shops. The UI test drags a pocket from the tray onto the T-shirt in both views.

# Added 2026-12-26: a review of the whole app

The suite passes (29 tests, 0 failed), so none of what follows is caught by a test. Everything under **Missing** was seen
happening: the real window driven in a throwaway Documents folder, the 23 garments drafted for the user's body, the reference
body and the sample woman, and the pieces, the booklet and the PDF looked at.

## 33. A saved design must not be lost (do this first)

**Done 2026-12-26** (`people.py`: `update` changes only what the caller owns, in the file as it is now). The pages, the comparison and
the design window all save through it, and an open design window goes on with what the others save (a new body too), keeping its own
unsaved work. One design window a person. Asked before another person is shown or the window closes; what is typed on the Fit page counts
at Make as well. The last 20 versions are under "Earlier versions..." on the left. Found on the way and corrected: changing the units and
back altered lengths that are no round eighth of an inch. The window test does all of it with the real buttons.

**Missing.** Each window keeps its own copy of the person's file from when it was opened, and saves all of it.
- Save a design in the design window, then press *Make my patterns* (or *Preview*, *See in 3D*, *Save measurements*, *Save fit*):
  the main window writes its older copy first, and the design is gone from the file. The standard pattern is made, without a
  word. Driven for a vest with buttons: `"design"` in the file after Save, not there after the save that Make starts with.
  Choosing the person again, or starting the app again, before Make avoids it.
- The other way round: a chest typed and saved while the design window is open (1117.6 mm) is put back to the old one (1020 mm)
  by the next Save in the design window.
- Numbers typed but not saved are dropped without a question when another person is chosen; the main window has no close
  handler either, so closing it drops them, and an unsaved design with them.
- `people\<name>.json` is replaced at every save and no earlier copy is kept.

**Where.** `app.gui`: `current["data"]`, `read_form`, `do_save`, `save_fit`, `on_person`, `open_design` (its `on_saved` only
repaints the cards); `design_window.Window.save` (writes `M.raw`); `app.save_person`.

**Direction.** One function changes a person's file: read it fresh, change only what the caller owns, write it. The Measurements
page owns the measurements, `_second`, `_block`, `figure`, `_estimated` and `_size`; the Fit page `fit` and `adjust`; the design
window `design[garment]` and `adjust_garment[garment]`; the Make page `pattern`, `machine` and `_checks`. After any save the other
windows take over the new data. Ask "Save / Don't save / Cancel" when a person is changed or the window closed with something unsaved.
Keep the last 20 versions of each file in `people\.history`, with "Go back to an earlier version..." in the app.

**Done when.** `ui_selftest` saves a design, makes the garment and finds the design in the file and in the pieces; saves a
measurement with the design window open and finds both after a design Save; changes person with a typed number and is asked.

## 34. Hems that are as wide as the place they are turned up to

**Done 2026-12-26.** Below the hem line the cut line of the two neighbouring edges is mirrored about it (`drafting.hem_up`,
`HEM_MIRROR`), for turned-up hems of 15 mm and more; a piece on the fold stays on its fold. In every such hem of the sweep the raw
edge is now as wide as the place it lands (0.0 mm off on sleeves and legs); the sweep checks it for every body. The stitching lines are the
same to the last point (`tools/same.py`, 287 builds). The printed pieces it changes are named in the README's change log.
The booklet says why the side allowance spreads out below the hem line.

**Missing.** The cut line runs straight on past the hem line (`drafting.offset_outline`), so on a sleeve or leg that gets
narrower toward the hem the allowance is narrower still, while the garment it is folded up against is wider. On the user's body
this touches 28 pieces (linings and muslins included), and the raw edge of one piece is too short by:

| Piece | Hem | Too narrow by |
|---|---|---|
| winter coat sleeve | 40 mm | 30 mm of 375 |
| work coat sleeve (canvas) | 40 mm | 29 mm of 365 |
| chore jacket sleeve | 40 mm | 28 mm of 354 |
| shorts, front + back | 30 mm | 35 mm of 748 |
| trousers, front + back | 50 mm | 27 mm of 523 |
| T-shirt, blouse, pajama sleeve | 25 mm | 18-19 mm |
| blouse sleeve, sample woman | 25 mm | 37 mm of 416 |

A knit stretches that far. Canvas, denim and poplin do not: the hem puckers or the seam has to be opened.

**Where.** `drafting.offset_outline` / `Piece.refresh`; the hem edges of `one_piece_sleeve`, `two_piece_sleeve`,
`trouser_draft`, `coats.pull_on_pants`, `muslin.py`.

**Direction.** Beyond the hem line the cut line of the two neighbouring edges is mirrored about the hem line (what a commercial
pattern does: fold the hem up, cut the side, unfold). Only for turned-up hems of 15 mm and more on a straight hem line; rib bands,
narrow curved hems and vents stay. The stitching line does not change, so seams, checks and 3D stay as they are; layouts, the ruler
table and the DXF follow the cut line. **It changes the cut line of printed pieces**, so name them in the change log.

**Done when.** For every such hem in the sweep, the piece at the raw edge is within 2 mm of its width where that edge lands, and the
stitching lines are the same to the last point as before (hashes).

## 35. Unisex tops that go over the hips

**Done 2026-12-26.** Every top has a smallest hip ease (`hip_min` in `GARMENT_BLOCK`: 20 mm for knits, 40 for the sport coat with its vent, 60 for
shirt, vest and pajamas, 80 for jackets and coats). Where the chest and waist do not give it, the side seams run out wider in a straight line from the
underarm, as for a belly; the sport coat's four panel seams flare below the waist (`drafting.body_block`, `hip_level`). A seam check in every build says
so, the sketch shows the hip band and the finished hip is listed on every top that reaches the hips. The user's own patterns and the
sample man's are the same to the last point. *The survey below was wrong in one thing:* it counted the sport coat as roomy at the hips; it has 41 mm on
the user's body and had 5 mm on the sample woman, whose coat therefore changed.

**Missing.** `drafting.body_block` uses the chest and the waist and never the hips. On the user's body every top has at
least 89 mm to spare at the hips. On a pear shape (`fit.woman(900, 1650, "pear")`: bust 900, hips 1125 mm; the second number
is for bust 1030) the finished garment is smaller than the hips: T-shirt by 98 / 131 mm, sweatshirt and hoodie by 65 / 98, shirt by 35 / 68
with its pleat let out, chore jacket by 25 / 58, sport coat by 137 / 170, vest by 93 / 126. Nothing warns: no check, no note, and
the hip band on the sketch is only for the women's garments. The T-shirt, sweatshirt and hoodie have no women's version, so this
is what a woman gets.

**Where.** `drafting.body_block` (`belly`, `side_x` do this for the waist); `GARMENT_BLOCK`; `preview.ease_bands`; `sweep.py`.

**Direction.** A smallest hip ease per garment (say 20 mm for knits, 60 to 80 for wovens and jackets) at the hip line, or at the
hem when the garment ends above it. Where the chest and waist do not give it, the side seams flare from the waist down, as for a
belly. Everyone who has the room now keeps the pattern they have. Show the hip band on every top that reaches the hips, and
list the finished hip.

**Done when.** The sweep's pear shapes have the smallest hip ease in every top, checked in each build; the three sample files' patterns
are unchanged (hashes).

## 36. Know which measurements are real

**Done 2026-12-26.** Each box has its exact mm beside it (`lengths.Field`), so changing the units changes nothing (this half came with 33).
The two sample files mark every number as an estimate; a person made from one starts with 13 amber notes, on the form and on the cover. In a
file from before, a number that is still exactly the stock sample's is asked about ("Still the Sample man's?", `fit.still_sample`).
A click on the note says that the number is measured after all (`"_measured"` in the file).

**Missing.**
- *Changing the units changes the numbers.* Inches are shown to the nearest eighth, and pressing *Centimetres* converts what is
  shown, not what is stored. After Save, values have moved by up to 2 mm, so the stamp code changes and prints count as out of
  date. For a person started from a standard size the moved values also lose their "estimated" mark: of 13 estimates 7 are left for
  a men's L, 1 for an XXL. The cover then trusts numbers nobody measured.
- *The sample people's numbers are not marked at all.* Someone who types over some of the Sample man's numbers cannot see which are
  still the sample's. In the user's own file the shoulder width (460.0 mm) is still exactly the sample's, and the arm
  length (640.1) is within 0.1 mm of it.

**Where.** `app.gui`: `on_unit`, `read_form`; `app.update_estimated`; `models/*_sample.json`, `app.sample_person`, `seed_people`.

**Direction.** Keep each field's exact mm beside its text; a unit change only shows it differently, and only typing changes it. Give the
sample files `"_estimated"` for every measurement. For files that exist already, count a value equal to the stock sample's as
"still the sample's?" (amber, a question), not as an error.

**Done when.** Any number of unit changes and a Save leave the file as it was; a new person made from the sample shows
every untouched number in amber and on the cover.

## 37. Thigh and crotch length, for trousers that fit

**Done 2026-12-26.** Two measurements on the Measurements page that may stay empty (`drafting.fit_legs`). A crotch length sets the crotch seam itself, shared
between front and back, for a body of that length (within 3 mm; `p2_selftest`, 96 trousers of four seats); a thigh gets at least 40 mm of room just below the crotch (jeans
25 mm), a band on the sketch and a finished measurement. *A limit:* on small seats the seam can only be shortened so far (about 17 mm under the
usual length at a seat of 900 mm, 57 mm at 1020), because the seated rise sets the rest; the finished list then says which crotch length it is
cut for. The Measurements page asks again about a length more than 70 mm from the usual one. Without the two every pattern is the same.

**Missing.** Trousers are drafted from the seat, the rise and the waist. The crotch depth is worked out from a survey in which people
of one seat differ by 34 mm either way, and the thigh is not measured at all, although it decides whether jeans go on. Both take
one minute with a tape.

**Where.** `fit.OPTIONAL`, `RANGES`, `RATIOS`; `app.FIELDS` / `SECTIONS`; `make_assets.DIAGRAMS`; `drafting.crotch_room`;
`garments.trouser_draft`; `coats.pull_on_pants`; `preview.ease_bands`.

**Direction.** Two optional measurements. *Crotch length*: from the front of the waist through the legs to the back, at the height
the trousers are worn. When given, the front and back crotch seams are drafted to it (plus ease) instead of to the survey. *Thigh*: round
the fullest part, just below the crotch; a smallest thigh ease per garment, the inseam and side seam moved out where it is missing, and a
thigh band on the sketch. Left empty, everything stays as it is.

**Done when.** A crotch length 30 mm over the survey's gives a crotch seam 30 mm longer (within 2), shared between front and back; a
thigh of 680 mm gives jeans at least the smallest thigh ease; without them every pattern is the same (hashes).

## 38. Cut lines that do not turn back on themselves

**Done 2026-12-26.** `drafting.cut_loops` takes the loops out where the allowance changes at a shallow corner. The sweep checks every piece of
every body: no cut line crosses itself or turns back, and the allowance keeps its width (`p2_selftest`). Stitching lines unchanged.
Two pieces changed by more than 1 mm away from a hem: the pocket bags of trousers and shorts (4.6 mm, at one corner).

**Missing.** Where the allowance changes at a shallow corner, the cut line runs past the corner and comes back over itself for
1 to 11 mm: the front of the trousers and shorts below the pocket opening (15 mm allowance to 10), both pocket bags of trousers, jeans and
shorts, the sport coat's front and facing at the neck, and on some bodies its sleeves at the vent. On paper it is a thicker line.
In the SVG / DXF / AAMA files it is a loop, which a cutting machine follows and pattern CAD may refuse, and the
booklet's ruler table lists points out of order: "(11, 296) (9, 285) (23, 332)".

**Where.** `drafting.offset_outline` (the mitre between two different allowances); the ruler points in `wardrobe._curved_outline`.

**Direction.** After offsetting, take out points where the line turns by more than 150 degrees within 15 mm, and cut off loops at
their crossing. Then a check on every piece of every build.

**Done when.** No cut line in the sweep crosses itself or turns back, stitching lines unchanged, no allowance under its drafted
width by more than 0.5 mm.

## 39. A steadier projector session

**Done 2026-12-26.** The screens stay on while something is projected (`keystone.stay_awake`: Windows and the Mac are asked, and told when the last
window closes, however it closes). **G** lays a square of 100 mm (4 in) over the piece, within 0.2 mm through a tilted calibration, and
four marks that stay in one place on the floor, for tape; G again takes them away and nothing has moved. The page's lengths, and the words in the light, are
in the app's units.

**Missing.**
- Nothing keeps the computer awake. Tracing and cutting take many minutes without a key press, and Windows then switches the
  screens off or locks: the light goes out over half-traced fabric.
- A knocked projector goes unseen. The README says to put the gauge up again, which means leaving the viewer.
- Picture width, tape lengths and corners are in inches only, also for someone who works in centimetres.

**Where.** `keystone.Viewer`, `LiveModel.render`; the Projector page.

**Direction.** While the viewer is open, `SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED | ES_SYSTEM_REQUIRED)`, undone on
closing (`caffeinate` on a Mac). A key, **G**, lays the gauge over the piece: a 100 mm / 4 in square and the four corner
marks, to compare with tape stuck on the floor when calibrating. The page's fields in the unit chosen for the app.

**Done when.** The request is made on opening and dropped on closing, also after an error (tested with a stand-in); G shows a square
that measures 100 mm through a tilted calibration and hides it again at the same place; a width typed in cm gives the same frames as in inches.

## 40. One unit, and fractions everywhere

**Done 2026-12-26.** One module reads and shows every length (`tools/lengths.py`): "1 3/8", "1⅜", "-1/2", "2,5", also with a unit behind it
("64.5 cm" in a box that shows inches). All fields of the app use it, the design window and the Projector page included. With inches chosen the
booklet writes every mm of the steps, notions and layouts with its inches: "15 mm (5/8 in)". Tested on all 1074 step texts.
On the command line: `wardrobe.py --unit in`.

**Missing.** "1 3/8" is accepted on the Measurements page only. The Fit page shows its ranges as "-3 1/8..+5 7/8 in" and refuses "1 3/8";
so do the Compare window, the finished measurement in Preview, the height of a new person and the projector's lengths. The
design window is in mm only. The booklet gives finished measurements in both units, but every sewing step in mm ("at 15 mm", "fold the top
30 mm"), while a machine sold with inches has its seam guide in eighths.

**Where.** `app.parse_length` / `format_length` (they do it right already); the `float(...)` calls in `app.gui` and
`design_window.py`; `wardrobe.write_booklet`, the steps' texts.

**Direction.** Every length goes through `parse_length`, with minus signs allowed for the corrections. The unit is passed to the build. The
booklet writes mm in the steps as "15 mm (5/8 in)" for someone who uses inches, by one rule over the text when it is written, as
`set_seam_allowance` does, so no builder changes.

**Done when.** "1 3/8" and "-1/2" are accepted in every length field; with inches chosen, no step has a length in mm without its inches.

## 41. Ask only for the measurements a garment needs

**Done 2026-12-26.** `needs.py` holds what each garment is drafted from, found by drafting: eight bodies, every option, each measurement changed by itself;
its test finds it again and compares. The form saves with gaps, "Show only what I need for" leaves the fields of one garment, a new person can start
empty, and Make, the design window, the preview, 3D and the projector name what a chosen garment still lacks. A skirt needs the hips and a
length (its elastic is measured on the spot), pull-on pants three numbers, trousers four, a T-shirt eight (the arm and wrist only with long
sleeves). *Corrected from the survey below:* the waist and the hips count for every top, on a round body and on a pear. What is missing for the
dress form is worked out from the others and named as an estimate.

**Missing.** Save refuses until all 13 measurements are filled in, and Make saves first. Tried on the sample woman, each measurement
changed by 25 mm: the skirt's pattern depends on one of the 13 (the hips, and on the skirt length), the pull-on pants on 3, trousers on 4,
the T-shirt on 6, the shirt on 8. Someone who wants to try one simple garment has to measure neck, wrist and arm first, or invent them.

**Where.** `fit.REQUIRED`; `do_save`; `fit.check_measurements`; `wardrobe.load_measurements`.

**Direction.** Find out what each garment depends on (change each measurement, up and down, on several bodies and with every option, and
compare the pieces' fingerprints: the builders copy the measurements, so recording what is read misses some), keep it as a table and test
that it stays true. Save takes a form with gaps. Make names what the chosen garments still miss, and fills in the rest as estimates.
On the Measurements page, "Show only what I need for: [garment]".

**Done when.** A skirt is made from the hips and the skirt length alone; a shirt then asks for its own measurements by name.

## 42. Look after the people and their files

**Done 2026-12-26.** The button beside the person: Rename (file, earlier versions, designs and prints together, or nothing when a file is open somewhere), Make a
copy, Remove (to the recycle bin; the patterns only when asked), Save to a file and Open from a file (measurements, corrections, designs, what was
sewn; what is opened is checked, and a name cannot lead to another folder). `folders.py` asks Windows where Documents is; a
folder in use at the old place stays in use. Tested with a stand-in for a moved Documents folder; the recycle bin tried by hand with a file and a folder.

**Missing.** A person can be added, but not renamed, copied or removed, in the app. The files go to `Documents` under the user's
folder; where Windows keeps Documents in OneDrive (common on new PCs) that folder is another one or missing, so the patterns are not where the Help
page says. Nothing moves a person to another computer.

**Where.** `app.data_dir`, `list_people`, `do_new`.

**Direction.** A menu beside the person: Rename, Copy, Remove (to the recycle bin, with their folder only if asked), Export and
Import (one file with measurements, corrections and designs). Ask Windows for the Documents folder (`SHGetKnownFolderPath`); where a folder is in
use at the old place already, stay there.

**Done when.** A renamed person keeps their designs, prints and "changed since your print" marks; with a moved Documents folder
(tested with a stand-in) new files go to the real one and old ones are still found.

## 43. Words clear of the lines on a piece

**Done 2026-12-27.** `labels.py`: no word across the grain arrow, a placement, a dart or a slit; fold and reference lines are kept clear too where a place at
nearly full size is left. Where a title would have to shrink much, the arrow is drawn somewhere else on the piece in the same direction (eight pieces;
the piece itself does not change). Before: 176 words across an arrow projected and 73 on paper; now none on pieces over 150 mm wide, 13 on small
ones, counted by the selftest in every garment. Places are tried in blocks, so it is also faster than before.

**Missing.** Words keep off each other, buttons and notches now, but not off lines. On the four pieces looked at closely, the title of the shirt's
sleeve and of its chest pocket is printed across the grain arrow (its arrowhead is hidden in the pocket's title), the trousers' back pocket
bag the same, and "ARMHOLE: step 12 to ..." runs through the chest pocket's outline on the shirt front.

**Where.** `labels.py`; `wardrobe.draw_piece`.

**Direction.** Lines count as something in the way, at a lower price than words: first the grain arrow and placements, then fold and reference
lines. Where a title has no room beside the grain arrow, move the arrow (any place on the piece does).

**Done when.** `labels.py --selftest` counts words across a grain arrow or a placement in every garment, projected and on paper, and finds
none on pieces over 150 mm wide.

## 44. What was sewn, and how it fitted

**Done 2026-12-26.** "I sewed this..." on every garment's card and on the Fit page for the muslins (`sewn.py`, `sewn_window.py`): date, fabric, photo (a copy
goes beside the patterns), notes, the stamp code and the design; then 31 pictures of what one can see, by place, only those that make sense
for the garment. A click proposes the correction and an amount with the way to find your own number, for every garment (the muslins) or this
one. The card says "Sewn 2026-12-28, 1 correction", the Fit page and the booklet say which garment a correction was learnt from, and
removing the entry takes its corrections back. *Found on the way:* "Room at the waist" changed nothing on the straight-sided tops
(it was only a minimum); it is now that much room on all of them. A correction that would change nothing on somebody's garment (short sleeves)
says so. And the Fit page's "Make a top muslin" did not select the muslin. **Left:** the user's vest and the first muslins are to be written down by the
user; 3D-16 compares them.

**Missing.** What a sewn garment teaches outranks this list, but the app has no place for it. That the vest was sewn and
worked is only written in this file. Turning "it pulls here" into a correction is a matter of reading 17 descriptions on the Fit
page.

**Where.** The person's file; the Make page's cards; the Fit page; `fit.ADJUSTMENTS` (its texts already say what one sees);
the muslins' `G.fitting` tables.

**Direction.** "I sewed this" on a garment's card: date, fabric, version, stamp code, a photo, notes. Then "How does it fit?": pictures of
drag lines and folds by place (neck, shoulder, armhole, back, waist, seat, crotch); a click on what one sees proposes the
correction and an amount, for all garments or this one. The card then says "sewn 2026-11-28, fits". Start with the three muslins.
The answers are also what 3D-16 needs.

**Done when.** A muslin's fitting can be recorded without typing a correction by hand, and the next build has it and says why.

## 45. Small things

**Done 2026-12-27**, all but the shirt's chest pocket, which is for the user to decide.

- **Help and README behind the app.** Done: 3D, the design window, "I sewed this", the short form, the menu beside the person; moderngl in the licence line;
  `version.py` 2026.12.27 (set it again when the .exe is built).
- **The men's form was numbered 1, 3, 4, 7, 8.** Done: `diagrams.py` draws the picture for the fields that are shown, and both count 1, 2, 3.
- **The knee.** Done: where a leg edge turns more than 4 degrees at the knee it is a curve of up to 60 mm each way (`garments.round_knee`); seams at most
  0.7 mm shorter, back and front trued to each other as before, the J and K notches on the knee line. The inseam of the back turned 8 to 14 degrees.
- **The shirt's chest pocket** is 75 mm from the centre front and 20 mm from the armhole's stitching on the user's body. Shop shirts usually
  leave more at the armhole. To be decided by the user, on the muslin.
- **Building was slow for no good reason.** Done with 35: several garments are laid out side by side, with the same layouts.

# Added 2026-12-26: asked for by the user

"Make it easier to grab a seam and move the whole edge, not just a single point. More drag and drop. Pockets and buttons can be
scaled and rotated. Inner linings for most garments. Everything on the 2D or the 3D picture. Someone with only body measurements and a
vision can design a complete outfit." And: ten yards of muslin are on the way.

## 46. Take hold of a whole edge

**Done 2026-12-26.** `tools/edges.py` (its own test: every edge of six garments out and in, 348 pulls). An outline edit may carry
`"grab": "edge"` or `"corner"`: the outline between two real corners moves (runs that go on smoothly are one edge), its corners slide along the
lines that meet it, on a fold they stay on the fold. What is sewn to it goes along on every piece, in the same step: the other side of the seam,
a facing, a lining, the hem on the other side of the side seams. A corner swings both its edges. A straight edge moves straight across
itself; a curve (a neckline, an armhole) goes where the mouse goes.

In the window the edge under the mouse lights up on the board and on the body before it is taken; it can be taken 12 px beside its line and
anywhere in the seam allowance. "Takes the whole edge / Only a part of it" in the panel; Ctrl held down does the other one. Taking hold of an
edge again goes on with the same move. The panel shows one number, how far the edge is out of its piece, and what goes along. A
pull ends where the edge still goes and no piece folds over itself, and the line below says so; the end of a collar or a
band says which edge to pull instead. A piece is moved on the board by its inside, and one that grew pushes its neighbours aside; a garment that grew out of the
view on the body is framed anew.

The finished measurements follow (`tools/finished.py`): a hem 60 mm longer is 60 mm in the list, in the booklet and in the comparison with
clothes that fit. A length typed past what its correction allows is made up by a pulled hem (a T-shirt of 1100 mm is a dress).

Random work on it (`stress.py edges`, `work`, `drape`): 2700 designs with whole edges pulled up to 18 mm left four seams to look at; 182 on
the body without a fault. Every standard pattern is the same to the last point.

**The jeans' pocket bags (2026-12-27).** They reached past a front that was taken in at the centre front, and it was not only the pulling: on a narrow waist the bags as drafted
ran up to 4 mm past the seam, so the zip's seam caught them. They end 12 mm before it now, also when the front is taken in by hand (`pockets.trim_bags`).

**Left.** A front made much longer keeps its
number of buttons (the option "Front buttons" sets it).

## 47. Scale and turn everything that is put on

**Done 2026-12-26.** Parts (`tools/parts.py`) have a `rot`; the pockets and button rows a garment comes with are known by name
(`tools/pockets.py`, `G.own`), and an edit of one may carry `w`, `h`, `rot` beside its move `d`. The placement, the flap line, the
pieces it is made of (their hems, allowances and rounded corners stay), the numbers in the words, steps and shopping list, the sketch
and the body all follow. Buttons are one size on the whole garment; buttonholes keep their extra length and can be turned row by row.

In the window a selected pocket or button shows its grips in both views: corners, a knob, for an opening the lower end of its bag; the
wheel while it is held, `[` and `]`, numbers in the panel. A pull goes as far as there is room, in whole mm, and says what is in the way.
The panel scrolls when the window is low.

Tests: 198 sizes and turns of every own pocket and row of 18 garments (`pockets.py --selftest`), grips in `designer.py` and in the window
test, and pulls, turns and sizes in `stress.py work` (2550 moves without a fault).

**Found on the way.** The summer jacket's standard pocket bags hung 85-116 mm out of its hem; corrected, see the README. Any own bag that a
pulled hem leaves hanging out is said now.

**Left.** The sport coat's hip flap pockets run across the panel seam and can only be moved; the skirt's in-seam pocket and the trousers' front
pockets are edges (pull them). (The snaps of a storm flap are drawn on the body since 2026-12-27.)

## 48. Linings

**Missing.** Only the sport coat and the winter coat have one.

**Direction.** An option "Lining" on most garments (none, body, body and sleeves / to the knee / full), off by default so that
every standard pattern stays the same to the last point. Drafted from the shell's own pieces: cut to the facings, a pleat at the centre back
where the shoulders move, shorter at the hem, sewn in by steps in the booklet, its fabric on the shopping list. A tile "Lining" to drop on the garment.

**Done 2026-12-26** (`tools/linings.py`; the tile belongs to 49). Eighteen garments; the winter coat and the sport coat keep the linings they
had, the fitting muslins have none. A lining piece is its shell piece's outline in the same coordinates, cut and filled in where it differs
(`pc.behind`, `pc.twins`), so a pull can lay it on its shell again (`edges.Pull.lay`): 1900 pulls of 15 mm on 15 lined garments leave no seam that
does not fit. A lining to below the knee stays there when the hem moves, and goes along when the legs are cut off above it.
The pajama front's facing now reaches the shoulder (that one cut line changed). Left: a lining is not shown on the body (49), a bagged-out hem
(turned through a gap in a seam) and a separate winter lining with buttons are not offered, no lining has been sewn yet.

## 48b. Open fault found by the stress round

`python tools/stress.py work 110`: IndexError in designer.py `edge_under` (`pc.seam0` has fewer points than `pc.seam`) on lined or unlined pajamas after a corner
of TOP BACK is pulled -138, -156 mm, undone, and a button grip is pulled on TOP FRONT.

**Corrected 2026-12-26.** The outline as drafted (`seam0`) was not given the points that a pull adds to the outline (`design._densify`, `_insert`).
It was older than item 48.

## 49. Everything by hand, in both views

**Done 2026-12-27.** The strip goes on after the pockets and buttons with what this garment can have and has not now (`Model.details`): sleeves, cuffs, collars, zip or
buttons in front, linings, storm flap, loops, pockets that are switched off. A tile dropped anywhere on the garment, on the board or on the body, puts it on. A piece
dragged onto the strip, or off the body, comes off with the change that takes away least (`Model.without`: a cuff leaves the long sleeve, a shirt's collar its
stand, a sleeve's lining the lined body); what belongs to the garment says so and goes back to its place.

*Inside*, a new button under the body (and on the *See in 3D* page), shows facings, linings and front pocket bags where they lie behind the cloth
(`trim3d.inside`), each with its name; every pull and drag works on them as on the cloth, because they are drafted on its lines (3D-13 g). Lengths are pulled
at the hem (46).

**Tops without sleeves, 2026-12-27.** T-shirt, blouse, dress and women's shirt (`garments.NO_SLEEVES`: how much further in the shoulder ends). The T-shirt gets an ARMHOLE BAND,
the woven ones bias tape (`garments.armhole_band`, `armhole_tape`), not facings: one piece less, and it also catches a lining. Checked on three bodies with every lining:
seam checks, seam graph, 3D. That turned up two older faults. A closed ring sewn to an open chain could be matched to itself in `assemble3d._attach_slot`; `seam_graph_problems`
reports that now. And the knit sleeve and hem bands had their grain along the band, where a knit hardly stretches (`garments.stretches_along`; tested in `p2_selftest.py`).
**Left:** no one has sewn one; jackets, sweatshirt, hoodie and pajamas always have sleeves.

## 50. A whole outfit from body measurements

**Done 2026-12-27.** *Outfit* is a page of its own (`outfit_page.py`, rules and tests in `outfits.py`): the body from the measurements there are, those that are
missing worked out from the others and named; a rail of the 20 garments, dragged onto the body or clicked; the whole outfit seen together. What it has:
- *What goes over what* is fixed (trousers, shirt, vest, sweater, jacket, coat); a garment that takes another's place says so (jeans for a skirt).
- *Layers.* Every garment is draped by itself and kept; worn together the outer one keeps its shape and what is under it is pressed in, and is not drawn deep
  below. So a jacket comes off without anything being sewn again. Tops hang over the trousers; tucking in is not there.
- *Details* with a double click (the design window); an outfit remembers which design of each garment it wears, without choosing that design anywhere else.
- *Make all the patterns* builds them all and writes one *Shopping list* to print, with boxes to tick. *Save as a 3D file* writes a `.glb`.
- Outfits are saved with the person under their names, and do not date a print.

**Found on the way:** two 3D views open at once drew into each other (each has its own graphics context now); and the booklets named a fixed amount of
interfacing and pocketing among the notions beside the amount measured from the layout, often less than is needed. Only the measured one is given now.

## 51. Muslins for ten yards

**Done 2026-12-27.** `yards.py` (command line and tests) and *How far does my muslin go?* on the Fit page: how much there is and how wide, then three rounds, in
the order in which each teaches the most: the two fitting muslins cut together; both again with the corrections (they get cloth of their own, because they
cannot be cut before the first are read); a garment of your own in muslin, unless its cloth stretches. Folded or opened out flat, whichever takes
clearly less: at 45 inches flat saves half a yard a round. The plan can be opened as a PDF. For the sample man ten yards of 45 inch hold the first two rounds (4.3 yd
each) with 1.4 yd over; of 60 inch all three with a shirt (2.8, 2.8, 1.8).

*Found on the way:* the women's and the men's "Button-up shirt" had the same name in every list. The Projector page, the comparison and the design window always took the
women's, the Fit page always the men's. They have names of their own now.

## 52. Necklines, legs and skirts to choose from

**Done 2026-12-27.** Until now a garment could change its sleeves, collar, pockets and lining, but not its shape: one neckline, one leg, one skirt each. Three options more
(`design.PARTS`: `neck`, `leg`, `skirt`; what each garment takes is in `design.TAKES`), with tiles on the strip and in *Compare*; the garment as it was is the first choice,
and its pattern is the same to the last point.
- *Necklines* (`drafting.NECK_SHAPES`, `neck_shape`): T-shirt crew / scoop / V, sweatshirt crew / V, blouse and dress round / scoop / V / square / boat. The shoulder seam stays where it
  is and at least 60 mm of it is left. Facings follow (`womens.shaped_edge`); a V-neck's knit band is on the fold at the centre back and mitred at the point.
- *Legs* (`garments.leg_shape`): slim, wide, flared, reckoned from the seat and the thigh; the hem always goes over the heel. *Skirts*: straight (over 68 cm long with side slits), flared,
  gathered; the dress straight or A-line.

`shapes_selftest.py` drafts all of them on twelve bodies and measures what each name promises; 54 bodies were drafted once.

**Found on the way, all corrected:**
- The two-piece hood had a corner of 45 degrees at the crown, on the hoodie and two coats: a tip on the head. Seen only when all 23 garments were hung on both samples and looked at.
- The booklets gave the skirt's width at its top as its *hip* (15 cm too little), and the length of sweatshirt, hoodie and women's shirt 1 cm too long.
- An edge that runs into a fold at a slant lost part of its seam allowance there (`drafting.to_fold`): the blouse's back lining, and it would have been every V.
- In 3D: a band folded at its far end was not folded at all (`Drape._fold_path`); a V-neck's band was closed at the back (`assemble3d._set_place`); a wide leg began pressed flat against the other
  one and kept the crease (`drape.place_leg`).
- In the design window the box that says which version is being edited was squeezed to a sliver beside its buttons. It has a row of its own; `ui_selftest.py` checks its width.

**Left:**
- No one has sewn one. The V-neck's band and the square corner are the two to try first, in scrap.
- The *regular* trouser leg is the same 45 cm at the hem (pull-on pants 50 cm) for every size, as it always was; the new ones grow with the body.
- Shapes still not there (the waist seam is: 55; a trouser front with pleats: 56): princess seams, a raglan
  sleeve, a hood in three parts (the only way to be rid of the ridge along its seam).

## 53. Full sleeves

**Done 2026-12-27.** Three kinds more of the shared part *sleeve* (`garments.sleeve_with_end`: `puff`, `bell`, `bishop`), for blouse and dress, puff and bishop for the women's shirt. As kinds of the
same part they came with the tiles, *Compare*, linings and measurements needed.
- *Puff* (`drafting.puffed`): the cap is spread between its B and C notches and raised; below them it is the plain sleeve's to the millimetre, so there it is sewn flat. The D notch lies where even
  gathers bring the shoulder seam. *Bell* (`drafting.belled`): narrowest at the elbow, the hem square to the seam and lowest in the middle. *Bishop*: up to 69 cm wide below, into a wrist band.
- None is wider than a pair can be cut from folded cloth 150 cm wide (`garments.FULLEST`).
- The sketch draws them as they look on: round over the band, with their gathers (`preview._sleeve`).

`shapes_selftest.py` has them; 54 bodies were drafted once, plain and lined, 1512 drafts.

**Found on the way, corrected:** on one of the 54 bodies the 3D view sewed the lining of a blouse or women's shirt upside down at the side: a notch that lay near the dart by chance counted for more
than the lettered notches being 9 cm apart (`assemble3d._score_pair`, `BP_FAR`). Of all garments on all bodies only those four seams changed.

**Left:** no one has sewn one. A raglan needs a body of its own. Pajamas and the T-shirt have no full sleeves: heavy cloth and knits do not gather well.

## 54. A flat collar

**Done 2026-12-27.** `tools/flat_collar.py`: blouse and dress, round neckline (`design.WHEN`), ends round or pointed.
- Drafted as by hand (`Laid`): the back laid against the front at the shoulder, the shoulder points 15 mm over each other, the neckline of both traced, the outer edge 65 mm beside it (less on a short
  shoulder). The overlap makes the edge about 8 mm shorter than the garment under it, which is what rolls it over the seam. It ends 5 mm before the centre back.
- A point of the collar knows where it lies on front or back. The sketch (`on_garment`), the 3D view (`drape.place_flat`, `Drape._laid`) and a pulled neckline (`follow`) all go by that. The neck edge
  follows a pulled neckline exactly, the outer edge a smoothed one.

**Found on the way, corrected:**
- In 3D one half could turn up while the seams were closed, and stay up: one time in eight on the sample, on three of 29 bodies after a first attempt. It is held on the cloth it was drafted on until
  the seams are closed, and laid out once more then: none of 29. `Drape.problems` says so if one ever stands.
- Dragging the collar off would have changed the neckline to a scoop: that takes the collar off too, and came first in the list (`designer.Model.without`).

**Left:** no one has sewn one. Other necklines have no collar (a V would want a sailor or a shawl collar); a tie or bow at the neck; a stand-up band on the blouse.

## 55. A dress with a waist seam, and the waist as a number to type

**Done 2026-12-27.** `tools/waist_seam.py`: two values more of the dress's option *Skirt*, `waist_gathered` and `waist_flared`.
- *Bodice*: the darted block cut off at the waist. What bust and waist differ goes into the side seam (45 mm at most on an edge) and a waist dart each in front and back (45 mm at most, none under
  10 mm); what those cannot take stays as room. 45 mm of ease at the waist, by the fit style, never under 30.
- *Skirt*: gathered 1.7 to 1, or a part of a ring whose inner edge is the waist seam (36 degrees a quarter, more where the hips need it). A quarter is never wider than 69 cm: folded cloth.
- It is drawn on below the bodice, so length, sketch and 3D go from one piece to the other. After a pull the flared skirt is fanned until its edge fits the bodice again (`waist_seam.follow`),
  a gathered one takes the difference in its gathers and its note says the new lengths.
- An option can depend on several values of another one now (`design.applies`): the lining goes with the straight and the A-line dress only, is greyed out otherwise, and says why it went off.
- The finished waist can be typed for the five tops that are drafted to one (`fit.edit_key`), with a sentence where the least room is reached.

`shapes_selftest.py` has it: fit of the seam with the darts closed, six pulls, the seam graph, the zip, two drapes. 54 bodies drafted once, 648 drafts.

**Found on the way, corrected:**
- The seam graph never sewed a waist to a waist: two such edges in one step meant "finish both" (`assemble3d._waist_seam` where the builder says it is a seam). Darts of a piece on the fold were
  known on one half only (`dart_mouths`).
- The dress's zip was 56 cm for everyone and ended 23 mm below the waist of the tallest body (README, change log).
- `design.py`'s test tried every combination of every option, 128 s with the collars; an option that does nothing with the others as they are is tried once: 45 s.

- In an outfit a wide garment came through the coat over it in patches: 334 cm2 of a gathered dress under the winter coat. `outfits.layer` pressed a point under the *nearest* cloth, and beside the
  edge of a storm flap, a lapel or a collar the nearest is that edge, not the front below it. A second pass goes by what the eye meets first: along the way out from the body every point has to be
  under the innermost layer (`outfits._innermost`). The test counted 0 points outside all the time; it asks what is seen from outside now (`shows_through`). 0 cm2, in 1.3 s instead of 0.9.
- No pocket, zip or button could be put on the new skirt, its hip pockets were not painted on the body, and the sketch said nothing about waist and hips: three lists of piece names did not know it.
  The test goes through the pieces of every garment the 3D view shows now.

Its lining (added later the same day): `linings.dressed(skirt=...)` ends the bodice's lining at the waist and cuts the skirt's like the skirt, 25 mm shorter; the two are sewn together there and
tacked to the waist seam at the sides. `waist_seam.follow` fans it with the skirt. A gathered skirt's lining is gathered as much as the skirt: with a thick lining that is a lot of cloth at the waist.

**Left:** no one has sewn one. No sleeveless one with straps; the waist darts are straight, not shaped to the body below the bust.

## 56. Trousers with pleats, and bands that fit after a pull

**Done 2026-12-27.** Option *Front* of trousers and shorts: `flat` (as ever) or `pleats`.
- `garments._trouser_draft(pleat=...)`: the front is slashed down its crease to the knee and opened at the waist (`pleat_width`: 0.035 of the seat, 28 to 42 mm); everything between crease and side
  seam moves out by `pleat_open`, all at the waist, nothing from the knee down, no corner there. Side seams are trued as always. The pocket keeps its distance to the side, the pleat 34 mm or more
  to the pocket on every body of the sweep. The seat's ease, in the finished list and in the sketch's band, has it in.
- Drawn as two short lines like a cuff's pleats, so the seam graph and the 3D view fold them (`_attach_waistband` measures the front with its pleat closed). In the sketch it is folded at the waist
  (`preview._Half.pleat`). The front lining has the same pleat, basted the other way.

**Found on the way, corrected** (all of it in the program before; `shapes_selftest.sewn_on` has it now):
- **A waistband did not fit trousers pulled at the side.** It is sewn to the front, the back and, where the front's corner is cut off for the pocket, to the pocket's side piece; the last was not
  counted, so half of what a pull adds went missing: 27 mm in all for 15 mm, 72 mm for 40 (`design.pocket_corner`). A pulled pocket edge made the band longer though the waist was the same.
- Jeans' waistband and a jacket's collar were lengthened in proportion where only a difference is to be kept: `attached_seams` says `ratio` for bands that are stretched on, and for them alone.
- A band is stretched evenly, the body where it is pulled: notches E, W and N are set where the seam is now, a knit neckline's Q at its new quarters (`design.meet_bands`), and the right half keeps its 40 mm of underlap.
- `pockets.follow_opening`: side piece and bag follow the front's pocket edge.
- `drafting.hem_up` left a hem unmirrored when a pull had bent it by hundredths of a millimetre: 7 mm off at the side.

- `drape.Shape.cut`: a pocket edge that ran along a pulled side seam crossed it more than once, or ended just short of it, and the 3D view gave up with an error.
- **Nothing said when a garment was pulled too small to put on.** Two designs of the stress rounds had "cloth inside the body": not the 3D view's fault, their necklines were smaller than the neck.
  `tools/wear.py` measures the garment as it is against neck, head, arms, hands, hips and heels and adds a sentence to the notes. 599 drafts on 54 bodies are silent, so its limits are below
  what any draft leaves.

- **A folded band stopped being the same on both sides of its fold.** Pulled at a corner, one end of a sleeve band was longer than the other although the two are sewn to each other (6 to 9 mm for
  a pull of 10), and the 3D view could stop with an error; pulled at one long edge, the fold line was no longer in the middle, so the raw edges did not meet. `design._both_halves` adds the moves of
  both halves, `edges._square` takes a corner as its two edges, the fold line keeps its place, and no band gets narrower than `BAND_LEAST` (10 mm folded). Bands, waistbands, welts and folded pocket
  bags alike: of 2416 pulls 129 left a seam that did not fit, now 5 do (four, on the sport coat's centre back, with a note).
- The right half of a waistband got 10 mm shorter when the end of the left one was pulled 10 mm longer: it followed the way back only. It is now drafted to its own length plus what the seam changed.
- "Outseam incl. waistband" counted a pull of the band on its cut width, not folded.
- The finished waist of the dress with a waist seam lost its darts twice when the waist line was pulled (837 mm said, 950 mm there), and the new note then called it too tight. `Pieces.darts` looks for the
  darts as drafted on the edge as drafted (`pc.darts0`); `shapes_selftest.waist_line`.

**Left:** no one has sewn them. One pleat a side, not two; none for the pull-on pants. `wear.py` speaks of single measures; it does not know that a waist is too high or a crotch too short.

## 57. The design window on a small screen

**Done 2026-12-28.** GitHub's Windows machine has a screen of 1024 x 768; the design window opens at 944 x 648 there, its board 337 x 436. Two checks of `ui_selftest.py` failed on it and on no other computer.
- *Names* (`design_window.Board._clear_names`): they moved across their piece only. They go along it too, up to a line beside it, and on two lines where one has no room; those that find no place
  choose first in the next round (`_arrange`). A name that the board's edge would cut off goes elsewhere.
- *Picking a piece up*: the reach of an edge was held to a part of the piece's box, which for a curved facing is much wider than the facing. It goes by the widest place inside the piece now
  (`designer.Model.deep`). On a piece only its own edges count, not those of the one beside it (`Board.edge_at`). Four pieces could not be moved at all on that board.
- The test took the sleeve's lining 74 mm below the cap, which was the cap's edge there. It takes pieces by their middle.

`ui_selftest.py --screen 1024x768` (`SPM_SCREEN`) opens the windows as on such a screen, and the design window is tested at that size on every computer with a larger one. Names measured on all 23 garments,
plain and lined, both samples, at 1024 x 768, 1366 x 768 and 1920 x 1080: none over another.

**Found on the way, corrected** (the same machine has four slow cores; the outfit part of the window test failed there next):
- Every change of an outfit began a thread that lays the garments over each other, and none of them ever stopped: three at once after three quick changes, and the window waited for them too.
  `outfits.layer` asks on the way whether it is still wanted (`Late`).
- The test allowed 90 s for three garments, which such a machine sews one after the other: 90 s for each now. It waited for jeans that were off again, and sewed nine garments only to read their names on the
  board. `ui_selftest.py` opens one window for two cores (`--at-once`), says how long each part took, and when one fails how far it came.

**Left:** the pieces are laid out in wide rows whatever the shape of the board, so a tall narrow one is two thirds empty and everything on it is small.

# Added 2026-12-28: free-form editing, pattern interchange, posed 3D, and adoption

The aim of this group is not another catalogue garment. It is to make the app a place where a
pattern can come from anywhere, be changed freely, be proved on a body in motion, and be passed
to a friend without a manual. `docs/open_pattern_resources.md` has the links and licence notes.

## 59. Free-form editing: draw and alter, not only choose options

**Priority:** P0, after a small common geometry layer (60). **Done 2026-12-28** (as far as the list below says). The designer could pull
edges, corners, marks and sewn-on parts, and could switch the options a builder offers, but it
could not make a new piece, move a dart, slash and spread, or split a piece. That was the biggest
difference from Seamly2D/Valentina and from the newer browser CAD tools. An imported
piece must also be editable, or import/export is only a viewer.

**Started 2026-12-28.** `docs/freeform.md` describes the data and the window. `tools/pattern_doc.py` is the common piece/garment document: cut and
stitch lines, per-edge allowances, line/arc/quadratic/cubic paths (flattened only for the renderer),
notches, grain, folds, internal lines, text, fabric/quantity, stable ids, and the steps/seam
graph; `python tools/pattern_doc.py --selftest` round-trips a drafted piece and a whole garment
and refuses a crossing outline. `tools/freeform.py` stores custom pieces and operations in the
design version (`freeform`, beside `edits`): `add_pieces` puts them in the draft, `apply_ops`
moves a dart, and `add_steps` writes their seams/darts/hems with the usual machine wording.
Custom pieces are ordinary `Piece` objects, so the board's edge/corner pulls, labels, layouts,
PDF/SVG/DXF, the seam graph and `garment3d.json` see them; `drape` gets a runtime recipe from
their `place` (`front`, `back`, `waistband`, ...). The design window has Draw piece, Move dart,
Add seam, Delete piece, Piece options (fabric, cut count, grain, fold, place) and Blank board; a
blank `custom` garment is supported by `wardrobe.build_garment`. Tests:
`python tools/freeform.py --selftest` covers a dart moved to the shoulder and undone, custom
pieces saved/reopened, a piece cut on the fold, a four-seam gathered skirt on the blank board,
its cutting layout and tiled PDF, and the seam graph sound. **Also now in the working tree:**
`tools/freeform_edit.py` and the rest of `freeform.py` add vector anchor/curve editing, smooth
and corner points, mirror/duplicate, per-edge allowances, notches and marks, slash-and-spread,
lengthen/shorten, flare/gather, split/join, and steps that can be edited and reordered.
`python tools/freeform_selftest.py` checks vector edits, both sample bodies, fold-aware
splits and joins, and seams after step edits. It uses converted pattern documents.

**The rest, 2026-12-28.**
- *Cuts drawn on the piece.* **Ops...** has "Draw it on the piece...": two clicks, and the line runs from outline to outline at any
  angle. Slash and spread, opening from a hinge, lengthen/shorten and split use it.
- *Open from a hinge* (`freeform_edit.hinge_doc`, op `hinge_spread`): the cut opens where the first click was and hangs together at the
  second. Only the opened edge gets longer; every other seam keeps its length, to 0.2 mm on both sample bodies. The side with the fold
  (else the one with the grain) stays. A cut through the fold or a dart is refused with that reason.
- *Marks stay* through split and join. Lines over the cut are cut too, the grain arrow is moved into each half, and both halves get a
  notch with a new letter, off the middle so that it shows which end is which. What cannot be kept (a dart or a buttonhole under the
  cut) is said in the design's notes. Curves stay curves now; before, a split made them many short lines.
- *Notches and layers in 3D.* The seam graph met notches with the same letter already. Now notches without letters that lie at the same
  places (within 3 %) get one, on the sheet, in the step and in 3D; a seam marked shell or lining is sewn in that layer only; a letter
  that is to be matched but is on one edge only is said.
- *On the board:* clicks snap to edges and folds too; the selected corner's place can be typed; marks and internal lines, straight or
  curved, can be clicked on the piece.
- *A mistake found:* a point added on a curve always went to the curve's middle, wherever the click was.
- Checks: `freeform_selftest.py` (9 tests; two bodies and an imported piece), and three steps of the window test.

Not done: matching two *stretches* of an edge (whole named edges only), and a dart that a cut goes through. No garment made this way has
been sewn.

**Where.** `drafting.Piece` (`seam`, per-edge allowances, notches, grain, folds, marks), `design.py`
(the saved edits, `apply_edits`, `seam_pairs`, `linked_edits`), `edges.py`, `designer.Model`,
`design_window.Board`, `assemble3d.seam_graph` (what is sewn to what), `wardrobe.write_booklet`
(steps and cut table). `export.py` already has a piece-to-SVG/DXF mapping to reuse.

**Direction.**
- [x] **A common piece document.** Add `tools/pattern_doc.py`: an import/export-neutral description
  of a piece (cut outline, stitch line, per-edge allowances, Bézier/arc segments, notches, grain,
  fold, internal lines, text, fabric, quantity, stable id) and of a garment (pieces + an explicit
  seam/assembly graph). Convert `Piece` to/from it. Keep curves as curves, with a flatten
  tolerance for our polyline renderer and for machines.
- [x] **A custom-piece path.** Let a design hold pieces that no builder made. Store them as data
  in the person's design/version, with their own ids, so undo, stamps, versions, print and 3D all
  see them. A custom piece must carry fabric, cut count, grain, fold, notches and a name.
- [x] **Drawing tools on the board.** New piece from polygon/curve; add/delete/move point; corner
  and smooth point; line/Bézier handle; close outline; mirror/duplicate; set grain and fold; set
  per-edge seam allowance; add notch, button/buttonhole, text and a straight or curved internal
  line. Snap to grid, existing points, edges, folds and the 10 mm/1 in rulers; type exact mm.
- [x] **Pattern-making operations.** Move/rotate a dart (close it where it is, open it at the
  chosen seam); slash-and-spread with the hinge point and amount shown; lengthen/shorten along
  any drawn line; add flare/gathers along an edge; split a piece along a line and join two pieces
  along a seam. Each becomes a saved, undoable operation, not a destructive bitmap.
- [x] **Seam/assembly editor.** For custom and imported pieces, choose two edges or stretches,
  set direction, match points/notches, layer/facing/lining role, and the order of sewing. Suggest
  likely partners by length and shape, but require a click. (A stretch of an edge: done 2026-12-28 for pieces that were drawn or
  imported. It becomes an edge of its own, "hem part"; a drafted piece is sewn along whole edges.) This is what lets the 3D seam graph,
  the booklet steps, the checks and the cut list understand a new piece.
- [x] **Steps and checks.** Generate a default step for each seam/hem/dart with the existing
  machine-specific wording; let the user edit or reorder it and keep those edits with the design.
  Refuse an open outline, a self-intersection, a seam with no partner and a piece with no fabric,
  with the same plain reasons the designer gives now.
- [x] **Interchange first, then polish.** Start with one operation (move a dart), then one custom
  piece, then slash-and-spread. Keep the existing option-based builders unchanged for standard
  garments; a user can always convert a standard piece to a custom one, with a note that it will
  no longer follow builder updates.

**Done when.** Starting from a blank board, a user can draw a simple gathered skirt with a
waistband, set its grain/fold/allowances, pair its seams, add steps, save/reopen it, and get a
booklet, PDF, projector pieces and a draped 3D view, all with the normal checks. On a copy of a
blouse, a bust dart can be moved to the shoulder and back, with undo and no stale-output warning
on any view. Every operation has a headless test on at least two bodies and one imported piece.

## 60. Pattern formats: import and export in the formats people actually have

**Priority:** P0 for the common geometry layer, SVG/DXF/AAMA and tiled PDF; P1 for Seamly and
size layers; P2 for cutter/plotter formats. **Missing.** Export is good; import is mostly a
viewer. `pdfpattern.py` projects PDF pages one by one and only handles vector PDF page size; it
cannot join a print-at-home tiled PDF or use a Seamly measurement file. A free-form editor needs
a trustworthy way in and out.

**Started 2026-12-28: SVG, DXF and AAMA files are read as pieces** (`tools/pattern_io.py`, no new library).
- *What it reads.* SVG: paths with every command (curves stay curves), basic shapes, copies, nested transforms, layers, words; this app's own classes and FreeSewing's. DXF as text, R12 to R2018: lines, polylines with bulges, arcs, ellipses, splines (exact curves up to degree 3), blocks turned and mirrored, `$INSUNITS`; the numbered AAMA / ASTM layers.
- *Nothing is guessed in silence.* A file that does not say how big it is raises `NeedsScale` with the size each likely answer would give. `Result.words()` lists what every layer became, what was decided without the file saying so, and what was left out. A piece whose outline crosses itself, or that has no room for its allowance, is refused with the reason. Sizes lying in each other are never taken for a cut line and its stitching line.
- *A cut line stays the file's.* `Piece.give_cut` keeps the cut line as read, corners and all, until the outline, an allowance or the fold is changed; then it is worked out anew.
- *Loose lines.* CAD drawings are often single lines in no order. `_chain` walks round the outside of whatever meets end to end; lines inside, hanging on a corner or drawn twice do not disturb it.
- *In the app.* The design window's **Import a pattern file…** and the Projector page's **Show a pattern file...** open the same window (`import_window.py`): size, layers and what each holds, what the outlines are, the allowance, and a picture of the pieces; a click leaves one out. `keystone.py live file.svg --layer ... --file-unit in` does it without the app.
- *Checked against others.* 1200 random paths and transforms agree with svgelements, and six DXF versions written by ezdxf are read as ezdxf reads them, but for two splines: a closed one that ezdxf draws outside its own control points, and a weighted one that it approximates. Both were used in a throwaway folder and are not part of the app. The tests kept here are `tests/formats` (eleven small files in the manner of Inkscape, Illustrator, FreeSewing and CAD programs, our own shapes) and all 23 garments written as SVG, DXF and AAMA and read back: 0.02 mm off at most, folds, notches, words and cuts the same.
- *Found on the way.* A plain line put on a piece with **Marks…** stopped the PDF and the piece pictures (`KeyError: 'mark'`); any style prints now. A piece on the fold whose grain does not run along the fold was called too large for the fabric; the message says what is wrong. The live viewer's **+** key blocked the app for 6 to 9 s on a 4K screen (PIL's rank filters again, as with the room-light key on 2026-12-12) and Windows closed the window test for it; it uses `_square` now, with the same pixels, in about 3 s. Every other key still takes 1.5 to 2 s there.

**Done 2026-12-28: print-at-home PDFs are joined into one sheet** (`pdfjoin.py`; *Show a pattern file...*, then **Join the pages...**).
- *How it finds out.* Four things speak for a layout: names such as A1 or 1B written on the pages; the border, the clipping or the edge of the print that is the same on every page; strips that two pages have in common; and the lines, which go on on the next page at a true join. Each line is followed with its slope and counts for or against by how likely it is by chance. Where a program put the whole line on both pages and only clipped it, the same shape on both gives the step to a hundredth of a mm. Rows or columns first, covers, and empty pages left out are tried.
- *It says how sure it is*: how many lines go on, which pages touch no other, groups of pages that no line holds together, a test square that is not as large as the words beside it say. The pages, the pages in a row, the order, the step and the start can be corrected; a click shows a join large.
- *The sheet* is one PDF page with the lines and layers as they were (nothing is redrawn), to save for a copy shop or to project. Longer than 5 m it counts in larger units, as PDF asks.
- *Tests.* `pdfjoin_selftest.py`: a T-shirt and a skirt cut into pages in eleven ways, clipped and with the lines ending at the joins; every page in its place, the step within 0.15 mm (0.07 at worst); the joined sheet drawn beside the one before it was cut; scans; our own two kinds of print PDF; ten kinds of file that must be refused. One file with parts that nothing connects is allowed to come out wrong, if it says that it is not sure.
- *Found on the way.* `pdfpattern.py` took no notice of a page's own unit (`/UserUnit`), so a bought projector file longer than 5 m would have been shown too small. Corrected and tested.
- *Not tried:* a real bought pattern.

**Done 2026-12-28: Seamly and Valentina patterns are drafted here, and measurements come from and go to other programs.**
- *Patterns* (`seamly.py`, `.val` and `.sm2d`). The file holds the drafting, not an outline: all its point, curve, arc and move tools, formulas and
  variables are gone through again. Each piece keeps its curves, the allowance of every edge, notches, grain line, inside lines, fold and how many to
  cut. *Import* and *Show a pattern file...* ask for the measurements: the file the pattern names, another one, the person who is open, or typed.
- *Tried on Seamly's own collection* (46 patterns of format 0.2 to 0.7, from its public test folder; not kept here): 9 are drafts without pieces; of the
  other 37, 34 give pieces, 159 in all, among them a man's shirt of 17 and a coat of 33. 10 pieces are refused, each with its reason: outlines that cross
  themselves in the file, formulas broken on purpose, and pieces joined with the tool Union, whose result the file does not hold. The results were
  looked at, not compared with Seamly's own drawing of them.
- *Measurements* (`measures.py`, `measure_window.py`; the menu beside the person). In: `.smis`, `.vit`, `.smms`, `.vst` (one person or a table of sizes,
  old tags too), FreeSewing's JSON, and CSV tables with a column for each person or size, any unit. Names are matched by a list, never by
  likeness; every one can be given another place. Out: Seamly, Valentina, FreeSewing, CSV.
- *Designs without the person*: now a shared project (`.spm`, item 61), with no name, measurement or fit correction in it.
- *Tests*: `seamly_selftest.py` (32 tools against answers worked out by hand, a skirt in old and new words), `measures_selftest.py`.
- *Not possible*: SVG that FreeSewing reads. FreeSewing draws patterns from code and opens no SVG; ours opens in Inkscape and any drawing program.

**Done 2026-12-28: several sizes in one PDF, and files for machines.**
- *Sizes* (`sizes.py`, `sizes_window.py`; *Several sizes...* on the Make page). Each size is drafted from its own body in the table of sizes, never
  scaled, in the design and fit style of the open person. Every piece lies nested in all sizes (fold on fold, else by the middle); "Size M" is a
  layer, its stitching line another one that starts hidden. One sheet, or A4/Letter pages with a cover and a map. On the command line people can
  take the place of sizes. The app's own page joiner puts the A4 pages together by itself, which the self-test uses.
- *Machines* (`cutter.py`; made with *Also export*). `<garment>_cut.svg`: cut, notch, score, pen and check layers, letters as outlines, no text, dashes
  or transforms. `<garment>.plt`: the same as HPGL, a pen for each layer, cut last. Pieces on the fold are opened out whole. `--fabric` gives every
  copy, pairs mirrored, grain along the roll; `--length` splits onto mats.
- *Not tried*: on a real plotter or cutting machine. Which axis runs along the roll differs between makes; X is used, as most do.

**Done 2026-12-28: OBJ files, and a body scan as a reference.**
- *Out*: every place that saves a 3D file (outfit page, `outfits.py`, `drape.py`) writes `.obj` with its `.mtl` as well as `.glb`: metres, Y up, front
  to +Z, said in the file's first lines.
- *In* (`mesh.py`, `scan_window.py`; *Compare with a body scan...* beside the person): OBJ and PLY, text or binary. The unit is the one in which it is a
  person, up is the longest side, the front is where the toes point; holes are bridged. A tape round chest, waist and hips beside the typed numbers.
  Nothing is taken over, drafted from it or dressed.
- *How good the tape is*, on dress forms saved as scans: within 1 mm at one height where the arms hang free, 1 % for the fullest place; "about", up to 5 %,
  where the arms join the chest. **No real scan has been tried**, nor has an OBJ been opened in Blender or CLO.

**Left:** no real file from FreeSewing or a pattern CAD has been tried yet, only files written in their manner; grading and size tables in an AAMA file; `<textPath>` words; pictures in an SVG as a tracing background; everything below without a tick.

**Where.** `export.py` (SVG/DXF/AAMA mappings), `aama.py` (layers, blocks, units), `pdfpattern.py`
(pypdfium2/pypdf, layers, page sizes), `keystone.live_items`, `wardrobe.Piece`/PNG metadata,
`people.py` (measurement import/export), `docs/3d_sources.md` (provenance).

**Direction.**
- [x] **Format library, not one-off parsers.** Put reading/writing behind `pattern_doc` (59).
  Add `tools/pattern_io.py` and a corpus in `tests/formats/` with expected units, piece counts,
  bounding boxes, notches, grain and fold lines. Every importer reports what it mapped and what
  it dropped; nothing silently becomes 100 dpi or 1 unit = 1 mm.
- [x] **SVG in and out** (the 100 mm square since 2026-12-28; the importer measures it and says when another program rescaled the file). Read physical `width`/`height`, `viewBox`, nested transforms, groups
  and layers, `path` (including Bézier/arc), basic shapes, line styles, text and our `class`/`id`
  conventions. Preserve our semantic classes (`cut`, `seam`, `notch`, `grain`, `fold`, `mark`)
  and provide a manual mapping dialog for foreign files. Consider `svgelements` (MIT) instead
  of a partial parser. Export one piece per file and a layered combined sheet as now, with
  `1 unit = 1 mm` and an optional 100 mm calibration square.
- [x] **DXF in and out** (our own reader; no DXF newer than R12 is written). Use `ezdxf` (MIT, after a size/dependency review) or our own small
  reader for R12-R2018: `$INSUNITS`, blocks/inserts, POLYLINE/LWPOLYLINE/SPLINE/ARC/CIRCLE,
  TEXT/MTEXT, layers and transforms. Map cut/sew/notch/grain/fold/internal layers both ways.
  Keep the existing R12 writer for compatibility; add AAMA/ASTM import with the same numbered
  layers and text fields, and say which fields are unverified.
- [x] **PDF: tiled, layered and projector** (done 2026-12-28, `tools/pdfjoin.py`, `tools/join_window.py`; see below). Join print-at-home pages with an assisted stitcher:
  detect the page grid and overlap from repeated content where possible, show the proposed
  joins, let the user correct columns/rows/overlap, then write one vector PDF and/or one
  LiveModel item. Keep A0/projector PDFs and size layers as now. Detect a 100 mm/4 in
  calibration square and warn when its scale disagrees with the page. A raster-only PDF is a
  tracing background, not an editable pattern; say so.
- [x] **Seamly/Valentina and FreeSewing** (done 2026-12-28: `tools/seamly.py`, `tools/measures.py`; see below). Read `.val`/`.sm2d` (XML) and the matching
  `.vit`/`.vst`/`.smis`/`.smms` measurements, curves included, through our own parser (GPL code
  stays out). Import FreeSewing SVG with its layers/paths and units; export SVG it can read.
  Add a CSV measurement mapping (column -> our field, unit, name) for spreadsheets and other
  apps. Keep person export/import and add a design-only option.
- [x] **Size layers and cutters** (done 2026-12-28: `tools/sizes.py`, `tools/cutter.py`; see below). Write a layered PDF with one size per optional-content group,
  and a nested grading sheet, using the same pypdf layer machinery. Add HPGL/PLT for plotters
  and a cutter-friendly SVG (mm, no text in cut paths, separate cut/score layers, a
  registration square); leave proprietary Cricut/Silhouette formats alone.
- [x] **3D interchange** (done 2026-12-28 for what stands still: `tools/mesh.py`; skinning and animation come with the poses, item 62). Export posed garments as glTF/GLB with skinning/animation and OBJ for
  static meshes, with scale and axes stated. Import OBJ/PLY only as a body-scan/reference mesh
  for now, behind the 3D provenance rules.

**Done when.** Our own SVG, DXF and AAMA files round-trip through the importer to the same
pieces within 0.1 mm (or a documented curve tolerance), units and layers included. A FreeSewing
SVG, a Seamly pattern+measurement pair, a plain CAD DXF, a multi-size layered PDF and a tiled
print-at-home PDF each import with their scale and layers correct, or are refused with a reason.
The importer tests run headlessly in the suite. Projection can use the stitched PDF and the
imported SVG/DXF without converting them to our drafted garments first.

## 61. Open pattern resources, and a library worth opening every week

**Priority:** P1. **Missing.** The app has no place for patterns that came from elsewhere, and
its open-source neighbours are not linked. Someone who owns a PDF pattern has to remember where
it is, which size/layers to use and which pages are printed. The resources worth studying are
listed in `docs/open_pattern_resources.md`; the app should make them useful without bundling
them blindly.

**Where.** `pdfpattern.py`, `keystone.live_items`, `app.py` Projector/Make/Help pages,
`people.py` (portable projects), a new `library.py` and a small JSON index under the app's data
folder.

**Direction.**
- [x] **Pattern library.** Store a bought/imported pattern's file, source URL, designer, licence
  note, sizes/layers, page range, stitch/calibration settings, fabric notes and tags. Open it
  straight into the projector, a print/reprint, or the free-form editor. Keep the file where it
  is or copy it into `Documents\Sewing Patterns\library`, with duplicate detection.
- [x] **Open resources in Help.** A curated page of the links in
  `docs/open_pattern_resources.md`, each opening in the browser and saying what it is for.
  Record the licence of anything the user chooses to keep. (Not done: "Download a sample to test
  import". The app downloads nothing; the links lead to the places that have some.)
- [x] **Seamless projector use.** Remember the chosen layers/pages/stitch for each library
  pattern, and "project this pattern" from the library. A phone/tablet remote on
  the local network (`tools/remote.py`: next/back/blank/G/line weight and moving, a one-time code, no internet). Not tried on a real phone
  yet, only with a program that does what a phone's browser does. Calibration from a photo of a mat/grid stays on hold (item 13.6).
- [x] **Shared projects.** A portable `.spm` bundle: the pattern/design, versions, a preview and,
  when asked for, the PDFs, with body measurements left out. A friend opens it, applies the design
  to their own measurements, and sees what is tested/untested. App version and migration rules are
  in it. (Fit corrections, photos and fitting notes are left out too: they describe a body.)
- [ ] **A corpus, not a scrape.** Ask permission to include a handful of open sample patterns
  in the test corpus, with attribution. Do not scrape pattern sites or redistribute files whose
  licence is unclear. *Waits for somebody to ask; until then `tests/formats` holds our own shapes.*

**Done 2026-12-28: the library and shared projects.**
- *My pattern library...* on the Projector page (`tools/library.py`, `tools/library_window.py`). Every pattern file that is
  shown is in it by itself, with its layers and pages, how its pages were joined, or its scale, roles, allowance and the pieces
  left out. One click shows it again in the same way. A Seamly pattern is drafted for whoever is open. The same file under
  another name is one entry. A file that is gone or is another one than before is said, and set up again.
- The list is `library\library.json` in the app's folder. One that cannot be read is put aside, never written over.
- *Share designs with a friend...* and *Open a shared project...* in the menu beside the person (`tools/share.py`,
  `tools/share_window.py`). They take the place of the file of designs of item 60, which was never in a release. A project is drafted for the
  person who is open before it is offered, and what does not work out for them is said. Patterns from the library are never put in.
- Reading a project trusts nothing: sizes are limited, nothing is unpacked by a name the file gives, damaged files and
  files of a newer kind are refused in words.
- `tools/trust.py` says what is known of a pattern (drafted, seams checked, muslin sewn, fits); shared projects use it, the
  app's own pages not yet (63).
- Not tried: a friend's computer, and a real bought pattern.

**Done when.** A pattern downloaded from one of the linked resources can be added to the
library, have its size layer and stitch chosen, be projected, printed and reopened a week later
without setting it up again. A friend can open a shared `.spm` on another computer, see no
measurements, apply it to their own body and build it, with a warning if the app version is
newer.

## 62. 3D range of motion: fit while moving, not only standing still

**Done 2026-12-28, but for the sewn comparison and a moving file.** The user dropped the wait for a sewn muslin on 2026-12-28; everything the app says of
a pose carries "a guide only". What was built and measured is in `IMPROVEMENTS_3D.md`, 3D-17.

**Priority:** P2 until 3D-16 has passed its neutral-muslin gate; then P1. **Missing.** The form
is a static A-pose and the cloth is settled once. It cannot answer the questions people ask
when they move: does the armhole pull when I reach, does the seat/rise work when I sit, does
the knee bind when I climb, does the shirt stay tucked? The detailed 3D plan is 3D-17 in
`IMPROVEMENTS_3D.md`.

**Where.** `body3d.Form` (sections, mesh, distance grid), `drape.Drape` (placement, collision,
solver), `pane3d.py` / `view3d.py` (view and GLB), `outfits.py` (layers), `sewn.py` (fit record),
`docs/3d_sources.md` (provenance and the no-SMPL/no-AMASS decision).

**Direction.** The short version; 3D-17 has the tests and gates.
- [x] (`tools/poses.py`; the back does not bend) Build our own articulation: shoulder, elbow, hip, knee and torso joints fitted to the
  measured form, with smooth skin deformation and the neutral pose unchanged vertex for vertex.
- [x] (five poses and pose files; standing and posed one after the other on the 3D page, no timeline) Start with four useful poses: arms forward/up, sitting, a deep knee bend, and a walking
  stride. Store poses as open JSON joint angles; add a timeline and side-by-side neutral/posed
  views, not a full animation studio.
- [x] (no seat to sit on) Recompute the body collision per pose, move through poses gradually with the cloth
  settling at each step, and keep the neutral result cached. Add a simple floor/seat collider.
- [x] (which piece pulls and where, how far hems, sleeves and legs move; `--reach` is the sweep) Report what changes: grain/weft stretch, seam strain, room at chest/seat/thigh/knee, and
  a plain "pulls here" note. Later, sweep a joint until a limit and report the range of motion.
- [x] Export posed meshes as GLB/OBJ (`drape.py --pose`, `poses.py --out`); a person's body scan can be compared with (item 60).
- [x] The movement itself in a GLB, as an animation (done 2026-12-28: `poses.py --film`, `view3d.glb(film=)`; opened and played in Blender 5.1: each piece as large and in the same place as in our own reading at four moments).
- [ ] Validate against the same person in the same pose, photographed/measured in a sewn
  muslin. Do not use AMASS/SMPL or MakeHuman code; CMU clips and CC0 assets are options only
  after the licence review in `docs/open_pattern_resources.md`.

**Done when.** With the same garment and neutral drape, a person can sit and raise both arms
without cloth entering the body or the solver exploding, and the app shows where the garment
now pulls. Bone lengths and neutral girths are unchanged, the result is repeatable, and a sewn
muslin in the same two poses has been compared with the view. Then, and only then, add walking
or automatic range-of-motion sweeps.

## 63. What makes us and our friends prefer it

**Priority:** P0 for trust and first success, P1 for sharing and convenience, P2 for breadth.
**Missing.** Features are no longer the only gap. A friend compares the app with a browser tab,
a polished commercial app and a pattern bought from a designer. Installation warnings, a steep
setup, English-only text, a stale Mac build and no way to share a project all count against it
before the drafting is seen.

**Where.** `app.py` (`gui`, Help, Projector, Make), `build_exe.bat`, `build_mac.sh`, the GitHub
workflows, `people.py`, `folders.py`, `sewn.py`, `docs/brief.md`, and the tests.

**Direction.**
- [x] **First success in 15 minutes** (done 2026-12-28: `tools/start_window.py`; the short films are not made, and nobody has timed it yet: `docs/friends_test.md`). A first-run path with a sample body and a skirt or top
  muslin: measure (or choose a size), preview, print a test page or calibrate the projector,
  make the pattern, and record the sew. Keep expert options folded away. Add short videos/GIFs
  of calibration and of one whole-edge/dart edit, not a long manual.
- [x] **Trust on every screen** (done 2026-12-28, `tools/trust.py`). A badge: `drafted`, `seam-checked`, `muslin sewn`,
  `fit recorded`, `3D compared`. The garment's card, the booklet, the PDF's first page, the projector's line and a shared
  project say the same words ("Seams checked on paper. Not sewn yet: sew the top muslin first."). Never call an
  untested option "fits"; keep the current-output and stale-PDF guards.
- [x] **A sewing mode** (done 2026-12-28: `tools/projects.py`, `tools/sew_window.py`; every build leaves `sewing.json`). One step at a time with its diagram, a checkbox, the relevant piece and
  the machine setting; resume where you stopped, on the computer or printed booklet. Show what
  changed if a design is rebuilt after printing.
- [x] **Friends and families** (done 2026-12-28: `share.py`, `sizes.py`, `others_window.py`, `remote.py`). Design-only sharing (61), several bodies in one project, family
  size sets and multi-size layered PDFs, and a "make this for another person" flow that keeps
  designs but never copies measurements by accident. A phone remote for the projector (61).
- [ ] **Professional distribution** (done 2026-12-28: the update check, the problem file and the text of a release page, `tools/update.py`, `tools/problem.py`, `docs/release.md`;
  open: a signing certificate, which the owner must buy, the first release, and the Mac). Code-sign the Windows exe, add an update check and a
  release page, restore and test the Mac build, and give a clear first-open path on both. Add
  a crash/"report a problem" bundle: app version, OS, build.json, log and a redacted person
  file, with the user choosing what to attach.
- [ ] **Accessibility and language** (done 2026-12-28: everything to click in the main window is reached with Tab, pressed with Enter or Space and outlined, and tested to be; open:
  screen readers, for which Tk 8.6 offers nothing, so it needs another toolkit; translation, when a language is chosen). Keyboard-only paths for every core action, visible focus,
  screen-reader labels, scalable text, and externalized UI strings. Translate the first-run
  path and the sewing steps before translating every expert option.
- [x] **A fabric/project shelf** (done 2026-12-28: *My sewing...*; the notions stay in the booklet). Extend saved fabrics with quantity on hand, photo, fibre,
  width, cost and care; deduct used yardage after a project. Track planned/cutting/sewing/done,
  link the pattern, fabric, notions, photos and fit record, and keep it all local.
- [ ] **Measure whether it wins** (the list is written, `docs/friends_test.md`; waits for three friends). A task list for three friends: install, calibrate, print one
  pattern, project one piece, import a bought PDF, edit a dart, share a design. Time each task,
  count wrong turns and paper waste, and ask what they would open tomorrow. Fix the top three
  reasons before adding another garment.

**Done when.** Three friends can install without an OS warning, finish the first-run project,
and choose this app over the alternatives for the tasks above. They can explain what is
tested and what is not, share a design without sharing measurements, and use the same project
on a second computer without stale pieces or PDFs.

## Suggested order

**As of 2026-12-28:** 2 to 8 are done as far as they can be at the computer. What is left is 1, the sewing, and what waits for people, money or a decision: the table
"What is still open" at the top. The next useful thing is a sewn top muslin, not another feature.

| Order | Work | Why first |
|---|---|---|
| 1 | Physical muslins (existing 3D-16) + visible trust badges (63) | Everything else is judged on whether the patterns fit. |
| 2 | Common geometry document and format test corpus (60), then SVG/DXF/AAMA round-trip | Import, free-form editing, grading and the library all stand on it. |
| 3 | Move a dart, then custom pieces and slash-and-spread (59) | The highest-value free-form operations, without a full CAD rewrite. |
| 4 | Tiled-PDF stitching, SVG/DXF import, Seamly measurements (60), then the library (61) | Makes patterns people already own usable, and makes the app a hub. |
| 5 | First-run path, sharing, signing/updates, sewing mode (63) | Turns a powerful tool into one friends will install and keep. |
| 6 | Multi-size layered PDFs and family size sets (60, 63) | Broadens use without changing the drafting core. |
| 7 | Posed 3D: sitting and arms up, then range of motion (62 / 3D-17) | Valuable only after the neutral drape has earned trust. |
| 8 | Walking, body scans, automatic motion sweeps and phone remote (62, 61) | The expensive, optional layer once the rest is used. |

## 58. Final patterns: the current pieces, and paper only where it is needed

**Done 2026-12-28.** The last check before cloth, projecting and printing, and two ways not to print the whole garment again.
- **A build says what it was made from.** `wardrobe.write_build_info` writes `build.json` beside the pieces: app version, the garment's stable stamp mark (measurements, fit, design, seam allowance and version, without the name or date), shrinkage, stripe repeat, and the list of piece PNGs. `expected_build_info` / `current_build` compare it with the choices now. The app's *Show the pattern pieces* reuses only a complete build that matches; otherwise it rebuilds with the Make page's nap, width, repeat, uneven and shrink options, and shows nothing when that build fails. Before, a folder left from an older measurement or design was projected as it was, and a changed shrinkage was not noticed at all.
- **A stable mark.** `wardrobe.stamp_mark` is the part of a stamp that does not change with the date: `#code`, fit style, version and the "from a standard size" note. It is written in the PDF manifest too (`code`, `mark`, `app`). The Make page's *Print PDF* and *Only the changed pieces* ask before opening a PDF whose mark or app version differs from the person now, instead of letting an old print look current. The name is not in it: a PDF made by the command line for the same body is not called stale.
- **Print at 100%.** `paper.set_print_preferences` sets `/ViewerPreferences << /PrintScaling /None /PickTrayByPDFSize true >>` and `/PageLayout /SinglePage` on every generated PDF and on extracted pages, so a reader that honours it does not default to "Fit". The cover's test square remains the real check.
- **A test page, and replacement pages.** `paper.cover_page` writes page 1 alone; the Make page has *Test page*. `paper.reprint_pages` reads the tile ids back from the PDF (`page_ids`: A1, B2 ...; the cover and the map are recognised and skipped) and writes only those pages, with their ids and registration marks unchanged; the app's *Reprint pages* dialog and `python tools/paper.py reprint pattern.pdf A1 B2` do the same. Neither changes the print baseline.
- Tested in `paper.py --selftest` (the reader settings, a one-page test, A1 + C1 reprinted with their ids, an unknown page refused), `safe_output_selftest.py` (a build's identity, a changed measurement/shrink/repeat, a missing piece) and the app's window test (a fresh build reused, 4% shrinkage rebuilt; a test page and one tile printed with the baseline untouched).
