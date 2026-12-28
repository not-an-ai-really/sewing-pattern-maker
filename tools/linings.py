#!/usr/bin/env python3
"""
linings.py - linings for the garments that are drafted without one (IMPROVEMENTS.md, 48).

A lining piece is taken from the finished outline of the piece it lies behind, in the same coordinates: what is sewn alike
stays the very same line (so seams that fit the shell fit the lining, and design.py moves both when one is pulled), and only
what differs is changed here: cut to a facing, a hem higher up, a pocket's corner filled in, a pleat at the centre back.
Which lining a garment has is its option "lining" (design.OPTIONS); the builders write the steps.

    faced       jackets, work coats, vest: cut to the front and back neck facings
    dressed     dress, blouse: cut to the neck facings, darted as the shell, hanging free at the hem
    hung        skirt, pull-on trousers: caught in the elastic's casing
    trousers    fly-front trousers: the pocket's corner filled in, to the hem or to below the knee
    shirt       shirts: its front edge under the button band, its shoulders in the yoke or the shoulder seam
    turned      pajama top: cut to a front facing that is grown on to the front
    doubled     T-shirt, sweatshirt, hoodie: the same pieces again, sewn as one with the shell or as an inner garment
    like        everything that is as its shell but for the hem: sleeves, the back of a shirt

    python tools\\linings.py --selftest
"""
import math
import os
import sys
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

from drafting import P, Piece, curved_end, depths, plen, signed_area

SEAM = 15.0           # mm: the allowance of a lining's seam to a facing, on both
PLEAT = 10.0          # mm more on either side of the centre back: a lining needs room to give when the arms reach forward
FREE = 20.0           # mm: a hem that hangs free is turned up 10 mm twice
NARROW = 10.0         # mm: a shirt's, on its curve, 5 mm twice
CLOTH = "lining"      # the fabric all of them are cut from
WIDE = 1400           # mm: its usable width


def edge_of(pc, name):
    """The one run of an edge, as points."""
    runs = pc.edge_runs(name)
    assert len(runs) == 1, "%s has %d runs of %s" % (pc.name, len(runs), name)
    return [np.array(p, float) for p in runs[0]]


def _trim(pts, edges, s):
    """A line of points without its first s mm, and the names of what is left of its parts."""
    for i, e in enumerate(edges):
        L = math.hypot(*(pts[i + 1] - pts[i]))
        if s < L - 0.05:
            return [pts[i] + (pts[i + 1] - pts[i]) * (s / L)] + pts[i + 1:], edges[i:]
        s -= L
    raise ValueError("nothing is left of that edge")


class Shape:
    """The outline of a piece on its way to becoming its lining's. edges[i]: the name of the line from pts[i] to pts[i + 1]."""

    def __init__(self, pc):
        self.pc = pc
        self.pts = [np.array(p, float) for p in pc.seam]
        self.edges = list(pc.edges)

    def foot(self, p):
        """(the line p is nearest to, the place on it, how far away that is)"""
        S = np.asarray(self.pts)
        ab = np.roll(S, -1, axis=0) - S
        t = np.clip(((np.asarray(p, float) - S) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
        q = S + ab * t[:, None]
        d = np.hypot(*(q - p).T)
        i = int(np.argmin(d))
        return i, q[i], float(d[i])

    def at(self, p):
        """The number of the outline's point at p; put in where there is none."""
        i, q, d = self.foot(p)
        assert d < 1.0, "%s: %s is %.1f mm off its outline" % (self.pc.name, np.round(p, 1), d)
        for j in (i, (i + 1) % len(self.pts)):
            if math.hypot(*(self.pts[j] - q)) < 0.05:
                return j
        self.pts.insert(i + 1, q)
        self.edges.insert(i + 1, self.edges[i])
        return i + 1

    def first(self, edge):
        """The list turned so that `edge` begins it; how many lines that edge has."""
        n = len(self.edges)
        i = next(i for i in range(n) if self.edges[i] == edge and self.edges[i - 1] != edge)
        self.pts, self.edges = self.pts[i:] + self.pts[:i], self.edges[i:] + self.edges[:i]
        return next(i for i in range(1, n) if self.edges[i] != edge)

    def cut(self, path, edge, drop):
        """Cut along `path`, from one place on the outline to another: the side with the edge `drop` goes, the path stays as
        the edge `edge`."""
        path = [np.array(p, float) for p in path]
        self.at(path[0])
        j = self.at(path[-1])
        i = self.at(path[0])
        self.pts, self.edges = self.pts[i:] + self.pts[:i], self.edges[i:] + self.edges[:i]
        j = (j - i) % len(self.pts)
        if drop in self.edges[:j]:                       # what lies between the two goes
            keep, names = self.pts[j:], self.edges[j:]
            path[0], path[-1] = self.pts[0], self.pts[j]
        else:
            assert drop in self.edges[j:], "%s has no %s to cut off" % (self.pc.name, drop)
            keep, names = self.pts[:j], self.edges[:j]
            path[0], path[-1] = self.pts[0], self.pts[j]
            path = path[::-1]
        self.pts = path[:-1] + keep
        self.edges = [edge] * (len(path) - 1) + names
        return self

    def lift(self, edge, by, but=None):
        """The edge moved into the piece: its two ends go `by` mm along the lines beside it (but: {such a line's name: another
        amount}), what lies between them goes along."""
        n = self.first(edge)
        run, line, names = self.pts[:n + 1], self.pts[n:] + [self.pts[0]], self.edges[n:]
        a, b = (float((but or {}).get(e, by)) for e in (names[-1], names[0]))
        line, names = _trim(line, names, b)
        line, names = (x[::-1] for x in _trim(line[::-1], names[::-1], a))
        c = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(np.asarray(run), axis=0).T))])
        c = (c / c[-1])[:, None]
        new = np.asarray(run) + (1 - c) * (line[-1] - run[0]) + c * (line[0] - run[-1])
        self.pts = [p for p in new[:-1]] + line[:-1]
        self.edges = [edge] * n + names
        return self

    def pleat(self, w, fold):
        """w mm more beyond the fold: the lines that meet it go on straight across."""
        n = self.first(fold)
        a, b = self.pts[0], self.pts[n]
        u = (b - a) / math.hypot(*(b - a))
        out = np.array([u[1], -u[0]]) * (1.0 if signed_area(self.pts) > 0 else -1.0) * w
        self.pts = [a + out, b + out] + self.pts[n:] + [a]
        self.edges = [fold, self.edges[n]] + self.edges[n:] + [self.edges[-1]]
        return self

    def fill(self, edge, parts):
        """Other lines in place of an edge: [(points, name)], from where it began to where it ended."""
        n = self.first(edge)
        pts, names = [], []
        for line, name in parts:
            pts += [np.array(p, float) for p in line[:-1]]
            names += [name] * (len(line) - 1)
        self.pts, self.edges = pts + self.pts[n:], names + self.edges[n:]
        return self

    def tidy(self):
        """Points on top of each other made one."""
        i = 0
        while i < len(self.pts):
            if math.hypot(*(self.pts[(i + 1) % len(self.pts)] - self.pts[i])) < 0.05:
                j = (i + 1) % len(self.pts)
                self.pts.pop(j)
                self.edges.pop(i)
            else:
                i += 1

    def piece(self, G, name, cuts, sa=None, fold=None, info=(), skip=(), twins=None, reach=None):
        """The lining piece, added to the garment. cuts: (how many, how); sa: {edge: allowance}, the shell's own for the others;
        skip: letters of notches it does not need; twins: the pieces it lies behind, when it is not the one alone; reach: how
        far one of its edges may lie from the shell's edge of that name (design.LINING_REACH)."""
        self.tidy()
        shell, own = self.pc, {}
        for e, s in zip(shell.edges, shell.sa):
            own[e] = max(float(s), own.get(e, 0.0))
        own.update(sa or {})
        ends = None
        if fold:
            n = self.first(fold)
            ends = [(self.pts[0].copy(), self.pts[n].copy())]
            own[fold] = 0.0
        pc = G.add(Piece(shell.garment, name, self.pts, [own[e] for e in self.edges], [(CLOTH,) + tuple(cuts)],
                         edges=self.edges, fold=ends, info=list(info)))
        pc.behind = shell.name
        pc.twins = list(twins or [shell.name])
        pc.above = _above(pc, shell)
        if reach:
            pc.reach = float(reach)
        for p, letter, double in shell.notches:
            i, _, d = self.foot(p)
            if d < 0.6 and letter not in skip and self.edges[i] in _touching(shell, p):
                pc.notch(p, letter, double)
        for pts, style in shell.lines:
            if style == "dart" and all(self.foot(p)[2] < 0.6 for p in (pts[0], pts[-1])):
                pc.lines.append(([np.array(p, float) for p in pts], style))
                near = min((t for t in shell.texts if "DART" in t[1]), key=lambda t: math.hypot(*(t[0] - pts[1])), default=None)
                if near is not None:
                    pc.texts.append(near)
        pc.label_at = _roomy(pc, shell.label_at)
        x = pc.label_at[0] + (90.0 if depths(pc.seam, [pc.label_at + P(90, 0)])[0] > depths(pc.seam, [pc.label_at - P(90, 0)])[0] else -90.0)
        lo, hi = pc.bbox[2], pc.bbox[3]
        pc.grain = (P(x, lo + 0.25 * (hi - lo)), P(x, lo + 0.7 * (hi - lo)))
        return pc


