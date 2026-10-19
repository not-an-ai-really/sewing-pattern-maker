#!/usr/bin/env python3
"""
pattern_tool.py — parametric sewing pattern generator (skirt set + vest set).

Drafts a standard 4-way skirt block (front / back) + a double-fold waistband, and a
zip-front vest with stand-up collar + patch pockets, in millimetres; renders them
true-scale to PNG (and SVG for the skirt) at a fixed dpi, ready for `keystone.py apply`:

    python pattern_tool.py make-skirt --waist 700 --hip 950 --length 600 \
        --part both --dpi 100 --out out/skirt.png
    python pattern_tool.py make-waistband --waist 700 --out out/waistband.png
    python pattern_tool.py make-vest --group back|fronts|pockets|all \
        --pocket_w 165 --pocket_h 180 --pocket_top 240 --pocket_inset 45
    python pattern_tool.py make-collar --neck_half 210 --collar_stand 35

Every render is drawn inside the 36" x 36" inch-gauge field (X ruler along the visual
bottom, Y ruler along the visual left edge), so a yardstick check can be done on fabric
without projecting a separate scale sheet.

Construction (classic home-drafting 4-point block):
  * W4 = waist/4 + ease/4          (per quarter, both pieces)
  * front hip quarter  = hip*0.48/4 + ease*0.48/4
  * back  hip quarter  = hip*0.52/4 + ease*0.52/4
  * side seam: straight from waist point to hip point at y = hip_line
    (default 200 mm); below the hip line: vertical (straight skirt) or a
    straight flare to hem_width = hip quarter + --flare (A-line).
  * seam allowance added: top, bottom, side (horizontal offset of the sloped
    side seam — sub-mm error for normal slopes), left = centre-front fold.
  * grain line vertical, notches at waist + hip side points, 10 mm waist
    ruler, size labels. All on WHITE pieces on a BLACK ground (projection
    friendly), reference lines dashed grey.

    python pattern_tool.py selftest    -> HEADLESS PASS/FAIL
"""
import argparse
import io
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

MM_PER_INCH = 25.4

# Every pattern image is drawn inside an inch-gauge field so a yardstick check can be done
# straight on fabric: at least GAUGE_MM per axis, white inch rulers along the visual bottom
# (X) and left (Y) edges. Ruler content lives in reserved edge bands; measurement gates read
# only inside piece windows, so ticks never contaminate a gate.
GAUGE_IN = 36.0
GAUGE_MM = GAUGE_IN * MM_PER_INCH          # 914.4 mm
RULER_BAND = 45.0                          # reserved edge band for ticks + labels (mm)
TICK_MINOR = 14.0                          # tick length at every inch
TICK_MAJOR = 24.0                          # tick length at every 6 inches
MARGIN_TOP = 30.0                          # visual clearance above content
LABEL_ROOM = 40.0                          # visual clearance below content (labels live here)


def gauge_canvas(minx, maxx, miny, maxy, invert_y=False):
    """Data bounds for a canvas at least GAUGE_MM per axis with the content bbox inside the
    inner area clear of the ruler bands. Returns (x0, vtop, x1, vbottom, shift_x, shift_y),
    where vtop/vbottom are the data values at image row 0 / last row."""
    need_w = maxx - minx
    need_h = maxy - miny
    x0 = 0.0
    x1 = max(GAUGE_MM, need_w + RULER_BAND + MARGIN_TOP)
    shift_x = RULER_BAND + MARGIN_TOP - minx
    h = max(GAUGE_MM, need_h + RULER_BAND + MARGIN_TOP + LABEL_ROOM)
    if invert_y:
        vtop, vbottom = 0.0, h
        shift_y = RULER_BAND + MARGIN_TOP - miny
    else:
        vtop, vbottom = h, 0.0
        shift_y = (h - RULER_BAND - MARGIN_TOP) - maxy
    return x0, vtop, x1, vbottom, shift_x, shift_y


def draw_inch_rulers(ax, dpi=100.0, grid=True):
    """X ruler along the visual bottom edge and Y ruler along the visual left edge of the
    current data window: minor tick every inch, major tick + label every 6 inches, light grey
    6-inch grid (grid=False: ticks only). Grey stays below the gates' >128 white-run
    threshold; labels sit above the tick zone so a tick-spacing gate can read a clean
    row/column. Labels are ~8 mm tall so they can be read on the fabric from standing."""
    x0, x1 = ax.get_xlim()
    yb, yt = ax.get_ylim()                 # yb is the data value at the figure bottom
    ysign = 1.0 if yt > yb else -1.0       # inward direction from the visual bottom edge
    inch = MM_PER_INCH

    ax.add_patch(plt.Rectangle((x0, yb), x1 - x0, yt - yb, fill=False,
                               edgecolor="white", lw=3 * 72 / dpi))
    n_x = int((x1 - x0) // inch)
    n_y = int(abs(yt - yb) // inch)
    # grid sits UNDER the pieces (patches are zorder 1): drawn on top, grey lines cut every
    # white piece into runs on fabric and in the gates
    if grid:
        for i in range(1, n_x + 1):
            if i % 6 == 0:
                ax.plot([x0 + i * inch, x0 + i * inch], [yb, yt],
                        color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, zorder=0.5)
        for i in range(1, n_y + 1):
            if i % 6 == 0:
                ax.plot([x0, x1], [yb + ysign * i * inch, yb + ysign * i * inch],
                        color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, zorder=0.5)

    lw = 4 * 72 / dpi                      # 1 mm ticks
    fs = 22                                # ~8 mm digits
    for i in range(0, n_x + 1):
        x = x0 + i * inch
        ln = TICK_MAJOR if i % 6 == 0 else TICK_MINOR
        ax.plot([x, x], [yb, yb + ysign * ln], color="white", lw=lw)
        if i % 6 == 0:
            ax.text(x, yb + ysign * (RULER_BAND - 9), str(i), color="white",
                    fontsize=fs, ha="center", va="center")
    for i in range(0, n_y + 1):
        y = yb + ysign * i * inch
        ln = TICK_MAJOR if i % 6 == 0 else TICK_MINOR
        ax.plot([x0, x0 + ln], [y, y], color="white", lw=lw)
        if i % 6 == 0:
            ax.text(x0 + RULER_BAND - 11, y, str(i), color="white", fontsize=fs,
                    ha="center", va="center")

    ax.text(x1 - MARGIN_TOP, yb + ysign * (RULER_BAND - 20),
            "INCHES — tick = 1 in (25.4 mm)%s" % (", grid = 6 in" if grid else ""),
            color="white", fontsize=13, ha="right", va="center")


def _finalize_gauge(fig, out_png, dpi):
    x0, x1 = fig.axes[0].get_xlim()
    yb, yt = fig.axes[0].get_ylim()
    exp_w = int(round((x1 - x0) / (MM_PER_INCH / dpi)))
    exp_h = int(round(abs(yt - yb) / (MM_PER_INCH / dpi)))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="black")
    plt.close(fig)
    buf.seek(0)
    img = Image.open(buf).convert("RGB")
    if img.size != (exp_w, exp_h):
        img = img.resize((exp_w, exp_h))
    img.save(out_png)
    return out_png


def skirt_piece(waist4, hip4, length, hip_line, flare, sa, part):
    """Return (outline points, refs dict) for one quarter block.
    Coordinates in mm, y UP: waist line at y=0, hem at y=-length, fold edge
    at x=0. The outline already includes seam allowance (top/bottom/side)."""
    # y up: waist at y=0, hem at y=-length (piece grows downward)
    w0, h1 = waist4, hip4
    hem_w = hip4 + max(0.0, flare)
    side = (w0, 0.0), (h1, -hip_line)
    hem_pt = (hem_w, -length)
    # outline incl. seam allowance (fold edge x=0 extended top and bottom)
    outline = [
        (0.0, sa),                      # top-left (above waist, on fold)
        (w0 + sa, sa),                  # top-right (waist side pt + SA)
        (h1 + sa, -hip_line),           # hip side pt (SA offset, horizontal)
        (hem_w + sa, -length),          # hem side pt
        (0.0, -length),                 # hem on fold
    ]
    refs = {
        "waist_pt": (w0, 0.0),
        "hip_pt": (h1, -hip_line),
        "hem_pt": hem_pt,
        "side_seam": [side[0], side[1], hem_pt if flare else side[1]],
        "hips_at": w0 + (h1 - w0) * 0.5,
        "widths": {"waist": w0, "hip": h1, "hem": hem_w},
        "part": part,
    }
    return outline, refs


def render_skirt(params, out_png, out_svg=None, dpi=100.0):
    """Draft front (and back) pieces, render to PNG at dpi (and SVG)."""
    parts = []
    if params.part in ("front", "both"):
        w4 = params.waist / 4 + params.ease / 4
        h4 = params.hip * 0.48 / 4 + params.ease * 0.48 / 4
        parts.append(("FRONT", w4, h4))
    if params.part in ("back", "both"):
        w4 = params.waist / 4 + params.ease / 4
        h4 = params.hip * 0.52 / 4 + params.ease * 0.52 / 4
        parts.append(("BACK", w4, h4))
    pad = 60.0
    total_w = sum(p[1] + 40 for p in parts) + pad
    # layout: piece waist line at canvas y = y_top - sa, hem at y_top - sa - length
    y_top = params.sa + pad * 0.5
    y_bot = -(params.length + params.sa) - LABEL_ROOM
    x0 = -pad * 0.5
    x1 = total_w
    gx0, vtop, gx1, vbottom, sx, sy = gauge_canvas(x0, x1, y_bot, y_top)
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_INCH,
                                    (vtop - vbottom) / MM_PER_INCH), dpi=dpi)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    cursor = x0 + 40 + sx
    positions = {}
    for name, w4, h4 in parts:
        outline, refs = skirt_piece(w4, h4, params.length, params.hip_line,
                                    params.flare, params.sa, name)
        pts = [(px + cursor, py + y_top - params.sa + sy) for px, py in outline]
        # re-draw with cursor offset via translated refs
        ax_off = ax
        positions[name] = (cursor, y_top - params.sa + sy)   # piece origin in gauge data coords
        draw_piece_at(ax_off, pts, refs, name, params, dpi, cursor, y_top + sy)
        cursor += w4 + 40
    draw_inch_rulers(ax, dpi)
    out = _finalize_gauge(fig, out_png, dpi)
    if out_svg:
        # quick svg re-render (same canvas)
        fig2, ax2 = plt.subplots(figsize=((gx1 - gx0) / MM_PER_INCH,
                                          (vtop - vbottom) / MM_PER_INCH), dpi=dpi)
        fig2.subplots_adjust(left=0, bottom=0, right=1, top=1)
        ax2.set_xlim(gx0, gx1)
        ax2.set_ylim(vbottom, vtop)
        ax2.set_aspect("equal")
        ax2.set_facecolor("black")
        ax2.axis("off")
        cursor = x0 + 40 + sx
        for name, w4, h4 in parts:
            outline, refs = skirt_piece(w4, h4, params.length,
                                        params.hip_line, params.flare,
                                        params.sa, name)
            pts = [(px + cursor, py + y_top - params.sa + sy) for px, py in outline]
            draw_piece_at(ax2, pts, refs, name, params, dpi, cursor, y_top + sy)
            cursor += w4 + 40
        draw_inch_rulers(ax2, dpi)
        fig2.savefig(out_svg, format="svg", facecolor="black")
        plt.close(fig2)
    return {"out": out, "gx0": gx0, "vtop": vtop, "shift_x": sx, "shift_y": sy,
            "invert": False, "positions": positions}


