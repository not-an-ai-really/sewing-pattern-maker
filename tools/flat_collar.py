#!/usr/bin/env python3
"""
flat_collar.py - a collar that lies flat round a neckline (a Peter Pan collar), in two halves that part at the centre front and back.

It is drafted the way it is by hand: the back is laid against the front at the shoulder seam, their shoulder points overlapping a little,
and the neckline of both is traced as one line; the outer edge runs `width` beside it. The overlap makes the outer edge a little shorter than
the garment below it, so the collar rolls over at the neck and hides the seam.

A collar stays in the drawing of the front: a point of it in front of the shoulder seam lies on the front where it is drawn, one behind it on
the back where `Laid.back` says. The sketch and the 3D view put it on by that, and a neckline that was pulled takes its collar along (`follow`).
"""
import numpy as np

from drafting import P, Piece, catmull, cubic, plen, point_at, unit

WIDTH = 65.0         # mm from the neck seam to the outer edge
LAP = 15.0           # mm the shoulder points overlap when front and back are laid together
GAP = 5.0            # mm it ends before the centre back: a keyhole or a zip is there
SAID = {"flat": "a flat collar with round ends", "flat_point": "a flat collar with pointed ends"}
PREP = " and two of the four collar pieces, a left and a right one"
ROUND = 5            # points on either side of the shoulder seam over which the neck edge is rounded there
FRONT, BACK = 40, 24                 # points of its neck edge before and behind the shoulder seam: the same however it is redrawn


def _run(pc, edge, start):
    """An edge of a piece from its end nearest to `start`."""
    q = np.asarray(max(pc.edge_runs(edge), key=plen), float)
    return q if np.hypot(*(q[0] - start)) <= np.hypot(*(q[-1] - start)) else q[::-1]


def _shoulder(pc):
    """(the shoulder seam's end at the neck, its end at the armhole)."""
    n = np.asarray(max(pc.edge_runs("neck"), key=plen), float)
    s = np.asarray(max(pc.edge_runs("shoulder"), key=plen), float)
    ends = [(float(np.hypot(*(s[i] - n[j]))), i) for i in (0, -1) for j in (0, -1)]
    i = min(ends)[1]
    return s[i], s[-1 - i if i == 0 else 0]


def _even(pts, n):
    L = plen(pts)
    return [point_at(pts, L * k / n) for k in range(n + 1)]


def _soften(v, sigma, odd=False):
    """A row of points, each the mean of those round it. odd: a line that keeps its two ends."""
    r = int(2.5 * sigma)
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    pad = (lambda c: np.pad(c, r, mode="reflect", reflect_type="odd")) if odd else (lambda c: np.pad(c, r, mode="edge"))
    return np.stack([np.convolve(pad(v[:, i]), k / k.sum(), "valid") for i in (0, 1)], 1)