def _above(pc, shell):
    """How far above the hem of the piece it lies behind a lining's hem is, where that is least; None without a hem."""
    if "hem" not in pc.edges or "hem" not in shell.edges:
        return None
    a, b = (np.asarray(sorted((float(p[0]), float(p[1])) for i in range(len(q.seam)) if q.edges[i] == "hem"
                              for p in (q.seam[i], q.seam[(i + 1) % len(q.seam)]))) for q in (pc, shell))
    return float((np.interp(a[:, 0], b[:, 0], b[:, 1]) - a[:, 1]).min())


def _touching(pc, p):
    """The names of the edges a place on the outline belongs to."""
    n = len(pc.seam)
    out = set()
    for i in range(n):
        a, b = np.asarray(pc.seam[i], float), np.asarray(pc.seam[(i + 1) % n], float)
        t = max(0.0, min(1.0, float((p - a) @ (b - a)) / max(float((b - a) @ (b - a)), 1e-12)))
        if math.hypot(*(a + (b - a) * t - p)) < 0.6:
            out.add(pc.edges[i])
    return out


def _roomy(pc, near):
    """A place for the label well inside the piece, not far from where the shell has its own."""
    lo, hi = np.min(pc.seam, axis=0), np.max(pc.seam, axis=0)
    X, Y = np.meshgrid(np.arange(lo[0] + 20, hi[0] - 10, 20.0), np.arange(lo[1] + 20, hi[1] - 10, 20.0))
    Q = np.c_[X.ravel(), Y.ravel()]
    if not len(Q):
        return P(*((lo + hi) / 2))
    near = np.asarray((lo + hi) / 2 if near is None else near, float)
    score = np.minimum(depths(pc.seam, Q), 110.0) - 0.12 * np.hypot(*(Q - near).T)
    return P(*Q[int(np.argmax(score))])


def join(facing, edge, sa=SEAM):
    """The free edge of a facing gets an allowance: the lining is sewn to it."""
    facing.sa = [sa if e == edge else s for e, s in zip(facing.edges, facing.sa)]
    facing.info = [t for t in facing.info if "edge:" not in t] + ["%s: sewn to the lining, %.0f mm" % (edge, sa)]
    facing.refresh()


def hem_line(pc, words="HEM LINE"):
    """Where the lining's own hem is folded."""
    run = edge_of(pc, "hem")
    pc.lines.append((run, "fold"))
    lo = min(run, key=lambda p: p[0])
    pc.texts.append((P(lo[0] + 30, max(p[1] for p in run) - 8), words, 12, 0))


def like(G, shell, up=0.0, sa=None, but=None, name=None, fold=None, free=False, marks=False, **kw):
    """The lining of a piece it is like but for the hem, `up` mm higher. free: that hem is turned up by itself and hangs
    free. marks: with everything drawn on the shell (a sleeve: its lines, a cuff's pleats and slit)."""
    s = Shape(shell)
    if up:
        s.lift("hem", up, but)
    how = next((n, h) for f, n, h in shell.cuts if h in ("pair", "fold"))
    own = {"hem": FREE} if free else {}
    own.update(sa or {})
    pc = s.piece(G, name or shell.name + " LINING", how, own, fold=fold, **kw)
    if marks:
        pc.lines = [([np.array(p, float) for p in pts], st) for pts, st in shell.lines]
        pc.texts, pc.info = list(shell.texts), list(shell.info)
        pc.grain, pc.label_at = shell.grain, shell.label_at
    elif free:
        hem_line(pc)
    return pc


# ------------------------------------------------------------------ jackets and vests: cut to the facings

