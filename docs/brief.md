# Sewing pattern design & projection system — project brief

Date: 2026-09-20 (started; iterative). Queue item #4, last sub-item.

## 1. Purpose

Design sewing patterns parametrically, and project them onto fabric at **true
scale and true geometry** using a projector on a tripod. The projector will
almost never sit perfectly perpendicular to the fabric, so the projected image
is optically skewed (perspective/keystone + non-uniform scale). The system must
account for that skew so the projected pattern is actually correct.

Loads/environment: desktop/table use; fabric under projection; repeated
calibration must be fast (minutes, not hours). No CNC involved — this is optics
+ software + one small printed mount.

## 2. Core design decisions

1. **Software corrects, hardware stabilizes.** Consumer-projector "keystone
   correction" is a 1-parameter trapezoid shear: it fixes the silhouette but
   distorts internal geometry (squares become parallelograms) and costs
   resolution. The correct fix is a 4-point homography (display px → fabric mm)
   computed from calibration, and an **inverse warp** of the pattern so the
   projector's own distortion undoes it. Hardware (SCAD mount) makes the
   geometry repeatable so calibration stays small and stable.
2. **Calibration by 4 measured corners (v0).** Project a full-frame calibration
   sheet with numbered corner markers; measure where they land on the fabric in
   mm from a fixed origin; enter the 4 points. No camera needed, works with any
   ruler. (Photo-based auto-detection is a later iteration.)
3. **Full-frame output at native projector resolution.** The output image is
   exactly the projector's pixel grid with a black background, so the 1:1
   pixel→surface mapping holds for every pixel. Black background also avoids
   heating/gloss on light fabric.
4. **Patterns are 2D parametric geometry** (mm units) rendered with matplotlib
   at a known dpi → PNG → warped full-frame. SCAD was suggested in the todo;
   OpenSCAD 2D profiles can export SVG, but matplotlib handles curves,
   annotations, and mm-scale rendering natively, so it is the pattern backend.
   (SCAD is still used for the hardware mount — §6.)

## 3. Optics model

Surface S (fabric, mm, xy from a fixed corner origin) and display D (projector
native px). The projector maps D → S by a (locally) projective transform T.
- 4 measured corner points give 8 equations for the 8 dof of T (3×3 up to scale)
  → closed-form least-squares solve (numpy), residual reported.
- To make pattern content land at surface point s, it must be displayed at
  d = T⁻¹(s). We therefore **pull-sample**: for every display pixel d, compute
  s = T(d) and copy the pattern pixel belonging to s (bilinear from the
  rendered pattern PNG, whose mm/px is known).
- Scale is explicit end-to-end: calibration sets px→mm; the pattern PNG is
  stamped with its true mm size (rendered grid), so the projected result is 1:1.
- Residuals, achieved aspect, and scale are printed in the report; if the
  homography fit is bad (> ~1 mm residual) the setup is flagged (lens focus /
  sheet not flat / measurement error).

## 4. Components

```
tools/keystone.py        calibration math + CLI (numpy+PIL only)
  calibrate <W_px> <H_px>          -> calib frame PNG (corner markers + grid)
  apply    --corners x1,y1 ... --pattern p.png --dpi ... -> out.png + report
  selftest                           -> round-trip synthetic test (HEADLESS PASS)
  verify                             -> checker/ruler test PNG (measure after projection)
tools/pattern_tool.py    parametric pattern generator (matplotlib) [next iter]
models/                  pattern definitions (mm) [next iter]
out/                     full-frame warped images
render/ + lib/*.scad     tripod leveling cradle (SCAD) [next iter]
```

## 5. Workflow for Jeff

1. Put fabric flat, origin corner marked. Set up projector on tripod.
2. `keystone.py calibrate 1920 1080` → project `calib_1920x1080.png`.
3. Measure the 4 numbered corners in mm from the origin → 4 pairs.
4. `keystone.py apply --corners ... --pattern models/foo_render.png --dpi 100 --out out/foo.png`
   → run the full frame on the projector (any full-screen viewer, 1:1, no scaling).
5. Spot-check with the `verify` ruler sheet; trace the pattern.

## 6. Hardware (SCAD, next iteration)

- Leveling cradle: holds a projector on a tripod head with the **lens axis
  normal to the fabric**, or at a known repeatable tilt; thumbscrew tilt axis +
  tripod-thread (3/8") adapter plate. Reduces |distortion| so calibration is
  small, repeatable, and stable during the day (no creep).
- Optional: weighted L-plate foot and a light-trap skirt to cut ambient wash.
- Per the scad-drafting skill: project-first brief → structural contract
  (wall/overlap constants, asserts) → headless PNG section verification →
  STL + preview artifacts, verification recorded.

## 7. Risks / open questions for Jeff

- What is the projector's native resolution (1080p? 720p?) and the tripod head?
- Is the fabric table flat and can a fixed corner origin be marked (tape cross)?
- Projected light on dark fabric: fine; on light fabric expect some heat if the
  lamp is high-output — keep sessions reasonable.
- Scale target: patterns at exactly 1:1, or also support "project at 2× then
  fold paper over"? (System supports both via the same math; v0 does 1:1.)
