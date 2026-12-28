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
            mirrored: a button extension or a fly overlaps there in the real garment. A
            shaped centre back seam is drawn straight. A side panel is laid on the panel
            seam, front of its side seam point (U) in the front view, the rest in the back
            view, bent so the two seam edges are one line (the waist shaping shows in the
            silhouette). Trousers: the two legs meet at the centre front / back seam.
  sleeves   half the sleeve (it is seen folded on its top line), hung from the shoulder point
            and turned until its underarm points at the body's; its cap is the body's
            armhole. Its width and length come from all its pieces (a two-piece sleeve:
            from the back, its back seam and vent buttons). A cuff is a band it gathers into.
  collar    stand collar / neckband: a band above the neckline; fold-over collar: a leaf
            from the neckline to a point; a notched lapel folds back on its roll line, the
            collar rising from the notch and round the neck; hood: up, with the face
            opening from the front and the centre seam from the back
  details   pocket placements and mouths, darts, creases, buttons, as marked on the pieces
            (a pocket marked LEFT ... ONLY on one side only); a pocket flap or welt filled
            in on its mouth; a storm flap over the zip; waistbands

    python tools\\preview.py --selftest      # every garment gives both views
    python tools\\preview.py vest out.png    # a picture, to look at
"""
import itertools
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from drafting import catmull, cubic, plen, point_at, unit

DETAIL = ("place", "pocket", "dart", "roll", "slit", "crease")
P = lambda x, y: np.array([float(x), float(y)])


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


def _side(p, a, b):
    """Which side of the line a -> b the point p is on (the sign) and how far (times |b - a|)."""
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def _clip_half(poly, a, b, keep):
    """Closed polygon clipped to the side `keep` (+1 or -1, the sign of _side) of the line a, b."""
    out = []
    n = len(poly)
    for i in range(n):
        p, q = np.asarray(poly[i], float), np.asarray(poly[(i + 1) % n], float)
        sp, sq = keep * _side(p, a, b), keep * _side(q, a, b)
        if sp >= 0:
            out.append(p)
        if (sp >= 0) != (sq >= 0):
            out.append(p + sp / (sp - sq) * (q - p))
    return out


def _clip_open(pts, a, b, keep):
    """An open polyline clipped the same way: the runs left of it."""
    runs, cur, prev = [], [], None
    for p in pts:
        p = np.asarray(p, float)
        s = keep * _side(p, a, b)
        if prev is not None and (s >= 0) != (prev[1] >= 0):
            q, sq = prev
            cur.append(q + sq / (sq - s) * (p - q))
            if s < 0:
                runs.append(cur)
                cur = []
        if s >= 0:
            cur.append(p)
        prev = (p, s)
    runs.append(cur)
    return [r for r in runs if len(r) > 1]


def _dense(poly, step=15.0):
    """A closed polygon with points added along its long edges (so that a mapping that is
    not straight, see _Half, bends them too)."""
    out = []
    n = len(poly)
    for i in range(n):
        a, b = np.asarray(poly[i], float), np.asarray(poly[(i + 1) % n], float)
        k = max(1, int(np.hypot(*(b - a)) // step))
        out += [a + (b - a) * j / k for j in range(k)]
    return out


def _reflect(p, a, b):
    """p mirrored in the line through a and b."""
    d = (b - a) / np.hypot(*(b - a))
    v = np.asarray(p, float) - a
    return a + 2 * d * float(np.dot(v, d)) - v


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


def _attach(pc, edge, onto, onto_edge):
    """f(p): pc's coordinates -> onto's, with pc's `edge` laid on onto's `onto_edge` (top ends
    together, the edges turned to match) and pc on the far side of that seam, turned over if
    it was drafted the other way round. None if either edge is missing."""
    A, B = _edge_pts(onto, onto_edge), _edge_pts(pc, edge)
    if len(A) < 2 or len(B) < 2:
        return None
    a0, a1 = (np.asarray(f(A, key=lambda p: p[1]), float) for f in (min, max))
    cA = np.mean(onto.seam, axis=0)
    first = None
    for m in (1.0, -1.0):
        F = lambda p, m=m: np.array([m * p[0], p[1]], float)
        b0, b1 = F(min(B, key=lambda p: p[1])), F(max(B, key=lambda p: p[1]))
        ang = math.atan2(a1[1] - a0[1], a1[0] - a0[0]) - math.atan2(b1[1] - b0[1], b1[0] - b0[0])
        c_, s_ = math.cos(ang), math.sin(ang)
        Rm = np.array([[c_, -s_], [s_, c_]])
        f = lambda p, F=F, Rm=Rm, b0=b0: Rm @ (F(np.asarray(p, float)) - b0) + a0
        cB = np.mean([f(p) for p in pc.seam], axis=0)
        if _side(cA, a0, a1) * _side(cB, a0, a1) < 0:
            return f
        first = first or f
    return first


PLEAT_FALL = 160.0        # mm below the waist: from there on a trouser pleat is drawn open


class _Half:
    """One body piece seen as half of a view: x mapped so the centre is 0 and the piece lies
    at x >= 0. A centre back seam that is shaped (a swayback) is drawn straight: each height
    moves sideways by the seam's offset there. M (optional) maps the piece into the view
    directly (a side panel laid on its neighbour); keep = (a, b, sign) keeps only that side
    of the line a-b in the piece's own coordinates (a lapel's roll line, the side seam point
    of a side panel)."""

    def __init__(self, pc, M=None, keep=None):
        self.pc, self.M, self.keep = pc, M, keep
        self.bottom = "inseam" in pc.edges
        self.axis, self.flip, self.cbx = 0.0, 1.0, None
        self.pleat = getattr(pc, "pleat", None)           # (x of its fold, width): folded at the waist, as it is worn
        if self.bottom:
            for e in ("cf", "crotch", "seat seam"):
                pts = _edge_pts(pc, e)
                if pts:
                    self.axis = float(min(pts, key=lambda p: p[1])[0])
                    break
            self.flip = -1.0                      # trousers are drafted side seam at x = 0
        elif M is None:
            cb = _edge_pts(pc, "cb")
            if len(cb) > 1 and np.ptp([p[0] for p in cb]) > 1.0:
                a = np.array(sorted(cb, key=lambda p: p[1]))
                self.cbx = (a[:, 1], a[:, 0])
        seam = pc.seam if keep is None else _dense(_clip_half(pc.seam, *keep))
        self.poly = _clip([self.T(p) for p in seam])

    def T(self, p):
        if self.M is not None:
            return self.M(p)
        p = np.asarray(p, float)
        x0 = float(np.interp(p[1], *self.cbx)) if self.cbx else self.axis
        if self.pleat:
            x, w = self.pleat
            w *= max(0.0, 1.0 - p[1] / PLEAT_FALL) ** 2
            x0 -= w * min(1.0, max(0.0, (x - p[0]) / self.pleat[1]))
        return np.array([self.flip * (p[0] - x0), p[1]])

    def arm_runs(self):
        runs = self.pc.edge_runs("armhole")
        if self.keep is not None:
            runs = [r for run in runs for r in _clip_open(run, *self.keep)]
        return [[self.T(p) for p in r] for r in runs if len(r) > 1]

    def details(self, flaps=(), welts=(), skip=()):
        """(shapes on both sides, on the wearer's left only, on the right only, dots): the marked details,
        a flap or a welt filled in on the pocket mouth it belongs to."""
        pc = self.pc
        only = [(np.asarray(p), "right" if "RIGHT" in txt else "left") for p, txt, _, _ in pc.texts if "ONLY" in txt or "(LEFT)" in txt]
        import design
        extra = _pocket_parts(pc.lines, flaps, welts, pc.seam, design.hang(pc))
        sides = {i: g["part"]["side"] for g in getattr(pc, "part_marks", ()) for i in g["lines"]}      # (parts.py)
        both, left, right = [], [], []
        for i, (pts, st) in enumerate(pc.lines):
            if st not in DETAIL or st in skip or (st == "pocket" and self.M is not None):
                continue                          # (a mouth across a panel seam: drawn on the main piece)
            if self.keep is not None:
                runs = _clip_open(pts, *self.keep)
                if not runs:
                    continue
                pts = runs[0]
            q = [self.T(p) for p in pts]
            q = [p for p in q if p[0] >= -1.0]
            if len(q) < 2:
                continue
            a = np.array(pts)
            lo, hi = a.min(axis=0) - 40, a.max(axis=0) + 40
            one = next((s for t, s in only if lo[0] <= t[0] <= hi[0] and lo[1] <= t[1] <= hi[1]), "both")
            out = {"both": both, "left": left, "right": right}[sides.get(i, one)]
            out.append(("line" if st in ("pocket", "slit", "dart") else "dash", q, "ink"))
            for kind, poly, style in extra.get(i, ()):
                out.append((kind, [self.T(p) for p in poly], style))
        loose = {i: g["part"]["side"] for g in getattr(pc, "part_marks", ()) for i in g["buttons"]}
        for g in getattr(pc, "part_marks", ()):
            for i in g["holes"]:
                {"both": both, "left": left, "right": right}[g["part"]["side"]].append(("line", [self.T(p) for p in pc.holes[i]], "ink"))
        dots = [(self.T(p), r) for i, (p, r) in enumerate(pc.buttons) if abs(self.T(p)[0]) < 30 and i not in loose]
        for i, side in loose.items():
            p, r = pc.buttons[i]
            a = np.linspace(0, 2 * math.pi, 13)
            {"both": both, "left": left, "right": right}[side].append(("line", [self.T(np.asarray(p, float) + r * np.array([c, s]))
                                                                                for c, s in zip(np.cos(a), np.sin(a))], "ink"))
        return both, left, right, dots


def _on_outline(p, poly, tol=1.5):
    n = len(poly)
    for i in range(n):
        a, b = np.asarray(poly[i], float), np.asarray(poly[(i + 1) % n], float)
        ab = b - a
        t = float(np.clip(np.dot(p - a, ab) / max(np.dot(ab, ab), 1e-12), 0, 1))
        if np.hypot(*(p - a - t * ab)) < tol:
            return True
    return False


def _pocket_parts(lines, flaps, welts, seam=(), hang=None):
    """{index of a pocket mouth line: [(kind, points, style)]}: two mouth lines close together
    and alike are a welt pocket's (the welt fills the space between them); a single mouth
    gets the FLAP piece of its length hanging below it, or the WELT piece of its length
    standing above it (folded: as high as from its top to its fold line). A mouth that runs
    off the piece at one end goes on across the seam: a longer flap fits it, laid from the
    other end. hang: {index: which way is down} for the pockets that were turned."""
    mouths = [(i, np.asarray(pts[0], float), np.asarray(pts[-1], float)) for i, (pts, st) in enumerate(lines)
              if st == "pocket" and len(pts) == 2]
    out, used = {}, set()
    for (i, a, b), (j, c, d) in itertools.combinations(mouths, 2):
        if i in used or j in used:
            continue
        u, v = b - a, d - c
        la, lc = np.hypot(*u), np.hypot(*v)
        if min(la, lc) < 20 or abs(la - lc) > 6 or abs(u[0] * v[1] - u[1] * v[0]) / (la * lc) > 0.05:
            continue
        if np.dot(u, v) < 0:
            c, d = d, c
        gap = abs(_side(c, a, b)) / la
        if 3 <= gap <= 30:
            q = [a, b, d, c]
            out[i] = [("fill", q, "collar"), ("line", q + [a], "ink")]
            used |= {i, j}
    for i, a, b in mouths:
        if i in used:
            continue
        if a[0] > b[0]:
            a, b = b, a
        if len(seam) and _on_outline(a, seam) and not _on_outline(b, seam):
            a, b = b, a                           # anchored at the end inside the piece
        L = float(np.hypot(*(b - a)))
        if L < 20:
            continue
        runs_on = len(seam) > 0 and _on_outline(b, seam) and not _on_outline(a, seam)
        d = (b - a) / L
        n = np.array([-d[1], d[0]])
        if (n[1] if i not in (hang or {}) else float(n @ hang[i])) < 0:
            n = -n                                # down the garment
        ok = lambda pc: pc is not None and (abs(pc.edge_len("top") - L) < 6 or (runs_on and pc.edge_len("top") > L))
        fit = lambda pcs: min(pcs, key=lambda pc: abs(pc.edge_len("top") - L), default=None)
        fl, wl = fit(flaps), fit(welts)
        if ok(fl):
            t = _edge_pts(fl, "top")
            t0, t1 = sorted((np.asarray(t[0], float), np.asarray(t[-1], float)), key=lambda p: p[0])
            dt = (t1 - t0) / np.hypot(*(t1 - t0))
            nt = np.array([-dt[1], dt[0]])
            if np.dot(np.mean(fl.seam, axis=0) - t0, nt) < 0:
                nt = -nt
            q = [a + d * float(np.dot(p - t0, dt)) + n * float(np.dot(p - t0, nt)) for p in fl.seam]
            out[i] = [("fill", q, "body"), ("line", q + [q[0]], "ink")]
        elif ok(wl):
            t = _edge_pts(wl, "top")
            fold = next(pts for pts, st in wl.lines if st == "fold")
            h = abs(_side(fold[0], np.asarray(t[0], float), np.asarray(t[-1], float))) / max(
                np.hypot(*(np.asarray(t[-1]) - t[0])), 1e-9)
            b = a + d * wl.edge_len("top")
            q = [a, b, b - n * h, a - n * h]
            out[i] = [("fill", q, "collar"), ("line", q + [a], "ink")]
    return out


def _sleeve_dims(by):
    """The sleeve as worn, from its pieces (one SLEEVE, or a TOP SLEEVE and an UNDER SLEEVE):
    bw half the width across the cap's ends, ch the cap height, L the length cap top to
    hem, hw half the hem; for a two-piece sleeve also where its back seam lies (seam: the
    share of the half width from the top of the arm) and the vent buttons (distances from
    the hem, radius)."""
    parts = [by[n] for n in ("SLEEVE",) if n in by] or [by[n] for n in ("TOP SLEEVE", "UNDER SLEEVE") if n in by]
    if not parts or any(len(_edge_pts(pc, e)) < 2 for pc in parts for e in ("cap", "hem")):
        return None
    cap = _edge_pts(parts[0], "cap")
    top = min(cap, key=lambda p: p[1])
    ch = max(p[1] for pc in parts for p in _edge_pts(pc, "cap")) - top[1]
    bw = sum(np.ptp([p[0] for p in _edge_pts(pc, "cap")]) for pc in parts) / 2
    hem_y = float(np.mean([p[1] for p in _edge_pts(parts[0], "hem")]))
    d = dict(bw=float(bw), ch=float(max(ch, 20.0)), L=hem_y - top[1],
             hw=sum(pc.edge_len("hem") for pc in parts) / 2, seam=None, buttons=[], puff=float(getattr(parts[0], "gathered", 0.0) or 0.0), side=None)
    if d["puff"]:                                             # flat it is wider than it looks: the gathers stand up
        d["bw"], d["hw"] = d["bw"] - d["puff"] / 2, d["hw"] - d["puff"] / 2
    under = sorted(_edge_pts(parts[0], "underarm back"), key=lambda p: p[1]) if len(parts) == 1 else []
    if len(under) > 2:                                        # flared from the elbow: its own line, and its curved hem
        d["side"] = [(abs(p[0]), p[1] - top[1]) for p in under[1:]]
        d["hem"] = [(abs(p[0]), p[1] - top[1]) for p in sorted(_edge_pts(parts[0], "hem"), key=lambda p: -p[0]) if p[0] >= 0][1:]
    if len(parts) == 2 and _edge_pts(parts[0], "back seam"):
        bt = min(_edge_pts(parts[0], "back seam"), key=lambda p: p[1])
        d["seam"] = float(np.clip(abs(bt[0] - top[0]) / max(d["bw"], 1e-9), 0.2, 0.8))
        d["buttons"] = [(hem_y - p[1], r) for p, r in parts[0].buttons]
    return d


def _arm_chain(halves):
    """The body's armhole as one polyline from the shoulder point to the underarm, joined
    from every piece of the view that has a part of it (a yoke, a side panel)."""
    runs = [r for h in halves for r in h.arm_runs()]
    if not runs:
        return []
    pts = [p for r in runs for p in r]
    ua = max(pts, key=lambda p: p[1] + 0.2 * p[0])
    i0 = min(range(len(runs)), key=lambda i: min(runs[i][0][1], runs[i][-1][1]))
    cur = runs.pop(i0)
    if cur[-1][1] < cur[0][1]:
        cur = cur[::-1]
    while runs:
        e = cur[-1]
        j, rev = min(((j, rev) for j in range(len(runs)) for rev in (False, True)),
                     key=lambda t: np.hypot(*((runs[t[0]][-1] if t[1] else runs[t[0]][0]) - e)))
        r = runs.pop(j)
        cur = cur + (r[::-1] if rev else r)[1:]
    k = min(range(len(cur)), key=lambda i: np.hypot(*(cur[i] - ua)))
    return cur[:k + 1]


def _sleeve(d, arm, back, cuff=None):
    """Half the sleeve, folded on its top line, hung on the body: its top at the shoulder
    point (arm[0]), turned so its underarm points at the body's (arm[-1]); its cap is the
    body's armhole itself, so nothing shows between them. cuff = (depth, half width): the
    sleeve gathers into a band. From the back a two-piece sleeve shows its back seam and
    the vent buttons."""
    sp, ua = np.asarray(arm[0], float), np.asarray(arm[-1], float)
    U = np.array([-d["bw"], d["ch"]])
    v = ua - sp
    ang = math.atan2(v[1], v[0]) - math.atan2(U[1], U[0])
    c_, s_ = math.cos(ang), math.sin(ang)
    R = lambda x, y: np.array([c_ * x - s_ * y, s_ * x + c_ * y]) + sp
    L, hw = d["L"], d["hw"]
    out = []
    ticks = lambda at, way, n, far: [("line", [at(t), at(t) + way(t) * far], "ink") for t in np.linspace(0.12, 0.88, n)]
    if cuff and (d["puff"] or hw - cuff[1] > 60):             # full: round over its band, with its gathers
        cd, cw, bw, ch = cuff[0], min(cuff[1], hw), d["bw"], d["ch"]
        if d["puff"]:
            under = cubic(R(-bw, ch), R(-bw - 25, ch + 0.5 * (L - ch)), R(-cw - 45, L - 4), R(-cw, L), 12)
            top = cubic(R(0, L), R(34, L - 2), R(46, 0.1 * L), R(0, 0), 16)
        else:
            under = cubic(R(-bw, ch), R(-0.98 * hw, ch + 0.75 * (L - ch)), R(-hw - 6, L - 2), R(-cw, L), 16)
            top = cubic(R(0, L), R(14, L - 2), R(12, 0.8 * L), R(0, 0.62 * L), 10) + [R(0, 0)]
        poly = list(arm) + under[1:] + top[:-1]
        band = [R(0, L), R(-cw, L), R(-cw, L + cd), R(0, L + cd)]
        out += [("fill", poly, "sleeve"), ("line", poly + [poly[0]], "ink")]
        out += ticks(lambda t: R(-cw * t, L), lambda t: unit(R(-cw * t + 0.25 * (0.5 - t), L - 1) - R(-cw * t, L)), 6, min(30.0, 0.16 * L))
        if d["puff"]:
            near = [p for p in arm if np.hypot(*(p - sp)) < 0.6 * np.hypot(*(ua - sp))]
            out += ticks(lambda t: point_at(near, t * plen(near)), lambda t: unit(R(0, L) - R(0, 0)), 5, 30.0)
        out += [("fill", band, "collar"), ("line", band + [band[0]], "ink")]
    elif d["side"]:
        poly = list(arm) + [R(-x, y) for x, y in d["side"]] + [R(-x, y) for x, y in d["hem"]] + ([R(0, L)] if d["hem"][-1][0] > 1 else [])
        out += [("fill", poly, "sleeve"), ("line", poly + [poly[0]], "ink")]
    elif cuff:
        cd, cw = cuff[0], min(cuff[1], hw)
        tail = [R(-hw, L - min(30.0, 0.12 * L)), R(-cw, L)] if cw < hw - 5 else [R(-hw, L)]
        poly = list(arm) + tail + [R(0, L)]
        band = [R(0, L), R(-cw, L), R(-cw, L + cd), R(0, L + cd)]
        out += [("fill", poly, "sleeve"), ("line", poly + [poly[0]], "ink"),
                ("fill", band, "collar"), ("line", band + [band[0]], "ink")]
    else:
        poly = list(arm) + [R(-hw, L), R(0, L)]
        out += [("fill", poly, "sleeve"), ("line", poly + [poly[0]], "ink")]
    # where the upper arm's ease is shown (ease_bands): across the sleeve a little below the
    # underarm, from its fold to its underarm seam; a "mark" is not drawn
    yb = d["ch"] + min(25.0, 0.25 * max(L - d["ch"], 1.0))
    xb = -d["bw"] + (d["bw"] - hw) * (yb - d["ch"]) / max(L - d["ch"], 1.0)
    out.append(("mark", [R(0, yb), R(xb, yb)], "upper arm"))
    if back and d["seam"]:
        a, b = point_at(arm, d["seam"] * plen(arm)), R(-d["seam"] * hw, L)
        out.append(("line", [a, b], "ink"))
        u = (a - b) / max(np.hypot(*(a - b)), 1e-9)
        nrm = np.array([-u[1], u[0]])
        for dist, r in d["buttons"]:
            out.append(("dot", [b + u * dist + nrm * (r + 3) * (1 if np.dot(nrm, sp - b) > 0 else -1)], r))
    return out


def _short_side(pc, sa=20.0):
    bx0, bx1, by0, by1 = pc.bbox
    return max(8.0, min(bx1 - bx0, by1 - by0) - sa)


def _neck(half, back=None):
    pts = [half.T(p) for p in _edge_pts(half.pc, "neck")]
    pts = [p for p in pts if p[0] >= -0.05]
    if len(pts) < 2:
        return None
    pts.sort(key=lambda p: -p[0])                 # shoulder (HPS) first, centre last
    return pts


def _collar_size(col):
    """(stand, fall) of a collar with a marked roll line, at its centre back: neck seam to
    roll line, roll line to the outer edge."""
    roll = next((pts for pts, st in col.lines if st == "roll"), None)
    nk, cb = _edge_pts(col, "neck"), _edge_pts(col, "cb")
    if roll is None or not nk or len(cb) < 2:
        return None
    x = cb[0][0]
    at = lambda pts: min(pts, key=lambda p: abs(p[0] - x))[1]
    n_y, r_y = at(nk), at(roll)
    o_y = max(cb, key=lambda p: abs(p[1] - n_y))[1]
    return abs(r_y - n_y), abs(o_y - r_y)


def _lapel(pc, half, r0, r1, keep, collar, drop):
    """A notched lapel folded back on its roll line (r0 at the neck, r1 the break), and the
    collar: its end rising from the notch, its fall over the shoulder, its stand round the
    back of the neck (drop: how far the back neck lies below the shoulder point)."""
    lap = _clip_half(pc.seam, r0, r1, -keep)
    if len(lap) < 3:
        return []
    folded = [_reflect(p, r0, r1) for p in lap]
    tol = 0.05 * np.hypot(*(r1 - r0))
    on = [p for p in lap if abs(_side(p, r0, r1)) < tol]
    shapes = []
    N = next((np.asarray(p, float) for p, l_, _ in pc.notches if l_ == "N"), None)
    lt = _edge_pts(pc, "lapel top")
    sh, nk = _edge_pts(pc, "shoulder"), _edge_pts(pc, "neck")
    if N is not None and len(lt) > 1 and on and sh and nk:
        g = min(on, key=lambda p: p[1])           # the gorge crosses the roll line here
        Tp = max((np.asarray(lt[0], float), np.asarray(lt[-1], float)), key=lambda p: np.hypot(*(p - N)))
        Nf, Tf = _reflect(N, r0, r1), _reflect(Tp, r0, r1)
        dl = (Tf - Nf) / max(np.hypot(*(Tf - Nf)), 1e-9)
        up = min((np.array([dl[1], -dl[0]]), np.array([-dl[1], dl[0]])), key=lambda v: v[1])
        e = math.cos(math.radians(80)) * dl + math.sin(math.radians(80)) * up
        end = collar.edge_len("end") if collar is not None and "end" in collar.edges else 50.0
        stand, fall = (_collar_size(collar) if collar is not None else None) or (30.0, 45.0)
        hps = np.asarray(min((sh[0], sh[-1]), key=lambda p: min(np.hypot(*(p - q)) for q in nk)), float)
        spt = np.asarray(max((sh[0], sh[-1]), key=lambda p: np.hypot(*(p - hps))), float)
        sdir = (spt - hps) / np.hypot(*(spt - hps))
        Pt = Nf + e * end
        S = hps + sdir * max(15.0, fall - stand + 10)
        Tn = hps + P(-8, -stand)
        Ct, Cb = P(0, hps[1] + drop - stand), P(0, hps[1] + drop)
        back_neck = catmull([Cb, P(0.55 * r0[0], hps[1] + drop - 0.2 * (hps[1] + drop - r0[1])), r0], 6)
        ring = [g, Nf, Pt, S, Tn]
        col = [half.T(p) for p in ring] + [P(0, Ct[1]), P(0, Cb[1])] + [half.T(p) for p in back_neck[1:]]
        ink = [P(0, Cb[1])] + [half.T(p) for p in back_neck[1:]] + [half.T(p) for p in ring] + [P(0, Ct[1])]
        shapes += [("fill", col, "collar"), ("line", ink, "ink")]
    lv = _clip([half.T(p) for p in folded])
    if len(lv) > 2:
        shapes.append(("fill", lv, "body"))
        shapes += [("line", run, "ink") for run in _outline(lv)]
    return shapes


def _rim(edge, w):
    """A strip w wide along the outside of an edge of the right half (away from the centre line)."""
    q = np.asarray(edge, float)
    d = np.gradient(q, axis=0)
    n = np.c_[d[:, 1], -d[:, 0]] / np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    n = n * (1.0 if n[len(n) // 2, 0] > 0 else -1.0)
    return [P(*p) for p in q] + [P(*p) for p in (q + w * n)[::-1]]


def _hood(hood, nk, back):
    """The hood up. From the front: its outline round the head and the opening for the face
    (the inside shows); from the back: its outline from the back neck and its centre seam.
    Its size comes from the piece: depth D (neck seam to face edge), height H (face edge)."""
    xs = [p[0] for p in hood.seam]
    D = float(np.ptp(xs))
    H = hood.edge_len("face") or float(np.ptp([p[1] for p in hood.seam]))
    bnw, y0, ycf = nk[0][0], nk[0][1], nk[-1][1]
    ow = max(bnw + 45.0, 0.5 * D)
    hh = 0.9 * H
    top = y0 - hh
    right = catmull([P(0, top), P(0.72 * ow, y0 - 0.86 * hh), P(ow, y0 - 0.42 * hh), P(bnw + 6, y0 + 4)], 8)
    outer = _mir(right)[::-1] + right[1:]
    if back:
        outline = outer + list(nk[1:]) + _mir(nk)[::-1][1:-1]
        return [("fill", outline, "body"), ("line", outer, "ink"), ("line", [P(0, nk[-1][1]), P(0, top)], "ink")]
    face_r = catmull([P(0, top + 0.09 * hh), P(0.5 * ow, y0 - 0.78 * hh), P(0.64 * ow, y0 - 0.38 * hh),
                      P(0.45 * bnw, y0 + 0.4 * (ycf - y0)), P(0, ycf)], 8)
    face = _mir(face_r)[::-1] + face_r[1:]
    return [("fill", outer, "body"), ("line", outer, "ink"),
            ("fill", face, "collar"), ("line", face, "ink")]


def _storm_flap(sf, nk):
    """The storm flap over the zip, on the wearer's left front (it lies to the right of the
    centre, seen from the front), with its snaps."""
    fold = next((pts for pts, st in sf.lines if st == "fold"), None)
    x0s = min(p[0] for p in sf.seam)
    fw = abs(fold[0][0] - x0s) if fold is not None else 0.5 * np.ptp([p[0] for p in sf.seam])
    Lf = sf.edge_len("zip edge") or float(np.ptp([p[1] for p in sf.seam]))
    y0, top = nk[-1][1], min(p[1] for p in sf.seam)
    a, b = -fw + 8.0, 8.0
    q = [P(a, y0), P(b, y0), P(b, y0 + Lf), P(a, y0 + Lf)]
    return [("fill", q, "body"), ("line", q + [q[0]], "ink")] + \
        [("dot", [P((a + b) / 2, y0 + p[1] - top)], r) for p, r in sf.buttons]


def _hung(pc, bodice):
    """A skirt sewn to a bodice, as it hangs: its top as wide as the bodice's waist (the gathers, the darts), below it wider and
    wider, in folds."""
    S = np.asarray(pc.seam, float)
    y0 = min(p[1] for p in pc.edge_runs("waist")[0]) if not getattr(pc, "ring", None) else sum(pc.ring[:2])
    y1 = max(p[1] for r in pc.edge_runs("hem") for p in r)
    w0 = max(abs(p[0]) for r in bodice.pc.edge_runs("waist") for p in r)
    ring = getattr(pc, "ring", None)
    if ring:
        wide = lambda p: (math.atan2(abs(p[0]), p[1] - ring[0]) / ring[2], math.hypot(p[0], p[1] - ring[0]) - ring[1])
        full = lambda t: w0 + t * 0.5 * ring[2]
    else:
        top = max(abs(p[0]) for r in pc.edge_runs("waist") for p in r)
        side = np.array(sorted((q for r in pc.edge_runs("side") for q in r), key=lambda q: q[1]))
        wide = lambda p: (abs(p[0]) / float(np.interp(p[1], side[:, 1], side[:, 0])), p[1] - y0)
        full = lambda t: w0 + (0.30 * (top - w0)) * (1 - math.exp(-max(t, 0.0) / 60.0)) + 0.10 * t

    def T(p):
        u, down = wide(np.asarray(p, float))
        return np.array([u * full(down), y0 + down])
    out = _Half(pc, M=T)
    if not ring:                                              # the gathers
        out.ticks = [[P(x, y0), P(x * 1.03, y0 + (34.0 if k % 2 else 22.0))] for k, x in enumerate(np.linspace(0.06, 0.94, 11) * w0)]
    return out


def _view(G, back):
    shapes = []
    by = {pc.name: pc for pc in G.pieces}
    tops = [pc for pc in G.pieces if "inseam" not in pc.edges and _has(pc, "hem") and
            pc.name in (("BACK", "TOP BACK", "FRONT AND BACK") if back else ("FRONT", "TOP FRONT", "FRONT AND BACK"))]
    if back and "YOKE" in by:
        tops.append(by["YOKE"])
    hung = by.get("SKIRT BACK" if back else "SKIRT FRONT")        # a bodice, and the skirt sewn on at its waist
    if hung is not None:
        tops = [by["BACK" if back else "FRONT"]]
    bottoms = [pc for pc in G.pieces if _has(pc, "inseam") and
               (("seat seam" in pc.edges) if back else ("crotch" in pc.edges))]
    flaps = [pc for pc in G.pieces if "FLAP" in pc.name and "STORM" not in pc.name and "top" in pc.edges]
    welts = [pc for pc in G.pieces if "WELT" in pc.name and "top" in pc.edges and
             any(st == "fold" for _, st in pc.lines)]
    yoff = 0.0
    if tops:
        body = tops[0]
        # a notched lapel: the front ends at the roll line (the lapel folds back over it)
        roll = next((pts for pts, st in body.lines if st == "roll"), None) \
            if not back and "lapel" in body.edges else None
        if roll is not None:
            r0, r1 = np.asarray(roll[0], float), np.asarray(roll[-1], float)
            arm_pt = np.asarray(_edge_pts(body, "armhole")[0], float)
            rkeep = 1.0 if _side(arm_pt, r0, r1) > 0 else -1.0
            half = _Half(body, keep=(r0, r1, rkeep))
        else:
            half = _Half(body)
        halves = [half] + [_Half(pc) for pc in tops[1:]]
        if hung is not None:
            halves.append(_hung(hung, half))
        # a side panel: the part of it in front of the side seam point (U) shows in the
        # front view, laid on the front's panel seam; the rest in the back view
        panel = by.get("SIDE PANEL")
        if panel is not None and "panel seam" in body.edges:
            own = "back seam" if back else "front seam"
            f = _attach(panel, own, body, "panel seam")
            u = next((np.asarray(p, float) for p, l_, _ in panel.notches if l_ == "U"), None)
            if f is not None and u is not None and _edge_pts(panel, own):
                side_pt = np.mean(_edge_pts(panel, own), axis=0)
                k = 1.0 if _side(side_pt, u, u + P(0, 1)) > 0 else -1.0
                # the two edges of a shaped seam differ flat (the waist taken in between
                # them); sewn they are one line: each height of the panel moves sideways
                # onto the neighbour's edge, so the silhouette takes the waist shaping
                ours = np.array(sorted((f(p) for p in _edge_pts(panel, own)), key=lambda q: q[1]))
                theirs = np.array(sorted(_edge_pts(body, "panel seam"), key=lambda q: q[1]))
                dx = lambda y: float(np.interp(y, theirs[:, 1], theirs[:, 0]) - np.interp(y, ours[:, 1], ours[:, 0]))
                halves.append(_Half(panel, M=lambda p, f=f, dx=dx: half.T(f(p) + P(dx(f(p)[1]), 0)),
                                    keep=(u, u + P(0, 1), k)))
        nk = next((n_ for n_ in (_neck(h) for h in halves) if n_), None)
        hood = by.get("HOOD")
        if hood is not None and nk and not back:
            shapes += _hood(hood, nk, back)
        # ---- sleeves behind the body
        dims = _sleeve_dims(by)
        arm = _arm_chain(halves)
        if dims and len(arm) > 1:
            cuff = None
            if "CUFF" in by:
                cuff = (_short_side(by["CUFF"]), by["CUFF"].edge_len("sleeve edge") / 2 or dims["hw"])
            elif "SLEEVE BAND" in by:                   # folded in half: both long edges are sewn on
                bd = by["SLEEVE BAND"]
                cuff = (bd.edge_len("end") / 4, bd.edge_len("sleeve edge") / 4 or dims["hw"])
            for kind, q, st in _sleeve(dims, arm, back, cuff):
                shapes += [(kind, q, st), (kind, _mir(q), st)]
        elif "ARMHOLE BAND" in by and len(arm) > 1:     # no sleeves: a band round the armhole, folded in half
            bw = by["ARMHOLE BAND"].edge_len("end") / 4
            leaf = _rim(arm, bw)
            for q in (leaf, _mir(leaf)):
                shapes += [("fill", q, "collar"), ("line", q + [q[0]], "ink")]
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
            shapes.append(("line", [P(0, min(ys)), P(0, max(ys))], "ink"))
        vent = _edge_pts(body, "vent")
        if back and vent:
            vt = min(vent, key=lambda p: p[1])
            ext = min(40.0, float(np.ptp([p[0] for p in vent])))
            shapes.append(("line", [P(0, vt[1]), P(-ext, vt[1] + ext)], "ink"))
        for q in getattr(halves[-1], "ticks", ()):
            shapes += [("line", q, "ink"), ("line", _mir(q), "ink")]
        for h in halves:
            both, left, right, dots = h.details(flaps, welts, skip=("roll",) if roll is not None and h is half else ())
            for kind, q, st in both:
                shapes += [(kind, q, st), (kind, _mir(q), st)]
            for kind, q, st in left:
                shapes.append((kind, q if not back else _mir(q), st))
            for kind, q, st in right:
                shapes.append((kind, q if back else _mir(q), st))
            for p, r in dots:
                shapes.append(("dot", [P(0, p[1])], r))
        if "STORM FLAP" in by and nk and not back:
            shapes += _storm_flap(by["STORM FLAP"], nk)
        # ---- neck finish
        collars = [pc for pc in G.pieces if "COLLAR" in pc.name or pc.name == "NECKBAND"]
        if roll is not None:
            bn = _edge_pts(by["BACK"], "neck") if "BACK" in by else []
            drop = float(np.ptp([p[1] for p in bn])) if bn else 20.0
            for kind, q, st in _lapel(body, half, r0, r1, rkeep, by.get("COLLAR"), drop):
                shapes += [(kind, q, st), (kind, _mir(q), st)]
        elif nk and "FLAT COLLAR" in by:
            import flat_collar
            leaf = [half.T(p) for p in flat_collar.on_garment(by["FLAT COLLAR"])[1 if back else 0]]
            for q in (leaf, _mir(leaf)):
                shapes += [("fill", q, "collar"), ("line", q + [q[0]], "ink")]
        elif nk and collars and hood is None:
            fold_over = any(pc.name == "COLLAR" for pc in collars)
            hps, cf = nk[0], nk[-1]
            if fold_over:
                hc = 0.6 * _short_side(next(pc for pc in collars if pc.name == "COLLAR"))
                if back:
                    up = [p + P(0, -0.35 * hc) for p in nk]
                    dn = [p + P(0.25 * hc * (1 - i / (len(nk) - 1)), 0.45 * hc) for i, p in enumerate(nk)]
                    leaf = up + dn[::-1]
                else:
                    top = hps + P(-0.08 * hc, -0.35 * hc)
                    tip = cf + P(0.75 * hc, 0.85 * hc)
                    sh = hps + P(0.55 * hc, 0.22 * hc)
                    leaf = [top] + nk + [tip, sh]
            else:
                h_ = 0.62 * _short_side(collars[0]) * (0.5 if collars[0].name == "NECKBAND" else 1.0)
                inner = [p + P(-0.25 * h_ * (1 - i / (len(nk) - 1)), -h_) for i, p in enumerate(nk)]
                leaf = nk + inner[::-1]
            for q in (leaf, _mir(leaf)):
                shapes += [("fill", q, "collar"), ("line", q + [q[0]], "ink")]
        if hood is not None and nk and back:
            shapes += _hood(hood, nk, back)
        yoff = max(p[1] for h in halves for p in h.poly) + 90.0
    if bottoms:
        h = _Half(bottoms[0])
        dy = np.array([0.0, yoff - min(p[1] for p in h.poly) if tops else 0.0])
        mv = lambda pts: [p + dy for p in pts]
        # drafted in one drawing with it: the pocket side piece behind the front, the yoke above the back
        with_ = next((pc for pc in G.pieces if pc.name == ("BACK YOKE" if back else "POCKET SIDE PIECE") and "waist" in pc.edges), None)
        parts, T2 = [h.poly], h.T
        if with_ is not None and back:                        # its slanted centre back drawn straight
            cb = np.array(sorted((np.asarray(p, float).tolist() for p in _edge_pts(with_, "seat seam")), key=lambda p: p[1]))
            T2 = lambda p: np.array([h.flip * (p[0] - float(np.interp(p[1], cb[:, 1], cb[:, 0]))), p[1]])
            parts = [h.poly, _clip([T2(p) for p in with_.seam])]
        elif with_ is not None:                               # what shows of it: the corner cut off the front
            import trim3d
            corner = trim3d.opening_corner(with_)
            parts = [[h.T(p) for p in corner], h.poly] if corner is not None else parts
        for k, poly in enumerate(parts):
            for q in (poly, _mir(poly)):
                shapes.append(("fill", mv(q), "body"))
            for run in _outline(poly):
                shapes += [("line", mv(run), "ink"), ("line", mv(_mir(run)), "ink")]
            if with_ is not None and not back and k == 0:     # a coin pocket: the wearer's right, the front hides the rest of it
                for pts, st in with_.lines:
                    if st == "place":
                        shapes.append(("dash", mv(_mir([h.T(p) for p in trim3d._in_the_opening(with_, pts)])), "ink"))
        ys = [p[1] for p in h.poly if abs(p[0]) < 0.05]
        if ys:
            shapes.append(("line", mv([P(0, min(ys)), P(0, max(ys))]), "ink"))
        both, left, right, dots = h.details(flaps, welts)
        for kind, q, st in both + left + right:
            shapes += [(kind, mv(q), st), (kind, mv(_mir(q)), st)]
        wb = next((pc for pc in G.pieces if pc.name.startswith("WAISTBAND")), None)
        waist = [h.T(p) for p in _edge_pts(h.pc, "waist")] + ([T2(p) for p in _edge_pts(with_, "waist")] if with_ is not None else [])
        if wb is not None and waist:
            band = _short_side(wb) / 2
            w = sorted((p for p in waist if p[0] >= 0), key=lambda p: p[0])
            if len(w) > 1:
                top = [p + P(0, -band) for p in w]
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
            "muslin_bodice": "dress", "hoodie": "sweatshirt"}


def _across(seam, y):
    """Width of a half body piece's seam line at height y, from its centre line (x = 0) out."""
    from drafting import hline_inside
    # just off y: a line through a vertex of the seam (a notch is one) misses that crossing
    return sum(b - a for a, b in hline_inside(seam, y + 0.013, 0.0, 1e5))


