#!/usr/bin/env python3
"""
drape.py - the drafted pieces meshed, put round the dress form, sewn along the seam graph and
dropped (IMPROVEMENTS_3D.md, 3D-7, 3D-8, 3D-11: the first working slice of each).

  1. mesh     every shell piece is filled with triangles in its flat, drafted shape; both sides
              of a seam get the same number of points between the same match points
  2. place    front in front, back behind, sleeves round the arms, legs round the legs
  3. sew      the seams are drawn shut while the cloth keeps clear of the body
  4. hang     the seams become one line of cloth and gravity settles it

The cloth is position based dynamics with compliance (XPBD), one pass per small time step. Its
weight, stretch and stiffness come from FABRICS, our own round-number guesses, or from the
sewer's own swatch tests of the fabric chosen for the garment (cloth.py, 3D-12); so read the
picture for where cloth is tight or loose, not for exact percentages.

Every garment is draped in simple form: body, sleeves, legs, bands and cuffs, open fronts pinned at
the centre, darts sewn, trouser waistbands folded in half and closed, elastic casings gathered, collars standing or
folded over their roll line, a tailored lapel folded back, hoods worn up on a head. Not modelled yet (Drape.left_out
names them for each garment): pockets, facings, linings, storm flaps. Cloth rests on cloth only where one layer
is worn over another (Over).

    python tools\\drape.py tee muslin_pants            (writes out\\3d\\preview.html)
    python tools\\drape.py --selftest
"""
import argparse
import concurrent.futures
import copy
import json
import math
import multiprocessing
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
# the sample people: beside the tools in the .exe, one folder up in the source
MODELS = next((d for d in (os.path.join(HERE, "models"), os.path.join(PROJECT, "models")) if os.path.isdir(d)), HERE)

import numpy as np

import assemble3d
from body3d import Form

H = 17.0                        # mm between points of the cloth
SKIN = 2.5                      # mm the cloth's middle stays off the body
# weight g/m2; stretch stiffness N/m along and across the grain; bend: spring N/m
FABRICS = {"knit": dict(weight=170.0, along=260.0, across=110.0, bend=0.35),
           "rib": dict(weight=240.0, along=200.0, across=60.0, bend=0.5),
           "fleece": dict(weight=280.0, along=500.0, across=300.0, bend=1.5),
           "woven": dict(weight=150.0, along=3000.0, across=3000.0, bend=1.2),
           "shirting": dict(weight=120.0, along=3000.0, across=3000.0, bend=0.8),
           "twill": dict(weight=280.0, along=4000.0, across=4000.0, bend=3.0),
           "denim": dict(weight=380.0, along=5000.0, across=4500.0, bend=4.5),
           "coating": dict(weight=420.0, along=4500.0, across=4500.0, bend=6.0)}

# What is draped, and how each piece is placed. The rest follows from the draft itself: an open
# front or back is cut at its centre line and pinned there, a jacket's front also at the roll line
# (the lapel folds back), a casing at its fold, a dart to its tip. belt: an edge drawn in to a girth of the
# body and held at its height, by elastic or a ribbon; corner: the piece that fills the corner cut
# off a trouser front at the pocket; a waistband is folded in half, its part under the fly left out; over: the kinds of piece worn over the others
TOP = {"FRONT": "front", "BACK": "back", "SLEEVE": "sleeve"}
LEGS = {"FRONT": "leg front", "BACK": "leg back"}
_TROUSERS = dict(fabric="twill", pieces=dict(LEGS, **{"POCKET SIDE PIECE": "leg front", "WAISTBAND LEFT": "waistband",
                                                      "WAISTBAND RIGHT": "waistband"}), belt=("waist", "pant_waist"),
                 corner=("POCKET SIDE PIECE", "FRONT", "pocket opening"))
_COAT = dict(fabric="coating", pieces=TOP)
RECIPES = {
    "tee": dict(fabric="knit", pieces=dict(TOP, NECKBAND="band", **{"SLEEVE BAND": "band", "ARMHOLE BAND": "band"})),
    "sweatshirt": dict(fabric="fleece", pieces=dict(TOP, NECKBAND="band", **{"SLEEVE BAND": "band", "HEM BAND": "band"})),
    "hoodie": dict(fabric="fleece", pieces=dict(TOP, **{"SLEEVE BAND": "band", "HEM BAND": "band"})),
    "shirt": dict(fabric="shirting", pieces=dict(TOP, YOKE="back", CUFF="band")),
    "womens_shirt": dict(fabric="shirting", pieces=dict(TOP, CUFF="band", **{"SLEEVE BAND": "band"})),
    "blouse": dict(fabric="shirting", pieces=dict(TOP, CUFF="band", **{"SLEEVE BAND": "band"})),
    "dress": dict(fabric="woven", pieces=dict(TOP, CUFF="band", **{"SLEEVE BAND": "band", "SKIRT FRONT": "hung front", "SKIRT BACK": "hung back"})),
    "vest": dict(fabric="twill", pieces=TOP),
    "jacket": dict(fabric="twill", pieces=TOP),
    "summer_jacket": dict(fabric="woven", pieces=TOP),
    "work_coat": _COAT, "work_coat_hood": _COAT, "winter_coat": _COAT,
    "sport_coat": dict(fabric="twill", pieces={"FRONT": "front", "SIDE PANEL": "side", "BACK": "back", "TOP SLEEVE": "sleeve",
                                               "UNDER SLEEVE": "sleeve"}),
    "pants": _TROUSERS, "shorts": _TROUSERS,
    "jeans": dict(_TROUSERS, fabric="denim", pieces=dict(_TROUSERS["pieces"], **{"BACK YOKE": "leg back"})),
    "womens_pants": dict(fabric="woven", pieces=LEGS, belt=("casing", None)),
    "skirt": dict(fabric="woven", pieces={"FRONT AND BACK": "skirt"}, belt=("casing", None)),
    "pajamas": dict(fabric="shirting", pieces={"TOP FRONT": "front", "TOP BACK": "back", "SLEEVE": "sleeve", "CUFF": "band",
                                               "SLEEVE BAND": "band", "PANTS FRONT": "leg front", "PANTS BACK": "leg back"},
                    belt=("casing", None), over=("front", "back")),
    "muslin_top": dict(fabric="woven", pieces=TOP),
    "muslin_bodice": dict(fabric="woven", pieces=TOP),
    "muslin_pants": dict(fabric="woven", pieces=LEGS, belt=("waist", "pant_waist")),
}


# A collar in every recipe that has one: "stand" goes up round the neck, "collar" goes up to its roll line (a shirt's: its
# seam on the stand) and falls outside it, over the garment.
for _r in RECIPES.values():
    if any(k in ("front", "back") for k in _r["pieces"].values()):
        _r["pieces"] = dict(_r["pieces"], **{"COLLAR STAND": "stand", "STAND COLLAR": "stand", "COLLAR": "collar", "HOOD": "hood",
                                             "STORM FLAP": "flap", "FLAT COLLAR": "flat"})
COLLAR_THICK = 2.4e-3                                      # m from the middle of a collar's fall to the cloth below it
HOOD_CLOTH = dict(weight=2.0, bend=8.0, reach=1.6)      # double, or lined: two layers that hold each other up
FIRM_CLOTH = dict(weight=2.4, bend=12.0, reach=1.7)                   # two layers and interfacing, against one; stretch: 2


LEG_APART = 0.8e-3                                         # m from the middle to the cloth of either trouser leg


class DrapeError(RuntimeError):
    pass


class Stopped(Exception):
    """Raised by a drape's tick(): this garment is not wanted any more, a newer one is waiting."""


# ------------------------------------------------------------------ 1. mesh

class Panel:
    """One instance as a flat mesh: xy (drafted mm, y down), tri, and the vertex at each
    sampled arc of each edge run."""


def on_piece(inst, p, half="a"):
    """A drafted point where it lies on this copy of the piece."""
    p = np.asarray(p, float)
    if inst.mirrored:
        x = inst.outline[:, 0]
        return np.array([x.min() + x.max() - p[0], p[1]])
    if half == "b" and inst.whole:
        a, b = (np.asarray(q, float) for q in inst.piece.fold[0])
        return assemble3d._reflect([p], a, b)[0]
    return p


class Shape:
    """The part of a piece that is draped: its outline as a ring of stretches (edge, from arc, to
    arc), some of the edges made by cutting it (cut())."""

    def __init__(self, inst):
        self.inst = inst
        self.ring = [(r, 0.0, r.length) for r in assemble3d.runs_of(inst) if r.kind == "outline"]
        self.made = []

    def points(self):
        """(points round the ring, the stretch and the arc of each)"""
        P, K, S = [], [], []
        for k, (r, a, b) in enumerate(self.ring):
            lo, hi = min(a, b), max(a, b)
            s = [lo] + [float(c) for c in r.cum if lo + 1e-6 < c < hi - 1e-6] + [hi]
            for v in s if b >= a else s[::-1]:
                P.append(r.point_at(v))
                K.append(k)
                S.append(v)
        return np.array(P), K, S

    def area(self):
        return abs(assemble3d._area(self.points()[0]))

    def middle(self):
        P = self.points()[0]
        return (P.min(0) + P.max(0)) / 2

    def cut(self, name, path, keep):
        """Cut along path (points; its ends may stick out) and keep the 'big' or 'small' part, or
        the one that hangs 'low'. Returns the new edge, or None when the path misses the piece."""
        P, K, S = self.points()
        Q = np.asarray(path, float)
        A, B = P, np.roll(P, -1, axis=0)
        hits, u0 = [], 0.0
        for q0, q1 in zip(Q, Q[1:]):
            d, e = q1 - q0, B - A
            L = float(np.hypot(*d))
            den = d[0] * e[:, 1] - d[1] * e[:, 0]
            w = A - q0
            with np.errstate(divide="ignore", invalid="ignore"):
                t = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / den
                v = (w[:, 0] * d[1] - w[:, 1] * d[0]) / den
            tol = 1.0 / max(L, 1e-9)
            for i in np.where((np.abs(den) > 1e-9) & (t > -tol) & (t < 1 + tol) & (v > -1e-6) & (v < 1 + 1e-6))[0]:
                if K[i] != K[(i + 1) % len(K)] and np.hypot(*e[i]) < 1e-6:
                    continue                                  # the point two stretches share
                hits.append((u0 + float(np.clip(t[i], 0, 1)) * L, int(i), float(np.clip(v[i], 0, 1))))
            u0 += L
        hits.sort()
        if len(hits) < 2 or hits[-1][0] - hits[0][0] < 1.0:
            return None
        cum = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
        if keep == "small" and len(hits) > 2:                 # (a pocket's edge that runs along the side seam crosses it more than once: its main stretch)
            hits = max(zip(hits, hits[1:]), key=lambda h: h[1][0] - h[0][0])
        (ua, ia, va), (ub, ib, vb) = hits[0], hits[-1]
        at = lambda u: np.array([np.interp(u, cum, Q[:, c]) for c in (0, 1)])
        pts = [at(ua)] + [Q[k] for k in range(1, len(Q) - 1) if ua + 0.5 < cum[k] < ub - 0.5] + [at(ub)]
        edge = assemble3d.EdgeRun(self.inst, 1000 + len(self.made), name, [], pts, ["a"], kind="cut")

        def place(i, v):                                      # (stretch, arc) of a hit
            k, s0 = K[i], S[i]
            j = (i + 1) % len(K)
            s1 = S[j] if K[j] == k else self.ring[k][2]
            return k, s0 + v * (s1 - s0)

        def between(x, y):                                    # the ring from x forward to y
            (kx, sx), (ky, sy) = x, y
            fwd = lambda k, s: s if self.ring[k][2] >= self.ring[k][1] else -s
            if kx == ky and fwd(kx, sy) >= fwd(kx, sx):
                return [(self.ring[kx][0], sx, sy)]
            out = [(self.ring[kx][0], sx, self.ring[kx][2])]
            k = (kx + 1) % len(self.ring)
            while k != ky:
                out.append(self.ring[k])
                k = (k + 1) % len(self.ring)
            return out + [(self.ring[ky][0], self.ring[ky][1], sy)]
        X, Y = place(ia, va), place(ib, vb)
        some = lambda ring: [(r, a, b) for r, a, b in ring if abs(b - a) > 1e-3]
        parts = []
        for ring in (some(between(Y, X)) + [(edge, 0.0, edge.length)], some(between(X, Y)) + [(edge, edge.length, 0.0)]):
            s = Shape.__new__(Shape)
            s.inst, s.ring, s.made = self.inst, ring, self.made
            parts.append(s)
        want = {"zip edge": lambda s: any(r.name == "zip edge" for r, _, _ in s.ring), "big": lambda s: s.area(), "small": lambda s: -s.area(), "low": lambda s: s.middle()[1]}[keep]
        self.ring = max(parts, key=want).ring
        self.made.append(edge)
        return edge

    def has(self, run, arcs):
        arcs = np.asarray(arcs, float)
        ok = np.zeros(len(arcs), bool)
        for r, a, b in self.ring:
            if r is run:
                ok |= (arcs > min(a, b) - 0.5) & (arcs < max(a, b) + 0.5)
        return ok

    def ends(self, run):
        """Arcs where a cut ends this edge."""
        return [s for r, a, b in self.ring if r is run for s in (a, b) if 0.5 < s < run.length - 0.5]


def seam_pairs(g, shapes):
    """Seams between the draped pieces: [(run A, arcs A, run B, arcs B)], the same number of
    points on both sides between the same match points, and only where both are there."""
    out = []
    for s in g.seams:
        A, B = s.sides
        sa, sb = shapes.get(id(A.run.inst)), shapes.get(id(B.run.inst))
        if sa is None or sb is None:
            continue
        pu, pv = [p[0] for p in s.points], [p[1] for p in s.points]
        marks = [(0.0, 0.0)]
        for (a0, b0), (a1, b1) in zip(s.points, s.points[1:]):
            n = max(1, int(round(max(a1 - a0, b1 - b0) / H)))
            marks += [(a0 + (a1 - a0) * k / n, b0 + (b1 - b0) * k / n) for k in range(1, n + 1)]
        for arc in sa.ends(A.run):                            # where a cut crosses this seam
            u = (arc - A.a) * A.sign
            if 0 < u < A.length:
                marks.append((u, float(np.interp(u, pu, pv))))
        for arc in sb.ends(B.run):
            v = (arc - B.a) * B.sign
            if 0 < v < B.length:
                marks.append((float(np.interp(v, pv, pu)), v))
        marks.sort()
        ua, ub = np.array([A.arc(u) for u, _ in marks]), np.array([B.arc(v) for _, v in marks])
        ok = sa.has(A.run, ua) & sb.has(B.run, ub)
        if ok.sum() > 1:
            out.append((A.run, ua[ok], B.run, ub[ok]))
    return out


