#!/usr/bin/env python3
"""
preview.py — a flat sketch of the finished garment, front and back, put together from the
pattern pieces themselves, so it changes whenever the pieces do (measurements, fit, design
options, hand-moved outline points).

    views(G) -> {"front": [shape, ...], "back": [shape, ...]}

A shape is (kind, points, style): kind "fill" (closed, filled), "line", "dash" or "dot"
(points = [centre], style = radius in mm); coordinates in mm, y down, x = 0 the centre of
the body. designer.py draws them on a canvas; draw() / draw_views() with matplotlib (the
booklet picture, sketch_png(), the PDF cover, the app's cards).

How it is built (a sketch, not a simulation):
  body      the FRONT (BACK) piece's stitching line, cut off at the centre front (back) and
            mirrored: a button extension or a fly overlaps there in the real garment.
            Trousers: the two legs meet at the centre front / centre back seam.
  sleeves   half the sleeve (it is seen folded on its centre line), hung from the shoulder
            point and turned until its underarm corner points at the body's
  collar    stand collar / neckband: a band above the neckline; fold-over collar: a leaf
            from the neckline to a point; hood: an outline behind the head / down the back
  details   pocket placements and mouths, darts, creases, roll lines, buttons, as marked on
            the pieces (a pocket marked LEFT ... ONLY on one side only); waistbands
The side panel of the sport coat is left out (it sits under the arm).

    python tools\\preview.py --selftest      # every garment gives both views
    python tools\\preview.py vest out.png    # a picture, to look at
"""
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from drafting import catmull, plen, point_at

DETAIL = ("place", "pocket", "dart", "roll", "slit", "crease")


def _clip(poly, c=0.0):
    """Closed polygon clipped to x >= c (Sutherland-Hodgman)."""
    out = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        ia, ib = a[0] >= c, b[0] >= c
        if ia:
            out.append(a)
        if ia != ib:
            t = (c - a[0]) / (b[0] - a[0])
            out.append(np.array([c, a[1] + t * (b[1] - a[1])]))
    return out


def _outline(poly):
    """Polylines of a clipped polygon's edges that are not on the centre line x = 0."""
    runs, cur = [], []
    n = len(poly)
    for i in range(n + 1):
        a, b = poly[i % n], poly[(i + 1) % n]
        on_axis = abs(a[0]) < 0.05 and abs(b[0]) < 0.05
        if on_axis or i == n:
            if len(cur) > 1:
                runs.append(cur)
            cur = []
            continue
        if not cur:
            cur = [a]
        cur.append(b)
    if runs and len(runs) > 1 and np.hypot(*(runs[0][0] - runs[-1][-1])) < 0.05:
        runs[0] = runs.pop() + runs[0][1:]
    return runs


def _mir(pts):
    return [np.array([-p[0], p[1]]) for p in pts]


def _edge_pts(pc, name):
    return [p for run in pc.edge_runs(name) for p in run]


def _has(pc, *edges):
    return all(e in pc.edges for e in edges)


class _Half:
    """One body piece seen as half of a view: x mapped so the centre is 0 and the piece lies
    at x >= 0."""

    def __init__(self, pc):
        self.pc = pc
        self.bottom = "inseam" in pc.edges
        self.axis, self.flip = 0.0, 1.0
        if self.bottom:
            for e in ("cf", "crotch", "seat seam"):
                pts = _edge_pts(pc, e)
                if pts:
                    self.axis = float(min(pts, key=lambda p: p[1])[0])
                    break
            self.flip = -1.0                      # trousers are drafted side seam at x = 0
        self.poly = _clip([self.T(p) for p in pc.seam])

    def T(self, p):
        return np.array([self.flip * (p[0] - self.axis), p[1]])

    def details(self):
        """(lines both sides, lines on the wearer's left only, dots)"""
        pc = self.pc
        only = [np.asarray(p) for p, txt, _, _ in pc.texts if "ONLY" in txt or "(LEFT)" in txt]
        both, left = [], []
        for pts, st in pc.lines:
            if st not in DETAIL:
                continue
            q = [self.T(p) for p in pts]
            q = [p for p in q if p[0] >= -1.0]
            if len(q) < 2:
                continue
            a = np.array(pts)
            lo, hi = a.min(axis=0) - 40, a.max(axis=0) + 40
            one = any(lo[0] <= t[0] <= hi[0] and lo[1] <= t[1] <= hi[1] for t in only)
            (left if one else both).append((q, "line" if st in ("pocket", "slit", "dart") else "dash"))
        dots = [(self.T(p), r) for p, r in pc.buttons if abs(self.T(p)[0]) < 30]
        return both, left, dots


