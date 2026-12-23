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
stretch comes from FABRICS: our own round-number guesses until swatches are measured (3D-12),
so read the picture for where cloth is tight or loose, not for exact percentages.

Not modelled yet: cloth against cloth, pockets, facings, collars, linings, interfacing.

    python tools\\drape.py tee muslin_pants            (writes out\\3d\\preview.html)
    python tools\\drape.py --selftest
"""
import argparse
import concurrent.futures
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
           "woven": dict(weight=150.0, along=3000.0, across=3000.0, bend=1.2)}

# what is draped, and how each piece is placed. crop: cloth folded away is left out (the
# folded half of a band, a casing); pin: an edge pinned shut that no step sews; belt: an edge
# drawn in to a girth of the body, and held at its height, by elastic or a ribbon
RECIPES = {
    "tee": dict(fabric="knit", pieces={"FRONT": "front", "BACK": "back", "SLEEVE": "sleeve", "NECKBAND": "band",
                                       "SLEEVE BAND": "band"}),
    "sweatshirt": dict(fabric="fleece", pieces={"FRONT": "front", "BACK": "back", "SLEEVE": "sleeve",
                                                "NECKBAND": "band", "CUFF": "band", "HEM BAND": "band"}),
    "muslin_top": dict(fabric="woven", pieces={"FRONT": "front", "BACK": "back", "SLEEVE": "sleeve"},
                       pin=[("FRONT", "cf")]),
    "muslin_pants": dict(fabric="woven", pieces={"FRONT": "leg front", "BACK": "leg back"},
                         belt=("waist", "pant_waist")),
    "skirt": dict(fabric="woven", pieces={"FRONT AND BACK": "skirt"}, crop={"FRONT AND BACK": 0.0},
                  belt=("waist", "waist_body")),
}


class DrapeError(RuntimeError):
    pass


# ------------------------------------------------------------------ 1. mesh

class Panel:
    """One instance as a flat mesh: xy (drafted mm, y down), tri, and the vertex at each
    sampled arc of each edge run."""


def _crop(P, y):
    return P if y is None else np.c_[P[:, 0], np.maximum(P[:, 1], y)]


def seam_pairs(g, insts):
    """Seams between the draped pieces: [(run A, arcs A, run B, arcs B)], the same number of
    points on both sides between the same match points."""
    keep, out = {id(i) for i in insts}, []
    for s in g.seams:
        A, B = s.sides
        if id(A.run.inst) not in keep or id(B.run.inst) not in keep:
            continue
        ua, ub = [0.0], [0.0]
        for (a0, b0), (a1, b1) in zip(s.points, s.points[1:]):
            n = max(1, int(round(max(a1 - a0, b1 - b0) / H)))
            ua += list(a0 + (a1 - a0) * np.arange(1, n + 1) / n)
            ub += list(b0 + (b1 - b0) * np.arange(1, n + 1) / n)
        out.append((A.run, np.array([A.arc(u) for u in ua]), B.run, np.array([B.arc(u) for u in ub])))
    return out


def mesh_panel(inst, arcs, crop=None):
    """arcs: {run: [arc, ...]} the seam points that must be vertices."""
    from matplotlib.path import Path
    from matplotlib.tri import Triangulation
    pts, own = [], {}
    runs = [r for r in assemble3d.runs_of(inst) if r.kind == "outline"]
    for r in runs:
        S = [0.0, r.length] + list(arcs.get(id(r), []))
        d = np.diff(r.pts, axis=0)
        ang = np.degrees(np.arctan2(d[:, 1], d[:, 0]))
        turn = np.abs((np.diff(ang) + 180) % 360 - 180)
        S += [float(r.cum[i + 1]) for i in np.where(turn > 20)[0]]
        S = np.unique(np.round(np.clip(S, 0, r.length), 6))
        full = [S[0]]
        for a, b in zip(S, S[1:]):
            n = max(1, int(round((b - a) / H)))
            full += list(a + (b - a) * np.arange(1, n + 1) / n)
        P = _crop(np.array([r.point_at(s) for s in full]), crop)
        ids = []
        for p in P:
            if pts and np.hypot(*(pts[-1] - p)) < 0.3 * H:
                ids.append(len(pts) - 1)
            else:
                pts.append(p)
                ids.append(len(pts) - 1)
        own[id(r)] = (np.array(full), np.array(ids))
    while len(pts) > 3 and np.hypot(*(pts[-1] - pts[0])) < 0.3 * H:      # the loop closes
        last = len(pts) - 1
        pts.pop()
        for f, ids in own.values():
            ids[ids == last] = 0
    B = np.array(pts)
    nb = len(B)
    path = Path(np.vstack([B, B[:1]]))
    lo, hi = B.min(0), B.max(0)
    rows = []
    for k, y in enumerate(np.arange(lo[1] + H * 0.5, hi[1], H * math.sqrt(3) / 2)):
        x = np.arange(lo[0] + (H / 2 if k % 2 else 0.0), hi[0] + H, H)
        rows.append(np.c_[x, np.full(len(x), y)])
    Q = np.vstack(rows)
    Q = Q[path.contains_points(Q)]
    E0, E1 = B, np.roll(B, -1, axis=0)
    d = E1 - E0
    L2 = np.maximum((d * d).sum(1), 1e-9)
    t = np.clip(((Q[:, None] - E0) * d).sum(2) / L2, 0, 1)
    gap = np.linalg.norm(E0 + t[..., None] * d - Q[:, None], axis=2).min(1)
    V = np.vstack([B, Q[gap > 0.55 * H]])
    T = Triangulation(V[:, 0], V[:, 1]).triangles
    c = V[T].mean(1)
    a, b = V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]
    area = 0.5 * (a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0])
    ok = path.contains_points(c) & (np.abs(area) > 0.02 * H * H)
    T, area = T[ok], area[ok]
    T[area < 0] = T[area < 0][:, ::-1]
    pn = Panel()
    pn.inst, pn.xy, pn.tri, pn.own, pn.nb = inst, V, T, own, nb
    pn.area = float(np.abs(area).sum())
    pn.outline_area = abs(assemble3d._area(B))
    pn.grain = np.asarray(inst.grain, float)
    return pn


def ids_at(pn, run, arcs):
    full, ids = pn.own[id(run)]
    k = np.clip(np.searchsorted(full, arcs), 1, len(full) - 1)
    k = np.where(np.abs(full[k - 1] - arcs) < np.abs(full[k] - arcs), k - 1, k)
    return ids[k]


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


def _edge_x(pn, y, names):
    """x of the outline's named edges at heights y (of a whole piece: how far from its middle)."""
    P = np.vstack([r.pts for r in assemble3d.runs_of(pn.inst) if r.kind == "outline" and r.name in names])
    if pn.inst.whole:
        P = np.abs(P)
    P = P[np.argsort(P[:, 1])]
    return np.interp(y, P[:, 1], P[:, 0])