def faced(G, words, bk, fr, ff, nf, sl=None, up=0.0, tol=4.0):
    """The lining of a garment with a front facing and a back neck facing: BACK LINING on the fold with a pleat, FRONT LINING,
    and with the sleeve `sl` SLEEVE LINING. Hems get 15 mm at the garment's own hem line (`up` mm above it), for the seam to
    the edge of the garment's hem. -> what was drafted (bk, fr, sl or None)."""
    join(ff, "inner")
    join(nf, "inner")
    s = Shape(bk).cut(edge_of(nf, "inner"), "facing seam", "neck").pleat(PLEAT, "cb")
    if up:
        s.lift("hem", up)
    lbk = s.piece(G, "BACK LINING", (1, "fold"), {"hem": SEAM, "facing seam": SEAM}, fold="cb", twins=["BACK", "BACK NECK FACING"],
                  info=["CB pleat: fold on the dashed line, baste it at the top and tack it at the waist and hem"])
    seam = edge_of(lbk, "facing seam")
    lbk.lines.append(([P(0, max(p[1] for p in seam)), P(0, max(p[1] for p in edge_of(lbk, "hem")))], "fold"))
    s = Shape(fr).cut(edge_of(ff, "inner"), "facing seam", "neck")
    if up:
        s.lift("hem", up, {"facing seam": 0.0})
    lfr = s.piece(G, "FRONT LINING", (2, "pair"), {"hem": SEAM, "facing seam": SEAM}, twins=["FRONT", "FRONT FACING"])
    lsl = like(G, sl, sa={"hem": SEAM}, marks=True) if sl is not None else None
    G.check("%s lining: front vs the facing it is sewn to" % words, lfr.edge_len("facing seam"), ff.edge_len("inner"), 1)
    G.check("%s lining: back, its pleat folded, vs the neck facing" % words, lbk.edge_len("facing seam") - PLEAT, nf.edge_len("inner"), 1)
    G.check("%s lining: side seam back vs front" % words, lbk.edge_len("side"), lfr.edge_len("side"), tol)
    G.check("%s lining and facing: shoulder back vs front" % words, lbk.edge_len("shoulder") + nf.edge_len("shoulder"),
            lfr.edge_len("shoulder") + ff.edge_len("shoulder"), 1)
    if lsl is not None:
        G.check("%s lining: sleeve cap vs armhole, as the sleeve" % words, lsl.edge_len("cap") - lfr.edge_len("armhole") - lbk.edge_len("armhole"),
                sl.edge_len("cap") - fr.edge_len("armhole") - bk.edge_len("armhole"), 1)
    G.seam3d(lbk, "facing seam", nf, "inner", mode="stretch")         # (longer by the pleat)
    return SimpleNamespace(bk=lbk, fr=lfr, sl=lsl)


GAP = "leave 250 mm open in the middle of one lining sleeve's underarm seam"


def shoulder_lines(L, ff, nf):
    """The step "Shoulders" of a lined garment, after the garment's own."""
    return ["Lining: fold the pleat at the CB of %s on its dashed line and baste it across the top. Sew that top edge to the lower edge "
            "of %s, right sides together, 15 mm. Sew the facing seam of each %s to the inner edge of a %s, from the shoulder down to "
            "50 mm above the hem line. Clip the curves and press toward the lining." % (L.bk.ref, nf.ref, L.fr.ref, ff.ref),
            "Then sew the shoulders of that unit, facing and lining in one seam, 15 mm; press open."]


def shoulder_sew(L, ff, nf):
    return [[(L.bk, "facing seam"), (nf, "inner")], [(L.fr, "facing seam"), (ff, "inner")], [(ff, "shoulder"), (nf, "shoulder")],
            [(L.fr, "shoulder"), (L.bk, "shoulder")]]


def side_lines(L):
    """The lining's part of the step in which the sleeves are set in and the sides sewn."""
    if L.sl is None:
        return ["Lining: sew %s to %s at the sides, 15 mm, press open. Its armholes stay open for now." % (L.fr.ref, L.bk.ref)]
    return ["Lining: set each %s into the lining's armholes the same way, then sew its sides and underarms in one seam, but %s: "
            "you finish the inside through that gap." % (L.sl.ref, GAP)]


def cap_sew(L):
    mid = [(L.yoke, "armhole")] if getattr(L, "yoke", None) is not None else []
    return [] if L.sl is None else [[(L.sl, "cap"), (L.fr, "armhole")] + mid + [(L.bk, "armhole")]]


def side_sew(L):
    return [[(L.fr, "side"), (L.bk, "side")]] + ([] if L.sl is None else [[(L.sl, "underarm front"), (L.sl, "underarm back")]])


def armhole_line(L):
    """A lining without sleeves: how its armholes are closed."""
    return ("Lining armholes: press the edge under 15 mm, clipping the curve, and fell it by hand over the armhole seam, shoulders and "
            "side seams matching.")


def armhole_sew(L, fr, bk):
    return [[(L.fr, "armhole"), (fr, "armhole")], [(L.bk, "armhole"), (bk, "armhole")]]


def armhole_end(L):
    """What is done with a set-in sleeve's allowance (dress, blouse, shirt)."""
    return "" if not L else " Trim it to 10 mm." if L.sl else " Trim it to 10 mm, finish it, and press it toward the body, where the lining will cover it."


def hem_lines(L, what, seam=15):
    """The hems of a lined garment, once they are pressed up."""
    through = "Through an open armhole of the lining" if L.sl is None else "Through the gap in the lining sleeve"
    return [("%s pin the lining's hem to the raw edge of the %s's hem allowance, right sides together, and sew at %.0f mm from facing to "
             "facing. There is more lining than it needs to reach that seam: what is over drops as a soft fold above the hem." % (through, what, seam)) +
            ("" if L.sl is None else " Sew each lining sleeve to its sleeve's hem allowance the same way, underarm seams together, "
                                     "nothing twisted."),
            "Catch the hem allowance to the side seams with a few hand stitches so that it stays up. Close the last 50 mm of the "
            "facing seams%s by hand." % ("" if L.sl is None else " and the gap"),
            armhole_line(L) if L.sl is None else None]


def hem_sew(L, bk, fr, ff, sl):
    out = [[(fr, "hem"), (ff, "hem"), (L.fr, "hem")], [(bk, "hem"), (L.bk, "hem")]]
    return out + (armhole_sew(L, fr, bk) if L.sl is None else [[(sl, "hem"), (L.sl, "hem")]])


def prep(G, m=None, thick="the relaxed fit"):
    """What to know before cutting, for a lined garment."""
    G.prep = list(G.prep) + [
        "Wash the lining fabric the way you will wash the garment before you cut it. What it covers inside needs no finish: press "
        "those seams open.",
        "The pattern allows for a thin lining. A quilted, fleece or blanket lining takes up 20 to 40 mm round the body: choose %s "
        "for one." % thick]


# ------------------------------------------------------------------ dress and blouse: cut to the neck facings, free at the hem