def _sleeve_half(sl, sp, ua, back, cuff=0.0):
    """Half the sleeve (folded on its centre line) hung on the body: cap top on the shoulder
    point sp, turned so its underarm corner points at the body's underarm ua."""
    runs = sl.edge_runs("cap")
    hem = _edge_pts(sl, "hem")
    if not runs or len(hem) < 2:
        return None
    cap = max(runs, key=plen)
    k = int(np.argmin([p[1] for p in cap]))
    top = cap[k]
    part = cap[:k + 1][::-1] if (cap[0][0] < top[0]) != back else cap[k:]
    if len(part) < 2:
        part = cap[:k + 1][::-1] if len(cap[:k + 1]) > 1 else cap[k:]
    sgn = 1.0 if part[-1][0] < top[0] else -1.0      # make the underarm lie at -x of the top
    S = lambda p: np.array([sgn * (p[0] - top[0]), p[1] - top[1]])
    part = [S(p) for p in part]
    hs = sorted((S(p) for p in hem), key=lambda p: p[0])
    h_end, h_mid = hs[0], (hs[0] + hs[-1]) / 2
    h_mid = np.array([0.0, h_mid[1]])
    poly = part + [h_end, h_mid]
    if cuff > 0:
        d = (h_mid - np.array([0.0, 0.0])) / max(np.hypot(*h_mid), 1e-9)
        poly = part + [h_end, h_end + d * cuff, h_mid + d * cuff, h_mid]
    u, v = part[-1], np.asarray(ua, float) - np.asarray(sp, float)
    ang = math.atan2(v[1], v[0]) - math.atan2(u[1], u[0])
    c_, s_ = math.cos(ang), math.sin(ang)
    R = lambda p: np.array([c_ * p[0] - s_ * p[1], s_ * p[0] + c_ * p[1]]) + sp
    out = [R(p) for p in poly]
    cuff_line = [R(h_end), R(h_mid)] if cuff > 0 else None
    return out, cuff_line


def _short_side(pc, sa=20.0):
    bx0, bx1, by0, by1 = pc.bbox
    return max(8.0, min(bx1 - bx0, by1 - by0) - sa)


def _neck(half, back):
    pts = [half.T(p) for p in _edge_pts(half.pc, "neck")]
    pts = [p for p in pts if p[0] >= -0.05]
    if len(pts) < 2:
        return None
    pts.sort(key=lambda p: -p[0])                 # shoulder (HPS) first, centre last
    return pts


