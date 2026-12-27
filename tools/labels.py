#!/usr/bin/env python3
"""
labels.py — where the words go on a pattern piece: printed (paper.py) and projected
(wardrobe.draw_piece, with bigger letters).

A label at a fixed spot is often on a page join, under a page number, or on top of another
label. Here every label is an item with a preferred spot and some freedom, and a small solver
places them one by one so that

    * a label lies completely on ONE page (never across a join, never in the unprinted
      strip between two pages),
    * it keeps clear of the page number / header of that page and of every other label,
    * it stays inside its piece, off its buttons and buttonholes,
    * it is not across the grain arrow, a placement, a dart or a slit, and off the piece's other lines where it can,
    * it shrinks (down to MIN_FS) before it gives up any of that.

Where the title would have to shrink much beside the grain arrow, the arrow makes room: it is drawn somewhere else on the piece, in the same
direction (Layout.grain; the piece itself is not changed).

When a label cannot be placed inside its piece at all (tiny pieces), it goes beside the
piece with a thin leader line; an edge label that fits nowhere is left out (the booklet has
the same information). Labels have no white box: a thin white halo keeps them readable
where a line passes under them, and nothing else is hidden.

    lay = Layout(cells, reserved)        # cells: printable frame of every page, sheet mm
    lay.add_piece(pc, dx, dy)            # for every placed piece
    lay.solve()
    lay.grain(pc)                        # where its grain arrow goes, in the piece's own mm
    lay.draw(ax, ox, oy, view)           # per page
"""
import math

import numpy as np
from matplotlib import font_manager as fm
from matplotlib import patheffects as pe
from matplotlib.path import Path as MplPath

from drafting import unit, signed_area, plen, point_at, cut_lines

PT = 25.4 / 72.0         # mm per point
MIN_FS = 7.0             # pt: smallest label
PAD = 5.5                # mm kept clear inside a page frame
SEP = 1.5                # mm between two labels
PROJECT = 1.55           # letters on a projected piece are this much bigger: they are read from standing height
LEAST = 11.0             # pt: ...and not smaller than this while there is any other way
CLUTTER = 8.0            # cost (mm of displacement) per 5 mm of line under a label
KEEP_OFF = ("place", "pocket", "dart", "slit")   # lines no word is written across (and the grain arrow)
SOFT = ("fold", "ref", "cf", "crease", "roll", "match", "balance", "adjust")     # not across these either, where a place at (nearly) full size is left
SHRINK = 0.8             # a title smaller than this beside the grain arrow: the arrow moves instead
LEAST_ARROW = 30.0       # mm: ... when at least this much arrow (and 0.4 of it) has room elsewhere
LINE_PITCH = 1.2         # line pitch in em (x linespacing)
LS = 1.12

_FONTS = {}


def _font(bold, italic):
    key = (bool(bold), bool(italic))
    if key not in _FONTS:
        prop = fm.FontProperties(family="DejaVu Sans", weight="bold" if bold else "normal",
                                 style="italic" if italic else "normal")
        _FONTS[key] = fm.get_font(fm.findfont(prop))
    return _FONTS[key]


def text_size(text, fs, bold=False, italic=False):
    """(width, height) in mm of a (multi-line) text at fs pt, measured with the real font."""
    f = _font(bold, italic)
    f.set_size(fs, 72)
    lines = text.split("\n")
    w = 0.0
    for s in lines:
        f.set_text(s, 0.0)
        w = max(w, f.get_width_height()[0] / 64.0)
    h = fs * (1.0 + (len(lines) - 1) * LINE_PITCH * LS)
    return w * PT, h * PT


def _axes(rot):
    r = math.radians(rot)
    return np.array([math.cos(r), -math.sin(r)]), np.array([-math.sin(r), -math.cos(r)])


def _corners(c, w, h, rot):
    al, up = _axes(rot)
    a, u = al * w / 2, up * h / 2
    return np.array([c - a - u, c + a - u, c + a + u, c - a + u])


def _sat(a, b):
    """True when two convex quads overlap."""
    for poly in (a, b):
        for i in range(4):
            e = poly[(i + 1) % 4] - poly[i]
            n = np.array([-e[1], e[0]])
            pa, pb = a @ n, b @ n
            if pa.max() < pb.min() or pb.max() < pa.min():
                return False
    return True


def _upright(deg):
    """Reading direction for a line at `deg`: never upside down, and anything near vertical
    reads top to bottom (-90) whichever way the line was drawn."""
    deg = (deg + 180.0) % 360.0 - 180.0
    if deg > 90 or deg < -90:
        deg += 180 if deg < 0 else -180
    return deg - 180 if deg > 80 else deg