class Laid:
    """Front and back laid together at the shoulder, and their neckline as one line from the centre front to the centre back."""

    def __init__(self, front, back):
        self.f0, f1 = _shoulder(front)
        self.b0, b1 = _shoulder(back)
        self.b1 = b1
        uf, ub = unit(f1 - self.f0), unit(b1 - self.b0)
        self.uf, self.length = uf, float(np.hypot(*(f1 - self.f0)))
        down = lambda u: P(-u[1], u[0]) if u[0] > 0 else P(u[1], -u[0])          # into the piece
        a = np.arcsin(min(0.5, LAP / self.length))
        u = np.cos(a) * uf + np.sin(a) * down(uf)
        self.turn = np.outer(u, ub) - np.outer(P(-u[1], u[0]), P(-ub[1], ub[0]))     # (turned over: the back is drawn the same way up as the front)
        fn, bn = _run(front, "neck", self.f0)[::-1], _run(back, "neck", self.b0)
        whole = [self.up(p) for p in bn]
        self.neck = np.vstack(_even(list(fn), FRONT) + _even(whole, BACK)[1:])
        i, j = FRONT - ROUND, FRONT + ROUND                         # the small corner where the two meet, rounded; a sharp one, of a neckline
        a_, b_ = self.neck[i], self.neck[j]                         # that was pulled, stays: cut off it would make the edge too short
        far = float(np.hypot(*(b_ - a_))) / 3
        arc = cubic(a_, a_ + unit(a_ - self.neck[i - 2]) * far, b_ - unit(self.neck[j + 2] - b_) * far, b_, 2 * ROUND)
        if plen(list(self.neck[i:j + 1])) - plen(arc) < 0.6:
            self.neck[i:j + 1] = arc
        # the same line without its small corners: the outer edge runs beside that one, or a neckline that was pulled would show in it
        self.soft = _soften(self.neck, 9.0, odd=True)
        self.along, self.out = self._square(self.neck, 4.0, uf)
        self.along2, self.out2 = self._square(self.soft, 4.0, uf)
        self.roll = a                                              # (the angle between the two shoulder seams)

    @staticmethod
    def _square(q, sigma, uf):
        """The directions along a line and square to it, outward."""
        d = np.gradient(q, axis=0)
        d = _soften(d / np.hypot(*d.T)[:, None], sigma)
        d = d / np.hypot(*d.T)[:, None]
        n = np.stack([-d[:, 1], d[:, 0]], 1)
        return d, n if n[FRONT] @ uf > 0 else -n

    def up(self, p):
        """A point of the back where it lies beside the front."""
        return self.f0 + self.turn @ (np.asarray(p, float) - self.b0)

    def back(self, p):
        """A point of the collar where it lies on the back."""
        return self.b0 + self.turn.T @ (np.asarray(p, float) - self.f0)

    def behind(self, p):
        """How far a point lies behind the shoulder seam (mm; less than 0: in front of it)."""
        w = np.asarray(p, float) - self.f0
        return -(self.uf[0] * w[..., 1] - self.uf[1] * w[..., 0]) * (1.0 if self.uf[0] > 0 else -1.0)

    def frame(self, p):
        """A point as (place on the neckline, how far along it from there, how far out, how much it goes by the smooth line)."""
        p = np.asarray(p, float)
        a = self.neck
        d = a[1:] - a[:-1]
        t = np.clip(((p - a[:-1]) * d).sum(1) / np.maximum((d * d).sum(1), 1e-9), 0.0, 1.0)
        i = int(np.argmin(np.hypot(*(a[:-1] + d * t[:, None] - p).T)))
        s = i + float(t[i])
        w = min(1.0, float(np.hypot(*(a[i] + d[i] * t[i] - p))) / 30.0)
        q, along, out = self.point(s, w)
        return s, float((p - q) @ along), float((p - q) @ out), w

    def point(self, s, w=0.0):
        k = np.arange(len(self.neck))
        g = lambda v, v2: (1 - w) * np.array([np.interp(s, k, v[:, 0]), np.interp(s, k, v[:, 1])]) + w * np.array([np.interp(s, k, v2[:, 0]), np.interp(s, k, v2[:, 1])])
        return g(self.neck, self.soft), unit(g(self.along, self.along2)), unit(g(self.out, self.out2))


def width_for(laid):
    return min(WIDTH, 0.62 * laid.length)


def outline(laid, width, pointed):
    """[(edge name, its points)] round the collar, from the centre front along the neck to the centre back and round the outside."""
    neck = list(laid.neck)
    L = plen(neck)
    k, short = len(neck) - 1, plen(neck) - GAP
    while k > 1 and plen(neck[:k]) > short - 0.5:
        k -= 1
    neck = neck[:k] + [point_at(neck, short)]
    out = [laid.neck[int(round(f * (len(laid.neck) - 1)))] + width * laid.out[int(round(f * (len(laid.neck) - 1)))] for f in np.linspace(0, 1, 9)]
    out = catmull(out, 14)
    total = plen(out)
    dirs = unit(laid.out[-1])
    n_ = -laid.along[-1] * GAP                                   # (the outer edge ends as far before the centre back)
    out[-1] = out[-1] + n_
    cf, down, side = laid.neck[0], laid.out[0], laid.along[0]
    a = (1.0 if pointed else 0.95) * width
    foot, t = point_at(out, a), unit(point_at(out, a + 3.0) - point_at(out, a - 3.0))
    if pointed:
        tip = cf + down * 1.12 * width + side * 0.16 * width
        front = [cf + (tip - cf) * f for f in np.linspace(0, 1, 9)]
        edge0 = cubic(tip, tip + (foot - tip) * 0.4, foot - t * 0.35 * a, foot, 12)
    else:
        front = cubic(cf, cf + (down + 0.16 * side) * 0.62 * width, foot - t * 0.62 * a, foot, 24)
        edge0 = [foot]
    r = 3.0 if pointed else 0.3 * width
    low = neck[-1]
    end = out[-1]
    rest = [point_at(out, d) for d in np.linspace(a, total - GAP - r, 40)]
    t1 = unit(rest[-1] - rest[-2])
    corner = cubic(rest[-1], rest[-1] + t1 * 0.55 * r, end - dirs * 0.45 * r, end - dirs * r, 8)
    return [("neck", neck), ("back end", [low, end - dirs * r]), ("outer edge", corner[::-1] + rest[::-1][1:] + edge0[::-1][1:]),
            ("front end", front[::-1])], L


