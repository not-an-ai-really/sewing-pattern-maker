#!/usr/bin/env python3
"""
keystone.py — projector keystone/perspective calibration + inverse warp.

Purpose (see docs/brief.md): a projector on a tripod is never perfectly
perpendicular to the fabric, so the projected image is skewed. This tool
measures the 4 projected corners in mm, solves the display-px -> fabric-mm
homography, and warps any 1:1 pattern image so that the projector's own
distortion undoes it and the pattern lands TRUE (correct angles + scale).

Dependencies: python + numpy + Pillow (all present on this box). No OpenCV.

Usage:
  python keystone.py calibrate <width_px> <height_px> [--out calib.png]
      Full-frame calibration sheet (black bg, numbered corner brackets 1-4:
      1=top-left of image, 2=top-right, 3=bottom-right, 4=bottom-left).

  Three ways to tell it how big the light is on the floor (every command takes one):
    --span 1200          the projected frame is 1200 mm wide (projector LEVEL, pointing
                         straight down; height is W x h/w). Yardstick workflow: show the
                         gauge sheet, raise/lower the projector until its bottom ruler
                         reads true against a yardstick, done. "1200x675" = width x
                         height if you measured both.
    --corners "x1,y1 .." mm positions of the 4 numbered corners from a fixed origin
    --sides "s12 s23 s34 s41 d13"  the 4 sides + the 1->3 diagonal (5 tape lengths);
                         the last two solve the full keystone for a tilted projector.

  python keystone.py gauge --span 1200 --w 1920 --h 1080 [--out gauge.png]
      Full-frame YARDSTICK GAUGE: inch rulers along all four edges, a 36 in square
      with a diagonal, centre cross. Bottom ruler = yardstick -> height is right;
      left ruler agrees -> aspect is right; top = bottom and right = left -> no tilt.

  python keystone.py apply (--span .. | --corners .. | --sides ..) \
                           --w 1920 --h 1080 --pattern pattern.png --dpi 100 \
                           [--canvas x0,y0,x1,y1] [--out out.png]
      --dpi = dpi the pattern PNG was rendered at (default: read from the PNG).
      --canvas = optional explicit surface placement in mm. The pattern is centred
      in the usable part of the light (turned 90 deg if that fits better); if it
      does not fit, the clipped amount is reported -> use tile.

  python keystone.py tile (--span .. | --corners .. | --sides ..) --w 1920 --h 1080 \
                          [--out frames/] [--ext png|jpg] pattern.png [more.png | folder ...]
      Split pieces bigger than the projected area into overlapping full-frame tiles
      with lettered registration crosses (same marks in both neighbouring tiles).
      Every frame carries inch rulers along its bottom and left edges (--no-rulers to
      drop them), so any frame can be checked with a yardstick while tracing.

  python keystone.py show --list
  python keystone.py show [--monitor N] frames/ [more.png ...]
      List displays (projector resolution over HDMI), or show frames full-screen on the
      projector exactly as rendered: Right/Space next, Left back, Esc quit.

  python keystone.py verify (--corners "..." | --sides "...") --w 1920 --h 1080 \
                            [--out verify.png]
      Full-frame scale-test sheet (200x200 mm square w/ 20 mm grid + D100 mm
      circle + text). Project it and measure to confirm the setup is true.

  python keystone.py selftest [--out dir]
      Headless round-trip test against a synthetic projector transform.
      Prints HEADLESS PASS (exit 0) or HEADLESS FAIL (exit 1).
"""
import argparse
import glob
import math
import os
import sys

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from PIL import Image, ImageDraw, ImageFont, ImageFilter

MM_PER_INCH = 25.4


# ----------------------------------------------------------------------------
# homography
# ----------------------------------------------------------------------------

def solve_homography(src, dst):
    """Least-squares 4-point homography. src: (4,2) display px, dst: (4,2) mm.
    Returns (H 3x3 with H[2,2]=1, info dict). H maps src coords -> dst coords."""
    src = np.asarray(src, float)
    dst = np.asarray(dst, float)
    A = np.zeros((8, 8))
    b = np.zeros(8)
    for i in range(4):
        u, v = src[i]
        x, y = dst[i]
        A[2 * i, :] = [u, v, 1.0, 0, 0, 0, -x * u, -x * v]
        b[2 * i] = x
        A[2 * i + 1, :] = [0, 0, 0, u, v, 1.0, -y * u, -y * v]
        b[2 * i + 1] = y
    h, _, rank, _ = np.linalg.lstsq(A, b, rcond=None)
    if rank < 8:
        raise ValueError(
            "corner correspondence is degenerate (rank %d < 8): points are "
            "collinear or duplicate — re-measure the 4 corners" % rank)
    H = np.array([[h[0], h[1], h[2]],
                  [h[3], h[4], h[5]],
                  [h[6], h[7], 1.0]])
    res = []
    for i in range(4):
        p = H @ np.array([src[i][0], src[i][1], 1.0])
        p = p[:2] / p[2]
        res.append(float(np.hypot(p[0] - dst[i][0], p[1] - dst[i][1])))
    return H, {"rank": int(rank), "residuals_mm": res,
               "max_residual_mm": float(max(res))}


def apply_homography(H, pts2d):
    """Map (N,2) points through H (row-vector form)."""
    pts = np.asarray(pts2d, float)
    out = np.empty_like(pts)
    for i in range(len(pts)):
        p = H @ np.array([pts[i][0], pts[i][1], 1.0])
        out[i] = p[:2] / p[2]
    return out


def quads_well_ordered(pts, name):
    """True if the 4 points in the given order form a convex, non-crossing
    quadrilateral. Catches reversed/swapped corner entries."""
    p = [np.asarray(r, float) for r in pts]
    signs = []
    for i in range(4):
        a, b_, c = p[i], p[(i + 1) % 4], p[(i + 2) % 4]
        e1 = b_ - a
        e2 = c - b_
        cr = float(e1[0] * e2[1] - e1[1] * e2[0])
        if abs(cr) < 1e-9:
            return False, ("%s: corners %d-%d-%d are collinear" %
                           (name, i + 1, (i + 1) % 4 + 1, (i + 2) % 4 + 1))
        signs.append(cr > 0)
    if len(set(signs)) != 1:
        return False, ("%s: corners 1-2-3-4 self-intersect — check that the "
                       "measured points follow the marker numbers in order "
                       "(1 top-left, 2 top-right, 3 bottom-right, 4 bottom-left)"
                       % name)
    return True, ""


def signed_area(pts):
    """Shoelace area: > 0 counter-clockwise, < 0 clockwise (y-up frame)."""
    p = np.asarray(pts, float)
    x, y = p[:, 0], p[:, 1]
    return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y))


def floor_frame(quad):
    """The quad in the frame everything here works in: y pointing away from you, so the
    corners 1-2-3-4 (top left, top right, bottom right, bottom left, as you stand) run
    clockwise. Corners measured with y toward you (from the far left corner down the floor,
    or a mat's grid read from its top left) describe the same floor in a mirrored frame:
    they are turned into this one, or the picture would come out mirror-imaged on the
    fabric (words reading backwards, a single-layer piece cut the wrong way round)."""
    q = np.asarray(quad, float)
    return q * [1.0, -1.0] if signed_area(q) > 0 else q


def display_corners(w, h):
    """Numbered display corners in 1,2,3,4 order (TL TR BR BL), px."""
    return [[0.0, 0.0], [w - 1, 0.0], [w - 1, h - 1], [0.0, h - 1]]


def reconstruct_quad(s12, s23, s34, s41, d13):
    """Recover the 4 ordered corner points P1..P4 (2D, same unit as inputs)
    from the 4 side lengths + the P1-P3 diagonal. All you need on the floor is
    a tape measure: 5 straight distances between the visible corner brackets.

    Gauge is fixed as P1=(0,0), P2=(s12,0) in a y-UP frame (same as --corners).
    Lengths alone can't tell a quad from its mirror image, so the orientation is
    fixed physically: seen from the lit side, a front projector's corners 1->2->3->4
    (TL TR BR BL) run CLOCKWISE, i.e. P3 lies below P1-P2 (negative y). The
    counter-clockwise solution would project every pattern mirrored. Result is
    exact up to rigid motion — which is all a homography needs (it fixes shape +
    scale; the pattern lands in this gauge, so if grain orientation matters,
    rotate the fabric or use --corners)."""
    P1 = np.array([0.0, 0.0])
    P2 = np.array([float(s12), 0.0])
    # P3 = circle(P1, d13) ∩ circle(P2, s23)
    x3 = (d13**2 - s23**2 + s12**2) / (2.0 * s12)
    disc3 = d13**2 - x3**2
    if disc3 < 0:
        if disc3 > -1e-6:
            disc3 = 0.0
        else:
            raise SystemExit("side lengths inconsistent: no valid quadrilateral "
                             "(P3 circles do not meet) — re-measure")
    P3 = np.array([x3, -np.sqrt(disc3)])
    # P4 = circle(P1, s41) ∩ circle(P3, s34)
    dvec = P3 - P1
    D = float(np.hypot(*dvec))
    if D < 1e-9:
        raise SystemExit("degenerate quadrilateral (P1 == P3)")
    a = (s41**2 - s34**2 + D**2) / (2.0 * D)
    disc4 = s41**2 - a**2
    if disc4 < 0:
        if disc4 > -1e-6:
            disc4 = 0.0
        else:
            raise SystemExit("side lengths inconsistent: no valid quadrilateral "
                             "(P4 circles do not meet) — re-measure")
    h = np.sqrt(disc4)
    u = dvec / D
    m = P1 + a * u
    perp = np.array([-u[1], u[0]])
    for P4 in (m + h * perp, m - h * perp):
        pts = np.array([P1, P2, P3, P4])
        ok, _ = quads_well_ordered(pts, "reconstructed")
        if ok and signed_area(pts) < 0:      # clockwise in y-up = as seen on the floor
            return pts
    raise SystemExit("side lengths give a self-intersecting quadrilateral — "
                     "check the 1,2,3,4 order around the projected rectangle")


def span_quad(width_mm, w, h, height_mm=None):
    """Fabric quad for a LEVEL projector: the frame lands as a width_mm x height_mm
    rectangle (height from the display aspect unless given). Corners 1..4 = TL TR BR BL
    in the same y-up frame as --corners, clockwise as seen on the floor."""
    W = float(width_mm)
    Hm = float(height_mm) if height_mm else W * h / w
    return np.array([[0.0, Hm], [W, Hm], [W, 0.0], [0.0, 0.0]])


def _parse_span(s, w, h):
    """'1200' (frame width mm) or '1200x675' (width x height mm) -> span_quad."""
    try:
        parts = [float(t) for t in s.lower().replace("×", "x").split("x") if t]
        if not 1 <= len(parts) <= 2 or any(v <= 0 for v in parts):
            raise ValueError
    except Exception:
        raise SystemExit('bad --span: need the projected frame WIDTH in mm ("1200") or '
                         'WIDTHxHEIGHT ("1200x675")')
    W = parts[0]
    Hm = parts[1] if len(parts) == 2 else None
    if Hm is not None:
        off = (Hm / W) / (h / w) - 1.0
        if abs(off) > 0.015:
            print("WARNING: --span %gx%g is %.1f%% off the display's %d x %d aspect: the "
                  "projector is tilted, or not showing its native aspect. The frame is "
                  "stretched to match; level the projector (or use --sides) for better "
                  "accuracy." % (W, Hm, 100 * off, w, h))
    return span_quad(W, w, h, Hm)


def is_axis_rect(quad, tol=1e-6):
    q = np.asarray(quad, float)
    return (abs(q[0, 1] - q[1, 1]) < tol and abs(q[2, 1] - q[3, 1]) < tol and
            abs(q[0, 0] - q[3, 0]) < tol and abs(q[1, 0] - q[2, 0]) < tol)


def _parse_sides(s):
    """Parse 's12 s23 s34 s41 d13' (mm) -> reconstruct_quad(...)"""
    try:
        vals = [float(t) for t in s.split() if t]
        if len(vals) != 5 or any(v <= 0 for v in vals):
            raise ValueError
        return reconstruct_quad(*vals)
    except SystemExit:
        raise
    except Exception:
        raise SystemExit(
            'bad --sides: need 5 positive lengths "s12 s23 s34 s41 d13" in mm '
            "(4 sides in 1->2->3->4 order, then the 1->3 diagonal)")


