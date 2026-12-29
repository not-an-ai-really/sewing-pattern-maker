#!/usr/bin/env python3
"""
sizes.py - one garment in several sizes: every piece nested in all of them, each size a layer of the PDF.

    python tools\\sizes.py tee --kind men --sizes S M L XL                    # one large sheet, for a projector or a copy shop
    python tools\\sizes.py skirt --kind women --sizes "US 8" "US 10" --paper a4   # pages to print at home
    python tools\\sizes.py tee --people models\\anna.json models\\ben.json       # people instead of sizes
    python tools\\sizes.py --selftest

Each size is drafted from its own body (the table of sizes in fit.py: averages, not a standard) in the design and fit style that the
measurements file holds; nothing is scaled up from another size. A person's own fit corrections are left out, they are for one body.
Of each piece the sizes lie over each other: on the fold line where there is one, and by their middles.

The layers: "Size M" has the size's cut line, notches and marks; "Size M: stitching line" is there too, switched off at first.
What all sizes share (names, how many to cut, the grain, the squares to measure) is on no layer. In a reader with layers (Adobe Reader,
Okular, the projector page here) show only the sizes you want before printing; on paper each has a colour and a pattern of dashes.
"""
import argparse
import math
import os
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

import cutter
import export
import fit
import wardrobe as W
from drafting import MM_PER_IN, cut_lines

PT = 72 / MM_PER_IN                    # points in a millimetre
MAX_SIDE = 14400 / PT                  # mm: the longest page a PDF may have in plain points
SHEET = 890.0                          # mm: a 36 in roll with its margins
MARGIN = 10.0                          # mm around a home-printed page
PAPERS = {"a4": (210.0, 297.0), "letter": (215.9, 279.4)}
BLOCK = (188.0, 238.0)                 # mm: the box with the title, the squares and the sizes
MAX_SIZES = 12
STYLES = [((0.00, 0.00, 0.00), ()), ((0.80, 0.10, 0.10), (12, 3)), ((0.05, 0.30, 0.80), (6, 3)), ((0.00, 0.50, 0.20), (12, 3, 2, 3)),
          ((0.60, 0.15, 0.65), (3, 2)), ((0.75, 0.40, 0.00), (12, 3, 2, 3, 2, 3)), ((0.00, 0.50, 0.55), (20, 4)), ((0.45, 0.45, 0.45), (6, 2, 2, 2)),
          ((0.85, 0.20, 0.50), (16, 3, 5, 3)), ((0.35, 0.25, 0.10), (2, 2)), ((0.35, 0.45, 0.85), (9, 5)), ((0.45, 0.60, 0.05), (4, 4, 12, 4))]


class SizeError(ValueError):
    pass


# ------------------------------------------------------------------ the garment in every size

def bodies(kind, names, height):
    """[(size, a person's file)] for sizes of fit.SIZES."""
    known = [n for n, _c in fit.SIZES[kind]]
    wrong = [n for n in names if n not in known]
    if wrong:
        raise SizeError("there is no size %s for %s; there are: %s" % (", ".join(wrong), kind, ", ".join(known)))
    return [(n, fit.standard_body(kind, n, height)) for n in known if n in names]


def draft(key, who, like=None):
    """[(size, Garment)], [(size, why it could not be drafted)]. like: a person's file whose design and fit style are used."""
    if not who:
        raise SizeError("choose at least one size")
    if len(who) > MAX_SIZES:
        raise SizeError("%d sizes are too many for one sheet; %d at most" % (len(who), MAX_SIZES))
    if len({n for n, _ in who}) < len(who):
        raise SizeError("two of the sizes have the same name")
    import needs
    good, bad = [], []
    for name, raw in who:
        raw = dict(raw)
        if like is not None:
            raw.pop("design", None)
            if (like.get("design") or {}).get(key):
                raw["design"] = {key: like["design"][key]}
        try:
            fit.validate_measurements(raw, "mm", women=W.has_womens([key]) or None, needed=needs.needed(raw, [key]))
            G = W.build_garment(key, raw, fit.numeric(raw), fit.style_for(like, key) if like is not None else None, name)
            wrong = W.failed_checks(G)
            if wrong:
                raise ValueError("; ".join(c[0] for c in wrong[:3]) + " do not fit together")
            good.append((name, G))
        except fit.MeasurementError as ex:
            bad.append((name, "; ".join(line.replace("ERROR: ", "") for line in fit.report([q for q in ex.issues if q[0] == "error"]))))
        except (ValueError, ArithmeticError, LookupError, RuntimeError) as ex:
            bad.append((name, str(ex) or type(ex).__name__))
    if not good:
        raise SizeError("no size could be drafted: %s" % "; ".join("%s: %s" % b for b in bad))
    return good, bad