def _dense(pts, step=5.0):
    out = []
    for i in range(len(pts) - 1):
        a, b = np.asarray(pts[i], float), np.asarray(pts[i + 1], float)
        n = max(1, int(math.hypot(*(b - a)) / step))
        for k in range(n):
            out.append(a + (b - a) * k / n)
    out.append(np.asarray(pts[-1], float))
    return out


def _points(lines, step=1.5):
    """Points along these lines, close enough together that no word fits between two."""
    pts = [q for a in lines for q in _dense(a, step)]
    return np.array(pts, float).reshape(-1, 2)


class Group:
    """What belongs to one placed piece while its labels are placed."""

    def __init__(self, pc, off, items, path, pts, ctx):
        self.pc, self.off, self.items, self.path, self.pts, self.ctx = pc, off, items, path, pts, ctx
        self.soft = _points([[np.asarray(p, float) + off for p in line] for line, st in pc.lines if st in SOFT])
        self.places = _points([[np.asarray(p, float) + off for p in line] for line, st in pc.lines if st in KEEP_OFF])
        self.set_grain(None if pc.grain is None else tuple(np.asarray(g, float) + off for g in pc.grain))

    def set_grain(self, grain):
        self.grain = grain
        if grain is None:
            self.hard = self.places
            return
        d = unit(grain[1] - grain[0])                     # the arrow with its heads
        n = np.array([-d[1], d[0]]) * 1.8
        heads = [[g + s * d * 3.2 + n, g + s * d * 3.2 - n] for g, s in ((grain[0], 1), (grain[1], -1))]
        self.hard = np.vstack([self.places, _points([grain] + heads)])


class Item:
    def __init__(self, kind, variants, fs, gen, inside=True, fail="drop", min_fs=MIN_FS,
                 anchor=None, circle=False, color="black", key=None, up=1.0):
        self.kind = kind
        self.variants = variants      # [(text, bold, italic, tag)]; tag is passed to gen
        self.fs = fs * up
        self.last_fs = min(min_fs, self.fs)               # smaller than this it is not placed
        self.min_fs = self.last_fs if up == 1.0 else min(max(min_fs, LEAST), self.fs)
        self.gen = gen                # gen(w, h, tag, ctx) -> [(centre, rot, cost)]
        self.inside = inside
        self.fail = fail              # drop | callout | force
        self.anchor = anchor
        self.circle = circle
        self.color = color
        self.key = key