def _view(G, back):
    shapes = []
    by = {pc.name: pc for pc in G.pieces}
    tops = [pc for pc in G.pieces if "inseam" not in pc.edges and _has(pc, "hem") and
            pc.name in (("BACK", "TOP BACK", "FRONT AND BACK") if back else ("FRONT", "TOP FRONT", "FRONT AND BACK"))]
    if back and "YOKE" in by:
        tops.append(by["YOKE"])
    bottoms = [pc for pc in G.pieces if _has(pc, "inseam") and
               (("seat seam" in pc.edges) if back else ("crotch" in pc.edges))]
    yoff = 0.0
    side = lambda q: q if not back else q          # the drafted half goes on the viewer's right
    if tops:
        half = _Half(tops[0])
        halves = [_Half(pc) for pc in tops]
        body = tops[0]
        # ---- hood behind everything (front) / sleeves behind the body
        hood = next((pc for pc in G.pieces if pc.name == "HOOD"), None)
        nk = _neck(halves[-1] if back and len(halves) > 1 else half, back)
        if hood is not None and nk:
            bnw, H = nk[0][0], _short_side(hood, 0) * 0.95
            y0 = nk[0][1]
            if back:
                pts = catmull([np.array([-bnw - 8, y0]), np.array([-bnw - 30, y0 + 0.36 * H]),
                               np.array([0, y0 + 0.52 * H]), np.array([bnw + 30, y0 + 0.36 * H]),
                               np.array([bnw + 8, y0])], 8)
            else:
                pts = catmull([np.array([-bnw, y0]), np.array([-bnw - 40, y0 - 0.42 * H]),
                               np.array([0, y0 - 0.66 * H]), np.array([bnw + 40, y0 - 0.42 * H]),
                               np.array([bnw, y0])], 8)
            hood_shape = [("fill", pts, "collar"), ("line", pts, "ink")]
            if not back:
                shapes += hood_shape
        sl = by.get("SLEEVE") or by.get("TOP SLEEVE")
        arm_piece = next((h for h in halves if _edge_pts(h.pc, "armhole") and _edge_pts(h.pc, "shoulder")), half)
        arm = [arm_piece.T(p) for p in max(arm_piece.pc.edge_runs("armhole"), key=plen)] \
            if arm_piece.pc.edge_runs("armhole") else []
        if sl is not None and len(arm) > 1:
            all_arm = [h.T(p) for h in halves for p in _edge_pts(h.pc, "armhole")]
            sp = min(all_arm, key=lambda p: p[1])
            ua = max(all_arm, key=lambda p: p[1] + 0.2 * p[0])
            cuff = _short_side(by["CUFF"]) if "CUFF" in by else 0.0
            res = _sleeve_half(sl, sp, ua, back, cuff)
            if res:
                poly, cl = res
                for q in (poly, _mir(poly)):
                    shapes += [("fill", q, "sleeve"), ("line", q + [q[0]], "ink")]
                if cl:
                    shapes += [("line", cl, "ink"), ("line", _mir(cl), "ink")]
        # ---- body
        for h in halves:
            for q in (h.poly, _mir(h.poly)):
                shapes.append(("fill", q, "body"))
        for h in halves:
            for run in _outline(h.poly):
                shapes += [("line", run, "ink"), ("line", _mir(run), "ink")]
        opening = any(c[2] in ("pair",) for c in body.cuts) and body.name != "FRONT AND BACK"
        ys = [p[1] for p in half.poly if abs(p[0]) < 0.05]
        if opening and ys:
            shapes.append(("line", [np.array([0, min(ys)]), np.array([0, max(ys)])], "ink"))
        for h in halves:
            both, left, dots = h.details()
            for q, st in both:
                shapes += [(st, q, "ink"), (st, _mir(q), "ink")]
            for q, st in left:
                shapes.append((st, q if not back else _mir(q), "ink"))
            for p, r in dots:
                shapes.append(("dot", [np.array([0.0, p[1]])], r))
        # ---- neck finish
        collars = [pc for pc in G.pieces if "COLLAR" in pc.name or pc.name == "NECKBAND"]
        if nk and collars and hood is None:
            fold_over = any(pc.name == "COLLAR" for pc in collars)
            hps, cf = nk[0], nk[-1]
            if fold_over:
                hc = 0.6 * _short_side(next(pc for pc in collars if pc.name == "COLLAR"))
                if back:
                    up = [p + np.array([0, -0.35 * hc]) for p in nk]
                    dn = [p + np.array([0.25 * hc * (1 - i / (len(nk) - 1)), 0.45 * hc])
                          for i, p in enumerate(nk)]
                    leaf = up + dn[::-1]
                else:
                    top = hps + np.array([-0.08 * hc, -0.35 * hc])
                    tip = cf + np.array([0.75 * hc, 0.85 * hc])
                    sh = hps + np.array([0.55 * hc, 0.22 * hc])
                    leaf = [top] + nk + [tip, sh]
            else:
                h_ = 0.62 * _short_side(collars[0]) * (0.5 if collars[0].name == "NECKBAND" else 1.0)
                inner = [p + np.array([-0.25 * h_ * (1 - i / (len(nk) - 1)), -h_]) for i, p in enumerate(nk)]
                leaf = nk + inner[::-1]
            for q in (leaf, _mir(leaf)):
                shapes += [("fill", q, "collar"), ("line", q + [q[0]], "ink")]
        if hood is not None and nk and back:
            shapes += hood_shape
        yoff = max(p[1] for h in halves for p in h.poly) + 90.0
    if bottoms:
        h = _Half(bottoms[0])
        dy = np.array([0.0, yoff - min(p[1] for p in h.poly) if tops else 0.0])
        mv = lambda pts: [p + dy for p in pts]
        for q in (h.poly, _mir(h.poly)):
            shapes.append(("fill", mv(q), "body"))
        for run in _outline(h.poly):
            shapes += [("line", mv(run), "ink"), ("line", mv(_mir(run)), "ink")]
        ys = [p[1] for p in h.poly if abs(p[0]) < 0.05]
        if ys:
            shapes.append(("line", mv([np.array([0, min(ys)]), np.array([0, max(ys)])]), "ink"))
        both, left, dots = h.details()
        for q, st in both + left:
            shapes += [(st, mv(q), "ink"), (st, mv(_mir(q)), "ink")]
        wb = next((pc for pc in G.pieces if pc.name.startswith("WAISTBAND")), None)
        waist = [h.T(p) for p in _edge_pts(h.pc, "waist")]
        if wb is not None and waist:
            band = _short_side(wb) / 2
            w = sorted((p for p in waist if p[0] >= 0), key=lambda p: p[0])
            if len(w) > 1:
                top = [p + np.array([0, -band]) for p in w]
                q = w + top[::-1]
                for r_ in (q, _mir(q)):
                    shapes += [("fill", mv(r_), "collar"), ("line", mv(r_ + [r_[0]]), "ink")]
    return shapes