class Nest:
    """One piece in every size, each moved so that they lie over each other. What paper.shelf_pack asks of a piece is here too."""

    def __init__(self, name, pieces):
        self.name = name
        self.sizes = []                                  # [(size, piece, how it is moved)]
        for size, pc in pieces:
            S = np.asarray(pc.seam, float)
            x, y = S.T
            c = x * np.roll(y, -1) - np.roll(x, -1) * y
            mid = np.array([((x + np.roll(x, -1)) * c).sum(), ((y + np.roll(y, -1)) * c).sum()]) / (3 * c.sum())
            if pc.fold:
                p0, p1 = (np.asarray(p, float) for p in pc.fold[0])
                d = (p1 - p0) / np.hypot(*(p1 - p0))
                nrm = np.array([-d[1], d[0]])
                mid = mid - nrm * ((mid - p0) @ nrm)
            self.sizes.append((size, pc, -mid))
        self.main = self.sizes[len(self.sizes) // 2]     # (the one the names and the grain are taken from)
        self.ref = self.main[1].ref
        self.cutline = np.vstack([np.asarray(pc.cutline, float) + off for _n, pc, off in self.sizes])

    @property
    def bbox(self):
        a = self.cutline
        return a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()

    def cells(self):
        """The cells of the packer that any of the sizes takes."""
        lo = self.cutline.min(axis=0)
        masks = [W._raster((np.asarray(pc.cutline, float) + off - lo)[:, ::-1]) for _n, pc, off in self.sizes]
        out = np.zeros(np.max([m.shape for m in masks], axis=0), bool)
        for m in masks:
            out[:m.shape[0], :m.shape[1]] |= m
        return out, lo


class _Box:
    """The box with the title and the squares, packed among the pieces."""
    ref = "title"
    cutline = np.array([(0, 0), (BLOCK[0], 0), BLOCK, (0, BLOCK[1])], float)
    bbox = (0.0, BLOCK[0], 0.0, BLOCK[1])

    def cells(self):
        return W._raster(self.cutline[:, ::-1]), np.zeros(2)


def nests(made):
    """[Nest] of a garment drafted in several sizes, and what to say about pieces that not every size has."""
    order, by = [], {}
    for size, G in made:
        seen = {}
        for pc in G.pieces:
            seen[pc.name] = seen.get(pc.name, 0) + 1
            key = (pc.name, seen[pc.name])
            if key not in by:
                order.append(key)
            by.setdefault(key, []).append((size, pc))
    out, notes = [], []
    for key in order:
        out.append(Nest(key[0], by[key]))
        gone = [n for n, _ in made if n not in [s for s, _pc in by[key]]]
        if gone:
            notes.append("%s: not in size %s" % (key[0], ", ".join(gone)))
    return out, notes


def pack(things, width):
    import paper
    ways = {(id(t), 0): (t,) + t.cells() for t in things}
    size = lambda t: -math.inf if isinstance(t, _Box) else -(t.bbox[1] - t.bbox[0]) * (t.bbox[3] - t.bbox[2])
    placed, w, h = paper.shelf_pack(things, width, order=size, ways=ways, max_h=40000.0)
    return placed, w + W.RES, h + 2 * W.RES


# ------------------------------------------------------------------ a PDF with layers, written by hand

def _s(text):
    t = str(text).replace("\u2014", "-").replace("\u2019", "'").encode("cp1252", "replace").decode("cp1252")
    return "(%s)" % t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


class Ink:
    """Lines and words, mm, y down, each on a layer (None: always shown)."""

    def __init__(self, h):
        self.h, self.parts = h, []                       # [(layer, PDF operators)]

    def line(self, pts, layer=None, closed=False, w=0.25, dash=(), colour=(0, 0, 0)):
        P = np.asarray(pts, float)
        q = ["%.2f %.2f %s" % (x * PT, (self.h - y) * PT, "l" if i else "m") for i, (x, y) in enumerate(P)]
        self.parts.append((layer, "%.2f w [%s] 0 d %.2f %.2f %.2f RG %s %s" % (
            w * PT, " ".join("%.2f" % (v * PT) for v in dash), *colour, " ".join(q), "s" if closed else "S")))

    def words(self, at, text, size=3.0, layer=None, bold=False, centre=False, turn=0.0, colour=(0, 0, 0)):
        x, y = at
        c, s = math.cos(math.radians(turn)), math.sin(math.radians(turn))
        if centre:
            half = width_of(text, size, bold) / 2
            x, y = x - half * c + 0.35 * size * s, y + half * s + 0.35 * size * c
        self.parts.append((layer, "BT %.2f %.2f %.2f rg /F%d %.2f Tf %.4f %.4f %.4f %.4f %.2f %.2f Tm %s Tj ET" % (
            *colour, 2 if bold else 1, size * PT, c, s, -s, c, x * PT, (self.h - y) * PT, _s(text))))

    def stream(self, names):
        out, on = ["1 J 1 j"], None
        for layer, ops in self.parts + [(None, "")]:
            if layer != on:
                if on is not None:
                    out.append("EMC")
                if layer is not None:
                    out.append("/OC /%s BDC" % names[layer])
                on = layer
            out.append(ops)
        return "\n".join(out).encode("cp1252", "replace")


def width_of(text, size, bold=False):
    """About how wide words are in Helvetica (mm)."""
    narrow, wide = "iljtfr.,:;'!|()[] ", "mwMWABCDEGHKNOPQRSUVXY%&@0123456789"
    em = sum(0.30 if c in narrow else 0.62 if c in wide else 0.52 for c in str(text))
    return em * size * (1.06 if bold else 1.0)


def write_pdf(path, layers, forms, pages, title):
    """forms: {name: (w mm, h mm, Ink)}; pages: [(w mm, h mm, [(form, x0, y0, x1, y1, at x, at y)], Ink)]: the part of a form between
    x0,y0 and x1,y1 put with its corner at x, y. layers: [(name, shown at first, None or the layer it belongs under)]."""
    objs = []

    def add(body):
        objs.append(body)
        return len(objs)

    def stream(head, data):
        z = zlib.compress(data)
        return add(b"<< " + head.encode("cp1252") + b" /Filter /FlateDecode /Length %d >>\nstream\n" % len(z) + z + b"\nendstream")
    cat, tree = add(None), add(None)
    fonts = [add(b"<< /Type /Font /Subtype /Type1 /BaseFont /%s /Encoding /WinAnsiEncoding >>" % f) for f in (b"Helvetica", b"Helvetica-Bold")]
    ocg = {n: add(b"<< /Type /OCG /Name " + _s(n).encode("cp1252") + b" >>") for n, _on, _under in layers}
    short = {n: "L%d" % i for i, (n, _on, _u) in enumerate(layers)}
    res = "/Font << /F1 %d 0 R /F2 %d 0 R >> /Properties << %s >>" % (*fonts, " ".join("/%s %d 0 R" % (short[n], ocg[n]) for n in ocg))
    made = {k: stream("/Type /XObject /Subtype /Form /BBox [0 0 %.3f %.3f] /Resources << %s >>" % (w * PT, h * PT, res), ink.stream(short))
            for k, (w, h, ink) in forms.items()}
    xo = "/XObject << %s >>" % " ".join("/%s %d 0 R" % kv for kv in made.items())
    kids = []
    for w, h, put, ink in pages:
        unit = max(1.0, math.ceil(10 * max(w, h) / (MAX_SIDE - 1)) / 10)
        ops = ["q %.8f 0 0 %.8f 0 0 cm" % (1 / unit, 1 / unit)]
        for name, x0, y0, x1, y1, ax, ay in put:
            fh = forms[name][1]
            ops.append("q %.3f %.3f %.3f %.3f re W n 1 0 0 1 %.3f %.3f cm /%s Do Q" % (
                ax * PT, (h - ay - (y1 - y0)) * PT, (x1 - x0) * PT, (y1 - y0) * PT, (ax - x0) * PT, (h - ay + y0 - fh) * PT, name))
        ops.append(ink.stream(short).decode("cp1252") if ink else "")
        c = stream("", "\n".join(ops + ["Q"]).encode("cp1252"))
        kids.append(add(("<< /Type /Page /Parent %d 0 R /MediaBox [0 0 %.3f %.3f]%s /Contents %d 0 R /Resources << %s %s >> >>" % (
            tree, w * PT / unit, h * PT / unit, " /UserUnit %.1f" % unit if unit > 1 else "", c, res, xo)).encode()))
    objs[tree - 1] = ("<< /Type /Pages /Kids [%s] /Count %d >>" % (" ".join("%d 0 R" % k for k in kids), len(kids))).encode()
    ref = lambda L: " ".join("%d 0 R" % ocg[n] for n in L)
    order = []
    for n, _on, under in layers:
        if under is None:
            kids_ = [m for m, _o, u in layers if u == n]
            order.append(ref([n]) + (" [%s]" % ref(kids_) if kids_ else ""))
    objs[cat - 1] = ("<< /Type /Catalog /Version /1.6 /Pages %d 0 R /PageMode /UseOC /ViewerPreferences << /PrintScaling /None >> /OCProperties << /OCGs [%s] "
                     "/D << /Name (Sizes) /BaseState /ON /Order [%s] /ON [%s] /OFF [%s] >> >> >>" % (
                         tree, ref(ocg), " ".join(order), ref([n for n, on, _u in layers if on]), ref([n for n, on, _u in layers if not on]))).encode()
    info = add(b"<< /Title " + _s(title).encode("cp1252") + b" /Producer (Sewing Pattern Maker) >>")
    out, offs = bytearray(b"%PDF-1.6\n%\xe2\xe3\xcf\xd3\n"), []
    for k, body in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % k + body + b"\nendobj\n"
    at = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root %d 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, cat, info, at)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    try:
        with open(tmp, "wb") as f:
            f.write(out)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