# ----------------------------------------------------------------------------
# vectorized bilinear sampling (out-of-range -> 0)
# ----------------------------------------------------------------------------

def _sample_ch(img2d, X, Y):
    h, w = img2d.shape
    X0 = np.floor(X).astype(np.int64)
    Y0 = np.floor(Y).astype(np.int64)
    inb = (X0 >= 0) & (X0 < w - 1) & (Y0 >= 0) & (Y0 < h - 1)
    x0 = np.clip(X0, 0, w - 1)
    y0 = np.clip(Y0, 0, h - 1)
    x1 = np.clip(X0 + 1, 0, w - 1)
    y1 = np.clip(Y0 + 1, 0, h - 1)
    fx = np.clip(X - X0, 0.0, 1.0)
    fy = np.clip(Y - Y0, 0.0, 1.0)
    val = (img2d[y0, x0] * (1 - fx) * (1 - fy)
           + img2d[y0, x1] * fx * (1 - fy)
           + img2d[y1, x0] * (1 - fx) * fy
           + img2d[y1, x1] * fx * fy)
    return val * inb


def sample_bilinear(img, X, Y):
    if img.ndim == 2:
        return _sample_ch(img, X, Y)
    chans = [_sample_ch(img[..., c], X, Y) for c in range(img.shape[2])]
    return np.stack(chans, axis=-1)


def surface_map(H, w, h):
    """For every display pixel (row-major mesh), its surface (mm) position."""
    U, V = np.meshgrid(np.arange(w, dtype=np.float64),
                       np.arange(h, dtype=np.float64))
    den = H[2, 0] * U + H[2, 1] * V + H[2, 2]
    X = (H[0, 0] * U + H[0, 1] * V + H[0, 2]) / den
    Y = (H[1, 0] * U + H[1, 1] * V + H[1, 2]) / den
    return X, Y


def warp_pattern_to_display(pattern, H, mpp, canvas, size):
    """pattern: HxW(C) array in mm-space (canvas = x0,y0,x1,y1 mm, top-left
    anchor of the pattern image = (canvas x0, canvas y0) ... in image terms the
    pattern image's TOP-LEFT is the SURFACE point (x0, y1) because image rows
    go down while surface y goes up). mpp: mm per pattern px. Returns the
    full display frame (w,h) RGB, black outside the canvas."""
    w, h = size
    X, Y = surface_map(H, w, h)
    mpp_img = mpp  # pattern px -> mm
    # surface -> pattern pixel (top of pattern image = max surface y)
    px = (X - canvas[0]) / mpp_img
    py = ((canvas[3] - Y) / mpp_img)
    mask = ((X >= canvas[0]) & (X < canvas[2]) &
            (Y >= canvas[1]) & (Y < canvas[3]))
    arr = pattern if pattern.ndim == 3 else pattern[..., None]
    out = sample_bilinear(arr, px, py)
    out = out * mask[..., None]
    if out.shape[2] == 1:
        out = np.repeat(out, 3, axis=2)
    return out.astype(np.uint8)


# ----------------------------------------------------------------------------
# drawing
# ----------------------------------------------------------------------------

_FONT_CACHE = {}


