# 3D fit preview: plan and to-do

Written 2026-12-12. Phase 0 (3D-0, 3D-1), 3D-2 and the seam graph (3D-3) are done, and since 2026-12-22 a first
working slice runs all the way through (see below). On 2026-12-25 the seam graph was corrected, and 3D
was given a place in the design screen (items 30-32 of `IMPROVEMENTS.md`), which sets the order of
what is left here. This is item 29 of `IMPROVEMENTS.md`, kept in
its own file because it is bigger than the rest of that list put together. Items are numbered
3D-0 to 3D-17 and use the same headings as the main list (Missing / Where / Direction / Done
when). Run `run_selftest.bat` before every commit, as always.

**What it is.** A 3D view of a garment this app drafted: its pieces sewn together on a dress
form built from the person's own measurements, draped by a simple cloth solver and coloured
where it is tight or loose. **What it is not.** A copy of CLO, Marvelous Designer, Browzwear,
Style3D or anything like them: no animation studio, no catalogue rendering, no pattern editing
in 3D. The 2D drafts stay the source of truth. 3D only reads what the builders draft.

**The rule that outranks the plan.** A drape on a computer body does not prove fit. Sewn
muslins (`muslin_top`, `muslin_bodice`, `muslin_pants`, and the vest already sewn) are the
judge. The 3D view earns trust one garment at a time against sewn muslins (3D-16), and the
app says plainly when it hasn't.

**Order and gates.** Each phase builds on the one before and ends with a gate: a question that
decides whether the next phase is worth doing. Stopping at any gate still leaves something
useful (the DXF hand-off, the seam graph, the dress form, a static wrap).

| Phase | What you get | Rough size | Gate at the end |
|---|---|---|---|
| 0 | Clean-room rules and provenance log; AAMA/ASTM DXF export (hand-off to CLO or any pattern CAD) | 2-4 days | Does the DXF import cleanly? (worth having either way) |
| 1 | Exact seam graph between cut pieces; an open `garment3d.json` | 1-2 weeks | **A:** every edge of every garment accounted for |
| 2 | Dress form from the measurements, viewable on its own | 1-2 weeks | Girths match the tape; it looks like the person |
| 3 | Pieces meshed and wrapped round the form (no physics); 3D viewer | 1-2 weeks | **B:** does this show anything the flat sketch doesn't? |
| 4 | Cloth simulation: skirt and tee drape, settle, stay stable | 1-3 months | **C:** stable and fast enough on this PC and the Mac? |
| 5 | Fit maps, "Drape" in the designer, checks against muslins | 3-6 weeks + sewing | **D:** do the maps agree with sewn muslins? |
| 6 | Later: layers, collars, trousers, jackets, poses, body scans | open | - |

**The gates so far (2026-12-27).** A: passed, trouser waistbands included. B:
answered by the user, who wants to see and move the garment on the body in the design screen. C: on
this PC, yes: all 23 garments settle in 7-27 s (the pajamas in 36 with twelve running at once), and an edit shows within half a second (measured on two);
the Mac is not measured (on hold). D: open, and the one that matters: nothing has been compared with a sewn
muslin yet.

Sizes are focused working days with AI help, at least 2x either way. Phase 4 is the one that
runs long (stability bugs). Very roughly 5-12M tokens to the end of phase 3, 25-60M to the end
of phase 5.

## Where it stands (2026-12-27)

**Does every garment show in 3D? Yes, all 23**, with their darts sewn, fronts closed or open as they are worn, waistbands, elastic
waists, collars and lapels folded over their roll lines, cuffs, storm flaps, belt loops, and hoods worn up. What a view
leaves out is named beside it; linings, facings and the fly's pieces show under *Inside* (3D-13). Round the chest the draped cloth measures
what the pattern was drafted to within 3.5%. It has not been compared with a sewn garment yet (3D-16).

**The two suspect seams.** Both were real, and neither was a mistake in the shape of a pattern piece:
- *The jacket's facing on the front neck* (164 mm sewn to 104). The step listed the front, the front
  facing and the back neck facing, but not the back, so the graph spread both facings over the
  front. The step now says what is sewn to what: front to front facing, back to back neck facing. The
  same step was wrong in the summer jacket, both work coats and the pajamas, and it also prints "STEP n to
  ..." on the pieces, so those labels were wrong there and are right now.
- *The winter coat's back lining shoulder* (127 of 167 mm sewn). The other 40 mm lie under the back neck
  facing, and the instructions never said how to join them. They do now: stitch the facing down on the
  back lining first, then sew the shoulder in one go from neck to armhole.

**What they led to.** Looking for the same fault elsewhere, with three new checks, found collars, hoods,
sleeves, facings or side seams joined wrongly in 13 of the 23 garments: turned end for end, or spread
over the button extension beyond the centre front. All in the 3D graph only, all corrected (3D-3). One
fault was in a pattern: the **jeans' pocket facing** was cut straight across where the front has a
scoop (153 mm sewn to 165). It follows the scoop now.

*Next:* 3D-16, the comparison with a sewn muslin.

## The first drape, end to end (2026-12-22)

The user wanted to see whether 3D would work before more groundwork, so a thin slice of phases
2 to 4 was built ahead of `garment3d.json`:

    python tools\drape.py tee sweatshirt muslin_top muslin_pants skirt@models\womens_sample.json