def draw_piece_at(ax, outline_pts, refs, label, params, dpi, cursor, y_top):
    """Draw pre-translated piece (outline_pts already in canvas coords)."""
    sa = params.sa
    length = params.length
    hip_line = params.hip_line
    lx = [p[0] for p in outline_pts]
    ly = [p[1] for p in outline_pts]
    ax.add_patch(plt.Polygon(list(outline_pts), closed=True,
                             facecolor="white", edgecolor="white",
                             lw=2 * 72 / dpi))
    w0 = refs["widths"]["waist"]
    h1 = refs["widths"]["hip"]
    base_y_waist = y_top - sa          # waist line canvas y
    base_y_hip = y_top - sa - hip_line
    ax.plot([lx[4], lx[4]], [base_y_waist, base_y_waist - length],
            color="black", lw=3 * 72 / dpi)  # fold line
    ax.plot([lx[4], lx[1]], [base_y_waist, base_y_waist],
            color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls="--")
    ax.plot([lx[5 - 1 + 0], lx[2]], [base_y_hip, base_y_hip],
            color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls="--")
    ss0 = (refs["waist_pt"][0] + cursor, y_top - params.sa)
    ss1 = (refs["hip_pt"][0] + cursor, y_top - params.sa - hip_line)
    ss2 = (refs["hem_pt"][0] + cursor, y_top - params.sa - length)
    ax.plot([ss0[0], ss1[0], ss2[0]], [ss0[1], ss1[1], ss2[1]],
            color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls=":")
    min_w = min(w0, h1) + sa
    gx = lx[4] + 0.35 * min_w
    ax.annotate("", xy=(gx, y_top - sa - 12),
                xytext=(gx, y_top - sa - length + 16),
                arrowprops=dict(arrowstyle="<->", color="black", lw=1.4))
    ax.text(gx + 4, y_top - sa - length / 2, "GRAIN", color="black",
            fontsize=8, rotation=90, va="center")
    for (nx, ny) in (refs["waist_pt"], refs["hip_pt"]):
        px, py = nx + cursor, ny + y_top - params.sa
        ax.plot([px + 3, px + sa], [py, py], color="black",
                lw=2 * 72 / dpi)
    for i in range(0, int(w0), 10):
        depth = 5 if i % 50 == 0 else 3
        ax.plot([i + cursor, i + cursor],
                [base_y_waist, base_y_waist - depth],
                color="black", lw=1 * 72 / dpi)
    cy = y_top - sa - length - 8
    ax.text(lx[4], cy, label + "  —  CUT 1 ON FOLD", color="white",
            fontsize=11)
    ax.text(lx[4], cy - 14,
            "waist 1/4: %.0f mm   hip 1/4: %.0f mm   length: %.0f mm   "
            "SA: %.0f mm" % (w0, h1, length, sa),
            color=(0.8, 0.8, 0.8), fontsize=8)
    ax.plot([lx[4], lx[4] + 50], [cy - 26, cy - 26], color="white",
            lw=2 * 72 / dpi)
    ax.plot([lx[4], lx[4]], [cy - 24, cy - 28], color="white",
            lw=2 * 72 / dpi)
    ax.plot([lx[4] + 50, lx[4] + 50], [cy - 24, cy - 28], color="white",
            lw=2 * 72 / dpi)
    ax.text(lx[4] + 25, cy - 33, "50 mm", color="white", fontsize=8,
            ha="center")


def default_params(**kw):
    p = argparse.Namespace(waist=700.0, hip=950.0, length=600.0,
                           hip_line=200.0, flare=0.0, ease=4.0, sa=10.0,
                           part="both", dpi=100.0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def cmd_make_skirt(args):
    params = default_params(
        waist=args.waist, hip=args.hip, length=args.length,
        hip_line=args.hip_line, flare=args.flare, ease=args.ease,
        sa=args.sa, part=args.part, dpi=args.dpi)
    out = render_skirt(params, args.out, args.svg if args.svg else None,
                       params.dpi)
    print("wrote %s (front hip 1/4 %.1f mm / back hip 1/4 %.1f mm, "
          "waist 1/4 %.1f mm, length %.0f mm, SA %.0f mm)" %
          (out, params.hip * 0.48 / 4 + params.ease * 0.48 / 4,
           params.hip * 0.52 / 4 + params.ease * 0.52 / 4,
           params.waist / 4 + params.ease / 4, params.length, params.sa))
    if args.svg:
        print("wrote %s" % args.svg)
    print("project with: python tools\\keystone.py apply --corners <measured> "
          "--w <px> --h <px> --pattern %s --dpi %.0f --out out\\skirt_frame.png"
          % (out, params.dpi))
    print("pair with:      python tools\\pattern_tool.py make-waistband "
          "--waist %.0f --out out\\waistband.png" % args.waist)


def default_wband(**kw):
    p = argparse.Namespace(waist=700.0, overlap=50.0, band_h=40.0, sa=10.0,
                           dpi=100.0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def render_waistband(params, out_png, dpi=100.0):
    """Double-fold waistband for the skirt. Cut length = waist + overlap + SA;
    cut height = 2*band_h + SA (folds to a finished band_h). Dashed FOLD line
    at the finished height, CLOSURE marker at the hook-&-bar overlap. White on
    black, labeled, with a 50 mm scale bar."""
    L = params.waist + params.overlap + params.sa
    H = 2.0 * params.band_h + params.sa
    pad = 60.0
    x0, x1 = -pad * 0.5, L + pad * 0.5
    y_bot, y_top = -LABEL_ROOM, H + MARGIN_TOP
    gx0, vtop, gx1, vbottom, sx, sy = gauge_canvas(x0, x1, y_bot, y_top)
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_INCH,
                                    (vtop - vbottom) / MM_PER_INCH), dpi=dpi)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    ax.add_patch(plt.Rectangle((sx, sy), L, H, facecolor="white",
                               edgecolor="white", lw=2 * 72 / dpi))
    # fold line at finished height
    ax.plot([sx, sx + L], [params.band_h + sy, params.band_h + sy],
            color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls="--")
    ax.text(sx + 4, params.band_h + sy + 3, "FOLD", color="black", fontsize=8)
    # closure overlap marker
    ax.plot([sx + L - params.overlap, sx + L - params.overlap], [sy, sy + H],
            color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls=":")
    ax.text(sx + L - params.overlap + 4, H / 2 + sy, "CLOSURE %dmm" % int(params.overlap),
            color="black", fontsize=7, rotation=90, va="center")
    # labels below
    cy = sy - LABEL_ROOM + 12
    ax.text(sx, cy, "WAISTBAND  —  CUT 1", color="white", fontsize=11)
    ax.text(sx, cy - 14,
            "length %.0f mm (waist %.0f + overlap %.0f + SA %.0f)   "
            "finished h %.0f mm (cut %.0f mm)" %
            (L, params.waist, params.overlap, params.sa, params.band_h, H),
            color=(0.8, 0.8, 0.8), fontsize=8)
    draw_inch_rulers(ax, dpi)
    out = _finalize_gauge(fig, out_png, dpi)
    return {"out": out, "gx0": gx0, "vtop": vtop, "shift_x": sx, "shift_y": sy,
            "invert": False, "positions": {"WAISTBAND": (sx, sy)}}


