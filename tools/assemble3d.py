#!/usr/bin/env python3
"""
assemble3d.py - the garment as it is cut, for the 3D fit preview (IMPROVEMENTS_3D.md, phase 1).

3D-2, instances: one object per piece of fabric actually cut. A pattern piece is drafted
once, often as half of itself, and its label says how many to cut and how; an instance is one
of those pieces of cloth:

    fold            one whole piece per copy, the half mirrored across its fold line and joined
                    to it there; its edges are named twice, half "a" (as drafted) and "b"
    pair, two       cut from doubled fabric (wardrobe.layout_fabric lays both out that way): half
                    the copies as drafted, half mirrored (for a "two" piece the mirror is the
                    same shape, its other face up)
    single, bias    cut from one layer, print side up: every copy as drafted

Each fabric is a layer: lining, interfacing and pocketing are their own; self, rib, felt and
corduroy are the shell. Instances carry the stitching line (3D sews stitching lines, not cut
lines), the name of every segment, the notches, the grain direction and the area.

    python tools\\assemble3d.py --selftest
    python tools\\assemble3d.py --only skirt          (list the skirt's instances)
"""
import argparse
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
            elif how in ("pair", "two"):
                mirrored = _mirror_free(*base)
                for k in range(count):
                    m_ = k % 2 == 1
                    o, e, nt, gg = mirrored if m_ else base
                    out.append(Instance(pc, fabric, k // 2 + 1, m_, False, o, e, nt, gg))
            else:                                                  # single, bias
                out += [Instance(pc, fabric, k + 1, False, False, base[0], base[1], base[2], g)
                        for k in range(count)]
    return out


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
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--only", nargs="+", help="garments to list")
    ap.add_argument("--measurements", default=os.path.join(PROJECT, "models", "measurements.json"))
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    import wardrobe as W
    from garments import BUILDERS
    raw, m = W.load_measurements(a.measurements)
    for g in a.only or list(BUILDERS):
        G = W.build_garment(g, raw, m)
        ins = instances(G)
        print("%s: %d pieces of fabric" % (G.title, len(ins)))
        for i in ins:
            print("   ", i)
    return 0


if __name__ == "__main__":
    sys.exit(main())
