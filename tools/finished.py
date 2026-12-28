#!/usr/bin/env python3
"""finished.py - what a garment measures once its design's changes are drafted.

A builder gives the finished measurements of the garment as it drafts it (G.finished). A hem pulled longer or a side
seam let out on the drawing board (design.py, edges.py) changes the pieces, so it changes these numbers too: each is
measured on the pieces as drafted and as they are now, and what came out different is added. The builder's own number
stays the measure of the draft, because only the builder knows what a pleat, a dart or a lap takes up.

    update(G)       G.finished with the changes in it; the numbers as drafted stay in G.drafted
    HEMS            the lengths that are changed by pulling a hem: label -> (piece, edge)

    python tools/finished.py --selftest
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from drafting import hip_depth  # noqa: E402

UNDER = 15.0                # mm under the end of the armhole: where the chest is measured


class Pieces:
    """The pieces of a garment as drafted or as they are now."""

    def __init__(self, G, drafted):
        self.G, self.by = G, {pc.name: pc for pc in G.pieces}
        self.drafted = drafted

    def get(self, *names):
        return next((self.by[n] for n in names if n in self.by), None)

    def S(self, pc, drafted=None):
        q = getattr(pc, "seam0", None) if (self.drafted if drafted is None else drafted) else None
        return np.asarray(pc.seam if q is None or len(q) != len(pc.seam) else q, float)

    @staticmethod
    def segs(pc, edge):
        return [i for i, e in enumerate(pc.edges) if e == edge]

    def long(self, pc, *edges):
        """The length of a piece's edges (0 for one it has not)."""
        if pc is None:
            return 0.0
        S = self.S(pc)
        T = np.roll(S, -1, axis=0)
        return sum(math.hypot(*(T[i] - S[i])) for e in edges for i in self.segs(pc, e))

    def points(self, pc, edge):
        n = len(pc.seam)
        return sorted({j for i in self.segs(pc, edge) for j in (i, (i + 1) % n)})

    def centre(self, pc, edge):
        """The height of an edge at the piece's centre line (x = 0)."""
        idx = self.points(pc, edge)
        S0 = self.S(pc, True)
        return float(self.S(pc)[min(idx, key=lambda i: abs(S0[i][0]))][1]) if idx else None

    def darts(self, pc, edge):
        """What the darts take out of an edge: the width of every mouth that lies on it."""
        S, n = self.S(pc), len(pc.seam)
        on = lambda p: any(_off(p, S[i], S[(i + 1) % n]) < 3.0 for i in self.segs(pc, edge))
        lines = getattr(pc, "darts0", pc.lines) if self.drafted else pc.lines       # (the edge as drafted: the darts as drafted)
        return sum(math.hypot(q[-1][0] - q[0][0], q[-1][1] - q[0][1]) for q, st in lines if st == "dart" and len(q) == 3 and on(q[0]) and on(q[-1]))

    def width(self, pc, y, from_centre):
        """The width of a piece at height y (off its centre line, where a front laps over)."""
        from drafting import hline_inside
        return sum(b - a for a, b in hline_inside([tuple(p) for p in self.S(pc)], y + 0.013, 0.0 if from_centre else -1e5, 1e5))


def _off(p, a, b):
    """How far a point lies from the line from a to b."""
    p, d = np.asarray(p, float) - a, b - a
    return float(np.hypot(*(p - d * np.clip(p @ d / max(d @ d, 1e-9), 0.0, 1.0))))


def _under(P, pc):
    """Just under the armhole, on the piece as drafted and as it is now alike."""
    runs = [P.S(pc, d)[P.points(pc, "armhole")][:, 1].max() for d in (True, False)] if "armhole" in pc.edges else []
    return max(runs) + UNDER if runs else None


def _notch(pc):
    return next((float(p[1]) for want in "AH" for p, l_, _ in pc.notches if l_ == want), None)


def _top(P):
    return P.get("FRONT", "TOP FRONT"), P.get("BACK", "TOP BACK"), P.get("SIDE PANEL")


