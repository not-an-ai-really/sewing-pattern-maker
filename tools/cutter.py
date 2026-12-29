#!/usr/bin/env python3
"""
cutter.py - the pattern for a machine: a cutting machine, laser, vinyl cutter or pen plotter.

    python tools\\cutter.py shirt                          # templates: each piece once, whole
    python tools\\cutter.py tee --fabric self --width 1400 # every copy to cut from the fabric
    python tools\\cutter.py tee --width 600 --length 900   # as many mats as it takes
    python tools\\cutter.py --selftest

Two files, both 1:1 (in out\\wardrobe\\<garment>\\export\\):
    <garment>_cut.svg   mm. Five layers, each with a colour of its own, so that a program for a machine can treat each differently:
                          CUT (red)      the cut line of each piece, one closed path, nothing else
                          NOTCH (orange) a slit at each notch, from the edge into the allowance, never as far as the stitching
                          SCORE (blue)   fold and crease lines inside the piece
                          DRAW (green)   for a pen: stitching line, darts and marks, grain, letters and names
                          CHECK (grey)   a square of 100 mm. Measure it first; switch it off before cutting
                        Letters are outlines, not text; no dashes, clips or transforms, which many of these programs read wrongly.
    <garment>.plt       the same as HPGL, which plotters and most cutters read: pen 1 cut, 2 notches, 3 fold lines, 4 everything
                        drawn, 5 the square; 40 units to a millimetre; X runs along the roll, Y across it. What is cut comes last.

A machine cannot cut "on the fold": pieces drafted as a half are opened out whole. With --fabric each piece is there as often as it
is cut, one of a pair mirrored, all with the grain along the roll; without it, once each, to make templates of paper or card.
"""
import argparse
import html
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

import export
from drafting import cut_lines

WIDTH = 900.0        # mm: a 36 in roll with its margins
EDGE = 5.0           # mm kept clear around the sheet
SQUARE = 100.0
SLIT = 5.0           # mm: a notch's slit, at most; it ends SAFE before the stitching line
SAFE = 2.0
SCORED = ("fold", "crease", "roll")
LAYERS = [("CHECK", "#808080", 5, "a 100 mm square: measure it, then switch this layer off"),
          ("DRAW", "#008000", 4, "pen: stitching line, marks, grain, names"),
          ("SCORE", "#0000ff", 3, "fold and crease lines"),
          ("NOTCH", "#ff8000", 2, "slits in the seam allowance"),
          ("CUT", "#ff0000", 1, "cut lines")]
UNITS = 40           # HPGL: plotter units per mm


class CutError(ValueError):
    pass


# ------------------------------------------------------------------ geometry

def opened(ring, p0, p1, tol=0.6):
    """A closed outline with one side on the line p0-p1, made whole: the half, then its mirror image."""
    S = np.asarray(ring, float)
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    d = (p1 - p0) / np.hypot(*(p1 - p0))
    nrm = np.array([-d[1], d[0]])
    off = (S - p0) @ nrm
    n = len(S)
    on = np.abs(off) < tol
    side = [on[i] and on[(i + 1) % n] for i in range(n)]
    if not any(side) or all(side) or (off.min() < -tol and off.max() > tol):
        raise CutError("the fold is not one straight side of the piece")
    starts = [i for i in range(n) if side[i] and not side[i - 1]]
    if len(starts) != 1:
        raise CutError("the fold is not one straight side of the piece")
    i = starts[0]
    j = i
    while side[j % n]:
        j += 1
    half = S[[k % n for k in range(j, i + n + 1)]]            # from the fold's far end round to its near one
    for k in (0, -1):
        half[k] -= nrm * ((half[k] - p0) @ nrm)
    return np.vstack([half, mirrored(half, p0, nrm)[::-1][1:-1]])


def mirrored(P, p0, nrm):
    P = np.asarray(P, float)
    return P - 2 * ((P - p0) @ nrm)[..., None] * nrm


def outlines(s, height):
    """The letters of s as closed lines about (0, 0), y down; capitals are `height` mm high."""
    from matplotlib.font_manager import FontProperties
    from matplotlib.textpath import TextPath
    path = TextPath((0, 0), s, size=height / 0.73, prop=FontProperties(family="DejaVu Sans"))
    out = [np.asarray(p) * [1, -1] for p in path.to_polygons() if len(p) > 2]
    if not out:
        return []
    a = np.vstack(out)
    mid = [(a[:, 0].min() + a[:, 0].max()) / 2, -height / 2]
    return [p - mid for p in out]