def dressed(G, words, bk, fr, bf, ff, sl=None, up=25.0, skirt=None):
    """The lining of a dress or blouse: BACK LINING and FRONT LINING from the outer edges of the neck facings down, darted and
    shaped as the shell, their hem `up` mm above its hem; with the sleeve `sl` a SLEEVE LINING. skirt: (its back, its front), sewn on at
    the waist, where the lining of the bodice then ends: they get a lining of their own. -> (bk, fr, sl or None, sb, sf or None)"""
    out = []
    for shell, facing, fold in ((bk, bf, "cb"), (fr, ff, "cf")):
        join(facing, "outer edge")
        s = Shape(shell).cut(edge_of(facing, "outer edge"), "facing seam", "neck")
        if not skirt:
            s.lift("hem", up)
        how = next((n, h) for f, n, h in shell.cuts if h in ("pair", "fold"))
        pc = s.piece(G, shell.name + " LINING", how, dict({} if skirt else {"hem": FREE}, **{"facing seam": SEAM}),
                     fold=fold if how[1] == "fold" else None, twins=[shell.name, facing.name])
        if not skirt:
            hem_line(pc)
        out.append(pc)
        G.check("%s lining: %s vs the facing it is sewn to" % (words, shell.name.lower()), pc.edge_len("facing seam"), facing.edge_len("outer edge"), 1)
        G.check("%s lining and facing: %s shoulder as the shell's" % (words, shell.name.lower()), pc.edge_len("shoulder") + facing.edge_len("shoulder"),
                shell.edge_len("shoulder"), 0.5)
    lbk, lfr = out
    G.check("%s lining: side seam back vs front (dart closed)" % words, lbk.edge_len("side"), lfr.edge_len("side"), 3)
    lsl = like(G, sl, sa={"hem": 10.0}, marks=True) if sl is not None else None
    if lsl is not None:
        G.check("%s lining: sleeve cap vs armhole, as the sleeve" % words, lsl.edge_len("cap") - lfr.edge_len("armhole") - lbk.edge_len("armhole"),
                sl.edge_len("cap") - fr.edge_len("armhole") - bk.edge_len("armhole"), 1)
    under = [None, None]
    for i, (shell, top, on) in enumerate(((skirt[0], lbk, bk), (skirt[1], lfr, fr)) if skirt else ()):
        under[i] = pc = like(G, shell, up=up, free=True, fold="cf" if shell.fold else None)
        pc.ring, pc.info = shell.ring, list(shell.info) + list(pc.info)
        G.seam3d(top, "waist", pc, "waist", mode="stretch")
        G.check("%s lining: %s's waist as the shell's" % (words, shell.name.lower()), pc.edge_len("waist"), shell.edge_len("waist"), 0.5)
        G.check("%s lining: %s bodice's waist as the shell's" % (words, on.name.lower()), top.edge_len("waist"), on.edge_len("waist"), 0.5)
    if skirt:
        G.check("%s lining: skirt side seam back vs front" % words, under[0].edge_len("side"), under[1].edge_len("side"), 1)
    return SimpleNamespace(bk=lbk, fr=lfr, sl=lsl, sb=under[0], sf=under[1])


def dart_line(L):
    return "Sew the darts of %s the same way, but press them up: the two then do not lie on each other." % L.fr.ref


def facing_lines(L, ff, bf):
    """The step in which the neck facings are joined, for a lined dress or blouse."""
    return ["Lining: sew the top edge of %s to the outer edge of %s and that of %s to %s, right sides together, 15 mm. Clip the curves, "
            "press toward the lining. Then sew the shoulders of that unit, facing and lining in one seam, 15 mm; press open." % (
                L.fr.ref, ff.ref, "each " + L.bk.ref if not L.bk.fold else L.bk.ref, "its " + bf.ref if not L.bk.fold else bf.ref)]


def facing_sew(L, ff, bf):
    return [[(L.fr, "facing seam"), (ff, "outer edge")], [(L.bk, "facing seam"), (bf, "outer edge")], [(ff, "shoulder"), (bf, "shoulder")],
            [(L.fr, "shoulder"), (L.bk, "shoulder")]]


def end_line(L, end, hem=25):
    """How a lining sleeve is closed at its end. end: what garments.sleeve_with_end says of the cuff or band (None: a hem)."""
    if end is None:
        curved = curved_end(L.sl)
        return ((curved + " " if curved else "") + "Sleeves: press the sleeve's hem up %.0f mm and leave its raw edge as it is. Reach in from below, between garment and lining, and "
                "sew the lining sleeve's edge to that raw edge, right sides together, at 10 mm, underarm seams together, nothing twisted. There "
                "is more lining than it needs to reach that seam: what is over drops as a soft fold above the hem." % hem)
    slip = "Pull each lining sleeve down inside its sleeve, wrong sides together, underarm seams matching"
    if end["kind"] == "long_cuff":
        return (slip + ". Pleat its end as the sleeve's, cut its PLACKET SLIT too, press the slit's edges under 5 mm and fell them to the back of the "
                "binding. Baste the ends together at 8 mm: the cuff takes both.")
    return slip + ", and baste the ends together at 8 mm: the band takes both."


def lining_step(G, L, bk, fr, end, first=(), hem=25, title="Lining", sew=(), bare=False):
    """The step in which the lining of a dress, blouse or shirt is closed at the sides and sleeves, once the shell's are. bare: a garment
    without sleeves, whose armholes are bound with the lining in them (garments.armhole_tape_step)."""
    if L.sl is None:
        body = ["Sew the lining's sides, %s to %s, 15 mm%s; press open." % (L.fr.ref, L.bk.ref, "" if "dart mouth" not in L.fr.edges else ", the darts pressed up"),
                None if bare else armhole_line(L)]
        sews = side_sew(L) + ([] if bare else armhole_sew(L, fr, bk))
    else:
        body = ["Set each %s into the lining's armholes%s as you set the sleeves: D to the shoulder seam, B front, C back, 15 mm. Sew its "
                "sides and underarms in one seam; press open." % (
                    L.sl.ref, ", the INNER yoke's edge with them," if getattr(L, "yoke", None) is not None else ""), end_line(L, end, hem)]
        sews = cap_sew(L) + side_sew(L)
    G.step(title, list(first) + body, sew=list(sew) + sews)


def free_hem_line(what, up):
    return "Lining: turn its hem up 10 mm twice and stitch. It hangs free, %.0f mm above the %s's." % (up, what)


# ------------------------------------------------------------------ skirt and pull-on trousers: caught in the casing

