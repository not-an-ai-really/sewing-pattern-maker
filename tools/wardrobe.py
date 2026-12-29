#!/usr/bin/env python3
"""
wardrobe.py — build the made-to-measure wardrobe: projector-ready pattern pieces, cutting
layouts, and an illustrated cutting + sewing booklet per garment.

    python tools\\wardrobe.py                          # every garment
    python tools\\wardrobe.py --only shirt pants       # some garments
    python tools\\wardrobe.py --check                  # seam checks only, no files

Measurements: the person open in the app (default_measurements). Output: out\\wardrobe\\ —
    index.html                       start here: garments, measurements, how to project
    <garment>\\<garment>.html         the booklet: materials, cut table, cutting layouts,
                                     numbered steps with diagrams
    <garment>\\pieces\\*.png           one TRUE 1:1 PNG per piece (100 dpi, inside the 36 in
                                     inch gauge; dpi + piece window stored in the PNG)
    <garment>\\layout_<fabric>.png    cutting layout on the folded fabric
    <garment>\\steps\\step_NN.png      step diagrams
    build_log.txt                    seam checks + pixel checks

Project the pieces with keystone.py tile (it reads the dpi and piece window from each PNG
and splits pieces bigger than your projected area into tiles with registration marks).
Pattern marks: CUT line = white edge; STITCH line = grey dashed; notches = black ticks
with a LETTER (same letter on two pieces = sew those points together); "STEP n to X" along
an edge = which booklet step sews that edge, and to which piece.
"""
import argparse
import html
import urllib.parse
import io
import json
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.path import Path as MplPath
import numpy as np
from PIL import Image, PngImagePlugin

import labels as label_layout
import lengths
import rulers as pt          # gauge_canvas / draw_inch_rulers / RULER_BAND
from drafting import unit, signed_area, offset_outline, plen, cut_lines, hline_inside, MM_PER_IN
from garments import BUILDERS
from output_safety import failed_checks, mark_warning, remove_dir, replace_dir
from version import APP_VERSION
import fit
import sewn

DPI = 100.0


def app_data_home():
    """(folder, last person) of the app's own data, when this is the .exe (or the app has
    been used on this computer): Documents\\Sewing Patterns. None when neither is true."""
    import folders
    base = folders.base()                                    # as app.data_dir does
    if not (getattr(sys, "frozen", False) or os.path.isdir(base)):
        return None, None
    who = None
    try:
        with open(os.path.join(base, "settings.json"), encoding="utf-8") as f:
            who = (json.load(f) or {}).get("person")
    except (OSError, ValueError):
        pass
    return base, who


def default_measurements():
    """The file a tool drafts from when --measurements is not given: what is typed in the app,
    for the person it has open, else its Sample woman or Sample man (the app's own order).
    models/measurements.json only where the app has never been used. Self-tests must name
    their file: this one changes whenever somebody edits a measurement."""
    base, who = app_data_home()
    if base:
        for name in (who, "Sample woman", "Sample man"):
            p = os.path.join(base, "people", "%s.json" % name)
            if name and os.path.exists(p):
                return p
    return os.path.join(PROJECT, "models", "measurements.json")


def default_out():
    """Where a command-line tool writes when --out is not given: the app's own folder for
    the last person (in the .exe), else out/wardrobe."""
    if not getattr(sys, "frozen", False):
        return os.path.join(PROJECT, "out", "wardrobe")
    base, who = app_data_home()
    if base:
        return os.path.join(base, who or "patterns")
    return os.path.join(PROJECT, "out", "wardrobe")


def _fast_len(n):
    """The next length >= n that an FFT is quick at (only the factors 2, 3 and 5)."""
    while True:
        k = n
        for p in (2, 3, 5):
            while k % p == 0:
                k //= p
        if k == 1:
            return n
        n += 1


def overlaps(occ, masks):
    """How much of each mask would lie on what is taken, for every place it fits in (rows, columns of its top left cell).
    By FFT (numpy only; so the packaged app doesn't need scipy). The transform is no larger than `occ`: what wraps round falls outside
    the places looked at."""
    s = tuple(_fast_len(n) for n in occ.shape)
    F = np.fft.rfft2(np.asarray(occ, np.float64), s)
    for m in masks:
        h, w = m.shape
        yield np.fft.irfft2(F * np.fft.rfft2(np.asarray(m[::-1, ::-1], np.float64), s), s)[h - 1:occ.shape[0], w - 1:occ.shape[1]]
GREY = (0.45, 0.45, 0.45)
SEW_COLOURS = ["#d62728", "#1f77b4", "#2ca02c", "#ff7f0e", "#9467bd", "#8c564b",
               "#e377c2", "#17becf"]


# ------------------------------------------------------------------ piece rendering
#
# Everything is sized to be read ON THE FABRIC from standing height, through a projector
# that shows roughly 0.5-0.7 mm per display pixel: text >= 6 mm (17 pt at 100 dpi;
# 1 pt = 0.35 mm), piece IDs >= 12 mm, lines >= 0.75 mm. Line widths below are PIXELS at
# DPI (= 0.254 mm each).

STYLE = {
    "ref":    dict(color=GREY, lw=2.5, ls=(0, (2, 3))),
    "fold":   dict(color="black", lw=2.5, ls=(0, (8, 4))),
    "cf":     dict(color="black", lw=2.5, ls=(0, (12, 3, 2, 3))),
    "roll":   dict(color="black", lw=3.0, ls=(0, (12, 3, 2, 3))),
    "place":  dict(color="black", lw=3.0, ls=(0, (5, 3))),
    "pocket": dict(color="black", lw=4.0, ls="-"),
    "slit":   dict(color="black", lw=4.0, ls="-"),
    "dart":   dict(color="black", lw=3.5, ls="-"),
    "crease": dict(color="black", lw=2.5, ls=(0, (14, 4))),
    "balance": dict(color="black", lw=3.0, ls=(0, (16, 4, 3, 4))),   # muslin balance lines
    "match":  dict(color="black", lw=2.5, ls=(0, (2, 2, 10, 2))),     # stripes / plaids meet here
    "adjust": dict(color="black", lw=1.6, ls="-"),                     # lengthen / shorten lines
    "mark":   dict(color="black", lw=2.0, ls="-"),                     # drawn by hand or from a file; so is any style not named here
}


def _pt_lw(px):
    return px * 72.0 / DPI


def draw_piece(ax, pc, ox, oy, paper=False, texts=True, window=None, lay=None):
    """Draw one piece at offset (ox, oy) in mm. Default: projector style (white piece on a
    black ground, big text). paper=True: heavy black cut line on white paper, the other
    lines at 0.7x, the stitching line thin and grey so the cut line is the one that stands
    out. texts=False leaves every word out: paper.py places them itself, page by page. Otherwise
    labels.py places them here, inside window (x0, y0, x1, y1) when that is given, and the placed labels
    are returned. lay: the labels placed already, for where the grain arrow goes."""
    T = lambda p: (p[0] + ox, p[1] + oy)
    ink = "black" if paper else "white"           # cut line
    lk = 0.55 if paper else 1.0                   # line scale
    ax.add_patch(plt.Polygon([T(p) for p in pc.cutline], closed=True, facecolor="white",
                             edgecolor=ink, lw=2.4 if paper else _pt_lw(2), joinstyle="miter",
                             zorder=1))
    seam = [T(p) for p in pc.seam] + [T(pc.seam[0])]
    ax.plot([q[0] for q in seam], [q[1] for q in seam], color=(0.4, 0.4, 0.4) if paper else GREY,
            lw=1.1 if paper else _pt_lw(4), ls=(0, (5, 3)), zorder=2)
    for pts, st in pc.lines:
        s = STYLE.get(st, STYLE["mark"])
        ax.plot([T(p)[0] for p in pts], [T(p)[1] for p in pts], color=s["color"],
                lw=_pt_lw(s["lw"] * lk), ls=s["ls"], zorder=3)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    for npnt, letter, double in pc.notches:
        for p0, p1 in pc.ticks(npnt, double):
            ax.plot([T(p0)[0], T(p1)[0]], [T(p0)[1], T(p1)[1]], color="black", lw=_pt_lw(5 * lk), zorder=4)
    for (p, r) in pc.buttons:
        ax.add_patch(plt.Circle(T(p), r, fill=False, edgecolor="black", lw=_pt_lw(3 * lk), zorder=4))
        ax.plot([T(p)[0] - 3, T(p)[0] + 3], [T(p)[1], T(p)[1]], color="black", lw=_pt_lw(3 * lk), zorder=4)
    for (a, b_) in pc.holes:
        ax.plot([T(a)[0], T(b_)[0]], [T(a)[1], T(b_)[1]], color="black", lw=_pt_lw(5 * lk), zorder=4)
        d = unit(np.asarray(b_) - np.asarray(a))
        n = np.array([-d[1], d[0]]) * 4
        for e in (a, b_):
            ax.plot([T(e - n)[0], T(e + n)[0]], [T(e - n)[1], T(e + n)[1]], color="black", lw=_pt_lw(4 * lk), zorder=4)
    for (a, b_) in pc.fold:
        d = unit(np.asarray(b_) - np.asarray(a))
        n_in = -sgn * np.array([d[1], -d[0]])
        ax.plot(*zip(T(np.asarray(a) + n_in * 3), T(np.asarray(b_) + n_in * 3)),
                color="black", lw=_pt_lw(4 * lk), zorder=4)
    if texts:
        lay = label_layout.Layout([window] if window else None, up=1.0 if paper else label_layout.PROJECT, ground="white" if paper else "black")
        lay.add_piece(pc, ox, oy)
        lay.solve()
    if pc.grain is not None:
        g0, g1 = lay.grain(pc) if lay is not None else pc.grain
        ax.annotate("", xy=T(g1), xytext=T(g0),
                    arrowprops=dict(arrowstyle="<->,head_width=0.5,head_length=0.9", color="black",
                                    lw=1.1 if paper else 2.6), zorder=5)
    if not texts:
        return None
    lay.draw(ax)
    return lay


def clip_all(ax, clip):
    """Clip everything on the axes to the patch `clip`, including text. Text made with
    ax.text is NOT clipped by default (clip_on=False), so a label that crosses the edge of
    a page or a tile would otherwise be drawn in full outside it; its white box and any
    annotation arrow need clipping too."""
    for art in list(ax.patches) + list(ax.lines) + list(ax.texts):
        art.set_clip_on(True)
        art.set_clip_path(clip)
        bp = getattr(art, "get_bbox_patch", lambda: None)()
        if bp is not None:
            bp.set_clip_on(True)
            bp.set_clip_path(clip)
        arrow = getattr(art, "arrow_patch", None)
        if arrow is not None:
            arrow.set_clip_on(True)
            arrow.set_clip_path(clip)


def render_piece(pc, out_png):
    """One piece, TRUE 1:1 at DPI inside the inch gauge. The PNG carries its dpi (pHYs) and
    the piece window (pattern:content_px) so keystone.py can fit and tile it."""
    bx0, bx1, by0, by1 = pc.bbox
    x0, x1, y0, y1 = bx0 - 20, bx1 + 20, by0 - 20, by1 + 20
    gx0, vtop, gx1, vbottom, sx, sy = pt.gauge_canvas(x0, x1, y0, y1 + 60, invert_y=True)
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_IN, (vbottom - vtop) / MM_PER_IN), dpi=DPI)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    clip = plt.Rectangle((x0 + sx, y0 + sy), x1 - x0, y1 - y0 + 60, transform=ax.transData)
    lay = draw_piece(ax, pc, sx, sy, window=(x0 + sx, y0 + sy, x1 + sx, y1 + sy))
    clip_all(ax, clip)
    ax.text(x0 + sx, y1 + sy + 30, "%s — %s %s — %s — %s1:1 @ %d dpi — cut on the white edge, "
            "stitch on the grey dashes" % (pc.garment, pc.id, pc.name, pc.cut_text(),
                                           (pc.stamp + " — ") if getattr(pc, "stamp", None) else "", DPI),
            color="white", fontsize=20, va="center")
    pt.draw_inch_rulers(ax, DPI, grid=False)
    mpp = MM_PER_IN / DPI
    exp_w = int(round((gx1 - gx0) / mpp))
    exp_h = int(round((vbottom - vtop) / mpp))
    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor="black")
    plt.close(fig)
    buf.seek(0)
    img = Image.open(buf).convert("RGB")
    if img.size != (exp_w, exp_h):
        img = img.resize((exp_w, exp_h))
    col = lambda x: int(round((x + sx - gx0) / mpp))
    row = lambda y: int(round((y + sy - vtop) / mpp))
    meta = PngImagePlugin.PngInfo()
    # the piece window excludes the caption line under it: keystone.py tile crops to this
    # window and adds its own caption + rulers
    meta.add_text("pattern:content_px", "%d,%d,%d,%d" % (col(x0), row(y0), col(x1), row(y1)))
    meta.add_text("pattern:label", "%s %s" % (pc.id, pc.name))
    if getattr(pc, "stamp", None):
        meta.add_text("pattern:stamp", pc.stamp)
    img.save(out_png, dpi=(DPI, DPI), pnginfo=meta)
    name = next(d for d in lay.placed if d["kind"] == "id")
    return dict(file=out_png, gx0=gx0, vtop=vtop, sx=sx, sy=sy, name=(name["c"][0] - sx, name["c"][1] - sy, name["rot"]))


