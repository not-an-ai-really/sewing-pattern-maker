#!/usr/bin/env python3
"""
pockets.py - the pockets and buttons a garment comes with, made to another size or turned
(IMPROVEMENTS.md, 47). parts.py does the same for those that were put on by hand.

An edit of a mark (design.py) may carry, besides how far it was moved, its size and its turn:

    {"piece": "FRONT", "mark": "CHEST POCKET", "d": [0, 0], "w": 150, "h": 170, "rot": 12, "all": true}

    d       how far the middle of its top edge is from where it was drafted
    w, h    mm: the finished pocket, wide and deep; of a pocket with an opening the length of its mouth and the
            depth of the bag behind it; w of a row of buttons is their diameter, of an eyelet its length
    rot     degrees from how it was drafted, clockwise on the flat piece; of a row of buttons: its buttonholes
    all     its flap's line goes along when it is moved

The placement, the flap line and the words on the garment change, and with them the pieces the pocket is made
of (their hems, seam allowances and rounded corners stay as they are) and the numbers in the sewing steps and on
the shopping list. A pocket whose own piece was reshaped on the board (a pointed one, a deeper one) is drawn on the
garment as that piece is.

    name(G)              the marks of every piece under the names they keep, and what each of them is (G.own)
    apply(G, edits)      the sizes and turns of a design, on the garment as drafted (design.apply_edits)
    follow_pieces(G)     the placements of pockets whose pieces were reshaped
    Own.now()            one of them as it is now, in the words of parts.py ("part", "at", "w", "h", "rot")
    Own.why_not(new)     None when it could be like that, else the reason
    Own.place(new)       (it at the nearest place where it could, why not)
    Own.edit(e, new)     the edit that makes it so

    python tools\\pockets.py --selftest
"""
import argparse
import math
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import design
import parts
from drafting import P, PLACE_CLEAR, PLACE_MIN, depths, plen

# the piece a patch pocket is made of (the first the garment has), by the name of its placement
MADE = {"CHEST POCKET": ("CHEST POCKET",), "POCKET": ("LOWER POCKET",), "LOWER POCKET": ("LOWER POCKET",), "PATCH POCKET": ("PATCH POCKET", "LOWER POCKET"),
        "BACK POCKET": ("BACK POCKET",), "COIN POCKET": ("COIN POCKET",), "KANGAROO POCKET": ("KANGAROO POCKET",)}
FLAPS = {"LOWER POCKET": "POCKET FLAP", "CHEST POCKET": "CHEST POCKET FLAP"}        # and of its flap
# the pieces of a pocket with an opening, its bag last
OPENINGS = {("BACK", "WELT POCKET"): ("BACK WELT", "BACK POCKET FACING", "BACK POCKET BAG"), ("FRONT", "WELT POCKET"): ("WELT", "POCKET FACING", "POCKET BAG"),
            ("FRONT", "CHEST WELT"): ("CHEST WELT", "CHEST POCKET BAG")}
LIMITS = {"patch": ((40.0, 340.0), (30.0, 400.0)), "welt": ((60.0, 260.0), (60.0, 320.0)), "lip": ((60.0, 200.0), (60.0, 260.0)),
          "front": ((160.0, 560.0), (90.0, 400.0)), "row": ((8.0, 50.0), (0.0, 0.0)), "eyelet": ((6.0, 40.0), (0.0, 0.0))}
FLAP_DEEP = (40.0, 110.0)             # mm: a flap gets deeper and shorter with its pocket between these
LIP = 25.0                            # mm: how far a chest welt stands above its line
CLEAR = PLACE_CLEAR + 0.2             # mm: by hand a hair more than the draft asks for (a place is rounded when it is saved)


def _exact(deg, half=False, digits=6):
    """parts.angle(), not rounded: a pocket drafted at 7.87 degrees and pulled wider ten times is still at 7.87."""
    return parts.angle(deg, half, digits)


def has_shape(e):
    """True for an edit of a mark that gives it another size or turns it."""
    return "part" not in e and any(k in e for k in ("w", "h", "rot"))


def clean(e):
    """The size and turn in an edit of a mark, made safe."""
    out = {}
    for k, lo, hi in (("w", 4.0, 600.0), ("h", 4.0, 600.0)):
        if k in e and math.isfinite(float(e[k])):
            out[k] = min(hi, max(lo, float(e[k])))
    if "rot" in e and math.isfinite(float(e["rot"])) and _exact(e["rot"], digits=2):
        out["rot"] = _exact(e["rot"], digits=2)
    if e.get("all"):
        out["all"] = True
    return out


# ------------------------------------------------------------------ longer, with the ends as they are

def longer(at, lo, hi, more):
    """The map that makes the stretch lo..hi `more` longer. What lies at its ends (rounded corners: `at` are the
    places of the outline's points) keeps its shape, the middle gives; one made too small for its corners shrinks all over."""
    mid, at = (lo + hi) / 2, np.asarray(at, float)
    a = max([float(v) for v in at if lo - 0.01 <= v < mid - 1.0] + [lo])
    b = min([float(v) for v in at if mid + 1.0 < v <= hi + 0.01] + [hi])
    if hi - lo + more < (a - lo) + (hi - b) + 4.0:
        a, b = lo, hi
    X = np.array([lo - 1e4, lo, a, b, hi, hi + 1e4])
    Y = X + [0, 0, 0, more, more, more]
    keep = np.r_[True, np.diff(X) > 1e-9]
    return lambda t: np.interp(t, X[keep], Y[keep])


def _reshape(pc, fx, fy):
    """Everything drawn on a piece through the maps fx, fy; its seam allowances stay."""
    pc.transform(lambda q: P(float(fx(q[0])), float(fy(q[1]))))
    pc.sized = True


def _number(text, old, new):
    """A number in a text, where it stands alone."""
    return re.sub(r"(?<![\d.,])%.0f(?![\d.,]\d|\d)" % old, "%.0f" % new, text) if round(old) != round(new) else text


# ------------------------------------------------------------------ what they are

def _hem(pc):
    """The hem of a piece on the fold, as it is now: how far down it is at a place across."""
    q = np.vstack([np.asarray(r, float) for r in pc.edge_runs("hem")])
    q = q[np.argsort(q[:, 0], kind="stable")]
    return lambda x: np.interp(x, q[:, 0], q[:, 1])