def place_torso(pn, form, side, width):
    """Front or back: bent round an oval standing off the body, the pieces' own height."""
    x, y = pn.xy[:, 0], pn.xy[:, 1]
    h = form.hps + 12.0 - y
    a, d, _, cz = form.torso.at(np.clip(h, form.crotch, form.shoulder - 30))
    top = _smooth(h, form.shoulder - 140, form.shoulder)
    a = np.maximum(a, 0.93 * width * 2 / math.pi) + 22
    d = d * (1 - 0.25 * top) + 28
    X, Z = _round(1 - np.abs(x) / width, a, d)
    X = X * np.sign(x)
    return np.c_[X, h, cz + (Z if side == "front" else -Z)]


def place_sleeve(pn, form, right, front_sign):
    """Round the arm: the middle of the sleeve on top of the arm, the underarm seam below."""
    x, y = pn.xy[:, 0], pn.xy[:, 1]
    hw = np.abs(x).max()
    t = y - y.min() + 6.0
    edge = np.zeros(len(x))                          # half the sleeve's width at each height
    for names in ("underarm front", "underarm back"):
        edge = np.maximum(edge, np.abs(_edge_x(pn, y, (names,))))
    th = x / edge * math.pi * 0.97
    r = np.maximum(edge / math.pi, np.maximum(*form.arm.at(t)[:2]) + 4) + 4
    out, z = r * np.cos(th), r * np.sin(th) * front_sign
    P = form.joint + np.outer(t, form.axis) + np.outer(out, form.out) + np.outer(z, [0, 0, 1.0])
    P[:, 0] *= right
    return P