def hung(G, shell, up, top, stitch=38.0, reach=95.0, free=True):
    """The lining of a piece with a grown-on casing: its top edge lies on the CASING STITCH LINE (`top` mm of casing are cut on
    above the fold line, the stitching is `stitch` below it), 10 mm of allowance reach into the casing; its hem ends `up` mm
    above the shell's."""
    s = Shape(shell).lift("waist", top + stitch).lift("hem", up)
    how = next((n, h) for f, n, h in shell.cuts if h in ("pair", "fold"))
    pc = s.piece(G, shell.name + " LINING", how, {"waist": 10.0, "hem": FREE}, fold="centre" if how[1] == "fold" else None, skip=("P",),
                 reach=reach, info=["top edge: caught in the casing's stitching"])
    hem_line(pc)
    return pc


def pull_on(G, words, pf, pb, m, kind):
    """The lining of pull-on trousers (coats.pull_on_pants), to the hem or to below the knee."""
    up = 20.0 if kind == "full" else knee(m)
    L = SimpleNamespace(fr=hung(G, pf, up, 48.0), bk=hung(G, pb, up, 48.0), up=up, kind=kind)
    G.check("%s lining: side seam front vs back" % words, L.fr.edge_len("side"), L.bk.edge_len("side"), 4)
    G.check("%s lining: inseam front vs back" % words, L.fr.edge_len("inseam"), L.bk.edge_len("inseam"), 4)
    G.fabrics[CLOTH] = ("viscose or cupro lining, or cotton batiste", WIDE)
    return L


def pull_on_step(G, L, pf, pb, title):
    G.step(title,
           ["Sew the lining as the trousers: the two %s along the crotch seam, the two %s along the seat seam, then the inseams and the side "
            "seams, 15 mm; press open. Turn its hems up 10 mm twice and stitch: they end %s." % (
                L.fr.ref, L.bk.ref, "20 mm above the trousers'" if L.kind == "full" else "just below the knee"),
            "Put it in the trousers, wrong sides together, crotch and side seams matching. Pin its raw top edge 10 mm above the CASING STITCH "
            "LINE."],
           sew=[[(L.fr, "crotch")], [(L.bk, "seat seam")], [(L.fr, "inseam"), (L.bk, "inseam")], [(L.fr, "side"), (L.bk, "side")],
                [(L.fr, "hem"), (L.bk, "hem")]])
    G.seam3d(L.fr, "cf", mode="self_seam")
    G.seam3d(L.fr, "waist", place=pf)
    G.seam3d(L.bk, "waist", place=pb)


def knee(m):
    """How far above the trousers' hem a lining ends that goes to 100 mm below the knee."""
    return m["inseam"] / 2 - 50.0


# ------------------------------------------------------------------ trousers with a fly

def trousers(G, words, fr, back, bk_twins, corner, up, seat_sa, tol):
    """FRONT LINING, the corner at the pocket filled in (corner: [(points, edge)] from the top of the opening to its bottom), and
    BACK LINING from the whole back (`back`: a Piece-like outline with its dart; jeans have it in two pieces)."""
    s = Shape(fr).fill("pocket opening", corner).lift("hem", up)
    lfr = s.piece(G, "FRONT LINING", (2, "pair"), {"hem": FREE}, skip=("P",), twins=["FRONT", "POCKET BAG UNDER"])
    if getattr(fr, "pleat", None):
        lfr.pleat = fr.pleat
        lfr.lines += [([p.copy() for p in pts], st) for pts, st in fr.lines if st == "dart"]
        lfr.texts += [t for t in fr.texts if t[1] == "PLEAT"]
    s = Shape(back).lift("hem", up)
    lbk = s.piece(G, "BACK LINING", (2, "pair"), {"hem": FREE, "seat seam": seat_sa}, twins=bk_twins)
    for pc in (lfr, lbk):
        hem_line(pc)
    G.check("%s lining: side seam front vs back" % words, lfr.edge_len("side"), lbk.edge_len("side"), tol)
    G.check("%s lining: inseam front - back, as the shell's" % words, lfr.edge_len("inseam") - lbk.edge_len("inseam"), 5.0, 6.0)
    return SimpleNamespace(fr=lfr, bk=lbk)


def legs_step(G, L, fr, back, kind, what):
    """The two halves of the lining go into the legs, before the waistband."""
    G.step("Lining into the legs",
           ["Sew the dart of each %s (or lay it in a pleat). Sew a %s to a %s at the side and the inseam, 15 mm, for each leg; press open. "
            "Turn the hems up 10 mm twice and stitch: they end %s." % (
                L.bk.ref, L.fr.ref, L.bk.ref, "20 mm above the %s'" % what if kind == "full" else "just below the knee"),
            "%sPut each half in its leg, wrong sides together, side seams and inseams matching, the pocket bags between the two. Baste its waist "
            "to the %s at 8 mm, but leave the last 40 mm before the CB free." % (
                "Fold and baste the pleat of each %s, toward the CF this time, so that it does not lie on the front's. " % L.fr.ref if getattr(L.fr, "pleat", None) else "",
                what),
            "At the front press the lining's edge under from the waist to the Z notch so that it lies beside the zip, and fell it down: on the "
            "left to the fly facing, on the right to the zip tape."],
           sew=[[(L.fr, "side"), (L.bk, "side")], [(L.fr, "inseam"), (L.bk, "inseam")], [(L.fr, "waist")], [(L.bk, "waist")],
                [(L.fr, "hem"), (L.bk, "hem")]])
    G.seam3d(L.fr, "cf", place=fr)
    G.seam3d(L.fr, "waist", place=fr)
    G.seam3d(L.bk, "waist", place=back)


def crotch_step(G, L):
    G.step("The lining's crotch seam",
           ["Pull the lining up out of the legs. Right sides together, sew its two halves in one seam from the CB waist down round the crotch, "
            "the inseams matching, and up to the Z notch at the front: as far from the edge as the seat seam, 15 mm from the crotch on. Let it "
            "drop back in, and catch the two crotch seams to each other with a few stitches."],
           sew=[[(L.bk, "seat seam")], [(L.fr, "crotch")]])


# ------------------------------------------------------------------ shirts, pajama top: up to a facing grown on to the front

def banded(G, fr, axis, up, hem, edge):
    """The front lining of a garment whose button band or facing is grown on and folded in at x = axis: its front edge lies
    where that facing's edge comes to lie, with 10 mm of allowance; it is called `edge`."""
    path = [P(2 * axis - p[0], p[1]) for p in edge_of(fr, "facing edge")]
    if path[0][1] > path[-1][1]:
        path.reverse()
    s = Shape(fr)
    for k, e in ((0, "neck"), (-1, "hem")):
        if s.foot(path[k])[2] > 0.5:                     # (the folded end is not on the outline there: a neckline curves)
            path[k] = _across(edge_of(fr, e), path[k][0])
    s.cut(path, edge, "facing edge").lift("hem", up)
    pc = s.piece(G, fr.name + " LINING", (2, "pair"), {edge: 10.0, "hem": hem},
                 info=["%s: 10 mm%s" % (edge, " go under the button band" if edge == "band seam" else "")])
    pc.over = float(axis)                                # (design.turned_over: how it follows that facing's edge)
    hem_line(pc)
    return pc