def mesh_panel(shape, arcs, creases=()):
    """arcs: {run: [arc, ...]} the seam points that must be vertices. creases: lines inside the piece it is folded
    on; the mesh gets a row of points along them (pn.crease)."""
    from matplotlib.path import Path
    from matplotlib.tri import Triangulation
    inst = shape.inst
    pts, own, where = [], {}, []
    for k, (r, ra, rb) in enumerate(shape.ring):
        lo, hi = min(ra, rb), max(ra, rb)
        S = [lo, hi] + [s for s in arcs.get(id(r), []) if lo - 0.5 <= s <= hi + 0.5]
        d = np.diff(r.pts, axis=0)
        ang = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
        turn = np.abs((np.diff(ang) + 180) % 360 - 180)
        S += [float(r.cum[i + 1]) for i in np.where(turn > 20)[0] if lo < r.cum[i + 1] < hi]
        S = np.unique(np.round(np.clip(S, lo, hi), 6))
        full = [S[0]]
        for a, b in zip(S, S[1:]):
            n = max(1, int(round((b - a) / H)))
            full += list(a + (b - a) * np.arange(1, n + 1) / n)
        if rb < ra:
            full = full[::-1]
        ids = []
        for v in full:
            p = r.point_at(v)
            if not pts or np.hypot(*(pts[-1] - p)) >= 0.3 * H:
                pts.append(p)
                where.append((k, (v - ra) / (rb - ra)))
            ids.append(len(pts) - 1)
        own.setdefault(id(r), []).append((np.array(full), np.array(ids)))
    while len(pts) > 3 and np.hypot(*(pts[-1] - pts[0])) < 0.3 * H:      # the loop closes
        last = len(pts) - 1
        pts.pop()
        where.pop()
        for parts in own.values():
            for f, ids in parts:
                ids[ids == last] = 0
    for k, parts in own.items():
        f, ids = np.concatenate([p[0] for p in parts]), np.concatenate([p[1] for p in parts])
        o = np.argsort(f, kind="stable")
        own[k] = (f[o], ids[o])
    B = np.array(pts)
    nb = len(B)
    path = Path(np.vstack([B, B[:1]]))
    lo, hi = B.min(0), B.max(0)
    rows = []
    for k, y in enumerate(np.arange(lo[1] + H * 0.5, hi[1], H * math.sqrt(3) / 2)):
        x = np.arange(lo[0] + (H / 2 if k % 2 else 0.0), hi[0] + H, H)
        rows.append(np.c_[x, np.full(len(x), y)])
    Q = np.vstack(rows) if rows else np.zeros((0, 2))         # (a band narrower than one row: only its edges)
    Q = Q[path.contains_points(Q)] if len(Q) else Q
    E0, E1 = B, np.roll(B, -1, axis=0)
    d = E1 - E0
    L2 = np.maximum((d * d).sum(1), 1e-9)
    t = np.clip(((Q[:, None] - E0) * d).sum(2) / L2, 0, 1)
    gap = np.linalg.norm(E0 + t[..., None] * d - Q[:, None], axis=2).min(1)
    Q, L, near = Q[gap > 0.55 * H], np.zeros((0, 2)), np.zeros((0, 2))
    for line in creases:
        q = np.asarray(line, float)
        cum = np.r_[0.0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
        fine = np.linspace(0, cum[-1], int(cum[-1] / 2) + 2)  # (nothing close to the line itself: no triangle may cross it)
        near = np.vstack([near, np.c_[np.interp(fine, cum, q[:, 0]), np.interp(fine, cum, q[:, 1])]])
        s = np.linspace(0, cum[-1], max(2, int(round(cum[-1] / H)) + 1))
        q = np.c_[np.interp(s, cum, q[:, 0]), np.interp(s, cum, q[:, 1])]
        q = q[path.contains_points(q)]
        L = np.vstack([L, q[np.array([np.hypot(*(B - p).T).min() > 0.45 * H for p in q], bool)] if len(q) else q])
    if len(L):
        Q = Q[np.array([np.hypot(*(near - p).T).min() > 0.6 * H for p in Q], bool)]
    V = np.vstack([B, L, Q])
    T = Triangulation(V[:, 0], V[:, 1]).triangles
    c = V[T].mean(1)
    a, b = V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]
    area = 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
    ok = path.contains_points(c) & (np.abs(area) > 0.02 * H * H)
    T, area = T[ok], area[ok]
    T[area < 0] = T[area < 0][:, ::-1]
    pn = Panel()
    pn.inst, pn.shape, pn.xy, pn.tri, pn.own, pn.nb, pn.where, pn.fill = inst, shape, V, T, own, nb, where, None
    pn.crease = np.zeros(len(V), bool)
    pn.crease[nb:nb + len(L)] = True
    if len(L):                                                # and where it reaches the edge
        for line in creases:
            for p in (line[0], line[-1]):
                k = int(np.argmin(np.hypot(*(B - p).T)))
                pn.crease[k] |= np.hypot(*(B[k] - p)) < 0.8 * H
    pn.area = float(np.abs(area).sum())
    pn.outline_area = abs(assemble3d._area(B))
    pn.grain = np.asarray(inst.grain, float)
    return pn


def ids_at(pn, run, arcs):
    full, ids = pn.own[id(run)]
    k = np.clip(np.searchsorted(full, arcs), 1, len(full) - 1)
    k = np.where(np.abs(full[k - 1] - arcs) < np.abs(full[k] - arcs), k - 1, k)
    return ids[k]


def _lines(pc, *styles):
    return [np.asarray(pts, float) for pts, st in pc.lines if st in styles]


def _long(Q, by=80.0):
    """A path with its two ends drawn out, to be sure it crosses the edge."""
    Q = np.asarray(Q, float)
    a, b = Q[0] - Q[1], Q[-1] - Q[-2]
    return np.vstack([Q[0] + a / np.hypot(*a) * by, Q[1:-1], Q[-1] + b / np.hypot(*b) * by])


def centre_path(pc):
    """Where an open front (or a back with a vent) is cut: its centre line, on a jacket the roll
    line down to it. None when its edge is the centre line already."""
    cf = _lines(pc, "cf")
    if not cf or "cf" in pc.edges or min(p[0] for p in pc.seam) > cf[0][:, 0].min() - 2.0:
        return None
    c = _long(cf[0]) if "cb" not in pc.edges else np.vstack([cf[0][0], _long(cf[0])[-1]])
    roll = [q for q in _lines(pc, "roll") if len(q) == 2]
    if roll and "cb" not in pc.edges:
        a, b = _long(roll[0])
        x = c[0][0]
        t = (x - a[0]) / (b[0] - a[0])
        if "lapel" in pc.edges:                               # the lapel stays, and is folded back over the roll line (Lapel)
            on = a + t * (b - a)                              # (its narrow lower end, which would stick out, is left off)
            return np.array([on + 200.0 * np.array([np.sign(min(p[0] for p in pc.seam) - on[0]), 0.7]), on, c[-1]])
        return np.array([a, a + t * (b - a), c[-1]])
    return c


def dart_paths(pc):
    """[mouth, tip, mouth] of every dart drawn on the piece. A tip that lies outside (the jeans'
    yoke takes the top of a longer dart) is drawn back inside."""
    out = []
    for q in _lines(pc, "dart"):
        if len(q) != 3:
            continue                                          # (two points: a pleat)
        import design
        mid, tip = (q[0] + q[2]) / 2, q[1].copy()
        L = np.hypot(*(tip - mid))
        while design._signed_clear(pc.seam, [tip])[0] < 8.0 and np.hypot(*(tip - mid)) > 0.3 * L:
            tip = tip + (mid - tip) / np.hypot(*(mid - tip)) * 4.0
        out.append(np.array([q[0], tip, q[2]]))
    return out


# ------------------------------------------------------------------ 2. place

def _ring(theta, a, d, n=2.3):
    c, s = np.cos(theta), np.sin(theta)
    return a * np.sign(c) * np.abs(c) ** (2 / n), d * np.sign(s) * np.abs(s) ** (2 / n)


def _round(t, a, d, n=2.3):
    """t from 0 (the side) to 1 (centre front) as a share of the distance round a quarter of
    the oval, so the cloth starts evenly spread. Returns (x, z)."""
    q = np.linspace(0, math.pi / 2, 61)
    X, Z = _ring(q[None], np.asarray(a, float)[:, None], np.asarray(d, float)[:, None], n)
    s = np.concatenate([np.zeros((len(X), 1)), np.cumsum(np.hypot(np.diff(X), np.diff(Z)), axis=1)], axis=1)
    want = np.clip(t, 0, 1) * s[:, -1]
    k = np.clip((s < want[:, None]).sum(1), 1, 60)
    r = np.arange(len(X))
    f = (want - s[r, k - 1]) / np.maximum(s[r, k] - s[r, k - 1], 1e-9)
    return X[r, k - 1] + f * (X[r, k] - X[r, k - 1]), Z[r, k - 1] + f * (Z[r, k] - Z[r, k - 1])


def _smooth(x, lo, hi):
    t = np.clip((x - lo) / (hi - lo), 0, 1)
    return t * t * (3 - 2 * t)


def _edge_x(pns, y, names):
    """Drafted x of the named edges at heights y, over the pieces drafted together (of a piece cut
    on the fold: how far from it)."""
    P = [np.asarray(q, float) for p in pns for e in names if e in p.inst.piece.edges for q in p.inst.piece.edge_runs(e)]
    if not P:
        raise DrapeError("%s has no %s" % (pns[0].inst.piece.name, " or ".join(names)))
    P = np.vstack(P)
    P = P[np.argsort(P[:, 1], kind="stable")]
    return np.interp(y, P[:, 1], P[:, 0])


def drafted_x(pn):
    """x of a panel's points where they were drafted (a mirrored copy turned back)."""
    x = pn.xy[:, 0]
    if pn.inst.mirrored:
        o = pn.inst.outline[:, 0]
        return o.min() + o.max() - x
    return x


def place_torso(y, t, width, form, sgn):
    """Points of the body's cloth: drafted height y, and t how far round it is from the centre front
    (0) over the side (0.5) to the centre back (1), on the side sgn. width: a quarter's cloth."""
    h = form.hps + 12.0 - y
    a, d, _, cz = form.torso.at(np.clip(h, form.crotch, form.shoulder - 30))
    top = _smooth(h, form.shoulder - 140, form.shoulder)
    a = np.maximum(a, 0.93 * width * 2 / math.pi) + 22
    d = d * (1 - 0.25 * top) + 28
    X, Z = _round(np.abs(1 - 2 * t), a, d)
    return np.c_[X * sgn, h, cz + np.where(t <= 0.5, Z, -Z)]


def place_sleeve(pn, group, form, right, front_sign):
    """Round the arm: the middle of the sleeve on top of the arm, the underarm seam below. The two
    halves of a two-piece sleeve share one drawing: the under sleeve runs on past the underarm.
    front_sign: the side of the drawing the front is on."""
    x, y = drafted_x(pn), pn.xy[:, 1]
    t = y - min(p.xy[:, 1].min() for p in group) + 6.0
    edge = np.zeros(len(x))                          # half the sleeve's width at each height
    if len(group) == 1:
        for names in ("underarm front", "underarm back"):
            edge = np.maximum(edge, np.abs(_edge_x(group, y, (names,))))
    else:
        for p in group:
            seams = [_edge_x([p], y, (e,)) for e in ("front seam", "back seam")]
            edge += np.abs(seams[0] - seams[1]) / 2
    th = x / edge * math.pi * 0.97
    r = np.maximum(edge / math.pi, np.maximum(*form.arm.at(t)[:2]) + 4) + 4
    out, z = r * np.cos(th), r * np.sin(th) * front_sign
    P = form.joint + np.outer(t, form.axis) + np.outer(out, form.out) + np.outer(z, [0, 0, 1.0])
    P[:, 0] *= right
    return P


LEG_UP = 6.0                                               # mm above the body's crotch that trousers are put on


def place_leg(pn, group, form, side, sgn, y_crotch, sag=0.0, high=1.0):
    """sag: how much lower than drafted the waist is put, which is `high` mm above the crotch."""
    x, y = drafted_x(pn), pn.xy[:, 1]
    rise = ("crotch", "cf", "seat seam")
    xs = _edge_x(group, y, ("side",))
    top = y <= y_crotch
    xi = np.where(top, _edge_x(group, y, rise), _edge_x(group, y, ("inseam",)))
    t = np.clip((x - xs) / np.where(np.abs(xi - xs) < 1, 1, xi - xs), 0, 1)
    h = form.crotch + LEG_UP + (y_crotch - y) * np.where(top, 1 - sag / high, 1.0)
    s = 1.0 if side == "front" else -1.0
    a, d, _, cz = form.torso.at(np.maximum(h, form.crotch))
    X, Z = _round(t, a + 22, d + 24)
    P = np.c_[X, h, cz + s * Z]
    a, d, cx, cz = form.leg.at(np.minimum(h, form.crotch))
    girth = np.abs(xi - xs)
    a = np.maximum(a, girth / math.pi) + 12
    X, Z = _ring(t * math.pi, a, np.maximum(d, girth / math.pi) + 14, 2.1)
    # a leg wider than the room between the shin and the middle hangs further out: flattened against the middle its hem stays creased
    out = np.maximum(0.0, a + 4.0 - (cx + 6)) * _smooth(form.crotch - h, 150.0, 350.0)
    Q = np.c_[np.maximum(X + cx + 6 + out, 3.0), h, cz + s * Z]
    w = _smooth(y, y_crotch - 90, y_crotch)[:, None] * _smooth(t, 0.2, 1.0)[:, None]
    w = np.where(top[:, None], w, 1.0)
    low = _smooth(y, y_crotch - 90, y_crotch)[:, None]
    P = P * (1 - np.maximum(w, low * 0.999 * (t[:, None] < 2))) + Q * np.maximum(w, low * 0.999)
    P[:, 0] *= sgn
    return P


def place_skirt(pn, form, side):
    x, y = pn.xy[:, 0], pn.xy[:, 1]
    w = _edge_x([pn], y, ("side",))
    h = form.waist - y
    a, d, _, cz = form.torso.at(np.maximum(h, form.crotch + 40))
    big = w * 2 / math.pi
    X, Z = _round(1 - np.abs(x) / w, np.maximum(a, big) + 20, np.maximum(d, big * 0.8) + 24)
    X = X * np.sign(x)
    return np.c_[X, h, cz + (Z if side == "front" else -Z)]


def place_hung(pn, form, side, sgn):
    """A skirt sewn to a bodice, in the bodice's drawing (waist_seam.py): it goes on where that ends. One cut as a part of a ring is put
    round the body along the ring."""
    x, y = drafted_x(pn), pn.xy[:, 1]
    ring = getattr(pn.inst.piece, "ring", None)
    if ring:
        mid, r, turn = ring
        far = np.hypot(x, y - mid)
        t = np.arctan2(np.abs(x), y - mid) / turn
        y, wide = mid + r + (far - r) * math.sqrt(max(0.2, 1 - (2 * turn / math.pi) ** 2)), far * turn
    else:
        wide = _edge_x([pn], y, ("side",))
        t = np.abs(x) / wide
    t = np.clip(t, 0.0, 1.0) * 0.5
    return place_torso(y, t if side == "front" else 1 - t, wide, form, sgn)


def place_band(k, panels, X, seams, form):
    """A band follows the edge it is sewn to, standing off it by its own width."""
    pn = panels[k]
    here, there = [], []
    for (ka, ia, kb, ib) in seams:
        for p, i, q, j in ((ka, ia, kb, ib), (kb, ib, ka, ia)):
            if p == k and q != k and X[q] is not None and "WAISTBAND" not in panels[q].inst.piece.name:
                here.append(pn.xy[i])
                there.append(X[q][j])
    if not here:
        raise DrapeError("%s is not sewn to anything placed" % pn.inst.piece.name)
    here, there = np.vstack(here), np.vstack(there)
    o = np.argsort(here[:, 0])
    here, there = here[o], there[o]
    base = np.stack([np.interp(pn.xy[:, 0], here[:, 0], there[:, c]) for c in range(3)], 1)
    off = np.abs(pn.xy[:, 1] - np.median(here[:, 1]))
    name = pn.inst.piece.name
    if "NECK" in name or "WAISTBAND" in name:
        way = np.array([0, 1.0, 0])
    elif there[:, 0].min() * there[:, 0].max() > 0 and "HEM" not in name:        # on a sleeve
        way = form.axis * [np.sign(there[:, 0].mean()), 1, 1]
    else:
        way = np.array([0, -1.0, 0])
    return base + off[:, None] * way


class Lapel:
    """A tailored front whose lapel is folded back over its roll line, and the collar that lies beside it."""

    def __init__(self, pc):
        q = next(q for q in _lines(pc, "roll") if len(q) == 2)
        self.a, self.b = (q[0], q[1]) if q[0][1] < q[1][1] else (q[1], q[0])       # from the neck down
        self.d = (self.b - self.a) / np.hypot(*(self.b - self.a))
        g = np.asarray(max(pc.edge_runs("gorge"), key=len), float)
        g = g if g[0][0] > g[-1][0] else g[::-1]              # from the neck to the notch
        self.g0, self.u = g[0], (g[-1] - g[0]) / np.hypot(*(g[-1] - g[0]))
        self.up = np.array([self.u[1], -self.u[0]])
        self.up *= -np.sign(self.up[1])                       # off the front, toward the shoulder
        s = np.linspace(0, float(np.hypot(*(g[-1] - g[0]))), 200)
        self.cross = float(s[np.argmin(np.abs(self.side(g[0] + s[:, None] * self.u)))])       # where the roll line leaves the gorge
        self.neck = float(sum(np.hypot(*np.diff(np.asarray(r, float), axis=0).T).sum() for r in pc.edge_runs("neck")))

    def side(self, q):
        """How far beyond the roll line drafted places are, on the lapel's side (mm)."""
        q = np.asarray(q, float) - self.a
        return q[..., 0] * self.d[1] - q[..., 1] * self.d[0] if self.d[1] < 0 else q[..., 1] * self.d[0] - q[..., 0] * self.d[1]

    def folded(self, q):
        """Drafted places, those beyond the roll line folded back onto the front: (places, which are folded)."""
        q = np.asarray(q, float)
        s = self.side(q)
        r = q - self.a
        along = (r @ self.d)[:, None] * self.d
        return np.where((s > 0)[:, None], self.a + 2 * along - r, q), s > 0