def pixel_check(info, pc):
    """Measure the rendered piece in the PNG (rulers masked) vs the drafted cut line bbox."""
    mpp = MM_PER_IN / DPI
    a = np.asarray(Image.open(info["file"]).convert("L"), float)
    band = int(round(pt.RULER_BAND / mpp))
    a[:, :band] = 0
    a[-band:, :] = 0
    a[:, -6:] = 0
    a[:6, :] = 0
    col = lambda x: int(round((x + info["sx"] - info["gx0"]) / mpp))
    row = lambda y: int(round((y + info["sy"] - info["vtop"]) / mpp))
    bx0, bx1, by0, by1 = pc.bbox
    sub = a[max(0, row(by0) - 8):row(by1) + 8, max(0, col(bx0) - 8):col(bx1) + 8] > 200
    rows = np.where(sub.any(axis=1))[0]
    cols = np.where(sub.any(axis=0))[0]
    # the ID label must be visible: count black pixels in a 60 x 30 mm window where it was
    # placed (guards against a text-size regression drawing labels at size 0)
    lab, turned = info["name"][:2], info["name"][2]
    hw, hh = (30, 15) if turned == 0 else (15, 30)
    win = a[max(0, row(lab[1] - hh)):row(lab[1] + hh), max(0, col(lab[0] - hw)):col(lab[0] + hw)]
    label_px = int((win < 60).sum())
    return ((cols.max() - cols.min()) * mpp, (rows.max() - rows.min()) * mpp, bx1 - bx0, by1 - by0,
            label_px)


# ------------------------------------------------------------------ cutting layouts

RES = 5.0          # layout raster, mm per cell
GAP = 1            # cells kept clear around each piece


def _oriented(pc, how, nap=False):
    """Candidate placements of a piece's cut line with the grain along the fabric length
    (+x). Returns [(poly mm, fold-ok?, map)]; poly is shifted so its bbox starts at (0, 0)
    and map(point) takes a point of the piece to the same place on poly.
    Grain may run either way (no nap); pair/two/fold pieces may also be flipped, since
    the double layer gives both mirror images anyway. nap=True (napped fabric, one-way
    print): every piece keeps its top toward the same end of the fabric, so no 180 degree
    turn; a flip across the length is still fine (it keeps the top end)."""
    g0, g1 = pc.grain if pc.grain is not None else ((0, 0), (0, 1))
    gd = np.asarray(g1, float) - np.asarray(g0, float)
    base = -math.atan2(gd[1], gd[0]) + (math.radians(45) if how == "bias" else 0.0)
    cut = np.array(pc.cutline)
    fold_pts = np.array([q for a, b in pc.fold for q in (a, b)]) if pc.fold else None
    out = []
    flips = (1, -1) if how in ("pair", "two", "fold") else (1,)
    for extra in ((0.0,) if nap else (0.0, math.pi)):
        c, s = math.cos(base + extra), math.sin(base + extra)
        Rm = np.array([[c, -s], [s, c]])
        for fl in flips:
            F = np.diag([1.0, fl])
            poly = cut @ Rm.T @ F.T
            lo = poly.min(axis=0)
            poly = poly - lo
            ok = True
            if how == "fold":
                fp = fold_pts @ Rm.T @ F.T - lo
                ok = bool(np.all(np.abs(fp[:, 1]) < 2.0))     # fold edge on y = 0
            out.append((poly, ok, (lambda q, Rm=Rm, F=F, lo=lo: np.asarray(q, float) @ Rm.T @ F.T - lo)))
    return out


MATCH_ORDER = "ABCDEFGHJKLMNPQRSTUVWXYZ"     # side seam (A) first, then the armhole notches


def _match_point(pc, phase):
    """The notch of pc to match to the repeat: the first letter (MATCH_ORDER) that a piece
    already laid out also has, as (letter, point); None when there is none yet."""
    have = {}
    for p_, letter, _ in pc.notches:
        if letter and letter not in have:
            have[letter] = p_
    for letter in MATCH_ORDER:
        if letter in have and letter in phase:
            return letter, have[letter]
    return None


def _phase_err(v, ph, rep_):
    """Signed distance from v to the nearest position with phase ph on a repeat rep_."""
    e = (v - ph) % rep_
    return e - rep_ if e > rep_ / 2 else e


def _raster(poly):
    w = int(math.ceil(poly[:, 0].max() / RES)) + 1
    h = int(math.ceil(poly[:, 1].max() / RES)) + 1
    xs, ys = np.meshgrid((np.arange(w) + 0.5) * RES, (np.arange(h) + 0.5) * RES)
    m = MplPath(poly).contains_points(np.c_[xs.ravel(), ys.ravel()]).reshape(h, w)
    big = np.zeros((h + 2 * GAP, w + 2 * GAP), bool)
    for dy in range(-GAP, GAP + 1):
        for dx in range(-GAP, GAP + 1):
            big[GAP + dy:GAP + dy + h, GAP + dx:GAP + dx + w] |= m
    return big


def _ways(pc, how, nap):
    """The ways a piece may lie, each with the cells it takes: [(mask, outline, transform)]."""
    out = []
    for poly, fold_ok, tmap in _oriented(pc, how, nap):
        if fold_ok:
            msk = _raster(poly)
            out.append((msk[GAP:] if how == "fold" else msk, poly, tmap))        # the fold edge sits right on the fold
    return out


def _pack_once(order, rows, cols, nap=False, match=None, ways=None):
    """match: None, or (repeat along the length mm, repeat across mm): each piece's matching
    notch (_match_point) lands on the same phase of the stripes as the notch of the same
    letter on a piece laid out before it (across: not for fold pieces, whose fold fixes it)."""
    occ = np.zeros((rows, cols), np.float32)
    placed = []
    phase = {}                                   # notch letter -> (x phase, y phase)
    # A piece goes as far left as it can, and just past everything laid so far it always can: no further is looked (stripes:
    # one repeat further, where every phase comes by). The length of the cloth does not cost time that way.
    end, more = 0, (int(math.ceil(match[0] / RES)) + 2 if match and match[0] else 0)
    for pc, how in order:
        best = None
        mp = _match_point(pc, phase) if match else None
        ways = {} if ways is None else ways
        if (id(pc), how) not in ways:
            ways[id(pc), how] = _ways(pc, how, nap)
        fits = [v for v in ways[id(pc), how] if v[0].shape[0] <= rows and v[0].shape[1] <= cols]
        reach = min(cols, end + more + max([v[0].shape[1] for v in fits] or [0]))
        for (msk, poly, tmap), ov in zip(fits, overlaps(occ[:, :reach], [v[0] for v in fits])):
            h, w = msk.shape
            free = ov < 0.5
            if how == "fold":
                free[1:, :] = False
            cand = np.argwhere(free)
            if not len(cand):
                continue
            corr = np.zeros((len(cand), 2))
            if mp is not None:
                q = tmap(mp[1])
                fx, fy = phase[mp[0]]
                keep = np.ones(len(cand), bool)
                if match[0]:
                    ex = ((cand[:, 1] + GAP) * RES + q[0] - fx) % match[0]
                    ex = np.where(ex > match[0] / 2, ex - match[0], ex)
                    keep &= np.abs(ex) <= RES / 2 + 1e-6
                    corr[:, 0] = -ex
                if match[1] and how != "fold":
                    ey = ((cand[:, 0] + GAP) * RES + q[1] - fy) % match[1]
                    ey = np.where(ey > match[1] / 2, ey - match[1], ey)
                    keep &= np.abs(ey) <= RES / 2 + 1e-6
                    corr[:, 1] = -ey
                if keep.any():
                    cand, corr = cand[keep], corr[keep]
            # leftmost resulting right edge, then leftmost, then nearest the fold
            k = np.lexsort((cand[:, 0], cand[:, 1], cand[:, 1] + w))[0]
            r, c = cand[k]
            score = (c + w, c, r)
            if best is None or score < best[0]:
                best = (score, r, c, msk, poly, tmap, corr[k])
        if best is None and how == "fold" and not ways[id(pc), how]:
            raise RuntimeError("%s is cut on the fold, but its fold edge does not run along its grain arrow: turn the arrow, or "
                               "do not cut it on the fold (Piece options)" % pc.ref)
        if best is None:
            raise RuntimeError("%s does not fit a %.0f mm wide layout" % (pc.ref, rows * RES))
        _, r, c, msk, poly, tmap, corr = best
        occ[r:r + msk.shape[0], c:c + msk.shape[1]] += msk
        end = max(end, c + msk.shape[1])
        # mask cell (GAP, GAP) is the poly's origin; fold masks lost their first GAP rows; a
        # matched piece is nudged (under half a raster cell) onto the stripe
        off = np.array([(c + GAP) * RES, 0.0 if how == "fold" else (r + GAP) * RES]) + corr
        placed.append((pc, how, poly + off))
        if match:
            for p_, letter, _ in pc.notches:
                if letter and letter not in phase:
                    v = tmap(p_) + off
                    phase[letter] = (v[0] % match[0] if match[0] else 0.0, v[1] % match[1] if match[1] else 0.0)
    used = np.where(occ.any(axis=0))[0]
    return placed, ((used.max() + 1) * RES if len(used) else 0.0)


def pack(items, width_mm, max_len_mm=12000.0, nap=False, match=None):
    """Bottom-left raster packing on the folded fabric (width_mm = half the fabric width).
    items: [(piece, how)]; returns placements [(piece, how, poly_in_fabric_mm)] and the used
    length (mm). Fold pieces always touch the fold (y = 0). Single-layer pieces go last,
    into the gaps. A few placement orders are tried and the shortest layout wins."""
    rows = int(width_mm // RES)
    cols = int(max_len_mm // RES)
    area = lambda pc: (pc.bbox[1] - pc.bbox[0]) * (pc.bbox[3] - pc.bbox[2])
    span = lambda pc: max(pc.bbox[1] - pc.bbox[0], pc.bbox[3] - pc.bbox[2])
    keys = [lambda it: (it[1] != "fold", -area(it[0])),
            lambda it: (-area(it[0]),),
            lambda it: (-span(it[0]),),
            lambda it: (it[1] == "fold", -area(it[0]))]
    best, ways = None, {}
    for key in keys:
        main = sorted([it for it in items if it[1] in ("pair", "two", "fold")], key=key)
        rest = sorted([it for it in items if it[1] not in ("pair", "two", "fold")], key=lambda it: -area(it[0]))
        res = _pack_once(main + rest, rows, cols, nap, match, ways)
        if best is None or res[1] < best[1] - 1e-6:
            best = res
    return best


def parse_repeat(text):
    """'50', '2in', '5cm', '2in x 3in' -> (along the length mm, across mm); '' -> None."""
    t = str(text or "").strip().lower().replace(" ", "")
    if not t:
        return None
    parts = t.split("x")

    def mm(v):
        for suf, f in (("mm", 1.0), ("cm", 10.0), ("in", MM_PER_IN), ('"', MM_PER_IN)):
            if v.endswith(suf):
                return float(v[:-len(suf)]) * f
        return float(v)
    along = mm(parts[0]) if parts[0] else 0.0
    across = mm(parts[1]) if len(parts) > 1 and parts[1] else 0.0
    if along < 0 or across < 0 or (along == 0 and across == 0):
        raise ValueError("repeat: give the stripe repeat, e.g. 2in or 2in x 3in")
    return (along, across)


def layout_fabric(G, fabric, nap=False, width=None, stripes=None, uneven=False):
    """Placements for one fabric, all on the fabric folded lengthwise. Mirror pairs, twos
    and fold pieces are cut through both layers; single-layer and bias pieces are packed
    into the gaps and cut from that area after the remnant is unfolded. width (mm)
    overrides the garment's fabric width; nap=True lays every piece the same way up.
    stripes=(along, across) mm repeat: the pieces are laid so the stripes meet at their
    matching notches (uneven stripes are laid one way, like a nap); L["extra"] is the
    length that costs over a plain layout."""
    desc, width0 = G.fabrics[fabric]
    width = width or width0
    items = []
    for pc in G.pieces:
        for fab, n, how in pc.cuts:
            if fab != fabric:
                continue
            if how in ("pair", "two"):
                items += [(pc, how)] * (n // 2) + [(pc, "single")] * (n % 2)
            else:
                items += [(pc, how)] * n
    if stripes:
        placed, length = pack(items, width / 2, nap=nap or uneven, match=stripes)
        plain = pack(items, width / 2, nap=nap)[1]
        return dict(fabric=fabric, desc=desc, width=width, placed=placed, total=length, nap=nap or uneven,
                    stripes=stripes, extra=max(0.0, length - plain))
    placed, length = pack(items, width / 2, nap=nap)
    return dict(fabric=fabric, desc=desc, width=width, placed=placed, total=length, nap=nap)


# ------------------------------------------------------------------ paperless: draw it with a ruler

def _simplify(poly, tol=0.4):
    """Drop the points of a closed polyline that lie on a straight line between their
    neighbours (within tol mm): what is left are the corners."""
    pts = [np.asarray(q, float) for q in poly]
    changed = True
    while changed and len(pts) > 3:
        changed = False
        for i in range(len(pts)):
            a, b, c = pts[i - 1], pts[i], pts[(i + 1) % len(pts)]
            ac = c - a
            L = math.hypot(*ac)
            if L < 1e-9 or abs(ac[0] * (b - a)[1] - ac[1] * (b - a)[0]) / L <= tol:
                del pts[i]
                changed = True
                break
    return pts


PAPERLESS_TOL = 1.5        # mm: a curved piece drawn from its printed numbers is this close to its cut line
PAPERLESS_MAX = (12, 40)   # at most this many points and curve offsets, or the piece is traced instead


def paperless(pc, max_corners=8, curves=True):
    """How to draw a piece's CUT line straight onto fabric with a ruler. ("rectangle", W, H)
    for a rectangle; ("corners", [(x, y), ...]) for another straight-edged piece: its corners
    in order, mm from the top-left of its box. With curves: ("outline", points, curves) for a
    piece with shallow curves (each curve as offsets from the line between two points, see
    _chord_curve), or None when it would take too many numbers (trace it)."""
    cut = np.array(pc.cutline, float)
    d = _straight_outline(cut, max_corners)
    if d or not curves:
        return d
    return _curved_outline(cut)


def _straight_outline(cut, max_corners):
    pts = _simplify(cut)
    if len(pts) > max_corners:
        return None
    # every original point must lie on the simplified outline: no curve was cut away
    P_ = np.array(pts)
    A, B = P_, np.roll(P_, -1, axis=0)
    AB = B - A
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)
    for q in cut:
        t = np.clip(((q - A) * AB).sum(axis=1) / L2, 0, 1)
        if np.hypot(*(A + AB * t[:, None] - q).T).min() > 1.0:
            return None
    lo = P_.min(axis=0)
    rel = [(float(round(x - lo[0])), float(round(y - lo[1]))) for x, y in P_]
    xs, ys = sorted({x for x, _ in rel}), sorted({y for _, y in rel})
    if len(pts) == 4 and len(xs) == 2 and len(ys) == 2:
        return ("rectangle", xs[1] - xs[0], ys[1] - ys[0])
    return ("corners", rel)


def _dense(P, step=1.0):
    """A polyline resampled every step mm along its length."""
    P = np.asarray(P, float)
    d = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    t = np.linspace(0.0, d[-1], max(2, int(d[-1] / step) + 1))
    return np.c_[np.interp(t, d, P[:, 0]), np.interp(t, d, P[:, 1])]


def _nearest(A, B):
    """For each point of A, the distance to the nearest point of B."""
    A, B = np.asarray(A, float), np.asarray(B, float)
    out = np.empty(len(A))
    for i in range(0, len(A), 512):
        a = A[i:i + 512]
        out[i:i + 512] = np.sqrt(((a[:, None, :] - B[None, :, :]) ** 2).sum(axis=2)).min(axis=1)
    return out


def _gap(P, Q, closed=True):
    """The largest distance between two outlines, measured both ways (mm)."""
    if closed:
        P, Q = np.vstack([P, P[:1]]), np.vstack([Q, Q[:1]])
    P, Q = _dense(P, 1.0), _dense(Q, 0.5)
    return float(max(_nearest(P, Q).max(), _nearest(Q[::2], P).max()))


def _turn(a, b, c):
    """How far the outline turns at b (degrees)."""
    u, v = b - a, c - b
    nu, nv = math.hypot(*u), math.hypot(*v)
    if nu < 1e-9 or nv < 1e-9:
        return 0.0
    return math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v) / (nu * nv)))))