def cmd_make_waistband(args):
    params = default_wband(waist=args.waist, overlap=args.overlap,
                           band_h=args.band_h, sa=args.sa, dpi=args.dpi)
    out = render_waistband(params, args.out, params.dpi)
    L = params.waist + params.overlap + params.sa
    H = 2.0 * params.band_h + params.sa
    print("wrote %s (length %.0f mm = waist %.0f + overlap %.0f + SA %.0f; "
          "finished h %.0f mm, cut h %.0f mm)" %
          (out, L, params.waist, params.overlap, params.sa,
           params.band_h, H))
    print("project with: python tools\\keystone.py apply --corners <measured> "
          "--w <px> --h <px> --pattern %s --dpi %.0f --out out\\waistband_frame.png"
          % (out, params.dpi))


# --------------------------------------------------------------------------
# vest (zip-front, men's) — general curved-piece model
# --------------------------------------------------------------------------

def sample_qbezier(p0, c, p1, n=16):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        pts.append((u*u*p0[0] + 2*u*t*c[0] + t*t*p1[0],
                    u*u*p0[1] + 2*u*t*c[1] + t*t*p1[1]))
    return pts


class Piece:
    """Closed outline in a local mm frame (y DOWN, top of shoulder at y=0).
    Segments are absolute: ("L",(x,y)) line-to, ("Q",(cx,cy),(x,y)) quad-bezier
    to. `points()` returns a dense closed polyline."""
    def __init__(self, name, start):
        self.name = name
        self.start = (float(start[0]), float(start[1]))
        self.segs = []

    def line(self, x, y):
        self.segs.append(("L", (float(x), float(y))))

    def qbez(self, cx, cy, x, y):
        self.segs.append(("Q", (float(cx), float(cy)), (float(x), float(y))))

    def points(self, n=16):
        pts = [self.start]
        cur = self.start
        for seg in self.segs:
            if seg[0] == "L":
                end = seg[1]
                pts.append(end)
            else:
                ctrl, end = seg[1], seg[2]
                pts.extend(sample_qbezier(cur, ctrl, end, n)[1:])
            cur = end
        return pts