class Layout:
    def __init__(self, cells=None, reserved=(), up=1.0, ground="white"):
        """up: letters this much bigger than on paper; ground: the colour round the pieces."""
        self.up, self.ground = up, ground
        self.cells = [tuple(c) for c in cells] if cells else None
        self.reserved = [tuple(r) for r in reserved]
        self.groups = []              # a Group per piece
        self.cuts = []                # cut-line paths of every piece (sheet mm)
        self.placed = []              # dicts: text, c, rot, fs, bold, italic, corners, ...
        self._boxes = []              # (aabb, corners) of what is placed
        self.dropped = []

    # ---------------------------------------------------------------- collecting

    def add_piece(self, pc, dx, dy):
        off = np.array([dx, dy], float)
        seam = np.array(pc.seam) + off
        self.cuts.append(MplPath(np.array(pc.cutline) + off))
        pts = _dense(list(seam) + [seam[0]])
        for line, st in pc.lines:
            pts += _dense([np.asarray(p) + off for p in line])
        if pc.grain is not None:
            pts += _dense([np.asarray(pc.grain[0]) + off, np.asarray(pc.grain[1]) + off])
        for p, r in pc.buttons:                           # nothing is written over a button
            q = np.asarray(p, float) + off
            pts.append(q)
            self._boxes.append(((q[0] - r, q[1] - r, q[0] + r, q[1] + r), _corners(q, 2 * r, 2 * r, 0)))
        for a, b in pc.holes:                             # nor over a buttonhole
            pts += _dense([np.asarray(a) + off, np.asarray(b) + off])
            q = _bar(np.asarray(a) + off, np.asarray(b) + off)
            self._boxes.append(((q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max()), q))
        ctx = {}
        self.groups.append(Group(pc, off, piece_items(pc, off, ctx, self.up), MplPath(seam), np.array(pts), ctx))

    def grain(self, pc):
        """Where the grain arrow of a piece is drawn (its ends, in the piece's own mm), or None."""
        for g in self.groups:
            if g.pc is pc and g.grain is not None:
                return g.grain[0] - g.off, g.grain[1] - g.off
        return pc.grain

    # ---------------------------------------------------------------- constraints

    def _cells_ok(self, lo, hi):
        """Which boxes (their corners lo, hi: n x 2) lie on one page, clear of its header."""
        ok = np.zeros(len(lo), bool) if self.cells is not None else np.ones(len(lo), bool)
        for cx0, cy0, cx1, cy1 in self.cells or ():
            ok |= (cx0 + PAD <= lo[:, 0]) & (hi[:, 0] <= cx1 - PAD) & (cy0 + PAD <= lo[:, 1]) & (hi[:, 1] <= cy1 - PAD)
        if self.cells is not None:
            for rx0, ry0, rx1, ry1 in self.reserved:
                ok &= ~((lo[:, 0] < rx1) & (hi[:, 0] > rx0) & (lo[:, 1] < ry1) & (hi[:, 1] > ry0))
        return ok

    def _free(self, C, lo, hi):
        """Which of these quads (n x 4 x 2) are on nothing that is placed."""
        ok = np.ones(len(C), bool)
        for (bx0, by0, bx1, by1), q in self._boxes:
            k = np.where(ok & (lo[:, 0] < bx1) & (hi[:, 0] > bx0) & (lo[:, 1] < by1) & (hi[:, 1] > by0))[0]
            if not len(k):
                continue
            apart = np.zeros(len(k), bool)                        # as _sat: an axis on which they do not meet
            for i in range(2):                                    # (both are rectangles: two sides of each say it all)
                e = q[i + 1] - q[i]
                n = np.array([-e[1], e[0]])
                a, b = C[k] @ n, q @ n
                apart |= (a.max(axis=1) < b.min()) | (b.max() < a.min(axis=1))
                e = C[k, i + 1] - C[k, i]
                n = np.column_stack([-e[:, 1], e[:, 0]])
                a, b = np.einsum("nij,nj->ni", C[k], n), n @ q.T
                apart |= (a.max(axis=1) < b.min(axis=1)) | (b.max(axis=1) < a.min(axis=1))
            ok[k[~apart]] = False
        return ok

    @staticmethod
    def _probe(cs):
        return np.vstack([cs, (cs + np.roll(cs, -1, axis=0)) / 2, cs.mean(axis=0)])

    @staticmethod
    def _clutter(P, al, up, w, h, pts):
        """How many of these points lie under a text of w x h at each of the places P (n x 2)."""
        a, u = (pts @ al)[None, :] - (P @ al)[:, None], (pts @ up)[None, :] - (P @ up)[:, None]
        return ((np.abs(a) < w / 2 + 1) & (np.abs(u) < h / 2 + 1)).sum(axis=1)

    def _best(self, cands, w, h, path, pts, inside, outside=False, off=None):
        """The cheapest free place: (cost, centre, rot, corners). off: points it must not cover. The candidates are looked at in the order of
        their cost, a block at a time."""
        if not cands:
            return None
        cost = np.array([c[2] for c in cands], float)
        order = np.argsort(cost, kind="stable")
        P, turn = np.array([c[0] for c in cands], float)[order], np.array([c[1] for c in cands], float)[order]
        cost = cost[order]
        W2, H2 = w / 2 + SEP, h / 2 + SEP
        best = None
        for i in range(0, len(P), 96):
            if best is not None and cost[i] >= best[0]:
                break
            p, rot, total = P[i:i + 96], turn[i:i + 96], cost[i:i + 96].copy()
            r = np.radians(rot)
            al, up = np.column_stack([np.cos(r), -np.sin(r)]), np.column_stack([-np.sin(r), -np.cos(r)])
            C = np.stack([p - al * W2 - up * H2, p + al * W2 - up * H2, p + al * W2 + up * H2, p - al * W2 + up * H2], axis=1)
            lo, hi = C.min(axis=1), C.max(axis=1)
            ok = self._cells_ok(lo, hi)
            if ok.any():
                ok &= self._free(C, lo, hi)

            def under(points):
                """(_clutter for the places that are left, whichever way each is turned)"""
                out = np.zeros(len(p), int)
                for t in np.unique(rot[ok]):
                    k = np.where(ok & (rot == t))[0]
                    out[k] = self._clutter(p[k], al[k[0]], up[k[0]], w, h, points)
                return out
            if off is not None and len(off) and ok.any():
                ok &= under(off) == 0
            k = np.where(ok)[0]
            if len(k) and (inside or outside):                    # corners, middles of the sides, the middle
                pr = np.concatenate([C[k], (C[k] + np.roll(C[k], -1, axis=1)) / 2, C[k].mean(axis=1, keepdims=True)], axis=1)
                if inside:
                    ok[k] &= path.contains_points(pr.reshape(-1, 2)).reshape(len(k), 9).all(axis=1)
                for q in self.cuts if outside else ():
                    ok[k] &= ~q.contains_points(pr.reshape(-1, 2)).reshape(len(k), 9).any(axis=1)
            if not ok.any():
                continue
            if not outside:
                total += CLUTTER * under(pts)
            total[~ok] = np.inf
            b = int(np.argmin(total))
            if best is None or total[b] < best[0]:
                best = (float(total[b]), p[b], rot[b], C[b])
        return best

    # ---------------------------------------------------------------- solving

    def _put(self, it, text, bold, italic, fs, c, rot, cs, ctx, leader=None):
        d = dict(kind=it.kind, text=text, bold=bold, italic=italic, fs=fs, c=np.asarray(c, float),
                 rot=rot, corners=cs, circle=it.circle, color=it.color, leader=leader)
        self.placed.append(d)
        self._boxes.append(((cs[:, 0].min(), cs[:, 1].min(), cs[:, 0].max(), cs[:, 1].max()), cs))
        if it.key:
            w, h = text_size(text, fs, bold, italic)
            ctx[it.key] = dict(c=d["c"], rot=rot, w=w, h=h, fs=fs)

    def _sizes(self, it):
        fs, out = it.fs, []
        while fs > it.min_fs:
            out.append(fs)
            fs *= 0.88
        out.append(it.min_fs)
        while out[-1] > it.last_fs:
            out.append(max(it.last_fs, out[-1] * 0.88))
        return out

    def _dims(self, it, text, fs, bold, italic):
        w, h = text_size(text, fs, bold, italic)
        if it.circle:
            w = h = max(w, h) * 1.45
        return w, h

    def _find(self, it, g, off, least=0.0):
        """The first place at the largest size: (text, bold, italic, fs, best), or None. least: no smaller than this (pt)."""
        for within in ((True, False) if it.inside == "prefer" else (it.inside,)):
            for fs in self._sizes(it):
                if fs < least:
                    break
                for text, bold, italic, tag in it.variants:
                    w, h = self._dims(it, text, fs, bold, italic)
                    b = self._best(it.gen(w, h, tag, g.ctx), w, h, g.path, g.pts, within, off=off)
                    if b:
                        return text, bold, italic, fs, b
        return None

    def _move_grain(self, g, box):
        """Room for the grain arrow away from box (corners) and from what is placed: its two ends, in the same direction, or None."""
        g0, g1 = g.grain
        L = math.hypot(*(g1 - g0))
        d = (g1 - g0) / L
        side = np.array([-d[1], d[0]])
        S = g.path.vertices
        lo, hi = (S @ d).min(), (S @ d).max()
        t = np.arange(lo + 3.0, hi - 3.0, 3.0)
        mid = (g0 + g1) / 2
        boxes = [box] + [q for _, q in self._boxes]
        best = None
        for s in np.arange((S @ side).min() + 6.0, (S @ side).max() - 5.0, 6.0):
            line = side * s + d * t[:, None]
            ok = g.path.contains_points(line)
            for e in (side * 6.0, -side * 6.0):
                ok &= g.path.contains_points(line + e)
            for q in boxes:                                       # 3 mm clear of every label
                c, al, up = q.mean(axis=0), unit(q[1] - q[0]), unit(q[2] - q[1])
                a, u = np.abs((line - c) @ al), np.abs((line - c) @ up)
                ok &= ~((a < math.hypot(*(q[1] - q[0])) / 2 + 3) & (u < math.hypot(*(q[2] - q[1])) / 2 + 3))
            for run in np.split(np.arange(len(t)), np.where(np.diff(ok.astype(int)) != 0)[0] + 1):
                if not len(run) or not ok[run[0]]:
                    continue
                a, b = t[run[0]], t[run[-1]]
                if b - a > L:                                     # as long as it was, as near to its place as that goes
                    a = min(max(mid @ d - L / 2, a), b - L)
                    b = a + L
                score = (b - a) - 0.15 * abs(s - mid @ side)
                if best is None or score > best[0]:
                    best = (score, b - a, side * s + d * a, side * s + d * b)
        return best[2:] if best is not None and best[1] >= max(LEAST_ARROW, 0.4 * L) else None

    def _title(self, it, g):
        """The name of the piece: beside the grain arrow, or the arrow makes room for it."""
        beside = self._find(it, g, g.hard, SHRINK * it.fs)
        if beside is None and g.grain is not None:
            free = self._find(it, g, g.places, SHRINK * it.fs) or self._find(it, g, g.places)
            beside = self._find(it, g, g.hard)
            if free is not None and (beside is None or free[3] > beside[3]):
                to = self._move_grain(g, free[4][3])
                if to is not None:
                    g.set_grain(to)
                    return free
        return beside or self._find(it, g, None)

    def _place(self, it, g):
        path, pts, ctx = g.path, g.pts, g.ctx
        ctx["arrow"] = g.grain
        got = self._find(it, g, np.vstack([g.hard, g.soft]), 0.85 * it.fs) if len(g.soft) else None
        got = got or (self._title(it, g) if it.kind == "id" else self._find(it, g, g.hard) or self._find(it, g, None))
        if got:
            text, bold, italic, fs, b = got
            return self._put(it, text, bold, italic, fs, b[1], b[2], b[3], ctx)
        if it.fail == "drop" or it.anchor is None:
            self.dropped.append(it.variants[0][0])
            return
        text, bold, italic, tag = it.variants[-1]
        fs = max(it.last_fs, min(it.fs, 9.0 if self.up == 1.0 else LEAST))
        w, h = self._dims(it, text, fs, bold, italic)
        a = np.asarray(it.anchor, float)
        if it.fail == "callout":
            # beside the piece, clear of every piece, with a leader back to the anchor
            cands = []
            for gx in np.arange(-160, 161, 8.0):
                for gy in np.arange(-160, 161, 8.0):
                    cands.append((a + [gx, gy], 0, math.hypot(gx, gy)))
            b = self._best(cands, w, h, path, pts, False, outside=True)
            if b:
                cs = _corners(b[1], w, h, 0)
                pr = self._probe(cs)[:8]
                start = pr[np.argmin(np.hypot(*(pr - a).T))]
                return self._put(it, text, bold, italic, fs, b[1], b[2], b[3], ctx, leader=(start, a))
        # last resort: at the anchor, pushed onto one page
        rot = it.gen(w, h, tag, ctx)[0][1] if it.gen(w, h, tag, ctx) else 0
        cs = _corners(a, w, h, rot)
        if self.cells is not None:
            cell = min(self.cells, key=lambda q: max(q[0] - a[0], a[0] - q[2], 0) +
                       max(q[1] - a[1], a[1] - q[3], 0))
            x0, y0 = cs.min(axis=0)
            x1, y1 = cs.max(axis=0)
            sh = np.array([max(cell[0] + PAD - x0, 0) + min(cell[2] - PAD - x1, 0),
                           max(cell[1] + PAD - y0, 0) + min(cell[3] - PAD - y1, 0)])
            a, cs = a + sh, cs + sh
        self._put(it, text, bold, italic, fs, a, rot, cs, ctx)

    def solve(self):
        for g in self.groups:
            for it in g.items:
                self._place(it, g)
        return self.placed

    # ---------------------------------------------------------------- drawing

    def draw(self, ax, ox=0.0, oy=0.0, view=None):
        """Draw the placed labels shifted by (ox, oy); view = (x0, y0, x1, y1) in sheet mm
        leaves out the ones that are not on this page."""
        halo = [pe.withStroke(linewidth=2.2 * self.up, foreground="white")]
        beside = "white" if self.ground == "black" else None      # a label beside its piece, on a dark ground
        for d in self.placed:
            cs = d["corners"]
            if view is not None and (cs[:, 0].max() < view[0] or cs[:, 0].min() > view[2] or
                                     cs[:, 1].max() < view[1] or cs[:, 1].min() > view[3]):
                continue
            x, y = d["c"][0] + ox, d["c"][1] + oy
            if d["leader"] is not None:
                s, a = d["leader"]
                ax.plot([s[0] + ox, a[0] + ox], [s[1] + oy, a[1] + oy], color=(0.3, 0.3, 0.3),
                        lw=0.5, zorder=5)
                ax.plot([a[0] + ox], [a[1] + oy], marker="o", ms=2.2, color=(0.3, 0.3, 0.3), zorder=5)
            out = beside if d["leader"] is not None else None
            kw = dict(color=out or d["color"], fontsize=d["fs"], rotation=d["rot"], ha="center", va="center",
                      rotation_mode="anchor", zorder=6, linespacing=LS,
                      fontweight="bold" if d["bold"] else "normal",
                      style="italic" if d["italic"] else "normal")
            if d["circle"]:
                ax.text(x, y, d["text"], bbox=dict(boxstyle="circle,pad=0.15", facecolor="white",
                                                   edgecolor="black", lw=0.8 * self.up), **kw)
            else:
                ax.text(x, y, d["text"], path_effects=[] if out else halo, **kw)