def _across(run, x):
    """Where a line crosses x."""
    for a, b in zip(run, run[1:]):
        if (a[0] - x) * (b[0] - x) <= 0 and a[0] != b[0]:
            return a + (b - a) * ((x - a[0]) / (b[0] - a[0]))
    raise ValueError("the line does not cross x = %.0f" % x)


def _sleeve(G, words, sl, bk, fr, lbk, lfr):
    """The lining of a sleeve that ends as the sleeve does, or None."""
    if sl is None:
        return None
    lsl = like(G, sl, sa={"hem": 10.0}, marks=True)
    G.check("%s lining: sleeve cap vs armhole, as the sleeve" % words, lsl.edge_len("cap") - lfr.edge_len("armhole") - lbk.edge_len("armhole"),
            sl.edge_len("cap") - fr.edge_len("armhole") - bk.edge_len("armhole"), 1)
    return lsl


def shirt(G, words, bk, fr, sl, axis, up=20.0, yoke=None):
    """The lining of a shirt whose button band is folded in at x = axis: FRONT LINING up to the band's edge, BACK LINING as the
    back, its pleat with it, both hanging free `up` mm above the hem. yoke: the double yoke both are caught in."""
    lbk = like(G, bk, up=up, fold="cb", free=True, sa={"hem": NARROW})
    lbk.lines += [(list(pts), st) for pts, st in bk.lines if st == "fold" and abs(pts[0][0] - pts[-1][0]) < 1.0]
    lbk.texts += [t for t in bk.texts if "PLEAT" in t[1]]
    lfr = banded(G, fr, axis, up, NARROW, "band seam")
    G.check("%s lining: side seam back vs front" % words, lbk.edge_len("side"), lfr.edge_len("side"), 3)
    G.check("%s lining: shoulder as the shirt's" % words, lfr.edge_len("shoulder"), fr.edge_len("shoulder"), 0.5)
    return SimpleNamespace(bk=lbk, fr=lfr, sl=_sleeve(G, words, sl, bk, fr, lbk, lfr), yoke=yoke)


def turned(G, words, bk, fr, nf, sl, axis, up=20.0):
    """The lining of a top whose front facing is grown on and folded in at x = axis, up to the shoulder (pajamas): the back
    cut to the back neck facing, the front to that facing's edge; free at the hem, `up` mm above it."""
    join(nf, "inner")
    s = Shape(bk).cut(edge_of(nf, "inner"), "facing seam", "neck").lift("hem", up)
    lbk = s.piece(G, bk.name + " LINING", (1, "fold"), {"hem": FREE, "facing seam": SEAM}, fold="cb", twins=[bk.name, nf.name])
    hem_line(lbk)
    lfr = banded(G, fr, axis, up, FREE, "facing seam")
    G.check("%s lining: back vs the neck facing" % words, lbk.edge_len("facing seam"), nf.edge_len("inner"), 1)
    G.check("%s lining: side seam back vs front" % words, lbk.edge_len("side"), lfr.edge_len("side"), 3)
    G.check("%s lining: shoulder back vs front" % words, lbk.edge_len("shoulder"), lfr.edge_len("shoulder"), 1)
    G.seam3d(lfr, "facing seam", fr, "facing edge", mode="stretch")   # (it ends above the hem)
    return SimpleNamespace(bk=lbk, fr=lfr, sl=_sleeve(G, words, sl, bk, fr, lbk, lfr))


def band_lines(L, fr, baste="the neck"):
    """The step "Button bands" of a lined shirt."""
    return ["Lay each %s on the wrong side of its front, wrong sides together, neck, shoulder and armhole edges matching: its front edge "
            "lies under the band-to-be, 10 mm of it." % L.fr.ref,
            "On each front, press the band to the inside along the FRONT EDGE fold line, over the lining, turn the facing edge under 10 mm, "
            "and edgestitch it down from the neck to 60 mm above the hem; the rest follows with the hems. Edgestitch the folded front edge "
            "too. Baste the lining to the front along %s at 8 mm." % baste]


def band_sew(G, L, fr):
    if not L:
        return []
    G.seam3d(L.fr, "neck", place=fr)                                 # (it begins at the band)
    G.seam3d(L.fr, "band seam", place=fr)
    return [[(L.fr, "band seam")], [(L.fr, "neck")]]


def band_hem_line(what, up):
    return ("Lining: turn its hem up 5 mm twice and stitch. It hangs free, %.0f mm above the %s's. Slip its front corners under the bands and "
            "finish the edgestitching of the bands." % (up, what))


# ------------------------------------------------------------------ knits: the same pieces again

CAUGHT = 8.0          # mm: a knit's lining ends this far above the fold of the hem, which covers its edge


def doubled(G, words, bk, fr, sl, hems, sl_hem):
    """The lining of a knit top: BACK, FRONT and (sl) SLEEVE again. hems, sl_hem: is there a turned hem (the lining then ends
    above its fold and is caught in it) or a band, whose seam catches it?"""
    def one(pc, fold, hem):
        L = like(G, pc, up=CAUGHT if hem else 0.0, sa={"hem": 0.0} if hem else None, fold=fold)
        L.info = list(L.info) + (["hem edge: raw, no SA; the hem covers it"] if hem else [])
        return L
    L = SimpleNamespace(bk=one(bk, "cb", hems), fr=one(fr, "cf", hems), sl=one(sl, None, sl_hem) if sl is not None else None)
    for a, b in ((L.bk, bk), (L.fr, fr)) + (((L.sl, sl),) if sl is not None else ()):
        e = "cap" if a is L.sl else "shoulder"
        G.check("%s lining: %s %s as the shell's" % (words, b.name.lower(), e), a.edge_len(e), b.edge_len(e), 0.5)
    G.check("%s lining: side seam back vs front" % words, L.bk.edge_len("side"), L.fr.edge_len("side"), 2)
    return L


def knit_prep(G, what, stretch):
    G.prep = list(G.prep) + [
        "The lining is cut from a thin knit, its stretch across like the %s's. It has to stretch at least as much (100 mm to %d mm), else the "
        "%s gets tight. Wash it before you cut it." % (what, 100 + stretch, what),
        "Two layers take up room. For a thick lining (sherpa, a second fleece) choose the relaxed fit."]


