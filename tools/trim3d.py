#!/usr/bin/env python3
"""
trim3d.py - pockets, flaps, buttons, buttonholes, zips and slits as they show on the outside of the
garment, from the marks the drafts already have (IMPROVEMENTS.md, 30 and 32). They are painted on
the cloth of the 3D view; the drape itself does not know about them.

    shapes(G)            [Shape]: where, on which drafted piece, on which side as worn, and its look
    Trim(G)              those shapes on a pane3d.Cloth: items for Pane.paint()

    python tools\\trim3d.py --selftest
"""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import design

ZIP_WIDE = 7.0             # mm, a closed zip's teeth and tape as they show
INK = (0.13, 0.13, 0.17)
ZIP_RGB = (0.27, 0.28, 0.32)
BUTTON_RGB = (0.94, 0.92, 0.86)


class Shape:
    """kind: patch, flap, welt (filled outlines), stitch, slit, hole, zip (lines), button (a disc).
    pts: on the drafted piece, mm. worn: "left", "right" or None for both sides. mark: the movable
    mark it belongs to (design.marks), if any."""

    def __init__(self, piece, kind, pts, worn=None, mark=None, r=0.0):
        self.piece, self.kind, self.worn, self.mark, self.r = piece, kind, worn, mark, r
        self.pts = np.asarray(pts, float).reshape(-1, 2)

    def __repr__(self):
        return "<%s on %s%s>" % (self.kind, self.piece, " (%s)" % self.worn if self.worn else "")


def _one_side(pc):
    """[(place, "left" or "right")] of the words that say a mark is for one side only, as worn."""
    return [(np.asarray(p, float), "right" if "RIGHT" in str(txt) else "left") for p, txt, _, _ in pc.texts
            if "ONLY" in str(txt) or "(LEFT)" in str(txt)]


def opening_corner(pc):
    """What shows of the pocket side piece: the corner the front pocket's opening cuts off the front (a closed
    outline), or None."""
    op = next((np.asarray(p, float) for p, st in pc.lines if st == "pocket"), None)
    if op is None:
        return None
    side = np.vstack([np.asarray(r, float) for r in pc.edge_runs("side")])
    side = side[np.argsort(-side[:, 1])]
    op = op if op[0][1] < op[-1][1] else op[::-1]             # from the waist to the side seam, then up the side seam
    return np.vstack([op, side[side[:, 1] < op[-1][1]], op[:1]])


def _on_the_piece(pc, poly):
    """The part of an outline that lies on the piece: a flap across a seam goes on on the next piece."""
    from matplotlib.path import Path
    import pane3d
    S = np.asarray(pc.seam, float)
    if Path(S).contains_points(np.asarray(poly, float)).all():
        return poly
    q, edge = pane3d.dense(poly, 4.0, closed=True), pane3d.dense(S, 2.0, closed=True)
    out = ~Path(S).contains_points(q)
    q[out] = edge[np.hypot(*(q[out][:, None] - edge[None]).transpose(2, 0, 1)).argmin(1)]
    keep = np.r_[True, np.hypot(*np.diff(q, axis=0).T) > 0.5]
    return q[keep]


def _in_the_opening(pc, poly):
    """What shows of a patch on the pocket side piece: the part inside the front pocket's opening."""
    from matplotlib.path import Path
    import pane3d
    corner = opening_corner(pc)
    if corner is None:
        return poly
    op = next(np.asarray(p, float) for p, st in pc.lines if st == "pocket")
    seen = Path(corner)
    q, edge = pane3d.dense(poly, 4.0, closed=True), pane3d.dense(op, 2.0)
    hidden = ~seen.contains_points(q)
    q[hidden] = edge[np.hypot(*(q[hidden][:, None] - edge[None]).transpose(2, 0, 1)).argmin(1)]
    return q


