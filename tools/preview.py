#!/usr/bin/env python3
"""
preview.py — a flat sketch of the finished garment, front and back, put together from the
pattern pieces themselves, so it changes whenever the pieces do (measurements, fit, design
options, hand-moved outline points).

    views(G) -> {"front": [shape, ...], "back": [shape, ...]}

A shape is (kind, points, style): kind "fill" (closed, filled), "line", "dash" or "dot"
(points = [centre], style = radius in mm); coordinates in mm, y down, x = 0 the centre of
the body. designer.py draws them on a canvas; render_png() draws them with matplotlib.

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


def render_png(G, path, dark=False):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    V = views(G)
    fig, axs = plt.subplots(1, 2, figsize=(9, 6), dpi=80)
    for ax, key in zip(axs, ("front", "back")):
        for kind, q, st in V[key]:
            a = np.array(q)
            if kind == "fill":
                ax.add_patch(plt.Polygon(a, closed=True, facecolor=FILL[st], edgecolor="none"))
            elif kind == "dot":
                ax.add_patch(plt.Circle(a[0], st, fill=False, edgecolor="black", lw=0.8))
            else:
                ax.plot(a[:, 0], a[:, 1], color="black", lw=1.2 if kind == "line" else 0.8,
                        ls="-" if kind == "line" else (0, (4, 3)))
        x0, y0, x1, y1 = extent(V[key])
        ax.set_xlim(x0 - 30, x1 + 30)
        ax.set_ylim(y1 + 30, y0 - 30)
        ax.set_aspect("equal")
        ax.axis("off")
        ax.set_title(key.upper(), fontsize=10)
    fig.patch.set_facecolor("#dddddd")
    fig.savefig(path)
    plt.close(fig)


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