def _area(P):
    x, y = np.asarray(P, float).T
    return 0.5 * float((x * np.roll(y, -1) - np.roll(x, -1) * y).sum())


def _spline(xs, ys, xq):
    """The natural cubic spline through (xs, ys) at xq: the curve a flexible ruler takes
    through the marks."""
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    n = len(xs)
    if n < 3:
        return np.interp(xq, xs, ys)
    h = np.diff(xs)
    A, r = np.zeros((n, n)), np.zeros(n)
    A[0, 0] = A[-1, -1] = 1.0
    for i in range(1, n - 1):
        A[i, i - 1], A[i, i], A[i, i + 1] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        r[i] = 6 * ((ys[i + 1] - ys[i]) / h[i] - (ys[i] - ys[i - 1]) / h[i - 1])
    M = np.linalg.solve(A, r)
    xq = np.asarray(xq, float)
    k = np.clip(np.searchsorted(xs, xq) - 1, 0, n - 2)
    t0, t1, hk = xq - xs[k], xs[k + 1] - xq, h[k]
    return ((M[k] * t1 ** 3 + M[k + 1] * t0 ** 3) / (6 * hk) + (ys[k] / hk - M[k] * hk / 6) * t1
            + (ys[k + 1] / hk - M[k + 1] * hk / 6) * t0)


def _curve_through(a, b, out, step, offs):
    """The points of a curve drawn from a to b through marks `offs` mm square to the line a-b
    (+ away from the piece; out says which side that is), every `step` mm from a."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    L = math.hypot(*(b - a))
    u = (b - a) / L
    nrm = np.array([u[1], -u[0]]) * out
    st = step * np.arange(1, len(offs) + 1)
    s = np.linspace(0.0, L, max(3, int(L) + 1))[1:-1]
    o = _spline(np.r_[0.0, st, L], np.r_[0.0, np.asarray(offs, float), 0.0], s)
    return a + u * s[:, None] + nrm * o[:, None]


def _chord_curve(seg, out, tol):
    """One edge of an outline, from its first point to its last: ("straight",) when it is
    within 1 mm of the line between them; ("curve", step, offsets) when it is a shallow curve
    over that line (never steeper than 55 degrees to it), drawn within tol mm by a smooth
    curve through whole-mm offsets square to the line every step mm (50, else 25; 25 or 10 on
    a line shorter than 60 mm); None otherwise."""
    a, b = seg[0], seg[-1]
    L = math.hypot(*(b - a))
    if L < 1e-6:
        return None
    u = (b - a) / L
    s = (seg - a) @ u
    o = (seg - a) @ (np.array([u[1], -u[0]]) * out)
    if not (np.diff(s) > -0.3).all():
        return None                          # it turns back over its own line
    if np.abs(o).max() <= 1.0:
        return ("straight",)
    so = _dense(np.c_[np.maximum.accumulate(s), o], 2.0)
    if (np.abs(np.diff(so[:, 1])) > 1.4 * np.maximum(np.diff(so[:, 0]), 1e-9)).any():
        return None
    for step in ((50.0, 25.0) if L >= 60 else (25.0, 10.0)):
        st = np.arange(step, L - 0.3 * step + 1e-9, step)
        if not len(st):
            continue
        offs = [int(v) for v in np.round(np.interp(st, so[:, 0], so[:, 1]))]
        drawn = np.vstack([a, _curve_through(a, b, out, step, offs), b])
        if _gap(drawn, seg, closed=False) <= tol:
            return ("curve", step, offs)
    return None


def _curved_outline(cut):
    """paperless() for a piece with curves: its sharp corners, and more points where a curve
    has to be split, each edge straight or a curve as offsets (_chord_curve)."""
    # the whole cut line (dropping points one by one, as _simplify does, lets a curve drift)
    keep = np.hypot(*(cut - np.roll(cut, 1, axis=0)).T) > 0.05
    pts = cut[keep] if keep.sum() >= 3 else cut
    n = len(pts)
    out = 1.0 if _area(pts) > 0 else -1.0
    turns = [_turn(pts[i - 1], pts[i], pts[(i + 1) % n]) for i in range(n)]
    corners = [i for i in range(n) if turns[i] > 35.0] or [0]
    lo = cut.min(axis=0)
    edges = []

    def edge(i0, i1, depth):
        idx = [(i0 + j) % n for j in range(((i1 - i0) % n or n) + 1)]
        seg = pts[idx].copy()
        seg[[0, -1]] = np.round(seg[[0, -1]] - lo) + lo     # measured from the points as printed (whole mm)
        f = _chord_curve(seg, out, PAPERLESS_TOL)
        if f:
            edges.append((i0, f))
            return True
        if depth <= 0 or len(idx) < 3:
            return False
        inner = idx[1:-1]
        j = max(inner, key=lambda q: turns[q])     # split where it turns most, else halfway
        if turns[j] <= 12.0:
            j = inner[len(inner) // 2]
        return edge(i0, j, depth - 1) and edge(j, i1, depth - 1)

    if not all([edge(c, corners[(k + 1) % len(corners)], 6) for k, c in enumerate(corners)]):
        return None
    edges.sort(key=lambda e: (e[0] - corners[0]) % n)
    crv = [None if f[0] == "straight" else (int(f[1]), f[2]) for _, f in edges]
    if len(edges) > PAPERLESS_MAX[0] or sum(len(c[1]) for c in crv if c) > PAPERLESS_MAX[1]:
        return None
    rel = [(float(round(pts[i][0] - lo[0])), float(round(pts[i][1] - lo[1]))) for i, _ in edges]
    d = ("outline", rel, crv)
    # what is drawn from the printed (whole mm) numbers must still be close to the cut line
    if _gap(parse_paperless(paperless_text(d)), cut - lo) > PAPERLESS_TOL:
        return None
    return d


def _outline_drawn(rel, crv):
    """The closed outline a person draws from paperless() points and curves."""
    P = np.array(rel, float)
    n = len(P)
    out = 1.0 if _area(P) > 0 else -1.0
    res = []
    for i in range(n):
        res.append(P[i][None, :])
        if crv[i]:
            res.append(_curve_through(P[i], P[(i + 1) % n], out, crv[i][0], crv[i][1]))
    return np.vstack(res)


def paperless_text(d):
    """The words the booklet prints for paperless() (and that its selftest reads back)."""
    if d[0] == "rectangle":
        return "rectangle %.0f x %.0f mm" % (d[1], d[2])
    if d[0] == "corners":
        return "corners (mm from the top left): " + " ".join("(%.0f, %.0f)" % xy for xy in d[1])
    n = len(d[1])
    return "points (mm from the top left): " + " ".join("(%.0f, %.0f)" % xy for xy in d[1]) + "".join(
        "; curve %d-%d every %d mm: %s" % (i + 1, (i + 1) % n + 1, c[0], " ".join("%d" % v for v in c[1]))
        for i, c in enumerate(d[2]) if c)


def parse_paperless(text):
    """paperless_text() back to an outline (mm)."""
    import re
    mo = re.match(r"rectangle (\d+) x (\d+) mm", text)
    if mo:
        w, h = float(mo.group(1)), float(mo.group(2))
        return np.array([[0, 0], [w, 0], [w, h], [0, h]])
    rel = [(float(a), float(b)) for a, b in re.findall(r"\((-?\d+), (-?\d+)\)", text)]
    if not text.startswith("points"):
        return np.array(rel)
    crv = [None] * len(rel)
    for i, _, step, offs in re.findall(r"curve (\d+)-(\d+) every (\d+) mm: (-?\d+(?: -?\d+)*)", text):
        crv[int(i) - 1] = (float(step), [float(v) for v in offs.split()])
    return _outline_drawn(rel, crv)


def draw_paperless(pc, d, path):
    """A small drawing (not to scale) of the piece's corners, numbered, with its sizes."""
    fig, ax = plt.subplots(figsize=(2.6, 2.0), dpi=80)
    if d[0] == "rectangle":
        P_ = np.array([[0, 0], [d[1], 0], [d[1], d[2]], [0, d[2]]])
    elif d[0] == "corners":
        P_ = np.array(d[1])
    else:
        P_ = _outline_drawn(d[1], d[2])
    ax.add_patch(plt.Polygon(P_, closed=True, facecolor="#f4f4f4", edgecolor="black", lw=1))
    if d[0] == "rectangle":
        ax.text(d[1] / 2, -0.06 * max(d[1], d[2]), "%.0f mm" % d[1], ha="center", va="bottom", fontsize=8)
        ax.text(-0.04 * max(d[1], d[2]), d[2] / 2, "%.0f mm" % d[2], ha="right", va="center", fontsize=8, rotation=90)
    else:
        pts = np.array(d[1], float)
        for i, (x, y) in enumerate(pts):
            if d[0] == "outline" and d[2][i]:       # the line each curve is measured from
                q = pts[(i + 1) % len(pts)]
                ax.plot([x, q[0]], [y, q[1]], ls=(0, (3, 2)), lw=0.7, color="#7a7a7a")
            ax.text(x, y, str(i + 1), fontsize=8, fontweight="bold", color="#b3261e", ha="center", va="center")
    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.axis("off")
    ax.margins(0.18)
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)


ADJUST_GAP = 6.0          # mm between the two lines of a lengthen / shorten pair
SKIRT_BELOW = 400.0       # a side seam this far below the waist gets a second pair (skirts, dresses)


def _run_y(pc, edge, which):
    """min / max y of the longest run of an edge, or None."""
    runs = pc.edge_runs(edge)
    if not runs:
        return None
    r = np.array(max(runs, key=len), float)
    return float(r[:, 1].min() if which == "min" else r[:, 1].max())


def _blocked(pc, y):
    """True when a lengthen / shorten pair at y would cross a pocket-sized placement or a dart
    on pc. A row of buttons or a long zip line may be crossed (the buttons are respaced, the
    zip bought longer), as on commercial patterns."""
    lo, hi = y - 4, y + ADJUST_GAP + 4
    for pts, st in pc.lines:
        if st not in ("dart", "pocket", "place", "slit") or not len(pts):
            continue
        a = np.asarray(pts, float)
        w, h = np.ptp(a[:, 0]), np.ptp(a[:, 1])
        if st != "dart" and (w < 15 or h > 300):
            continue
        if a[:, 1].min() <= hi and a[:, 1].max() >= lo:
            return True
    return False


def _draw_adjust(pc, y):
    """The pair of lines across pc at y and y + ADJUST_GAP (clipped to the stitching line)."""
    path = MplPath(np.array(pc.seam))
    x0, x1 = pc.bbox[0] - 5, pc.bbox[1] + 5
    xs = np.arange(x0, x1, 1.0)
    for yy in (y, y + ADJUST_GAP):
        inside = path.contains_points(np.c_[xs, np.full(len(xs), yy)])
        if inside.sum() < 30:
            return False
        idx = np.where(inside)[0]
        runs = np.split(idx, np.where(np.diff(idx) > 1)[0] + 1)
        run = max(runs, key=len)
        pc.lines.append(([np.array([xs[run[0]] + 2, yy]), np.array([xs[run[-1]] - 2, yy])], "adjust"))
    mid = np.array([xs[run[0]] + 0.25 * (xs[run[-1]] - xs[run[0]]), y - 4])
    pc.texts.append((mid, "LENGTHEN OR SHORTEN HERE", 9, 0))
    return True