# ------------------------------------------------------------------ the labels of one piece

def _slide(run, offsets, step=4.0):
    """Candidate generator: text parallel to the polyline `run`, its centre `off` mm to the
    side (signed, along (ty, -tx)), sliding from the middle of the run toward its ends."""
    run = [np.asarray(p, float) for p in run]
    L = plen(run)

    def gen(w, h, tag, ctx):
        out = []
        room = max(0.0, L / 2 - w / 2 - 4)
        ss = [0.0]
        k = step
        while k <= room:
            ss += [k, -k]
            k += step
        for s in ss:
            p = point_at(run, L / 2 + s)
            q = point_at(run, min(L, L / 2 + s + 2.0))
            q0 = point_at(run, max(0.0, L / 2 + s - 2.0))
            t = unit(q - q0)
            n = np.array([t[1], -t[0]])
            rot = _upright(math.degrees(math.atan2(-t[1], t[0])))
            for j, off in enumerate(offsets):
                # a taller text block sits further in, so its near edge keeps the distance
                d = off + math.copysign(max(0.0, h / 2 - 3), off)
                out.append((p + n * d, rot, abs(s) * 0.5 + j * 6.0))
        return out
    return gen


def _near(anchor, rot, along=80.0, across=16.0, step=4.0):
    anchor = np.asarray(anchor, float)

    def gen(w, h, tag, ctx):
        al, up = _axes(rot)
        out = []
        for i in np.arange(-along, along + 0.1, step):
            for j in np.arange(-across, across + 0.1, step):
                out.append((anchor + al * i + up * j, rot, abs(i) * 0.6 + abs(j) * 1.5))
        return out
    return gen