def stands(pc, lapel=None):
    """(neck edge, height a collar stands before it falls): functions of the drafted place x along it."""
    n = np.vstack([np.asarray(r, float) for r in pc.edge_runs("neck")])
    n = n[np.argsort(n[:, 0], kind="stable")]
    neck = lambda x: np.interp(x, n[:, 0], n[:, 1])
    line = [q for q in _lines(pc, "roll", "ref") if len(q) >= 2]
    if not line or pc.name == "COLLAR STAND":                 # a shirt's: folded at the seam
        return neck, lambda x: np.zeros(np.shape(x))
    q = line[0][np.argsort(line[0][:, 0])]
    high = lambda x: np.maximum(0.0, neck(x) - np.interp(x, q[:, 0], q[:, 1]))
    if lapel is None:
        return neck, high
    e = next(p[0] for p, l, _ in pc.notches if l == "E")      # the shoulder seam: from there it comes down to the lapel's roll line
    return neck, lambda x: np.interp(x, [0, e, e + lapel.neck + lapel.cross], [float(high(0.0)), 0.9 * float(high(0.0)), 0.0])


def place_collar(k, panels, X, seams, form, folds, lapel=None, front=None):
    """A collar round the neck, from the edge it is sewn on. folds: it falls outside its roll line. Sets pn.label:
    1 where it stands, 2 where it falls. lapel: a tailored coat's, whose gorge its front end is sewn to; front: where a
    drafted place of that front is on the body."""
    pn = panels[k]
    here, there = [], []
    for (ka, ia, kb, ib) in seams:
        for p, i, q, j in ((ka, ia, kb, ib), (kb, ib, ka, ia)):
            if p == k and q != k and X[q] is not None:
                here.append(pn.xy[i])
                there.append(X[q][j])
    if not here:
        raise DrapeError("%s is not sewn to anything placed" % pn.inst.piece.name)
    here, there = np.vstack(here), np.vstack(there)
    o = np.argsort(here[:, 0], kind="stable")
    here, there = here[o], there[o]
    x = pn.xy[:, 0]
    base = np.stack([np.interp(x, here[:, 0], there[:, c]) for c in range(3)], 1)
    xd = np.abs(drafted_x(pn))
    neck, high = stands(pn.inst.piece, lapel)
    v = np.maximum(0.0, neck(xd) - pn.xy[:, 1])               # above the neck edge
    r = high(xd) if folds else np.full(len(x), 1e9)
    if lapel is not None:
        e = next(p[0] for p, l, _ in pn.inst.piece.notches if l == "E")
    t = np.maximum(v - r, 0.0)
    cz = float(form.neck.at(form.hps)[3])
    out = np.c_[base[:, 0], np.zeros(len(x)), base[:, 2] - cz]
    out /= np.maximum(np.linalg.norm(out, axis=1), 1e-6)[:, None]
    up = np.array([0.0, 1.0, 0.0])
    if folds and not r.any():
        pn.crease = v < 1.0
    pn.label = np.where((t > 1.0) & ~pn.crease, 2, 1)
    P = base + np.minimum(v, r)[:, None] * up + np.where(t > 0, 5 + 0.55 * t, 0.0)[:, None] * out - 0.8 * t[:, None] * up
    if lapel is not None:                                     # beside the gorge it lies as it does on the table, folded over
        q = lapel.g0 + (xd - e - lapel.neck)[:, None] * lapel.u + v[:, None] * lapel.up
        q, over = lapel.folded(q)
        w = _smooth(xd, e + 0.6 * lapel.neck, e + lapel.neck + lapel.cross)[:, None]
        P = P * (1 - w) + (front(q) + np.where(over, 6.0, 0.0)[:, None] * out) * w
    return P


def _in_mesh(xy, tri, at):
    """Where places of a flat piece are in its mesh: (the three points of the triangle each lies in or next to, their shares, how far outside
    the farthest one is)."""
    a, b, c = (xy[tri[:, i]] for i in range(3))
    det = (b - a)[:, 0] * (c - a)[:, 1] - (b - a)[:, 1] * (c - a)[:, 0]
    T, U, far = np.zeros((len(at), 3), int), np.zeros((len(at), 3)), 0.0
    for k, p in enumerate(at):
        d = p - a
        v = (d[:, 0] * (c - a)[:, 1] - d[:, 1] * (c - a)[:, 0]) / det
        w = ((b - a)[:, 0] * d[:, 1] - (b - a)[:, 1] * d[:, 0]) / det
        u = np.clip(np.stack([1 - v - w, v, w], 1), 0.0, 1.0)
        u /= u.sum(1)[:, None]
        q = a * u[:, :1] + b * u[:, 1:2] + c * u[:, 2:]
        gap = np.hypot(*(q - p).T)
        i = int(np.argmin(gap))
        T[k], U[k], far = tri[i], u[i], max(far, float(gap[i]))
    return T, U, far


def place_flat(k, panels, X, seams, form, on):
    """A flat collar, where it was drafted: on the front before the shoulder seam, on the back behind it. on(points, side, "front" / "back"):
    where drafted places of those are on the body. Sets pn.label: 2, it lies over the garment."""
    pn = panels[k]
    there = [X[q][j] for ka, ia, kb, ib in seams for p, q, j in ((ka, kb, ib), (kb, ka, ia)) if p == k and q != k and X[q] is not None]
    if not there:
        raise DrapeError("%s is not sewn to anything placed" % pn.inst.piece.name)
    s = np.full(len(pn.xy), np.sign(np.vstack(there)[:, 0].mean()) or 1.0)
    laid = pn.inst.piece.flat["laid"]
    q = np.c_[drafted_x(pn), pn.xy[:, 1]]
    behind = laid.behind(q)
    w = _smooth(behind, -12.0, 12.0)[:, None]
    P = on(q, s, "front") * (1 - w) + on(np.array([laid.back(p) for p in q]), s, "back") * w
    d = np.array([max(0.0, laid.frame(p)[2]) for p in q])
    pn.label = np.where(d > 1.0, 2, 0)
    return P + np.minimum(d, 6.0)[:, None] * form.distance(P)[1]


def place_flap(k, panels, X, seams, form):
    """A storm flap from the front edge it is sewn to, lying over the other front."""
    pn = panels[k]
    here, there = [], []
    for (ka, ia, kb, ib) in seams:
        for p, i, q, j in ((ka, ia, kb, ib), (kb, ib, ka, ia)):
            if p == k and q != k and X[q] is not None:
                here.append(pn.xy[i])
                there.append(X[q])
                side = np.sign(X[q][:, 0].mean())
                there[-1] = X[q][j]
    if not here:
        raise DrapeError("%s is not sewn to anything placed" % pn.inst.piece.name)
    here, there = np.vstack(here), np.vstack(there)
    o = np.argsort(here[:, 1], kind="stable")
    base = np.stack([np.interp(pn.xy[:, 1], here[o, 1], there[o, c]) for c in range(3)], 1)
    d = np.abs(pn.xy[:, 0] - np.median(here[:, 0]))
    P = base - np.c_[side * d, np.zeros(len(d)), np.zeros(len(d))]
    pn.label = np.where(d > 1.0, 3, 1)                        # (3: under a collar's fall)
    pn.crease = d <= 1.0
    return P + np.minimum(d, 6.0)[:, None] * form.distance(P)[1]


def place_hood(k, panels, X, seams, form):
    """Half a hood, worn up: from the centre back round the back of the head and forward, over the crown, its neck
    edge on the neckline."""
    pn = panels[k]
    x, y = drafted_x(pn), pn.xy[:, 1]
    here, there = [], []
    for (ka, ia, kb, ib) in seams:
        for p, i, q, j in ((ka, ia, kb, ib), (kb, ib, ka, ia)):
            if p == k and q != k and X[q] is not None and "HOOD" not in panels[q].inst.piece.name:
                here.append(x[i])
                there.append(X[q][j])
    if not here:
        raise DrapeError("%s is not sewn to anything placed" % pn.inst.piece.name)
    here, there = np.concatenate(here), np.vstack(there)
    o = np.argsort(here, kind="stable")
    here, there = here[o], there[o]
    base = np.stack([np.interp(x, here, there[:, c]) for c in range(3)], 1)
    sgn = np.sign(there[:, 0].mean()) or 1.0
    R = 88.0
    cb = np.vstack([np.asarray(r, float) for r in pn.inst.piece.edge_runs("cb")])
    low, high = cb[cb[:, 1] > cb[:, 1].min() + 60], cb[cb[:, 1] < -0.6 * np.ptp(cb[:, 1])]
    low, high = low[np.argsort(low[:, 1])], high[np.argsort(high[:, 0])]
    s = np.maximum(0.0, x - np.interp(y, low[:, 1], low[:, 0]))               # round from the centre back
    d = np.maximum(0.0, y - np.interp(x, high[:, 0], high[:, 1]))             # down from the crown
    a, b = np.minimum(s / R, math.pi / 2), np.minimum(d / R, math.pi / 2)
    back = there[here <= here.min() + 25].mean(0)
    h = back[1] + np.where(d < R * math.pi / 2, -(y - d) - R * math.pi / 2 + R * np.cos(b), -y)
    z = back[2] - 25.0 + R - R * np.cos(a) + np.maximum(0.0, s - R * math.pi / 2)
    if getattr(form, "head", None) is not None:               # settled on the head, its edge at the hairline: a hood has
        c, r = form.head                                      # room for a hat, and what is too much falls behind
        top = float(h.max())
        h = back[1] + (h - back[1]) * min(1.0, (c[1] + r[1] + 12.0 - back[1]) / (top - back[1]))
        z -= max(0.0, float(z[h > c[1] + 0.5 * r[1]].max(initial=-1e9)) - (c[2] + 0.88 * r[2])) * _smooth(h, back[1], c[1])
    P = np.c_[sgn * R * np.sin(a) * np.sin(b), h, z]
    w = 1 - _smooth(-y, 0.0, 130.0)[:, None]
    if getattr(form, "head", None) is not None:               # its upper front corner is kept at the hairline
        c, r = form.head
        f = np.vstack([np.asarray(q, float) for q in pn.inst.piece.edge_runs("face")])
        top = f[np.argmin(f[:, 1])]
        i = int(np.argmin(np.hypot(x - top[0], y - top[1])))
        lift = math.radians(40.0)
        pn.pin = i, np.array([0.0, c[1] + r[1] * math.sin(lift) + 3.0, c[2] + r[2] * math.cos(lift) + 3.0])
    return P * (1 - w) + (base - np.c_[np.zeros(len(x)), np.minimum(y, 0.0) * 1.0, np.zeros(len(x))]) * w


# ------------------------------------------------------------------ 3, 4. the solver

def colour(pairs, n):
    """Constraints split into groups that share no point, so a group moves at once."""
    used, col = [0] * n, np.zeros(len(pairs), int)
    for k, ends in enumerate(pairs.tolist()):
        taken = 0
        for i in ends:
            taken |= used[i]
        c = (~taken & -~taken).bit_length() - 1
        for i in ends:
            used[i] |= 1 << c
        col[k] = c
    return [np.where(col == c)[0] for c in range(col.max() + 1)]


class Springs:
    """Distance constraints: rest lengths (m) and compliance (m/N; 0 = rigid). push: how much
    of its stiffness a spring keeps when squeezed: cloth buckles between the points of the mesh
    long before it resists, which is what lets it gather."""

    def __init__(self, pairs, rest, comp, w, push=1.0):
        self.pairs, self.push = pairs, push
        self.split = colour(pairs, len(w)) if len(pairs) else []
        self.set(rest, comp, w)

    def set(self, rest, comp, w):
        """New lengths, stiffness and weights for the same springs."""
        self.groups = [(self.pairs[g, 0], self.pairs[g, 1], rest[g], comp[g], w[self.pairs[g, 0]], w[self.pairs[g, 1]], g)
                       for g in self.split]

    def solve(self, X, dt2, rest_scale=None):
        for i, j, r, c, wi, wj, g in self.groups:
            d = X[i] - X[j]
            L = np.sqrt(np.einsum("ij,ij->i", d, d)) + 1e-9
            if rest_scale is not None:
                r = r * rest_scale
            if self.push < 1:
                c = np.where(L < r, c / self.push, c)
            f = ((r - L) / ((wi + wj + c / dt2) * L))[:, None] * d
            X[i] += wi[:, None] * f
            X[j] -= wj[:, None] * f


class Plates:
    """Bending of a cloth that was tested (cloth.py, 3D-12). Across every inner edge of the mesh, a point of the edge and a point between the two corners opposite
    it, which are one when the cloth lies flat, are drawn together; curved cloth holds them apart by 3/8 of H squared times its curvature. Added up
    over the three directions of the grid, that is a plate of rigidity G (N m) for springs of k = 6.158 G / H^2. The distance springs of an
    untested cloth cannot do this: a strip longer than 4 cm hangs down from the edge of a table however strong they are."""

    def __init__(self, quads, n):
        self.quads = quads                                    # the edge's ends, then the corners opposite it
        self.split = colour(quads, n) if len(quads) else []

    def set(self, where, rigid, w):
        """where: how far along the edge, and from one corner to the other, that point lies; rigid: N m of each."""
        u, v = where[:, 0], where[:, 1]
        share = np.stack([1 - u, u, v - 1, -v], 1)
        k = np.maximum(6.158 * rigid / (H * 1e-3) ** 2, 1e-9)
        self.groups = []
        for g in self.split:
            q, s = self.quads[g], share[g]
            wq = w[q]
            self.groups.append((q, s, wq * s, (wq * s * s).sum(1), 1.0 / k[g]))

    def solve(self, X, dt2, gain=1.0):
        for q, s, ws, total, comp in self.groups:
            d = (X[q] * s[:, :, None]).sum(1) / (total + comp / (gain * dt2))[:, None]
            for c in range(4):
                X[q[:, c]] -= ws[:, c, None] * d


class Over:
    """Cloth worn over other cloth: every outer point keeps thick (m) outside the inner point nearest to it,
    outside being the inner cloth's own direction away from the body. Good while the order of the layers is known."""
    THICK, REACH, EVERY = 3.0e-3, 0.030, 15

    def __init__(self, outer, inner, tri, thick=THICK, reach=REACH):
        self.outer, self.inner, self.thick, self.REACH = np.unique(outer), np.unique(inner), thick, reach
        on = np.zeros(int(tri.max()) + 1, bool)
        on[self.inner] = True
        self.tri = tri[on[tri].all(1)]                       # the inner cloth
        self.o = self.v = np.zeros(0, int)

    def find(self, X, away):
        """For every outer point the nearest inner one, over a grid of REACH-sized cells, and which way is
        outside there. away: the direction away from the body at every point."""
        T = self.tri
        c = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
        c *= np.where((c * (away[T[:, 0]] + away[T[:, 1]] + away[T[:, 2]])).sum(1) < 0, -1.0, 1.0)[:, None]
        N = np.stack([np.bincount(T.ravel(), np.repeat(c[:, k], 3), len(X)) for k in range(3)], 1)
        L = np.linalg.norm(N, axis=1)
        self.n = np.where(L[:, None] > 1e-12, N / np.maximum(L, 1e-12)[:, None], away)
        A, B = X[self.outer], X[self.inner]
        lo = np.minimum(A.min(0), B.min(0)) - self.REACH
        n = np.ceil((np.maximum(A.max(0), B.max(0)) - lo) / self.REACH).astype(np.int64) + 2
        cell = lambda Q: ((Q - lo) / self.REACH).astype(np.int64)
        key = lambda c: (c[:, 0] * n[1] + c[:, 1]) * n[2] + c[:, 2]
        kb = key(cell(B))
        order = np.argsort(kb, kind="stable")
        kb = kb[order]
        ca = cell(A)
        best, who = np.full(len(A), self.REACH ** 2), np.full(len(A), -1)
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for dz in (-1, 0, 1):
                    k = key(ca + [dx, dy, dz])
                    a, b = np.searchsorted(kb, k), np.searchsorted(kb, k, side="right")
                    for m in range(int((b - a).max(initial=0))):
                        i = np.where(a + m < b)[0]
                        j = order[a[i] + m]
                        d = ((A[i] - B[j]) ** 2).sum(1)
                        near = d < best[i]
                        best[i[near]], who[i[near]] = d[near], j[near]
        ok = who >= 0
        self.o, self.v = self.outer[ok], self.inner[who[ok]]

    def solve(self, X, w):
        o, v, n = self.o, self.v, getattr(self, "n", None)
        if not len(o):
            return
        pen = self.thick - ((X[o] - X[v]) * n[v]).sum(1)
        k = np.where(pen > 0)[0]
        o, v, m = o[k], v[k], n[v[k]]
        push = (np.minimum(pen[k], 0.006) / (w[o] + w[v]))[:, None] * m
        X[o] += w[o][:, None] * push
        np.add.at(X, v, -w[v][:, None] * push * 0.5)