def room_for(ring, at, wide, high, clear=None, sizes=(8, 7, 6, 5.2, 4.5, 3.8, 3.2, 2.7, 2.2, 1.8, 1.4)):
    """(place, size, upright) for words that take 2 wide x 2 high at size 1: whole inside the ring, at `at` where they stay readable
    there, else where they can be largest. clear: a line (the grain arrow) they should not lie on."""
    from matplotlib.path import Path
    ring = np.asarray(ring, float)
    P = Path(ring)
    t = np.linspace(-1, 1, 13)
    box = np.vstack([np.c_[t, 0 * t - 1], np.c_[t, 0 * t + 1], np.c_[0 * t - 1, t], np.c_[0 * t + 1, t]])
    lo, hi = ring.min(axis=0), ring.max(axis=0)
    grid = np.stack(np.meshgrid(*[np.linspace(lo[k], hi[k], 24)[1:-1] for k in (0, 1)]), axis=-1).reshape(-1, 2)
    grid = grid[np.argsort(np.hypot(*(grid - at).T))]
    ways = [box * [wide, high] * 1.06, (box * [wide, high] * 1.06)[:, ::-1]]
    if clear is not None:
        g0, g1 = (np.asarray(p, float) for p in clear)
        dots = g0 + (g1 - g0) * np.linspace(0, 1, max(2, int(np.hypot(*(g1 - g0)) / 4) + 1))[:, None]
    for places, least, free in ((np.array([at]), 4.5, True), (grid, 4.5, True), (np.array([at]), 4.5, False), (grid, 0, False)):
        if free and clear is None:
            continue
        for s in sizes:
            for upright, b in enumerate(ways):
                if s < least or (b.max(axis=0) * 2 * s > hi - lo).any():
                    continue
                ok = P.contains_points((places[:, None] + b * s).reshape(-1, 2)).reshape(len(places), -1).all(axis=1)
                if free and ok.any():
                    ok &= ~(np.abs(places[:, None] - dots) < b.max(axis=0) * s + 1.0).all(axis=2).any(axis=1)
                if ok.any():
                    return places[int(np.argmax(ok))], s, bool(upright)
    return None


class Part:
    """One thing on the sheet: its lines by layer. cutline, bbox, transform ... are what paper.shelf_pack asks of a piece."""

    def __init__(self, ref, cutline):
        self.ref, self.cutline = ref, np.asarray(cutline, float)
        self.lines = {k: [] for k, _, _, _ in LAYERS}          # layer -> [(points, closed)]
        self.up = np.array([0.0, -1.0])                        # the way the grain runs
        self.at, self.words, self.grain = None, [], None
        self.half = None                                       # why it is still a half
        self.texts, self.label_rot = [], 0

    @property
    def bbox(self):
        a = self.cutline
        return a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()

    def transform(self, fn):
        each = lambda P: np.array([fn(p) for p in np.asarray(P, float)])
        self.cutline = each(self.cutline)
        self.lines = {k: [(each(p), c) for p, c in v] for k, v in self.lines.items()}
        zero = np.asarray(fn(np.zeros(2)), float)
        self.up = np.asarray(fn(self.up), float) - zero
        if self.at is not None:
            self.at = np.asarray(fn(self.at), float)
        if self.grain is not None:
            self.grain = each(self.grain)

    def moved(self, dx, dy):
        """Its lines at its place on the sheet: {layer: [(points, closed)]}, its name and letters written on it."""
        out = {k: [(p + [dx, dy], c) for p, c in v] for k, v in self.lines.items()}
        if self.at is not None and self.words:
            # as large as fits inside the piece where they stand, along it or across it
            text = [(k - (len(self.words) - 1) / 2, outlines(s, 1.0)) for k, s in enumerate(self.words)]
            wide = max(np.abs(p[:, 0]).max() for _, L in text for p in L)
            high = 1.7 * (len(text) - 1) / 2 + 0.7
            where = room_for(self.cutline, self.at, wide, high, self.grain)
            if where:
                at, size, upright = where
                turn = np.array([[0.0, 1.0], [-1.0, 0.0]]) if upright else np.eye(2)
                out["DRAW"] += [((p + [0, 1.7 * k]) * size @ turn.T + at + [dx, dy], True) for k, L in text for p in L]
        return out