def size_words(s):
    """The size and turn of now(), in words."""
    if s["part"] in ("row", "eyelet"):
        way = ", buttonholes %s" % _way(s["rot"]) if s["part"] == "row" and s.get("hole") else ", %s" % _way(s["rot"]) if s["part"] == "eyelet" else ""
        return "%g mm%s" % (round(s["w"], 1), way)
    return "%.0f x %.0f mm" % (s["w"], s["h"]) + parts.turn_words(s) if s["part"] in ("patch", "front") else "%.0f mm, its bag %.0f deep" % (s["w"], s["h"]) + parts.turn_words(s)


class Own:
    """A pocket or a row of buttons that comes with the garment, as drafted. kind: "patch"; "welt", an opening
    between two lines; "lip", one whose welt stands on one line; "front", a pocket in the hem on the fold; "row",
    buttons; "eyelet", a buttonhole without a button. at, rot, w, h: as in parts.py."""

    def __init__(self, G, pc, g, kind):
        self.G, self.pc, self.g, self.kind, self.name = G, pc, g, kind, g["name"]
        self.flap, self.made, self.set = None, [], [(pc, g)]
        by = {p.name: p for p in G.pieces}
        L = [np.asarray(pc.lines[i][0], float) for i in g["lines"]]
        if kind == "patch":
            self.ref = (0, 0), (0, 1)                         # (which of its lines, which point) of the two ends of its top edge
            self.made = [by[n] for n in MADE.get(self.name, ()) if n in by][:1]
        elif kind in ("welt", "lip"):
            i = min(range(len(L)), key=lambda k: L[k][:, 1].mean())
            a, b = (0, -1) if L[i][-1][0] >= L[i][0][0] else (-1, 0)
            self.ref = (i, a), (i, b)
            self.made = [by[n] for n in OPENINGS.get((pc.name, self.name), ()) if n in by]
        elif kind == "front":
            self.made = [by[n] for n in MADE[self.name] if n in by][:1]
            self.hem = _hem(pc)
        s = self.now()
        self.at, self.rot, self.w, self.h = np.array(s["at"], float), s["rot"], s["w"], s.get("h", 0.0)

    # ---- as it is now
    def _line(self, k, g=None):
        g = g or self.g
        return np.asarray(self.pc.lines[g["lines"][k]][0], float)

    def bag(self):
        return self.made[-1] if self.kind in ("welt", "lip") and len(self.made) > 1 else None

    def spots(self):
        """The places of a row's buttons (of an eyelet: its middle)."""
        return [np.asarray(self.pc.buttons[i][0], float) for i in self.g["buttons"]] or [
            (np.asarray(self.pc.holes[i][0], float) + self.pc.holes[i][1]) / 2 for i in self.g["holes"]]

    def hole(self):
        """(a buttonhole's direction in degrees, its length) of the row now, or None."""
        if not self.g["holes"]:
            return None
        a, b = (np.asarray(q, float) for q in self.pc.holes[self.g["holes"][0]])
        return _exact(math.degrees(math.atan2(*(b - a)[::-1])), True), float(np.hypot(*(b - a)))

    def now(self, end=None):
        """This pocket or row as it is now, as parts.py would write it. end: of a row, "first" or "last": that button's place."""
        out = {"piece": self.pc.name, "mark": self.name, "part": self.kind, "d": [0.0, 0.0], "side": "both", "own": True, "rot": 0.0}
        if self.kind in ("row", "eyelet"):
            q, hole = self.spots(), self.hole()
            r = design._row(self.pc, self.g)
            k = 0 if r is None else int(np.argmax(r[1])) if end == "last" else int(np.argmin(r[1])) if len(r[1]) else 0
            wide = hole[1] if self.kind == "eyelet" else getattr(self, "dia", None) or _nominal(self.G, 2 * self.pc.buttons[self.g["buttons"][0]][1])
            return dict(out, at=q[min(k, len(q) - 1)], w=wide, rot=hole[0] if hole else 0.0, hole=hole[1] if hole else 0.0)
        if self.kind == "front":
            q = self._line(0)
            return dict(out, at=q[0], w=2 * float(q[:, 0].max()), h=float(_hem(self.pc)(0.0) - q[0][1]))
        (i, a), (j, b) = self.ref
        L, R = self._line(i)[a], self._line(j)[b]
        w = float(np.hypot(*(R - L)))
        u = (R - L) / w
        v = np.array([-u[1], u[0]])
        at = (L + R) / 2
        bag = self.bag()
        h = float(((self._line(i) - at) @ v).max()) if self.kind == "patch" else max(plen(r) for r in bag.edge_runs("end")) / 2 if bag is not None else 0.0
        more = {"flap": True} if self.flap else {"mouth": max(float(((self._line(1 - i) - at) @ v).max()), 1.0)} if self.kind == "welt" else {}
        return dict(out, at=at, w=w, h=h, rot=_exact(math.degrees(math.atan2(u[1], u[0]))), **more)

    # ---- as it would be
    def _maps(self, w, h):
        """(across, down): the maps of the drafted pocket, measured from the left end of its top edge, to one w wide and h deep."""
        fx = longer(self.corners[:, 0], 0.0, self.w, w - self.w)
        return fx, longer(self.corners[:, 1], 0.0, self.h, h - self.h) if self.kind == "patch" else (lambda t: t)

    def there(self, w, h, rot, at, hem=None):
        """The function that takes a place of the drafted garment piece along: the pocket w wide, h deep, turned to rot, its place `at`."""
        if self.kind == "front":
            k, m, hem = w / self.w, h / self.h, hem or self.hem
            return lambda p: np.array([p[0] * k, float(hem(p[0] * k) - (self.hem(p[0]) - p[1]) * m)])
        fx, fy = self._maps(w, h)
        u0, v0 = parts.axes({"rot": self.rot})
        u, v = parts.axes({"rot": rot})
        at = np.asarray(at, float)

        def go(p):
            q = np.asarray(p, float) - self.at
            return at + u * (float(fx(q @ u0 + self.w / 2)) - w / 2) + v * float(fy(q @ v0))
        return go

    def keep(self):
        """What is remembered of it as drafted: its lines, the corners of its shape in its own measure, how much wider than its
        mouth its pieces are."""
        self.lines0 = [np.asarray(self.pc.lines[i][0], float) for g in [self.g] + ([self.flap] if self.flap else []) for i in g["lines"]]
        self.corners = np.zeros((0, 2))
        if self.kind == "patch":
            u, v = parts.axes({"rot": self.rot})
            q = self.lines0[0] - self.at
            self.corners = np.c_[q @ u + self.w / 2, q @ v]
        self.over = [p.edge_len("top") - self.w for p in self.made] if self.kind in ("welt", "lip") else []
        self.hung = min(0.0, self.bag_room()) if self.bag() is not None else 0.0

    def bag_room(self):
        """How far inside the piece as it is now the bag behind an opening ends (mm; negative: it hangs out of it)."""
        return float(depths(np.asarray(self.pc.seam, float), self._covers(self.now())[1]).min())

    def turns(self):
        """Can it be turned? Not a pocket in the hem, nor a row of snaps: they are round."""
        return self.kind != "front" and (self.kind not in ("row", "eyelet") or bool(self.g["holes"]))

    def limit(self, w, h, rot):
        (w0, w1), (h0, h1) = LIMITS[self.kind]
        return min(w1, max(w0, w)), min(h1, max(h0, h)) if h else 0.0, 0.0 if self.kind == "front" else _exact(rot, self.kind in ("row", "eyelet"))

    def _covers(self, s):
        """What it covers like that: (what shows, the bag behind an opening)."""
        if self.kind == "front":
            go = self.there(s["w"], s["h"], 0.0, self.at, _hem(self.pc))
            q = self.lines0[0]
            top = q[:-1][(q[:-1, 1] < self.hem(q[:-1, 0]) - 1.0)]
            return parts._dense([go(p) for p in top] + [go((q[:, 0].max(), float(self.hem(q[:, 0].max())) - 6.0 * self.h / s["h"]))]), np.zeros((0, 2))
        go = self.there(s["w"], s["h"], s["rot"], s["at"])
        shows = [parts._dense([go(p) for p in q]) for q in self.lines0]
        if self.kind == "lip":                                # (the welt itself stands above its line)
            up = parts.put(s, s["at"], [[-s["w"] / 2, -LIP], [s["w"] / 2, -LIP]])
            shows.append(parts._dense(up))
        bag = self.bag()
        if bag is None:
            return np.vstack(shows), np.zeros((0, 2))
        w = self.over[-1] + s["w"]
        return np.vstack(shows), parts._dense(parts.put(s, s["at"], [[-w / 2, 0.0], [-w / 2, s["h"]], [w / 2, s["h"]], [w / 2, 0.0]]))

    def judge(self):
        """The function that says why this could not be like `new` (now(), with another place, size or turn), or None. One that was
        drafted close to an edge, or the bag of one, need not be further from it than it is."""
        if self.kind in ("row", "eyelet"):
            return lambda new: None
        g = parts.Ground(self.pc, (self.name,) + ((self.flap["name"],) if self.flap else ()))

        def lies(s, covers, q):
            u, v = parts.axes(s)
            local = lambda p: np.c_[(p - s["at"]) @ u, (p - s["at"]) @ v]
            box, q = local(np.vstack(covers)), local(q)
            return bool(((q > box.min(0) - parts.GAP) & (q < box.max(0) + parts.GAP)).all(1).any())
        old = self.now()
        was = self._covers(old)
        near = [min(CLEAR, g.inside(q) - 0.05) if len(q) else 0.0 for q in was]
        others = [(what, q) for what, q in g.others if not lies(old, was, q)]

        def why(new):
            new = dict(new, at=np.asarray(new["at"], float))
            covers = self._covers(new)
            for q, least in zip(covers, near):
                c = g.inside(q) if len(q) else least
                if c < least:
                    return "it would cross the stitching line" if c < 0 else "it would be %.0f mm from the stitching line (%.0f at least)" % (c, PLACE_CLEAR)
            if g.x0 is not None and self.kind != "front" and np.vstack(covers)[:, 0].min() < g.x0 + PLACE_CLEAR / 2:
                return "it runs over the fold"
            return next(("it would lie over %s" % what for what, q in others if lies(new, covers, q)), None)
        return why

    def why_not(self, new):
        return self.judge()(new)

    def place(self, new, reach=40.0):
        """(new, None), moved to the nearest place within reach mm where it fits; or (new, why not)."""
        judge = self.judge()
        why = judge(new)
        for s in parts._rings(reach)[1:] if why and self.kind != "front" else ():
            if judge(dict(new, at=np.asarray(new["at"], float) + s)) is None:
                return dict(new, at=np.asarray(new["at"], float) + s), None
        return new, why

    def edit(self, e, new):
        """The edit e of this mark, changed so that the pocket or row is as `new` says (now(), with other numbers)."""
        w, h, rot = self.limit(new["w"], new.get("h", 0.0), new["rot"] if self.turns() else self.rot)
        out = {k: v for k, v in e.items() if k not in ("w", "h", "rot")}
        if abs(w - self.w) >= 0.25:
            out["w"] = round(w, 1)
        if self.h and abs(h - self.h) >= 0.25:
            out["h"] = round(h, 1)
        turn = _exact(rot - self.rot, self.kind in ("row", "eyelet"), 2)
        if abs(turn) >= 0.05:
            out["rot"] = turn
        if self.kind not in ("row", "eyelet", "front"):
            far = np.asarray(new["at"], float) - np.asarray(self.now()["at"], float)
            if np.hypot(*far) >= 0.05:
                out["d"] = [round(float(v), 1) for v in np.asarray(new["at"], float) - self.at]
        return out

    # ---- done to the draft
    def do(self, e):
        """The size and turn of edit e, on the garment as drafted. -> what was done, in words."""
        w, h, rot = self.limit(e.get("w", self.w), e.get("h", self.h), self.rot + e.get("rot", 0.0))
        if self.kind in ("row", "eyelet"):
            return self._buttons(w, rot)
        turn = _exact(rot - self.rot)
        go, pc = self.there(w, h, rot, self.at), self.pc
        v = parts.axes({"rot": rot})[1]
        for g in [self.g] + ([self.flap] if self.flap else []):
            for i in g["lines"]:
                q, st = pc.lines[i]
                pc.lines[i] = ([P(*go(p)) for p in q], st)
            for i in g["texts"]:
                p, t, size, r = pc.texts[i]
                pc.texts[i] = (P(*go(p)), _number(t, self.w, w) if self.kind in ("welt", "lip") else t, size, parts.reading(r - turn))
            if turn:
                g["v"] = v
        dw, dh = w - self.w, h - self.h
        if self.kind == "front":
            for p in self.made:
                p.transform(lambda q: P(*go(q)))
                p.sized = True
        elif self.kind == "patch":
            self._patch(w, h, dw, dh)
        else:
            self._opening(dw, dh, w)
        said = [] if abs(dw) < 0.25 and abs(dh) < 0.25 else [("%.0f x %.0f mm (drafted %.0f x %.0f)" % (w, h, self.w, self.h)) if self.kind in ("patch", "front") else
                                                            "%.0f mm long (drafted %.0f), its bag %.0f deep" % (w, self.w, h)]
        if turn:
            said.append("turned %g degrees %s" % (round(abs(turn), 1), "right" if turn > 0 else "left"))
        return "%s on %s: %s" % (parts.named(self.name), pc.ref, ", ".join(said)) if said else None

    def _patch(self, w, h, dw, dh):
        fx, fy = self._maps(w, h)
        for p in self.made:
            y0 = next((float(q[0][1]) for q, st in p.lines if st == "fold"), 0.0)          # (above it: its hem)
            x0 = min(float(q[0]) for q in p.seam)
            _reshape(p, lambda x: x0 + fx(x - x0), lambda y: y if y <= y0 else y0 + fy(y - y0))
        self.pc.info = [i.replace("placement %.0f x %.0f" % (self.w, self.h), "placement %.0f x %.0f" % (w, h)) for i in self.pc.info]
        fl = self.flap_piece()
        if fl is not None:
            S = np.asarray(fl.seam, float)
            lo, hi = S.min(0), S.max(0)
            deep = hi[1] - lo[1]
            more = 0.0 if abs(dh) < 0.25 else min(FLAP_DEEP[1], max(FLAP_DEEP[0], deep * h / self.h)) - deep
            _reshape(fl, longer(S[:, 0], lo[0], hi[0], dw), longer(S[:, 1], lo[1], hi[1], more))

    def flap_piece(self):
        name = FLAPS.get(self.made[0].name) if self.made and self.flap else None
        return next((p for p in self.G.pieces if p.name == name), None)

    def _opening(self, dw, dh, w):
        bag = self.bag()
        for p in self.made:
            S = np.asarray(p.seam, float)
            lo, hi = S.min(0), S.max(0)
            deep = hi[1] - lo[1]
            _reshape(p, longer(S[:, 0], lo[0], hi[0], dw), longer(S[:, 1], lo[1], hi[1], 2 * dh if p is bag else 0.0))
            if p is bag:
                p.info = [_number(i, deep / 2, deep / 2 + dh) for i in p.info]
        for st in self.G.steps:
            st["body"] = [re.sub(r"\(finished %.0f x" % self.w, "(finished %.0f x" % w, b) for b in st["body"]]

    def _buttons(self, w, rot):
        """Other buttons: the same ones everywhere on the garment; their holes with them. The turn is this row's only."""
        more, turn = w - self.w, _exact(rot - self.rot, True)
        self.dia = w
        said = []
        for pc, g in self.set:
            mine = g is self.g
            spots = [np.asarray(pc.buttons[i][0], float) for i in g["buttons"]]
            if self.kind == "row":
                for i in g["buttons"]:
                    pc.buttons[i] = (pc.buttons[i][0], w / 2)
            a_ = math.radians(turn if mine else 0.0)
            R = np.array([[math.cos(a_), -math.sin(a_)], [math.sin(a_), math.cos(a_)]])
            for i in g["holes"]:
                a, b = (np.asarray(q, float) for q in pc.holes[i])
                mid = (a + b) / 2
                c = min(spots, key=lambda q: np.hypot(*(q - mid)), default=mid)
                if np.hypot(*(c - mid)) > 30.0:               # (a cuff: its button sits at the other end)
                    c = mid
                near, far = (a, b) if np.hypot(*(a - c)) <= np.hypot(*(b - c)) else (b, a)
                u = (far - near) / max(np.hypot(*(far - near)), 1e-9)
                if c is mid:
                    near = near - u * more / 2
                    far = far + u * more / 2
                else:
                    far = far + u * more
                q = c + R @ (near - c), c + R @ (far - c)
                pc.holes[i] = tuple(P(*p) for p in (q if near is a or np.hypot(*(a - c)) <= np.hypot(*(b - c)) else q[::-1]))
        if self.kind == "row" and abs(more) >= 0.25:
            _say_size(self.G, self.set, self.w, w)
            said.append("%g mm (drafted %g)" % (round(w, 1), round(self.w, 1)))
            for pc, g in self.set:
                room = min([_to_the_edge(pc, np.asarray(pc.buttons[i][0], float)) for i in g["buttons"]] or [99.0])
                if more > 0 and room < w / 2 + 2.0:
                    self.G.design_said = list(getattr(self.G, "design_said", ())) + ["Buttons of %g mm are too large for %s: %.0f mm at most there." % (
                        round(w, 1), pc.ref, max(LIMITS["row"][0][0], math.floor(2 * (room - 2.0))))]
        elif self.kind == "eyelet" and abs(more) >= 0.25:
            said.append("%g mm long" % round(w, 1))
        if turn and self.g["holes"]:
            how = _way(rot)
            _say_way(self.G, self.pc, how)
            said.append("buttonholes %s" % how if self.kind == "row" else how)
        what = "buttons" if self.kind == "row" else "eyelet"
        where = ", ".join(pc.ref for pc, _ in self.set) if len(self.set) > 1 and abs(more) >= 0.25 else self.pc.ref
        return "%s on %s: %s" % (what, where, ", ".join(said)) if said else None