def _around(P, level):
    """Twice the width of the body pieces at the height level(piece) gives, or None."""
    fr, bk, sp = _top(P)
    if fr is None or bk is None:
        return None
    ys = [level(fr), level(bk), level(sp) if sp is not None else 0.0]
    if None in ys:
        return None
    return 2 * (P.width(fr, ys[0], True) + P.width(bk, ys[1], bool(bk.fold)) + (P.width(sp, ys[2], False) if sp is not None else 0.0))


def _trousers(P):
    return P.get("PANTS FRONT", "FRONT"), P.get("PANTS BACK", "BACK")


def _chest(P):
    sp = P.get("SIDE PANEL")                                      # three pieces, drafted at one height
    return _around(P, (lambda pc: _under(P, sp)) if sp is not None else (lambda pc: _under(P, pc)))


def _waist(P):
    if P.get("SKIRT FRONT") is not None:                          # a bodice cut at the waist: its edge, the darts closed
        return 2 * sum(P.long(pc, "waist") - P.darts(pc, "waist") for pc in _top(P)[:2])
    fr, bk = _trousers(P)
    if fr is not None and "inseam" in fr.edges:
        a, b = P.get("WAISTBAND LEFT"), P.get("WAISTBAND RIGHT")
        if a is not None and b is not None:
            return P.long(a, "waist seam") + P.long(b, "waist seam")
        return 2 * (P.long(fr, "waist") + P.long(bk, "waist") + P.long(P.get("BACK YOKE"), "waist"))
    sk = P.get("FRONT AND BACK")
    if sk is not None:
        return 4 * P.long(sk, "waist")
    sp = P.get("SIDE PANEL")
    y = _notch(P.get("BACK")) if sp is not None and P.get("BACK") is not None else None
    return _around(P, (lambda pc: y) if sp is not None else _notch)


def _hip(P):
    body = getattr(P.G, "body", None) or {}
    down = hip_depth(body) if body.get("height") else 200.0
    if P.get("SKIRT FRONT") is not None:
        return 2 * sum(P.width(pc, P.centre(pc, "waist") + down, True) for pc in (P.get("SKIRT FRONT"), P.get("SKIRT BACK")))
    sk = P.get("FRONT AND BACK")
    if sk is not None:
        return 4 * P.width(sk, P.S(sk, True)[P.points(sk, "waist")][:, 1].min() + down, True)
    fr, bk = _trousers(P)
    if fr is not None and "inseam" in fr.edges:
        return _seat(P)
    return _around(P, lambda pc: None if _notch(pc) is None else _notch(pc) + down)


def _seat(P):
    fr, bk = _trousers(P)
    if fr is None or bk is None or "inseam" not in fr.edges:
        return None
    y = ((getattr(P.G, "ease_ref", None) or {}).get("seat") or {}).get("y")
    if y is None:                                                 # a little above the point of the crotch
        y = float(P.S(fr, True)[P.points(fr, "inseam")][:, 1].min()) - 60.0
    if "pocket opening" in fr.edges:                              # (above its end the front lies on the pocket's side piece)
        y = max(y, float(P.S(fr, True)[P.points(fr, "pocket opening")][:, 1].max()) + 1.0)
    return 2 * (P.width(fr, y, False) + P.width(bk, y, False))


def _thigh(P):
    fr, bk = _trousers(P)
    y = getattr(P.G, "leg_y", None)
    if fr is None or bk is None or "inseam" not in fr.edges or y is None:
        return None
    return P.width(fr, y, False) + P.width(bk, y, False)


def _length(P):
    bk, yoke = P.get("BACK", "TOP BACK"), P.get("YOKE")
    if bk is None:
        return None
    if yoke is not None and "yoke seam" in bk.edges:
        return P.centre(bk, "hem") - P.centre(bk, "yoke seam") + P.centre(yoke, "yoke seam") - P.centre(yoke, "neck")
    if P.get("SKIRT BACK") is not None:
        return _skirt(P, "SKIRT BACK") + P.centre(bk, "waist") - P.centre(bk, "neck")
    return P.centre(bk, "hem") - P.centre(bk, "neck")