def part(pc, mirror=False, grain_up=False, words=None):
    """A piece of a garment as a Part, opened out if it is cut on the fold."""
    k = export.piece_marks(pc)
    seam, cut = np.asarray(pc.seam, float), np.asarray(pc.cutline, float)
    half, both = None, lambda P: [np.asarray(P, float)]
    if pc.fold:
        try:
            if len(pc.fold) > 1:
                raise CutError("it has %d folds" % len(pc.fold))
            p0, p1 = (np.asarray(p, float) for p in pc.fold[0])
            seam, cut = opened(seam, p0, p1), opened(cut, p0, p1)
            d = (p1 - p0) / np.hypot(*(p1 - p0))
            nrm = np.array([-d[1], d[0]])

            def both(P):
                P = np.asarray(P, float)
                return [P] if np.abs((P - p0) @ nrm).max() < 0.6 else [P, mirrored(P, p0, nrm)]
        except CutError as ex:
            half = str(ex)
    T = Part(pc.ref, cut)
    T.half = half
    T.lines["CUT"].append((cut, True))
    T.lines["DRAW"].append((seam, True))
    for pts, st in k["lines"]:
        if len(pts) > 1:
            T.lines["SCORE" if st in SCORED else "DRAW"] += [(q, False) for q in both(pts)]
    for npnt, letter, double in pc.notches:
        q, u, out, far = pc.tick(npnt)
        for s in (-4.0, 4.0) if double else (0.0,):
            edge = q + u * s + out * far
            deep = min(SLIT, far - SAFE)
            if deep >= 1.0:
                T.lines["NOTCH"] += [(p, False) for p in both([edge, edge - out * deep])]
            T.lines["DRAW"] += [(p, False) for p in both([q + u * s, q + u * s - out * 4.0])]
        if letter:
            for at in both([q - out * 9.0]):
                T.lines["DRAW"] += [(p + at[0], True) for p in outlines(letter, 3.5)]
    if k["grain"] is not None:
        a, b, heads = k["grain"]
        T.lines["DRAW"] += [(np.array([a, b]), False)] + [(np.array(h), False) for h in heads]
        T.grain = np.array([a, b], float)
        up = np.asarray(a) - np.asarray(b)
        T.up = up / max(np.hypot(*up), 1e-9)
    for c, r in k["buttons"]:
        t = np.linspace(0, 2 * np.pi, 25)[:-1]
        T.lines["DRAW"] += [(p, True) for p in both(np.c_[c[0] + r * np.cos(t), c[1] + r * np.sin(t)])]
    for a, b in k["holes"]:
        T.lines["DRAW"] += [(p, False) for p in both([a, b])]
    T.at = np.asarray(pc.label_at if pc.label_at is not None else np.mean(np.asarray(pc.seam, float), axis=0), float)
    if mirror:
        T.transform(lambda p: np.array([-p[0], p[1]]))
    if grain_up:                                  # (fabric: a bias strip is turned until its grain runs along the roll)
        if T.up[1] > 0:
            T.up = -T.up
        a = math.atan2(T.up[0], -T.up[1])
        if abs(a) > 1e-6:
            c, s = math.cos(-a), math.sin(-a)
            T.transform(lambda p: np.array([c * p[0] - s * p[1], s * p[0] + c * p[1]]))
    T.words = [pc.ref] + (words if words is not None else [
        w.replace(" (on fold)", "" if half else " (whole, one layer)") for w in cut_lines(pc.cuts)])
    return T


def parts(G, fabric=None):
    """The garment's pieces as Parts: each once (templates), or with a fabric as often as it is cut from that."""
    if fabric is None:
        return [part(pc) for pc in G.pieces]
    out = []
    for pc in G.pieces:
        for fab, n, how in pc.cuts:
            if fab != fabric:
                continue
            for i in range(n):
                T = part(pc, mirror=how == "pair" and i % 2 == 1, grain_up=True, words=["%d of %d" % (i + 1, n)] if n > 1 else [])
                if T.half:
                    raise CutError("%s cannot be opened out whole: %s" % (pc.ref, T.half))
                out.append(T)
    if not out:
        raise CutError("nothing of %s is cut from %s; it has: %s" % (G.title, fabric, ", ".join(fabrics(G))))
    return out


def fabrics(G):
    out = []
    for pc in G.pieces:
        out += [f for f, _, _ in pc.cuts if f not in out]
    return out