def views(G):
    return {"front": _view(G, False), "back": _view(G, True)}


def extent(shapes):
    pts = [p for kind, q, st in shapes for p in q]
    if not pts:
        return 0.0, 0.0, 1.0, 1.0
    a = np.array(pts)
    return float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 0].max()), float(a[:, 1].max())


FILL = {"body": "#ffffff", "sleeve": "#f1f1f1", "collar": "#e6e6e6"}


# ------------------------------------------------------------------ ease on the sketch

# ease (garment minus body) as a share of the ease the garment is drafted with -> a word and
# a colour: red tight, green as drafted, blue roomy
EASE_STEPS = [(0.5, "very tight", "#d93025"), (0.8, "close", "#e37400"), (1.25, "as drafted", "#1e8e3e"),
              (1.6, "roomy", "#4a86e8"), (float("inf"), "very roomy", "#1a4fa0")]
BLOCK_OF = {"pajamas": "pajama_top", "work_coat_hood": "work_coat", "muslin_top": "shirt",
            "muslin_bodice": "dress"}


def _across(seam, y):
    """Width of a half body piece's seam line at height y, from its centre line (x = 0) out."""
    from drafting import hline_inside
    return sum(b - a for a, b in hline_inside(seam, y, 0.0, 1e5))


def ease_bands(G):
    """[{"what", "y", "ease", "word", "colour"}] across the front sketch at the chest
    (underarm) and the waist (notch A), and the hip when the garment has a hip ease: the
    garment's circumference there, measured on the FRONT and BACK pieces as they are now
    (so a pulled side seam shows), minus the body's (G.body, set by wardrobe.build_garment).
    Judged against the ease the garment is drafted with (drafting.GARMENT_BLOCK)."""
    from drafting import GARMENT_BLOCK
    body = getattr(G, "body", None) or {}
    block = GARMENT_BLOCK.get(BLOCK_OF.get(G.key, G.key))
    by = {pc.name: pc for pc in G.pieces}
    fr = by.get("FRONT") or by.get("TOP FRONT")
    bk = by.get("BACK") or by.get("TOP BACK")
    if not (block and body and fr is not None and bk is not None and "side" in fr.edges and "side" in bk.edges):
        return []

    def side_top(pc):
        return float(np.array(max(pc.edge_runs("side"), key=len))[:, 1].min())

    def notch_a(pc):
        return next((float(p[1]) for p, l_, _ in pc.notches if l_ == "A"), None)
    chest = body.get("bust", body.get("chest")) if G.key in ("blouse", "dress", "muslin_bodice") else body.get("chest")
    levels = [("chest", side_top(fr) + 15, side_top(bk) + 15, chest, block.get("ease"))]
    if notch_a(fr) is not None and notch_a(bk) is not None:
        levels.append(("waist", notch_a(fr), notch_a(bk), body.get("waist_body"),
                       max(block.get("waist_ease", 0), 60.0)))
        if block.get("hip_ease") and body.get("seat") and body.get("waist_hip"):
            levels.append(("hip", notch_a(fr) + body["waist_hip"], notch_a(bk) + body["waist_hip"],
                           body["seat"], block["hip_ease"]))
    # the pieces' raw width overstates the garment where a back pleat or a button extension
    # adds cloth: the builder's finished chest is the truth as drafted, and the geometry
    # gives what changed since (a pulled seam) and the same offset at the other levels
    circ_now = lambda yf_, yb_: 2 * (_across(fr.seam, yf_) + _across(bk.seam, yb_))
    circ_drafted = lambda yf_, yb_: 2 * (_across(getattr(fr, "seam0", fr.seam), yf_) +
                                         _across(getattr(bk, "seam0", bk.seam), yb_))
    fin = dict(G.finished)
    chest_f = next((fin[k] for k in ("chest", "top chest", "bust") if k in fin), None)
    offset = (chest_f - circ_drafted(levels[0][1], levels[0][2])) if chest_f else 0.0
    out = []
    for what, yf, yb, b, ref in levels:
        if not b or not ref:
            continue
        circ = circ_now(yf, yb) + offset
        if circ <= 0:
            continue
        ease = circ - b
        r = ease / ref
        word, colour = next((w_, c_) for lim, w_, c_ in EASE_STEPS if r < lim)
        out.append(dict(what=what, y=yf, ease=ease, word=word, colour=colour, step=[s_[1] for s_ in EASE_STEPS].index(word)))
    return out