def _edges(T):
    """Unique edges and, for each inner edge, the two points opposite it."""
    e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
    opp = np.concatenate([T[:, 2], T[:, 0], T[:, 1]])
    s = np.sort(e, axis=1)
    o = np.lexsort((s[:, 1], s[:, 0]))
    s, opp = s[o], opp[o]
    same = np.where((s[1:] == s[:-1]).all(1))[0]
    return np.unique(s, axis=0), np.c_[opp[same], opp[same + 1]], s[same]


class Drape:
    """One garment on one body: .pos (mm, per flat point), .tri, .flat, .piece, .stretch, .gap."""

    def __init__(self, G, form, log=None):
        self.G, self.form, self.log = G, form, log or (lambda s: None)
        rec = RECIPES.get(G.key)
        places = getattr(G, "freeform_places", None) or {}
        if places:
            rec = dict(rec or dict(fabric="woven", pieces={}))
            rec["pieces"] = dict(rec["pieces"])
            for name, place in places.items():
                rec["pieces"].setdefault(name, place)
        if rec is None:
            raise DrapeError("%s cannot be draped yet" % G.title)
        self.rec = rec
        self.sag = self._sag()
        if rec.get("belt") and rec["belt"][1]:              # a firm waist presses the body in where it sits
            h = form.trouser_waist + 6.0
            band = max((float(np.ptp([q[1] for q in p.seam])) / 2 for p in G.pieces if rec["pieces"].get(p.name) == "waistband"), default=0.0)
            tops = [min(q[1] for r in p.edge_runs("waist") for q in r) for p in G.pieces if p.name in rec["pieces"] and p.edge_runs("waist")]
            rise = max(tops, default=0.0) - min(tops, default=0.0)            # the waist is cut higher behind
            h, rise = h - self.sag["front"], rise - (self.sag["back"] - self.sag["front"])
            self.form = form.pressed(h - 12.0, h + rise + band, form.m[rec["belt"][1]], rise)
        if any(rec["pieces"].get(p.name) == "hood" for p in G.pieces):
            self.form = self.form.with_head()
        self._mesh(assemble3d.seam_graph(G))
        self._place()
        self._build()

    def _sag(self):
        """How much lower than it was drafted a trouser waist sits, in front and behind (mm). The back is cut higher so that its
        seam is long enough to go round the seat; how high it comes to sit, the length of the crotch seam says."""
        out = {"front": 0.0, "back": 0.0}
        top, long = {}, 0.0
        for which, edges in (("front", ("cf", "crotch")), ("back", ("seat seam",))):
            mine = [p for p in self.G.pieces if self.rec["pieces"].get(p.name) == "leg " + which]
            seam = [p for p in mine if any(e in edges for e in p.edges)]
            low = [np.asarray(r)[:, 1].min() for p in seam for r in p.edge_runs("inseam")]
            high = [np.asarray(r)[:, 1].min() for p in seam for e in edges for r in p.edge_runs(e)]
            if not low or not high or not self.rec.get("belt"):
                return out
            top[which] = LEG_UP + max(low) - min(high)
            long += sum(p.edge_len(e) for p in seam for e in edges if e in p.edges)
        want = self.form.crotch_tape(top["front"], top["back"], SKIN) - long * 1.01
        back = min(max(want, 0.0), max(top["back"] - top["front"], 0.0))
        both = min(max(want - back, 0.0) / 2, 40.0)
        self.leg_top = top
        return {"front": both, "back": back + both}

    # ---- which pieces, and what is left out
    def _chosen(self, g):
        """The instances that are draped: one layer of what is cut double (a cuff, a yoke)."""
        how, out = self.rec["pieces"], []
        cand = [i for i in g.instances if i.layer == "shell" and i.piece.name in how]
        ids = {id(i) for i in cand}
        sewn = {id(sd.run.inst) for s in g.seams for sd, o in (s.sides, s.sides[::-1])
                if {id(sd.run.inst), id(o.run.inst)} <= ids and sd.run.inst.piece is not o.run.inst.piece}
        for pc in dict.fromkeys(i.piece for i in cand):
            mine = [i for i in cand if i.piece is pc]
            on = [i for i in mine if id(i) in sewn]
            if on and on[0].whole:
                mine = on[:1]
            elif len(mine) > 2 and on:
                mine = [next((i for i in on if i.mirrored == side), None) for side in (False, True)]
                mine = [i for i in mine if i is not None]
            out += mine
        return out

    def left_out(self):
        """What the garment has and the drape does not show, in a few words."""
        words = [("LINING", "lining"), ("COLLAR", "collar"), ("HOOD", "hood"), ("STORM", "storm flap"), ("POCKET", "pockets"), ("WELT", "pockets"),
                 ("JETTING", "pockets"), ("FLAP", "pockets"), ("WAISTBAND", "waistband"), ("FLY", "fly facing and shield"),
                 ("PLACKET", "plackets"), ("CUFF", "cuffs"), ("FACING", "facings")]
        out = []
        for pc in self.G.pieces:
            if pc.name in self.rec["pieces"] or "LOOP" in pc.name:      # (belt loops are painted on: trim3d)
                continue
            w = next((w for k, w in words if k in pc.name), pc.name.lower())
            if w not in out:
                out.append(w)
        return out

    def _fold_path(self, i):
        """The piece's own fold line across it, over both halves of a whole piece."""
        q = [f for f in _lines(i.piece, "fold")]
        if not q:
            return None
        f = q[0]
        if i.whole and np.hypot(*np.subtract(on_piece(i, f[0]), on_piece(i, f[0], "b"))) > np.hypot(
                *np.subtract(on_piece(i, f[-1]), on_piece(i, f[-1], "b"))):
            f = f[::-1]                                       # (from the fold of the cloth outward: a V-neck's band is on the fold at CB)
        half = [on_piece(i, p) for p in f]
        if i.whole:
            half = [on_piece(i, p, "b") for p in f[::-1]] + half[1:]
        return _long(half)

    def _cut(self, insts):
        """The pieces cut to what is draped: (shapes, the pairs sewn along the cuts, the cut centre
        lines, the casings' edges)."""
        how = self.rec["pieces"]
        shapes = {id(i): Shape(i) for i in insts}
        pairs, casing = [], []
        steps = lambda L: np.linspace(0.0, L, max(1, int(round(L / H))) + 1)
        made = {}
        for i in insts:
            sh, pc, kind = shapes[id(i)], i.piece, how[i.piece.name]
            fold = self._fold_path(i) if kind in ("band", "waistband") or self.rec.get("belt", ("",))[0] == "casing" and kind in (
                "leg front", "leg back", "skirt") else None
            if fold is not None:
                e = sh.cut("fold", fold, "low" if kind in ("band", "waistband") else "big")
                if e is not None and kind not in ("band", "waistband"):
                    casing.append(e)
            if kind == "stand":                               # the button's lap past the centre front (N)
                x = next((abs(p[0]) for p, l, _ in pc.notches if l == "N"), None)
                if x is not None and x < np.abs(i.outline[:, 0]).max() - 2:
                    made[id(i)] = [sh.cut("centre front", [(s * x, -400.0), (s * x, 400.0)], "big") for s in (1, -1)]
            if pc.name == "CUFF" and pc.buttons:              # the underlap lies under the other end
                x = [p[0] for p in pc.seam]
                b = float(pc.buttons[0][0][0])
                end = max(x) if b > (min(x) + max(x)) / 2 else min(x)
                at = end - 2 * (end - b)
                made[id(i)] = sh.cut("lap", [on_piece(i, (at, -400.0)), on_piece(i, (at, 400.0))], "big")
            if kind == "waistband":                           # what goes on past the centre front lies under the fly
                cf = next((on_piece(i, p) for p, l, _ in pc.notches if l == "N"), None)
                x = i.outline[:, 0]
                if cf is not None and x.min() + 2 < cf[0] < x.max() - 2:
                    made[id(i)] = sh.cut("centre front", [(cf[0], cf[1] - 400), (cf[0], cf[1] + 400)], "big")
            if kind == "flap":                                # folded in half, the half that is sewn on
                sh.cut("fold", self._fold_path(i), "zip edge")
            path = centre_path(pc) if kind in ("front", "back") and not i.whole else None
            if path is not None:
                made[id(i)] = sh.cut("centre", [on_piece(i, p) for p in path], "big")
            for q in dart_paths(pc):
                for half in "ab" if i.whole else "a":
                    e = sh.cut("dart", [on_piece(i, p, half) for p in q], "big")
                    if e is None:
                        continue
                    s = steps(e.cum[1])[:-1]                  # one leg to the other, the tip between
                    pairs.append((e, s, e, e.length - s))
        corner = self.rec.get("corner")
        if corner:                                            # the corner of a front cut off at its pocket
            for i in [i for i in insts if i.piece.name == corner[0]]:
                j = next(j for j in insts if j.piece.name == corner[1] and j.mirrored == i.mirrored)
                r = assemble3d.edge_runs(j, corner[2])[0]
                q = np.array([assemble3d._drafted(j, p) for p in r.pts])
                for far in (6.0, 20.0, 45.0):                 # (its ends lie on the edges, or near them after a pull)
                    e = shapes[id(i)].cut("corner", _long([on_piece(i, p) for p in q], far), "small")
                    if e is not None:
                        break
                if e is None:
                    raise DrapeError("%s does not fill the corner of %s" % corner[:2])
                s = steps(min(e.length, r.length))
                pairs.append((e, s * e.length / s[-1], r, s * r.length / s[-1]))
        return shapes, pairs, made, casing

    def _mesh(self, g):
        how = self.rec["pieces"]
        insts = self._chosen(g)
        shapes, pairs, made, self.casing = self._cut(insts)
        steps = lambda L: np.linspace(0.0, L, max(1, int(round(L / H))) + 1)
        twin = lambda i: next((j for j in insts if j.piece is i.piece and j.mirrored != i.mirrored), None)
        sewn = seam_pairs(g, shapes)
        closed = {(id(A), id(B)) for A, _, B, _ in sewn} | {(id(B), id(A)) for A, _, B, _ in sewn}
        for i in insts:                                       # openings are shown closed
            j, kind = twin(i), how[i.piece.name]
            if kind == "waistband" and "RIGHT" in i.piece.name and made.get(id(i)) is not None:      # closed at the front
                o = next((r for k in insts if how[k.piece.name] == "waistband" and k is not i for r in assemble3d.edge_runs(k, "front end")), None)
                if o is not None:
                    e, s = made[id(i)], steps(made[id(i)].length)
                    ys = [float(e.point_at(v)[1]) for v in s]
                    x = float(o.pts[0][0])
                    pairs.append((e, s, o, np.array([o.project((x, y))[0] for y in ys])))
                continue
            if kind == "stand":
                e = made.get(id(i)) or assemble3d.edge_runs(i, "end")
                if len(e) == 2 and None not in e:             # closed at the front: the ends meet height for height
                    s = steps(e[0].length)
                    ys = [float(e[0].point_at(v)[1]) for v in s]
                    x = float(e[1].pts[:, 0].mean())
                    pairs.append((e[0], s, e[1], np.array([e[1].project((x, y))[0] for y in ys])))
                continue
            if kind not in ("band", "waistband", "collar", "flap") and j is not None and not i.mirrored:
                if made.get(id(i)) is not None:               # (the lapels part above the centre line)
                    e, o = made[id(i)], made[id(j)]
                    s = float(e.cum[-2]) + steps(float(e.cum[-1] - e.cum[-2]))
                    pairs.append((e, s, o, s * o.length / e.length))
                for name in ("cf", "cb"):
                    for A, B in zip(assemble3d.edge_runs(i, name), assemble3d.edge_runs(j, name)):
                        if (id(A), id(B)) not in closed:
                            s = steps(A.length)
                            pairs.append((A, s, B, B.length - s * B.length / A.length))
            ends = assemble3d.edge_runs(i, "end")
            if i.piece.name == "CUFF" and made.get(id(i)) is not None:
                e = made[id(i)]
                o = next((r for r in ends if any(r is q for q, _, _ in shapes[id(i)].ring)), None)
                if o is not None:
                    s = steps(e.length)
                    x = float(o.pts[:, 0].mean())
                    pairs.append((e, s, o, np.array([o.project((x, float(e.point_at(v)[1])))[0] for v in s])))
                continue
            if kind == "band" and len(ends) == 2 and (id(ends[0]), id(ends[1])) not in closed:
                s = steps(ends[0].length)                     # a cuff, buttoned
                pairs.append((ends[0], s, ends[1], ends[1].length - s))
        pairs += sewn
        whole = {id(r) for sh in shapes.values() for r, _, _ in sh.ring}
        pairs = [(A, sa, B, sb) for A, sa, B, sb in pairs if id(A) in whole and id(B) in whole]      # (an edge can be cut away whole)
        arcs = {}
        for A, sa, B, sb in pairs:
            arcs.setdefault(id(A), []).extend(sa)
            arcs.setdefault(id(B), []).extend(sb)
        creases = {}
        for i in insts:                                       # where a lapel and a collar are folded
            front = next((j.piece for j in insts if "lapel" in j.piece.edges), None)
            if i.piece is front:
                a, b = Lapel(front).a, Lapel(front).b
                creases[id(i)] = [[on_piece(i, a + (b - a) * u) for u in np.linspace(0, 1, 60)]]
            elif how[i.piece.name] == "collar":
                neck, high = stands(i.piece, Lapel(front) if front is not None else None)
                x = np.linspace(0.0, max(p[0] for r in i.piece.edge_runs("neck") for p in r), 60)
                q = np.c_[x, neck(x) - high(x)]
                if high(x).max() > 1.0:
                    half = [on_piece(i, p) for p in q]
                    creases[id(i)] = [[on_piece(i, p, "b") for p in q[::-1]] + half[1:] if i.whole else half]
        self.panels = [mesh_panel(shapes[id(i)], arcs, creases.get(id(i), ())) for i in insts]
        for pn in self.panels:
            if abs(pn.area / pn.outline_area - 1) > 0.012:
                raise DrapeError("%s did not mesh whole (%.1f%% of its area)" % (
                    pn.inst.piece.name, 100 * pn.area / pn.outline_area))
        k = {id(pn.inst): n for n, pn in enumerate(self.panels)}
        self.seams = [(k[id(A.inst)], ids_at(self.panels[k[id(A.inst)]], A, sa),
                       k[id(B.inst)], ids_at(self.panels[k[id(B.inst)]], B, sb)) for A, sa, B, sb in pairs]

    def _place(self):
        form, panels, how = self.form, self.panels, self.rec["pieces"]
        X = [None] * len(panels)
        kind = [how[p.inst.piece.name] for p in panels]
        at = lambda *ks: [p for p, k in zip(panels, kind) if k in ks]
        side = lambda p: -1.0 if p.inst.mirrored else 1.0
        # ---- the body: every piece takes its share of the way round, by its cloth
        wide = {k: max((np.abs(drafted_x(p)).max() for p in at(k)), default=0.0) for k in ("front", "back")}
        panel = at("side")[:1]
        extra = float(np.mean([np.ptp(p.xy[:, 0]) for p in panel])) if panel else 0.0
        total = wide["front"] + wide["back"] + extra
        share = {k: 0.5 if not panel else wide[k] / total for k in wide}
        fronts = {}
        for n, pn in enumerate(panels):
            x, y = drafted_x(pn), pn.xy[:, 1]
            sgn = np.where(x < 0, -1.0, 1.0) if pn.inst.whole else side(pn)
            if kind[n] in ("front", "back"):
                t = share[kind[n]] * np.abs(x) / wide[kind[n]]
                X[n] = place_torso(y, t if kind[n] == "front" else 1 - t, wide[kind[n]] if not panel else total / 2, form, sgn)
                if kind[n] == "front" and "lapel" in pn.inst.piece.edges:
                    lapel = Lapel(pn.inst.piece)
                    on = lambda q, s: place_torso(q[:, 1], share["front"] * np.abs(q[:, 0]) / wide["front"], total / 2, form, s)
                    q, over = lapel.folded(np.c_[x, y])
                    n_ = form.distance(on(q, sgn))[1]
                    X[n] = on(q, sgn) + np.where(over, 6.0, 0.0)[:, None] * n_
                    pn.label = np.where((lapel.side(np.c_[x, y]) > 1.0) & ~pn.crease, 2, 0)
                    fronts[bool(pn.inst.mirrored)] = lapel, (lambda q, s=sgn: on(q, s))
            elif kind[n] == "side":
                f, b = _edge_x([pn], y, ("front seam",)), _edge_x([pn], y, ("back seam",))
                tf = share["front"] * np.abs(_edge_x(at("front")[:1], y, ("panel seam",))) / wide["front"]
                tb = 1 - share["back"] * np.abs(_edge_x(at("back")[:1], y, ("panel seam",))) / wide["back"]
                X[n] = place_torso(y, tf + (x - f) / (b - f) * (tb - tf), total / 2, form, sgn)
            elif kind[n] in ("leg front", "leg back"):
                group = [p for p in at(kind[n]) if p.inst.mirrored == pn.inst.mirrored]
                yc = max(np.asarray(q)[:, 1].min() for p in group for q in p.inst.piece.edge_runs("inseam"))
                X[n] = place_leg(pn, group, form, kind[n][4:], -sgn, yc, self.sag[kind[n][4:]], getattr(self, "leg_top", {}).get(kind[n][4:], 1.0))      # (drafted: the wearer's right front)
            elif kind[n] in ("hung front", "hung back"):
                X[n] = place_hung(pn, form, kind[n][5:], sgn)
        for k, pn in enumerate(at("skirt")):
            X[panels.index(pn)] = place_skirt(pn, form, "front" if k == 0 else "back")
        # ---- sleeves: which arm, and which way round, from what the cap is sewn to
        for n, pn in enumerate(panels):
            if kind[n] != "sleeve":
                continue
            group = [p for p in at("sleeve") if p.inst.mirrored == pn.inst.mirrored]
            where, front = [], []
            for ka, ia, kb, ib in self.seams:
                for p, i, q, j in ((ka, ia, kb, ib), (kb, ib, ka, ia)):
                    if panels[p] in group and kind[q] in ("front", "back"):
                        where.append(X[q][j, 0].mean())
                        if len(group) == 1:
                            front.append(np.sign(drafted_x(panels[p])[i].mean()) * (1 if kind[q] == "front" else -1))
            if len(group) > 1:                                # a two-piece sleeve is drawn front first
                f, b = (float(np.mean(np.asarray(group[0].inst.piece.edge_runs(e)[0])[:, 0])) for e in ("front seam", "back seam"))
                front = [np.sign(f - b)]
            if not where or abs(sum(front)) != len(front):
                raise DrapeError("%s: its cap does not tell front from back" % pn.inst)
            X[n] = place_sleeve(pn, group, form, np.sign(sum(where)), front[0])
        for n, pn in enumerate(panels):
            if kind[n] in ("band", "waistband"):
                X[n] = place_band(n, panels, X, self.seams, form)
        for what in ("stand", "collar"):                      # (a shirt's collar is sewn on its stand)
            for n, pn in enumerate(panels):
                if kind[n] == what:
                    X[n] = place_collar(n, panels, X, self.seams, form, what == "collar", *fronts.get(bool(pn.inst.mirrored), ()))
        for n, pn in enumerate(panels):
            if kind[n] == "flat":
                on = lambda q, s, w: place_torso(q[:, 1], (lambda t: t if w == "front" else 1 - t)(share[w] * np.abs(q[:, 0]) / wide[w]),
                                                 wide[w] if not panel else total / 2, form, s)
                X[n] = place_flat(n, panels, X, self.seams, form, on)
            if kind[n] == "flap":
                X[n] = place_flap(n, panels, X, self.seams, form)
            if kind[n] == "hood":
                X[n] = place_hood(n, panels, X, self.seams, form)
        self.label = np.concatenate([getattr(p, "label", np.zeros(len(p.xy), int)) for p in panels])
        self.crease = np.concatenate([p.crease for p in panels])
        self.pins = [(int(o) + p.pin[0], p.pin[1]) for p, o in zip(panels, np.cumsum([0] + [len(p.xy) for p in panels])) if getattr(p, "pin", None)]
        # a hood's own seam goes over the middle of the head: whoever puts it on sets it straight
        self.middle = [int(o) + int(i) for n, (p, o) in enumerate(zip(panels, np.cumsum([0] + [len(p.xy) for p in panels]))) if kind[n] == "hood"
                       for r, _, _ in p.shape.ring if r.name == "cb" for i in p.own[id(r)][1]]
        self.skin = np.concatenate([np.full(len(p.xy), SKIN) for p in panels])
        size = np.concatenate([np.full(len(p.xy), k in (self.rec.get("over") or ())) for p, k in zip(panels, kind)])
        # what is worn over what: [(points, the points under them)]
        falls, flap = self.label == 2, self.label == 3
        self.over = ([(np.where(size)[0], np.where(~size & (self.label == 0))[0], Over.THICK)] if size.any() else []) + (
            [(np.where(flap)[0], np.where(self.label < 2)[0], COLLAR_THICK)] if flap.any() else []) + (
            [(np.where(falls)[0], np.where(self.label < 2)[0], COLLAR_THICK)] if falls.any() else []) + (
            [(np.where(falls)[0], np.where(flap)[0], COLLAR_THICK, 0.75e-3 * H)] if falls.any() and flap.any() else [])
        self.off = np.concatenate([[0], np.cumsum([len(p.xy) for p in panels])])
        self.flat = np.vstack([p.xy for p in panels])
        self.tri = np.vstack([p.tri + o for p, o in zip(panels, self.off)])
        self.piece = np.concatenate([np.full(len(p.xy), k) for k, p in enumerate(panels)])
        self.start = np.vstack(X)
        # every piece's triangles turned to face away from the body, so its outside is its outside
        out = self.form.distance(self.start)[1]
        T = self.tri
        n = np.cross(self.start[T[:, 1]] - self.start[T[:, 0]], self.start[T[:, 2]] - self.start[T[:, 0]])
        faces = (n * (out[T[:, 0]] + out[T[:, 1]] + out[T[:, 2]])).sum(1)
        for k in range(len(panels)):
            mine = self.piece[T[:, 0]] == k
            if faces[mine].sum() < 0:
                self.tri[mine] = T[mine][:, [0, 2, 1]]
        folded = (self.label[self.tri] >= 2).any(1)           # what is folded back shows its other side, all of it
        for k in np.unique(self.piece[self.tri[folded, 0]]):
            for part in (folded, ~folded):
                mine = np.where(part & (self.piece[self.tri[:, 0]] == k))[0]
                t = self.tri[mine]
                n = np.cross(self.start[t[:, 1]] - self.start[t[:, 0]], self.start[t[:, 2]] - self.start[t[:, 0]])
                if (n * (out[t[:, 0]] + out[t[:, 1]] + out[t[:, 2]])).sum() < 0:
                    self.tri[mine] = t[:, [0, 2, 1]]
        S = [np.c_[ia + self.off[ka], ib + self.off[kb]] for ka, ia, kb, ib in self.seams]
        S = np.vstack(S)
        # a point no triangle uses (a corner thinner than the mesh) has no weight of its own: it goes with its neighbour
        used = np.zeros(len(self.flat), bool)
        used[self.tri] = True
        for v in np.where(~used)[0]:
            k = self.piece[v]
            near = np.where(used & (self.piece == k))[0]
            S = np.vstack([S, [v, near[int(np.argmin(np.hypot(*(self.flat[near] - self.flat[v]).T)))]]])
        self.sew = S[S[:, 0] != S[:, 1]]

    def _build(self):
        """What stays while the mesh does: the welded points, the springs' ends, the belt."""
        T = self.tri
        own = getattr(self.G, "cloth", None) or {}            # what the person's own cloth was tested to be (cloth.py)
        self.cloth = [FABRICS["rib"] if p.inst.fabric == "rib" else dict(FABRICS[self.rec["fabric"]], **own) for p in self.panels]
        self.firm = [n for n, p in enumerate(self.panels) if self.rec["pieces"][p.inst.piece.name] == "waistband"]
        for n, p in enumerate(self.panels):
            if n in self.firm or self.rec["pieces"][p.inst.piece.name] in ("stand", "collar", "flat") or p.inst.piece.name == "CUFF":
                self.cloth[n] = {k: v * FIRM_CLOTH.get(k, 2.0) for k, v in self.cloth[n].items()}
            elif self.rec["pieces"][p.inst.piece.name] == "hood":
                self.cloth[n] = {k: v * HOOD_CLOTH.get(k, 2.0) for k, v in self.cloth[n].items()}
        # welded: sewn points become one
        lab = np.arange(len(self.flat))
        while True:
            m = np.minimum(lab[self.sew[:, 0]], lab[self.sew[:, 1]])
            new = lab.copy()
            np.minimum.at(new, self.sew[:, 0], m)
            np.minimum.at(new, self.sew[:, 1], m)
            if (new == lab).all():
                break
            lab = new
        _, self.weld = np.unique(lab, return_inverse=True)
        self.E, self.B, self.over_edge = _edges(T)
        E = self.E
        # the belt: rest lengths along that edge drawn in to the body's girth
        self.belted, self.floor, self.hung = None, np.full(len(self.flat), -1e9), None
        self._gathers()
        self._measure()
        if self.rec.get("belt"):
            edge, girth = self.rec["belt"]
            on = np.zeros(len(self.flat), bool)
            for p, o in zip(self.panels, self.off):
                for r in assemble3d.edge_runs(p.inst, edge) if girth else self.casing:
                    if r.inst is p.inst and id(r) in p.own:
                        on[p.own[id(r)][1] + o] = True
            nb = np.zeros(len(self.flat), bool)
            for p, o in zip(self.panels, self.off):
                nb[o:o + p.nb] = True
            sel = on[E[:, 0]] & on[E[:, 1]] & nb[E[:, 0]] & nb[E[:, 1]]
            total = float(self.rest[sel].sum() * 1000)
            y = float(np.median(self.start[on, 1]))
            a, d, _, _ = (float(v) for v in self.form.torso.at(y))
            self.waist_on_form = float(np.hypot(*np.diff(np.c_[_ring(np.linspace(0, 2 * math.pi, 721), a, d)],
                                                         axis=0).T).sum())
            want = self.form.m[girth] if girth else self.waist_on_form + 2 * math.pi * SKIN      # elastic: as wide as where it sits
            self.belted = (sel, self._draw_in(want, total), total, want)
            # a tied ribbon or elastic stays where it is put: that edge may not drop. (Told apart
            # from cloth because one pass per step cannot carry a whole skirt on one row.)
            on = np.unique(E[sel])
            self.floor[on] = self.start[on, 1] - 8.0
            if self.gather.any():
                self._measure()                               # (again, now that it is known how far)

    def _draw_in(self, want, total):
        """How far a waist is drawn in. A waistband is cut to size: what is sewn on it is not drawn in."""
        if self.firm:
            return 1.0
        return min(1.0, want / total)

    FADE = 45.0                                               # mm below a casing until the cloth is as wide as it was cut

    def _gathers(self):
        """An elastic casing gathers over its whole width, not only at its edge: for every point how much of the
        gathering it takes part in (1 in the casing, 0 a little below it), and the direction round the waist."""
        self.gather, self.round = np.zeros(len(self.flat)), np.tile([1.0, 0.0], (len(self.flat), 1))
        for p, o in zip(self.panels, self.off):
            for r in self.casing:
                if r.inst is not p.inst:
                    continue
                a, b = r.pts[0], r.pts[-1]
                u = (b - a) / np.hypot(*(b - a))
                top = p.inst.outline[:, 1].min()
                deep = max(15.0, float(np.mean(r.pts[:, 1])) - top - 10.0)      # (10 mm of it is turned under)
                far = np.abs((p.xy - a) @ [-u[1], u[0]])
                s = slice(o, o + len(p.xy))
                self.gather[s] = 1 - _smooth(far, deep, deep + self.FADE)
                self.round[s] = u

    def _short(self, pairs, d, k):
        """The flat lengths (m) of pairs of points, d their flat difference (mm), with the casing drawn in to k."""
        g = (self.gather[pairs[:, 0]] + self.gather[pairs[:, 1]]) / 2
        u = self.round[pairs[:, 0]]
        x = (d * u).sum(1)
        return np.hypot(x * (1 - g * (1 - k)), d[:, 1] * u[:, 0] - d[:, 0] * u[:, 1]) * 1e-3

    def _measure(self):
        """What follows from the flat shape: weights, rest lengths, stiffness along the grain."""
        T, f, E = self.tri, self.flat, self.E
        a, b = f[T[:, 1]] - f[T[:, 0]], f[T[:, 2]] - f[T[:, 0]]
        self.area = 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) * 1e-6
        dens = np.array([c["weight"] for c in self.cloth]) * 1e-3
        self.mass = np.zeros(len(f))
        for c in range(3):
            np.add.at(self.mass, T[:, c], self.area * dens[self.piece[T[:, 0]]] / 3)
        self.mass = np.where(self.mass > 0, self.mass, float(np.median(self.mass)))
        grain = np.array([p.grain for p in self.panels])[self.piece[E[:, 0]]]
        d = f[E[:, 1]] - f[E[:, 0]]
        rest = np.linalg.norm(d, axis=1)
        c2 = ((d * grain).sum(1) / rest) ** 2
        k = np.array([[c["along"], c["across"]] for c in self.cloth])[self.piece[E[:, 0]]]
        self.rest, self.stiff = rest * 1e-3, 0.866 * (k[:, 0] * c2 + k[:, 1] * (1 - c2))   # springs of a triangular grid
        # bending: the two points either side of an edge keep their flat distance
        self.brest = np.linalg.norm(f[self.B[:, 0]] - f[self.B[:, 1]], axis=1) * 1e-3
        self.bstiff = np.array([c["bend"] for c in self.cloth])[self.piece[self.B[:, 0]]]
        self.bstiff[(self.label[self.B] == 2).all(1) & (self.bstiff < 10.0)] *= 6.0          # a lapel: its facing and interfacing
        self.bstiff[(self.label[self.B[:, 0]] != self.label[self.B[:, 1]]) & ~self.crease[self.B].any(1)] *= self.CREASE       # the roll line is pressed in
        self.plates = None
        if any("reach" in c for c in self.cloth):             # a tested stiffness, N m, with the same firmer and softer places
            import cloth
            own = np.array([cloth.rigidity(c["reach"], c["weight"]) if "reach" in c else 0.0 for c in self.cloth])[self.piece[self.B[:, 0]]]
            usual = np.array([c["bend"] for c in self.cloth])[self.piece[self.B[:, 0]]]
            p, q = f[self.over_edge[:, 1]] - f[self.over_edge[:, 0]], f[self.B[:, 1]] - f[self.B[:, 0]]      # where the edge and the line between the corners cross
            m = f[self.B[:, 0]] - f[self.over_edge[:, 0]]
            den = p[:, 0] * q[:, 1] - p[:, 1] * q[:, 0]
            den = np.where(np.abs(den) < 1e-6, 1e-6, den)
            where = np.stack([(m[:, 0] * q[:, 1] - m[:, 1] * q[:, 0]) / den, (m[:, 0] * p[:, 1] - m[:, 1] * p[:, 0]) / den], 1)
            self.plates = np.clip(where, 0.1, 0.9), own * self.bstiff / usual
            self.bstiff = np.where(own > 0, 1e-4, self.bstiff)
        if self.belted:
            sel, _, _, want = self.belted
            total = float(self.rest[sel].sum() * 1000)
            self.belted = (sel, self._draw_in(want, total), total, want)
            if self.gather.any():                             # both, or the cloth would rather bend than gather
                k = self.belted[1]
                self.rest = self._short(E, d, k)
                self.brest = self._short(self.B, f[self.B[:, 1]] - f[self.B[:, 0]], k)

    def _drawn(self):
        """Rest lengths, with the belt's edge drawn in (a casing's are already)."""
        if not self.belted or self.gather.any():
            return self.rest
        out = self.rest.copy()
        out[self.belted[0]] *= self.belted[1]
        return out

    def _hang_up(self):
        """The sewn garment, every sewn pair one point: its springs (made once; new lengths after a
        reshape), weights and floor. Bending goes across the seams too, as if pressed flat."""
        w = self.weld
        nw = int(w.max()) + 1
        if self.hung is None:
            E, Bw = w[self.E], w[self.B]
            _, opp, edge = _edges(w[self.tri])
            key = lambda a: a.min(1) * nw + a.max(1)
            new = ~np.isin(key(opp), key(Bw)) & (opp[:, 0] != opp[:, 1])
            across, over_edge = opp[new], edge[new]
            B = np.vstack([Bw, across])
            self.hung = dict(ge=E[:, 0] != E[:, 1], good=B[:, 0] != B[:, 1], across=len(across), nw=nw)
            g = np.zeros(nw)                                  # (in a casing the seams' bending is drawn in too)
            np.maximum.at(g, w, self.gather)
            lab = np.zeros(nw, int)                           # (a point on the neck seam belongs to the garment)
            low = np.full(nw, 9)
            np.minimum.at(low, w, self.label)
            lab[:] = low
            self.hung["soft"] = np.where(lab[across[:, 0]] != lab[across[:, 1]], self.CREASE, 1.0) if len(across) else np.zeros(0)
            self.hung["narrow"] = g[across].mean(1) if len(across) else np.zeros(0)
            one = np.ones(nw)
            h = self.hung
            h["spr"] = Springs(E[h["ge"]], np.ones(h["ge"].sum()), np.ones(h["ge"].sum()), one, push=0.02)
            h["bend"] = Springs(B[h["good"]], np.ones(h["good"].sum()), np.ones(h["good"].sum()), one)
            h["plates"] = None
            if self.plates is not None:
                q = np.vstack([np.c_[w[self.over_edge], Bw], np.c_[over_edge, across]])
                h["flat"] = np.array([len(set(x)) == 4 for x in q.tolist()])
                h["plates"] = Plates(q[h["flat"]], nw)
            h["floor"] = np.full(nw, -1e9)
            np.maximum.at(h["floor"], w, self.floor)
            h["skin"] = np.full(nw, SKIN)
            np.maximum.at(h["skin"], w, self.skin)
            grip = np.ones(nw)                                # a firm band slides round until it is even
            on = np.isin(self.piece, self.firm)
            grip[w[on]] = 0.0
            hood = [n for n, p in enumerate(self.panels) if self.rec["pieces"][p.inst.piece.name] == "hood"]
            grip[w[np.isin(self.piece, hood)]] = 3.0          # (hair, and hands that put it there)
            h["grip"] = grip
            fe = on[self.E[:, 0]] & on[self.E[:, 1]] & (E[:, 0] != E[:, 1])
            h["firm"] = (fe, Springs(E[fe], np.ones(fe.sum()), np.ones(fe.sum()), one, push=0.02)) if fe.any() else None
            h["pins"] = [(int(w[i]), p * 1e-3) for i, p in self.pins]
            h["middle"] = np.unique(w[self.middle]) if self.middle else None
            legs = np.zeros(len(self.flat))                   # (which side of the middle a trouser leg's cloth belongs to)
            for k, p in enumerate(self.panels):
                if self.rec["pieces"][p.inst.piece.name].startswith("leg"):
                    q = slice(self.off[k], self.off[k + 1])
                    legs[q] = np.sign(np.median(self.start[q, 0]))
            one_side = [np.bincount(w, legs == s, nw) > 0 for s in (1.0, -1.0)]
            h["legs"] = [np.where(a & ~b)[0] for a, b in (one_side, one_side[::-1])]
            h["over"] = [Over(w[a], np.setdiff1d(w[b], w[a]), w[self.tri], *d) for a, b, *d in self.over]
        h = self.hung
        h["mass"] = np.bincount(w, self.mass, nw)
        iw = 1.0 / h["mass"]
        h["spr"].set(self._drawn()[h["ge"]], 1.0 / self.stiff[h["ge"]], iw)
        if h["firm"]:
            fe, spr = h["firm"]
            spr.set(self._drawn()[fe], 1.0 / self.stiff[fe], iw)
        n = h["across"]
        k = 1 - h["narrow"] * (1 - self.belted[1]) if self.belted else np.ones(n)
        h["bend"].set(np.r_[self.brest, 2 * H * 0.866e-3 * k][h["good"]],
                      1.0 / np.r_[self.bstiff, h["soft"] * float(np.median(self.bstiff))][h["good"]], iw)
        if h["plates"] is not None:
            where, rigid = self.plates
            h["plates"].set(np.vstack([where, np.full((n, 2), 0.5)])[h["flat"]], np.r_[rigid, h["soft"] * float(np.median(rigid))][h["flat"]], iw)
        return h

    LIGHT = 0.3                                               # the weight cloth has at the end, once it hangs: at this step size its springs
    #                                                           give way under its own weight (trousers came out 2% too long); so
    #                                                           relieved it is within 1% of the length it was cut to (with less still it buckles at the hips)
    CREASE = 0.01                                             # how much of its stiffness cloth keeps where it is creased
    FIRM = 6                                                  # more passes for the springs of a waistband: it hardly stretches

    HELD = 3.0                                                # how hard (times its weight) a collar's fall is held down while it is sewn

    LAID = 0.2                                                # how much of the way back to its place a flat collar goes in a step while it is sewn

    def _laid(self):
        """The points of a flat collar and the places of front and back they were drafted on: (its points, the points of the cloth under each,
        their shares), or None. Until the seams are closed the collar goes with the cloth under it; left to itself it starts
        up as the shoulder closes, and may stay up."""
        kind = [self.rec["pieces"][p.inst.piece.name] for p in self.panels]
        on, tri, share = [], [], []
        for k, pn in enumerate(self.panels):
            if kind[k] != "flat":
                continue
            X, laid = self.start[self.off[k]:self.off[k + 1]], pn.inst.piece.flat["laid"]
            s = np.sign(X[:, 0].mean()) or 1.0
            q = np.c_[drafted_x(pn), pn.xy[:, 1]]
            w = _smooth(laid.behind(q), -12.0, 12.0)
            got = []
            for what, at in (("front", q), ("back", np.array([laid.back(p) for p in q]))):
                best = None
                for n, b in enumerate(self.panels):
                    if kind[n] != what:
                        continue
                    for half in ("a", "b") if b.inst.whole else ("a",):
                        t, u, far = _in_mesh(b.xy, b.tri, np.array([on_piece(b.inst, p, half) for p in at]))
                        if np.sign((self.start[t + self.off[n]] * u[:, :, None]).sum(1)[:, 0].mean()) == s and (best is None or far < best[0]):
                            best = far, t + self.off[n], u
                got.append(best)
            if None in got:
                raise DrapeError("%s: there is nothing under it" % pn.inst.piece.name)
            on.append(np.arange(self.off[k], self.off[k + 1]))
            tri.append(np.hstack([got[0][1], got[1][1]]))
            share.append(np.hstack([got[0][2] * (1 - w)[:, None], got[1][2] * w[:, None]]))
        if not on:
            return None
        on, tri, share = np.concatenate(on), np.vstack(tri), np.vstack(share)
        keep = self.label[on] == 2
        return on[keep], tri[keep], share[keep]

    def _lie(self, X, laid, n, off=3.5e-3):
        """Where the points of a flat collar are when it lies on the garment. n: straight out of the body, for each point."""
        return (X[laid[1]] * laid[2][:, :, None]).sum(1) + off * n[laid[0]]

    def _stage(self, X, V, h, seconds, gravity, drag, tag, sew=None, tick=None, rest_at=None, dt=1 / 900.0, held=None, laid=None, move=None):
        """seconds of cloth time. move(how far): the body turns its joints before every step (poses.py) and says how its skin went. tick(tag, how far, X) every 30 steps; rest_at: stop once nine tenths
        of the cloth moves slower than this (mm/s). held: points held down, for a collar not to turn up; laid: see _laid."""
        w, spr, bend, over = 1.0 / h["mass"], h["spr"], h["bend"], h["over"]
        pins = h.get("pins", ())
        skin, floor, grip, firm = h["skin"], h["floor"] * 1e-3, h.get("grip"), h.get("firm")
        steps = int(seconds / dt)
        keep, dt2 = math.exp(-drag * dt), dt * dt
        plates, gain = h.get("plates"), min(1.0, max(gravity, 0.05))      # (cloth relieved of its weight would stand off stiffer than it is)
        for s in range(steps):
            P = X.copy()
            drift = move((s + 1) / steps) if move is not None else None
            V[:, 1] -= 9.81 * gravity * dt
            if held is not None:
                V[held, 1] -= 9.81 * self.HELD * dt
            V *= keep
            sp = np.sqrt(np.einsum("ij,ij->i", V, V))
            V *= np.minimum(1.0, 3.0 / np.maximum(sp, 1e-9))[:, None]
            X += V * dt
            spr.solve(X, dt2)
            bend.solve(X, dt2)
            if plates is not None:
                plates.solve(X, dt2, gain)
            for _ in range(self.FIRM if firm else 0):
                firm[1].solve(X, dt2)
            if sew is not None:
                sew.solve(X, dt2, max(0.0, 1.0 - 1.25 * (s + 1) / steps))
            X[:, 1] = np.maximum(X[:, 1], floor)
            d, n = self.form.distance(X * 1000)
            pen = (skin - d) * 1e-3
            hit = np.where(pen > 0)[0]
            if len(hit):
                nh, ph = n[hit], np.minimum(pen[hit], 0.004)
                X[hit] += ph[:, None] * nh
                mv = X[hit] - P[hit]
                if drift is not None:                       # (cloth on an arm that rises goes with it)
                    mv = mv - drift(X[hit] * 1000) * 1e-3
                tan = mv - (mv * nh).sum(1)[:, None] * nh
                L = np.linalg.norm(tan, axis=1)
                hold = 0.35 * ph if grip is None else 0.35 * ph * grip[hit]
                X[hit] -= tan * np.minimum(1.0, hold / np.maximum(L, 1e-12))[:, None]
            for q, s_ in zip(h.get("legs", ()), (1.0, -1.0)):   # the other leg's cloth is in the way
                X[q, 0] = s_ * np.maximum(s_ * X[q, 0], LEG_APART)
            for o in over:
                if s % o.EVERY == 0:
                    o.find(X, n)
                o.solve(X, w)
            if laid is not None:
                X[laid[0]] += self.LAID * (self._lie(X, laid, n) - X[laid[0]])
            for i, p in pins:
                X[i] = P[i] + (p - P[i]) * min(1.0, 0.02 if sew is not None else 1.0)
            if h.get("middle") is not None:
                X[h["middle"], 0] = 0.0
            V = (X - P) / dt
            if s % 30 == 29:
                if not np.isfinite(X).all():
                    raise DrapeError("the cloth blew up while %s" % tag)
                if s % 300 == 299:
                    self.log("%s %.0f%%, cloth moving %.0f mm/s" % (tag, 100 * s / steps, 1000 * np.median(np.linalg.norm(V, axis=1))))
                if tick:
                    tick(tag, (s + 1) / steps, X)
                if rest_at and 1000 * np.percentile(np.linalg.norm(V, axis=1), 90) < rest_at:
                    break
        return X, V

    def run(self, sew_time=0.8, hang_time=1.6, tick=None):
        """Sew, then hang. Deterministic. Raises DrapeError if it blows up. tick: see _stage."""
        t0 = time.time()
        X = self.start * 1e-3
        d, n = self.form.distance(X * 1000)
        X = X + np.maximum(self.skin + 4 - d, 0)[:, None] * n * 1e-3
        w = 1.0 / self.mass
        loose = dict(pins=[(i, p * 1e-3) for i, p in self.pins], mass=self.mass, skin=self.skin, floor=self.floor,
                     spr=Springs(self.E, self._drawn(), 1.0 / self.stiff, w, push=0.02),
                     bend=Springs(self.B, self.brest, 1.0 / np.minimum(self.bstiff, 3 * FABRICS[self.rec["fabric"]]["bend"]), w),
                     over=[Over(a, b, self.tri, *d) for a, b, *d in self.over])      # (a stiff collar is worked while it is sewn)
        gap0 = np.linalg.norm(X[self.sew[:, 0]] - X[self.sew[:, 1]], axis=1)
        falls, laid = np.where(self.label == 2)[0], self._laid()
        X, V = self._stage(X, np.zeros_like(X), loose, sew_time, 0.05, 6.0, "sewing",
                           Springs(self.sew, gap0, np.full(len(self.sew), 1e-6), w), tick, held=falls if len(falls) else None, laid=laid)
        if laid is not None:                                  # the seams are closed: laid out once more, and smoothed down
            n = self.form.distance(X * 1000)[1]
            X[laid[0]] = self._lie(X, laid, n)
            V[laid[0]] = 0.0
        self.open_seams = np.sort(1000 * np.linalg.norm(X[self.sew[:, 0]] - X[self.sew[:, 1]], axis=1))
        self.open_seams = self.open_seams[:-3]                # (one corner where four edges meet is no open seam)
        h = self._hang_up()
        X = np.stack([np.bincount(self.weld, self.mass * X[:, c], h["nw"]) / h["mass"] for c in range(3)], 1)
        V = np.zeros_like(X)
        if len(falls):
            X, V = self._stage(X, V, h, hang_time * 0.15, 1.0, 5.0, "hanging", tick=tick, held=np.unique(self.weld[falls]))
        X, V = self._stage(X, V, h, hang_time * (0.45 if len(falls) else 0.6), 1.0, 1.5, "hanging", tick=tick)
        X, V = self._stage(X, V, h, hang_time * 0.2, 1.0, 5.0, "settling", tick=tick)
        X, V = self._stage(X, V, h, hang_time * 0.2, self.LIGHT, 12.0, "settling", tick=tick)
        self._done(X, V)
        self.seconds = time.time() - t0
        return self

    def _done(self, X, V):
        self.speed = 1000 * float(np.percentile(np.linalg.norm(V, axis=1), 90))
        self.welded = X * 1000
        self.pos = self.welded[self.weld]
        self.gap = self.form.distance(self.pos)[0]
        self._strain()

    def twin(self):
        """A copy to reshape and settle, leaving this one as it hangs."""
        t = copy.copy(self)
        t.panels = [copy.copy(p) for p in self.panels]
        if self.hung is not None:
            t.hung = dict(self.hung, **{k: copy.copy(self.hung[k]) for k in ("spr", "bend", "plates")}, over=[copy.copy(o) for o in self.hung["over"]])
            if t.hung["firm"]:
                t.hung["firm"] = (t.hung["firm"][0], copy.copy(t.hung["firm"][1]))
        return t

    # ---- an edit, on the cloth that hangs already
    @staticmethod
    def _fill(pn):
        """How every inner point of a panel follows its outline (Laplace): worked out once a mesh."""
        if pn.fill is None:
            N, E = len(pn.xy), _edges(pn.tri)[0]
            K = np.zeros((N, N))
            K[E[:, 0], E[:, 1]] = K[E[:, 1], E[:, 0]] = -1.0
            K[np.arange(N), np.arange(N)] = -K.sum(1)
            pn.fill = np.linalg.solve(K[pn.nb:, pn.nb:], -K[pn.nb:, :pn.nb])

    def ready(self, stop=lambda: False):
        """Work out ahead what the first edit needs (a second or two on trousers), until stop()."""
        for pn in self.panels:
            if stop():
                return
            self._fill(pn)

    def reshape(self, G):
        """This drape for the garment redrafted (an outline moved, some more ease), on the same mesh:
        every outline point at its place on the new outline, the inside carried along smoothly.
        Raises DrapeError when it is not made of the same pieces, or the mesh would fold: then it
        has to be draped anew."""
        if G.key != self.G.key:
            raise DrapeError("another garment")
        if (getattr(G, "cloth", None) or {}) != (getattr(self.G, "cloth", None) or {}):
            raise DrapeError("another cloth")
        new = {i.id: i for i in assemble3d.instances(G)}
        insts = [new.get(p.inst.id) for p in self.panels]
        if any(i is None or i.piece.name != p.inst.piece.name for i, p in zip(insts, self.panels)):
            raise DrapeError("other pieces")
        shapes = self._cut(insts)[0]
        flats = []
        for pn, i in zip(self.panels, insts):
            ring = shapes[id(i)].ring
            if [r.name for r, _, _ in ring] != [r.name for r, _, _ in pn.shape.ring]:
                raise DrapeError("%s has other edges" % i.piece.name)
            move = np.array([ring[k][0].point_at(ring[k][1] + u * (ring[k][2] - ring[k][1])) for k, u in pn.where]) - pn.xy[:pn.nb]
            self._fill(pn)
            xy = pn.xy + np.vstack([move, pn.fill @ move])
            side = lambda q: (q[pn.tri[:, 1]] - q[pn.tri[:, 0]], q[pn.tri[:, 2]] - q[pn.tri[:, 0]])
            twice = lambda e: e[0][:, 0] * e[1][:, 1] - e[0][:, 1] * e[1][:, 0]
            if (twice(side(xy)) < 0.12 * twice(side(pn.xy))).any():
                raise DrapeError("%s would fold" % i.piece.name)
            flats.append(xy)
        for pn, i, xy in zip(self.panels, insts, flats):
            pn.inst, pn.shape, pn.xy, pn.grain = i, shapes[id(i)], xy, np.asarray(i.grain, float)
        self.G, self.flat = G, np.vstack(flats)
        self._measure()
        return self

    def settle(self, seconds=0.5, drag=5.0, tick=None, rest_at=None):
        """Let the hung cloth go on from where it is (after reshape)."""
        h = self._hang_up()
        X, V = self._stage(self.welded * 1e-3, np.zeros_like(self.welded), h, seconds, self.LIGHT, drag, "settling", tick=tick, rest_at=rest_at)
        self._done(X, V)
        return self

    def _strain(self, pos=None):
        """Per triangle: how much the cloth is stretched, and the average of that round each point. A knit: in its
        most stretched direction. A woven: along its threads (the grain and across it); pulled on the bias it only
        shears, and no thread gets longer."""
        T, f, X = self.tri, self.flat, self.pos if pos is None else pos
        A = np.stack([f[T[:, 1]] - f[T[:, 0]], f[T[:, 2]] - f[T[:, 0]]], 2)
        D = np.stack([X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]], 2)
        F = D @ np.linalg.inv(A)
        C = np.einsum("nki,nkj->nij", F, F)
        if self.rec["fabric"] in ("knit", "fleece"):
            tr, dt = C[:, 0, 0] + C[:, 1, 1], np.linalg.det(C)
            self.tri_stretch = np.sqrt(tr / 2 + np.sqrt(np.maximum(tr * tr / 4 - dt, 0))) - 1.0
        else:
            g = np.array([p.grain for p in self.panels])[self.piece[T[:, 0]]]
            g = g / np.maximum(np.linalg.norm(g, axis=1), 1e-9)[:, None]
            c = np.c_[-g[:, 1], g[:, 0]]
            along, across = (np.sqrt(np.einsum("ni,nij,nj->n", v, C, v)) for v in (g, c))
            self.tri_stretch = np.maximum(along, across) - 1.0
        num, den = np.zeros(len(f)), np.zeros(len(f))
        for c in range(3):
            np.add.at(num, T[:, c], self.tri_stretch * self.area)
            np.add.at(den, T[:, c], self.area)
        self.stretch = num / np.maximum(den, 1e-12)

    def normals(self, welded=None, loose=None):
        """The cloth's outward direction at every flat point. loose: before it is sewn together."""
        w = np.arange(len(self.flat)) if loose is not None else self.weld
        X = loose if loose is not None else self.welded if welded is None else welded
        T = w[self.tri]
        n = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
        N = np.stack([np.bincount(T.ravel(), np.repeat(n[:, c], 3), len(X)) for c in range(3)], 1)
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]
        return N[w]

    def drawn(self, pos, nor):
        """Where to draw the cloth: what lies on other cloth a little further out, so that a sharp ridge below does
        not show through between its points; and where an edge of a triangle cuts a corner of the body, its ends out
        by as much."""
        k = (self.label >= 2) & ~self.crease
        X = pos + np.where(k, 2.0, 0.0)[:, None] * nor
        if not hasattr(self, "_mids"):
            self._mids = np.unique(np.sort(np.vstack([self.tri[:, [0, 1]], self.tri[:, [1, 2]], self.tri[:, [2, 0]]]), axis=1), axis=0)
        E, W = self._mids, self.weld
        for _ in range(3):
            d, n = self.form.distance((X[E[:, 0]] + X[E[:, 1]]) / 2)
            low = np.where(d < self.CLEAR)[0]
            if not len(low):
                break
            low = low[np.argsort(-d[low])]                # (the deepest last: of several it decides)
            push = np.zeros((W.max() + 1, 3))
            by = (np.minimum(self.CLEAR - d[low], 8.0))[:, None] * n[low]
            push[W[E[low, 0]]] = by
            push[W[E[low, 1]]] = by
            X = X + push[W]
        return X

    CLEAR = 1.0                                               # mm the middle of an edge is drawn off the body

    def round_body(self, h):
        """The length of the body's cloth (front, back, side panels; not what is folded back) round the body at height h (mm)."""
        on = [k for k, p in enumerate(self.panels) if self.rec["pieces"][p.inst.piece.name] in ("front", "back", "side", "skirt")]
        T = self.tri[np.isin(self.piece[self.tri[:, 0]], on) & (self.label[self.tri] == 0).all(1)]
        X = self.pos[T]
        a = X[:, :, 1] - h
        cut = []
        for i, j in ((0, 1), (1, 2), (2, 0)):
            c = a[:, i] * a[:, j] < 0
            t = np.where(c, a[:, i] / np.where(c, a[:, i] - a[:, j], 1.0), 0.0)
            cut.append(np.where(c[:, None], X[:, i] + t[:, None] * (X[:, j] - X[:, i]), 0.0))
        n = np.stack([a[:, i] * a[:, j] < 0 for i, j in ((0, 1), (1, 2), (2, 0))], 1)
        ok = n.sum(1) == 2
        first = n[ok].argmax(1)
        last = 2 - n[ok][:, ::-1].argmax(1)
        Q = np.stack(cut, 1)[ok]
        r = np.arange(len(Q))
        return float(np.linalg.norm(Q[r, first] - Q[r, last], axis=1).sum())

    def underarm(self):
        """Height of the lowest point of the armholes (mm)."""
        low = [self.pos[self.off[k]:self.off[k + 1]][p.own[id(r)][1], 1].min() for k, p in enumerate(self.panels)
               if self.rec["pieces"][p.inst.piece.name] in ("front", "back", "side") for r, _, _ in p.shape.ring if r.name == "armhole"]
        return float(min(low)) if low else None

    def seam_lines(self):
        """Pairs of points along every seam, to draw."""
        out = []
        for ka, ia, kb, ib in self.seams:
            i = ia + self.off[ka]
            out.append(np.c_[i[:-1], i[1:]])
        for p, o in zip(self.panels, self.off):               # the free edges of a lapel, a collar, a flap
            r = np.arange(p.nb)
            e = np.c_[r, np.roll(r, -1)] + o
            on = (self.label[e] >= 2) | self.crease[e]
            out.append(e[on.all(1) & (self.label[e] >= 2).any(1)])
        S = np.vstack(out)
        return S[S[:, 0] != S[:, 1]]

    def problems(self):
        p = []
        if self.belted and self.rec["belt"][1]:
            tight = self.belted[3] / self.waist_on_form - 1
            if tight < -0.04:
                p.append("the %s was measured as %.0f mm, but the form is %.0f mm round there" % (
                    self.rec["belt"][1].replace("_", " "), self.belted[3], self.waist_on_form))
        deep = np.sort(self.gap)[min(6, len(self.gap) - 1)]        # (a point or two in the crease of the crotch is nothing)
        if deep < -2.0:
            p.append("cloth %.0f mm inside the body" % -deep)
        if self.open_seams.max() > 12:
            p.append("a seam still %.0f mm open when it was closed" % self.open_seams.max())
        if self.speed > 60:
            p.append("not settled (%.0f mm/s)" % self.speed)
        for k, q in enumerate(self.panels):                       # a flat collar lies on the garment, all the way round
            if self.rec["pieces"][q.inst.piece.name] == "flat":
                X, lab = self.pos[self.off[k]:self.off[k + 1]], self.label[self.off[k]:self.off[k + 1]]
                body = [n for n, b in enumerate(self.panels) if self.rec["pieces"][b.inst.piece.name] in ("front", "back")]
                under = self.pos[np.isin(self.piece, body)]
                far = np.sqrt(np.array([((under - v) ** 2).sum(1).min() for v in X[lab == 2][::3]]))
                if np.percentile(far, 90) > 20.0:
                    p.append("the flat collar stands %.0f mm off the garment" % np.percentile(far, 90))
        return p


