# sewing pattern projector

Design sewing patterns parametrically and project them onto fabric at TRUE
scale/geometry through a skewed projector. See `docs/brief.md` for the design
rationale (short version: software computes a 4-point homography from measured
corner positions and inverse-warps the image; the projector's own optics then
undo the warp — built-in "keystone correct" buttons can't do this properly).

## Tools

| Tool | What it does |
|---|---|
| `tools/pattern_tool.py make-skirt --waist 700 --hip 950 --length 600 --flare 40 --part both --out out/skirt.png [--svg out/skirt.svg]` | Parametric 4-way A-line/straight skirt block (front/back), white-on-black, grain line, notches, 10 mm waist ruler, 50 mm scale bar, SA included |
| `tools/pattern_tool.py make-waistband --waist 700 --band_h 40 --out out/waistband.png` | Double-fold waistband (length = waist + 50 mm closure overlap + SA; cut height = 2× band_h + SA), FOLD line + CLOSURE marker |
| `tools/wardrobe.py [--only tee shirt pants vest jacket sport_coat] [--check]` | **Made-to-measure wardrobe** from `models/measurements.json` → `out/wardrobe/`: one 1:1 PNG per piece (piece IDs, lettered notches, "STEP n to X" on every sewn edge), cutting layouts on folded fabric with yardage, and an illustrated HTML booklet per garment (materials, cut table, cutting, numbered sewing steps with colour-matched seam diagrams). Start at `out/wardrobe/index.html`. Engine: `tools/drafting.py` (block, sleeves, piece model) + `tools/garments.py` (garments + instructions) |
| `tools/keystone.py tile (--corners ... \| --sides ...) --w .. --h .. --out frames/ <pngs, folders or *.png>` | Split pieces bigger than your projected area into full-frame tiles with lettered registration crosses (same marks in neighbouring tiles), a caption and a 100 mm check bar; auto-rotates 90° when that needs fewer tiles. Reads dpi + piece window from wardrobe PNGs |
| `tools/keystone.py show [--list] [--monitor N] <frames>` | Full-screen viewer for the projector over HDMI: each frame fills the projector display exactly (no zoom/crop/transition/cursor); arrow keys step through. `--list` shows every display's real resolution (the W H to calibrate and tile at). Refuses mixed frame sizes |
| `tools/keystone.py calibrate W H` | Full-frame calibration sheet (numbered corner brackets 1–4) |
| `tools/keystone.py apply (--corners ... \| --sides ...) --pattern p.png --out o.png` | Solve display→fabric homography, warp one pattern into a native-resolution full frame, centred in the usable light; warns with the clipped amount if it doesn't fit (use `tile`). `--dpi` defaults to the PNG's own and refuses a mismatch. `--sides` = 4 sides (1→2→3→4) + 1→3 diagonal (5 tape lengths — easiest on the floor) |
| `tools/keystone.py verify (--corners ... \| --sides ...) --out v.png` | 1:1 scale-test sheet (200 mm square + Ø100 mm circle) to confirm the setup |
| `tools/keystone.py scale (--corners ... \| --sides ...) --w 1920 --h 1080 [--size 36] --out o.png` | **36″×36″ reference square with INCH rulers** (tick every inch, label every 6″) — project it and verify the setup is 1:1 with a yardstick. `--size` sets the square's side in inches (default 36) |
| `tools/keystone.py selftest` / `tools/pattern_tool.py selftest` | Headless geometry tests → `HEADLESS PASS` |
| `tools/make_demo_pattern.py` | Renders `out/demo_pattern.png` (400×300 mm test panel) |

`run_selftest.bat` runs the keystone + pattern self-tests and the wardrobe seam checks.

Skirt construction (see `pattern_tool.py` docstring): front hip = 48% of hip
circumference, back = 52%; side seam straight waist→hip (at `--hip_line`,
default 200 mm), vertical below (straight skirt) or straight flare to the hem
(A-line, `--flare` mm per quarter); ease spread over 4 quarters (default 4 mm);
seam allowance on top/bottom/side (default 10 mm); fold edge = centre front.

## Setup: projector on a stand, fabric on the floor

The intended rig is a projector on a tripod/stand **3–5 ft** above **fabric laid
flat on the floor** (Jeff, 2026-09-22). Two practical notes:

- **Measuring the corners is the only manual step.** Easiest on the floor: tape
  the 5 straight segments between the numbered corner brackets — the 4 sides in
  1→2→3→4 order plus the 1→3 diagonal — and pass them with `--sides`. That fixes
  shape + scale (the homography), no perpendicular axes needed. If you also want
  the pattern to land in a specific orientation (grain line along the fabric
  grain), use `--corners` with a grain-aligned origin instead.
- **Fit at 1:1.** At a 3–5 ft throw the projected area may be shorter than a
  full 24″ skirt, so a long piece may not fit on the floor at true scale in one
  projection. Options: move the projector further back, use a shorter length, or
  project the piece in overlapping top/bottom sections and trace each. (Say which
  you'd like and I'll add a sectioning mode.)

## First real use (needs a projector)

1. `python tools\keystone.py calibrate <proj_W> <proj_H> --out out\calib.png`
   and show `out\calib.png` full-screen (native resolution, projector keystone
   and screen-fit settings OFF).
2. Measure the projected corners. **Easiest on the floor:** tape the 5 straight
   segments between the numbered brackets — the 4 sides in 1→2→3→4 order plus the
   1→3 diagonal — in mm. (Alternatively, mark a tape-cross origin and read each
   bracket's x,y in mm — this also lets you set the pattern orientation.)
3. `python tools\keystone.py apply --sides "s12 s23 s34 s41 d13" --w .. --h .. --pattern out\skirt.png --dpi 100 --out out\skirt_frame.png`
   (or `--corners "x1,y1 x2,y2 x3,y3 x4,y4"` for the origin method)
4. Project `out\skirt_frame.png` full-screen; confirm with the `verify` sheet;
   trace. If text reads mirrored: re-measure corners in the same rotation
   direction (1→2→3→4).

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

- `run_selftest.bat` last green: 2026-10-17 — keystone 12/12 (adds --sides handedness, fit rectangle, tile round-trip, dpi guard), pattern 20/20, wardrobe 37 seam checks + 60 piece pixel checks.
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