def place_leg(pn, form, side, sgn, y_crotch, y_hem):
    x, y = pn.xy[:, 0], pn.xy[:, 1]
    rise = ("crotch", "seat seam")
    xs = _edge_x(pn, y, ("side",))
    top = y <= y_crotch
    xi = np.where(top, _edge_x(pn, y, rise), _edge_x(pn, y, ("inseam",)))
    t = np.clip((x - xs) / np.where(np.abs(xi - xs) < 1, 1, xi - xs), 0, 1)
    h = form.crotch + 6 + (y_crotch - y)
    s = 1.0 if side == "front" else -1.0
    a, d, _, cz = form.torso.at(np.maximum(h, form.crotch))
    X, Z = _round(t, a + 22, d + 24)
    P = np.c_[X, h, cz + s * Z]
    a, d, cx, cz = form.leg.at(np.minimum(h, form.crotch))
    girth = np.abs(xi - xs)
    a = np.maximum(a, girth / math.pi) + 12
    X, Z = _ring(t * math.pi, a, np.maximum(d, girth / math.pi) + 14, 2.1)
    Q = np.c_[np.maximum(X + cx + 6, 3.0), h, cz + s * Z]
    w = _smooth(y, y_crotch - 90, y_crotch)[:, None] * _smooth(t, 0.2, 1.0)[:, None]
    w = np.where(top[:, None], w, 1.0)
    low = _smooth(y, y_crotch - 90, y_crotch)[:, None]
    P = P * (1 - np.maximum(w, low * 0.999 * (t[:, None] < 2))) + Q * np.maximum(w, low * 0.999)
    P[:, 0] *= sgn
    return P


def place_skirt(pn, form, side):
    x, y = pn.xy[:, 0], pn.xy[:, 1]
    w = _edge_x(pn, y, ("side",))
    h = form.waist - y
    a, d, _, cz = form.torso.at(np.maximum(h, form.crotch + 40))
    big = w * 2 / math.pi
    X, Z = _round(1 - np.abs(x) / w, np.maximum(a, big) + 20, np.maximum(d, big * 0.8) + 24)
    X = X * np.sign(x)
    return np.c_[X, h, cz + (Z if side == "front" else -Z)]


def place_band(k, panels, X, seams, form):
    """A band follows the edge it is sewn to, standing off it by its own width."""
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
    o = np.argsort(here[:, 0])
    here, there = here[o], there[o]
    base = np.stack([np.interp(pn.xy[:, 0], here[:, 0], there[:, c]) for c in range(3)], 1)
    off = np.abs(pn.xy[:, 1] - np.median(here[:, 1]))
    name = pn.inst.piece.name
    if "NECK" in name:
        way = np.array([0, 1.0, 0])
    elif there[:, 0].min() * there[:, 0].max() > 0 and "HEM" not in name:        # on a sleeve
        way = form.axis * [np.sign(there[:, 0].mean()), 1, 1]
    else:
        way = np.array([0, -1.0, 0])
    return base + off[:, None] * way


# ------------------------------------------------------------------ 3, 4. the solver