# ------------------------------------------------------------------ what is drawn

layer_name = lambda size: "Size %s" % size
stitch_name = lambda size: "Size %s: stitching line" % size


def inside(ring, p):
    from matplotlib.path import Path
    return bool(Path(ring).contains_point(p))


def draw_nest(ink, N, dx, dy, style):
    """One piece in all its sizes at its place."""
    for size, pc, off in N.sizes:
        colour, dash = style[size]
        L, at = layer_name(size), off + [dx, dy]
        k = export.piece_marks(pc)
        ink.line(np.asarray(pc.cutline) + at, L, True, 0.5, dash, colour)
        ink.line(np.asarray(pc.seam) + at, stitch_name(size), True, 0.2, (3, 2), colour)
        for pts, st in k["lines"]:
            if len(pts) > 1:
                ink.line(np.asarray(pts) + at, L, False, 0.25, (2, 2) if export.DASH.get(st) else (), colour)
        for p0, p1, letter, lp in k["notches"]:
            ink.line([p0 + at, p1 + at], L, False, 0.4, (), colour)
            if letter:
                ink.words(lp + at, letter, 3.2, L, True, True, colour=colour)
        for c, r in k["buttons"]:
            t = np.linspace(0, 2 * np.pi, 17)[:-1]
            ink.line(np.c_[c[0] + r * np.cos(t), c[1] + r * np.sin(t)] + at, L, True, 0.25, (), colour)
        for a, b in k["holes"]:
            ink.line([np.asarray(a) + at, np.asarray(b) + at], L, False, 0.4, (), colour)
    # each line's size written on it: every size at a place of its own along the outline, where its line is clear of the others
    n = len(N.sizes)
    for i, (size, pc, off) in enumerate(N.sizes):
        C = np.asarray(pc.cutline, float)
        ring = C
        if pc.fold:                                      # (not on the fold: there the lines of all sizes are one)
            p0, p1 = (np.asarray(p, float) for p in pc.fold[0])
            nrm = np.array([-(p1 - p0)[1], (p1 - p0)[0]]) / np.hypot(*(p1 - p0))
            on = np.abs((C - p0) @ nrm) < 0.6
            C = np.roll(C, -next((q for q in range(len(C)) if on[q] and not on[(q + 1) % len(C)]), 0), axis=0)
            on = np.abs((C - p0) @ nrm) < 0.6
            last = next((q for q in range(1, len(C)) if on[q]), len(C) - 1)
            C = C[:last + 1]
        run = np.r_[0, np.cumsum(np.hypot(*(C[1:] - C[:-1]).T))]
        for part in (0.12, 0.62):
            want = run[-1] * ((part + 0.30 * i / max(1, n)) % 1.0)
            j = min(max(int(np.searchsorted(run, want)) - 1, 0), len(C) - 2)
            a, b = C[j], C[j + 1]
            t = (want - run[j]) / max(run[j + 1] - run[j], 1e-9)
            d = (b - a) / max(np.hypot(*(b - a)), 1e-9)
            deg = math.degrees(math.atan2(-d[1], d[0]))
            deg = deg - 180 if deg > 90 else deg + 180 if deg < -90 else deg
            spot, side = a + (b - a) * t, np.array([d[1], -d[0]])
            side = side if inside(ring, spot + side * 0.5) else -side
            ink.words(spot + side * 2.6 + off + [dx, dy], size, 3.2, layer_name(size), True, True, deg, style[size][0])
    # what they share, from the size in the middle
    size, pc, off = N.main
    at = off + [dx, dy]
    k = export.piece_marks(pc)
    if k["grain"] is not None:
        a, b, heads = k["grain"]
        ink.line([a + at, b + at], w=0.3)
        for hd in heads:
            ink.line(np.asarray(hd) + at, w=0.3)
    small = min((q for _n, q, _o in N.sizes), key=lambda q: (q.bbox[1] - q.bbox[0]) * (q.bbox[3] - q.bbox[2]))
    soff = next(o for _n, q, o in N.sizes if q is small)
    said = ["%s  %s" % (pc.id, pc.name)] + cut_lines(pc.cuts)
    wide = max(width_of(s, 1.0, i == 0) for i, s in enumerate(said)) / 2
    spot = cutter.room_for(np.asarray(small.cutline) + soff, np.asarray(pc.label_at if pc.label_at is not None else np.mean(pc.seam, axis=0)) + off,
                           wide, 1.35 * len(said) / 2, None if k["grain"] is None else np.array(k["grain"][:2]) + off)
    if spot:
        where, s, up = spot
        for i, words in enumerate(said):
            y = (i - (len(said) - 1) / 2) * 1.35 * s
            ink.words(where + [dx, dy] + (np.array([y, 0.0]) if up else np.array([0.0, y])), words, s, None, i == 0, True, 90 if up else 0)
    if pc.fold and np.hypot(*(np.asarray(pc.fold[0][1], float) - pc.fold[0][0])) > 60:
        a, b = (np.asarray(p, float) + at for p in pc.fold[0])
        d = (b - a) / np.hypot(*(b - a))
        inn = np.array([-d[1], d[0]])
        inn = inn if inn @ (np.mean(np.asarray(pc.seam), axis=0) + at - a) > 0 else -inn
        deg = (math.degrees(math.atan2(-d[1], d[0])) + 90) % 180 - 90
        ink.words((a + b) / 2 + inn * 8, "PLACE ON FOLD", 4.0, None, True, True, deg)