def _width_at(seam, y):
    """Width of a whole piece's seam line at height y."""
    from drafting import hline_inside
    return sum(b - a for a, b in hline_inside(seam, y + 0.013, -1e5, 1e5))   # off a vertex, as _across


def _sleeve_circ(G, drafted=False):
    """The sleeve round the upper arm: the width across the ends of its cap (the stitching
    line), added up over a two-piece sleeve's pieces, as _sleeve_dims takes it. drafted: the
    pieces as drafted, before any edit. None for a garment without sleeves."""
    by = {pc.name: pc for pc in G.pieces}
    parts = [by[n] for n in ("SLEEVE",) if n in by] or [by[n] for n in ("TOP SLEEVE", "UNDER SLEEVE") if n in by]
    if not parts:
        return None
    total = 0.0
    for pc in parts:
        seam = getattr(pc, "seam0", pc.seam) if drafted else pc.seam
        n = len(seam)
        idx = {j for i in range(n) if pc.edges[i] == "cap" for j in (i, (i + 1) % n)}
        if not idx:
            return None
        total += float(np.ptp([seam[i][0] for i in idx]))
    return total


def ease_bands(G, V=None):
    """[{"what", "y", "ease", "word", "colour", "step", "spans"}] across the front sketch:
    - the chest (underarm), the waist (notch A), and the hip when the garment reaches it:
      the garment's circumference there, measured on the FRONT and BACK pieces as they are now
      (so a pulled side seam shows), minus the body's (G.body, set by wardrobe.build_garment),
      judged against the ease the garment is drafted with (drafting.GARMENT_BLOCK);
    - the upper arm, across each sleeve: the sleeve round the upper arm (_sleeve_circ) minus
      the body's, judged against the sleeve as drafted less the upper-arm correction (the fit
      style does not change sleeves; the correction shows as more or less room);
    - the seat of trousers, at their seat line: judged against the seat ease the draft is
      designed with (G.ease_ref, before the fit style);
    - the thigh, just below the crotch, where the person's own was measured.
    "y" (where the words go) and "segs" ([(p0, p1)], or None: across the whole sketch at y)
    are in the front view's coordinates. V: the front view (views(G)["front"]) when the
    caller has it already."""
    from drafting import GARMENT_BLOCK, hline_inside
    body = getattr(G, "body", None) or {}
    block = GARMENT_BLOCK.get(BLOCK_OF.get(G.key, G.key))
    by = {pc.name: pc for pc in G.pieces}
    fr = by.get("FRONT") or by.get("TOP FRONT")
    bk = by.get("BACK") or by.get("TOP BACK")
    if fr is not None and "inseam" in fr.edges:
        fr = bk = None                                  # trousers: no top
    out = []

    def judge(what, y, ease, ref, segs=None):
        r = ease / ref
        word, colour = next((w_, c_) for lim, w_, c_ in EASE_STEPS if r < lim)
        out.append(dict(what=what, y=y, ease=ease, word=word, colour=colour, segs=segs,
                        step=[s_[1] for s_ in EASE_STEPS].index(word)))
    if body and fr is not None and bk is not None:
        _top_bands(G, block, body, fr, bk, judge)
    # the upper arm, across each sleeve a little below the underarm (_sleeve's mark)
    circ = _sleeve_circ(G) if body.get("bicep") and fr is not None else None
    if circ:
        room = float((getattr(G, "adjust", None) or {}).get("bicep_room", 0.0))
        ref = _sleeve_circ(G, drafted=True) - (body["bicep"] + room)
        V = V if V is not None else _view(G, False)
        segs = [(np.asarray(q[0], float), np.asarray(q[1], float)) for kind, q, st in V
                if kind == "mark" and st == "upper arm"]
        if ref > 5.0 and segs:
            judge("upper arm", float(np.mean([p[1] for s in segs for p in s])), circ - body["bicep"], ref, segs)
    # trousers: the seat
    seat = (getattr(G, "ease_ref", None) or {}).get("seat")
    bf = next((pc for pc in G.pieces if "inseam" in pc.edges and "crotch" in pc.edges), None)
    bb = next((pc for pc in G.pieces if "inseam" in pc.edges and "seat seam" in pc.edges), None)
    if seat and body.get("seat") and bf is not None and bb is not None:
        y = seat["y"]
        s0 = lambda pc: getattr(pc, "seam0", pc.seam)
        now = 2 * (_width_at(bf.seam, y) + _width_at(bb.seam, y))
        drafted = 2 * (_width_at(s0(bf), y) + _width_at(s0(bb), y))
        fin = next((v for lab, v in getattr(G, "drafted", G.finished) if lab in ("seat", "pants seat", "hip")), None)
        h = _Half(bf)
        w = max((b for a, b in hline_inside(h.poly, y + 0.013, 0.0, 1e5)), default=0.0)
        # a set (the pajamas): the trousers are drawn under the top (_view)
        top = next((pc for pc in G.pieces if "inseam" not in pc.edges and _has(pc, "hem")
                    and pc.name in ("FRONT", "TOP FRONT", "FRONT AND BACK")), None)
        dy = (max(p[1] for p in _Half(top).poly) + 90.0 - min(p[1] for p in h.poly)) if top is not None else 0.0
        if w > 0:
            judge("seat", y + dy, now + ((fin - drafted) if fin else 0.0) - body["seat"], seat["ease"],
                  [(P(-w, y + dy), P(w, y + dy))])
        # the thigh, where it is measured (drafting.check_legs): across each leg just below the crotch
        th = G.ease_ref.get("thigh")
        if th and body.get("thigh"):
            y = th["y"]
            span = lambda poly: max(hline_inside(poly, y + 0.013, -1e5, 1e5), key=lambda ab: ab[1] - ab[0], default=(0.0, 0.0))
            a, b = span(h.poly)
            now = sum(float(np.ptp(span(pc.seam))) for pc in (bf, bb))
            if b > a:
                judge("thigh", y + dy, now - body["thigh"], th["ease"], [(P(a, y + dy), P(b, y + dy)), (P(-b, y + dy), P(-a, y + dy))])
    # the chest, waist and hip across the body only (the sleeves have their own band)
    if any(b["segs"] is None for b in out):
        V = V if V is not None else _view(G, False)
        for b in out:
            xs = [ab[1] for kind, q, st in V if kind == "fill" and st == "body"
                  for ab in hline_inside(q, b["y"] + 0.013, 0.0, 1e5)]
            if b["segs"] is None and xs:
                b["segs"] = [(P(-max(xs), b["y"]), P(max(xs), b["y"]))]
    return out