def add_adjust_lines(G):
    """Lengthen / shorten lines, as on commercial patterns: bodies between the underarm and
    the waist, sleeves between the bicep and the elbow, legs between the knee and the hem,
    skirts (and the skirt of a dress) between the hip and the hem. Pieces sewn together get
    them at the same distance above the hem (so a change on paper keeps the notches matched);
    facings and linings get the line of the piece they sit on; a pair slides away from a
    pocket placement or a dart. Returns {piece name: y} (G.adjust_lines); the skirt pairs
    are in G.adjust_lines_skirt."""
    names = {pc.name: pc for pc in G.pieces}
    got = {}

    def place(group, ref, d_lo, d_hi, base, at=0.5):
        """group: the pieces; base(pc) the y that d is measured up from. Tries the distance d
        from `at` of the way d_lo..d_hi outward until no piece is blocked."""
        if d_hi - d_lo < 20:
            return
        mid = d_lo + at * (d_hi - d_lo)
        for k in range(0, int((d_hi - d_lo) / 2) + 1, 5):
            for d in ((mid,) if k == 0 else (mid + k, mid - k)):
                if not d_lo + 10 <= d <= d_hi - 10:
                    continue
                if not any(_blocked(pc, base(pc) - d - ADJUST_GAP) for pc in group):
                    for pc in group:
                        if _draw_adjust(pc, base(pc) - d - ADJUST_GAP):
                            got[pc.name] = base(pc) - d - ADJUST_GAP
                    return
    # bodies: pieces with an armhole, a hem and a side (or panel) seam; distances from the
    # bottom of that seam
    seam_of = lambda pc: next((e for e in ("side", "panel seam", "back seam") if e in pc.edges), None)
    behind = lambda pc: getattr(pc, "behind", None)              # (linings.py: its shell piece has the say)
    body = [pc for pc in G.pieces if "armhole" in pc.edges and "hem" in pc.edges and seam_of(pc) and not behind(pc)]
    if body:
        ref = body[0]
        side_bot, side_top = _run_y(ref, seam_of(ref), "max"), _run_y(ref, seam_of(ref), "min")
        waist = next((p_[1] for p_, l_, _ in ref.notches if l_ == "A"), (side_top + side_bot) / 2)
        group = body + [pc for pc in G.pieces if pc not in body and "hem" in pc.edges and any(
            pc.name.startswith(b.name + " ") and pc.name.endswith(("FACING", "LINING")) for b in body)]
        own = {pc.name: _run_y(pc, seam_of(pc), "max") for pc in body}
        for pc in group:
            if pc.name not in own:                       # a facing / lining: its piece's base
                base_pc = next(b for b in body if pc.name.startswith(b.name + " "))
                own[pc.name] = own[base_pc.name]
        # two thirds of the way down from the underarm to the waist, below a chest pocket, so
        # switching one on or off does not move the line on the other pieces
        place(group, ref, side_bot - waist, side_bot - side_top, lambda pc: own[pc.name], at=0.35)
    # skirts, and the skirt of a dress: a second pair between the hip and the hem, a third of
    # the way up from the hem (only where the side seam runs SKIRT_BELOW mm below the waist:
    # tops and coats end at the hip, where the body pair is enough)
    upper = dict(got)
    got.clear()
    sk = [pc for pc in G.pieces if "hem" in pc.edges and "side" in pc.edges and "inseam" not in pc.edges
          and "cap" not in pc.edges and not behind(pc)]
    # the waist: notch A on a bodice; a skirt's side seam starts there (a lining without the
    # notch follows its shell piece below)
    waist_of = lambda pc: next((p_[1] for p_, l_, _ in pc.notches if l_ == "A"),
                               None if "armhole" in pc.edges else _run_y(pc, "side", "min"))
    sk = [pc for pc in sk if waist_of(pc) is not None and _run_y(pc, "side", "max") - waist_of(pc) > SKIRT_BELOW]
    if sk:
        L = min(_run_y(pc, "side", "max") - waist_of(pc) for pc in sk)
        sk += [pc for pc in G.pieces if pc not in sk and "hem" in pc.edges and any(
            pc.name.startswith(b.name + " ") and pc.name.endswith(("FACING", "LINING")) for b in sk)]
        base_of = {pc.name: _run_y(pc, "side", "max") for pc in sk if "side" in pc.edges and not behind(pc)}
        for pc in sk:
            if pc.name not in base_of:
                base_of[pc.name] = base_of[next(b for b in sk if pc.name.startswith(b.name + " ")).name]
        place(sk, sk[0], 0.2 * L, 0.5 * L, lambda pc: base_of[pc.name])
    G.adjust_lines_skirt = dict(got)
    got.clear()
    got.update(upper)
    # legs: pieces with an inseam; distances from the hem end of the inseam
    legs = [pc for pc in G.pieces if "inseam" in pc.edges and not behind(pc)]
    if legs:
        L = min(_run_y(pc, "inseam", "max") - _run_y(pc, "inseam", "min") for pc in legs)
        if L > 250:
            place(legs, legs[0], 0.15 * L, 0.45 * L, lambda pc: _run_y(pc, "inseam", "max"))
    # sleeves: pieces with a cap; distances from the bottom of the piece
    sl = [pc for pc in G.pieces if "cap" in pc.edges and "hem" in pc.edges and not behind(pc)]
    if sl:
        bottom = lambda pc: pc.bbox[3]
        span = min(bottom(pc) - _run_y(pc, "cap", "max") for pc in sl)
        if span > 200:
            place(sl, sl[0], 0.55 * span, 0.85 * span, bottom)
    for pc in G.pieces:
        y = got.get(behind(pc))
        if y is not None and pc.name not in got and _draw_adjust(pc, y):
            got[pc.name] = y
            if pc.label_at is not None and abs(pc.label_at[1] - y) < 80:          # (its words would lie on the line)
                pc.label_at = np.array([pc.label_at[0], y - 80.0])
    G.adjust_lines = got
    return got


def add_match_lines(G, stripes):
    """A MATCH line on every piece with a notch that another piece also has, through the
    first such notch (the one the layout matches), across the grain for stripes along the
    length (and along it for stripes across): where the stripes must meet."""
    count = {}
    for pc in G.pieces:
        for letter in {l for _, l, _ in pc.notches if l}:
            count[letter] = count.get(letter, 0) + 1
    for pc in G.pieces:
        pts = {}
        for p_, letter, _ in pc.notches:
            if letter and count.get(letter, 0) > 1 and letter not in pts:
                pts[letter] = np.asarray(p_, float)
        letter = next((l for l in MATCH_ORDER if l in pts), None)
        if letter is None or pc.grain is None:
            continue
        g = np.asarray(pc.grain[1], float) - np.asarray(pc.grain[0], float)
        g = g / max(np.hypot(*g), 1e-9)
        path = MplPath(np.array(pc.seam))
        for d, on in ((np.array([-g[1], g[0]]), stripes[0]), (g, stripes[1])):
            if not on:
                continue
            ts = np.arange(-1500, 1500, 2.0)
            line = pts[letter][None, :] + ts[:, None] * d[None, :]
            inside = path.contains_points(line, radius=-1e-6) | (np.abs(ts) < 3)
            i0 = int(np.argmin(np.abs(ts)))
            a = b = i0
            while a > 0 and inside[a - 1]:
                a -= 1
            while b < len(ts) - 1 and inside[b + 1]:
                b += 1
            if b - a >= 10:
                pc.lines.append(([line[a], line[b]], "match"))
                mid = (line[a] + line[b]) / 2
                pc.texts.append((mid + d * 0 + np.array([6.0, -6.0]), "MATCH STRIPE (%s)" % letter, 10, 0))


def yards(mm):
    """Length to buy: +10% for straightening, shrinkage and mistakes, rounded up to 1/8 yd."""
    y = mm * 1.10 / 914.4
    return math.ceil(y * 8) / 8.0


def draw_layout(L, out_png, title):
    width, length = L["width"] / 2, L["total"]
    tot_len = length + 260
    fig, ax = plt.subplots(figsize=(16, max(3.5, 16 * (width + 300) / tot_len)), dpi=100)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01)
    ax.set_xlim(-60, tot_len)
    ax.set_ylim(width + 200, -90)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.text(-50, -55, title, fontsize=13, fontweight="bold", va="center")
    ax.text(0, -12, "Fabric folded lengthwise, right sides together: fold at the bottom, selvages at "
            "the top. Layout %.0f mm (%.2f yd) long. Shaded = cut from ONE layer: unfold that "
            "area after cutting the rest.%s" % (length, length / 914.4,
                                                 "  NAP / ONE-WAY: every piece's top points the same way."
                                                 if L.get("nap") else ""), fontsize=10, va="bottom")
    ax.add_patch(plt.Rectangle((0, 0), length + 40, width, facecolor="#f3efe6", edgecolor="#8a7f6a", lw=1))
    ax.plot([0, length + 40], [width, width], color="#8a7f6a", lw=2.5)
    ax.text(length + 50, width, "FOLD", fontsize=9, va="center", color="#5a5040")
    ax.text(length + 50, 0, "SELVAGES", fontsize=9, va="center", color="#5a5040")
    for x in np.arange(0, length + 41, 914.4 / 4):
        big = abs((x / 914.4) - round(x / 914.4)) < 1e-6
        ax.plot([x, x], [width, width + (40 if big else 18)], color="#8a7f6a", lw=1)
        if big:
            ax.text(x, width + 55, "%d yd" % round(x / 914.4), fontsize=8, ha="center", va="top")
    for pc, how, poly in L["placed"]:
        pts = np.c_[poly[:, 0], width - poly[:, 1]]        # fold drawn at the bottom
        single = how in ("single", "bias")
        ax.add_patch(plt.Polygon(pts, closed=True, facecolor="#d9d2c0" if single else "white",
                                 edgecolor="#333333", lw=0.8, hatch="//" if how == "bias" else None))
        c = pts.mean(axis=0)
        ax.text(c[0], c[1], pc.id + (" (1 layer)" if single else ""), ha="center", va="center",
                fontsize=8 if np.ptp(pts[:, 0]) > 120 else 6, fontweight="bold")
    ax.annotate("", xy=(length + 200, width + 120), xytext=(length - 60, width + 120),
                arrowprops=dict(arrowstyle="<->", color="#8a7f6a", lw=1.2))
    ax.text(length + 70, width + 150, "grain (= selvage)", fontsize=8, ha="center", color="#5a5040")
    fig.savefig(out_png, facecolor="white")
    plt.close(fig)


# ------------------------------------------------------------------ step diagrams

def draw_step(G, st, out_png):
    pieces = st["show"]
    if not pieces:
        return None
    colour = {}
    legend = []
    for k, grp in enumerate(st["sew"]):
        c = SEW_COLOURS[k % len(SEW_COLOURS)]
        for pc, e in grp:
            colour.setdefault((pc.id, e), c)
        legend.append((c, " + ".join("%s %s" % (pc.id, e) for pc, e in grp)))
    sizes = [(pc.bbox[1] - pc.bbox[0], pc.bbox[3] - pc.bbox[2]) for pc in pieces]
    hmax = max(h for _, h in sizes)
    gap = 0.12 * hmax
    # pieces much smaller than the biggest are drawn enlarged (and say so)
    enl = [min(3.0, max(1.0, 0.3 * hmax / max(h, w * 0.6))) for w, h in sizes]
    tot_w = sum(w * e for (w, _), e in zip(sizes, enl)) + gap * (len(pieces) + 1)
    fig_w = 14.0
    fig_h = min(9.0, max(3.2, fig_w * (hmax * 1.25) / tot_w + 0.5 + 0.22 * len(legend)))
    fig, ax = plt.subplots(figsize=(fig_w, fig_h), dpi=90)
    fig.subplots_adjust(left=0.01, right=0.99, top=0.99, bottom=0.01 + 0.04 * len(legend) * 9 / fig_h)
    x = gap
    for pc, (w, h), e in zip(pieces, sizes, enl):
        bx0, _, by0, _ = pc.bbox
        T = lambda p, bx0=bx0, by0=by0, x=x, e=e: ((p[0] - bx0) * e + x, (p[1] - by0) * e)
        cut = [T(p) for p in pc.cutline]
        ax.add_patch(plt.Polygon(cut, closed=True, facecolor="#f4f1ea", edgecolor="#9a9a9a", lw=0.8))
        seam = [T(p) for p in pc.seam] + [T(pc.seam[0])]
        ax.plot(*zip(*seam), color="#555555", lw=0.8, ls=(0, (4, 3)))
        for pts, sty in pc.lines:
            ax.plot(*zip(*[T(p) for p in pts]), color="#777777", lw=0.7)
        for (eid, ename), c in colour.items():
            if eid != pc.id:
                continue
            for run in pc.edge_runs(ename):
                ax.plot(*zip(*[T(p) for p in run]), color=c, lw=4.0, solid_capstyle="round")
        for npnt, letter, double in pc.notches:
            if not letter:
                continue
            at, _, nrm, _ = pc.tick(npnt)
            ax.text(*T(at - nrm * 25 / e), letter, fontsize=8, ha="center", va="center",
                    fontweight="bold", bbox=dict(boxstyle="circle,pad=0.1", fc="white", ec="black", lw=0.5))
        ax.text(x + w * e / 2, h * e + 0.05 * hmax, "%s %s%s" % (pc.id, pc.name, "  (enlarged)" if e > 1.01 else ""),
                ha="center", va="top", fontsize=9, fontweight="bold")
        x += w * e + gap
    ax.set_xlim(0, x)
    ax.set_ylim(hmax * 1.22, -0.03 * hmax)
    ax.set_aspect("equal")
    ax.axis("off")
    for k, (c, txt) in enumerate(legend):
        fig.text(0.015, 0.012 + 0.04 * (len(legend) - 1 - k) * 9 / fig_h, "━━  " + txt,
                 color=c, fontsize=9, fontweight="bold")
    fig.savefig(out_png, facecolor="white")
    plt.close(fig)
    return out_png