def _added(pc, g):
    """The shapes of a part put on by hand."""
    e, worn = g["part"], None if g["part"]["side"] == "both" or g["centred"] else g["part"]["side"]
    if g["holes"]:
        return [Shape(pc.name, "hole", pc.holes[g["holes"][0]], worn, g["name"])]
    if g["buttons"]:
        p, r = pc.buttons[g["buttons"][0]]
        return [Shape(pc.name, "button", [p], worn, g["name"], float(r))]
    L = [np.asarray(pc.lines[i][0], float) for i in g["lines"]]
    if e["part"] == "seam":
        return [Shape(pc.name, "zip", L[0], None if e["edge"] == "cb" else worn, g["name"])]
    if e["part"] == "patch":
        out = [Shape(pc.name, "patch", L[0] if g["centred"] else L[0][:-1], worn, g["name"])]
        if len(L) > 1:                                        # the flap hangs from its line
            a, b = L[1]
            import parts
            dep, r = parts.flap_depth(e), 14.0
            u, v = parts.axes(e)
            q = [a, b, b + v * (dep - r), b - u * r + v * dep, a + u * (0 if g["centred"] else r) + v * dep] + ([] if g["centred"] else [a + v * (dep - r)])
            out.append(Shape(pc.name, "flap", q, worn, g["name"]))
            if e.get("button"):
                c = a if g["centred"] else (a + b) / 2
                out.append(Shape(pc.name, "button", [c + v * (dep - parts.FLAP_BUTTON_UP)], worn, g["name"], parts.FLAP_BUTTON / 2))
        return out
    if e["part"] == "welt":
        return [Shape(pc.name, "welt", [L[0][0], L[0][1], L[1][1], L[1][0]], worn, g["name"])]
    if not g["centred"]:                                      # along the middle of its window
        return [Shape(pc.name, "zip", [(L[0][0] + L[0][3]) / 2, (L[0][1] + L[0][2]) / 2], worn, g["name"])]
    y = (L[0][:, 1].min() + L[0][:, 1].max()) / 2
    return [Shape(pc.name, "zip", [[L[0][:, 0].min(), y], [L[0][:, 0].max(), y]], worn, g["name"])]


def _lap(G):
    """The edge of the upper front of a buttoned garment, lying on the other front: past the centre front by its overlap. The one
    with the buttonholes is on top, the wearer's left unless the piece says right."""
    out = []
    for pc in G.pieces:
        if pc.name not in ("FRONT", "TOP FRONT") or pc.fold or "lapel" in pc.edges:
            continue
        cf = next((np.asarray(p, float) for p, st in pc.lines if st == "cf"), None)
        row = next((g for g in design.marks_of(pc) if g["name"] == "buttons"), None)
        if cf is None or row is None:
            continue
        x = float(cf[:, 0].mean())
        side = 1.0 if np.mean([p[0] for p in pc.seam]) > x else -1.0
        past = [np.asarray(p, float) for p, st in pc.lines if st == "fold" and len(p) == 2 and abs(p[0][0] - p[1][0]) < 1.0 and (x - p[0][0]) * side > 3]
        past += [np.asarray(r, float) for r in pc.edge_runs("front edge")]       # a grown-on band's fold, or the edge itself
        if not past:
            continue
        ext = min(abs(float(q[:, 0].mean()) - x) for q in past)
        words = " ".join(pc.info).lower()
        top = "right" if "buttonhole" in words and "right front" in words.split("button", 1)[1].split("buttons", 1)[0] else "left"
        y0, y1 = cf[:, 1].min(), cf[:, 1].max()
        out.append(Shape(pc.name, "edge", [[x + side * ext, y0 + 6.0], [x + side * ext, y1 - 2.0]], "right" if top == "left" else "left"))
    return out


LOOP = (12.0, 48.0)        # mm: a belt loop as it shows, wide and long