def piece_items(pc, off, ctx, up=1.0):
    """Label items of a piece placed at `off` on the sheet, most constrained first. up: how much bigger than on paper."""
    def Item(*a, **k):
        return globals()["Item"](*a, up=up, **k)
    T = lambda p: np.asarray(p, float) + off
    items = []
    seam = np.array(pc.seam)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    bx0, bx1, by0, by1 = pc.bbox
    short = min(bx1 - bx0, by1 - by0)
    big = short >= 90

    # notch letters: beside their notch, just inside the seam line
    for npnt, letter, double in pc.notches:
        if not letter:
            continue
        at, u, nrm, _ = pc.tick(npnt)
        base = T(at - nrm * (15 if big else 11) * (1.0 + 0.3 * (up - 1.0)))

        def gen(w, h, tag, ctx, base=base, u=u, nrm=nrm):
            return [(base + u * s - nrm * d, 0, abs(s) + d) for d in (0, 6, 12) for s in (0, 12, -12, 24, -24, 36, -36, 48, -48)]
        items.append(Item("notch", [(letter, True, False, None)], 15 if big else 11, gen,
                          inside="prefer", fail="force", anchor=base, circle=True, min_fs=9))

    # PLACE ON FOLD along every fold edge
    for a, b in pc.fold:
        a, b = np.asarray(a, float), np.asarray(b, float)
        if math.hypot(*(b - a)) <= 60:
            continue
        t = unit(b - a)
        s_in = -sgn                     # inward = -sgn * (ty, -tx)
        items.append(Item("fold", [("PLACE ON FOLD", True, False, None)], 15 if big else 11,
                          _slide([T(a), T(b)], [s_in * (9 if big else 7) * up]), fail="force",
                          anchor=T((a + b) / 2), min_fs=8))

    # GRAIN beside the arrow, once the title has its place
    word = None
    if pc.grain is not None:
        word = Item("grain", [("GRAIN", False, False, None)], 12, None, fail="drop", min_fs=8)

        def beside(w, h, tag, ctx):                       # (the arrow may have moved)
            return _slide(ctx["arrow"], [7 * up, -7 * up, 12 * up, -12 * up])(w, h, tag, ctx)
        word.gen = beside

    # the garment's own notes (POCKET, WAIST, CF ...): close to where they were drafted
    for p, txt, size, r in pc.texts:
        fs = size * 1.1
        w, h = text_size(txt, fs * up)
        al, high = _axes(r)
        c = T(p) + al * w / 2 + high * 0.36 * fs * up * PT
        items.append(Item("note", [(txt, False, False, None)], fs, _near(c, r), fail="callout",
                          anchor=c, min_fs=8))

    # the ID block: anywhere inside the piece, as close to label_at as it can be
    lab = pc.label_at if pc.label_at is not None else np.mean(seam, axis=0)
    lab = T(lab)
    full = "\n".join([pc.garment, "%s  %s" % (pc.id, pc.name)] + cut_lines(pc.cuts))
    compact = "\n".join([pc.garment, "%s  %s" % (pc.id, pc.name), pc.cut_text(short=True)])
    r0 = pc.label_rot
    r1 = -90 if r0 == 0 else 0
    variants = [(full, True, False, r0), (compact, True, False, r0),
                (full, True, False, r1), (compact, True, False, r1)]
    if short < 160:
        variants = [variants[1], variants[3]]
    seam_path = MplPath(seam + off)
    gx, gy = np.meshgrid(np.arange(bx0, bx1 + 1, 8.0), np.arange(by0, by1 + 1, 8.0))
    grid = np.column_stack([gx.ravel(), gy.ravel()]) + off
    grid = np.vstack([lab[None, :], grid[seam_path.contains_points(grid)]])
    gcost = np.hypot(*(grid - lab).T)

    def gen_id(w, h, tag, ctx):
        pen = 0.0 if tag == r0 else 25.0
        return [(grid[i], tag, gcost[i] + pen) for i in range(len(grid))]
    id_fs = 22 if short >= 200 else (18 if short >= 120 else (13 if short >= 70 else 10))
    items.append(Item("id", variants, id_fs, gen_id, fail="callout", anchor=lab, key="id", min_fs=8))
    if word is not None:
        items.append(word)

    def attach(side):
        """Above (+1) or below (-1) the ID block, same direction; else anywhere in the piece."""
        def gen(w, h, tag, ctx):
            blk = ctx.get("id")
            if not blk:
                return []
            al, high = _axes(blk["rot"])
            out = []
            for sd in (side, -side):
                for j in range(0, 9):
                    for i in range(-10, 11):
                        d = blk["h"] / 2 + 2.5 + h / 2 + j * 5
                        out.append((blk["c"] + high * sd * d + al * i * 6, blk["rot"],
                                    j * 5 + abs(i) * 3 + (0 if sd == side else 30)))
            for i in range(len(grid)):
                out.append((grid[i], blk["rot"], 120 + float(np.hypot(*(grid[i] - blk["c"])))))
            return out
        return gen

    stamp = getattr(pc, "stamp", None)
    if stamp:
        items.append(Item("stamp", [(stamp, False, False, None)], 8.5, attach(+1), fail="drop"))
    if pc.info:
        items.append(Item("info", [("\n".join(pc.info), False, False, None)], 10, attach(-1),
                          fail="drop"))

    # what each edge is sewn to, and in which step: along the edge, inside the seam line
    if short >= 70:
        inset = min(14.0, max(8.0, short * 0.12)) * up
        for e, joins in pc.joins.items():
            runs = pc.edge_runs(e)
            if not runs:
                continue
            run = max(runs, key=plen)
            if plen(run) < 80:
                continue
            what = ", ".join(j.replace("STEP", "step") for j in joins)
            run_s = [T(p) for p in run]
            slide = _slide(run_s, [-sgn * inset, -sgn * (inset + 9), -sgn * (inset + 22)])
            mid = point_at(run_s, plen(run_s) / 2)

            def gen(w, h, tag, ctx, slide=slide, mid=mid):
                # along the edge; failing that, level, anywhere within reach of the edge's middle
                out = slide(w, h, tag, ctx)
                d = np.hypot(*(grid - mid).T)
                out += [(grid[i], 0, 70 + d[i]) for i in np.where(d < 110)[0]]
                return out
            items.append(Item("edge", [("%s: %s" % (e.upper(), what), False, True, None),
                                       ("%s:\n%s" % (e.upper(), what), False, True, None)],
                              10.5 if big else 9, gen, fail="drop", color=(0.15, 0.15, 0.15)))
    return items