# ------------------------------------------------------------------ making the preview

def _painted(D, names):
    """Pockets, buttons, zips, belt loops on the cloth, as in the design window: (points, directions, colours, triangles), the same for
    the linings and facings behind it, and what is still left out."""
    import live
    import pane3d
    import trim3d
    cloth, trim = pane3d.Cloth(live.scene(D, 0, "settled")), trim3d.Trim(D.G)
    colour = lambda n: pane3d.PALETTE[names.index(n) % len(pane3d.PALETTE)]
    inner = " ".join(n for n, _, _ in trim.inner)
    left = [w for w in D.left_out() if not (w == "pockets" and any(s.kind in ("patch", "flap", "welt") for s in trim.shapes)
                                            or w == "lining" and "LINING" in inner or w == "facings" and "FACING" in inner
                                            or w.startswith("fly") and trim.fly)]

    def joined(items):
        items = [i for i in items if len(i[2])]
        if not items:
            return None
        o = np.cumsum([0] + [len(i[0]) for i in items])
        return (np.vstack([i[0] for i in items]), np.vstack([i[1] for i in items]),
                np.vstack([np.broadcast_to(i[3], (len(i[0]), 3)) for i in items]), np.vstack([i[2] + k for i, k in zip(items, o)]))
    return joined(trim.items(cloth, colour)), joined(trim.inside_items(cloth, colour)), left