def draw(ax, shapes, x, y, w, h, ink="black", fills=None, lw=1.0):
    """Draw shapes (one view) into the box x, y, w, h of a matplotlib axes whose y runs down
    (the pattern pages, render_png), scaled to fit and centred. The one drawing routine of
    the sketch on paper: the booklet picture, the PDF cover and the app's cards use it.
    Returns the scale (drawing units per mm)."""
    import matplotlib.pyplot as plt
    fills = fills or FILL
    x0, y0, x1, y1 = extent(shapes)
    k = min(w / max(x1 - x0, 1e-6), h / max(y1 - y0, 1e-6))
    ox = x + (w - (x1 - x0) * k) / 2 - x0 * k
    oy = y + (h - (y1 - y0) * k) / 2 - y0 * k
    for kind, q, st in shapes:
        a = np.asarray(q, float) * k + [ox, oy]
        if kind == "fill":
            ax.add_patch(plt.Polygon(a, closed=True, facecolor=fills.get(st, "#ffffff"), edgecolor="none"))
        elif kind == "dot":
            ax.add_patch(plt.Circle(a[0], st * k, fill=False, edgecolor=ink, lw=0.8 * lw))
        else:
            ax.plot(a[:, 0], a[:, 1], color=ink, lw=(1.2 if kind == "line" else 0.8) * lw,
                    ls="-" if kind == "line" else (0, (4, 3)), solid_capstyle="round")
    return k