def colour(pairs, n):
    """Constraints split into groups that share no point, so a group moves at once."""
    used, col = [0] * n, np.zeros(len(pairs), int)
    for k, (i, j) in enumerate(pairs.tolist()):
        free = ~(used[i] | used[j])
        c = (free & -free).bit_length() - 1
        used[i] |= 1 << c
        used[j] |= 1 << c
        col[k] = c
    return [np.where(col == c)[0] for c in range(col.max() + 1)]


class Springs:
    """Distance constraints: rest lengths (m) and compliance (m/N; 0 = rigid). push: how much
    of its stiffness a spring keeps when squeezed: cloth buckles between the points of the mesh
    long before it resists, which is what lets it gather."""

    def __init__(self, pairs, rest, comp, w, push=1.0):
        self.groups, self.push = [], push
        for g in colour(pairs, len(w)):
            i, j = pairs[g, 0], pairs[g, 1]
            self.groups.append((i, j, rest[g], comp[g], w[i], w[j], g))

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
        if rec is None:
            raise DrapeError("%s cannot be draped yet (only %s)" % (G.title, ", ".join(RECIPES)))
        self.rec = rec
        g = assemble3d.seam_graph(G)
        insts = [i for i in g.instances if i.layer == "shell" and i.piece.name in rec["pieces"]]
        self._mesh(g, insts)
        self._place(g)
        self._build()

    def _mesh(self, g, insts):
        crop = dict(self.rec.get("crop") or {})
        for i in insts:                                   # a band folded lengthwise: half of it
            if self.rec["pieces"][i.piece.name] == "band":
                y = i.outline[:, 1]
                crop[i.piece.name] = (y.min() + y.max()) / 2
        pairs = []
        gone = lambda r: (crop.get(r.inst.piece.name) is not None
                          and r.pts[:, 1].max() < crop[r.inst.piece.name] - 1)
        for A, sa, B, sb in seam_pairs(g, insts):
            if not gone(A) and not gone(B):
                pairs.append((A, sa, B, sb))
        for name, edge in self.rec.get("pin") or []:
            two = [i for i in insts if i.piece.name == name]
            ra, rb = (assemble3d.edge_runs(i, edge)[0] for i in two)
            n = max(1, int(round(ra.length / H)))
            u = np.arange(n + 1) / n
            top = lambda r: r.pts[0][1] < r.pts[-1][1]
            pairs.append((ra, (u if top(ra) else 1 - u) * ra.length, rb, (u if top(rb) else 1 - u) * rb.length))
        arcs = {}
        for A, sa, B, sb in pairs:
            arcs.setdefault(id(A), []).extend(sa)
            arcs.setdefault(id(B), []).extend(sb)
        self.panels = [mesh_panel(i, arcs, crop.get(i.piece.name)) for i in insts]
        for pn in self.panels:
            if abs(pn.area / pn.outline_area - 1) > 0.01:
                raise DrapeError("%s did not mesh whole (%.1f%% of its area)" % (
                    pn.inst.piece.name, 100 * pn.area / pn.outline_area))
        k = {id(pn.inst): n for n, pn in enumerate(self.panels)}
        self.seams = [(k[id(A.inst)], ids_at(self.panels[k[id(A.inst)]], A, sa),
                       k[id(B.inst)], ids_at(self.panels[k[id(B.inst)]], B, sb)) for A, sa, B, sb in pairs]

    def _place(self, g):
        form, panels, how = self.form, self.panels, self.rec["pieces"]
        X = [None] * len(panels)
        kind = [how[p.inst.piece.name] for p in panels]
        seen = {}
        self.under = 1.0
        for n, pn in enumerate(panels):
            o, k = pn.xy, kind[n]
            nth = seen[k] = seen.get(k, -1) + 1
            if k in ("front", "back"):
                if pn.inst.whole:
                    X[n] = place_torso(pn, form, k, np.abs(o[:, 0]).max())
                else:                                       # an open front: one half each side of CF
                    cf = float(assemble3d.edge_runs(pn.inst, "cf")[0].pts[:, 0].mean())
                    x = o[:, 0] - cf
                    x = np.abs(x) * (-1.0 if pn.inst.mirrored else 1.0)
                    pn.placed_x = x
                    keep, pn.xy = pn.xy, np.c_[x, o[:, 1]]
                    X[n] = place_torso(pn, form, k, np.abs(x).max())
                    pn.xy = keep
            elif k in ("leg front", "leg back"):
                yc = max(r.pts[:, 1].min() for r in assemble3d.edge_runs(pn.inst, "inseam"))
                X[n] = place_leg(pn, form, k[4:], -1.0 if pn.inst.mirrored else 1.0, yc, o[:, 1].max())
            elif k == "skirt":
                X[n] = place_skirt(pn, form, "front" if nth == 0 else "back")
        for n, pn in enumerate(panels):                     # sleeves: from what the cap is sewn to
            if kind[n] != "sleeve":
                continue
            side, fs = [], []
            for ka, ia, kb, ib in self.seams:
                for p, i, q, j in ((ka, ia, kb, ib), (kb, ib, ka, ia)):
                    if p == n and kind[q] in ("front", "back"):
                        side.append(X[q][j, 0].mean())
                        fs.append(np.sign(pn.xy[i, 0].mean()) * (1 if kind[q] == "front" else -1))
            if not side or abs(sum(fs)) != len(fs):
                raise DrapeError("%s: its cap does not tell front from back" % pn.inst)
            X[n] = place_sleeve(pn, form, np.sign(sum(side)), fs[0])
        for n, pn in enumerate(panels):
            if kind[n] == "band":
                X[n] = place_band(n, panels, X, self.seams, form)
        self.off = np.concatenate([[0], np.cumsum([len(p.xy) for p in panels])])
        self.flat = np.vstack([p.xy for p in panels])
        self.tri = np.vstack([p.tri + o for p, o in zip(panels, self.off)])
        self.piece = np.concatenate([np.full(len(p.xy), k) for k, p in enumerate(panels)])
        self.start = np.vstack(X)
        S = [np.c_[ia + self.off[ka], ib + self.off[kb]] for ka, ia, kb, ib in self.seams]
        S = np.vstack(S)
        self.sew = S[S[:, 0] != S[:, 1]]

    def _build(self):
        """Weights, stretch and bending per flat point, the welded points, the belt."""
        T, f = self.tri, self.flat
        a, b = f[T[:, 1]] - f[T[:, 0]], f[T[:, 2]] - f[T[:, 0]]
        self.area = 0.5 * np.abs(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]) * 1e-6
        cl = []
        for p in self.panels:
            fab = p.inst.fabric
            cl.append(FABRICS["rib" if fab == "rib" else self.rec["fabric"]])
        self.cloth = cl
        dens = np.array([c["weight"] for c in cl]) * 1e-3
        mass = np.zeros(len(f))
        for c in range(3):
            np.add.at(mass, T[:, c], self.area * dens[self.piece[T[:, 0]]] / 3)
        # welded: sewn points become one
        rep = np.arange(len(f))
        lab = rep.copy()
        while True:
            m = np.minimum(lab[self.sew[:, 0]], lab[self.sew[:, 1]])
            new = lab.copy()
            np.minimum.at(new, self.sew[:, 0], m)
            np.minimum.at(new, self.sew[:, 1], m)
            if (new == lab).all():
                break
            lab = new
        _, self.weld = np.unique(lab, return_inverse=True)
        self.mass = mass
        E, opp, mid = _edges(T)
        grain = np.array([p.grain for p in self.panels])[self.piece[E[:, 0]]]
        d = f[E[:, 1]] - f[E[:, 0]]
        rest = np.linalg.norm(d, axis=1)
        c2 = ((d * grain).sum(1) / rest) ** 2
        k = np.array([[c["along"], c["across"]] for c in cl])[self.piece[E[:, 0]]]
        stiff = 0.866 * (k[:, 0] * c2 + k[:, 1] * (1 - c2))   # springs of a triangular grid
        self.E, self.rest, self.stiff = E, rest * 1e-3, stiff
        # bending: the two points either side of an edge keep their flat distance
        self.B, self.brest = opp, np.linalg.norm(f[opp[:, 0]] - f[opp[:, 1]], axis=1) * 1e-3
        self.bstiff = np.array([c["bend"] for c in cl])[self.piece[opp[:, 0]]]
        # the belt: rest lengths along that edge drawn in to the body's girth
        self.belted, self.floor = None, np.full(len(f), -1e9)
        if self.rec.get("belt"):
            edge, girth = self.rec["belt"]
            on = np.zeros(len(f), bool)
            for p, o in zip(self.panels, self.off):
                for r in assemble3d.edge_runs(p.inst, edge):
                    on[p.own[id(r)][1] + o] = True
            nb = np.zeros(len(f), bool)
            for p, o in zip(self.panels, self.off):
                nb[o:o + p.nb] = True
            sel = on[E[:, 0]] & on[E[:, 1]] & nb[E[:, 0]] & nb[E[:, 1]]
            total = float(self.rest[sel].sum() * 1000)
            want = self.form.m[girth]
            y = float(np.median(self.start[on, 1]))
            a, d, _, _ = (float(v) for v in self.form.torso.at(y))
            self.waist_on_form = float(np.hypot(*np.diff(np.c_[_ring(np.linspace(0, 2 * math.pi, 721), a, d)],
                                                         axis=0).T).sum())
            self.belted = (sel, min(1.0, want / total), total, want)
            # a tied ribbon or elastic stays where it is put: that edge may not drop. (Told apart
            # from cloth because one pass per step cannot carry a whole skirt on one row.)
            on = np.unique(E[sel])
            self.floor[on] = self.start[on, 1] - 8.0

    def run(self, sew_time=1.1, hang_time=2.6, dt=1 / 900.0):
        """Sew, then hang. Deterministic. Raises DrapeError if it blows up."""
        t0 = time.time()
        g = 9.81
        X = self.start * 1e-3
        d, n = self.form.distance(X * 1000)
        X = X + np.maximum(SKIN + 4 - d, 0)[:, None] * n * 1e-3
        scale = np.ones(len(self.E))
        if self.belted:
            scale[self.belted[0]] = self.belted[1]

        def stage(X, V, mass, floor, E, rest, stiff, B, brest, bstiff, sew, T, gravity, drag, tag):
            w = 1.0 / mass
            spr = Springs(E, rest, 1.0 / stiff, w, push=0.02)
            bend = Springs(B, brest, 1.0 / bstiff, w)
            if sew is not None:
                gap0 = np.linalg.norm(X[sew[:, 0]] - X[sew[:, 1]], axis=1)
                seam = Springs(sew, gap0, np.full(len(sew), 1e-6), w)
            steps = int(T / dt)
            keep = math.exp(-drag * dt)
            dt2 = dt * dt
            for s in range(steps):
                P = X.copy()
                V[:, 1] -= g * gravity * dt
                V *= keep
                sp = np.sqrt(np.einsum("ij,ij->i", V, V))
                V *= np.minimum(1.0, 3.0 / np.maximum(sp, 1e-9))[:, None]
                X += V * dt
                spr.solve(X, dt2)
                bend.solve(X, dt2)
                if sew is not None:
                    seam.solve(X, dt2, max(0.0, 1.0 - 1.25 * (s + 1) / steps))
                X[:, 1] = np.maximum(X[:, 1], floor * 1e-3)
                d, n = self.form.distance(X * 1000)
                pen = (SKIN - d) * 1e-3
                hit = np.where(pen > 0)[0]
                if len(hit):
                    nh, ph = n[hit], np.minimum(pen[hit], 0.004)
                    X[hit] += ph[:, None] * nh
                    mv = X[hit] - P[hit]
                    tan = mv - (mv * nh).sum(1)[:, None] * nh
                    L = np.linalg.norm(tan, axis=1)
                    X[hit] -= tan * np.minimum(1.0, 0.35 * ph / np.maximum(L, 1e-12))[:, None]
                V = (X - P) / dt
                if s % 300 == 0:
                    if not np.isfinite(X).all():
                        raise DrapeError("the cloth blew up while %s" % tag)
                    self.log("%s %.0f%%, cloth moving %.0f mm/s" % (tag, 100 * s / steps, 1000 * np.median(
                        np.linalg.norm(V, axis=1))))
            return X, V

        X, V = stage(X, np.zeros_like(X), self.mass, self.floor, self.E, self.rest * scale, self.stiff, self.B, self.brest,
                     self.bstiff, self.sew, sew_time, 0.05, 6.0, "sewing")
        self.open_seams = 1000 * np.linalg.norm(X[self.sew[:, 0]] - X[self.sew[:, 1]], axis=1)
        w = self.weld
        nw = w.max() + 1
        M = np.bincount(w, self.mass, nw)
        floor = np.full(nw, -1e9)
        np.maximum.at(floor, w, self.floor)
        merge = lambda A: np.stack([np.bincount(w, self.mass * A[:, c], nw) / M for c in range(3)], 1)
        X, V = merge(X), merge(V) * 0
        E = w[self.E]
        # bending across the seams too, as if pressed flat
        T = w[self.tri]
        _, opp, mid = _edges(T)
        p = X[opp]
        key = lambda a: a.min(1) * nw + a.max(1)
        inner = np.isin(key(opp), key(w[self.B]))
        m = X[mid].mean(1)
        so, sm = opp[~inner], m[~inner]
        flat = np.full(len(so), 2 * H * 0.866e-3)
        ok = so[:, 0] != so[:, 1]
        B = np.vstack([w[self.B], so[ok]])
        good = B[:, 0] != B[:, 1]
        brest = np.r_[self.brest, flat[ok]][good]
        bst = np.r_[self.bstiff, np.full(ok.sum(), float(np.median(self.bstiff)))][good]
        ge = E[:, 0] != E[:, 1]
        X, V = stage(X, V, M, floor, E[ge], (self.rest * scale)[ge], self.stiff[ge], B[good], brest, bst, None, hang_time * 0.6,
                     1.0, 1.5, "hanging")
        X, V = stage(X, V, M, floor, E[ge], (self.rest * scale)[ge], self.stiff[ge], B[good], brest, bst, None, hang_time * 0.4,
                     1.0, 5.0, "settling")
        self.speed = 1000 * float(np.percentile(np.linalg.norm(V, axis=1), 90))
        self.welded = X * 1000
        self.pos = self.welded[w]
        self.gap = self.form.distance(self.pos)[0]
        self._strain()
        self.seconds = time.time() - t0
        return self

    def _strain(self):
        """Per triangle: how much the cloth is stretched in its most stretched direction, and
        the average of that round each point."""
        T, f, X = self.tri, self.flat, self.pos
        A = np.stack([f[T[:, 1]] - f[T[:, 0]], f[T[:, 2]] - f[T[:, 0]]], 2)
        D = np.stack([X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]], 2)
        F = D @ np.linalg.inv(A)
        C = np.einsum("nki,nkj->nij", F, F)
        tr, dt = C[:, 0, 0] + C[:, 1, 1], np.linalg.det(C)
        self.tri_stretch = np.sqrt(tr / 2 + np.sqrt(np.maximum(tr * tr / 4 - dt, 0))) - 1.0
        num, den = np.zeros(len(f)), np.zeros(len(f))
        for c in range(3):
            np.add.at(num, T[:, c], self.tri_stretch * self.area)
            np.add.at(den, T[:, c], self.area)
        self.stretch = num / np.maximum(den, 1e-12)

    def normals(self):
        T = self.weld[self.tri]
        X = self.welded
        n = np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]])
        N = np.zeros_like(X)
        for c in range(3):
            np.add.at(N, T[:, c], n)
        N /= np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]
        return N[self.weld]

    def seam_lines(self):
        """Pairs of points along every seam, to draw."""
        out = []
        for ka, ia, kb, ib in self.seams:
            i = ia + self.off[ka]
            out.append(np.c_[i[:-1], i[1:]])
        S = np.vstack(out)
        return S[S[:, 0] != S[:, 1]]

    def problems(self):
        p = []
        if self.belted:
            tight = self.belted[3] / self.waist_on_form - 1
            if tight < -0.04:
                p.append("the %s was measured as %.0f mm, but the form is %.0f mm round there" % (
                    self.rec["belt"][1].replace("_", " "), self.belted[3], self.waist_on_form))
        if self.gap.min() < -2.0:
            p.append("cloth %.0f mm inside the body" % -self.gap.min())
        if self.open_seams.max() > 12:
            p.append("a seam still %.0f mm open when it was closed" % self.open_seams.max())
        if self.speed > 60:
            p.append("not settled (%.0f mm/s)" % self.speed)
        return p


