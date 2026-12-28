#!/usr/bin/env python3
"""
parts.py - pockets, buttons and zips put on a garment by hand (IMPROVEMENTS.md, 32).

A part is an entry in a design's list of edits, so it is saved with the version, undone, and in the
stamp like any other edit:

    {"piece": "FRONT", "part": "patch", "mark": "POCKET A", "at": [180, 420], "w": 130, "h": 150,
     "rot": 12, "flap": false, "side": "both", "d": [0, 0]}

`at` is the middle of its top edge (a button: its centre) on the piece as drafted; `rot` how far it is turned
round that place, in degrees, clockwise on the flat piece (none: level); `mark` is its name
on the pattern. A part follows a reshaped outline as the garment's own marks do. side: both, left or
right as worn; a pocket over the fold sits in the middle and is one pocket. A zip in a seam ("part":
"seam", "edge": "side") has `at` at its upper end and goes `w` mm down the seam.

    add(G, edits, mm)        draft every part of a design into the garment: marks, pieces, a sewing
                             step before its piece is sewn to another, notions, seam checks
    place(pc, e, reach)      (the part where it fits, why not): the nearest place within reach mm

    python tools\\parts.py --selftest
"""
import argparse
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

from drafting import MM_PER_IN, P, PLACE_CLEAR, PLACE_MIN, rounded_rect_bottom

HOSTS = ("FRONT", "BACK", "TOP FRONT", "TOP BACK", "PANTS FRONT", "PANTS BACK", "FRONT AND BACK", "SKIRT FRONT", "SKIRT BACK", "SIDE PANEL", "YOKE",
         "BACK YOKE", "SLEEVE", "TOP SLEEVE", "UNDER SLEEVE")
ZIPS = (4, 5, 6, 7, 8, 9)                 # in: closed-end zips in the shops, for a pocket
# title in the tray, name on the pattern, (width, smallest, largest), (depth, smallest, largest)
KINDS = {
    "patch": ("Patch pocket", "POCKET", (130, 40, 340), (150, 40, 400)),
    "welt": ("Welt pocket", "WELT POCKET", (150, 90, 200), (170, 90, 240)),
    "zip": ("Zip pocket", "ZIP POCKET", (6 * MM_PER_IN, ZIPS[0] * MM_PER_IN, ZIPS[-1] * MM_PER_IN), (170, 90, 240)),
    "seam": ("Zip in a seam", "SEAM ZIP", (9 * MM_PER_IN, 4 * MM_PER_IN, 24 * MM_PER_IN), (0, 0, 0)),
    "button": ("Button", "BUTTON", (15, 8, 50), (0, 0, 0)),
    "snap": ("Snap", "SNAP", (15, 8, 30), (0, 0, 0)),
    "hole": ("Buttonhole", "BUTTONHOLE", (18, 8, 60), (0, 0, 0)),
}
TURNS = ("patch", "welt", "zip", "hole")  # the kinds that can be turned (a button is round, a zip in a seam follows it)
LINES = ("hole", "row", "eyelet")         # what looks the same after half a turn: buttonholes (pockets.py has the last two)
SIDES = ("both", "left", "right")
SEAM_ZIPS = (4, 5, 6, 7, 8, 9, 10, 12, 14, 16, 18, 20, 22, 24)      # in: invisible zips in the shops
SEAMS = {"side": "side seam", "inseam": "inside leg seam", "panel seam": "panel seam", "back seam": "panel seam",
         "front seam": "panel seam", "cb": "centre back seam"}
SEAM_END = 12.0                           # mm of the seam left at each end of its zip, at least
FLAP_UP, FLAP_OUT = 18.0, 5.0            # mm: the flap's line above the pocket, and how far it passes each side
MOUTH = 15.0                              # mm: a welt's mouth, between its two lines
WINDOW = 12.0                             # mm: the opening round a pocket zip
ROUND = 15.0
GAP = 4.0                                 # mm between a part and another mark
CROSSED = {"dart": "a dart", "cf": "the centre front line", "roll": "the roll line", "fold": "a fold line", "slit": "a slit",
           "place": "another placement", "pocket": "a pocket opening"}


def is_part(e):
    return "part" in e


def small(e):
    return e["part"] in ("button", "snap", "hole")


def angle(deg, half=False, digits=1):
    """A turn in degrees between -180 and 180; half: of a line, which looks the same after half a turn (-90 to 90)."""
    n = 180.0 if half else 360.0
    return round(n / 2 - (n / 2 - float(deg)) % n, digits) + 0.0


def axes(e):
    """(along its top edge, down from it): the two directions of a part on its piece."""
    a = math.radians(e.get("rot", 0.0))
    return np.array([math.cos(a), math.sin(a)]), np.array([-math.sin(a), math.cos(a)])


def put(e, at, q):
    """Points of a part, measured from the middle of its top edge along and down, on the piece."""
    u, v = axes(e)
    q = np.asarray(q, float).reshape(-1, 2)
    return np.asarray(at, float) + q[:, :1] * u + q[:, 1:] * v


def zip_size(mm, sizes=ZIPS):
    """The nearest zip in the shops: inches."""
    return min(sizes, key=lambda s: abs(s * MM_PER_IN - mm))


def clean(e):
    """A part from a file, made safe. Raises KeyError / ValueError / TypeError when it cannot be read."""
    kind = str(e["part"])
    _, word, (w, w0, w1), (h, h0, h1) = KINDS[kind]
    num = lambda v: float(v) if math.isfinite(float(v)) else float("nan") + int("x")       # (ValueError)
    out = {"piece": str(e["piece"]), "part": kind, "mark": str(e.get("mark") or word), "at": [num(e["at"][0]), num(e["at"][1])],
           "d": [num(v) for v in e.get("d", (0, 0))][:2], "side": e.get("side") if e.get("side") in SIDES else "both",
           "w": min(w1, max(w0, num(e.get("w", w))))}
    if kind == "zip":
        out["w"] = zip_size(out["w"]) * MM_PER_IN
    if kind == "seam":
        out["w"] = zip_size(out["w"], SEAM_ZIPS) * MM_PER_IN
        out["edge"] = str(e["edge"])
    elif not small(out):
        out["h"] = min(h1, max(h0, num(e.get("h", h))))
    if kind in TURNS:                                         # ("up": how a buttonhole stood before parts could be turned)
        rot = angle(num(e.get("rot", 90.0 if kind == "hole" and e.get("up") else 0.0)), kind == "hole")
        if rot:
            out["rot"] = rot
    if kind == "patch":
        out["flap"] = bool(e.get("flap"))
        if e.get("button") and out["flap"]:
            out["button"] = True
    return out


def stored(e):
    """The part as it is written in the file: where it is, not how it got there."""
    out = {k: e[k] for k in ("piece", "part", "mark")}
    out["at"] = [round(a + d, 1) for a, d in zip(e["at"], e["d"])]
    out["d"] = [0.0, 0.0]
    out.update({k: round(e[k], 1) for k in ("w", "h", "rot") if k in e}, side=e["side"])
    if "edge" in e:
        out["edge"] = e["edge"]
    if "flap" in e:
        out["flap"] = e["flap"]
    if e.get("button"):
        out["button"] = True
    return out


def flap_depth(e):
    return min(75.0, max(50.0, 0.45 * e["h"]))


FLAP_BUTTON, FLAP_BUTTON_UP = 15.0, 18.0       # mm: the button that closes a flap, and how far it sits above the flap's lower edge


def new(kind, piece, at, edits=(), **kw):
    """A part of standard size, with the first free letter for its name."""
    word = KINDS[kind][1]
    used = {e["mark"].rsplit(" ", 1)[-1] for e in edits if is_part(e)}
    letter = next(c for c in [chr(65 + i) for i in range(26)] + ["Z%d" % i for i in range(99)] if c not in used)
    return clean(dict({"piece": piece, "part": kind, "mark": "%s %s" % (word, letter), "at": [float(at[0]), float(at[1])]}, **kw))


# ------------------------------------------------------------------ where it is, and whether it fits