def _top_bands(G, block, body, fr, bk, judge):
    """ease_bands() at the chest, waist and hip of a top (GARMENT_BLOCK ease). A body of
    three pieces (the sport coat: front, side panel, back, drafted at the same heights) is
    measured across all three: the front and back from their centre lines, the panel whole."""
    from drafting import hip_depth
    sp = next((pc for pc in G.pieces if pc.name == "SIDE PANEL"), None)
    three = sp is not None and "panel seam" in fr.edges and "panel seam" in bk.edges
    if not (block and (three or ("side" in fr.edges and "side" in bk.edges))):
        return

    def side_top(pc):
        if three:                                       # the underarm: the panel's armhole bottom
            return float(np.array(max(sp.edge_runs("armhole"), key=len))[:, 1].max())
        return float(np.array(max(pc.edge_runs("side"), key=len))[:, 1].min())

    def notch_a(pc):
        # the waist notch: A, or H where a three-piece back meets its side panel
        return next((float(p[1]) for p, l_, _ in pc.notches if l_ == "A"),
                    next((float(p[1]) for p, l_, _ in pc.notches if l_ == "H"), None) if three else None)
    chest = body.get("bust", body.get("chest")) if G.key in ("blouse", "dress", "muslin_bodice", "womens_shirt") \
        else body.get("chest")
    levels = [("chest", side_top(fr) + 15, side_top(bk) + 15, chest, block.get("ease"))]
    if notch_a(fr) is not None and notch_a(bk) is not None:
        levels.append(("waist", notch_a(fr), notch_a(bk), body.get("waist_body"),
                       max(block.get("waist_ease", 0), 60.0)))
        if (block.get("hip_ease") and body.get("waist_hip") or block.get("hip_min")) and body.get("seat"):
            down = hip_depth(body)
            levels.append(("hip", notch_a(fr) + down, notch_a(bk) + down, body["seat"], block.get("hip_ease") or "drafted"))
    # the pieces' raw width overstates the garment where a back pleat, a button extension or
    # a dart drawn inside the piece (the sport coat's) adds cloth: the builder's finished
    # measurement is the truth as drafted, and the geometry gives what changed since (a
    # pulled seam). A level the builder gives no finished value for takes the chest's offset.
    s0 = lambda pc: getattr(pc, "seam0", pc.seam)
    panel = (lambda seam_of, y: _width_at(seam_of(sp), y)) if three else (lambda seam_of, y: 0.0)
    circ_now = lambda yf_, yb_: 2 * (_across(fr.seam, yf_) + _across(bk.seam, yb_) + panel(lambda pc: pc.seam, yf_))
    circ_drafted = lambda yf_, yb_: 2 * (_across(s0(fr), yf_) + _across(s0(bk), yb_) + panel(s0, yf_))
    fin = dict(getattr(G, "drafted", G.finished))
    keys = {"chest": ("chest", "top chest", "bust"), "waist": ("waist",), "hip": ("hip",)}
    if any("inseam" in pc.edges for pc in G.pieces):
        keys = {"chest": keys["chest"], "hip": ("top hip",)}                 # a set: its waist and seat are the trousers'
    given = {what: next((fin[k] for k in ks if k in fin), None) for what, ks in keys.items()}
    offset = (given["chest"] - circ_drafted(levels[0][1], levels[0][2])) if given.get("chest") else 0.0
    for what, yf, yb, b, ref in levels:
        if not b or not ref or not (_across(fr.seam, yf) > 0 and _across(bk.seam, yb) > 0):
            continue                                    # (a top that ends above the hip)
        if given.get(what):
            circ = given[what] + circ_now(yf, yb) - circ_drafted(yf, yb)
        else:
            circ = circ_now(yf, yb) + offset
        if ref == "drafted":                            # a top that is not drafted from the hips: what it has there as drafted
            ref = max(20.0, (given.get(what) or circ_drafted(yf, yb) + offset) - b)
        if circ > 0:
            judge(what, yf, circ - b, ref)
    skirt = next((pc for pc in G.pieces if pc.name == "SKIRT FRONT"), None)
    if skirt is not None and body.get("waist_body") and body.get("seat"):      # cut at the waist: the finished numbers are measured on the pieces
        import waist_seam
        now, y = dict(G.finished), min(p[1] for p in _edge_pts(skirt, "waist") if abs(p[0]) < 1.0)
        judge("waist", y, now["waist"] - body["waist_body"], waist_seam.EASE)
        judge("hip", y + hip_depth(body), now["hip"] - body["seat"], max(20.0, fin["hip"] - body["seat"]))