writes `out\3d\preview.html` (any browser, offline): the pieces sewn on the person's form, with
colours for the pieces, the room to the body and the stretch. Five garments have a recipe
(`drape.RECIPES`); each takes 10-20 s. Seams close within 4 mm, cloth stays within 4 mm of the skin
at worst (the trousers' crotch).

*Evidence that it means something:* a T-shirt drafted too small has to stretch by an amount known
in advance; draped, it does within 2 points (needed 2.5 / 7.9 / 13.8 %, found 0.8 / 6.1 / 12.1 %),
and one that fits does not stretch. The 200 mm case is in the selftest. This checks the sums, not
the fit of a real garment: 3D-16 still stands.

*What draping found in the seam graph (3D-3), all fixed and now checked for every garment:* 70 of
547 seams were sewn end for end (sleeve underarms, crotch seams, band ends); neckbands covered the
front neckline and only part of the back, which also ran the wrong way; the trouser muslin's crotch
joined front to back. Printed patterns were never affected.

*Known limits:* cloth does not collide with cloth; pockets, facings, collars, cuffs with plackets,
linings and the back dart of the trouser muslin are left out; a waist edge is held at its height, so
slipping down cannot show; the form's depths and all fabric numbers are estimates.

*In the app:* **See in 3D** on the Make page runs `--tool drape` in a process of its own (3D-10) and
opens `3D preview.html` in the person's folder; the UI test drapes a T-shirt and cancels one. Since 2026-12-26 the page
paints the pockets, buttons, zips and belt loops on the cloth, as the design window does, in the same colours.

## Clean-room ground rules (read before writing any 3D code)

Copyright protects code, art and text. It does not protect ideas, physics, or the general idea
of sewing flat pieces onto a body in a computer. But patents can protect methods, and licences
can restrict libraries and assets. So:

**Never use**, from CLO or any other 3D garment program:
- its code or binaries: no decompiling, no disassembling, no reading its memory, nothing
  copied from its plug-in SDK;
- its file formats worked out by reverse engineering (`.zprj`, `.zpac`, `.avt`, `.zfab` ...).
  Exchange data only through open formats (below);
- its avatars, body shapes, poses, fabric library and the physical values in it, textures,
  trims, icons;
- its manuals, tutorials or on-screen text copied as a spec or as help text; its screen layout;
- its name in a feature or product name. A factual "exports AAMA/ASTM DXF, which CLO and other
  CAD programs import" is fine.

Don't keep CLO open as a reference while writing the 3D code. Read its licence agreement before
using it to compare results: such agreements usually forbid reverse engineering and sometimes
benchmarking. It isn't needed anyway: sewn muslins are the reference.

**Free to use**, with a line in the provenance log (3D-0) for each:
- published papers and textbooks (the methods in 3D-11 are taught everywhere);
- open standards: glTF 2.0 and OBJ for meshes, DXF R12, and the AAMA/ASTM pattern DXF (buy
  and read the standard; don't use another program's output as the spec);
- libraries with permissive licences (MIT, BSD, Apache-2.0, ISC, zlib): numpy and matplotlib
  (already in), scipy, three.js, trimesh, pyglet, moderngl ...;
- our own measurements, photos, swatches and tests.

**Licence traps.** Check before adding any dependency. These are the usual mistakes:
- *Triangle* (Shewchuk's mesher, and the `triangle` Python package that wraps it) may not be
  used in commercial products without a licence. Write our own mesher or use
  `scipy.spatial.Delaunay`.
- *SMPL, SMPL-X, STAR* and similar learned body models are licensed for non-commercial research
  only. Keep them out of this app.
- *CGAL*: GPL, or a paid licence.
- *MakeHuman*: the code is AGPL. The assets are CC0 from version 1.1, but check the licence
  file of the exact version before taking anything. v1 doesn't need it (3D-5 builds its own form).
- *Blender* is free to run as a separate program, but an add-on that uses its Python API must
  be GPL. Keep any Blender script separate from the app, with a matching licence.
- *Body-scan datasets* (CAESAR, Size UK ...) are licensed and paid. Published summary tables
  (for example the US Army's publicly released ANSUR II) are fine for proportions; cite them.
- Autodesk's *FBX SDK* has a proprietary licence. Use glTF.

**Patents.** Stick to published methods (3D-11). Before anything is sold rather than given
away, search for patents on the distinctive parts (automatic arrangement of pieces round a
body, fit maps), and ask an IP lawyer before a commercial release. Nothing here is legal
advice. "Clean room" is a process, not a label: the provenance log is the evidence of it.

## 3D-0. Provenance log and licences (phase 0)

**Done 2026-12-12.** `docs/3d_sources.md` is the log (modules, papers, standards and formats,
libraries, data, assets, decisions). `tools/provenance.py --selftest` reads the imports of every
3D module that exists (with `ast`) and fails if a module isn't named in the log or imports a
library the Libraries table doesn't list. `provenance.py --write THIRD_PARTY_LICENSES.txt`
collects the licence texts from the installed packages themselves (requirements.txt and
everything they need, PDFium's bundled libraries and matplotlib's fonts included, plus Python
and Tcl/Tk), so the file always matches the versions built; build_exe.bat and build_mac.sh write
it, bundle it, and check it with `--tool provenance --bundled` (the Windows CI too); the Help
page has "Show the licences". The selftest also checks that every outside import in `tools/`
belongs to a bundled library. After PyInstaller, `provenance.py --check-build` reads the build's
Analysis-00.toc and stops the build if it took in a library the file doesn't cover: the first
local build had taken in OpenCV, lxml, cryptography and 28 more optional imports that happened
to be installed in this PC's Python (106 MB), so build_exe.bat now builds in its own venv
(`build\win-venv`), as build_mac.sh already did (46 MB). The built exe passes
`--tool provenance --bundled`. Not checked yet: the Mac app (its build runs the same checks).

**Missing.** A record of where every idea, number and file in the 3D code came from, and the
licence texts of what the app bundles.

**Where.** New `docs/3d_sources.md`. New `THIRD_PARTY_LICENSES.txt` next to the exe and inside
the Mac app (`build_exe.bat`, `build_mac.sh`, `SewingPatternMaker.spec`, `SPMConsole.spec`).

**Direction.** One table per kind:
- papers: citation, what was taken, which function uses it;
- libraries: name, version, licence, URL, why;
- data: anthropometric tables, fabric numbers (who measured what, when, how);
- assets: who made them, with what.

Every 3D commit that brings in an outside idea adds its line. The licence file collects the
licence texts of every bundled package (already owed for pypdfium2, sv-ttk and the rest).

**Done when.** A selftest reads the imports of every 3D module (with `ast`) and fails if one
isn't listed in the log. The built exe and Mac app contain the licence file.

## 3D-1. AAMA/ASTM DXF export, the hand-off to CLO and pattern CAD (phase 0)

**Done 2026-12-12**, except the hand test in a 3D program. `tools/aama.py`, `export.py --format
aama`, and the app's export checkbox: a block per piece with the cut line (layer 1), turn and
curve points (2, 3), notches (4), fold edges as mirror lines (6), grain (7), internal lines (8),
buttons as drill holes (13), the sew line (14), notch letters and words (15), and the piece and
style text (name, the person as the size, quantity and material from `pc.cuts`, further fabrics
as Annotation lines, Units: METRIC). The standard itself was not bought: the layer table came
from a public summary of it, and the text fields from general knowledge of the format; the log
says which is which and that the fields want checking against the standard before any
commercial use. DXF R12, like `export.py`'s. `aama.py --selftest` reads back the skirt, shirt and
sport coat: cut and sew lines exact, every notch and point on the cut line, grain true,
quantities from the cuts, a mirror line per fold. ezdxf 1.4.5 (a separate, independent reader)
opened all three with no errors and the layers intact. Still to do by hand: open the file in
LibreCAD (not installed here), and import the skirt into a 3D program to see that its notches
and grain arrive.

**Missing.** `export.py` writes plain DXF R12 (a BLOCK per piece). 3D and pattern-CAD programs
read the apparel kind of DXF better: cut line, sew line, notches, grain, internal lines,
mirror (fold) lines and piece information on the standard's layers and text fields.

**Where.** `tools/export.py` (the DXF writer, and the geometry both formats share from
export.py:43). `Piece.cutline`, `.seam`, `.notches`, `.grain`, `.fold`, `.lines`, `.cuts`.

**Direction.** Add `--format aama` beside `svg` and `dxf`: one block per piece with the layers
and text fields from the standard (piece name, the person as the size, quantity from
`pc.cuts`), the stitching line as well as the cut line, and fold edges as mirror lines. Write
it from the standard document, not from another program's export.

This is also the cheapest test of the whole 3D idea. Import the skirt and tee into CLO's trial
as an ordinary user, sew them there, and decide whether 3D tells you anything you care about
before building the rest.

**Done when.** The export selftest reads the file back: sizes true, notches and grain on their
layers, piece counts from the cuts. It opens in LibreCAD with its layers intact. By hand, the
skirt imports into at least one 3D program with notches and grain.

## Phase 1: the garment as something a computer can sew

Today a garment is a set of half pieces plus sewing steps written for a person. A step's `sew`
groups say which edges meet but not which cut copy meets which. A group with one edge means
"sew this edge to the same edge of another copy": the skirt's side seam is `[(A1, side)]`, and
`design.seam_pairs` finds nothing at all for the skirt. `seam_pairs` is for "edges that move
together" in the designer and is deliberately loose. 3D needs the exact graph of what is sewn
to what. Building it is phase 1, and it pays off in 2D too: it is a stricter check of every
builder.

## 3D-2. Instances: every piece as it is cut

**Done 2026-12-12** (`tools/assemble3d.py`, `instances(G)`). One change from the plan below:
"two" is cut like "pair", half the copies mirrored, because the cutting layout lays both out on
doubled fabric; eight "two" pieces are not symmetric (the slanted lower pockets, the jeans' back
pockets), so a real left and right come out of it. Roles (outer or under collar) are left to
the seam graph (3D-3): an instance has a copy number, its fabric's layer, mirrored or not, and
for a whole piece each edge's half ("a" as drafted, "b" mirrored). The selftest, over every
garment and the three sample files (1,167 instances): instance counts equal the labels, the 231
whole pieces have twice the half's area within 0.1% and don't cross themselves, every edge has
its twin the same length, pairs are half mirrored and keep the drafted turning sense; a half
that crosses its fold line is refused. Every builder's folds passed (one straight run of the
stitching line, the half on one side). The sweep builds them on every body with the seam graph (3D-3).

**Missing.** One object per piece of fabric actually cut, knowing its side and its layer.

**Where.** New `tools/assemble3d.py`. `Piece.cuts` as `[(fabric, count, how)]` with how in
pair / two / fold / single / bias; `Piece.fold`, `.seam`, `.edges`; `HOW_TEXT` in drafting.py.

**Direction.** Expand each piece:
- `fold`: one whole piece, mirrored across the fold line, its edges split into left and right
  (the tee front becomes one piece with a left and a right shoulder);
- `pair`: a left copy and a right copy;
- `two`, or counts above 2: copies named by role (outer and under collar, outer and inner cuff,
  yoke and yoke lining). The step text and the interfacing cuts say which is which;
- fabric other than self: a layer (lining, interfacing, pocketing).

Each instance carries its stitching line (3D sews stitching lines, not cut lines), edge names
per segment, notches, grain direction, layer, fabric and side.

**Done when.** For every garment and the three sample files: the number of instances of each
piece equals the cut count on its printed label; a mirrored instance's area is twice the half
piece's within 0.1%; every left edge has its right twin.

## 3D-3. The seam graph

**Done 2026-12-19** (`tools/assemble3d.py`, `SeamGraph`, `seam_graph(G)`). The seam graph is
built from the sewing steps, with `G.seam3d(...)` hints (`drafting.Garment.seam3d`) where the
steps cannot say it: `mode="stretch"`, `"closed"`, `"partial_end"`, `"within_runs"`,
`"slot_copies"`, `"self_copies"`, `"self_seam"`, `"cross_stretch"`, `"skip"`, `"all_copies"`,
`"sew"`, plus role and placement hints (`role=...`, `place=host`). Hints live in the builders
(`garments.py`, `coats.py`, `more_garments.py`, `muslin.py`), never in a per-garment table in
`assemble3d.py`, and do not change the 2D draft. Every outline run is merged across a fold when
its name runs on through it (a neckline from shoulder to shoulder, a band's long edge), and a
whole piece also has its fold crease as a `fold` run.

A seam is two stretches of edge runs (`SeamSide(run, a, b)`, either direction) joined by
ordered match points (`(u, v)` from end to end: the ends, every matched notch letter, and the
joins between runs). Direct steps pair two edges by slot and copy (drafted with drafted,
mirrored with mirrored, halves of a whole piece a with a, b with b); one-edge steps sew a
piece's own copies or halves (crotch, seat, CB, sleeve-band ends, dart mouths); three-or-more
steps are chains (a sleeve cap into front/yoke/back armhole, a collar or band onto a neckline
or hem, two-layer necklines, closed loops). Closed loops align by shared notches and by their
piece joins (the hem band's side seams to the body's, the neckband's CB quarter marks), sleeve
caps split at the notches; a stretch seam carries ease or a knit ratio (sleeve cap ease, 80-85%
neck/hem bands) and a partial seam covers one known stretch of a longer edge (a fly facing to
the CF to the Z notch, a storm flap 35 mm short of the hem, the lining shoulder under the
facings). A seam whose sides disagree in length without `stretch` is refused.

Roles: `sewn`, `fold` (a whole piece's crease), `free` (hems, openings, facing edges), `overlap`
(a buttoned or zipped front edge), `dart` (a dart mouth), `placement` (a patch pocket, flap,
welt, placket binding, belt loop, fly shield, and the upper pocket bag basted behind the pocket
side piece) and `bonded` (interfacing, which follows the shell instance of its piece). A placed
piece is a placement record with its host piece; both sewn seams and placements count as
connections.

The selftest over all 23 garments and the three sample files (1,167 instances, 1,621 seams):
every outline and fold run has a valid role; every seam's match points span both edges and
never cross (no twist); every matched notch letter on both sides is a match point; every
non-stretch seam agrees in length (within max(3.5 mm, 4.5%)) and every stretch seam has a
reason; 354 of 393 garment seam-length checks are carried as a run or seam length (the other 39
are dart-leg, composite or difference checks); the shell instances form one connected piece
(the pyjama set two: top and trousers); and the free edges of every garment are listed. Option
variants (all 173 combinations of every garment's options) and the sweep (every made-up body,
with `assemble3d.seam_graph_problems` as a per-build check, in both the regular run and the
all-details-on pass) pass too. 3D-4 (`garment3d.json`) followed on 2026-12-27.

**Corrected 2026-12-25.** What the first drapes could not show, because collars, facings, hoods
and most garments were not draped:
- A chain of pieces (front and back neckline, the pieces of an armhole) is put in order by the seams
  already sewn (`SeamGraph._join`) and only turns as a whole. Before, each piece could be turned
  on its own and a tie was settled by chance.
- A collar stops at its notches: between the N notches of a neckline or the M notches of a stand,
  with the button extension beyond them left free.
- Two short edges with no notch (a facing's 40 mm shoulder) go together as they lie on the draft.
  The same decides when a notch halfway along fits both ways round (the sport coat's sleeve seam, on
  some bodies).
- The two felt halves of an under collar are a left and a right. The sport coat's two-piece sleeve goes
  into a closed armhole, its top on the shoulder seam to within a millimetre.
- A lining's hem is sewn to the shell's; hems that are only finished in one step are not sewn.

New checks, run for every garment, option and body of the sweep: what is side by side on a collar, cap
or facing is side by side on the other edge too; a sleeve's top (D) and a collar's shoulder notch (E) sit
on the shoulder seam; no edge is sewn to a much longer or shorter one unless it is a knit band, declared
gathers or a lining's pleat. The selftest sews a jacket wrongly in three ways and expects each to be
reported.

*Still not right*, and marked as such in the code (`NOT_YET`): the waistbands of the trousers, jeans and shorts are
spread over front + back; the pocket side piece beside the front, the closed back dart and the 40 mm
extension are not in the chain. The fly facing is on the drafted front instead of the wearer's left, and
stretched. The shirt's back pleat is spread over the whole yoke seam instead of sitting at the centre. None of
these change a printed pattern.

**Missing.** An exact list of seams between instances.

**Where.** `assemble3d.py`. `G.steps[*]["sew"]`; as hints, `design.seam_pairs`,
`design.attached_seams`, `design.lining_twins` and `design.facing_twins`; `G.checks` (the
seam-length checks).

**Direction.** A seam is (instance A, edge run, direction) to (instance B, edge run,
direction), plus match points: the ends, the notches on both sides, and for an attached seam
(a sleeve cap into the front and back armhole, a collar onto both necklines) which stretch of
the long edge meets which short one.
1. Derive it from the steps. A two-edge group pairs directly. A one-edge group pairs an
   instance's edge with the same edge of the matching copy (skirt: front side to back side, on
   the left and on the right). Groups of three or more use `attached_seams`.
2. Give every edge run one role: sewn, fold, free (hem, opening), overlap (a buttoned front),
   dart (its legs sewn to each other), or sewn onto a placement line (patch pockets, flaps).
3. Where the steps can't say it, the builder says it with one call, for example
   `G.seam3d(front, "cf", front, "cf", overlap=...)`. No per-garment tables copied by hand.
4. Seam direction comes from the ends and notches, so a seam can't be sewn twisted.

**Done when.** For all 23 garments with the three sample files, and in the sweep: every edge run
of every instance has a role; sewn pairs agree in length with the garment's own seam checks; no
seam is twisted (match points in the same order along both edges); the shell instances form one
connected garment. A selftest lists the edges left "free" for each garment, so a new builder
can't quietly add an unsewn edge.

## 3D-4. `garment3d.json`: an open description of the sewn garment

**Done 2026-12-27.** `tools/g3d.py` writes and reads it (`export.py --format g3d`, and the app's export box), `docs/garment3d_format.md` describes it. The document
contains a whole reader of 36 lines without any library; the selftest takes it **out of the document** and runs it on every garment: 408 pieces of fabric, 589 seams,
every match point where the seam graph has it. It also has where each piece goes on the body and on which side; that is compared with where the drape
puts it, for all 23 garments. A drape can tell from `build` that it is out of date.
- *Found by that comparison:* a drafted trouser leg is the wearer's right one, while every drafted top is the left. Now written down.
- *Not in the file:* the figure choices (tummy, seat ...): the form does not use them either. No other program has read the file yet.
- It holds the person's measurements, not the name; the document and the README say so.

**Missing.** A file that another program can read to sew the garment: our phase 3 and 4 code, or
a Blender script someone writes.

**Where.** New `docs/garment3d_format.md`; the writer in `assemble3d.py`;
`export.py --format g3d`; the Make page in the app next to SVG and DXF.

**Direction.** Our own schema in plain JSON, versioned, in mm, and documented. It holds the
instances (stitching outline, edge names, notches, grain, layer, fabric); the seams with their
match points; placement hints (3D-8); the person's measurements and figure choices; fabric
numbers (3D-12); and a hash of the build (as in item 10's manifests), so a stale drape can be
detected. There's no third-party format to copy.

**Done when.** It is written and read back for every garment. The reader rebuilds the same seam
graph. The format doc is enough on its own: test that by writing a short reader from the doc
alone.

**Gate A.** If some garments' steps can't express their seams, fix those builders first. That is
worth doing for 2D anyway.

## Phase 2: the dress form

## 3D-5. A dress form from the person's measurements

**Missing.** A body to sew onto. Version 1 is a dress form, not a human: smooth torso, neck
stump, arms and legs as shaped tubes, mitten hands, no face. It is what a fitting needs, it is
entirely ours, and it avoids every body-model licence.

**Where.** New `tools/body3d.py`. The measurements (height, chest, bust, waist_body, seat, neck,
shoulder, nape_waist, sleeve, bicep, wrist, pant_waist, inseam, rise, and the women's extra
readings). `drafting.body_block` (drafting.py:583) for underarm depth, neck width and shoulder
point. `fit.FIGURES` and `figure_adjust` for shoulder slope, upper back, tummy, seat and arms.
`fit.standard_body` and the estimated-value handling for anything not measured.

**Direction.**
1. *Landmarks from the same formulas as the drafts.* Move the body numbers `body_block` computes
   (high shoulder point, shoulder point, underarm depth, waist and hip levels, crotch from rise)
   into one function that both the drafts and the form use, so the two can't disagree. Heights
   come from `height`, `nape_waist`, `rise` and `inseam`.
2. *Cross-sections.* At each landmark level, a closed curve (a superellipse with separate front
   and back halves) whose tape length is the measurement: neck, chest or bust, waist, high hip,
   seat, thigh, knee and ankle; bicep, elbow and wrist on the arm. Width-to-depth ratios and the
   front/back split come from published anthropometric summaries (ANSUR II), or from optional
   extra readings (chest depth and seat depth, with a ruler against a wall). Girths that aren't
   measured (thigh, knee) are estimated and labelled as estimates, the way `fit` does now.
3. *Shape choices.* Each `FIGURES` choice moves the matching sections: sloping or square
   shoulders, rounded upper back (with the nape forward), round tummy, full seat (`seat_shape`),
   full upper arms.
4. *Pose.* Arms about 40 degrees out (an A-pose) and legs slightly apart, so cloth can fall
   between them. More poses are a later item.
5. *Mesh.* Loft the sections into one watertight mesh (10-20k triangles), plus a signed-distance
   grid for collisions (3D-11). Cache both per person, keyed by a hash of the measurements.

**Done when.** On the three sample files and every sweep body:
- the tape (the convex-hull perimeter of the mesh sliced at the landmark level) matches every
  measured girth within 1% or 5 mm;
- nape-to-waist, sleeve and inseam, measured along the surface, are within 5 mm;
- shoulder width, point to point, is within 5 mm;
- the mesh is watertight, with no self-intersections;
- the drafted high shoulder, shoulder and underarm points (step 1) lie on the surface within 3 mm.

## 3D-6. See the form

**Done 2026-12-27** with the Outfit page (item 50 of `IMPROVEMENTS.md`): *See my body* on the Measurements page opens it; with nothing on, it shows the form, to turn
round, and it changes with every measurement. What was not measured is named. **Left out:** the person's own photos behind it. Without a second
reading of the depth there is nothing to correct with them; `chest depth` and `seat depth` as measurements would be the honest way (3D-5, step 2).

**Missing.** A way to look at the form, and to correct it by eye.

**Where.** `tools/view3d.py` (3D-9 picks the viewer); the Measure page in `app.py`.

**Direction.** A "Show my dress form" button on the Measure page: front, side and back views,
plus rotate. Optional: put the person's own front and side photos behind the form (scaled by
height) and adjust the depth ratios by eye. The adjustments are saved with the person, like the
figure choices.

**Done when.** The form opens from the app for each sample person, a changed measurement shows
the next time it opens, and the UI selftest (`SPM_UITEST`) opens and closes it headless.

## Phase 3: sewn, without physics

## 3D-7. Mesh the pieces

**Missing.** Triangle meshes of the instances that a solver can move.

**Where.** `assemble3d.py`. Use our own code or `scipy.spatial.Delaunay` (BSD), not Triangle
(see the licence traps).

**Direction.** Resample both sides of every seam with the same number of points between the
same match points. Spread ease evenly between notches, so a sleeve cap with 10 mm of ease gets
proportionally spaced points. Then fill each instance with a near-equilateral grid at 10-15 mm
(finer at curves and darts), triangulate it and clip it to the outline. Store each triangle's
grain frame (warp and weft) for the stretch model.

**Done when.** Mesh area is within 0.5% of the outline area; the smallest angle is above 20
degrees; every seam has the same number of vertices on both sides; every garment meshes in under
2 s.

## 3D-8. Put the pieces round the form

**Missing.** A starting position for every instance.

**Direction.** Give each instance a body region and side (torso front or back, arm, leg, neck,
waist, head) from its edge names (`cf`, `cb`, `cap`, `inseam`, `neck`, `waist` ...), with a
builder override where the names don't say it. Bend each piece onto a cylinder round its region,
a little outside the form: front pieces in front, matching notches roughly facing each other.
Then "wrap": pull the matched seam points together, with stiff cloth and no gravity. That gives
a crude static assembly.

**Done when.** For the skirt, tee, shirt, pants and vest: after the wrap no seam gap exceeds
5 mm, no cloth is inside the form, and the left and right halves mirror each other within 2 mm.

## 3D-9. The 3D view

**The `.glb`** is there since 2026-12-27 (`view3d.glb`, our own writer of the open format, tested by reading it back): *Save as a 3D file* on the
Outfit page, and `drape.py ... --out x.glb`.

**Decided.** A is done (`view3d.py`, 2026-12-22, with no 3D library at all) and stays for "See in 3D". The design
screen gets B in another form (tested 2026-12-25): moderngl draws off screen and the picture goes into the
Tk window, 100-170 frames a second here, also from an .exe, 0.4 MB, with a numpy fallback. See item 30.

**Decide first** with a one-day spike, recorded in the log: how much each option adds to the
exe, whether it works in the Windows and Mac CI builds, and the frame rate with 50k triangles
on this machine.
- *A. glTF plus the browser (recommended to start).* Write a `.glb` (an open standard that opens
  in Windows 3D Viewer, Blender and any glTF viewer) and an offline HTML page using three.js
  (MIT; its files and licence bundled in `assets/`). The app opens the page in the default
  browser. No new Python dependency, and it works the same on Windows and Mac.
- *B. Our own window.* pyglet and moderngl (BSD and MIT) in a separate process, like the
  projector's `keystone.Viewer`. Better for live progress during a drape; more packaging work.
- *C. matplotlib's mplot3d.* Already bundled. Good for tests and thumbnails, too slow to rotate
  smoothly beyond a few thousand triangles.

**Done when.** The wrapped tee opens from the app in the Windows exe and the Mac build, and the
`.glb` reads back correctly in a Python test.

**Gate B.** Look at five garments wrapped on your own form, next to the flat sketch. If 3D shows
nothing that the sketch and its ease bands don't, stop here. Keep 3D-1 (DXF for CLO) and the
`.glb` export.

## Phase 4: cloth simulation

**A fault of the page, found and corrected 2026-12-27.** *See in 3D* drew the plain body, not the one the garment hangs on. So the waistband of every pair of trousers lay under
the skin (up to 5 mm, 92 to 140 points of cloth) and could not be seen, and a hood was worn without a head. The design window and the Outfit page were right all along. The
selftest now looks for cloth under the skin that is drawn.

## 3D-10. Run it outside the app's process

**Missing.** A way to run a long simulation without freezing or crashing the app.

**Direction.** Add `--tool drape` (like `--tool pdfpattern`) that runs in a child process. It
reads `garment3d.json` and the form, writes its progress as JSON lines, and writes the result as
a `.glb` plus strain data. The app shows the progress and can cancel. A crash or a simulation
that blows up can't take the window with it. Results are cached by the build hash.

**Done when.** Cancel works within 1 s; the app stays responsive during a drape;
`SewingPatternMaker.exe --tool drape --selftest` passes inside the exe.

## 3D-11. The solver

**Missing.** The cloth physics.

**Where.** New `tools/drape.py`. Start with numpy. Add numba (BSD) only if profiling says so and
the exe and Mac builds stay green.

**Direction.** Position-based dynamics with compliance (XPBD), written from the published
papers (log each one):
- Provot, "Deformation constraints in a mass-spring model to describe rigid cloth behavior",
  1995; Baraff and Witkin, "Large steps in cloth simulation", 1998;
- Müller, Heidelberger, Hennix and Ratcliff, "Position based dynamics", 2007; Macklin, Müller
  and Chentanez, "XPBD", 2016;
- Bergou et al., "A quadratic bending model for inextensible surfaces", 2006; Bridson, Marino
  and Fedkiw, "Simulation of clothing with folds and wrinkles", 2003;
- for self-collision later: Bridson, Fedkiw and Anderson, "Robust treatment of collisions,
  contact and friction for cloth animation", 2002.

What the solver does:
- *Stretch.* Edge constraints with different stiffness along the warp, the weft and the bias
  (from each triangle's grain frame, 3D-7), so a bias-cut piece drapes differently.
- *Bending.* Dihedral or isometric bending across each pair of triangles.
- *Sewing.* Zero-length constraints between matched seam vertices, ramped from their starting
  distance to zero over the first second, like stitching the seam closed.
- *Body.* Collisions with the form's distance grid, with friction; gravity; damping.
- *Settling.* A fixed time step with substeps, stopping once kinetic energy stays below a
  threshold. The same input always gives the same result, so tests can compare runs.
- *Not in version 1.* Self-collision (needed for layers, collars and deep folds), buttons as
  point constraints, pre-stretched elastic.

**Done when.** Toy cases with known answers pass: a strip with known stretch stiffness extends
under its own weight by the predicted amount within 5%; a square dropped on a sphere drapes
without passing through it; energy only falls once the sewing ramp ends. A NaN anywhere stops
the run and reports it.

**Cloth as long as it was cut (2026-12-26).** One pass a step leaves the springs giving way under the cloth's own weight:
trousers hung 2% too long. The last part of the settling is done at three tenths of the weight, which leaves +0.9% (jeans) and
+0.2% (women's shirt). Lighter still (0.12) is closer to nothing, but then the slack buckles at the hips. The drape selftest
keeps it under 1%.

**Where the legs meet (2026-12-26).** The trunk of the form ended there in a flat floor with a square edge, and the thighs left 8 mm
for the cloth of both legs: it creased, and the body showed through by up to 5.5 mm. The edge is rounded now (`Form.TURN`), the
thighs are 18 mm apart (`Form.PART`; the girths the tape measures are untouched), and `Drape.drawn` lifts an edge that would
still cut a corner of the body. On all 23 garments nothing is drawn inside the body.

## 3D-12. Fabric numbers we measure ourselves

**The tests and what they do are done (2026-12-27); the presets wait for real swatches.** `tools/cloth.py` turns three tests at the kitchen table into
numbers: a 10 x 10 cm square on the scale (weight), a 5 cm strip with 500 g on it (stretch along and across, two marks 10 cm apart), and
Peirce's strip over the edge of a table (stiffness). They are typed in at *How it hangs...* beside the fabric fields, kept with the saved fabric, and
chosen per garment on the Outfit page; every 3D view of that garment uses them, and nothing on the pattern changes.
- *How close.* The solver's own strip, laid over the edge of the same table, sticks out as far as the test said within 10 % (at most 6 % measured)
  where 50 to 150 mm stick out, along and across the mesh. **Outside that range it does not:** a 37 mm cloth came out up to 26 % off (its folds are finer
  than a mesh with a point every 17 mm), and beyond 200 mm it hangs 16 to 18 % too limp. The selftest measures both.
- *Bending is new for tested cloth* (`drape.Plates`). The old bending springs cannot hold a strip up at all beyond about 4 cm, however strong they are.
  So the usual cloths (`FABRICS`) are limper than any real one, and stay as they were: they are guesses either way, and changing them would
  change every drape checked so far. A skirt's hem goes in and out by 54 mm in stiff denim, 67 in voile, 86 in the usual cloth.
- **Not done:** the six presets. Nobody has cut and weighed the swatches yet, and numbers from memory or from another program are what this item is
  there to avoid. *To do by hand:* the three tests on calico, shirting, denim, jersey, rib and fleece; then the usual cloths can use them too.

**Missing.** Physical numbers for the cloth, from a source that is ours.

**Where.** Item 26's saved fabrics (`app.fabric_save`, `FABRIC_FIELDS`); item 12's stretch
option.

**Direction.** Add three things to a saved fabric:
- weight in g/m², from a 10 x 10 cm square on a kitchen scale;
- stretch in each direction, as a % at a fixed pull (item 12's stretch test);
- bending stiffness from the cantilever test: slide a 25 mm strip over a table edge until its
  tip touches a 41.5 degree line. This is Peirce's 1930 method, the one behind ASTM D1388. The
  app turns the overhang length into stiffness.

Ship six presets measured from real swatches (calico or muslin, shirting, denim, jersey, rib,
fleece), with who measured what in the log. Never type in another program's fabric values.

**Done when.** Each preset reproduces its measured cantilever overhang in the solver within 10%,
and changing a saved fabric changes the next drape.

## 3D-13. Every garment in 3D

**First in simple form** (what covers the body: body, sleeves, legs), so that every garment has a place in
the design screen; then the details. The view always lists what is left out.

**a, b and c are done (2026-12-25).** `drape.py` cuts the pieces along lines the drafts already have (`Shape.cut`): an
open front or a back vent at its centre line, a jacket's front also at the roll line, a casing or a band at
its fold, a dart to its tip, the pocket side piece to the corner it fills. So a recipe is only a cloth and
where each piece goes, and options (sleeves, collars, buttons or zip) need none of their own: all 297
combinations of garment, option and sample person mesh and are placed. Drapes of all 23 take 7-27 s, seams
close within 3 mm (5 for the pajamas' trousers under their top), and the largest and smallest bodies of the
sweep drape too. New: a layer worn over another (`Over`, the pajama top over its trousers).

| | Garments | What it takes |
|---|---|---|
| In the app before | T-shirt, sweatshirt, top muslin, trouser muslin, skirt | - |
| **a.** A recipe is enough | vest, summer jacket, work coat, hooded work coat, winter coat, hoodie, blouse, pull-on pants, trousers, shorts | A line each in `drape.RECIPES`. Tried 2026-12-25: all ten sew shut (under 3 mm), settle in 10-23 s (twelve running at once) and are never more than 2 mm inside the body. The trousers and shorts show a hole at the slant pocket. |
| **b.** Placing first | jacket, shirt, women's shirt, pajamas | A button front laps: cut each front off at the centre front and pin the two together there. The shirt's yoke is placed by what it is sewn to. |
| | dress, bodice muslin | The back is two halves joined at the centre back: placed like the two halves of a front. |
| | jeans | The back yoke, placed by the back. |
| | sport coat | The side panel between front and back; the two-piece sleeve round the arm; the vent held shut. |

**Then the details**, each for every garment that has it:
- **c.** *Darts* (**done**, checked on the body 2026-12-26): a dart's two legs become edges of the mesh, the cloth between them goes, and they are sewn
  (the fronts of the blouse, dress, women's shirt and bodice muslin; the backs of the trousers, shorts and
  trouser muslin; the jeans' yoke).
  Measuring them found the form's bust line 80 mm too low for the sample woman: it came from a men's
  armhole rule. It now sits where a tape from the shoulder finds the measured bust depth, and the bust darts end
  21-29 mm below the bust point, where the drafts put them 16-26 mm below it (to clear the armhole).
- **d.** *Waists* (**done 2026-12-26**): the seam graph takes each waistband half round its own leg, from the centre
  back over the closed dart, the pocket side piece and the front to the centre front; to the millimetre on all
  three trousers. In the drape the band is folded, stiffer (two layers and interfacing), slides until its pull is even,
  and closes at the front. Elastic casings gather over their whole width. The band's upper edge measures within
  5 mm of the pattern's waist. A trouser waist and a body waist can be measured at almost the same height, so a firm
  band presses the form in to the measured trouser waist, by 12% at most (`Form.pressed`), leaning as the band is worn;
  a larger difference is named. Left: the seam of the band is 5 mm open before it is closed (3 mm elsewhere),
  the fly's facing and shield show under *Inside*. (Belt loops are painted on; a cuff's and a shirt back's pleats are folded in the
  seam graph, `assemble3d.pleats`, both since 2026-12-26.)
- **e.** *Collars, stands, hoods, cuffs* (**done 2026-12-26**): two layers and interfacing, folded on the drafted roll line with
  a row of mesh points along it, the fall held off the cloth below (`Over`, now for any pair of layers, outside being
  the lower cloth's own direction). A collar is held down while it is sewn and stays down by itself. The sport coat's lapel
  is folded back over its roll line and the collar lies beside it at the gorge (from **g**). A hood is worn up on a head
  estimated from the height, its edge kept at the hairline: cut for a hat too, it would slide over the eyes. Closed
  collars showed the form's neck to be wrong: the tape round its base read 477 for a neck of 380. The neck is a tube of
  its own now, on a thin shoulder slope, and reads within 7%. The edge of a buttoned front is drawn where
  it laps over the other one (`trim3d._lap`).
- **f.** *Pockets, flaps, buttons, zips* drawn on the cloth (item 32.7).
- **g.** *Layers* (**done 2026-12-27, in another way**): facings, linings and the front pockets' bags are not cloth of their own in the drape; they would add
  much time and little to see. They are drafted on the lines of the piece in front of them, so *Inside* lays all 80 of them behind the draped
  cloth where they belong (`trim3d.inside`), in the design window and on the page. The fly's facing and shield lie behind the left front too
  (`trim3d.fly`, 2026-12-27). Left: bags of welt pockets (the design window draws those when the pocket is selected), and the weight and stiffness of linings.
  *Measured, and left on purpose:* with 35 % more weight, twice the stiffness or both, the sport coat's cloth moves 1 to 2 mm in the middle, the winter coat's
  3 to 6 (95 %: 6 and 42 mm, folds that fall elsewhere). A guessed number would change where folds fall, not make them right.

**Done when.** *a and b:* all 23 garments drape for the three sample people in under 30 s each, seams within
3 mm, nothing more than 2 mm inside the form; the drape selftest places and meshes every one and
drapes a different few in full each run. *c to e:* the finished waist and the dart's place on the form agree with the
pattern's within 5 mm, and a collar stands and folds on its line. "See in 3D" no longer refuses a garment.

**Gate C** was: each settles in under 60 s on this PC and the Mac, none blows up, no cloth more than 2 mm inside
the form, every seam within 1 mm, a tee 100 mm too small shows clearly more strain. On this PC the five
in the app pass, except the trouser muslin (3 mm inside at the crotch, seams 2.4 mm). The Mac is not measured.

## Phase 5: fit, and whether to believe it

## 3D-14. Fit maps

**Missing.** Colours on the draped garment that say where it is tight or loose.

**Direction.** Three maps: strain (stretch % per triangle against its flat shape), gap (the
distance from cloth to body) and contact (where it presses). Use the same blue / green / red as
the ease bands on the sketch (item 21, `preview.ease_bands`) and the same "normal for this
garment" from `GARMENT_BLOCK`, so 2D and 3D tell the same story.

**Done when.** At the chest, waist and hip lines, the 3D gap falls in the same colour class as
the 2D ease band on every garment that has bands, and pulling in a side seam moves both the band
and the map the same way.

**Checked 2026-12-26.** The draped cloth measured round the body just below the underarm (`Drape.round_body`) against the
drafted chest: ten garments within 3.5%, seven of them within 1.5%; waist and hip of the dress within 1.5%. The drape selftest
keeps the check on two of them. (The sport coat is open there between its lapels.)

**The crotch (2026-12-26).** Cloth near the crotch was stretched 10 to 15 %, and it was the form, not the pattern: its crotch
was up to 29 mm too long and 15 mm too low, and the waist could not settle. `Form.crotch_tape` now reads what a tape reads on
people (ANSUR II means: 622 mm men, 621 mm women; `TURN`, `TURN_W`), `Drape._sag` starts the waist where the crotch seam lets
it sit, and each leg's cloth stays on its own side of the middle (`LEG_APART`). The jeans' crotch seam is stretched 4.5 %.

**Stretch by the threads (2026-12-26).** For woven cloth the stretch is measured along the grain and across it. The most
stretched direction, which knits keep, counted plain shear on the bias as stretch and coloured loose cloth as tight.

## 3D-15. Drape from the designer

**Now item 30** of `IMPROVEMENTS.md`: the garment on the body is beside the pieces all the time, not behind a
button. What stays from here is the check at the end.

**Missing.** A way to see a design change in 3D.

**Where.** `designer.py` (`Model`, `open_designer`).

**Direction.** Add a "Drape" button. It rebuilds with the current edits, re-drapes starting
from the last result (much faster than from flat) and shows the map. The result is saved with
the design version (item 8) and marked stale when the design changes.

**Done when.** The UI selftest pulls the tee's side seam in by 20 mm, drapes, and finds more
strain at the waist than before.

## 3D-16. Check it against sewn muslins

**The app's side is done (2026-12-27); the sewing is not, and no garment has been compared.** *I sewed this...* asks *Did the 3D view show the same?* (not compared,
the same, something else). `sewn.checked` turns the answers into the line that stands under every 3D view of that garment, for that person: the design
window, the Outfit page and the *See in 3D* page. Today it says "3D not compared with a sewn one yet: it shows how it looks, not how it fits" everywhere, and
only a record changes it. `docs/3d_validation.md` has the way to compare one, place by place, and the (empty) record.
*To do by hand:* sew the skirt, the T-shirt and the top muslin, and compare them.

**Missing.** Evidence that the maps mean something.

**Where.** New `docs/3d_validation.md`; the muslin garments (`muslin_top`, `muslin_bodice`,
`muslin_pants`).

**Direction.** For each garment that reaches phase 4:
1. Sew the muslin.
2. Photograph it on the person from the front, side and back.
3. Note where it pulls, gapes or wrinkles, and by how much (pinch it and measure in mm).
4. Compare with the drape's strain and gap at the same places, and record agree or disagree for
   each spot.

Then label each garment in the app: "3D checked against N muslins", or "3D is a preview of
appearance only".

**Done when.** At least the skirt, the tee and the muslin top have a record, and each garment's
label in the app matches its record.

## Phase 6: later, only if phase 5 earns it

- Self-collision and layers: linings, facings, interfacing as a stiffer layer, pockets.
- Collars and lapels that roll; buttons and buttonholes as point constraints; zips.
- Poses: sitting (tests the seat and rise of trousers), arms raised (tests armhole and sleeve).
- The person's own body scan (OBJ or PLY from a phone scanning app they use), with our landmarks
  fitted to it, instead of the measured form.
- Fabric prints from your own photo of the fabric; a rendered picture for the booklet cover.
- Motion such as walking, only if it answers a real question.

## 3D-17. Range of motion: sitting, reaching and a measured limit

**Built 2026-12-28** (`tools/poses.py`; the user dropped the wait for 3D-16 that day). What there is:
- The form is cut at shoulder, elbow, hip and knee into stiff parts. Standing it is the old form (skin within 0.3 mm for 99 % of it, 1.8 mm at one place);
  girths and bones are the same in every pose. Five poses, and pose files (`poses.write`, `poses.read`).
- The hung cloth goes along while the joints turn (1.1 s of cloth time), then rests: 17-40 s a pose, against 8-12 s standing, with ten running at once. The same movement
  twice gives the same cloth to the last digit. Tried on ten garments, on the two sample bodies; nothing blew up.
- The words compare with standing: which piece pulls (the tightest twentieth of its cloth, 4 % "a little", 14 % "hard", a knit 2.5 times that), the seam nearest, and how far hems,
  sleeves and trouser legs move. **No percentage is said, on purpose:** the same seated trousers gave 9 to 16 % for the back depending on friction, on how long
  a step is worked at and on how far the waist may slip. About a dozen points at the centre back of a waist stretch by 70-140 % when the body sits, because the waist hangs
  on them there; that is no property of the pattern.
- A dress with its skirt between seated thighs is pressed up to 24 mm into them. A drape is only called wrong when more than 2 % of the cloth is over 5 mm inside.
- **Not modelled:** flesh, skin that slides, shoulder blades, a bent back, shoes, a chair, cloth on cloth of the same garment. **Not built:** a seat, a timeline, an animation
  in a GLB, motion import. **Not tried:** a sequence of 60 s, a person in a sewn garment in the same pose.

**Added 2026-12-28. The gate then:** 3D-16 first. Until the neutral drape has been compared with a sewn
muslin, this is a prototype of the body and the viewer only, not a fit claim. The first two
poses are the ones that answer a sewing question: **arms forward/up** (armhole, sleeve and
shirt hem) and **sitting** (seat, rise, crotch and jacket hem). Walking, dancing and a timeline
of many clips come later, if those two earn their place.

**Missing.** `body3d.Form` is one static mesh in an A-pose, with no joints. `Drape` builds a
collision grid for that mesh and settles the cloth once. It cannot say whether a garment lets
somebody reach a shelf, sit down or bend a knee. There is no pose file, no retargeting, no
posed collision, no pose-specific fit measure and no animation export.

**Where.** `body3d.py` (landmarks, sections, mesh and distance grid), `drape.py` (placement,
collision, solver, fit colours), `pane3d.py` / `view3d.py` (view, picking, GLB), `outfits.py`
(layered garments), `sewn.py` (the fit record), `docs/3d_sources.md` (provenance).

**Direction.**
1. **Our own skeleton, our own skin.** Add joint centres from measurements we already take:
   shoulder, elbow, wrist, hip, knee, ankle and a few spine/neck points. Keep the neutral
   A-pose and every neutral girth exactly as they are now; the skeleton only moves the mesh
   away from it. Use smooth, bounded skin weights (linear blend skinning with a simple
   corrective smooth at shoulders/hips is enough to start). No SMPL/SMPL-X/STAR, no MakeHuman
   code, no body-scan dataset.
2. **A small open pose format.** `poses/*.json`: joint rotations in degrees, the neutral pose,
   a name and a note about what it tests. Start with `arms_forward`, `arms_up`, `sit`,
   `knee_bend`, `stride`. Read and write it with the standard library, like `garment3d.json`.
3. **Posed collision and a stable transition.** Recompute the body distance grid per pose.
   Move from neutral through a few intermediate poses with small solver steps, settling at
   each, instead of dropping the cloth onto a seated body. Add a floor and a simple seat box.
   Keep the neutral result cached and start the preview at a coarser mesh.
4. **Metrics, not just a picture.** For each pose report: grain/weft stretch where it is
   highest, seam stretch, room at chest/seat/thigh/knee, and the places the cloth is pressed
   hardest (a simple contact force). Use the same colours and words as 3D-14, with "neutral" and
   the pose name beside them. Add a plain sentence: "raising the arm pulls the back armhole".
5. **Range of motion as a sweep.** Once one pose is trustworthy, turn one joint slowly until a
   chosen limit (for example 10% cloth stretch or a seam-strain threshold) and report the
   angle: "arm reaches 112 degrees before the armhole pulls". That is more useful than an
   animation and is easy to compare with a person in a muslin.
6. **Motion import, only with permission.** A BVH reader and retargeter to our skeleton, with
   a mapping UI for the joint names. CMU clips may be used under the permission on their site;
   keep the source/permission text and the retargeting in a separate script. AMASS/SMPL stay
   out (licence decision 2026-12-12). MakeHuman assets are CC0 only after checking the exact
   version; its code is AGPL and stays out.
7. **Viewer and export.** A pose menu, a slider for the active joint, play/pause for a short
   sequence, neutral/posed side by side, and the same Inside/room/stretch controls. Export a
   posed mesh as OBJ and a posed garment + animation as GLB (glTF skinning/animation, with
   axes/scale and a note that it is a preview). Keep the 2D pieces unchanged.
8. **Sewn evidence.** Extend `sewn.py` with the pose and a photo/video note. For the top: a
   person reaches forward and up in the muslin; for trousers: sit and stand. Compare where the
   cloth pulls with the posed view. A pose is "checked" only after that, one garment at a time.

**Done when.** On the same body and garment, neutral and posed views are repeatable and the
neutral mesh and girths are unchanged to the last vertex/mm. Bone lengths stay fixed, no cloth
vertex is inside the body beyond the solver's stated tolerance, and a 60-second sequence does
not blow up. Sitting and arms-up each settle in the background within about twice the neutral
drape time on the test PC, and the UI stays responsive. The app names what it does not model
(muscles, skin sliding, body compression, footwear, a real chair). At least one top and one
trouser muslin have been compared with a person in the same two poses, and the record says
what matched and what did not.

## For every phase

- **Tests.** Add `body3d.py --selftest`, `assemble3d.py --selftest` and `drape.py --selftest`
  to `run_selftest.bat` and `run_selftest.sh`. Keep them headless and small: the whole 3D
  addition should add under 60 s to the suite. The sweep gets a 3D-3 pass (seam graph complete
  for every body).
- **Nothing in 2D changes.** 3D only reads builds. Prove it with the hash check used for items
  15 and 26: hash every build's seams, notches and lines for every garment and sample file
  before and after, and compare.
- **Packaging.** Every new dependency must build with `build_exe.bat`, `build_mac.sh` and both
  GitHub workflows. Keep the exe's growth under about 25 MB, or make 3D an optional download.
- **Words in the app.** One short text on what the 3D view does and doesn't tell you, shown the
  first time it opens and in the README.