def square():
    s = SQUARE
    T = Part("check square", [(0, 0), (s, 0), (s, s), (0, s)])
    T.lines["CHECK"] = [(T.cutline, True)] + [(p + [s / 2, s / 2], True) for p in outlines("100 mm", 8.0)]
    return T


class Sheet:
    def __init__(self, w, h, placed):
        self.w, self.h, self.placed = w, h, placed             # [(part, dx, dy)]

    def layers(self):
        out = {k: [] for k, _, _, _ in LAYERS}
        for T, dx, dy in self.placed:
            for k, v in T.moved(dx, dy).items():
                out[k].append((T.ref, v))
        return out


def sheets(things, width=WIDTH, length=None, check=True, turn=True):
    """The parts nested on sheets of width x length mm (length None: as long as it takes). turn: they may be turned by quarters,
    which is right for paper and wrong for fabric."""
    import paper
    left, out = list(things), []
    room = width - 2 * EDGE
    turns = (0, 1, 2, 3) if turn else (0,)
    for T in left:
        x0, x1, y0, y1 = T.bbox
        a, b = x1 - x0, y1 - y0
        fits = lambda w, h: w <= room and (length is None or h <= length - 2 * EDGE)
        if not (fits(a, b) or (turn and fits(b, a))):
            raise CutError("%s is %.0f x %.0f mm: too large for a machine that takes %.0f%s mm" % (
                T.ref, a, b, width, " x %.0f" % length if length else ""))
    while left:
        sq = square() if check else None
        first = lambda T: -math.inf if T is sq else -(T.bbox[1] - T.bbox[0]) * (T.bbox[3] - T.bbox[2])
        placed, w, h = paper.shelf_pack(([sq] if sq else []) + left, room, turns=turns, order=first)
        x0 = min(T.bbox[0] + dx for T, dx, dy in placed)
        y0 = min(T.bbox[2] + dy for T, dx, dy in placed)
        placed = [(T, dx - x0 + EDGE, dy - y0 + EDGE) for T, dx, dy in placed]
        if length is not None:
            here = [q for q in placed if q[0].bbox[3] + q[2] <= length - EDGE + 1e-6]
            if not [q for q in here if q[0].ref != "check square"]:
                raise CutError("%s does not fit beside the 100 mm square on %.0f x %.0f mm; leave the square out" % (
                    left[0].ref, width, length))
            gone = [q[0] for q in here]
            names = [T.ref for T in gone if T.ref != "check square"]
            rest = []
            for T in left:                                     # (a turned part is a copy: told apart by its name, as often as it is there)
                if T.ref in names:
                    names.remove(T.ref)
                else:
                    rest.append(T)
            placed, left = here, rest
        else:
            left = []
        if max(T.bbox[1] + dx for T, dx, dy in placed) > width + 0.01:
            raise CutError("the pieces do not fit beside each other on %.0f mm" % width)
        out.append(Sheet(width, length or max(T.bbox[3] + dy for T, dx, dy in placed) + EDGE, placed))
    return out


# ------------------------------------------------------------------ SVG

def svg(sheet, title):
    body = []
    L = sheet.layers()
    for name, colour, _pen, what in LAYERS:
        if not any(v for _, v in L[name]):
            continue
        gid = "check-100mm" if name == "CHECK" else name.lower()
        body.append('<g id="%s" inkscape:groupmode="layer" inkscape:label="%s" fill="none" stroke="%s" stroke-width="0.1">' % (
            gid, name, colour))
        body.append("<desc>%s</desc>" % html.escape(what))
        for ref, lines in L[name]:
            if name == "CUT":
                body += ['<path d="%s"><title>%s</title></path>' % (export._d(p, c), html.escape(ref)) for p, c in lines]
            elif lines:
                body.append('<path d="%s"/>' % " ".join(export._d(p, c) for p, c in lines))
        body.append("</g>")
    return export._svg_doc(sheet.w, sheet.h, "\n".join(body), title)


# ------------------------------------------------------------------ HPGL

