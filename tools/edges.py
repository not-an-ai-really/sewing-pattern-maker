#!/usr/bin/env python3
"""
edges.py — whole edges: an edge of a piece pulled as one, from corner to corner, and a corner pulled with the
two edges that meet in it (IMPROVEMENTS.md, 46).

An outline edit with "grab" (design.py, edits):
    {"piece": "FRONT", "at": [312, 690], "d": [0, 25], "r": 120, "move": "fit", "grab": "edge"}
"edge"    the whole edge that the point `at` lies on moves by d. A side seam, a hem or a shoulder moves across itself
          and stays the line it is; a curve (armhole, neckline, crotch) goes with the mouse where it was taken hold of.
          Its corners slide along the edges next to it, which get longer or shorter: a hem pulled down goes on
          along the side seam's own line.
"corner"  the corner nearest to `at` moves by d and both edges that meet there swing with it.

What goes along, so that every seam still fits:
  * the edge it is sewn to, stretch by stretch (design.seam_links), the move turned into that edge's own directions;
    with "move": "line" the other piece gives what this one takes;
  * an edge next to it that got longer or shorter: what IT is sewn to gets as much longer or shorter at that end.
    Hems and waists stay level: they move as a whole all the way round (front hem down -> side seams longer -> back
    hem down);
  * the pocket pieces drawn on a front's own waist and side, and the pocket's two bags, as one with it;
  * a one-piece sleeve gets at its underarm what the armhole gained there: it gets wider and its cap stays as high.
    Taken in, the cap is drafted flatter instead (design.refit_attached): the arm keeps its room;
  * a cuff and the sleeve's end: the underarm seam swings and leaves the wrist as it is; a cuff pulled longer takes the
    sleeve's end along; the two halves of a waistband; the fly's facing and shield with the front's waist;
  * a facing moves as its shell does where it is drawn on it, and keeps its width where the neckline or the front
    comes closer; a lining goes the way of its shell; what the facing takes the lining gives;
  * collars, bands and sleeve caps are drafted anew afterwards (design's refit_ functions).
Two seams that end up a hair apart because their curves differ are trued at the end (Pull.true, true_up).

Several of these edits work one after the other, each on what the ones before it left; points ("grab" missing) first.

    python tools\\edges.py --selftest [garment ...]
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

CORNER = 25.0          # degrees: an outline that turns more than this has a corner there (design.seam_points)
JOINED = ({"side", "dart mouth"}, {"lapel top", "gorge"}, {"neck", "facing top"}, {"crotch", "cf"})      # one edge with two names
LEVEL = {"hem", "waist"}
TINY = 25.0            # mm: a corner cut off by less than this is no edge of its own
CLOSE = 12.0           # mm: a seam that ends this near a corner ends in it
CURVED = 50.0          # degrees: an edge that turns more than this over its length is a curve (armhole, neckline)
USED_UP = 0.9          # a neighbour gives up at most this share of its length,
LEFT = 12.0            # mm: and this much of it stays (or half of it)
RISE = 0.35            # a corner that slides up a curve goes up at most this share of how far its edge moves
LAPS = {"waist", "side"}
SLIDE = {"pocket opening", "yoke seam"}                    # these end somewhere on a seam that goes on past them
# the fly's own pieces are drafted beside the front, not on it: they grow with its waist
WITH = {("FRONT", "waist"): (("FLY FACING", "waist"), ("FLY SHIELD", "top"))}
BAND_EDGES = {"sleeve edge", "long edge"}
VENTED = {"back seam", "cb"}                               # a vent hangs on these
ALIAS = {"inner": "facing seam", "outer edge": "facing seam"}      # a facing's own edge is what the lining calls its facing seam
OWN = {"inner", "outer edge"}                              # a facing's edge that is not on its shell's
TURNED = {"neck": "facing neck", "shoulder": "facing shoulder"}      # on a front whose facing is grown on: the front's edge, the facing's
RUN_OUT = 80.0         # mm: over which a small correction runs out along an edge
LEAST = 20.0           # mm: a lining that ends far above the hem stays at least this far above it when that is pulled up
BEHIND = 40.0          # mm: a lining's edge lies at most this far from the shell's it belongs to (or as far as its `reach` says)


def unit(v):
    return np.asarray(v, float) / max(math.hypot(*v), 1e-12)


def smooth(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


def falling(x):
    """1 at 0, 0 from 1 on, with no kink at either."""
    return 0.5 * (1 + np.cos(np.pi * np.clip(x, 0.0, 1.0)))


def arcs(Q):
    return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(Q, axis=0).T))])


def way(Q, reach=4.0):
    """The direction from the line Q's first point into it."""
    c = arcs(Q)
    s = min(reach, c[-1] / 2)
    return unit([np.interp(s, c, Q[:, 0]) - Q[0, 0], np.interp(s, c, Q[:, 1]) - Q[0, 1]])


def along(Q, c, s):
    """The places s along the line Q (c: its arcs), straight on beyond its ends."""
    s = np.atleast_1d(np.asarray(s, float))
    out = np.c_[np.interp(s, c, Q[:, 0]), np.interp(s, c, Q[:, 1])]
    lo, hi = s < 0, s > c[-1]
    if lo.any():
        out[lo] = Q[0] + s[lo][:, None] * way(Q)
    if hi.any():
        out[hi] = Q[-1] - (s[hi] - c[-1])[:, None] * way(Q[::-1])
    return out


def turning(Q):
    """How many degrees the line Q turns through."""
    d = np.diff(Q, axis=0)
    d = d[np.hypot(*d.T) > 1e-6]
    a = np.unwrap(np.arctan2(d[:, 1], d[:, 0]))
    return math.degrees(a.max() - a.min()) if len(a) else 0.0


def meet(Q, n, a):
    """How far along the line Q the place lies that is a further along n than Q's first point (< 0: before its
    start, on its own line). -> (that, 1), or (as far as it goes, the share of a that is reached)."""
    c, k = arcs(Q), float(way(Q) @ n)
    if a * k <= 0:
        return (a / k if abs(k) > 1e-6 else 0.0), 1.0
    h = (Q - Q[0]) @ n * math.copysign(1.0, a)
    end = min(USED_UP * c[-1], max(c[-1] - LEFT, 0.5 * c[-1]))
    over = np.where(h >= abs(a))[0]
    if len(over):
        i = int(over[0])
        s = c[i - 1] + (abs(a) - h[i - 1]) / max(h[i] - h[i - 1], 1e-12) * (c[i] - c[i - 1])
        if s <= end:
            return float(s), 1.0
    ok = c <= end
    j = int(np.argmax(np.where(ok, h, -1e9)))
    return float(c[j]), float(max(np.interp(end, c, h) if not len(over) or over[0] > 0 else 0.0, h[j])) / abs(a) * 0.98


