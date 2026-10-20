# sewing pattern maker + projector

Made-to-measure sewing patterns, drafted by code from a dozen body measurements, and
three ways to get them onto fabric: **project** them 1:1 onto fabric on the floor,
**print** them on Letter/A4 pages and tape them together, or trace the 1:1 PNGs any
other way. Everything is generated from `models/measurements.json`; change a number,
rebuild, and every piece, layout, booklet, PDF and projector frame follows.

## Quick start

```bat
pip install numpy pillow matplotlib scipy      :: once
python tools\wardrobe.py                        :: draft every garment -> out\wardrobe\
python tools\paper.py                           :: print-at-home PDFs  -> out\wardrobe\<garment>\print\
start out\wardrobe\index.html                   :: booklets: what to buy, how to cut, how to sew
```

`run_selftest.bat` runs every self-test and must end with `ALL SELFTESTS HEADLESS PASS`.

## What to edit, what to run, what you get

| You want to | Edit | Run | You get |
|---|---|---|---|
| Patterns for your measurements | `models\measurements.json` (mm; inches × 25.4) | `python tools\wardrobe.py` | `out\wardrobe\<garment>\pieces\*.png` (1:1 pieces), `layout_*.png` (cutting layouts + yardage), `<garment>.html` (booklet), `index.html` |
| Only some garments | — | `python tools\wardrobe.py --only shirt shorts` | the same, for those garments (the index is only rewritten by a full build) |
| A wardrobe for another person | copy the json, edit it | `python tools\wardrobe.py --measurements models\maria.json --out out\maria` | a separate output folder |
| Paper patterns to tape together | — | `python tools\paper.py [--only ...] [--paper a4] [--pieces H3 H6] [--no-blanks]` | `out\wardrobe\<garment>\print\<garment>_letter.pdf` |
| Project onto fabric (level projector) | — | `python tools\keystone.py gauge --span 1200 --w 1920 --h 1080 --out out\gauge.png` then `python tools\keystone.py tile --span 1200 --w 1920 --h 1080 --out out\wardrobe\shirt\frames out\wardrobe\shirt\pieces` | a yardstick gauge sheet, then full-screen frames with inch rulers; show with `python tools\keystone.py show <folder>` |
| Project with a tilted projector | — | the same with `--sides "s12 s23 s34 s41 d13"` after `keystone.py calibrate W H` | frames corrected for the keystone |
| Looser / tighter fit, longer / shorter | `GARMENT_BLOCK` in `tools\drafting.py` (ease, armhole depth, shoulder, back length per garment) | `python tools\wardrobe.py --check`, then build | seam checks first, then the files |
| Pocket sizes, hems, cuffs, collar height, sleeve length | the constants at the top of that garment's builder in `tools\garments.py` or `tools\coats.py` | same | same |
| A new garment | a `make_<name>(m)` builder (copy the nearest one) registered in `BUILDERS` | same | it appears everywhere automatically |
| Just the skirt / waistband block | — | `python tools\pattern_tool.py make-skirt ...` | single PNGs, see `--help` |