# ------------------------------------------------------------------ the test

def _core(d):
    """What a placed label covers, without the room kept round it."""
    w, h = text_size(d["text"], d["fs"], d["bold"], d["italic"])
    return _corners(d["c"], *((max(w, h) * 1.35,) * 2 if d["circle"] else (w, h * 0.8)), d["rot"])


def _bar(a, b, room=0.0):
    """What a buttonhole covers: its line with a bar at each end."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    return _corners((a + b) / 2, np.hypot(*d) + 2 * room, 8.0 + 2 * room, -math.degrees(math.atan2(d[1], d[0])))


def _across(q, lines):
    """Do any of these lines run through the box q?"""
    path = MplPath(q)
    return any(path.contains_points(_dense([np.asarray(p, float) for p in line], 1.0)).any() for line in lines)


def _on_lines(pc, lay, say, how):
    """Words across the grain arrow or a placement: a fault on a piece over 150 mm wide, else only counted."""
    x0, x1, y0, y1 = pc.bbox
    grain = [lay.grain(pc)] if pc.grain is not None else []
    places = [line for line, st in pc.lines if st in KEEP_OFF]
    n = 0
    for d in lay.placed:
        q = _core(d)
        for what, lines in (("the grain arrow", grain), ("a placement", places)):
            if d["leader"] is None and _across(q, lines):
                if min(x1 - x0, y1 - y0) > 150:
                    say("%r is across %s (%s)" % (d["text"][:20], what, how))
                else:
                    n += 1
    if grain:
        a, b = (np.asarray(p, float) for p in grain[0])
        d0, d1 = unit(np.asarray(pc.grain[1], float) - np.asarray(pc.grain[0], float)), unit(b - a)
        if abs(d0 @ d1 - 1) > 1e-9 or not MplPath(np.asarray(pc.seam)).contains_points([a, b]).all():
            say("the grain arrow is turned or off the piece (%s)" % how)
    return n


def _faults(job):
    """(pieces, labels, faults) of one garment as it is projected, with a buttonhole and a button put on by hand."""
    import wardrobe as W
    import designer
    import parts
    key, who = job
    raw, m = W.load_measurements(who)
    bad, n, small = [], 0, 0
    M = designer.Model(raw, m, key)
    host = next((p.name for p in M.G.pieces if parts.host_of(M.G, p.name)), None)
    if host:
        S = np.asarray(M.piece(host).seam, float)
        for kind, dx, kw in (("hole", 0.0, {"rot": 90}), ("button", 45.0, {}), ("hole", -45.0, {})):
            M.add_part(M.new_part(kind, **kw), host, (S.min(axis=0) + S.max(axis=0)) / 2 + [dx, 0.0])
        if not M.edits:
            bad.append("%s: no buttonhole fits on the %s" % (key, host))
    G = M.G
    for pc in G.pieces:
        say = lambda t: bad.append("%s %s %s: %s" % (key, pc.id, pc.name, t))
        x0, x1, y0, y1 = pc.bbox
        lay = Layout([(x0 - 20, y0 - 20, x1 + 20, y1 + 20)], up=PROJECT, ground="black")
        lay.add_piece(pc, 0, 0)
        cut, D = lay.cuts[0], lay.solve()
        n += len(D)
        printed = Layout()
        printed.add_piece(pc, 0, 0)
        printed.solve()
        small += _on_lines(pc, lay, say, "projected") + _on_lines(pc, printed, say, "on paper")
        boxes = [_core(d) for d in D]
        for k, (d, b) in enumerate(zip(D, boxes)):
            for c, e in zip(boxes[:k], D):
                if _sat(b, c):
                    say("%r is on %r" % (d["text"][:20], e["text"][:20]))
            if d["leader"] is None and not cut.contains_points(b).all():
                say("%r runs off the piece" % d["text"][:20])
            if any(_sat(b, np.asarray(p) + 0.9 * r * np.array([(1, 0), (0, 1), (-1, 0), (0, -1)])) for p, r in pc.buttons):
                say("%r is on a button" % d["text"][:20])
            if any(_sat(b, _bar(p, q)) for p, q in pc.holes):
                say("%r is on a buttonhole" % d["text"][:20])
        if [d["text"] for d in D if d["circle"]] != [q[1] for q in pc.notches if q[1]]:
            say("a match letter is missing")
        if not any(d["kind"] == "id" for d in D):
            say("no name")
        # a notch is snipped at the cut line: there it has to be straight across from its place on the seam
        S = np.asarray(pc.seam)
        for p, letter, double in pc.notches:
            q, u, out, far = pc.tick(p)
            on = MplPath(np.asarray(pc.cutline)).contains_points([q + out * (far - 0.3), q + out * (far + 0.3)])
            ab = np.roll(S, -1, axis=0) - S
            L = np.hypot(*ab.T)
            t = np.clip(((q - S) * ab).sum(axis=1) / np.maximum(L * L, 1e-9), 0, 1)
            gap = np.hypot(*(S + ab * t[:, None] - q).T)
            sides = [k for k in np.where(gap < 0.5)[0] if L[k] > 20]          # the straight edges it lies on
            if len(sides) == 1 and min(t[sides[0]], 1 - t[sides[0]]) * L[sides[0]] > 1 and abs(ab[sides[0]] @ out) / L[sides[0]] > 0.02:
                say("notch %s is not square to its edge" % letter)
            if far > 1 and (not on[0] or on[1]):
                say("notch %s does not end at the cut line" % letter)
        if pc.grain is not None and not MplPath(S).contains_points(np.asarray(pc.grain)).all():
            say("the grain arrow runs off the piece")
    return len(G.pieces), n, bad, small


def selftest():
    import concurrent.futures
    import os
    from garments import BUILDERS
    from live import one_thread
    here = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
    women = ("skirt", "blouse", "dress", "womens_pants", "womens_shirt", "muslin_bodice")
    with one_thread(), concurrent.futures.ProcessPoolExecutor(3) as ex:
        R = list(ex.map(_faults, [(k, os.path.join(here, ("womens" if k in women else "mens") + "_sample.json")) for k in BUILDERS]))
    bad = [b for r in R for b in r[2]]
    ok = not bad
    print("  [%s] projected: %d pieces of %d garments, %d labels, none on another, on a button or a buttonhole, none off its piece; every match letter "
          "and name is there; notches are square to their edge and end at the cut line; grain arrows stay inside; projected and on paper no word is across "
          "a grain arrow or a placement on a piece over 150 mm wide (%d times on the small ones)%s" % (
              "PASS" if ok else "FAIL", sum(r[0] for r in R), len(R), sum(r[1] for r in R), sum(r[3] for r in R), "" if ok else ": " + "; ".join(bad[:8])))
    print("HEADLESS " + ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    print(__doc__)