def drape_garment(job):
    """(garment, measurements file, whose[, pose of poses.py]) -> what the viewer needs. Runs in its own process."""
    key, path, label, pose = (*job, None)[:4]
    import wardrobe as W
    raw, m = W.load_measurements(path)
    form = Form(m)
    key, *fixes = key.split(":")
    if fixes:                                               # tee:chest_ease=-80
        own = {k: float(v) for k, v in (f.split("=") for f in fixes)}
        raw = dict(raw, adjust_garment={key: own})
        label += ", " + ", ".join("%s %+.0f mm" % (k.replace("_", " "), v) for k, v in own.items())
    G = W.build_garment(key, raw, m)
    D, said, down = Drape(G, form).run(), None, np.zeros(3)
    if pose and pose != "stand":
        import poses
        stands, D = D, poses.move(D, pose)
        said, down = " ".join(poses.report(stands, D)[0]) + " " + poses.GUIDE, np.array([0.0, D.form.drop(), 0.0])
    low = lambda t: t and (t[0] - down, *t[1:])              # (in a pose the hips stay where they are: the feet go on the floor)
    names = [p.name for p in G.pieces]                       # (one colour a piece, the design window's: a left and a right front alike)
    of = np.array([names.index(p.inst.piece.name) for p in D.panels])
    paint, inner, left = _painted(D, names)
    import sewn
    # (the body drawn is the one it hangs on: D.form is pressed in by a waistband, and has a head in a hood)
    return dict(trust=said or sewn.checked(raw, key), key=key, title=G.title + (": " + poses.POSES[pose][0].lower() if said else ""), who=label,
                pos=D.drawn(D.pos, D.normals()) - down, tri=D.tri, normal=D.normals(), flat=D.flat, piece=of[D.piece],
                pieces=[n.title() for n in names], paint=low(paint), inside=low(inner), stretch=D.stretch, gap=D.gap,
                seams=D.seam_lines(), body=low(D.form.mesh()), problems=poses.problems(D) if said else D.problems(), seconds=D.seconds, speed=D.speed,
                open=float(D.open_seams.max()), knit=D.rec["fabric"] in ("knit", "fleece"),
                belt=D.belted and D.belted[2:], levels=D.form.levels, left_out=left)