# ------------------------------------------------------------------ booklet (HTML)

CSS = """
body{font-family:Segoe UI,Helvetica,Arial,sans-serif;max-width:1100px;margin:24px auto;padding:0 16px;color:#222;line-height:1.45}
h1{margin-bottom:4px} h2{border-bottom:2px solid #333;padding-bottom:4px;margin-top:36px}
table{border-collapse:collapse;margin:8px 0 16px} td,th{border:1px solid #bbb;padding:4px 8px;text-align:left;vertical-align:top}
th{background:#eee} .step{border:1px solid #ccc;border-radius:6px;padding:10px 14px;margin:14px 0;page-break-inside:avoid}
.step h3{margin:2px 0 6px} .num{display:inline-block;background:#222;color:#fff;border-radius:50%;width:28px;height:28px;text-align:center;line-height:28px;margin-right:8px}
img{max-width:100%} .note{background:#fff8dc;border-left:4px solid #d9b300;padding:8px 12px} code{background:#f2f2f2;padding:1px 4px}
.small{font-size:90%;color:#555} @media print{.step{break-inside:avoid}}
"""


def _fmt(mm):
    return "%.0f mm (%.1f in)" % (mm, mm / MM_PER_IN)


def _bold_ids(text, ids):
    out = html.escape(text)
    for pid in sorted(ids, key=len, reverse=True):
        out = out.replace(pid + " ", "<b>%s</b> " % pid)
    return out


def notions_to_buy(G, layouts):
    """The notions without the cloths that are in the fabric table: there their length is measured from the cutting layout; a round number beside it
    ("0.6 m pocketing") only contradicts it."""
    have, out = {L["fabric"] for L in layouts}, []
    for n in G.notions:
        parts = [p for p in n.split(", ") if not any(f in have and re.match(r"[\d.]+ m (?:[\w-]+ )*%s\b" % f, p) for f in ("interfacing", "pocketing", "lining"))]
        if parts:
            out.append(", ".join(parts))
    return out