def doubled_step(G, L, bk, fr, sl, hems):
    """Lining and shell laid on each other and sewn as one from here on."""
    pairs = [(L.bk, bk), (L.fr, fr)] + ([(L.sl, sl)] if L.sl is not None else [])
    G.step("Lining",
           ["Lay %s, wrong sides together, %s." % (
               ", ".join("%s on %s" % (("each " if a is L.sl else "") + a.ref, b.ref) for a, b in pairs),
               "the upper edges matching; at the hems the lining ends %.0f mm above the fold" % CAUGHT if hems else "all edges matching"),
            "Smooth the layers, pin them and baste them together at 6 mm with a long narrow zigzag%s. From here on the two are sewn as one." % (
                ", the hems left free" if hems else "")],
           sew=[[(a, e)] for a, b in pairs for e in a.edge_names() if e not in ("cb", "cf")])
    for a, b in pairs:
        for e in a.edge_names():
            if e not in ("cb", "cf"):
                G.seam3d(a, e, place=b)


def inner_step(G, L, bk, fr, sl, what, bands):
    """An inner garment, sewn by itself, goes into the shell."""
    G.step("Lining into the %s" % what,
           ["Put the lining in the %s, wrong sides together, its sleeves in the sleeves, shoulder, side and underarm seams on each other." % what,
            "Baste the two together at 6 mm round the neck%s and the lower edge: neckline and bands are sewn to both." % (
                ", the sleeve ends" if bands else "")],
           sew=[[(L.bk, "neck")], [(L.fr, "neck")], [(L.bk, "hem")], [(L.fr, "hem")], [(L.sl, "hem")]])
    for a, b in ((L.bk, bk), (L.fr, fr)):
        G.seam3d(a, "neck", place=b)
        G.seam3d(a, "hem", place=b)
    G.seam3d(L.sl, "hem", place=sl)


# ------------------------------------------------------------------ after an edit

def hanging_out(G):
    """Notes: linings that end below the hem of the piece they lie behind, since an edge was pulled (trousers made into
    shorts over a lining that goes to below the knee). A lining follows its shell only where the two lie close together."""
    pcs, notes = {pc.name: pc for pc in G.pieces}, []
    for pc in G.pieces:
        shell = pcs.get(getattr(pc, "behind", None))
        if shell is None or getattr(pc, "above", None) is None:
            continue
        now = _above(pc, shell)
        if now is not None and now < min(pc.above, 4.0) - 1.5:
            notes.append("%s now ends %.0f mm %s the hem of %s: pull its hem up." % (
                pc.ref, abs(now), "below" if now < 0 else "above", shell.ref))
    return notes


# ------------------------------------------------------------------ selftest

BODIES = ("mens_sample", "womens_sample", "measurements")


def _file(name):
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(os.path.dirname(HERE), "models", name + ".json"))
    raw.pop("design", None)
    return raw, m


def _lined(G):
    return [pc for pc in G.pieces if getattr(pc, "behind", None)]


def _sound(G, G0, known):
    """What is wrong with a lined garment: its own checks, the seams the 3D view reads from its steps, a lining piece no step
    names, one that does not lie on its shell, a piece of the shell that changed."""
    import assemble3d
    bad = ["%s: %.1f against %.1f" % (l, a, b) for l, a, b, t in G.checks if (a < b if t is None else abs(a - b) > t)]
    bad += [x for x in assemble3d.seam_graph_problems(G) if x not in known]
    told = " ".join(t for s in G.steps for t in s["body"])
    by = {pc.name: pc for pc in G.pieces}
    for pc in _lined(G):
        shell = by.get(pc.behind)
        if shell is None:
            bad.append("%s lies behind %s, which is not there" % (pc.name, pc.behind))
            continue
        if pc.ref not in told:
            bad.append("no step names %s" % pc.ref)
        if pc.cuts[0][0] not in G.fabrics:
            bad.append("%s is cut from a cloth that is not on the list" % pc.name)
        if any(t not in by for t in pc.twins):
            bad.append("%s is sewn to a piece that is not there: %s" % (pc.name, pc.twins))
        if pc.above is not None and pc.above < -0.1:
            bad.append("%s hangs %.0f mm out of the hem" % (pc.name, -pc.above))
        for e in ("shoulder", "armhole", "side", "inseam"):
            if e in pc.edges and e in shell.edges and not (e == "side" and {"pocket opening", "yoke seam"} & set(shell.edges)):
                S = [np.asarray(r, float) for r in shell.edge_runs(e)]
                far = max(min(_off(np.asarray(p, float), q) for q in S) for r in pc.edge_runs(e) for p in r)
                if far > 1.0:                                 # (else a pocket's corner is filled in, or a yoke's height put on)
                    bad.append("%s: its %s is up to %.0f mm away from the shell's" % (pc.name, e, far))
    sewn = {t for pc in _lined(G) for t in pc.twins}
    for pc in G0.pieces:
        now = by.get(pc.name)
        if now is None or (now.fingerprint() != pc.fingerprint() and not (pc.name in sewn and "FACING" in pc.name)):
            bad.append("%s of the shell is not as without a lining" % pc.name)
    return bad


def _off(p, Q):
    a, b = Q[:-1], Q[1:]
    u = np.clip(((p - a) * (b - a)).sum(1) / np.maximum(((b - a) ** 2).sum(1), 1e-12), 0.0, 1.0)
    return float(np.hypot(*(a + (b - a) * u[:, None] - p).T).min())


def _pull(G, piece, edge, by, move="fit"):
    """The edit that a pull on the middle of an edge gives, by mm outward."""
    from edges import Rim, along, arcs, unit
    pc = next(p for p in G.pieces if p.name == piece)
    R = Rim(pc, pc.seam)
    k = next(i for i, ns in enumerate(R.names) if edge in ns)
    Q = R.S[R.spans[k]]
    c = arcs(Q)
    j = max(1, int(np.searchsorted(c, c[-1] / 2)))
    t = unit(Q[j] - Q[j - 1])
    d = R.sign * np.array([t[1], -t[0]]) * by
    return {"piece": piece, "at": along(Q, c, c[-1] / 2)[0].tolist(), "d": d.tolist(), "r": 80.0, "move": move, "grab": "edge"}


PULLED = ("shoulder", "side", "neck", "armhole", "hem", "waist", "inseam", "cf", "crotch", "seat seam", "facing edge")


