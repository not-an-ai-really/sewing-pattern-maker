#!/usr/bin/env python3
"""
assemble3d.py - the garment as it is cut and sewn, for the 3D fit preview (IMPROVEMENTS_3D.md,
phase 1).

3D-2, instances: one object per piece of fabric actually cut. A pattern piece is drafted
once, often as half of itself, and its label says how many to cut and how; an instance is one
of those pieces of cloth:

    fold            one whole piece per copy, the half mirrored across its fold line and joined
                    to it there; its edges are named twice, half "a" (as drafted) and "b"
    pair, two       cut from doubled fabric (wardrobe.layout_fabric lays both out that way): half
                    the copies as drafted, half mirrored (for a "two" piece the mirror is the
                    same shape, its other face up)
    single, bias    cut from one layer, print side up: every copy as drafted. Two bias halves (the
                    felt under collar, butted at the centre back) are a left and a right: the
                    second is turned over, as felt has no wrong side

Each fabric is a layer: lining, interfacing and pocketing are their own; self, rib, felt and
corduroy are the shell. Instances carry the stitching line (3D sews stitching lines, not cut
lines), the name of every segment, the notches, the grain direction and the area.

3D-3, the seam graph (`seam_graph(G)`): every outline and fold crease run gets a role (sewn,
fold, free, overlap, dart, placement, bonded), and seams join stretches of two runs with
ordered match points (the ends, matched notch letters, run joins). It is derived from the
sewing steps; where the steps cannot say it, the builder's `G.seam3d(...)` hints do (see
`drafting.Garment.seam3d`). `seam_graph_problems(G)` is the soundness check used by the
selftest and the sweep.

    python tools\\assemble3d.py --selftest
    python tools\\assemble3d.py --only skirt          (list the skirt's instances)
"""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

ON_LINE = 0.05            # mm: a stitching-line point this close to the fold line is on it
OWN_LAYER = ("lining", "interfacing", "pocketing")


def layer_of(fabric):
    return fabric if fabric in OWN_LAYER else "shell"


def _area(P):
    a = np.asarray(P, float)
    return 0.5 * float(np.dot(a[:, 0], np.roll(a[:, 1], -1)) - np.dot(a[:, 1], np.roll(a[:, 0], -1)))


def _reflect(P, p0, p1):
    """Points P mirrored across the line through p0 and p1."""
    P = np.asarray(P, float)
    d = (p1 - p0) / np.hypot(*(p1 - p0))
    v = P - p0
    return p0 + 2 * np.outer(v @ d, d) - v


class Instance:
    """One piece of fabric as cut. outline: the stitching line (N x 2, mm, y down, the same
    turning sense as the drafted piece); edges[i]: (name, half) of the segment from outline[i]
    to outline[i + 1]; notches: [(point, letter, double, half)]; grain: unit vector."""

    def __init__(self, pc, fabric, copy, mirrored, whole, outline, edges, notches, grain):
        self.piece, self.fabric, self.copy = pc, fabric, copy
        self.layer = layer_of(fabric)
        self.mirrored, self.whole = mirrored, whole
        self.outline = np.asarray(outline, float)
        self.edges, self.notches, self.grain = edges, notches, grain

    @property
    def id(self):
        return "%s/%s%d%s" % (self.piece.id, "" if self.fabric == "self" else self.fabric[:3] + "-", self.copy,
                              "m" if self.mirrored else "")

    @property
    def area(self):
        return abs(_area(self.outline))

    def edge_len(self, name, half=None):
        """Length of the segments called name (on one half of a whole piece, or all)."""
        n = len(self.outline)
        return float(sum(np.hypot(*(self.outline[(i + 1) % n] - self.outline[i]))
                         for i, (e, h) in enumerate(self.edges) if e == name and (half is None or h == half)))

    def __repr__(self):
        return "<%s %s %s%s%s %.0f cm2>" % (self.id, self.piece.name, self.layer, " whole" if self.whole else "",
                                           " mirrored" if self.mirrored else "", self.area / 100)


def unfold(pc):
    """(outline, edges, notches) of a piece cut on the fold, as one whole piece: the half from
    the end of its fold run round to its start (half "a"), then the mirror image back (half
    "b"). Raises ValueError for a fold that is not one straight run of the stitching line with
    the half wholly on one side of it, which a builder must not draft."""
    if len(pc.fold) != 1:
        raise ValueError("%s: %d fold lines (one is expected)" % (pc.ref, len(pc.fold)))
    p0, p1 = (np.asarray(p, float) for p in pc.fold[0])
    S = np.asarray(pc.seam, float)
    n = len(S)
    d = (p1 - p0) / np.hypot(*(p1 - p0))
    side = (S - p0) @ np.array([-d[1], d[0]])
    if side.min() < -ON_LINE and side.max() > ON_LINE:
        raise ValueError("%s: the stitching line crosses its fold line" % pc.ref)
    on = np.abs(side) < ON_LINE
    fold_seg = [bool(on[i] and on[(i + 1) % n]) for i in range(n)]
    runs = [i for i in range(n) if fold_seg[i] and not fold_seg[i - 1]]
    if len(runs) != 1 or all(fold_seg):
        raise ValueError("%s: the fold is not one run of the stitching line (%d runs)" % (pc.ref, len(runs)))
    i0 = runs[0]
    i1 = i0
    while fold_seg[(i1 + 1) % n]:
        i1 = (i1 + 1) % n
    start = (i1 + 1) % n                       # the fold's far end: the half runs from here...
    idx = [start]
    while idx[-1] != i0:                       # ...round to the fold's near end
        idx.append((idx[-1] + 1) % n)
    P = S[idx]
    E = [pc.edges[idx[k]] for k in range(len(idx) - 1)]
    M = _reflect(P, p0, p1)
    outline = np.vstack([P, M[::-1][1:-1]])
    edges = [(e, "a") for e in E] + [(E[j], "b") for j in range(len(E) - 1, -1, -1)]
    notches = []
    for p, letter, double in pc.notches:
        p = np.asarray(p, float)
        notches.append((p, letter, double, "a"))
        if abs((p - p0) @ np.array([-d[1], d[0]])) > ON_LINE:      # one on the fold stays one
            notches.append((_reflect([p], p0, p1)[0], letter, double, "b"))
    return outline, edges, notches


def _mirror_free(outline, edges, notches, grain):
    """A free piece mirrored (x -> -x about its middle), point order reversed so it keeps the
    drafted turning sense, each segment keeping its name."""
    cx = (outline[:, 0].min() + outline[:, 0].max()) / 2
    flip = lambda P: np.c_[2 * cx - np.asarray(P, float)[:, 0], np.asarray(P, float)[:, 1]]
    O = flip(outline)[::-1]
    n = len(O)
    # reversed order: new segment k joins old points n-1-k and n-2-k, i.e. old segment n-2-k
    E = [edges[(n - 2 - k) % n] for k in range(n)]
    N = [(flip([p])[0], letter, double, half) for p, letter, double, half in notches]
    G = None if grain is None else np.array([-grain[0], grain[1]])
    return O, E, N, G