def draw_block(ink, x, y, title, made, style, how, notes):
    """Title, how to print, the two squares, and the sizes with their lines and bodies: BLOCK mm large."""
    w, h = BLOCK
    ink.line([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], None, True, 0.25, (), (.6, .6, .6))
    ink.words((x + 4, y + 9), title, 6.0, None, True)
    yy = y + 15
    for row in how:
        ink.words((x + 4, yy), row, 3.0)
        yy += 4.2
    yy += 1
    for sx, side, words in ((x + 4, 100.0, "100 x 100 mm"), (x + 112, 2 * MM_PER_IN, "2 x 2 in")):
        ink.line([(sx, yy), (sx + side, yy), (sx + side, yy + side), (sx, yy + side)], None, True, 0.35)
        ink.words((sx + side / 2, yy + side / 2), words, 5.0, None, True, True)
    ink.words((x + 112, yy + 60), "Measure one of these first.", 3.0)
    yy += 106
    cols = [("Size", None), ("Chest", "chest"), ("Waist", "waist_body"), ("Hips", "seat"), ("Height", "height")]
    xs = [x + 4 + v for v in (0, 72, 98, 124, 150)]
    for (t, _k), cx in zip(cols, xs):
        ink.words((cx, yy), t + (" (cm)" if _k == "chest" else ""), 3.2, None, True)
    for size, G in made:
        yy += 5.0
        colour, dash = style[size]
        ink.line([(x + 4, yy - 1), (x + 34, yy - 1)], layer_name(size), False, 0.5, dash, colour)
        ink.words((x + 37, yy), size, 3.4, layer_name(size), True, colour=colour)
        for (t, k), cx in zip(cols[1:], xs[1:]):
            if G.body.get(k):
                ink.words((cx, yy), "%.0f" % (G.body[k] / 10), 3.2, layer_name(size))
    for row in notes:
        yy += 4.6
        if yy < y + h - 2:
            ink.words((x + 4, yy), row, 2.8, None, False)