def _belt_loops(G):
    """Belt loops on the waistband where the sewing steps put them: at the centre back, beside each back dart, on each side
    seam and over each front crease."""
    by = {pc.name: pc for pc in G.pieces}
    if "BELT LOOP STRIP" not in by or "WAISTBAND LEFT" not in by or "FRONT" not in by:
        return []
    fr, waist = by["FRONT"], by.get("BACK YOKE", by.get("BACK"))
    crease = next((np.asarray(p, float)[:, 0].mean() for p, st in fr.lines if st == "crease"), None)
    cf = max(p[0] for r in fr.edge_runs("waist") for p in r)
    dart = next((np.asarray(p, float) for p, st in waist.lines if st == "dart"), None)
    cb = max((p for r in waist.edge_runs("waist") for p in r), key=lambda p: p[0])
    out = []
    for name in ("WAISTBAND LEFT", "WAISTBAND RIGHT"):
        pc = by[name]
        at = {l: float(q[0]) for q, l, _ in pc.notches}
        x_cb = float(np.mean([p[0] for p in pc.edge_runs("cb end")[0]]))
        way = 1.0 if at["N"] > x_cb else -1.0
        low = max(p[1] for p in pc.seam)
        places = [at["W"]] + ([x_cb] if name.endswith("RIGHT") else [])
        if crease is not None:
            places.append(at["N"] - way * (cf - crease))
        if dart is not None:
            places.append(x_cb + way * (float(np.hypot(*(dart[2] - cb))) - 14.0))
        for x in places:
            q = np.array([[x - LOOP[0] / 2, low - LOOP[1] + 6], [x + LOOP[0] / 2, low - LOOP[1] + 6], [x + LOOP[0] / 2, low], [x - LOOP[0] / 2, low]])
            lo, hi = min(p[0] for p in pc.seam), max(p[0] for p in pc.seam)
            q[:, 0] = np.clip(q[:, 0], lo, hi)
            q[:, 1] = np.maximum(q[:, 1], low - 39.0)
            out.append(Shape(name, "loop", q))
    return out


def shapes(G):
    import preview
    out = []
    flaps = [p for p in G.pieces if "FLAP" in p.name and "STORM" not in p.name and "top" in p.edges]
    welts = [p for p in G.pieces if "WELT" in p.name and "top" in p.edges and any(st == "fold" for _, st in p.lines)]
    zipped = any("separating zip" in n for n in G.notions)
    seen = {"FRONT", "BACK", "YOKE", "TOP FRONT", "TOP BACK", "SLEEVE", "TOP SLEEVE", "UNDER SLEEVE", "CUFF", "SIDE PANEL", "PANTS FRONT",
            "PANTS BACK", "FRONT AND BACK", "SKIRT FRONT", "SKIRT BACK", "BACK YOKE", "POCKET SIDE PIECE", "COLLAR STAND"}
    for pc in G.pieces:
        if pc.name not in seen:
            continue
        only = _one_side(pc)
        added = getattr(pc, "part_marks", ())                 # put on by hand (parts.py)
        theirs = {i for g in added for i in g["lines"]}
        for g in added:
            out += _added(pc, g)
        mine = design.marks_of(pc)
        owner = {i: g["name"] for g in mine for i in g["lines"]}
        parts = preview._pocket_parts(pc.lines, flaps, welts, pc.seam, design.hang(pc))
        for i, (pts, st) in enumerate(pc.lines):
            if st not in ("place", "pocket", "slit") or len(pts) < 2 or i in theirs:
                continue
            q = np.asarray(pts, float)
            near = 70 if len(q) > 3 and st == "pocket" else 40        # (the fly's words stand further off)
            lo, hi = q.min(0) - near, q.max(0) + near
            worn = next((s for t, s in only if (lo <= t).all() and (t <= hi).all()), None)
            mark = owner.get(i)
            if pc.name == "POCKET SIDE PIECE":                # (its other lines are the front's own edge)
                if st == "place" and len(q) > 3:
                    out.append(Shape(pc.name, "patch", _in_the_opening(pc, q[:-1]), worn, mark))
                continue
            for kind, poly, style in parts.get(i, ()):
                if kind == "fill":
                    out.append(Shape(pc.name, "flap" if style == "body" else "welt", _on_the_piece(pc, poly), worn, mark))
            if i in parts or any(kind == "fill" and all(np.hypot(*(np.asarray(poly) - e).T).min() < 0.5 for e in (q[0], q[-1]))
                                 for made in parts.values() for kind, poly, _ in made):
                continue                                      # (the other long side of a welt)
            closed = len(q) > 3 and np.hypot(*(q[0] - q[-1])) < 1.0
            if st == "place" and closed:
                out.append(Shape(pc.name, "patch", q[:-1], worn, mark))
            elif st == "place" and len(q) > 3:                # a pocket that ends at the hem or the centre
                out.append(Shape(pc.name, "patch", q, worn, mark))
            elif st == "place":
                out.append(Shape(pc.name, "zip", q, worn, mark))
            else:
                out.append(Shape(pc.name, "slit" if st == "slit" else "stitch", q, worn, mark))
        row = [pc.buttons[i] for g in mine if g["name"] == "buttons" for i in g["buttons"]]
        put_on = {i for g in added for i in g["holes"]}
        holes = [ab for i, ab in enumerate(pc.holes) if i not in put_on]
        if pc.name == "CUFF" and holes and row:               # buttoned: the underlap lies under the end with the hole
            row = [((np.asarray(holes[0][0], float) + np.asarray(holes[0][1], float)) / 2, r) for _, r in row[:1]]
        if holes or len(row) > 1:
            out += [Shape(pc.name, "button", [p], None, "buttons", float(r)) for p, r in row]
            out += [Shape(pc.name, "hole", [a, b], None, "buttons") for a, b in holes]      # (a button lies over the end of its own)
        if zipped and pc.name == "FRONT" and "cf" in pc.edges:
            run = np.asarray(max(pc.edge_runs("cf"), key=len), float)
            x_in = 1.0 if np.mean([p[0] for p in pc.seam]) > run[:, 0].mean() else -1.0
            out.append(Shape(pc.name, "zip", run + [x_in * ZIP_WIDE / 4, 0.0], None, None, ZIP_WIDE / 2))
    return out + _lap(G) + _belt_loops(G) + _snaps(G)