def write_booklet(G, gdir, layouts, steps_png, piece_files, m):
    ids = [pc.id for pc in G.pieces]
    rel = lambda p: os.path.relpath(p, gdir).replace("\\", "/")
    # for somebody who works in inches: their inches beside every length in mm (IMPROVEMENTS.md 40)
    both = lengths.in_inches if getattr(G, "unit", None) == "in" else str
    h = ["<!doctype html><html><head><meta charset='utf-8'><title>%s</title><style>%s</style></head><body>"
         % (html.escape(G.title), CSS)]
    up = "../" * (getattr(G, "folder", G.key).count("/") + 1)        # a version is one folder deeper
    h.append("<p class='small'><a href='%sindex.html'>&larr; wardrobe</a></p>" % up)
    h.append("<h1>%s%s</h1><p>%s</p>" % (html.escape(G.title), (" &mdash; " + html.escape(G.version))
                                         if getattr(G, "version", None) else "", html.escape(G.blurb)))
    # the finished garment, front and back, drawn from these very pieces (preview.py)
    try:
        import preview
        bands = preview.sketch_png(G, os.path.join(gdir, "sketch.png"), bands=True)
        import design
        own = design.describe(G.key, G.design["options"]) if getattr(G, "design", None) else []
        h.append("<p><img src='sketch.png' alt='front and back of the finished garment' "
                 "style='max-width:560px;width:100%%;border:1px solid #ddd'></p>%s" % (
                     ("<p class='small'>Your design: %s.</p>" % html.escape("; ".join(own))) if own else ""))
        if bands:
            h.append("<p class='small'><b>Ease</b> (the garment minus your body), the coloured bands on the "
                     "front: %s.</p>" % "; ".join(
                         "<span style='color:%s'>&#9632;</span> %s %+.0f mm (%+.1f in), %s" % (
                             b["colour"], html.escape(b["what"]), b["ease"], b["ease"] / MM_PER_IN,
                             html.escape(b["word"])) for b in bands))
    except Exception as ex:                     # a sketch is a nicety: never fail the booklet for it
        h.append("<p class='small'>(No sketch: %s)</p>" % html.escape(str(ex)))
    done, todo = getattr(G, "checked", ([], []))
    if done or todo:
        h.append("<p class='small'><b>Checked:</b> %s.%s</p>" % (
            html.escape(", ".join(done) or "nothing yet"),
            (" <b>Not yet:</b> %s." % html.escape(", ".join(todo))) if todo else ""))
    if getattr(G, "trust_words", ""):
        h.append("<p class='small'><b>How far it is tested:</b> %s</p>" % html.escape(G.trust_words))
    for w_ in getattr(G, "measure_warnings", []):
        h.append("<p style='color:#b3261e'><b>Check before cutting:</b> %s</p>" % html.escape(w_))
    h.append("<h2>1. Finished measurements</h2><table><tr><th>Measurement</th><th>Finished garment</th></tr>")
    for lab, v in G.finished:
        h.append("<tr><td>%s</td><td>%s</td></tr>" % (html.escape(lab), _fmt(v)))
    h.append("</table><p class='small'>Drafted for <b>%s</b>. The same name, date and code are printed on "
             "every piece: cut only from pieces whose code matches this booklet. Fit: <b>%s</b> (%s).%s</p>" % (
                 html.escape(getattr(G, "stamp", "") or "-"), getattr(G, "fit_style", "regular"),
                 fit.FIT_STYLES[getattr(G, "fit_style", "regular")][1],
                 (" Fit corrections: " + html.escape(", ".join("%s %+.0f mm" % (fit.ADJ[k][1].lower(), v)
                                                                for k, v in G.adjust.items())) + ".")
                 if getattr(G, "adjust", None) else ""))
    why = {k: v for k, v in (getattr(G, "learnt", None) or {}).items() if k in (getattr(G, "adjust", None) or {})}
    if why:
        h.append("<p class='small'>Where the corrections come from:</p><ul class='small'>%s</ul>" % "".join(
            "<li><b>%s</b>: %s</li>" % (html.escape(fit.ADJ[k][1]), html.escape(both("; ".join(v)))) for k, v in why.items()))

    h.append("<h2>2. What to buy</h2><table><tr><th>Fabric</th><th>Width</th><th>Buy</th></tr>")
    for L in layouts:
        h.append("<tr><td><b>%s</b>: %s</td><td>%.0f mm (%.0f in)</td><td><b>%.2f m / %s yd</b></td></tr>"
                 % (L["fabric"], html.escape(L["desc"]), L["width"], L["width"] / MM_PER_IN,
                    yards(L["total"]) * 0.9144, ("%g" % yards(L["total"]))))
    for fab, (desc, w) in G.fabrics.items():
        if w is None:
            h.append("<tr><td><b>%s</b>: %s</td><td>-</td><td>see notions</td></tr>" % (fab, html.escape(desc)))
    for L in layouts:
        if L.get("stripes"):
            a, c = L["stripes"]
            h.append("<tr><td colspan='3' class='small'>Stripes / plaid (repeat %s): laid so they meet at the "
                     "MATCH lines; that takes %.0f mm (%.2f yd) more than plain fabric, included above.</td></tr>" % (
                         " x ".join("%.0f mm" % v for v in (a, c) if v), L["extra"], L["extra"] / 914.4))
    nap = any(L.get("nap") for L in layouts)
    h.append("</table><p class='small'>Yardage = measured cutting layout + 10%% (straightening, shrinkage, "
             "a recut), %s. Pre-wash washable fabrics first.%s</p>" % (
                 "laid out ONE WAY for a nap or one-way print (corduroy, velvet, a directional print): every "
                 "piece's top points the same way" if nap else "for fabric without a nap or one-way print "
                 "(for corduroy, velvet or a directional print, rebuild with the nap option: it needs more)",
                 "".join(" <b>%s</b>" % html.escape(both(n)) for n in getattr(G, "layout_notes", []))))
    h.append("<p><b>Notions</b></p><ul>%s</ul>" % "".join("<li>%s</li>" % html.escape(both(n)) for n in notions_to_buy(G, layouts)))

    h.append("<h2>3. Pattern pieces</h2><p>Every piece is one PNG in <code>pieces/</code>. "
             "<b>Mirror pair</b> = cut through the folded fabric to get a left and a right. "
             "<b>On fold</b> = put the edge marked PLACE ON FOLD exactly on the fabric fold. "
             "<b>Single layer, print side up</b> = cut from one layer with the fabric's right side up.</p>")
    h.append("<table><tr><th>ID</th><th>Piece</th><th>Cut</th><th>Cut size</th><th>File</th></tr>")
    for pc in G.pieces:
        bx0, bx1, by0, by1 = pc.bbox
        h.append("<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td><td><code>%s</code></td></tr>"
                 % (pc.id, html.escape(pc.name), html.escape(pc.cut_text()[4:]), both("%.0f x %.0f mm" % (bx1 - bx0, by1 - by0)),
                    rel(piece_files[pc.id])))
    h.append("</table>")

    ruler = [(pc, paperless(pc)) for pc in G.pieces]
    simple = [(pc, d) for pc, d in ruler if d and d[0] != "outline"]
    curved = [(pc, d) for pc, d in ruler if d and d[0] == "outline"]
    traced = [pc.id for pc, d in ruler if not d]
    for rows, head, words in (
            (simple, "Draw these with a ruler",
             "No printer or projector needed for these: draw the CUT line straight onto the fabric (seam "
             "allowance included), on the grain as the piece shows it, and copy the notches from the piece's "
             "picture. Drawings not to scale."),
            (curved, "Draw these with a ruler and a curve",
             "These have curves. Mark the points (mm from the top left of the piece's box, on the grain as the "
             "picture shows it) and join them with straight lines, except where a curve is given. For a curve "
             "from point 2 to point 3, draw a light line from 2 to 3 and mark it every 50 mm (or 25 or 10, as "
             "given), starting at 2; at each mark measure the number square to the line, away from the piece (a "
             "minus number: into the piece); then draw a smooth curve through 2, the marks and 3 (a flexible "
             "curve or a long ruler bent through them). The drawn line is within %.1f mm of the pattern. Copy "
             "the notches from the piece's picture. Drawings not to scale." % PAPERLESS_TOL
             + (" Trace the others (%s) from the projector, the print or the 1:1 pictures."
                % ", ".join(traced) if traced else ""))):
        if not rows:
            continue
        h.append("<h3>%s</h3><p class='small'>%s</p>"
                 "<table><tr><th>ID</th><th>Piece</th><th>Draw</th><th></th></tr>" % (head, words))
        for pc, d in rows:
            png = os.path.join(gdir, "pieces", "ruler_%s.png" % pc.slug)
            try:
                draw_paperless(pc, d, png)
                img = "<img src='%s' style='height:90px'>" % rel(png)
            except Exception:
                img = ""
            h.append("<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                pc.id, html.escape(pc.name), html.escape(paperless_text(d)), img))
        h.append("</table>")

    h.append("<h2>4. Reading the pattern</h2><ul>"
             "<li><b>White edge</b> = cut line. <b>Grey dashes</b> = stitch line. The gap between them is the seam allowance (already included).</li>"
             "<li>Below the hem line of a sleeve or a leg that gets narrower, the cut line spreads out again. That is on purpose: turned up, "
             "the hem lies on a wider part of the garment and has to be as wide as that. Cut it as drawn.</li>"
             "<li><b>Lettered notches</b>: a black tick across the allowance with a letter. The <b>same letter on two pieces means those points meet</b> when you sew. Double tick = a back seam.</li>"
             "<li><b>Italic edge labels</b> such as <i>SIDE: STEP 9 to %s1</i> tell you which numbered step below sews that edge, and to which piece.</li>"
             "<li><b>GRAIN</b> arrow: parallel to the selvage. <b>PLACE ON FOLD</b>: on the fabric fold.</li>"
             "<li>Thick black lines = pocket mouths, slits, darts. Dashed black = placements and fold lines. Circles = buttons; bars = buttonholes.</li>"
             "<li>Men's closure: buttonholes / overlap on the wearer's <b>LEFT</b>. A front printed with its CF on the left and side seam on the right, right side up, is the wearer's LEFT front.</li></ul>" % G.prefix)

    h.append("<h2>5. Cutting</h2><ol>"
             "<li>Press the fabric. Fold it lengthwise <b>right sides together</b>, selvages matching, and smooth it on the floor under the projector.</li>"
             "<li>Lay the pieces out as in the layout below (grain arrows parallel to the selvage, fold pieces on the fold). The layout is to scale.</li>"
             "<li>Project each piece (see <a href='../index.html#projecting'>projecting</a>), and trace the <b>white edge</b> with chalk or a fabric marker. Trace the notches and interior marks too.</li>"
             "<li>Cut on the traced line through both layers. Snip each notch " + both("3 mm") + " into the allowance through both layers. For interior marks (pockets, darts, buttonholes), push a pin through both layers at each corner and chalk each layer.</li>"
             "<li>Shaded pieces in the layout are cut from ONE layer: once the rest is cut, unfold that part of the remnant, lay it right side up, and project/cut them there.</li>"
             "<li>Label each cut piece on its wrong side with its ID (masking tape works).</li></ol>")
    for L in layouts:
        h.append("<h3>%s — %s yd</h3><img src='%s'>" % (html.escape(L["fabric"]), "%g" % yards(L["total"]), rel(L["png"])))

    h.append("<h2>6. Before you sew</h2><ul>%s<li>Right sides together unless a step says otherwise. Backstitch at the start and end of every seam. Press every seam before crossing it with another.</li></ul>"
             % "".join("<li>%s</li>" % html.escape(both(p)) for p in G.prep))

    h.append("<h2>7. Sewing, step by step</h2><p>The diagram for each step shows the pieces involved. Edges drawn in the <b>same colour are sewn to each other</b>; the legend under the diagram names them.</p>")
    for st in G.steps:
        h.append("<div class='step'><h3><span class='num'>%d</span>%s</h3>" % (st["n"], html.escape(both(st["title"]))))
        if len(st["body"]) == 1:
            h.append("<p>%s</p>" % _bold_ids(both(st["body"][0]), ids))
        else:
            h.append("<ol type='a'>%s</ol>" % "".join("<li>%s</li>" % _bold_ids(both(t), ids) for t in st["body"]))
        if steps_png.get(st["n"]):
            h.append("<img src='%s'>" % rel(steps_png[st["n"]]))
        h.append("</div>")
    if getattr(G, "fitting", None):
        h.append("<h2>8. Fitting: read the muslin</h2><p>%s Pin out a fold and measure it; unpick and let out a "
                 "seam that pulls and measure the gap. In the app, click <b>I sewed this</b> on the muslin's card and "
                 "choose what you see from the pictures, or enter the numbers on the "
                 "<b>Fit and corrections</b> page (or in the <code>adjust</code> section of the measurements "
                 "file if you use the command line): every garment you make after that is drafted with them. "
                 "Make a second muslin if a correction was big.</p>"
                 % html.escape(getattr(G, "fitting_intro", "")))
        h.append("<table><tr><th>Look at</th><th>If you see</th><th>Fit correction</th><th>How much</th></tr>")
        for where, see, key, how in G.fitting:
            h.append("<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td></tr>" % (
                html.escape(where), html.escape(see),
                html.escape(fit.ADJ[key][1]) if key else "<i>a measurement</i>", html.escape(both(how))))
        h.append("</table>")
    h.append("</body></html>")
    out = os.path.join(gdir, "%s.html" % G.key)
    with open(out, "w", encoding="utf-8") as f:
        f.write("\n".join(h))
    return out


def write_index(out_root, garments, m_raw, summaries):
    h = ["<!doctype html><html><head><meta charset='utf-8'><title>Wardrobe</title><style>%s</style></head><body>" % CSS,
         "<h1>Made-to-measure wardrobe</h1><p>Projector-ready patterns with cutting layouts and step-by-step "
         "sewing instructions. Open a garment's booklet to start.</p>",
         "<table><tr><th>Garment</th><th>Pieces</th><th>Steps</th><th>Main fabric</th><th>Booklet</th></tr>"]
    for G, s in zip(garments, summaries):
        h.append("<tr><td><b>%s</b><br><span class='small'>%s</span></td><td>%d</td><td>%d</td><td>%s yd</td>"
                 "<td><a href='%s/%s.html'>%s.html</a></td></tr>"
                 % (html.escape(G.title + ((" — " + G.version) if getattr(G, "version", None) else "")),
                    html.escape(G.blurb), len(G.pieces), len(G.steps), s,
                    urllib.parse.quote(getattr(G, "folder", G.key)), G.key, G.key))
    h.append("</table><p>Suggested order: <b>T-shirt</b> and <b>pajamas</b> (simplest) &rarr; <b>shorts</b>, "
             "<b>trousers</b> and <b>shirt</b> (check the fit) &rarr; <b>vest</b>, <b>summer jacket</b> &rarr; "
             "<b>chore jacket</b>, <b>work coat</b> &rarr; <b>winter coat</b> (lined) &rarr; <b>sport coat</b> "
             "(make a muslin first).</p>")
    h.append("<h2>Measurements used</h2><div class='note'>Values marked ESTIMATE were derived from height, "
             "weight, pant size and shirt size. Measure them, type them in on the app's Measurements page, then "
             "run <code>python tools\\wardrobe.py</code> again: every piece, layout and booklet is regenerated.</div>"
             "<table><tr><th>Measurement</th><th>Value</th><th>Source</th></tr>")
    for k, v in m_raw.items():
        if k.startswith("_") or isinstance(v, (dict, list)):
            continue
        note = m_raw.get("_" + k, "")
        try:
            value = _fmt(float(v))
        except (TypeError, ValueError):
            value = html.escape(str(v))
        h.append("<tr><td>%s</td><td>%s</td><td>%s</td></tr>" % (
            k, value, html.escape(str(note))))
    h.append("</table>")
    fit_cfg = m_raw.get("fit")
    adjust = m_raw.get("adjust")
    if (isinstance(fit_cfg, dict) and fit_cfg) or (isinstance(adjust, dict) and adjust):
        h.append("<h2>Fit</h2>")
        if isinstance(fit_cfg, dict) and fit_cfg:
            h.append("<p><b>Fit style:</b> %s</p>" % ", ".join(
                "%s: %s" % (html.escape(str(k)), html.escape(str(v)))
                for k, v in fit_cfg.items()))
        if isinstance(adjust, dict) and adjust:
            labels = {a[0]: a[1] for a in fit.ADJUSTMENTS}
            h.append("<table><tr><th>Correction</th><th>Amount</th></tr>")
            for k, v in adjust.items():
                try:
                    amount = "%+g mm" % float(v)
                except (TypeError, ValueError):
                    amount = html.escape(str(v))
                h.append("<tr><td>%s</td><td>%s</td></tr>" % (
                    html.escape(labels.get(k, k)), amount))
            h.append("</table>")
    h.append("<h2 id='projecting'>Projecting the pieces</h2>"
             "<p>The piece PNGs above are the 1:1 masters. What you actually show on the projector are "
             "<b>frames</b>: images exactly the projector's size, all at one scale, every one with inch "
             "rulers along its bottom and left edge so a yardstick on the fabric confirms the scale at any "
             "time. Any viewer that shows a picture full-screen without cropping works: a laptop over "
             "<b>HDMI</b>, a USB stick in the projector, or screen-casting (as long as the picture never "
             "zooms, crops or shifts between frames; the frames can be PNG or JPG).</p>"
             "<p><b>The yardstick method</b> (projector pointing straight down, level):</p><ol>"
             "<li>Find the projector's native resolution: Windows <b>Settings &rarr; Display</b> with the "
             "projector selected (the <i>(Recommended)</i> value), or <code>python tools\\keystone.py show --list</code>. "
             "That is <b>W H</b> below, e.g. 1920 1080. On the projector: keystone correction 0, aspect/zoom "
             "auto or full, focus sharp.</li>"
             "<li>Pick how wide the picture should be on the floor (<b>SPAN</b>, mm). 1200 mm needs a 1080p "
             "projector about 5-6 ft up and takes most pieces in one frame; bigger means higher and dimmer. "
             "The frame height follows from the aspect (1200 mm wide &rarr; 675 mm tall at 16:9).</li>"
             "<li>Make and show the gauge: <code>python tools\\keystone.py gauge --span SPAN --w W --h H --out out\\gauge.png</code>, "
             "then <code>python tools\\keystone.py show out\\gauge.png</code> (Esc closes). Lay a yardstick on the "
             "<b>bottom ruler</b> and raise or lower the projector until 36 in matches. Check the <b>left</b> ruler "
             "reads true too (if not, the projector is not square to the floor), and that the <b>top</b> ruler "
             "matches the bottom and the <b>right</b> matches the left (if not, it is tilted: level it, or use the "
             "tape method below). A bubble level on the projector gets you most of the way before you start.</li>"
             "<li>Make a garment's frames (pieces bigger than the frame are split into tiles automatically):<br>"
             "<code>python tools\\keystone.py tile --span SPAN --w W --h H --out out\\wardrobe\\shirt\\frames "
             "out\\wardrobe\\shirt\\pieces</code> (add <code>--ext jpg</code> for JPGs).</li>"
             "<li>Show them: <code>python tools\\keystone.py show out\\wardrobe\\shirt\\frames</code>. "
             "Right arrow / Space = next frame, Left = back, Esc = quit. Trace each one. For a piece with "
             "several tiles: trace tile 1 and chalk its lettered &#10010; marks, slide the fabric until the "
             "next tile's marks sit on the chalk, trace, repeat.</li>"
             "<li>Every frame has the same inch rulers as the gauge plus a 100 mm bar: lay the yardstick on "
             "the bottom ruler whenever you like. If the rulers drift, the projector moved: put the gauge back "
             "up and re-set the height. Nothing needs regenerating.</li></ol>"
             "<p><b>The tape method</b> (projector tilted, or you want the last millimetre): "
             "<code>python tools\\keystone.py calibrate W H --out out\\calib.png</code>, show it, tape-measure "
             "the 5 lengths between the numbered corner brackets in mm (sides 1&rarr;2, 2&rarr;3, 3&rarr;4, "
             "4&rarr;1 and the diagonal 1&rarr;3), and use <code>--sides \"s12 s23 s34 s41 d13\"</code> instead of "
             "<code>--span SPAN</code> in the gauge and tile commands. This solves the full keystone, so "
             "the rulers come out straight and true even from a tilted projector.</p>"
             "<p>Changed W x H or the span? Re-run <code>tile</code>; the pattern pieces themselves never change.</p>"
             "<h2 id='paper'>Printing on paper instead</h2>"
             "<p><code>python tools\\paper.py</code> writes one PDF per garment into "
             "<code>out\\wardrobe\\&lt;garment&gt;\\print\\</code> (<code>--paper a4</code> for A4, "
             "<code>--only shirt --pieces H3 H6</code> for a few pieces). Print at <b>100% / Actual size</b>, "
             "portrait, single-sided, never 'fit to page'; check the 100 mm test square on page 1 before "
             "printing the rest. Tape the pages together in rows (A1 B1 C1 &hellip; then A2 B2 &hellip;): cut or "
             "fold back each page's right and bottom margins on the frame line, lay it over the next page so "
             "the frame lines and triangles coincide, tape. Cut the pieces out on the solid line; page 2 "
             "lists which pages each piece is on.</p>")
    h.append("</body></html>")
    os.makedirs(out_root, exist_ok=True)
    out = os.path.join(out_root, "index.html")
    tmp = out + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write("\n".join(h))
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ main

def load_measurements(path):
    """(the person's file, the measurements to draft from: mm, second readings averaged in)."""
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    if not isinstance(raw, dict):
        raise ValueError("%s: a person file must contain a JSON object" % path)
    return raw, fit.numeric(raw)


def has_womens(names):
    """True when any garment in names is drafted from the women's measurements."""
    from womens import WOMENS
    return any(n in WOMENS for n in names)


def parse_width(s):
    """'45in', '45"', '115cm', '1150' (mm) -> mm, or None. Raises ValueError with a
    message a person can act on (the CLI must not show a traceback)."""
    if not s:
        return None
    t = str(s).strip().lower().replace('"', "in").replace(" ", "")
    try:
        for suf, f in (("in", MM_PER_IN), ("cm", 10.0), ("mm", 1.0)):
            if t.endswith(suf):
                v = float(t[:-len(suf)]) * f
                break
        else:
            v = float(t)
            v = v * MM_PER_IN if v < 80 else v      # a bare 45 or 60 means inches
    except (TypeError, ValueError):
        raise ValueError("Fabric width: use something like 45in, 115cm or 1500 (mm), not %r" % s)
    if not math.isfinite(v) or v <= 0:
        raise ValueError("Fabric width must be a positive number, not %r" % s)
    return v


# ------------------------------------------------------------------ fabric that shrinks (item 26)

SHRINK_MAX = 15.0          # % : more than this is a measuring mistake, not a fabric


def parse_shrink(s):
    """'4', '4%' -> (4.0, 0.0): % along the grain; '4x1', '4 x 1', '4%/1%' -> (4.0, 1.0): along
    and across; '' or '0' -> None."""
    t = str(s or "").strip().lower().replace("%", "").replace(" ", "")
    if not t:
        return None
    parts = [p for p in t.replace("/", "x").replace("*", "x").split("x")]
    try:
        vals = [float(p.replace(",", ".")) for p in parts]
    except ValueError:
        raise ValueError("Shrinkage: give the %% along the grain, or along x across, e.g. 4 or 4x1 (not %r)" % s)
    if len(vals) not in (1, 2) or any(v < 0 or v > SHRINK_MAX for v in vals):
        raise ValueError("Shrinkage: between 0 and %g %% along (x across), e.g. 4 or 4x1 (not %r)" % (SHRINK_MAX, s))
    along, across = vals[0], (vals[1] if len(vals) == 2 else 0.0)
    return (along, across) if (along or across) else None


def shrink_from_square(before, after_along, after_across=None):
    """A test square: `before` mm each way, measured again after washing and drying, along and
    across the grain -> (% along, % across), to one decimal."""
    pct = lambda a: round(max(0.0, (before - a) / before * 100.0), 1)
    return pct(after_along), pct(after_along if after_across is None else after_across)


def add_shrinkage(G, along, across=0.0, fabric="self"):
    """Fabric that shrinks in its first wash: every piece cut from `fabric` is made larger by
    1 / (1 - s) along its grain arrow (s = along %) and across it (s = across %), about its own
    middle, so the garment comes out at its drafted size once washed. The yardage and every
    printed or projected picture follow (they are made from the pieces). Applied to what is cut,
    never to what is designed: the design window keeps the drafted size. Returns the pieces
    made larger."""
    ka, kc = 1.0 / (1.0 - along / 100.0), 1.0 / (1.0 - across / 100.0)
    if abs(ka - 1) < 1e-9 and abs(kc - 1) < 1e-9:
        return []
    done = []
    for pc in G.pieces:
        if not any(c[0] == fabric for c in pc.cuts):
            continue
        g0, g1 = ((np.asarray(pc.grain[0], float), np.asarray(pc.grain[1], float)) if pc.grain
                  else (np.zeros(2), np.array([0.0, 1.0])))
        u = (g1 - g0) / max(float(np.hypot(*(g1 - g0))), 1e-9)
        n = np.array([-u[1], u[0]])
        c = np.mean(np.array(pc.seam, float), axis=0)
        pc.transform(lambda p, c=c, u=u, n=n: c + u * (float(np.dot(np.asarray(p, float) - c, u)) * ka)
                     + n * (float(np.dot(np.asarray(p, float) - c, n)) * kc))
        done.append(pc)
    if done:
        G.notes["shrink"] = [float(along), float(across)]
        G.prep = list(G.prep) + [
            "Shrinkage: the %s pieces are cut %.1f%% longer along the grain%s, so the garment comes out at its "
            "drafted size after its first wash; wash it before you wear it. (Better still: wash the fabric "
            "before cutting and make the patterns without shrinkage.)%s" % (
                fabric, (ka - 1) * 100, (" and %.1f%% wider across it" % ((kc - 1) * 100)) if kc != 1 else "",
                (" Until that wash, an edge that runs along the grain is %.1f%% longer than one across it: where "
                 "they are sewn together (a waistband or cuff to its opening, a collar stand to the neckline) "
                 "ease the longer one on." % abs((ka - kc) * 100)) if abs(ka - kc) > 1e-9 else "")]
    return done


# the edges of a garment's main seams: their allowance is "the" seam allowance of the draft
MAIN_SEAMS = {"side", "shoulder", "armhole", "inseam", "outseam", "underarm front", "underarm back",
              "cap", "panel seam", "back seam", "front seam", "crotch", "seat seam"}
SA_CHOICES, sa_choice = fit.SA_CHOICES, fit.sa_choice      # the person's seam allowance


def set_seam_allowance(G, new):
    """Give garment G another seam allowance, as a rule over its edges: an edge at the
    draft's main allowance (the biggest on its main seams) gets `new`; a narrower one (a
    neckline, a collar) scales down with it but never above what it was; hems, folds (0) and
    wider special allowances keep theirs. new = 0: every edge but the hems on the stitching
    line. The sewing steps' "at N mm" follow."""
    import re
    main = max([pc.sa[i] for pc in G.pieces for i, e in enumerate(pc.edges) if e in MAIN_SEAMS and pc.sa[i] > 0]
               or [0.0])
    if main <= 0:
        return main
    scale = lambda v: min(v, v * new / main) if v < main - 0.01 else (new if v <= main + 0.01 else v)
    for pc in G.pieces:
        for i, e in enumerate(pc.edges):
            v = pc.sa[i]
            if v <= 0 or (e and "hem" in e):
                continue
            pc.sa[i] = 0.0 if new == 0 else round(scale(v) * 2) / 2      # to 0.5 mm
        pc.refresh()
    if new > 0:
        # "at 15 mm" and "the 10 mm allowances": the numbers that are allowances
        pat = re.compile(r"(?P<pre>\bat )(?P<v>\d+(?:\.\d+)?) mm|(?P<v2>\d+(?:\.\d+)?) mm(?P<post> allowances?)")

        def one(mo):
            v = float(mo.group("v") or mo.group("v2"))
            if v > main + 0.01:
                return mo.group(0)
            return "%s%g mm%s" % (mo.group("pre") or "", round(scale(v)), mo.group("post") or "")
        for st in G.steps:
            st["body"] = [pat.sub(one, t) for t in st["body"]]
    else:
        G.prep = list(G.prep) + ["The pieces have NO seam allowance (cut line = stitching line): add "
                                 "your own when you cut, and sew at that allowance wherever a step says "
                                 "'at N mm'."]
    G.sa_main = (main, new)
    return main


_DRAFTS = {}


def _draft(gname, mm):
    """BUILDERS[gname](mm), kept: the design window redrafts the same garment with another edit at every
    step of the mouse, and only the edits differ. Every call gives a garment of its own."""
    import json
    import pickle
    key = gname + json.dumps({k: (v if k != "_design" else v["options"]) for k, v in mm.items()}, sort_keys=True, default=repr)
    if key not in _DRAFTS:
        if gname == "custom":                              # the free-form blank board (59)
            from drafting import Garment
            G = Garment("custom", "Custom pattern", "X", {"self": ("main fabric", 1500.0)},
                        "Pieces drawn on the blank board.")
        else:
            G = BUILDERS[gname](mm)
        try:
            blob = pickle.dumps(G, protocol=pickle.HIGHEST_PROTOCOL)
        except Exception:                                 # noqa: BLE001 - not kept, then
            return G
        while len(_DRAFTS) > 7:
            del _DRAFTS[next(iter(_DRAFTS))]
        _DRAFTS[key] = blob
        return G
    return pickle.loads(_DRAFTS[key])


def stamp_mark(gname, raw, name=None, style=None):
    """The stable parts of a garment's stamp, without the person's name or the date.

    This is what says whether pieces on disk were made from the measurements, fit and
    design selected now: ["#ABC123", "slim", "my version", ...]. Two builds of the same
    garment on different days share it, so comparing it never calls a good print stale.
    """
    import design
    st = style if style in fit.FIT_STYLES else fit.style_for(raw, gname)
    mark = ["#" + fit.measurement_code(design.stamp_cfg(raw, gname))]
    if st != "regular":
        mark.append(st)
    version = design.for_garment(raw, gname)["version"]
    if version:
        mark.append(version)
    if [k for k in (raw.get("_estimated") or []) if k in raw]:
        size = str(raw.get("_size", ""))
        mark.append(size[4:] + "'s numbers" if size.startswith("the Sample") else "from a standard size")
    return mark


def build_info(G, stripes=None, uneven=False):
    """What a folder of pieces was built from, for the projector's stale-output check."""
    shrink = (getattr(G, "notes", None) or {}).get("shrink")
    return {"app": APP_VERSION, "garment": G.key, "mark": list(getattr(G, "mark", [])),
            "shrink": [float(v) for v in shrink] if shrink else None,
            "stripes": [float(v) for v in stripes] if stripes else None,
            "uneven": bool(uneven), "pieces": len(G.pieces),
            "files": sorted("%s.png" % pc.slug for pc in G.pieces)}


def expected_build_info(gname, raw, name=None, shrink=None, stripes=None, uneven=False):
    """build_info() for a garment not built yet, from the selected person and options."""
    return {"app": APP_VERSION, "garment": gname,
            "mark": stamp_mark(gname, raw, name=name),
            "shrink": [float(v) for v in shrink] if shrink else None,
            "stripes": [float(v) for v in stripes] if stripes else None,
            "uneven": bool(uneven)}


def build_info_path(gdir):
    return os.path.join(gdir, "build.json")


def read_build_info(gdir):
    try:
        with open(build_info_path(gdir), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def write_build_info(G, gdir, stripes=None, uneven=False):
    """The identity of a completed build, beside its pieces (the folder is swapped into
    place only when everything was written, so this never describes half a pattern)."""
    data = build_info(G, stripes, uneven)
    tmp = build_info_path(gdir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, build_info_path(gdir))
    return data


def build_matches(have, want):
    """True when `have` (build.json) was made from `want` (expected_build_info())."""
    return bool(have) and all(have.get(k) == v for k, v in want.items())


def current_build(gdir, want):
    """The build.json of a complete, up-to-date pieces folder, else None.

    Checks the identity of the build (measurements, design, shrink, stripes) and that
    every piece PNG it wrote is still there, so the projector can reuse it safely.
    """
    have = read_build_info(gdir)
    if not build_matches(have, want):
        return None
    pdir = os.path.join(gdir, "pieces")
    pngs = [f for f in os.listdir(pdir) if f.lower().endswith(".png")] if os.path.isdir(pdir) else []
    drawn = {f for f in pngs if not f.startswith("ruler_")}   # the ruler table's pictures are extra
    files = set(have.get("files") or ())
    if files:
        return have if drawn == files else None
    # a build.json from before the file list was kept: the count is all we have
    return have if len(drawn) == have.get("pieces") else None


def build_garment(gname, raw, m, style=None, name=None):
    """Draft one garment for this person: fit style + corrections applied (fit.prepare), and
    the stamp (name, date, measurement code) set on the garment and every piece."""
    import design
    st = style if style in fit.FIT_STYLES else fit.style_for(raw, gname)
    D = design.for_garment(raw, gname)
    full, guessed = fit.complete(m, has_womens([gname]) or None)      # (what this garment does not need may be missing: needs.py)
    mm = fit.prepare(full, raw, gname, st)
    mm["_design"] = D
    if guessed:
        mm["_guessed"] = guessed
    G = _draft(gname, mm)
    G.body = dict(m)                       # the body measured (preview.ease_bands compares with it)
    G.guessed = guessed
    G.fit_style = st
    G.adjust = fit.adjustments(raw, gname)
    G.learnt = sewn.reasons(raw, gname)
    import cloth
    G.cloth_name, G.cloth = cloth.of(raw, gname)      # what it is sewn from, when it was tested (only the 3D view uses it)
    G.design = D
    G.design_notes, G.design_info = [], []
    G.design_linked = []
    added = [e for e in D["edits"] if design.is_part(e)]
    import freeform
    ff = D.get("freeform") or freeform.empty()
    ff_notes = freeform.add_pieces(G, ff) if ff.get("pieces") else []
    import pockets
    if D["edits"]:
        import parts
        said = parts.add(G, D["edits"], mm)
        pockets.name(G)
        design.apply_edits(G, D["edits"], link=D["link"])
        pockets.trim_bags(G)
        parts.check(G)
        pockets.check(G)
        G.design_notes = said + G.design_notes
    else:
        pockets.name(G)
    ff_notes += freeform.apply_ops(G, ff)
    if ff.get("pieces") or ff.get("seams") or ff.get("steps"):
        ff_notes += freeform.add_steps(G, ff, mm)
    G.design_notes = ff_notes + G.design_notes
    import finished
    finished.update(G)                     # what a pulled hem or side seam did to the finished measurements
    G.wear_notes = []
    if D["edits"]:
        import wear
        G.wear_notes = wear.notes(G)       # ... and whether it still goes on
        G.design_notes = G.design_notes + G.wear_notes
    sa = sa_choice(raw)
    if sa is not None:
        set_seam_allowance(G, sa)
    add_adjust_lines(G)
    for pc in G.pieces:
        pc.keep_grain_inside()
    own_design = design.describe(gname, D["options"])
    own_free = bool(ff.get("pieces") or ff.get("seams") or ff.get("ops") or ff.get("steps"))
    if own_design or D["edits"] or own_free:
        # the booklet's "before you sew" list says what was changed and what to watch for
        n_out = sum(1 for e in D["edits"] if not design.is_mark(e))
        moved = list(dict.fromkeys(e["mark"].lower() for e in D["edits"] if design.is_mark(e) and not design.is_part(e)))
        G.prep = list(G.prep) + ["Your own design: %s." % "; ".join(
            own_design + (["%d hand-moved outline point(s)" % n_out] if n_out else [])
            + (["moved by hand: %s" % ", ".join(moved)] if moved else [])
            + (["added: %s" % ", ".join("%s on the %s" % (e["mark"].lower(), e["piece"].lower()) for e in added)] if added else []))]
        if ff.get("pieces"):
            G.prep = list(G.prep) + ["Drawn on the blank board: %s." %
                                     ", ".join(p["name"] for p in ff["pieces"])]
        G.prep += G.design_notes
    # the machine the steps are written for (IMPROVEMENTS.md 28): one method, not "or a serger"
    G.machine = fit.machine(raw)
    if not G.machine["serger"]:
        G.prep = list(G.prep) + ["No overlocker: sew each seam, then zigzag the two allowances "
                                 "together and trim them (a step that says flat-fell is neater on "
                                 "an unlined garment)."]
    if G.machine["coverstitch"]:
        G.prep = list(G.prep) + ["Coverstitch machine: use it for the knit hems."]
    if not G.machine["serger"] and sa is not None and sa < 10.0:
        G.prep = list(G.prep) + ["Seams cut at %.0f mm: a flat-fell or French seam needs 10 mm, "
                                 "so zigzag and trim these allowances instead." % sa]
    if not G.machine["serger"]:
        txt = " ".join(t for s in G.steps for t in s["body"]) + " " + \
              " ".join(i for pc in G.pieces for i in pc.info)
        bad = [w for w in ("serger", "overlock", "Overlock") if w in txt]
        assert not bad, "%s still tells a person with no serger to %s" % (gname, ", ".join(bad))
    # the stamp code covers this garment's selected design only: editing the vest does not
    # date the shirt, and two versions of the vest get different codes and their own folder
    G.version = D["version"]
    G.folder = design.folder(raw, gname)
    G.person = name or fit.person_name(raw)            # (the size of an AAMA export, aama.py)
    G.code = fit.measurement_code(design.stamp_cfg(raw, gname))
    G.stamp = fit.stamp(design.stamp_cfg(raw, gname), G.person, st)
    # how far to trust it: what has been checked, and two readings that disagree (item 11)
    import needs
    G.checked = fit.verification(raw, needs.shown(gname, raw))
    G.measure_warnings = [msg for _, msg in fit.second_issues(raw)]
    if G.version:
        G.stamp += " · " + G.version
    if [k for k in (raw.get("_estimated") or []) if k in raw]:
        size = str(raw.get("_size", ""))
        G.stamp += " · " + (size[4:] + "'s numbers" if size.startswith("the Sample") else "from a standard size")
    G.mark = stamp_mark(gname, raw, name, st)         # the same on any day
    import trust
    trust.mark(G, raw)                                # drafted, seams checked, sewn, fitted (63)
    for pc in G.pieces:
        pc.stamp = G.stamp
    return G


def set_finished(raw, m, gname, label, target, tries=4):
    """Change a garment's finished measurement (a G.finished label in fit.FINISHED_EDIT) to
    `target` mm by the correction that moves it, for this garment only ("adjust_garment" in
    the person's data, changed in place). Rebuilds until it is within 1 mm (or the correction
    reaches its limit). Returns (finished value now, correction key, its value, note)."""
    key = fit.edit_key(gname, label)
    if key is None:
        raise ValueError("%s cannot be changed directly" % label)
    lo, hi = fit.ADJ[key][5], fit.ADJ[key][6]
    allg = raw.setdefault("adjust_garment", {})
    mine = allg.setdefault(gname, {})
    note = ""
    now = first = None
    had = mine.get(key, 0.0)
    for _ in range(tries):
        G = build_garment(gname, raw, m)
        now = dict(G.finished).get(label)
        first = now if first is None else first
        if now is None:
            raise ValueError("%s has no %s" % (gname, label))
        diff = float(target) - now
        if abs(diff) <= 1.0:
            break
        base = fit.adjustments({k: v for k, v in raw.items() if k != "adjust_garment"}).get(key, 0.0)
        want = mine.get(key, 0.0) + diff
        total = max(lo, min(hi, base + want))
        mine[key] = round(total - base, 1)
        if total in (lo, hi):
            note = "the %s correction is at its limit (%+.0f mm)" % (fit.ADJ[key][1].lower(), total)
    if key == "waist_ease" and now - float(target) > 1.0:
        note = "%.0f mm is the least it can have there" % now
        if abs(now - first) < 0.5:                            # (nothing came of it: nothing to remember)
            mine[key] = had
    if not mine.get(key):
        mine.pop(key, None)
    if not mine:
        allg.pop(gname, None)
    if not allg:
        raw.pop("adjust_garment", None)
    G = build_garment(gname, raw, m)
    return dict(G.finished).get(label), key, ((raw.get("adjust_garment") or {}).get(gname) or {}).get(key, 0.0), note


# usable widths fabric is sold in (mm): 45, 54, 58 and 60 in
STANDARD_WIDTHS = [1120.0, 1370.0, 1450.0, 1500.0]
KNIT_WIDTHS = STANDARD_WIDTHS + [1800.0]       # (rib and jersey are sold as wide as 90 cm in the tube)
JOINED = {"HEM BAND": "cut each HEM BAND in two at its Z notch, 10 mm longer there on both, and join them: the seams come at the centre front and back.",
          "ARMHOLE BAND": "cut each ARMHOLE BAND in two across the middle, 10 mm longer there on both, and join them: one more small seam."}


def garment_layouts(G, nap=False, width=None, stripes=None, uneven=False):
    """Cutting layouts for every fabric the pieces use. width overrides the main fabric. When a
    piece is too wide for the folded fabric (big sizes), the next wider standard width is used
    and G.layout_notes says so, for the booklet's shopping list."""
    layouts = []
    G.layout_notes = []
    for fab, (desc, w0) in G.fabrics.items():
        if w0 is None or not any(c[0] == fab for pc in G.pieces for c in pc.cuts):
            continue
        asked = width if (width and fab == "self") else w0
        tries = [asked] + [w0] + [s for s in (KNIT_WIDTHS if getattr(G, "stretch", None) and fab != "lining" else STANDARD_WIDTHS) if s > max(asked, w0)]
        tries = list(dict.fromkeys(tries))
        L = err = None
        for w in tries:
            try:
                L = layout_fabric(G, fab, nap=nap, width=w, stripes=stripes if fab == "self" else None,
                                  uneven=uneven)
                break
            except RuntimeError as ex:
                err = ex
        if L is None:
            raise err
        if L["width"] != asked:
            G.layout_notes.append("At these measurements a piece is too wide for %.0f in (%.0f cm) %s folded "
                                  "in half: buy %.0f in (%.0f cm) wide fabric." % (
                                      asked / MM_PER_IN, asked / 10, fab, L["width"] / MM_PER_IN,
                                      L["width"] / 10) + "".join(" Or " + JOINED[pc.name] for pc in G.pieces if pc.name in JOINED
                                      and any(c[0] == fab for c in pc.cuts) and np.ptp(np.asarray(pc.cutline)[:, 0]) > asked / 2 - 3 * RES))
        layouts.append(L)
    return layouts


def write_garment(G, gdir, nap=False, width=None, stripes=None, uneven=False, steps=True, unit=None, log=print):
    """Write one already-drafted garment into gdir (pieces, layouts, steps, booklet). unit "in": the booklet has inches
    beside the mm of its steps.

    Returns (ok, summary). ok is False when a rendered piece does not match its
    drafted size; the caller decides whether to promote the directory.
    """
    ok = True
    G.unit = unit
    pdir = os.path.join(gdir, "pieces")
    os.makedirs(pdir, exist_ok=True)
    for old in os.listdir(pdir):
        if old.endswith(".png"):
            os.remove(os.path.join(pdir, old))
    piece_files = {}
    for pc in G.pieces:
        fn = os.path.join(pdir, "%s.png" % pc.slug)
        info = render_piece(pc, fn)
        piece_files[pc.id] = fn
        w, h, ew, eh, label_px = pixel_check(info, pc)
        good = abs(w - ew) <= 2.5 and abs(h - eh) <= 2.5 and label_px >= 60
        ok &= good
        log("  [%s] %-4s %-22s PNG %6.1f x %6.1f mm vs drafted %6.1f x %6.1f%s" % (
            "PASS" if good else "FAIL", pc.id, pc.name, w, h, ew, eh,
            "" if label_px >= 60 else "  (label not visible: %d px)" % label_px))
    layouts = garment_layouts(G, nap=nap, width=width, stripes=stripes, uneven=uneven)
    for note in G.layout_notes:
        log("  NOTE " + note)
    for L in layouts:
        fab = L["fabric"]
        L["png"] = os.path.join(gdir, "layout_%s.png" % fab)
        draw_layout(L, L["png"], "%s — %s (%s, %.0f mm wide)%s" % (
            G.title, fab, L["desc"], L["width"], "  —  ONE WAY (nap)" if nap else ""))
        log("  layout %-11s %.0f mm -> buy %s yd%s" % (
            fab, L["total"], "%g" % yards(L["total"]),
            ("  (matching the stripes: +%.0f mm)" % L["extra"]) if L.get("stripes") else ""))
    steps_png = {}
    if steps:
        sdir = os.path.join(gdir, "steps")
        os.makedirs(sdir, exist_ok=True)
        for st in G.steps:
            steps_png[st["n"]] = draw_step(G, st, os.path.join(sdir, "step_%02d.png" % st["n"]))
    out = write_booklet(G, gdir, layouts, steps_png, piece_files, G.body)
    import projects
    projects.write_sheet(gdir, projects.sheet(G, steps_png, layouts, gdir, lengths.in_inches if getattr(G, "unit", None) == "in" else str))      # (for sewing step by step)
    log("  booklet %s" % out)
    write_build_info(G, gdir, stripes=stripes, uneven=uneven)
    summary = "%g" % yards(layouts[0]["total"]) if layouts else "-"
    return ok, summary


def write_staged(G, out_root, **kw):
    """Write a garment into a temporary folder and swap it into place only when complete."""
    gdir = os.path.join(out_root, *G.folder.split("/"))
    staging = gdir + ".building"
    remove_dir(staging)
    parent = os.path.dirname(staging)
    if parent:
        os.makedirs(parent, exist_ok=True)
    try:
        ok, summary = write_garment(G, staging, **kw)
        if not ok:
            remove_dir(staging)
            return False, summary
        replace_dir(staging, gdir)
        return True, summary
    except Exception:
        remove_dir(staging)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", choices=list(BUILDERS), help="garments to build (default all)")
    ap.add_argument("--measurements", default=default_measurements())
    ap.add_argument("--out", default=default_out())
    ap.add_argument("--check", action="store_true", help="seam checks only (no files)")
    ap.add_argument("--no-steps", action="store_true", help="skip the step diagrams (faster)")
    ap.add_argument("--fit", choices=fit.FIT_ORDER,
                    help="fit style for every garment (default: the person's file, else regular)")
    ap.add_argument("--name", help="whose patterns (printed on every piece; default: the file's _person, "
                                   "else its file name)")
    ap.add_argument("--nap", action="store_true",
                    help="napped fabric or one-way print: every piece laid the same way up")
    ap.add_argument("--width", help="main fabric width: 45in, 60in, 115cm, 1500 (mm); default: as drafted")
    ap.add_argument("--repeat", help="stripes or plaid: the repeat along the length (and across: '2in x 3in'); "
                                     "the layout matches them at the side seams and armholes")
    ap.add_argument("--uneven", action="store_true", help="uneven (one-way) stripes or plaid: laid one way")
    ap.add_argument("--shrink", help="main fabric not washed before cutting: %% it shrinks along the grain, or "
                                     "along x across ('4' or '4x1'); the pieces are cut that much larger")
    ap.add_argument("--unit", choices=("in", "cm"), help="in: the sewing steps give inches beside every length in mm")
    ap.add_argument("--force", action="store_true",
                    help="build even when a check fails; every piece is stamped with the failure")
    args = ap.parse_args(argv)
    try:
        raw, m = load_measurements(args.measurements)
    except (OSError, ValueError) as ex:
        raise SystemExit("Cannot read %s: %s" % (args.measurements, ex))
    names = args.only or list(BUILDERS)
    all_ok = True
    log = ["Sewing Pattern Maker %s" % APP_VERSION, "Measurements: %s" % args.measurements]
    print(log[-1])
    try:
        width = parse_width(args.width)
        stripes = parse_repeat(args.repeat)
        shrink = parse_shrink(args.shrink)
    except ValueError as ex:
        raise SystemExit(str(ex))
    name = args.name or fit.person_name(raw, args.measurements)

    def say(s):
        print(s)
        log.append(s)

    women = has_womens(names) or None
    try:
        import needs
        issues = fit.validate_measurements(raw, "mm", women=women, force=args.force,
                                           path=args.measurements, needed=needs.needed(raw, names))
    except fit.MeasurementError as ex:
        for line in fit.report(ex.issues):
            say("  [MEASUREMENTS] " + line)
        say("A measurement looks impossible (ERROR above): fix %s, or add --force to build anyway."
            % args.measurements)
        print("WARDROBE FAIL")
        return 2
    for line in fit.report(issues):
        say("  [MEASUREMENTS] " + line)
    measurement_errors = any(level == "error" for level, _, _ in issues)

    garments, summaries = [], []
    for gname in names:
        G = build_garment(gname, raw, m, args.fit, name)
        if shrink:
            add_shrinkage(G, *shrink)
        if stripes:
            add_match_lines(G, stripes)
        say("=== %s: %d pieces, %d steps" % (G.title.upper(), len(G.pieces), len(G.steps)))
        import design
        own = design.describe(gname, G.design["options"])
        if own or G.design["edits"]:
            say("  DESIGN %s" % "; ".join(own + (["%d outline edit(s)" % len(G.design["edits"])]
                                                 if G.design["edits"] else [])))
        for note in G.design_notes:
            say("  NOTE " + note)
        bad = failed_checks(G)
        for label, a, b, tol in G.checks:
            ok = (a >= b) if tol is None else abs(a - b) <= tol
            all_ok &= ok
            say("  [%s] %s: %.1f vs %s" % ("PASS" if ok else "FAIL", label, a,
                                           (">= %.1f" % b) if tol is None else "%.1f (tol %.1f)" % (b, tol)))
        if args.check:
            continue
        if bad and not args.force:
            all_ok = False
            say("  [OUTPUT] not written: %d seam check(s) failed. Fix them, or use --force "
                "to write a copy stamped with the failure." % len(bad))
            continue
        if bad:
            mark_warning(G, "SEAM CHECK FAILED")
        if measurement_errors:
            mark_warning(G, "MEASUREMENTS FORCED")
        try:
            ok, summary = write_staged(G, args.out, nap=args.nap, width=width, stripes=stripes,
                                       uneven=args.uneven, steps=not args.no_steps, unit=args.unit, log=say)
        except Exception as ex:
            all_ok = False
            say("  [OUTPUT] %s could not be written: %s" % (G.title, ex))
            continue
        if not ok:
            all_ok = False
            say("  [OUTPUT] %s was not promoted: a rendered piece failed its size check." % G.title)
            continue
        garments.append(G)
        summaries.append(summary)
    if not args.check:
        os.makedirs(args.out, exist_ok=True)
        marker = os.path.join(args.out, "BUILD_FAILED.txt")
        if not args.only:
            if all_ok and os.path.exists(marker):
                os.remove(marker)
            if not all_ok:
                with open(marker, "w", encoding="utf-8") as f:
                    f.write("The last full build did not pass. Do not cut from newly written output; "
                            "read build_log.txt and fix the measurements or design.\n")
            # a partial or failed build must not replace the full index
            if all_ok:
                write_index(args.out, garments, raw, summaries)
        with open(os.path.join(args.out, "build_log.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(log + ["WARDROBE %s" % ("PASS" if all_ok else "FAIL")]) + "\n")
    print("WARDROBE %s" % ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