def write(made, path, paper=None, width=None, note=""):
    """The PDF. paper: None for one sheet, "a4" or "letter" for pages to stick together. -> dict of what came of it"""
    names = [n for n, _G in made]
    style = {n: STYLES[i % len(STYLES)] for i, n in enumerate(names)}
    N, notes = nests(made)
    title = "%s: %s" % (made[0][1].title, ", ".join(names))
    if width_of(title, 6.0, True) > BLOCK[0] - 8:
        title = "%s: %s to %s" % (made[0][1].title, names[0], names[-1])
    layers = [q for n in names for q in ((layer_name(n), True, None), (stitch_name(n), False, layer_name(n)))]
    how = ["Each size is a layer: show only the ones you want (Adobe Reader: Layers), then print at 100 %.",
           "The heavier line is the cut line, the seam allowance is in it. The stitching lines are layers too, hidden at first.",
           "Bodies are averages from a table: compare yours with the row below, measure the pattern before cutting."]
    if note:
        how.append(note)
    if paper is None:
        placed, w, h = pack([_Box()] + N, width or SHEET)
        ink = Ink(h)
        for t, dx, dy in placed:
            if isinstance(t, _Box):
                draw_block(ink, dx, dy, title, made, style, how, notes)
            else:
                draw_nest(ink, t, dx, dy, style)
        write_pdf(path, layers, {"Sheet": (w, h, ink)}, [(w, h, [("Sheet", 0, 0, w, h, 0, 0)], None)], title)
        return dict(pages=1, sheet=(w, h), placed=placed, notes=notes, layers=[q[0] for q in layers])
    pw, ph = PAPERS[paper]
    vw, vh = pw - 2 * MARGIN, ph - 2 * MARGIN
    best = None
    widest = max(t.bbox[1] - t.bbox[0] for t in N) + 4 * W.RES
    ways = [n for n in range(1, 9) if n * vw >= widest][:4] or [math.ceil(widest / vw)]
    for n in ways:
        placed, w, h = pack(N, n * vw - W.RES)
        full = {(c, r) for t, dx, dy in placed for c, r in tiles_of(t, dx, dy, vw, vh)}
        cols, rows = 1 + max(c for c, _ in full), 1 + max(r for _, r in full)
        if best is None or len(full) < best[0]:
            best = (len(full), placed, w, h, cols, rows, full)
    _n, placed, w, h, cols, rows, full = best
    ink = Ink(rows * vh)
    for t, dx, dy in placed:
        draw_nest(ink, t, dx, dy, style)
    from paper import page_id
    ids = {q: page_id(*q) for q in full}
    how += ["Cut each page's right and lower margin off along its frame and lay it on the frame of the next: %d pages, %d across." % (len(full), cols)]
    cover = Ink(ph)
    draw_block(cover, MARGIN, MARGIN, title, made, style, how, notes)
    cell = min(4.5, 28.0 / rows)                          # the map of the pages, below the smaller square
    for c, r in sorted(full):
        x, y = MARGIN + 114 + c * cell * 1.8, MARGIN + 15 + 4.2 * len(how) + 1 + 66 + r * cell
        cover.line([(x, y), (x + cell * 1.8, y), (x + cell * 1.8, y + cell), (x, y + cell)], None, True, 0.2)
        cover.words((x + cell * .9, y + cell / 2), ids[c, r], cell * 0.6, None, False, True)
    pages = [(pw, ph, [], cover)]
    for r in range(rows):
        for c in range(cols):
            if (c, r) not in full:
                continue
            k = Ink(ph)
            grey = (.45, .45, .45)
            k.line([(MARGIN, MARGIN), (MARGIN + vw, MARGIN), (MARGIN + vw, MARGIN + vh), (MARGIN, MARGIN + vh)], None, True, 0.2, (), grey)
            near = "   ".join("%s: %s" % (w_, ids[q]) for w_, q in (("left", (c - 1, r)), ("right", (c + 1, r)), ("above", (c, r - 1)), ("below", (c, r + 1)))
                              if q in ids)
            k.words((MARGIN, MARGIN - 2.5), "%s     %s" % (ids[c, r], near), 3.2, None, True, colour=grey)
            k.words((MARGIN, ph - MARGIN + 4.5), title, 2.6, colour=grey)
            pages.append((pw, ph, [("Sheet", c * vw, r * vh, (c + 1) * vw, (r + 1) * vh, MARGIN, MARGIN)], k))
    write_pdf(path, layers, {"Sheet": (cols * vw, rows * vh, ink)}, pages, title)
    return dict(pages=len(pages), sheet=(cols * vw, rows * vh), placed=placed, notes=notes, layers=[q[0] for q in layers], grid=(cols, rows, sorted(full)))