def default_vest(**kw):
    p = argparse.Namespace(
        across_c=300.0,    # centre-to-side at the underarm/chest
        across_h=295.0,    # centre-to-side at the hem
        shoulder_half=220.0,  # shoulder width per side (full = 440)
        shoulder_drop=30.0,   # shoulder point depth below the high point
        arm_depth=215.0,      # underarm depth below the high point
        length=620.0,         # high point to hem
        zip_w=90.0,           # total front opening width
        zip_top=70.0,         # front-neckline depth at centre (zip top)
        facing_w=40.0,        # zipper-facing width
        pocket=True,          # draw patch pockets (placement on fronts, cut pieces in --group pockets)
        pocket_w=165.0,       # finished patch-pocket width mm
        pocket_h=180.0,       # finished patch-pocket height mm
        corner_r=25.0,        # rounded bottom-corner radius mm
        pocket_top=240.0,     # pocket top edge below the high point mm
        pocket_inset=45.0,    # pocket edge nearest CF, measured from CF mm
        sa=15.0, dpi=100.0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def pocket_piece(p, side=1):
    """Patch pocket in the vest local frame (y DOWN). Origin = the finished top corner
    nearest centre front; outline includes SA on every edge and rounded bottom corners
    (quadratic approximation of a quarter arc — traced as drawn, not a true arc).
    side +1 = right pocket (grows toward the side seam), -1 = left pocket."""
    W, H, r, sa = p.pocket_w, p.pocket_h, p.corner_r, p.sa
    s = 1.0 if side > 0 else -1.0
    pc = Piece("POCKET", (s * (-sa), -sa))          # SA past the CF-side top corner
    pc.line(s * (W + sa), -sa)                      # top edge
    pc.line(s * (W + sa), H + sa - (r + sa))        # outer side
    pc.qbez(s * (W + sa), H + sa, s * (W + sa - (r + sa)), H + sa)   # outer bottom corner
    pc.line(s * (r + sa), H + sa)                   # bottom edge
    pc.qbez(0.0, H + sa, 0.0, H + sa - (r + sa))     # CF-side bottom corner
    pc.line(s * (-sa), -sa)                         # CF-side edge (closes)
    return pc


def pocket_placement(p):
    """Finished-pocket placement on each front piece: origin = top corner nearest CF,
    inset --pocket_inset from the CF edge, top edge --pocket_top below the high point."""
    zw = p.zip_w / 2.0
    return {"FRONT R": (zw + p.pocket_inset, p.pocket_top),
            "FRONT L": (-(zw + p.pocket_inset), p.pocket_top)}


def pocket_finished_points(p, side):
    """Finished pocket outline (no SA) in the same local frame as pocket_piece, origin at
    the top corner nearest CF. Rounded corners use the same quadratic approximation."""
    W, H, r = p.pocket_w, p.pocket_h, p.corner_r
    s = 1.0 if side > 0 else -1.0
    pts = [(0.0, 0.0), (s * W, 0.0), (s * W, H - r)]
    pts += sample_qbezier((s * W, H - r), (s * W, H), (s * (W - r), H), 12)[1:]
    pts += [(s * r, H)]
    pts += sample_qbezier((s * r, H), (0.0, H), (0.0, H - r), 12)[1:]
    return pts


def pocket_fits(p):
    """Drafting validity: the finished pocket must sit inside its front piece — below the
    CF neckline depth, clear of the side seam, and clear of the hem."""
    zw = p.zip_w / 2.0
    ok_top = p.pocket_top >= p.zip_top + 10.0
    ok_side = p.pocket_inset + p.pocket_w <= p.across_c - p.sa
    ok_hem = p.pocket_top + p.pocket_h <= p.length - p.sa
    return ok_top and ok_side and ok_hem


def vest_pieces(p):
    ac, ah = p.across_c, p.across_h
    sh, sd = p.shoulder_half, p.shoulder_drop
    ad, L = p.arm_depth, p.length
    zw, zt = p.zip_w / 2.0, p.zip_top
    fw = p.facing_w
    out = []

    b = Piece("BACK", (0.0, 0.0))
    b.qbez(sh/2, sd*0.8, sh, sd)            # right back neckline
    b.qbez(sh*1.06, ad*0.5, ac, ad)         # right armhole
    b.line(ah, L)                           # right side seam
    b.line(-ah, L)                          # hem
    b.line(-ac, ad)                         # left side seam
    b.qbez(-sh*1.06, ad*0.5, -sh, sd)       # left armhole
    b.qbez(-sh/2, sd*0.8, 0.0, 0.0)         # left back neckline (closes)
    out.append(("BACK", b))

    fr = Piece("FRONT R", (zw, zt))
    fr.qbez((zw+sh)/2 + 20, (zt+sd)/2, sh, sd)   # front neckline
    fr.qbez(sh*1.06, ad*0.5, ac, ad)             # armhole
    fr.line(ah, L)                                 # side seam
    fr.line(zw, L)                                 # hem
    fr.line(zw, zt)                                # front edge (closes)
    out.append(("FRONT R", fr))

    fl = Piece("FRONT L", (-zw, zt))
    fl.qbez(-((zw+sh)/2 + 20), (zt+sd)/2, -sh, sd)
    fl.qbez(-sh*1.06, ad*0.5, -ac, ad)
    fl.line(-ah, L)
    fl.line(-zw, L)
    fl.line(-zw, zt)
    out.append(("FRONT L", fl))

    zfr = Piece("ZIP FACING R", (zw, zt - 5))
    zfr.line(zw + fw, zt - 5)
    zfr.line(zw + fw, L + 5)
    zfr.line(zw, L + 5)
    zfr.line(zw, zt - 5)
    out.append(("ZIP FACING R", zfr))

    zfl = Piece("ZIP FACING L", (-zw - fw, zt - 5))
    zfl.line(-zw, zt - 5)
    zfl.line(-zw, L + 5)
    zfl.line(-zw - fw, L + 5)
    zfl.line(-zw - fw, zt - 5)
    out.append(("ZIP FACING L", zfl))

    if p.pocket:
        out.append(("POCKET R", pocket_piece(p, +1)))
        out.append(("POCKET L", pocket_piece(p, -1)))
    return out


def vest_layout(p, group="all"):
    """Canvas offset (mm) for each piece. group: 'all' (vest pieces side by
    side), 'back' (BACK alone), 'fronts' (FRONT L/R + 2 facings, compact — pockets
    appear there only as dashed placement outlines), 'pockets' (the two cut pocket
    pieces alone). Each group is sized to fit inside the 36" gauge canvas."""
    ac, L = p.across_c, p.length
    zw = p.zip_w / 2.0
    fw = p.facing_w
    gap, pad = 60.0, 60.0
    oy1 = 40.0
    oy2 = oy1 + L + 120.0
    # mirrored pocket piece grows left from its origin, so the left pocket's origin sits
    # one cut-width to the right of the row start and the right pocket starts after a gap.
    def pocket_row(row_y, x_start=pad):
        ox_pl = x_start + p.pocket_w + p.sa
        ox_pr = ox_pl + 2 * p.sa + gap
        return {"POCKET L": (ox_pl, row_y), "POCKET R": (ox_pr, row_y)}
    if group == "back":
        return {"BACK": (pad + ac, oy1)}
    if group == "pockets":
        return pocket_row(oy1)
    if group == "fronts":
        # FRONT L + FRONT R side by side (gap between them); the two zip
        # facings side by side to the right, same row. Keeps the frame ~
        # 850 x 735 mm (skirt-sized) instead of stacking the long facings
        # below (which would push it past 1.4 m tall).
        ox_fl = pad
        ox_fr = ox_fl + gap - 2*zw          # fronts side by side
        fr_right = ox_fr + ac                # FRONT R right edge (canvas x)
        ox_zfl = fr_right + gap + zw + fw    # facing L left edge at fr_right+gap
        ox_zfr = ox_zfl + gap - 2*zw         # facing R to the right of facing L
        return {"FRONT L": (ox_fl, oy1),
                "FRONT R": (ox_fr, oy1),
                "ZIP FACING L": (ox_zfl, oy1),
                "ZIP FACING R": (ox_zfr, oy1)}
    # 'all'
    ox_back = pad + ac
    ox_fl = pad + 3*ac + gap
    ox_fr = ox_fl - 2*zw + gap
    ox_zfr = pad + 140.0
    layout = {"BACK": (ox_back, oy1),
              "FRONT R": (ox_fr, oy1),
              "FRONT L": (ox_fl, oy1),
              "ZIP FACING R": (ox_zfr, oy2),
              "ZIP FACING L": (pad + 20.0, oy2)}
    if p.pocket:
        # pockets share row 2, right of the facings (facing R spans ox+zw .. ox+zw+fw).
        # The old separate row used oy2 + pocket_h, but the facings are ~L tall, so that
        # "third row" landed inside row 2 and POCKET L overlapped ZIP FACING R by 10 mm.
        layout.update(pocket_row(oy2, ox_zfr + zw + fw + gap))
    return layout


def vest_canvas(p, group="all"):
    all_pieces = dict(vest_pieces(p))
    offsets = vest_layout(p, group)
    pieces = [(name, all_pieces[name]) for name in offsets]
    xs, ys = [], []
    for name, pc in pieces:
        ox, oy = offsets[name]
        for x, y in pc.points():
            xs.append(x + ox)
            ys.append(y + oy)
    x0, x1 = min(xs) - 40, max(xs) + 40
    y0, y1 = min(ys) - 40, max(ys) + 70   # room below for labels
    return pieces, offsets, x0, x1, y0, y1


def draw_vest_piece(ax, piece, name, p, dpi, ox, oy):
    pts = [(x + ox, y + oy) for x, y in piece.points()]
    ax.add_patch(plt.Polygon(pts, closed=True, facecolor="white",
                             edgecolor="white", lw=2 * 72 / dpi))
    xs = [q[0] for q in pts]
    ys = [q[1] for q in pts]
    cx = (min(xs) + max(xs)) / 2
    gy0, gy1 = min(ys) + 25, max(ys) - 25
    ax.annotate("", xy=(cx, gy1), xytext=(cx, gy0),
                arrowprops=dict(arrowstyle="<->", color="black", lw=1.4))
    ax.text(cx + 4, (gy0 + gy1) / 2, "GRAIN", color="black", fontsize=8,
            rotation=90, va="center")
    zw = p.zip_w / 2.0
    if name == "BACK":
        ax.plot([ox, ox], [oy + 12, oy + p.length - 12],
                color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls="--")
        ax.text(ox + 3, oy + 18, "CB", color="black", fontsize=7)
    elif name == "FRONT R":
        ax.plot([ox + zw, ox + zw], [oy + 12, oy + p.length - 12],
                color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls="--")
        ax.text(ox + zw + 3, oy + 18, "CF", color="black", fontsize=7)
    elif name == "FRONT L":
        ax.plot([ox - zw, ox - zw], [oy + 12, oy + p.length - 12],
                color=(0.35, 0.35, 0.35), lw=1 * 72 / dpi, ls="--")
        ax.text(ox - zw - 16, oy + 18, "CF", color="black", fontsize=7)
    if name.startswith("ZIP FACING"):
        ax.text(ox + (max(xs) - min(xs)) / 2, (min(ys) + max(ys)) / 2,
                "ZIP\nHERE", color="black", fontsize=8, ha="center",
                va="center")
    if name.startswith("POCKET"):
        # finished line inside the cut piece (SA shown as the gap between it and the outline)
        fin = [(x + ox, y + oy) for x, y in pocket_finished_points(p, 1 if name == "POCKET R" else -1)]
        ax.plot([q[0] for q in fin], [q[1] for q in fin], color=(0.35, 0.35, 0.35),
                lw=1 * 72 / dpi, ls="--")
    elif p.pocket and name in ("FRONT R", "FRONT L"):
        # pocket placement outline on the front piece: trace it, cut the pocket separately
        side = 1 if name == "FRONT R" else -1
        px, py = pocket_placement(p)[name]
        fin = [(x + ox + px, y + oy + py) for x, y in pocket_finished_points(p, side)]
        ax.plot([q[0] for q in fin], [q[1] for q in fin], color=(0.35, 0.35, 0.35),
                lw=1 * 72 / dpi, ls="--")
    ly = max(ys) + 12
    ax.text(min(xs), ly, name, color="white", fontsize=11)
    ax.plot([min(xs), min(xs) + 50], [ly + 16, ly + 16], color="white",
            lw=2 * 72 / dpi)
    ax.plot([min(xs), min(xs)], [ly + 14, ly + 18], color="white",
            lw=2 * 72 / dpi)
    ax.plot([min(xs) + 50, min(xs) + 50], [ly + 14, ly + 18], color="white",
            lw=2 * 72 / dpi)
    ax.text(min(xs) + 25, ly + 24, "50 mm", color="white", fontsize=8,
            ha="center")
    if name.startswith("POCKET"):
        cut = p.pocket_w + 2 * p.sa
        cuth = p.pocket_h + 2 * p.sa
        ax.text(min(xs), ly + 34,
                "CUT 1   finished %.0f x %.0f mm   corner r %.0f   SA %.0f" %
                (p.pocket_w, p.pocket_h, p.corner_r, p.sa),
                color=(0.8, 0.8, 0.8), fontsize=8)
        ax.text(min(xs), ly + 46,
                "place: top edge %.0f mm below high point, %.0f mm from CF" %
                (p.pocket_top, p.pocket_inset), color=(0.8, 0.8, 0.8), fontsize=8)


def render_vest(params, out_png, dpi=100.0, group="all"):
    pieces, offsets, x0, x1, y0, y1 = vest_canvas(params, group)
    gx0, vtop, gx1, vbottom, sx, sy = gauge_canvas(x0, x1, y0, y1, invert_y=True)
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_INCH,
                                    (vbottom - vtop) / MM_PER_INCH), dpi=dpi)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)          # y DOWN
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    for name, pc in pieces:
        ox, oy = offsets[name]
        draw_vest_piece(ax, pc, name, params, dpi, ox + sx, oy + sy)
    draw_inch_rulers(ax, dpi)
    out = _finalize_gauge(fig, out_png, dpi)
    shifted = {n: (o[0] + sx, o[1] + sy) for n, o in offsets.items()}
    return {"out": out, "gx0": gx0, "gx1": gx1, "vtop": vtop, "vbottom": vbottom,
            "shift_x": sx, "shift_y": sy,
            "invert": True, "offsets": shifted, "positions": shifted}


def cmd_make_vest(args):
    p = default_vest(
        across_c=args.across_c, across_h=args.across_h,
        shoulder_half=args.shoulder_half, shoulder_drop=args.shoulder_drop,
        arm_depth=args.arm_depth, length=args.length, zip_w=args.zip_w,
        zip_top=args.zip_top, facing_w=args.facing_w, sa=args.sa,
        pocket=(args.pockets != "off"), pocket_w=args.pocket_w,
        pocket_h=args.pocket_h, corner_r=args.corner_r,
        pocket_top=args.pocket_top, pocket_inset=args.pocket_inset,
        dpi=args.dpi)
    group = args.group
    if group == "pockets" and not p.pocket:
        print("error: --group pockets needs --pockets on", file=sys.stderr)
        return 2
    if p.pocket and not pocket_fits(p):
        print("WARNING: pocket does not fit the front (needs pocket_top >= zip_top + 10, "
              "pocket_inset + pocket_w <= across_c - sa, pocket_top + pocket_h <= length - sa)",
              file=sys.stderr)
    if args.out:
        out = args.out
    else:
        base = "vest.png" if group == "all" else "vest_%s.png" % group
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                           "..", "out", base)
    info = render_vest(p, out, p.dpi, group)
    what = {"all": "BACK + FRONT L/R + 2 zip facings + pockets",
            "back": "BACK only",
            "fronts": "FRONT L/R + 2 zip facings (pockets as placement outlines)",
            "pockets": "POCKET L/R cut pieces only"}[group]
    print("wrote %s (%s; across-chest %.0f mm per side, length %.0f mm, "
          "armhole %.0f mm deep, front opening %.0f mm, SA %.0f mm)" %
          (out, what, p.across_c, p.length, p.arm_depth, p.zip_w, p.sa))
    if p.pocket:
        print("pockets: cut %.0f x %.0f mm each (finished %.0f x %.0f + SA), "
              "top edge %.0f mm below high point, %.0f mm from CF; gauge canvas "
              "%.1f x %.1f mm" %
              (p.pocket_w + 2 * p.sa, p.pocket_h + 2 * p.sa, p.pocket_w, p.pocket_h,
               p.pocket_top, p.pocket_inset, info["gx1"] - info["gx0"],
               abs(info["vtop"] - info["vbottom"])))
    print("project with: python tools\\keystone.py apply --corners <measured> "
          "--w <px> --h <px> --pattern %s --dpi %.0f --out out\\vest_frame.png"
          % (out, p.dpi))


