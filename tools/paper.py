#!/usr/bin/env python3
"""
paper.py — print-at-home PDFs of the wardrobe patterns: tape the pages together and cut
the pieces out like a paper pattern.

    python tools\\paper.py                        # every garment, US Letter
    python tools\\paper.py --only shirt pants     # some garments
    python tools\\paper.py --paper a4             # A4 instead of Letter
    python tools\\paper.py --only shirt --pieces H3 H6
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
exactly across the frame line. Assembly: cut (or fold back) each page's RIGHT and BOTTOM
margins on the frame line, lay it over the next page so the frame lines and triangles
coincide, tape. Then cut out the pieces on the solid black line (seam allowance included;
the dashed line is the stitching line).

The drawing is vector (matplotlib PDF), 1 mm = 1 mm by construction; the test square on
page 1 catches a printer that scaled the page.
"""
import argparse
import json
import math
import os
import string
import sys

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

PAPERS = {"letter": (215.9, 279.4), "a4": (210.0, 297.0)}   # mm, portrait
MARGIN = 12.0        # mm kept clear on every edge (printers can't print to the edge)
GAP = 14.0           # mm between nested pieces on the sheet
INK = "black"


# ------------------------------------------------------------------ nesting

def shelf_pack(pieces, sheet_w, max_h=20000.0):
    """Nest the pieces on a sheet `sheet_w` mm wide that grows downward, by TRANSLATION only
    (no rotation or flip, so every label keeps its orientation and the pattern prints the
    way it was drafted). Same raster + FFT fit as the fabric layouts in wardrobe.py:
    largest piece first, each one as high up the sheet as it fits, then as far left; small
    pieces fall into the gaps beside big ones. Pieces are kept 2 raster cells (10 mm) apart.
    A piece wider than the sheet widens it. Returns ([(piece, dx, dy)], sheet_w, sheet_h):
    dx, dy move the piece to its place on the sheet."""
    sheet_w = max(sheet_w, max(pc.bbox[1] - pc.bbox[0] for pc in pieces) + 3 * W.GAP * W.RES)
    # a mask carries GAP cells of padding on each side; the leading pad may hang off the
    # sheet's left edge, the piece itself never passes sheet_w
    rows, cols = int(sheet_w // W.RES) + W.GAP, int(max_h // W.RES)
    occ = np.zeros((rows, cols), np.float32)          # row = across the sheet, col = down it
    placed = []
    area = lambda pc: (pc.bbox[1] - pc.bbox[0]) * (pc.bbox[3] - pc.bbox[2])
    for pc in sorted(pieces, key=lambda p: -area(p)):
        cut = np.array(pc.cutline)
        lo = cut.min(axis=0)
        msk = W._raster((cut - lo)[:, ::-1])          # packer x = sheet y (down), y = sheet x
        h, w = msk.shape
        ov = W.fftconvolve(occ, msk[::-1, ::-1].astype(np.float32), mode="valid")
        cand = np.argwhere(ov < 0.5)
        if not len(cand):
            raise RuntimeError("%s does not fit the sheet" % pc.ref)
        k = np.lexsort((cand[:, 0], cand[:, 1] + w, cand[:, 1]))[0]   # highest, then shortest, then leftmost
        r, c = cand[k]
        occ[r:r + h, c:c + w] += msk
        dx = (r + W.GAP) * W.RES - lo[0]
        dy = (c + W.GAP) * W.RES - lo[1]
        placed.append((pc, dx, dy))
    sheet_w = max([sheet_w] + [pc.bbox[1] + dx for pc, dx, dy in placed])
    sheet_h = max(pc.bbox[3] + dy for pc, dx, dy in placed)
    return placed, sheet_w, sheet_h


def page_grid(sheet_w, sheet_h, tile_w, tile_h):
    cols = max(1, int(math.ceil(sheet_w / tile_w - 1e-9)))
    rows = max(1, int(math.ceil(sheet_h / tile_h - 1e-9)))
    return cols, rows


def col_letter(i):
    letters = string.ascii_uppercase
    return letters[i] if i < 26 else letters[i // 26 - 1] + letters[i % 26]


def page_id(c, r):
    return "%s%d" % (col_letter(c), r + 1)


def pieces_on_page(placed, c, r, tile_w, tile_h):
    x0, y0 = c * tile_w, r * tile_h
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


def draw_tile_page(pdf, paper, placed, c, r, cols, rows, tile_w, tile_h, G, pid_set):
    fig, ax, pw, ph = _page(paper)
    fx0, fy0 = MARGIN, MARGIN
    # the pieces, shifted so this tile's origin sits at the frame corner, clipped to it
    ox, oy = fx0 - c * tile_w, fy0 - r * tile_h
    for pc, dx, dy in placed:
        W.draw_piece(ax, pc, dx + ox, dy + oy, paper=True)
    clip = plt.Rectangle((fx0, fy0), tile_w, tile_h, transform=ax.transData)
    W.clip_all(ax, clip)
    # frame + registration triangles on each edge
    ax.add_patch(plt.Rectangle((fx0, fy0), tile_w, tile_h, fill=False, edgecolor=INK, lw=0.8))
    t = 4.0
    for (x, y, dx, dy) in ((fx0 + tile_w / 2, fy0, 0, 1), (fx0 + tile_w / 2, fy0 + tile_h, 0, -1),
                           (fx0, fy0 + tile_h / 2, 1, 0), (fx0 + tile_w, fy0 + tile_h / 2, -1, 0)):
        tri = [(x - t * dy, y - t * dx), (x + t * dy, y + t * dx), (x + dx * t * 1.2, y + dy * t * 1.2)]
        ax.add_patch(plt.Polygon(tri, closed=True, facecolor=INK, edgecolor="none"))
    # page ID (corner, inside the frame, boxed) and the neighbours in the margins
    pid = page_id(c, r)
    ax.text(fx0 + 3, fy0 + 3, pid, fontsize=16, fontweight="bold", ha="left", va="top",
            bbox=dict(boxstyle="square,pad=0.25", facecolor="white", edgecolor=INK, lw=0.8))
    ax.text(fx0 + tile_w - 3, fy0 + tile_h - 3, pid, fontsize=10, ha="right", va="bottom",
            color=(0.35, 0.35, 0.35))
    def nb(cc, rr):
        if not (0 <= cc < cols and 0 <= rr < rows):
            return None
        q = page_id(cc, rr)
        return "page %s" % q if q in pid_set else "%s: blank, not printed" % q

    for txt, x, y, rot in ((nb(c, r - 1), pw / 2, MARGIN / 2, 0), (nb(c, r + 1), pw / 2, ph - MARGIN / 2, 0),
                           (nb(c - 1, r), MARGIN / 2, ph / 2, 90), (nb(c + 1, r), pw - MARGIN / 2, ph / 2, 90)):
        if txt:
            ax.text(x, y, txt, fontsize=8, ha="center", va="center", rotation=rot,
                    color=(0.35, 0.35, 0.35))
    if not pieces_on_page(placed, c, r, tile_w, tile_h):
        ax.text(pw / 2, ph / 2, "%s\nnothing on this page" % pid, fontsize=16, ha="center",
                va="center", color=(0.5, 0.5, 0.5))
    ax.text(pw - MARGIN, MARGIN / 2, "%s  —  %s  %s  —  print at 100%%" % (
        G.title, paper.upper(), pid), fontsize=7, ha="right", va="center", color=(0.35, 0.35, 0.35))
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


def draw_cover(pdf, paper, G, placed, sheet_w, sheet_h, cols, rows, tile_w, tile_h, pids, per_piece,
               blanks=()):
    # ---- page 1: how to print, test square, small map
    fig, ax, pw, ph = _page(paper)
    x, y = MARGIN, MARGIN
    ax.text(x, y, "%s — paper pattern (%s)" % (G.title, paper.upper()), fontsize=15,
            fontweight="bold", va="top")
    y += 9
    ax.text(x, y, _wrap("%d pieces on %d pattern pages (%d columns x %d rows) + these 2 pages. %s" % (
        len(placed), len(pids), cols, rows, G.blurb), 120), fontsize=7.5, va="top", linespacing=1.3)
    y += 13
    blank_note = (" Pages with nothing on them are NOT included: %s (the grid simply has a gap "
                  "there; the pieces around it still line up)." % ", ".join(blanks)) if blanks else ""
    steps = ["PRINT at 100%% / Actual size, %s portrait, single-sided. Turn OFF 'fit to page' "
             "and 'shrink to printable area'. Print this page first." % paper.upper(),
             "CHECK the test square below with a ruler: 100 mm by 100 mm, and the bar is 4 in. If it "
             "is off, fix the printer scaling before printing the rest.",
             "ASSEMBLE in rows: A1 B1 C1 ... then A2 B2 ... For each page, cut or fold back the "
             "RIGHT and BOTTOM margins along the frame line, lay the page over its right / lower "
             "neighbour so the frame lines and the triangles coincide, and tape." + blank_note,
             "CUT OUT each piece on the SOLID black line (seam allowance is included). The grey dashes "
             "are the stitching line; lettered notches: same letter on two pieces = those points meet. "
             "Pieces marked PLACE ON FOLD are half pieces: put that edge on the fabric fold.",
             "Only need one piece? Page 2 lists the pages of every piece."]
    for k, s in enumerate(steps):
        ax.text(x, y, "%d." % (k + 1), fontsize=8, fontweight="bold", va="top")
        ax.text(x + 7, y, _wrap(s, 108), fontsize=8, va="top", linespacing=1.3)
        y += 5.2 * (1 + _wrap(s, 108).count("\n")) + 2.5
    # test square: 100 x 100 mm with a 4 in bar under it
    sx, sy = x, y + 3
    ax.add_patch(plt.Rectangle((sx, sy), 100, 100, fill=False, edgecolor=INK, lw=1.2))
    for k in range(0, 101, 10):
        ax.plot([sx + k, sx + k], [sy + 100, sy + 100 - (5 if k % 50 else 8)], color=INK, lw=0.8)
        ax.plot([sx, sx + (5 if k % 50 else 8)], [sy + k, sy + k], color=INK, lw=0.8)
    ax.text(sx + 50, sy + 50, "TEST SQUARE\n100 x 100 mm", fontsize=10, ha="center", va="center")
    by = sy + 100 + 14
    ax.plot([sx, sx + 4 * MM_PER_IN], [by, by], color=INK, lw=1.2)
    for k in range(0, 5):
        ax.plot([sx + k * MM_PER_IN] * 2, [by, by - 6], color=INK, lw=0.8)
        ax.text(sx + k * MM_PER_IN, by - 7.5, str(k), fontsize=7, ha="center", va="bottom")
    ax.text(sx + 2 * MM_PER_IN, by + 3, "4 in = 101.6 mm", fontsize=8, ha="center", va="top")
    mx0 = sx + 118
    used = draw_map(ax, mx0, sy, pw - MARGIN - mx0, ph - MARGIN - sy - 12, placed, cols, rows,
                    tile_w, tile_h, pids)
    ax.text(mx0, sy + used + 3, _wrap("Page map (bigger on page 2): grey pages are blank and "
            "left out. Sheet %.0f x %.0f mm." % (sheet_w, sheet_h), 40), fontsize=6.5, va="top")
    pdf.savefig(fig)
    plt.close(fig)
    # ---- page 2: big map + every piece's pages
    fig, ax, pw, ph = _page(paper)
    y = MARGIN
    ax.text(MARGIN, y, "%s — page map and piece index" % G.title, fontsize=13, fontweight="bold", va="top")
    y += 10
    n = sum(1 for pc in G.pieces if pc in per_piece)
    table_h = 7 + 3.6 * n
    used = draw_map(ax, MARGIN, y, pw - 2 * MARGIN, ph - 2 * MARGIN - y - table_h - 8, placed,
                    cols, rows, tile_w, tile_h, pids, min_font=5.0)
    y += used + 8
    ax.text(MARGIN, y, "Pieces and their pages", fontsize=9, fontweight="bold", va="top")
    y += 6
    for pc in G.pieces:
        if pc not in per_piece:
            continue
        bx0, bx1, by0, by1 = pc.bbox
        line = "%-4s %-22s %-36s %4.0f x %4.0f mm   %s" % (
            pc.id, pc.name, pc.cut_text()[4:], bx1 - bx0, by1 - by0, " ".join(per_piece[pc]))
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

def make_pdf(G, out_pdf, paper="letter", pieces=None, cols=None, blanks=True):
    """One PDF for garment G. blanks=True (default) keeps the empty grid pages (each says
    'nothing on this page') so the printed stack is a complete rectangle and the page IDs
    run without gaps; blanks=False leaves them out and names them on page 1 and in the
    neighbours' margins."""
    pw, ph = PAPERS[paper]
    tile_w, tile_h = pw - 2 * MARGIN, ph - 2 * MARGIN
    pcs = [pc for pc in G.pieces if pieces is None or pc.id in pieces]
    if not pcs:
        raise SystemExit("%s: no pieces match %s" % (G.title, pieces))
    widest = max(pc.bbox[1] - pc.bbox[0] for pc in pcs)
    ncol = cols or max(3, int(math.ceil((widest + 3 * W.GAP * W.RES) / tile_w)))
    placed, sheet_w, sheet_h = shelf_pack(pcs, ncol * tile_w)
    ncols, nrows = page_grid(sheet_w, sheet_h, tile_w, tile_h)
    grid = [(c, r) for r in range(nrows) for c in range(ncols)]
    inked = [(c, r) for c, r in grid if pieces_on_page(placed, c, r, tile_w, tile_h)]
    pages = grid if blanks else inked
    pids = [page_id(c, r) for c, r in pages]
    blank_ids = [page_id(c, r) for c, r in grid if (c, r) not in inked]
    per_piece = {}
    for c, r in inked:
        for pc in pieces_on_page(placed, c, r, tile_w, tile_h):
            per_piece.setdefault(pc, []).append(page_id(c, r))
    os.makedirs(os.path.dirname(out_pdf), exist_ok=True)
    with PdfPages(out_pdf) as pdf:
        draw_cover(pdf, paper, G, placed, sheet_w, sheet_h, ncols, nrows, tile_w, tile_h, set(pids),
                   per_piece, blanks=() if blanks else blank_ids)
        for c, r in pages:
            draw_tile_page(pdf, paper, placed, c, r, ncols, nrows, tile_w, tile_h, G, set(pids))
        d = pdf.infodict()
        d["Title"] = "%s paper pattern (%s)" % (G.title, paper)
    return dict(pages=len(pages) + 2, cols=ncols, rows=nrows, sheet=(sheet_w, sheet_h), ids=pids,
                blank=blank_ids)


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
    cols, rows = page_grid(sw, sh, tw, th)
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
    ok = ok1 and ok2 and ok3
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", nargs="*", choices=list(BUILDERS), help="garments (default all)")
    ap.add_argument("--pieces", nargs="*", help="piece IDs to include, e.g. H3 H6 (default all)")
    ap.add_argument("--paper", choices=list(PAPERS), default="letter")
    ap.add_argument("--cols", type=int, help="pages across the sheet (default: 3, more for a wider piece)")
    ap.add_argument("--no-blanks", dest="blanks", action="store_false",
                    help="leave out grid pages with nothing on them (saves paper; page 1 and the "
                         "neighbours' margins name them). Default: print them, each marked 'nothing on "
                         "this page', so the page IDs run without gaps")
    ap.add_argument("--measurements", default=os.path.join(PROJECT, "models", "measurements.json"))
    ap.add_argument("--out", default=os.path.join(PROJECT, "out", "wardrobe"))
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    raw, m = W.load_measurements(args.measurements)
    for gname in args.only or list(BUILDERS):
        G = BUILDERS[gname](m)
        out = os.path.join(args.out, G.key, "print", "%s_%s%s.pdf" % (
            G.key, args.paper, ("_" + "_".join(args.pieces)) if args.pieces else ""))
        rep = make_pdf(G, out, args.paper, pieces=args.pieces, cols=args.cols, blanks=args.blanks)
        print("%-16s %3d pages (%d x %d grid, sheet %.0f x %.0f mm%s) -> %s" % (
            G.title, rep["pages"], rep["cols"], rep["rows"], rep["sheet"][0], rep["sheet"][1],
            ("; blank, %s: %s" % ("printed" if args.blanks else "left out", " ".join(rep["blank"])))
            if rep["blank"] else "", out))
    print("Print at 100%% (Actual size), %s, portrait. Check the test square on page 1 first." % args.paper.upper())
    return 0


if __name__ == "__main__":
    sys.exit(main())