def _snaps(G):
    """The snaps of a storm flap: the half they are on is the one that is seen."""
    return [Shape(pc.name, "button", [p], None, None, float(r)) for pc in G.pieces if pc.name == "STORM FLAP" for p, r in pc.buttons]


def fly(G):
    """The fly's facing and shield behind the left front, which are drafted by themselves: [(name, the front, outline there)]. Their straight edges lie on the
    centre front, from the waist down."""
    by = {pc.name: pc for pc in G.pieces}
    if "FRONT" not in by or not {"FLY FACING", "FLY SHIELD"} <= set(by) or not by["FRONT"].edge_runs("cf"):
        return []
    import pane3d
    fr, out = by["FRONT"], []
    cf = np.vstack([np.asarray(r, float) for e in ("cf", "crotch") for r in fr.edge_runs(e)])
    cf = cf[np.argsort(cf[:, 1])]
    top = float(cf[0, 1])
    for name in ("FLY SHIELD", "FLY FACING"):
        q = np.asarray(by[name].seam, float)
        if name == "FLY SHIELD":                              # folded lengthwise: half its width
            w = np.ptp(q[:, 0]) / 2
            q = np.array([[-w, 0.0], [0.0, 0.0], [0.0, np.ptp(q[:, 1])], [-w, np.ptp(q[:, 1])]])
        else:
            q = q - [q[:, 0].max(), q[:, 1].min()]
        q = pane3d.dense(q, 8.0, closed=True)
        out.append((name, "FRONT", np.c_[np.interp(top + q[:, 1], cf[:, 1], cf[:, 0]) + q[:, 0], top + q[:, 1]]))
    return out


INSIDE_LIFT = (("BAG", 5.0), ("FACING", 3.6), ("", 2.0))      # mm off the cloth: what lies nearest to the body last, seen from outside