def _poly_len(pts):
    L = 0.0
    for i in range(len(pts) - 1):
        dx = pts[i + 1][0] - pts[i][0]
        dy = pts[i + 1][1] - pts[i][1]
        L += float(np.hypot(dx, dy))
    return L


def _ellipse_arc_len(a, b, n=64):
    """Arc length of a quarter ellipse with semi-axes a (x) and b (y), sampled."""
    t = np.linspace(0.0, np.pi / 2, n)
    pts = [(a * np.cos(tt), b * np.sin(tt)) for tt in t]
    return _poly_len(pts)


def draw_generic(ax, pts, label, dpi, subnote=None):
    """Draw one white piece on black: polygon + vertical grain arrow + label + 50 mm bar."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    ax.add_patch(plt.Polygon(list(pts), closed=True, facecolor="white",
                             edgecolor="white", lw=2 * 72 / dpi))
    cx = (min(xs) + max(xs)) / 2
    gy0, gy1 = min(ys) + 25, max(ys) - 25
    ax.annotate("", xy=(cx, gy1), xytext=(cx, gy0),
                arrowprops=dict(arrowstyle="<->", color="black", lw=1.4))
    ax.text(cx + 4, (gy0 + gy1) / 2, "GRAIN", color="black", fontsize=8,
            rotation=90, va="center")
    ly = min(ys) - 12
    ax.text(min(xs), ly, label, color="white", fontsize=11)
    if subnote:
        ax.text(min(xs), ly - 14, subnote, color=(0.8, 0.8, 0.8), fontsize=8)
    ax.plot([min(xs), min(xs) + 50], [ly - 26, ly - 26], color="white",
            lw=2 * 72 / dpi)
    ax.plot([min(xs), min(xs)], [ly - 24, ly - 28], color="white", lw=1 * 72 / dpi)
    ax.plot([min(xs) + 50, min(xs) + 50], [ly - 24, ly - 28], color="white",
            lw=1 * 72 / dpi)
    ax.text(min(xs) + 25, ly - 33, "50 mm", color="white", fontsize=8, ha="center")


def _finalize(fig, out_png, exp_w, exp_h):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="black")
    plt.close(fig)
    buf.seek(0)
    img = Image.open(buf).convert("RGB")
    if img.size != (exp_w, exp_h):
        img = img.resize((exp_w, exp_h))
    img.save(out_png)
    return out_png


def default_collar(**kw):
    p = argparse.Namespace(neck_half=210.0, collar_stand=35.0, overlap=40.0,
                           sa=10.0, dpi=100.0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def collar_piece(neck_half, stand, sa, n=64):
    """Stand-up collar band following the neckline arc from CB (fold) to CF.
    Inner edge is a quarter-ish arc whose length == neck_half; outer edge is that
    arc offset radially by finished stand + SA. Fold edge at inner[0]."""
    theta = np.deg2rad(95.0)                 # sweep centre-back -> centre-front
    R = neck_half / theta                    # radius so inner arc length == neck_half
    t = np.linspace(0.0, theta, n)
    inner = [(R * np.cos(tt), R * np.sin(tt)) for tt in t]
    ro = R + stand + sa
    outer = [(ro * np.cos(tt), ro * np.sin(tt)) for tt in t]
    outline = inner + list(reversed(outer))  # closed band, fold at inner[0]
    refs = {"inner_len": _poly_len(inner), "stand_at_fold": stand,
            "fold_pt": inner[0], "cf_pt": inner[-1]}
    return outline, refs


def render_collar(params, out_png, dpi=100.0):
    outline, refs = collar_piece(params.neck_half, params.collar_stand, params.sa)
    pad = 60.0
    xs = [p[0] for p in outline]
    ys = [p[1] for p in outline]
    x0, x1 = min(xs) - pad, max(xs) + pad
    y0, y1 = min(ys) - 50, max(ys) + 70
    gx0, vtop, gx1, vbottom, sx, sy = gauge_canvas(x0, x1, y0, y1)
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_INCH, (vtop - vbottom) / MM_PER_INCH),
                           dpi=dpi)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)          # y UP
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    draw_generic(ax, [(q[0] + sx, q[1] + sy) for q in outline],
                 "COLLAR — CUT 2 (or 1 on fold at CB)", dpi,
                 subnote="neck half %.0f mm   stand %.0f mm   SA %.0f mm" %
                         (params.neck_half, params.collar_stand, params.sa))
    draw_inch_rulers(ax, dpi)
    out = _finalize_gauge(fig, out_png, dpi)
    return {"out": out, "gx0": gx0, "vtop": vtop, "shift_x": sx, "shift_y": sy,
            "invert": False, "positions": {"COLLAR": (sx, sy)}}


def cmd_make_collar(args):
    p = default_collar(neck_half=args.neck_half, collar_stand=args.collar_stand,
                       overlap=args.overlap, sa=args.sa, dpi=args.dpi)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "out", "collar.png")
    render_collar(p, out, p.dpi)
    print("wrote %s (neck half %.0f mm, finished stand %.0f mm, cut h %.0f mm, SA %.0f mm)"
          % (out, p.neck_half, p.collar_stand, p.collar_stand + p.sa, p.sa))
    print("pair with: python tools\\pattern_tool.py make-vest --zip_top %.0f "
          "(collar sits on the vest neckline)" % p.neck_half)


def default_jacket(**kw):
    p = argparse.Namespace(chest=1000.0, ease=60.0, back_len=480.0, front_len=470.0,
                           shoulder_half=215.0, shoulder_drop=35.0, arm_depth=215.0,
                           neck_back=95.0, button_stand=25.0, bicep=360.0, wrist=240.0,
                           sleeve_len=600.0, cap_h_factor=0.64, sa=15.0, dpi=100.0)
    for k, v in kw.items():
        setattr(p, k, v)
    return p


def jacket_pieces(p):
    """Parametric sport-coat block: BACK (on fold), FRONT L/R, SLEEVE. y UP, top at 0.
    Armhole per side = quarter-ellipse arc; sleeve cap is derived independently from the
    bicep measurement, so gate J1 checks the set-in-sleeve invariant (cap arc == armhole)
    as a real consistency test, not by construction."""
    q = (p.chest + p.ease) / 4.0                 # centre-to-side at chest, per quarter
    back_half = q                                # BACK on fold: CF? no — CB fold to side seam
    front_body = q                               # FRONT body width CF->side seam
    ah_back_a = q * 0.40                         # armhole horizontal extent (back portion)
    ah_front_a = q * 0.30                        # armhole horizontal extent (front portion)
    armhole_per_side = _ellipse_arc_len(ah_back_a, p.arm_depth) + \
        _ellipse_arc_len(ah_front_a, p.arm_depth)

    cap_h = p.arm_depth * p.cap_h_factor         # independent derivation from arm depth
    cap_half_w = p.bicep / 2.0                   # independent derivation from bicep
    cap_arc_full = _ellipse_arc_len(cap_half_w, cap_h) * 2.0

    t = np.linspace(0.0, np.pi / 2, 48)
    # Each armhole quarter-ellipse must run shoulder point -> underarm at the side seam so its
    # horizontal extent equals the ah_*_a used in armhole_per_side above; ordering it otherwise
    # self-intersects and matplotlib's fill leaves holes (measured as broken white runs).
    back_sp = (q - ah_back_a, -p.shoulder_drop)
    back_arc = [(q - ah_back_a * np.cos(tt), -p.shoulder_drop - p.arm_depth * np.sin(tt)) for tt in t]
    # SA on the straight side-seam/hem edges only; the armhole arc is drawn as the seam line.
    back_outline = [(0.0, 0.0), (p.neck_back, 0.0), back_sp] + back_arc \
        + [(q + p.sa, -(p.shoulder_drop + p.arm_depth)),
           (q + p.sa, -(p.back_len + p.sa)), (0.0, -(p.back_len + p.sa))]

    front_sp = (q - ah_front_a, -p.shoulder_drop)
    front_arc = [(q - ah_front_a * np.cos(tt), -p.shoulder_drop - p.arm_depth * np.sin(tt)) for tt in t]
    # button stand is an overlap strip beyond CF (negative x); the straight top edge stands in
    # for neckline + shoulder seam here so the polygon stays simple.
    front_outline = [(-p.button_stand, 0.0), front_sp] + front_arc \
        + [(q + p.sa, -(p.shoulder_drop + p.arm_depth)),
           (q + p.sa, -(p.front_len + p.sa)), (-p.button_stand, -(p.front_len + p.sa))]

    ct = np.linspace(0.0, np.pi / 2, 48)
    left_cap = [(-(cap_half_w + p.sa) * np.cos(tt), (cap_h + p.sa) * np.sin(tt)) for tt in ct]   # seam->top
    right_cap = [((cap_half_w + p.sa) * np.cos(tt), (cap_h + p.sa) * np.sin(tt)) for tt in reversed(ct)]  # top->seam
    # underarm seams taper bicep -> wrist on both sides (the old list ran the cuff back up to
    # the cap's left end, which drew a slashed, one-sided sleeve)
    sleeve_outline = left_cap + right_cap \
        + [(p.wrist / 2.0 + p.sa, -(p.sleeve_len + p.sa)),
           (-p.wrist / 2.0 - p.sa, -(p.sleeve_len + p.sa))]

    pieces = {"BACK": back_outline, "FRONT L": front_outline, "FRONT R": front_outline,
              "SLEEVE": sleeve_outline}
    refs = {"quarter_chest": q, "back_half": back_half, "front_body": front_body,
            "armhole_per_side": armhole_per_side, "cap_arc_full": cap_arc_full,
            "bicep_half": p.bicep / 2.0}
    return pieces, refs


def render_jacket(p, out_png, dpi=100.0):
    pieces, _ = jacket_pieces(p)
    pad = 60.0
    cursor = -pad * 0.5 + 40
    xs_all, ys_all, positions = [], [], {}
    for name in ("BACK", "FRONT L", "FRONT R", "SLEEVE"):
        pts = pieces[name]
        positions[name] = (cursor, 0.0)          # piece origin (top edge at y=0)
        for x, y in pts:
            xs_all.append(x + cursor)
            ys_all.append(y)
        # separation must exceed the gate's gap threshold (35 mm), otherwise a contiguous-run
        # measurement merges adjacent pieces and can't identify where BACK ends.
        cursor += max(qx for qx, _ in pts) + 120
    x0, x1 = min(xs_all) - pad, max(xs_all) + pad
    y0, y1 = min(ys_all) - 70, max(ys_all) + 40
    gx0, vtop, gx1, vbottom, sx, sy = gauge_canvas(x0, x1, y0, y1)
    positions = {n: (o[0] + sx, o[1] + sy) for n, o in positions.items()}
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_INCH,
                                    (vtop - vbottom) / MM_PER_INCH), dpi=dpi)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)          # y UP
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    for name in ("BACK", "FRONT L", "FRONT R", "SLEEVE"):
        pts = [(x + positions[name][0], y + positions[name][1]) for x, y in pieces[name]]
        cut = {"BACK": "CUT 1 ON FOLD", "FRONT L": "CUT 1", "FRONT R": "CUT 1",
               "SLEEVE": "CUT 2"}[name]
        draw_generic(ax, pts, name + " — " + cut, dpi)
    draw_inch_rulers(ax, dpi)
    out = _finalize_gauge(fig, out_png, dpi)
    return {"out": out, "gx0": gx0, "vtop": vtop, "shift_x": sx, "shift_y": sy,
            "invert": False, "positions": positions}


def cmd_make_jacket(args):
    p = default_jacket(chest=args.chest, ease=args.ease, back_len=args.back_len,
                       front_len=args.front_len, shoulder_half=args.shoulder_half,
                       shoulder_drop=args.shoulder_drop, arm_depth=args.arm_depth,
                       neck_back=args.neck_back, button_stand=args.button_stand,
                       bicep=args.bicep, wrist=args.wrist, sleeve_len=args.sleeve_len,
                       cap_h_factor=args.cap_h_factor, sa=args.sa, dpi=args.dpi)
    out = args.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                   "..", "out", "jacket.png")
    render_jacket(p, out, p.dpi)
    _, refs = jacket_pieces(p)
    print("wrote %s (BACK on fold + FRONT L/R + SLEEVE; quarter-chest %.0f mm, "
          "armhole/side %.0f mm, sleeve cap arc %.0f mm, SA %.0f mm)"
          % (out, refs["quarter_chest"], refs["armhole_per_side"],
             refs["cap_arc_full"], p.sa))
    print("project with: python tools\\keystone.py apply --corners <measured> "
          "--w <px> --h <px> --pattern %s --dpi %.0f --out out\\jacket_frame.png"
          % (out, p.dpi))


def cmd_selftest(args):
    outdir = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "out")
    os.makedirs(outdir, exist_ok=True)
    checks = {}
    mpp = MM_PER_INCH / 100.0

    # Every render sits inside the inch-gauge field, so (a) pieces are shifted by the
    # gauge layout and (b) the white ruler ticks + frame border would pollute any
    # whole-row/column scan. Gates therefore map pre-shift canvas mm through the
    # layout each render returns, and read an image with the ruler bands blacked out.
    def px_map(info):
        gx0, vtop = info["gx0"], info["vtop"]
        sx, sy = info["shift_x"], info["shift_y"]
        col = lambda x: int(round((x + sx - gx0) / mpp))
        if info["invert"]:                 # y DOWN: image row 0 = data vtop
            row = lambda y: int(round((y + sy - vtop) / mpp))
        else:                              # y UP: image row 0 = data vtop
            row = lambda y: int(round((vtop - (y + sy)) / mpp))
        return row, col

    def load_masked(png):
        a = np.asarray(Image.open(png).convert("L"), float).copy()
        band = int(round(RULER_BAND / mpp)) # Y ruler (visual left), X ruler (visual bottom)
        edge = 6                            # frame border on the visual top/right
        a[:, :band] = 0
        a[-band:, :] = 0
        a[:, -edge:] = 0
        a[:edge, :] = 0
        return a

    # 1) aspect sanity: a 100x100 mm square must render square
    fig, ax = plt.subplots(figsize=(100 / MM_PER_INCH, 100 / MM_PER_INCH),
                           dpi=100)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(0, 100)
    ax.set_ylim(0, 100)
    ax.set_aspect("equal")
    ax.add_patch(plt.Rectangle((0, 0), 100, 100, facecolor="white"))
    ax.axis("off")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="black")
    plt.close(fig)
    buf.seek(0)
    sq = np.asarray(Image.open(buf).convert("L"), float)
    cols = np.where(np.max(sq, axis=0) > 128)[0]
    rows = np.where(np.max(sq, axis=1) > 128)[0]
    w_mm = (cols.max() - cols.min()) * mpp
    h_mm = (rows.max() - rows.min()) * mpp
    checks["aspect: 100mm square renders %.1f x %.1f mm (want 100x100, ±2)"
           % (w_mm, h_mm)] = abs(w_mm - 100) <= 2 and abs(h_mm - 100) <= 2

    # 2) front block geometry
    params = default_params(waist=700.0, hip=950.0, length=600.0,
                            hip_line=200.0, flare=0.0, ease=4.0, sa=10.0,
                            part="front")
    png = os.path.join(outdir, "selftest_skirt_front.png")
    sk_info = render_skirt(params, png, None, 100.0)
    w4 = 700 / 4 + 4 / 4
    h4 = 950 * 0.48 / 4 + 4 * 0.48 / 4
    pad = 60.0
    cursor = -pad * 0.5 + 40
    y_top = params.sa + pad * 0.5
    # expected piece extent in mm: width h4+sa (max width, at hip line)
    # measure at a row just below the waist (clear of notches): width
    # w(y)=w0+(h4-w0)*y/hip_line + sa, y from waist
    imgL = load_masked(png)
    # pre-shift canvas: waist line at y = y_top - sa = 30, hem at y = 30 - length
    row_for_canvas_y, col_for_canvas_x = px_map(sk_info)

    r_mid = row_for_canvas_y(30 - 100)  # 100 mm below waist line
    cols = np.where(imgL[r_mid] > 128)[0]
    meas_w = (cols.max() - cols.min()) * mpp
    # skirt_piece's side edge runs (w4+sa, +sa) -> (h4+sa, -hip_line), so interpolate THAT
    # edge (the old w4 + (h4-w4)*100/200 + sa ignored the SA corner and sat 1.4 mm off)
    expect_w = (w4 + params.sa) + (h4 - w4) * (params.sa + 100) / (params.sa + 200)
    checks["front width at 100mm below waist: %.1f mm (want %.1f, ±2)"
           % (meas_w, expect_w)] = abs(meas_w - expect_w) <= 2.0

    # hem width (straight: = h4 + sa), sampled 5 mm above the hem
    r_hem_zone = row_for_canvas_y(30 - 600 + 5)
    cols = np.where(imgL[r_hem_zone] > 128)[0]
    meas_hem = (cols.max() - cols.min()) * mpp
    expect_hem = h4 + params.sa
    checks["front hem width (straight): %.1f mm (want %.1f, ±2)"
           % (meas_hem, expect_hem)] = abs(meas_hem - expect_hem) <= 2.0

    # piece height: top edge (waist + SA) to hem = length + sa. Scan a
    # column band inside the piece; take the FIRST contiguous white run
    # (the piece) so the labels below the hem don't count.
    c_mid = col_for_canvas_x(cursor + 0.7 * (min(w4, h4) + params.sa))
    c_mid = max(10, min(imgL.shape[1] - 11, c_mid))
    band = imgL[:, c_mid - 10:c_mid + 11]
    rows = np.where(band.max(axis=1) > 128)[0]
    runs, start = [], rows[0]
    prev = rows[0]
    for r in rows[1:]:
        if r != prev + 1:
            runs.append((start, prev))
            start = r
        prev = r
    runs.append((start, prev))
    meas_h = (runs[0][1] - runs[0][0]) * mpp
    expect_h = 600.0 + params.sa
    checks["front piece height: %.1f mm (want %.1f, ±2)"
           % (meas_h, expect_h)] = abs(meas_h - expect_h) <= 2.0

    # 3) A-line flare: hem wider than hip (flare interpolates below hip line)
    params_f = default_params(waist=700.0, hip=950.0, length=600.0,
                              flare=40.0, part="front")
    png_f = os.path.join(outdir, "selftest_skirt_flare.png")
    skf_info = render_skirt(params_f, png_f, None, 100.0)
    imgL = load_masked(png_f)
    row_for_canvas_y, _ = px_map(skf_info)
    h4b = 950 * 0.48 / 4 + 4 * 0.48 / 4
    r_hem_zone = row_for_canvas_y(30 - 600 + 5)
    cols = np.where(imgL[r_hem_zone] > 128)[0]
    meas_flare = (cols.max() - cols.min()) * mpp
    expect_flare = h4b + 40.0 + params_f.sa
    checks["A-line hem width (+40mm flare): %.1f mm (want %.1f, ±2)"
           % (meas_flare, expect_flare)] = abs(meas_flare - expect_flare) <= 2.0

    # 4) waistband: cut length = waist + overlap + SA, cut height = 2*band_h + SA
    wb = default_wband(waist=700.0, overlap=50.0, band_h=40.0, sa=10.0)
    wb_L = wb.waist + wb.overlap + wb.sa
    wb_H = 2.0 * wb.band_h + wb.sa
    png_wb = os.path.join(outdir, "selftest_waistband.png")
    wb_info = render_waistband(wb, png_wb, 100.0)
    imgL = load_masked(png_wb)
    wb_row, wb_col = px_map(wb_info)       # piece spans x 0..L, y 0..H (pre-shift)
    # length: scan a row at mid-piece (label text is below the piece, y<0)
    cols = np.where(imgL[wb_row(wb_H / 2)] > 128)[0]
    meas_wb_l = (cols.max() - cols.min()) * mpp
    checks["waistband cut length: %.1f mm (want %.1f, ±2)"
           % (meas_wb_l, wb_L)] = abs(meas_wb_l - wb_L) <= 2.0
    # cut height: topmost contiguous white run in a mid-width column
    c_wb = wb_col(wb_L / 2)
    band = imgL[:, max(0, c_wb - 10):c_wb + 11]
    rows = np.where(band.max(axis=1) > 128)[0]
    runs, start = [], rows[0]
    prev = rows[0]
    for r in rows[1:]:
        if r != prev + 1:
            runs.append((start, prev))
            start = r
        prev = r
    runs.append((start, prev))
    meas_wb_h = (runs[0][1] - runs[0][0]) * mpp
    checks["waistband cut height: %.1f mm (want %.1f, ±2)"
           % (meas_wb_h, wb_H)] = abs(meas_wb_h - wb_H) <= 2.0

    # 5) vest: piece geometry (white runs on the rendered PNG)
    def vruns(band):
        rows = np.where(band.max(axis=1) > 128)[0]
        if len(rows) == 0:
            return []
        runs, start, prev = [], rows[0], rows[0]
        for r in rows[1:]:
            if r != prev + 1:
                runs.append((start, prev)); start = r
            prev = r
        runs.append((start, prev))
        return runs

    pv = default_vest()
    png_v = os.path.join(outdir, "selftest_vest.png")
    v_info = render_vest(pv, png_v, 100.0)
    imgV = load_masked(png_v)
    _, voff, vx0, vx1, vy0, vy1 = vest_canvas(pv)   # voff = pre-shift offsets
    vrow, vcol = px_map(v_info)
    ac, ad, L = pv.across_c, pv.arm_depth, pv.length
    zw, fw = pv.zip_w / 2.0, pv.facing_w
    oy1 = voff["BACK"][1]
    oy2 = voff["ZIP FACING R"][1]

    # piece extent on a row: the black GRAIN / "ZIP HERE" marks split the white,
    # so take the whole piece (stop at the first inter-piece gap > thresh)
    def extent_left(row, thresh=35.0):
        cols = np.where(row > 128)[0]
        left, right = cols[0], cols[0]
        for i in range(1, len(cols)):
            if cols[i] - cols[i-1] > thresh / mpp:
                break
            right = cols[i]
        return (right - left) * mpp

    def extent_right(row, thresh=35.0):
        cols = np.where(row > 128)[0]
        right, left = cols[-1], cols[-1]
        for i in range(len(cols) - 1, 0, -1):
            if cols[i] - cols[i-1] > thresh / mpp:
                left = cols[i]
                break
            left = cols[i]
        return (right - left) * mpp

    r_under = vrow(oy1 + ad)
    back_w = extent_left(imgV[r_under])
    checks["vest BACK width @ underarm: %.1f mm (want %.0f, ±3)"
           % (back_w, 2*ac)] = abs(back_w - 2*ac) <= 3.0

    c_back = vcol(voff["BACK"][0])
    back_h = (vruns(imgV[:, c_back - 10:c_back + 11])[0][1]
              - vruns(imgV[:, c_back - 10:c_back + 11])[0][0]) * mpp
    checks["vest BACK height: %.1f mm (want %.0f, ±3)"
           % (back_h, L)] = abs(back_h - L) <= 3.0

    r_hem = vrow(oy1 + L - 5)
    front_w = extent_right(imgV[r_hem])
    checks["vest FRONT R width @ hem: %.1f mm (want %.0f, ±3)"
           % (front_w, pv.across_h - zw)] = abs(front_w - (pv.across_h - zw)) <= 3.0

    r_fac = vrow(oy2 + L / 2)
    fac_w = extent_right(imgV[r_fac])
    checks["vest ZIP FACING width: %.1f mm (want %.0f, ±3)"
           % (fac_w, fw)] = abs(fac_w - fw) <= 3.0

    # vest layouts: pieces must never touch (each is cut separately); bbox gap >= 35 mm,
    # the inter-piece threshold the width gates rely on
    vp = dict(vest_pieces(pv))
    min_gap = float("inf")
    for g in ("all", "back", "fronts"):
        bb = []
        for n, (ox, oy) in vest_layout(pv, g).items():
            xs = [q[0] + ox for q in vp[n].points()]
            ys = [q[1] + oy for q in vp[n].points()]
            bb.append((min(xs), max(xs), min(ys), max(ys)))
        for i in range(len(bb)):
            for j in range(i + 1, len(bb)):
                a, b = bb[i], bb[j]
                min_gap = min(min_gap, max(max(a[0], b[0]) - min(a[1], b[1]),
                                           max(a[2], b[2]) - min(a[3], b[3])))
    checks["vest layouts: min gap between pieces %.1f mm (want >= 35)" % min_gap] = \
        min_gap >= 35.0

    # 6) collar: the sampled inner arc must equal the neck measurement, and the
    #    rendered band thickness at CF must equal finished stand + SA.
    pc = default_collar()
    outline_c, refs_c = collar_piece(pc.neck_half, pc.collar_stand, pc.sa)
    checks["collar inner arc length: %.1f mm (want neck half %.0f, ±2)"
           % (refs_c["inner_len"], pc.neck_half)] = \
        abs(refs_c["inner_len"] - pc.neck_half) <= 2.0
    png_c = os.path.join(outdir, "selftest_collar.png")
    c_info = render_collar(pc, png_c, 100.0)
    imgC = load_masked(png_c)
    crow, ccol = px_map(c_info)
    t_end = np.deg2rad(95.0); R = pc.neck_half / t_end; ro = R + pc.collar_stand + pc.sa
    band_c = imgC[:, max(1, ccol(R * np.cos(t_end)) - 6):ccol(R * np.cos(t_end)) + 7]
    runs_c = vruns(band_c)
    meas_thick = (runs_c[0][1] - runs_c[0][0]) * mpp if runs_c else 0.0
    checks["collar band thickness at CF: %.1f mm (want stand+SA %.0f, ±3)"
           % (meas_thick, pc.collar_stand + pc.sa)] = \
        abs(meas_thick - (pc.collar_stand + pc.sa)) <= 3.0

    # 7) jacket: the set-in-sleeve invariant — cap arc must equal armhole circumference.
    pj = default_jacket(); pieces_j, refs_j = jacket_pieces(pj)
    checks["sleeve cap arc == armhole/side: %.1f vs %.1f mm (±5)"
           % (refs_j["cap_arc_full"], refs_j["armhole_per_side"])] = \
        abs(refs_j["cap_arc_full"] - refs_j["armhole_per_side"]) <= 5.0
    checks["quarter-chest derivation: back_half==front_body==q (%.1f), 4q==chest+ease"
           % refs_j["quarter_chest"]] = \
        abs(4 * refs_j["quarter_chest"] - (pj.chest + pj.ease)) <= 0.01 and \
        abs(refs_j["back_half"] - refs_j["front_body"]) <= 0.01
    checks["jacket layout = BACK + FRONT L/R + SLEEVE (4 pieces)"] = \
        len(pieces_j) == 4 and set(pieces_j) == {"BACK", "FRONT L", "FRONT R", "SLEEVE"}

    png_j = os.path.join(outdir, "selftest_jacket.png")
    j_info = render_jacket(pj, png_j, 100.0)
    imgJ = load_masked(png_j)
    jrow, _ = px_map(j_info)
    # BACK width at mid-body, measured below the GRAIN glyph so black text can't split the run;
    # sides are straight here so the contiguous white run equals q + SA.
    row_mid = imgJ[jrow(-(pj.back_len + pj.sa) * 0.8)]
    cols = np.where(row_mid > 128)[0]
    left, right = cols[0], cols[0]
    for i in range(1, len(cols)):
        if cols[i] - cols[i - 1] > 35.0 / mpp:
            break
        right = cols[i]
    meas_back_w = (right - left) * mpp
    checks["jacket BACK width at mid-body: %.1f mm (want q+SA %.1f, ±3)"
           % (meas_back_w, refs_j["quarter_chest"] + pj.sa)] = \
        abs(meas_back_w - (refs_j["quarter_chest"] + pj.sa)) <= 3.0

    # 8) make-vest CLI: every documented flag must parse and every group must render
    #    (10-10 the pocket flags were missing from argparse and make-vest crashed).
    cli_ok, cli_err = True, ""
    for grp in ("all", "back", "fronts", "pockets"):
        png_cli = os.path.join(outdir, "selftest_vest_cli_%s.png" % grp)
        try:
            a = build_parser().parse_args(
                ["make-vest", "--group", grp, "--pockets", "on", "--pocket_w", "165",
                 "--pocket_h", "180", "--corner_r", "25", "--pocket_top", "240",
                 "--pocket_inset", "45", "--out", png_cli])
            with open(os.devnull, "w") as dn:
                so, sys.stdout = sys.stdout, dn
                try:
                    rc = a.fn(a)
                finally:
                    sys.stdout = so
            if rc not in (None, 0) or not os.path.exists(png_cli):
                cli_ok, cli_err = False, "%s: rc %s" % (grp, rc)
        except (Exception, SystemExit) as e:
            cli_ok, cli_err = False, "%s: %r" % (grp, e)
    checks["make-vest CLI: pocket flags parse, groups all/back/fronts/pockets render%s"
           % ((" (" + cli_err + ")") if cli_err else "")] = cli_ok
    pg = vest_layout(pv, "pockets")
    vp_all = dict(vest_pieces(pv))
    bbs = []
    for n_, (ox, oy) in pg.items():
        xs_ = [q[0] + ox for q in vp_all[n_].points()]
        bbs.append((min(xs_), max(xs_)))
    pk_gap = max(bbs[0][0], bbs[1][0]) - min(bbs[0][1], bbs[1][1])
    checks["vest pockets group: gap between pocket pieces %.1f mm (want >= 35)" % pk_gap] = \
        pk_gap >= 35.0

    for name, ok in checks.items():
        print("  [%s] %s" % ("PASS" if ok else "FAIL", name))
    ok_all = all(checks.values())
    print("HEADLESS %s" % ("PASS" if ok_all else "FAIL"))
    return 0 if ok_all else 1


def main():
    args = build_parser().parse_args()
    return args.fn(args)


def build_parser():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    mk = sub.add_parser("make-skirt")
    mk.add_argument("--waist", type=float, default=700.0,
                    help="waist circumference mm")
    mk.add_argument("--hip", type=float, default=950.0,
                    help="hip circumference mm")
    mk.add_argument("--length", type=float, default=600.0,
                    help="waist-to-hem length mm")
    mk.add_argument("--hip_line", type=float, default=200.0,
                    help="waist-to-hip-line mm")
    mk.add_argument("--flare", type=float, default=0.0,
                    help="extra hem width per quarter mm (A-line)")
    mk.add_argument("--ease", type=float, default=4.0,
                    help="ease added to the 4-way block mm")
    mk.add_argument("--sa", type=float, default=10.0,
                    help="seam allowance mm")
    mk.add_argument("--part", choices=("front", "back", "both"),
                    default="both")
    mk.add_argument("--dpi", type=float, default=100.0)
    mk.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "out",
        "skirt.png"))
    mk.add_argument("--svg")
    mk.set_defaults(fn=cmd_make_skirt)
    mw = sub.add_parser("make-waistband")
    mw.add_argument("--waist", type=float, default=700.0,
                    help="waist circumference mm (must match the skirt)")
    mw.add_argument("--overlap", type=float, default=50.0,
                    help="closure overlap mm (hook & bar)")
    mw.add_argument("--band_h", type=float, default=40.0,
                    help="finished waistband height mm (piece cut at 2x + SA)")
    mw.add_argument("--sa", type=float, default=10.0,
                    help="seam allowance mm")
    mw.add_argument("--out", default=os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "..", "out",
        "waistband.png"))
    mw.set_defaults(fn=cmd_make_waistband)
    mv = sub.add_parser("make-vest",
                        help="XXL men's zip-front vest (BACK + FRONT L/R + 2 facings)")
    mv.add_argument("--across_c", type=float, default=300.0,
                    help="centre-to-side at the chest/underarm mm")
    mv.add_argument("--across_h", type=float, default=295.0,
                    help="centre-to-side at the hem mm")
    mv.add_argument("--shoulder_half", type=float, default=220.0,
                    help="shoulder width per side mm (full = 2x)")
    mv.add_argument("--shoulder_drop", type=float, default=30.0,
                    help="shoulder point depth mm")
    mv.add_argument("--arm_depth", type=float, default=215.0,
                    help="armhole depth below the high point mm")
    mv.add_argument("--length", type=float, default=620.0,
                    help="high point to hem mm")
    mv.add_argument("--zip_w", type=float, default=90.0,
                    help="total front opening width mm")
    mv.add_argument("--zip_top", type=float, default=70.0,
                    help="front-neckline depth at centre mm")
    mv.add_argument("--facing_w", type=float, default=40.0,
                    help="zipper-facing width mm")
    mv.add_argument("--sa", type=float, default=15.0,
                    help="seam allowance mm")
    mv.add_argument("--pockets", choices=["on", "off"], default="on",
                    help="patch pockets: cut pieces + placement outlines on the fronts")
    mv.add_argument("--pocket_w", type=float, default=165.0,
                    help="finished patch-pocket width mm")
    mv.add_argument("--pocket_h", type=float, default=180.0,
                    help="finished patch-pocket height mm")
    mv.add_argument("--corner_r", type=float, default=25.0,
                    help="rounded bottom-corner radius mm")
    mv.add_argument("--pocket_top", type=float, default=240.0,
                    help="pocket top edge below the high point mm")
    mv.add_argument("--pocket_inset", type=float, default=45.0,
                    help="pocket edge nearest CF, measured from CF mm")
    mv.add_argument("--group", choices=["all", "back", "fronts", "pockets"],
                    default="all",
                    help="which pieces to lay out: all (5 + pockets), back (BACK alone), "
                         "fronts (FRONT L/R + 2 facings, pockets as placement outlines), "
                         "or pockets (the 2 cut pocket pieces). Use back/fronts/pockets "
                         "to keep each projected frame small.")
    mv.add_argument("--dpi", type=float, default=100.0)
    mv.add_argument("--out", default=None,
                    help="output PNG (default: vest.png / vest_<group>.png)")
    mv.set_defaults(fn=cmd_make_vest)
    mc = sub.add_parser("make-collar",
                        help="stand-up collar on fold (CUT 1 ON FOLD)")
    mc.add_argument("--neck_half", type=float, default=210.0,
                    help="half neck circumference mm")
    mc.add_argument("--collar_stand", type=float, default=35.0,
                    help="finished stand height mm")
    mc.add_argument("--overlap", type=float, default=40.0,
                    help="closure overlap at CF mm (band extends past centre-front)")
    mc.add_argument("--sa", type=float, default=10.0, help="seam allowance mm")
    mc.add_argument("--dpi", type=float, default=100.0)
    mc.add_argument("--out", default=None)
    mc.set_defaults(fn=cmd_make_collar)
    mj = sub.add_parser("make-jacket",
                        help="sport-coat block: BACK on fold + FRONT L/R + SLEEVE")
    mj.add_argument("--chest", type=float, default=1000.0,
                    help="chest circumference mm")
    mj.add_argument("--ease", type=float, default=60.0, help="ease added to the block mm")
    mj.add_argument("--back_len", type=float, default=480.0, help="high point to hem mm")
    mj.add_argument("--front_len", type=float, default=470.0, help="shoulder point to hem mm")
    mj.add_argument("--shoulder_half", type=float, default=215.0, help="shoulder width per side mm")
    mj.add_argument("--shoulder_drop", type=float, default=35.0, help="shoulder point depth mm")
    mj.add_argument("--arm_depth", type=float, default=215.0,
                    help="vertical semi-axis of the armhole quarter-ellipse, measured from the "
                         "SHOULDER POINT (not the high point) — must match how jacket_pieces draws it")
    mj.add_argument("--neck_back", type=float, default=95.0, help="back neckline width mm")
    mj.add_argument("--button_stand", type=float, default=25.0, help="front button stand / overlap mm")
    mj.add_argument("--bicep", type=float, default=380.0, help="bicep circumference mm (drives cap width)")
    mj.add_argument("--wrist", type=float, default=240.0, help="wrist circumference mm")
    mj.add_argument("--sleeve_len", type=float, default=600.0, help="cap top to cuff mm")
    mj.add_argument("--cap_h_factor", type=float, default=0.64,
                    help="cap height as a fraction of arm depth (drives cap arc)")
    mj.add_argument("--sa", type=float, default=15.0, help="seam allowance mm")
    mj.add_argument("--dpi", type=float, default=100.0)
    mj.add_argument("--out", default=None)
    mj.set_defaults(fn=cmd_make_jacket)
    st = sub.add_parser("selftest")
    st.set_defaults(fn=cmd_selftest)
    return ap


if __name__ == "__main__":
    sys.exit(main() or 0)