def instances(G):
    """Every piece of fabric cut for garment G, in piece order: [Instance]."""
    out = []
    for pc in G.pieces:
        g = None
        if pc.grain is not None:
            v = np.asarray(pc.grain[1], float) - np.asarray(pc.grain[0], float)
            g = v / max(np.hypot(*v), 1e-9)
        base = (np.asarray(pc.seam, float), [(e, "a") for e in pc.edges],
                [(np.asarray(p, float), l_, d_, "a") for p, l_, d_ in pc.notches], g)
        for fabric, count, how in pc.cuts:
            if how == "fold":
                o, e, nt = unfold(pc)
                out += [Instance(pc, fabric, k + 1, False, True, o, e, nt, g) for k in range(count)]
            elif how in ("pair", "two") or (how == "bias" and count == 2 and pc.fold):
                mirrored = _mirror_free(*base)
                for k in range(count):
                    m_ = k % 2 == 1
                    o, e, nt, gg = mirrored if m_ else base
                    out.append(Instance(pc, fabric, k // 2 + 1, m_, False, o, e, nt, gg))
            else:                                                  # single, bias
                out += [Instance(pc, fabric, k + 1, False, False, base[0], base[1], base[2], g)
                        for k in range(count)]
    return out


# ------------------------------------------------------------------ seam graph (3D-3)

ROLES = ("sewn", "fold", "free", "overlap", "dart", "placement", "bonded")
RATIO = 0.92              # an edge shorter than this against its seam is a knit band stretched on, not ease
TOP_NOTCH = "D"           # the notch on a sleeve cap that meets the shoulder seam (drafting.py)
NOTCH_TIE = 2.0           # two ways round whose notches fit within 2% of the seam of each other are a tie


class EdgeRun:
    """A maximal contiguous run of outline segments with the same edge name on one instance
    (a whole piece's run may cross its fold, e.g. a neckline from shoulder to shoulder), or
    the crease itself of a whole piece (`kind == "fold"`, the straight line across the piece,
    not on its outline). `pts` runs along the outline's turning sense; `cum` is the arc length
    at each point; `notches`: [(arc, letter, double)] on this run."""

    def __init__(self, inst, idx, name, segs, pts, halves, kind="outline"):
        self.inst, self.idx, self.name, self.kind = inst, idx, name, kind
        self.segs, self.halves = segs, halves
        self.pts = np.asarray(pts, float)
        d = np.hypot(*(self.pts[1:] - self.pts[:-1]).T)
        self.cum = np.concatenate([[0.0], np.cumsum(d)])
        self.length = float(self.cum[-1])
        self.notches = []
        self.role = None
        self.seam_count = 0
        self._covered = []
        self.closed = False
        self.slot = ("ab" if len(set(halves)) > 1 else halves[0]) if inst.whole and kind == "outline" \
            else (("b" if inst.mirrored else "a") if kind == "outline" else None)

    def point_at(self, s):
        s = max(0.0, min(self.length, float(s)))
        i = int(np.searchsorted(self.cum, s, side="right") - 1)
        i = max(0, min(len(self.pts) - 2, i))
        L = self.cum[i + 1] - self.cum[i]
        t = 0.0 if L < 1e-12 else (s - self.cum[i]) / L
        return self.pts[i] + (self.pts[i + 1] - self.pts[i]) * t

    def project(self, p):
        """(arc, distance) of the nearest point of the run to p."""
        p = np.asarray(p, float)
        A, B = self.pts[:-1], self.pts[1:]
        AB = B - A
        L2 = np.maximum((AB * AB).sum(axis=1), 1e-18)
        t = np.clip(((p - A) * AB).sum(axis=1) / L2, 0.0, 1.0)
        d = np.hypot(*(A + AB * t[:, None] - p).T)
        k = int(np.argmin(d))
        return float(self.cum[k] + t[k] * (self.cum[k + 1] - self.cum[k])), float(d[k])

    def __repr__(self):
        return "<%s %s %s %.1f mm%s>" % (self.inst.id, self.name, self.kind, self.length,
                                         " sewn" if self.role == "sewn" else "")


def _build_runs(inst):
    """All edge runs of an instance (outline runs in outline order, then a fold crease run
    for a whole piece folded from half a to half b)."""
    n = len(inst.outline)
    names = [e for e, h in inst.edges]
    runs = []
    if all(names[i] == names[0] for i in range(n)):
        groups = [list(range(n))]
    else:
        start = next(i for i in range(n) if names[i] != names[(i - 1) % n])
        groups, cur = [], []
        for k in range(n):
            i = (start + k) % n
            if cur and names[i] != names[cur[-1]]:
                groups.append(cur)
                cur = []
            cur.append(i)
        groups.append(cur)
    for gi, segs in enumerate(groups):
        name = names[segs[0]]
        pts = [inst.outline[segs[0]]] + [inst.outline[(j + 1) % n] for j in segs]
        halves = [inst.edges[j][1] for j in segs]
        runs.append(EdgeRun(inst, gi, name, segs, pts, halves))
    # notches: nearest run (an interior notch belongs to one run; one at a corner is kept on
    # the run whose segment it projects onto within tolerance)
    for p, letter, double, half in inst.notches:
        best = None
        for r in runs:
            a, d = r.project(p)
            if best is None or d < best[0] - 1e-9:
                best = (d, r, a)
        if best is not None and best[0] <= 15.0:
            best[1].notches.append((best[2], letter, double))
    for r in runs:
        r.notches.sort(key=lambda t: t[0])
    if inst.whole:
        k = len(inst.edges) // 2
        chord = [inst.outline[0], inst.outline[k]]
        fr = EdgeRun(inst, len(runs), "fold", [], chord, ["a", "b"], kind="fold")
        runs.append(fr)
    inst._runs = runs
    return runs


def runs_of(inst):
    return inst._runs if hasattr(inst, "_runs") else _build_runs(inst)


def edge_runs(inst, name):
    return [r for r in runs_of(inst) if r.kind == "outline" and r.name == name]


class _Seg:
    """A stretch [a, b] of one run in a chain, traversed forward (rev False: a -> b) or
    backward (rev True: b -> a). Full runs have a=0, b=run.length."""
    __slots__ = ("run", "rev", "length", "a0", "a1")

    def __init__(self, run, rev=False, a=0.0, b=None):
        self.run, self.rev = run, bool(rev)
        self.a0 = float(a)
        self.a1 = float(run.length if b is None else b)
        self.length = abs(self.a1 - self.a0)

    def arc(self, u):
        return self.a0 + u if not self.rev else self.a1 - u

    def point(self, u):
        return self.run.point_at(self.arc(u))

    def notches(self):
        out = []
        lo, hi = min(self.a0, self.a1), max(self.a0, self.a1)
        for a, letter, double in self.run.notches:
            if lo - 1e-9 <= a <= hi + 1e-9:
                u = (a - self.a0) if not self.rev else (self.a1 - a)
                u = max(0.0, min(self.length, u))
                out.append((u, letter, double))
        return out

    def flipped(self):
        return _Seg(self.run, not self.rev, self.a0, self.a1)

    def sub(self, u0, u1):
        """The part of this seg from local u0 to u1, same direction."""
        if not self.rev:
            return _Seg(self.run, False, self.a0 + u0, self.a0 + u1)
        return _Seg(self.run, True, self.a1 - u1, self.a1 - u0)


def _subchain(chain, s0, s1):
    """The stretch [s0, s1] of a chain as a new chain (open), clipping segments."""
    if s1 < s0:
        s0, s1 = s1, s0
    segs = []
    for i, sg in enumerate(chain.segs):
        lo, hi = chain.cum[i], chain.cum[i + 1]
        a, b = max(s0, lo), min(s1, hi)
        if b - a < 1e-7:
            continue
        segs.append(sg.sub(a - lo, b - lo))
    return _Chain(segs, False)


def _chain_breakpoints(chain):
    return [float(x) for x in chain.cum[1:-1]] if len(chain.segs) > 1 else []


def _turns(chain):
    """The ways round to try: pieces joined end to end (`_join`) only turn as a whole, from each
    place their ring can be cut; loose ones each on its own."""
    if chain.joined:
        return [t for c in chain.ways or [chain] for t in (c, c.reversed())]
    return [chain.with_revs(b) for b in range(1 << len(chain.segs))]


def _align_score(chainA, chainB):
    """Best notch/join alignment score over all the ways round (no seams emitted)."""
    got = [r[0] for ca in _turns(chainA) for cb in _turns(chainB) for r in [_score_pair(ca, cb)] if r is not None]
    return max(got) if got else -1e18


class _Chain:
    """An ordered path of runs from one seam end to the other, or a closed loop.
    segs: [_Seg]; closed: the last seg's end joins the first seg's start."""

    def __init__(self, segs, closed=False):
        self.segs = list(segs)
        self.closed = bool(closed)
        self.joined = False       # each seg starts where the one before it was sewn to it...
        self.ways = None          # ...and, for a ring cut open, the chains cut at its other joins
        self.lens = [s.length for s in self.segs]
        self.cum = np.concatenate([[0.0], np.cumsum(self.lens)])
        self.length = float(self.cum[-1])

    def loc(self, s):
        """(seg index, u within that seg) at chain position s (0..length; wraps when closed)."""
        if not len(self.segs):
            return None
        if self.closed:
            s = s % self.length
        s = max(0.0, min(self.length, float(s)))
        i = int(np.searchsorted(self.cum, s, side="right") - 1)
        i = max(0, min(len(self.segs) - 1, i))
        return i, s - self.cum[i]

    def point(self, s):
        i, u = self.loc(s)
        return self.segs[i].point(u)

    def notches(self):
        out = []
        for i, sg in enumerate(self.segs):
            for u, letter, double in sg.notches():
                out.append((float(self.cum[i] + u), letter, double))
        return out

    def reversed(self):
        return _Chain([s.flipped() for s in reversed(self.segs)], self.closed)

    def with_revs(self, bits):
        return _Chain([s if ((bits >> k) & 1) == 0 else s.flipped() for k, s in enumerate(self.segs)],
                      self.closed)

    def __repr__(self):
        return "<chain %s %s %.1f>" % ("+".join("%s%s" % (s.run.inst.id, "" if not s.rev else "'") for s in self.segs),
                                       "closed" if self.closed else "open", self.length)


class SeamSide:
    """A stretch of one edge run, sewn from arc `a` to arc `b` (a<b or a>b; traversal is a->b).
    Local seam coordinate u runs 0..abs(b-a)."""

    def __init__(self, run, a, b):
        self.run, self.a, self.b = run, float(a), float(b)
        self.length = abs(self.b - self.a)
        self.sign = 1.0 if self.b >= self.a else -1.0

    def arc(self, u):
        return self.a + self.sign * u

    def at(self, u):
        return self.run.point_at(self.arc(u))

    def __repr__(self):
        return "<side %s %s %.1f..%.1f>" % (self.run.inst.id, self.run.name, self.a, self.b)


class Seam:
    """One stitched seam between stretches of two edge runs (or two stretches of one run):
    `sides` (2 SeamSide), `points` [(u0, u1), ...] ascending on both sides, from 0 to each side's
    length (the ends included, plus matched notches and chain joins). `stretch`: the two sides
    are deliberately different lengths (ease, gathered, a knit band stretched on)."""

    def __init__(self, sides, points, step=None, mode="sew", stretch=False, label=""):
        self.sides, self.points = sides, points
        self.step, self.mode, self.stretch, self.label = step, mode, bool(stretch), label

    def lengths(self):
        return self.sides[0].length, self.sides[1].length

    def __repr__(self):
        a, b = self.sides
        return "<seam %s.%s(%.0f) -- %s.%s(%.0f)%s>" % (
            a.run.inst.id, a.run.name, a.length, b.run.inst.id, b.run.name, b.length,
            " stretch" if self.stretch else "")


def _pair_letters(na, nb):
    """Match notches by letter (+double flag). Returns [(posA, posB)]. Duplicates of a letter
    are paired in order."""
    out = []
    ka = set((l, d) for _, l, d in na if l is not None)
    kb = set((l, d) for _, l, d in nb if l is not None)
    for key in sorted(ka & kb, key=lambda t: (str(t[0]), bool(t[1]))):
        A = sorted(s for s, l, d in na if (l, d) == key)
        B = sorted(s for s, l, d in nb if (l, d) == key)
        out += list(zip(A, B))
    return out


BP_FAR = 15.0             # mm: where the marks of one letter lie further apart than this, a mark beside a join counts for nothing


def _bp_bonus(chainA, chainB):
    """Bonus when a notch of one chain lands near a join between runs of the other chain
    (a shoulder notch on the armhole's shoulder join, a collar's E notch at the shoulder)."""
    if len(chainA.segs) + len(chainB.segs) < 3:
        return 0.0
    na, nb = chainA.length, chainB.length
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    bpa = _chain_breakpoints(chainA)
    bpb = _chain_breakpoints(chainB)
    tolA = max(8.0, 0.035 * na)
    tolB = max(8.0, 0.035 * nb)
    bonus = 0.0
    for s, l, d in chainA.notches():
        if l is None or not bpb:
            continue
        if min(abs(s - bp * na / nb) for bp in bpb) <= tolA:
            bonus += 250.0
    for s, l, d in chainB.notches():
        if l is None or not bpa:
            continue
        if min(abs(s - bp * nb / na) for bp in bpa) <= tolB:
            bonus += 250.0
    return bonus


def _top_off(chainA, chainB, off, most=40.0):
    """How far (mm, at most `most`) the top notch of a sleeve lies from the nearest join of the armhole when two rings
    are laid on each other with chain B's place `off` at chain A's start. The front and the back notch of a two-piece
    sleeve lie about opposite each other and fit either way round; the shoulder seam does not."""
    na, nb = max(chainA.length, 1e-9), max(chainB.length, 1e-9)
    far = 0.0
    for tops, joins, at, n in ((chainA, chainB, lambda s: off + s * nb / na, nb), (chainB, chainA, lambda s: (s - off) * na / nb, na)):
        if len(joins.segs) < 2 or any(l == TOP_NOTCH for _, l, _ in joins.notches()):
            continue
        for s, letter, _ in tops.notches():
            if letter == TOP_NOTCH:
                far += min(most, min(abs((at(s) - j + n / 2) % n - n / 2) for j in [0.0] + _chain_breakpoints(joins)))
    return far


def _set_place(chainA, chainB, near=40.0):
    """(chain B's place at chain A's start, notch pairs) when chain A is a band whose own seam belongs on the middle of a piece of
    chain B (a "closed" hint's `meets`), else None: the notches of a neckband alone fit as well half a turn round."""
    host = getattr(chainA.segs[0].run, "meets", None)
    mid = [chainB.cum[i] + sg.length / 2 for i, sg in enumerate(chainB.segs) if sg.run.inst.piece is host and sg.run.inst.whole]
    if host is None or not (chainA.closed and chainB.closed) or len(mid) != 1:
        return None
    n, k, pairs = chainB.length, chainB.length / max(chainA.length, 1e-9), []
    for a, letter, _ in chainA.notches():
        far = lambda b: abs((mid[0] + a * k - b + n / 2) % n - n / 2)
        b = min((b for b, l, _ in chainB.notches() if l == letter), key=far, default=None)
        if b is not None and far(b) <= near:
            pairs.append((a, b))
    return float(mid[0]), pairs


def _score_pair(chainA, chainB, offset=None):
    """Score an orientation of two chains from their shared notches. Returns (score, pairs),
    where pairs are (sA, sB_unwrapped) matched notches in a consistent order; None if the
    pairing crosses (twisted). For a closed chain B, offset rotates it; if offset is None the
    best cyclic offset is found from the notch pairs."""
    A, B = chainA.notches(), chainB.notches()
    na, nb = chainA.length, chainB.length
    raw = _pair_letters(A, B)
    bonus = _bp_bonus(chainA, chainB)
    if not raw:
        return bonus, []
    if not chainA.closed and not chainB.closed and offset is None:
        raw.sort()
        for k in range(1, len(raw)):
            if raw[k][1] < raw[k - 1][1] - 1e-6:
                return None
        pairs = raw
        far = max(abs(a / na - b / nb) for a, b in pairs) * max(na, nb)       # (a notch near a dart says nothing where the lettered ones do not meet)
        sc = 1000.0 * len(pairs) - sum(abs(a / na - b / nb) for a, b in pairs) * 100.0 + (bonus if far <= BP_FAR else 0.0)
        return sc, pairs
    if chainB.closed and not chainA.closed and offset is None:
        # choose cyclic rotation of B so its notches line up with A's in the same ratio
        best = None
        for a0, b0 in raw:
            off = (b0 - a0 * nb / max(na, 1e-9)) % nb
            pairs, ok = [], True
            for a, b in sorted(raw):
                bu = (off + a * nb / max(na, 1e-9)) % nb
                # nearest B notch of the same letter to bu
                cand = [bb for aa, bb in raw if abs(aa - a) < 1e-6]
                if not cand:
                    continue
                bb = min(cand, key=lambda v: min(abs((v - bu) % nb), abs((bu - v) % nb)))
                pairs.append((a, bb))
            # score by how well the notch ratios line up
            sc = 1000.0 * len(pairs) - sum(abs((((bb - off) % nb) - a * nb / max(na, 1e-9)) % nb) for a, bb in pairs)
            if best is None or sc > best[0]:
                best = (sc, pairs, off)
        return best[0], [(a, (off + a * nb / max(na, 1e-9)) % nb if False else b) for a, b in best[1]]
    if chainA.closed and chainB.closed and offset is None:
        best = None
        for a0, b0 in raw:
            off = (b0 - a0 * nb / max(na, 1e-9)) % nb
            pairs = []
            for a in sorted(set(x for x, _ in raw)):
                b_exp = (off + a * nb / max(na, 1e-9)) % nb
                cand = [bb for aa, bb in raw if abs(aa - a) < 1e-6]
                if cand:
                    bb = min(cand, key=lambda v: min(abs((v - b_exp) % nb), abs((b_exp - v) % nb)))
                    pairs.append((a, bb))
            err = sum(min(abs((((bb - off) % nb) - a * nb / max(na, 1e-9)) % nb),
                          abs((((off + a * nb / max(na, 1e-9)) - bb) % nb))) for a, bb in pairs)
            sc = 1000.0 * len(pairs) - err - _top_off(chainA, chainB, off)
            if best is None or sc > best[0]:
                best = (sc, pairs, off)
        return best[0], best[1]
    return 0.0, []


def _half_at(chain, end):
    """The side of the garment ("a" as drafted, "b" mirrored) a chain starts (0) or ends (1) on."""
    sg = chain.segs[-1 if end else 0]
    run = sg.run
    if not run.inst.whole:
        return "b" if run.inst.mirrored else "a"
    s = sg.arc(max(0.0, sg.length - 1.0) if end else min(1.0, sg.length))
    k = int(np.searchsorted(run.cum, s, side="right") - 1)
    return run.halves[max(0, min(len(run.halves) - 1, k))]


def _drafted(inst, p):
    """A point of an instance where it was drafted: a mirrored copy turned back, the two halves
    of a whole piece laid on each other."""
    x, (lo, hi) = float(p[0]), (inst.outline[:, 0].min(), inst.outline[:, 0].max())
    if inst.mirrored:
        x = lo + hi - x
    elif inst.whole:                          # either half: they are each other's mirror
        x = abs(x - (lo + hi) / 2)
    return np.array([x, float(p[1])])


def _near_on_draft(a, b):
    """1 when chain a's start lies nearer to b's start than to its end on the draft (and a's
    end to b's end), else 0: a front and a back shoulder run from neck to armhole on the same
    lines, whichever way round each piece was drawn."""
    at = lambda c, end: _drafted((c.segs[-1] if end else c.segs[0]).run.inst, c.point(c.length - 1e-9 if end else 0.0))
    P, Q = (at(a, 0), at(a, 1)), (at(b, 0), at(b, 1))
    d = lambda p, q: math.hypot(*(p - q))
    return int(d(P[0], Q[0]) + d(P[1], Q[1]) < d(P[0], Q[1]) + d(P[1], Q[0]) - 5.0)


def _between_notches(a, b, tol=1.5):
    """Two chains to be sewn together, the longer one cut back to the stretch between two
    notches of one letter when that is exactly as long as the other: a collar stops at the
    centre front (N on the neckline, M on a collar stand) and the button extension beyond it
    is left free."""
    if a.closed or b.closed or abs(a.length - b.length) < 3.0:
        return a, b
    short, long_ = (a, b) if a.length <= b.length else (b, a)
    at = {}
    for s, letter, double in long_.notches():
        if letter is not None:
            at.setdefault(letter, []).append(s)
    for ss in at.values():
        if len(ss) == 2 and abs(abs(ss[1] - ss[0]) - short.length) <= tol:
            cut = _subchain(long_, min(ss), max(ss))
            cut.joined = long_.joined
            return (a, cut) if long_ is b else (cut, b)
    return a, b


JOIN_NOTCH = ("D", "E")    # a sleeve's top and a collar's shoulder notch: set on the shoulder seam


def _joins_as_pairs(chainA, chainB, pairs):
    """pairs plus every D and E notch of one chain that lies at a join between two pieces of the
    other: the instructions say to put it there (so ease or a lining's pleat stays on its own
    side of the seam)."""
    out = list(pairs)
    for one, two, flip in ((chainA, chainB, False), (chainB, chainA, True)):
        joins = _chain_breakpoints(two)
        have = {l for _, l, _ in two.notches()}
        k = two.length / max(one.length, 1e-9)
        for s, letter, double in one.notches():
            if letter not in JOIN_NOTCH or letter in have or not joins:
                continue
            j = min(joins, key=lambda q: abs(q - s * k))
            if abs(j - s * k) <= max(8.0, 0.035 * two.length):
                out.append((j, s) if flip else (s, j))
    out.sort()
    ok = all(q[1] > p[1] + 1e-6 for p, q in zip(out, out[1:]) if q[0] > p[0] + 1e-6)
    return out if ok else list(pairs)


def _emit_chain_match(chainA, chainB, pairs, offset, step, mode, stretch, label, closedB_map=False):
    """Cut two oriented chains at the matched notches and their run boundaries, and emit one
    Seam per stretch lying within a single run on each side."""
    na, nb = chainA.length, chainB.length
    # anchors: (sA, sB_unwrapped) increasing in both
    anc = [(0.0, 0.0), (na, nb)]
    for a, b in pairs:
        b = b % nb if chainB.closed else b
        if chainB.closed and b < 1e-9 and nb - b < 1e-6:
            b = 0.0
        anc.append((float(a), float(b)))
    if closedB_map and offset is not None:
        # unwrap B coordinates so that 0 on A is offset on B; values in [offset, offset+nb]
        anc = [(a, (offset + (b - offset)) if False else offset + ((b - offset) % nb)) for a, b in anc]
        anc = sorted(set(anc))
        # fix wrap of individual entries near start: ensure monotonic by unwrapping relative to first
        fixed = [(0.0, offset % nb)]
        for a, b in sorted((x for x in anc if x[0] > 1e-9 and x[0] < na - 1e-9)):
            # bring b (offset + frac*nb) into [offset, offset+nb]
            rel = (b - offset) % nb
            fixed.append((a, offset + rel))
        fixed.append((na, offset + nb))
        anc = fixed
    anc = sorted(set(anc))
    # chain breakpoints
    bpA = [float(x) for x in chainA.cum[:-1]] + [na]
    bpB = [float(x) for x in chainB.cum[:-1]] + [nb]
    if chainB.closed and offset is not None:
        bpB = [offset + ((x - offset) % nb) for x in bpB]
    # map each breakpoint on one side through the anchor intervals
    def map_to(s, src, dst):
        if src.length < 1e-9 or dst.length < 1e-9:
            return 0.0
        # find enclosing anchor
        for i in range(len(anc) - 1):
            s0, s1 = (anc[i][0], anc[i + 1][0]) if src is chainA else (anc[i][1], anc[i + 1][1])
            t0, t1 = (anc[i][1], anc[i + 1][1]) if src is chainA else (anc[i][0], anc[i + 1][0])
            if s0 - 1e-7 <= s <= s1 + 1e-7:
                if s1 - s0 < 1e-9:
                    return t0
                return t0 + (s - s0) * (t1 - t0) / (s1 - s0)
        return dst.length if src is chainA else dst.length
    pairs2 = []
    for bp in bpA:
        if any(abs(bp - a) < 1e-6 for a, _ in anc):
            continue
        pairs2.append((bp, map_to(bp, chainA, chainB)))
    for bp in bpB:
        if any(abs(bp - b) < 1e-6 for _, b in anc):
            continue
        pairs2.append((map_to(bp, chainB, chainA), bp))
    allp = sorted(anc + pairs2)
    # drop near-duplicates in sA
    pts = []
    for a, b in allp:
        a = max(0.0, min(na, a))
        if pts and abs(a - pts[-1][0]) < 1e-6:
            # keep the more exact b? average
            continue
        pts.append((a, b))
    if not pts or abs(pts[-1][0] - na) > 1e-6:
        pts.append((na, anc[-1][1]))
    # unwrap B: ensure b nondecreasing
    for i in range(1, len(pts)):
        while pts[i][1] < pts[i - 1][1] - 1e-7:
            pts[i] = (pts[i][0], pts[i][1] + nb)
    # intervals -> seam pieces, merged when on the same run pair and contiguous
    def side_of(chain, s0, s1, isB=False):
        # chain position interval [s0,s1] within one run; for closed B coordinates may be offset
        if isB and chainB.closed and offset is not None:
            s0c, s1c = (s0 - offset) % nb, (s1 - offset) % nb
            # if interval is the wrap piece (end of loop), handle separately
            if s1 - s0 > 1e-9 and (s1 - offset) > nb - 1e-9 + 1e-9 and s0 >= offset - 1e-9:
                pass
        ss = s0 if not isB else (s0 if not chainB.closed or offset is None else None)
        return None
    # helper mapping chain coordinate to (seg, local)
    def locate(chain, s, isB):
        if isB and chainB.closed and offset is not None:
            ss = (s - offset) % nb
            # at the very end (s = offset+nb) map to end of last seg
            if s > offset + nb - 1e-7:
                i = len(chain.segs) - 1
                return i, chain.segs[i].length
            # at start
            i, u = chain.loc(ss)
            return i, u
        i, u = chain.loc(s)
        return i, u
    seams = []
    for k in range(len(pts) - 1):
        (a0, b0), (a1, b1) = pts[k], pts[k + 1]
        if a1 - a0 < 1e-7 or b1 - b0 < 1e-7:
            continue
        iA, uA0 = locate(chainA, a0, False)
        iA2, uA1 = locate(chainA, min(a1, na - 1e-12), False)
        if abs(a1 - na) < 1e-9:
            iA2, uA1 = len(chainA.segs) - 1, chainA.segs[-1].length
        iB, uB0 = locate(chainB, b0, True)
        iB2, uB1 = locate(chainB, min(b1, (offset + nb - 1e-12) if (chainB.closed and offset is not None) else nb - 1e-12), True)
        if chainB.closed and offset is not None and abs(b1 - (offset + nb)) < 1e-6:
            iB2, uB1 = len(chainB.segs) - 1, chainB.segs[-1].length
        # an interval can cross a seg boundary only if a breakpoint was missed; split it
        if iA != iA2 or iB != iB2:
            # recurse: add the boundary as an anchor in the middle
            midA = chainA.cum[iA + 1] if iA != iA2 else None
            midB = chainB.cum[iB + 1] if iB != iB2 else None
            # add mapped boundary and retry by splitting this interval (simplest: recurse once)
            extra = []
            if midA is not None and a0 < midA < a1:
                extra.append((midA, b0 + (midA - a0) * (b1 - b0) / (a1 - a0)))
            if midB is not None and b0 < midB < b1:
                extra.append((a0 + (midB - b0) * (a1 - a0) / (b1 - b0), midB))
            if extra:
                newpts = pts[:k + 1] + sorted(extra) + pts[k + 1:]
                return _emit_from_pts(chainA, chainB, newpts, offset, step, mode, stretch, label, locate)
        sA = chainA.segs[iA]
        sB = chainB.segs[iB]
        arcA0, arcA1 = sA.arc(uA0), sA.arc(uA1 if iA == iA2 else sA.length)
        arcB0, arcB1 = sB.arc(uB0), sB.arc(uB1 if iB == iB2 else sB.length)
        sideA = SeamSide(sA.run, arcA0, arcA1)
        sideB = SeamSide(sB.run, arcB0, arcB1)
        if sideA.length < 1e-5 or sideB.length < 1e-5:
            continue
        seam = Seam([sideA, sideB], [(0.0, 0.0), (sideA.length, sideB.length)], step, mode, stretch, label)
        if seams and seams[-1].sides[0].run is sideA.run and seams[-1].sides[1].run is sideB.run \
                and abs(seams[-1].sides[0].b - sideA.a) < 1e-6 and abs(seams[-1].sides[1].b - sideB.a) < 1e-6 \
                and (seams[-1].sides[0].sign == sideA.sign or sideA.length < 1e-9):
            prev = seams[-1]
            prev.sides[0] = SeamSide(prev.sides[0].run, prev.sides[0].a, sideA.b)
            prev.sides[1] = SeamSide(prev.sides[1].run, prev.sides[1].a, sideB.b)
            prev.points.append((prev.sides[0].length, prev.sides[1].length))
        else:
            seams.append(seam)
    return seams


def _emit_from_pts(chainA, chainB, pts, offset, step, mode, stretch, label, locate):
    # used only when an interval crossed a boundary: re-run emission with the finer points
    na, nb = chainA.length, chainB.length
    seams = []
    for k in range(len(pts) - 1):
        (a0, b0), (a1, b1) = pts[k], pts[k + 1]
        if a1 - a0 < 1e-7 or b1 - b0 < 1e-7:
            continue
        iA, uA0 = locate(chainA, a0, False)
        iA2, uA1 = locate(chainA, min(a1, na - 1e-12), False)
        if abs(a1 - na) < 1e-9:
            iA2, uA1 = len(chainA.segs) - 1, chainA.segs[-1].length
        iB, uB0 = locate(chainB, b0, True)
        iB2, uB1 = locate(chainB, min(b1, (offset + nb - 1e-12) if (chainB.closed and offset is not None) else nb - 1e-12), True)
        if chainB.closed and offset is not None and abs(b1 - (offset + nb)) < 1e-6:
            iB2, uB1 = len(chainB.segs) - 1, chainB.segs[-1].length
        if iA != iA2 or iB != iB2:
            # give up finely: take the part within first segs
            uA1 = chainA.segs[iA].length if iA != iA2 else uA1
            uB1 = chainB.segs[iB].length if iB != iB2 else uB1
        sA, sB = chainA.segs[iA], chainB.segs[iB]
        sideA = SeamSide(sA.run, sA.arc(uA0), sA.arc(uA1))
        sideB = SeamSide(sB.run, sB.arc(uB0), sB.arc(uB1))
        seams.append(Seam([sideA, sideB], [(0.0, 0.0), (sideA.length, sideB.length)], step, mode, stretch, label))
    return seams


def match_chains(chainA, chainB, step=None, mode="sew", stretch=None, label="", fixed=False):
    """Best seam(s) between two chains: tries orientations of every run and the reverse of
    chain B, scores by shared notch letters (same letter = same point) and keeps the untwisted
    alignment. Two open chains match end to end; a closed chain rotates to meet its partner.
    fixed=True uses the two chains in the order and orientation given (for a partial seam
    whose ends are known). Returns (seams, score)."""
    if stretch is None:
        stretch = mode in ("attached", "ratio", "ease")
    la, lb = chainA.length, chainB.length
    if fixed and not chainB.closed:
        seams = _emit_chain_match(chainA, chainB, [], None, step, mode, stretch, label)
        return seams, 0.0
    tried = []
    for ca in _turns(chainA):
        for cb in _turns(chainB):
            res = _score_pair(ca, cb)
            if res is None:
                continue
            sc, pairs = res
            # when the notches fit nearly as well another way (a notch halfway along fits both
            # ways round), the drafted halves go together, then the ends that lie together on
            # the draft, then the better notch fit, then the natural run directions
            half = sum(_half_at(ca, e) == _half_at(cb, e) for e in (0, 1))
            tie = sum(1 for s in cb.segs if s.rev) + sum(1 for s in ca.segs if s.rev)
            tried.append(((half, _near_on_draft(ca, cb), round(sc, 3), -tie), ca, cb, sc, pairs))
    top = max((t[3] for t in tried), default=0.0)
    best = max((t for t in tried if t[3] >= top - NOTCH_TIE), key=lambda t: t[0], default=None)
    if best is None:
        # fall back to the natural orientation
        ca, cb = chainA, chainB
        sc, pairs = 0.0, []
        if chainB.closed:
            off = 0.0
    else:
        _, ca, cb, sc, pairs = best
        off = None
    # offset for closed B / closed A
    if chainB.closed:
        nca, ncb = ca.notches(), cb.notches()
        raw = _pair_letters(nca, ncb)
        ratio = cb.length / max(ca.length, 1e-9)
        off = 0.0
        if raw:
            if chainA.closed:
                bestoff = None
                for a0, b0 in raw:
                    o = (b0 - a0 * ratio) % cb.length
                    err = 0.0
                    for a, b in raw:
                        exp = (o + a * ratio) % cb.length
                        err += min(abs((b - exp) % cb.length), abs((exp - b) % cb.length))
                    if bestoff is None or err < bestoff[0]:
                        bestoff = (err, o)
                off = bestoff[1]
            else:
                a0, b0 = raw[0]
                off = (b0 - a0 * ratio) % cb.length
    else:
        off = None
    if chainB.closed:
        off, pairs = _set_place(ca, cb) or (off, pairs)
        # for both closed the mapping uses ratio; for B closed only same helper works
        seams = _emit_closed(ca, cb, pairs, off, step, mode, stretch, label)
    else:
        if not chainA.closed:
            pairs = _joins_as_pairs(ca, cb, pairs)
        seams = _emit_chain_match(ca, cb, pairs, None, step, mode, stretch, label)
    return seams, sc if best is not None else 0.0


def nca_len(c):
    return c.length


def ncb_len(c):
    return c.length


# ------------------------------------------------------------------ pieces to chains

def sewable(pc, ins):
    """Instances of piece pc that take part in seams: interfacing is fused, not sewn."""
    return [i for i in ins if i.piece is pc and i.layer != "interfacing"]


def _lining_only(pc):
    return {c[0] for c in pc.cuts} <= {"lining"}


def _chain_from_runs(runs, closed=False):
    return _Chain([_Seg(r) for r in runs], closed=closed)


def unit_chains(pc, edge, ins):
    """[{slot, inst, chain, copy, fab}] for one edge of one piece: one unit per (instance,
    side). Whole pieces give units for half a, half b and merged ab runs; pair copies give
    a (as drafted) and b (mirrored). Multiple runs of the same edge and slot on an instance
    (a side seam split around a dart) are chained in outline order."""
    out = []
    for inst in sewable(pc, ins):
        by = {}
        for r in edge_runs(inst, edge):
            by.setdefault(r.slot, []).append(r)
        allr = [r for r in runs_of(inst) if r.kind == "outline"]
        for slot, rs in by.items():
            rs.sort(key=lambda r: r.idx)
            # several runs on the same side are one chain only when a dart splits the seam;
            # parallel edges of a folded band (top and bottom long edges) stay separate units
            if len(rs) > 1:
                idxs = [allr.index(r) for r in rs]
                chained = False
                for k in range(len(rs) - 1):
                    gap = [(idxs[k] + 1 + j) % len(allr) for j in range((idxs[k + 1] - idxs[k] - 1) % len(allr))]
                    if gap and all(allr[g].name == "dart mouth" for g in gap):
                        chained = True
                if chained:
                    out.append(dict(slot=slot, inst=inst, chain=_chain_from_runs(rs), copy=inst.copy,
                                    fab=inst.fabric, mir=inst.mirrored, group=True))
                    continue
            for r in rs:
                out.append(dict(slot=slot, inst=inst, chain=_chain_from_runs([r]), copy=inst.copy,
                                fab=inst.fabric, mir=inst.mirrored, group=False))
    for u in out:
        if any(getattr(sg.run, "closed", False) for sg in u["chain"].segs):
            u["chain"].closed = True
    return out


def arc_chain(inst, names):
    """One chain of the contiguous arc of outline runs whose names are in `names` (a collar's
    end + outer edge, a cuff's end + outer + end). None if not one contiguous arc."""
    rs = [r for r in runs_of(inst) if r.kind == "outline"]
    n = len(rs)
    sel = [i for i, r in enumerate(rs) if r.name in names]
    if not sel:
        return None
    def arc(runs):
        c = _chain_from_runs(runs)
        c.joined = True                   # neighbours on one outline: they only turn as a whole
        return c
    if len(sel) == n:
        return arc(rs)
    start = next((i for i in sel if (i - 1) % n not in sel), None)
    if start is None:
        return None
    walk = []
    i = start
    while i in sel and (not walk or i != start):
        walk.append(i)
        i = (i + 1) % n
        if len(walk) > n:
            break
    if len(walk) != len(sel):
        return None
    return arc([rs[i] for i in walk])


def _unit_key(u):
    # self fabric first, then ordered copies; unmirrored before mirrored
    return (0 if u["fab"] == "self" else 1, u["fab"], u["copy"], u["mir"])


def units_by_slot(pc, edge, ins):
    d = {}
    for u in unit_chains(pc, edge, ins):
        d.setdefault(u["slot"], []).append(u)
    for v in d.values():
        v.sort(key=_unit_key)
    return d


FREE_EDGES = {"hem", "waist", "neck", "armhole", "inner", "outer edge", "centre", "facing top",
              "facing edge", "cf", "cb", "center", "top", "bottom", "outer", "end", "side",
              "casing", "waist seam", "hem band", "vent", "face", "long edge", "sleeve edge"}


def _partial_seams(short_u, long_u, step, mode="sew", label=""):
    """Sew the shorter chain onto the stretch of the longer chain between the same notches:
    a pocket bag edge on the side-seam opening. Finds the untwisted orientation whose matched
    notches line up, fits a linear map long_s = a + b * short_s, and returns seams covering it."""
    sc, lc = short_u["chain"], long_u["chain"]
    best = None
    for srev in (False, True):
        cs = sc.reversed() if srev else sc
        ns = cs.notches()
        for lrev in (False, True):
            cl = lc.reversed() if lrev else lc
            nl = cl.notches()
            raw = _pair_letters(ns, nl)
            if len(raw) < 2:
                continue
            raw.sort()
            for k in range(1, len(raw)):
                if raw[k][1] < raw[k - 1][1] - 1e-6:
                    break
            else:
                xs = np.array([a for a, _ in raw])
                ys = np.array([b for _, b in raw])
                if np.ptp(xs) < 1e-6:
                    continue
                b, a = np.polyfit(xs, ys, 1)
                if b <= 0:
                    continue
                e0, e1 = a, a + b * cs.length
                res = float(np.max(np.abs(a + b * xs - ys)))
                if e0 < -1.0 or e1 > cl.length + 1.0:
                    continue
                score = len(raw) * 100 - res
                if best is None or score > best[0]:
                    best = (score, cs, cl, e0, e1, raw)
    if best is None:
        return []
    _, cs, cl, e0, e1, raw = best
    # build a partial chain of cl from e0..e1 by clipping its segments
    e0, e1 = max(0.0, e0), min(cl.length, e1)
    segs = []
    for i, sg in enumerate(cl.segs):
        lo, hi = cl.cum[i], cl.cum[i + 1]
        a0, a1 = max(e0, lo), min(e1, hi)
        if a1 - a0 < 1e-7:
            continue
        u0, u1 = a0 - lo, a1 - lo
        r = sg.run
        arc0, arc1 = sg.arc(u0), sg.arc(u1)
        # a partial seg: make a temporary EdgeRun view with same points? easier: custom partial subchain
        segs.append((r, arc0, arc1))
    # emit seams between cs (full runs) and the clipped stretch of cl, matching notches
    # convert clipped stretch to a temporary Chain-like list of partial segs
    seams = []
    # anchors: e0, e1 and matched notches inside
    anc_s = [0.0, cs.length]
    anc_l = [e0, e1]
    for a, b in raw:
        if 1e-6 < a < cs.length - 1e-6:
            anc_s.append(a)
            anc_l.append(b)
    order = sorted(range(len(anc_s)), key=lambda k: anc_s[k])
    anc_s = [anc_s[k] for k in order]
    anc_l = [anc_l[k] for k in order]
    # walk intervals, split at run boundaries of cs and cl
    def locate_short(s):
        i, u = cs.loc(min(s, cs.length - 1e-12))
        if s >= cs.length - 1e-9:
            i, u = len(cs.segs) - 1, cs.segs[-1].length
        return i, u
    def locate_long(s):
        s = max(0.0, min(cl.length, s))
        if s >= cl.length - 1e-9:
            i, u = len(cl.segs) - 1, cl.segs[-1].length
        else:
            i, u = cl.loc(s)
        return i, u
    # include breakpoints
    pts = list(zip(anc_s, anc_l))
    for i in range(len(cl.segs)):
        s = float(cl.cum[i])
        if e0 + 1e-6 < s < e1 - 1e-6:
            # map long s to short s
            ss = (s - e0) / max(e1 - e0, 1e-9) * cs.length
            pts.append((ss, s))
    for i in range(len(cs.segs)):
        s = float(cs.cum[i])
        if 1e-6 < s < cs.length - 1e-6:
            ls = e0 + s / cs.length * (e1 - e0)
            pts.append((s, ls))
    pts = sorted(pts)
    pp = []
    for a, b in pts:
        if pp and abs(a - pp[-1][0]) < 1e-6:
            continue
        pp.append((a, b))
    for k in range(len(pp) - 1):
        (a0, b0), (a1, b1) = pp[k], pp[k + 1]
        if a1 - a0 < 1e-7 or b1 - b0 < 1e-7:
            continue
        i, u0 = locate_short(a0)
        i2, u1 = locate_short(min(a1, cs.length - 1e-12))
        if abs(a1 - cs.length) < 1e-9:
            i2, u1 = len(cs.segs) - 1, cs.segs[-1].length
        j, v0 = locate_long(b0)
        j2, v1 = locate_long(min(b1, cl.length - 1e-12))
        if abs(b1 - cl.length) < 1e-9:
            j2, v1 = len(cl.segs) - 1, cl.segs[-1].length
        if i != i2:
            u1 = cs.segs[i].length
        if j != j2:
            v1 = cl.segs[j].length
        sA, sB = cs.segs[i], cl.segs[j]
        sideA = SeamSide(sA.run, sA.arc(u0), sA.arc(u1))
        sideB = SeamSide(sB.run, sB.arc(v0), sB.arc(v1))
        seam = Seam([sideA, sideB], [(0.0, 0.0), (sideA.length, sideB.length)], step, mode,
                    stretch=abs(sideA.length - sideB.length) > max(2.0, 0.04 * max(sideA.length, sideB.length)),
                    label=label)
        if seams and seams[-1].sides[0].run is sideA.run and seams[-1].sides[1].run is sideB.run \
                and abs(seams[-1].sides[0].b - sideA.a) < 1e-6 and abs(seams[-1].sides[1].b - sideB.a) < 1e-6:
            prev = seams[-1]
            prev.sides[0] = SeamSide(prev.sides[0].run, prev.sides[0].a, sideA.b)
            prev.sides[1] = SeamSide(prev.sides[1].run, prev.sides[1].a, sideB.b)
            prev.points.append((prev.sides[0].length, prev.sides[1].length))
        else:
            seams.append(seam)
    return seams


def dart_mouths(run):
    """[(arc, arc)] of the two ends of every dart that is drawn from this edge."""
    out = []
    for pts, st in run.inst.piece.lines:
        if st == "dart" and len(pts) == 3:
            (a, da), (b, db) = (run.project(_drafted(run.inst, np.asarray(q, float))) for q in (pts[0], pts[2]))
            if max(da, db) < 3.0 and abs(a - b) > 1.0:
                out.append((min(a, b), max(a, b)))
    if run.inst.whole and run.slot == "ab":                   # drawn on one half, sewn in both
        out += [(run.length - b, run.length - a) for a, b in out]
    return sorted(out)


def pleats(run):
    """[(arc, arc)] of the pleats marked on an edge: a pair of X notches (a box pleat), or pairs of short lines drawn
    up from it (a cuff's pleats)."""
    x = sorted(a for a, l, d in run.notches if l == "X")
    out = [(x[0], x[1])] if len(x) == 2 else []
    at = []
    for pts, st in run.inst.piece.lines:
        if st == "dart" and len(pts) == 2:
            a, d = run.project(_drafted(run.inst, np.asarray(pts[0], float)))
            if d < 2.0:
                at.append(a)
    at.sort()
    return out + [(at[i], at[i + 1]) for i in range(0, len(at) - 1, 2)]


class SeamGraph:
    """The seam graph of one garment: instances (from 3D-2), every edge run with its role,
    the seams with their match points, darts and placements."""
    def __init__(self, G):
        self.G = G
        self.instances = instances(G)
        for i in self.instances:
            runs_of(i)
        self.runs = [r for i in self.instances for r in runs_of(i)]
        self.seams = []
        self.darts = []
        self.placements = []
        self.errors = []
        self.notes = []
        self._build()

    def add_seam(self, seam, step=None, label=""):
        if seam is None:
            return
        if any(sd.length < 1e-4 for sd in seam.sides):
            return
        if step is not None and seam.step is None:
            seam.step = step
        if not seam.label and label:
            seam.label = label
        self.seams.append(seam)
        for sd in seam.sides:
            r = sd.run
            if r.role in (None, "free"):
                r.role = "sewn"
            elif r.role != "sewn":
                # a run may be partly placement and partly sewn; sewn wins for the role
                if not getattr(r, "forced", False):
                    r.role = "sewn"
            r.seam_count += 1
            r._covered.append((min(sd.a, sd.b), max(sd.a, sd.b)))

    def _hint_role(self, pc, edge, role, place=None):
        for inst in self.instances:
            if inst.piece is not pc:
                continue
            for r in runs_of(inst):
                if r.kind == "outline" and r.name == edge:
                    r.role = role
                    r.forced = True
        if role == "placement":
            self.placements.append(dict(piece=pc, edge=edge, host=place))

    def _build(self):
        G = self.G
        ins = self.instances
        hints = list(getattr(G, "seam_hints", []))
        # explicit role / placement hints first
        seam_hints = []
        self.stretch_pairs = set()
        self.within_runs = set()
        self.slot_copies = set()
        self.self_copies = set()
        self.all_copies_pairs = set()
        self.partial_pairs = {}
        self.skip_pairs = set()
        self.only_layer = {}               # (step, the two edges): the one layer that step sews
        for h in hints:
            kw = h["kw"]
            mode = kw.get("mode")
            if mode == "closed":
                for inst in self.instances:
                    if inst.piece is h["a"]:
                        for r in runs_of(inst):
                            if r.kind == "outline" and r.name == h["ea"]:
                                r.closed, r.meets = True, kw.get("meets")
                continue
            if mode == "within_runs":
                self.within_runs.add((id(h["a"]), h["ea"]))
                continue
            if mode == "self_seam":
                self._self_copy_seams(None, h["a"], h["ea"])
                continue
            if mode == "slot_copies":
                self.slot_copies.add((id(h["a"]), h["ea"]))
                continue
            if mode == "self_copies":
                self.self_copies.add((id(h["a"]), h["ea"]))
                continue
            if mode == "partial_end":
                if h["b"] is not None:
                    key = tuple(sorted(((id(h["a"]), h["ea"]), (id(h["b"]), h["eb"]))))
                    self.partial_pairs[key] = dict(keep=kw.get("keep", "start"), rev=kw.get("rev", ""),
                                                  a_key=(id(h["a"]), h["ea"]))
                continue
            if mode == "skip":
                if h["b"] is not None:
                    self.skip_pairs.add(tuple(sorted(((id(h["a"]), h["ea"]), (id(h["b"]), h["eb"])))))
                continue
            if mode == "all_copies":
                if h["b"] is not None:
                    self.all_copies_pairs.add(tuple(sorted(((id(h["a"]), h["ea"]), (id(h["b"]), h["eb"])))))
                continue
            if mode == "layer":
                self.only_layer[(kw["step"], tuple(sorted(((id(h["a"]), h["ea"]), (id(h["b"]), h["eb"])))))] = kw["layer"]
                continue
            if mode == "stretch":
                if h["b"] is not None:
                    key = tuple(sorted(((id(h["a"]), h["ea"]), (id(h["b"]), h["eb"]))))
                    self.stretch_pairs.add(key)
                continue
            if h["b"] is None:
                if "role" in kw:
                    self._hint_role(h["a"], h["ea"], kw["role"], kw.get("place"))
                elif "place" in kw:
                    self._hint_role(h["a"], h["ea"], "placement", kw["place"])
            else:
                seam_hints.append(h)
        # pieces by identity
        for inst in ins:
            for r in runs_of(inst):
                if r.kind == "fold":
                    r.role = "fold"
                elif inst.layer == "interfacing":
                    r.role = "bonded"
                    r.forced = True
        # pre-scan: single groups are deferred; direct/multi groups set seams
        self._process_explicit_hints(seam_hints)
        single_groups = []
        for st in G.steps:
            for grp in st["sew"]:
                mem = []
                for pc, e in grp:
                    if not any(pc is q and e == ee for q, ee in mem):
                        mem.append((pc, e))
                if not mem:
                    continue
                if len(mem) == 1:
                    single_groups.append((st, mem[0]))
                elif len(mem) == 2:
                    self._process_pair(st, mem[0], mem[1])
                else:
                    self._process_multi(st, mem)
        # single-edge groups: self seams, darts, free openings
        for st, (pc, e) in single_groups:
            self._process_single(st, pc, e)
        self._uncross()
        self._pleats()
        self._connect_shown_helpers()
        # leftovers
        for r in self.runs:
            if r.kind == "outline" and r.role is None:
                if _fully_sewn(r) and r.seam_count:
                    r.role = "sewn"
                elif r.name in ("cf", "cb", "centre", "front edge") and not r.inst.whole:
                    r.role = "overlap"
                else:
                    r.role = "free"
        self._bond_interfacing()

    def _pleats(self):
        """An edge with pleats is sewn to the other one as it is once they are folded: a pleat's two lines meet. A cuff
        reaches past the sleeve by its underlap, which lies under its other end."""
        for s in self.seams:
            for k in (0, 1):
                a, b = s.sides[k], s.sides[1 - k]
                folds = [sorted(((p - a.a) * a.sign, (q - a.a) * a.sign)) for p, q in pleats(a.run)]
                folds = sorted(f for f in folds if f[0] > -0.5 and f[1] < a.length + 0.5)
                if not folds:
                    continue
                left = a.length - sum(q - p for p, q in folds)
                if "CUFF" in b.run.inst.piece.name.upper() and b.run.inst.piece.buttons and 3.0 < b.length - left < 45.0:
                    lap = b.length - left
                    under = b.run.project(_drafted(b.run.inst, np.asarray(b.run.inst.piece.buttons[0][0], float)))[0]
                    at_a = abs(b.a - under) < abs(b.b - under)
                    b = SeamSide(b.run, b.a + b.sign * lap if at_a else b.a, b.b if at_a else b.b - b.sign * lap)
                    s.sides[1 - k] = b
                if abs(left / b.length - 1) > 0.03:
                    continue
                pts, done, u0 = [(0.0, 0.0)], 0.0, 0.0
                for p, q in folds:
                    done += p - u0
                    pts += [(p, done * b.length / left), (q, done * b.length / left)]
                    u0 = q
                pts.append((a.length, b.length))
                s.points = [t for i, t in enumerate(pts) if i == 0 or t != pts[i - 1]]
                if k == 1:
                    s.points = [(v, u) for u, v in s.points]
                s.stretch = True
                self.stretch_pairs.add(tuple(sorted(((id(r.inst.piece), r.name) for r in (a.run, b.run)))))
                break

    # ------------------------------------------------------------------ hints
    def _process_explicit_hints(self, hints):
        done = set()
        for h in hints:
            kw = h["kw"]
            mode = kw.get("mode", "sew")
            a, ea, b, eb = h["a"], h["ea"], h["b"], h["eb"]
            if mode in ("role", "closed", "within_runs", "slot_copies", "self_copies", "self_seam",
                        "stretch", "partial_end", "all_copies", "skip", "free",
                        "overlap", "placement", "dart", "bonded"):
                continue
            if a is b and ea == eb:
                continue
            if mode in ("sew", "ratio", "ease", "attached", "self", "copies", "halves", "layers"):
                self._seam_between_pieces(None, a, ea, b, eb, mode=mode, label="hint")
            elif mode == "within":
                self._seam_within_piece(None, a, ea, eb, label="hint")
            done.add((id(a), ea, id(b), eb))
        self._explicit_done = done

    def _seam_between_pieces(self, st, A, ea, B, eb, mode="sew", label="", unitsA=None, unitsB=None,
                             force_stretch=False):
        ins = self.instances
        step = st["n"] if st is not None else None
        only = self.only_layer.get((step, tuple(sorted(((id(A), ea), (id(B), eb))))))
        if only is not None:
            ins = [i for i in ins if i.layer == only]
        uA = units_by_slot(A, ea, ins) if unitsA is None else unitsA
        uB = units_by_slot(B, eb, ins) if unitsB is None else unitsB
        key = tuple(sorted(((id(A), ea), (id(B), eb))))
        forced_stretch = key in getattr(self, "stretch_pairs", set())
        stretch = force_stretch or forced_stretch or mode in ("ratio", "ease", "attached")
        if forced_stretch and mode == "sew":
            mode = "ease"
        made = []
        all_copies = key in getattr(self, "all_copies_pairs", set())

        def one(ua, ub):
            nonlocal mode
            ca_, cb_ = _between_notches(ua["chain"], ub["chain"])
            if ca_ is not ua["chain"] or cb_ is not ub["chain"]:
                s2, _ = match_chains(ca_, cb_, step, "sew", label=label)
                for s in s2:
                    self.add_seam(s, step, label)
                return s2
            la_len, lb_len = ua["chain"].length, ub["chain"].length
            if key in getattr(self, "partial_pairs", {}) and abs(la_len - lb_len) > 0.5:
                kwp = self.partial_pairs[key]
                keep = kwp["keep"]
                if isinstance(keep, dict):
                    keep = keep.get(ua["slot"], "start")
                # orient the two chains as the hint named them: a = hint's first edge
                ak = kwp["a_key"]
                if (id(A), ea) == ak:
                    ca, cb = ua["chain"], ub["chain"]
                    swap_ab = False
                else:
                    ca, cb = ub["chain"], ua["chain"]
                    swap_ab = True
                if ca.length >= cb.length:
                    Ls = cb.length
                    pa = _subchain(ca, 0.0, Ls) if keep == "start" else _subchain(ca, ca.length - Ls, ca.length)
                    pb = cb
                else:
                    Ls = ca.length
                    pb = _subchain(cb, 0.0, Ls) if keep == "start" else _subchain(cb, cb.length - Ls, cb.length)
                    pa = ca
                rv = kwp.get("rev", "")
                if "a" in rv:
                    pa = pa.reversed()
                if "b" in rv:
                    pb = pb.reversed()
                if swap_ab:
                    pa, pb = pb, pa
                s2, sc = match_chains(pa, pb, step, "ease", stretch=True, label=label, fixed=True)
                if s2:
                    for s in s2:
                        self.add_seam(s, step, label)
                else:
                    self.errors.append("step %s: no partial seam %s.%s -- %s.%s" % (step, A.id, ea, B.id, eb))
                return s2
            if not stretch:
                ratio = min(la_len, lb_len) / max(max(la_len, lb_len), 1e-9)
                if ratio < 0.86:
                    ps = _partial_seams(ua, ub, step, mode, label)
                    if ps:
                        for s in ps:
                            self.add_seam(s, step, label)
                        return ps
            s2, sc = match_chains(ua["chain"], ub["chain"], step,
                                  mode if not stretch else ("ratio" if mode in ("ratio", "attached") else "ease"),
                                  stretch=stretch, label=label)
            if s2:
                for s in s2:
                    self.add_seam(s, step, label)
            else:
                self.errors.append("step %s: no seam %s.%s -- %s.%s" % (step, A.id, ea, B.id, eb))
            return s2

        def pair_with_extras(ua, ub):
            got = list(one(ua, ub) or [])
            # parallel runs of the same instance (a folded band's two raw edges) are sewn in
            # the same seam as the first
            for src, dst, units in ((ua, ub, None), (ub, ua, None)):
                pass
            for ex in uA.get(ua["slot"], []):
                if ex is ua or ex["inst"] is not ua["inst"]:
                    continue
                if abs(ex["chain"].length - ua["chain"].length) < 1.0:
                    got += list(one(ex, ub) or [])
            for ex in uB.get(ub["slot"], []):
                if ex is ub or ex["inst"] is not ub["inst"]:
                    continue
                if abs(ex["chain"].length - ub["chain"].length) < 1.0:
                    got += list(one(ua, ex) or [])
            return got

        # assembly pairing: one piece has two copies per side (two cuffs), the other has one
        # unit in slot a and one in slot b (two sleeves): slot a takes copy 1, slot b copy 2
        done_asm = False
        for P_, U_, Q_, V_ in ((A, uA, B, uB), (B, uB, A, uA)):
            cps = sorted({u["copy"] for us in U_.values() for u in us if us})
            qa, qb = V_.get("a", []), V_.get("b", [])
            separate = all(not u["inst"].whole for us in U_.values() for u in us)
            if len(cps) == 2 and len(qa) == 1 and len(qb) == 1 and separate and \
                    all(len(us) >= 2 for us in U_.values() if us):
                for slot, cp in zip(("a", "b"), cps):
                    q_unit = V_[slot][0]
                    cand = [u for u in U_.get(slot, []) if u["copy"] == cp]
                    if not cand:
                        cand = [u for us in U_.values() for u in us if u["copy"] == cp]
                    if cand:
                        ua, ub = (q_unit, cand[0]) if P_ is A else (cand[0], q_unit)
                        made += pair_with_extras(ua, ub)
                done_asm = True
                break
        if not done_asm:
            for slot in ("a", "b", "ab"):
                if slot in uA and slot in uB:
                    la, lb = uA[slot], uB[slot]
                    for k in range(min(len(la), len(lb))):
                        made += pair_with_extras(la[k], lb[k])
                    if all_copies:
                        if len(la) > len(lb):
                            for ua in la[len(lb):]:
                                for ub in lb:
                                    made += pair_with_extras(ua, ub)
                        elif len(lb) > len(la):
                            for ub in lb[len(la):]:
                                for ua in la:
                                    made += pair_with_extras(ua, ub)
        if not made:
            # maybe one side is whole merged 'ab' and the other has a and b halves
            if "ab" in uA and ("a" in uB or "b" in uB):
                pass
            self.errors.append("step %s: %s %s [%s] -- %s %s [%s]: no matching instances/edges" % (
                step, A.id, A.name, ea, B.id, B.name, eb))
        return made

    def _self_copy_seams(self, st, pc, e):
        """Sew edge e of each copy of pc to its mirror copy (slot a with slot b, same copy)."""
        step = st["n"] if st is not None else None
        units = units_by_slot(pc, e, self.instances)
        ua, ub = units.get("a", []), units.get("b", [])
        made = list(dict.fromkeys((u, id(u)) for u in []))
        for x in ua:
            for y in ub:
                if x["copy"] != y["copy"]:
                    continue
                seams, sc = match_chains(x["chain"], y["chain"], step, "sew")
                for s in seams:
                    self.add_seam(s, step)

    def _seam_within_piece(self, st, pc, e1, e2, label=""):
        step = st["n"] if st is not None else None
        made = []
        for inst in sewable(pc, self.instances):
            rs1 = edge_runs(inst, e1)
            rs2 = edge_runs(inst, e2)
            if not rs1 or not rs2:
                continue
            c1 = _chain_from_runs(sorted(rs1, key=lambda r: r.idx))
            c2 = _chain_from_runs(sorted(rs2, key=lambda r: r.idx))
            seams, sc = match_chains(c1, c2, step, "sew", label=label)
            for s in seams:
                self.add_seam(s, step, label)
            made += seams
        return made

    def _forced_non_sewn(self, pc, e):
        runs = [r for inst in sewable(pc, self.instances) for r in edge_runs(inst, e)]
        return bool(runs) and all(getattr(r, "forced", False) and r.role not in ("sewn",) for r in runs)

    def _process_pair(self, st, m1, m2):
        (A, ea), (B, eb) = m1, m2
        step = st["n"]
        if self._forced_non_sewn(A, ea) or self._forced_non_sewn(B, eb):
            return
        if tuple(sorted(((id(A), ea), (id(B), eb)))) in getattr(self, "skip_pairs", set()):
            return
        # each edge is sewn to its own mirror copies (the CB of a yoke and of a back piece)
        sc_set = getattr(self, "self_copies", set())
        if A is not B and (id(A), ea) in sc_set and (id(B), eb) in sc_set:
            for P_, e_ in ((A, ea), (B, eb)):
                self._self_copy_seams(st, P_, e_)
            return
        # finishing notes: hems / waist casings worked in one step are not sewn to each other
        # (a lining's hem is sewn to the shell's)
        if A is not B and ea in ("hem", "waist") and eb in ("hem", "waist") and _lining_only(A) == _lining_only(B):
            if tuple(sorted(((id(A), ea), (id(B), eb)))) in getattr(self, "stretch_pairs", set()):
                self._waist_seam(st, A, ea, B, eb)            # (a skirt sewn to a bodice: the builder says so)
            return
        if A is B:
            names = {ea, eb}
            if ea.startswith("underarm") and eb.startswith("underarm"):
                self._seam_within_piece(st, A, ea, eb)
                return
            if names == {"end", "outer"}:
                self._collar_pair(st, A, ea, eb)
                return
            if names == {"outer", "end"}:
                self._collar_pair(st, A, ea, eb)
                return
            self.notes.append("step %d: same-piece pair %s %s+%s not handled" % (step, A.id, ea, eb))
            return
        # special known placement / note groups (hinted roles handle these too)
        self._seam_between_pieces(st, A, ea, B, eb)

    def _collar_pair(self, st, pc, e1, e2):
        """Two layers of a collar or cuff sewn round the arc made of e1+e2."""
        step = st["n"]
        insts = sewable(pc, self.instances)
        # chain of the contiguous arc of e1+e2 names on each instance
        units = []
        for inst in insts:
            ch = arc_chain(inst, {e1, e2})
            if ch is not None:
                units.append((inst, ch))
        whole = [(i_, c_) for i_, c_ in units if i_.whole]
        halves = [(i_, c_) for i_, c_ in units if not i_.whole]
        if len(whole) == 1 and halves:
            Lw = whole[0][1].length
            if abs(sum(c_.length for _, c_ in halves) - Lw) <= 0.02 * Lw:
                # top collar whole (on the fold) sewn to the under collar halves, joined at the CB
                chh = self._join(_concat_chains([c_ for _, c_ in halves]))
                seams, sc = match_chains(whole[0][1], chh, step, "sew")
                for s in seams:
                    self.add_seam(s, step)
                return
        # group by copy / fabric: pair layers (different fabrics, or a/b of the same copy)
        # for a piece cut fold count 2: two whole copies -> pair copy 1 with 2 (first two)
        seen = set()
        if pc.cuts and all(how == "fold" for _, _, how in pc.cuts if _ != "interfacing"):
            # whole pieces: pair copies that are not interfacing
            whole = [u for u in units]
            # pair by sorted index: 0-1, 2-3 ...
            for k in range(0, len(whole) - 1, 2):
                seams, sc = match_chains(whole[k][1], whole[k + 1][1], step, "sew")
                for s in seams:
                    self.add_seam(s, step)
            return
        # cut pair/two: for cuffs pair within each (copy, mirror) pair? instances 1&1m, 2&2m
        bycopy = {}
        for inst, ch in units:
            bycopy.setdefault(inst.copy, []).append((inst, ch))
        for cp, us in sorted(bycopy.items()):
            if len(us) == 2:
                seams, sc = match_chains(us[0][1], us[1][1], step, "sew")
                for s in seams:
                    self.add_seam(s, step)
            elif len(us) > 2:
                ussort = sorted(us, key=lambda t: (not t[0].mirrored, t[0].id))
                for k in range(0, len(ussort) - 1, 2):
                    seams, sc = match_chains(ussort[k][1], ussort[k + 1][1], step, "sew")
                    for s in seams:
                        self.add_seam(s, step)

    def _process_multi(self, st, mem):
        step = st["n"]
        # side seam with a pocket side piece and its under bag caught above the P notch
        unames = [pc.name.upper() for pc, _ in mem]
        if any("POCKET SIDE PIECE" in u for u in unames) and any(e == "side" for _, e in mem):
            self._attach_side_pockets(st, mem)
            return
        band = next((pc for pc, e in mem if e == "waist seam"), None)
        if band is not None:
            self._attach_waistband(st, band)
            return
        if all(e in ("hem", "waist") for _, e in mem) and len({_lining_only(pc) for pc, _ in mem}) == 1:
            return                           # hems finished in one step, not sewn to each other
        # build chain side candidates by slot; simple case: for each slot, all members one
        # chain each -> attach chains; group order after the attached edge is the chain order.
        ins = self.instances
        pieces = [m[0] for m in mem]
        edges = [m[1] for m in mem]
        # hint overrides can mark a group ignored / a member role
        # try per-slot chains
        slot_units = []
        for (pc, e) in mem:
            slot_units.append(units_by_slot(pc, e, ins))
        # Special: all members have a single/ab slot pattern or a/b pattern
        # Build sides by trying slot sets
        handled = False
        for slots in (("ab",), ("a", "b")):
            ok = all(any(s in d for s in slots) for d in slot_units)
            if not ok:
                continue
            if slots == ("ab",) and all("ab" in d for d in slot_units):
                self._attach_slot(st, mem, slot_units, "ab")
                handled = True
            elif slots == ("a", "b") and all(("a" in d or "b" in d) for d in slot_units):
                did = False
                for s in ("a", "b"):
                    su = []
                    for d in slot_units:
                        d2 = dict(d)
                        if s not in d2 and s == "b" and len(d.get("a", [])) >= 2:
                            # two identical copies of a half piece (felt under collar) cover
                            # the two sides, one for slot a and one for slot b
                            d2["b"] = [d["a"][1]]
                        su.append(d2)
                    if all(s in d for d in su):
                        self._attach_slot(st, mem, su, s)
                        did = True
                handled = did
        if not handled:
            # mixed: some members whole merged ab, some pair a/b -> chain all units
            self._attach_mixed(st, mem, slot_units)

    def _attach_waistband(self, st, band):
        """Half a trouser waistband, LEFT or RIGHT as worn, from the centre back to the centre front (N), the side
        at W: sewn to the back with its dart closed, to the pocket side piece where the front's corner is cut
        off for the pocket, and to the front. What is left past N lies under the fly."""
        step, left = st["n"], "LEFT" in band.name.upper()              # (the pieces are drafted for the wearer's right)
        run = next((edge_runs(i, "waist seam")[0] for i in self.instances if i.piece is band and i.layer == "shell"), None)
        if run is None or run.seam_count:
            return
        body = [i for i in self.instances if i.layer == "shell" and not i.whole and i.mirrored == left and edge_runs(i, "waist")]
        back = next((i for i in body if edge_runs(i, "seat seam")), None)
        front = next((i for i in body if edge_runs(i, "cf") or i.piece.name.upper() == "FRONT"), None)
        if back is None or front is None:
            self.errors.append("step %d: %s finds no front and back waist" % (step, band.name))
            return

        def end(r, *names):
            """The arc of r's end that a run of one of these edges touches."""
            for n in names:
                for q in edge_runs(r.inst, n):
                    for s in (0.0, r.length):
                        if min(np.hypot(*(r.point_at(s) - p)) for p in (q.pts[0], q.pts[-1])) < 1.0:
                            return s
            return None
        rb, rf = edge_runs(back, "waist")[0], edge_runs(front, "waist")[0]
        cb = end(rb, "seat seam")
        cb = 0.0 if cb is None else cb
        way = 1.0 if cb < rb.length / 2 else -1.0
        at, behind = cb, []
        for a, b in sorted((sorted(d) for d in dart_mouths(rb)), key=lambda d: way * d[0]):
            a, b = (a, b) if way > 0 else (b, a)
            behind.append((rb, at, a))
            at = b
        behind.append((rb, at, rb.length - cb))
        mouth = end(rf, "pocket opening")
        ahead = []
        fill = next((i for i in body if "POCKET SIDE PIECE" in i.piece.name.upper()), None)
        if mouth is not None and fill is not None:
            rp = edge_runs(fill, "waist")[0]
            side = end(rp, "side")
            corner = _drafted(fill, _drafted(front, rf.point_at(mouth)))
            ahead.append((rp, 0.0 if side is None else side, rp.project(corner)[0]))
        if mouth is None:
            cf = end(rf, "cf", "crotch")
            mouth = 0.0 if cf is None else rf.length - cf
        ahead.append((rf, mouth, rf.length - mouth))
        b0 = end(run, "cb end")
        b0 = 0.0 if b0 is None else b0
        arc = {l: a for a, l, d in run.notches}
        far = run.length - b0
        n = arc.get("N", far)
        w = arc.get("W")
        if w is None:
            behind, ahead, w = behind + ahead, [], n
        for u0, u1, parts in ((b0, w, behind), (w, n, ahead)):
            worn = [abs(b - a) - sum(q - p for p, q in pleats(r) if min(a, b) - 0.5 < p and q < max(a, b) + 0.5) for r, a, b in parts]      # (a pleat folded)
            total = sum(worn)
            for (r, a, b), long in zip(parts, worn):
                u = u0 + (u1 - u0) * long / max(total, 1e-9)
                sides = [SeamSide(run, u0, u), SeamSide(r, a, b)]
                self.add_seam(Seam(sides, [(0.0, 0.0), (sides[0].length, sides[1].length)], step, "sew"), step)
                total, u0 = total - long, u

    def _waist_seam(self, st, A, ea, B, eb):
        """A bodice and a skirt sewn together at the waist: both edges with their darts closed, end to end, the longer one
        spread evenly over the other."""
        uA, uB = units_by_slot(A, ea, self.instances), units_by_slot(B, eb, self.instances)
        for slot in sorted(set(uA) & set(uB)):
            for ua, ub in zip(uA[slot], uB[slot]):
                parts = []
                for u in (ua, ub):
                    r = u["chain"].segs[0].run
                    at, q = 0.0, []
                    for a, b in dart_mouths(r):
                        q.append((at, a))
                        at = b
                    q.append((at, r.length))
                    if r.pts[0][0] > r.pts[-1][0]:            # (both from left to right)
                        q = [(b, a) for a, b in q[::-1]]
                    parts.append((r, q, np.cumsum([0.0] + [abs(b - a) for a, b in q])))
                cuts = sorted({round(float(c / cum[-1]), 6) for _, _, cum in parts for c in cum})
                for u0, u1 in zip(cuts, cuts[1:]):
                    sides = []
                    for r, q, cum in parts:
                        k = int(np.clip(np.searchsorted(cum / cum[-1], (u0 + u1) / 2) - 1, 0, len(q) - 1))
                        (a, b), s = q[k], np.array([u0, u1]) * cum[-1] - cum[k]
                        a0, a1 = (a + math.copysign(float(np.clip(v, 0.0, abs(b - a))), b - a) for v in s)
                        sides.append(SeamSide(r, a0, a1))
                    self.add_seam(Seam(sides, [(0.0, 0.0), (sides[0].length, sides[1].length)], st["n"], "ease", stretch=True), st["n"])
        if not set(uA) & set(uB):
            self.errors.append("step %d: no waist seam %s -- %s" % (st["n"], A.id, B.id))

    def _attach_side_pockets(self, st, mem):
        """The side seam through a slant/scoop pocket: the back side is sewn to a chain of
        the pocket side piece (waist to the P notch) and the front side (P notch to hem);
        the under bag's upper side is basted behind it, so it takes the same side seam."""
        step = st["n"]
        ins = self.instances
        front = next(pc for pc, e in mem if e == "side" and "FRONT" in pc.name.upper())
        backs = [pc for pc, e in mem if e == "side" and "BACK" in pc.name.upper() and pc is not front]
        # a back yoke is the upper part of the back side seam even when the step leaves it out
        for pc in self.G.pieces:
            if pc not in backs and pc is not front and "BACK" in pc.name.upper() and "YOKE" in pc.name.upper():
                if any(i.piece is pc and i.layer == "shell" and edge_runs(i, "side") for i in ins):
                    backs.insert(0, pc)
        back = backs[-1] if backs else next(pc for pc, e in mem if e == "side" and "BACK" in pc.name.upper())
        psp = next(pc for pc, e in mem if "POCKET SIDE PIECE" in pc.name.upper())
        pbu = next((pc for pc, e in mem if "POCKET BAG UNDER" in pc.name.upper()), None)
        uF = units_by_slot(front, "side", ins)
        uB = [units_by_slot(bp, "side", ins) for bp in backs]
        uP = units_by_slot(psp, "side", ins)
        uU = units_by_slot(pbu, "side", ins) if pbu is not None else {}

        def upper_seg(run):
            """waist to the P notch, traversed from the waist end."""
            aP = next((a for a, l, d in run.notches if l == "P"), None)
            if aP is None:
                aP = 0.0 if not run.inst.mirrored else run.length
            if not run.inst.mirrored:
                return _Seg(run, False, 0.0, aP)
            return _Seg(run, True, aP, run.length)

        def front_side_seg(unit):
            sg = unit["chain"].segs[0]
            ns = [(a, l) for a, l, d in sg.run.notches if l == "P"]
            if ns and ns[0][0] > sg.run.length / 2.0:
                return sg.flipped()
            return sg

        for slot in ("a", "b"):
            if slot not in uF or any(slot not in d for d in uB) or slot not in uP:
                continue
            rP = uP[slot][0]["chain"].segs[0].run
            up_seg = upper_seg(rP)
            up_chain = _Chain([up_seg], False)
            chain_front = _Chain([up_seg, front_side_seg(uF[slot][0])], False)
            bsegs = []
            for d in uB:
                for sg in d[slot][0]["chain"].segs:
                    bsegs.append(sg)
            # the back from the waist down: the yoke, then the leg, met at the yoke seam
            chain_back = self._join(_Chain(bsegs, False))
            if chain_back.segs[0].run.inst.piece is not backs[0]:
                chain_back = chain_back.reversed()
            chain_front.joined = chain_back.joined = True       # both run from the waist to the hem
            seams, sc = match_chains(chain_front, chain_back, step, "ratio", stretch=True)
            for s in seams:
                self.add_seam(s, step)
            if pbu is not None and slot in uU:
                rU = uU[slot][0]["chain"].segs[0].run
                cu = _Chain([upper_seg(rU)], False)
                s2, _ = match_chains(cu, up_chain, step, "sew", stretch=False)
                for s in s2:
                    self.add_seam(s, step)

    def _choose_attach_partition(self, chains):
        """chains: list of (pc, e, unit) one per member for this slot. Find one chain to
        attach to a chain of the others (2 sides), preferring the partition whose side lengths
        match best (within 15% or a ratio). Returns [(sideA_list, sideB_list)] or None."""
        n = len(chains)
        if n < 2:
            return None
        best = None
        # try every split of the members into two non-empty sides
        for mask in range(1, (1 << n) - 1):
            A = [chains[i] for i in range(n) if (mask >> i) & 1]
            B = [chains[i] for i in range(n) if not ((mask >> i) & 1)]
            if not A or not B:
                continue
            # side A is a single chain or concatenation? attached side usually one member or
            # chain of same-type pieces; build chains in member order
            chA = self._join(_concat_chains([c[2]["chain"] for c in A]))
            chB = self._join(_concat_chains([c[2]["chain"] for c in B]))
            # the pieces of one side are sewn to each other already (front and back at the
            # shoulder): a split that puts two unconnected edges on one side is not a seam
            whole = sum(len(c.segs) < 2 or c.joined for c in (chA, chB))
            # score how much the sides fit: prefer ratio close to 1 or plausible stretch 0.75..1.05
            la, lb = chA.length, chB.length
            r = min(la, lb) / max(la, lb, 1e-9)
            if r < 0.55:
                continue
            sc = _align_score(chA, chB)
            # prefer partitions with real notch/join fit and the closest length ratio, then
            # the most balanced split; a side made of one member is slightly preferred (attached piece)
            key = (whole, round(sc, 1), round(r, 3), (len(A) == 1) + (len(B) == 1))
            if best is None or key > best[0]:
                best = (key, A, B)
        if best is None:
            return None
        return [([(c[0], c[1], c[2]) for c in best[1]], [(c[0], c[1], c[2]) for c in best[2]])]

    def sewn_at(self, ra, sa, rb, sb, tol=1.0):
        """True when the point at arc sa of run ra and the one at sb of rb end up together: the
        same corner of one piece, or the two sides of the same end of a seam."""
        pa, pb = ra.point_at(sa), rb.point_at(sb)
        if ra.inst is rb.inst and np.hypot(*(pa - pb)) < tol:
            return True
        if ra.inst is rb.inst:                    # the two ends of a dart's mouth, when it is sewn
            for d in edge_runs(ra.inst, "dart mouth"):
                p, q = d.pts[0], d.pts[-1]
                for u, v in ((p, q), (q, p)):
                    if np.hypot(*(u - pa)) < tol and np.hypot(*(v - pb)) < tol:
                        return True
            if ra is rb and any(abs(a - min(sa, sb)) < tol and abs(b - max(sa, sb)) < tol for a, b in dart_mouths(ra)):
                return True
        for s in self.seams:
            for x, y in (s.sides, s.sides[::-1]):
                if x.run.inst is ra.inst and y.run.inst is rb.inst:
                    for u, v in ((x.a, y.a), (x.b, y.b)):
                        if np.hypot(*(x.run.point_at(u) - pa)) < tol and np.hypot(*(y.run.point_at(v) - pb)) < tol:
                            return True
        return False

    def _join(self, chain):
        """A chain of several pieces (front and back neckline, the pieces of an armhole) put in
        order and turned so that each one starts where the one before it ends, by the seams
        already sewn (the shoulders). A loop closes too. An armhole whose side seam is sewn is a
        ring as well: every place to cut it open is kept (`ways`), and the notches choose.
        Unchanged when the pieces do not all meet: then there is nothing to go by."""
        if len(chain.segs) < 2 or chain.joined:
            return chain
        meets = lambda x, y: self.sewn_at(x.run, x.arc(x.length), y.run, y.arc(0.0))
        found = []

        def go(done, rest):
            if not rest:
                if not chain.closed or meets(done[-1], done[0]):
                    found.append(done)
                return
            for k, sg in enumerate(rest):
                for t in (sg, sg.flipped()):
                    if meets(done[-1], t):
                        go(done + [t], rest[:k] + rest[k + 1:])
        for k, sg in enumerate(chain.segs[:1] if chain.closed else chain.segs):
            for first in (sg, sg.flipped()):
                go([first], chain.segs[:k] + chain.segs[k + 1:])
        ways, seen = [], set()
        for segs in found:
            way = tuple((id(t.run), t.rev) for t in segs)
            back = tuple((id(t.run), not t.rev) for t in reversed(segs))
            if way in seen or back in seen:           # the same chain from its other end
                continue
            seen.add(way)
            c = _Chain(segs, chain.closed)
            c.joined = True
            ways.append(c)
        if not ways:
            return chain
        ways[0].ways = ways
        return ways[0]

    def crossed(self):
        """Pairs of band seams that cannot both lie flat: two band pieces joined to each other at
        their ends (a hem band's side seams), sewn to a front and a back that are joined at
        theirs, but with one of them turned end for end."""
        out = []
        ring = [s for s in self.seams if s.mode == "ratio"]
        for k, s in enumerate(ring):
            for t in ring[k + 1:]:
                (a, b), (c, d) = s.sides, t.sides
                if a.run.inst is c.run.inst or b.run.inst is d.run.inst:
                    continue
                on = lambda p, q, x, y: self.sewn_at(p.run, x, q.run, y)
                same = on(a, c, a.a, c.a) and on(a, c, a.b, c.b), on(b, d, b.a, d.a) and on(b, d, b.b, d.b)
                turn = on(a, c, a.a, c.b) and on(a, c, a.b, c.a), on(b, d, b.a, d.b) and on(b, d, b.b, d.a)
                if (same[0] or turn[0]) and (same[1] or turn[1]) and same != (True, True) and turn != (True, True):
                    out.append((s, t))
        return out

    @staticmethod
    def backwards(s):
        """True for a seam sewn end for end. Two edges of one piece that close it into a tube (a
        sleeve's underarm, a band's ends) run opposite ways round its outline; two copies of
        one edge (the legs' crotch, two skirt halves) meet at the same drafted points."""
        a, b = s.sides
        if a.run.inst.piece is not b.run.inst.piece:
            return False
        if a.run.inst is b.run.inst:
            return a.run is not b.run and a.sign == b.sign
        if a.run.name != b.run.name:
            return False

        def drafted(sd):
            return np.array([_drafted(sd.run.inst, sd.run.point_at(u)) for u in (sd.a, sd.b)])
        P, Q = drafted(a), drafted(b)
        straight = np.hypot(*(P - Q).T).sum()
        return straight > np.hypot(*(P - Q[::-1]).T).sum() + 5.0

    def _turn(self, s):
        sd = s.sides[1]
        s.sides[1] = SeamSide(sd.run, sd.b, sd.a)
        L = s.sides[0].length, sd.length
        rev = sorted((u, L[1] - v) for u, v in s.points)
        even = all(abs(v / L[1] - u / L[0]) < 0.02 for u, v in rev)
        s.points = rev if even else [(0.0, 0.0), L]
        # its shared notches are match points again
        a, b = s.sides
        at = lambda sd: {(l, d): abs(arc - sd.a) for arc, l, d in sd.run.notches
                         if l is not None and min(sd.a, sd.b) < arc < max(sd.a, sd.b)}
        na, nb = at(a), at(b)
        both = sorted((na[k], nb[k]) for k in na if k in nb)
        if both and all(q[1] > p[1] for p, q in zip(both, both[1:])):
            s.points = [(0.0, 0.0)] + both + [L]

    def _uncross(self):
        for s in self.seams:
            if self.backwards(s):
                self._turn(s)
        for _ in range(8):
            bad = self.crossed()
            if not bad:
                return
            self._turn(bad[0][1])

    def _attach_slot(self, st, mem, slot_units, slot):
        step = st["n"]
        ins = self.instances
        # collect units per member; if a member has multiple units in this slot (copies,
        # or e.g. two parallel long edges), handle copies: primary copy index 0 first
        chains = []
        for k, ((pc, e), d) in enumerate(zip(mem, slot_units)):
            us = d.get(slot, [])
            if not us:
                chains.append(None)
            else:
                chains.append((pc, e, us[0]))
        if any(c is None for c in chains):
            return
        parts = self._choose_attach_partition(chains)
        if not parts:
            self.errors.append("step %d: multi group %s could not be split" % (
                step, ", ".join("%s.%s" % (p.id, e) for p, e in mem)))
            return
        for sideA, sideB in parts:
            chA = _concat_chains([c[2]["chain"] for c in sideA])
            chB = _concat_chains([c[2]["chain"] for c in sideB])
            la, lb = chA.length, chB.length
            r = min(la, lb) / max(max(la, lb), 1e-9)
            mode = "ratio" if r < RATIO else "attached"
            stretch = mode in ("ratio", "attached") or abs(la - lb) > max(2.0, 0.04 * max(la, lb))
            label = " + ".join("%s.%s" % (p.id, e) for p, e, _ in sideA) + " / " + \
                    " + ".join("%s.%s" % (p.id, e) for p, e, _ in sideB)
            # closed loop hints: mark if a side has single merged run wrapping? handled by hints later
            clA = _chain_closed(sideA)
            clB = _chain_closed(sideB)
            if clA:
                chA.closed = True
            if clB:
                chB.closed = True
            chA, chB = self._join(chA), self._join(chB)
            ownA, ownB = chA, chB
            if clA and not clB:
                chA, chB = chB, chA
            elif clB and not clA:
                pass
            seams, sc = match_chains(chA, chB, step, mode, stretch=stretch, label=label)
            if not seams:
                self.errors.append("step %d: attached seam empty for %s" % (step, [p.id for p, _, _ in sideA]))
            for s in seams:
                self.add_seam(s, step)
            # a folded band has parallel runs on the same side (top and bottom long edges):
            # each is sewn to the same partner chain
            for (members, own_chain, other_chain) in ((sideA, ownA, ownB), (sideB, ownB, ownA)):      # (chA, chB may have changed places)
                if len(members) != 1:
                    continue
                p, e, u = members[0]
                slot_us = slot_units[mem.index((p, e))].get(slot, [])
                prim = [x for x in slot_us if x["inst"] is u["inst"] and x["chain"] is u["chain"]]
                extras = [x for x in slot_us if x["inst"] is u["inst"] and x["chain"] is not u["chain"]]
                for x in extras:
                    if abs(x["chain"].length - u["chain"].length) > 1.0:
                        continue
                    if own_chain is chA:
                        seams2, _ = match_chains(x["chain"], other_chain, step, mode, stretch=stretch, label=label)
                    else:
                        seams2, _ = match_chains(other_chain, x["chain"], step, mode, stretch=stretch, label=label)
                    for s in seams2:
                        self.add_seam(s, step)

    def _attach_mixed(self, st, mem, slot_units):
        step = st["n"]
        infos = []
        for (pc, e), d in zip(mem, slot_units):
            infos.append(dict(pc=pc, e=e, d=d, ab=d.get("ab", []), pa=d.get("a", []), pb=d.get("b", [])))
        W = [m for m in infos if m["ab"]]
        P = [m for m in infos if m["pa"] or m["pb"]]
        cand = []                       # (key, kind, payload)

        def score_match(ca, cb, mode="attached"):
            seams, sc = match_chains(ca, cb, step, mode, stretch=True)
            return seams, sc

        # --- D: a folded band made of two pieces (two parallel long-edge loops on the band)
        #        sewn all round a closed body hem loop (front + back whole)
        for j in P:
            if not (j["pa"] and j["pb"]) or len(j["pa"]) < 2 or len(j["pb"]) < 2 or not W:
                continue
            if any(m["ab"] is None for m in W):
                continue
            body = _Chain([sg for m in W for sg in m["ab"][0]["chain"].segs],
                          closed=any(getattr(m["ab"][0]["chain"], "closed", False) for m in W))
            if not body.closed:                  # (a lined hood: two pairs too, but open at the front)
                continue
            loops = []
            ok = True
            for ua, ub in zip(j["pa"], j["pb"]):
                if abs(ua["chain"].length - ub["chain"].length) > 1.0:
                    ok = False
                    break
                ca = _Chain(list(ua["chain"].segs) + list(ub["chain"].segs), closed=True)
                loops.append(ca)
            if not ok or not body.segs:
                continue
            r = min(loops[0].length, body.length) / max(loops[0].length, body.length, 1e-9)
            if r < 0.55:
                continue
            allseams, scs = [], 0.0
            for ca in loops:
                seams, sc = match_chains(ca, body, step, "ratio" if r < RATIO else "attached", stretch=True)
                if not seams:
                    ok = False
                    break
                allseams += seams
                scs += sc
            if ok and allseams:
                cand.append(((1, scs + 5000.0, r, 0), "D", allseams))

        # --- A: one whole (ab) edge attached to a chain of the others:
        #        pair a + whole ab + pair b
        for w in W:
            uA = w["ab"][0]
            if not (w["pa"] or w["pb"]):
                pass
            seq = []
            for m in P:
                if m is w:
                    continue
                if m["pa"]:
                    seq.append(m["pa"][0])
            for m in W:
                if m is w:
                    continue
                seq.append(m["ab"][0])
            for m in reversed(P):
                if m is w:
                    continue
                if m["pb"]:
                    seq.append(m["pb"][0])
            if not seq:
                continue
            cb = self._join(_concat_chains([u["chain"] for u in seq]))
            joined = len(cb.segs) < 2 or cb.joined
            ca, cb = _between_notches(uA["chain"], cb)
            r = min(ca.length, cb.length) / max(ca.length, cb.length, 1e-9)
            if r < 0.55:
                continue
            seams, sc = score_match(ca, cb, "ratio" if r < RATIO else "attached")
            if seams:
                cand.append(((joined, sc, r, 0), "A", (w, uA, seq, seams)))
        # --- B: a pair (a/b) edge attached to per-slot chains: other pair slots + half of
        #        each whole (ab) edge
        for j in P:
            if not (j["pa"] and j["pb"]):
                continue
            slot_data = {}
            ok = True
            for slot, key in (("a", "pa"), ("b", "pb")):
                uA = j[key][0]
                seq = []
                for m in P:
                    if m is j:
                        continue
                    if m[key]:
                        seq.append(m[key][0])
                for m in W:                      # the half of the whole edge on this side
                    u = m["ab"][0]
                    L = u["chain"].length
                    first = _half_at(u["chain"], 0) == slot
                    seq.append(dict(chain=_subchain(u["chain"], *((0.0, L / 2.0) if first else (L / 2.0, L))),
                                    inst=u["inst"], slot=slot))
                if not seq:
                    ok = False
                    break
                cb = self._join(_concat_chains([u["chain"] for u in seq]))
                ca = uA["chain"]
                r = min(ca.length, cb.length) / max(ca.length, cb.length, 1e-9)
                if r < 0.55:
                    ok = False
                    break
                seams, sc = score_match(ca, cb, "ratio" if r < RATIO else "attached")
                if not seams:
                    ok = False
                    break
                slot_data[slot] = dict(uA=uA, seq=seq, chainB=cb, seams=seams, sc=sc, r=r,
                                       joined=len(cb.segs) < 2 or cb.joined)
            if ok:
                score = slot_data["a"]["sc"] + slot_data["b"]["sc"]
                rr = min(slot_data["a"]["r"], slot_data["b"]["r"])
                # attach extra copies of the attached piece in the same slot (outer+lining)
                extras = []
                for slot, key in (("a", "pa"), ("b", "pb")):
                    for ux in j[key][1:]:
                        if abs(ux["chain"].length - j[key][0]["chain"].length) < 1.0:
                            s2, _ = match_chains(ux["chain"], slot_data[slot]["chainB"], step,
                                                 "ratio" if slot_data[slot]["r"] < RATIO else "attached",
                                                 stretch=True)
                            extras += s2
                cand.append(((all(d["joined"] for d in slot_data.values()), score, rr, 0), "B", (j, slot_data, extras)))
        # --- C: parallel chains by layer (facing / lining / shell)
        def layer_of(m):
            nm = m["pc"].name.upper()
            if "FACING" in nm:
                return "facing"
            if "LINING" in nm or any(u["fab"] == "lining" for u in m["ab"] + m["pa"] + m["pb"]):
                return "lining"
            return "shell"
        layers = {}
        for m in infos:
            layers.setdefault(layer_of(m), []).append(m)
        if len(layers) >= 2:
            chains = {}
            for lk, ms in layers.items():
                seq = []
                for m in ms:
                    if m["pa"]:
                        seq.append(m["pa"][0])
                for m in ms:
                    if m["ab"]:
                        seq.append(m["ab"][0])
                for m in reversed(ms):
                    if m["pb"]:
                        seq.append(m["pb"][0])
                if seq:
                    chains[lk] = self._join(_concat_chains([u["chain"] for u in seq]))
            keys = sorted(chains)
            if len(keys) == 2:
                c1, c2 = chains[keys[0]], chains[keys[1]]
                r = min(c1.length, c2.length) / max(c1.length, c2.length, 1e-9)
                if r >= 0.55:
                    seams, sc = match_chains(c1, c2, step, "ratio" if r < RATIO else "attached", stretch=True)
                    if seams:
                        cand.append(((all(len(c.segs) < 2 or c.joined for c in (c1, c2)), sc, r, 0), "C", (keys, seams)))
        if not cand:
            self.notes.append("step %d: mixed-slot attached group %s" % (
                step, ", ".join("%s.%s" % (p.id, e) for p, e in mem)))
            self.errors.append("step %d: mixed-slot attached group %s not handled" % (
                step, ", ".join("%s.%s" % (p.id, e) for p, e in mem)))
            return
        cand.sort(key=lambda c: c[0], reverse=True)
        _, kind, payload = cand[0]
        if kind == "A":
            w, uA, seq, seams = payload
            for s in seams:
                self.add_seam(s, step)
        elif kind == "B":
            j, slot_data, extras = payload
            for slot in ("a", "b"):
                for s in slot_data[slot]["seams"]:
                    self.add_seam(s, step)
            for s in extras:
                self.add_seam(s, step)
        elif kind == "D":
            for s in payload:
                self.add_seam(s, step)
        else:
            keys, seams = payload
            for s in seams:
                self.add_seam(s, step)

    # ------------------------------------------------------------------ single-edge groups
    def _host_from_show(self, st, pc):
        """The garment piece a detail shown with is laid on: the first shown piece that is
        not the detail itself and is not an accessory."""
        acc = ("POCKET", "FLAP", "WELT", "JETTING", "BINDING", "SHIELD", "LOOP", "COIN")
        for h in st.get("show", ()):
            if h is pc or all(c[0] == "interfacing" for c in h.cuts):
                continue
            if not any(h is q for q in self.G.pieces):
                continue
            if any(k in h.name.upper() for k in acc) and h.name.upper() != "POCKET SIDE PIECE":      # (it carries a coin pocket)
                continue
            return h
        return None

    def _record_placement(self, pc, host, edges=None, mark="placement"):
        if host is None:
            return
        self.placements.append(dict(piece=pc, host=host, edges=edges or []))
        if mark and edges:
            for inst in self.instances:
                if inst.piece is not pc:
                    continue
                for r in runs_of(inst):
                    if r.kind == "outline" and r.name in edges and (r.role in (None, "free") or r.role == mark):
                        if not getattr(r, "forced", False):
                            r.role = mark

    def _process_single(self, st, pc, e):
        step = st["n"]
        ins = self.instances
        runs = [r for inst in sewable(pc, ins) for r in edge_runs(inst, e)]
        if not runs:
            return
        if any(getattr(r, "forced", False) for r in runs):
            return
        if (id(pc), e) in getattr(self, "within_runs", set()):
            for inst in sewable(pc, ins):
                rs = edge_runs(inst, e)
                if len(rs) >= 2:
                    seams, sc = match_chains(_chain_from_runs([rs[0]]), _chain_from_runs([rs[-1]]), step, "sew")
                    for s in seams:
                        self.add_seam(s, step)
            return
        if (id(pc), e) in getattr(self, "slot_copies", set()):
            units = units_by_slot(pc, e, ins)
            for slot, us in units.items():
                for k in range(0, len(us) - 1, 2):
                    seams, sc = match_chains(us[k]["chain"], us[k + 1]["chain"], step, "sew")
                    for s in seams:
                        self.add_seam(s, step)
            return
        if e == "dart mouth":
            for r in runs:
                r.role = "dart"
            self.darts.append(dict(piece=pc, edge=e, runs=runs))
            return
        if e == "waist seam":
            self._attach_waistband(st, pc)
            return
        # working notes: if every run is already fully sewn by another group, skip
        if all(_fully_sewn(r) for r in runs):
            return
        uname = pc.name.upper()
        host = self._host_from_show(st, pc)
        # patch pockets, flaps, welts: placed on a host; a flap's edge is also sewn to its
        # other layer (two flaps per pair of pieces)
        if host is not None and "FLAP" in uname:
            if e == "edge":
                self._record_placement(pc, host, edges={"top"}, mark="free")
                # fall through to the layer-pair seam below
            else:
                self._record_placement(pc, host, edges={e}, mark="free")
                return
        elif host is not None and any(k in uname for k in ("POCKET", "WELT", "JETTING", "COIN")) \
                and "BAG" not in uname and "FACING" not in uname:
            self._record_placement(pc, host, edges={e}, mark="placement")
            return
        elif host is not None and any(k in uname for k in ("WELT", "JETTING", "FACING")) and e == "top":
            self._record_placement(pc, host, edges={e}, mark="placement")
            return
        if e in ("hem", "waist", "neck", "armhole", "facing edge", "inside edge",
                 "top", "bottom", "outer", "inner", "facing top", "outer edge", "centre",
                 "opening", "curve"):
            return
        if e == "cf" and not (pc.cuts and any(how == "fold" for _, _, how in pc.cuts)):
            return
        units = units_by_slot(pc, e, ins)
        # a hint may declare this single group a self seam or a note
        # whole piece cut once with separate half runs (a band's cb ends): sew halves together
        if pc.cuts and any(how == "fold" for _, _, how in pc.cuts):
            whole_insts = [i for i in sewable(pc, ins) if i.whole]
            if len(whole_insts) == 1 and "a" in units and "b" in units and len(units["a"]) == 1 and len(units["b"]) == 1:
                if e not in ("shoulder", "neck", "hem", "waist", "side", "armhole", "top", "outer", "face"):
                    seams, sc = match_chains(units["a"][0]["chain"], units["b"][0]["chain"], step, "sew")
                    for s in seams:
                        self.add_seam(s, step)
                    return
            # several whole copies (skirt panels): pair matching halves across copies
            if len(whole_insts) >= 2 and ("a" in units or "b" in units):
                for slot in ("a", "b", "ab"):
                    us = units.get(slot, [])
                    for k in range(0, len(us) - 1, 2):
                        seams, sc = match_chains(us[k]["chain"], us[k + 1]["chain"], step, "sew")
                        for s in seams:
                            self.add_seam(s, step)
                return
        # piece cut as pair/two: crotch, seat, cb, pocket bags; mirror copies are sewn
        # together along the edge (copy c slot a with copy c slot b)
        if e in ("crotch", "seat seam", "cb", "vent", "bag", "face", "end", "side", "edge"):
            ua = units.get("a", [])
            ub = units.get("b", [])
            if ua and ub:
                byca = {}
                for u in ua:
                    byca.setdefault(u["copy"], []).append(u)
                bycb = {}
                for u in ub:
                    bycb.setdefault(u["copy"], []).append(u)
                made = False
                for cp in sorted(set(byca) & set(bycb)):
                    for x, y in zip(byca[cp], bycb[cp]):
                        seams, sc = match_chains(x["chain"], y["chain"], step, "sew")
                        for s in seams:
                            self.add_seam(s, step)
                        made = True
                if made:
                    return
        # otherwise: leave as a note / free edge

    def _connect_shown_helpers(self):
        """Pieces that never appear in a sew group but are shown with a garment piece in a step
        (placket bindings, jetted pocket pieces, belt loops): laid on that piece."""
        used = set()
        for s in self.seams:
            for sd in s.sides:
                used.add(id(sd.run.inst.piece))
        placed = {id(p["piece"]) for p in self.placements}
        for st in self.G.steps:
            show = [pc for pc in st.get("show", ()) if any(pc is q for q in self.G.pieces)]
            for pc in show:
                if id(pc) in used or id(pc) in placed:
                    continue
                if all(c[0] == "interfacing" for c in pc.cuts):
                    continue
                uname = pc.name.upper()
                acc = ("POCKET", "FLAP", "WELT", "JETTING", "BINDING", "SHIELD", "LOOP", "COIN")
                if not any(k in uname for k in acc):
                    continue
                host = self._host_from_show(st, pc)
                if host is None:
                    continue
                runs = [r for inst in sewable(pc, self.instances) for r in runs_of(inst) if r.kind == "outline"]
                if any(r.role == "sewn" for r in runs):
                    continue
                self._record_placement(pc, host, edges={r.name for r in runs}, mark="placement")
                placed.add(id(pc))

    def _bond_interfacing(self):
        # every run of an interfacing instance follows the shell instance of the same piece
        byp = {}
        for inst in self.instances:
            if inst.layer != "interfacing":
                byp.setdefault(id(inst.piece), []).append(inst)
        for inst in self.instances:
            if inst.layer != "interfacing":
                continue
            hosts = byp.get(id(inst.piece), [])
            host = None
            for h in hosts:
                if h.fabric == inst.fabric:
                    host = h
                    break
            if host is None:
                host = hosts[0] if hosts else None
            inst.bonded_to = host
            for r in runs_of(inst):
                if r.kind == "outline":
                    r.role = "bonded"


def _fully_sewn(r, tol=0.05):
    """True when seams cover the whole length of run r within tol."""
    if not r._covered:
        return False
    iv = sorted(r._covered)
    pos = 0.0
    for a, b in iv:
        if a > pos + tol:
            return False
        pos = max(pos, b)
    return pos >= r.length - tol


def _concat_chains(chains):
    segs = []
    for c in chains:
        segs += c.segs
    return _Chain(segs, False)


def _chain_closed(side):
    return any(getattr(c[2]["chain"], "closed", False) for c in side)


def seam_graph(G):
    return SeamGraph(G)


def _emit_closed(chainA, chainB, pairs, off, step, mode, stretch, label):
    """Emit seams when B is a closed loop (A open or closed): A parameter 0..LA maps to B
    starting at `off`, scaled by LB/LA, wrapping once round B."""
    na, nb = chainA.length, chainB.length
    ratio = nb / max(na, 1e-9)
    # anchors: endpoints + matched notch pairs (A coordinate a maps to B offset+ a*ratio)
    anc = [(0.0, off), (na, off + nb)]
    # closed loops made of the same number of pieces: their joins (side seams, CB, ...) align
    if chainA.closed and len(chainA.segs) == len(chainB.segs) and len(chainA.segs) > 1:
        for i in range(1, len(chainA.segs)):
            sa = float(chainA.cum[i])
            sb = off + ((float(chainB.cum[i]) - off) % nb)
            if sb < 1e-6 and nb - sb < 1e-6:
                sb = 0.0
            # bring sb into [off, off+nb] near sa*ratio
            cand = sb
            k = round((off + sa * nb / max(na, 1e-9) - cand) / nb)
            cand += k * nb
            if off + 1e-6 < cand < off + nb - 1e-6:
                anc.append((sa, cand))
    for a, b in pairs:
        # B coordinate unwrapped near off + a*ratio
        base = off + a * ratio
        k = round((base - b) / nb)
        bu = b + k * nb
        bu = max(off, min(off + nb, bu))
        if 0.0 + 1e-6 < a < na - 1e-6 or True:
            anc.append((float(a), float(bu)))
    # keep monotonic nondecreasing
    anc.sort()
    pts = []
    for a, b in anc:
        if pts and abs(a - pts[-1][0]) < 1e-6:
            continue
        pts.append((a, b))
    # chain breakpoints in unwrapped coordinates
    bpA = [float(x) for x in chainA.cum[:-1]] + [na]
    bpB = [off + ((float(x) - off) % nb) for x in chainB.cum[:-1]] + [off + nb]
    # add missing breakpoints mapped through anchors
    def map_ab(s):
        for i in range(len(pts) - 1):
            a0, b0 = pts[i]
            a1, b1 = pts[i + 1]
            if a0 - 1e-7 <= s <= a1 + 1e-7:
                if a1 - a0 < 1e-9:
                    return b0
                return b0 + (s - a0) * (b1 - b0) / (a1 - a0)
        return off + nb
    def map_ba(s):
        for i in range(len(pts) - 1):
            a0, b0 = pts[i]
            a1, b1 = pts[i + 1]
            if b0 - 1e-7 <= s <= b1 + 1e-7:
                if b1 - b0 < 1e-9:
                    return a0
                return a0 + (s - b0) * (a1 - a0) / (b1 - b0)
        return na
    extra = []
    for s in bpA:
        if not any(abs(s - a) < 1e-6 for a, _ in pts):
            extra.append((s, map_ab(s)))
    for s in bpB:
        if not any(abs(s - b) < 1e-6 for _, b in pts):
            extra.append((map_ba(s), s))
    allp = sorted(pts + extra)
    # dedupe by a
    pp = []
    for a, b in allp:
        a = max(0.0, min(na, a))
        if pp and abs(a - pp[-1][0]) < 1e-6:
            continue
        pp.append((a, b))
    if abs(pp[-1][0] - na) > 1e-6:
        pp.append((na, off + nb))
    # unwrap B nondecreasing
    for i in range(1, len(pp)):
        while pp[i][1] < pp[i - 1][1] - 1e-7:
            pp[i] = (pp[i][0], pp[i][1] + nb)
    def piece_at(chain, s0, s1):
        """(segment, u0, u1): every chain join is in pp, so [s0, s1] lies on one segment, the
        one under its midpoint (s runs past the end of B when the loop wraps)."""
        turn = math.floor((s0 + s1) / 2 / chain.length) * chain.length
        i, _ = chain.loc((s0 + s1) / 2 - turn)
        u = [max(0.0, min(chain.segs[i].length, s - turn - float(chain.cum[i]))) for s in (s0, s1)]
        return chain.segs[i], u[0], u[1]
    seams = []
    for (a0, b0), (a1, b1) in zip(pp, pp[1:]):
        if a1 - a0 < 1e-5 or b1 - b0 < 1e-5:
            continue
        sA, uA0, uA1 = piece_at(chainA, a0, a1)
        sB, uB0, uB1 = piece_at(chainB, b0, b1)
        sideA = SeamSide(sA.run, sA.arc(uA0), sA.arc(uA1))
        sideB = SeamSide(sB.run, sB.arc(uB0), sB.arc(uB1))
        prev = seams[-1] if seams else None
        if prev and prev.sides[0].run is sideA.run and prev.sides[1].run is sideB.run \
                and abs(prev.sides[0].b - sideA.a) < 1e-6 and abs(prev.sides[1].b - sideB.a) < 1e-6:
            prev.sides[0] = SeamSide(prev.sides[0].run, prev.sides[0].a, sideA.b)
            prev.sides[1] = SeamSide(prev.sides[1].run, prev.sides[1].a, sideB.b)
            prev.points.append((prev.sides[0].length, prev.sides[1].length))
        else:
            seams.append(Seam([sideA, sideB], [(0.0, 0.0), (sideA.length, sideB.length)], step, mode, stretch,
                              label))
    return seams


def _shell_components(g):
    """Connected components of the shell instances over sewn seams and placements."""
    shell = [i for i in g.instances if i.layer == "shell"]
    par = {id(i): id(i) for i in shell}

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[ra] = rb

    for s in g.seams:
        a, b = s.sides[0].run.inst, s.sides[1].run.inst
        if a.layer == "shell" and b.layer == "shell":
            union(id(a), id(b))
    for pl in g.placements:
        hosts = [i for i in shell if i.piece is pl["host"]]
        if not hosts:
            continue
        for i in shell:
            if i.piece is pl["piece"]:
                union(id(i), id(hosts[0]))
    comps = {}
    for i in shell:
        comps.setdefault(find(id(i)), []).append(i.id)
    return sorted((sorted(v) for v in comps.values()), key=lambda v: (-len(v), v))


def _same_place(ra, sa, rb, sb):
    """Two points drafted on the same spot, that no seam has to join: a pocket side piece fills the
    corner cut off the front (its P notch is the front's own corner); the left and the right copy
    of one corner meet at an opening (a hood's two front edges at the centre front)."""
    if ra.inst.whole or rb.inst.whole or (ra.inst.mirrored != rb.inst.mirrored and ra.inst.piece is not rb.inst.piece):
        return False
    return bool(np.hypot(*(_drafted(ra.inst, ra.point_at(sa)) - _drafted(rb.inst, rb.point_at(sb)))) < 1.0)


def seam_graph_problems(G, g=None):
    """Everything wrong with one garment's seam graph ([] when sound): roles, seam match
    points and twist, sewn-pair lengths, and the shell forming one garment (two for the
    pajama set: the top and the trousers)."""
    if g is None:
        try:
            g = seam_graph(G)
        except Exception as ex:                      # noqa: BLE001 — report every crash
            return ["seam graph CRASH %s: %s" % (type(ex).__name__, ex)]
    probs_ = list(g.errors)
    bad_role = [r for r in g.runs if r.role not in ROLES or r.role is None]
    if bad_role:
        probs_.append("%d edge runs have no valid role (e.g. %s)" % (
            len(bad_role), ", ".join("%s.%s=%r" % (r.inst.id, r.name, r.role) for r in bad_role[:4])))
    sewn_no_seam = [r for r in g.runs if r.kind == "outline" and r.role == "sewn" and not r.seam_count]
    if sewn_no_seam:
        probs_.append("%d runs are marked sewn with no seam (e.g. %s)" % (
            len(sewn_no_seam), ", ".join("%s.%s" % (r.inst.id, r.name) for r in sewn_no_seam[:4])))
    for k, s in enumerate(g.seams):
        a, b = s.sides
        la, lb = a.length, b.length
        tag = "%s.%s -- %s.%s" % (a.run.inst.id, a.run.name, b.run.inst.id, b.run.name)
        if la < 1e-4 or lb < 1e-4:
            probs_.append("seam %d (%s) has no length" % (k, tag))
            continue
        if s.mode in ("ratio", "attached") and a.run.inst is b.run.inst and a.run.name == b.run.name:      # (a band is sewn on to another piece)
            probs_.append("seam %d sews an edge to itself (%s)" % (k, tag))
        pa = [p[0] for p in s.points]
        pb = [p[1] for p in s.points]
        if any(pa[i + 1] < pa[i] - 1e-6 or pb[i + 1] < pb[i] - 1e-6 for i in range(len(pa) - 1)):
            probs_.append("seam %d is twisted (%s)" % (k, tag))
        if abs(pa[0]) > 1e-6 or abs(pb[0]) > 1e-6 or abs(pa[-1] - la) > 1e-3 or abs(pb[-1] - lb) > 1e-3:
            probs_.append("seam %d match points do not span both edges (%s)" % (k, tag))
        # every notch letter shared by both sides inside the seam stretch must be a match point
        loA, hiA = sorted((a.a, a.b))
        loB, hiB = sorted((b.a, b.b))
        nb = [(arc, l, d) for arc, l, d in b.run.notches if l is not None and loB + 1e-6 < arc < hiB - 1e-6]
        for arc, l, d in a.run.notches:
            if l is None or not (loA + 1e-6 < arc < hiA - 1e-6):
                continue
            if any(l == ll and d == dd for _, ll, dd in nb):
                u = abs(arc - a.a)
                if not any(abs(p[0] - u) <= 0.6 for p in s.points):
                    probs_.append("seam %d (%s) misses the matched notch %s" % (k, tag, l))
                    break
        if not s.stretch and abs(la - lb) > max(3.5, 0.045 * max(la, lb)):
            probs_.append("seam %d lengths disagree: %s %.1f vs %.1f mm" % (k, tag, la, lb))
    for k, s in enumerate(g.seams):
        if g.backwards(s):
            probs_.append("seam %d (%s.%s) is sewn end for end" % (k, s.sides[0].run.inst.id, s.sides[0].run.name))
    for s, t in g.crossed():
        probs_.append("%s.%s and %s.%s are joined at the wrong ends" % (
            s.sides[0].run.inst.id, s.sides[0].run.name, t.sides[0].run.inst.id, t.sides[0].run.name))
    # neighbours along a collar, a cap or a facing are neighbours on the other side too: a seam
    # that passes from one piece to the next does it where those two are sewn together
    for r in g.runs:
        on = sorted(((min(sd.a, sd.b), max(sd.a, sd.b), sd, s.sides[1 - i], s.step) for s in g.seams
                     for i, sd in enumerate(s.sides) if sd.run is r), key=lambda t: t[:2])
        for lo, hi, p, p2, step in on:
            nxt = [(q, q2) for lo2, hi2, q, q2, st2 in on if st2 == step and abs(lo2 - hi) <= 0.5 and hi2 > hi + 0.5]
            if not nxt:
                continue
            e1 = p2.b if p.b > p.a else p2.a
            if not any(g.sewn_at(p2.run, e1, q2.run, q2.a if q.b > q.a else q2.b, 3.0)
                       or _same_place(p2.run, e1, q2.run, q2.a if q.b > q.a else q2.b) for q, q2 in nxt):
                probs_.append("step %s: along %s.%s, %s.%s and %s.%s do not meet" % (
                    step, r.inst.id, r.name, p2.run.inst.id, p2.run.name, nxt[0][1].run.inst.id, nxt[0][1].run.name))
    # a sleeve's top (D) and the shoulder notch of a collar or hood (E) sit on the shoulder seam
    for s in g.seams:
        for i, (one, two) in enumerate((s.sides, s.sides[::-1])):
            ends = [p for r in edge_runs(two.run.inst, "shoulder") for p in (r.pts[0], r.pts[-1])]
            for arc, letter, double in one.run.notches if ends else []:
                if letter not in JOIN_NOTCH or not min(one.a, one.b) - 0.5 <= arc <= max(one.a, one.b) + 0.5:
                    continue
                v = np.interp(abs(arc - one.a), [p[i] for p in s.points], [p[1 - i] for p in s.points])
                off = min(float(np.hypot(*(two.at(v) - p))) for p in ends)
                if off > 15.0:
                    probs_.append("step %s: notch %s of %s.%s is %.0f mm from the shoulder seam on %s" % (
                        s.step, letter, one.run.inst.id, one.run.name, off, two.run.inst.id))
    # one edge much shorter than the other is a knit band, gathers the builder declared, or a
    # lining's pleat; anything else is sewn to the wrong stretch of the other piece
    for s in g.seams:
        a, b = s.sides
        r = min(a.length, b.length) / max(a.length, b.length, 1e-9)
        key = tuple(sorted(((id(a.run.inst.piece), a.run.name), (id(b.run.inst.piece), b.run.name))))
        band = s.mode == "ratio" and (a.run.closed or b.run.closed)
        pleat = r > 0.85 and "lining" in (a.run.inst.layer, b.run.inst.layer)
        if r < RATIO - 0.005 and not (band or pleat or key in g.stretch_pairs):
            probs_.append("step %s: %.0f mm of %s.%s sewn to %.0f mm of %s.%s" % (
                s.step, a.length, a.run.inst.id, a.run.name, b.length, b.run.inst.id, b.run.name))
    # a band sewn round a closed neckline or hem covers all of it, evenly stretched
    for r in g.runs:
        ratio = [s for s in g.seams if s.mode == "ratio" and any(sd.run is r for sd in s.sides)]
        if ratio and r.closed and not _fully_sewn(r, 0.5):
            probs_.append("%s.%s: only part of the loop is sewn" % (r.inst.id, r.name))
    # ... and passes from one piece to the next only where those two are sewn together
    for r in g.runs:
        on = sorted(((min(sd.a, sd.b), max(sd.a, sd.b), sd, s.sides[1 - i]) for s in g.seams if s.mode == "ratio"
                     for i, sd in enumerate(s.sides) if sd.run is r), key=lambda t: t[:2])
        for (_, hi, p, p2), (lo, _, q, q2) in zip(on, on[1:]):
            if abs(hi - lo) < 0.5 and p2.run.inst is not q2.run.inst and p2.run.closed:
                e1 = p2.b if p.b > p.a else p2.a
                e2 = q2.a if q.b > q.a else q2.b
                if not g.sewn_at(p2.run, e1, q2.run, e2):
                    probs_.append("%s.%s crosses over between %s and %s" % (
                        r.inst.id, r.name, p2.run.inst.id, q2.run.inst.id))
    for k, s in enumerate(g.seams):
        slopes = [(q[1] - p[1]) / (q[0] - p[0]) for p, q in zip(s.points, s.points[1:]) if q[0] - p[0] > 15.0]
        if s.mode == "ratio" and s.sides[1].run.closed and slopes and max(slopes) > 1.25 * min(slopes):
            probs_.append("seam %d (%s.%s) is stretched unevenly" % (k, s.sides[1].run.inst.id, s.sides[1].run.name))
    comps = _shell_components(g)
    expected = 2 if G.key == "pajamas" else 1
    if len(comps) != expected:
        probs_.append("the shell forms %d pieces, expected %d: %s" % (
            len(comps), expected, " | ".join("/".join(c[:6]) for c in comps[:5])))
    return probs_


def _measured_lengths(g):
    """Lengths the seam graph carries: run lengths and halves of cut-on-fold runs (the
    printed half pattern), covered seam stretches, seam side lengths, and the totals of an
    edge's runs on one instance."""
    vals = []
    byinst = {}
    for r in g.runs:
        if r.kind != "outline":
            continue
        vals.append(r.length)
        if r.slot == "ab":
            vals.append(r.length / 2.0)
        byinst[(id(r.inst), r.name)] = byinst.get((id(r.inst), r.name), 0.0) + r.length
        if r._covered:
            cov = sum(b - a for a, b in r._covered)
            vals.append(cov)
            if r.slot == "ab":
                vals.append(cov / 2.0)
    vals += list(byinst.values())
    for s in g.seams:
        for sd in s.sides:
            vals.append(sd.length)
            if sd.run.slot == "ab":
                vals.append(sd.length / 2.0)
    return vals


def check_reflection(G, g):
    """(matched, total, unmatched labels): the garment's own seam-length checks whose two
    numbers are found among the lengths the seam graph carries (within the check's tolerance).
    The rest are dart-leg, composite or difference checks that do not measure one seam edge."""
    vals = _measured_lengths(g)
    matched = total = 0
    unmatched = []
    for lab, a, b, tol in G.checks:
        if tol is None:
            continue
        total += 1
        ok = any(abs(x - a) <= tol + 0.3 for x in vals) and any(abs(x - b) <= tol + 0.3 for x in vals)
        if ok:
            matched += 1
        else:
            unmatched.append(lab)
    return matched, total, unmatched


# ------------------------------------------------------------------ selftest

def _simple(P):
    """True when the closed polygon P does not cross itself (segments that share a point
    excepted)."""
    A = np.asarray(P, float)
    B = np.roll(A, -1, axis=0)
    n = len(A)
    cross = lambda o, a, b: (a[..., 0] - o[..., 0]) * (b[..., 1] - o[..., 1]) - (a[..., 1] - o[..., 1]) * (b[..., 0] - o[..., 0])
    a1, a2 = A[:, None, :], B[:, None, :]
    b1, b2 = A[None, :, :], B[None, :, :]
    d1, d2 = cross(b1, b2, a1), cross(b1, b2, a2)
    d3, d4 = cross(a1, a2, b1), cross(a1, a2, b2)
    hit = ((d1 > 1e-9) & (d2 < -1e-9) | (d1 < -1e-9) & (d2 > 1e-9)) & \
          ((d3 > 1e-9) & (d4 < -1e-9) | (d3 < -1e-9) & (d4 > 1e-9))
    i, j = np.nonzero(np.triu(hit, 2))
    return not any((j_ - i_) % n not in (1, n - 1) for i_, j_ in zip(i, j))


def selftest():
    import wardrobe as W
    from garments import BUILDERS
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    n_inst = n_whole = 0
    bad_count, bad_area, bad_twin, bad_simple, bad_pairs, bad_sense, errors = [], [], [], [], [], [], []
    for f in ("measurements", "womens_sample", "mens_sample"):
        raw, m = W.load_measurements(os.path.join(PROJECT, "models", f + ".json"))
        for g in BUILDERS:
            G = W.build_garment(g, raw, m)
            try:
                ins = instances(G)
            except ValueError as ex:
                errors.append("%s %s: %s" % (f, g, ex))
                continue
            n_inst += len(ins)
            for pc in G.pieces:
                mine = [i for i in ins if i.piece is pc]
                if len(mine) != sum(n for _, n, _ in pc.cuts):
                    bad_count.append("%s/%s" % (g, pc.name))
                half = abs(_area(pc.seam))
                sense = np.sign(_area(pc.seam))
                for i in mine:
                    if np.sign(_area(i.outline)) != sense:
                        bad_sense.append(i.id)
                    if i.whole:
                        n_whole += 1
                        if abs(i.area - 2 * half) > 0.001 * 2 * half:
                            bad_area.append("%s/%s %.1f%%" % (g, pc.name, 100 * (i.area / (2 * half) - 1)))
                        names = {e for e, h in i.edges}
                        if any(abs(i.edge_len(e, "a") - i.edge_len(e, "b")) > 0.01 for e in names):
                            bad_twin.append("%s/%s" % (g, pc.name))
                        if not _simple(i.outline):
                            bad_simple.append("%s/%s" % (g, pc.name))
                    elif abs(i.area - half) > 1e-6 * half:
                        bad_area.append("%s/%s (%s)" % (g, pc.name, i.id))
                for fabric, n, how in pc.cuts:
                    if how in ("pair", "two"):
                        got = [i.mirrored for i in mine if i.fabric == fabric]
                        if got.count(True) != n // 2 or got.count(False) != n - n // 2:
                            bad_pairs.append("%s/%s" % (g, pc.name))
                    if how == "pair":
                        drafted = next(i for i in mine if i.fabric == fabric and not i.mirrored)
                        mir = next((i for i in mine if i.fabric == fabric and i.mirrored), None)
                        if mir is not None and any(abs(drafted.edge_len(e) - mir.edge_len(e)) > 1e-6
                                                   for e in pc.edge_names()):
                            bad_twin.append("%s/%s mirror" % (g, pc.name))
    check(not errors, "every garment's pieces can be cut as instances (3 sample files)%s" % (
        ": " + "; ".join(errors[:3]) if errors else ""))
    check(not bad_count, "every piece gives as many instances as its label says to cut: %d instances%s" % (
        n_inst, "; wrong for %s" % bad_count[:4] if bad_count else ""))
    check(not bad_area and not bad_simple and n_whole > 100,
          "%d pieces cut on the fold are unfolded whole: twice the half's area (within 0.1%%), not crossing "
          "themselves%s" % (n_whole, "; " + ", ".join((bad_area + bad_simple)[:4]) if bad_area or bad_simple else ""))
    check(not bad_twin, "every edge of a whole piece has its twin on the other half, and every mirrored copy its "
          "drafted copy's edges, the same length%s" % ("; not %s" % bad_twin[:4] if bad_twin else ""))
    check(not bad_pairs and not bad_sense, "pairs and twos cut from doubled fabric: half the copies mirrored, all "
          "turning the drafted way%s" % ("; wrong for %s" % (bad_pairs + bad_sense)[:4] if bad_pairs or bad_sense else ""))
    # ---- 3D-3: the seam graph over every garment and the three sample files
    g_probs, g_n_seams, g_n_inst = [], 0, 0
    g_bad_comps = []
    refl = [0, 0]
    unmatched_all = []
    free_by = {}
    for f in ("measurements", "womens_sample", "mens_sample"):
        raw, m = W.load_measurements(os.path.join(PROJECT, "models", f + ".json"))
        for gname in BUILDERS:
            G = W.build_garment(gname, raw, m)
            g = seam_graph(G)
            g_n_inst += len(g.instances)
            g_n_seams += len(g.seams)
            for pr in seam_graph_problems(G, g):
                g_probs.append("%s %s: %s" % (f, gname, pr))
            exp_c = 2 if G.key == "pajamas" else 1
            comps = _shell_components(g)
            bad_c = len(comps) != exp_c
            if G.key == "pajamas" and not bad_c:
                is_pants = [all(inst_id.startswith(("Y7", "Y8")) for inst_id in c) for c in comps]
                bad_c = sorted(is_pants) != [False, True]
            if bad_c:
                g_bad_comps.append("%s %s: %d shell pieces" % (f, gname, len(comps)))
            ma, to, un = check_reflection(G, g)
            refl[0] += ma
            refl[1] += to
            unmatched_all += un
            if f == "measurements":
                by = {}
                for r in g.runs:
                    if r.kind == "outline" and r.role == "free":
                        by.setdefault((r.inst.piece.name, r.name), set()).add(r.inst.id)
                free_by[gname] = ", ".join("%s.%s" % (k[0], k[1]) for k in sorted(by))
    check(not g_probs, "3D-3 seam graph for all 23 garments x 3 sample files (%d instances, %d seams): every edge run "
          "has a role, no seam is twisted or misses a matched notch, no length disagrees; what is side by side on a "
          "collar is side by side on the neckline; sleeve tops and collar notches sit on the shoulder seams%s" % (
              g_n_inst, g_n_seams, "; " + " | ".join(g_probs[:3]) if g_probs else ""))
    # the checks see the faults they are for: the jacket sewn wrongly on purpose
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    G = W.build_garment("jacket", raw, m)

    def spoil(edge, how):
        g = seam_graph(G)
        for s_ in [s_ for s_ in g.seams if edge in (s_.sides[0].run.name, s_.sides[1].run.name)
                   and "FRONT" in (s_.sides[0].run.inst.piece.name, s_.sides[1].run.inst.piece.name)]:
            how(g, s_)
        return " | ".join(seam_graph_problems(G, g))

    def part(g, s_):                              # the facing on two thirds of the front's neckline
        k = [sd.run.inst.piece.name for sd in s_.sides].index("FRONT")
        if s_.sides[1 - k].run.inst.piece.name == "FRONT FACING":
            sd = s_.sides[k]
            s_.sides[k] = SeamSide(sd.run, sd.a, sd.a + 0.64 * (sd.b - sd.a))
            s_.points = [(0.0, 0.0), s_.lengths()]
            s_.stretch = True

    def turn_collar(g, s_):
        if "COLLAR" in (s_.sides[0].run.inst.piece.name, s_.sides[1].run.inst.piece.name):
            g._turn(s_)
    turned = spoil("neck", turn_collar)
    upside = spoil("cap", lambda g, s_: g._turn(s_))
    short = spoil("neck", part)
    check(not seam_graph_problems(G) and "do not meet" in turned and "notch D" in upside and "sewn to" in short,
          "a collar sewn end for end, a sleeve set in upside down and a facing sewn to part of its neckline are each "
          "reported (%s)" % "; ".join(t.split(" | ")[0] for t in (turned, upside, short)))
    # no sleeves: each armhole's band is sewn on by both its long edges (it is folded), and to nothing else
    raw_, m_ = W.load_measurements(os.path.join(PROJECT, "models", "mens_sample.json"))
    Gb = W.build_garment("tee", dict(raw_, design={"tee": {"options": {"sleeves": "none"}}}), m_)
    gb, on = seam_graph(Gb), {}
    for s_ in gb.seams:
        for x, y in (s_.sides, s_.sides[::-1]):
            if x.run.name == "long edge" and x.run.inst.piece.name == "ARMHOLE BAND":
                on.setdefault((x.run.inst.id, x.run.idx), []).append((y.run.inst.piece.name, y.run.name))
    check(not seam_graph_problems(Gb, gb) and len(on) == 4 and all(sorted(v) == [("BACK", "armhole"), ("FRONT", "armhole")] for v in on.values()),
          "a T-shirt without sleeves: both long edges of both armhole bands on front and back (%d edges)" % len(on))
    composite = ("dart legs", " - back", "top vs under", "yoke seam: back", "collar size", "facing = front",
                 "2-pc", "cap total", "side seam front vs back", "cap vs armhole", "yoke + back")
    stray = [lab for lab in unmatched_all if not any(k in lab for k in composite)]
    # front and back notch of a two-piece sleeve lie about opposite each other: only the top notch tells the ways round apart
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "mens_sample.json"))
    wrong = []
    for d1, d2 in (([20.0, -18.0], [4.0, -14.0]), ([24.0, -20.0], [4.0, -14.0]), ([20.0, -18.0], [0.0, -20.0])):
        import design
        from drafting import plen, point_at
        G0 = W.build_garment("sport_coat", raw, m)
        cap, hole = (max(next(p for p in G0.pieces if p.name == n).edge_runs(e), key=plen) for n, e in (("UNDER SLEEVE", "cap"), ("FRONT", "armhole")))
        r = dict(raw)
        design.store(r, "sport_coat", {}, [
            {"piece": "UNDER SLEEVE", "at": [float(v) for v in point_at(cap, 0.28 * plen(cap))], "d": d1, "r": 40.0, "move": "fit"},
            {"piece": "FRONT", "at": [float(v) for v in point_at(hole, 0.42 * plen(hole))], "d": d2, "r": 250.0, "move": "line"}])
        for s in seam_graph(W.build_garment("sport_coat", r, m)).seams:
            two = {x.run.inst.piece.name for x in s.sides}
            if two == {"TOP SLEEVE", "SIDE PANEL"} or two == {"TOP SLEEVE LINING", "SIDE PANEL LINING"}:
                wrong.append((d1, d2, repr(s)))
    check(not wrong, "a sport coat with a steep pull at the under sleeve: the top sleeve is still sewn to front and back, not to the side panel %s" % wrong[:2])
    check(refl[1] > 0 and not stray,
          "the garments' own seam-length checks are carried by the seam graph: %d of %d measured seam checks agree "
          "with a run or seam length (the rest measure darts, differences or chains)%s" % (
              refl[0], refl[1], "; not carried: %s" % stray[:3] if stray else ""))
    check(not g_bad_comps, "shell instances form one connected garment (the pyjama set: top and trousers as two)%s" % (
        "; " + "; ".join(g_bad_comps[:3]) if g_bad_comps else ""))
    # a fold the builder drew wrongly is refused, not unfolded into nonsense
    import drafting
    sq = drafting.Piece("T", "TEST", [(0, 0), (50, 0), (50, 80), (0, 80)], [10, 10, 10, 0], [("self", 1, "fold")],
                        edges=["top", "side", "hem", "cf"], fold=[(np.array([0.0, 80.0]), np.array([0.0, 0.0]))])
    sq.id = "T1"
    o, e, _ = unfold(sq)
    bad = drafting.Piece("T", "BAD", [(0, 0), (50, 0), (50, 80), (-5, 80)], [10, 10, 10, 0], [("self", 1, "fold")],
                         edges=["top", "side", "hem", "cf"], fold=[(np.array([0.0, 80.0]), np.array([0.0, 0.0]))])
    bad.id = "T2"
    try:
        unfold(bad)
        refused = False
    except ValueError:
        refused = True
    check(abs(abs(_area(o)) - 8000) < 1e-6 and [x for x, _ in e].count("side") == 2 and "cf" not in [x for x, _ in e]
          and refused, "a 50 x 80 half on the fold unfolds to 100 x 80 with a side on each half and no fold edge; "
          "a half that crosses its fold is refused")
    for gname in BUILDERS:
        print("  free edges %-13s %s" % (gname, free_by.get(gname) or "(none)"))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    import wardrobe as W
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--only", nargs="+", help="garments to list")
    ap.add_argument("--measurements", default=W.default_measurements())
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    from garments import BUILDERS
    raw, m = W.load_measurements(a.measurements)
    print("Measurements: %s" % a.measurements)
    for g in a.only or list(BUILDERS):
        G = W.build_garment(g, raw, m)
        ins = instances(G)
        print("%s: %d pieces of fabric" % (G.title, len(ins)))
        for i in ins:
            print("   ", i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