# ------------------------------------------------------------------ making the preview

def drape_garment(job):
    """(garment, measurements file) -> what the viewer needs. Runs in its own process."""
    key, path, label = job
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    import wardrobe as W
    raw, m = W.load_measurements(path)
    form = Form(m)
    key, *fixes = key.split(":")
    if fixes:                                               # tee:chest_ease=-80
        own = {k: float(v) for k, v in (f.split("=") for f in fixes)}
        raw = dict(raw, adjust_garment={key: own})
        label += ", " + ", ".join("%s %+.0f mm" % (k.replace("_", " "), v) for k, v in own.items())
    G = W.build_garment(key, raw, m)
    D = Drape(G, form).run()
    return dict(key=key, title=G.title, who=label, pos=D.pos, tri=D.tri, normal=D.normals(), flat=D.flat, piece=D.piece,
                pieces=[p.inst.piece.name.title() for p in D.panels], stretch=D.stretch, gap=D.gap,
                seams=D.seam_lines(), body=form.mesh(), problems=D.problems(), seconds=D.seconds, speed=D.speed,
                open=float(D.open_seams.max()), knit=D.rec["fabric"] in ("knit", "fleece"),
                belt=D.belted and D.belted[2:], levels=form.levels)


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
    n = min(len(jobs), workers or max(1, (os.cpu_count() or 2) // 3))
    out = {}
    with multiprocessing.Pool(n) as pool:                  # (leaving the block ends its processes)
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
        jobs.append((key, path, a.name or os.path.splitext(os.path.basename(path))[0].replace("_", " ")))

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
        print(view3d.write(a.out, good))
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
    raw, m_ = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
    form = Form(m_)
    bad = []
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
    check(not bad, "every garment with a recipe (%s) meshes whole and is placed evenly round the form %s" % (
        ", ".join(RECIPES), "; ".join(bad)))
    D = Drape(W.build_garment("tee", raw, m_), form).run(sew_time=0.8, hang_time=0.9)
    p = [q for q in D.problems() if "settled" not in q]
    check(not p, "the tee sews shut and hangs on the form: seams within %.1f mm, cloth never deeper than %.1f mm %s" % (
        D.open_seams.max(), max(0.0, -D.gap.min()), "; ".join(p)))
    with concurrent.futures.ProcessPoolExecutor(2) as ex:
        fits, small = ex.map(_too_small, (0.0, 200.0))
    check(fits[1] < 1.0 and abs(small[1] - small[0]) < 4.0,
          "a T-shirt drafted for a chest 200 mm smaller has to stretch %.1f%% round the chest and does, %.1f%%; the "
          "person's own does not (%.1f%%)" % (small[0], small[1], fits[1]))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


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