class Rim:
    """A piece's outline as edges between corners. S: its points as drafted (dense). spans: for every edge the places
    of its points in the outline, corner to corner; names: what each is called."""

    def __init__(self, pc, S):
        from drafting import signed_area
        self.pc, self.S = pc, np.asarray(S, float)
        S, n = self.S, len(S)
        step = np.roll(S, -1, axis=0) - S
        L = np.hypot(*step.T)
        real = [int(i) for i in np.where(L > 1e-6)[0]]
        corners = []
        for j, i in enumerate(real):
            h = real[j - 1]
            u, v = step[h] / L[h], step[i] / L[i]
            turn = abs(math.degrees(math.atan2(u[0] * v[1] - u[1] * v[0], float(u @ v))))
            a, b = pc.edges[h], pc.edges[i]
            if turn > CORNER or (a != b and not any({a, b} <= q for q in JOINED)):
                corners.append((i, turn if a == b else 999.0))
        # the cut-off corner of a pocket bag, a jog of a few mm: part of the longer edge of the same name beside it
        while len(corners) > 2:
            far = [L[np.arange(a[0], b[0] if b[0] > a[0] else b[0] + n) % n].sum() for a, b in zip(corners, corners[1:] + corners[:1])]
            tiny = [(min(corners[j][1], corners[(j + 1) % len(corners)][1]), j) for j, w in enumerate(far) if w < TINY]
            if not tiny or min(tiny)[0] >= 999.0:
                break
            j = min(tiny)[1]
            corners.pop(min((j, (j + 1) % len(corners)), key=lambda q: corners[q][1]))
        self.corners = corners = [c[0] for c in corners]
        self.spans = [np.arange(a, a + ((b - a) % n or n) + 1) % n for a, b in zip(corners, corners[1:] + corners[:1])]
        self.names = [{pc.edges[i] for i in idx[:-1] if L[i] > 1e-6} - {None} for idx in self.spans]
        self.span_at = {}
        for k, idx in enumerate(self.spans):
            for i in idx[:-1]:
                self.span_at[int(i)] = k                          # (by segment)
        self.sign = 1.0 if signed_area(S) > 0 else -1.0
        self._runs = {}

    def run(self, edge, k):
        """The places of pc.edge_runs(edge)[k] in the outline."""
        if edge not in self._runs:
            E, n = self.pc.edges, len(self.S)
            start = next((i for i in range(n) if E[i] != edge), 0)
            runs, cur = [], []
            for q in range(n):
                i = (start + 1 + q) % n
                if E[i] == edge:
                    cur = cur or [i]
                    cur.append((i + 1) % n)
                elif cur:
                    runs.append(np.array(cur))
                    cur = []
            if cur:
                runs.append(np.array(cur))
            self._runs[edge] = runs
        return self._runs[edge][k]

    def spans_of(self, idx):
        """The spans a run lies in, in order."""
        return list(dict.fromkeys(self.span_at[int(i)] for i in idx[:-1] if int(i) in self.span_at))

    def nearest(self, p):
        """(segment, distance) of the outline as drafted, nearest to p."""
        S = self.S
        ab = np.roll(S, -1, axis=0) - S
        t = np.clip(((p - S) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
        d = np.hypot(*(S + ab * t[:, None] - p).T)
        i = int(np.argmin(d))
        while math.hypot(*ab[i]) < 1e-6:
            i = (i + 1) % len(S)
        return i, float(d[i] if np.isfinite(d[i]) else 1e9)

    def edge_at(self, p):
        """The span nearest to p, or None (an outline without corners)."""
        return self.span_at.get(self.nearest(np.asarray(p, float))[0]) if self.spans else None

    def straight(self, k):
        """Does an edge move straight across itself (a side seam, a hem), not with the mouse where it is taken hold of?"""
        return turning(self.S[self.spans[k]]) <= CURVED

    def out(self, k):
        """The direction straight out of the piece, over an edge's whole length."""
        seg = np.diff(self.S[self.spans[k]], axis=0)
        return unit(self.sign * np.array([seg[:, 1].sum(), -seg[:, 0].sum()]))

    def share(self, k, p):
        """Where on edge k the place p is: 0 at its first corner, 1 at its last."""
        S = self.S[self.spans[k]]
        c = arcs(S)
        return foot(S, c, np.asarray(p, float))[0] / max(c[-1], 1e-9)

    def corner_at(self, p):
        return min(self.corners, key=lambda i: math.hypot(*(self.S[i] - p))) if self.corners else None

    def on_fold(self, k):
        from design import _fold_dir
        idx = self.spans[k]
        c = arcs(self.S[idx])
        mid = along(self.S[idx], c, c[-1] / 2)[0]
        return _fold_dir(self.pc, mid) is not None and _fold_dir(self.pc, self.S[idx[0]]) is not None


def rim(pc):
    """The edges of a piece as it was drafted (dense or not)."""
    S = getattr(pc, "seam0", None)
    return Rim(pc, S if S is not None and len(S) == len(pc.seam) else pc.seam)


class Pull:
    """One edit at work on the garment. X: where the outlines are before it (piece -> points); after go(): out, how far
    it moves each of them."""

    def __init__(self, G, X, rims, e, links):
        from design import POCKET_TWINS, lining_twins
        self.G, self.X, self.rims, self.e, self.links = G, X, rims, e, links
        self.pcs = {pc.name: pc for pc in G.pieces}
        self.shells = shells(G)
        self.behind = {f for f, _ in self.shells}            # these follow their shell: facings by faced(), linings by lined()
        self.linings, self.facings, twins = {}, {}, lining_twins(G)
        for ln, ts in twins.items():
            for t in ts:
                self.linings.setdefault(t, []).append(ln)
        for f, t in self.shells:
            if f not in twins:
                self.facings.setdefault(t, []).append(f)
        self.over = {pc.name: pc for pc in G.pieces if "facing neck" in pc.edges and getattr(pc, "over", None) is not None}      # a facing grown on
        self.liner, self.beneath, self.lies = set(twins), {}, {}
        self.laps = [(a, b) for a, b in POCKET_TWINS if a in self.pcs and b in self.pcs]
        self.line = e.get("move") == "line"
        self.bands = {}                                      # sleeve's hem <-> the cuff or band sewn along it alone
        for st in G.steps:
            for grp in st["sew"]:
                mem = list(dict.fromkeys((pc.name, x) for pc, x in grp))
                if len(mem) == 2 and "hem" in (mem[0][1], mem[1][1]) and BAND_EDGES & {mem[0][1], mem[1][1]}:
                    self.bands[mem[0]], self.bands[mem[1]] = mem[1], mem[0]
        self.short = 1.0                                     # the share of the move there is room for

    # ---- what is where
    def rim(self, name):
        """The piece's edges; its outline made dense first when no edit has touched it yet."""
        if name not in self.rims:
            from design import _densify
            pc = self.pcs[name]
            _densify(pc)
            self.X[name] = np.array(pc.seam)
            self.rims[name] = Rim(pc, pc.seam)
        return self.rims[name]

    def on(self, name, k):
        return self.X[name][self.rim(name).spans[k]]

    def frames(self, name, k):
        return self.runs_frames(name, self.on(name, k))

    def runs_frames(self, name, Q):
        """At every point of a line on a piece: the direction along it, and straight out of the piece."""
        from design import _frames
        return _frames(self.pcs[name], Q, arcs(Q))

    def beside(self, name, k, end):
        """The edge next to (name, k) at its first (0) or last (1) corner, as a line going away from the corner."""
        R = self.rim(name)
        j = (k + (1 if end else -1)) % len(R.spans)
        Q = self.on(name, j)
        return j, (Q if end else Q[::-1])

    def names(self, name, k):
        return self.rim(name).names[k]

    # ---- the edit itself
    def go(self):
        """-> {piece: how far each point of its outline moves}, or None when the edit does not find its edge."""
        from design import STALE
        e = self.e
        if e["piece"] not in self.pcs:
            return None
        name, at, d = e["piece"], np.array(e["at"], float), np.array(e["d"], float)
        name = shell(self.G, self.shells, name, at)
        if getattr(self.pcs[name], "over", None) is not None and name in self.liner:      # it lies on the edge of the facing that is folded in: that moves
            from design import FOLDED_OVER, turned_over
            if self.names(name, self.rim(name).edge_at(at)) & FOLDED_OVER:
                pc = self.pcs[name]
                name, at, d = pc.behind, turned_over(pc, at), turned_over(pc, d, True)
        if name in self.over and self.names(name, self.rim(name).edge_at(at)) & set(TURNED.values()):      # its neckline is the front's, turned over
            from design import turned_over
            at, d = turned_over(self.over[name], at), turned_over(self.over[name], d, True)
        R = self.rim(name)
        if R.nearest(at)[1] > STALE or not R.spans:
            return None
        for _ in range(4):
            self.short, self.D, self.F, self.order, self.fresh, self.open, self.whole = 1.0, {}, {}, [], [], [], {}
            self.rigid, self.slides, self.shaped = {}, {}, set()
            i = R.corner_at(at)
            strip = e["grab"] == "corner" and "long edge" in self.called(name, i)
            if strip:                                         # a strip of cloth stays one: all of its long edge or of its end
                k = [q for q, idx in enumerate(R.spans) if i in (int(idx[0]), int(idx[-1]))]
                k = max(k, key=lambda q: abs(float(d @ self.across(name, q))))
                at = along(R.S[R.spans[k]], arcs(R.S[R.spans[k]]), arcs(R.S[R.spans[k]])[-1] / 2)[0]
            if e["grab"] == "corner" and not strip:
                self.name0, self.k0 = name, None
                self.taken = set().union(*(R.names[k] for k, idx in enumerate(R.spans) if R.corner_at(at) in (idx[0], idx[-1])))
                i = R.corner_at(at)
                self.put_corner(name, i, d)
                for x, y in (("LEFT", "RIGHT"), ("RIGHT", "LEFT")):       # the two halves of a waistband, mirrored
                    o = name.replace(x, y)
                    if x in name and o in self.pcs:
                        j = [q for q in self.rim(o).corners if self.called(o, q) == self.called(name, i)]
                        if j:
                            self.put_corner(o, j[0], d * [-1.0, 1.0])
                self.taken_whole = False
            else:
                k = R.edge_at(at)
                self.name0, self.k0, self.taken, self.taken_whole = name, k, R.names[k], True
                if R.on_fold(k):                              # (a fold stays where it is)
                    return {}
                swings = turning(self.on(name, k)) <= CURVED and self.held(name, k, 0) != self.held(name, k, 1)
                self.put(name, k, self.shifted(name, k, d, self.share(name, k, at)), not swings, None if swings else self.straight(name, k, d))
                self.vent(name, k, d)
            self.settle_all()
            if self.short > 0.999:
                break
            d = d * max(self.short, 0.0)
        if self.taken & SLIDE:
            self.passed_on()
        self.true()
        if self.flush():
            self.true()
        self.fold_back()
        self.lay()
        out = {}
        for (n, k), f in self.F.items():
            out.setdefault(n, np.zeros((len(self.X[n]), 2)))[self.rim(n).spans[k]] = f
        return out

    def share(self, name, k, at):
        """Where on the edge `at` is: 0 at its first corner, 1 at its last."""
        S = self.rim(name).S[self.rim(name).spans[k]]
        c = arcs(S)
        return float(c[int(np.argmin(np.hypot(*(S - at).T)))] / max(c[-1], 1e-9))

    def shifted(self, name, k, d, grab=0.5):
        """The field of an edge moved by d as a whole, its corners sliding along the edges next to it."""
        Q = self.on(name, k)
        c = arcs(Q)
        u = c / max(c[-1], 1e-9)
        curved = turning(Q) > CURVED
        if not curved:
            N = self.across(name, k)
            d = N * float(d @ N)
        ends = [self.slid(name, k, end, d, curved) for end in (0, 1)]
        held = [self.held(name, k, end) for end in (0, 1)]
        if not curved and held[0] != held[1]:                 # one end stays: the edge swings about it, and goes with the mouse
            end = 0 if held[0] else 1                         # where it was taken hold of
            ends[end] = np.zeros(2)
            ends[1 - end] = self.slid(name, k, 1 - end, d / max(1 - grab if end else grab, 0.4))
            return ends[0] * (1 - u)[:, None] + ends[1] * u[:, None]
        D0, D1 = self.even(name, k, *ends)
        if not curved:
            return self.fitted(name, k, d, D0, D1)
        a, b = falling(u / max(grab, 0.35)), falling((1 - u) / max(1 - grab, 0.35))
        return d + a[:, None] * (D0 - d) + b[:, None] * (D1 - d)

    def fitted(self, name, k, d, D0, D1):
        """An edge moved straight by d, its corners by D0 and D1: what they need more is put on or taken off at its ends, so
        a notch in the middle of it stays there."""
        return d + self.bent(name, k, D0 - d, D1 - d)

    def straight(self, name, k, d):
        """The part of an edge's move that is the same all along it."""
        if turning(self.on(name, k)) > CURVED:
            return np.zeros(2)
        N = self.across(name, k)
        return N * float(d @ N)

    def across(self, name, k):
        """The direction straight out of an edge, over its whole length."""
        Q = self.on(name, k)
        seg = np.diff(Q, axis=0)
        return unit(self.rim(name).sign * np.array([seg[:, 1].sum(), -seg[:, 0].sum()])) if math.hypot(*(Q[-1] - Q[0])) > 0.3 * arcs(Q)[-1] \
            else unit(self.frames(name, k)[1].mean(0))

    def slid(self, name, k, end, d, curved=False):
        """Where a corner of an edge goes when the edge moves by d: along the edge next to it, to where the two meet
        again. Where they go on almost in one line it goes straight out with the edge; the end of a curve that points
        along d stays."""
        t, n = (q[-1 if end else 0] for q in self.frames(name, k))
        a, L = float(d @ n), math.hypot(*d)
        if curved and L > 1e-9:
            a *= smooth((abs(a) / L - 0.35) / 0.25)
        if abs(a) < 1e-9:
            return np.zeros(2)
        out = a * n if curved else np.asarray(d, float)
        j, Z = self.beside(name, k, end)
        if self.names(name, j) == {"vent"} and self.names(name, k) & VENTED:
            return np.array(d)                                # (the vent goes with the seam it hangs on)
        if "hem" in self.names(name, k) and (name, "hem") in self.bands:
            return np.array(d)                                # (a cuff or band is as long as it is: the edge keeps its length)
        z = way(Z)
        steep = abs(z[0] * t[1] - z[1] * t[0])
        w = 1.0 if self.rim(name).on_fold(j) or ("pocket opening" in self.names(name, k) and steep > 0.2) else smooth((steep - 0.45) / 0.25)
        if w <= 0:
            return out
        s, part = meet(Z, n, a)
        to = along(Z, arcs(Z), s)[0]
        rise = to - Z[0] - out
        far = RISE * abs(a) + 4.0
        if s > 0 and not curved and turning(Z) > CURVED and (part < 1 or math.hypot(*rise) > far):
            to = Z[0] + out + unit(rise) * far                # (up an armhole only so far: beyond that it gets narrower, not smaller)
        else:
            self.short = min(self.short, part)
        if s < 0 and "pocket opening" in self.names(name, k):
            to = self.on_side(name, j, to, Z[0], n, a)
        return out * (1 - w) + w * (to - Z[0])

    def on_side(self, name, j, to, p, n, a):
        """A pocket's mouth that goes further up the side seam than the front does: a place on the pocket piece that is
        the side seam there."""
        for x, y in self.laps:
            if y == name and x == "POCKET SIDE PIECE":
                O = self.rim(x)
                for m, ns in enumerate(O.names):
                    if ns & self.names(name, j) & {"side"}:
                        Q = self.on(x, m)
                        h = (Q - p) @ n - a
                        for i in np.where(h[:-1] * h[1:] <= 0)[0]:
                            q = Q[i] + (Q[i + 1] - Q[i]) * (h[i] / (h[i] - h[i + 1] if h[i] != h[i + 1] else 1.0))
                            if math.hypot(*(q - to)) < 0.5 * abs(a) + 10.0:
                                return q
        return to

    def even(self, name, k, D0, D1):
        """The two corners of an edge between two edges that are sewn to each other (a sleeve's hem between the two sides
        of its underarm seam): both get as much longer."""
        R = self.rim(name)
        i, j = (k - 1) % len(R.spans), (k + 1) % len(R.spans)
        sewn = any(L.other == name and not L.same and L.oedge in R.names[j] for e in R.names[i] for L in self.links.get((name, e), []))
        if not sewn or i == j:
            return D0, D1
        z0, z1 = way(self.beside(name, k, 0)[1]), way(self.beside(name, k, 1)[1])
        a, b = float(D0 @ z0), float(D1 @ z1)
        return D0 + z0 * ((b - a) / 2), D1 + z1 * ((a - b) / 2)

    def held(self, name, k, end):
        """Does the corner of a seam stay where it is, because a cuff or band is sewn on beyond it?"""
        return "hem" in self.names(name, self.beside(name, k, end)[0]) and (name, "hem") in self.bands and "hem" not in self.names(name, k)

    def passed_on(self):
        """Where a yoke seam or a pocket's mouth moved, the seam that runs past it is the same as before: what the edge on
        one side of it gave up the one on the other side took. slides: how much that is, link by link."""
        for (name, k) in self.F:
            if self.taken & self.names(name, k) & (self.taken if self.taken_whole else SLIDE):
                continue
            for edge in self.names(name, k):
                for L in self.links.get((name, edge), []):
                    if not L.same and not L.cap:
                        self.slides[link_key(L)] = self.change(name, L.edge, L.ka, L.a)

    def change(self, name, edge, ka, a):
        """How much longer a stretch (arcs a of a run) got by this pull."""
        R = self.rim(name)
        r = R.run(edge, ka)
        c = arcs(R.S[r])
        return _stretch((self.X[name] + self.moved(name))[r], c, a) - _stretch(self.X[name][r], c, a)

    def vent(self, name, k, d):
        """A vent hangs on the seam above it: pulled with that seam it goes along as it is."""
        R = self.rim(name)
        if not R.names[k] & VENTED:
            return
        if turning(self.on(name, k)) <= CURVED:
            N = self.across(name, k)
            d = N * float(d @ N)
        for step in (1, -1):
            j = (k + step) % len(R.spans)
            while R.names[j] == {"vent"} and (name, j) not in self.F:
                far = (j + step) % len(R.spans)
                f = np.tile(d, (len(R.spans[j]), 1))
                if R.names[far] != {"vent"}:
                    end = 1 if step > 0 else 0
                    u = arcs(self.on(name, j))
                    u = u / max(u[-1], 1e-9)
                    f += ((u if end else 1 - u)[:, None]) * (self.slid(name, j, end, d) - d)
                self.put(name, j, f, True, d)
                j = far

    # ---- keeping track
    def put_corner(self, name, i, v):
        from design import _fold_dir
        i = int(i)
        if (name, i) in self.D:
            return
        R = self.rim(name)
        for ln in self.linings.get(name, ()):
            j = self.behind_corner(name, i, ln)
            if j is not None:
                self.put_corner(ln, j, v)
        u = _fold_dir(self.pcs[name], R.S[i])
        v = np.asarray(v, float)
        self.D[(name, i)] = v if u is None else u * float(v @ u)
        for k, idx in enumerate(R.spans):
            if i in (int(idx[0]), int(idx[-1])) and (name, k) not in self.F and math.hypot(*v) > 1e-9:
                if (name, k) not in self.open:
                    self.open.append((name, k))

    def put(self, name, k, f, whole=False, rigid=None, shaped=False):
        """An edge's field, fitted to corners that are known already. rigid: the part of it that is one straight move;
        shaped: it is not that, and not only what its corners do to it either."""
        if (name, k) in self.F:
            return
        idx = self.rim(name).spans[k]
        f = np.array(f, float)
        if shaped or (whole and (rigid is None or math.hypot(*np.asarray(rigid)) < 1e-9)):
            self.shaped.add((name, k))
        self.F[(name, k)] = f
        self.rigid[(name, k)] = np.zeros_like(f) + (0.0 if rigid is None else rigid)
        self.order.append((name, k))
        if whole:
            self.whole[(name, k)] = f[len(f) // 2]
        for end in (0, -1):
            self.put_corner(name, idx[end], f[end])
        off = [self.D[(name, int(idx[end]))] - f[end] for end in (0, -1)]
        if max(math.hypot(*v) for v in off) > 1e-9:
            f += self.bent(name, k, *off)
        self.fresh.append((name, k))
        self.turned(name, k, whole)
        self.faced(name, k, whole)
        self.lined(name, k, whole)
        if whole:
            self.lap(name, k)
        self.layers(name, k)
        self.band(name, k)

    def settle_all(self):
        """Edge after edge until nothing more follows: first what an edge is sewn to, then the edges whose corners
        moved, hems and waists last (by then both their corners are known)."""
        for _ in range(400):
            if self.fresh:
                self.carry(*self.fresh.pop(0))
                continue
            self.open = [q for q in self.open if q not in self.F]
            if not self.open:
                return
            name, k = min(self.open, key=lambda q: (self.level(*q), not self.sewn(*q)))
            idx = self.rim(name).spans[k]
            D0, D1 = self.D.get((name, int(idx[0]))), self.D.get((name, int(idx[-1])))
            if self.level(name, k):
                self.put(name, k, self.levelled(name, k, D0, D1), True)
            else:
                self.put(name, k, self.bent(name, k, np.zeros(2) if D0 is None else D0, np.zeros(2) if D1 is None else D1))

    def sewn(self, name, k):
        """Is an edge sewn to another one that has to go along (so that one's corners are known before its neighbours move)?"""
        return any(not L.same and not L.cap for e in self.names(name, k) for L in self.links.get((name, e), []))

    def level(self, name, k):
        return self.taken_whole and bool(self.names(name, k) & self.taken & LEVEL)

    def levelled(self, name, k, D0, D1):
        """A hem or waist that goes along with another one: straight between its corners, one of which may still have
        to be found."""
        if D0 is None or D1 is None:
            end, D = (0, D0) if D1 is None else (1, D1)
            n, N = self.frames(name, k)[1][-1 if end else 0], self.across(name, k)
            d = N * float(D @ n) / max(float(N @ n), 0.3)
            far = self.slid(name, k, 1 - end, d)
            D0, D1 = (D, far) if end == 0 else (far, D)
        N = self.across(name, k)
        return self.fitted(name, k, N * float((D0 + D1) @ N) / 2, D0, D1)

    def bent(self, name, k, D0, D1):
        """The field of an edge whose corners move by D0 and D1: along its own line it gets longer or shorter; what goes
        across it runs out toward the other end."""
        Q = self.on(name, k)
        c = arcs(Q)
        L = max(c[-1], 1e-9)
        w = (lambda x: 1 - x) if turning(Q) < 12.0 else falling
        new, rest = c.copy(), np.zeros_like(Q)
        for end, D in ((0, D0), (1, D1)):
            if math.hypot(*D) < 1e-9:
                continue
            Z = Q[::-1] if end else Q
            z, far = L - c[::-1] if end else c, L - c if end else c
            s = float(D @ way(Z))
            if s > 0:                                         # shorter: it goes back along its own curve
                near = np.linspace(0.0, min(USED_UP * L, 2.0 * math.hypot(*D) + 5.0), 160)
                s = float(near[int(np.argmin(np.hypot(*(along(Z, z, near) - Z[0] - D).T)))])
                if s >= USED_UP * L - 1e-6:
                    self.short = min(self.short, 0.95 * USED_UP * L / max(float(D @ way(Z)), 1e-9))
                r = min(L, 1.6 * s + 15.0)
                move = s * np.clip(1 - far / r, 0.0, 1.0)
            else:                                             # longer: straight on from its end
                move = np.where(far <= 1e-9, s, 0.0)
            new = new + (-move if end else move)
            only = s <= 0 and self.taken_whole and "pocket opening" in self.taken      # (the seam under a pocket's mouth stays as it is)
            rest = rest + (np.where(far <= 1e-9, 1.0, 0.0) if only else w(far / L))[:, None] * (D - (along(Z, z, s)[0] - Z[0]))
        f = along(Q, c, new) - Q + rest
        f[0], f[-1] = D0, D1
        return f

    # ---- what an edge takes along
    def carry(self, name, k):
        """The edges sewn to this one get its field in their own directions."""
        f = self.F[(name, k)]
        if not np.abs(f).max() > 1e-9:
            return
        if self.taken_whole and "yoke seam" in self.taken and (name, k) not in self.whole:
            return                                            # (what the piece above a yoke seam gives the one below takes)
        R = self.rim(name)
        for edge in R.names[k]:
            for L in self.links.get((name, edge), []):
                ia = R.run(edge, L.ka)
                if L.same or k not in R.spans_of(ia) or (L.other in self.behind and name not in self.behind):
                    continue
                if L.cap:
                    self.sleeve(L, name, k, ia)
                    continue
                O = self.rim(L.other)
                for m in O.spans_of(O.run(L.oedge, L.kb)):
                    if (L.other, m) not in self.F:
                        self.taken_over(L.other, m)

    def along_run(self, name, ia):
        """What is known of a run: how far its points move, the straight move in that, which of them are part of an edge
        that moves as a whole."""
        R, place = self.rim(name), {int(v): i for i, v in enumerate(ia)}
        f, r, w = np.full((len(ia), 2), np.nan), np.zeros((len(ia), 2)), np.zeros(len(ia), bool)
        for k in R.spans_of(ia):
            if (name, k) in self.F:
                whole = (name, k) in self.whole and (name, k) not in self.shaped
                for v, p, q in zip(R.spans[k], self.F[(name, k)], self.rigid[(name, k)]):
                    i = place.get(int(v))
                    if i is not None and (np.isnan(f[i, 0]) or (whole and not w[i])):
                        f[i], r[i], w[i] = p, q, whole
        return f, r, w

    def taken_over(self, o, m):
        """The field of an edge from everything that moved and is sewn to it."""
        O = self.rim(o)
        jdx = O.spans[m]
        so = arcs(O.S[jdx])
        where = {int(v): i for i, v in enumerate(jdx)}
        got, shaped = np.full((len(jdx), 2), np.nan), False    # along and across the edge
        moves, ends, corners = [], {}, []                     # of edges that move as a whole: how far out; what their corners added
        for edge in O.names[m]:
            for L in self.links.get((o, edge), []):
                ib = O.run(edge, L.ka)
                if L.same or L.cap or m not in O.spans_of(ib):
                    continue
                R = self.rim(L.other)
                ia = R.run(L.oedge, L.kb)
                f, r, w = self.along_run(L.other, ia)
                known = ~np.isnan(f[:, 0])
                if known.sum() < 2:
                    continue
                Q = self.X[L.other][ia]
                t, n = self.runs_frames(L.other, Q)
                ca, cb = arcs(R.S[ia]), arcs(O.S[ib])
                ins = [i for i, v in enumerate(ib) if L.a[0] - 0.5 <= cb[i] <= L.a[-1] + 0.5 and int(v) in where]
                sa = np.interp(cb[ins], L.a, L.b)
                here = np.interp(sa, ca, known.astype(float)) > 0.999
                ins, sa = np.array(ins, int)[here], sa[here]
                if not len(ins):
                    continue
                f = np.where(known[:, None], f, 0.0)
                one = 1.0 if L.b[-1] >= L.b[0] else -1.0
                # the other piece gives what this one takes: when the seam moves as a line; at a yoke seam, one line across
                # the back; where a facing meets the lining. (The two halves of a vent lie on each other.)
                back = o in self.behind and L.other in self.behind
                turn = -1.0 if (self.line and (L.shell or back) and not ("vent" in self.taken and "vent" in (edge, L.oedge))) or \
                    "yoke seam" in (edge, L.oedge) or (back and (o in self.liner) != (L.other in self.liner)) else 1.0
                whole = np.interp(sa, ca, w.astype(float)) > 0.5
                if whole.mean() > 0.5:
                    seg = np.diff(Q[known], axis=0)
                    N = unit(R.sign * np.array([seg[:, 1].sum(), -seg[:, 0].sum()]))
                    i = int(np.argmin(np.abs(ca - np.median(sa))))
                    moves.append((turn * float(r[i] @ N), len(ins)))
                    for j in (0, -1):                         # a corner of both edges: as much longer or shorter there
                        end = along(O.S[ib], cb, L.a[j])[0]
                        for q in (0, 1):
                            if math.hypot(*(O.S[jdx[-1 if q else 0]] - end)) < 4.0:
                                i = int(np.argmin(np.abs(ca - L.b[j]) + np.where(known, 0.0, 1e9)))
                                out = t[i] * (-1.0 if L.b[j] < L.b[-1 - j] else 1.0)
                                ends[q] = float((f[i] - r[i]) @ out)
                    continue
                A, C = (f * t).sum(1), (f * n).sum(1)
                if not any((L.other, q) in self.shaped for q in R.spans_of(ia)):
                    met = self.corner_to_corner(o, m, L, ib, cb, ia, ca, one, turn)
                    corners += [q for q in met if q[1] is not None]
                    if len(met) == 2:
                        continue
                before = np.abs(A).max()
                for j in (0, -1):                             # longer or shorter only where this edge ends too
                    end = along(O.S[ib], cb, L.a[j])[0]
                    theirs = along(R.S[ia], ca, L.b[j])[0]
                    if min(math.hypot(*(O.S[jdx[0]] - end)), math.hypot(*(O.S[jdx[-1]] - end))) > 4.0 and \
                            math.hypot(*(R.S[R.corner_at(theirs)] - theirs)) < 4.0:
                        A = A * (1 - falling(np.abs(ca - L.b[j]) / max(abs(L.b[-1] - L.b[0]), 1e-9)))
                if np.abs(A).max() < 0.5 * before and np.abs(C).max() < 0.35 * before:
                    continue                                  # (it only slid along a seam that goes on past its end)
                at = [where[int(i)] for i in ib[ins]]
                got[at, 0], got[at, 1] = one * np.interp(sa, ca, A), turn * np.interp(sa, ca, C)
                shaped |= any((L.other, q) in self.shaped for q in R.spans_of(ia))
        if moves:
            out = sum(a * b for a, b in moves) / sum(b for _, b in moves)
            d = self.across(o, m) * out
            D = []
            for q in (0, 1):
                Z = self.on(o, m)[::-1] if q else self.on(o, m)
                D.append(d - way(Z) * ends[q] if q in ends else self.slid(o, m, q, d))
            self.put(o, m, self.fitted(o, m, d, *D), True, d)
            return
        for i, v in corners:                                  # (it is bent to them when its turn comes)
            self.put_corner(o, i, v)
        ok = np.where(~np.isnan(got[:, 0]))[0]
        if len(ok) < 2 or not np.abs(got[ok]).max() > 1e-6:
            return
        got = np.column_stack([np.interp(so, so[ok], got[ok, q]) for q in range(2)])
        # beyond what is sewn here: as at its end, running out when that goes on for a while
        for far, rest in ((so[ok[0]] - so, so[ok[0]]), (so - so[ok[-1]], so[-1] - so[ok[-1]])):
            if rest > 40.0:
                got = got * np.where(far > 0, falling(far / min(rest, 120.0)), 1.0)[:, None]
        t2, n2 = self.frames(o, m)
        self.put(o, m, t2 * got[:, :1] + n2 * got[:, 1:], shaped=shaped)

    def corner_to_corner(self, o, m, L, ib, cb, ia, ca, one, turn):
        """The corners of o's edge m that meet a corner of what it is sewn to (L; ib, ia: the two runs, cb, ca their arcs),
        and how far each moves for that: [(place in o's outline, move or None when the other one did not)]."""
        O, R, out = self.rim(o), self.rim(L.other), []
        jdx, at = O.spans[m], {int(v): i for i, v in enumerate(ib)}
        here = [cb[at[int(v)]] for v in jdx if int(v) in at]
        if not here:
            return out
        q = min(int(np.searchsorted(ca, np.interp((min(here) + max(here)) / 2, L.a, L.b), side="right")) - 1, len(ia) - 2)
        k = R.span_at.get(int(ia[max(q, 0)]))
        if k is None:
            return out
        (t, n), (t2, n2) = self.frames(L.other, k), self.frames(o, m)
        for end in (0, -1):
            v = int(jdx[end])
            if v not in at or not L.a[0] - CLOSE < cb[at[v]] < L.a[-1] + CLOSE:
                continue
            p = along(R.S[ia], ca, np.interp(cb[at[v]], L.a, L.b))[0]
            i = R.corner_at(p)
            if math.hypot(*(R.S[i] - p)) > CLOSE or i not in (int(R.spans[k][0]), int(R.spans[k][-1])):
                continue
            w, e = self.D.get((L.other, i)), 0 if i == int(R.spans[k][0]) else -1
            out.append((v, None if w is None else t2[end] * one * float(w @ t[e]) + n2[end] * turn * float(w @ n[e])))
        return out

    def turned(self, name, k, whole):
        """A facing grown on to the front is the front turned over at its edge: its neckline and shoulder go as the front's do."""
        if name not in self.over:
            return
        from design import turned_over
        R, f, pc = self.rim(name), self.F[(name, k)], self.over[name]
        for a, b in TURNED.items():
            if a not in R.names[k]:
                continue
            Q = turned_over(pc, R.S[R.spans[k]])
            cq = arcs(Q)
            for m, ns in enumerate(R.names):
                if b in ns and (name, m) not in self.F:
                    s = np.array([foot(Q, cq, p)[0] for p in R.S[R.spans[m]]])
                    self.put(name, m, turned_over(pc, np.c_[np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])], True), whole, shaped=True)

    def faced(self, name, k, whole):
        """A facing is drawn on its shell's own line, all of an edge or part of it: there it moves as the shell does."""
        R, f = self.rim(name), self.F[(name, k)]
        Q = R.S[R.spans[k]]
        cq, rigid = arcs(Q), self.rigid[(name, k)][len(f) // 2]
        for o in self.facings.get(name, ()):
            O = self.rim(o)
            for m, ns in enumerate(O.names):
                if (o, m) in self.F or O.on_fold(m) or not (R.names[k] & ns or (ns == {"centre"} and R.names[k] & {"cb", "cf"})):
                    continue
                hit = [foot(Q, cq, p) for p in O.S[O.spans[m]]]
                if max(h[1] for h in hit) > 1.0:
                    continue
                s = [h[0] for h in hit]
                g = np.c_[np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])]
                if whole and math.hypot(*rigid) > 1e-9:       # straight on: its own corner slides along its own edge
                    D = [self.D.get((o, int(O.spans[m][-1 if q else 0])), None) for q in (0, 1)]
                    D = [(g[-1 if q else 0] if min(s[-1 if q else 0], cq[-1] - s[-1 if q else 0]) < 1.0 else self.slid(o, m, q, rigid))
                         if D[q] is None else D[q] for q in (0, 1)]
                    g = self.fitted(o, m, rigid, *D)
                self.put(o, m, g, whole, rigid)
                if whole:
                    self.wide(o, m)

    def wide(self, o, m):
        """A facing whose neckline moved keeps its width: its own edge goes along. So it does where the front's edge comes
        closer; where that goes further out the facing gets wider (a double-breasted front needs it)."""
        O, f, count = self.rim(o), self.F[(o, m)], len(self.rim(o).names)
        Q = O.S[O.spans[m]]
        cq = arcs(Q)
        for j, ns in enumerate(O.names):
            ends = {j, (j - 1) % count, (j + 1) % count}
            if not ns & OWN or (o, j) in self.F or m in ends:
                continue
            S, n = O.S[O.spans[j]], self.frames(o, j)[1]
            rest = [(O.S[O.spans[x]], arcs(O.S[O.spans[x]])) for x in range(count) if x != m and x not in ends and not O.names[x] & O.names[m]]
            a = np.zeros(len(S))
            for i, p in enumerate(S):
                s, d = foot(Q, cq, p)
                near = min([foot(T, c, p)[1] for T, c in rest] or [1e9])
                a[i] = float(np.array([np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])]) @ n[i]) * smooth((near - d) / 40.0 + 0.5)
            if "neck" not in O.names[m]:
                a = np.maximum(a, 0.0)
            if np.abs(a).max() < 0.5:
                continue
            for q in (0, -1):
                i = int(O.spans[j][q])
                if (o, i) not in self.D:
                    self.put_corner(o, i, self.slid(o, j, 1 if q else 0, n[q] * a[q], True))
            self.put(o, j, n * a[:, None], shaped=True)

    def called(self, name, i):
        """What the two edges that meet in a corner are called, by the lining's names for them."""
        E = self.pcs[name].edges
        return {ALIAS.get(e, e) for e in (E[int(i) - 1], E[int(i)])}

    def behind_corner(self, name, i, ln):
        """The lining's corner behind a corner of its shell, or None: between the same two edges, close by."""
        O, p, want = self.rim(ln), self.rim(name).S[int(i)], self.called(name, i)
        near = [(math.hypot(*(O.S[j] - p)), j) for j in O.corners if self.called(ln, j) == want]
        return min(near)[1] if near and min(near)[0] < self.reach(ln) else None

    def reach(self, ln):
        return max(BEHIND, getattr(self.pcs[ln], "reach", 0.0))

    def lined(self, name, k, whole):
        """The lining behind an edge that moves as a whole goes the same way."""
        if not whole:
            return
        from design import FOLDED_OVER, turned_over
        R, f = self.rim(name), self.F[(name, k)]
        Q = R.S[R.spans[k]]
        cq = arcs(Q)
        mine = {ALIAS.get(e, e) for e in R.names[k]}
        for ln in self.linings.get(name, ()):
            O = self.rim(ln)
            if "facing edge" in R.names[k] and getattr(self.pcs[ln], "over", None) is not None:      # a band or facing folded in: turned over
                for m, ns in enumerate(O.names):
                    if ns & FOLDED_OVER and (ln, m) not in self.F:
                        T = turned_over(self.pcs[ln], Q)
                        s = np.array([foot(T, cq, p)[0] for p in O.S[O.spans[m]]])
                        g = turned_over(self.pcs[ln], np.c_[np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])], True)
                        d = turned_over(self.pcs[ln], self.rigid[(name, k)][len(f) // 2], True)
                        D = [self.slid(ln, m, q, d) for q in (0, 1)]
                        self.put(ln, m, self.fitted(ln, m, d, *D) if math.hypot(*d) > 1e-9 else g, True, d)
                continue
            for m, ns in enumerate(O.names):
                if not mine & ns or (ln, m) in self.F or O.on_fold(m):
                    continue
                S = O.S[O.spans[m]]
                hit = [foot(Q, cq, p) for p in S]
                if np.median([h[1] for h in hit]) > self.reach(ln):
                    continue
                s = np.array([h[0] for h in hit])
                g = np.c_[np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])]
                rigid = self.rigid[(name, k)][len(f) // 2]
                if math.hypot(*rigid) > 1e-9:                 # straight on: its own corners slide along its own edges
                    D = [self.D.get((ln, int(O.spans[m][-1 if q else 0])), None) for q in (0, 1)]
                    D = [self.slid(ln, m, q, rigid) if D[q] is None else D[q] for q in (0, 1)]
                    g = self.fitted(ln, m, rigid, *D)
                self.put(ln, m, g, True, rigid, (name, k) in self.shaped)

    def lap(self, name, k):
        """The pocket pieces drawn on a front's own waist and side go with it as a whole, and it with them; the fly's
        pieces with its waist; one half of a waistband with the other."""
        R, d = self.rim(name), self.whole[(name, k)]
        Q, f = R.S[R.spans[k]], self.F[(name, k)]
        cq = arcs(Q)
        for edge in R.names[k] & LAPS:
            for a, b in self.laps:
                o = b if name == a else a
                if name not in (a, b) or edge not in self.pcs[o].edges:
                    continue
                O = self.rim(o)
                for m, ns in enumerate(O.names):
                    if edge not in ns or (o, m) in self.F:
                        continue
                    S = O.S[O.spans[m]]
                    hit = [foot(Q, cq, p) for p in S]
                    on = np.array([h[1] < 1.0 for h in hit])
                    if on.sum() < 2 or np.hypot(*np.diff(S[on], axis=0).T).sum() < 20.0:
                        continue
                    s = np.array([h[0] for h in hit])
                    c, i = arcs(S), np.where(on)[0]
                    g = np.c_[np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])]
                    g = np.c_[np.interp(c, c[i], g[i, 0]), np.interp(c, c[i], g[i, 1])]          # beyond: as at its end
                    self.F[(o, m)] = g                        # (so that slid() finds it on its way)
                    for end, last in ((0, i[0]), (1, i[-1])):
                        v = O.spans[m][-1 if end else 0]
                        if last in (0, len(S) - 1) and (last == 0) == (end == 0):
                            continue                          # this corner lies on the other piece's line
                        D = self.D[(o, int(v))] if (o, int(v)) in self.D else self.slid(o, m, end, g[-1 if end else 0])
                        far = np.maximum(c - c[last], 0.0) if end else np.maximum(c[last] - c, 0.0)
                        g = g + (far / max(far.max(), 1e-9))[:, None] * (D - g[-1 if end else 0])
                    del self.F[(o, m)]
                    self.put(o, m, g, True, self.rigid[(name, k)][len(f) // 2])
            for o, oe in WITH.get((name, edge), ()):
                self.same_amount(o, oe, float(d @ self.across(name, k)))
        for x, y in (("LEFT", "RIGHT"), ("RIGHT", "LEFT")):
            if x in name and (name, k) == (self.name0, self.k0) and len(R.names[k]) == 1:
                edge = next(iter(R.names[k]))
                if edge in ("inside edge", "waist seam"):
                    self.same_amount(name.replace(x, y), edge, float(d @ self.across(name, k)))

    def same_amount(self, o, edge, out):
        """Edge `edge` of piece o out by as much."""
        if o in self.pcs and edge in self.pcs[o].edges:
            m = next(i for i, ns in enumerate(self.rim(o).names) if edge in ns)
            if (o, m) not in self.F:
                self.put(o, m, self.shifted(o, m, self.across(o, m) * out), True, self.across(o, m) * out)

    def layers(self, name, k):
        """The same line drawn in two pieces that are neither facing nor lining (the two bags of a pocket, its mouth)."""
        R = self.rim(name)
        for edge in R.names[k]:
            for L in self.links.get((name, edge), []):
                if not L.same or name in self.behind or L.other in self.behind or k not in R.spans_of(R.run(edge, L.ka)):
                    continue
                O, Q = self.rim(L.other), R.S[R.spans[k]]
                cq, f = arcs(Q), self.F[(name, k)]
                for m, ns in enumerate(O.names):
                    if L.oedge not in ns or (L.other, m) in self.F:
                        continue
                    hit = [foot(Q, cq, p) for p in O.S[O.spans[m]]]
                    if max(h[1] for h in hit) < 1.0:
                        s = [h[0] for h in hit]
                        self.put(L.other, m, np.c_[np.interp(s, cq, f[:, 0]), np.interp(s, cq, f[:, 1])], (name, k) in self.whole,
                                 self.rigid[(name, k)][len(f) // 2])

    def band(self, name, k):
        """A cuff pulled longer takes the sleeve's end along, half on either side; a sleeve's end pulled wider the cuff."""
        for edge in self.names(name, k):
            to = self.bands.get((name, edge))
            if to is None or name != self.name0:
                continue
            f, Q = self.F[(name, k)], self.on(name, k)
            more = float((f[-1] - f[0]) @ unit(Q[-1] - Q[0]))
            if abs(more) < 0.05:
                continue
            O = self.rim(to[0])
            m = next(i for i, ns in enumerate(O.names) if to[1] in ns)
            if edge != "hem":
                P = self.on(to[0], m)
                for end in (0, 1):
                    self.put_corner(to[0], O.spans[m][-1 if end else 0], unit(P[-1] - P[0]) * more * (0.5 if end else -0.5))
            else:
                for j, ns in enumerate(O.names):
                    if ns == {"end"} and (to[0], j) not in self.F:
                        self.put(to[0], j, self.shifted(to[0], j, self.across(to[0], j) * more / 2), True)

    def sleeve(self, L, name, k, ia):
        """The armhole got longer at the underarm: so does the cap there, by the sleeve's underarm seam moving with the
        side seam. Shorter only when the seam moves as a line; else the cap is drafted flatter."""
        if L.edge != "armhole" or (self.taken_whole and self.taken & {"armhole", "cap", "shoulder"}):
            return
        O = self.rim(L.other)
        if not {"underarm front", "underarm back"} <= set(self.pcs[L.other].edges):
            return
        R, ib = self.rim(name), O.run(L.oedge, L.kb)
        idx = R.spans[k]
        ca, cb = arcs(R.S[ia]), arcs(O.S[ib])
        for j in (0, -1):
            p, q = along(R.S[ia], ca, L.a[j])[0], along(O.S[ib], cb, L.b[j])[0]
            for end in (0, 1):
                if math.hypot(*(R.S[idx[-1 if end else 0]] - p)) > 3.0:
                    continue
                i = O.corner_at(q)
                if math.hypot(*(O.S[i] - q)) > 3.0:
                    continue
                Z = self.on(name, k)[::-1] if end else self.on(name, k)
                longer = -float(self.F[(name, k)][-1 if end else 0] @ way(Z))
                if abs(longer) < 0.05 or (longer < 0 and not self.line):
                    continue
                m = next(q for q in O.spans_of(ib) if i in (int(O.spans[q][0]), int(O.spans[q][-1])))
                W = self.on(L.other, m)
                self.put_corner(L.other, i, -longer * way(W[::-1] if int(O.spans[m][-1]) == i else W))

    # ---- the last hair
    def true(self, most=12.0):
        """Seams whose two sides changed by different amounts: the one that came later is put right at a corner, at the
        hem if it has one."""
        first = {q: i for i, q in enumerate(self.order)}
        for _ in range(4):
            worst = 0.0
            for (name, k), i in list(first.items()):
                R = self.rim(name)
                for edge in R.names[k]:
                    for L in self.links.get((name, edge), []):
                        if L.same or L.cap or k not in R.spans_of(R.run(edge, L.ka)) or L.other not in self.rims:
                            continue
                        O = self.rims[L.other]
                        m = max(O.spans_of(O.run(L.oedge, L.kb)), key=lambda q: first.get((L.other, q), -1))
                        if first.get((L.other, m), -1) <= i:          # (each pair once, from the one that came first)
                            continue
                        if self.laid(name, k) or self.laid(L.other, m):       # (that follows from what it lies on: lay)
                            continue
                        off = self.change(name, edge, L.ka, L.a) - self.change(L.other, L.oedge, L.kb, L.b) - \
                            self.slides.get(link_key(L), 0.0) + self.slides.get(link_key(L, True), 0.0)
                        if abs(off) < 0.1 or abs(off) > (3 * most if name in self.behind and L.other in self.behind else most):
                            continue
                        worst = max(worst, abs(off))
                        back = self.reversed(L) if self.anchored(L.other) and name in self.behind and not self.anchored(name) else None
                        if back is None:
                            self.lengthen(L.other, m, off, L, O)
                        else:
                            self.lengthen(name, k, -off, back, R)
            if worst < 0.1:
                return

    def anchored(self, name):
        """A facing whose own edge is sewn to a lining."""
        return name in self.behind and name not in self.liner and \
            any(L.other in self.liner for e in OWN for L in self.links.get((name, e), []))

    def reversed(self, L):
        return next((b for b in self.links.get((L.other, L.oedge), []) if b.other == L.piece and b.oedge == L.edge and b.kb == L.ka
                     and abs(min(b.a) - min(L.b)) < 1.0), None)

    def flush(self):
        """What is drawn on another piece's line (a facing on its shell, the pocket pieces on the front) lies on it
        afterwards too. -> did anything have to be moved for that?"""
        some = False
        over = [(o, n) for n, os_ in self.facings.items() for o in os_] + [(a, b) for a, b in self.laps]
        for o, name in over:
            if o not in self.rims and name not in self.rims:
                continue
            O, R = self.rim(o), self.rim(name)
            here = {k for n, k in self.F if n == name}
            for m, ns in enumerate(O.names):
                for k, nt in enumerate(R.names):
                    if not ns & nt or O.on_fold(m) or (k not in here and (o, m) not in self.F):
                        continue
                    S, Q = O.S[O.spans[m]], R.S[R.spans[k]]
                    cq, c = arcs(Q), arcs(S)
                    hit = [foot(Q, cq, p) for p in S]
                    on = np.array([h[1] < 1.0 for h in hit])
                    if on.sum() < 2 or np.hypot(*np.diff(S[on], axis=0).T).sum() < 20.0:
                        continue
                    new = self.on(name, k) + self.F.get((name, k), 0.0)
                    cn = arcs(new)
                    f = self.F.get((o, m), np.zeros_like(S))
                    now = self.on(o, m) + f
                    add = np.zeros_like(S)
                    for i in np.where(on)[0]:
                        j = [q for q in (0, -1) if math.hypot(*(Q[q] - S[i])) < 1.0]
                        if j and i not in (0, len(S) - 1):    # (it goes on past the other's corner, the mouth of a pocket)
                            continue
                        if j:                                 # a corner of both
                            add[i] = new[j[0]] - now[i]
                            continue
                        s, _ = foot(new, cn, now[i])
                        if 1e-6 < s < cn[-1] - 1e-6:          # (past its end the other piece has no line)
                            add[i] = along(new, cn, s)[0] - now[i]
                    if np.abs(add).max() < 0.02:
                        continue
                    some = True
                    i = np.where(on)[0]
                    for p, far in ((i[0], c[i[0]] - c), (i[-1], c - c[i[-1]])):      # beyond the common line it runs out
                        out = far > 1e-9
                        add[out] = add[p] * falling(far[out] / max(min(RUN_OUT, far.max()), 1e-9))[:, None]
                    self.F[(o, m)] = f + add
                    for end in (0, 1):                        # and round a corner that is not on it
                        v = add[-1 if end else 0]
                        j = (m + (1 if end else -1)) % len(O.spans)
                        if math.hypot(*v) > 1e-6 and not O.on_fold(j) and not any(O.names[j] & x for x in R.names):
                            P = self.on(o, j)
                            x = arcs(P)
                            x = x if end else x[-1] - x
                            g = self.F.get((o, j), np.zeros_like(P))
                            self.F[(o, j)] = g + falling(x / max(min(RUN_OUT, x.max()), 1e-9))[:, None] * v
        return some

    def fold_back(self):
        """A facing grown on to the front, turned over, lies on the front's neckline and shoulder again: those may have been put
        right after it went along with them. It stays as wide at the shoulder as it got."""
        from design import turned_over
        for name, pc in self.over.items():
            if name not in {n for n, _ in self.F}:
                continue
            R = self.rim(name)
            now = self.X[name] + self.moved(name)
            new = now.copy()
            for a, b in TURNED.items():
                for k, ns in enumerate(R.names):
                    for m, nt in enumerate(R.names):
                        if a not in ns or b not in nt:
                            continue
                        Q0, Q = turned_over(pc, self.X[name][R.spans[k]]), turned_over(pc, now[R.spans[k]])
                        c0, c, idx = arcs(Q0), arcs(Q), R.spans[m]
                        s = np.array([foot(Q0, c0, p)[0] for p in self.X[name][idx]])
                        if a == "neck":
                            to = np.interp(s, c0, c)
                        else:                                 # from the neck out, as far as it is long now
                            L, at = arcs(now[idx])[-1], 0.0 if min(s) < c0[-1] - max(s) else c0[-1]
                            u = np.abs(s - at) / max(np.abs(s - at).max(), 1e-9) * min(L, c[-1])
                            to = u if at == 0.0 else c[-1] - u
                        new[idx] = along(Q, c, to)
            for m, ns in enumerate(R.names):
                if "facing edge" in ns:
                    idx = R.spans[m]
                    c = arcs(R.S[idx])
                    for q, far in ((0, c), (-1, c[-1] - c)):
                        v = new[idx[q]] - now[idx[q]]
                        if math.hypot(*v) > 1e-6:
                            new[idx[1:-1]] += (falling(far / max(min(RUN_OUT, c[-1]), 1e-9))[:, None] * v)[1:-1]
            for k in range(len(R.spans)):
                f = new[R.spans[k]] - self.X[name][R.spans[k]]
                if (name, k) in self.F or np.abs(f).max() > 1e-6:
                    self.F[(name, k)] = f

    # ---- linings
    def course(self, key, now):
        """An edge of a shell or facing before this pull, or as it is now. key: (piece, edge, turned over?)."""
        t, k, over = key
        X = self.X[t] if not now else self.X[t] + self.moved(t)
        return over(X[self.rim(t).spans[k]]) if over else X[self.rim(t).spans[k]]

    def under(self, ln):
        """For every point of a lining's outline before this pull: the lines of its shell and of the facing it is sewn to that it
        lies on, [(key, how far along, how far from that edge's nearer end)]."""
        if ln not in self.beneath:
            from design import FOLDED_OVER, turned_over
            O, pc, keys = self.rim(ln), self.pcs[ln], []
            for t in [t for t, lns in self.linings.items() if ln in lns]:
                for k, ns in enumerate(self.rim(t).names):
                    keys.append(((t, k, None), {ALIAS.get(e, e) for e in ns}))
                    if "facing edge" in ns and getattr(pc, "over", None) is not None:      # (a facing grown on to the front, folded in)
                        keys.append(((t, k, lambda q, pc=pc: turned_over(pc, q)), FOLDED_OVER))
            lines = [(key, ns, self.course(key, False)) for key, ns in keys]
            lines = [(key, ns, Q, arcs(Q)) for key, ns, Q in lines]
            out = []
            for i, p in enumerate(self.X[ln]):
                want, hits = self.called(ln, i), []
                for key, ns, Q, c in lines:
                    if ns & want:
                        s, d = foot(Q, c, p)
                        if d < 1.0:
                            hits.append((key, s, min(s, c[-1] - s), ns))
                out.append(sorted(hits, key=lambda h: -h[2]))
            self.beneath[ln] = out
        return self.beneath[ln]

    def laid(self, name, k):
        """Does all of a lining's edge lie on lines of the pieces it lies behind? (Those of linings.py: the two tailored
        coats have a lining with panels and sleeves of its own.)"""
        if name not in self.liner or getattr(self.pcs[name], "behind", None) is None:
            return False
        if (name, k) not in self.lies:
            ns = self.called_edge(name, k)
            self.lies[(name, k)] = all(any(ns & h[3] for h in self.under(name)[int(i)]) for i in self.rim(name).spans[k])
        return self.lies[(name, k)]

    def called_edge(self, name, k):
        return {ALIAS.get(e, e) for e in self.rim(name).names[k]}

    def lay(self):
        """A lining's edges that are drawn on a line of its shell, or of the facing it is sewn to, lie on that line
        afterwards too, corner on corner, whatever was done to that piece last; its hem stays as far above the shell's."""
        gone = {n for n, _ in self.F}
        done = [ln for ln in dict.fromkeys(o for os_ in self.linings.values() for o in os_) if getattr(self.pcs[ln], "behind", None) and
                (ln in gone or any(t in gone for t, os_ in self.linings.items() if ln in os_))]
        for ln in done:
            O, on, new = self.rim(ln), self.under(ln), self.X[ln] + self.moved(ln)
            was = new.copy()
            for i in O.corners:
                end = next((h for h in on[i] if h[2] < 1.0), None)
                if end is not None:                          # corner on corner; a facing's too, where it ends on the shell's shoulder
                    new[i] = self.course(end[0], True)[0 if end[1] < 1.0 else -1]
                elif self.name0 not in self.liner:           # as far from the shell's corner as before
                    for t in [t for t, os_ in self.linings.items() if ln in os_ and t in self.rims]:
                        j = [j for j in self.rims[t].corners if self.behind_corner(t, j, ln) == i]
                        if j:
                            new[i] = self.X[ln][i] + self.moved(t)[j[0]]
                            break
                    else:
                        if "hem" in self.called(ln, i) and on[i]:
                            new[i] = self.short_hem(on[i][0], self.X[ln][i])
            self.lay_edges(ln, new, was)
        for _ in range(2):
            self.even_hems(done)

    def short_hem(self, hit, p):
        """The end of a lining's hem, at p on one of its shell's seams (hit, see under): as far above the shell's hem as before. One
        far above it (trousers lined to below the knee) stays, unless the shell's hem was pulled up past it."""
        key, s = hit[:2]
        idx = self.rim(key[0]).spans[key[1]]
        Q0, Q = self.course(key, False), self.course(key, True)
        c0, c = arcs(Q0), arcs(Q)
        at = foot(Q, c, p)[0]
        for end in (0, 1):
            if "hem" in self.called(key[0], idx[-1 if end else 0]):
                room = c0[-1] - s if end else s
                if room < BEHIND:
                    at = c[-1] - room if end else room
                else:
                    at = min(at, c[-1] - LEAST) if end else max(at, LEAST)
        return along(Q, c, at)[0]

    def lay_edges(self, ln, new, was):
        """The laid edges of a lining between where its corners are now (new, changed in place), then the others up to them."""
        O, on = self.rim(ln), self.under(ln)
        for k in range(len(O.spans)):
            if not self.laid(ln, k):
                continue
            idx, ns = O.spans[k], self.called_edge(ln, k)
            mine = [next(h for h in on[int(i)] if ns & h[3]) for i in idx]
            marks = [i for i, v in enumerate(idx) if any(math.hypot(*(p - O.S[v])) < 0.6 for p, _, _ in self.pcs[ln].notches)]
            a = 0
            while a < len(idx) - 1:                           # stretch by stretch, each on one edge of one piece
                key = mine[a + 1][0] if a + 1 < len(idx) - 1 else mine[a][0]
                b = a + 1
                while b < len(idx) - 1 and mine[b][0] == key:
                    b += 1
                Q0, Q = self.course(key, False), self.course(key, True)
                c0, c = arcs(Q0), arcs(Q)
                s = np.interp([foot(Q0, c0, self.X[ln][i])[0] for i in idx[a:b + 1]], c0, c)
                to, lo, hi = s.copy(), 0.0, c[-1]
                for end, i in ((0, idx[a]), (-1, idx[b])):
                    if i in (idx[0], idx[-1]):                # its own corner is somewhere else on that line: what is near it makes room
                        at = foot(Q, c, new[i])[0]
                        if "hem" in self.called(ln, i):       # (a lining may be pulled out below the hem)
                            if at < 1e-6:
                                at = lo = min(0.0, float((new[i] - Q[0]) @ way(Q)))
                            elif at > c[-1] - 1e-6:
                                at = hi = c[-1] + max(0.0, -float((new[i] - Q[-1]) @ way(Q[::-1])))
                        by = at - s[end]
                        far = np.abs(s - s[end])
                        near = [abs(s[q - a] - s[end]) - 2.0 for q in marks if a <= q <= b and abs(s[q - a] - s[end]) > 1.0]
                        r = max(1.3 * abs(by) + 2.0, min([3.0 * abs(by) + 60.0, abs(s[-1] - s[0])] + near))
                        if abs(by) > 1e-6:
                            to = to + by * np.clip(1 - far / r, 0.0, 1.0)
                new[idx[a:b + 1]] = along(Q, c, np.clip(to, lo, hi))
                a = b
        for k in range(len(O.spans)):
            idx = O.spans[k]
            if not self.laid(ln, k):
                D = [new[idx[q]] - was[idx[q]] for q in (0, -1)]
                if max(math.hypot(*d) for d in D) > 1e-6:
                    c = arcs(O.S[idx])
                    u = (c / max(c[-1], 1e-9))[:, None]
                    new[idx] = was[idx] + D[0] * (1 - u) + D[1] * u
        for k in range(len(O.spans)):
            f = new[O.spans[k]] - self.X[ln][O.spans[k]]
            if (ln, k) in self.F or np.abs(f).max() > 1e-6:
                self.F[(ln, k)] = f

    def even_hems(self, done):
        """Two linings sewn to each other that end somewhere on their shells' seams (a lining to below the knee): the later one's
        hem goes a hair up or down until the two seams are as long as each other."""
        for n, ln in enumerate(done):
            O = self.rim(ln)
            for k in range(len(O.spans)):
                if not self.laid(ln, k):
                    continue
                for edge in O.names[k]:
                    for L in self.links.get((ln, edge), []):
                        if L.same or L.cap or L.other not in done[:n] or k not in O.spans_of(O.run(edge, L.ka)):
                            continue
                        off = self.change(ln, edge, L.ka, L.a) - self.change(L.other, L.oedge, L.kb, L.b)
                        for end in (0, 1):
                            i = int(O.spans[k][-1 if end else 0])
                            if 0.05 < abs(off) < 12.0 and "hem" in self.called(ln, i) and not any(h[2] < 1.0 for h in self.under(ln)[i]):
                                new = self.X[ln] + self.moved(ln)
                                was = new.copy()
                                Q = new[O.spans[k]]
                                new[i] = new[i] + way(Q[::-1] if end else Q) * off
                                self.lay_edges(ln, new, was)
                                off = 0.0

    def moved(self, name):
        out = np.zeros((len(self.X[name]), 2))
        for (n, k), f in self.F.items():
            if n == name:
                out[self.rims[n].spans[k]] = f
        return out

    def tied(self, name, i):
        """Is a corner of a facing or a pocket piece a corner of the piece it is drawn on? It stays with that one."""
        p = self.rim(name).S[int(i)]
        return any(min(math.hypot(*(self.rim(n).S[j] - p)) for j in self.rim(n).corners) < 1.0
                   for n in [t for t, os_ in self.facings.items() if name in os_] + [b for a, b in self.laps if a == name])

    def lengthen(self, name, k, by, L, R):
        """An edge made `by` longer at the corner where that shows least."""
        from design import _fold_dir
        idx, ib = R.spans[k], R.run(L.oedge, L.kb)
        c = arcs(R.S[ib])
        ends = [along(R.S[ib], c, a)[0] for a in (L.b.min(), L.b.max())]
        likes = lambda ns: 0 if "hem" in ns else 1 if ns & {"waist", "cf", "vent"} else 2 if "armhole" in ns else 3
        can = []
        for end in (0, 1):
            i = int(idx[-1 if end else 0])
            if min(math.hypot(*(R.S[i] - p)) for p in ends) < 4.0 and _fold_dir(self.pcs[name], R.S[i]) is None and not self.tied(name, i):
                can.append((likes(R.names[(k + (1 if end else -1)) % len(R.spans)]), end))
        if not can:
            return
        end = min(can)[1]
        Q = self.X[name][idx] + self.F[(name, k)]
        Z = Q[::-1] if end else Q
        v = -way(Z) * by
        c = arcs(R.S[idx])
        # along the edge every point of this stretch a share of it, so it keeps its shape
        a, b = sorted(foot(R.S[idx], c, p)[0] for p in ends)
        u = np.clip((c - a) / max(b - a, 1e-9), 0.0, 1.0)
        t = np.gradient(Q, axis=0)
        t = t / np.maximum(np.hypot(*t.T), 1e-9)[:, None] * (1.0 if end else -1.0)
        g = t * (by * (u if end else 1 - u))[:, None]
        g[-1 if end else 0] = v
        self.F[(name, k)] = self.F[(name, k)] + g
        j = (k + (1 if end else -1)) % len(R.spans)
        P = self.X[name][R.spans[j]]
        c = arcs(P)
        x = c / max(c[-1], 1e-9)
        x = x if end else 1 - x
        w = (1 - x) if turning(P) < 12.0 else falling(x)
        self.F[(name, j)] = self.F.get((name, j), np.zeros_like(P)) + w[:, None] * v


def link_key(L, back=False):
    """One side of a seam's stretch: (piece, edge, run, where it starts)."""
    return (L.other, L.oedge, L.kb, round(float(min(L.b)))) if back else (L.piece, L.edge, L.ka, round(float(min(L.a))))


def foot(Q, c, p):
    """(arc, distance) of the place on the line Q nearest to p (c: its arcs)."""
    a, ab = Q[:-1], Q[1:] - Q[:-1]
    t = np.clip(((p - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    d = np.hypot(*(a + ab * t[:, None] - p).T)
    i = int(np.argmin(d))
    return float(c[i] + t[i] * (c[i + 1] - c[i])), float(d[i])


def _stretch(Q, c, a):
    """How long the line Q is between two places given on it as it was drafted (c: its points' arcs then)."""
    lo, hi = float(min(a[0], a[-1])), float(max(a[0], a[-1]))
    s = np.concatenate([[lo], c[(c > lo + 1e-6) & (c < hi - 1e-6)], [hi]])
    return float(np.hypot(np.diff(np.interp(s, c, Q[:, 0])), np.diff(np.interp(s, c, Q[:, 1]))).sum())


def shells(G):
    """[(facing or lining, the piece it is drafted on)]."""
    from design import facing_twins, lining_twins
    return facing_twins(G) + [(ln, t) for ln, ts in lining_twins(G).items() for t in ts]


def shell(G, pairs, name, at):
    """The piece to move for an edge of a facing or a lining: its shell, where it is drawn on the shell's own line (it
    follows that), else itself."""
    from design import _on_run
    pcs = {pc.name: pc for pc in G.pieces}
    if name in pcs and any(f == name for f, _ in pairs):
        pc = pcs[name]
        edge = pc.edges[Rim(pc, pc.seam).nearest(np.asarray(at, float))[0]]
        for f, s in pairs:
            for e in ("cb", "cf") if edge == "centre" else (edge,):
                if f == name and e in pcs[s].edges and _on_run(pcs[s], e, np.asarray(at, float))[3] < 1.0:
                    return shell(G, pairs, s, at)
    return name


def pull(G, table, edits, links):
    """The whole edges and corners of `edits` [(place in the design's list, edit)] at work, one after the other. table: piece ->
    [points as drafted, how far they move], as design.apply_edits keeps it, with what the points of the design did;
    pieces that join get a line in it.
    -> (edits that do not find their edge, [(place in the list, piece, the outline's points that move with it, as a
    whole?)], notes). G.design_slid: {link_key: how much longer that stretch got where the piece beyond it on the same
    seam got as much shorter}: no misfit."""
    import design
    pcs = {pc.name: pc for pc in G.pieces}
    rims = {name: Rim(pcs[name], orig) for name, (orig, _) in table.items()}
    X = {name: orig + disp for name, (orig, disp) in table.items()}
    stale, went, by = [], [], {}
    G.design_slid = {}
    for i, e, last in [(i, e_, e_ is es[-1]) for i, e in edits for es in [_square(G, X, rims, e, links)] for e_ in es]:
        P = Pull(G, X, rims, e, links)
        out = P.go()
        if out is None:
            if last:
                stale.append(e)
            continue
        for name, f in out.items():
            X[name] = X[name] + f
            by[name] = by.get(name, 0.0) + f
        for (name, k), f in P.F.items():
            if np.abs(f).max() > 0.05:
                went.append((i, name, rims[name].spans[k], (name, k) in P.whole))
        for key, v in P.slides.items():
            G.design_slid[key] = G.design_slid.get(key, 0.0) + v
    notes = _pleats(G, by, design.lining_twins(G), pcs, rims) if links else []
    for name in X:
        table[name] = [rims[name].S, X[name] - rims[name].S]
    return stale, went, notes


def _square(G, X, rims, e, links):
    """A corner of a folded band pulled: its two edges, each moved whole. The band stays a rectangle, so its ends, which are sewn to each
    other or to the next band, stay as long as each other."""
    import design
    pc = next((pc for pc in G.pieces if pc.name == e["piece"]), None)
    if e.get("grab") != "corner" or pc is None or not design.fold_axis(pc, pc.seam):
        return [e]
    R = Pull(G, X, rims, e, links).rim(pc.name)
    if len(R.spans) != 4 or any(arcs(R.S[s])[-1] - math.hypot(*(R.S[s[-1]] - R.S[s[0]])) > 0.05 for s in R.spans):
        return [e]
    at = np.asarray(e["at"], float)
    k = min(range(4), key=lambda j: math.hypot(*(R.S[R.spans[j][0]] - at)))
    if math.hypot(*(R.S[R.spans[k][0]] - at)) > 30.0:
        return [e]
    out = []
    for j in (k, (k - 1) % 4):
        Q = R.S[R.spans[j]]
        n, mid = R.out(j), along(Q, arcs(Q), arcs(Q)[-1] / 2)[0]
        d = n * float(n @ np.asarray(e["d"], float))
        if math.hypot(*d) > 0.05:
            out.append(dict(e, at=[float(v) for v in mid], d=[float(v) for v in d], grab="edge"))
    return out or [e]


def _pleats(G, by, linings, pcs, rims):
    """A lining cut on the fold where its shell has a seam (a sport coat's centre back) cannot follow that seam: its pleat
    takes it up. Notes; G.design_pleats: {lining: how much}."""
    notes = []
    G.design_pleats = dict(getattr(G, "design_pleats", {}))
    for ln, twins in linings.items():
        for t in twins:
            if ln not in rims or t not in rims or not pcs[ln].fold:
                continue
            O, R = rims[ln], rims[t]
            for k, ns in enumerate(O.names):
                if not O.on_fold(k):
                    continue
                for m, nt in enumerate(R.names):
                    if ns & nt and not R.on_fold(m) and t in by:
                        a, b = O.S[O.spans[k][0]], O.S[O.spans[k][-1]]
                        off = float(np.abs(by[t][R.spans[m]] @ (np.array([-(b - a)[1], (b - a)[0]]) / max(math.hypot(*(b - a)), 1e-9))).max())
                        if off > 1.0:
                            G.design_pleats[ln] = G.design_pleats.get(ln, 0.0) + off
                            notes.append("%s is cut on the fold, so it cannot follow the shell's %s there (up to %.0f mm): its pleat takes up the "
                                         "difference. To follow it exactly, cut the lining with a seam there instead." % (pcs[ln].ref, sorted(ns & nt)[0], off))
    return notes


def true_up(G, links, pieces, most=12.0):
    """Two seams of finished outlines that ended up different (a top and an under sleeve whose caps were drafted anew
    together): the later piece's is put right at the corner where it shows least. pieces: the ones to look at."""
    pcs = {pc.name: pc for pc in G.pieces if pc.name in pieces and hasattr(pc, "seam0") and len(pc.seam0) == len(pc.seam)}
    if not pcs or (len(pcs) < 2 and not any(L.other == k[0] and not L.same for k, ls in links.items() if k[0] in pcs for L in ls)):
        return
    P = Pull(G, {n: np.array(pc.seam0, float) for n, pc in pcs.items()}, {n: Rim(pc, pc.seam0) for n, pc in pcs.items()},
             {"piece": "", "at": [0, 0], "d": [0, 0], "grab": "edge"}, {k: [L for L in ls if L.other in pcs] for k, ls in links.items() if k[0] in pcs})
    P.F, P.order, P.slides = {}, [], {}
    for n, pc in pcs.items():
        for k, idx in enumerate(P.rims[n].spans):
            P.F[(n, k)] = (np.asarray(pc.seam, float) - np.asarray(pc.seam0, float))[idx]
            P.order.append((n, k))
    P.true(most)
    for n, pc in pcs.items():
        S = P.X[n] + P.moved(n)
        if np.abs(S - np.asarray(pc.seam, float)).max() > 1e-6:
            pc.seam = [S[i] for i in range(len(S))]
            pc.refresh()


# ------------------------------------------------------------------ selftest

def _selftest_pulls(garment, mm=15.0):
    """Every edge of every piece of a garment pulled out and in, both ways. -> (how many, what went wrong)."""
    import copy
    import design
    import wardrobe as W
    from womens import WOMENS
    raw, m = W.load_measurements(os.path.join(os.path.dirname(HERE), "models", "womens_sample.json" if garment in WOMENS else "mens_sample.json"))
    G0 = W.build_garment(garment, raw, m)
    links, bad, n = design.seam_links(G0), [], 0
    for pc in G0.pieces:
        R = Rim(pc, pc.seam)
        for k, idx in enumerate(R.spans):
            Q = R.S[idx]
            c = arcs(Q)
            if c[-1] < 12 or R.on_fold(k):
                continue
            j = max(1, int(np.searchsorted(c, c[-1] / 2)))
            t = unit(Q[j] - Q[j - 1])
            out = R.sign * np.array([t[1], -t[0]])
            sewn = any(not L.same for e in R.names[k] for L in links.get((pc.name, e), []))
            for move in ("fit", "line") if sewn else ("fit",):
                for by in (mm, -mm):
                    n += 1
                    cfg = copy.deepcopy(raw)
                    design.store(cfg, garment, {}, [{"piece": pc.name, "at": along(Q, c, c[-1] / 2)[0].tolist(), "d": (out * by).tolist(),
                                                     "r": 80.0, "move": move, "grab": "edge"}])
                    G = W.build_garment(garment, cfg, m)
                    what = [x for x in G.design_notes if "sewn together" in x or design.FOLDED in x or "folds over" in x or "skipped" in x]
                    if what:
                        bad.append("%s %s %s %s %+.0f: %s" % (garment, pc.name, "/".join(sorted(R.names[k])), move, by, what[0]))
    return n, bad


def selftest(garments=()):
    import copy
    import design
    import wardrobe as W
    ok = []

    def check(cond, what):
        ok.append(bool(cond))
        print(("  ok   " if cond else "  FAIL ") + what)
    here = os.path.join(os.path.dirname(HERE), "models")
    raw, m = W.load_measurements(os.path.join(here, "mens_sample.json"))

    def pulled(g, piece, edge, d, move="fit", grab="edge"):
        # d: (out of the edge, down)
        G0 = W.build_garment(g, raw, m)
        pc = next(p for p in G0.pieces if p.name == piece)
        run = np.asarray(max(pc.edge_runs(edge), key=lambda r: arcs(np.asarray(r))[-1]))
        at = run[-1] if grab == "corner" else along(run, arcs(run), arcs(run)[-1] / 2)[0]
        d = [d[0] * (1.0 if at[0] > np.mean(np.asarray(pc.seam), axis=0)[0] else -1.0), d[1]]
        cfg = copy.deepcopy(raw)
        design.store(cfg, g, {}, [{"piece": piece, "at": at.tolist(), "d": d, "r": 80.0, "move": move, "grab": grab}])
        return G0, W.build_garment(g, cfg, m), cfg
    L = lambda G, n, e: next(p for p in G.pieces if p.name == n).edge_len(e)
    A, B, cfg = pulled("tee", "FRONT", "hem", [0.0, 40.0])
    check(cfg["design"]["tee"]["edits"][0]["grab"] == "edge" and design.for_garment(cfg, "tee")["edits"][0]["grab"] == "edge", "a whole edge is kept in the file")
    more = [L(B, n, "side") - L(A, n, "side") for n in ("FRONT", "BACK")]
    check(min(more) > 35 and abs(more[0] - more[1]) < 0.5, "front hem down: both side seams longer by as much (%.1f, %.1f)" % tuple(more))
    check(not B.design_notes, "and nothing is left to say about the seams")
    A, B, _ = pulled("tee", "FRONT", "side", [20.0, 0.0])
    cap, hole = (sum(L(B, n, e) - L(A, n, e) for n, e in q) for q in ([("SLEEVE", "cap")], [("FRONT", "armhole"), ("BACK", "armhole")]))
    check(hole > 30 and abs(cap - hole) < 1.5, "side let out: the sleeve is as much wider as the armhole (%.1f, %.1f)" % (cap, hole))
    A, B, _ = pulled("tee", "FRONT", "side", [20.0, 0.0], "line")
    check(abs(sum(L(B, n, "hem") - L(A, n, "hem") for n in ("FRONT", "BACK"))) < 1.0, "side moved as a line: the hem is as long as before")
    A, B, _ = pulled("tee", "FRONT", "side", [20.0, 10.0], "fit", "corner")
    check(not [x for x in B.design_notes if "sewn together" in x] and abs(L(B, "FRONT", "side") - L(A, "FRONT", "side")) > 0.5, "a corner pulled swings both its edges")
    A, B, _ = pulled("sport_coat", "TOP SLEEVE", "hem", [0.0, -25.0])
    less = [L(A, n, "hem") - L(B, n, "hem") for n in ("TOP SLEEVE", "UNDER SLEEVE")]
    more = [L(A, n, "front seam") - L(B, n, "front seam") for n in ("TOP SLEEVE", "UNDER SLEEVE", "TOP SLEEVE LINING", "UNDER SLEEVE LINING")]
    check(max(more) - min(more) < 1.0 and min(more) > 23 and not B.design_notes, "a lined sleeve shortened at its hem: shell and lining alike (%s)" % ", ".join("%.1f" % v for v in more))
    n, bad = 0, []
    for g in garments or ("tee", "shirt", "vest", "skirt", "hoodie", "womens_pants"):
        k, b = _selftest_pulls(g)
        n, bad = n + k, bad + b
    for b in bad[:12]:
        print("       " + b[:300])
    check(not bad, "%d edges pulled out and in, both ways: every seam still fits, nothing folds" % n)
    print("EDGES SELFTEST " + ("PASS" if all(ok) else "FAIL"))
    return 0 if all(ok) else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest([a for a in sys.argv[1:] if not a.startswith("-")]))
    print(__doc__)
