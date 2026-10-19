# sewing pattern projector

Design sewing patterns parametrically and project them onto fabric at TRUE
scale/geometry. See `docs/brief.md` for the design rationale (short version:
software computes a 4-point homography from the measured projection and
inverse-warps the image; the projector's own optics then undo the warp —
built-in "keystone correct" buttons can't do this properly). With the projector
pointing straight down the homography collapses to a plain scale, and all you
need is a **yardstick** (see "Setting up" below).

## Tools

| Tool | What it does |
|---|---|
| `tools/wardrobe.py [--only tee shirt pants vest jacket sport_coat] [--check]` | **Made-to-measure wardrobe** from `models/measurements.json` → `out/wardrobe/`: one 1:1 PNG per piece (piece IDs, lettered notches, "STEP n to X" on every sewn edge), cutting layouts on folded fabric with yardage, and an illustrated HTML booklet per garment (materials, cut table, cutting, numbered sewing steps with colour-matched seam diagrams). Start at `out/wardrobe/index.html`. Engine: `tools/drafting.py` (block, sleeves, piece model) + `tools/garments.py` (garments + instructions) |
| `tools/paper.py [--only shirt ...] [--paper letter\|a4] [--pieces H3 H6]` | **Print-at-home PDF** per garment → `out/wardrobe/<garment>/print/<garment>_letter.pdf`: page 1 = how to print + 100 mm / 4″ test square, page 2 = page map + each piece's pages, then the pattern tiled onto Letter/A4 pages (frame line, page IDs A1 B1 …, neighbour IDs in the margins, triangles to line up). Tape the pages together and cut out on the solid line, like a paper pattern. Vector, exact scale; `--selftest` |
| `tools/keystone.py gauge --span 1200 --w 1920 --h 1080 --out gauge.png` | **Yardstick gauge sheet**: full-frame, inch rulers on all four edges, a 36″×18″ (or whatever fits) box with its diagonal. Raise/lower the projector until the bottom ruler reads true; the left ruler agreeing means the aspect is right; top = bottom and right = left means no tilt |
| `tools/keystone.py tile (--span .. \| --corners .. \| --sides ..) --w .. --h .. --out frames/ [--ext jpg] <pngs, folders or *.png>` | Turn pattern PNGs into **frames** (images exactly the projector's size, all at one scale). Pieces bigger than the frame are split into tiles with lettered registration crosses (same marks in neighbouring tiles); every frame carries inch rulers along its bottom and left edge, a caption and a 100 mm bar; auto-rotates 90° when that needs fewer tiles. Reads dpi + piece window from wardrobe PNGs. PNG or JPG |
| `tools/keystone.py show [--list] [--monitor N] <frames>` | Full-screen viewer for the projector over HDMI: each frame fills the projector display exactly (no zoom/crop/transition/cursor); arrow keys step through. `--list` shows every display's real resolution (the W H to gauge and tile at). Refuses mixed frame sizes |
| `tools/keystone.py calibrate W H` | Full-frame calibration sheet (numbered corner brackets 1–4) for the tape method |
| `tools/keystone.py apply (--span .. \| --corners .. \| --sides ..) --pattern p.png --out o.png` | Warp ONE pattern into a native-resolution full frame, centred in the usable light; warns with the clipped amount if it doesn't fit (use `tile`). `--dpi` defaults to the PNG's own and refuses a mismatch |
| `tools/keystone.py verify (--span .. \| --corners .. \| --sides ..) --out v.png` | 1:1 scale-test sheet (200 mm square + Ø100 mm circle) |
| `tools/keystone.py scale ...` | Older inch-ruled reference square; `gauge` replaces it |
| `tools/pattern_tool.py make-skirt --waist 700 --hip 950 --length 600 --flare 40 --part both --out out/skirt.png [--svg out/skirt.svg]` | Parametric 4-way A-line/straight skirt block (front/back), white-on-black, grain line, notches, 10 mm waist ruler, 50 mm scale bar, SA included |
| `tools/pattern_tool.py make-waistband --waist 700 --band_h 40 --out out/waistband.png` | Double-fold waistband (length = waist + 50 mm closure overlap + SA; cut height = 2× band_h + SA), FOLD line + CLOSURE marker |
| `tools/keystone.py selftest` / `tools/pattern_tool.py selftest` | Headless geometry tests → `HEADLESS PASS` |
| `tools/make_demo_pattern.py` | Renders `out/demo_pattern.png` (400×300 mm test panel) |

`run_selftest.bat` runs the keystone + pattern + paper self-tests and the wardrobe seam checks.

## Printing on paper instead

No projector needed: `python tools\paper.py` writes one PDF per garment into
`out\wardrobe\<garment>\print\`. Print it at **100% / Actual size** (never "fit to
page"), portrait, single-sided; measure the test square on page 1 (100 × 100 mm, bar
4″) before printing the rest. Pages are tiled in rows A1 B1 C1 … then A2 B2 …: cut or
fold back each page's right and bottom margins on the frame line, lay it over the
next page so the frame lines and triangles coincide, tape, then cut the pieces out on
the solid line (seam allowance included; dashes are the stitch line). Page 2 lists
which pages each piece is on, so a single piece can be printed alone, or use
`--pieces H3 H6` to make a PDF of just those pieces. Grid pages with nothing on
them are left out (page 1 names them and the neighbouring pages' margins say
"A5: blank, not printed"); `--blanks` keeps them if you want a complete
rectangle of paper. Roughly 25–40 Letter pages per garment, 60 for the sport
coat with its lining; `--paper a4` for A4.

Three ways to tell `keystone.py` how big the light is on the floor; every command takes one:

| Flag | When | What you measure |
|---|---|---|
| `--span 1200` | projector level, pointing straight down (the normal case) | nothing: you set the projector height so the gauge's ruler matches a yardstick. `1200` is the frame width you chose, in mm; `--span 1200x675` if you measured both |
| `--sides "s12 s23 s34 s41 d13"` | projector tilted, or you want the last millimetre | 5 tape lengths between the calibration sheet's corner brackets: the 4 sides in 1→2→3→4 order + the 1→3 diagonal. Solves the full keystone |
| `--corners "x1,y1 x2,y2 x3,y3 x4,y4"` | you want the pattern in a specific place/orientation on the fabric | the 4 corners' positions from a marked origin |

## Setting up: the yardstick method

Projector on a stand, pointing straight down at fabric on the floor.

1. Native resolution **W H** of the projector (`keystone.py show --list`, or Windows
   display settings). Projector keystone correction off, zoom/aspect at native.
2. Choose the frame width on the floor, **SPAN** (mm). 1200 mm puts a 1080p
   projector about 5–6 ft up and takes most pieces in one frame; pants and coat
   fronts tile into 2. Bigger = higher and dimmer.
3. `python tools\keystone.py gauge --span 1200 --w 1920 --h 1080 --out out\gauge.png`
   and show it full-screen (`python tools\keystone.py show out\gauge.png`).
   Yardstick on the **bottom** ruler: raise/lower the projector until 36″ is
   36″. The **left** ruler must read true as well (if not, the projector isn't
   square to the floor). **Top** must match bottom and **right** must match
   left (if not, it's tilted: level it with a bubble level, or switch to the
   tape method).
4. `python tools\keystone.py tile --span 1200 --w 1920 --h 1080 --out out\wardrobe\shirt\frames out\wardrobe\shirt\pieces`
   (`--ext jpg` for JPGs), then `python tools\keystone.py show out\wardrobe\shirt\frames`.
   Every frame has the same rulers as the gauge: lay the yardstick on the
   bottom ruler any time. If it drifts, the projector moved: put the gauge up
   again and re-set the height. Nothing has to be regenerated.

Why frames instead of showing the piece PNGs directly: every piece PNG is a
different pixel size, so a "fit to screen" viewer shows each one at a different
scale and you'd have to re-set the height per piece. Frames are all exactly
W×H px at one mm-per-pixel, so one height setting holds for the whole session,
and pieces too big for the light are tiled with registration marks.

Skirt construction (see `pattern_tool.py` docstring): front hip = 48% of hip
circumference, back = 52%; side seam straight waist→hip (at `--hip_line`,
default 200 mm), vertical below (straight skirt) or straight flare to the hem
(A-line, `--flare` mm per quarter); ease spread over 4 quarters (default 4 mm);
seam allowance on top/bottom/side (default 10 mm); fold edge = centre front.

## Setting up: the tape method (tilted projector)

A projector that can't point straight down (lens offset, no cradle) throws a
trapezoid; a yardstick can show you that (top ruler ≠ bottom ruler) but can't
fix it. Then:

1. `python tools\keystone.py calibrate <proj_W> <proj_H> --out out\calib.png`
   and show `out\calib.png` full-screen (native resolution, projector keystone
   and screen-fit settings OFF).
2. Tape the 5 straight segments between the numbered brackets — the 4 sides in
   1→2→3→4 order plus the 1→3 diagonal — in mm. (Alternatively, mark a tape-cross
   origin and read each bracket's x,y in mm for `--corners` — this also lets you
   set the pattern orientation on the fabric.)
3. Use `--sides "s12 s23 s34 s41 d13"` in place of `--span ..` in the `gauge` and
   `tile` commands above. The rulers on the frames are drawn through the solved
   homography, so they come out straight and true on the fabric; check them
   with the yardstick exactly as in the level case. If text reads mirrored:
   re-measure corners in the same rotation direction (1→2→3→4).

## Review (2026-10-19): sizes + projection legibility

**Sizes.** All 37 seam checks and 60 piece pixel checks pass; the PNGs are 1:1
at 100 dpi (pHYs stamped, measured within 0.4 mm of the drafted cut lines).
Finished sizes from the 2026-10-17 measurements (chest 42″, waist 46.5″, seat
45.5″, neck 16.5″, shoulder 18″, sleeve 25″, pant waist 38″, inseam 34″, rise 10″):

| Garment | Finished chest | Ease | Length (nape→hem) | Other |
|---|---|---|---|---|
| T-shirt | 45.6″ | 3.5″ | 30.7″ | neckline 20.2″, band 85% |
| Shirt | 47.9″ | 6″ | 31.5″ | collar 17.4″ (+0.9″), sleeve+cuff 25.4″ from the extended shoulder, cuff 10.6″ |
| Vest | 45.9″ | 4″ | 27.2″ | stand collar 65 mm |
| Chore jacket | 49.9″ | 8″ | 29.9″ | sleeve 24.8″ |
| Sport coat | 47.1″ | 5″ | 31.5″ | waist 49.6″ (body 46.5″ + 3″ — wider than the chest, as the body is), sleeve 25.4″, lapel 3.5″ |
| Trousers | — | — | outseam 44.4″ | waist 38.6″ (+0.6″), seat 47.9″ (+2.4″), inseam 34″, knee 22.8″, hem 17.7″ |

All within normal menswear ease (tee 2–4″, shirt 5–8″, vest 3–5″, jacket 6–9″,
sport coat 4–6″; trouser seat 2–3″). Things to watch at the first fitting, not
bugs: the sport coat's armhole is drafted 10 mm shallower than the shirt's
(`sd_extra` 10 vs 20 in `drafting.GARMENT_BLOCK`; shoulder pads make up most of
it — if it binds over a shirt, set it to 20); shirt and coat sleeves run ~1″ past
the wrist-bone measurement (deliberate bend/blousing room; shorten at the hem
if you like); the trouser crotch depth has only 10 mm over the sitting rise
(snug, fine for a flat front — add 10 to `ycl` in `make_pants` for more room).

**Projection.** Text and lines on the pieces were sized for paper (11 pt ≈ 4 mm,
0.4 mm lines): invisible from standing height through a projector at ~0.6 mm
per pixel. Now: labels ≥ 6 mm, piece IDs 12 mm, notch letters 8 mm, stitch
line and marks ≥ 0.9 mm; the 6″ grid is gone from the piece windows. The
frames carry inch rulers (9 mm digits) and the `--span` + `gauge` yardstick
workflow above replaces tape-measuring for a level projector.

## Review fixes (2026-10-17)

- **`--sides` calibration projected every pattern MIRRORED.** Lengths can't distinguish a
  quad from its mirror image; `reconstruct_quad` picked the counter-clockwise one, but a
  front projector's corners 1→2→3→4 run clockwise seen from the lit side. Fixed, with a
  handedness selftest. (Text read backwards; asymmetric pieces would have been cut
  wrong-handed.)
- **`apply` silently clipped pieces**: the image's top-left was pinned 40 mm *outside* the
  light (the left inch ruler never showed) and anything past the projected area was dropped
  without a word (~29% of the vest back on a 1100×620 mm projection). Now centred + fit
  report, and `tile` handles any size from the real calibration (replaces the fixed 860 mm
  "sections").
- `--dpi` mismatch silently rescaled: dpi is now stored in / read from the PNG.
- Legacy `pattern_tool make-jacket` sleeve: the cuff corner ran back up to the cap. Fixed.
- Wardrobe: drafting engine moved out of `out/` into `tools/`; vest front facing now reaches
  the shoulder (it couldn't join the back neck facing); sport coat facing cleared off the
  dart / pocket mouth, plus full lining pieces; trousers front cut along the slant pocket,
  separate pocket-bag facing/under pieces, left/right waistbands, correctly-handed fly
  facing, matching waist SAs; T-shirt and button-up shirt added. The old
  `out/xxl wardrob/` output is superseded by `out/wardrobe/`.

## Verification

- `run_selftest.bat` last green: 2026-10-19 — keystone 15/15 (adds --span frame size, ruler tick spacing/pixels, handedness + tile round-trip, WxH parse), pattern 20/20, wardrobe 37 seam checks + 60 piece pixel checks.
- 2026-10-17 — keystone 12/12 (adds --sides handedness, fit rectangle, tile round-trip, dpi guard), pattern 20/20, wardrobe 37 seam checks + 60 piece pixel checks.
- Earlier (2026-09-22) —
  - keystone: 8/8 (sides+diagonal reconstruction recovers the quad to 2e-13 mm;
    homography recovery ~6 µm on a 1920×1080 grid, round-trip mean diff
    0.06/255, all 4 pattern edges within ≤1 mm of true, no mirror)
  - pattern: 7/7 (100 mm square renders 99.6×99.6 mm, waist slope / hem /
    height / flare within 2 mm, waistband length + cut height within 2 mm)
- Real-world check is OPEN until Jeff's projector is set up (needs a human:
  measure corners, eyeball the `verify` sheet).

## Next iterations (queued)

- More patterns: bodice sloper (front/back) with darts, sleeves.
- SCAD tripod leveling cradle (lens axis normal to fabric): `lib/` + `render/`
  per the local fab conventions (see scad-drafting skill).
- Optional: photo-based corner detection (needs a camera; would replace the
  manual mm measurements).
#   s e w i n g - p a t t e r n - m a k e r  
 