def _to_the_edge(pc, q):
    """How far a button's middle is from the edge of the piece as worn: its stitching line, or the fold of a band that is part of it."""
    d = float(np.abs(depths(np.asarray(pc.seam, float), [q])[0]))
    on_fold = [np.asarray(r, float) for r in ((np.asarray(a, float), np.asarray(b, float)) for a, b in pc.fold)]
    for p, st in pc.lines:
        if st == "fold" and len(p) == 2:
            on_fold.append(np.asarray(p, float))
    for a, b in on_fold:
        ab = b - a
        t = float(np.clip((q - a) @ ab / max(ab @ ab, 1e-9), 0, 1))
        d = min(d, float(np.hypot(*(a + ab * t - q))))
    return d


# ------------------------------------------------------------------ buttons in words

def _sizes(text):
    """[(start, end, mm, the whole of it)] of the sizes in a line of the shopping list that are a button's."""
    head = text.split(" or ")[0] if "pocket flap" in text and " or " in text.split("pocket flap")[0] and ";" not in text else text
    return [(m.start(), m.end(), float(m.group(2) or m.group(1)), m) for m in re.finditer(r"(\d+)(?:-(\d+))? mm(?: \((\d+/\d+|\d+) in\))?", head)]


def _nominal(G, dia):
    """A button's size as the shopping list has it (a circle of 14 mm stands for a 15 mm button)."""
    known = [mm for n in G.notions if re.search("button|snap", n) for _, _, mm, _ in _sizes(n) if abs(mm - dia) <= 1.6]
    return min(known, key=lambda v: abs(v - dia), default=round(dia, 1))