def _skirt(P, *names):
    sk = P.get(*names or ("FRONT AND BACK", "FRONT"))
    return P.centre(sk, "hem") - P.centre(sk, "waist") if sk is not None and "waist" in sk.edges else None


def _sleeve(P):
    sl = P.get("SLEEVE", "TOP SLEEVE")
    if sl is None or "hem" not in sl.edges:
        return None
    S = P.S(sl)
    top = min((S[i] for i in P.points(sl, "cap")), key=lambda p: p[1])
    q = S[P.points(sl, "hem")]
    q = q[np.argsort(q[:, 0])]
    return float(np.interp(top[0], q[:, 0], q[:, 1]) - top[1]) + _end(P)


def _end(P):
    """What is sewn to the end of a sleeve: a cuff, or half of a band that is folded double."""
    cuff, band = P.get("CUFF"), P.get("SLEEVE BAND")
    return P.long(cuff, "end") / 2 if cuff is not None else P.long(band, "end") / 4 if band is not None else 0.0


def _outseam(P):
    fr, bk = _trousers(P)
    return P.long(bk, "side") + P.long(P.get("BACK YOKE"), "side") + P.long(P.get("WAISTBAND LEFT"), "cb end") / 2      # (folded in half)


def _legs(P, edge):
    fr, bk = _trousers(P)
    return None if fr is None or "inseam" not in fr.edges else P.long(fr, edge) + (P.long(bk, edge) if edge == "hem" else 0.0)


def _tops(P, edge, *more):
    return sum(P.long(P.get(n), edge) for n in ("FRONT", "TOP FRONT", "BACK", "TOP BACK", "YOKE", "SIDE PANEL") + more)


def _collar(P):
    c = P.get("STAND COLLAR", "COLLAR")
    return P.long(c, "cb") if c is not None else None


# a finished measurement (without "top " or "pants ") -> how to measure it; None: it does not change with the outlines
RULES = {
    "chest": _chest, "bust": _chest, "waist": _waist, "waist, relaxed (before elastic)": _waist, "hip": _hip, "seat": _seat, "thigh": _thigh,
    "length, back neck to hem": _length, "length, back neck to hem (CB)": _length,
    "length incl. hem band": lambda P: _length(P) + P.long(P.get("HEM BAND"), "side") / 4,
    "length, waist to hem": _skirt,
    "sleeve length": _sleeve, "sleeve length from shoulder": _sleeve, "sleeve + cuff from shoulder": _sleeve,
    "inseam": lambda P: _legs(P, "inseam"), "outseam incl. waistband": _outseam, "outseam to the waist seam": _outseam,
    "hem width": lambda P: _legs(P, "hem"),
    "hem circumference": lambda P: 4 * P.long(P.get("FRONT AND BACK"), "hem"), "hem (before the cord)": lambda P: 2 * _tops(P, "hem"),
    "hem band (relaxed)": lambda P: P.long(P.get("HEM BAND"), "long edge"),
    "neckline": lambda P: 2 * _tops(P, "neck"), "collar size (button to buttonhole)": lambda P: 2 * _tops(P, "neck"),
    "armhole": lambda P: _tops(P, "armhole"), "cuff": lambda P: P.long(P.get("CUFF"), "sleeve edge"), "collar height": _collar,
}
FIXED = {"lapel width", "hood height / depth"}
# the lengths a pulled hem changes: label -> (its piece, its edge)
HEMS = {"length, back neck to hem": (("SKIRT BACK", "BACK", "TOP BACK"), "hem"), "length, back neck to hem (CB)": (("BACK",), "hem"),
        "length, waist to hem": (("FRONT AND BACK", "FRONT"), "hem"), "inseam": (("PANTS FRONT", "FRONT"), "hem"),
        "sleeve length": (("SLEEVE", "TOP SLEEVE"), "hem"), "sleeve length from shoulder": (("SLEEVE", "TOP SLEEVE"), "hem"),
        "sleeve + cuff from shoulder": (("SLEEVE",), "hem")}


