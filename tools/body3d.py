#!/usr/bin/env python3
"""
body3d.py - a dress form built from the person's measurements (IMPROVEMENTS_3D.md, 3D-5).

A shape made of our own cross-sections, not a body model: a torso, two legs and two arms, each a
stack of superellipses whose tape length is the measured girth, blended together. What the tape
does not say (how deep a chest is for its girth, the thigh and the knee, where the back curves)
is an estimate, listed in `Form.estimated`.

World coordinates, mm: x across the body, y up from the floor, z to the front.

    form = Form(m)                 m: measurements in mm (wardrobe.load_measurements)
    form.distance(points)          signed distance to the skin (+ outside) and its direction
    form.mesh()                    vertices, triangles, normals for the 3D view
    form.tape("chest")             the girth measured on the finished shape

    python tools\\body3d.py --selftest
"""
import argparse
import copy
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

import fit

CELL = 8.0                      # mm, the distance grid
ARM_ANGLE = math.radians(35.0)  # from straight down
_T = np.linspace(0.0, 2 * math.pi, 721)


def _pchip(x, y, xq):
    """Monotone cubic interpolation (Fritsch and Carlson's limiter): no overshoot between
    stations, flat beyond the ends."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    m = np.zeros(len(x))
    for i in range(1, len(x) - 1):
        if d[i - 1] * d[i] > 0:
            w1, w2 = 2 * h[i] + h[i - 1], h[i] + 2 * h[i - 1]
            m[i] = (w1 + w2) / (w1 / d[i - 1] + w2 / d[i])
    q = np.clip(xq, x[0], x[-1])
    i = np.clip(np.searchsorted(x, q, side="right") - 1, 0, len(x) - 2)
    t = (q - x[i]) / h[i]
    return ((1 + 2 * t) * (1 - t) ** 2 * y[i] + t * (1 - t) ** 2 * h[i] * m[i]
            + t * t * (3 - 2 * t) * y[i + 1] + t * t * (t - 1) * h[i] * m[i + 1])


def _loop(a, d, n):
    """Points round a superellipse with half axes a, d."""
    c, s = np.cos(_T), np.sin(_T)
    return np.c_[a * np.sign(c) * np.abs(c) ** (2 / n), d * np.sign(s) * np.abs(s) ** (2 / n)]


def half_axes(girth, ratio, n):
    """Half width and half depth of the superellipse, width / depth = ratio, that a tape
    measures as girth."""
    L = np.hypot(*np.diff(_loop(ratio, 1.0, n), axis=0).T).sum()
    return girth * ratio / L, girth / L


def _hull_length(P):
    """Perimeter of the convex hull: a tape bridges hollows."""
    P = P[np.lexsort((P[:, 1], P[:, 0]))]

    def half(pts):
        out = []
        for p in pts:
            while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) <= \
                    (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]):
                out.pop()
            out.append(p)
        return out
    H = np.array(half(P)[:-1] + half(P[::-1])[:-1])
    return float(np.hypot(*(H - np.roll(H, -1, axis=0)).T).sum())


def _smooth_min(a, b, k):
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    return np.minimum(a, b) - h * h * k * 0.25


class Tube:
    """Superellipse sections along an axis: stations (t, half width, half depth, middle x,
    middle z), n the superellipse's exponent."""

    def __init__(self, stations, n):
        self.s, self.n = np.array(sorted(stations), float), n

    def at(self, t):
        return [_pchip(self.s[:, 0], self.s[:, k], np.asarray(t, float)) for k in range(1, 5)]