def _garment_test(g):
    """Every lining of one garment, on three bodies and in a few sizes, and its edges pulled: (garments drafted, pulls, what is wrong)."""
    import itertools
    import assemble3d
    import design
    import fit
    import wardrobe as W
    from womens import WOMENS
    keys = [o for o in design.OPTIONS[g] if o[0] in ("lining", "pants_lining")]
    kinds = [c for c in itertools.product(*[[k for k, _ in o[4]] for o in keys]) if any(k != "none" for k in c)]
    n, pulls, bad = 0, 0, []

    def build(raw, m, options=None, *edits):
        return W.build_garment(g, dict(raw, design={g: {"options": options or {}, "edits": list(edits)}}), m)
    women = g in WOMENS
    bodies = [(name,) + _file(name) for name in BODIES]
    for size, height in ((("US 2", 1550), ("US 24", 1780)) if women else (("XS", 1650), ("4XL", 1930))):
        raw = fit.standard_body("women" if women else "men", size, height)
        bodies.append(("%s %d" % (size, height), raw, fit.numeric(raw)))
    for name, raw, m in bodies:
        G0 = build(raw, m)
        known = set(assemble3d.seam_graph_problems(G0))
        for c in kinds if name in BODIES else kinds[-1:]:
            options = {o[0]: k for o, k in zip(keys, c)}
            try:
                G = build(raw, m, options)
                n += 1
                bad += ["%s %s, %s: %s" % (g, "+".join(c), name, x) for x in _sound(G, G0, known)]
                if not _lined(G):
                    bad.append("%s %s: no lining pieces" % (g, "+".join(c)))
            except Exception as ex:                      # noqa: BLE001 - report every crash
                bad.append("%s %s, %s: CRASH %s: %s" % (g, "+".join(c), name, type(ex).__name__, ex))
    # a pulled edge takes the lining along
    name, raw, m = bodies[1 if women else 0]
    c = kinds[-1]
    options = {o[0]: k for o, k in zip(keys, c)}
    G0 = build(raw, m, options)
    for pc in _lined(G0):
        for t in dict.fromkeys(pc.twins + [pc.name]):
            tw = next(p for p in G0.pieces if p.name == t)
            for e in PULLED:
                if e not in tw.edges or e in ("cf", "crotch") and tw.fold:
                    continue
                for by in (12.0, -12.0):
                    if e == "hem" and t == pc.name and by > 0:
                        continue                              # (pulled out below the garment's hem: it says so)
                    pulls += 1
                    try:
                        G = build(raw, m, options, _pull(G0, t, e, by))
                    except Exception as ex:              # noqa: BLE001
                        bad.append("%s: %s of %s by %+.0f: CRASH %s: %s" % (g, e, t, by, type(ex).__name__, ex))
                        continue
                    said = [x for x in G.design_notes if "sewn together" in x or "folds over" in x or "now ends" in x or "too " in x and x not in G.wear_notes]
                    bad += ["%s: %s of %s by %+.0f: %s" % (g, e, t, by, x) for x in said[:2]]
                    a, b = ({p.name: p for p in q.pieces} for q in (G0, G))
                    if e == "side" and t != pc.name and "side" in pc.edges and tw.name == pc.behind and "pocket opening" not in tw.edges:
                        w = [np.ptp(np.asarray(q[pc.name].seam)[:, 0]) for q in (a, b)]
                        s = [np.ptp(np.asarray(q[t].seam)[:, 0]) for q in (a, b)]
                        if abs((w[1] - w[0]) - (s[1] - s[0])) > 6.0:
                            bad.append("%s: side of %s by %+.0f: the shell is %+.1f mm wider, %s %+.1f" % (g, t, by, s[1] - s[0], pc.name, w[1] - w[0]))
    return n, pulls, bad


def selftest():
    from concurrent.futures import ProcessPoolExecutor
    import design
    import wardrobe as W
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    have = [g for g in W.BUILDERS if any(o[0] in ("lining", "pants_lining") for o in design.OPTIONS.get(g, ()))]
    none = [g for g in W.BUILDERS if g not in have]
    check(len(have) >= 18 and all("muslin" in g or g in ("winter_coat", "sport_coat") or "sloper" in g or "bodice" in g for g in none),
          "%d garments can have a lining; without the choice: %s" % (len(have), ", ".join(none)))
    raw, m = _file("mens_sample")
    build = lambda g, options, *edits: W.build_garment(g, dict(raw, design={g: {"options": options, "edits": list(edits)}}), m)
    by = lambda G: {p.name: p for p in G.pieces}
    J = by(build("jacket", {"lining": "full"}))
    check(abs(J["BACK LINING"].edge_len("facing seam") - PLEAT - J["BACK NECK FACING"].edge_len("inner")) < 4.0
          and abs(J["FRONT LINING"].edge_len("shoulder") + J["FRONT FACING"].edge_len("shoulder") - J["FRONT"].edge_len("shoulder")) < 1.0,
          "the jacket's lining ends where its facings begin")
    K = build("jeans", {"lining": "knee"})
    low = lambda G, n: max(p[1] for p in by(G)[n].seam)
    S = [build("jeans", {"lining": "knee"}, _pull(K, "FRONT", "hem", -d)) for d in (150.0, 500.0)]
    check(abs(low(S[0], "FRONT LINING") - low(K, "FRONT LINING")) < 0.5 and 15.0 < low(S[1], "FRONT") - low(S[1], "FRONT LINING") < 25.0
          and not any("now ends" in n for q in S for n in q.design_notes),
          "jeans lined to the knee: 150 mm off the legs leaves the lining alone, cut off above the knee it goes along (%.0f mm above the hem)" % (
              low(S[1], "FRONT") - low(S[1], "FRONT LINING")))
    S = build("dress", {"lining": "body"}, _pull(build("dress", {"lining": "body"}), "FRONT LINING", "hem", 60.0))
    check(any("FRONT LINING now ends" in n and "below the hem" in n for n in S.design_notes), "a lining's own hem pulled out below the dress's: %s" % (
        [n for n in S.design_notes if "now ends" in n][:1]))
    T = build("tee", {"lining": "full"})
    check(T.fabrics["lining"][1] == T.fabrics["self"][1] and "knit" in " ".join(T.prep) and all(
          s == 0 for p in _lined(T) for s, x in zip(p.sa, p.edges) if x == "hem"), "a T-shirt's lining is a knit, caught in its hem")
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        got = list(pool.map(_garment_test, have))
    off = [t for _, _, bad in got for t in bad]
    for t in off[:16]:
        print("      " + t[:300])
    check(not off, "%d lined garments of %d kinds on five bodies: their seams fit, every lining piece is in the steps, the shell is as without; "
          "%d pulls on their edges leave no seam that does not fit" % (sum(n for n, _, _ in got), len(got), sum(p for _, p, _ in got)))
    print("LININGS SELFTEST %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    print(__doc__)