def inside(G):
    """What lies behind the cloth, on the piece it lies behind: [(its name, that piece, its outline there)]. Linings and facings (and the front
    pockets' bags) are drafted on their shell's own lines, so their place on the body is the shell's (3D-13 g)."""
    names = {pc.name: pc for pc in G.pieces}
    pairs = dict((f, s) for f, s in reversed(design.POCKET_TWINS) if f in names and s in names and "FACING" not in f and "BAG" in f and s != "POCKET SIDE PIECE")
    for ln, twins in design.lining_twins(G).items():
        pairs[ln] = getattr(names[ln], "behind", None) or next((t for t in twins if "FACING" not in t), twins[0])
    pairs.update(design.facing_twins(G))
    pairs.update({"POCKET BAG": s for s in ("FRONT AND BACK",) if "POCKET BAG" in names and s in names})      # the skirt's, on its side seam
    out = []
    for name, s in pairs.items():
        if s in names:
            out.append((name, s, _on_the_piece(names[s], np.asarray(names[name].seam, float))))
    return sorted(out, key=lambda q: (next(k for k, (w, _) in enumerate(INSIDE_LIFT) if w in q[0]), q[0]), reverse=True)


class Trim:
    """The shapes of one garment, put on its cloth. The flat side is worked out once; the cloth may
    move under it."""

    def __init__(self, G):
        self.shapes = shapes(G)
        self.inner = inside(G)
        self.fly = fly(G)                                     # (not among the inner ones: it is not drafted on the front's lines)
        self._made = {}

    def behind(self, shell, q):
        """The piece that lies nearest to the body behind place q of a piece, or None."""
        from matplotlib.path import Path
        got = [n for n, s, pts in self.inner if s == shell and Path(pts).contains_points([q])[0]]
        return got[-1] if got else None

    def inside_items(self, cloth, colour_of):
        """For Pane.paint(), with the cloth itself pale: every inner piece on it, in its colour."""
        import pane3d
        out = []
        for name, s, pts, worn in [(*f, "left") for f in self.fly] + [(*i, None) for i in self.inner]:
            if name not in self._made:
                self._made[name] = pane3d.filled(pts) + (pane3d.dense(pts, 8.0, closed=True),)
            v, t, line = self._made[name]
            lift = next(h for w, h in INSIDE_LIFT if w in name)
            rgb = np.asarray(colour_of(name))
            for (k, w), (k2, q) in zip(cloth.from_draft(s, v, worn), cloth.from_draft(s, line, worn)):
                P, N = cloth.on_body(k, w)
                out.append((P + N * lift, N, t, tuple(rgb)))
                P, N = cloth.on_body(k2, q)
                out.append(pane3d.ribbon(P, N, 2.0, lift + 1.0, closed=True) + (tuple(rgb * 0.42),))
        return out

    def _flat(self, s):
        import pane3d
        if id(s) not in self._made:
            if s.kind in ("patch", "flap", "welt", "loop"):
                v, t = pane3d.filled(s.pts)
                self._made[id(s)] = (v, t, pane3d.dense(s.pts, 8.0, closed=True))
            elif s.kind == "button":
                a = np.linspace(0, 2 * math.pi, 15)[:-1]
                ring = s.pts[0] + s.r * np.c_[np.cos(a), np.sin(a)]
                n = len(a)
                self._made[id(s)] = (np.vstack([s.pts, ring]), np.array([(0, 1 + k, 1 + (k + 1) % n) for k in range(n)]), ring)
            else:
                self._made[id(s)] = (None, None, pane3d.dense(s.pts, 8.0))
        return self._made[id(s)]

    def items(self, cloth, colour_of, fills=True, chosen=None):
        """For Pane.paint(). colour_of(piece name): its colour. fills False: outlines only (the colours
        of the cloth are being read). chosen: {(piece, mark)} drawn brighter."""
        import pane3d
        out = []
        for s in self.shapes:
            v, t, line = self._flat(s)
            host = np.asarray(colour_of(s.piece))
            on = s.mark is not None and (s.piece, s.mark) in (chosen or ())
            edge = (0.95, 0.62, 0.15) if on else tuple(host * 0.42)
            for k, q in cloth.from_draft(s.piece, line, s.worn):
                P, N = cloth.on_body(k, q)
                if s.kind in ("patch", "flap", "welt", "loop", "button"):
                    for k2, w in cloth.from_draft(s.piece, v, s.worn):
                        if k2 == k and np.abs(w - q[:1]).max() < 1200 and self._same_half(w, q):
                            P2, N2 = cloth.on_body(k, w)
                            if s.kind == "button":
                                out.append((P2 + N2 * 2.6, N2, t, BUTTON_RGB))
                            elif fills:
                                lift = 3.0 if s.kind == "loop" else 1.6 if s.kind == "flap" else 1.0
                                out.append((P2 + N2 * lift, N2, t, tuple(np.clip(host * (0.86 if s.kind == "welt" else 0.93) + 0.03, 0, 1))))
                    out.append(pane3d.ribbon(P, N, 1.2 if s.kind == "button" else 3.0 if on else 2.0, 3.0 if s.kind == "button" else 2.0, closed=True) + (
                        INK if s.kind == "button" else edge,))
                elif s.kind == "zip":
                    out.append(pane3d.ribbon(P, N, s.r or ZIP_WIDE, 1.6) + (ZIP_RGB,))
                else:
                    out.append(pane3d.ribbon(P, N, 1.4 if s.kind == "stitch" else 2.2, 1.6) + (edge if s.kind in ("stitch", "edge") else INK,))
        return out

    @staticmethod
    def _same_half(a, b):
        """Two sets of points of one shape on the same half of a whole piece."""
        return np.hypot(*(a.mean(0) - b.mean(0))) < 60.0