class Form:
    def __init__(self, m):
        self.m = m = {k: float(v) for k, v in m.items() if isinstance(v, (int, float))}
        if not any(m.get(k) for k in ("chest", "bust", "waist_body", "seat")):
            raise ValueError("the dress form needs at least the chest, the waist or the hips")
        self.m, guessed = fit.complete(m)                 # what was not measured: worked out from the others
        m = self.m
        self.notes, self.estimated = [], ([fit.LABEL[k].lower() for k in guessed]) + ["how deep the body is for its girth", "the curve of the back",
                                          "height of the nape", "knee, calf and ankle" if m.get("thigh") else "thigh, knee, calf and ankle", "elbow"]
        H = m["height"]
        self.H, k = H, H / 1750.0
        self.nape = 0.865 * H
        self.hps = self.nape + 20.0                       # the drafts' y = 0
        self.shoulder = self.hps - 55.0
        self.waist = self.nape - 0.985 * m["nape_waist"]
        self.crotch = m["inseam"]
        self.seat = self.crotch + 0.045 * H
        self.trouser_waist = self.crotch + m["rise"] - 30.0
        chest = max(m["chest"], m.get("bust", 0.0))
        self.chest = min(self.hps - (m["chest"] / 8 + 125.0) - 10.0, self.shoulder - 150.0)
        if m.get("apex_depth") and m.get("bust"):           # the bust where the tape from the shoulder finds it
            for _ in range(20):
                off = self._shoulder_to_bust(self._torso(k, chest)) - m["apex_depth"]
                was, self.chest = self.chest, float(np.clip(self.chest + 0.7 * off, self.hps - 420.0, self.shoulder - 90.0))
                if abs(self.chest - was) < 0.5:
                    break
        self.girths = {"chest": chest, "waist": m["waist_body"], "seat": m["seat"]}
        self.levels = {"chest": self.chest, "waist": self.waist, "seat": self.seat}

        self.torso = self._torso(k, chest)
        self.neck_top = self.hps + 85.0
        seat = self.torso.s[np.argmin(np.abs(self.torso.s[:, 0] - self.seat))]
        sh = m["shoulder"] / 2

        # ---- legs
        g = {"thigh": min(m["thigh"], 0.66 * m["seat"]) if m.get("thigh") else 0.58 * m["seat"], "knee": 0.365 * m["seat"], "calf": 0.36 * m["seat"], "ankle": 0.225 * m["seat"]}
        a, d = half_axes(g["thigh"], 0.92, 2.1)
        x0 = a + 4.0
        cz = seat[4] - 4 * k
        lg = [(self.crotch + 60, a * 0.98, d, x0, cz), (self.crotch - 25, a, d, x0, cz)]
        for name, y, x in (("knee", 0.275 * H, 0.98), ("calf", 0.195 * H, 0.98), ("ankle", 0.045 * H, 0.95)):
            a_, d_ = half_axes(g[name], 0.93, 2.0)
            lg.append((y, a_, d_, x0 * x, cz - (6 * k if name == "knee" else 22 * k)))
        self.leg = Tube(lg, 2.1)

        # ---- arms: along the arm from the shoulder joint
        L, w = m["sleeve"], m["wrist"]
        r = m["bicep"] / (2 * math.pi)
        self.joint = np.array([sh - 0.62 * r, self.shoulder - 0.92 * r, -26 * k])
        self.axis = np.array([math.sin(ARM_ANGLE), -math.cos(ARM_ANGLE), 0.0])
        self.out = np.array([math.cos(ARM_ANGLE), math.sin(ARM_ANGLE), 0.0])
        self.arm_len = L - 0.6 * r
        aw, dw = half_axes(w, 0.75, 2.0)
        am = [(0.0, 0.97 * r, 0.97 * r, 0, 0), (0.33 * L, r, r, 0, 0), (0.56 * L, 0.80 * r, 0.80 * r, 0, 0),
              (0.68 * L, 0.80 * r, 0.80 * r, 0, 0), (self.arm_len, aw, dw, 0, 0), (self.arm_len + 70, aw * 1.05, dw * 1.35, 0, 0),
              (self.arm_len + 150, aw * 0.6, dw * 0.8, 0, 0)]
        self.arm = Tube(am, 2.0)
        self.drawn = None                                 # its surface, kept by who draws it (live.Draper.body)
        self._grid()

    def _shoulder_to_bust(self, torso):
        """Down the front of the body from the high shoulder point to the bust point, as a tape goes (mm)."""
        m = self.m
        h = np.linspace(self.hps, self.chest, 60)
        a, d, _, cz = (np.asarray(v, float) for v in torso.at(h))
        x = np.interp(h, [self.chest, self.hps], [m.get("apex_span", m["bust"] / 5.4) / 2, float(a[0]) - 7.0])
        z = cz + d * np.maximum(0.0, 1 - np.minimum(1.0, x / a) ** torso.n) ** (1 / torso.n)
        return float(np.sqrt(np.diff(h) ** 2 + np.diff(x) ** 2 + np.diff(z) ** 2).sum())

    def neck_tape(self, pit=70.0):
        """A tape round the base of the neck: from the nape over the shoulder points down to the pit of the neck (pit:
        how far that is below them), mm."""
        w = float(self.neck.at(self.hps)[0])
        u = np.linspace(-math.pi / 2, math.pi / 2, 121)        # nape, shoulder point, pit
        s, x = np.sin(u), w * np.cos(u) * 0.995
        h = self.hps - np.where(s < 0, self.hps - self.nape, pit) * s ** 2
        a, d, _, cz = (np.asarray(v, float) for v in self.neck.at(h))
        z = cz + np.sign(s) * d * np.maximum(0.0, 1 - np.minimum(1.0, x / a) ** self.neck.n) ** (1 / self.neck.n)
        return 2 * float(np.linalg.norm(np.diff(np.c_[x, h, z], axis=0), axis=1).sum())

    def _torso(self, k, chest):
        """The trunk as a tube, from the crotch to the neck."""
        m = self.m
        # (level, girth, width / depth, how far the back is behind the middle)
        big = max(0.0, m["waist_body"] / chest - 0.85)     # a belly makes the waist deeper
        rows = [(self.seat, m["seat"], 1.36, 122 * k), (self.waist, m["waist_body"], max(1.05, 1.36 - 0.8 * big), 88 * k),
                (self.chest, chest, 1.24 if m.get("bust") and m.get("cup") else 1.32, 112 * k)]
        st = []
        for y, g, r, back in rows:
            a, d = half_axes(g, r, 2.3)
            st.append((y, a, d, 0.0, d - back))
        seat, chest_ = st[0], st[2]
        st.append((self.crotch - 40.0, seat[1] * 0.96, seat[2] * 0.80, 0.0, seat[4] - 0.10 * seat[2]))
        # the tape goes round the base of the neck at a slant, high behind and low in front: level it is shorter
        neck_a, neck_d = half_axes(0.94 * m["neck"], 0.98, 2.0)
        sh = m["shoulder"] / 2
        st += [(self.shoulder - 60, max(sh - 32, chest_[1] * 0.92), chest_[2] * 0.80, 0.0, chest_[4] - 10 * k),
               (self.shoulder - 8, sh - 22, 60 * k, 0.0, -30 * k),
               (self.shoulder + 22, 0.5 * (sh + neck_a), 36 * k, 0.0, -20 * k), (self.hps - 3, neck_a + 7, 16 * k, 0.0, -8 * k)]
        # the neck stands on that slope and leans forward: the nape is about 45 mm behind the shoulder points, the pit of
        # the neck about 55 before them
        self.neck = Tube([(self.hps - 95, neck_a * 0.92, neck_d * 0.90, 0.0, -2 * k), (self.hps - 20, neck_a, neck_d * 0.94, 0.0, 4 * k),
                          (self.hps + 30, neck_a, neck_d * 0.96, 0.0, 12 * k), (self.hps + 90, neck_a * 0.96, neck_d * 0.96, 0.0, 24 * k)], 2.0)
        return Tube(st, 2.3)

    # mm, how round the trunk ends between the legs. Its lowest point is where the inside leg was measured to, and with
    # this a tape from the navel through the crotch to the same height behind reads what it does on people: 622 mm for men
    # and 621 for women of 1020 mm round the seat (ANSUR II, NATICK/TR-15/007, measurements 16, 27, 28 and 90)
    TURN, TURN_W = 60.0, 15.0
    PART = 9.0                                           # mm from the middle to either thigh
    PRESS = 0.12                                         # a firm band takes a body in by this share at most
    PRESS_FADE = 55.0                                    # mm above and below it, until the body is as it was

    def crotch_tape(self, front, back, off=0.0):
        """A tape through the crotch, taut round the body in its middle plane: from `front` mm above the crotch in front to
        `back` mm above it behind (off: so far outside the skin), mm."""
        top = max(front, back)
        ys, zs = np.arange(-60.0, top + 2.0, 2.0), np.arange(-400.0, 401.0, 2.0)
        Y, Z = np.meshgrid(ys, zs, indexing="ij")
        d = self.distance(np.c_[np.zeros(Y.size), Y.ravel() + self.crotch, Z.ravel()])[0].reshape(Y.shape) - off
        rows = [(y, zs[r < 0].min(), zs[r < 0].max()) for y, r in zip(ys, d) if (r < 0).any()]
        low = rows[0]
        mid = (low[1] + low[2]) / 2
        total = 0.0
        for k, s, upto in ((2, 1.0, front), (1, -1.0, back)):
            line = []                                          # (outward, up), from the waist down to the middle: only its outer hull is touched
            for q in [(s * r[k], r[0]) for r in rows[::-1] if r[0] <= upto] + [(s * mid, low[0])]:
                while len(line) > 1 and ((line[-1][0] - line[-2][0]) * (q[1] - line[-2][1])
                                         - (line[-1][1] - line[-2][1]) * (q[0] - line[-2][0])) >= 0:
                    line.pop()
                line.append(q)
            total += float(np.hypot(*np.diff(np.array(line), axis=0).T).sum())
        return total

    def girth_at(self, h):
        """Round the torso at height h (without the arms), mm."""
        a, d = (float(v) for v in self.torso.at(float(h))[:2])
        return float(np.hypot(*np.diff(_loop(a, d, self.torso.n), axis=0).T).sum())

    def pressed(self, lo, hi, girth, rise=0.0):
        """This form where a firm band sits between heights lo and hi and takes it in to girth, as a waistband does:
        a trouser waist and a body waist can be measured at almost the same height. rise: how much higher the
        band is worn behind than in front; the tape was round there too, and the flesh leans as the band does.
        The form itself when it is no wider than the band."""
        depth = 2 * float(self.torso.at((lo + hi) / 2)[1])
        lean = rise / depth
        girth = girth - 2 * (math.hypot(depth, rise) - depth)
        h = np.arange(lo - self.PRESS_FADE, hi + self.PRESS_FADE + 1, 6.0)
        round_ = np.array([self.girth_at(y) for y in h])
        far = np.maximum(np.maximum(lo - h, h - hi), 0.0) / self.PRESS_FADE
        fade = 0.5 * (1 + np.cos(math.pi * np.minimum(far, 1.0)))
        take = np.clip(1 - girth / round_, 0.0, self.PRESS) * fade
        if take.max() < 0.004 and lean * (hi - lo) < 2.0:
            return self
        key = (round(lo), round(hi), round(girth), round(rise))
        if not hasattr(self, "_with_band"):
            self._with_band = {}
        if key not in self._with_band:
            a, d, cu, cv = (np.asarray(v, float) for v in self.torso.at(h))
            keep = [tuple(s) for s in self.torso.s if not h[0] - 3 <= s[0] <= h[-1] + 3]
            f = copy.copy(self)
            f.drawn, f._with_band = None, {}
            f.torso = Tube(keep + list(zip(h, a * (1 - take), d * (1 - take), cu, cv + lean * fade * (h - (lo + hi) / 2))), self.torso.n)
            f._grid()
            self._with_band = {key: f}                   # (the last one: a person has one trouser waist)
        return self._with_band[key]

    # ------------------------------------------------------------ the distance grid
    @staticmethod
    def _tube_distance(tube, t, u, v, lo, hi, turn=0.0):
        """Distance to a tube, first order: f / |grad f| on the grid, cut off beyond lo and hi. turn: the radius of the
        edge round its lower end."""
        T = np.unique(t)
        if len(T) < 4000:
            tab = [np.interp(t, T, c).astype(np.float32) for c in tube.at(T)]
        else:
            fine = np.linspace(T[0], T[-1], 4000)
            tab = [np.interp(t, fine, c).astype(np.float32) for c in tube.at(fine)]
        a, d, cu, cv = tab
        n = tube.n
        f = ((np.abs(u - cu) / a) ** n + (np.abs(v - cv) / d) ** n) ** (1 / n) - 1.0
        g = np.gradient(f, CELL)
        slope = np.sqrt(g[0] ** 2 + g[1] ** 2 + g[2] ** 2)
        dist = f / np.maximum(slope, 1e-4)
        over = np.maximum(lo - t, t - hi)
        far = np.where(over > 0, np.hypot(np.maximum(dist, 0), over), np.maximum(dist, over))
        if turn:                                          # a rounded edge: the corner's own two distances, moved in by its radius
            a, b = dist + turn, lo - t + turn
            far = np.where(b > 0, np.minimum(np.maximum(a, b), 0) + np.hypot(np.maximum(a, 0), b) - turn, far)
        return far.astype(np.float32)

    def with_head(self):
        """This form with a head on it, for a hood to be worn on. Nobody measures it: its size follows the height."""
        if getattr(self, "_headed", None) is None:
            f, k = copy.copy(self), self.H / 1750.0
            a, d = half_axes(575.0 * math.sqrt(k), 0.78, 2.0)
            f.head = (np.array([0.0, self.H - 112.0 * k, 34.0 * k]), np.array([a, 116.0 * k, d]))
            f.drawn, f._with_band, f.estimated = None, {}, self.estimated + ["the head"]
            f._grid()
            self._headed = f
        return self._headed

    def _grid(self):
        reach = self.joint + self.axis * (self.arm_len + 160)
        deep = max(float(np.max(np.abs(t.s[:, 4]) + t.s[:, 2])) for t in (self.torso, self.leg))      # a big belly is deeper than most
        deep = CELL * math.ceil(max(330.0, deep + 90.0) / CELL)
        head = getattr(self, "head", None)
        hi = np.array([reach[0] + 90, self.neck_top + 60 if head is None else head[0][1] + head[1][1] + 60, deep])
        lo = np.array([-hi[0], -60.0, -deep])
        self.origin = lo
        n = np.ceil((hi - lo) / CELL).astype(int) + 1
        n[0] |= 1                                        # a column on the centre line
        lo[0] = -(n[0] // 2) * CELL
        half = n[0] // 2
        ax = [np.arange(half - 3, n[0]) * CELL + lo[0]] + [np.arange(n[i]) * CELL + lo[i] for i in (1, 2)]
        X, Y, Z = np.meshgrid(*[a.astype(np.float32) for a in ax], indexing="ij")
        torso = self._tube_distance(self.torso, Y, X, Z, self.crotch, self.hps - 3, turn=self.TURN_W if self.m.get("apex_depth") else self.TURN)
        torso = _smooth_min(torso, self._tube_distance(self.neck, Y, X, Z, self.hps - 80, self.neck_top), 22.0)
        leg = self._tube_distance(self.leg, Y, X, Z, 0.0, self.crotch + 60)
        leg = -_smooth_min(-leg, np.abs(X) - self.PART, 10.0)       # room between the thighs for the cloth of both legs
        qx, qy = X - self.joint[0], Y - self.joint[1]
        t = qx * self.axis[0] + qy * self.axis[1]
        u = qx * self.out[0] + qy * self.out[1]
        arm = self._tube_distance(self.arm, t, u, Z - self.joint[2], 0.0, self.arm_len + 150)
        r0 = float(self.arm.at(0.0)[0])
        ball = np.sqrt(qx ** 2 + qy ** 2 + (Z - self.joint[2]) ** 2) - r0
        whole = _smooth_min(_smooth_min(torso, np.minimum(arm, ball), 35.0), leg, 25.0)
        if head is not None:
            q = [(c - m) / s for c, m, s in zip((X, Y, Z), *head)]
            f = np.sqrt(q[0] ** 2 + q[1] ** 2 + q[2] ** 2)
            slope = np.sqrt(sum((v / s) ** 2 for v, s in zip(q, head[1]))) / np.maximum(f, 1e-6)
            skull = ((f - 1) / np.maximum(slope, 1e-4)).astype(np.float32)
            whole, torso = _smooth_min(whole, skull, 30.0), _smooth_min(torso, skull, 30.0)
        mirror = lambda F: np.concatenate([F[:3:-1], F[3:]], axis=0)
        self.field, self.torso_field = mirror(whole), mirror(torso)
        self.bare_field = mirror(_smooth_min(torso, leg, 25.0))         # the same body without arms
        assert self.field.shape == tuple(n), (self.field.shape, n)
        g = np.gradient(self.field, CELL)
        self.packed = np.stack([self.field] + [np.asarray(c, np.float32) for c in g], axis=-1).reshape(-1, 4)
        self.n = n

    def _sample(self, P):
        q = (np.asarray(P, float) - self.origin) / CELL
        q = np.clip(q, 0.0, self.n - 1.001)
        i = q.astype(np.int64)
        f = q - i
        nx, ny, nz = self.n
        base = (i[:, 0] * ny + i[:, 1]) * nz + i[:, 2]
        out = 0.0
        for dx in (0, 1):
            wx = f[:, 0] if dx else 1 - f[:, 0]
            for dy in (0, 1):
                wy = f[:, 1] if dy else 1 - f[:, 1]
                for dz in (0, 1):
                    w = wx * wy * (f[:, 2] if dz else 1 - f[:, 2])
                    out = out + w[:, None] * self.packed[base + (dx * ny + dy) * nz + dz]
        return out

    def distance(self, P):
        """(signed distance in mm, unit direction away from the body) at points P (N x 3)."""
        s = self._sample(P)
        g = s[:, 1:]
        L = np.linalg.norm(g, axis=1)
        return s[:, 0] / np.maximum(L, 0.35), g / np.maximum(L, 1e-6)[:, None]

    # ------------------------------------------------------------ measuring and drawing
    def tape(self, name):
        """The girth of the finished torso at a landmark, as a tape reads it."""
        import matplotlib
        matplotlib.use("Agg")
        from contourpy import contour_generator
        y = (self.levels[name] - self.origin[1]) / CELL
        j = int(y)
        sl = self.torso_field[:, j] * (1 - (y - j)) + self.torso_field[:, j + 1] * (y - j)
        lines = contour_generator(z=sl.T).lines(0.0)
        P = max(lines, key=len) * CELL
        return _hull_length(P)

    def mesh(self, step=2, bare=False):
        """(vertices, triangles, normals): one closed surface through the grid's zero level
        (surface nets: a vertex per cell the skin passes through, a quad per crossed grid edge).
        bare: without arms, like most dress forms."""
        if bare:
            f = copy.copy(self)                          # the same form, read from the field without arms
            f.field = self.bare_field
            g = np.gradient(f.field, CELL)
            f.packed = np.stack([f.field] + [np.asarray(c, np.float32) for c in g], axis=-1).reshape(-1, 4)
            return f.mesh(step)
        F = self.field[::step, ::step, ::step]
        inside = F < 0
        cell = CELL * step
        corners = np.stack([inside[a:F.shape[0] - 1 + a, b:F.shape[1] - 1 + b, c:F.shape[2] - 1 + c]
                            for a in (0, 1) for b in (0, 1) for c in (0, 1)])
        cnt = corners.sum(0)
        act = (cnt > 0) & (cnt < 8)
        idx = np.full(act.shape, -1)
        C = np.argwhere(act)
        idx[act] = np.arange(len(C))
        tot, num = np.zeros((len(C), 3)), np.zeros(len(C))
        off = np.array([(a, b, c) for a in (0, 1) for b in (0, 1) for c in (0, 1)])
        for i in range(8):
            for j in range(i + 1, 8):
                if np.abs(off[i] - off[j]).sum() != 1:
                    continue
                fa, fb = F[tuple((C + off[i]).T)], F[tuple((C + off[j]).T)]
                cross = (fa < 0) != (fb < 0)
                t = np.where(cross, fa / np.where(cross, fa - fb, 1.0), 0.0)
                tot += np.where(cross[:, None], C + off[i] + t[:, None] * (off[j] - off[i]), 0.0)
                num += cross
        V = self.origin + tot / num[:, None] * cell
        tris = []
        for ax in range(3):
            b, c = [(1, 2), (2, 0), (0, 1)][ax]
            s0 = [slice(None)] * 3
            s1 = [slice(None)] * 3
            s0[ax], s1[ax] = slice(None, -1), slice(1, None)
            A, B = inside[tuple(s0)], inside[tuple(s1)]
            E = np.argwhere(A != B)
            E = E[(E[:, b] > 0) & (E[:, c] > 0) & (E[:, b] < F.shape[b] - 1) & (E[:, c] < F.shape[c] - 1)]
            eb, ec = np.eye(3, dtype=int)[b], np.eye(3, dtype=int)[c]
            q = [idx[tuple((E - x).T)] for x in (eb + ec, ec, 0 * eb, eb)]
            flip = ~A[tuple(E.T)]
            Q = np.stack(q, 1)
            Q[flip] = Q[flip][:, ::-1]
            tris += [Q[:, [0, 1, 2]], Q[:, [0, 2, 3]]]
        T = np.concatenate(tris)
        for _ in range(3):
            d, g = self.distance(V)
            V = V - 0.8 * d[:, None] * g
        return V, T, self.distance(V)[1]


# ------------------------------------------------------------------ selftest

def selftest():
    import wardrobe as W
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    _, m = W.load_measurements(os.path.join(PROJECT, "models", "womens_sample.json"))
    F = Form(m)
    check(abs(F._shoulder_to_bust(F.torso) - m["apex_depth"]) < 2.0,
          "the bust is where a tape from the shoulder finds it: %.0f mm down the front, measured %.0f" % (F._shoulder_to_bust(F.torso), m["apex_depth"]))
    tapes = []
    for f, seat, tall, leg, navel, people in (("mens_sample", 1019.5, 1755.0, 845.9, 1056.5, 622.3), ("womens_sample", 1021.2, 1629.0, 782.3, 980.1, 620.8)):
        _, q = W.load_measurements(os.path.join(PROJECT, "models", f + ".json"))
        F = Form(dict(q, seat=seat, height=tall, inseam=leg))
        tapes.append((F.crotch_tape(navel - leg, navel - leg), people))
    check(all(abs(a - b) < 5 for a, b in tapes), "a tape from the navel through the crotch to the back reads %s mm, on people (ANSUR II) %s" % tuple(
        " and ".join("%.0f" % t[i] for t in tapes) for i in (0, 1)))
    F = Form(dict(m, waist_body=1000.0, pant_waist=930.0))
    h = F.trouser_waist
    Q = F.pressed(h, h + 60, 930.0, 35.0)
    in_, out_ = [Q.girth_at(h + v) for v in (5, 30, 55)], [abs(Q.girth_at(v) / F.girth_at(v) - 1) for v in (h - 60, h + 120)]
    lean = float(Q.torso.at(h + 55)[3] - Q.torso.at(h + 5)[3]) - float(F.torso.at(h + 55)[3] - F.torso.at(h + 5)[3])
    check(max(abs(g - 925) for g in in_) < 4 and max(out_) < 0.002 and 4 < lean < 9 and F.pressed(h, h + 60, 1200.0) is F
          and Q.distance([[0.0, h + 30, 400.0]])[0][0] > F.distance([[0.0, h + 30, 400.0]])[0][0] + 5,
          "a waistband of 930 mm presses a waist of %.0f in to %s (worn 35 mm higher behind) and leaves the rest as it was; a looser one does nothing" % (
              F.girth_at(h + 30), "/".join("%.0f" % g for g in in_)))
    for f in ("measurements", "womens_sample", "mens_sample"):
        _, m = W.load_measurements(os.path.join(PROJECT, "models", f + ".json"))
        F = Form(m)
        T = F.with_head()
        check(abs(F.neck_tape() / m["neck"] - 1) < 0.08 and T.field.shape[1] > F.field.shape[1] and T.with_head is not None
              and abs(float(T.mesh()[0][:, 1].max()) - F.H) < 12 and float(F.mesh()[0][:, 1].max()) < F.H - 60,
              "%s: a tape round the base of the neck reads %.0f (measured %.0f); with its head the form is as tall as the person" % (
                  f, F.neck_tape(), m["neck"]))
    for f in ("measurements", "womens_sample", "mens_sample"):
        _, m = W.load_measurements(os.path.join(PROJECT, "models", f + ".json"))
        F = Form(m)
        got = {k: (round(F.tape(k)), round(g)) for k, g in F.girths.items()}
        check(all(abs(a - b) <= max(5.0, 0.01 * b) for a, b in got.values()),
              "%s: the tape on the form reads the measured girths %s" % (f, got))
        V, T, N = F.mesh()
        e = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
        _, c = np.unique(e, axis=0, return_counts=True)
        d = np.abs(F.distance(V)[0])
        nrm = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])
        out = float(np.mean((nrm * N[T[:, 0]]).sum(1) > 0))
        check((c % 2 == 0).all() and np.percentile(d, 99) < 2.0 and out > 0.98,
              "%s: closed surface, %d triangles, on the skin within %.1f mm, facing out (%.1f%%)" % (
                  f, len(T), np.percentile(d, 99), 100 * out))
        check(abs(np.sort(V[:, 0])[0] + np.sort(V[:, 0])[-1]) < 1.0, "%s: left and right alike" % f)
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.parse_args()
    sys.exit(selftest())