def hpgl(sheet, only=None):
    """The sheet for a plotter: X along the roll (down the sheet), Y across it, nothing mirrored."""
    L = sheet.layers()
    out = ["IN;PA;"]
    to = lambda p: "%d,%d" % (round(p[1] * UNITS), round(p[0] * UNITS))
    for name, _c, pen, _w in LAYERS:
        lines = [q for _, v in L[name] for q in v]
        if not lines or (only and name not in only):
            continue
        out.append("SP%d;" % pen)
        for p, shut in lines:
            pts = [to(q) for q in p] + ([to(p[0])] if shut else [])
            pts = [pts[0]] + [b for a, b in zip(pts, pts[1:]) if a != b]
            if len(pts) < 2:
                continue
            out.append("PU%s;" % pts[0])
            out += ["PD%s;" % ",".join(pts[i:i + 40]) for i in range(1, len(pts), 40)]        # (some machines have small buffers)
    return "\n".join(out + ["PU0,0;", "SP0;"]) + "\n"


def read_hpgl(text):
    """{pen: [points in mm, sheet coordinates]} of such a file."""
    out, pen, cur, down = {}, 0, [], False
    end = lambda: out.setdefault(pen, []).append(np.array(cur)[:, ::-1] / UNITS) if len(cur) > 1 else None
    for cmd in text.replace("\n", "").split(";"):
        op, arg = cmd[:2], cmd[2:]
        v = [float(a) for a in arg.split(",")] if arg and op in ("PU", "PD") else []
        pts = list(zip(v[::2], v[1::2]))
        if op == "SP":
            end()
            pen, cur = int(arg), []
        elif op == "PU":
            end()
            cur = pts[-1:]
        elif op == "PD":
            cur += pts
    return out


# ------------------------------------------------------------------ files

def write(G, outdir, width=WIDTH, length=None, fabric=None, check=True, formats=("svg", "plt")):
    """The files of one garment; returns their paths. Files of an earlier run with other sheets are removed."""
    S = sheets(parts(G, fabric), width, length, check, turn=fabric is None)
    stem = G.key + ("_%s" % "".join(c if c.isalnum() else "-" for c in fabric) if fabric else "")
    os.makedirs(outdir, exist_ok=True)
    for old in [stem + "_cut.svg", stem + ".plt"] + [n for n in os.listdir(outdir) if n.startswith((stem + "_cut_", stem + "_sheet_"))
                                                    and n.endswith((".svg", ".plt"))]:
        if os.path.exists(os.path.join(outdir, old)):
            os.remove(os.path.join(outdir, old))
    files = []
    for i, sh in enumerate(S, 1):
        nr = "_%d" % i if len(S) > 1 else ""
        title = "%s for a machine - 1:1, mm%s%s" % (G.title, " - sheet %d of %d" % (i, len(S)) if nr else "",
                                                    " - " + G.stamp if getattr(G, "stamp", None) else "")
        for kind, name, text in (("svg", stem + "_cut" + nr + ".svg", svg), ("plt", stem + ("_sheet" + nr if nr else "") + ".plt", None)):
            if kind in formats:
                files.append(os.path.join(outdir, name))
                with open(files[-1], "w", encoding="utf-8" if text else "ascii", newline="\n") as f:
                    f.write(text(sh, title) if text else hpgl(sh))
    return files


def main(argv=None):
    import wardrobe as W
    from garments import BUILDERS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("garment", nargs="?", choices=list(BUILDERS))
    ap.add_argument("--measurements", default=W.default_measurements())
    ap.add_argument("--width", type=float, default=WIDTH, help="mm the machine takes across (default %.0f)" % WIDTH)
    ap.add_argument("--length", type=float, help="mm of one mat or sheet (default: a roll)")
    ap.add_argument("--fabric", help="every copy cut from this fabric: self, lining, interfacing ...")
    ap.add_argument("--no-check", action="store_true", help="leave the 100 mm square out")
    ap.add_argument("--format", nargs="+", choices=["svg", "plt"], default=["svg", "plt"])
    ap.add_argument("--out")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        import cutter_selftest
        return cutter_selftest.main()
    if not args.garment:
        ap.error("name a garment")
    try:
        raw, m = W.load_measurements(args.measurements)
        G = W.build_garment(args.garment, raw, m)
        bad = W.failed_checks(G)
        if bad:
            raise CutError("%d seam check(s) failed: %s" % (len(bad), "; ".join(b[0] for b in bad)))
        out = args.out or os.path.join(W.default_out(), *G.folder.split("/"), "export")
        for f in write(G, out, args.width, args.length, args.fabric, not args.no_check, args.format):
            print("wrote %s" % f)
    except (OSError, ValueError) as ex:
        print("ERROR: %s" % ex)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