def _inches(mm):
    n = max(1, int(round(mm / 25.4 * 16)))
    d = 16
    while n % 2 == 0 and d > 1:
        n, d = n // 2, d // 2
    return "%d" % n if d == 1 else "%d/%d" % (n, d) if n < d else "%d %d/%d" % (n // d, n % d, d)


def _say_size(G, rows, old, new):
    """The buttons' new size on the shopping list and in the steps, with the length of their holes."""
    out = []
    for n in G.notions:
        if re.search("button|snap", n):
            for a, b, mm, m in reversed(_sizes(n)):
                if abs(mm - old) <= 0.6:
                    n = n[:a] + "%g mm" % round(new, 1) + (" (%s in)" % _inches(new) if m.group(3) else "") + n[b:]
        out.append(n)
    G.notions = out
    holes = any(g["holes"] for _, g in rows)
    for st in G.steps:
        body = []
        for t in st["body"]:
            if holes:
                t = re.sub(r"(\d+) mm (?=(?:keyhole |horizontal |vertical )?buttonholes)|(?<=horizontal )(\d+) mm (?=buttonholes)",
                           lambda m: "%.0f mm " % (float(m.group(1) or m.group(2)) + new - old), t)
            body.append(re.sub(r"(\d+) mm (?=buttons)", lambda m: "%g mm " % round(new, 1) if abs(float(m.group(1)) - old) <= 0.6 else m.group(0), t))
        st["body"] = body


def _way(rot):
    """How a buttonhole lies, in words."""
    a = parts.angle(rot, True)
    return "level" if abs(a) < 5 else "upright" if abs(a) > 85 else "slanting %.0f degrees %s" % (abs(a), "down" if a > 0 else "up")


def _say_way(G, pc, how):
    """The first word for how the buttonholes of this piece lie, in its notes and in the step that works them."""
    word = {"level": "horizontal", "upright": "vertical"}.get(how, "slanting")

    def swap(t):
        t = re.sub(r" \(they start 3 mm past the CF toward the edge\)", "", t)
        return re.sub(r"\b([Hh]orizontal|[Vv]ertical)\b(?= (?:\d+ mm )?buttonhole|, on CF)", lambda m: word.capitalize() if m.group(1)[0].isupper() else word, t, count=1)
    pc.info = [swap(i) if "buttonhole" in i else i for i in pc.info]
    for st in G.steps:
        if "utton" in st["title"] and any("where marked" in t or "on the CF" in t for t in st["body"]):
            st["body"] = [swap(t) if "buttonhole" in t and "DRAWSTRING" not in t else t for t in st["body"]]


# ------------------------------------------------------------------ all of a garment's

def _in_the_hem(pc):
    """The kangaroo pocket's mark: its placement ends on the fold and in the hem, so it is no mark for design.marks()."""
    i = next((i for i, (q, st) in enumerate(pc.lines) if st == "place" and len(q) > 5), None)
    t = next((t for t, w in enumerate(pc.texts) if str(w[1]) == "KANGAROO POCKET"), None)
    if i is None or t is None or not pc.fold:
        return None
    return {"name": "KANGAROO POCKET", "kind": "place", "lines": [i], "texts": [t], "buttons": [], "holes": [], "fixed": True}


def name(G):
    """Every piece's marks under the names they keep (pc.marks), and what is known of each: G.own = {(piece, mark): Own}.
    On the garment as drafted, with the parts of the design on it (parts.add)."""
    out, by = {}, {p.name: p for p in G.pieces}
    for pc in G.pieces:
        pc.marks = design.marks(pc)
        if "KANGAROO POCKET" in by and pc.name == "FRONT" and not any(g["name"] == "KANGAROO POCKET" for g in pc.marks):
            extra = _in_the_hem(pc)
            pc.marks = pc.marks + ([extra] if extra else [])
        gs = [g for g in pc.marks if "part" not in g]
        two = lambda g: [pc.lines[i] for i in g["lines"]] if all(len(pc.lines[i][0]) == 2 and pc.lines[i][1] == "pocket" for i in g["lines"]) else []
        for g in gs:
            kind = None
            if g["kind"] == "buttons":
                kind = "row" if g["buttons"] else "eyelet"
            elif g.get("fixed"):
                kind = "front"
            elif g["name"] in MADE and pc.lines[g["lines"][0]][1] == "place" and len(pc.lines[g["lines"][0]][0]) > 3:
                kind = "patch"
            elif (pc.name, g["name"]) in OPENINGS and two(g):
                kind = "welt" if len(g["lines"]) == 2 else "lip"
            if kind and (kind in ("row", "eyelet") or any(n in by for n in (MADE.get(g["name"], ()) if kind in ("patch", "front") else OPENINGS[(pc.name, g["name"])]))):
                out[(pc.name, g["name"])] = Own(G, pc, g, kind)
        lone = [g for g in gs if (pc.name, g["name"]) not in out and len(two(g)) == 1]
        for o in [o for o in out.values() if o.pc is pc and o.kind == "patch"]:
            u, v = parts.axes({"rot": o.rot})
            for g in lone:
                q = np.asarray(two(g)[0][0], float) - o.at
                x, y = q @ u, q @ v
                if np.ptp(y) < 1.0 and -45.0 < y.mean() < -5.0 and abs(x.mean()) < 4.0 and -2.0 < np.ptp(x) - o.w < 25.0:
                    o.flap = g
    rows = [o for o in out.values() if o.kind == "row"]
    size = {id(o): o.pc.buttons[o.g["buttons"][0]][1] for o in rows}
    for o in rows:
        o.set = [(o.pc, o.g)] + [(q.pc, q.g) for q in rows if q is not o and abs(size[id(q)] - size[id(o)]) < 0.3]
    for o in out.values():
        o.keep()
    G.own = out
    G.flap_of = {(o.pc.name, o.flap["name"]): o.name for o in out.values() if o.flap}
    return out


def apply(G, edits):
    """The sizes and turns in a design's edits, on the garment as drafted. -> what was done, in words."""
    said = []
    for e in edits:
        o = G.own.get((e["piece"], e["mark"])) if has_shape(e) and not e.get("end") else None
        if o is not None:
            said.append(o.do(e))
    return [s for s in said if s]


def follow_opening(G):
    """The pieces behind a slant or scoop pocket show where the front's edge lies on them, and where on their side seam it ends (P): the
    edge as it is on the front now. -> notes, when the side piece does not reach far enough under it any more."""
    by = {p.name: p for p in G.pieces}
    fr, out = by.get("FRONT"), []
    if fr is None or "pocket opening" not in fr.edges or not getattr(fr, "edited", False):
        return out
    run = [np.asarray(q, float) for q in fr.edge_runs("pocket opening")[0]]
    low = max(run[0], run[-1], key=lambda q: q[1])
    for name in ("POCKET SIDE PIECE", "POCKET BAG UNDER"):
        pc = by.get(name)
        if pc is None or "side" not in pc.edges:
            continue
        side = pc.edge_runs("side")[0]
        d, at = min(((float(np.hypot(*(q - low))), q) for q in (_nearest(low, a, b) for a, b in zip(side, side[1:]))), key=lambda t: t[0])
        k = next((k for k, q in enumerate(pc.notches) if q[1] == "P"), None)
        i = next((i for i, (q, st) in enumerate(pc.lines) if st in ("pocket", "ref") and len(q) >= 2 and "opening" not in st), None)
        far = "The pocket's edge on %s now ends less than 20 mm from the end of %s behind it, or beyond it: the pocket's side piece no longer reaches far " \
              "enough under it." % (fr.ref, pc.ref)
        if d > 30.0 and name == "POCKET SIDE PIECE":
            out.append(far)
        if k is None or i is None or d > 30.0:
            continue
        pc.notches[k] = (P(*at),) + tuple(pc.notches[k][1:])
        pc.lines[i] = ([P(*q) for q in run], pc.lines[i][1])
        if name == "POCKET SIDE PIECE":
            under = [float(np.hypot(*(_nearest(p, a, b) - p))) for e in ("inner", "bottom") for r in pc.edge_runs(e) for a, b in zip(r, r[1:]) for p in run]
            if under and (min(under) < 20.0 or low[1] > max(q[1] for q in side)):
                out.append(far)
    return out


def _nearest(p, a, b):
    """The point of the line from a to b nearest to p."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    u = b - a
    return a + u * float(np.clip((p - a) @ u / max(u @ u, 1e-12), 0.0, 1.0))


def follow_pieces(G):
    """A patch pocket whose own piece was reshaped is drawn on the garment as that piece is now, and a flap's line as long as its flap."""
    by = {p.name: p for p in G.pieces}
    todo = [(o.pc, o.g["lines"][0], o.now(), o.made[0], (o.flap["lines"][0], o.flap_piece()) if o.flap else None) for o in G.own.values() if o.kind == "patch" and o.made]
    for pc in G.pieces:
        for g in getattr(pc, "part_marks", ()):
            if g["part"]["part"] == "patch" and not g["centred"] and g["name"] in by:
                s = dict(g["part"], at=parts.shown(pc, g["name"]))
                todo.append((pc, g["lines"][0], s, by[g["name"]], (g["lines"][1], by.get("POCKET FLAP " + g["name"].rsplit(" ", 1)[-1])) if len(g["lines"]) > 1 else None))
    for pc, i, s, p, flap in todo:
        if getattr(p, "edited", False):
            y0 = next((float(np.mean([q[1] for q in l])) for l, st in p.lines if st == "fold"), 0.0)
            S = np.asarray(p.seam, float)
            below = S[:, 1] >= y0 - 0.05
            if below.all() or not below.any():
                continue
            k = next(k for k in range(len(S)) if below[k] and not below[k - 1])        # round from where it comes down over the fold line
            R = np.roll(S, -k, axis=0)
            n = int(np.argmin(np.roll(below, -k)))
            cut = lambda a, b: a + (b - a) * ((y0 - a[1]) / (b[1] - a[1])) if abs(b[1] - a[1]) > 1e-9 else a
            ring = np.vstack([[cut(R[-1], R[0])], R[:n], [cut(R[n - 1], R[n])]])
            ring = ring[np.r_[True, np.hypot(*np.diff(ring, axis=0).T) > 0.05]]
            if ring[0][0] > ring[-1][0]:                                               # (from the left end of the top edge to the right one, then round)
                ring = np.vstack([ring[-1:], ring[:-1]])
            else:
                ring = np.vstack([ring[:1], ring[:0:-1]])
            x0 = (ring[0][0] + ring[1][0]) / 2
            q = parts.put(s, s["at"], ring - [x0, y0])
            pc.lines[i] = ([P(*v) for v in q] + [P(*q[0])], pc.lines[i][1])
        if flap is not None and flap[1] is not None and getattr(flap[1], "edited", False):
            q, u = np.asarray(pc.lines[flap[0]][0], float), parts.axes(s)[0]
            half = flap[1].edge_len("top") / 2
            pc.lines[flap[0]] = ([P(*(q.mean(0) - u * half)), P(*(q.mean(0) + u * half))], pc.lines[flap[0]][1])


BAG_SHORT = 12.0                                              # mm a front pocket's bag ends before the centre front seam: 10 of them are its allowance


def trim_bags(G):
    """The front pockets' bags end before the centre front, also when the front was taken in there by hand: else the zip's seam catches them. Both bags
    alike, so they still fit together. Returns those that were cut narrower."""
    by = {p.name: p for p in G.pieces}
    fr, done = by.get("FRONT"), []
    if fr is None or not getattr(fr, "edited", False) or not fr.edge_runs("cf"):
        return done
    mouth = max((float(q[0]) for r in fr.edge_runs("pocket opening") for q in r), default=-1e9)
    x = max(min(float(q[0]) for r in fr.edge_runs("cf") for q in r) - BAG_SHORT, mouth + 40.0)
    for pc in (by.get("POCKET BAG UNDER"), by.get("POCKET BAG FACING")):
        if pc is not None and max(q[0] for q in pc.seam) > x + 0.05:
            pc.seam = [P(min(float(q[0]), x), float(q[1])) for q in pc.seam]
            pc.refresh()
            done.append(pc)
    return done


def bags_out(G):
    """In words, the pockets whose bag hangs out of its piece since the piece was reshaped (a hem pulled up)."""
    out = []
    for o in G.own.values():
        if o.bag() is not None and getattr(o.pc, "edited", False):
            far = -o.bag_room()
            if far > max(-o.hung, 0.0) + 2.0:
                out.append("The bag behind the %s on %s now hangs %.0f mm out of the piece: pull its lower end up, or move the pocket." % (parts.named(o.name), o.pc.ref, far))
    return out


def check(G):
    """The seam checks of the pockets that were changed: the placement is as long round as its piece, a flap as its line, a
    welt as its mouth."""
    for o in G.own.values():
        if not any(getattr(p, "sized", False) or getattr(p, "edited", False) for p in o.made):
            continue
        what = parts.named(o.name)
        if o.kind == "patch":
            p = o.made[0]
            y0 = next((float(np.mean([q[1] for q in l])) for l, st in p.lines if st == "fold"), 0.0)
            S = np.asarray(p.seam, float)
            low = S[S[:, 1] >= y0 - 0.05]
            s = o.now()
            G.check("%s: its piece as wide as its place" % what, float(np.ptp(low[:, 0])), float(np.ptp((o._line(0) - s["at"]) @ parts.axes(s)[0])), 1.0)
            G.check("%s: its piece as deep as its place" % what, float(low[:, 1].max() - y0), s["h"], 1.0)
            fl = o.flap_piece()
            if fl is not None:
                G.check("%s: flap = its line" % what, fl.edge_len("top"), plen(o._line(0, o.flap)), 1.0)
        elif o.kind in ("welt", "lip"):
            G.check("%s: welt - mouth" % what, o.made[0].edge_len("top") - o.now()["w"], o.over[0], 0.6)


# ------------------------------------------------------------------ selftest

MODELS = next((d for d in (os.path.join(HERE, "models"), os.path.join(HERE, "..", "models")) if os.path.isdir(d)), HERE)


def _all_on(garment):
    """[(options)] of a garment with every pocket it can have, closed in each way it can be."""
    opts = {k: True for k, _, kind, _, _ in design.OPTIONS.get(garment, []) if kind == "bool"}
    ways = next(([v for v, _ in x[4]] for x in design.OPTIONS.get(garment, []) if x[0] == "closure"), [None])
    return [dict(opts, **({"closure": w} if w else {})) for w in ways]


def _garment_test(garment):
    """Every pocket and row of one garment made smaller, larger and turned: (how many, what is wrong, their kinds)."""
    import preview
    import trim3d
    import wardrobe as W
    from womens import WOMENS
    raw, m = W.load_measurements(os.path.join(MODELS, "womens_sample.json" if garment in WOMENS else "mens_sample.json"))
    raw.pop("design", None)
    n, off, kinds = 0, [], set()
    flat = lambda V: [(k, np.round(np.asarray(q, float), 1).tolist()) for side in ("front", "back") for k, q, _ in V[side]]
    for opts in _all_on(garment):
        build = lambda edits: W.build_garment(garment, dict(raw, design={garment: {"options": opts, "edits": edits}}), m)
        G0 = build([])
        drawn0 = flat(preview.views(G0))
        for (pc, mark), o in G0.own.items():
            kinds.add(o.kind)
            for a, b, turn in ((0.82, 0.8, 0.0), (1.07, 1.06, 0.0), (1.0, 1.0, 9.0), (0.7, 0.75, -14.0)):
                e = {"piece": pc, "mark": mark, "d": [0.0, 0.0]}
                if a != 1.0:
                    e.update({"w": round(o.w * a, 1)}, **({"h": round(o.h * b, 1)} if o.h else {}))
                if turn and o.turns():
                    e["rot"] = turn
                if not has_shape(e):
                    continue
                cfg = {}
                design.store(cfg, garment, opts, [e])         # (saved, and opened again)
                G = build(design.for_garment(cfg, garment)["edits"])
                n += 1
                s, (w, h, rot) = G.own[(pc, mark)].now(), o.limit(e.get("w", o.w), e.get("h", o.h), o.rot + e.get("rot", 0.0))
                bad = []
                if max(abs(s["w"] - w), abs(s.get("h", 0.0) - h), abs(parts.angle(s["rot"] - rot, o.kind in ("row", "eyelet")))) > 0.3:
                    bad.append("is %.1f x %.1f at %.1f, not %.1f x %.1f at %.1f" % (s["w"], s.get("h", 0.0), s["rot"], w, h, rot))
                bad += ["check fails: %s" % c[0] for c in G.checks if not ((c[1] >= c[2]) if c[3] is None else abs(c[1] - c[2]) <= c[3])]
                # what else must have changed with it: the pieces, the words, the body's picture and the sketch
                if abs(w - o.w) > 0.3 and o.kind in ("patch", "welt", "lip", "front"):
                    P0, P1 = ({p.name: np.ptp(np.asarray(p.seam, float), axis=0) for p in g.pieces} for g in (G0, G))
                    k = 0.5 if o.kind == "front" else 1.0     # (cut on the fold: half of it)
                    if any(abs(P1[p.name][0] - P0[p.name][0] - k * (w - o.w)) > 1.0 for p in o.made):
                        bad.append("its pieces are not as much wider")
                    said = lambda g, v: any("%s %.0f" % (mark, v) in str(t[1]) for p in g.pieces for t in p.texts)
                    if said(G0, o.w) and not said(G, w):
                        bad.append("the words on it still give the old length")
                if o.kind == "row" and abs(w - o.w) > 0.3 and not any(re.search(r"(?<![\d.])%g mm" % round(w, 1), t) for t in G.notions):
                    bad.append("the shopping list has other buttons (%s)" % [t for t in G.notions if "utton" in t or "nap" in t])
                seen = [t for t in trim3d.shapes(G) if t.piece == pc and t.mark == mark]
                if o.kind in ("patch", "welt"):
                    u, v = parts.axes({"rot": rot})
                    q = next((t.pts for t in seen if t.kind == o.kind), None)
                    if q is None or (pc != "POCKET SIDE PIECE" and abs(np.ptp(q @ u) - w) > 1.5) or (o.kind == "patch" and pc != "POCKET SIDE PIECE" and abs(np.ptp(q @ v) - h) > 1.5):
                        bad.append("the body shows it %s" % ("not at all" if q is None else "%.0f x %.0f" % (np.ptp(q @ u), np.ptp(q @ v))))
                    if flat(preview.views(G)) == drawn0:
                        bad.append("the sketch is as before")
                elif o.kind == "row" and pc != "STORM FLAP" and (not seen or any(abs(t.r - w / 2) > 0.8 for t in seen if t.kind == "button")):
                    bad.append("the body's buttons are not that size (%s)" % sorted({t.r for t in seen}))
                off += ["%s %s on %s %s: %s" % (garment, mark, pc, {k: e[k] for k in ("w", "h", "rot") if k in e}, b_) for b_ in bad]
    return n, off, kinds


def selftest():
    from concurrent.futures import ProcessPoolExecutor
    import wardrobe as W
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    f = longer([0, 0, 25, 125, 150, 150], 0.0, 150.0, 40.0)
    check(np.allclose(f(np.array([0, 25, 75, 125, 150])), [0, 25, 95, 165, 190]), "40 mm longer: the rounded corners at its ends keep their shape, the middle gives")
    check(_number("fold at the middle: 200 deep", 200, 165) == "fold at the middle: 165 deep" and _number("1200 or 200.5", 200, 165) == "1200 or 200.5",
          "a number in the words is changed where it stands alone")
    check(_inches(11) == "7/16" and _inches(25.4) == "1" and _inches(31) == "1 1/4", "sizes in inches: 11 mm %s, 31 mm %s" % (_inches(11), _inches(31)))
    raw, m = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
    raw.pop("design", None)
    build = lambda g, options, *edits: W.build_garment(g, dict(raw, design={g: {"options": options, "edits": list(edits)}}), m)
    by = lambda G: {p.name: p for p in G.pieces}
    J0 = build("jacket", {"flaps": True})
    J = build("jacket", {"flaps": True}, {"piece": "FRONT", "mark": "PATCH POCKET", "d": [0, 0], "w": 180, "h": 200, "rot": 6})
    a, b = by(J0)["LOWER POCKET"], by(J)["LOWER POCKET"]
    top = lambda p: float(min(q[1] for q in p.seam))
    check(top(a) == top(b) and a.sa == b.sa and abs(by(J)["POCKET FLAP"].edge_len("top") - by(J0)["POCKET FLAP"].edge_len("top") + 30) < 0.6
          and by(J)["FRONT"].cutline is not None and [p.name for p in J.pieces] == [p.name for p in J0.pieces],
          "the jacket's lower pocket 30 mm narrower: its hem and seam allowances as they were, its flap as much narrower")
    check(any("180 x 200" in t and "turned 6 degrees right" in t for t in J.design_info), "said in words: %s" % J.design_info[:1])
    # the front pockets' bags stay out of the zip's seam, on a narrow waist and when the front is taken in there by hand
    ends = []
    for who in ("mens_sample.json", "womens_sample.json", "measurements.json"):
        for g in ("jeans", "pants", "shorts"):
            r_, m_ = W.load_measurements(os.path.join(MODELS, who))
            for d in (0.0, -15.0):
                G0 = W.build_garment(g, dict(r_, design={}), m_)
                run = np.asarray(max(by(G0)["FRONT"].edge_runs("cf"), key=len), float)
                at = [float(v) for v in run.mean(0)]
                G = W.build_garment(g, dict(r_, design={g: {"options": {}, "edits": [{"piece": "FRONT", "at": at, "d": [d, 0.0], "r": 150.0, "grab": "edge"}] if d else []}}), m_)
                B = by(G)
                x = min(q[0] for e in B["FRONT"].edge_runs("cf") for q in e)
                cut = [x - max(q[0] for q in B[n].cutline) for n in ("POCKET BAG UNDER", "POCKET BAG FACING")]
                ends.append((min(cut), abs(B["POCKET BAG UNDER"].edge_len("bottom") - B["POCKET BAG FACING"].edge_len("bottom"))))
    check(min(e for e, _ in ends) > 1.5 and max(b for _, b in ends) < 0.05, "the front pockets' bags end before the zip's seam, allowance and all, as drafted and with the front taken in "
          "15 mm there (at least %.1f mm); both bags still fit together" % min(e for e, _ in ends))
    # an angle does not drift while the size is changed again and again
    G = build("pants", {})
    e, r0 = {"piece": "BACK", "mark": "WELT POCKET", "d": [0.0, 0.0]}, G.own[("BACK", "WELT POCKET")].now()["rot"]
    for w in (131, 150, 122, 160, 137, 144, 128, 151):
        o = G.own[("BACK", "WELT POCKET")]
        e = o.edit(e, dict(o.now(), w=float(w)))
        G = build("pants", {}, e)
    r1 = G.own[("BACK", "WELT POCKET")].now()["rot"]
    check(abs(r1 - r0) < 0.02 and "rot" not in e, "the trousers' welt pocket pulled to eight lengths one after another still slants by %.2f degrees (drafted %.2f)" % (r1, r0))
    e = G.own[("BACK", "WELT POCKET")].edit(e, parts.turned(G.own[("BACK", "WELT POCKET")].now(), 0.0, G.own[("BACK", "WELT POCKET")].now()["at"]))
    check(abs(build("pants", {}, e).own[("BACK", "WELT POCKET")].now()["rot"]) < 0.01, "turned to 0 it is level")
    # the bags behind openings end inside their garment, and a hem pulled up past one is said
    hang = []
    for g in ("pants", "shorts", "jeans", "summer_jacket"):
        for name in ("mens_sample", "womens_sample", "measurements"):
            r_, m_ = W.load_measurements(os.path.join(MODELS, name + ".json"))
            r_.pop("design", None)
            G = W.build_garment(g, r_, m_)
            hang += [(g, name, round(o.bag_room())) for o in G.own.values() if o.bag() is not None and o.bag_room() < 20]
    check(not hang, "no pocket bag hangs out of its garment on three bodies %s" % hang)
    fr = by(build("summer_jacket", {}))["FRONT"]
    run = fr.edge_runs("hem")[0]
    mid = (np.asarray(run[0], float) + run[-1]) / 2
    S = build("summer_jacket", {}, {"piece": "FRONT", "at": mid.tolist(), "d": [0, -80], "r": 120, "move": "fit", "grab": "edge"})
    check(any("bag behind the welt pocket" in n for n in S.design_notes), "a hem pulled up past one: %s" % [n for n in S.design_notes if "bag" in n][:1])
    # every pocket and row of buttons of every garment
    with ProcessPoolExecutor(max_workers=min(4, os.cpu_count() or 1)) as pool:
        got = list(pool.map(_garment_test, W.BUILDERS))
    off = [t for _, bad, _ in got for t in bad]
    for t in off[:12]:
        print("      " + t)
    kinds = set().union(*(k for _, _, k in got))
    check(not off and kinds == set(LIMITS), "smaller, larger and turned, saved and opened again: %d changes to the pockets and buttons of %d garments (%s): pieces, words, "
          "body and sketch go along" % (sum(n for n, _, _ in got), sum(n > 0 for n, _, _ in got), ", ".join(sorted(kinds))))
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