def _font(px):
    """A scalable sans font at `px` pixels: a system TrueType face when one is found,
    else Pillow's bundled scalable default (Pillow >= 10.1), else the tiny bitmap font."""
    px = max(6, int(px))
    if px in _FONT_CACHE:
        return _FONT_CACHE[px]
    f = None
    for name in ("arial.ttf", "Arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf",
                 "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "Helvetica.ttc"):
        try:
            f = ImageFont.truetype(name, px)
            break
        except OSError:
            continue
    if f is None:
        try:
            f = ImageFont.load_default(size=px)
        except TypeError:  # very old Pillow: fixed-size bitmap font, no anchors
            f = ImageFont.load_default()
    _FONT_CACHE[px] = f
    return f


def _draw_text(draw, xy, s, font, fill, anchor="la"):
    """draw.text with an anchor, falling back to top-left on fonts without anchor support."""
    try:
        draw.text(xy, s, fill=fill, font=font, anchor=anchor)
    except (ValueError, AttributeError):
        draw.text(xy, s, fill=fill, font=font)


def make_calib_sheet(w, h, path):
    img = Image.new("RGB", (w, h), (0, 0, 0))
    d = ImageDraw.Draw(img)
    # reference grid at 25/50/75 %
    for f in (0.25, 0.5, 0.75):
        d.line([(int(w * f), 0), (int(w * f), h)], fill=(70, 70, 70), width=2)
        d.line([(0, int(h * f)), (w, int(h * f))], fill=(70, 70, 70), width=2)
    # center cross
    c = 40
    d.line([(w // 2 - c, h // 2), (w // 2 + c, h // 2)], fill=(255, 255, 0), width=6)
    d.line([(w // 2, h // 2 - c), (w // 2, h // 2 + c)], fill=(255, 255, 0), width=6)
    L, t = 140, 10  # bracket size / thickness
    corners = [
        (0, 0, 1, 1, "1"),
        (w - 1, 0, -1, 1, "2"),
        (w - 1, h - 1, -1, -1, "3"),
        (0, h - 1, 1, -1, "4"),
    ]
    fnt = _font(56)
    for cx, cy, dx, dy, label in corners:
        d.line([(cx, cy), (cx + dx * L, cy)], fill=(255, 255, 255), width=t)
        d.line([(cx, cy), (cx, cy + dy * L)], fill=(255, 255, 255), width=t)
        d.text((cx + dx * 40 + 12, cy + dy * 40 + 12), label,
               fill=(255, 255, 255), font=fnt)
    d.text((w // 2 - 320, 20),
           "CALIBRATION — measure white CORNERS on the fabric, in mm",
           fill=(200, 200, 200), font=_font(34))
    img.save(path)
    return path


def _render_surface_art(canvas, dpi, drawfn):
    """Render surface-space art (drawfn(ax) in mm coords, y up) to an RGB
    array covering exactly the canvas rectangle at dpi px/dpi."""
    import io
    x0, y0, x1, y1 = canvas
    cw, ch = (x1 - x0), (y1 - y0)
    fig, ax = plt.subplots(
        figsize=(cw / MM_PER_INCH, ch / MM_PER_INCH), dpi=dpi)
    # zero margins: image pixels must map 1:1 to the mm data range
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    drawfn(ax)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="black")
    plt.close(fig)
    buf.seek(0)
    img = np.asarray(Image.open(buf).convert("RGB"))
    # trim any figure padding to make the canvas mm -> px exact
    if img.shape[1] != cw / MM_PER_INCH * dpi or img.shape[0] != ch / MM_PER_INCH * dpi:
        img = np.array(Image.fromarray(img).resize(
            (int(cw / MM_PER_INCH * dpi), int(ch / MM_PER_INCH * dpi))))
    return img


def draw_verify_art(ax):
    """200x200 mm square (20 mm grid) + D100 mm circle + text, surface mm."""
    sq = 200
    ox, oy = 300, 300  # square lower-left in surface mm
    ax.add_patch(plt.Rectangle((ox, oy), sq, sq, fill=False,
                               edgecolor="white", lw=3))
    for i in range(0, sq + 1, 20):
        ax.plot([ox + i, ox + i], [oy, oy + sq], color=(0.45, 0.45, 0.45), lw=1)
        ax.plot([ox, ox + sq], [oy + i, oy + i], color=(0.45, 0.45, 0.45), lw=1)
    for i in range(0, sq + 1, 50):
        ax.text(ox + i, oy - 18, str(i), color="white", fontsize=16,
                ha="center")
        ax.text(ox - 18, oy + i, str(i), color="white", fontsize=16,
                ha="right", va="center")
    ax.plot([ox, ox + sq], [oy, oy + sq], color="yellow", lw=2)
    # circle D100 mm at right
    cxx, cyy, rr = ox + sq + 180, oy + sq / 2, 50
    ax.add_patch(plt.Circle((cxx, cyy), rr, fill=False, edgecolor="white", lw=3))
    ax.annotate("", xy=(cxx + rr, cyy), xytext=(cxx - rr, cyy),
                arrowprops=dict(arrowstyle="<->", color="yellow", lw=2))
    ax.text(cxx, cyy + rr + 16, "D100 mm", color="white", fontsize=18,
            ha="center")
    ax.text(ox, oy + sq + 60,
            "SCALE TEST 1:1 — square is 200 x 200 mm, grid 20 mm",
            color="white", fontsize=22)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------

def _parse_corners(s):
    try:
        pairs = [tuple(float(t) for t in p.split(","))
                 for p in s.split()[:4] if p]
        if len(pairs) != 4 or any(len(p) != 2 for p in pairs):
            raise ValueError
        return np.asarray(pairs, float)
    except Exception:
        raise SystemExit(
            'bad --corners: need 4 points "x1,y1 x2,y2 x3,y3 x4,y4" in mm')


def _canvas_from_corners(corners, margin=40.0):
    x0, x1 = float(corners[:, 0].min()) - margin, float(corners[:, 0].max()) + margin
    y0, y1 = float(corners[:, 1].min()) - margin, float(corners[:, 1].max()) + margin
    return x0, y0, x1, y1


def cmd_calibrate(args):
    path = make_calib_sheet(args.w, args.h, args.out)
    print("calibration sheet: %s  (%dx%d, project full-screen)" %
          (path, args.w, args.h))


def parse_mat(text):
    """'24x18in', '60x45cm', '600x450' (mm) -> (width mm, height mm)."""
    t = str(text).strip().lower().replace(" ", "")
    unit = 1.0
    for suf, f in (("mm", 1.0), ("cm", 10.0), ("in", MM_PER_INCH)):
        if t.endswith(suf):
            t, unit = t[:-len(suf)], f
            break
    try:
        a, b = (float(v) * unit for v in t.split("x"))
    except ValueError:
        raise SystemExit("mat size: like 24x18in, 60x45cm or 600x450 (mm)")
    if a <= 0 or b <= 0:
        raise SystemExit("mat size must be positive")
    return a, b


def mat_quad(pts_px, mat_mm, w, h):
    """Calibration on a cutting mat: pts_px are the display positions (px) that land on the
    corners of a mat_mm = (W, H) rectangle of the mat's printed grid (1 top-left, 2 top-right,
    3 bottom-right, 4 bottom-left, seen from where you stand). The mat defines the fabric
    coordinates; returns the fabric quad (mm) of the display's four corners, what --corners
    gives, so everything downstream (gauge, tile) works the same."""
    Wm, Hm = mat_mm
    H, _ = solve_homography(np.asarray(pts_px, float), np.array([[0, Hm], [Wm, Hm], [Wm, 0], [0, 0]], float))
    return floor_frame(apply_homography(H, np.array(display_corners(w, h), float)))


def write_calib(path, quad, w, h, how):
    import json
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"w": int(w), "h": int(h), "quad": np.asarray(quad, float).round(3).tolist(), "how": how}, f, indent=1)


def read_calib(path, w=None, h=None):
    import json
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    if w and h and (int(d["w"]), int(d["h"])) != (int(w), int(h)):
        raise SystemExit("%s was made for a %d x %d display, not %d x %d" % (path, d["w"], d["h"], w, h))
    q = np.array(d["quad"], float)
    ok, msg = quads_well_ordered(q, "calibration file")
    if not ok:
        raise SystemExit(msg)
    return floor_frame(q)                # files from before the frame was fixed: mirrored in y


def _fabric_quad(args):
    """4 fabric corners (mm) from --span (level projector), --corners, --sides or --calib."""
    if getattr(args, "calib", None):
        if any(getattr(args, n, None) for n in ("span", "corners", "sides")):
            raise SystemExit("give only one of --span, --corners, --sides, --calib")
        return read_calib(args.calib, args.w, args.h)
    given = [n for n in ("span", "corners", "sides") if getattr(args, n, None)]
    if not given:
        raise SystemExit("say how big the light is on the floor: --span WIDTH_MM (level "
                         "projector), --corners (4 x,y points) or --sides (5 lengths) — "
                         "see --help")
    if len(given) > 1:
        raise SystemExit("give only one of --span, --corners, --sides")
    if args.span:
        return _parse_span(args.span, args.w, args.h)
    if args.sides:
        return _parse_sides(args.sides)
    corners = _parse_corners(args.corners)
    ok, msg = quads_well_ordered(corners, "measured fabric")
    if not ok:
        raise SystemExit(msg)
    return floor_frame(corners)


# ----------------------------------------------------------------------------
# pattern files, fit + tiling
# ----------------------------------------------------------------------------

def load_pattern(path, dpi=None):
    """Pattern PNG -> (RGB array, mm per px, content box px (c0, r0, c1, r1), label).

    dpi comes from the PNG's pHYs chunk when present (wardrobe.py writes it); an explicit
    --dpi that disagrees is an error, because a mismatch silently rescales the pattern.
    The `pattern:content_px` text chunk marks the piece window inside the inch-gauge
    field, so fitting and tiling skip the empty gauge padding. Plain PNGs use the whole
    image."""
    img = Image.open(path)
    file_dpi = img.info.get("dpi", (None,))[0]
    text = dict(getattr(img, "text", {}) or {})
    if file_dpi and dpi and abs(float(file_dpi) - float(dpi)) > 0.5:
        raise SystemExit("%s is %.1f dpi but --dpi %.1f was given — drop --dpi (the "
                         "file's own value is used) or re-render" % (path, file_dpi, dpi))
    use_dpi = float(dpi or file_dpi or 100.0)
    if round(use_dpi, 1) == round(use_dpi):   # pHYs is stored per metre: 99.9998 -> 100
        use_dpi = float(round(use_dpi))
    arr = np.asarray(img.convert("RGB"))
    box = (0, 0, arr.shape[1], arr.shape[0])
    if "pattern:content_px" in text:
        c0, r0, c1, r1 = (int(v) for v in text["pattern:content_px"].split(","))
        box = (max(0, c0), max(0, r0), min(arr.shape[1], c1), min(arr.shape[0], r1))
    label = text.get("pattern:label") or os.path.splitext(os.path.basename(path))[0]
    return arr, MM_PER_INCH / use_dpi, box, label


def _inside_convex(q, p, sgn):
    for i in range(4):
        a, b = q[i], q[(i + 1) % 4]
        if ((b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])) * sgn < -1e-9:
            return False
    return True


def fit_rect(quad, margin=15.0):
    """Largest axis-aligned rectangle (x0, y0, x1, y1 mm) inside the convex projected
    quad, shrunk by `margin` so nothing lands in the soft edge of the light."""
    q = np.asarray(quad, float)
    if is_axis_rect(q):          # --span: the whole frame is usable
        return (q[:, 0].min() + margin, q[:, 1].min() + margin,
                q[:, 0].max() - margin, q[:, 1].max() - margin)
    sgn = 1.0 if signed_area(q) > 0 else -1.0
    c0 = q.mean(axis=0)
    span = float(np.ptp(q, axis=0).max())
    best = (0.0, None)
    for aspect in np.exp(np.linspace(np.log(0.2), np.log(5.0), 41)):
        for dx in (-0.08, 0.0, 0.08):
            for dy in (-0.08, 0.0, 0.08):
                c = c0 + span * np.array([dx, dy])
                lo, hi = 0.0, span
                for _ in range(30):
                    hw = (lo + hi) / 2
                    hh = hw / aspect
                    ok = all(_inside_convex(q, c + np.array([sx * hw, sy * hh]), sgn)
                             for sx in (-1, 1) for sy in (-1, 1))
                    lo, hi = (hw, hi) if ok else (lo, hw)
                area = 4 * lo * lo / aspect
                if area > best[0]:
                    best = (area, (c[0] - lo, c[1] - lo / aspect, c[0] + lo, c[1] + lo / aspect))
    x0, y0, x1, y1 = best[1]
    return (x0 + margin, y0 + margin, x1 - margin, y1 - margin)


def _tile_axis(L, U, overlap):
    """(count, step, tile size) to cover length L with tiles of at most U, overlapping
    by at least `overlap`."""
    if L <= U:
        return 1, 0.0, L
    if U <= overlap + 20:
        raise SystemExit("projected area (%.0f mm) is too small to tile with a %.0f mm "
                         "overlap" % (U, overlap))
    n = int(math.ceil((L - overlap) / (U - overlap)))
    return n, (L - U) / (n - 1), U


def _invert(arr, mask):
    """Overlay by inverting pixels: visible on white pieces and black ground alike, and
    never paints over a cut line (the line shows through, inverted)."""
    m = np.asarray(mask, bool)
    arr[m] = 255 - arr[m]


# Sizes of the marks drawn on projected frames, in FABRIC mm (so they come out the same
# size on the floor whatever the projector resolution). Read from 1-2 m away while
# standing: text >= 9 mm, lines ~1 mm.
TXT_MM = 9.0          # caption / ruler label height
LINE_MM = 1.0         # overlay line width
RULER_BAND = 38.0     # mm reserved along the bottom + left of the usable rectangle


def _overlay_cross(draw, x, y, ppm, letter):
    r = 15 * ppm
    w = max(2, int(round(LINE_MM * ppm)))
    draw.line([(x - r, y), (x + r, y)], fill=255, width=w)
    draw.line([(x, y - r), (x, y + r)], fill=255, width=w)
    draw.ellipse([x - 6 * ppm, y - 6 * ppm, x + 6 * ppm, y + 6 * ppm], outline=255, width=w)
    draw.text((x + 5 * ppm, y + 4 * ppm), letter, fill=255, font=_font(int(12 * ppm)))


def _frame_caption(frame, H, rect, lines):
    """Caption + 100 mm scale bar on a display frame, in whichever corner of the pattern
    area `rect` (fabric mm) has the least white under it. Positions go through the
    inverse homography so the bar is a true 100 mm; pixels are inverted, so the text reads
    on the black ground and on a white piece alike."""
    h, w = frame.shape[:2]
    Hi = np.linalg.inv(H)
    ppm = _px_per_mm(H, w, h)
    fnt = _font(int(TXT_MM * ppm))
    lh = TXT_MM * 1.35
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    tw_mm = max(probe.textbbox((0, 0), t, font=fnt)[2] for t in lines) / ppm
    bw, bh = max(tw_mm, 165.0) + 6.0, len(lines) * lh + 18.0
    x0, y0, x1, y1 = rect
    pad = 6.0
    cands = [(x0 + pad, y1 - pad), (x1 - pad - bw, y1 - pad),
             (x0 + pad, y0 + pad + bh), (x1 - pad - bw, y0 + pad + bh)]   # block top-left, y up
    white = frame.mean(axis=2) > 128
    D = lambda p: apply_homography(Hi, [p])[0]

    def whiteness(c):
        pts = np.array([D((c[0], c[1])), D((c[0] + bw, c[1])), D((c[0], c[1] - bh)), D((c[0] + bw, c[1] - bh))])
        cx0, cy0 = np.clip(pts.min(axis=0).astype(int), 0, [w - 1, h - 1])
        cx1, cy1 = np.clip(pts.max(axis=0).astype(int) + 1, 1, [w, h])
        reg = white[cy0:cy1, cx0:cx1]
        return reg.mean() if reg.size else 1.0

    cx, cy = min(cands, key=whiteness)
    m = Image.new("L", (w, h), 0)
    d = ImageDraw.Draw(m)
    for k, t in enumerate(lines):
        d.text(tuple(D((cx, cy - k * lh))), t, fill=255, font=fnt)
    yb = cy - len(lines) * lh - 10.0
    lw = max(2, int(round(LINE_MM * ppm)))
    d.line([tuple(D((cx, yb))), tuple(D((cx + 100.0, yb)))], fill=255, width=lw)
    for k in range(0, 101, 10):
        t = 5.0 if k % 50 else 8.0
        d.line([tuple(D((cx + k, yb + t))), tuple(D((cx + k, yb)))], fill=255, width=lw)
    d.text(tuple(D((cx + 106.0, yb + TXT_MM))), "100 mm", fill=255, font=fnt)
    _invert(frame, np.asarray(m) > 0)


# ----------------------------------------------------------------------------
# inch rulers drawn straight onto a display frame, through the inverse homography,
# so they land TRUE on the fabric (any frame can be checked with a yardstick)
# ----------------------------------------------------------------------------

def _px_per_mm(H, w, h):
    """Display px per fabric mm at the frame centre (for stroke widths and font sizes)."""
    Hi = np.linalg.inv(H)
    c = apply_homography(H, [[w / 2.0, h / 2.0]])[0]
    p0, p1 = apply_homography(Hi, [c, c + [1.0, 0.0]])
    return float(np.hypot(*(p1 - p0)))


def inch_ruler_marks(origin, along, outward, length_mm):
    """Tick marks for an inch ruler: origin (fabric mm), unit vector `along` (ruler
    direction), unit vector `outward` (tick direction, into the reserved band).
    Returns [(k_in, p_base, p_tip, p_label)]; labels every 6 in, tip length 7/11/15 mm
    for 1/6/12 in ticks."""
    origin, along, outward = (np.asarray(v, float) for v in (origin, along, outward))
    out = []
    n = int(length_mm // MM_PER_INCH)
    for k in range(n + 1):
        ln = 15.0 if k % 12 == 0 else (11.0 if k % 6 == 0 else 7.0)
        base = origin + along * k * MM_PER_INCH
        out.append((k, base, base + outward * ln, base + outward * (ln + 2 + TXT_MM * 0.7)))
    return out


def draw_inch_rulers(img, H, rect, edges=("bottom", "left"), band=RULER_BAND, label_every=6,
                     colour=(255, 255, 255)):
    """Draw inch rulers inside `rect` (fabric mm, x0,y0,x1,y1, y UP) along the chosen
    edges of the display frame `img` (PIL RGB, the frame H maps onto the fabric). The
    ruler's baseline sits `band` mm inside the edge; ticks point outward into the band;
    labels (inches) every `label_every`. Returns the inner rectangle left for content."""
    Hi = np.linalg.inv(H)
    ppm = _px_per_mm(H, img.width, img.height)
    d = ImageDraw.Draw(img)
    lw = max(2, int(round(LINE_MM * ppm)))
    fnt = _font(int(TXT_MM * ppm))
    x0, y0, x1, y1 = rect
    ix0, iy0, ix1, iy1 = x0, y0, x1, y1
    if "bottom" in edges:
        iy0 += band
    if "left" in edges:
        ix0 += band
    if "top" in edges:
        iy1 -= band
    if "right" in edges:
        ix1 -= band
    spec = {  # origin, along, outward, length
        "bottom": ((ix0, iy0), (1, 0), (0, -1), ix1 - ix0),
        "left":   ((ix0, iy0), (0, 1), (-1, 0), iy1 - iy0),
        "top":    ((ix0, iy1), (1, 0), (0, 1), ix1 - ix0),
        "right":  ((ix1, iy0), (0, 1), (1, 0), iy1 - iy0),
    }
    D = lambda p: tuple(apply_homography(Hi, [p])[0])
    for e in edges:
        o, a, n, L = spec[e]
        o = np.asarray(o, float)
        a = np.asarray(a, float)
        n = np.asarray(n, float)
        d.line([D(o), D(o + a * L)], fill=colour, width=lw)
        for k, base, tip, lab in inch_ruler_marks(o, a, n, L):
            d.line([D(base), D(tip)], fill=colour, width=lw)
            if k % label_every == 0:
                _draw_text(d, D(lab), "%d" % k, fnt, colour, anchor="mm")
        # unit label in the corner of the band, diagonally off the "0" label
        _draw_text(d, D(o - a * (TXT_MM * 2.6) + n * (TXT_MM * 2.6)), "in",
                   _font(int(TXT_MM * 0.85 * ppm)), colour, anchor="mm")
    return (ix0, iy0, ix1, iy1)


def _poly(img, H, pts_mm, colour=(255, 255, 255), width_mm=LINE_MM, closed=True):
    Hi = np.linalg.inv(H)
    ppm = _px_per_mm(H, img.width, img.height)
    pts = [tuple(p) for p in apply_homography(Hi, pts_mm)]
    if closed:
        pts.append(pts[0])
    ImageDraw.Draw(img).line(pts, fill=colour, width=max(1, int(round(width_mm * ppm))),
                             joint="curve")


def _text(img, H, p_mm, s, size_mm=TXT_MM, anchor="la", colour=(255, 255, 255)):
    Hi = np.linalg.inv(H)
    ppm = _px_per_mm(H, img.width, img.height)
    _draw_text(ImageDraw.Draw(img), tuple(apply_homography(Hi, [p_mm])[0]), s,
               _font(int(size_mm * ppm)), colour, anchor=anchor)


def make_gauge_frame(quad, w, h, margin=15.0):
    """Full-frame yardstick gauge: inch rulers on all four edges of the usable
    rectangle, the largest whole-foot box (<= 36 x 36 in) that fits with its diagonal, a
    centre cross and the what-to-check caption. Returns (PIL image, info)."""
    H, info = solve_homography(display_corners(w, h), quad)
    rect = fit_rect(quad, margin)
    img = Image.new("RGB", (w, h), (0, 0, 0))
    inner = draw_inch_rulers(img, H, rect, edges=("bottom", "left", "top", "right"))
    ix0, iy0, ix1, iy1 = inner
    iw, ih = ix1 - ix0, iy1 - iy0
    above, below = 2.4 * TXT_MM, 7.0 * TXT_MM     # title above, 4 caption lines below
    bw_in = max(12, min(36, 12 * int((iw - 30) // (12 * MM_PER_INCH))))
    bh_in = max(6, min(36, 6 * int((ih - above - below - 10) // (6 * MM_PER_INCH))))
    bw, bh = bw_in * MM_PER_INCH, bh_in * MM_PER_INCH
    cx, cy = (ix0 + ix1) / 2, (iy0 + iy1) / 2
    sy0 = cy + (bh + above + below) / 2 - above - bh      # box + captions centred as a block
    sx0 = cx - bw / 2
    _poly(img, H, [[sx0, sy0], [sx0 + bw, sy0], [sx0 + bw, sy0 + bh], [sx0, sy0 + bh]])
    _poly(img, H, [[sx0, sy0], [sx0 + bw, sy0 + bh]], colour=(255, 255, 0), closed=False)
    for k in range(6, bw_in, 6):         # 6 in grid inside the box, dim
        v = k * MM_PER_INCH
        _poly(img, H, [[sx0 + v, sy0], [sx0 + v, sy0 + bh]], colour=(90, 90, 90), width_mm=0.6, closed=False)
    for k in range(6, bh_in, 6):
        v = k * MM_PER_INCH
        _poly(img, H, [[sx0, sy0 + v], [sx0 + bw, sy0 + v]], colour=(90, 90, 90), width_mm=0.6, closed=False)
    arm = 30.0
    _poly(img, H, [[cx - arm, cy], [cx + arm, cy]], colour=(255, 255, 0), closed=False)
    _poly(img, H, [[cx, cy - arm], [cx, cy + arm]], colour=(255, 255, 0), closed=False)
    diag_in = math.hypot(bw_in, bh_in)
    big = TXT_MM * 1.4
    _text(img, H, [cx, sy0 + bh + 1.3 * big], 'YARDSTICK GAUGE  -  box %d x %d in, diagonal %.1f in'
          % (bw_in, bh_in, diag_in), size_mm=big, anchor="mm")
    lines = ["1. Lay a yardstick on the BOTTOM ruler. Raise/lower the projector until 36 in matches.",
             "2. The LEFT ruler must also read true  (if not: projector not square to the floor).",
             "3. TOP must match BOTTOM and RIGHT must match LEFT  (if not: projector tilted).",
             "Frame on the floor: %.0f x %.0f mm  (%.1f x %.1f in)  at %d x %d px"
             % (quad[:, 0].max() - quad[:, 0].min(), quad[:, 1].max() - quad[:, 1].min(),
                (quad[:, 0].max() - quad[:, 0].min()) / MM_PER_INCH,
                (quad[:, 1].max() - quad[:, 1].min()) / MM_PER_INCH, w, h)]
    for k, s in enumerate(lines):
        _text(img, H, [cx, sy0 - 1.8 * TXT_MM - k * 1.5 * TXT_MM], s, anchor="mm")
    info.update(box_in=(bw_in, bh_in), inner=inner, rect=rect)
    return img, info


def render_tiles(pattern_path, quad, w, h, dpi=None, rotate="auto", overlap=40.0,
                 margin=15.0, single=False, overlays=True, rulers=True):
    """Split a pattern into full-frame projector images, each covering at most the
    usable rectangle of the measured projection. Returns (frames, report) where frames
    is [(RGB frame, tile info dict)].

    Tiles overlap by >= `overlap` mm. Every overlap band carries lettered registration
    crosses at the same fabric positions in both neighbouring tiles: trace tile 1 and
    chalk its crosses, slide the fabric until the next tile's crosses sit on the chalk,
    trace again. `rotate`: 0, 90 or auto (fewest tiles; the pattern turns 90 deg
    counter-clockwise, so lay the fabric grain along the new grain arrow). `single`: one frame,
    centred on the content — clipped if it doesn't fit (the report says how much).
    `rulers`: inch rulers along the bottom and left of the usable rectangle on every
    frame (a RULER_BAND mm strip each is reserved for them)."""
    arr, mpp, (c0, r0, c1, r1), label = load_pattern(pattern_path, dpi)
    crop = arr[r0:r1, c0:c1]
    full_rect = fit_rect(quad, margin)
    rect = (full_rect[0] + (RULER_BAND if rulers else 0.0), full_rect[1] + (RULER_BAND if rulers else 0.0),
            full_rect[2], full_rect[3])
    uw, uh = rect[2] - rect[0], rect[3] - rect[1]
    cw, ch = crop.shape[1] * mpp, crop.shape[0] * mpp

    def count(rot):
        a, b = (cw, ch) if rot == 0 else (ch, cw)
        return _tile_axis(a, uw, overlap)[0] * _tile_axis(b, uh, overlap)[0]

    rots = [0, 90] if rotate == "auto" else [int(rotate)]
    rot = min(rots, key=lambda r: (count(r) if not single else
                                   -min(uw / (cw if r == 0 else ch), uh / (ch if r == 0 else cw)), r))
    if rot == 90:
        crop = np.rot90(crop, k=1)      # counter-clockwise: vertical labels come out upright
        cw, ch = ch, cw
    if single:
        nx = ny = 1
        tw, th = min(cw, uw), min(ch, uh)
        sx = sy = 0.0
        ox, oy = (cw - tw) / 2, (ch - th) / 2
    else:
        nx, sx, tw = _tile_axis(cw, uw, overlap)
        ny, sy, th = _tile_axis(ch, uh, overlap)
        ox = oy = 0.0
    H, info = solve_homography(display_corners(w, h), quad)
    ppm = 1.0 / mpp
    # letters for the tile boundaries, shared by both neighbours
    letters = iter("ABCDEFGHJKLMNPQRSTUVWXYZ" * 4)
    vlet = {(j, i): next(letters) for j in range(ny) for i in range(nx - 1)}
    hlet = {(j, i): next(letters) for j in range(ny - 1) for i in range(nx)}
    frames = []
    n = nx * ny
    for j in range(ny):
        for i in range(nx):
            x0, y0 = ox + i * sx, oy + j * sy                     # mm in the (rotated) crop
            cc0, rr0 = int(round(x0 * ppm)), int(round(y0 * ppm))
            sub = crop[rr0:rr0 + int(round(th * ppm)), cc0:cc0 + int(round(tw * ppm))].copy()
            sh, sw = sub.shape[:2]
            k = j * nx + i + 1
            if overlays and n > 1:
                m = Image.new("L", (sw, sh), 0)
                d = ImageDraw.Draw(m)
                bands = []
                if i < nx - 1:   # right neighbour: band from the next tile's start to this tile's end
                    bands.append(("v", ((i + 1) * sx + i * sx + tw) / 2 - i * sx, vlet[(j, i)]))
                if i > 0:
                    bands.append(("v", (i * sx + (i - 1) * sx + tw) / 2 - i * sx, vlet[(j, i - 1)]))
                if j < ny - 1:
                    bands.append(("h", ((j + 1) * sy + j * sy + th) / 2 - j * sy, hlet[(j, i)]))
                if j > 0:
                    bands.append(("h", (j * sy + (j - 1) * sy + th) / 2 - j * sy, hlet[(j - 1, i)]))
                for kind, pos, let in bands:
                    for f in (0.2, 0.5, 0.8):
                        if kind == "v":
                            _overlay_cross(d, pos * ppm, f * sh, ppm, let)
                        else:
                            _overlay_cross(d, f * sw, pos * ppm, ppm, let)
                _invert(sub, np.asarray(m) > 0)
            sw_mm, sh_mm = sw * mpp, sh * mpp
            fx0 = rect[0] + (uw - sw_mm) / 2
            fy1 = rect[3] - (uh - sh_mm) / 2
            canvas = (fx0, fy1 - sh_mm, fx0 + sw_mm, fy1)
            frame = warp_pattern_to_display(sub, H, mpp, canvas, (w, h))
            if overlays:
                lines = ["%s" % label,
                         ("TILE %d of %d (row %d, col %d)" % (k, n, j + 1, i + 1)) if n > 1
                         else "1:1 - check the rulers or the 100 mm bar"]
                if n > 1:
                    lines.append("line up the lettered + marks with the chalk from the last tile")
                if rot:
                    lines.append("ROTATED 90 deg: follow the grain arrow")
                _frame_caption(frame, H, rect, lines)
            if rulers:
                img = Image.fromarray(frame)
                draw_inch_rulers(img, H, full_rect, edges=("bottom", "left"))
                frame = np.asarray(img)
            frames.append((frame, dict(k=k, n=n, row=j + 1, col=i + 1, canvas=canvas,
                                       src_mm=(x0, y0, x0 + sw_mm, y0 + sh_mm))))
    report = dict(label=label, mpp=mpp, content_mm=(cw, ch), usable_mm=(uw, uh), rect=rect,
                  rot=rot, nx=nx, ny=ny, tile_mm=(tw, th), residual=info["max_residual_mm"],
                  px_per_mm=_px_per_mm(H, w, h),
                  clipped_mm=(max(0.0, cw - uw), max(0.0, ch - uh)) if single else (0.0, 0.0))
    return frames, report


STYLES = {
    # name: (description, background RGB, line RGB)
    "classic":   ("white pieces on black (dark room)", None, None),
    "bright":    ("BRIGHT ROOM: black everywhere, thick yellow lines only", (0, 0, 0), (255, 235, 0)),
    "worklight": ("DIM ROOM: yellow lines on a dim grey work light, so you can see the fabric "
                  "and your hands", (70, 70, 70), (255, 235, 0)),
}


def restyle(frame, style, ppm, edge_mm=2.0):
    """Recolour a finished display frame for the room. classic: unchanged. bright /
    worklight: the white piece fill becomes background, everything drawn on the piece (stitch
    line, notches, text, grain...) becomes line colour, and the cut edge is drawn `edge_mm`
    thick. A white fill floods the fabric with light and drowns the lines when the room is
    lit; thin bright lines on black stay visible because only they compete with the room
    light. worklight raises the background so the fabric and the floor around stay visible
    in a dim room. Geometry is untouched (same pixels, recoloured), so scale is unaffected."""
    if style in (None, "classic"):
        return frame
    _, bg, fg = STYLES[style]
    v = np.asarray(frame, np.float32).mean(axis=2)
    img = Image.fromarray((v > 128).astype(np.uint8) * 255)
    k = max(3, int(round(3 * ppm)) | 1)               # close thin dark marks inside the pieces
    filled = img.filter(ImageFilter.MaxFilter(k)).filter(ImageFilter.MinFilter(k))
    # pieces are large blobs: open away the white rulers/caption strokes outside them
    ko = max(3, int(round(10 * ppm)) | 1)
    piece = np.asarray(filled.filter(ImageFilter.MinFilter(ko)).filter(ImageFilter.MaxFilter(ko))) > 0
    ke = max(3, int(round(edge_mm * ppm)) | 1)
    pm = Image.fromarray(piece.astype(np.uint8) * 255)
    edge = (np.asarray(pm.filter(ImageFilter.MaxFilter(ke))) > 0) & ~(np.asarray(pm.filter(ImageFilter.MinFilter(ke))) > 0)
    t = v / 255.0
    t[piece] = 1.0 - t[piece]                         # marks on the piece -> bright, fill -> dark
    t[edge] = 1.0
    bg = np.array(bg, np.float32)
    fg = np.array(fg, np.float32)
    out = bg[None, None, :] + (fg - bg)[None, None, :] * t[:, :, None]
    return np.clip(out, 0, 255).astype(np.uint8)


def save_frame(frame, path):
    """Save a display frame; .jpg/.jpeg get a high quality setting (line art survives)."""
    img = frame if isinstance(frame, Image.Image) else Image.fromarray(frame)
    if path.lower().endswith((".jpg", ".jpeg")):
        img.save(path, quality=93, subsampling=0)
    else:
        img.save(path)
    return path


def _expand_patterns(items):
    """Windows cmd doesn't expand wildcards, so do it here; directories mean every image."""
    out = []
    for it in items:
        if os.path.isdir(it):
            for ext in ("*.png", "*.jpg", "*.jpeg"):
                out += sorted(glob.glob(os.path.join(it, ext)))
        elif any(ch in it for ch in "*?["):
            out += sorted(glob.glob(it))
        else:
            out.append(it)
    if not out:
        raise SystemExit("no pattern images matched %s" % " ".join(items))
    return out


def cmd_apply(args):
    corners = _fabric_quad(args)
    H, info = solve_homography(display_corners(args.w, args.h), corners)
    if info["max_residual_mm"] > 2.0:
        print("WARNING: corner fit residual %.2f mm — measure corners "
              "closer or check the sheet is flat" % info["max_residual_mm"])

    if args.canvas:   # explicit placement: legacy behaviour, image top-left at (x0, y1)
        arr, mpp, _, _ = load_pattern(args.pattern, args.dpi)
        canvas = tuple(float(t) for t in args.canvas.split(",")[:4])
        if len(canvas) != 4:
            raise SystemExit("bad --canvas: need x0,y0,x1,y1 in mm")
        out = warp_pattern_to_display(arr, H, mpp, canvas, (args.w, args.h))
        save_frame(out, args.out)
        print("output:             %s  (explicit canvas %s)" % (args.out, args.canvas))
        return

    frames, rep = render_tiles(args.pattern, corners, args.w, args.h, dpi=args.dpi,
                               rotate=args.rotate, margin=args.margin, single=True,
                               rulers=not args.no_rulers)
    save_frame(frames[0][0], args.out)
    edges = [np.hypot(*(corners[(i + 1) % 4] - corners[i])) for i in range(4)]
    print("pattern:            %s  (%s; content %.0f x %.0f mm at %.0f dpi%s)" %
          (args.pattern, rep["label"], rep["content_mm"][0], rep["content_mm"][1],
           MM_PER_INCH / rep["mpp"], ", rotated 90 deg" if rep["rot"] else ""))
    print("projected quad:     %.0f x %.0f mm (longest opposite edges); usable "
          "rectangle %.0f x %.0f mm (%.2f display px per mm)" %
          (max(edges[0], edges[2]), max(edges[1], edges[3]),
           rep["usable_mm"][0], rep["usable_mm"][1], rep["px_per_mm"]))
    print("corner fit:         max residual %.3f mm" % info["max_residual_mm"])
    print("output:             %s  (%dx%d — show full-screen at native res)" %
          (args.out, args.w, args.h))
    cx, cy = rep["clipped_mm"]
    if cx > 0 or cy > 0:
        print("WARNING: the piece does NOT fit the projected area — %.0f mm (width) and "
              "%.0f mm (height) are cut off. Use `keystone.py tile` instead." % (cx, cy))


def list_monitors():
    """[(x, y, w, h, primary)] in physical pixels. On Windows every display is listed (the
    process is made DPI-aware first, so 125%/150% scaling doesn't shrink the numbers);
    elsewhere just Tk's screen."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

        mons = []
        PROC = ctypes.WINFUNCTYPE(ctypes.c_int, wintypes.HMONITOR, wintypes.HDC,
                                  ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

        def _cb(hmon, hdc, rect, lp):
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
            r = mi.rcMonitor
            mons.append((r.left, r.top, r.right - r.left, r.bottom - r.top, bool(mi.dwFlags & 1)))
            return 1

        cb = PROC(_cb)                      # keep a reference while Windows calls it
        ctypes.windll.user32.EnumDisplayMonitors(0, 0, cb, 0)
        if mons:
            return mons
    import tkinter as tk
    r = tk.Tk()
    r.withdraw()
    w, h = r.winfo_screenwidth(), r.winfo_screenheight()
    r.destroy()
    return [(0, 0, w, h, True)]


STYLE_ORDER = ("classic", "bright", "worklight")


class Viewer:
    """The full-screen projector viewer, for keystone show and the app. Each frame fills the
    monitor exactly (no zoom, crop or transition). Keys: Right / Space / Down / PgDn next,
    Left / Backspace / Up / PgUp back, Home / End, B blank the light, L room light (classic
    -> bright -> worklight: frames made in the classic style are recoloured on the spot,
    frames.json beside them gives their scale), Esc / Q close.
    rect: (x, y, w, h) of the monitor. parent: a Tk window (the app) or None (a root of its
    own). status(text): where to say what is shown."""

    def __init__(self, files, rect, parent=None, style=None, status=None, on_close=None, grab=False):
        import json
        import tkinter as tk
        self.files, self.status, self.on_close = list(files), status or (lambda t: None), on_close
        self.x, self.y, self.w, self.h = rect
        meta = {}
        try:
            with open(os.path.join(os.path.dirname(self.files[0]), "frames.json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError, IndexError):
            pass
        self.base = meta.get("style", "classic")
        self.ppm = meta.get("px_per_mm")
        self.style = style if (style in STYLES and self.base == "classic" and self.ppm) else self.base
        self.i, self.blank = 0, False
        self.own_root = parent is None
        self.win = tk.Tk() if parent is None else tk.Toplevel(parent)
        if parent is not None:
            self.win.overrideredirect(True)
            self.win.attributes("-topmost", True)
        self.win.configure(bg="black", cursor="none")
        self.win.geometry("%dx%d+%d+%d" % (self.w, self.h, self.x, self.y))
        if parent is None:
            self.win.update_idletasks()
            self.win.attributes("-fullscreen", True)
        self.label = tk.Label(self.win, bg="black", bd=0, highlightthickness=0)
        self.label.pack(fill="both", expand=True)
        for k in ("<Right>", "<space>", "<Next>", "<Down>"):
            self.win.bind(k, lambda e: self.load(self.i + 1))
        for k in ("<Left>", "<BackSpace>", "<Prior>", "<Up>"):
            self.win.bind(k, lambda e: self.load(self.i - 1))
        self.win.bind("<Home>", lambda e: self.load(0))
        self.win.bind("<End>", lambda e: self.load(len(self.files) - 1))
        for k in ("b", "B"):
            self.win.bind(k, lambda e: self.toggle_blank())
        for k in ("l", "L"):
            self.win.bind(k, lambda e: self.next_style())
        for k in ("<Escape>", "q", "Q"):
            self.win.bind(k, lambda e: self.close())
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.load(0)
        self.win.update_idletasks()
        self.win.focus_force()
        if grab:
            try:
                self.win.grab_set()
            except Exception:
                pass

    def frame(self, n):
        """The picture for frame n as shown (PIL RGB, the monitor's size)."""
        im = Image.open(self.files[n % len(self.files)]).convert("RGB")
        if self.style != self.base and self.ppm:
            im = Image.fromarray(restyle(np.asarray(im), self.style, self.ppm))
        if im.size != (self.w, self.h):
            s_ = min(self.w / im.width, self.h / im.height)
            r = im.resize((max(1, int(round(im.width * s_))), max(1, int(round(im.height * s_)))), Image.LANCZOS)
            im = Image.new("RGB", (self.w, self.h))
            im.paste(r, ((self.w - r.width) // 2, (self.h - r.height) // 2))
        return im

    def load(self, n):
        from PIL import ImageTk
        self.i, self.blank = n % len(self.files), False
        photo = ImageTk.PhotoImage(self.frame(self.i))
        self.label.configure(image=photo)
        self.label.image = photo
        self.status("Showing %d/%d: %s (%s light). Right/Space = next, Left = back, B = blank, "
                    "L = room light, Esc = close." % (self.i + 1, len(self.files),
                                                     os.path.basename(self.files[self.i]), self.style))

    def toggle_blank(self):
        if self.blank:
            self.load(self.i)
            return
        self.blank = True
        self.label.configure(image="")
        self.label.image = None
        self.status("Screen blanked. Press B to bring the picture back.")

    def next_style(self):
        if self.base != "classic" or not self.ppm:
            self.status("These frames were made in the %s style: remake them in the classic style to "
                        "switch the room light here." % self.base)
            return
        self.style = STYLE_ORDER[(STYLE_ORDER.index(self.style) + 1) % len(STYLE_ORDER)]
        self.load(self.i)

    def close(self):
        try:
            self.win.grab_release()
        except Exception:
            pass
        self.win.destroy()
        self.status("Viewer closed.")
        if self.on_close:
            self.on_close()


def cmd_show(args):
    """Full-screen viewer for the projector: each frame fills the chosen monitor exactly
    (no zoom, crop, transition or cursor). Right/Space = next, Left/Backspace = back,
    Home = first, Esc/Q = quit."""
    mons = list_monitors()
    if args.list or not args.images:
        for i, (x, y, w, h, prim) in enumerate(mons):
            print("monitor %d: %d x %d at (%d, %d)%s" % (i, w, h, x, y, "  (primary)" if prim else ""))
        if not args.images:
            print("Calibrate + tile at the projector's W x H, then:  keystone.py show "
                  "--monitor N <frames folder or PNGs>")
            return
    if args.monitor is None:     # default: the first non-primary display (the projector)
        idx = next((i for i, m in enumerate(mons) if not m[4]), 0)
    else:
        idx = args.monitor
        if not 0 <= idx < len(mons):
            raise SystemExit("no monitor %d (have %d) - run show --list" % (idx, len(mons)))
    x, y, w, h, _ = mons[idx]
    files = _expand_patterns(args.images)
    sizes = {Image.open(f).size for f in files}
    if len(sizes) > 1:
        raise SystemExit("frames have different sizes %s - the calibration only holds if every "
                         "frame is the same W x H as the calibration sheet" % sorted(sizes))
    fw, fh = sizes.pop()
    if (fw, fh) != (w, h):
        print("NOTE: frames are %d x %d but monitor %d is %d x %d. They will be scaled to fit "
              "(fine if the calibration sheet was shown the same way), but for the sharpest "
              "lines calibrate and tile at %d x %d." % (fw, fh, idx, w, h, w, h))

    v = Viewer(files, (x, y, w, h), style=getattr(args, "style", None), status=print)
    if args.auto_close:
        v.win.after(int(args.auto_close * 1000), v.win.destroy)
    v.win.mainloop()


def cmd_matcal(args):
    """Calibrate on a cutting mat: a grid the size of a rectangle of the mat (--mat) is
    projected through four movable corners. Tab picks a corner, the arrow keys move it 1 px
    (Shift: 10), until every projected line lies on the mat's printed line; Enter saves the
    calibration (--out, for gauge / tile --calib), Esc leaves without saving."""
    import tkinter as tk
    mons = list_monitors()
    idx = args.monitor if args.monitor is not None else next((i for i, m in enumerate(mons) if not m[4]), 0)
    x, y, w, h, _ = mons[idx]
    if (args.w, args.h) != (w, h):
        print("NOTE: monitor %d is %d x %d; calibrating for %d x %d as asked." % (idx, w, h, args.w, args.h))
    W_, H_ = args.w, args.h
    mat = parse_mat(args.mat)
    metric = args.mat.strip().lower().endswith(("cm", "mm"))
    step = 10.0 if metric else MM_PER_INCH
    a = mat[0] / mat[1]
    bw = min(0.6 * W_, 0.6 * H_ * a)
    bh = bw / a
    pts = [[(W_ - bw) / 2, (H_ - bh) / 2], [(W_ + bw) / 2, (H_ - bh) / 2],
           [(W_ + bw) / 2, (H_ + bh) / 2], [(W_ - bw) / 2, (H_ + bh) / 2]]
    root = tk.Tk()
    root.configure(bg="black", cursor="none")
    root.geometry("%dx%d+%d+%d" % (w, h, x, y))
    root.update_idletasks()
    root.attributes("-fullscreen", True)
    cv = tk.Canvas(root, bg="black", highlightthickness=0)
    cv.pack(fill="both", expand=True)
    st = {"k": 0, "saved": False}

    def draw():
        cv.delete("all")
        Hf, _ = solve_homography(np.array([[0, 0], [mat[0], 0], [mat[0], mat[1]], [0, mat[1]]], float),
                                 np.array(pts, float))
        lines = []
        for t in np.arange(0, mat[0] + 0.01, step):
            lines.append(([t, 0], [t, mat[1]]))
        for t in np.arange(0, mat[1] + 0.01, step):
            lines.append(([0, t], [mat[0], t]))
        for a_, b_ in lines:
            q = apply_homography(Hf, np.array([a_, b_], float))
            cv.create_line(q[0][0], q[0][1], q[1][0], q[1][1], fill="#ffeb00", width=1)
        for i, (px, py) in enumerate(pts):
            r = 12 if i == st["k"] else 7
            cv.create_oval(px - r, py - r, px + r, py + r, outline="#ffeb00" if i == st["k"] else "#888888", width=3)
            cv.create_text(px + 16, py + 16, text=str(i + 1), fill="#ffeb00", font=("Segoe UI", 16, "bold"))
        cv.create_text(W_ / 2, 30, fill="#ffffff", font=("Segoe UI", 14),
                       text="Lay the projected grid on the mat's lines: Tab = next corner, arrows = move 1 px "
                            "(Shift: 10), Enter = save, Esc = cancel. Corner 1 = top left of the %s x %s rectangle."
                            % (("%.0f cm" % (mat[0] / 10)) if metric else ("%.0f in" % (mat[0] / MM_PER_INCH)),
                               ("%.0f cm" % (mat[1] / 10)) if metric else ("%.0f in" % (mat[1] / MM_PER_INCH))))

    def move(dx, dy, big):
        f = 10 if big else 1
        pts[st["k"]][0] += dx * f
        pts[st["k"]][1] += dy * f
        draw()

    def nxt(e=None):
        st["k"] = (st["k"] + 1) % 4
        draw()
        return "break"

    def save(e=None):
        q = mat_quad(pts, mat, W_, H_)
        ok, msg = quads_well_ordered(q, "mat calibration")
        if not ok:
            print(msg)
            return
        write_calib(args.out, q, W_, H_, "mat %s" % args.mat)
        st["saved"] = True
        root.destroy()

    for key, (dx, dy) in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, -1)), ("Down", (0, 1))):
        root.bind("<%s>" % key, lambda e, dx=dx, dy=dy: move(dx, dy, bool(e.state & 0x1)))
    root.bind("<Tab>", nxt)
    root.bind("<Return>", save)
    root.bind("<Escape>", lambda e: root.destroy())
    if args.auto_close:
        root.after(int(args.auto_close * 1000), save)
    draw()
    root.focus_force()
    root.mainloop()
    print("calibration saved: %s (use --calib %s with gauge and tile)" % (args.out, args.out)
          if st["saved"] else "not saved")


def _mirrored(path, tmpdir):
    """A left-right mirror image of a pattern PNG (same dpi), for the second piece of a pair
    cut from a single layer."""
    im = Image.open(path)
    dpi = im.info.get("dpi")
    out = os.path.join(tmpdir, os.path.splitext(os.path.basename(path))[0] + "_MIRRORED.png")
    im.transpose(Image.FLIP_LEFT_RIGHT).save(out, **({"dpi": dpi} if dpi else {}))
    return out


def cmd_tile(args):
    import json
    import tempfile
    corners = _fabric_quad(args)
    os.makedirs(args.out, exist_ok=True)
    ext = args.ext.lower().lstrip(".")
    total = 0
    paths = _expand_patterns(args.patterns)
    if getattr(args, "mirror", False):
        tmpdir = tempfile.mkdtemp()
        paths = [q for p_ in paths for q in (p_, _mirrored(p_, tmpdir))]
    rep = None
    for path in paths:
        frames, rep = render_tiles(path, corners, args.w, args.h, dpi=args.dpi,
                                   rotate=args.rotate, overlap=args.overlap, margin=args.margin,
                                   rulers=not args.no_rulers)
        frames = [(restyle(f, args.style, rep["px_per_mm"]), t) for f, t in frames]
        stem = os.path.splitext(os.path.basename(path))[0]
        for frame, t in frames:
            fn = os.path.join(args.out, ("%s_tile%dof%d.%s" % (stem, t["k"], t["n"], ext))
                              if t["n"] > 1 else "%s_frame.%s" % (stem, ext))
            save_frame(frame, fn)
        total += len(frames)
        print("%-34s %4.0f x %4.0f mm -> %d tile%s (%d x %d)%s" % (
            stem, rep["content_mm"][0], rep["content_mm"][1], len(frames),
            "" if len(frames) == 1 else "s", rep["nx"], rep["ny"],
            ", rotated 90 deg" if rep["rot"] else ""))
    if rep is not None:                           # the viewer recolours classic frames live (L)
        with open(os.path.join(args.out, "frames.json"), "w", encoding="utf-8") as f:
            json.dump({"style": args.style or "classic", "px_per_mm": rep["px_per_mm"],
                       "w": args.w, "h": args.h}, f)
    print("usable area per frame %.0f x %.0f mm%s; %d frames in %s" %
          (rep["usable_mm"][0], rep["usable_mm"][1],
           "" if args.no_rulers else " (inch rulers along the bottom and left)", total, args.out))
    print("Show each frame full-screen at native resolution. Multi-tile pieces: trace "
          "tile 1 and chalk its lettered + marks, slide the fabric so the next tile's "
          "marks sit on the chalk, trace, repeat.")


def cmd_gauge(args):
    corners = _fabric_quad(args)
    img, info = make_gauge_frame(corners, args.w, args.h, margin=args.margin)
    save_frame(img, args.out)
    W = corners[:, 0].max() - corners[:, 0].min()
    Hm = corners[:, 1].max() - corners[:, 1].min()
    print("gauge sheet:        %s  (%d x %d px; frame %.0f x %.0f mm on the floor = %.1f x "
          "%.1f in; %d x %d in box; max corner residual %.2f mm)"
          % (args.out, args.w, args.h, W, Hm, W / MM_PER_INCH, Hm / MM_PER_INCH,
             info["box_in"][0], info["box_in"][1], info["max_residual_mm"]))
    print("Show it full-screen. Yardstick on the BOTTOM ruler: raise/lower the projector "
          "until 36 in is true. LEFT ruler must agree; TOP must match BOTTOM. Then tile "
          "with the same --w --h and --span.")


def cmd_verify(args):
    corners = _fabric_quad(args)
    H, info = solve_homography(display_corners(args.w, args.h), corners)
    canvas = _canvas_from_corners(corners, margin=60)
    art = _render_surface_art(canvas, dpi=60, drawfn=draw_verify_art)
    mpp = MM_PER_INCH / 60
    out = warp_pattern_to_display(art, H, mpp, canvas, (args.w, args.h))
    Image.fromarray(out).save(args.out)
    print("verify sheet:       %s  (square x %.0f..%d mm, y %.0f..%d mm; "
          "max corner residual %.2f mm)"
          % (args.out, canvas[0], canvas[2], canvas[1], canvas[3],
             info["max_residual_mm"]))


def draw_scale_art(ax, size_in):
    """A (size_in x size_in)-inch reference square with INCH rulers on the
    bottom (X) and left (Y) axes, in surface mm. Minor tick every inch,
    major tick + label every 6 inches, a light 6-inch grid, a yellow
    diagonal, and a caption. Used to verify the projector setup is 1:1
    true scale with a yardstick."""
    inch = MM_PER_INCH
    sq = size_in * inch
    # centre the square in the current data window (the canvas)
    xmin, xmax = ax.get_xlim()
    ymin, ymax = ax.get_ylim()
    ox = (xmin + xmax) / 2.0 - sq / 2.0
    oy = (ymin + ymax) / 2.0 - sq / 2.0
    # outer square
    ax.add_patch(plt.Rectangle((ox, oy), sq, sq, fill=False,
                               edgecolor="white", lw=4))
    n = int(size_in)  # whole inches to rule (size_in may be a scaled float)
    # light grid every 6 inches
    for k in range(0, n + 1, 6):
        v = k * inch
        ax.plot([ox + v, ox + v], [oy, oy + sq], color=(0.35, 0.35, 0.35),
                lw=1)
        ax.plot([ox, ox + sq], [oy + v, oy + v], color=(0.35, 0.35, 0.35),
                lw=1)
    # inch rulers on the bottom (X) and left (Y) axes
    major = sq / 6.0
    minor = sq / 36.0
    for k in range(0, n + 1):
        v = k * inch
        ln = major if (k % 6 == 0) else minor
        ax.plot([ox + v, ox + v], [oy, oy + ln], color="white", lw=2)
        ax.plot([ox, ox + ln], [oy + v, oy + v], color="white", lw=2)
        if k % 6 == 0:
            ax.text(ox + v, oy - 0.035 * sq, "%d\"" % k, color="white",
                    fontsize=max(10, int(sq / 14)), ha="center", va="top")
            ax.text(ox - 0.035 * sq, oy + v, "%d\"" % k, color="white",
                    fontsize=max(10, int(sq / 14)), ha="right", va="center")
    # yellow diagonal (a 1:1 square's diagonal is a handy extra check)
    ax.plot([ox, ox + sq], [oy, oy + sq], color="yellow", lw=2)
    ax.text(ox + sq / 2, oy + sq + 0.05 * sq,
            "REFERENCE — %d\" x %d\"  (%.1f mm per side)  |  "
            "every short tick = 1 in (25.4 mm); verify with a yardstick"
            % (size_in, size_in, size_in * inch),
            color="white", fontsize=max(12, int(sq / 12)), ha="center",
            va="bottom")


def cmd_scale(args):
    corners = _fabric_quad(args)
    H, info = solve_homography(display_corners(args.w, args.h), corners)
    canvas = _canvas_from_corners(corners, margin=60)
    cw = canvas[2] - canvas[0]
    ch = canvas[3] - canvas[1]
    side = args.size * MM_PER_INCH
    scalef = min(1.0, min(cw, ch) / side)
    if scalef < 1.0:
        print("WARNING: canvas is smaller than the %d\" reference — it will "
              "render at %.1f\" on a side (move the projector back, or use "
              "--size) to keep it a true yardstick check"
              % (args.size, args.size * scalef))
    art = _render_surface_art(canvas, dpi=60,
                              drawfn=lambda ax: draw_scale_art(ax,
                                                              args.size * scalef))
    mpp = MM_PER_INCH / 60
    out = warp_pattern_to_display(art, H, mpp, canvas, (args.w, args.h))
    Image.fromarray(out).save(args.out)
    print("scale sheet:        %s  (%d\" x %d\" reference = %.1f mm per side; "
          "canvas %.0f x %.0f mm; max corner residual %.2f mm)"
          % (args.out, args.size, args.size, side, cw, ch,
             info["max_residual_mm"]))


# ----------------------------------------------------------------------------
# headless self-test: synthetic projector transform + round-trip
# ----------------------------------------------------------------------------

def cmd_selftest(args):
    outdir = args.out
    os.makedirs(outdir, exist_ok=True)
    W, H = 1920, 1080
    display = display_corners(W, H)
    quad = np.array([[220.0, 1420.0], [1560.0, 1330.0],
                     [1780.0, 140.0], [160.0, 260.0]])

    # 0) sides+diagonal reconstruction: recover the quad from its 5 lengths
    #    (all 6 pairwise distances must match the original).
    def _dists(P):
        # order: (0,1),(0,2),(0,3),(1,2),(1,3),(2,3)
        return [float(np.linalg.norm(P[i] - P[j]))
                for i in range(4) for j in range(i + 1, 4)]
    #        [0]=s12 [1]=d13 [2]=s41 [3]=s23 [4]=d24(unused) [5]=s34
    dq = _dists(quad)
    rec = reconstruct_quad(dq[0], dq[3], dq[5], dq[2], dq[1])
    max_ddiff = float(max(abs(a - b) for a, b in zip(_dists(quad), _dists(rec))))
    reconstruct_ok = max_ddiff < 1e-6

    # 1) math check: recover a known homography from 4 generated points,
    #    compared by where they actually MAP a grid (mm), not matrix entries.
    T, _ = solve_homography(display, quad)  # the "projector"
    probe = np.array([[123.0, 456.0], [900.0, 540.0], [1801.0, 22.0],
                      [64.0, 1000.0]])
    gen = apply_homography(T, probe)
    Trec, _ = solve_homography(probe, gen)
    gU, gV = np.meshgrid(np.linspace(0, W, 20), np.linspace(0, H, 20))
    ref = np.stack([gU.ravel(), gV.ravel()], axis=1)
    map_err = float(np.max(np.abs(apply_homography(Trec, ref) -
                                  apply_homography(T, ref))))
    # a solver bug would show up at mm scale; float noise is ~um scale
    math_ok = map_err < 1e-4

    # 2) round-trip: render a true-scale pattern, warp it for the display,
    #    "project" it through the synthetic transform, compare to ground truth.
    canvas = (300.0, 300.0, 1100.0, 800.0)  # mm x0,y0,x1,y1
    dpi = 100.0
    mpp = MM_PER_INCH / dpi

    def draw_pat(ax):
        ax.add_patch(plt.Rectangle((500, 500), 300, 200, facecolor="white",
                                   edgecolor="white"))
        ax.add_patch(plt.Rectangle((500, 660), 40, 40, facecolor="blue",
                                   edgecolor="blue"))  # asymmetric marker
        ax.add_patch(plt.Circle((900, 550), 60, fill=False,
                                edgecolor="yellow", lw=4))
        ax.plot([500, 800], [500, 700], color="red", lw=4)

    import io
    x0, y0, x1, y1 = canvas
    fig, ax = plt.subplots(figsize=((x1 - x0) / MM_PER_INCH,
                                    (y1 - y0) / MM_PER_INCH), dpi=dpi)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    draw_pat(ax)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="black")
    plt.close(fig)
    buf.seek(0)
    pattern = np.asarray(Image.open(buf).convert("RGB"))
    pw_px = int((x1 - x0) / mpp)
    ph_px = int((y1 - y0) / mpp)
    if pattern.shape[1] != pw_px or pattern.shape[0] != ph_px:
        pattern = np.array(Image.fromarray(pattern).resize((pw_px, ph_px)))

    # our tool: warp pattern -> display frame
    frame = warp_pattern_to_display(pattern, T, mpp, canvas, (W, H))
    fimg = Image.fromarray(frame)
    fimg.save(os.path.join(outdir, "selftest_display_frame.png"))

    # simulate the projector onto fabric: surface grid, step 1 mm
    sx0, sx1, sy0, sy1 = 200.0, 1900.0, 100.0, 1500.0
    sx = np.arange(sx0, sx1, 1.0)
    sy = np.arange(sy0, sy1, 1.0)
    SX, SY = np.meshgrid(sx, sy)
    # ground truth: pattern content at true surface position
    truth = sample_bilinear(
        np.asarray(Image.fromarray(pattern).convert("L"), dtype=np.float64),
        (SX - x0) / mpp, (y1 - SY) / mpp)
    # fabricated: display frame through the projector transform (inverse pull)
    Tin = np.linalg.inv(T)
    dU = (Tin[0, 0] * SX + Tin[0, 1] * SY + Tin[0, 2]) / \
         (Tin[2, 0] * SX + Tin[2, 1] * SY + Tin[2, 2])
    dV = (Tin[1, 0] * SX + Tin[1, 1] * SY + Tin[1, 2]) / \
         (Tin[2, 0] * SX + Tin[2, 1] * SY + Tin[2, 2])
    fab = sample_bilinear(np.asarray(fimg.convert("L"), dtype=np.float64),
                          dU, dV)

    Image.fromarray(np.stack([truth] * 3, axis=-1).astype(np.uint8)) \
        .save(os.path.join(outdir, "selftest_truth.png"))
    Image.fromarray(np.stack([fab] * 3, axis=-1).astype(np.uint8)) \
        .save(os.path.join(outdir, "selftest_fabric.png"))

    mean_err = float(np.mean(np.abs(fab - truth)))

    # geometry checks in surface-grid coords (grid is 1 px = 1 mm; col c ->
    # surface x = 200+c, row r -> surface y = 100+r). The white rectangle
    # occupies surface x 500..800, y 500..700 -> cols 300..600, rows 400..600.
    # (Scans stay inside the rectangle's own span so the yellow circle at
    #  x~=840..960 can't trip them.)
    def bright_run(slice1d, start):
        idx = np.where(slice1d > 128)[0]
        return (int(start + idx[0]), int(start + idx[-1])) if len(idx) else (-1, -1)

    row_m = int(np.argmin(np.abs(sy - 600.0)))  # y=600
    l1, r1 = bright_run(fab[row_m, 295:615], 295)
    left_ok = abs(l1 - 300) <= 2
    right_ok = abs(r1 - 600) <= 2

    col_m = 400  # x=600 (sx=200+c)
    t1, b1 = bright_run(fab[395:615, col_m], 395)
    top_ok = abs(b1 - 600) <= 2   # top edge of rectangle: y=700 -> row 600
    bot_ok = abs(t1 - 400) <= 2   # bottom edge: y=500 -> row 400

    # mirror guard: asymmetric blue marker (dark in L) sits at surface
    # x 500..540, y 660..700 -> cols 300..340, rows 560..600; a mirrored
    # pattern would put it at cols 460..500 instead.
    mark_dark = float(fab[570:590, 305:335].mean()) < 120
    mark_bright_elsewhere = float(fab[570:590, 465:495].mean()) > 120
    marker_ok = mark_dark and mark_bright_elsewhere

    # 3) --sides handedness: the reconstructed quad must not mirror the pattern. Pattern
    #    "right" (+x) and "up" (+y) mapped into display px must keep the corners-mode
    #    orientation (right->right, up->up the frame), i.e. a negative display cross product.
    def handed(qd):
        Hi = np.linalg.inv(solve_homography(display, qd)[0])
        c = np.asarray(qd).mean(axis=0)
        p0, px_, py_ = apply_homography(Hi, [c, c + [100, 0], c + [0, 100]])
        ex, ey = px_ - p0, py_ - p0
        return ex[0] * ey[1] - ex[1] * ey[0] < 0
    sides_ok = handed(quad) and handed(rec)

    # 4) fit rectangle sits inside the projected quad
    small = quad * 0.45 + 100.0                       # ~ 730 x 580 mm projection
    fr_ = fit_rect(small, margin=15.0)
    sgn = 1.0 if signed_area(small) > 0 else -1.0
    fit_ok = all(_inside_convex(small, (x, y), sgn) for x in (fr_[0], fr_[2])
                 for y in (fr_[1], fr_[3]))
    fit_area = (fr_[2] - fr_[0]) * (fr_[3] - fr_[1]) / abs(signed_area(small))

    # 5) tile round-trip: a 1000 x 800 mm pattern (content box marked inside a padded PNG)
    #    tiled for the small projection; every tile, "projected" through the synthetic
    #    projector, must reproduce its source window, and the windows must cover it all.
    from PIL import PngImagePlugin
    ppm = dpi / MM_PER_INCH
    cw_px, ch_px, padp = int(1000 * ppm), int(800 * ppm), 120
    yy, xx = np.mgrid[0:ch_px, 0:cw_px]
    chk = ((xx // int(37 * ppm) + yy // int(53 * ppm)) % 2 * 255).astype(np.uint8)
    chk[: int(60 * ppm), : int(90 * ppm)] = 128        # asymmetric marker, top-left
    big = np.zeros((ch_px + 2 * padp, cw_px + 2 * padp), np.uint8)
    big[padp:padp + ch_px, padp:padp + cw_px] = chk
    meta = PngImagePlugin.PngInfo()
    meta.add_text("pattern:content_px", "%d,%d,%d,%d" % (padp, padp, padp + cw_px, padp + ch_px))
    tpath = os.path.join(outdir, "selftest_tile_src.png")
    Image.fromarray(np.stack([big] * 3, -1)).save(tpath, dpi=(dpi, dpi), pnginfo=meta)
    frames, rep = render_tiles(tpath, small, W, H, rotate="0", overlays=False)
    Ts, _ = solve_homography(display, small)
    Tsi = np.linalg.inv(Ts)
    tile_err, cover_x, cover_y = 0.0, [], []
    for frame, t in frames:
        c = t["canvas"]
        gx = np.arange(c[0] + 3, c[2] - 3, 1.0)
        gy = np.arange(c[1] + 3, c[3] - 3, 1.0)
        GX, GY = np.meshgrid(gx, gy)
        den = Tsi[2, 0] * GX + Tsi[2, 1] * GY + Tsi[2, 2]
        dU = (Tsi[0, 0] * GX + Tsi[0, 1] * GY + Tsi[0, 2]) / den
        dV = (Tsi[1, 0] * GX + Tsi[1, 1] * GY + Tsi[1, 2]) / den
        seen = sample_bilinear(frame[..., 0].astype(float), dU, dV)
        sx_mm = t["src_mm"][0] + (GX - c[0])
        sy_mm = t["src_mm"][1] + (c[3] - GY)
        want = sample_bilinear(chk.astype(float), sx_mm * ppm, sy_mm * ppm)
        tile_err = max(tile_err, float(np.mean(np.abs(seen - want))))
        cover_x.append(t["src_mm"][0::2])
        cover_y.append(t["src_mm"][1::2])
    covered = (min(a for a, _ in cover_x) <= 0.5 and max(b for _, b in cover_x) >= 999.5
               and min(a for a, _ in cover_y) <= 0.5 and max(b for _, b in cover_y) >= 799.5)
    tiled_ok = len(frames) > 1 and tile_err < 8.0 and covered

    # 6) a --dpi that disagrees with the PNG's own dpi must refuse, not rescale
    try:
        load_pattern(tpath, dpi=150)
        dpi_guard = False
    except SystemExit:
        dpi_guard = True

    # 7) --span (level projector, yardstick workflow): the frame is exactly W x H, the
    #    rulers' 0 and 36 in ticks are 914.4 mm apart on the floor, tick pixels are lit
    #    and the gap between ticks is dark; handedness as for --corners; a pattern tiled
    #    with --span reproduces its window through the (pure scale) projector.
    qs = span_quad(1200.0, W, H)
    Hs, _ = solve_homography(display, qs)
    Hsi = np.linalg.inv(Hs)
    rimg = Image.new("RGB", (W, H), (0, 0, 0))
    rrect = fit_rect(qs, 15.0)
    draw_inch_rulers(rimg, Hs, rrect, edges=("bottom", "left"))
    o = np.array([rrect[0] + RULER_BAND, rrect[1] + RULER_BAND])
    marks = inch_ruler_marks(o, (1, 0), (0, -1), rrect[2] - o[0])
    p0, p36 = apply_homography(Hsi, [marks[0][1], marks[36][1]])
    px_per_mm_d = (W - 1) / 1200.0
    span_geom_ok = (rimg.size == (W, H) and
                    abs(np.hypot(*(p36 - p0)) - 36 * MM_PER_INCH * px_per_mm_d) < 0.05)
    rarr = np.asarray(rimg)
    lit = lambda q: rarr[int(round(q[1])), int(round(q[0]))].max() > 200
    mid = lambda k: apply_homography(Hsi, [(marks[k][1] + marks[k][2]) / 2])[0]
    gap = apply_homography(Hsi, [marks[5][1] + np.array([MM_PER_INCH / 2, -4.0])])[0]
    span_px_ok = lit(mid(0)) and lit(mid(36)) and lit(mid(12)) and not lit(gap)
    span_hand_ok = handed(qs)
    sframes, srep = render_tiles(tpath, qs, W, H, rotate="0", overlays=False)
    Hs_i = np.linalg.inv(Hs)
    span_tile_err = 0.0
    for frame, t in sframes:
        c = t["canvas"]
        gx = np.arange(c[0] + 3, c[2] - 3, 1.0)
        gy = np.arange(c[1] + 3, c[3] - 3, 1.0)
        GX, GY = np.meshgrid(gx, gy)
        den = Hs_i[2, 0] * GX + Hs_i[2, 1] * GY + Hs_i[2, 2]
        dU = (Hs_i[0, 0] * GX + Hs_i[0, 1] * GY + Hs_i[0, 2]) / den
        dV = (Hs_i[1, 0] * GX + Hs_i[1, 1] * GY + Hs_i[1, 2]) / den
        seen = sample_bilinear(frame[..., 0].astype(float), dU, dV)
        want = sample_bilinear(chk.astype(float), (t["src_mm"][0] + (GX - c[0])) * ppm,
                               (t["src_mm"][1] + (c[3] - GY)) * ppm)
        span_tile_err = max(span_tile_err, float(np.mean(np.abs(seen - want))))
    span_tile_ok = span_tile_err < 8.0 and srep["usable_mm"][0] < 1200 - 2 * 15 - RULER_BAND + 1e-6
    try:
        _parse_span("1200x600", W, H)          # 11% off 16:9 -> warns, still returns a quad
        span_parse_ok = _parse_span("1200x675", W, H)[0][1] == 675.0
    except SystemExit:
        span_parse_ok = False

    checks = {
        "--span: %dx%d frame, 0-36 in ruler ticks %.1f px apart (true: %.1f), ticks lit, gaps dark"
        % (W, H, float(np.hypot(*(p36 - p0))), 36 * MM_PER_INCH * px_per_mm_d):
            span_geom_ok and span_px_ok,
        "--span keeps handedness and tiles reproduce their windows (mean err %.2f/255 < 8)"
        % span_tile_err: span_hand_ok and span_tile_ok,
        "--span WIDTHxHEIGHT parses (and warns when off the display aspect)": span_parse_ok,
        "--sides calibration keeps handedness (pattern not mirrored)": sides_ok,
        "fit_rect inside the projected quad (uses %.0f%% of it)" % (100 * fit_area):
            fit_ok and fit_area > 0.6,
        "tile: %d tiles reproduce their windows (mean err %.2f/255 < 8) and cover the "
        "1000x800 mm piece" % (len(frames), tile_err): tiled_ok,
        "--dpi that disagrees with the PNG is refused": dpi_guard,
        "reconstruct_quad recovers the quad from 5 lengths "
        "(max edge diff %.2e mm)" % max_ddiff: reconstruct_ok,
        "homography recovery maps a 20x20 grid < 0.0001 mm apart (got %.2e mm)"
        % map_err: math_ok,
        "round-trip mean |fab - truth| < 6/255 (got %.2f)" % mean_err:
            mean_err < 6.0,
        "left edge x=500mm within 2mm (got col %d)" % l1: left_ok,
        "right edge x=800mm within 2mm (got col %d)" % r1: right_ok,
        "top edge y=700mm within 2mm (got row %d)" % b1: top_ok,
        "bottom edge y=500mm within 2mm (got row %d)" % t1: bot_ok,
        "asymmetric marker not mirrored": marker_ok,
    }
    # IMPROVEMENTS.md, 13: calibration on a cutting mat, calibration files, the viewer's
    # room-light switch, mirrored frames
    import json
    import tempfile
    import types
    Wd, Hd = 1920, 1080
    truth = np.array([[-35.0, 12.0], [1180.0, -20.0], [1215.0, 690.0], [-10.0, 655.0]])   # a tilted light
    Ht, _ = solve_homography(np.array(display_corners(Wd, Hd), float), truth)
    Hinv = np.linalg.inv(Ht)
    a0, b0, mw, mh = 140.0, 95.0, 24 * MM_PER_INCH, 18 * MM_PER_INCH                       # where the mat lies
    nudged = apply_homography(Hinv, np.array([[a0, b0], [a0 + mw, b0], [a0 + mw, b0 + mh], [a0, b0 + mh]]))
    # the mat's grid is read from its top left (y toward you); the quad comes back in the
    # floor frame (y away), its origin the mat rectangle's bottom left corner
    got = mat_quad(nudged, parse_mat("24x18in"), Wd, Hd)
    mat_err = float(np.abs(got - np.c_[truth[:, 0] - a0, (b0 + mh) - truth[:, 1]]).max())
    got = got + [a0, b0]
    tmpd = tempfile.mkdtemp()
    cf = os.path.join(tmpd, "calib.json")
    write_calib(cf, got - [a0, b0], Wd, Hd, "mat 24x18in")
    via = _fabric_quad(types.SimpleNamespace(calib=cf, span=None, corners=None, sides=None, w=Wd, h=Hd))
    wrong_size = False
    try:
        read_calib(cf, 1280, 720)
    except SystemExit:
        wrong_size = True
    checks["a grid laid on a 24 x 18 in cutting mat gives the projector's quad (max %.3f mm off)" % mat_err] = \
        mat_err < 0.5
    checks["the calibration file reads back through --calib, and refuses another display size"] = \
        bool(np.allclose(via, got - [a0, b0], atol=0.01) and wrong_size)
    # corners measured with y toward you (corner 1 at 0,0: the app's own example) are the
    # same floor as with y away: the picture must not come out mirror-imaged
    same_way = True
    for spec in ("0,0 1200,0 1200,675 0,675", "0,675 1200,675 1200,0 0,0"):
        q_ = _fabric_quad(types.SimpleNamespace(calib=None, span=None, corners=spec, sides=None, w=Wd, h=Hd))
        H_, _ = solve_homography(np.array(display_corners(Wd, Hd), float), q_)
        tl, bl = apply_homography(H_, [[0, 0], [0, Hd]])
        same_way &= bool(signed_area(q_) < 0 and tl[1] > bl[1])      # the display's top lands farther away
    checks["--corners measured with y toward you or away project the same way round as --span (no mirror "
           "image)"] = same_way
    # the viewer recolours a classic frame for the room light (no window needed for this)
    fr_ = np.zeros((120, 160, 3), np.uint8)
    fr_[20:100, 30:130] = 255
    fr_[59:61, 40:120] = 0                    # a 2 px line drawn on the piece
    fpath = os.path.join(tmpd, "f_frame.png")
    Image.fromarray(fr_).save(fpath)
    with open(os.path.join(tmpd, "frames.json"), "w") as f:
        json.dump({"style": "classic", "px_per_mm": 1.0}, f)
    v = Viewer.__new__(Viewer)
    v.files, v.w, v.h, v.base, v.ppm, v.style = [fpath], 160, 120, "classic", 1.0, "bright"
    bright = np.asarray(v.frame(0))
    v.style = "classic"
    plain = np.asarray(v.frame(0))
    checks["the viewer's L key: a classic frame shown in the bright-room style (yellow lines on black)"] = \
        bool(plain[50, 80].sum() > 600 and bright[50, 80].sum() < 60 and bright[60, 80][0] > 200 and bright[60, 80][2] < 60)
    # tile --mirror: a mirrored copy of every piece, and frames.json for the viewer
    pat = os.path.join(tmpd, "piece.png")
    pim = Image.new("RGB", (400, 300), "black")
    ImageDraw.Draw(pim).polygon([(40, 40), (360, 40), (360, 260), (100, 260)], fill="white")
    pim.save(pat, dpi=(100, 100))
    outd = os.path.join(tmpd, "frames")
    import contextlib
    import io
    with contextlib.redirect_stdout(io.StringIO()):
        cmd_tile(types.SimpleNamespace(patterns=[pat], calib=cf, span=None, corners=None, sides=None, w=Wd, h=Hd,
                                       dpi=None, rotate="0", overlap=40.0, margin=15.0, no_rulers=False, ext="png",
                                       style="classic", mirror=True, out=outd))
    made = sorted(os.listdir(outd))
    checks["tile --mirror: each piece and its mirror image, plus frames.json for the viewer (%s)" % ", ".join(made)] = \
        "piece_frame.png" in made and "piece_MIRRORED_frame.png" in made and "frames.json" in made
    for name, okk in checks.items():
        print("  [%s] %s" % ("PASS" if okk else "FAIL", name))
    ok_all = all(checks.values())
    print("HEADLESS %s" % ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("calibrate")
    pc.add_argument("w", type=int)
    pc.add_argument("h", type=int)
    pc.add_argument("--out", default="calib.png")
    pc.set_defaults(fn=cmd_calibrate)

    def calib_args(p):
        """The three ways to describe the light on the floor + the display size."""
        p.add_argument("--span",
                       help='projected frame WIDTH in mm for a LEVEL projector ("1200"), or '
                            'WIDTHxHEIGHT ("1200x675") if you measured both. Set the height of '
                            "the projector so the gauge sheet's rulers read true.")
        p.add_argument("--corners",
                       help='4 fabric corners "x1,y1 x2,y2 x3,y3 x4,y4" in mm '
                            "(1 top-left, 2 top-right, 3 bottom-right, "
                            "4 bottom-left), from a fixed origin")
        p.add_argument("--sides",
                       help='5 tape-measured lengths "s12 s23 s34 s41 d13" in mm '
                            "(the 4 sides in 1->2->3->4 order + the 1->3 "
                            "diagonal) — solves the keystone of a tilted projector")
        p.add_argument("--calib", help="a calibration file from matcal (or the app)")
        p.add_argument("--w", type=int, required=True, help="projector width in px")
        p.add_argument("--h", type=int, required=True, help="projector height in px")

    pa = sub.add_parser("apply", help="warp ONE pattern into one full frame")
    calib_args(pa)
    pa.add_argument("--pattern", required=True)
    pa.add_argument("--dpi", type=float, default=None,
                    help="dpi the pattern was rendered at (default: read from the PNG, "
                         "else 100); an explicit value that disagrees with the PNG errors")
    pa.add_argument("--rotate", choices=("auto", "0", "90"), default="auto",
                    help="turn the pattern 90 deg if it fits better (default auto)")
    pa.add_argument("--margin", type=float, default=15.0,
                    help="keep this many mm clear of the projected edge")
    pa.add_argument("--no-rulers", action="store_true", help="no inch rulers on the frame")
    pa.add_argument("--canvas", help="explicit x0,y0,x1,y1 mm placement (legacy; no fit check)")
    pa.add_argument("--out", default="out.png", help="output image (.png or .jpg)")
    pa.set_defaults(fn=cmd_apply)

    ptl = sub.add_parser("tile", help="split patterns into projector-sized frames with "
                                      "lettered registration marks and inch rulers")
    ptl.add_argument("patterns", nargs="+",
                     help="pattern PNGs, wildcards (expanded here, also on Windows) or folders")
    calib_args(ptl)
    ptl.add_argument("--dpi", type=float, default=None)
    ptl.add_argument("--rotate", choices=("auto", "0", "90"), default="auto")
    ptl.add_argument("--overlap", type=float, default=40.0, help="tile overlap mm")
    ptl.add_argument("--margin", type=float, default=15.0)
    ptl.add_argument("--no-rulers", action="store_true", help="no inch rulers on the frames")
    ptl.add_argument("--ext", default="png", choices=("png", "jpg"), help="frame file type")
    ptl.add_argument("--style", default="classic", choices=list(STYLES),
                     help="; ".join("%s = %s" % (k, v[0]) for k, v in STYLES.items()))
    ptl.add_argument("--mirror", action="store_true",
                     help="also a mirror image of every piece (the second of a pair cut from a single "
                          "layer; its words read backwards)")
    ptl.add_argument("--out", default="frames", help="output folder")
    ptl.set_defaults(fn=cmd_tile)

    pg = sub.add_parser("gauge", help="full-frame yardstick gauge: inch rulers on all four "
                                       "edges + a 36 in square (set the projector height with it)")
    calib_args(pg)
    pg.add_argument("--margin", type=float, default=15.0)
    pg.add_argument("--out", default="gauge.png", help="output image (.png or .jpg)")
    pg.set_defaults(fn=cmd_gauge)

    psh = sub.add_parser("show", help="full-screen frame viewer for the projector (arrow keys)")
    psh.add_argument("images", nargs="*", help="frame PNGs, wildcards or folders")
    psh.add_argument("--monitor", type=int, default=None,
                     help="display index from --list (default: first non-primary display)")
    psh.add_argument("--list", action="store_true", help="list displays and their resolutions")
    psh.add_argument("--style", choices=list(STYLES), help="room light to start with (L switches it)")
    psh.add_argument("--auto_close", type=float, default=0.0, help=argparse.SUPPRESS)
    psh.set_defaults(fn=cmd_show)

    pm = sub.add_parser("matcal", help="calibrate by laying a projected grid on a cutting mat")
    pm.add_argument("w", type=int, help="projector width in px")
    pm.add_argument("h", type=int, help="projector height in px")
    pm.add_argument("--mat", default="24x18in", help="the mat rectangle to line up: 24x18in, 60x45cm")
    pm.add_argument("--monitor", type=int, default=None)
    pm.add_argument("--out", default="calib.json")
    pm.add_argument("--auto_close", type=float, default=0.0, help=argparse.SUPPRESS)
    pm.set_defaults(fn=cmd_matcal)

    pv = sub.add_parser("verify", help="200 mm square + D100 circle scale-test sheet")
    calib_args(pv)
    pv.add_argument("--out", default="verify.png")
    pv.set_defaults(fn=cmd_verify)

    pscale = sub.add_parser("scale", help="(older) inch-ruled reference square; prefer gauge")
    calib_args(pscale)
    pscale.add_argument("--size", type=float, default=36.0,
                        help="reference square side in inches (default 36)")
    pscale.add_argument("--out", default="scale.png")
    pscale.set_defaults(fn=cmd_scale)

    ps = sub.add_parser("selftest")
    ps.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "out"))
    ps.set_defaults(fn=cmd_selftest)

    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main() or 0)