def draw(ax, shapes, x, y, w, h, ink="black", fills=None, lw=1.0, bands=None):
    """Draw shapes (one view) into the box x, y, w, h of a matplotlib axes whose y runs down
    (the pattern pages, render_png), scaled to fit and centred. The one drawing routine of
    the sketch on paper: the booklet picture, the PDF cover and the app's cards use it.
    bands: ease_bands() of this (front) view, drawn over it in their colours.
    Returns the scale (drawing units per mm)."""
    import matplotlib.pyplot as plt
    fills = fills or FILL
    x0, y0, x1, y1 = extent(shapes)
    k = min(w / max(x1 - x0, 1e-6), h / max(y1 - y0, 1e-6))
    ox = x + (w - (x1 - x0) * k) / 2 - x0 * k
    oy = y + (h - (y1 - y0) * k) / 2 - y0 * k
    for kind, q, st in shapes:
        if kind == "mark":
            continue
        a = np.asarray(q, float) * k + [ox, oy]
        if kind == "fill":
            ax.add_patch(plt.Polygon(a, closed=True, facecolor=fills.get(st, "#ffffff"), edgecolor="none"))
        elif kind == "dot":
            ax.add_patch(plt.Circle(a[0], st * k, fill=False, edgecolor=ink, lw=0.8 * lw))
        else:
            ax.plot(a[:, 0], a[:, 1], color=ink, lw=(1.2 if kind == "line" else 0.8) * lw,
                    ls="-" if kind == "line" else (0, (4, 3)), solid_capstyle="round")
    for b in bands or ():
        for p0, p1 in b["segs"] or [((x0, b["y"]), (x1, b["y"]))]:
            ax.plot([p0[0] * k + ox, p1[0] * k + ox], [p0[1] * k + oy, p1[1] * k + oy], color=b["colour"],
                    lw=3.2 * lw, alpha=0.85, solid_capstyle="butt")
    return k