def tiles_of(t, dx, dy, vw, vh):
    """The pages that any size of a piece touches: lines, or the inside of the largest."""
    out = set()
    for _n, pc, off in t.sizes:
        C = np.asarray(pc.cutline, float) + off + [dx, dy]
        D = np.roll(C, -1, axis=0) - C
        for p, d in zip(C, D):
            for s in np.linspace(0, 1, max(2, int(np.hypot(*d) / 5) + 1)):
                q = p + d * s
                out.add((max(0, int(q[0] // vw)), max(0, int(q[1] // vh))))
    c0, c1 = min(c for c, _ in out), max(c for c, _ in out)
    from matplotlib.path import Path
    for _n, pc, off in t.sizes[-1:]:                      # (a page wholly inside a piece holds its name or its grain: it is printed too)
        ring = Path(np.asarray(pc.cutline, float) + off + [dx, dy])
        for c in range(c0, c1 + 1):
            for r in range(min(r for _, r in out), max(r for _, r in out) + 1):
                if ring.contains_point(((c + .5) * vw, (r + .5) * vh)):
                    out.add((c, r))
    return out


def main(argv=None):
    from garments import BUILDERS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("garment", nargs="?", choices=list(BUILDERS))
    ap.add_argument("--kind", choices=list(fit.SIZES), help="whose table of sizes (default: women for women's garments, else men)")
    ap.add_argument("--sizes", nargs="+", help="default: the four in the middle of the table")
    ap.add_argument("--height", type=float, help="body height in mm (default 1780 for men, 1650 for women)")
    ap.add_argument("--people", nargs="+", help="measurement files of people, instead of sizes")
    ap.add_argument("--measurements", help="a person's file whose design and fit style of this garment are used")
    ap.add_argument("--paper", choices=["sheet"] + list(PAPERS), default="sheet")
    ap.add_argument("--width", type=float, help="mm across, for the one large sheet (default %.0f)" % SHEET)
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        import sizes_selftest
        return sizes_selftest.main()
    if not args.garment:
        ap.error("name a garment")
    try:
        like = W.load_measurements(args.measurements)[0] if args.measurements else None
        if args.people:
            who = [(fit.person_name(raw, p), raw) for p, raw in ((p, W.load_measurements(p)[0]) for p in args.people)]
        else:
            kind = args.kind or ("women" if W.has_womens([args.garment]) else "men")
            table = [n for n, _c in fit.SIZES[kind]]
            k = len(table) // 2
            who = bodies(kind, args.sizes or table[k - 2:k + 2], args.height or (1650 if kind == "women" else 1780))
        made, bad = draft(args.garment, who, like)
        for n, why in bad:
            print("LEFT OUT size %s: %s" % (n, why))
        out = args.out or os.path.join(W.default_out(), args.garment, "%s_sizes_%s.pdf" % (args.garment, args.paper))
        r = write(made, out, None if args.paper == "sheet" else args.paper, args.width)
        for n in r["notes"]:
            print("NOTE " + n)
        print("wrote %s: %d page%s, sheet %.0f x %.0f mm, sizes %s" % (out, r["pages"], "" if r["pages"] == 1 else "s", *r["sheet"], ", ".join(n for n, _ in made)))
    except (OSError, ValueError) as ex:
        print("ERROR: %s" % ex)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
