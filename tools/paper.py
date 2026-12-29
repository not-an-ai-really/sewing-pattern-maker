#!/usr/bin/env python3
"""
paper.py — print-at-home PDFs of the wardrobe patterns: tape the pages together and cut
the pieces out like a paper pattern.

    python tools\\paper.py                        # every garment, US Letter
    python tools\\paper.py --only shirt pants     # some garments
    python tools\\paper.py --paper a4             # A4 instead of Letter
    python tools\\paper.py --only shirt --pieces H3 H6
    python tools\\paper.py --paper roll36           # ONE big 1:1 sheet, 36 in wide: copy shop / plotter,
                                                 # and the PDF projector apps (Pattern Projector ...)
    python tools\\paper.py --paper a0               # A0 pages (copy shops that only do A0)
    python tools\\paper.py --selftest

Output: out\\wardrobe\\<garment>\\print\\<garment>_<paper>.pdf, one PDF per garment:

    page 1     how to print (100%, no scaling), a 100 mm / 4 in TEST SQUARE, a page map
    page 2     the page map large (which page holds what) and every piece's pages
    pages 3..  the tiles, in rows: A1 B1 C1 ... then A2 B2 ... Every page has a frame
               line, its ID in the top-left corner, the IDs of its neighbours in the
               margins and a triangle on each frame edge. Pages with nothing on them
               are printed too, marked "nothing on this page", so the IDs run without gaps
               (--no-blanks leaves them out; page 1 and the neighbours' margins name them).

All the pieces of a garment are nested on one virtual sheet (as wide as a few pages) and
that sheet is cut into page-sized tiles, so a piece that spans several pages continues
exactly across the frame line. Assembly (default, no cutting): each page lies ON TOP of
the shaded strip of the page before it, paper edge on the thick line; small grey X marks
straddle every join and run straight when the pages are placed right. --trim: the classic
way, cut the right and bottom margins off. Then cut out the pieces on the heavy black line
(seam allowance included; the thin grey dashes are the stitching line).

Words never cross a join: labels.py places every label of every piece whole on one page,
clear of the page number and of the other labels (it shrinks or moves them, and puts a
label beside a piece with a leader line when the piece is too small to hold it).

The drawing is vector (matplotlib PDF), 1 mm = 1 mm by construction; the test square on
page 1 catches a printer that scaled the page.
"""
import argparse
import json
import copy
import math
import os
import re
import string
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np

from drafting import MM_PER_IN
from garments import BUILDERS
import wardrobe as W
import labels
from version import APP_VERSION

PAPERS = {"letter": (215.9, 279.4), "a4": (210.0, 297.0), "a0": (841.0, 1189.0)}   # mm, portrait
# wide-format rolls: one long page (no taping), cut into several only if longer than ROLL_MAX
ROLLS = {"roll36": 914.4, "roll24": 609.6}
ROLL_MAX = 4800.0    # mm: PDF readers refuse pages over 200 in (5080 mm)
ROLL_MARGIN = 10.0
ROLL_HEAD = 150.0    # mm at the top of a roll page: title, stamp, scale checks
MARGIN = 12.0        # mm kept clear on every edge (printers can't print to the edge)
NOTRIM_MARGIN = 8.0  # no-trim mode: printable margin; also the unprinted strip at each join
OVERLAP = 15.0       # no-trim mode: shaded strip on the right / bottom that the next page lies over


class Geo:
    """Page geometry. mode 'notrim' (default): nothing is cut. Each page's frame starts `m` mm
    from the paper edge and ends at a thick line OVERLAP mm inside the right (bottom) print
    edge; the shaded strip beyond the line is this page's overlap margin. The next page lies
    ON TOP of that strip with its PAPER EDGE on the line, so pages step by the line position
    (pw - m - OVERLAP) and an m-mm strip at every join stays unprinted (it is under the
    blank margin of the page on top). X marks straddle each
    join: when the pages are placed right, both arms of every X run straight across.
    mode 'trim': the classic way, cut the right and bottom margins off and overlap the
    frame lines (stride = frame size)."""

    def __init__(self, paper, mode="notrim", margin=None):
        self.paper, self.mode = paper, mode
        self.pw, self.ph = PAPERS[paper]
        self.m = (NOTRIM_MARGIN if mode == "notrim" else MARGIN) if margin is None else float(margin)
        self.vw, self.vh = self.pw - 2 * self.m, self.ph - 2 * self.m      # printed frame
        self.ov = 0.0
        if mode == "notrim":
            self.ov = OVERLAP
            self.sx, self.sy = self.pw - self.m - self.ov, self.ph - self.m - self.ov  # step = line
            self.vw, self.vh = self.sx - self.m, self.sy - self.m
        else:
            self.sx, self.sy = self.vw, self.vh
GAP = 14.0           # mm between nested pieces on the sheet
X_ARM = 9.0          # mm: half size of the X register marks across each join
X_GREY = (0.6, 0.6, 0.6)
INK = "black"


# ------------------------------------------------------------------ nesting

def turned(pc, k):
    """A copy of piece pc turned k quarter turns clockwise on the page, its words turned with
    it (labels.py keeps them upright). On paper a turn changes nothing: the grain arrow, the
    notches and the fold lines turn with the piece. k = 0 returns pc itself."""
    k %= 4
    if not k:
        return pc
    q = copy.deepcopy(pc)
    c, s_ = ((1, 0), (0, 1), (-1, 0), (0, -1))[k]
    q.transform(lambda p: np.array([c * p[0] - s_ * p[1], s_ * p[0] + c * p[1]]))
    q.texts = [(p, t, sz, r - 90 * k) for p, t, sz, r in q.texts]
    q.label_rot = getattr(q, "label_rot", 0) - 90 * k
    q.turned = 90 * k
    return q


ORDERS = {"area": lambda pc: -(pc.bbox[1] - pc.bbox[0]) * (pc.bbox[3] - pc.bbox[2]),
          "height": lambda pc: -(pc.bbox[3] - pc.bbox[2]),
          "width": lambda pc: -(pc.bbox[1] - pc.bbox[0])}