def draw_views(ax, V, x, y, w, h, gap=0.08, titles=False, ink="black", fills=None, lw=1.0, which=("front", "back")):
    """The views side by side in one box (same scale for both), optional FRONT / BACK titles."""
    ext = [extent(V[v]) for v in which]
    tw = sum(e[2] - e[0] for e in ext)
    th = max(e[3] - e[1] for e in ext)
    room_h = h * (0.88 if titles else 1.0)
    k = min(w * (1 - gap * (len(which) - 1)) / max(tw, 1e-6), room_h / max(th, 1e-6))
    cx = x + (w - (tw * k + gap * w * (len(which) - 1))) / 2
    top = y + (h - room_h)
    for v, e in zip(which, ext):
        vw = (e[2] - e[0]) * k
        draw(ax, V[v], cx, top, vw, room_h, ink=ink, fills=fills, lw=lw)
        if titles:
            ax.text(cx + vw / 2, y, v.upper(), ha="center", va="top", fontsize=7, color=ink)
        cx += vw + gap * w
    return k


def sketch_png(G, path, px=(640, 400), which=("front", "back"), titles=True, ink="black", fills=None,
               bg="#ffffff", lw=1.0):
    """A picture of the sketch: the booklet's (both views) or an app card's (front only,
    transparent: bg None)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, px[0])
    ax.set_ylim(px[1], 0)
    ax.axis("off")
    draw_views(ax, views(G), 0.04 * px[0], 0.05 * px[1], 0.92 * px[0], 0.90 * px[1], titles=titles,
               ink=ink, fills=fills, lw=lw, which=which)
    if bg:
        fig.patch.set_facecolor(bg)
    fig.savefig(path, transparent=bg is None, facecolor=bg if bg else "none")
    plt.close(fig)


def render_png(G, path, dark=False):
    sketch_png(G, path, px=(720, 480), bg="#dddddd")


def selftest():
    import copy
    import wardrobe as W
    import design
    from garments import BUILDERS
    raw, m = W.load_measurements(os.path.join(HERE, "..", "models", "womens_sample.json"))
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    bad = []
    for g in BUILDERS:
        G = W.build_garment(g, raw, m)
        V = views(G)
        for key in ("front", "back"):
            x0, y0, x1, y1 = extent(V[key])
            fills = [s for s in V[key] if s[0] == "fill"]
            sym = abs(x0 + x1) < 2.0
            if len(fills) < 2 or x1 - x0 < 250 or y1 - y0 < 250 or not sym:
                bad.append("%s %s: %d fills, %.0f x %.0f mm, symmetric %s" % (g, key, len(fills), x1 - x0, y1 - y0, sym))
    for b in bad:
        print("        " + b)
    check(not bad, "all %d garments give a front and a back view (filled, symmetric, garment-sized)" % len(BUILDERS))
    G = W.build_garment("vest", raw, m)
    w0 = extent(views(G)["front"])
    n0 = len(views(G)["front"])
    fr = next(pc for pc in G.pieces if pc.name == "FRONT")
    run = fr.edge_runs("side")[0]
    r = copy.deepcopy(raw)
    design.store(r, "vest", {}, [{"piece": "FRONT", "at": list(run[len(run) // 2 - 1] if len(run) > 2 else (run[0] + run[-1]) / 2),
                                  "d": [40, 0], "r": 200}])
    G2 = W.build_garment("vest", r, m)
    V2 = views(G2)
    w1, wb = extent(V2["front"]), extent(V2["back"])
    wb0 = extent(views(G)["back"])
    check(w1[2] - w0[2] > 20 and wb[2] - wb0[2] > 20,
          "a side seam pulled 40 mm out widens the front view by %.0f mm a side, and the back view too "
          "(%.0f mm, the linked seam)" % (w1[2] - w0[2], wb[2] - wb0[2]))
    r = copy.deepcopy(raw)
    design.store(r, "vest", {"collar": "none", "lower_pockets": False, "chest_pocket": False}, [])
    n1 = len(views(W.build_garment("vest", r, m))["front"])
    check(n1 < n0 - 6, "collar and pockets switched off: the front view loses them (%d shapes -> %d)" % (n0, n1))

    # ease on the sketch (IMPROVEMENTS.md, 21)
    steps_ = {st: {b["what"]: b["step"] for b in ease_bands(W.build_garment("shirt", raw, m, style=st))}
              for st in ("slim", "relaxed")}
    check(steps_["slim"].get("chest", 9) < steps_["relaxed"].get("chest", -9),
          "the shirt's chest band: slim is at least one step tighter than relaxed (%s)" % steps_)
    Gv = W.build_garment("vest", raw, m)
    srun = next(pc for pc in Gv.pieces if pc.name == "FRONT").edge_runs("side")[0]
    rp = copy.deepcopy(raw)
    design.store(rp, "vest", {}, [{"piece": "FRONT", "at": list((srun[0] + srun[-1]) / 2), "d": [40, 0], "r": 200}])
    plain = {b["what"]: b["ease"] for b in ease_bands(Gv)}
    pulled = {b["what"]: b["ease"] for b in ease_bands(W.build_garment("vest", rp, m))}
    check(pulled.get("waist", 0) > plain.get("waist", 0) + 40,
          "a side seam pulled 40 mm out: the waist band shows the extra ease (%+.0f -> %+.0f mm)" % (
              plain.get("waist", 0), pulled.get("waist", 0)))

    # the sketch everywhere (IMPROVEMENTS.md, 9): the booklet and page 1 of the PDF of an
    # edited vest show the edited silhouette
    import contextlib
    import io
    import json
    import shutil
    import tempfile
    import paper
    edited = copy.deepcopy(raw)
    design.store(edited, "vest", {}, [{"piece": "FRONT", "at": list(run[len(run) // 2 - 1] if len(run) > 2 else
                                                                   (run[0] + run[-1]) / 2), "d": [40, 0], "r": 200}])
    tmp = tempfile.mkdtemp()
    try:
        got = {}
        for label, cfg in (("standard", raw), ("edited", edited)):
            pth = os.path.join(tmp, label + ".json")
            with open(pth, "w") as f:
                json.dump(cfg, f)
            out = os.path.join(tmp, label)
            with contextlib.redirect_stdout(io.StringIO()):
                W.main(["--only", "vest", "--measurements", pth, "--out", out, "--no-steps"])
            G = W.build_garment("vest", cfg, m)
            gdir = os.path.join(out, *G.folder.split("/"))
            png = os.path.join(gdir, "sketch.png")
            booklet = open(os.path.join(gdir, "vest.html"), encoding="utf-8").read()
            paper.make_pdf(G, os.path.join(tmp, label + ".pdf"))
            got[label] = (os.path.exists(png) and "sketch.png" in booklet,
                          open(png, "rb").read() if os.path.exists(png) else b"",
                          extent(G.cover_sketch["front"]) if G.cover_sketch else None)
        (bs, ps, es), (be, pe, ee) = got["standard"], got["edited"]
        check(bs and be and ps != pe, "the booklet shows the sketch, and the edited vest's sketch differs from the "
                                      "standard vest's")
        check(es and ee and ee[2] - ee[0] > es[2] - es[0] + 20,
              "page 1 of the PDF draws the sketch, the edited vest's front %.0f mm wider than the standard's" % (
                  (ee[2] - ee[0]) - (es[2] - es[0]) if es and ee else 0))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        sys.exit(selftest())
    import wardrobe as W
    key = sys.argv[1] if len(sys.argv) > 1 else "vest"
    out = sys.argv[2] if len(sys.argv) > 2 else "preview_%s.png" % key
    mfile = sys.argv[3] if len(sys.argv) > 3 else os.path.join(HERE, "..", "models", "measurements.json")
    raw, m = W.load_measurements(mfile)
    render_png(W.build_garment(key, raw, m), out)
    print(out)