def draw_views(ax, V, x, y, w, h, gap=0.08, titles=False, ink="black", fills=None, lw=1.0, which=("front", "back"),
               bands=None):
    """The views side by side in one box (same scale for both), optional FRONT / BACK titles;
    bands (ease_bands()) over the front view."""
    ext = [extent(V[v]) for v in which]
    tw = sum(e[2] - e[0] for e in ext)
    th = max(e[3] - e[1] for e in ext)
    room_h = h * (0.88 if titles else 1.0)
    k = min(w * (1 - gap * (len(which) - 1)) / max(tw, 1e-6), room_h / max(th, 1e-6))
    cx = x + (w - (tw * k + gap * w * (len(which) - 1))) / 2
    top = y + (h - room_h)
    for v, e in zip(which, ext):
        vw = (e[2] - e[0]) * k
        draw(ax, V[v], cx, top, vw, room_h, ink=ink, fills=fills, lw=lw, bands=bands if v == "front" else None)
        if titles:
            ax.text(cx + vw / 2, y, v.upper(), ha="center", va="top", fontsize=7, color=ink)
        cx += vw + gap * w
    return k


def sketch_png(G, path, px=(640, 400), which=("front", "back"), titles=True, ink="black", fills=None,
               bg="#ffffff", lw=1.0, bands=False):
    """A picture of the sketch: the booklet's (both views, with the ease bands: bands=True)
    or an app card's (front only, transparent: bg None). Returns the bands drawn."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    V = views(G)
    B = []
    if bands:
        try:
            B = ease_bands(G, V["front"])
        except Exception:                       # the bands are a nicety: never lose the sketch
            B = []
    fig = plt.figure(figsize=(px[0] / 100, px[1] / 100), dpi=100)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, px[0])
    ax.set_ylim(px[1], 0)
    ax.axis("off")
    draw_views(ax, V, 0.04 * px[0], 0.05 * px[1], 0.92 * px[0], 0.90 * px[1], titles=titles,
               ink=ink, fills=fills, lw=lw, which=which, bands=B)
    if bg:
        fig.patch.set_facecolor(bg)
    fig.savefig(path, transparent=bg is None, facecolor=bg if bg else "none")
    plt.close(fig)
    return B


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

    # the weak spots of the first sketch (IMPROVEMENTS.md, 9, last bullet)
    from matplotlib.path import Path as MPath

    def covered(shapes, p, style=None):
        return any(MPath(np.asarray(q)).contains_point(p) for k, q, st in shapes
                   if k == "fill" and (style is None or st == style))
    gaps, flapped = [], {}
    for g in BUILDERS:
        G = W.build_garment(g, raw, m)
        by = {pc.name: pc for pc in G.pieces}
        fr = by.get("FRONT") or by.get("TOP FRONT")
        V = views(G)
        if fr is not None and ("SLEEVE" in by or "TOP SLEEVE" in by) and fr.edge_runs("armhole"):
            arm = _arm_chain([_Half(fr)])
            mid = point_at(arm, plen(arm) / 2)
            p = mid + 0.3 * ((arm[0] + arm[-1]) / 2 - mid)     # in the armhole's scoop
            if not covered(V["front"], p, "sleeve"):
                gaps.append(g)
        n_fl = [pc for pc in G.pieces if "FLAP" in pc.name and "STORM" not in pc.name]
        if n_fl:
            w = {round(pc.edge_len("top")) for pc in n_fl}
            got = [q for k, q, st in V["front"] if k == "fill" and st == "body" and
                   round(float(np.ptp(np.asarray(q)[:, 0]))) in w]
            flapped[g] = len(got)
    check(not gaps, "the sleeve fills the body's armhole: no gap between them (%s)" % (", ".join(gaps) or "all sleeved garments"))
    check(flapped and all(n >= 2 for n in flapped.values()),
          "pocket flaps are drawn filled, their pieces' width, on their mouths: %s" % flapped)
    G = W.build_garment("sport_coat", raw, m)
    by = {pc.name: pc for pc in G.pieces}
    V = views(G)
    fr, bk = by["FRONT"], by["BACK"]
    wide = lambda key: extent([s for s in V[key] if s[2] == "body"])[2]
    check(wide("front") > max(p[0] for p in fr.seam) + 30 and wide("back") > max(p[0] for p in bk.seam) + 20,
          "sport coat: each view has its part of the side panel (front view %.0f mm a side, front piece %.0f; "
          "back %.0f, back piece %.0f)" % (wide("front"), max(p[0] for p in fr.seam), wide("back"), max(p[0] for p in bk.seam)))
    roll = next(pts for pts, st in fr.lines if st == "roll")
    r0, r1 = np.asarray(roll[0], float), np.asarray(roll[-1], float)
    rl = np.hypot(*(r1 - r0))
    lap = max((max(abs(_side(p, r0, r1)) / rl for p in q) for k, q, st in V["front"] if k == "fill" and st == "body"
               and min(p[0] for p in q) >= 0 and all(_side(p, r0, r1) * _side(fr.seam[0], r0, r1) >= -rl * 0.5 for p in q)
               and max(p[1] for p in q) < r1[1] + 1), default=0)
    check(70 < lap < 110, "sport coat: the lapel is folded back over the roll line, %.0f mm wide (drafted 88)" % lap)
    half = [q for k, q, st in V["back"] if k == "fill" and st == "body" and min(p[0] for p in q) >= 0]
    on_cb = [p[1] for q in half[:1] for p in q if abs(p[0]) < 0.05]
    ys = [p[1] for p in bk.seam]
    check(on_cb and max(on_cb) - min(on_cb) > 0.9 * (max(ys) - min(ys)),
          "sport coat: the shaped centre back seam is drawn straight, the halves meet from neck to hem")
    sl = [q for k, q, st in V["front"] if k == "fill" and st == "sleeve"]
    hw = (by["TOP SLEEVE"].edge_len("hem") + by["UNDER SLEEVE"].edge_len("hem")) / 2
    got = np.hypot(*(np.asarray(sl[0][-1]) - sl[0][-2])) if sl else 0
    check(abs(got - hw) < 2 and sum(1 for s in V["back"] if s[0] == "dot") >= 2 * len(by["TOP SLEEVE"].buttons),
          "two-piece sleeve: as wide at the hem as both pieces (%.0f mm folded), back seam and vent buttons "
          "seen from the back" % got)
    G = W.build_garment("winter_coat", raw, m)
    V = views(G)
    hps_y = min(p[1] for p in _edge_pts(next(pc for pc in G.pieces if pc.name == "FRONT"), "neck"))
    up = {k: hps_y - extent(V[k])[1] for k in V}
    check(all(u > 250 for u in up.values()) and covered(V["front"], P(0, hps_y - 150), "collar"),
          "hood: up, %.0f / %.0f mm above the neck front / back, the face opening seen from the front" % (
              up["front"], up["back"]))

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
    # the upper arm and the seat (2026-11-28): every sleeved garment has an upper-arm band
    # across its sleeves, every pair of trousers a seat band, and no band measures nothing
    from matplotlib.path import Path as MPath
    miss, odd, n_arm, n_seat = [], [], 0, 0
    for g in BUILDERS:
        G = W.build_garment(g, raw, m)
        V = views(G)["front"]
        B = {b["what"]: b for b in ease_bands(G, V)}
        sleeved = any(pc.name in ("SLEEVE", "TOP SLEEVE") for pc in G.pieces)
        trousers = any("inseam" in pc.edges for pc in G.pieces)
        if sleeved != ("upper arm" in B) or trousers != ("seat" in B):
            miss.append(g)
        odd += ["%s %s %+.0f" % (g, w_, b["ease"]) for w_, b in B.items() if not -60 < b["ease"] < 700 or not b["segs"]]
        if "upper arm" in B:
            n_arm += 1
            sl = [q for k, q, st in V if k == "fill" and st == "sleeve"]
            mids = [(np.asarray(a) + np.asarray(b)) / 2 for a, b in B["upper arm"]["segs"]]
            if not all(any(MPath(np.asarray(q)).contains_point(p_) for q in sl) for p_ in mids):
                odd.append("%s upper arm band off its sleeve" % g)
        n_seat += "seat" in B
    check(not miss and not odd and n_arm >= 12 and n_seat >= 5,
          "upper-arm bands across the sleeves of %d garments and seat bands on %d trousers, none measuring "
          "nothing (missing: %s; odd: %s)" % (n_arm, n_seat, miss, odd[:4]))
    seat_ = {st: next(b["step"] for b in ease_bands(W.build_garment("pants", raw, m, style=st)) if b["what"] == "seat")
             for st in ("slim", "relaxed")}
    check(seat_["slim"] < seat_["relaxed"], "the trousers' seat band: slim is tighter than relaxed (%s)" % seat_)
    arm_ = lambda cfg: next(b for b in ease_bands(W.build_garment("tee", cfg, m)) if b["what"] == "upper arm")
    rb = copy.deepcopy(raw)
    rb["adjust"] = dict(rb.get("adjust") or {}, bicep_room=30.0)
    sl_ = next(pc for pc in W.build_garment("tee", raw, m).pieces if pc.name == "SLEEVE")
    ua_ = min(sl_.edge_runs("underarm front")[0], key=lambda p_: p_[1])
    ru = copy.deepcopy(raw)
    design.store(ru, "tee", {}, [{"piece": "SLEEVE", "at": list(ua_), "d": [20.0 * np.sign(ua_[0]), 0], "r": 120}])
    a0, a1, a2 = arm_(raw), arm_(rb), arm_(ru)
    check(a0["word"] == "as drafted" and a1["ease"] > a0["ease"] + 25 and a1["step"] > a0["step"]
          and a2["ease"] > a0["ease"] + 12,
          "the T-shirt's upper arm: as drafted (%+.0f mm); 30 mm more room in the upper arm shows %+.0f mm, %s; an "
          "underarm seam pulled 20 mm out shows %+.0f mm" % (a0["ease"], a1["ease"], a1["word"], a2["ease"]))
    bl = {b["what"] for b in ease_bands(W.build_garment("blouse", raw, m))}
    check("waist" in bl and "hip" not in bl,
          "the blouse (ends above the hip on this body) has a waist band and no hip band (%s)" % sorted(bl))
    # the sport coat's three-piece body (2026-12-12), and a builder's own finished waist: a
    # dart drawn inside a piece or a bust measured below the band's chest line no longer
    # throws the waist band off
    off, n_w = [], 0
    for g in BUILDERS:
        G = W.build_garment(g, raw, m)
        B = {b["what"]: b["ease"] for b in ease_bands(G)}
        fw = dict(G.finished).get("waist")
        if "waist" in B and fw and not any("inseam" in pc.edges for pc in G.pieces):
            n_w += 1
            if abs(B["waist"] - (fw - m["waist_body"])) > 2:
                off.append("%s %+.0f vs %+.0f" % (g, B["waist"], fw - m["waist_body"]))
    check(n_w >= 5 and not off, "the waist band of the %d tops that give a finished waist is that waist less the "
          "body's, within 2 mm (%s)" % (n_w, off))
    Gc = W.build_garment("sport_coat", raw, m)
    a_ = next(p_ for pc in Gc.pieces if pc.name == "FRONT" for p_, l_, _ in pc.notches if l_ == "A")
    rc = copy.deepcopy(raw)
    design.store(rc, "sport_coat", {}, [{"piece": "FRONT", "at": [float(a_[0]), float(a_[1])], "d": [30, 0], "r": 150}],
                 link=False)
    c0 = {b["what"]: b["ease"] for b in ease_bands(Gc)}
    c1 = {b["what"]: b["ease"] for b in ease_bands(W.build_garment("sport_coat", rc, m))}
    check({"chest", "waist"} <= set(c0) and abs(c1.get("waist", 0) - c0.get("waist", 0) - 60) < 3
          and abs(c1.get("chest", 0) - c0.get("chest", 0)) < 1,
          "the sport coat (front, side panel, back) has chest and waist bands (%+.0f, %+.0f mm); its panel seam "
          "pulled 30 mm out at the waist adds %+.0f mm there" % (c0.get("chest", 0), c0.get("waist", 0),
                                                              c1.get("waist", 0) - c0.get("waist", 0)))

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
    mfile = sys.argv[3] if len(sys.argv) > 3 else W.default_measurements()
    raw, m = W.load_measurements(mfile)
    render_png(W.build_garment(key, raw, m), out)
    print(out)