def shelf_pack(pieces, sheet_w, max_h=20000.0, turns=(0,), order="area", ways=None):
    """Nest the pieces on a sheet `sheet_w` mm wide that grows downward. Same raster + FFT
    fit as the fabric layouts in wardrobe.py: in the given order (largest first by default),
    each piece as high up the sheet as it fits, then as far left; small pieces fall into the
    gaps beside big ones. Pieces are kept 2 raster cells (10 mm) apart. turns: the quarter
    turns a piece may take (0 = as drafted); each piece takes the one that ends highest on
    the sheet. A piece wider than the sheet widens it. Returns ([(piece, dx, dy)], sheet_w,
    sheet_h): dx, dy move the piece (a turned copy, see turned()) to its place. ways: {} shared by several packings of the
    same pieces, so that each is turned and rastered once."""
    sheet_w = max(sheet_w, max(pc.bbox[1] - pc.bbox[0] for pc in pieces) + 3 * W.GAP * W.RES)
    # a mask carries GAP cells of padding on each side; the leading pad may hang off the
    # sheet's left edge, the piece itself never passes sheet_w
    rows, cols = int(sheet_w // W.RES) + W.GAP, int(max_h // W.RES)
    occ = np.zeros((rows, cols), np.float32)          # row = across the sheet, col = down it
    placed, end, ways = [], 0, {} if ways is None else ways       # end: below it nothing is taken, so no piece goes further down than that
    for pc0 in sorted(pieces, key=order if callable(order) else ORDERS[order]):
        best = None
        for k in turns:
            if (id(pc0), k) not in ways:
                pc = turned(pc0, k)
                cut = np.array(pc.cutline)
                lo = cut.min(axis=0)
                ways[id(pc0), k] = pc, W._raster((cut - lo)[:, ::-1]), lo      # packer x = sheet y (down), y = sheet x
        fits = [v for v in (ways[id(pc0), k] for k in turns) if v[1].shape[0] <= rows and v[1].shape[1] <= cols]
        reach = min(cols, end + max([v[1].shape[1] for v in fits] or [0]))
        for (pc, msk, lo), ov in zip(fits, W.overlaps(occ[:, :reach], [v[1] for v in fits])):
            h, w = msk.shape
            cand = np.argwhere(ov < 0.5)
            if not len(cand):
                continue
            i = np.lexsort((cand[:, 0], cand[:, 1] + w, cand[:, 1]))[0]   # highest, then shortest, then leftmost
            r, c = cand[i]
            key = (c + w, c, r)                       # the turn whose piece ends highest
            if best is None or key < best[0]:
                best = (key, pc, msk, r, c, lo)
        if best is None:
            raise RuntimeError("%s does not fit the sheet" % pc0.ref)
        _, pc, msk, r, c, lo = best
        h, w = msk.shape
        occ[r:r + h, c:c + w] += msk
        end = max(end, c + w)
        dx = (r + W.GAP) * W.RES - lo[0]
        dy = (c + W.GAP) * W.RES - lo[1]
        placed.append((pc, dx, dy))
    sheet_w = max([sheet_w] + [pc.bbox[1] + dx for pc, dx, dy in placed])
    sheet_h = max(pc.bbox[3] + dy for pc, dx, dy in placed)
    return placed, sheet_w, sheet_h


def best_pack(pieces, sheet_w, g):
    """The packing (shelf_pack) that prints on the fewest pages: every order with the pieces
    as drafted, and every order with quarter turns allowed. Ties go to the fewest pages
    with something on them, then to pieces as drafted."""
    best, ways = None, {}
    for turns in ((0,), (0, 2), (0, 1, 2, 3)):
        for order in ORDERS:
            placed, w, h = shelf_pack(pieces, sheet_w, turns=turns, order=order, ways=ways)
            cols, rows = page_grid(w, h, g)
            inked = sum(1 for c in range(cols) for r in range(rows) if pieces_on_page(placed, c, r, g))
            score = (cols * rows, inked, len(turns))
            if best is None or score < best[0]:
                best = (score, placed, w, h)
    return best[1:]


def page_grid(sheet_w, sheet_h, g):
    cols = max(1, 1 + int(math.ceil((sheet_w - g.vw) / g.sx - 1e-9)))
    rows = max(1, 1 + int(math.ceil((sheet_h - g.vh) / g.sy - 1e-9)))
    return cols, rows


def col_letter(i):
    letters = string.ascii_uppercase
    return letters[i] if i < 26 else letters[i // 26 - 1] + letters[i % 26]


def page_id(c, r):
    return "%s%d" % (col_letter(c), r + 1)


def pieces_on_page(placed, c, r, g):
    x0, y0 = c * g.sx, r * g.sy
    tile_w, tile_h = g.vw, g.vh
    out = []
    for pc, dx, dy in placed:
        bx0, bx1, by0, by1 = pc.bbox
        if bx0 + dx < x0 + tile_w and bx1 + dx > x0 and by0 + dy < y0 + tile_h and by1 + dy > y0:
            out.append(pc)
    return out


# ------------------------------------------------------------------ pages

def _page(paper):
    pw, ph = PAPERS[paper]
    fig = plt.figure(figsize=(pw / MM_PER_IN, ph / MM_PER_IN))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, pw)
    ax.set_ylim(ph, 0)            # y down, like the pieces
    ax.set_aspect("equal")
    ax.axis("off")
    return fig, ax, pw, ph


HEAD_H = 12.0        # mm: height of the page header band (ID badge + small print), top-left


def _header_lines(G, g, sub=""):
    return "%s  —  %s%s  —  print at 100%%%s" % (
        G.title, g.paper.upper(), ("  —  " + G.stamp) if getattr(G, "stamp", None) else "",
        ("\n" + sub) if sub else "")


def page_cells(g, cols, rows, G=None):
    """(cells, reserved) in sheet mm for labels.Layout: the printed frame of every page, and
    the corner of each that its ID badge and small print need."""
    cells, reserved = [], []
    hw = 60.0
    if G is not None:
        hw = 20.0 + labels.text_size(_header_lines(G, g, "this page goes ON TOP: left edge on AA10, "
                                                   "top edge on AA10"), 6.5)[0]
    for r in range(rows):
        for c in range(cols):
            x0, y0 = c * g.sx, r * g.sy
            cells.append((x0, y0, x0 + g.vw, y0 + g.vh))
            reserved.append((x0, y0, x0 + min(hw, g.vw), y0 + HEAD_H))
    return cells, reserved


def make_layout(g, placed, cols, rows, G):
    """Place every label of every piece on the sheet, page-aware (labels.py)."""
    lay = labels.Layout(*page_cells(g, cols, rows, G))
    for pc, dx, dy in placed:
        lay.add_piece(pc, dx, dy)
    lay.solve()
    return lay


def draw_tile_page(pdf, g, placed, c, r, cols, rows, G, pid_set, lay=None):
    paper = g.paper
    fig, ax, pw, ph = _page(paper)
    fx0, fy0, tw, th = g.m, g.m, g.vw, g.vh
    # the pieces, shifted so this page's origin sits at the frame corner, clipped to the frame
    ox, oy = fx0 - c * g.sx, fy0 - r * g.sy
    view = (c * g.sx, r * g.sy, c * g.sx + tw, r * g.sy + th)
    for pc, dx, dy in placed:
        bx0, bx1, by0, by1 = pc.bbox
        if bx0 + dx > view[2] or bx1 + dx < view[0] or by0 + dy > view[3] or by1 + dy < view[1]:
            continue
        W.draw_piece(ax, pc, dx + ox, dy + oy, paper=True, texts=lay is None, lay=lay)
    if lay is not None:
        lay.draw(ax, ox, oy, view)
    grey = (0.35, 0.35, 0.35)
    pid = page_id(c, r)

    def nbid(cc, rr):
        if not (0 <= cc < cols and 0 <= rr < rows):
            return None
        q = page_id(cc, rr)
        return q if q in pid_set else None

    if g.mode == "notrim":
        # X marks across every join this page touches, at the same sheet positions on both
        # pages; drawn in sheet coordinates and clipped with everything else
        arm = X_ARM
        def X(cx, cy):
            for sgn in (1, -1):
                ax.plot([cx - arm + ox, cx + arm + ox], [cy - sgn * arm + oy, cy + sgn * arm + oy],
                        color=X_GREY, lw=0.45, zorder=4.5)
        for cc in (c - 1, c):                        # vertical joins: left and right of this page
            if 0 <= cc < cols - 1:
                jx = (cc + 1) * g.sx - g.m / 2
                for f in (0.15, 0.5, 0.85):
                    X(jx, r * g.sy + f * g.vh)
        for rr in (r - 1, r):                        # horizontal joins: above and below
            if 0 <= rr < rows - 1:
                jy = (rr + 1) * g.sy - g.m / 2
                for f in (0.15, 0.5, 0.85):
                    X(c * g.sx + f * g.vw, jy)
    clip = plt.Rectangle((fx0, fy0), tw, th, transform=ax.transData)
    W.clip_all(ax, clip)
    if g.mode == "notrim":
        # thick placement lines where the next pages' paper edges go; thin frame elsewhere
        ax.add_patch(plt.Rectangle((fx0, fy0), tw, th, fill=False, edgecolor=(0.6, 0.6, 0.6), lw=0.4))
        right, below = nbid(c + 1, r), nbid(c, r + 1)
        shade = (0.86, 0.86, 0.86)
        bx, by = fx0 + tw, fy0 + th                    # the placement lines
        if right:                                      # overlap margin: the next page lies on it
            ax.add_patch(plt.Rectangle((bx, fy0), g.ov, th + (g.ov if below else 0), facecolor=shade,
                                       edgecolor="none", hatch="////", zorder=0.5))
            ax.text(bx + g.ov / 2, fy0 + th / 2, "%s LIES OVER THIS STRIP  -  its left edge on the line" % right,
                    fontsize=8, rotation=90, ha="center", va="center", fontweight="bold",
                    bbox=dict(boxstyle="square,pad=0.2", facecolor=shade, edgecolor="none"))
        if below:
            ax.add_patch(plt.Rectangle((fx0, by), tw, g.ov, facecolor=shade, edgecolor="none",
                                       hatch="////", zorder=0.5))
            ax.text(fx0 + tw / 2, by + g.ov / 2, "%s LIES OVER THIS STRIP  -  its top edge on the line" % below,
                    fontsize=8, ha="center", va="center", fontweight="bold",
                    bbox=dict(boxstyle="square,pad=0.2", facecolor=shade, edgecolor="none"))
        if right:
            ax.plot([bx] * 2, [fy0, by + (g.ov if below else 0)], color=INK, lw=2.0)
        if below:
            ax.plot([fx0, bx + (g.ov if right else 0)], [by] * 2, color=INK, lw=2.0)
        left, above = nbid(c - 1, r), nbid(c, r - 1)
        hint = []
        if left:
            hint.append("left edge on %s" % left)
        if above:
            hint.append("top edge on %s" % above)
        sub = ("this page goes ON TOP: " + ", ".join(hint)) if hint else "start here"
    else:
        ax.add_patch(plt.Rectangle((fx0, fy0), tw, th, fill=False, edgecolor=INK, lw=0.8))
        t = 4.0
        for (x, y, dx, dy) in ((fx0 + tw / 2, fy0, 0, 1), (fx0 + tw / 2, fy0 + th, 0, -1),
                               (fx0, fy0 + th / 2, 1, 0), (fx0 + tw, fy0 + th / 2, -1, 0)):
            tri = [(x - t * dy, y - t * dx), (x + t * dy, y + t * dx), (x + dx * t * 1.2, y + dy * t * 1.2)]
            ax.add_patch(plt.Polygon(tri, closed=True, facecolor=INK, edgecolor="none"))

        def nb(cc, rr):
            if not (0 <= cc < cols and 0 <= rr < rows):
                return None
            q = page_id(cc, rr)
            return "page %s" % q if q in pid_set else "%s: blank, not printed" % q

        for txt, x, y, rot in ((nb(c, r - 1), pw / 2, g.m / 2, 0), (nb(c, r + 1), pw / 2, ph - g.m / 2, 0),
                               (nb(c - 1, r), g.m / 2, ph / 2, 90), (nb(c + 1, r), pw - g.m / 2, ph / 2, 90)):
            if txt:
                ax.text(x, y, txt, fontsize=8, ha="center", va="center", rotation=rot, color=grey)
        sub = ""
    # page ID + small print: always on top of everything (labels keep out of this corner)
    ax.text(fx0 + 2.5, fy0 + 2.5, pid, fontsize=15, fontweight="bold", ha="left", va="top", zorder=20,
            bbox=dict(boxstyle="square,pad=0.2", facecolor="white", edgecolor=INK, lw=0.8))
    ax.text(fx0 + 18, fy0 + 2.6, _header_lines(G, g, sub), fontsize=6.5, ha="left", va="top",
            color=grey, zorder=20, linespacing=1.25,
            path_effects=[labels.pe.withStroke(linewidth=2.0, foreground="white")])
    if not pieces_on_page(placed, c, r, g):
        ax.text(pw / 2, ph / 2, "%s\nnothing on this page" % pid, fontsize=16, ha="center",
                va="center", color=(0.5, 0.5, 0.5))
    pdf.savefig(fig)
    plt.close(fig)


def draw_map(ax, x0, y0, w, h, placed, cols, rows, tile_w, tile_h, pids, min_font=4.0):
    """Page map in the box (x0, y0, w, h): the sheet's page grid (blank pages grey) with the
    piece outlines and IDs. A tall sheet is cut into row chunks laid side by side so the map
    stays readable. Returns the height used."""
    best = None
    for k in range(1, 9):                        # chunks of rows, side by side
        rpc = int(math.ceil(rows / k))
        s = min((w - 4 * (k - 1)) / (k * cols * tile_w), h / (rpc * tile_h))
        if best is None or s > best[0]:
            best = (s, k, rpc)
    s, k, rpc = best
    fs = max(min_font, min(7.0, tile_w * s * 0.12))
    for ch in range(k):
        r0 = ch * rpc
        ox = x0 + ch * (cols * tile_w * s + 4)
        M = lambda p, r0=r0, ox=ox: (ox + p[0] * s, y0 + (p[1] - r0 * tile_h) * s)
        clip = plt.Rectangle(M((0, r0 * tile_h)), cols * tile_w * s, min(rpc, rows - r0) * tile_h * s,
                             transform=ax.transData)
        arts = []
        for c in range(cols):
            for r in range(r0, min(rows, r0 + rpc)):
                pid = page_id(c, r)
                shown = pid in pids
                arts.append(ax.add_patch(plt.Rectangle(M((c * tile_w, r * tile_h)), tile_w * s, tile_h * s,
                                                       facecolor="white" if shown else (0.93, 0.93, 0.93),
                                                       edgecolor=(0.6, 0.6, 0.6), lw=0.4)))
                arts.append(ax.text(*M((c * tile_w + 1.5, r * tile_h + 1.5)), pid, fontsize=fs, va="top",
                                    color=INK if shown else (0.6, 0.6, 0.6)))
        for pc, dx, dy in placed:
            bx0, bx1, by0, by1 = pc.bbox
            if by1 + dy < r0 * tile_h or by0 + dy > (r0 + rpc) * tile_h:
                continue
            pts = [M((p[0] + dx, p[1] + dy)) for p in pc.cutline]
            arts.append(ax.add_patch(plt.Polygon(pts, closed=True, facecolor=(0.85, 0.9, 1.0),
                                                 edgecolor=INK, lw=0.4)))
            cy = (by0 + by1) / 2 + dy
            if r0 * tile_h <= cy <= (r0 + rpc) * tile_h:      # ID only in the chunk that holds its centre
                arts.append(ax.text(*M(((bx0 + bx1) / 2 + dx, cy)), pc.id, fontsize=fs,
                                    ha="center", va="center", fontweight="bold", clip_on=True))
        for a in arts:
            a.set_clip_path(clip)
    return rpc * tile_h * s


def draw_cover(pdf, g, G, placed, sheet_w, sheet_h, cols, rows, pids, per_piece, blanks=(), note=None):
    paper, tile_w, tile_h = g.paper, g.sx, g.sy
    # ---- page 1: how to print, scale checks, small map
    fig, ax, pw, ph = _page(paper)
    x, y = MARGIN, MARGIN
    ax.text(x, y, "%s — paper pattern (%s)" % (G.title, paper.upper()), fontsize=15,
            fontweight="bold", va="top")
    # top right: the finished garment, front and back, drawn (vector) from these very pieces,
    # so a print of one design cannot be mistaken for another
    G.cover_sketch = None
    try:
        import preview
        V = preview.views(G)
        preview.draw_views(ax, V, pw - MARGIN - 62, MARGIN - 2, 62, 32, titles=True, ink=INK, lw=0.6)
        G.cover_sketch = V
    except Exception:                             # a sketch is a nicety: never fail the PDF for it
        pass
    y += 9
    if getattr(G, "stamp", None):
        t_ = _wrap("for " + G.stamp + "  (the same on every page and piece)", 74)          # (left of the sketch)
        ax.text(x, y - 1.5, t_, fontsize=8, va="top", color=(0.3, 0.3, 0.3), linespacing=1.25)
        y += 5 + 3.8 * t_.count("\n")
    done, todo = getattr(G, "checked", ([], []))
    if done or todo:                              # how far to trust this pattern (item 11)
        t_ = _wrap("Checked: %s.%s" % (", ".join(done) or "nothing yet", (" Not yet: %s." % ", ".join(todo)) if todo else ""), 88)
        ax.text(x, y - 1.5, t_, fontsize=7, va="top", color=(0.3, 0.3, 0.3), linespacing=1.25)
        y += 4.5 + 3.4 * t_.count("\n")
    if getattr(G, "trust_words", ""):             # ... and whether anybody has sewn it (trust.py)
        t_ = _wrap(G.trust_words, 80)
        ax.text(x, y - 1.5, t_, fontsize=7, fontweight="bold", va="top", color=(0.3, 0.3, 0.3), linespacing=1.25)
        y += 4.5 + 3.4 * t_.count("\n")
    for w_ in getattr(G, "measure_warnings", []):
        wt = _wrap("CHECK BEFORE CUTTING: " + w_, 88)
        ax.text(x, y - 1.5, wt, fontsize=7, fontweight="bold", va="top", color=(0.7, 0.1, 0.1), linespacing=1.25)
        y += 3.6 * (1 + wt.count(chr(10))) + 1.5
    st_ = getattr(G, "stretch", None)
    if st_:                                       # a knit: the stretch this pattern assumes
        if G.cover_sketch is not None:
            y = max(y, MARGIN + 33)               # below the sketch
        kt = _wrap("KNIT: drafted for a fabric that stretches %d%%. Hold it on the left tick and stretch "
                   "100 mm of it across the grain: it should reach the arrow comfortably." % st_, 110)
        ax.text(x, y - 1.5, kt, fontsize=7, va="top", linespacing=1.25)
        y += 3.6 * (1 + kt.count(chr(10))) + 3.5
        ax.plot([x, x + 100 + st_], [y, y], color=INK, lw=0.8)
        for t_, lab_ in ((0, "0"), (100, "100 mm")):
            ax.plot([x + t_] * 2, [y - 2.5, y + 2.5], color=INK, lw=0.8)
            ax.text(x + t_, y + 3, lab_, fontsize=6, ha="center", va="top")
        ax.annotate("", xy=(x + 100 + st_, y), xytext=(x + 100 + st_, y - 5),
                    arrowprops=dict(arrowstyle="->", color=INK, lw=0.8))
        ax.text(x + 100 + st_ + 2, y - 1, "stretch to here (%d mm)" % (100 + st_), fontsize=6, va="center")
        y += 7
    ax.text(x, y, _wrap("%d pieces on %d pattern pages (%d across x %d down) + these 2 pages. %s" % (
        len(placed), len(pids), cols, rows, G.blurb), 88), fontsize=7.5, va="top", linespacing=1.3)
    y += 13
    if G.cover_sketch is not None:
        y = max(y, MARGIN + 33)                   # the steps start below the sketch
    if note:                                      # a changed-pieces PDF says what it replaces
        nt = _wrap(note, 105)
        ax.text(x, y, nt, fontsize=8, fontweight="bold", va="top", color=(0.7, 0.1, 0.1), linespacing=1.3)
        y += 4.2 * (1 + nt.count(chr(10))) + 4
    blank_note = (" Pages with nothing on them are NOT included: %s (leave a gap there)." %
                  ", ".join(blanks)) if blanks else ""
    if g.mode == "notrim":
        assemble = [("NO CUTTING the pages. Lay them out in rows: A1 B1 C1 ... then A2 B2 ... "
                     "Start with A1. Lay B1 ON TOP of A1 so it covers A1's shaded strip and B1's left paper "
                     "edge sits exactly on A1's thick line, and B1's top edge level with A1's top edge. Tape. Carry on "
                     "along the row; every page says where its edges go." + blank_note),
                    ("Next row: lay A2 on top of A1's shaded bottom strip, its top paper edge on A1's thick line; "
                     "B2 goes on A2 (left edge) and on B1 (top edge) at the same time. "
                     "CHECK THE SMALL GREY X MARKS: at every join, both lines of each X must run straight across. "
                     "If an X is broken, slide the top page until it is straight."),
                    ("The pattern lines stop for a few mm at each join (the blank paper edge): just "
                     "cut straight across the little gap, following the line on either side. No word is "
                     "printed across a join: if a label looks cut off, a page is in the wrong place.")]
    else:
        assemble = [("ASSEMBLE in rows: A1 B1 C1 ... then A2 B2 ... For each page, cut or fold back the "
                     "RIGHT and BOTTOM margins along the frame line, lay the page over its right / lower "
                     "neighbour so the frame lines and the triangles coincide, and tape." + blank_note)]
    steps = (["PRINT at 100%% / 'Actual size', %s, portrait. Turn OFF 'Fit', 'Shrink oversized "
              "pages' and 'Scale to fit'. Print THIS PAGE FIRST." % paper.upper(),
              "CHECK THE SIZE below: a bank card must fit the card box exactly, and the square must "
              "measure 4 x 4 inches (10.16 cm). If not, fix the printer setting and print this page again."]
             + assemble +
             ["CUT OUT each piece on the HEAVY black line (seam allowance is included). Thin grey dashes "
              "are the stitching line. Same letter on two notches = those points meet. PLACE ON FOLD = put "
              "that edge on the fabric fold.",
              "Only need one piece? Page 2 lists the pages of every piece."])
    for k, t in enumerate(steps):
        ax.text(x, y, "%d." % (k + 1), fontsize=8, fontweight="bold", va="top")
        ax.text(x + 7, y, _wrap(t, 108), fontsize=8, va="top", linespacing=1.3)
        y += 5.2 * (1 + _wrap(t, 108).count("\n")) + 2.5
    # 4 x 4 in square: quarter-inch ticks top and left, cm ticks bottom and right
    sx, sy = x, y + 4
    S = 4 * MM_PER_IN
    ax.add_patch(plt.Rectangle((sx, sy), S, S, fill=False, edgecolor=INK, lw=1.2))
    for k in range(0, 17):
        t = 6 if k % 4 == 0 else 3
        ax.plot([sx + k * S / 16] * 2, [sy, sy + t], color=INK, lw=0.7)
        ax.plot([sx, sx + t], [sy + k * S / 16] * 2, color=INK, lw=0.7)
        if k % 4 == 0 and 0 < k < 16:
            ax.text(sx + k * S / 16, sy + 8, "%d in" % (k // 4), fontsize=6, ha="center", va="top")
    for k in range(0, 11):
        t = 5 if k % 5 == 0 else 3
        ax.plot([sx + k * 10] * 2, [sy + S, sy + S - t], color=INK, lw=0.7)
        ax.plot([sx + S, sx + S - t], [sy + k * 10] * 2, color=INK, lw=0.7)
        if 0 < k < 10:
            ax.text(sx + k * 10, sy + S - 6, str(k), fontsize=5.5, ha="center", va="bottom")
    ax.text(sx + S / 2, sy + S / 2 - 6, "4 x 4 INCHES", fontsize=11, fontweight="bold", ha="center",
            va="center")
    ax.text(sx + S / 2, sy + S / 2 + 2, "(10.16 cm; cm marks along the bottom)", fontsize=6.5,
            ha="center", va="center")
    # bank card box (ISO 7810 ID-1: 85.60 x 53.98 mm) beside the square, page map under it
    cw, chh = 85.60, 53.98
    mx0 = sx + S + 14
    ax.add_patch(plt.Rectangle((mx0, sy), cw, chh, fill=False, edgecolor=INK, lw=0.9))
    ax.text(mx0 + cw / 2, sy + chh / 2, "BANK CARD CHECK\nlay a bank card, library\ncard or "
            "driving licence\nhere: it must fit\nthis box exactly", fontsize=7, ha="center", va="center")
    my0 = sy + chh + 8
    used = draw_map(ax, mx0, my0, pw - MARGIN - mx0, ph - MARGIN - my0 - 12, placed, cols, rows,
                    tile_w, tile_h, pids)
    sy = my0
    ax.text(mx0, sy + used + 3, _wrap("Page map (bigger on page 2)%s. Pattern sheet %.0f x %.0f mm." % (
        ": grey pages are left out" if blanks else "", sheet_w, sheet_h), 40), fontsize=6.5, va="top")
    pdf.savefig(fig)
    plt.close(fig)
    # ---- page 2: big map + every piece's pages
    fig, ax, pw, ph = _page(paper)
    y = MARGIN
    ax.text(MARGIN, y, "%s — page map and piece index" % G.title, fontsize=13, fontweight="bold", va="top")
    y += 10
    n = sum(1 for pc in G.pieces if pc.id in per_piece)
    table_h = 7 + 3.6 * n
    used = draw_map(ax, MARGIN, y, pw - 2 * MARGIN, ph - 2 * MARGIN - y - table_h - 8, placed,
                    cols, rows, tile_w, tile_h, pids, min_font=5.0)
    y += used + 8
    ax.text(MARGIN, y, "Pieces and their pages", fontsize=9, fontweight="bold", va="top")
    y += 6
    for pc in G.pieces:
        if pc.id not in per_piece:
            continue
        bx0, bx1, by0, by1 = pc.bbox
        line = "%-4s %-22s %-36s %4.0f x %4.0f mm   %s" % (
            pc.id, pc.name, pc.cut_text()[4:], bx1 - bx0, by1 - by0, " ".join(per_piece[pc.id]))
        ax.text(MARGIN, y, line, fontsize=6.2, va="top", family="monospace")
        y += 3.6
    pdf.savefig(fig)
    plt.close(fig)


def _wrap(s, n):
    out, line = [], ""
    for w in s.split():
        if len(line) + len(w) + 1 > n:
            out.append(line)
            line = w
        else:
            line = (line + " " + w).strip()
    out.append(line)
    return "\n".join(out)


# ------------------------------------------------------------------ driver

def set_print_preferences(path):
    """Ask the PDF reader to print at 100%, one page at a time, not 'fit to page'.

    Matplotlib writes the geometry at exactly 1 mm = 1 mm; this only stops the reader
    from rescaling it (many default to 'Fit'). /PrintScaling /None is the PDF setting
    readers that honour it use; the cover page's test square stays the real check.
    """
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import BooleanObject, DictionaryObject, NameObject
    reader = PdfReader(path)
    try:
        writer = PdfWriter(clone_from=path)
        prefs = DictionaryObject()
        prefs[NameObject("/PrintScaling")] = NameObject("/None")
        prefs[NameObject("/PickTrayByPDFSize")] = BooleanObject(True)
        writer._root_object[NameObject("/ViewerPreferences")] = prefs
        writer._root_object[NameObject("/PageLayout")] = NameObject("/SinglePage")
    finally:
        close = getattr(reader, "close", None)
        if close:
            close()
    tmp = path + ".prefs"
    try:
        with open(tmp, "wb") as f:
            writer.write(f)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _save_pdf(out_pdf, draw):
    """Write a PDF through a temp file in the same directory, then replace the old one.
    A failed render leaves the previous PDF (if any) intact."""
    folder = os.path.dirname(os.path.abspath(out_pdf))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".pattern-", suffix=".pdf", dir=folder)
    os.close(fd)
    try:
        with PdfPages(tmp) as pdf:
            draw(pdf)
        set_print_preferences(tmp)
        os.replace(tmp, out_pdf)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ what was printed

def manifest_path(pdf):
    return os.path.splitext(pdf)[0] + ".manifest.json"


def printed_path(pdf):
    """The manifest of the print you have (the baseline 'changed' is measured against)."""
    return os.path.splitext(pdf)[0] + ".printed.json"


def read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _write_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


def write_manifest(G, pdf, rep):
    """Next to a PDF: its stamp and, per piece (by name: ids can change), its fingerprint
    (Piece.fingerprint) and the pages it is on."""
    pages = rep.get("per_piece", {})
    data = {"garment": G.key, "stamp": getattr(G, "stamp", ""), "pdf": os.path.basename(pdf),
            "code": getattr(G, "code", ""), "mark": list(getattr(G, "mark", [])),
            "app": APP_VERSION, "steps": len(G.steps),
            "pieces": {pc.name: {"id": pc.id, "fingerprint": pc.fingerprint(), "pages": pages.get(pc.id, [])}
                       for pc in G.pieces}}
    if G.notes.get("shrink"):                  # printed larger for shrinkage: the design window compares alike
        data["shrink"] = list(G.notes["shrink"])
    _write_json(manifest_path(pdf), data)
    return data


def mark_printed(pdf):
    """You printed this PDF: its manifest becomes the baseline. False when there is none."""
    data = read_json(manifest_path(pdf))
    if data is None:
        return False
    _write_json(printed_path(pdf), data)
    return True


PAGE_ID = re.compile(r"^[A-Z]{1,3}[0-9]{1,3}$")


def page_ids(pdf):
    """{page id ('A1', 'B2' ...) -> 0-based page index} of a tiled PDF's pattern pages.

    The id stands on a line of its own at the top of a tile page (draw_tile_page);
    cover and map pages are skipped (the map lists every id too). Read back from the PDF
    itself, so a reprint keeps the pages in your hand.
    """
    from pypdf import PdfReader
    reader = PdfReader(pdf)
    found = {}
    try:
        for i, page in enumerate(reader.pages):
            try:
                text = page.extract_text() or ""
            except Exception:                         # noqa: BLE001 - a page that cannot be read is not a tile
                continue
            if i == 0 and "PRINT at 100%" in text:    # the cover
                continue
            if i == 1 and "page map and piece index" in text:
                continue
            for line in text.splitlines():
                first = line.strip()
                if PAGE_ID.match(first):
                    found[first] = i
                    break
    finally:
        close = getattr(reader, "close", None)
        if close:
            close()
    return found


def extract_pages(pdf, out, indices):
    """A PDF made of pages `indices` (0-based) of `pdf`, with the same print settings."""
    from pypdf import PdfReader, PdfWriter
    reader = PdfReader(pdf)
    writer = PdfWriter()
    try:
        n = len(reader.pages)
        if not indices or any(i < 0 or i >= n for i in indices):
            raise ValueError("page numbers must be between 1 and %d" % n)
        for i in indices:
            writer.add_page(reader.pages[i])
        if reader.metadata:
            writer.add_metadata({str(k): str(v) for k, v in reader.metadata.items() if v is not None})
    finally:
        close = getattr(reader, "close", None)
        if close:
            close()
    folder = os.path.dirname(os.path.abspath(out))
    os.makedirs(folder, exist_ok=True)
    tmp = out + ".tmp"
    try:
        with open(tmp, "wb") as f:
            writer.write(f)
        set_print_preferences(tmp)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out


def cover_page(pdf, out):
    """Only the cover / scale-check page, to print before the rest."""
    return extract_pages(pdf, out, [0])


def reprint_pages(pdf, names, out):
    """Only the pages named by their tile id ('A1', 'B2') or number (1, 2 ...).

    The pages keep their ids and registration marks, so one that was lost or damaged can
    be printed again and put in the same place on the taped sheet.
    """
    from pypdf import PdfReader
    ids = page_ids(pdf)
    reader = PdfReader(pdf)
    try:
        n = len(reader.pages)
    finally:
        close = getattr(reader, "close", None)
        if close:
            close()
    chosen = []
    for name in names:
        key = str(name).strip().upper()
        if not key:
            continue
        if key in ("COVER",):
            i = 0
        elif key in ("MAP",):
            i = 1
        elif PAGE_ID.match(key) and key in ids:
            i = ids[key]
        elif key.isdigit() and 1 <= int(key) <= n:
            i = int(key) - 1
        else:
            raise ValueError("no page %s in %s (tile pages: %s)" % (
                name, os.path.basename(pdf), ", ".join(sorted(ids)) or "none"))
        if i not in chosen:
            chosen.append(i)
    if not chosen:
        raise ValueError("name at least one page, e.g. A1 or B2")
    return extract_pages(pdf, out, chosen)


def changes(G, baseline):
    """(pieces that differ from the printed baseline or are new, names printed but no longer
    in the design). baseline: a manifest (write_manifest) or None."""
    if not baseline:
        return [], []
    old = baseline.get("pieces") or {}
    changed = [pc for pc in G.pieces if (old.get(pc.name) or {}).get("fingerprint") != pc.fingerprint()]
    names = {pc.name for pc in G.pieces}
    return changed, [n for n in old if n not in names]


def change_note(G, changed, gone, baseline):
    """Page 1 of a changed-pieces PDF: what it holds and what to throw away."""
    old = baseline.get("pieces") or {}
    parts = []
    for pc in changed:
        o = old.get(pc.name)
        parts.append("%s %s (%s)" % (pc.id, pc.name, ("replaces your old %s, pages %s" % (
            o["id"], " ".join(o["pages"]) or "-")) if o else "new"))
    t = "ONLY THE PIECES THAT CHANGED since your print (%s): %s." % (baseline.get("stamp", "?"), "; ".join(parts))
    if gone:
        t += " No longer in the design, throw away: %s." % ", ".join(
            ("%s %s" % ((old[n] or {}).get("id", ""), n)).strip() for n in gone)
    t += " Every other piece of your print is still good."
    if baseline.get("steps") not in (None, len(G.steps)):
        t += " The sewing steps were renumbered: follow the new booklet, not the step numbers on old pieces."
    return t


def make_pdf(G, out_pdf, paper="letter", pieces=None, cols=None, blanks=True, mode="notrim",
             margin=None, note=None):
    """One PDF for garment G. mode 'notrim' (default): pages overlap without cutting (see
    Geo); 'trim': cut the margins off. blanks=True keeps the empty grid pages (each says
    'nothing on this page') so the page IDs run without gaps."""
    g = Geo(paper, mode, margin)
    pcs = [pc for pc in G.pieces if pieces is None or pc.id in pieces]
    if not pcs:
        raise SystemExit("%s: no pieces match %s" % (G.title, pieces))
    widest = max(pc.bbox[1] - pc.bbox[0] for pc in pcs)
    ncol = cols or max(3 if g.pw < 400 else 1, int(math.ceil((widest + 3 * W.GAP * W.RES) / g.sx)))
    placed, sheet_w, sheet_h = best_pack(pcs, g.vw + (ncol - 1) * g.sx, g)
    ncols, nrows = page_grid(sheet_w, sheet_h, g)
    grid = [(c, r) for r in range(nrows) for c in range(ncols)]
    inked = [(c, r) for c, r in grid if pieces_on_page(placed, c, r, g)]
    pages = grid if blanks else inked
    pids = [page_id(c, r) for c, r in pages]
    blank_ids = [page_id(c, r) for c, r in grid if (c, r) not in inked]
    per_piece = {}
    for c, r in inked:
        for pc in pieces_on_page(placed, c, r, g):
            per_piece.setdefault(pc.id, []).append(page_id(c, r))      # by id: a turned piece is a copy
    os.makedirs(os.path.dirname(os.path.abspath(out_pdf)), exist_ok=True)
    dropped = []

    def draw(pdf):
        draw_cover(pdf, g, G, placed, sheet_w, sheet_h, ncols, nrows, set(pids), per_piece,
                   blanks=() if blanks else blank_ids, note=note)
        lay = make_layout(g, placed, ncols, nrows, G)
        dropped.extend(lay.dropped)
        for c, r in pages:
            draw_tile_page(pdf, g, placed, c, r, ncols, nrows, G, set(pids), lay)
        d = pdf.infodict()
        d["Title"] = "%s paper pattern (%s)" % (G.title, paper)

    _save_pdf(out_pdf, draw)
    return dict(pages=len(pages) + 2, cols=ncols, rows=nrows, sheet=(sheet_w, sheet_h), ids=pids,
                blank=blank_ids, geo=g, placed=placed, dropped=dropped, per_piece=per_piece)


# ------------------------------------------------------------------ wide-format roll (one long page)

def _scale_checks(ax, x, y):
    """4 x 4 in square (quarter-inch ticks) + 10 x 10 cm square side by side; returns width used."""
    S = 4 * MM_PER_IN
    ax.add_patch(plt.Rectangle((x, y), S, S, fill=False, edgecolor=INK, lw=1.2))
    for k in range(0, 17):
        t = 6 if k % 4 == 0 else 3
        ax.plot([x + k * S / 16] * 2, [y, y + t], color=INK, lw=0.7)
        ax.plot([x, x + t], [y + k * S / 16] * 2, color=INK, lw=0.7)
    ax.text(x + S / 2, y + S / 2, "4 x 4 IN", fontsize=12, fontweight="bold", ha="center", va="center")
    x2 = x + S + 12
    ax.add_patch(plt.Rectangle((x2, y), 100, 100, fill=False, edgecolor=INK, lw=1.2))
    for k in range(0, 11):
        t = 5 if k % 5 == 0 else 3
        ax.plot([x2 + k * 10] * 2, [y, y + t], color=INK, lw=0.7)
        ax.plot([x2, x2 + t], [y + k * 10] * 2, color=INK, lw=0.7)
    ax.text(x2 + 50, y + 50, "10 x 10 CM", fontsize=12, fontweight="bold", ha="center", va="center")
    return S + 12 + 100


def _roll_groups(pcs, inner_w):
    """Split the pieces into roll pages: each page's nested sheet at most ROLL_MAX - head long,
    no piece ever split across pages. Big pieces first, a piece goes on the first page that still
    takes it."""
    limit = ROLL_MAX - ROLL_HEAD - 2 * ROLL_MARGIN
    area = lambda pc: (pc.bbox[1] - pc.bbox[0]) * (pc.bbox[3] - pc.bbox[2])
    groups = []
    for pc in sorted(pcs, key=lambda p: -area(p)):
        for grp in groups:
            placed, sw, sh = shelf_pack(grp + [pc], inner_w)
            if sh <= limit and sw <= inner_w + 1e-6:
                grp.append(pc)
                break
        else:
            groups.append([pc])
    return groups


def make_roll_pdf(G, out_pdf, roll_w, pieces=None):
    """The whole garment on one long 1:1 page roll_w mm wide (a 36 in plotter / copy shop roll,
    and the right kind of PDF for projector apps): title, stamp and scale squares at the top,
    every piece nested below it, nothing split. Longer than ROLL_MAX: several pages, pieces never
    split between them."""
    pcs = [pc for pc in G.pieces if pieces is None or pc.id in pieces]
    if not pcs:
        raise SystemExit("%s: no pieces match %s" % (G.title, pieces))
    inner_w = roll_w - 2 * ROLL_MARGIN
    too_wide = [pc.ref for pc in pcs if pc.bbox[1] - pc.bbox[0] + 2 * W.GAP * W.RES > inner_w]
    if too_wide:
        raise SystemExit("%s: %s wider than a %.0f in roll; use a wider roll or --paper letter" % (
            G.title, ", ".join(too_wide), roll_w / MM_PER_IN))
    groups = _roll_groups(pcs, inner_w)
    os.makedirs(os.path.dirname(os.path.abspath(out_pdf)), exist_ok=True)
    heights, sheets = [], []

    def draw(pdf):
        for gi, grp in enumerate(groups):
            placed, sw, sh = shelf_pack(grp, inner_w)
            ph = ROLL_HEAD + sh + 2 * ROLL_MARGIN
            fig = plt.figure(figsize=(roll_w / MM_PER_IN, ph / MM_PER_IN))
            ax = fig.add_axes([0, 0, 1, 1])
            ax.set_xlim(0, roll_w)
            ax.set_ylim(ph, 0)
            ax.set_aspect("equal")
            ax.axis("off")
            x, y = ROLL_MARGIN + 4, ROLL_MARGIN + 4
            ax.text(x, y, "%s — 1:1 pattern sheet%s" % (G.title, (" (part %d of %d)" % (gi + 1, len(groups)))
                                                          if len(groups) > 1 else ""),
                    fontsize=22, fontweight="bold", va="top")
            if getattr(G, "stamp", None):
                ax.text(x, y + 11, "for " + G.stamp, fontsize=12, va="top", color=(0.3, 0.3, 0.3))
            ax.text(x, y + 20, _wrap("PRINT AT 100%% / ACTUAL SIZE on a %.0f in (%.0f mm) roll: never 'fit'. "
                                     "Check both squares with a ruler first. Projector app: calibrate the app, "
                                     "then check the squares on the fabric. Cut on the solid line (seam "
                                     "allowance included); dashes = stitching line; same notch letter = "
                                     "those points meet. Pieces: %s." % (
                                         roll_w / MM_PER_IN, roll_w, ", ".join(pc.id for pc in grp)), 120),
                    fontsize=9, va="top", linespacing=1.3)
            used = _scale_checks(ax, x, y + 40)
            ax.text(x + used + 14, y + 44, _wrap(G.blurb, 70), fontsize=9, va="top", color=(0.3, 0.3, 0.3))
            oy = ROLL_MARGIN + ROLL_HEAD
            ax.plot([ROLL_MARGIN, roll_w - ROLL_MARGIN], [oy - 6, oy - 6], color=(0.6, 0.6, 0.6), lw=0.5)
            lay = labels.Layout()
            for pc, dx, dy in placed:
                lay.add_piece(pc, dx, dy)
            lay.solve()
            for pc, dx, dy in placed:
                W.draw_piece(ax, pc, dx + ROLL_MARGIN, dy + oy, paper=True, texts=False, lay=lay)
            lay.draw(ax, ROLL_MARGIN, oy)
            d = pdf.infodict()
            d["Title"] = "%s 1:1 pattern sheet (%.0f in roll)" % (G.title, roll_w / MM_PER_IN)
            pdf.savefig(fig)
            plt.close(fig)
            heights.append(ph)
            sheets.append(placed)

    _save_pdf(out_pdf, draw)
    per_piece = {}
    for page_no, placed in enumerate(sheets, 1):
        for pc, _dx, _dy in placed:
            per_piece.setdefault(pc.id, []).append(str(page_no))
    return dict(pages=heights, placed=sheets, width=roll_w, per_piece=per_piece)


def selftest():
    """Scale check: a page's data->PDF transform must map 100 mm to 100 mm (283.46 pt),
    and the tiling must cover every piece and keep neighbours continuous."""
    fig, ax, pw, ph = _page("letter")
    fig.canvas.draw()
    p0 = ax.transData.transform((0, 0))
    p1 = ax.transData.transform((100, 0))
    px = float(np.hypot(*(p1 - p0)))
    want = 100 / MM_PER_IN * fig.dpi
    plt.close(fig)
    ok1 = abs(px - want) < 1e-6
    print("  [%s] 100 mm on a page = %.3f px at %.0f dpi (want %.3f): vector 1:1" %
          ("PASS" if ok1 else "FAIL", px, fig.dpi, want))
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    G = BUILDERS["shirt"](m)
    pw, ph = PAPERS["letter"]
    tw, th = pw - 2 * MARGIN, ph - 2 * MARGIN
    placed, sw, sh = shelf_pack(G.pieces, 3 * tw)
    cols, rows = page_grid(sw, sh, Geo("letter", "trim"))
    # no two cut lines overlap on the sheet, every piece lies inside the page grid
    from matplotlib.path import Path as MplPath
    polys = [MplPath(np.array(pc.cutline) + [dx, dy]) for pc, dx, dy in placed]
    overlap = any(a.intersects_path(b, filled=True) for i, a in enumerate(polys) for b in polys[i + 1:])
    boxes = [(pc.bbox[0] + dx, pc.bbox[1] + dx, pc.bbox[2] + dy, pc.bbox[3] + dy) for pc, dx, dy in placed]
    inside = all(b[0] >= -1e-6 and b[2] >= -1e-6 and b[1] <= cols * tw + 1e-6 and b[3] <= rows * th + 1e-6
                 for b in boxes)
    ok2 = not overlap and inside
    print("  [%s] shirt: %d pieces nested on %.0f x %.0f mm, %d x %d pages; overlaps: %s, all inside: %s" %
          ("PASS" if ok2 else "FAIL", len(placed), sw, sh, cols, rows, overlap, inside))
    out = os.path.join(PROJECT, "out", "selftest_paper.pdf")
    rep = make_pdf(G, out, "letter", pieces=["H7", "H9"])
    ok3 = os.path.getsize(out) > 1000 and rep["pages"] >= 2
    print("  [%s] PDF written: %s (%d pages: %s)" % ("PASS" if ok3 else "FAIL", out, rep["pages"],
                                                     " ".join(rep["ids"])))
    # print at 100%: the reader is told not to fit the page, and a test page / a few
    # replacement pages can be printed on their own with their ids intact
    from pypdf import PdfReader
    rd = PdfReader(out)
    vp = rd.trailer["/Root"].get("/ViewerPreferences")
    okp = bool(vp) and str(vp.get("/PrintScaling")) == "/None" and bool(vp.get("/PickTrayByPDFSize"))
    close = getattr(rd, "close", None)
    if close:
        close()
    cov = out.replace(".pdf", "_testpage.pdf")
    cover_page(out, cov)
    rep_out = out.replace(".pdf", "_reprint.pdf")
    reprint_pages(out, ["A1", "C1"], rep_out)
    rd = PdfReader(rep_out)
    n_rep = len(rd.pages)
    close = getattr(rd, "close", None)
    if close:
        close()
    rd = PdfReader(cov)
    n_cov = len(rd.pages)
    close = getattr(rd, "close", None)
    if close:
        close()
    try:
        reprint_pages(out, ["Z9"], rep_out)
        unknown = False
    except ValueError:
        unknown = True
    okp &= n_cov == 1 and n_rep == 2 and list(page_ids(rep_out)) == ["A1", "C1"] and unknown
    print("  [%s] PDF asks for 100%% / no fit; test page is 1 page; A1 + C1 reprint keeps their ids; "
          "an unknown page is refused" % ("PASS" if okp else "FAIL"))
    # no-trim geometry: page c+1 laid with its paper edge on page c's right frame line puts
    # every sheet point at the same place on both pages
    ok4 = True
    for paper in PAPERS:
        g = Geo(paper, "notrim")
        X = 1.5 * g.sx                                    # a sheet x on pages 1 and... any
        on_c = g.m + X - 1 * g.sx                         # physical x on page 1
        on_c1_in_c = g.sx + (g.m + X - 2 * g.sx)  # page 2 physical, in page-1 coordinates
        ok4 &= abs(on_c - on_c1_in_c) < 1e-9 and abs((g.m + g.vw) - g.sx) < 1e-9 and g.sx + g.ov <= g.pw - g.m + 1e-9
    rep2 = make_pdf(G, out.replace(".pdf", "_notrim.pdf"), "letter", pieces=["H7", "H9"], mode="notrim")
    g = rep2["geo"]
    covered = all(pc.bbox[1] + dx <= (rep2["cols"] - 1) * g.sx + g.vw + 1e-6 and
                  pc.bbox[3] + dy <= (rep2["rows"] - 1) * g.sy + g.vh + 1e-6 for pc, dx, dy in rep2["placed"])
    ok4 &= covered
    print("  [%s] no-trim: pages register edge-on-line (letter + a4), every piece inside the printed grid" %
          ("PASS" if ok4 else "FAIL"))
    # roll: one long page per group, 1:1, no overlaps, every piece inside the paper width
    roll_path = out.replace(".pdf", "_roll36.pdf")
    rep3 = make_roll_pdf(G, roll_path, ROLLS["roll36"])
    write_manifest(G, roll_path, rep3)
    mark_printed(roll_path)
    ok9 = read_json(printed_path(roll_path)) is not None
    print("  [%s] roll PDF has a print manifest, so --printed can mark it" % ("PASS" if ok9 else "FAIL"))
    ov3 = any(a.intersects_path(b, filled=True) for grp in rep3["placed"]
              for i, a in enumerate([MplPath(np.array(pc.cutline) + [dx, dy]) for pc, dx, dy in grp])
              for b in [MplPath(np.array(pc.cutline) + [dx, dy]) for pc, dx, dy in grp][i + 1:])
    inside3 = all(pc.bbox[1] + dx <= ROLLS["roll36"] - 2 * ROLL_MARGIN + 1e-6 and pc.bbox[0] + dx >= -1e-6
                  for grp in rep3["placed"] for pc, dx, dy in grp)
    n3 = sum(len(g_) for g_ in rep3["placed"])
    ok5 = not ov3 and inside3 and n3 == len(G.pieces) and all(h <= 5080 for h in rep3["pages"])
    print("  [%s] roll36: %d pieces on %d page(s) %s mm long, 36 in wide; overlaps: %s, inside: %s" % (
        "PASS" if ok5 else "FAIL", n3, len(rep3["pages"]), "+".join("%.0f" % h for h in rep3["pages"]),
        ov3, inside3))
    # labels: on every tiled paper size no label crosses a join, covers a page header or
    # overlaps another label
    ok6, n6 = True, 0
    for gname, paper in (("shirt", "letter"), ("vest", "letter"), ("vest", "a4"), ("pants", "a4")):
        Gx = BUILDERS[gname](m)
        gx = Geo(paper, "notrim")
        wid = max(pc.bbox[1] - pc.bbox[0] for pc in Gx.pieces)
        ncol = max(3, int(math.ceil((wid + 3 * W.GAP * W.RES) / gx.sx)))
        pl, sw_, sh_ = shelf_pack(Gx.pieces, gx.vw + (ncol - 1) * gx.sx)
        cols_, rows_ = page_grid(sw_, sh_, gx)
        lay = make_layout(gx, pl, cols_, rows_, Gx)
        cells, reserved = page_cells(gx, cols_, rows_, Gx)
        boxes = []
        for d in lay.placed:
            cs = d["corners"]
            x0, y0, x1, y1 = cs[:, 0].min(), cs[:, 1].min(), cs[:, 0].max(), cs[:, 1].max()
            ok6 &= any(a <= x0 and x1 <= c and b <= y0 and y1 <= e for a, b, c, e in cells)
            ok6 &= not any(x0 < c and x1 > a and y0 < e and y1 > b for a, b, c, e in reserved)
            ok6 &= not any(labels._sat(cs, q) for q in boxes)
            boxes.append(cs)
        ids = [d for d in lay.placed if d["kind"] == "id"]
        ok6 &= len(ids) == len(Gx.pieces) and len(lay.dropped) <= 4
        n6 += len(lay.placed)
    print("  [%s] labels: %d labels on 4 tiled sheets, none across a join, on a page header or on "
          "another label; every piece has its ID" % ("PASS" if ok6 else "FAIL", n6))
    # reprint only what changed (IMPROVEMENTS.md, 10): print the vest without its chest pocket,
    # switch the pocket on, build again
    import contextlib
    import copy as copy_
    import io
    import shutil
    import tempfile
    import design
    tmp = tempfile.mkdtemp()
    try:
        r0 = copy_.deepcopy(raw)
        r0.pop("design", None)
        design.store(r0, "vest", {"collar": "none", "chest_pocket": False}, [])     # one version
        pth = os.path.join(tmp, "person.json")
        with open(pth, "w") as f:
            json.dump(r0, f)
        with contextlib.redirect_stdout(io.StringIO()):
            main(["--only", "vest", "--measurements", pth, "--out", tmp])
        G0 = W.build_garment("vest", r0, m)
        full = os.path.join(tmp, *G0.folder.split("/"), "print", "vest_letter.pdf")
        base_ok = os.path.exists(printed_path(full)) and not os.path.exists(full[:-4] + "_changed.pdf")
        design.store(r0, "vest", {"collar": "none", "chest_pocket": True}, [])
        with open(pth, "w") as f:
            json.dump(r0, f)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            main(["--only", "vest", "--measurements", pth, "--out", tmp])
        G1 = W.build_garment("vest", r0, m)
        full1 = os.path.join(tmp, *G1.folder.split("/"), "print", "vest_letter.pdf")
        changed, gone = changes(G1, read_json(printed_path(full1)))
        cpdf = full1[:-4] + "_changed.pdf"
        ok7 = (base_ok and sorted(pc.name for pc in changed) == ["CHEST POCKET", "FRONT"] and not gone
               and os.path.exists(cpdf))
        import re
        out_ = buf.getvalue()
        n_full = re.search(r"Vest\s+(\d+) pages", out_)
        n_chg = re.search(r"\((\d+) pages\)", out_)
        ok7 &= bool(n_full and n_chg and int(n_chg.group(1)) < int(n_full.group(1)))
        mark_printed(full1)
        with contextlib.redirect_stdout(io.StringIO()):
            main(["--only", "vest", "--measurements", pth, "--out", tmp])
        ok7 &= not os.path.exists(cpdf)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("  [%s] the vest printed without its chest pocket, then built with it: exactly the front and the "
          "pocket are reported changed and get a PDF of their own (fewer pages); once that is printed, "
          "there is nothing to reprint" % ("PASS" if ok7 else "FAIL"))
    # fewer pages: turning pieces and other orders never use more pages, and the button-front
    # vest uses fewer
    rb = copy_.deepcopy(raw)
    rb.pop("design", None)
    design.store(rb, "vest", {"closure": "buttons"}, [])
    Gb = W.build_garment("vest", rb, m)
    gb = Geo("letter", "notrim")
    sw0 = gb.vw + 2 * gb.sx
    a = page_grid(*shelf_pack(Gb.pieces, sw0)[1:], gb)
    b = page_grid(*best_pack(Gb.pieces, sw0, gb)[1:], gb)
    ok8 = b[0] * b[1] < a[0] * a[1]
    print("  [%s] the button-front vest: %d pages instead of %d (pieces may turn on the paper)" % (
        "PASS" if ok8 else "FAIL", b[0] * b[1], a[0] * a[1]))
    ok = ok1 and ok2 and ok3 and ok4 and ok5 and ok6 and ok7 and ok8 and ok9 and okp
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def write_garment_pdf(G, out_root, paper_kind="letter", pieces=None, cols=None, blanks=True,
                      mode="notrim", margin=None, printed=False):
    """Write one already-drafted garment's PDF (and its print manifest).

    Returns a dict with the PDF path, the layout report, and what changed since
    the print baseline. Used by paper.main and by the app's one-build pipeline.
    """
    out = os.path.join(out_root, *G.folder.split("/"), "print", "%s_%s%s.pdf" % (
        G.key, paper_kind, ("_" + "_".join(pieces)) if pieces else ""))
    if printed:
        return dict(out=out, marked=mark_printed(out), pages=None)
    if paper_kind in ROLLS:
        rep = make_roll_pdf(G, out, ROLLS[paper_kind], pieces=pieces)
        write_manifest(G, out, rep)
        if read_json(printed_path(out)) is None:
            mark_printed(out)                 # the first print is the baseline
        return dict(out=out, rep=rep, roll=True)
    rep = make_pdf(G, out, paper_kind, pieces=pieces, cols=cols, blanks=blanks,
                   mode=mode, margin=margin)
    changed_pdf = os.path.splitext(out)[0] + "_changed.pdf"
    changed, gone = [], []
    if not pieces:
        write_manifest(G, out, rep)
        baseline = read_json(printed_path(out))
        if baseline is None:
            mark_printed(out)                 # the first print is the baseline
        changed, gone = changes(G, baseline)
        if changed:
            crep = make_pdf(G, changed_pdf, paper_kind, pieces=[pc.id for pc in changed],
                            cols=cols, blanks=blanks, mode=mode, margin=margin,
                            note=change_note(G, changed, gone, baseline))
            return dict(out=out, rep=rep, changed=changed, gone=gone,
                        changed_pdf=changed_pdf, changed_pages=crep["pages"])
        if os.path.exists(changed_pdf):
            os.remove(changed_pdf)            # nothing to reprint: no stale partial print
    return dict(out=out, rep=rep, changed=changed, gone=gone)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == "reprint":
        rp = argparse.ArgumentParser(
            prog="paper.py reprint",
            description="print only some pages of a pattern PDF again, with their tile ids and "
                        "registration marks (1 = the cover / test page, 2 = the page map)")
        rp.add_argument("pdf")
        rp.add_argument("pages", nargs="+", help="tile ids (A1 B2) or PDF page numbers")
        rp.add_argument("--out", help="the new PDF (default: <name>_reprint.pdf)")
        a = rp.parse_args(argv[1:])
        out = a.out or os.path.splitext(a.pdf)[0] + "_reprint.pdf"
        try:
            reprint_pages(a.pdf, a.pages, out)
        except (OSError, ValueError) as ex:
            print("REPRINT FAIL: %s" % ex)
            return 2
        print("Reprint %s -> %s" % (", ".join(a.pages), out))
        return 0
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="+", choices=list(BUILDERS), help="garments (default all)")
    ap.add_argument("--pieces", nargs="+", help="piece IDs to include, e.g. H3 H6 (default all)")
    ap.add_argument("--paper", choices=list(PAPERS) + list(ROLLS), default="letter",
                    help="letter, a4, a0 (tiled pages) or roll36 / roll24 (one long 1:1 sheet)")
    ap.add_argument("--fit", choices=["slim", "regular", "relaxed"], help="fit style (see wardrobe.py)")
    ap.add_argument("--name", help="whose patterns (printed on every page)")
    ap.add_argument("--cols", type=int, help="pages across the sheet (default: 3, more for a wider piece)")
    ap.add_argument("--no-blanks", dest="blanks", action="store_false",
                    help="leave out grid pages with nothing on them (saves paper; page 1 and the "
                         "neighbours' margins name them). Default: print them, each marked 'nothing on "
                         "this page', so the page IDs run without gaps")
    ap.add_argument("--measurements", default=W.default_measurements())
    ap.add_argument("--out", default=W.default_out())
    ap.add_argument("--trim", action="store_true",
                    help="classic assembly: cut off the right/bottom margins (default: no-trim overlap)")
    ap.add_argument("--margin", type=float, help="printer margin, mm (no-trim default %.0f; raise it "
                    "if your printer cuts off the page edges)" % NOTRIM_MARGIN)
    ap.add_argument("--force", action="store_true",
                    help="make PDFs even when a check fails; every page and piece is stamped with the failure")
    ap.add_argument("--printed", action="store_true",
                    help="you printed the PDFs as they are now: later builds make a changed-pieces "
                         "PDF against them (the first build counts as printed)")
    ap.add_argument("--shrink", help="main fabric not washed before cutting: %% along the grain, or along x "
                                     "across ('4' or '4x1'); the pieces are printed that much larger")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return selftest()
    try:
        shrink = W.parse_shrink(args.shrink)
    except ValueError as ex:
        raise SystemExit(str(ex))
    try:
        raw, m = W.load_measurements(args.measurements)
    except (OSError, ValueError) as ex:
        raise SystemExit("Cannot read %s: %s" % (args.measurements, ex))
    print("Measurements: %s" % args.measurements)
    import fit
    names = args.only or list(BUILDERS)
    try:
        import needs
        issues = fit.validate_measurements(raw, "mm", women=W.has_womens(names) or None,
                                           force=args.force, path=args.measurements, needed=needs.needed(raw, names))
    except fit.MeasurementError as ex:
        for line in fit.report(ex.issues):
            print("  [MEASUREMENTS] " + line)
        print("Fix %s, or add --force to make the PDFs anyway." % args.measurements)
        print("PAPER FAIL")
        return 2
    for line in fit.report(issues):
        print("  [MEASUREMENTS] " + line)
    name = args.name or fit.person_name(raw, args.measurements)
    measurement_errors = any(level == "error" for level, _, _ in issues)
    built = []
    for gname in names:
        G = W.build_garment(gname, raw, m, args.fit, name)
        if shrink:
            W.add_shrinkage(G, *shrink)
        bad = W.failed_checks(G)
        if bad and not args.force:
            print("%-16s %d seam check(s) failed: %s" % (
                G.title, len(bad), "; ".join(b[0] for b in bad)))
            print("No PDF written. Fix the measurements or design, or use --force to stamp the failure.")
            print("PAPER FAIL")
            return 2
        if bad:
            W.mark_warning(G, "SEAM CHECK FAILED")
        if measurement_errors:
            W.mark_warning(G, "MEASUREMENTS FORCED")
        built.append(G)
    for G in built:
        res = write_garment_pdf(G, args.out, paper_kind=args.paper, pieces=args.pieces,
                                cols=args.cols, blanks=args.blanks,
                                mode="trim" if args.trim else "notrim", margin=args.margin,
                                printed=args.printed)
        out = res["out"]
        if args.printed:
            print("%-16s %s" % (G.title, "marked as printed" if res.get("marked") else "no PDF to mark yet"))
            continue
        if res.get("roll"):
            rep = res["rep"]
            print("%-16s %d roll page%s, %.0f mm wide: %s -> %s" % (
                G.title, len(rep["pages"]), "" if len(rep["pages"]) == 1 else "s", ROLLS[args.paper],
                " + ".join("%.0f mm" % h for h in rep["pages"]), out))
            continue
        rep = res["rep"]
        if res.get("changed"):
            print("%-16s changed since your print: %s%s -> %s (%d pages)" % (
                G.title, ", ".join(pc.ref for pc in res["changed"]),
                ("; gone: " + ", ".join(res["gone"])) if res["gone"] else "",
                res["changed_pdf"], res["changed_pages"]))
        elif res.get("gone"):
            print("%-16s no longer in the design: %s (nothing to reprint)" % (
                G.title, ", ".join(res["gone"])))
        print("%-16s %3d pages (%d x %d grid, sheet %.0f x %.0f mm%s) -> %s" % (
            G.title, rep["pages"], rep["cols"], rep["rows"], rep["sheet"][0], rep["sheet"][1],
            ("; blank, %s: %s" % ("printed" if args.blanks else "left out", " ".join(rep["blank"])))
            if rep["blank"] else "", out))
    if args.paper in ROLLS:
        print("Send the PDF to a copy shop / plotter at 100%% (no scaling, %s in roll) or open it in a PDF "
              "projector app. Check the 4 in square at the top first." % args.paper[4:])
    else:
        print("Print at 100%% (Actual size), %s, portrait. Check the test square on page 1 first." % args.paper.upper())
    return 0


if __name__ == "__main__":
    sys.exit(main())
