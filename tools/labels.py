#!/usr/bin/env python3
"""
labels.py — where the words go on a PRINTED pattern (paper.py).

The projector renders (wardrobe.draw_piece) put every label at a fixed spot. On paper the
sheet is cut into pages, so a fixed spot is often on a join, under a page number, or on top
of another label. Here every label is an item with a preferred spot and some freedom, and a
small solver places them one by one so that

    * a label lies completely on ONE page (never across a join, never in the unprinted
      strip between two pages),
    * it keeps clear of the page number / header of that page and of every other label,
    * it stays inside its piece and off the piece's own lines where it can,
    * it shrinks (down to MIN_FS) before it gives up any of that.

When a label cannot be placed inside its piece at all (tiny pieces), it goes beside the
piece with a thin leader line; an edge label that fits nowhere is left out (the booklet has
the same information). Labels have no white box: a thin white halo keeps them readable
where a line passes under them, and nothing else is hidden.

    lay = Layout(cells, reserved)        # cells: printable frame of every page, sheet mm
    lay.add_piece(pc, dx, dy)            # for every placed piece
    lay.solve()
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
CLUTTER = 8.0            # cost (mm of displacement) per 5 mm of line under a label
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


class Item:
    def __init__(self, kind, variants, fs, gen, inside=True, fail="drop", min_fs=MIN_FS,
                 anchor=None, circle=False, color="black", key=None):
        self.kind = kind
        self.variants = variants      # [(text, bold, italic, tag)]; tag is passed to gen
        self.fs, self.min_fs = fs, min(min_fs, fs)
        self.gen = gen                # gen(w, h, tag, ctx) -> [(centre, rot, cost)]
        self.inside = inside
        self.fail = fail              # drop | callout | force
        self.anchor = anchor
        self.circle = circle
        self.color = color
        self.key = key


class Layout:
    def __init__(self, cells=None, reserved=()):
        self.cells = [tuple(c) for c in cells] if cells else None
        self.reserved = [tuple(r) for r in reserved]
        self.groups = []              # (items, seam path, clutter points, ctx)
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
        for p, r in pc.buttons:
            pts.append(np.asarray(p) + off)
        for a, b in pc.holes:
            pts += _dense([np.asarray(a) + off, np.asarray(b) + off])
        ctx = {}
        self.groups.append((piece_items(pc, off, ctx), MplPath(seam), np.array(pts), ctx))

    # ---------------------------------------------------------------- constraints

    def _cell_ok(self, cs):
        if self.cells is None:
            return True
        x0, y0 = cs.min(axis=0)
        x1, y1 = cs.max(axis=0)
        for cx0, cy0, cx1, cy1 in self.cells:
            if cx0 + PAD <= x0 and x1 <= cx1 - PAD and cy0 + PAD <= y0 and y1 <= cy1 - PAD:
                for rx0, ry0, rx1, ry1 in self.reserved:
                    if x0 < rx1 and x1 > rx0 and y0 < ry1 and y1 > ry0:
                        return False
                return True
        return False

    def _free(self, cs):
        x0, y0 = cs.min(axis=0)
        x1, y1 = cs.max(axis=0)
        for (bx0, by0, bx1, by1), q in self._boxes:
            if x0 < bx1 and x1 > bx0 and y0 < by1 and y1 > by0 and _sat(cs, q):
                return False
        return True

    @staticmethod
    def _probe(cs):
        return np.vstack([cs, (cs + np.roll(cs, -1, axis=0)) / 2, cs.mean(axis=0)])

    def _clutter(self, c, w, h, rot, pts):
        al, up = _axes(rot)
        d = pts - c
        return int(((np.abs(d @ al) < w / 2 + 1) & (np.abs(d @ up) < h / 2 + 1)).sum())

    def _best(self, cands, w, h, path, pts, inside, outside=False):
        best = None
        for c, rot, cost in sorted(cands, key=lambda t: t[2]):
            if best is not None and cost >= best[0]:
                break
            cs = _corners(c, w + 2 * SEP, h + 2 * SEP, rot)
            if not self._cell_ok(cs) or not self._free(cs):
                continue
            pr = self._probe(cs)
            if inside and not path.contains_points(pr).all():
                continue
            if outside and any(p.contains_points(pr).any() for p in self.cuts):
                continue
            total = cost + (0 if outside else CLUTTER * self._clutter(c, w, h, rot, pts))
            if best is None or total < best[0]:
                best = (total, c, rot, cs)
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
        return out + [it.min_fs]

    def _dims(self, it, text, fs, bold, italic):
        w, h = text_size(text, fs, bold, italic)
        if it.circle:
            w = h = max(w, h) * 1.45
        return w, h

    def _place(self, it, path, pts, ctx):
        for fs in self._sizes(it):
            for text, bold, italic, tag in it.variants:
                w, h = self._dims(it, text, fs, bold, italic)
                b = self._best(it.gen(w, h, tag, ctx), w, h, path, pts, it.inside)
                if b:
                    return self._put(it, text, bold, italic, fs, b[1], b[2], b[3], ctx)
        if it.fail == "drop" or it.anchor is None:
            self.dropped.append(it.variants[0][0])
            return
        text, bold, italic, tag = it.variants[-1]
        fs = max(it.min_fs, min(it.fs, 9.0))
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
        for items, path, pts, ctx in self.groups:
            for it in items:
                self._place(it, path, pts, ctx)
        return self.placed

    # ---------------------------------------------------------------- drawing

    def draw(self, ax, ox=0.0, oy=0.0, view=None):
        """Draw the placed labels shifted by (ox, oy); view = (x0, y0, x1, y1) in sheet mm
        leaves out the ones that are not on this page."""
        halo = [pe.withStroke(linewidth=2.2, foreground="white")]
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
            kw = dict(color=d["color"], fontsize=d["fs"], rotation=d["rot"], ha="center", va="center",
                      rotation_mode="anchor", zorder=6, linespacing=LS,
                      fontweight="bold" if d["bold"] else "normal",
                      style="italic" if d["italic"] else "normal")
            if d["circle"]:
                ax.text(x, y, d["text"], bbox=dict(boxstyle="circle,pad=0.15", facecolor="white",
                                                   edgecolor="black", lw=0.8), **kw)
            else:
                ax.text(x, y, d["text"], path_effects=halo, **kw)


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


def piece_items(pc, off, ctx):
    """Label items of a piece placed at `off` on the sheet, most constrained first."""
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
        i = int(np.argmin(np.hypot(*(seam - npnt).T)))
        u = unit(pc.seam[(i + 1) % len(pc.seam)] - pc.seam[i - 1])
        nrm = sgn * np.array([u[1], -u[0]])
        base = T(npnt - nrm * (15 if big else 11))

        def gen(w, h, tag, ctx, base=base, u=u):
            return [(base + u * s, 0, abs(s)) for s in (0, 12, -12, 24, -24, 36, -36, 48, -48)]
        items.append(Item("notch", [(letter, True, False, None)], 15 if big else 11, gen,
                          inside=False, fail="force", anchor=base, circle=True, min_fs=9))

    # PLACE ON FOLD along every fold edge
    for a, b in pc.fold:
        a, b = np.asarray(a, float), np.asarray(b, float)
        if math.hypot(*(b - a)) <= 60:
            continue
        t = unit(b - a)
        s_in = -sgn                     # inward = -sgn * (ty, -tx)
        items.append(Item("fold", [("PLACE ON FOLD", True, False, None)], 15 if big else 11,
                          _slide([T(a), T(b)], [s_in * (9 if big else 7)]), fail="force",
                          anchor=T((a + b) / 2), min_fs=8))

    # GRAIN beside the arrow
    if pc.grain is not None:
        g0, g1 = pc.grain
        items.append(Item("grain", [("GRAIN", False, False, None)], 12,
                          _slide([T(g0), T(g1)], [7, -7, 12, -12]), fail="drop", min_fs=8))

    # the garment's own notes (POCKET, WAIST, CF ...): close to where they were drafted
    for p, txt, size, r in pc.texts:
        fs = size * 1.1
        w, h = text_size(txt, fs)
        al, up = _axes(r)
        c = T(p) + al * w / 2 + up * 0.36 * fs * PT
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

    def attach(side):
        """Above (+1) or below (-1) the ID block, same direction; else anywhere in the piece."""
        def gen(w, h, tag, ctx):
            blk = ctx.get("id")
            if not blk:
                return []
            al, up = _axes(blk["rot"])
            out = []
            for sd in (side, -side):
                for j in range(0, 9):
                    for i in range(-10, 11):
                        d = blk["h"] / 2 + 2.5 + h / 2 + j * 5
                        out.append((blk["c"] + up * sd * d + al * i * 6, blk["rot"],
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
        inset = min(14.0, max(8.0, short * 0.12))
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