def _try(job):
    """drape_garment, or why it could not be done: one garment's trouble leaves the others."""
    if sys.stdout is None:                                 # a windowed .exe has no console
        sys.stdout = open(os.devnull, "w")
    try:
        return drape_garment(job)
    except (DrapeError, ValueError) as ex:
        return dict(key=job[0].partition(":")[0], who=job[2], error=str(ex))
    except Exception as ex:                                # noqa: BLE001 - reported, not hidden
        return dict(key=job[0].partition(":")[0], who=job[2], error="%s: %s" % (type(ex).__name__, ex))


def drape_all(jobs, workers=None, progress=None, stopped=None):
    """Every job, in processes of their own. progress(done, total) after each; stopped() True
    ends the work within half a second and returns None."""
    from live import one_thread
    n = min(len(jobs), workers or max(1, (os.cpu_count() or 2) // 3))
    out = {}
    with one_thread():
        pool = multiprocessing.Pool(n)
    with pool:                  # (leaving the block ends its processes)
        wait = {k: pool.apply_async(_try, (job,)) for k, job in enumerate(jobs)}
        while wait:
            if stopped and stopped():
                return None
            for k in [k for k, r in wait.items() if r.ready()]:
                out[k] = wait.pop(k).get()
                if progress:
                    progress(len(out), len(jobs))
            time.sleep(0.1)
    return [out[k] for k in range(len(jobs))]


def main(argv=None):
    import wardrobe as W
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("garments", nargs="*", help="garment[:correction=mm][@file.json], e.g. tee:chest_ease=-80; any "
                    "of: " + ", ".join(RECIPES))
    ap.add_argument("--measurements", default=W.default_measurements())
    ap.add_argument("--name", help="whose measurements they are (shown in the view)")
    ap.add_argument("--pose", action="append", default=[], metavar="POSE", help="on a body in this pose too, shown after the standing one (poses.py: arms_forward, "
                    "arms_up, sit, knee_bend, stride); may be given more than once. A .glb or .obj holds one garment: the last")
    ap.add_argument("--out", default=os.path.join(PROJECT, "out", "3d", "preview.html"))
    ap.add_argument("--talk", metavar="FOLDER", help="(for the app) write status.json there after each garment; "
                    "stop when a file called stop appears in it")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    print("Measurements: %s" % a.measurements)
    jobs = []
    for g in a.garments or ["tee"]:
        key, _, f = g.partition("@")
        path = f or a.measurements
        jobs += [(key, path, a.name or os.path.splitext(os.path.basename(path))[0].replace("_", " "), p) for p in [None] + a.pose]
    if a.pose:
        import poses
        for p in a.pose:
            if p not in poses.POSES:
                raise SystemExit("there is no pose %r; there are: %s" % (p, ", ".join(poses.POSES)))

    def tell(**kw):
        if a.talk:
            tmp = os.path.join(a.talk, "status.tmp")
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(kw, f)
            for _ in range(20):                            # the app may be reading it just now
                try:
                    os.replace(tmp, os.path.join(a.talk, "status.json"))
                    return
                except PermissionError:
                    time.sleep(0.05)
    stop = os.path.join(a.talk, "stop") if a.talk else None
    res = drape_all(jobs, progress=lambda n, of: tell(done=n, total=of),
                    stopped=(lambda: os.path.exists(stop)) if stop else None)
    if res is None:
        print("stopped")
        return 2
    lines = []
    for r in res:
        if r.get("error"):
            lines.append("%s: %s" % (r["key"], r["error"]))
        else:
            lines.append("%-13s %-15s %5d points, %4.0f s, widest seam gap when closed %.1f mm, deepest %.1f mm, stretch "
                         "95%% of cloth under %.1f%%  %s" % (
                             r["key"], r["who"], len(r["pos"]), r["seconds"], r["open"], r["gap"].min(),
                             100 * np.percentile(r["stretch"], 95), "; ".join(r["problems"]) or "ok"))
    print("\n".join(lines))
    good = [r for r in res if not r.get("error")]
    if good:
        import view3d
        print(view3d.write(a.out, good[-1:] if a.pose and a.out.lower().endswith((".glb", ".obj")) else good))
    tell(done=len(jobs), total=len(jobs), lines=lines, shown=[r["key"] for r in good],
         errors={r["key"]: r["error"] for r in res if r.get("error")})
    return 0 if good else 1


# ------------------------------------------------------------------ selftest

def selftest():
    import wardrobe as W
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    from live import one_thread
    with one_thread():                                      # the whole drapes, beside the checks below
        ex = concurrent.futures.ProcessPoolExecutor(6)
        page = ex.submit(drape_garment, ("shorts", os.path.join(MODELS, "mens_sample.json"), "sample man"))
        more = [ex.submit(_drapes, k) for k in ("sport_coat", "shirt", "hoodie")]
        worn = [ex.submit(_waist_and_darts, *a) for a in (("jeans", "mens_sample"), ("skirt", "womens_sample"), ("womens_shirt", "womens_sample"))]
        chest = [ex.submit(_too_small, c) for c in (0.0, 200.0)]
    # a hanging strip: 20 weights on a line, each spring carries what is below it
    n, m, k, dt = 20, 0.002, 40.0, 1 / 900.0
    X = np.c_[np.zeros(n + 1), -np.arange(n + 1) * 0.02, np.zeros(n + 1)]
    w = np.r_[0.0, np.full(n, 1 / m)]
    P = np.c_[np.arange(n), np.arange(1, n + 1)]
    S = Springs(P, np.full(n, 0.02), np.full(n, 1 / k), w)
    V = np.zeros_like(X)
    for _ in range(9000):
        Q = X.copy()
        V[1:, 1] -= 9.81 * dt
        V *= math.exp(-6 * dt)
        X += V * dt
        S.solve(X, dt * dt)
        V = (X - Q) / dt
    want = m * 9.81 / k * n * (n + 1) / 2
    got = -X[-1, 1] - 0.02 * n
    check(abs(got / want - 1) < 0.05, "a strip hung by one end stretches %.1f mm under its own weight (by hand: %.1f)" % (
        1000 * got, 1000 * want))
    # a cut: a 100 x 60 piece cut across at 20 keeps the big part; a dart takes its wedge out
    import drafting
    pc = drafting.Piece("T", "TEST", [(0, 0), (100, 0), (100, 60), (0, 60)], [10] * 4, [("self", 1, "single")],
                        edges=["top", "right", "hem", "left"])
    pc.id, pc.grain = "T1", (np.array([10.0, 10.0]), np.array([10.0, 50.0]))
    G = type("G", (), {"pieces": [pc]})()
    one = Shape(assemble3d.instances(G)[0])
    a0 = one.area()
    e = one.cut("cut", [(-30, 20), (130, 20)], "big")
    d = one.cut("dart", [(40, 60), (50, 35), (60, 60)], "big")
    top = next(r for r in assemble3d.runs_of(one.inst) if r.name == "top")
    check(abs(e.length - 100) < 1e-6 and abs(d.length - 2 * math.hypot(10, 25)) < 1e-6 and a0 == 6000
          and abs(one.area() - (4000 - 250)) < 1e-6 and not one.has(top, [50.0])[0],
          "a piece cut across keeps its big part, a dart takes its wedge out: %.0f of %.0f mm2" % (one.area(), a0))
    raw, m_ = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
    form = Form(m_)
    bad = []
    from garments import BUILDERS
    if set(RECIPES) != set(BUILDERS):
        bad.append("no recipe for %s" % sorted(set(BUILDERS) - set(RECIPES)))
    for key in RECIPES:
        G = W.build_garment(key, raw, m_)
        D = Drape(G, form)
        half = np.sort(np.round(D.start[:, 0], 0))
        if abs(half[0] + half[-1]) > 3:
            bad.append("%s starts lopsided" % key)
        far = max(np.linalg.norm(D.start[ia + D.off[ka]] - D.start[ib + D.off[kb]], axis=1).max()
                  for ka, ia, kb, ib in D.seams)
        if far > 260:
            bad.append("%s has a seam %.0f mm apart before sewing: turned end for end?" % (key, far))
    check(not bad, "all %d garments mesh whole and are placed evenly round the form %s" % (len(RECIPES), "; ".join(bad)))
    # designs that once could not be draped: an edge pulled past the centre line, an opening's end off the side piece
    import design
    bad = []
    for key, pulls in (("muslin_bodice", (("BACK", "cb", (-21.0, -1.0)), ("BACK", "cb", (20.0, 0.0)))), ("shorts", (("FRONT", "side", (15.0, 6.0)), ("BACK", "side", (15.0, -8.0)))),
                       ("jeans", (("FRONT", "side", (12.0, 0.0)), ("FRONT", "waist", (3.0, 9.0))))):
        pcs = {p.name: p for p in W.build_garment(key, raw, m_).pieces}
        for name, edge, d in pulls:
            for u in (0.0, 0.5, 1.0):
                r = max(pcs[name].edge_runs(edge), key=len)
                at = np.asarray(r[0], float) + (np.asarray(r[-1], float) - r[0]) * u
                cfg = copy.deepcopy(raw)
                design.store(cfg, key, {}, [{"piece": name, "at": at.tolist(), "d": list(d), "r": 150.0, "move": "fit"}])
                try:
                    Drape(W.build_garment(key, cfg, m_), form)
                except Exception as ex:                    # noqa: BLE001 - reported
                    bad.append("%s %s.%s: %s %s" % (key, name, edge, type(ex).__name__, ex))
    check(not bad, "reshaped at the centre back, the pocket and the waist they still go on the body %s" % "; ".join(bad[:3]))
    D = Drape(W.build_garment("tee", raw, m_), form).run(sew_time=0.8, hang_time=0.9)
    p = [q for q in D.problems() if "settled" not in q]
    check(not p, "the tee sews shut and hangs on the form: seams within %.1f mm, cloth never deeper than %.1f mm %s" % (
        D.open_seams.max(), max(0.0, -D.gap.min()), "; ".join(p)))
    with ex:
        band, elastic, bust = (w.result() for w in worn)
        fits, small = (c.result() for c in chest)
        more = [w for w in (f.result() for f in more) if w]
    check(not more, "a shirt (yoke, cuffs, its collar folded over the stand), a sport coat (side panels, two-piece sleeves, the lapel folded "
          "back, a notched collar) and a hoodie (worn up, the face free) sew shut and hang, as wide round the chest as drafted %s" % "; ".join(more))
    check(not band["bad"] and abs(band["waist"] - band["cut"]) <= 5.0 and band["sides"] and abs(band["cut"] - band["pattern"]) < 1.0,
          "jeans (back yoke, darts, pocket corner): the waistband is %.0f mm round the body, cut %.0f, each half on its own leg; the darts' "
          "legs meet %s" % (band["waist"], band["cut"], band["bad"]))
    check(band["long"] < 1.0 and bust["long"] < 1.0, "hung, cloth is as long as it was cut: along the grain %+.1f %% (jeans), %+.1f %% (women's shirt)" % (band["long"], bust["long"]))
    check(0 < band["crotch"] < 0.06 and band["crossed"] <= 0.0,
          "the jeans' crotch: its seam is stretched %.1f %% from waist to waist, and neither leg's cloth is on the other's side (at least %.1f mm from the middle)" % (
              100 * band["crotch"], -band["crossed"]))
    check(*_page_whole(page.result()))
    check(max(band["sunk"], elastic["sunk"], bust["sunk"]) < 0, "no edge of the cloth is drawn inside the body, not where the legs meet either (at least %.1f mm outside it)"
          % -max(band["sunk"], elastic["sunk"], bust["sunk"]))
    check(not elastic["bad"] and abs(elastic["waist"] / elastic["pattern"] - 1) < 0.05 and elastic["cut"] > 1.25 * elastic["pattern"] and elastic["gap"] < 16,
          "a skirt's elastic casing gathers from %.0f to %.0f mm round a waist of %.0f, at most %.0f mm off the body %s" % (
              elastic["cut"], elastic["waist"], elastic["pattern"], elastic["gap"], elastic["bad"]))
    check(not bust["bad"] and len(bust["tips"]) == 2 and max(abs(a - b) for a, b in bust["tips"]) < 12.0,
          "a women's shirt: its bust darts end %s mm below the bust point on the body, drafted %.0f %s" % (
              " and ".join("%.0f" % a for a, _ in bust["tips"]), bust["tips"][0][1] if bust["tips"] else 0, bust["bad"]))
    check(fits[1] < 1.0 and abs(small[1] - small[0]) < 4.0,
          "a T-shirt drafted for a chest 200 mm smaller has to stretch %.1f%% round the chest and does, %.1f%%; the "
          "person's own does not (%.1f%%)" % (small[0], small[1], fits[1]))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def _page_whole(r):
    """The web page of one draped garment: everything filled in, its numbers there and in range, the pockets painted."""
    import base64
    import tempfile
    import view3d
    from pane3d import PALETTE
    with tempfile.TemporaryDirectory() as d:
        with open(view3d.write(os.path.join(d, "p.html"), [r]), encoding="utf-8") as f:
            text = f.read()
    a = text.index("[{", text.index("<script"))
    s = json.JSONDecoder().raw_decode(text[a:])[0][0]
    get = lambda q, t: np.frombuffer(base64.b64decode(q), t)
    n, tri, own = len(get(s["pos"], "<f4")) // 3, get(s["tri"], "<u4"), get(s["piece"], "<f4")
    q, on = get(s["paint"]["pos"], "<f4").reshape(-1, 3), get(s["paint"]["tri"], "<u4")
    ok = (n and tri.max() < n and own.max() < len(r["pieces"]) and all(np.isfinite(get(s[k], "<f4")).all() for k in ("pos", "nor", "stretch", "gap"))
          and len(on) and on.max() < len(q) and np.isfinite(q).all() and "%%%d;return i==0?" % len(PALETTE) in text and "/*" not in text[:a].split("<script")[1]
          and "pockets" not in r["left_out"])
    q, on2 = get(s["inside"]["pos"], "<f4").reshape(-1, 3), get(s["inside"]["tri"], "<u4")
    ok = ok and len(on2) and on2.max() < len(q) and np.isfinite(q).all()            # (the front pockets' bags)
    P, V, N = (get(s[k], "<f4").reshape(-1, 3) for k in ("pos", "bpos", "bnor"))    # the waistband lies on the skin that is drawn, not under it
    near = np.concatenate([((P[i:i + 400, None] - V[None]) ** 2).sum(2).argmin(1) for i in range(0, len(P), 400)])
    under = int((((P - V[near]) * N[near]).sum(1) < -1.0).sum())
    return ok and not under and not r["left_out"], ("the web page of the shorts: %d points of cloth in the window's %d colours, %d of them under the skin, pockets and button "
                                                    "painted (%d triangles), left out: %s" % (n, len(PALETTE), under, len(on) // 3, ", ".join(r["left_out"]) or "nothing"))


def _drapes(key):
    """What is wrong with this garment's drape on the sample man, "" when nothing."""
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
    try:
        D = Drape(W.build_garment(key, raw, m), Form(m)).run(sew_time=0.8, hang_time=0.9)
    except DrapeError as ex:
        return "%s: %s" % (key, ex)
    bad = [q for q in D.problems() if "settled" not in q] + _neck_faults(D)
    want = dict(D.G.finished)["chest"]
    got = D.round_body(D.underarm() - 12.0)
    if abs(got / want - 1) > 0.05 and not any("lapel" in p.inst.piece.edges for p in D.panels):      # (open between the lapels there)
        bad.append("%.0f mm round below the underarm, drafted %.0f" % (got, want))
    return "; ".join("%s: %s" % (key, q) for q in bad)


def _neck_faults(D):
    """What is wrong with a collar, a lapel or a hood on the body, in words."""
    bad = []
    of = lambda name: [(p, D.pos[D.off[k]:D.off[k + 1]], D.label[D.off[k]:D.off[k + 1]]) for k, p in enumerate(D.panels) if p.inst.piece.name == name]
    back = np.vstack([X for p, X, _ in of("BACK") + of("YOKE")])
    nape = float(back[np.abs(back[:, 0]) < 12, 1].max())       # the neck seam at the centre back
    for p, X, lab in of("COLLAR"):
        x = drafted_x(p)
        cb = np.abs(x) < 12
        top, low = float(X[cb, 1].max()), float(X[cb & (lab == 2), 1].min())
        if not (top > nape + 18 and low < nape - 2):
            bad.append("the collar stands %.0f mm above the neck seam and falls to %.0f" % (top - nape, low - nape))
    for p, X, lab in of("CUFF"):                              # lapped, its pleats folded: as wide as the drafted cuff without its underlap
        q = p.own[id(next(r for r, _, _ in p.shape.ring if r.name == "sleeve edge"))][1]
        got, want = float(np.linalg.norm(np.diff(X[q], axis=0), axis=1).sum()), float(np.ptp(p.xy[:, 0]))
        if abs(got / want - 1) > 0.06 or np.ptp(p.xy[:, 0]) > np.ptp(p.inst.outline[:, 0]) - 10:
            bad.append("a cuff %.0f mm round where it is sewn on, cut %.0f" % (got, want))
    for p, X, lab in of("COLLAR STAND") + of("STAND COLLAR"):
        cb = np.abs(p.xy[:, 0]) < 12
        if np.ptp(X[cb, 1]) < 0.85 * np.ptp(p.xy[cb, 1]):
            bad.append("the collar stand has fallen over")
    for p, X, lab in of("FRONT"):
        if (lab == 2).any():
            under, over = X[lab == 0], X[lab == 2]
            k = np.array([int(np.argmin(((under - q) ** 2).sum(1))) for q in over])
            n = D.form.distance(under[k])[1]
            if np.percentile(((over - under[k]) * n).sum(1), 20) < 0.5 or np.abs(over[:, 0]).max() < 90:
                bad.append("the lapel is not folded back onto the front")
    hood = [X[p.own[id(r)][1]] for p, X, _ in of("HOOD") for r, _, _ in p.shape.ring if r.name == "face"]
    if hood:
        c, r = D.form.head
        eyes = np.array([np.interp(c[1], X[np.argsort(X[:, 1]), 1], X[np.argsort(X[:, 1]), 0]) for X in hood])
        brow = max(float(X[:, 1].max()) for X in hood)
        if abs(eyes[0] - eyes[1]) < 90 or brow < c[1] + 0.3 * r[1]:
            bad.append("the hood hides the face (%.0f mm open at the eyes)" % abs(eyes[0] - eyes[1]))
    return bad


def _waist_and_darts(key, who):
    """A drape's finished waist and darts, to compare with the pattern."""
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(MODELS, who + ".json"))
    G = W.build_garment(key, raw, m)
    form = Form(m)
    D = Drape(G, form).run()
    out = dict(bad="; ".join(q for q in D.problems() if "settled" not in q), waist=0.0, cut=0.0, pattern=dict(G.finished).get("waist", 0.0),
               sides=True, tips=[], gap=0.0)
    long = lambda X: float(np.linalg.norm(np.diff(X, axis=0), axis=1).sum())
    for k, p in enumerate(D.panels):
        band = D.rec["pieces"][p.inst.piece.name] == "waistband"
        for r, _, _ in p.shape.ring:
            if r.name == "fold" and (band or any(r is c for c in D.casing)):          # the finished upper edge
                ids = p.own[id(r)][1]
                out["waist"] += long(D.pos[ids + D.off[k]])
                out["cut"] += long(p.xy[ids])
                out["gap"] = max(out["gap"], float(D.gap[ids + D.off[k]].max()))
                if band:                                      # (x > 0: the wearer's left)
                    out["sides"] &= (D.pos[ids + D.off[k], 0].mean() > 0) == ("LEFT" in p.inst.piece.name)
        for q in dart_paths(p.inst.piece):
            for half in "ab" if p.inst.whole else "a":
                tip, a, b = (int(np.argmin(np.hypot(*(p.xy - on_piece(p.inst, v, half)).T))) + D.off[k] for v in (q[1], q[0], q[2]))
                if np.linalg.norm(D.pos[a] - D.pos[b]) > 1.0:
                    out["bad"] += "; a dart of %s is open" % p.inst.piece.name
                if m.get("apex_depth") and abs(q[1][0] - q[0][0]) > abs(q[1][1] - q[0][1]):
                    out["tips"].append((form.chest - D.pos[tip, 1], q[1][1] - m["apex_depth"]))
    if not out["pattern"]:
        out["pattern"] = D.belted[3]
    T, f, X = D.tri, D.flat, D.pos
    g = np.array([p.grain for p in D.panels])[D.piece[T[:, 0]]]
    g = g / np.linalg.norm(g, axis=1)[:, None]
    A = np.stack([f[T[:, 1]] - f[T[:, 0]], f[T[:, 2]] - f[T[:, 0]]], 2)
    B = np.stack([X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]], 2)
    along = np.linalg.norm(np.einsum("nij,nj->ni", B @ np.linalg.inv(A), g), axis=1) - 1
    N = D.drawn(D.pos, D.normals())
    out["sunk"] = max(-float(D.form.distance((N[T[:, i]] + N[T[:, (i + 1) % 3]]) / 2)[0].min()) for i in range(3))
    out["long"] = 100 * float((along * D.area).sum() / D.area.sum())
    out["crotch"], out["crossed"] = _crotch(D)
    return out


def _crotch(D):
    """How much a trouser's crotch seam is stretched from waist to waist (share), and how far either leg's cloth is on the
    other's side (mm)."""
    cut, hung, crossed = 0.0, 0.0, -1e9
    for k, p in enumerate(D.panels):
        if not D.rec["pieces"][p.inst.piece.name].startswith("leg"):
            continue
        x = D.pos[D.off[k]:D.off[k + 1], 0].copy()
        side = np.sign(np.median(x))
        for r, _, _ in p.shape.ring:
            if r.name in ("cf", "crotch", "seat seam") and id(r) in p.own:
                ids = p.own[id(r)][1]
                x[ids] = side                                 # (the seam itself belongs to both)
                cut += float(np.linalg.norm(np.diff(p.xy[ids], axis=0), axis=1).sum())
                hung += float(np.linalg.norm(np.diff(D.pos[ids + D.off[k]], axis=0), axis=1).sum())
        crossed = max(crossed, float((-side * x).max()))
    return (hung / cut - 1, crossed) if cut else (0.0, 0.0)


def _too_small(cut):
    """(needed, found) stretch %% round the chest of a T-shirt drafted `cut` mm too small."""
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
    form = Form(m)
    less = {k: m[k] - cut for k in ("chest", "bust", "waist_body")}
    G = W.build_garment("tee", dict(raw, **less), dict(m, **less))
    D = Drape(G, form).run()
    T, f, X = D.tri, D.flat, D.pos
    A = np.stack([f[T[:, 1]] - f[T[:, 0]], f[T[:, 2]] - f[T[:, 0]]], 2)
    B = np.stack([X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]], 2)
    across = np.linalg.norm((B @ np.linalg.inv(A))[:, :, 0], axis=1) - 1
    at = (np.abs(X[T].mean(1)[:, 1] - form.chest + 15) < 30) & (D.piece[T[:, 0]] < 2)
    need = (m["chest"] + 2 * math.pi * SKIN) / dict(G.finished)["chest"] - 1
    return 100 * need, 100 * float((across[at] * D.area[at]).sum() / D.area[at].sum())


if __name__ == "__main__":
    sys.exit(main())