def on_garment(pc):
    """The collar's outline where it lies: (its part in the drawing of the front, its part in the drawing of the back)."""
    laid = pc.flat["laid"]
    u = laid.turn @ unit(laid.b1 - laid.b0)

    def part(line, keep):
        w = lambda p: keep * float(line[0] * (p[1] - laid.f0[1]) - line[1] * (p[0] - laid.f0[0]))
        out, n = [], len(pc.seam)
        for i in range(n):
            p, q = pc.seam[i], pc.seam[(i + 1) % n]
            a, b = w(p), w(q)
            if a >= 0:
                out.append(p)
            if (a >= 0) != (b >= 0):
                out.append(p + a / (a - b) * (q - p))
        return out
    s = 1.0 if laid.uf[0] > 0 else -1.0
    return part(laid.uf, s), [laid.back(p) for p in part(u, -s)]


def flat_collar(G, T, front, back, kind, sa=10.0):
    """The piece FLAT COLLAR for the neckline of these two pieces, added to G. kind: "flat" (round ends) or "flat_point"."""
    laid = Laid(front, back)
    w = width_for(laid)
    edges, L = outline(laid, w, kind == "flat_point")
    seam, names = [], []
    for name, pts in edges:
        for p, q in zip(pts[:-1], pts[1:]):
            if np.hypot(*(q - p)) > 0.05:
                seam.append(np.asarray(p, float))
                names.append(name)
    pc = Piece(T, "FLAT COLLAR", seam, [sa] * len(seam), [("self", 4, "pair"), ("interfacing", 2, "pair")], edges=names,
               info=["the two with interfacing are the upper collars", "%.0f mm wide; the outer edge is the free one" % w])
    pc.notch(laid.neck[FRONT], "E")
    pc.flat = dict(front=front.name, back=back.name, kind=kind, laid=laid)
    mid, _, n = laid.point(len(laid.neck) - 6.0)
    pc.grain = (mid + n * 8, mid + n * (w - 8))
    q, _, n = laid.point(FRONT * 0.55)
    pc.label_at = q + n * w / 2
    pc.texts.append((laid.neck[1] + laid.out[1] * 0.3 * w + P(4, 0), "CF", 11, 0))
    pc.texts.append((point_at(edges[0][1], plen(edges[0][1]) - 26.0) + laid.out[-1] * 14.0, "CB", 11, 0))
    G.add(pc)
    G.seam3d(pc, "neck", back, "neck", mode="stretch")              # (shorter than the back's neckline by the gap)
    words = G.key.replace("_", " ")
    G.check("%s flat collar, neck edge vs neckline less %.0f mm at the back" % (words, GAP), pc.edge_len("neck"),
            front.edge_len("neck") + back.edge_len("neck") - GAP, 1.5)
    G.check_min("%s flat collar: so much shorter than the garment under its edge that it rolls over (mm)" % words, w * laid.roll, 4.0)
    return pc


def follow(G, pc):
    """The neckline was pulled: the collar's points keep their place along the neckline and their distance from it."""
    names = {p.name: p for p in G.pieces}
    was, now = pc.flat["laid"], Laid(names[pc.flat["front"]], names[pc.flat["back"]])
    if not hasattr(pc, "seam0"):
        pc.seam0 = [np.array(q) for q in pc.seam]

    def fn(p):
        s, along, out, w = was.frame(p)
        q, a, n = now.point(s, w)
        return q + a * along + n * out
    pc.transform(fn)
    pc.refitted = True
    pc.flat["laid"] = now


def steps(G, pc):
    """The step before the facing: the collar made up and basted to the neckline."""
    names = {p.name: p for p in G.pieces}
    fr, bk = names[pc.flat["front"]], names[pc.flat["back"]]
    G.step("Collar",
           ["%s: a left and a right one with interfacing are the upper collars, the other two the under collars. Lay each upper collar on its under "
            "collar, right sides together, and sew front end, outer edge and back end at 10 mm; the neck edge stays open. Trim to 4 mm, %s, turn, and press "
            "with the seam rolled a little to the underside." % (pc.ref, "clip the corners" if pc.flat["kind"] == "flat_point" else "notch the curves"),
            "Lay both halves on the RIGHT side of the neckline, upper collar up, raw edges even: the front ends meet at the centre front, E is on "
            "the shoulder seam, and the back ends stop %.0f mm before the centre back. Baste at 8 mm." % GAP],
           sew=[[(pc, "outer edge")], [(pc, "front end")], [(pc, "back end")], [(pc, "neck"), (fr, "neck"), (bk, "neck")]])


if __name__ == "__main__":
    print(__doc__)