Only the piece PNGs, PDFs and frames are generated; nothing in `out\` is a source.
If a build prints `FAIL`, a seam check did not match: read the line, fix the measurement
or constant, rebuild. Do not cut from a failing build.

## The garments

| Key | Garment | Pieces | Notes |
|---|---|---|---|
| `tee` | T-shirt | 4 | knit, crew neck, self neckband |
| `shirt` | Button-up shirt | 10 | yoke, collar on a stand, plackets, cuffs |
| `pants` | Trousers | 13 | flat front, slant pockets, zip fly, welt pockets, belt loops |
| `shorts` | Shorts | 13 | the trouser draft cut at a 9″ inseam |
| `vest` | Zip vest | 8 | stand collar, flapped patch pockets |
| `summer_jacket` | Summer jacket | 9 | unlined coach jacket: collar, zip, welt pockets, drawcord hem |
| `jacket` | Chore jacket | 8 | unlined, buttons, patch pockets |
| `work_coat` | Work coat | 10 | Dickies style: zip + snapped storm flap, corduroy collar, 4 pockets |
| `work_coat_hood` | Work coat, hooded | 10 | the same with a drawcord hood instead of the collar |
| `winter_coat` | Winter coat | 13 | hip length, hood, zip + storm flap, fully lined |
| `sport_coat` | Sport coat | 17 | 3-piece body, notched lapel, 2-piece sleeve, lined |
| `pajamas` | Pajama set | 8 | camp-collar top + pull-on pants with elastic/drawstring casing |

All of them come from one body block (`drafting.body_block`) so shoulders, armholes,
collars and sleeves agree between garments. Each booklet has the finished measurements,
what to buy, a cut table, cutting layouts and numbered sewing steps with diagrams.

## Measurements

Twelve numbers in `models/measurements.json`, all in mm: height, chest, natural waist,
seat, neck, shoulder (across the back), nape to waist, sleeve (shoulder bone to wrist
bone), bicep, wrist, pant waist (where the trousers sit), inseam, rise (sitting, side
waist to the chair). The `_name` entries beside them are notes for you; the tools
ignore them. Everything with a key starting `_` is ignored.

## Reading a pattern piece

White piece on a black ground (projection). **White edge** = cut line, seam allowance
included. **Grey dashes** = stitch line. **Lettered notches**: the same letter on two
pieces means those points meet. **Italic edge labels** such as *SIDE: STEP 9 to H1* name
the booklet step that sews that edge and the piece it joins. **GRAIN** arrow along the
selvage; **PLACE ON FOLD** on the fabric fold. Thick black = pocket mouths, slits, darts;
dashed black = placement and fold lines; circles = buttons; bars = buttonholes. Men's
closures: buttonholes on the wearer's left.

## Printing on paper

`python tools\paper.py` writes one PDF per garment. Print at **100% / Actual size**,
portrait, single-sided, never "fit to page". Page 1 has the instructions and a 100 mm /
4″ test square: check it with a ruler before printing the rest. Page 2 is the page map
and the list of which pages each piece is on. The pattern pages tile in rows A1 B1 C1 …
then A2 B2 …; cut or fold back each page's right and bottom margins on the frame line,
lay it over the next page so the frame lines and triangles coincide, tape, then cut the
pieces out on the solid line. Grid pages with nothing on them are printed too, marked
"nothing on this page", so the page IDs run without gaps when you lay them out;
`--no-blanks` leaves them out (page 1 names them). Roughly 25–40 Letter pages per
garment, about 60–70 for the lined coats; `--paper a4` for A4.

## Projecting onto fabric

Projector on a stand pointing straight down at fabric on the floor. What you show are
**frames**: images exactly the projector's pixel size, all at one scale, every one with
inch rulers along its bottom and left edge.

1. Native resolution **W H** of the projector (`python tools\keystone.py show --list`, or
   Windows display settings). Projector keystone correction off, zoom/aspect native.
2. Choose the frame width on the floor, **SPAN** (mm). 1200 mm puts a 1080p projector
   about 5–6 ft up and takes most pieces in one frame; bigger is higher and dimmer.
3. `python tools\keystone.py gauge --span 1200 --w 1920 --h 1080 --out out\gauge.png`,
   show it full-screen (`python tools\keystone.py show out\gauge.png`, Esc quits). Lay a
   yardstick on the **bottom** ruler and raise or lower the projector until 36″ is 36″.
   The **left** ruler must read true too (if not, the projector isn't square to the
   floor); **top** must match bottom and **right** must match left (if not, it is tilted:
   level it, or use the tape method below).
4. `python tools\keystone.py tile --span 1200 --w 1920 --h 1080 --out out\wardrobe\shirt\frames out\wardrobe\shirt\pieces`
   (`--ext jpg` for JPGs), then `python tools\keystone.py show out\wardrobe\shirt\frames`.
   Right arrow / Space = next, Left = back. Pieces bigger than the frame are split into
   tiles with lettered ⌖ marks: trace tile 1, chalk its marks, slide the fabric until the
   next tile's marks sit on the chalk, trace again. Lay the yardstick on any frame's
   ruler whenever you like; if it drifts the projector moved, so put the gauge up again.

Any viewer that shows a picture full-screen without cropping works: a laptop over HDMI,
a USB stick in the projector, or screen-casting.

**Tape method (tilted projector).** A yardstick shows tilt but can't fix it. Project
`python tools\keystone.py calibrate W H --out out\calib.png`, tape-measure the 5 lengths
between the numbered corner brackets in mm (sides 1→2, 2→3, 3→4, 4→1 and the diagonal
1→3) and use `--sides "s12 s23 s34 s41 d13"` instead of `--span ...` in the gauge and
tile commands. The homography is solved from those lengths, so the rulers on the frames
come out straight and true on the fabric. `--corners "x1,y1 ..."` (positions from a
marked origin) does the same and also fixes where the pattern lands. `verify` and
`scale` are older check sheets; `apply` warps a single PNG; see `keystone.py --help`.

## Files

```
models/measurements.json   your measurements (the only input)
tools/drafting.py          body block, sleeves, the piece/garment model, GARMENT_BLOCK (ease per garment)
tools/garments.py          tee, shirt, trousers (+ shorts), vest, chore jacket, sport coat
tools/coats.py             winter coat, summer jacket, work coat (+ hooded), pajamas
tools/wardrobe.py          renders pieces, cutting layouts, step diagrams, booklets
tools/paper.py             print-at-home PDFs
tools/keystone.py          projector: gauge, tile, show, calibrate, apply, verify
tools/pattern_tool.py      older standalone skirt / waistband / vest generator
docs/brief.md              the original design brief
out/                       everything generated (safe to delete and rebuild)
```

## Verification

`run_selftest.bat` (keystone 15/15, pattern 20/20, paper 3/3, wardrobe seam checks for
every garment). Each `wardrobe.py` build also measures every rendered piece in its PNG
against the drafted cut line (within 2.5 mm) and writes `out\wardrobe\build_log.txt`.
Last green: 2026-10-19, 12 garments, 123 pieces.

## Change log

- **2026-10-19** — coats, shorts, pajamas (`tools/coats.py`); print-at-home PDFs
  (`tools/paper.py`); yardstick projection (`--span`, `gauge`, inch rulers on every
  frame); piece legibility for projection (labels ≥ 6 mm, IDs 12 mm, lines ≥ 0.9 mm);
  size review of the original six garments against the 2026-10-17 measurements (all
  within normal ease; sport coat armhole 10 mm shallower than the shirt's, shirt and coat
  sleeves ~1″ past the wrist bone on purpose, trouser crotch depth +10 mm over the sitting
  rise: things to look at in a first fitting, not bugs).
- **2026-10-17** — `--sides` calibration mirrored every pattern (fixed, with a
  handedness selftest); `apply` clipped silently (now centred, with `tile` for big
  pieces); dpi stored in the PNGs; legacy jacket sleeve cuff fixed; wardrobe drafting
  moved into `tools/`; T-shirt and shirt added; `out/xxl wardrob/` superseded by
  `out/wardrobe/`.
- **2026-09-22** — first version: homography calibration, skirt + waistband, verify
  sheet.