# ------------------------------------------------------------------ selftest

def selftest():
    import wardrobe as W
    from garments import BUILDERS
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    raw, m = W.load_measurements(os.path.join(HERE, "..", "models", "measurements.json"))
    got = {g: shapes(W.build_garment(g, raw, m)) for g in BUILDERS}
    n = lambda g, kind, worn=0: sum(s.kind == kind and (worn == 0 or s.worn == worn) for s in got[g])
    check(n("vest", "patch") == 2 and n("vest", "patch", "left") == 1 and n("vest", "flap") == 1 and n("vest", "zip") == 1,
          "the vest shows its lower pocket and flap, a chest pocket on the wearer's left and the zip (%s)" % got["vest"])
    lap = {g: [(s.worn, round(abs(float(s.pts[0, 0])))) for s in got[g] if s.kind == "edge"] for g in BUILDERS}
    check(lap["shirt"] == [("right", 18)] and lap["jacket"] == [("right", 25)] and lap["womens_shirt"][0][0] == "left" and len(lap["pajamas"]) == 1
          and not lap["vest"] and not lap["tee"] and not lap["sport_coat"],
          "a buttoned front laps: its edge shows on the other front, men's left over right, women's right over left (%s)" % {k: v for k, v in lap.items() if v})
    cuff = next(p for p in W.build_garment("shirt", raw, m).pieces if p.name == "CUFF")
    at = next(s.pts[0] for s in got["shirt"] if s.piece == "CUFF" and s.kind == "button")
    check(abs(at[0] - np.mean([q[0] for q in cuff.holes[0]])) < 0.1, "a cuff's button shows over its buttonhole, not on the underlap")
    check(n("shirt", "button") >= 7 and n("shirt", "hole") >= 7 and n("shirt", "patch", "left") == 1,
          "the shirt its %d buttons, each over its buttonhole (%d), and its chest pocket" % (n("shirt", "button"), n("shirt", "hole")))
    raw2, m2 = W.load_measurements(os.path.join(HERE, "..", "models", "mens_sample.json"))
    flap = sorted(round(float(np.ptp(s.pts[:, 0]))) for s in shapes(W.build_garment("sport_coat", raw2, m2)) if s.kind == "flap")
    check(n("sport_coat", "flap") == 1 and len(flap) == 2 and abs(sum(flap) - 173) < 6 and flap[0] < 40 and n("sport_coat", "welt", "left") == 1, "the sport coat its hip flap, going on over the panel seam, and a chest welt on the left")
    check(n("pants", "welt") == 1 and n("pants", "stitch", "left") == 1, "the trousers a back welt and the fly's stitching on the left (%s)" % got["pants"])
    loops = [s for s in got["jeans"] if s.kind == "loop"]
    G_ = W.build_garment("jeans", raw, m)
    half = next(p for p in G_.pieces if p.name == "WAISTBAND LEFT").edge_len("waist seam")
    far = sorted(round(min(abs(s.pts[:, 0].mean() - x) for x in ((half,) if s.piece.endswith("LEFT") else (0.0,)))) for s in loops)
    check(len(loops) == 7 and far[0] < 8 and all(far[i + 1] - far[i] < 4 for i in (1, 3, 5)) and n("skirt", "loop") == 0,
          "the jeans their seven belt loops, the same distances from the centre back on both halves (%s mm)" % far)
    check(n("dress", "zip") == 1 and n("hoodie", "patch") == 1 and not got["skirt"], "the dress its back zip, the hoodie its front pocket, the skirt nothing")
    # linings and facings lie on the lines of the piece in front of them (3D-13 g)
    from womens import WOMENS
    area = lambda q: abs(float(np.sum(q[:, 0] * np.roll(q[:, 1], -1) - np.roll(q[:, 0], -1) * q[:, 1]))) / 2
    laid, lost, none = 0, [], []
    for g in BUILDERS:
        raw3, m3 = W.load_measurements(os.path.join(HERE, "..", "models", ("womens" if g in WOMENS else "mens") + "_sample.json"))
        full = {o[0]: o[4][-1][0] for o in design.OPTIONS.get(g, []) if "lining" in o[0]}
        raw3["design"] = {g: {"current": "lined", "versions": {"lined": {"options": full, "edits": []}}}}
        G = W.build_garment(g, raw3, m3)
        inner = {n: (s, q) for n, s, q in inside(G)}
        none += ["%s %s" % (g, pc.name) for pc in G.pieces if pc.name.endswith((" LINING", " FACING")) and pc.name not in inner
                 and not any(w in pc.name for w in ("FLY", "POCKET"))]
        for pc in G.pieces:
            if pc.name in inner:
                laid += 1
                gone = 1 - area(inner[pc.name][1]) / area(np.asarray(pc.seam, float))
                if gone > (0.35 if "BAG" in pc.name else 0.10):       # (a bag reaches past the front's cut-off corner, a back lining over the fold by its pleat)
                    lost.append("%s %s %.0f%%" % (g, pc.name, 100 * gone))
    # the fly's pieces, and a storm flap's snaps on the half that is seen
    from matplotlib.path import Path
    off, n_fly = [], 0
    for g in ("pants", "jeans", "shorts"):
        G = W.build_garment(g, raw2, m2)
        S = Path(np.asarray(next(p for p in G.pieces if p.name == "FRONT").seam, float))
        for name, s, q in fly(G):
            n_fly += 1
            if S.contains_points(q, radius=0.0).mean() < 0.5 or np.ptp(q[:, 1]) < 200 or not S.contains_points([q.mean(0)])[0] or not S.contains_points(q, radius=1.0).all() and not S.contains_points(
                    q, radius=-1.0).all():
                off.append("%s %s" % (g, name))
    snaps = [(g, sum(s.piece == "STORM FLAP" and s.kind == "button" for s in shapes(W.build_garment(g, raw2, m2)))) for g in ("winter_coat", "work_coat", "vest")]
    check(n_fly == 6 and not off and snaps[0][1] == snaps[1][1] == 6 and snaps[2][1] == 0, "the fly's facing and shield lie behind the left front of all three trousers %s; a storm flap shows its "
          "snaps (%s)" % (off or "", snaps))
    check(laid > 60 and not lost and not none, "%d linings, facings and pocket bags of all garments have their place behind the cloth%s" % (
        laid, "" if not lost and not none else ": no place %s; cut off %s" % (none, lost)))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