def fold_x(pc):
    """The place of a whole piece's fold line across it, or None for a piece cut twice."""
    return float(pc.fold[0][0][0]) if pc.fold else None


def whole(pc):
    """The stitching line of the piece as worn: a piece on the fold opened out."""
    S = np.asarray(pc.seam, float)
    x0 = fold_x(pc)
    if x0 is None:
        return S
    on = np.abs(S[:, 0] - x0) < 0.6
    n = len(S)
    i = next((i for i in range(n) if on[i] and on[i - 1] and not on[(i + 1) % n]), None)
    if i is None:
        return S
    ring, on = np.roll(S, -i, axis=0), np.roll(on, -i)          # from one end of the fold round to the other: a reshaped
    ring = ring[:int(np.argmax(on[1:])) + 2]                    # piece has many points along the fold, all of them inside
    return np.vstack([ring, [2 * x0, 0] + ring[::-1] * [-1, 1]])


def title(e):
    """Its name in a sentence: Welt pocket B."""
    return named(e["mark"]).capitalize()[:-1] + e["mark"][-1]


def named(mark):
    """A mark's name in the middle of a sentence: welt pocket B, chest pocket."""
    a, _, b = mark.rpartition(" ")
    return a.lower() + " " + b if a in [k[1] for k in KINDS.values()] else mark.lower()


def size_words(e):
    if e["part"] in ("zip", "seam"):
        return "%d in" % zip_size(e["w"], SEAM_ZIPS if e["part"] == "seam" else ZIPS) + turn_words(e)
    return "%.0f%s mm" % (e["w"], " x %.0f" % e["h"] if e["part"] == "patch" else "") + turn_words(e)


def turn_words(e):
    a = round(e.get("rot", 0.0), 1)
    if not a:
        return ""
    return ", upright" if e["part"] in ("hole", "zip", "welt") and abs(abs(a) - 90) < 0.5 else ", turned %g\u00b0 %s" % (abs(a), "right" if a > 0 else "left")


def spot(e):
    return np.array([e["at"][0] + e["d"][0], e["at"][1] + e["d"][1]], float)


def centred(pc, e):
    """True when a part sits on the fold: one part in the middle of a whole piece."""
    x0 = fold_x(pc)
    return x0 is not None and abs(spot(e)[0] - x0) < 0.5


def outline(e, at=None):
    """[(points, style)] as drawn on the piece, whole, with `at` the middle of the top edge."""
    at = spot(e) if at is None else np.asarray(at, float)
    w, kind, there = e["w"], e["part"], lambda q: put(e, at, q)
    if kind == "seam":
        return [(np.asarray(e["path"], float), "place")]
    if kind == "hole":
        return [(there([[-w / 2, 0], [w / 2, 0]]), "slit")]
    if small(e):
        a = np.linspace(0, 2 * math.pi, 17)
        return [(np.c_[at[0] + w / 2 * np.cos(a), at[1] + w / 2 * np.sin(a)], "button")]
    x0, x1 = -w / 2, w / 2
    if kind == "patch":
        q = np.array(rounded_rect_bottom(w, e["h"], min(ROUND, w / 4))) + [x0, 0]
        out = [(there(np.vstack([q, q[:1]])), "place")]
        if e.get("flap"):
            out.append((there([[x0 - FLAP_OUT, -FLAP_UP], [x1 + FLAP_OUT, -FLAP_UP]]), "pocket"))
        return out
    if kind == "welt":
        return [(there([[x0, s], [x1, s]]), "pocket") for s in (MOUTH, 0.0)]
    return [(there([[x0, 0], [x1, 0], [x1, WINDOW], [x0, WINDOW], [x0, 0]]), "place")]


def bag(e):
    """The bag that hangs behind an opening, (width, how far above its line, how deep), or None: it has to lie on the piece too."""
    return (e["w"] + (10 if e["part"] == "welt" else 25), 12.0, e["h"]) if e["part"] in ("welt", "zip") else None


def footprint(e, at=None):
    """Every place the part covers that has to be on the piece, the bag behind an opening too."""
    at = spot(e) if at is None else np.asarray(at, float)
    pts = [q for q, _ in outline(e, at)]
    if bag(e):
        w, up, h = bag(e)
        pts.append(put(e, at, [[-w / 2, -up], [w / 2, -up], [w / 2, h], [0, h], [-w / 2, h], [-w / 2, h / 2], [w / 2, h / 2]]))
    return np.vstack(pts)


def straight(e):
    """The part as it can lie in the middle of a piece on the fold: not turned, a buttonhole level or upright."""
    out = {k: v for k, v in e.items() if k != "rot"}
    return dict(out, rot=90.0) if e["part"] == "hole" and abs(e.get("rot", 0.0)) > 45 else out


def middle(e):
    """The middle of what shows of a part, measured from the middle of its top edge along and down: it is turned round this."""
    return np.array([0.0, {"patch": e.get("h", 0.0) / 2, "welt": e.get("mouth", MOUTH) / 2, "zip": WINDOW / 2}.get(e["part"], 0.0)])


def turned(e, rot, at=None):
    """The part, or one of the garment's own (pockets.py), turned to `rot` degrees round its middle. at: its place as shown."""
    at, m = spot(e) if at is None else np.asarray(at, float), middle(e)
    c = put(e, at, m)[0]
    new = dict(e, rot=angle(rot, e["part"] in LINES))
    return dict(new, at=[float(v) for v in c - put(new, (0.0, 0.0), m)[0]], d=[0.0, 0.0])


def _dense(pts, step=6.0):
    q = np.asarray(pts, float).reshape(-1, 2)
    out = [q[:1]]
    for a, b in zip(q[:-1], q[1:]):
        n = max(1, int(math.ceil(math.hypot(*(b - a)) / step)))
        out.append(a + (b - a) * (np.arange(1, n + 1) / n)[:, None])
    return np.vstack(out)


class Ground:
    """A piece as the place for parts: its outline and what is on it already (without the part `but`, or those of a tuple)."""

    def __init__(self, pc, but=None):
        from matplotlib.path import Path as MplPath
        self.pc, self.S, self.x0 = pc, whole(pc), fold_x(pc)
        self.path = MplPath(self.S)
        self.AB = np.roll(self.S, -1, axis=0) - self.S
        self.L2 = np.maximum((self.AB ** 2).sum(1), 1e-12)
        import design
        own = {k: set() for k in ("lines", "buttons", "holes")}
        self.others, called = [], {}
        for g in getattr(pc, "marks", None) or design.marks(pc):
            if g["name"] == but or (isinstance(but, tuple) and g["name"] in but):
                for k in own:
                    own[k] |= set(g[k])
            elif g["name"].split()[0] not in ("PLACEMENT", "SLIT"):
                words = ("" if "part" in g else "the ") + named(g["name"])
                called.update(dict.fromkeys(g["lines"], words))
        for i, (pts, st) in enumerate(pc.lines):
            if st in CROSSED and i not in own["lines"]:
                q = _dense(pts)
                if st == "place" and len(pts) > 3:              # the whole pocket, not only its edge
                    lo, hi = q.min(0), q.max(0)
                    g = np.stack(np.meshgrid(np.linspace(lo[0], hi[0], 8), np.linspace(lo[1], hi[1], 8)), -1).reshape(-1, 2)
                    q = np.vstack([q, g])
                self.others.append((called.get(i, CROSSED[st]), q))
        dots = [p for i, (p, r) in enumerate(pc.buttons) if i not in own["buttons"]]
        for name, q in (("a button", dots), ("a buttonhole", [_dense(ab) for i, ab in enumerate(pc.holes) if i not in own["holes"]])):
            if len(q):
                self.others.append((name, np.vstack([np.reshape(p, (-1, 2)) for p in q]).astype(float)))

    def inside(self, Q):
        """How far inside the stitching line the points Q are, at the closest one (mm, < 0 outside)."""
        d = Q[:, None] - self.S[None]
        t = np.clip((d * self.AB).sum(2) / self.L2, 0, 1)
        far = np.sqrt(((d - t[..., None] * self.AB) ** 2).sum(2)).min(1)
        return float(np.where(self.path.contains_points(Q), far, -far).min())

    def why_not(self, e, at=None, clear=PLACE_CLEAR + 0.2):
        """None when the part fits there, else the reason in words. (By hand a hair more than the draft asks for: a
        place is rounded when it is saved.)"""
        at = spot(e) if at is None else np.asarray(at, float)
        Q = footprint(e, at)
        if self.x0 is not None:
            if abs(at[0] - self.x0) < 0.5 and e.get("rot") and not (e["part"] == "hole" and abs(e["rot"]) == 90):
                return "in the middle of a piece on the fold it stays straight"
            if abs(at[0] - self.x0) >= 0.5 and Q[:, 0].min() < self.x0 + PLACE_CLEAR / 2:
                return "it runs over the fold: put it in the middle, or further from it"
        c = self.inside(Q)
        if c < clear:
            return "it would cross the stitching line" if c < 0 else "it would be %.0f mm from the stitching line (%.0f at least)" % (c, PLACE_CLEAR)
        u, v = axes(e)
        own = lambda q: np.c_[(q - at) @ u, (q - at) @ v]          # (as the part lies: a turned pocket covers no more than a straight one)
        L = own(Q)
        lo, hi = L.min(0) - GAP, L.max(0) + GAP
        for name, q in self.others:
            q = own(q)
            if ((q > lo) & (q < hi)).all(1).any():
                return "it would lie over %s" % name
        return None


