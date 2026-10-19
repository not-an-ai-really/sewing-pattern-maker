#!/usr/bin/env python3
"""
make_wardrobe.py — XXL men's wardrobe drafted for the sewing-pattern projector.

Garments (all drafted from ONE shared body block so shoulders, armholes, collars and
sleeves match across the wardrobe):

  vest        zip-front vest, stand-up collar, 2 flapped patch pockets + chest pocket
  jacket      casual button-front work/chore jacket, point collar, 1-piece sleeves,
              2 lower patch pockets + chest pocket
  sport_coat  2-button single-breasted sport coat: 3-piece body (back / side panel /
              front), notched lapel, 2-piece sleeve with elbow ease + cuff vent,
              flap pockets, chest welt pocket, centre-back vent
  pants       flat-front trousers 38 x 34: slant front pockets, zip fly, back welt
              pockets, 2-piece waistband, belt loops

Output follows the projector toolkit conventions (sewing-patterns skill): white-on-black,
TRUE 1:1 mm at 100 dpi, every PNG drawn inside the 36" inch-gauge field (shared helpers
imported from tools/pattern_tool.py). One PNG per piece. Pieces taller than --max_h are
also split into overlapping SECTIONS with MATCH lines so each fits one projection.

    python make_wardrobe.py                     # all garments
    python make_wardrobe.py --only vest pants   # some garments
    python make_wardrobe.py --max_h 800         # smaller projection area
    python make_wardrobe.py --check             # seam-match + pixel checks only

Then per piece:  python tools\\keystone.py apply --sides "..." --w 1920 --h 1080 \\
                     --pattern "out\\xxl wardrob\\vest\\vest_back.png" --dpi 100 --out frame.png

Body measurements live in measurements.json next to this script (mm).
Drawn: CUT line = white edge; STITCH line = grey dashed; notches = black ticks across the
seam allowance; black = construction marks (darts, pockets, buttons, roll line, grain).
"""
import argparse
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(PROJECT, "tools"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image

import pattern_tool as pt   # gauge_canvas / draw_inch_rulers / _finalize_gauge

MM_PER_IN = 25.4
DPI = 100.0
GREY = (0.45, 0.45, 0.45)

# ------------------------------------------------------------------ geometry helpers

def P(x, y):
    return np.array([float(x), float(y)])


def unit(v):
    v = np.asarray(v, float)
    return v / np.hypot(v[0], v[1])


def cubic(p0, p1, p2, p3, n=24):
    p0, p1, p2, p3 = map(np.asarray, (p0, p1, p2, p3))
    t = np.linspace(0.0, 1.0, n + 1)[:, None]
    u = 1 - t
    pts = u**3 * p0 + 3 * u**2 * t * p1 + 3 * u * t**2 * p2 + t**3 * p3
    return [np.array(q) for q in pts]


def catmull(pts, n=14):
    """Catmull-Rom spline THROUGH the given points (endpoints included)."""
    pts = [np.asarray(p, float) for p in pts]
    Q = [pts[0]] + pts + [pts[-1]]
    out = [pts[0]]
    for i in range(1, len(Q) - 2):
        p0, p1, p2, p3 = Q[i - 1], Q[i], Q[i + 1], Q[i + 2]
        for t in np.linspace(0, 1, n + 1)[1:]:
            out.append(0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    return out


def plen(pts):
    return float(sum(np.hypot(*(np.asarray(pts[i + 1]) - np.asarray(pts[i])))
                     for i in range(len(pts) - 1)))


def point_at(pts, d):
    """Point at arc distance d along a polyline (clamped)."""
    acc = 0.0
    for i in range(len(pts) - 1):
        a, b = np.asarray(pts[i]), np.asarray(pts[i + 1])
        L = float(np.hypot(*(b - a)))
        if acc + L >= d and L > 0:
            return a + (b - a) * (d - acc) / L
        acc += L
    return np.asarray(pts[-1])


def x_at_y(pts, y, last=True):
    """x where a polyline crosses height y (last or first crossing)."""
    hits = []
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if (a[1] - y) * (b[1] - y) <= 0 and a[1] != b[1]:
            t = (y - a[1]) / (b[1] - a[1])
            hits.append(a[0] + t * (b[0] - a[0]))
    if not hits:
        raise ValueError("no crossing at y=%.1f" % y)
    return hits[-1] if last else hits[0]


def split_at_y(pts, y):
    """Split a polyline that runs downward-ish at its LAST crossing of y -> (upper, lower)."""
    idx = None
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if (a[1] - y) * (b[1] - y) <= 0 and a[1] != b[1]:
            idx = i
    a, b = pts[idx], pts[idx + 1]
    t = (y - a[1]) / (b[1] - a[1])
    m = a + t * (b - a)
    return list(pts[:idx + 1]) + [m], [m] + list(pts[idx + 1:])


def rot(p, c, ang):
    c_, s_ = math.cos(ang), math.sin(ang)
    d = np.asarray(p) - c
    return c + np.array([c_ * d[0] - s_ * d[1], s_ * d[0] + c_ * d[1]])


def signed_area(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return a / 2


def _isect(p, u, q, v):
    cr = u[0] * v[1] - u[1] * v[0]
    if abs(cr) < 1e-9:
        return None
    t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / cr
    return p + u * t


def offset_outline(pts, sas):
    """Cut line: offset every seam edge outward by its own seam allowance (mitred, bevelled
    when the mitre would overshoot)."""
    n = len(pts)
    s = 1.0 if signed_area(pts) > 0 else -1.0
    lines = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        u = unit(b - a)
        nrm = s * np.array([u[1], -u[0]])
        lines.append((a + nrm * sas[i], b + nrm * sas[i], u))
    out = []
    for i in range(n):
        pa, pb, pu = lines[i - 1]
        ca, cb, cu = lines[i]
        x = _isect(pa, pu, ca, cu)
        lim = 2.5 * max(sas[i - 1], sas[i], 2.0)
        if x is None or np.hypot(*(x - pts[i])) > lim:
            if np.hypot(*(pb - ca)) < 0.05:
                out.append(ca)
            else:
                out.extend([pb, ca])
        else:
            out.append(x)
    return out


def hline_inside(poly, y, x0, x1):
    """Segments of the horizontal line y (between x0..x1) that lie inside poly."""
    xs = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if (a[1] - y) * (b[1] - y) < 0:
            xs.append(a[0] + (y - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
    xs.sort()
    lo, hi = min(x0, x1), max(x0, x1)
    segs = []
    for i in range(0, len(xs) - 1, 2):
        a, b = max(xs[i], lo), min(xs[i + 1], hi)
        if b > a:
            segs.append((a, b))
    return segs


def rect(x0, y0, w, h):
    return [P(x0, y0), P(x0 + w, y0), P(x0 + w, y0 + h), P(x0, y0 + h)]


def rounded_rect_bottom(w, h, r, n=10):
    """Finished patch shape, origin top-left, y down, bottom corners rounded."""
    pts = [P(0, 0), P(w, 0)]
    pts += cubic(P(w, h - r), P(w, h - 0.45 * r), P(w - 0.45 * r, h), P(w - r, h), n)
    pts += cubic(P(r, h), P(0.45 * r, h), P(0, h - 0.45 * r), P(0, h - r), n)
    return pts


# ------------------------------------------------------------------ outline builder

class Outline:
    """Closed seam line built edge by edge; every edge carries its seam allowance."""

    def __init__(self, start):
        self.pts = [np.asarray(start, float)]
        self.sa = []
        self.marks = {}

    def mark(self, key):
        self.marks[key] = len(self.pts) - 1
        return self

    def to(self, p, sa):
        p = np.asarray(p, float)
        if np.hypot(*(p - self.pts[-1])) > 0.05:
            self.pts.append(p)
            self.sa.append(sa)
        return self

    def path(self, pts, sa):
        for p in list(pts)[1:] if np.hypot(*(np.asarray(pts[0]) - self.pts[-1])) < 0.5 else pts:
            self.to(p, sa)
        return self

    def close(self, sa):
        if np.hypot(*(self.pts[-1] - self.pts[0])) < 0.05:
            self.pts.pop()
            # the popped point's incoming edge becomes the closing edge
            self.sa[-1] = self.sa[-1]
        else:
            self.sa.append(sa)
        assert len(self.sa) == len(self.pts), (len(self.sa), len(self.pts))
        return self.pts, self.sa


class Piece:
    def __init__(self, garment, name, seam, sa, cut, fabric="self", fold=None, info=None):
        self.garment = garment
        self.name = name
        self.seam = [np.asarray(p, float) for p in seam]
        self.sa = list(sa)
        self.cut = cut                  # e.g. "CUT 2 (1 pair)"
        self.fabric = fabric            # self / lining / pocketing / interfacing
        self.fold = fold or []          # [(p0, p1)] fold edges (SA 0)
        self.info = info or []
        self.lines = []                 # (pts, style) construction lines
        self.notches = []               # seam-line points
        self.texts = []                 # (xy, text, size, rot)
        self.grain = None
        self.label_at = None
        self.label_rot = 0
        self.buttons = []
        self.holes = []                 # buttonholes as (p0, p1)
        self.cutline = offset_outline(self.seam, self.sa)

    def transform(self, fn):
        """Apply a rigid point map to everything drawn on the piece."""
        self.seam = [fn(p) for p in self.seam]
        self.notches = [fn(p) for p in self.notches]
        self.lines = [([fn(p) for p in pts], st) for pts, st in self.lines]
        self.texts = [(fn(p), t, sz, r) for p, t, sz, r in self.texts]
        self.buttons = [(fn(p), r) for p, r in self.buttons]
        self.holes = [(fn(a), fn(b)) for a, b in self.holes]
        self.fold = [(fn(a), fn(b)) for a, b in self.fold]
        if self.grain is not None:
            self.grain = (fn(self.grain[0]), fn(self.grain[1]))
        if self.label_at is not None:
            self.label_at = fn(self.label_at)
        self.cutline = offset_outline(self.seam, self.sa)

    @property
    def bbox(self):
        a = np.array(self.cutline)
        return a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()

    def seam_len(self, i0, i1):
        """Seam-line length from vertex i0 to i1 (forward, wrapping)."""
        n = len(self.seam)
        idx = [i0]
        while idx[-1] != i1:
            idx.append((idx[-1] + 1) % n)
        return plen([self.seam[i] for i in idx])

    @property
    def slug(self):
        return self.name.lower().replace(" ", "_").replace("/", "_")

    def n_pieces(self):
        return int(self.cut.split()[1]) if self.cut.split()[1].isdigit() else 1


def notch_on(pc, p):
    pc.notches.append(np.asarray(p, float))


def mirror_x(pts):
    return [P(-p[0], p[1]) for p in pts]


# ------------------------------------------------------------------ body block

GARMENT_BLOCK = {
    # ease = finished chest minus body chest (mm); sd_extra deepens the armhole;
    # sh_ext extends (+) / narrows (-) the shoulder; sh_drop = shoulder slope; cb_len =
    # nape to hem.
    "vest":       dict(ease=100, sd_extra=25, neck_extra=6, fnd_extra=10, sh_ext=-5,
                       sh_drop=55, cb_len=690),
    "jacket":     dict(ease=200, sd_extra=30, neck_extra=8, fnd_extra=0, sh_ext=20,
                       sh_drop=50, cb_len=760),
    "sport_coat": dict(ease=130, sd_extra=10, neck_extra=5, fnd_extra=0, sh_ext=15,
                       sh_drop=40, cb_len=800),
}


def body_block(m, g):
    """Shared torso block (half body). y DOWN; y=0 = high shoulder point (HPS) level.
    Back: x from CB (0) to side. Front: x from CF (0) to side. Returns key points + curves."""
    C = m["chest"]
    Cf = C + g["ease"]
    sd = C / 8 + 125 + g["sd_extra"]                 # HPS level -> underarm
    bnw = m["neck"] / 5 - 4 + g["neck_extra"]        # neck width (back = front)
    fnd = m["neck"] / 5 + 5 + g["fnd_extra"]         # front neck depth
    hps, nape = P(bnw, 0), P(0, 20)
    spx = m["shoulder"] / 2 + g["sh_ext"]
    sp = P(spx, g["sh_drop"])
    xb, xf = Cf / 4 - 10, Cf / 4 + 10                # side seam 10 mm toward the back
    ub, uf = P(xb, sd), P(xf, sd)
    ab = P(spx - 15, 20 + (sd - 20) * 0.5)           # across-back point
    af = P(spx - 30, sd * 0.62)                      # across-front point
    d = unit(sp - hps)
    perp = np.array([-d[1], d[0]])                   # down/inward from the shoulder line

    k = 0.4 * (ab[1] - sp[1])
    back_arm = cubic(sp, sp + perp * k, P(ab[0], ab[1] - 0.8 * k), ab) + \
        cubic(ab, P(ab[0], ab[1] + 0.55 * (sd - ab[1])), P(ab[0] + 0.45 * (xb - ab[0]), sd), ub)[1:]
    kf = 0.4 * (af[1] - sp[1])
    front_arm = cubic(sp, sp + perp * kf, P(af[0], af[1] - 0.8 * kf), af) + \
        cubic(af, P(af[0], af[1] + 0.5 * (sd - af[1])), P(af[0] + 0.35 * (xf - af[0]), sd), uf)[1:]
    back_neck = cubic(hps, P(bnw * 0.9, 15), P(bnw * 0.5, 20), nape)
    front_neck = cubic(hps, P(bnw, fnd * 0.55), P(bnw * 0.55, fnd), P(0, fnd))
    wy = 20 + m["nape_waist"]
    hy = 20 + g["cb_len"]
    return dict(C=C, Cf=Cf, sd=sd, bnw=bnw, fnd=fnd, hps=hps, nape=nape, sp=sp, xb=xb, xf=xf,
                ub=ub, uf=uf, ab=ab, af=af, back_arm=back_arm, front_arm=front_arm,
                back_neck=back_neck, front_neck=front_neck, wy=wy, hy=hy,
                back_ah=plen(back_arm), front_ah=plen(front_arm),
                ah=plen(back_arm) + plen(front_arm))


# ------------------------------------------------------------------ sleeves

def cap_y(x, B, CH):
    u = min(1.0, abs(x) / (B / 2))
    return CH * (1 - math.cos(math.pi * u)) / 2


def cap_curve(x0, x1, B, CH, n=60):
    return [P(x, cap_y(x, B, CH)) for x in np.linspace(x0, x1, n)]


def solve_cap(B, target):
    lo, hi = 40.0, 260.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if plen(cap_curve(-B / 2, B / 2, B, mid, 200)) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def sleeve_base(blk, B, Wc, SL, cap_ease):
    """One-piece base sleeve: x=0 centre line, front = -x, y DOWN from cap top. Cap height is
    SOLVED so the cap seam = armhole + cap_ease. Underarm edges straight (bicep -> cuff)."""
    target = blk["ah"] + cap_ease
    CH = solve_cap(B, target)
    cap = cap_curve(-B / 2, B / 2, B, CH, 200)
    # shoulder notch: front portion of the cap matches the front armhole share
    share = blk["front_ah"] / blk["ah"]
    top_notch = point_at(cap, plen(cap) * share)
    f_notch = point_at(cap, plen(cap) * share * 0.45)        # front single notch
    b_notch = point_at(cap, plen(cap) * (1 - (1 - share) * 0.45))
    return dict(B=B, Wc=Wc, SL=SL, CH=CH, cap=cap, cap_len=plen(cap), target=target, cap_ease=cap_ease,
                top_notch=top_notch, f_notch=f_notch, b_notch=b_notch)


def one_piece_sleeve(garment, s, sa_cap, sa_seam, hem):
    B, Wc, SL, CH = s["B"], s["Wc"], s["SL"], s["CH"]
    o = Outline(P(-B / 2, CH))
    o.path(s["cap"], sa_cap)
    o.to(P(Wc / 2, SL), sa_seam)
    o.to(P(-Wc / 2, SL), hem)
    pts, sa = o.close(sa_seam)
    pc = Piece(garment, "SLEEVE", pts, sa, "CUT 2 (1 pair)")
    for p in (s["top_notch"], s["f_notch"]):
        notch_on(pc, p)
    notch_on(pc, s["b_notch"] + P(-6, -1))
    notch_on(pc, s["b_notch"] + P(6, 1))
    ye = CH + (SL - CH) * 0.45
    pc.lines.append(([P(-B / 2 + (B - Wc) / 2 * (ye - CH) / (SL - CH), ye),
                      P(B / 2 - (B - Wc) / 2 * (ye - CH) / (SL - CH), ye)], "ref"))
    pc.texts.append((P(-40, ye - 8), "ELBOW", 12, 0))
    pc.lines.append(([P(-B / 2, CH), P(B / 2, CH)], "ref"))
    pc.texts.append((P(-60, CH - 8), "BICEP %.0f mm" % B, 12, 0))
    pc.lines.append(([P(-Wc / 2, SL), P(Wc / 2, SL)], "fold"))
    pc.texts.append((P(-60, SL - 8), "HEM FOLD", 12, 0))
    pc.grain = (P(0, CH * 0.6), P(0, SL - 60))
    pc.label_at = P(0, CH + (SL - CH) * 0.25)
    ease = s["cap_ease"]
    pc.info = ["single notch = FRONT, double = BACK",
               "cap seam %.0f mm = armhole %.0f + %.0f ease" % (s["cap_len"], s["cap_len"] - ease, ease)]
    return pc


def two_piece_sleeve(garment, s, sa_cap, sa_seam, hem, elbow_ease=8.0, vent=True):
    """Split the straight base sleeve along two forward-curving lines (front seam ~18% in
    from the front underarm, back seam ~24% in from the back underarm). The under sleeve's
    two strips are re-joined along the old underarm line by a RIGID rotation (both underarm
    edges are straight and equal), so every seam keeps its true length. The top sleeve is
    then spread 8 mm at the elbow on the back seam (elbow room + forward pitch); that 8 mm
    is eased in between the double notches."""
    B, Wc, SL, CH = s["B"], s["Wc"], s["SL"], s["CH"]
    ye = CH + (SL - CH) * 0.45
    L = lambda y: -B / 2 + (B - Wc) / 2 * (y - CH) / (SL - CH)
    R = lambda y: -L(y)
    bow = lambda y: math.sin(math.pi * min(1, max(0, (y - CH) / (SL - CH))))
    cF = lambda y: L(y) + 0.18 * (R(y) - L(y)) + 10 * bow(y)     # hollow front seam
    cB = lambda y: R(y) - 0.24 * (R(y) - L(y)) + 8 * bow(y)      # rounded back seam
    ys = np.linspace(CH, SL, 40)
    cutF = [P(cF(CH), cap_y(cF(CH), B, CH))] + [P(cF(y), y) for y in ys]
    cutB = [P(cB(CH), cap_y(cB(CH), B, CH))] + [P(cB(y), y) for y in ys]

    # --- top sleeve (front cut -> cap -> back cut)
    top_cap = cap_curve(cF(CH), cB(CH), B, CH, 120)
    top = top_cap + cutB[1:] + [P(cF(SL), SL)] + list(reversed(cutF[1:-1]))
    # elbow spread: rotate everything below the elbow about the front-seam elbow point
    hinge = P(cF(ye), ye)
    w = cB(ye) - cF(ye)
    ang = elbow_ease / w                       # opens the back edge, swings the cuff forward
    top_sp = [rot(p, hinge, ang) if p[1] > ye + 1e-6 else p for p in top]
    # rebuild with vent + SAs
    nb = len(top_cap)
    o = Outline(top_sp[0])
    o.path(top_sp[:nb], sa_cap)
    back_edge = top_sp[nb - 1: nb - 1 + len(cutB)]
    vent_h, vent_w = 110.0, 35.0
    yv = SL - vent_h
    if vent:
        upper = [p for p in back_edge if p[1] < rot(P(cB(yv), yv), hinge, ang)[1]]
        o.path(upper, sa_seam)
        v0 = rot(P(cB(yv), yv), hinge, ang)
        o.to(v0, sa_seam)
        o.to(rot(P(cB(yv) + vent_w, yv + vent_w), hinge, ang), sa_seam)
        o.to(rot(P(cB(SL) + vent_w, SL), hinge, ang), sa_seam)
    else:
        o.path(back_edge, sa_seam)
    cuff_front = rot(P(cF(SL), SL), hinge, ang)
    o.to(cuff_front, hem)
    front_edge = [rot(p, hinge, ang) if p[1] > ye + 1e-6 else p for p in reversed(cutF[1:])]
    o.path([cuff_front] + front_edge, sa_seam)
    pts, sa = o.close(sa_seam)
    tp = Piece(garment, "TOP SLEEVE", pts, sa, "CUT 2 (1 pair)")
    notch_on(tp, s["top_notch"])
    notch_on(tp, P(cF(ye), ye))
    for dy in (-60, 60):
        y = ye + dy
        notch_on(tp, rot(P(cB(y), y), hinge, ang) if y > ye else P(cB(y), y))
    tp.lines.append(([rot(P(cF(SL), SL), hinge, ang), rot(P(cB(SL) + (vent_w if vent else 0), SL), hinge, ang)], "fold"))
    tp.texts.append((rot(P(-40, SL - 10), hinge, ang), "HEM FOLD", 12, 0))
    if vent:
        for k in range(4):
            yb = SL - 30 - k * 20
            tp.buttons.append((rot(P(cB(yb) - 15, yb), hinge, ang), 7))
    tp.grain = (P(0, 40), rot(P(-10, SL - 80), hinge, ang))
    tp.label_at = P(0, CH + (SL - CH) * 0.22)
    tp.info = ["front seam: 1 notch @ elbow", "back seam: ease top sleeve %.0f mm between 2 notches"
               % elbow_ease, "4-button cuff vent"]

    # --- under sleeve: back strip in place + front strip rotated onto the underarm line
    A, A2 = P(-B / 2, CH), P(B / 2, CH)
    dL = P(-Wc / 2, SL) - A
    dR = P(Wc / 2, SL) - A2
    th = math.atan2(dR[1], dR[0]) - math.atan2(dL[1], dL[0])
    T = lambda p: A2 + (rot(p, A, th) - A)
    back_cap = cap_curve(cB(CH), B / 2, B, CH, 60)
    front_cap = [T(p) for p in cap_curve(-B / 2, cF(CH), B, CH, 60)]
    fcut = [T(p) for p in cutF]
    o = Outline(back_cap[0])
    o.path(back_cap, sa_cap)
    o.path(front_cap, sa_cap)
    o.path(fcut[1:], sa_seam)                  # front seam down to cuff
    o.to(P(Wc / 2, SL), hem)                   # (underarm line ends at the old cuff corner)
    o.to(P(cB(SL), SL), hem)
    if vent:
        o.to(P(cB(SL) - vent_w, SL), hem)
        o.to(P(cB(yv) - vent_w, yv + vent_w), sa_seam)
        o.to(P(cB(yv), yv), sa_seam)
        o.path([p for p in reversed(cutB[1:]) if p[1] <= yv], sa_seam)
    else:
        o.path(list(reversed(cutB[1:])), sa_seam)
    pts, sa = o.close(sa_seam)
    us = Piece(garment, "UNDER SLEEVE", pts, sa, "CUT 2 (1 pair)")
    notch_on(us, T(P(cF(ye), ye)))
    for dy in (-60, 60):
        notch_on(us, P(cB(ye + dy), ye + dy))
    us.lines.append(([A2, P(Wc / 2, SL)], "ref"))
    us.texts.append((A2 + P(6, 60), "UNDERARM", 11, -80))
    us.lines.append(([P(cB(SL) - (vent_w if vent else 0), SL), T(P(cF(SL), SL))], "fold"))
    us.label_at = P(B / 2, CH + (SL - CH) * 0.3)
    us.label_rot = 0
    us.transform(lambda p: rot(p, A2, -th / 2))
    gx = us.label_at[0] - 70
    us.grain = (P(gx, CH + 40), P(gx, SL - 80))
    us.info = ["front seam: 1 notch", "back seam: 2 notches"]
    # seam-length bookkeeping for the checks
    top_back = plen([p for p in back_edge])
    s["two_piece"] = dict(front_top=plen(front_edge), front_under=plen(fcut[1:]),
                          back_top=top_back, back_under=plen(cutB),
                          cap_total=plen(top_cap) + plen(back_cap) + plen(front_cap))
    return tp, us


# ------------------------------------------------------------------ VEST

def make_vest(m):
    G = "VEST"
    g = GARMENT_BLOCK["vest"]
    b = body_block(m, g)
    SA, NSA, HEM = 15.0, 10.0, 15.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    fd = 15.0                                         # front hem drop at CF (belly room)
    xb, xf = b["xb"], b["xf"] + 0.0
    pieces = []

    # BACK — cut 1 on fold
    o = Outline(b["nape"])
    o.to(P(0, hy), 0)
    o.to(P(xb + 8, hy), HEM).mark("side_hem")
    o.to(b["ub"], SA).mark("ub")
    o.path(list(reversed(b["back_arm"])), NSA).mark("sp")
    o.to(b["hps"], SA).mark("hps")
    o.path(b["back_neck"], NSA)
    pts, sa = o.close(NSA)
    bk = Piece(G, "BACK", pts, sa, "CUT 1 ON FOLD", fold=[(b["nape"], P(0, hy))])
    bk.side_len = bk.seam_len(o.marks["side_hem"], o.marks["ub"])
    bk.sh_len = bk.seam_len(o.marks["sp"], o.marks["hps"])
    notch_on(bk, P(xb + 8 * (wy - sd) / (hy - sd), wy))
    notch_on(bk, b["ab"])
    bk.lines.append(([P(0, wy), P(xb, wy)], "ref"))
    bk.texts.append((P(30, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(140, 120), P(140, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 60)
    bk.info = ["chest %.0f finished (body %.0f + %.0f ease)" % (b["Cf"], b["C"], g["ease"])]
    pieces.append(bk)

    # FRONT — cut 2 (zip on CF, no overlap)
    hem_y = lambda x: hy + fd * (1 - x / (xf + 8))
    o = Outline(P(0, b["fnd"]))
    o.to(P(0, hem_y(0)), SA)
    o.to(P(xf + 8, hy), HEM).mark("side_hem")
    o.to(b["uf"], SA).mark("uf")
    o.path(list(reversed(b["front_arm"])), NSA).mark("sp")
    o.to(b["hps"], SA).mark("hps")
    o.path(b["front_neck"], NSA)
    pts, sa = o.close(NSA)
    fr = Piece(G, "FRONT", pts, sa, "CUT 2 (1 pair)")
    fr.side_len = fr.seam_len(o.marks["side_hem"], o.marks["uf"])
    fr.sh_len = fr.seam_len(o.marks["sp"], o.marks["hps"])
    notch_on(fr, P(xf + 8 * (wy - sd) / (hy - sd), wy))
    notch_on(fr, b["af"])
    # lower patch pocket with flap
    pw, ph, px, py = 190.0, 210.0, 60.0, wy - 30
    fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 30)]
    fr.lines.append((fin + [fin[0]], "place"))
    fr.lines.append(([P(px - 5, py - 18), P(px + pw + 5, py - 18)], "place"))
    fr.texts.append((P(px + 10, py + 30), "POCKET", 13, 0))
    fr.texts.append((P(px + 10, py - 26), "FLAP SEAM LINE", 11, 0))
    # chest pocket (left front only)
    cw, ch, cx, cy = 130.0, 150.0, 75.0, sd - 15
    cfin = [q + P(cx, cy) for q in rounded_rect_bottom(cw, ch, 15)]
    fr.lines.append((cfin + [cfin[0]], "place"))
    fr.texts.append((P(cx + 6, cy + 25), "CHEST POCKET", 11, 0))
    fr.texts.append((P(cx + 6, cy + 45), "LEFT FRONT ONLY", 11, 0))
    fr.lines.append(([P(0, b["fnd"] + 5), P(0, hem_y(0) - 5)], "cf"))
    fr.texts.append((P(8, b["fnd"] + 60), "CF / ZIP EDGE", 11, -90))
    fr.lines.append(([P(0, wy), P(xf, wy)], "ref"))
    fr.grain = (P(270, 140), P(270, wy - 40))
    fr.label_at = P(xf * 0.5, b["fnd"] + 140)
    fr.info = ["zip: separating, %.0f mm (%.0f in)" % (hy - b["fnd"] + 60, (hy - b["fnd"] + 60) / 25.4)]
    pieces.append(fr)

    # STAND COLLAR — cut 2 on fold (outer + inner) + 1 interfacing
    NL = plen(b["back_neck"]) + plen(b["front_neck"])
    stand = 65.0
    xs = np.linspace(0, 1, 50)
    lift = lambda t: -12 * (0 if t < 0.55 else ((t - 0.55) / 0.45) ** 2)
    raw = [P(t, lift(t)) for t in xs]
    # scale the neck edge so its arc length == neckline
    scale = 1.0
    for _ in range(20):
        edge = [P(q[0] * NL * scale, q[1]) for q in raw]
        scale *= NL / plen(edge)
    edge = [P(q[0] * NL * scale, q[1]) for q in raw]
    top = [q + P(0, -stand) for q in reversed(edge)]
    o = Outline(edge[0])
    o.path(edge, NSA).mark("front_bot")
    o.to(top[0], NSA)
    o.path(top, NSA)
    pts, sa = o.close(0)
    co = Piece(G, "STAND COLLAR", pts, sa, "CUT 2 ON FOLD", fold=[(top[-1], edge[0])],
               info=["+1 interfacing; finished height %.0f mm" % stand,
                     "neck seam %.0f = back %.0f + front %.0f" % (plen(edge), plen(b["back_neck"]), plen(b["front_neck"]))])
    co.neck_len = plen(edge)
    notch_on(co, point_at(edge, plen(b["back_neck"])))
    co.texts.append((point_at(edge, plen(b["back_neck"])) + P(-30, -12), "SHOULDER", 11, 0))
    co.grain = (P(40, -stand + 12), P(NL - 30, -stand + 12))
    co.label_at = P(NL * 0.45, -stand * 0.55)
    pieces.append(co)

    # FRONT ZIP FACING — cut 2
    fw = 70.0
    ys = [q for q in b["front_neck"] if q[0] <= fw]
    nk = P(fw, x_at_y([P(q[1], q[0]) for q in b["front_neck"]], fw))   # neck point at x=fw
    neck_part = [nk] + [q for q in b["front_neck"] if q[0] < fw]
    o = Outline(nk)
    o.path(neck_part, NSA)
    o.to(P(0, hem_y(0)), SA)
    o.to(P(fw, hem_y(fw)), HEM)
    pts, sa = o.close(NSA)
    pieces.append(Piece(G, "FRONT FACING", pts, sa, "CUT 2 (1 pair)",
                        info=["zip sandwiched between front + facing"]))
    pieces[-1].grain = (P(fw / 2, b["fnd"] + 60), P(fw / 2, hy - 60))
    pieces[-1].label_at = P(fw / 2, (hy + b["fnd"]) / 2)
    pieces[-1].label_rot = -90

    # BACK NECK FACING — cut 1 on fold
    s40 = b["hps"] + unit(b["sp"] - b["hps"]) * 40
    inner = cubic(s40, s40 + P(-5, 45), P(30, 90), P(0, 90))
    o = Outline(b["nape"])
    o.path(list(reversed(b["back_neck"])), NSA)
    o.to(s40, SA)
    o.path(inner, 0)          # free edge, overlocked
    pts, sa = o.close(0)
    nf = Piece(G, "BACK NECK FACING", pts, sa, "CUT 1 ON FOLD", fold=[(P(0, 90), b["nape"])],
               info=["inner edge: overlock, no SA"])
    nf.grain = (P(25, 35), P(25, 80))
    nf.label_at = P(70, 55)
    pieces.append(nf)

    # POCKETS
    o = Outline(P(0, -35))
    shape = rounded_rect_bottom(pw, ph, 30)
    o.to(P(pw, -35), 0)
    o.to(P(pw, 0), 10)
    o.path(shape[1:], 10)
    pts, sa = o.close(10)
    pk = Piece(G, "LOWER POCKET", pts, sa, "CUT 2", info=["top 35 mm self-facing: fold + topstitch"])
    pk.lines.append(([P(0, 0), P(pw, 0)], "fold"))
    pk.grain = (P(pw / 2, 15), P(pw / 2, ph - 30))
    pk.label_at = P(pw / 2, ph * 0.45)
    pieces.append(pk)

    fl = rounded_rect_bottom(pw + 10, 75, 20)
    pieces.append(Piece(G, "POCKET FLAP", fl, [10] * len(fl), "CUT 4 (2 self + 2 self/lining)",
                        info=["sew top edge on flap line, flip down"]))
    pieces[-1].grain = (P(30, 10), P(30, 65))
    pieces[-1].label_at = P((pw + 10) / 2 + 20, 38)

    o = Outline(P(0, -30))
    o.to(P(cw, -30), 0)
    o.to(P(cw, 0), 10)
    o.path(rounded_rect_bottom(cw, ch, 15)[1:], 10)
    pts, sa = o.close(10)
    cp = Piece(G, "CHEST POCKET", pts, sa, "CUT 1", info=["left front only"])
    cp.lines.append(([P(0, 0), P(cw, 0)], "fold"))
    cp.grain = (P(cw / 2 + 30, 15), P(cw / 2 + 30, ch - 20))
    cp.label_at = P(cw / 2, ch * 0.45)
    pieces.append(cp)

    checks = [("vest side seam back vs front", bk.side_len, fr.side_len, 3),
              ("vest shoulder seam back vs front", bk.sh_len, fr.sh_len, 1),
              ("vest collar neck vs back+front neckline", co.neck_len,
               plen(b["back_neck"]) + plen(b["front_neck"]), 2)]
    notes = dict(block=b, ease=g["ease"])
    return pieces, checks, notes


# ------------------------------------------------------------------ JACKET

def make_jacket(m):
    G = "JACKET"
    g = GARMENT_BLOCK["jacket"]
    b = body_block(m, g)
    SA, NSA, HEM = 15.0, 10.0, 35.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    ext, fd = 25.0, 20.0
    xb, xf = b["xb"], b["xf"]
    pieces = []

    o = Outline(b["nape"])
    o.to(P(0, hy), 0)
    o.to(P(xb, hy), HEM).mark("side_hem")
    o.to(b["ub"], SA).mark("ub")
    o.path(list(reversed(b["back_arm"])), SA).mark("sp")
    o.to(b["hps"], SA).mark("hps")
    o.path(b["back_neck"], NSA)
    pts, sa = o.close(NSA)
    bk = Piece(G, "BACK", pts, sa, "CUT 1 ON FOLD", fold=[(b["nape"], P(0, hy))])
    bk.side_len = bk.seam_len(o.marks["side_hem"], o.marks["ub"])
    bk.sh_len = bk.seam_len(o.marks["sp"], o.marks["hps"])
    notch_on(bk, P(xb, wy))
    notch_on(bk, b["ab"] + P(-2, -6))
    notch_on(bk, b["ab"] + P(0, 6))
    bk.lines.append(([P(0, hy), P(xb, hy)], "fold"))
    bk.texts.append((P(30, hy - 8), "HEM FOLD", 12, 0))
    bk.lines.append(([P(0, wy), P(xb, wy)], "ref"))
    bk.texts.append((P(30, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(150, 120), P(150, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 70)
    bk.info = ["chest %.0f finished (body %.0f + %.0f ease)" % (b["Cf"], b["C"], g["ease"])]
    pieces.append(bk)

    hem_y = lambda x: hy + fd * (1 - (x + ext) / (xf + ext))
    o = Outline(P(0, b["fnd"]))
    o.to(P(-ext, b["fnd"]), NSA)
    o.to(P(-ext, hem_y(-ext)), SA)
    o.to(P(xf, hy), HEM).mark("side_hem")
    o.to(b["uf"], SA).mark("uf")
    o.path(list(reversed(b["front_arm"])), SA).mark("sp")
    o.to(b["hps"], SA).mark("hps")
    o.path(b["front_neck"], NSA)
    pts, sa = o.close(NSA)
    fr = Piece(G, "FRONT", pts, sa, "CUT 2 (1 pair)")
    fr.side_len = fr.seam_len(o.marks["side_hem"], o.marks["uf"])
    fr.sh_len = fr.seam_len(o.marks["sp"], o.marks["hps"])
    notch_on(fr, P(xf, wy))
    notch_on(fr, b["af"])
    fr.lines.append(([P(0, b["fnd"] + 4), P(0, hem_y(0) - 4)], "cf"))
    fr.texts.append((P(6, b["fnd"] + 70), "CF", 12, -90))
    fr.lines.append(([P(-ext, hem_y(-ext)), P(xf, hy)], "fold"))
    # 6 buttons, top one 20 mm below the neck, bottom one 130 mm above the hem
    by = np.linspace(b["fnd"] + 20, hy - 130, 6)
    for y in by:
        fr.buttons.append((P(0, y), 11))
        fr.holes.append((P(-3, y), P(22 + 3, y)))
    # lower patch pockets + chest pocket (left)
    pw, ph, px, py = 210.0, 230.0, 45.0, wy + 25
    fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 25)]
    fr.lines.append((fin + [fin[0]], "place"))
    fr.texts.append((P(px + 12, py + 30), "PATCH POCKET", 13, 0))
    cw, ch, cx, cy = 150.0, 170.0, 60.0, sd - 50
    cfin = [q + P(cx, cy) for q in rounded_rect_bottom(cw, ch, 15)]
    fr.lines.append((cfin + [cfin[0]], "place"))
    fr.texts.append((P(cx + 8, cy + 26), "CHEST POCKET", 11, 0))
    fr.texts.append((P(cx + 8, cy + 46), "LEFT FRONT ONLY", 11, 0))
    fr.grain = (P(290, 150), P(290, wy))
    fr.label_at = P(xf * 0.55, b["fnd"] + 120)
    fr.info = ["buttonholes: wearer's LEFT front", "buttons: RIGHT front on CF (22 mm)"]
    pieces.append(fr)

    # FRONT FACING
    s40 = b["hps"] + unit(b["sp"] - b["hps"]) * 40
    inner = catmull([s40, P(105, sd), P(85, hy - 100), P(85, hem_y(85))], 10)
    o = Outline(P(0, b["fnd"]))
    o.to(P(-ext, b["fnd"]), NSA)
    o.to(P(-ext, hem_y(-ext)), SA)
    o.to(inner[-1], HEM)
    o.path(list(reversed(inner)), 0)
    o.to(b["hps"], SA)
    o.path(b["front_neck"], NSA)
    pts, sa = o.close(NSA)
    ff = Piece(G, "FRONT FACING", pts, sa, "CUT 2 (1 pair) + interfacing",
               info=["inner edge: overlock, no SA"])
    ff.grain = (P(30, 200), P(30, hy - 100))
    ff.label_at = P(40, (sd + hy) / 2)
    ff.label_rot = -90
    pieces.append(ff)

    # BACK NECK FACING
    s40b = b["hps"] + unit(b["sp"] - b["hps"]) * 40
    inner = cubic(s40b, s40b + P(-5, 45), P(30, 95), P(0, 95))
    o = Outline(b["nape"])
    o.path(list(reversed(b["back_neck"])), NSA)
    o.to(s40b, SA)
    o.path(inner, 0)
    pts, sa = o.close(0)
    nf = Piece(G, "BACK NECK FACING", pts, sa, "CUT 1 ON FOLD + interfacing",
               fold=[(P(0, 95), b["nape"])])
    nf.grain = (P(25, 35), P(25, 85))
    nf.label_at = P(75, 60)
    pieces.append(nf)

    # POINT COLLAR (one piece) — cut 2 on fold
    NL = plen(b["back_neck"]) + plen(b["front_neck"])
    Lb = plen(b["back_neck"])
    edge = [P(0, 0), P(Lb, 0)] + cubic(P(Lb, 0), P(Lb + (NL - Lb) * 0.5, 0),
                                       P(NL - 25, -6), P(NL, -16), 16)[1:]
    for _ in range(10):                       # stretch x so the neck edge == neckline length
        k = NL / plen(edge)
        edge = [P(q[0] * k, q[1]) for q in edge]
    cp_ = edge[-1] + P(32, -98)               # collar point
    outer = [cp_, P(NL * 0.6, -92), P(0, -88)]
    o = Outline(P(0, 0))
    o.path(edge, NSA)
    o.to(cp_, NSA)
    o.path(catmull(outer, 12), NSA)
    pts, sa = o.close(0)
    col = Piece(G, "COLLAR", pts, sa, "CUT 2 ON FOLD + 1 interfacing", fold=[(P(0, -88), P(0, 0))],
                info=["neck seam %.0f mm = neckline" % plen(edge)])
    col.neck_len = plen(edge)
    notch_on(col, P(Lb, 0))
    col.texts.append((P(Lb - 30, -14), "SHOULDER", 11, 0))
    col.lines.append(([P(0, -40), P(NL - 10, -40)], "ref"))
    col.texts.append((P(30, -46), "ROLL LINE", 11, 0))
    col.grain = (P(40, -70), P(NL - 60, -70))
    col.label_at = P(NL * 0.45, -22)
    pieces.append(col)

    # SLEEVE (one piece)
    B = m["bicep"] + 110
    s = sleeve_base(b, B, 310.0, m["sleeve"] + 15 - g["sh_ext"], 15.0)
    sl = one_piece_sleeve(G, s, SA, SA, 40.0)
    pieces.append(sl)

    # POCKETS
    for nm, w_, h_, r_, top_, cutn in (("LOWER POCKET", pw, ph, 25, 40, "CUT 2"),
                                       ("CHEST POCKET", cw, ch, 15, 35, "CUT 1")):
        o = Outline(P(0, -top_))
        o.to(P(w_, -top_), 0)
        o.to(P(w_, 0), 10)
        o.path(rounded_rect_bottom(w_, h_, r_)[1:], 10)
        pts, sa = o.close(10)
        pk = Piece(G, nm, pts, sa, cutn, info=["top %.0f mm self-facing: fold + topstitch" % top_]
                   + (["left front only"] if nm == "CHEST POCKET" else []))
        pk.lines.append(([P(0, 0), P(w_, 0)], "fold"))
        pk.grain = (P(w_ / 2 + 40, 15), P(w_ / 2 + 40, h_ - 30))
        pk.label_at = P(w_ / 2, h_ * 0.45)
        pieces.append(pk)

    checks = [("jacket side seam back vs front", bk.side_len, fr.side_len, 4),
              ("jacket shoulder seam back vs front", bk.sh_len, fr.sh_len, 1),
              ("jacket collar neck vs neckline", col.neck_len, NL, 2),
              ("jacket sleeve cap vs armhole + 15 ease", s["cap_len"], b["ah"] + 15, 2)]
    return pieces, checks, dict(block=b, sleeve=s, ease=g["ease"])


# ------------------------------------------------------------------ SPORT COAT

def make_sport_coat(m):
    G = "SPORT COAT"
    g = GARMENT_BLOCK["sport_coat"]
    b = body_block(m, g)
    SA, NSA, HEM = 15.0, 10.0, 40.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    Wt = b["Cf"] / 2                          # combined back+front half width
    ext, fd = 20.0, 20.0
    pieces = []

    # suppression profile (0 at armhole, 1 at waist, 0 at hem)
    def f_sup(y, yt):
        if y <= yt:
            return 0.0
        if y <= wy:
            return math.sin(math.pi / 2 * (y - yt) / (wy - yt))
        return math.cos(math.pi / 2 * min(1.0, (y - wy) / (hy - wy)))

    # hem heights (combined X: back 0..xb, front xb..Wt) — front drops fd at CF
    def hem_X(X):
        return hy if X <= b["xb"] else hy + fd * (X - b["xb"]) / (Wt - b["xb"])

    # back panel seam
    ytb = sd - 40
    upper_b, lower_b = split_at_y(b["back_arm"], ytb)      # SP..Pb, Pb..U
    Pb = upper_b[-1]
    xcb = lambda y: Pb[0] + 3 * min(1, (y - ytb) / (wy - ytb)) + 2 * max(0, (y - wy) / (hy - wy))
    s_back, s_pan_b = 20.0, 15.0
    ys = np.linspace(ytb, hy, 50)
    back_edge = [P(xcb(y) - s_back * f_sup(y, ytb), y) for y in ys]
    panel_b_edge = [P(xcb(y) + s_pan_b * f_sup(y, ytb), y) for y in ys]
    back_edge[-1] = P(back_edge[-1][0], hy)
    panel_b_edge[-1] = P(panel_b_edge[-1][0], hem_X(panel_b_edge[-1][0]))

    # front panel seam (front coords x from CF)
    ytf = sd - 35
    upper_f, lower_f = split_at_y(b["front_arm"], ytf)
    Pf = upper_f[-1]
    xcf = lambda y: Pf[0] + 5 * min(1, (y - ytf) / (wy - ytf)) + 5 * max(0, (y - wy) / (hy - wy))
    s_front, s_pan_f = 20.0, 15.0
    front_edge_f = [P(xcf(y) - s_front * f_sup(y, ytf), y) for y in np.linspace(ytf, hy, 50)]
    panel_f_edge_X = [P(Wt - (xcf(y) + s_pan_f * f_sup(y, ytf)), y) for y in np.linspace(ytf, hy, 50)]
    fh = lambda x: hy + fd * (1 - x / (Wt - b["xb"]))          # front hem in front coords
    front_edge_f[-1] = P(front_edge_f[-1][0], fh(front_edge_f[-1][0]))
    panel_f_edge_X[-1] = P(panel_f_edge_X[-1][0], hem_X(panel_f_edge_X[-1][0]))

    # ---- BACK (CB seam with swayback + centre vent), cut 2
    cbx = lambda y: 0 if y <= b["ab"][1] else 15 * math.sin(math.pi / 2 * min(1, (y - b["ab"][1]) / (wy - b["ab"][1])))
    vent_top = hy - 260
    cb_line = [P(cbx(y), y) for y in np.linspace(20, vent_top, 40)]
    o = Outline(b["nape"])
    o.path(cb_line, SA)
    o.to(P(15 - 40, vent_top + 40), SA)
    o.to(P(15 - 40, hy), SA)
    o.to(back_edge[-1], HEM).mark("b_hem")
    o.path(list(reversed(back_edge)), SA).mark("pb")
    o.path(list(reversed(upper_b)), SA).mark("sp")
    o.to(b["hps"], SA).mark("hps")
    o.path(b["back_neck"], NSA)
    pts, sa = o.close(NSA)
    bk = Piece(G, "BACK", pts, sa, "CUT 2 (1 pair)")
    bk.seam_b = bk.seam_len(o.marks["b_hem"], o.marks["pb"])
    bk.sh_len = bk.seam_len(o.marks["sp"], o.marks["hps"])
    notch_on(bk, P(xcb(wy) - s_back, wy))
    notch_on(bk, b["ab"] + P(-1, -6))
    notch_on(bk, b["ab"] + P(0, 6))
    bk.lines.append(([P(15, vent_top), P(15, hy)], "cf"))
    bk.texts.append((P(22, vent_top + 30), "CB / VENT FOLD", 11, -90))
    bk.lines.append(([P(-25, hy), back_edge[-1]], "fold"))
    bk.lines.append(([P(cbx(wy), wy), P(xcb(wy) - s_back, wy)], "ref"))
    bk.texts.append((P(40, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(120, 120), P(120, hy - 80))
    bk.label_at = P(130, sd + 40)
    bk.info = ["CB seam 15 mm; centre vent: right back folds under,",
               "left back = underlap. Chest %.0f finished" % b["Cf"]]
    pieces.append(bk)

    # ---- SIDE PANEL (combined X coords, translated so its left edge is near 0)
    lower_f_X = [P(Wt - q[0], q[1]) for q in lower_f]          # Pf..U in combined X
    o = Outline(Pb)
    o.path(panel_b_edge, SA).mark("pb_hem")
    o.to(panel_f_edge_X[-1], HEM).mark("pf_hem")
    o.path(list(reversed(panel_f_edge_X)), SA).mark("pf")
    o.path(lower_f_X, SA)                                    # Pf -> U (front armhole bottom)
    o.path(list(reversed(lower_b)), SA)                      # U -> Pb (back armhole bottom)
    pts, sa = o.close(SA)
    dx = -Pb[0] + 20
    pts = [q + P(dx, 0) for q in pts]
    sp_ = Piece(G, "SIDE PANEL", pts, sa, "CUT 2 (1 pair)")
    sp_.seam_b = sp_.seam_len(0, o.marks["pb_hem"])
    sp_.seam_f = sp_.seam_len(o.marks["pf_hem"], o.marks["pf"])
    notch_on(sp_, P(xcb(wy) + s_pan_b + dx, wy))
    notch_on(sp_, P(Wt - (xcf(wy) + s_pan_f) + dx, wy))
    notch_on(sp_, P(b["xb"] + dx, sd))
    sp_.texts.append((P(b["xb"] + dx - 30, sd + 22), "SIDE SEAM PT", 10, 0))
    sp_.grain = (P(b["xb"] + dx, sd + 60), P(b["xb"] + dx, hy - 80))
    sp_.label_at = P(b["xb"] + dx, wy - 60)
    sp_.label_rot = -90
    sp_.combined_dx = dx
    pieces.append(sp_)

    # ---- FRONT with notched lapel (front coords: x from CF, lapel side = -x)
    hps, spt = b["hps"], b["sp"]
    R0 = hps + unit(hps - spt) * 20                 # roll line top, 20 mm past the neck point
    y_break = wy
    Bp = P(-ext, y_break)
    r = unit(Bp - R0)
    nl = np.array([-r[1], r[0]])                    # toward the lapel (beyond the front edge)
    pp = lambda u, v: R0 + r * u + nl * v
    Lr = float(np.hypot(*(Bp - R0)))
    Wl = 88.0                                       # lapel width (XXL ~ 3.5 in)
    Gc = pp(55, 0)
    T = pp(95, Wl + 4)
    gdir = unit(T - Gc)
    Nk = Gc - gdir * 25
    Nc = T - gdir * 38                              # collar notch (collar ends here)
    neck = cubic(hps, hps + P(-2, 22), Nk + P(8, -18), Nk, 12)
    lapel = cubic(T, pp(95 + 130, Wl + 2), pp(Lr * 0.70, Wl * 0.55), Bp, 30)
    hyf = hy + fd
    cut0 = P(-ext, hyf - 90)
    cutaway = cubic(cut0, P(-ext, hyf - 35), P(-ext + 30, hyf), P(-ext + 85, hyf), 14)
    hem_front = [P(x, fh(max(x, 0)) if x > 0 else hyf) for x in np.linspace(-ext + 85, front_edge_f[-1][0], 6)]
    o = Outline(hps)
    o.to(spt, SA).mark("sp")
    o.path(upper_f, SA).mark("pf")
    o.path(front_edge_f, SA).mark("f_hem")
    o.path(list(reversed(hem_front)), HEM)
    o.path(list(reversed(cutaway)), SA)
    o.to(Bp, SA).mark("bp")
    o.path(list(reversed(lapel)), SA).mark("T")
    o.to(Nk, NSA).mark("nk")
    o.path(list(reversed(neck)), NSA)
    pts, sa = o.close(NSA)
    fr = Piece(G, "FRONT", pts, sa, "CUT 2 (1 pair) + fusible front")
    fr.seam_f = fr.seam_len(o.marks["pf"], o.marks["f_hem"])
    fr.sh_len = fr.seam_len(0, o.marks["sp"])
    notch_on(fr, P(xcf(wy) - s_front, wy))
    notch_on(fr, b["af"])
    notch_on(fr, Nc)
    notch_on(fr, Bp)
    fr.lines.append(([R0, Bp], "roll"))
    fr.texts.append(((R0 + Bp) / 2 + P(12, 0), "ROLL LINE", 11, -math.degrees(math.atan2(r[1], r[0]))))
    fr.lines.append(([P(0, b["fnd"] + 40), P(0, hy + fd - 5)], "cf"))
    # buttons (2) on CF, holes on the lapel side
    for y in (y_break, y_break + 100):
        fr.buttons.append((P(0, y), 10))
        fr.holes.append((P(-3, y), P(24, y)))
    # front fisheye dart (from flap-pocket line up to below the chest)
    yp = wy + 75
    xd = 115.0
    dart_w = 16.0
    d_top = P(xd, sd + 50)
    dl = catmull([d_top, P(xd - dart_w / 2, wy), P(xd - 4, yp)], 10)
    dr = catmull([d_top, P(xd + dart_w / 2, wy), P(xd + 4, yp)], 10)
    fr.lines.append((dl, "dart"))
    fr.lines.append((dr, "dart"))
    fr.texts.append((d_top + P(-12, -10), "DART", 11, 0))
    # flap pocket mouth (continues onto the side panel)
    pk_x0, pk_len = 55.0, 170.0
    poly = fr.seam
    for a, c in hline_inside(poly, yp, pk_x0, pk_x0 + pk_len):
        fr.lines.append(([P(a, yp), P(c, yp)], "pocket"))
    fr.texts.append((P(pk_x0, yp + 18), "FLAP POCKET MOUTH", 11, 0))
    # pocket mouth part on the side panel
    spoly = [q - P(sp_.combined_dx, 0) for q in sp_.seam]
    X0, X1 = Wt - (pk_x0 + pk_len), Wt - pk_x0
    for a, c in hline_inside(spoly, yp, X0, X1):
        sp_.lines.append(([P(a + sp_.combined_dx, yp), P(c + sp_.combined_dx, yp)], "pocket"))
    # chest welt (left front)
    wy0 = sd - 20
    welt = [P(150, wy0 + 8), P(255, wy0 - 10)]
    fr.lines.append((welt, "pocket"))
    fr.texts.append((P(150, wy0 + 30), "CHEST WELT (LEFT)", 11, 0))
    fr.grain = (P(60, 160), P(60, wy - 40))
    fr.label_at = P(185, wy + 190)
    fr.info = ["lapel %.0f mm; break at top button" % Wl,
               "holes: wearer's LEFT front"]
    pieces.append(fr)

    # ---- FRONT FACING (includes lapel)
    s40 = hps + unit(spt - hps) * 40
    inner = catmull([s40, P(155, 200), P(115, sd + 60), P(80, hyf - 10)], 12)
    o = Outline(hps)
    o.to(s40, SA)
    o.path(inner, 0)
    o.to(P(80, fh(80)), 0)
    hem_fc = [P(x, fh(max(x, 0)) if x > 0 else hyf) for x in np.linspace(-ext + 85, 80, 4)]
    o.path(list(reversed(hem_fc)), HEM)
    o.path(list(reversed(cutaway)), SA)
    o.to(Bp, SA)
    o.path(list(reversed(lapel)), SA)
    o.to(Nk, NSA)
    o.path(list(reversed(neck)), NSA)
    pts, sa = o.close(NSA)
    fc = Piece(G, "FRONT FACING", pts, sa, "CUT 2 (1 pair) + fusible",
               info=["add 3 mm at lapel edge for turn of cloth", "inner edge: lining seam, SA incl."])
    # facing inner edge joins the lining: give it SA after all
    fc.sa = [SA if s_ == 0 else s_ for s_ in fc.sa]
    fc.cutline = offset_outline(fc.seam, fc.sa)
    notch_on(fc, Nc)
    notch_on(fc, Bp)
    fc.lines.append(([R0, Bp], "roll"))
    fc.grain = (P(20, 220), P(20, hy - 120))
    fc.label_at = P(40, (sd + hy) / 2)
    fc.label_rot = -90
    pieces.append(fc)

    # ---- NOTCHED COLLAR (top collar cut 1 on fold; under collar cut 2 bias)
    Lb = plen(b["back_neck"])
    Lf = plen(neck) + float(np.hypot(*(Nc - Nk)))
    NL = Lb + Lf
    stand, fall = 30.0, 45.0
    H = stand + fall
    edge = [P(0, 0), P(Lb, 0)] + cubic(P(Lb, 0), P(Lb + Lf * 0.45, 0), P(NL - 30, 10), P(NL, 22), 16)[1:]
    for _ in range(10):
        k = NL / plen(edge)
        edge = [P(q[0] * k, q[1]) for q in edge]
    E = edge[-1]
    CP = E + P(22, -50)                           # collar point
    outer = catmull([CP, P(Lb + 30, -H), P(0, -H)], 14)
    o = Outline(P(0, 0))
    o.path(edge, NSA)
    o.to(CP, NSA)
    o.path(outer, NSA)
    pts, sa = o.close(0)
    col = Piece(G, "COLLAR", pts, sa, "TOP: CUT 1 ON FOLD | UNDER: CUT 2 BIAS (felt)",
                fold=[(P(0, -H), P(0, 0))],
                info=["under collar: add 10 mm SA at CB, trim 3 mm off outer edge",
                      "neck seam %.0f = back %.0f + front %.0f" % (plen(edge), Lb, Lf)])
    col.neck_len = plen(edge)
    notch_on(col, P(Lb, 0))
    col.lines.append(([P(0, -stand), P(Lb, -stand)] + [q + P(0, -stand) for q in edge[2:-3]], "roll"))
    col.texts.append((P(NL * 0.62, -stand - 6), "ROLL LINE", 11, 0))
    col.grain = (P(NL * 0.85, -H + 14), P(NL * 0.85, -10))
    col.label_at = P(NL * 0.42, -H * 0.6)
    pieces.append(col)

    # ---- TWO-PIECE SLEEVE
    B = m["bicep"] + 90
    s = sleeve_base(b, B, 300.0, m["sleeve"] + 10 - g["sh_ext"] + 15, 35.0)
    tp, us = two_piece_sleeve(G, s, NSA, SA, HEM, elbow_ease=8.0, vent=True)
    pieces += [tp, us]

    # ---- small pieces
    def rect_piece(name, w, h, cut, fabric="self", info=None, sa_=10.0, fold_line=None):
        pts_ = rect(0, 0, w, h)
        pc = Piece(G, name, pts_, [sa_] * 4, cut, fabric=fabric, info=info)
        if fold_line is not None:
            pc.lines.append(([P(0, fold_line), P(w, fold_line)], "fold"))
        pc.grain = (P(w * 0.15, h * 0.2), P(w * 0.15, h * 0.8)) if h > 60 else (P(10, h / 2), P(w - 10, h / 2))
        pc.label_at = P(w * 0.55, h / 2)
        return pc

    fl = rounded_rect_bottom(pk_len, 58, 12)
    flap = Piece(G, "POCKET FLAP", fl, [10] * len(fl), "CUT 4 (2 self + 2 lining)",
                 info=["finished %.0f x 58 mm" % pk_len])
    flap.grain = (P(15, 10), P(15, 48))
    flap.label_at = P(pk_len / 2 + 10, 29)
    pieces.append(flap)
    pieces.append(rect_piece("JETTING", pk_len + 40, 50, "CUT 4 (2 per pocket)",
                             info=["fold lengthwise, 5 mm jets"]))
    pieces.append(rect_piece("CHEST WELT", 105, 50, "CUT 1 + interfacing",
                             info=["finished 105 x 25"], fold_line=25))
    pieces.append(rect_piece("FLAP POCKET BAG", pk_len + 30, 460, "CUT 2", fabric="pocketing",
                             info=["fold at middle -> 230 mm deep"], fold_line=230))
    pieces.append(rect_piece("CHEST POCKET BAG", 135, 330, "CUT 1", fabric="pocketing",
                             info=["fold at middle"], fold_line=165))

    checks = [("coat back-panel seam: back vs side panel", bk.seam_b, sp_.seam_b, 5),
              ("coat front-panel seam: front vs side panel", fr.seam_f, sp_.seam_f, 5),
              ("coat shoulder back vs front", bk.sh_len, fr.sh_len, 1),
              ("coat collar neck vs back neck + front neck + gorge", col.neck_len, NL, 2),
              ("coat sleeve cap vs armhole + 35 ease", s["cap_len"], b["ah"] + 35, 2),
              ("coat 2-pc sleeve front seam top vs under", s["two_piece"]["front_top"],
               s["two_piece"]["front_under"], 1),
              ("coat 2-pc sleeve back seam top - under = elbow ease 8",
               s["two_piece"]["back_top"] - s["two_piece"]["back_under"], 8.0, 2),
              ("coat 2-pc cap total vs one-piece cap", s["two_piece"]["cap_total"], s["cap_len"], 2)]
    # garment measurements at the waist (finished)
    waist_half = (xcb(wy) - s_back - cbx(wy)) + ((Wt - (xcf(wy) + s_pan_f)) - (xcb(wy) + s_pan_b)) \
        + (xcf(wy) - s_front - dart_w)
    return pieces, checks, dict(block=b, sleeve=s, ease=g["ease"], waist_finished=2 * waist_half)


# ------------------------------------------------------------------ PANTS

def make_pants(m):
    G = "PANTS"
    S = m["seat"]
    W = m["pant_waist"] + 15                 # finished waist (15 mm ease)
    R = m["rise"]
    band = 40.0
    ycl = R - band + 10                      # crotch line below the waist seam
    yh = ycl - R / 4                         # seat line
    yk = ycl + m["inseam"] / 2 - 50          # knee
    yhem = ycl + m["inseam"]
    SA, CBSA, HEM = 15.0, 25.0, 50.0
    pieces = []

    # ---- FRONT (side seam on the left, CF on the right)
    Hf = (S + 60) / 4 - 15
    ext_f = S / 16 + 5
    cf_w = P(Hf - 12, 0)
    xc = (Hf + ext_f) / 2 - 5                # crease
    Kf, Hmf = 270.0, 210.0
    wf = W / 4 - 10
    side_w = cf_w - unit(P(-1, 0.0)) * 0 + P(-wf, 0)
    side = catmull([side_w, P(-2, yh * 0.55), P(0, yh), P(5, ycl), P(xc - Kf / 2, yk)], 12) \
        + [P(xc - Hmf / 2, yhem)]
    crotch = cubic(P(Hf, yh), P(Hf, yh + 0.6 * (ycl - yh)), P(Hf + 0.35 * ext_f, ycl),
                   P(Hf + ext_f, ycl), 16)
    inseam = catmull([P(Hf + ext_f, ycl), P(xc + Kf / 2 + 25, ycl + 160), P(xc + Kf / 2, yk)], 12) \
        + [P(xc + Hmf / 2, yhem)]
    o = Outline(side_w)
    o.path(side, SA).mark("hem_side")
    o.to(P(xc + Hmf / 2, yhem), HEM).mark("hem_in")
    o.path(list(reversed(inseam)), SA).mark("crotch")
    o.path(list(reversed(crotch)), SA)
    o.to(cf_w, SA).mark("cfw")
    pts, sa = o.close(SA)
    fr = Piece(G, "FRONT", pts, sa, "CUT 2 (1 pair)")
    fr.side = fr.seam_len(0, o.marks["hem_side"])
    fr.ins = fr.seam_len(o.marks["hem_in"], o.marks["crotch"])
    fr.waist = fr.seam_len(o.marks["cfw"], 0)
    fr.lines.append(([P(xc, 15), P(xc, yhem - 15)], "crease"))
    fr.texts.append((P(xc + 8, ycl + 180), "CREASE / GRAIN", 12, -90))
    for y, t in ((yh, "SEAT"), (ycl, "CROTCH"), (yk, "KNEE")):
        fr.lines.append(([P(x_at_y(side, y, last=False), y), P(min(x_at_y(inseam, y) if y >= ycl else Hf, Hf + ext_f), y)], "ref"))
        fr.texts.append((P(xc - 110, y - 7), t, 11, 0))
    # slant pocket opening + fly
    op_top = side_w + P(42, 0)
    op_bot = P(x_at_y(side, 180, last=False), 180)
    fr.lines.append(([op_top, op_bot], "pocket"))
    fr.texts.append((op_top + P(20, 60), "POCKET", 11, -70))
    fly = [P(Hf - 12 - 40, 0), P(Hf - 12 - 40 + 1.5, 150)] + \
        cubic(P(Hf - 12 - 38.5, 150), P(Hf - 38, 195), P(Hf - 15, 205), P(Hf, 205), 8)[1:]
    fr.lines.append((fly, "pocket"))
    fr.texts.append((P(Hf - 110, 120), "FLY STITCH", 11, -90))
    notch_on(fr, P(x_at_y(side, yk, last=False), yk))
    notch_on(fr, P(x_at_y(inseam, yk), yk))
    notch_on(fr, op_bot)
    notch_on(fr, P(Hf, 205))
    fr.grain = None
    fr.label_at = P(xc - 30, ycl + 330)
    fr.info = ["waist %.0f finished (38 in + 15 ease)" % W, "seat %.0f finished" % (S + 60)]
    pieces.append(fr)

    # ---- BACK
    Hb = (S + 60) / 4 + 15
    ext_b = S / 10 + 15
    cb_w = P(Hb - 40, -35)
    wb_ = W / 4 + 10 + 20                     # +20 dart
    dxw = math.sqrt(wb_ ** 2 - 35 ** 2)
    side_wb = cb_w + P(-dxw, 35)
    xcb_ = (Hb + ext_b) / 2 - 10
    Kb, Hmb = 310.0, 240.0
    sideb = catmull([side_wb, P(-6, yh * 0.55), P(-8, yh), P(0, ycl), P(xcb_ - Kb / 2, yk)], 12) \
        + [P(xcb_ - Hmb / 2, yhem)]
    slope = (Hb - cb_w[0]) / (yh - cb_w[1])
    ymid = yh + 0.45 * (ycl - yh)
    cbm = P(Hb + slope * (ymid - yh), ymid)
    seat = [cb_w, P(Hb, yh), cbm] + cubic(cbm, cbm + P(slope * 40, 40), P(Hb + ext_b - 70, ycl + 10),
                                          P(Hb + ext_b, ycl + 10), 16)[1:]
    inseamb = catmull([P(Hb + ext_b, ycl + 10), P(xcb_ + Kb / 2 + 45, ycl + 170), P(xcb_ + Kb / 2, yk)], 12) \
        + [P(xcb_ + Hmb / 2, yhem)]
    o = Outline(side_wb)
    o.path(sideb, SA).mark("hem_side")
    o.to(P(xcb_ + Hmb / 2, yhem), HEM).mark("hem_in")
    o.path(list(reversed(inseamb)), SA).mark("crotch")
    o.path(list(reversed(seat)), CBSA).mark("cbw")
    pts, sa = o.close(SA)
    bk = Piece(G, "BACK", pts, sa, "CUT 2 (1 pair)")
    bk.side = bk.seam_len(0, o.marks["hem_side"])
    bk.ins = bk.seam_len(o.marks["hem_in"], o.marks["crotch"])
    bk.waist = bk.seam_len(o.marks["cbw"], 0) - 20
    bk.lines.append(([P(xcb_, 30), P(xcb_, yhem - 15)], "crease"))
    bk.texts.append((P(xcb_ + 8, ycl + 200), "CREASE / GRAIN", 12, -90))
    for y, t in ((yh, "SEAT"), (ycl, "CROTCH"), (yk, "KNEE")):
        x1 = x_at_y(inseamb, y) if y >= ycl + 10 else Hb + slope * (y - yh)
        fr_x = x_at_y(sideb, y, last=False)
        bk.lines.append(([P(fr_x, y), P(x1, y)], "ref"))
        bk.texts.append((P(xcb_ - 130, y - 7), t, 11, 0))
    # dart + welt pocket (centred on the waist line)
    wdir = unit(cb_w - side_wb)
    dn = np.array([-wdir[1], wdir[0]])
    if dn[1] < 0:
        dn = -dn
    dc = side_wb + wdir * (wb_ / 2)
    d1, d2 = dc - wdir * 10, dc + wdir * 10
    tip = dc + dn * 110
    bk.lines.append(([d1, tip, d2], "dart"))
    bk.texts.append((tip + P(6, 10), "DART", 11, 0))
    pc_c = dc + dn * 65
    bk.lines.append(([pc_c - wdir * 70, pc_c + wdir * 70], "pocket"))
    bk.texts.append((pc_c + dn * 18 - wdir * 70, "WELT POCKET 140", 11, 0))
    notch_on(bk, P(x_at_y(sideb, yk, last=False), yk))
    notch_on(bk, P(x_at_y(inseamb, yk), yk))
    notch_on(bk, P(Hb, yh))
    bk.label_at = P(xcb_ - 30, ycl + 330)
    bk.info = ["CB seat seam: 25 mm SA (let-out)", "dart 20 x 110"]
    pieces.append(bk)

    # ---- WAISTBAND (2 halves, CB seam)
    half = W / 2
    L = half + 40                                           # 40 mm fly extension
    wb_pts = rect(0, 0, L, 2 * band)
    wbp = Piece(G, "WAISTBAND", wb_pts, [10] * 4, "CUT 2 (L + R) + interfacing",
                info=["finished 40 mm; CB end at left, fly end at right",
                      "seam %.0f = front %.0f + back %.0f" % (half, fr.waist, bk.waist)])
    wbp.lines.append(([P(0, band), P(L, band)], "fold"))
    notch_on(wbp, P(bk.waist, 2 * band))
    notch_on(wbp, P(half, 2 * band))
    wbp.texts.append((P(bk.waist - 30, 2 * band - 8), "SIDE", 11, 0))
    wbp.texts.append((P(half - 30, 2 * band - 8), "CF", 11, 0))
    wbp.grain = (P(20, 15), P(L - 20, 15))
    wbp.label_at = P(L * 0.42, band * 1.45)
    wbp.waist = half
    pieces.append(wbp)

    # ---- FLY FACING (left front) + FLY SHIELD (right)
    ff = [P(0, 0), P(45, 0), P(46.5, 150)] + cubic(P(46.5, 150), P(47, 195), P(25, 205), P(0, 205), 8)[1:]
    pieces.append(Piece(G, "FLY FACING", ff, [10, 0, 0] + [0] * (len(ff) - 4) + [10],
                        "CUT 1 + interfacing", info=["left front; curved edge overlocked"]))
    pieces[-1].grain = (P(15, 20), P(15, 170))
    pieces[-1].label_at = P(30, 100)
    pieces[-1].label_rot = -90
    fs = rect(0, 0, 110, 215)
    pieces.append(Piece(G, "FLY SHIELD", fs, [10] * 4, "CUT 1", info=["fold lengthwise (55 wide)"]))
    pieces[-1].lines.append(([P(55, 0), P(55, 215)], "fold"))
    pieces[-1].grain = (P(20, 20), P(20, 195))
    pieces[-1].label_at = P(82, 108)
    pieces[-1].label_rot = -90

    # ---- POCKET SIDE PIECE (facing behind the slant opening) + POCKET BAG
    s_part = [q for q in side if q[1] <= 230] + [P(x_at_y(side, 230, last=False), 230)]
    xr = op_top[0] + 70
    o = Outline(s_part[0])
    o.path(s_part, SA)
    o.to(P(xr, 230), 0)
    o.to(P(xr, 0), 0)
    pts, sa = o.close(SA)
    sp_ = Piece(G, "POCKET SIDE PIECE", pts, sa, "CUT 2 (1 pair)", info=["bottom + inner edge overlocked onto bag"])
    sp_.lines.append(([op_top, op_bot], "pocket"))
    sp_.grain = (P(xr - 20, 30), P(xr - 20, 200))
    sp_.label_at = P((side_w[0] + xr) / 2 + 10, 110)
    sp_.label_rot = -90
    pieces.append(sp_)
    bag_side = [q for q in side if q[1] <= 300] + [P(x_at_y(side, 300, last=False), 300)]
    xr2 = op_top[0] + 120
    o = Outline(bag_side[0])
    o.path(bag_side, SA)
    o.path(cubic(bag_side[-1], bag_side[-1] + P(0, 60), P(xr2, 380), P(xr2, 300), 10), 10)
    o.to(P(xr2, 0), 10)
    pts, sa = o.close(SA)
    pb = Piece(G, "FRONT POCKET BAG", pts, sa, "CUT 4 (2 pairs)", fabric="pocketing")
    pb.lines.append(([op_top, op_bot], "pocket"))
    pb.grain = (P(xr2 - 25, 30), P(xr2 - 25, 300))
    pb.label_at = P((side_w[0] + xr2) / 2, 200)
    pb.label_rot = -90
    pieces.append(pb)

    def rect_piece(name, w, h, cut, fabric="self", info=None, fold_line=None, vertical=False):
        pc = Piece(G, name, rect(0, 0, w, h), [10] * 4, cut, fabric=fabric, info=info)
        if fold_line is not None:
            pc.lines.append(([P(0, fold_line), P(w, fold_line)], "fold"))
        pc.grain = (P(15, 15), P(15, h - 15)) if vertical else (P(15, h * 0.25), P(w - 15, h * 0.25))
        pc.label_at = P(w / 2, h / 2)
        if vertical:
            pc.label_rot = -90
        return pc

    pieces.append(rect_piece("BACK WELT", 180, 70, "CUT 2 + interfacing", info=["fold lengthwise"],
                             fold_line=35))
    pieces.append(rect_piece("BACK POCKET BAG", 180, 420, "CUT 2", fabric="pocketing",
                             info=["fold at middle -> 210 deep"], fold_line=210, vertical=True))
    pieces.append(rect_piece("BELT LOOP STRIP", 48, 700, "CUT 1",
                             info=["fold in quarters -> 12 mm; cut 7 x 95 mm"], vertical=True))

    checks = [("pants side seam front vs back", fr.side, bk.side, 8),
              ("pants inseam front vs back (back 0-10 shorter, stretch)", fr.ins - bk.ins, 5.0, 6),
              ("pants waistband half vs front+back waist", wbp.waist, fr.waist + bk.waist, 3)]
    return pieces, checks, dict(W=W, outseam=band + yhem, ycl=ycl)


# ------------------------------------------------------------------ rendering

STYLE = {
    "ref":    dict(color=GREY, lw=1.5, ls=(0, (2, 3))),
    "fold":   dict(color="black", lw=1.5, ls=(0, (8, 4))),
    "cf":     dict(color="black", lw=1.5, ls=(0, (12, 3, 2, 3))),
    "roll":   dict(color="black", lw=2.0, ls=(0, (12, 3, 2, 3))),
    "place":  dict(color="black", lw=2.0, ls=(0, (5, 3))),
    "pocket": dict(color="black", lw=3.0, ls="-"),
    "dart":   dict(color="black", lw=2.5, ls="-"),
    "crease": dict(color="black", lw=1.5, ls=(0, (14, 4))),
}


def _pt_lw(px):
    return px * 72.0 / DPI


def draw_piece(ax, pc, ox, oy, clip=None):
    T = lambda p: (p[0] + ox, p[1] + oy)
    cut = [T(p) for p in pc.cutline]
    ax.add_patch(plt.Polygon(cut, closed=True, facecolor="white", edgecolor="white",
                             lw=_pt_lw(2), zorder=1))
    seam = [T(p) for p in pc.seam] + [T(pc.seam[0])]
    ax.plot([q[0] for q in seam], [q[1] for q in seam], color=GREY, lw=_pt_lw(2),
            ls=(0, (6, 4)), zorder=2)
    for pts, st in pc.lines:
        s = STYLE[st]
        ax.plot([T(p)[0] for p in pts], [T(p)[1] for p in pts], color=s["color"],
                lw=_pt_lw(s["lw"]), ls=s["ls"], zorder=3)
    # notches: black tick from the stitch line across the seam allowance
    seam_np = np.array(pc.seam)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    for npnt in pc.notches:
        d = np.hypot(*(seam_np - npnt).T)
        i = int(np.argmin(d))
        a, b_ = pc.seam[i - 1], pc.seam[(i + 1) % len(pc.seam)]
        u = unit(b_ - a)
        nrm = sgn * np.array([u[1], -u[0]])
        sa_here = max(pc.sa[i], pc.sa[i - 1], 6.0)
        p0, p1 = npnt - nrm * 4, npnt + nrm * (sa_here + 1)
        ax.plot([T(p0)[0], T(p1)[0]], [T(p0)[1], T(p1)[1]], color="black", lw=_pt_lw(3), zorder=4)
    for (p, r) in pc.buttons:
        ax.add_patch(plt.Circle(T(p), r, fill=False, edgecolor="black", lw=_pt_lw(2), zorder=4))
        ax.plot([T(p)[0] - 3, T(p)[0] + 3], [T(p)[1], T(p)[1]], color="black", lw=_pt_lw(2), zorder=4)
    for (a, b_) in pc.holes:
        ax.plot([T(a)[0], T(b_)[0]], [T(a)[1], T(b_)[1]], color="black", lw=_pt_lw(4), zorder=4)
        for e in (a, b_):
            ax.plot([T(e)[0], T(e)[0]], [T(e)[1] - 4, T(e)[1] + 4], color="black", lw=_pt_lw(3), zorder=4)
    for (a, b_) in pc.fold:
        mid = (np.asarray(a) + np.asarray(b_)) / 2
        ang = math.degrees(math.atan2(-(b_[1] - a[1]), b_[0] - a[0]))
        if ang > 90 or ang < -90:
            ang += 180
        d = unit(np.asarray(b_) - np.asarray(a))
        n_in = -sgn * np.array([d[1], -d[0]])
        ax.text(*T(mid + n_in * 14), "PLACE ON FOLD", color="black", fontsize=13,
                rotation=ang, ha="center", va="center", zorder=5, fontweight="bold")
        ax.plot(*zip(T(np.asarray(a) + n_in * 3), T(np.asarray(b_) + n_in * 3)),
                color="black", lw=_pt_lw(3), zorder=4)
    if pc.grain is not None:
        g0, g1 = pc.grain
        ax.annotate("", xy=T(g1), xytext=T(g0),
                    arrowprops=dict(arrowstyle="<->", color="black", lw=1.6), zorder=5)
        gm = (np.asarray(g0) + np.asarray(g1)) / 2
        gd = unit(np.asarray(g1) - np.asarray(g0))
        ang = math.degrees(math.atan2(-gd[1], gd[0]))
        if ang > 90 or ang < -90:
            ang += 180
        ax.text(*T(gm + np.array([gd[1], -gd[0]]) * 8), "GRAIN", color="black", fontsize=11,
                rotation=ang, ha="center", va="center", zorder=5)
    for (p, txt, size, r) in pc.texts:
        ax.text(*T(p), txt, color="black", fontsize=size, rotation=r, zorder=5,
                rotation_mode="anchor")
    lab = pc.label_at if pc.label_at is not None else np.mean(np.array(pc.seam), axis=0)
    lines = [pc.name, pc.cut] + ([] if pc.fabric == "self" else ["FABRIC: " + pc.fabric.upper()])
    head = "XXL %s" % pc.garment
    short = min(pc.bbox[1] - pc.bbox[0], pc.bbox[3] - pc.bbox[2])
    fs = 20 if short >= 160 else (14 if short >= 90 else 10)
    if pc.label_rot == 0 and short < 160:
        lines = [pc.name + " — " + pc.cut] + lines[2:]
    ax.text(*T(lab), "%s\n%s" % (head, "\n".join(lines)), color="black", fontsize=fs,
            fontweight="bold", ha="center", va="center", rotation=pc.label_rot, zorder=6,
            linespacing=1.15)
    if pc.info:
        off = np.array([0, 62]) if pc.label_rot == 0 else np.array([-62, 0])
        if pc.label_rot == 0 and (pc.bbox[3] - pc.bbox[2]) < 200:
            off = np.array([0, 0])
            return
        ax.text(*T(lab + off), "\n".join(pc.info), color="black", fontsize=13, ha="center",
                va="top" if pc.label_rot == 0 else "center", rotation=pc.label_rot, zorder=6)


def render(pieces_xy, out_png, caption, window=None, match=()):
    """pieces_xy: [(piece, ox, oy)] in mm, y DOWN. window: (x0,x1,y0,y1) content bounds to
    show (for sections). Drawn inside the 36in inch gauge at exactly 1:1."""
    if window is None:
        xs0 = [pc.bbox[0] + ox for pc, ox, oy in pieces_xy]
        xs1 = [pc.bbox[1] + ox for pc, ox, oy in pieces_xy]
        ys0 = [pc.bbox[2] + oy for pc, ox, oy in pieces_xy]
        ys1 = [pc.bbox[3] + oy for pc, ox, oy in pieces_xy]
        window = (min(xs0) - 20, max(xs1) + 20, min(ys0) - 20, max(ys1) + 20)
    x0, x1, y0, y1 = window
    gx0, vtop, gx1, vbottom, sx, sy = pt.gauge_canvas(x0, x1, y0, y1 + 60, invert_y=True)
    fig, ax = plt.subplots(figsize=((gx1 - gx0) / MM_PER_IN, (vbottom - vtop) / MM_PER_IN), dpi=DPI)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(gx0, gx1)
    ax.set_ylim(vbottom, vtop)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    # content clip: keep pieces out of the ruler bands
    clip = plt.Rectangle((x0 + sx, y0 + sy), x1 - x0, y1 - y0, transform=ax.transData)
    n_before = len(ax.patches) + len(ax.lines) + len(ax.texts)
    for pc, ox, oy in pieces_xy:
        draw_piece(ax, pc, ox + sx, oy + sy)
    for art in list(ax.patches) + list(ax.lines) + list(ax.texts):
        art.set_clip_path(clip)
    for (y, txt) in match:
        ax.plot([x0 + sx, x1 + sx], [y + sy, y + sy], color="black",
                lw=_pt_lw(3), ls=(0, (10, 4)), zorder=7)
        ax.plot([x0 + sx, x0 + sx + 60], [y + sy, y + sy], color="white", lw=_pt_lw(3), zorder=7)
        ax.text(x0 + sx + 65, y + sy - 4, txt, color="white", fontsize=14, fontweight="bold",
                zorder=8, bbox=dict(facecolor="black", edgecolor="white", pad=2))
    ax.text(x0 + sx, y1 + sy + 30, caption, color="white", fontsize=14, va="center")
    pt.draw_inch_rulers(ax, DPI)
    pt._finalize_gauge(fig, out_png, DPI)
    return dict(gx0=gx0, vtop=vtop, sx=sx, sy=sy, gx1=gx1, vbottom=vbottom, window=window)


def render_piece_files(pc, outdir, max_h, overlap=60.0):
    """Full piece PNG + overlapping sections when it is taller than max_h."""
    os.makedirs(outdir, exist_ok=True)
    base = "%s_%s" % (pc.garment.lower().replace(" ", "_"), pc.slug)
    files = []
    bx0, bx1, by0, by1 = pc.bbox
    full = os.path.join(outdir, base + ".png")
    cap = "%s %s — %s — full piece, 1:1 @ %d dpi — stitch line dashed, cut on the white edge" % (
        "XXL", pc.garment, pc.name, DPI)
    info = render([(pc, 0, 0)], full, cap)
    files.append((full, info, None))
    H = by1 - by0 + 40
    if H > max_h:
        n = int(math.ceil((H - overlap) / (max_h - overlap)))
        step = (H - overlap) / n
        for k in range(n):
            wy0 = by0 - 20 + k * step
            wy1 = wy0 + step + overlap
            match = []
            if k > 0:
                match.append((wy0 + overlap / 2, "MATCH %s" % chr(64 + k)))
            if k < n - 1:
                match.append((wy1 - overlap / 2, "MATCH %s" % chr(65 + k)))
            fn = os.path.join(outdir, "%s_section%d_of_%d.png" % (base, k + 1, n))
            cap = "XXL %s — %s — SECTION %d of %d (y %.0f..%.0f mm). Align MATCH lines with the next section." % (
                pc.garment, pc.name, k + 1, n, wy0 - by0, wy1 - by0)
            info = render([(pc, 0, 0)], fn, cap, window=(bx0 - 20, bx1 + 20, wy0, wy1), match=match)
            files.append((fn, info, (wy0, wy1)))
    return files


def overview(pieces, out_png, title, fabric_w=1450.0):
    """Not-to-scale overview of all pieces + shelf-packed self-fabric yardage estimate."""
    # yardage: each piece placed n times (fold pieces opened to double width)
    items = []
    for pc in pieces:
        if pc.fabric != "self":
            continue
        w = pc.bbox[1] - pc.bbox[0]
        h = pc.bbox[3] - pc.bbox[2]
        n = pc.n_pieces()
        if pc.fold:
            w *= 2
        items += [(w + 10, h + 10)] * n
    items.sort(key=lambda t: -t[1])
    shelves, used = [], 0.0
    for w, h in items:
        for s in shelves:
            if s[0] + w <= fabric_w:
                s[0] += w
                break
        else:
            shelves.append([w, h])
    length = sum(s[1] for s in shelves) * 1.10
    # drawing
    xs, cur, row_h, x, y = [], [], 0.0, 0.0, 0.0
    place = []
    maxw = 2600.0
    for pc in pieces:
        w = pc.bbox[1] - pc.bbox[0]
        h = pc.bbox[3] - pc.bbox[2]
        if x + w > maxw and x > 0:
            x, y, row_h = 0.0, y + row_h + 120, 0.0
        place.append((pc, x - pc.bbox[0], y - pc.bbox[2]))
        x += w + 80
        row_h = max(row_h, h)
    H = y + row_h
    fig, ax = plt.subplots(figsize=(16, 16 * (H + 260) / maxw), dpi=80)
    fig.subplots_adjust(left=0, bottom=0, right=1, top=1)
    ax.set_xlim(-60, maxw + 60)
    ax.set_ylim(H + 100, -160)
    ax.set_aspect("equal")
    ax.set_facecolor("black")
    ax.axis("off")
    for pc, ox, oy in place:
        cut = [(p[0] + ox, p[1] + oy) for p in pc.cutline]
        ax.add_patch(plt.Polygon(cut, closed=True, facecolor="white", edgecolor="white"))
        for pts, st in pc.lines:
            ax.plot([p[0] + ox for p in pts], [p[1] + oy for p in pts], color="black", lw=0.6)
        c = np.mean(np.array(pc.seam), axis=0)
        ax.text(c[0] + ox, c[1] + oy, "%s\n%s" % (pc.name, pc.cut.split("+")[0]), fontsize=6,
                ha="center", va="center", color="black", rotation=0)
    ax.text(0, -100, "%s — OVERVIEW (NOT TO SCALE). Self fabric ≈ %.2f m / %.1f yd at %.0f in wide (+10%%)"
            % (title, length / 1000, length / 914.4, fabric_w / 25.4), color="white", fontsize=12)
    fig.savefig(out_png, facecolor="black")
    plt.close(fig)
    return length


# ------------------------------------------------------------------ checks

def pixel_check(info, pc, window=None):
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
    r0, r1 = row(by0) - 8, row(by1) + 8
    c0, c1 = col(bx0) - 8, col(bx1) + 8
    sub = a[max(0, r0):r1, max(0, c0):c1] > 200
    rows = np.where(sub.any(axis=1))[0]
    cols = np.where(sub.any(axis=0))[0]
    w = (cols.max() - cols.min()) * mpp
    h = (rows.max() - rows.min()) * mpp
    return w, h, bx1 - bx0, by1 - by0


# ------------------------------------------------------------------ main

BUILDERS = {"vest": make_vest, "jacket": make_jacket, "sport_coat": make_sport_coat, "pants": make_pants}


def load_measurements(path):
    with open(path) as f:
        raw = json.load(f)
    return {k: float(v) for k, v in raw.items() if not k.startswith("_")}


def write_cut_list(path, summary):
    out = ["# XXL wardrobe — cut list (generated by make_wardrobe.py)", "",
           "Sizes are the cut size incl. seam allowance. Every PNG is 1:1 @ 100 dpi.",
           "Self-fabric yardage estimate is printed on each garment's *_overview.png."]
    cur = None
    for gname, pc, files in summary:
        if gname != cur:
            cur = gname
            out += ["", "## " + gname.replace("_", " ").title(), "",
                    "| Piece | Cut | Fabric | Cut size (mm) | Files |", "|---|---|---|---|---|"]
        bx0, bx1, by0, by1 = pc.bbox
        out.append("| %s | %s | %s | %.0f x %.0f | %s |" % (
            pc.name, pc.cut, pc.fabric, bx1 - bx0, by1 - by0,
            ", ".join("`%s/%s`" % (gname, os.path.basename(x)) for x in files)))
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=list(BUILDERS), help="garments to build (default all)")
    ap.add_argument("--measurements", default=os.path.join(HERE, "measurements.json"))
    ap.add_argument("--out", default=HERE, help="output root (one sub-folder per garment)")
    ap.add_argument("--max_h", type=float, default=860.0,
                    help="tallest piece (mm) that fits one projection; taller pieces also get "
                         "overlapping SECTION files (default 860 = fits the 36in gauge)")
    ap.add_argument("--fabric_w", type=float, default=1450.0, help="usable fabric width mm for yardage")
    ap.add_argument("--check", action="store_true", help="only run seam + pixel checks (no PNGs kept)")
    args = ap.parse_args()
    m = load_measurements(args.measurements)
    names = args.only or list(BUILDERS)
    all_ok = True
    summary = []
    for gname in names:
        pieces, checks, notes = BUILDERS[gname](m)
        print("=== %s: %d pieces" % (gname.upper(), len(pieces)))
        for label, a, b, tol in checks:
            ok = abs(a - b) <= tol
            all_ok &= ok
            print("  [%s] %s: %.1f vs %.1f (tol %.0f)" % ("PASS" if ok else "FAIL", label, a, b, tol))
        outdir = os.path.join(args.out, gname)
        if args.check:
            continue
        for pc in pieces:
            files = render_piece_files(pc, outdir, args.max_h)
            for fn, info, win in files[:1]:
                info["file"] = fn
                w, h, ew, eh = pixel_check(info, pc)
                ok = abs(w - ew) <= 2.5 and abs(h - eh) <= 2.5
                all_ok &= ok
                print("  [%s] %-22s PNG %6.1f x %6.1f mm vs drafted %6.1f x %6.1f%s" % (
                    "PASS" if ok else "FAIL", pc.name, w, h, ew, eh,
                    "  (+%d sections)" % (len(files) - 1) if len(files) > 1 else ""))
            summary.append((gname, pc, [f[0] for f in files]))
        yard = overview(pieces, os.path.join(outdir, "%s_overview.png" % gname), "XXL " + gname.upper().replace("_", " "),
                        args.fabric_w)
        print("  self fabric estimate: %.2f m (%.1f yd) at %.0f in wide" % (yard / 1000, yard / 914.4, args.fabric_w / 25.4))
        if "block" in notes:
            b = notes["block"]
            print("  finished chest %.0f mm (%.1f in), armhole %.0f mm, CB length %.0f mm"
                  % (b["Cf"], b["Cf"] / 25.4, b["ah"], b["hy"] - 20))
        if "waist_finished" in notes:
            print("  finished waist %.0f mm (%.1f in)" % (notes["waist_finished"], notes["waist_finished"] / 25.4))
        if "outseam" in notes:
            print("  outseam incl. waistband %.0f mm (%.1f in), finished waist %.0f mm"
                  % (notes["outseam"], notes["outseam"] / 25.4, notes["W"]))
    if not args.check:
        write_cut_list(os.path.join(args.out, "CUT_LIST.md"), summary)
    print("WARDROBE %s" % ("PASS" if all_ok else "FAIL"))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