def plain(label):
    """A set's measurement without its "top " or "pants "."""
    return label[4:] if label.startswith("top ") else label[6:] if label.startswith("pants ") else label


def changes(G):
    """{label: mm} what the changed outlines add to each finished measurement (0 is left out)."""
    if not any(getattr(pc, "seam0", None) is not None and len(pc.seam0) == len(pc.seam)
               and np.abs(np.asarray(pc.seam0, float) - np.asarray(pc.seam, float)).max() > 0.05 for pc in G.pieces):
        return {}
    was, now, out = Pieces(G, True), Pieces(G, False), {}
    for label, _v in G.finished:
        f = RULES.get(plain(label))
        a, b = (f(was), f(now)) if f else (None, None)
        if a is not None and b is not None and abs(b - a) >= 0.05:
            out[label] = b - a
    return out


def update(G):
    """G.finished as the garment is now; the builder's numbers stay in G.drafted."""
    G.drafted = list(G.finished)
    more = changes(G)
    if more:
        G.finished = [(l_, v + more.get(l_, 0.0)) for l_, v in G.finished]
    return more


# ------------------------------------------------------------------ selftest
def selftest():
    import design
    import edges
    import wardrobe as W
    from womens import WOMENS
    ok = [True]
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "models")
    people = {k: W.load_measurements(os.path.join(here, "%s_sample.json" % k)) for k in ("mens", "womens")}

    def check(cond, what):
        ok[0] &= bool(cond)
        print("   [%s] %s" % ("OK" if cond else "FAIL", what))

    def pulled(g, *pulls):
        """Garment g with whole edges pulled: (piece, edge, mm out of the piece, "fit" / "line")."""
        raw, m = people["womens" if g in WOMENS else "mens"]
        G, es = W.build_garment(g, raw, m), []
        for name, edge, mm, move in pulls:
            pc = next(pc for pc in G.pieces if pc.name == name)
            R = edges.rim(pc)
            k = next(k for k, ns in enumerate(R.names) if edge in ns)
            q = R.S[R.spans[k]]
            at = edges.along(q, edges.arcs(q), edges.arcs(q)[-1] / 2)[0]
            es.append({"piece": name, "at": [float(v) for v in at], "d": [float(v) for v in R.out(k) * mm], "r": 120.0, "move": move, "grab": "edge"})
        cfg = dict(raw, design={g: {"options": {}, "edits": es, "link": True}})
        return G, W.build_garment(g, cfg, m), cfg, m

    unknown, given = set(), set()
    for g in W.BUILDERS:
        raw, m = people["womens" if g in WOMENS else "mens"]
        G = W.build_garment(g, raw, m)
        P = Pieces(G, True)
        for label, v in G.finished:
            f = RULES.get(plain(label))
            if f is None:
                unknown |= {plain(label)} - FIXED
            elif f(P) is None:
                given.add("%s: %s" % (g, label))
    check(not unknown and not given, "every finished measurement of the %d garments has a rule that measures its pieces%s"
          % (len(W.BUILDERS), "" if not unknown | given else ": not " + ", ".join(sorted(unknown | given))))

    cases = [("tee", "FRONT", "hem", 80, "fit", {"length, back neck to hem": 80}), ("tee", "FRONT", "side", 20, "fit", {"chest": 80}),
             ("tee", "FRONT", "side", 20, "line", {"chest": 0}), ("shirt", "BACK", "hem", 60, "fit", {"length, back neck to hem (CB)": 60, "chest": 0}),
             ("jeans", "FRONT", "hem", -50, "fit", {"inseam": -50, "outseam incl. waistband": -50, "waist": 0}),
             ("pants", "FRONT", "side", 10, "fit", {"seat": 40, "hem width": 20}), ("dress", "FRONT", "side", -15, "fit", {"bust": -60, "waist": -60, "hip": -60}),
             ("skirt", "FRONT AND BACK", "hem", 100, "fit", {"length, waist to hem": 100}), ("skirt", "FRONT AND BACK", "side", 12, "fit", {"hip": 48}),
             ("jacket", "SLEEVE", "hem", 40, "fit", {"sleeve length from shoulder": 40}), ("sport_coat", "BACK", "hem", 30, "fit", {"length, back neck to hem": 30}),
             ("sport_coat", "SIDE PANEL", "back seam", 10, "fit", {"chest": 40}), ("pajamas", "PANTS FRONT", "hem", 30, "fit", {"pants inseam": 30, "top length, back neck to hem": 0}),
             ("sweatshirt", "FRONT", "hem", 45, "fit", {"length, back neck to hem": 45, "length incl. hem band": 45}), ("shirt", "SLEEVE", "hem", 25, "fit", {"sleeve + cuff from shoulder": 25})]
    off = []
    for g, name, edge, mm, move, want in cases:
        G0, G, _cfg, _m = pulled(g, (name, edge, mm, move))
        a, b = dict(G0.finished), dict(G.finished)
        off += ["%s %s %s %+d (%s): %s %+.1f, not %+d" % (g, name, edge, mm, move, k, b[k] - a[k], v) for k, v in want.items() if abs(b[k] - a[k] - v) > 3.0]
        off += ["%s: the numbers as drafted changed" % g] if G.drafted != G0.finished else []
    check(not off, "a hem pulled longer, a side seam let out: the finished lengths and widths change by just that (%d pulls)%s"
          % (len(cases), "" if not off else ": " + "; ".join(off)))

    # a typed number and a pull together: the garment comes out at what was typed
    _G0, G, cfg, m = pulled("tee", ("FRONT", "hem", 40, "fit"))
    now, key, val, note = W.set_finished(cfg, m, "tee", "length, back neck to hem", dict(G.finished)["length, back neck to hem"] + 30)
    G2 = W.build_garment("tee", cfg, m)
    check(abs(dict(G2.finished)["length, back neck to hem"] - dict(G.finished)["length, back neck to hem"] - 30) <= 1.0 and abs(val - 30) <= 1.0,
          "a length typed for a tee whose hem was pulled counts from the pulled hem")
    # the waist of a top that has one can be typed, down to what it needs; that of trousers is the body's
    import copy
    import fit
    raw, m = people["womens"]
    off = []
    for g in fit.WAISTED:
        for by in (35.0, -400.0):
            cfg = copy.deepcopy(raw)
            v0 = dict(W.build_garment(g, cfg, m).finished)["waist"]
            now, key, val, note = W.set_finished(cfg, m, g, "waist", v0 + by)
            again, _, val2, note2 = W.set_finished(cfg, m, g, "waist", v0 + by)
            if by > 0 and (abs(now - v0 - by) > 1.0 or note) or by < 0 and (now > v0 or now < m["waist_body"] + 25 or "%.0f mm is the least" % now not in note):
                off.append("%s: %.0f typed %.0f gives %.0f (%s)" % (g, v0, v0 + by, now, note))
            if now == v0 and val or abs(again - now) > 1.0 or val2 != val or note2 != note:
                off.append("%s: %.0f for a waist of %.0f, typed again %.0f for %.0f" % (g, val, now, val2, again))
    check(not off and not [g for g in ("pants", "jeans", "shorts") if fit.edit_key(g, "waist")],
          "the waist of %d tops can be typed, down to the room it needs %s" % (len(fit.WAISTED), off))
    raw, m = people["mens"]
    G = W.build_garment("tee", raw, m)
    check(G.finished == G.drafted and not changes(G), "a garment without changes keeps the builder's numbers")
    print("HEADLESS PASS" if ok[0] else "SELFTEST FAILED")
    return 0 if ok[0] else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    print(__doc__)