def _rings(reach, step=5.0):
    """Moves to try, the smallest first."""
    n = int(reach // step)
    g = np.arange(-n, n + 1) * step
    q = np.stack(np.meshgrid(g, g), -1).reshape(-1, 2)
    d = np.hypot(*q.T)
    k = np.argsort(d, kind="stable")
    return q[k][d[k] <= reach + 1e-9]


def place(pc, e, reach=25.0, ground=None):
    """(the part at the nearest place where it fits, None), or (the part as it is, why not). A part dropped
    over the fold goes to the middle."""
    g = ground or Ground(pc, e["mark"])
    at = spot(e)
    e = dict(e, at=[float(at[0]), float(at[1])], d=[0.0, 0.0])
    if g.x0 is not None:
        half = np.ptp(footprint(e)[:, 0]) / 2
        if at[0] - half < g.x0 + PLACE_CLEAR / 2 and at[0] < g.x0 + half * 0.6:
            mid = dict(straight(e), at=[g.x0, e["at"][1]])
            if g.why_not(mid) is None:
                return mid, None
            for dy in _rings(reach)[:, 1]:
                if g.why_not(mid, (g.x0, e["at"][1] + dy)) is None:
                    return dict(mid, at=[g.x0, e["at"][1] + float(dy)]), None
    why = g.why_not(e)
    if why is None:
        return e, None
    for s in _rings(reach)[1:]:
        if g.why_not(e, at + s) is None:
            return dict(e, at=[float(at[0] + s[0]), float(at[1] + s[1])]), None
    return e, why


# ---- a zip in a seam
def seams_of(G, pc):
    """{edge: name in words} of the seams of a piece that can take a zip."""
    import design
    links = design.seam_links(G)
    ok = lambda e: any(L.shell and not L.same for L in links.get((pc.name, e), [])) or (      # (a muslin's back is pinned, not sewn)
        e == "cb" and not pc.fold and any(q is pc and x == "cb" for st in G.steps for g in st["sew"] for q, x in g))
    return {e: SEAMS[e] for e in pc.edge_names() if e in SEAMS and ok(e)}


def _along(run, p):
    """(arc of the place on polyline run nearest to p, how far off it is)."""
    R = np.asarray(run, float)
    A, AB = R[:-1], np.diff(R, axis=0)
    L = np.hypot(*AB.T)
    t = np.clip(((p - A) * AB).sum(1) / np.maximum(L * L, 1e-12), 0, 1)
    d = np.hypot(*(A + AB * t[:, None] - p).T)
    i = int(np.argmin(d))
    return float(L[:i].sum() + t[i] * L[i]), float(d[i])


def _stretch(run, a, b):
    """The part of polyline run between arcs a < b."""
    from drafting import point_at
    R = np.asarray(run, float)
    s = np.r_[0, np.cumsum(np.hypot(*np.diff(R, axis=0).T))]
    return np.vstack([[point_at(R, a)], R[(s > a + 0.05) & (s < b - 0.05)], [point_at(R, b)]])


def in_seam(pc, e, at, edges, tol=1e9):
    """(the zip in the seam of pc nearest to `at`, None) or (e, why not). edges: seams_of(). Its upper end is
    at `at`, moved along the seam as far as it must; a zip longer than the seam is made shorter."""
    best = None
    for edge in ([e["edge"]] if e.get("edge") in edges and tol > 1e8 else edges):
        for run in pc.edge_runs(edge):
            run = run if run[0][1] <= run[-1][1] else run[::-1]            # downward
            s, d = _along(run, np.asarray(at, float))
            if d <= tol and (best is None or d < best[0]):
                best = (d, edge, run, s)
    if best is None:
        return e, "there is no seam for a zip there"
    _, edge, run, s = best
    L = float(np.hypot(*np.diff(np.asarray(run, float), axis=0).T).sum())
    fit = [z * MM_PER_IN for z in SEAM_ZIPS if z * MM_PER_IN <= min(L - 2 * SEAM_END, e["w"] + 1)]
    if not fit:
        return e, "that seam is too short for a zip"
    w = max(fit)
    s = min(max(s, SEAM_END), L - SEAM_END - w)
    own = {i for g in getattr(pc, "part_marks", ()) if g["name"].rsplit(" ", 1)[-1] == e["mark"].rsplit(" ", 1)[-1] for i in g["lines"]}
    taken = []
    for i, (pts, st) in enumerate(pc.lines):                  # another zip in the same seam
        if st == "place" and i not in own:
            t = [_along(run, np.asarray(p, float)) for p in (pts[0], pts[-1])]
            if max(d for _, d in t) < 1.0 and abs(t[0][0] - t[1][0]) > 20:
                taken.append((min(t)[0] - SEAM_END, max(t)[0] + SEAM_END))
    clear = lambda a: a >= SEAM_END - 0.1 and a + w <= L - SEAM_END + 0.1 and all(a + w <= lo or a >= hi for lo, hi in taken)
    if not clear(s):
        ways = [a for a in [hi for _, hi in taken] + [lo - w for lo, _ in taken] if clear(a)]
        if not ways:
            return e, "there is a zip in that seam already"
        s = min(ways, key=lambda a: abs(a - s))
    path = _stretch(run, s, s + w)
    return dict({k: v for k, v in e.items() if k != "h"}, piece=pc.name, part="seam", mark="SEAM ZIP " + e["mark"].rsplit(" ", 1)[-1], edge=edge, w=w, d=[0.0, 0.0],
                at=[float(v) for v in path[0]], path=path), None


def as_pocket(e):
    """A seam's zip taken off its seam: a zip pocket again."""
    return clean(dict({k: v for k, v in e.items() if k not in ("edge", "path")}, part="zip", mark="ZIP POCKET " + e["mark"].rsplit(" ", 1)[-1]))


def _partner(G, pc, e):
    """(piece, edge, the same stretch on it) on the other side of the seam, or None for a seam of a piece to its
    own mirror copy."""
    import design
    for L in design.seam_links(G).get((pc.name, e["edge"]), []):
        other = next((p for p in G.pieces if p.name == L.other), None)
        if L.same or not L.shell or other is None or (L.other, L.oedge) == (pc.name, e["edge"]):
            continue
        s, d0 = _along(pc.edge_runs(e["edge"])[L.ka], e["path"][0])
        t, d1 = _along(pc.edge_runs(e["edge"])[L.ka], e["path"][-1])
        lo, hi = L.a[0] - 1.5, L.a[-1] + 1.5
        if max(d0, d1) > 1.0 or not (lo <= s <= hi and lo <= t <= hi):
            continue
        a, b = (float(v) for v in np.interp([s, t], L.a, L.b))
        run = other.edge_runs(L.oedge)[L.kb]
        full = float(np.hypot(*np.diff(np.asarray(run, float), axis=0).T).sum())
        w = abs(t - s) * (1 if b > a else -1)                  # as long as the zip: any ease goes above or below it
        b = min(max(a + w, 1.0), full - 1.0)
        a = b - w
        return other, L.oedge, _stretch(run, min(a, b), max(a, b))
    return None


def _seam_zip(G, pc, e):
    """Marks, notches, notion and step of a zip in a seam."""
    mate = _partner(G, pc, e)
    name, words, size = title(e), seams_of(G, pc)[e["edge"]], zip_size(e["w"], SEAM_ZIPS)
    used = {l for p in G.pieces for _, l, _ in p.notches}
    Z = next(c for c in "ZYXWUTSRPOMLKJIHGF" if c not in used)              # (the trousers' fly has a Z, another zip too)
    for host, path in [(pc, e["path"])] + ([(mate[0], mate[2])] if mate else []):
        path = path if path[0][1] <= path[-1][1] else path[::-1]
        S = np.asarray(host.seam, float)
        inward = 1.0 if S[:, 0].mean() > path[:, 0].mean() else -1.0
        t = P(path[-1][0] + (6 if inward > 0 else -95), path[-1][1] - 6)
        own = dict(name=e["mark"], kind="place", lines=[len(host.lines)], texts=[len(host.texts)], buttons=[], holes=[], part=dict(e), centred=False,
                   seam=True, letter=Z, p0=np.array(path[0], float))
        host.lines.append(([P(*p) for p in path], "place"))
        host.texts.append((t, "%s ENDS" % e["mark"], 10, 0))
        if e["side"] != "both" and not (e["edge"] == "cb"):
            own["texts"].append(len(host.texts))
            host.texts.append((t + P(0, -14), "%s ONLY" % e["side"].upper(), 10, 0))
        for p in (path[0], path[-1]):
            host.notch(P(*p), Z)
        host.part_marks = list(getattr(host, "part_marks", ())) + [own]
    n = 1 if e["edge"] == "cb" else count(pc, e)
    where = "" if e["edge"] == "cb" else " on %s" % ("both sides" if e["side"] == "both" else "the %s side" % e["side"])
    both = "%s and %s" % (pc.ref, mate[0].ref) if mate else "the two %s" % pc.ref
    G.notions = list(G.notions) + ["%d invisible zip%s, %d in (%s)" % (n, "s" if n > 1 else "", size, e["mark"])]
    _insert_step(G, pc, name, [
        "%d in invisible zip in the %s%s. Finish the two edges first, then open the zip and press its coils flat." % (size, words, where),
        "Before that seam is sewn: with the invisible-zip foot, stitch one half of the zip to the edge of each of %s, right sides "
        "together, the coil on the stitching line, from the upper %s notch to the lower one." % (both, Z),
        "Close the zip. When you sew the %s, sew it above the upper %s and below the lower %s only, finishing just beside the ends of the zip "
        "stitching (an ordinary zipper foot gets close enough)." % (words, Z, Z)], (), [pc] + ([mate[0]] if mate else []), edge=e["edge"])


def smaller(e, k):
    """The part k times as large, but not smaller than a hand needs."""
    _, _, (_, w0, _), (_, h0, _) = KINDS[e["part"]]
    return clean(dict(e, w=max(w0, e["w"] * k), h=max(h0, e.get("h", 0) * k))) if not small(e) else e


def host_of(G, name):
    pc = next((p for p in G.pieces if p.name == name), None)
    return pc if pc is not None and name in HOSTS and any(how in ("pair", "fold") for f, _, how in pc.cuts if f == "self") else None


def count(pc, e):
    """How many of the part the garment gets."""
    n, how = next((n, how) for f, n, how in pc.cuts if f == "self" and how in ("pair", "fold"))
    sets = n // 2 if how == "pair" else n
    return sets * (1 if centred(pc, e) or e["side"] != "both" else 2)


# ------------------------------------------------------------------ drafting them into the garment

def _insert_step(G, host, title, body, sew, show, edge=None):
    """The step goes in before the first one that sews its piece to another (edge: that sews this edge); the
    steps after it, and the STEP words on the pieces, are numbered on."""
    def joined(st):
        if re.match(r"(Interface|Mark|Stabilise|Finish)", st["title"]):      # (edges named to be finished, not sewn)
            return False
        for g in st["sew"]:
            mem = {pc.name for pc, _ in g}
            if edge is not None:
                if any(pc is host and x == edge for pc, x in g):
                    return True
                continue
            if host.name in mem and (len(mem & set(HOSTS)) > 1 or (len(g) > 1 and mem == {host.name})
                                     or any(pc is host and e in ("side", "inseam", "shoulder", "underarm", "cap", "crotch") for pc, e in g)):
                return True
        return False
    at = next((i for i, st in enumerate(G.steps) if joined(st)), len(G.steps)) if host is not None else len(G.steps)
    G.step(title, body, sew=sew, show=show)
    st = G.steps.pop()
    G.steps.insert(at, st)
    new_n = {old["n"]: i + 1 for i, old in enumerate(G.steps)}
    for i, s in enumerate(G.steps):
        s["n"] = i + 1
    if at < len(G.steps) - 1:
        for pc in G.pieces:
            for e, words in pc.joins.items():
                pc.joins[e] = [re.sub(r"^STEP (\d+)", lambda m: "STEP %d" % new_n[int(m.group(1))], t) for t in words]


def _draw(pc, e, shapes, name):
    """The part's marks on its piece; a part on the fold is drawn on one half."""
    x0 = fold_x(pc)
    mid = centred(pc, e)
    own = dict(name=e["mark"], kind="place", lines=[], texts=[], buttons=[], holes=[], part=dict(e), centred=mid, v=axes(e)[1])
    x, y = spot(e)
    own["p0"] = np.array([x, y] if small(e) else shapes[0][0][0], float)          # where it was drawn, before anything moves it
    if e["part"] == "hole":
        a, b = shapes[0][0]
        a = np.array([x0, y]) if mid and not e.get("rot") else a                   # (across the fold: the half on this side)
        own["p0"] = np.array(a, float)
        own["holes"].append(len(pc.holes))
        pc.holes.append((P(*a), P(*b)))
        words = [(P(max(a[0], b[0]) + 5, y + 4), "%s %.0f" % (name, e["w"]), 9, 0)]
        dy = 14
    elif small(e):
        own["buttons"].append(len(pc.buttons))
        pc.buttons.append((P(x, y), e["w"] / 2))
        words = [(P(x + e["w"] / 2 + 4, y + 4), "%s %.0f" % (name, e["w"]), 9, 0)]
        dy = 14
    else:
        for q, st in shapes:
            if mid:
                k = q[:, 0] >= x0 - 1e-6
                if len(q) == 2:
                    q = np.array([[x0, q[0, 1]], q[1] if q[1, 0] > x0 else q[0]])
                else:                                           # from the fold along the top, round, and back to the fold
                    r = [p for p, on in zip(q[:-1], k[:-1]) if on]
                    r.sort(key=lambda p: math.atan2(p[1] - (y + e["h"] / 2 if e["part"] == "patch" else y + WINDOW / 2), p[0] - x0))
                    q = np.array([[x0, q[:, 1].min()]] + r + [[x0, q[:, 1].max()]])
            if not own["lines"]:
                own["p0"] = np.array(q[0], float)
            own["lines"].append(len(pc.lines))
            pc.lines.append(([P(*p) for p in q], st))
        left = 6 if mid else 6 - e["w"] / 2                      # (from the middle of its top edge)
        low = {"patch": 24, "welt": MOUTH + 18, "zip": WINDOW + 18}[e["part"]]
        words = [(P(left, low), name if e["part"] == "patch" else "%s %.0f" % (name, e["w"]), 11, 0)]
        if e.get("flap"):
            words.append((P(left + 4, -FLAP_UP - 6), "FLAP LINE", 10, 0))
        dy = 18
    if e["side"] != "both" and not mid:
        p = words[0][0]
        words.append((P(p[0], p[1] + dy), "%s ONLY" % e["side"].upper(), 10, 0))
    if not small(e):
        r = angle(-e.get("rot", 0.0))
        over = abs(r) > 90                                      # (upside down: they start at the other end)
        words = [(P(*put(e, (x, y), [-q[0], q[1] - 0.3 * size] if over else q)[0]), t, size, reading(r)) for q, t, size, _ in words]
    for t in words:
        own["texts"].append(len(pc.texts))
        pc.texts.append(t)
    pc.part_marks = list(getattr(pc, "part_marks", ())) + [own]


def reading(rot):
    """The turn of words that go with a turned part: never upside down."""
    rot = angle(rot)
    return rot if abs(rot) <= 90 else angle(rot + 180)


def shown(pc, name):
    """Where a part is on the piece as shown, after the outline moved it: the middle of its top edge."""
    g = next((g for g in getattr(pc, "part_marks", ()) if g["name"] == name), None)
    if g is None:
        return None
    now = pc.lines[g["lines"][0]][0][0] if g["lines"] else pc.holes[g["holes"][0]][0] if g["holes"] else pc.buttons[g["buttons"][0]][0]
    return spot(g["part"]) + np.asarray(now, float) - g["p0"]


def _need(G, fabric, text, width=1120):
    if fabric not in G.fabrics:
        G.fabrics = dict(G.fabrics, **{fabric: (text, width)})


def _pieces(G, pc, e, mm):
    """The part's pieces, sewing step, notions and seam checks."""
    from coats import welt_pocket_set
    from garments import FLAP_HOW, patch_pocket, pocket_flap, pocket_how, rect_piece
    T, letter, n, w = pc.garment, e["mark"].rsplit(" ", 1)[-1], count(pc, e), e["w"]
    name = title(e)
    where = "%s%s" % (pc.ref, "" if e["side"] == "both" or centred(pc, e) else " (%s only)" % e["side"])
    where = ("each " if n > 1 and not pc.fold else "") + where
    if e["part"] == "hole":
        _insert_step(G, None, name, ["Fuse a scrap of interfacing behind the %s mark of %s if there is none, and work %s %.0f mm long where marked, through "
                                     "all the layers. Try it on a scrap with its button first." % (e["mark"], where, "a buttonhole" if n == 1 else "the buttonholes,", w)],
                     (), [pc])
        return
    if small(e):
        what = "%d %s%s %.0f mm" % (n, "button" if e["part"] == "button" else "snap", "s" if n > 1 else "", w)
        G.notions = list(G.notions) + ["%s (%s)" % (what, e["mark"])]
        _insert_step(G, None, name, ["Sew %s on the %s mark of %s." % (what, e["mark"], where)] if e["part"] == "button" else
                     ["Set %s at the %s mark of %s, the other half where it closes." % (what, e["mark"], where)], (), [pc])
        return
    it = "it" if n == 1 else "them"
    if e["part"] == "patch":
        pk = G.add(patch_pocket(T, e["mark"], w, e["h"], min(ROUND, w / 4), 30.0, [("self", n, "single" if n == 1 else "two")]))
        how = pocket_how(mm)
        body = [how[0] % (pk.ref if n == 1 else "each " + pk.ref), how[1],
                "Pin %s on the %s placement of %s and edgestitch the sides and bottom; reinforce the top corners with small "
                "triangles." % (it, e["mark"], where)]
        sew = [[(pk, "edge")]]
        if e.get("flap"):
            fw, dep = w + 2 * FLAP_OUT, flap_depth(e)
            _need(G, "interfacing", "light fusible interfacing")
            fl = pocket_flap(G, T, "POCKET FLAP " + letter, fw, dep, min(15.0, fw / 4), (P(fw * 0.25, 8), P(fw * 0.25, dep - 8)), P(fw / 2 + 12, dep / 2))
            fl.cuts = [("self", 2 * n, "two"), ("interfacing", n, "two")]
            G.check("flap %s = its line" % letter.lower(), fl.edge_len("top"), fw, 0.5)
            body += [FLAP_HOW[0] % fl.ref, FLAP_HOW[1]]
            sew += [[(fl, "edge")], [(fl, "top")]]
            if e.get("button"):                               # the hole in the flap, the button on the pocket under it
                r, up = FLAP_BUTTON / 2, dep - FLAP_BUTTON_UP
                fl.holes.append((P(fw / 2 - r - 1.5, up), P(fw / 2 + r + 1.5, up)))
                pk.buttons.append((P(w / 2, up - FLAP_UP), r))
                G.notions = list(G.notions) + ["%d button%s %.0f mm (flap of %s)" % (n, "s" if n > 1 else "", FLAP_BUTTON, e["mark"])]
                body += ["Work the buttonhole in the flap where marked, through both its layers; close the flap and sew the button on the "
                         "pocket under the hole."]
        _insert_step(G, pc, name + (" and its flap" if e.get("flap") else ""), body, sew, [pc])
        return
    _need(G, "pocketing", "cotton pocketing")
    _need(G, "interfacing", "light fusible interfacing")
    if e["part"] == "welt":
        wt, pf, pb = welt_pocket_set(G, T, n, length=w, bag=2 * e["h"], prefix=letter + " ")
        G.check("welt %s = pocket mouth + 10" % letter.lower(), wt.edge_len("top"), w + 10, 0.5)
        _insert_step(G, pc, name,
                     ["Fuse interfacing to %s; fold %s lengthwise, right side out, and press." % (wt.ref, it),
                      "On the %s lines of %s: stitch the welt %s below the opening (raw edges up, on the lower line), and the facing %s, "
                      "edgestitched to one end of the bag %s, above it (raw edges down, on the upper line)." % (e["mark"], where, wt.ref, pf.ref, pb.ref),
                      "Cut between the two lines, with small triangles into the ends; turn everything through, press the welt up, stitch the "
                      "triangles down, and sew the other end of the bag to the welt's allowance. Close the sides of the bag."],
                     [[(wt, "top")], [(pf, "top")]], [pc, pb])
        return
    size = zip_size(w)
    bag = G.add(rect_piece(T, "%s POCKET BAG" % letter, w + 25, 2 * e["h"] + 20, [("pocketing", n, "two")],
                           info=["zip window: 30 mm below the top edge", "fold at the middle"], fold_line=e["h"] + 10, vertical=True))
    bag.lines.append(([P(12.5, 30), P(12.5 + w, 30), P(12.5 + w, 30 + WINDOW), P(12.5, 30 + WINDOW), P(12.5, 30)], "place"))
    bag.texts.append((P(18, 30 + WINDOW + 16), "ZIP WINDOW", 10, 0))
    G.notions = list(G.notions) + ["%d closed-end zip%s, %d in (%s)" % (n, "s" if n > 1 else "", size, e["mark"])]
    G.check("zip %s window on the bag = on the garment" % letter.lower(), w, size * MM_PER_IN, 0.5)
    _insert_step(G, pc, name,
                 ["Fuse a strip of interfacing, %.0f x 50 mm, behind the %s window of %s." % (w + 40, e["mark"], where),
                  "Lay the bag %s on it right sides together, window on window, most of the bag below. Stitch round the window with short "
                  "stitches, cut along its middle and into the corners, turn the bag through and press." % bag.ref,
                  "Baste the %d in zip behind the window, face up, and edgestitch round it. Fold the bag at the middle, right sides "
                  "together, and sew its sides and top, clear of the garment." % size], (), [pc, bag])


LABEL = ((175.0, 62.0), (130.0, 48.0))     # mm: the name block as printed on a piece, and a tight fit for it


def _free_label(pc):
    """Move the piece's name off the parts: to the nearest place where it covers no mark."""
    if pc.label_at is None:
        return
    g, at = Ground(pc), np.asarray(pc.label_at, float)
    for w, h in LABEL:
        if pc.label_rot % 180:
            w, h = h, w
        u, v = np.meshgrid(np.linspace(-w / 2, w / 2, 7), np.linspace(-h / 2, h / 2, 4))
        box = np.stack([u, v], -1).reshape(-1, 2)

        def free(c):
            lo, hi = c - [w / 2, h / 2], c + [w / 2, h / 2]
            return not any(((q > lo) & (q < hi)).all(1).any() for _, q in g.others) and g.inside(box + c) > 2 and (
                g.x0 is None or lo[0] > g.x0 + 2)
        for s in _rings(420.0, 15.0):
            if free(at + s):
                pc.label_at = P(*(at + s))
                return


def check(G):
    """The seam checks of the parts, on the pieces as they are after their outlines were reshaped."""
    for pc in G.pieces:
        for g in getattr(pc, "part_marks", ()):
            if not g.get("seam"):
                c = Ground(pc).inside(footprint(g["part"], shown(pc, g["name"])))
                G.check_min("%s inside %s (mm)" % (g["name"].lower(), pc.name.lower()), c, PLACE_MIN)
                if c < PLACE_MIN:
                    G.design_notes = list(G.design_notes) + ["%s on %s %s the stitching line now%s: move it or make it smaller, or it cannot be printed." % (
                        title(g["part"]), pc.ref, "reaches" if c < 0.6 else "comes within %.0f mm of" % c,
                        " with the bag behind it" if g["part"]["part"] in ("welt", "zip") else "")]


def add(G, edits, mm):
    """Draft the parts of a design into G. A part that does not fit this body is moved to the nearest place
    that does, or made smaller, or left out: with a note. On a design with reshaped outlines it goes where it was
    put: whether it fits there is judged on the piece as reshaped (check()). Returns the notes."""
    reshaped = any("mark" not in e and "part" not in e for e in edits)
    notes, hosts = [], []
    for e in edits:
        if not is_part(e):
            continue
        pc = host_of(G, e["piece"])
        if pc is None:
            notes.append("%s was left out: this design has no %s to put it on." % (title(e), e["piece"]))
            continue
        if e["part"] == "seam":
            got, why = in_seam(pc, e, spot(e), seams_of(G, pc))
            if why:
                notes.append("%s on %s was left out: %s." % (title(e), pc.ref, why))
                continue
            if abs(got["w"] - e["w"]) > 1:
                notes.append("%s on %s is a shorter one, %d in: the seam is %.0f mm long." % (title(e), pc.ref, zip_size(got["w"], SEAM_ZIPS), pc.edge_len(got["edge"])))
            _seam_zip(G, pc, got)
            continue
        got = dict(e, at=[float(v) for v in spot(e)], d=[0.0, 0.0])
        why = None if reshaped else Ground(pc).why_not(got, clear=PLACE_CLEAR)
        for k, reach in ((1.0, 60.0), (0.85, 100.0), (0.7, 150.0)) if why else ():
            first = why
            got, why = place(pc, smaller(e, k), reach)
            if why is None:
                far = math.hypot(*(spot(got) - spot(e)))
                notes.append("%s on %s was moved %.0f mm%s: where it was put %s." % (
                    title(e), pc.ref, far, " and made smaller" if k < 1 else "", first))
                break
        if why:
            notes.append("%s on %s was left out: %s." % (title(e), pc.ref, why))
            continue
        _draw(pc, got, outline(got), e["mark"])
        _pieces(G, pc, got, mm)
        hosts += [pc] if not any(pc is q for q in hosts) else []
    for pc in hosts:
        _free_label(pc)
    return notes


# ------------------------------------------------------------------ selftest

MODELS = next((d for d in (os.path.join(HERE, "models"), os.path.join(HERE, "..", "models")) if os.path.isdir(d)), HERE)


def _look(G):
    return [(p.name, p.fingerprint(), sorted((k, tuple(v)) for k, v in p.joins.items())) for p in G.pieces], [
        (s["n"], s["title"], tuple(s["body"])) for s in G.steps], list(G.notions), sorted(G.fabrics)


def _everywhere(g):
    """One garment: every kind at three places of every piece that takes parts. -> (builds, refused, faults)."""
    import copy
    import assemble3d
    import design
    import trim3d
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(MODELS, "measurements.json"))
    G0, n, refused, bad = W.build_garment(g, raw, m), 0, 0, []
    known = {str(x) for x in assemble3d.seam_graph_problems(G0)}
    bare = lambda x: re.sub(r"step \d+", "step", str(x))
    for pc in [p for p in G0.pieces if host_of(G0, p.name)]:
        S = np.asarray(pc.seam, float)
        lo, hi = S.min(0), S.max(0)
        ground = Ground(pc)
        for edge in seams_of(G0, pc):                          # a zip in each of its seams, then that seam moved
            run = max(pc.edge_runs(edge), key=len)
            e, why = in_seam(pc, new("seam", pc.name, (0, 0), edge=edge, side="left"), (np.asarray(run[0]) + run[-1]) / 2, [edge])
            here = "%s %s zip in the %s" % (g, pc.name, edge)
            if why:
                refused += 1
                continue
            r = copy.deepcopy(raw)
            mid = np.asarray(run[len(run) // 2], float)
            for moved in (False, True):
                if moved:                                       # (what moving the seam alone does is not the zip's)
                    design.store(r, g, {}, [{"piece": pc.name, "at": mid.tolist(), "d": [12.0, 0.0], "r": 150.0, "move": "line"}])
                    alone = {bare(x) for x in assemble3d.seam_graph_problems(W.build_garment(g, r, m))}
                design.store(r, g, {}, [e] + ([{"piece": pc.name, "at": mid.tolist(), "d": [12.0, 0.0], "r": 150.0, "move": "line"}] if moved else []))
                G = W.build_garment(g, r, m)
                n += 1
                hosts = [p for p in G.pieces if any(x["name"] == e["mark"] for x in getattr(p, "part_marks", ()))]
                Z = [q for p in hosts for q, l, _ in p.notches if l == p.part_marks[0]["letter"]]
                own = [np.asarray(p.lines[x["lines"][0]][0], float) for p in hosts for x in p.part_marks]
                off = max(max(min(_along(k, q)[1] for x in p.edge_names() for k in p.edge_runs(x)) for q in path) for p, path in zip(hosts, own)) if hosts else 99
                long = [float(np.hypot(*np.diff(q, axis=0).T).sum()) for q in own]
                step, close = next((s["n"] for s in G.steps if s["title"] == title(e)), 99), next(
                    (s["n"] for s in G.steps if any(q.name == pc.name and x == edge for w_ in s["sew"] for q, x in w_) and "nterface" not in s["title"]), 0)
                if len(hosts) != (1 if edge == "cb" or pc.name == "FRONT AND BACK" else 2) or len(Z) != 2 * len(hosts) or off > 0.6:
                    bad.append("%s%s: marked on %d pieces, %.1f mm off the seam" % (here, " moved" if moved else "", len(hosts), off))
                if long and max(long) - min(long) > (6.0 if moved else 3.0):
                    bad.append("%s%s: %.0f and %.0f mm on its two sides" % (here, " moved" if moved else "", max(long), min(long)))
                if not step < close or not any("invisible zip" in x and "SEAM ZIP" in x for x in G.notions):
                    bad.append(here + ": its step or notion is missing, or comes after the seam is sewn")
                if {bare(x) for x in assemble3d.seam_graph_problems(G)} - (alone if moved else {bare(x) for x in known}):
                    bad.append(here + ": the seams in 3D changed")
        for i, kind in enumerate(k for k in KINDS if k != "seam"):
            for j, (u, v) in enumerate(((0.35, 0.3), (0.5, 0.6), (0.7, 0.8))):
                side = SIDES[(i + j) % 3]
                e, why = place(pc, new(kind, pc.name, lo + (hi - lo) * [u, v], side=side, **({"flap": j == 1} if kind == "patch" else {})), 60.0, ground)
                if why:
                    refused += 1
                    if not isinstance(why, str) or len(why) < 10:
                        bad.append("%s %s %s refused without a reason" % (g, pc.name, kind))
                    continue
                r = copy.deepcopy(raw)
                design.store(r, g, {}, [e])
                G = W.build_garment(g, r, m)
                n += 1
                here = "%s %s %s" % (g, pc.name, kind)
                host = next(p for p in G.pieces if p.name == pc.name)
                mark = next((x for x in design.marks(host) if x["name"] == e["mark"]), None)
                fails = [c[0] for c in G.checks if not ((c[1] >= c[2]) if c[3] is None else abs(c[1] - c[2]) <= c[3])]
                step = next((s for s in G.steps if title(e) in s["title"]), None)
                want = {"patch": 1 + bool(e.get("flap")), "welt": 3, "zip": 1}.get(kind, 0)
                if G.design_notes or fails:
                    bad.append("%s: %s" % (here, (G.design_notes + fails)[0]))
                if mark is None or np.abs(shown(host, e["mark"]) - spot(e)).max() > 0.1:
                    bad.append(here + ": not drawn where it was put")
                if step is None or [s["n"] for s in G.steps] != list(range(1, len(G.steps) + 1)):
                    bad.append(here + ": no step of its own, or the steps are not numbered on")
                if len(G.pieces) != len(G0.pieces) + want or (kind in ("zip", "button", "snap") and len(G.notions) != len(G0.notions) + 1):
                    bad.append(here + ": its pieces or notions are not there")
                sets = next(q // 2 if how == "pair" else q for f, q, how in pc.cuts if f == "self" and how in ("pair", "fold"))
                got = [c for p in G.pieces[len(G0.pieces):len(G0.pieces) + 1] for f, c, _ in p.cuts[:1]]
                if got and got[0] != sets * (1 if side != "both" or centred(pc, e) else 2):
                    bad.append("%s: %d to cut" % (here, got[0]))
                more = [str(x) for x in assemble3d.seam_graph_problems(G) if str(x) not in known]
                if more and j == 0:
                    bad.append("%s: %s" % (here, more[0]))
                kinds = {"patch": "patch", "welt": "welt", "zip": "zip", "hole": "hole"}.get(kind, "button")
                if not any(s.mark == e["mark"] and s.kind == kinds for s in trim3d.shapes(G)):
                    bad.append(here + ": not shown on the body")
    r = copy.deepcopy(raw)                                      # put on and taken off again: the standard pattern
    design.store(r, g, {}, [])
    if _look(W.build_garment(g, r, m)) != _look(G0):
        bad.append(g + ": not the standard pattern once its parts are off")
    return n, refused, bad


def selftest():
    import concurrent.futures
    import copy
    import design
    import designer
    import wardrobe as W
    from garments import BUILDERS
    from live import one_thread
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    with one_thread(), concurrent.futures.ProcessPoolExecutor(5) as ex:
        run = [ex.submit(_everywhere, g) for g in BUILDERS]
        raw, m = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
        # the window's model: put on, carried to another piece, resized, undone, saved, taken off
        M = designer.Model(copy.deepcopy(raw), m, "tee")
        plain = _look(M.G)
        k, why = M.add_part(M.new_part("patch"), "FRONT", (130.0, 420.0))
        at = shown(M.piece("FRONT"), "POCKET A") if k is not None else None
        check(why is None and np.hypot(*(at - [130, 420])) < 1.0 and M.piece("POCKET A") is not None and M.dirty,
              "a pocket put on the T-shirt's front is there within 1 mm (%s), with its piece" % (at,))
        check(M.carry(k, "BACK", (150.0, 500.0)) is None and M.edits[k]["piece"] == "BACK" and shown(M.piece("BACK"), "POCKET A") is not None
              and not getattr(M.piece("FRONT"), "part_marks", ()), "carried over to the back")
        M.step()
        check(M.edits[0]["piece"] == "FRONT" and M.set_part(0, w=100.0, side="left") is None and M.edits[0]["w"] == 100.0
              and M.piece("POCKET A").cuts[0][1] == 1, "undone; made 100 mm wide, on the left only: one to cut")
        q = M.carry(0, "FRONT", (8.0, 420.0))
        check(q is None and centred(M.piece("FRONT"), M.edits[0]) and M.piece("POCKET A").cuts[0][1] == 1, "let go near the fold: one pocket in the middle")
        was = shown(M.piece("FRONT"), "POCKET A")
        why = M.carry(0, "FRONT", (130.0, 2000.0))
        check("stitching line" in (why or "") and np.abs(shown(M.piece("FRONT"), "POCKET A") - was).max() < 0.1, "not off the piece: %s" % why)
        M.commit()
        M2 = designer.Model(json_copy(M.raw), m, "tee")
        check(not M.dirty and _look(M2.G) == _look(M.G) and is_part(M2.edits[0]), "saved and opened again: the same garment")
        M.push()
        check(M.take_off(0) is None and _look(M.G) == plain, "dragged off: the standard T-shirt")
        k, _ = M.add_part(M.new_part("welt"), "FRONT", (185.0, 420.0))
        run_ = M.piece("FRONT").edge_runs("side")[0]
        p = run_[len(run_) // 2]
        M.edits.append({"piece": "FRONT", "at": [float(p[0]), float(p[1])], "d": [18.0, 0.0], "r": 300.0, "move": "fit"})
        before = shown(M.piece("FRONT"), "WELT POCKET A")
        M.build()
        after = shown(M.piece("FRONT"), "WELT POCKET A")
        check(4 < after[0] - before[0] <= 18.0, "it follows the side seam let out 18 mm (%.1f mm)" % (after[0] - before[0]))
        want = after + [-20.0, 10.0]
        M.carry(k, "FRONT", want, free=True)
        check(np.abs(shown(M.piece("FRONT"), "WELT POCKET A") - want).max() < 1.0, "on a reshaped piece it is still put where the mouse is")
        run_ = np.asarray(M.piece("FRONT").edge_runs("side")[0], float)
        why = M.carry(k, "FRONT", run_[len(run_) // 2])
        z = M.piece("FRONT").part_marks[0]
        check(why is None and M.edits[k]["part"] == "welt" or why is not None, "a welt pocket stays a pocket at a seam (%s)" % why)
        kz, why = M.add_part(M.new_part("zip"), "FRONT", run_[len(run_) // 3])
        e = M.edits[kz] if kz is not None else {}
        check(why is None and e["part"] == "seam" and e["edge"] == "side" and getattr(M.piece("BACK"), "part_marks", ()), "a zip dropped at the side seam goes into it, on both pieces")
        check(M.set_part(kz, w=12.4 * MM_PER_IN) is None and abs(M.edits[kz]["w"] - 12 * MM_PER_IN) < 0.1 and any("12 in" in x for x in M.G.notions), "pulled longer: a 12 in one")
        got, no = in_seam(M.piece("BACK"), M.new_part("seam", edge="side", w=20 * MM_PER_IN), shown(M.piece("FRONT"), M.edits[kz]["mark"]), {"side": "side seam"})
        check(got["w"] < 20 * MM_PER_IN or no is not None, "a second zip does not go on top of it (%s)" % (no or "a shorter one, clear of it"))
        why = M.carry(kz, "BACK", (140.0, 300.0))
        check(why is None and M.edits[kz]["part"] == "zip" and M.edits[kz]["piece"] == "BACK", "carried off the seam it is a zip pocket on the back")
        # what the garment came with; the front's closing
        V = designer.Model(copy.deepcopy(raw), m, "vest")
        n_ = len(V.G.pieces)
        k = V.mark_edit(V.piece("FRONT"), "CHEST POCKET")
        V.push()
        check(V.take_off(k) is None and not V.options["chest_pocket"] and len(V.G.pieces) == n_ - 1, "the vest's own chest pocket dragged off: its detail is switched off")
        V.step()
        run_ = V.piece("FRONT").edge_runs("cf")[0]
        cf = (np.asarray(run_[0], float) + np.asarray(run_[-1], float)) / 2
        way = V.closing("button", "FRONT", cf)
        check(way is not None and way[1:] == ("closure", "buttons") and V.options["chest_pocket"], "a button dropped at the vest's zip: %s" % (way or ("-",))[0])
        V.set_option("closure", "buttons")
        five = V.options["buttons"]
        cf = np.asarray(V.piece("FRONT").buttons[0][0], float)
        a, b = V.closing("button", "FRONT", cf), V.closing("zip", "FRONT", cf)
        check(a and a[1:] == ("buttons", five + 1) and b and b[1:] == ("closure", "zip"), "on its button row: %s; a zip there: %s" % ((a or "-")[0], (b or "-")[0]))
        k = V.mark_edit(V.piece("FRONT"), "buttons")
        check(V.take_off(k) is None and V.options["buttons"] == five - 1, "one button dragged off: %d" % V.options["buttons"])
        # the piece's name keeps off the pocket
        L = designer.Model(copy.deepcopy(raw), m, "tee")
        was = np.array(L.piece("FRONT").label_at, float)
        L.add_part(L.new_part("patch", flap=True), "FRONT", was + [0, -60])
        f = L.piece("FRONT")
        q, now = np.vstack([np.asarray(f.lines[i][0], float) for i in f.part_marks[0]["lines"]]), np.array(f.label_at, float)
        lo, hi = q.min(0) - [80, 26], q.max(0) + [80, 26]
        check(not ((now > lo) & (now < hi)).all() and Ground(f).inside(now[None]) > 60, "a pocket where the front's name stood: the name moves aside (%.0f mm)" % np.hypot(*(now - was)))
        # cloth that is only there since the outline was reshaped
        E_ = designer.Model(copy.deepcopy(raw), m, "tee")
        run_ = np.asarray(E_.piece("FRONT").edge_runs("side")[0], float)
        p = (run_[0] + run_[-1]) / 2
        E_.edits.append({"piece": "FRONT", "at": [float(p[0]), float(p[1])], "d": [45.0, 0.0], "r": 260.0, "move": "fit"})
        E_.build()
        edge = float(np.asarray(E_.piece("FRONT").seam)[:, 0].max())
        k, why = E_.add_part(E_.new_part("patch", w=70.0, h=80.0), "FRONT", (edge - 48.0, float(p[1]) - 40.0), free=True)
        at = shown(E_.piece("FRONT"), "POCKET A") if k is not None else np.zeros(2)
        out_ = [c for c in E_.G.checks if "pocket a" in c[0]]
        check(why is None and abs(at[0] - edge + 48) < 1.5 and at[0] + 35 > p[0] - 4 and out_ and out_[0][1] >= PLACE_MIN and not any("moved" in n for n in E_.notes),
              "a pocket dropped on cloth the outline was let out by stays there (its edge %.0f mm past the drafted seam)" % (at[0] + 35 - p[0]))
        # in the middle of a piece on the fold that was reshaped somewhere else
        F_ = designer.Model(copy.deepcopy(raw), m, "tee")
        area = lambda S: 0.5 * abs(float(np.sum(S[:, 0] * np.roll(S[:, 1], -1) - np.roll(S[:, 0], -1) * S[:, 1])))
        plain_ = area(whole(F_.piece("BACK")))
        k, _ = F_.add_part(F_.new_part("hole"), "BACK", (0.0, 300.0))
        level = [np.round(np.array(ab), 1).tolist() for ab in F_.piece("BACK").holes]
        F_.set_part(k, rot=90)
        kept = [clean(stored(e)) for e in F_.edits]
        upright = [np.round(np.array(ab), 1).tolist() for ab in F_.piece("BACK").holes]
        check(level == [[[0, 300], [9, 300]]] and upright == [[[0, 291], [0, 309]]] and kept[k]["rot"] == 90 and kept[k]["w"] == 18
              and clean(dict({q: v for q, v in stored(F_.edits[k]).items() if q != "rot"}, up=True))["rot"] == 90
              and any("Buttonhole" in s["title"] for s in F_.G.steps), "a buttonhole on the fold: half of it on the piece, whole when it is upright, "
              "saved that way, with a step of its own (%s, %s)" % (level, upright))
        F_.push()
        F_.take_off(k)
        k, _ = F_.add_part(F_.new_part("button"), "BACK", (0.0, 420.0))
        F_.edits.append({"piece": "BACK", "at": [float(p[0]), float(p[1])], "d": [6.0, 0.0], "r": 120.0, "move": "fit"})
        F_.build()
        out_ = [c for c in F_.G.checks if "button a" in c[0]]
        check(centred(F_.piece("BACK"), F_.edits[k]) and out_ and out_[0][1] > 200 and not F_.notes and abs(area(whole(F_.piece("BACK"))) / plain_ - 1) < 0.02,
              "a button in the middle of a back whose side was reshaped is %.0f mm inside it, not on a line" % (out_[0][1] if out_ else -1))
        # a flap that closes with a button
        B_ = designer.Model(copy.deepcopy(raw), m, "tee")
        k, _ = B_.add_part(B_.new_part("patch", flap=True), "FRONT", (130.0, 420.0))
        none = len(B_.G.notions)
        B_.set_part(k, button=True)
        pk, fl = B_.piece("POCKET A"), B_.piece("POCKET FLAP A")
        under = pk.buttons[0][0][1] + FLAP_UP if pk.buttons else -1
        over = fl.holes[0][0][1] if fl.holes else -2
        s_ = [s for s in __import__("trim3d").shapes(B_.G) if s.kind == "button"]
        B_.commit()
        again = designer.Model(json_copy(B_.raw), m, "tee")
        check(abs(under - over) < 0.1 and len(B_.G.notions) == none + 1 and len(s_) == 1 and again.edits[k].get("button") is True
              and B_.set_part(k, flap=False) is None and not B_.piece("POCKET A").buttons,
              "a flap with a button: the hole lies over the button (%.0f and %.0f mm below the flap's line), kept in the file, gone with the flap" % (over, under))
        # a shirt's row, whose number follows the length until it is changed
        for g_ in ("shirt", "womens_shirt"):
            H = designer.Model(copy.deepcopy(raw), m, g_)
            n0, plain = H.row("FRONT"), _look(H.G)
            cf = np.asarray(H.piece("FRONT").buttons[2][0], float)
            way = H.closing("button", "FRONT", cf)
            H.set_option(way[1], way[2])
            up = H.row("FRONT"), len(H.piece("FRONT").holes), any("front %d" % (n0 + 1) in x for x in H.G.notions)
            k = H.mark_edit(H.piece("FRONT"), "buttons")
            H.take_off(k)
            H.set_option("buttons", 0)
            check(way[1:] == ("buttons", n0 + 1) and up == (n0 + 1, n0 + 1, True) and _look(H.G) == plain,
                  "%s: a button dropped on the row of %d makes %d; set back to automatic it is the standard pattern" % (g_, n0, up[0]))
        # a body the part does not fit
        r = copy.deepcopy(raw)
        design.store(r, "tee", {}, [new("patch", "FRONT", (235.0, 760.0))])
        G = W.build_garment("tee", r, m)
        check(len(G.design_notes) == 1 and "moved" in G.design_notes[0] and any(p.name == "POCKET A" for p in G.pieces), "put too near the edge, it is moved: %s" % G.design_notes)
        old = {"design": {"tee": {"options": {}, "edits": [{"piece": "FRONT", "part": "rocket", "at": [1, 2]}, {"piece": "FRONT", "part": "patch", "at": ["x", 2]}]}}}
        check(design.for_garment(old, "tee")["edits"] == [], "a part that cannot be read is left out")
        got = [f.result() for f in run]
    bad = [b for r in got for b in r[2]]
    check(not bad and sum(r[0] for r in got) > 500, "each of %d kinds at three places of every body piece of %d garments: %d built with their piece, step, notions, "
          "checks and place on the body, %d refused with the reason; taken off, the pattern is the standard one %s" % (
              len(KINDS), len(got), sum(r[0] for r in got), sum(r[1] for r in got), bad[:6]))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def json_copy(x):
    import json
    return json.loads(json.dumps(x))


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
