#!/usr/bin/env python3
"""
poses.py - the body moves, and the garment with it (IMPROVEMENTS_3D.md, 3D-17).

The form of body3d.py is cut at its joints into stiff parts: the trunk (with neck and head), upper arms, forearms, thighs and shins. A pose
turns the parts; no part changes its shape, so every girth and every bone is as long as before, and standing is the form itself. The hips stay
where they are and everything else moves round them. The cloth that hangs already (drape.Drape) is taken along while the joints turn, then settles.

    P = Posed(form)             P.turn({"arm_forward": 90})    P.distance(points)    P.mesh()
    D2 = move(D, "sit")         a drape of the garment in that pose; D stays as it is
    report(D, D2)               what is different from standing: [sentences], {numbers}
    reach(D, "arms_up")         how far a movement goes before the cloth is stretched by a limit

Angles in degrees; "l_" or "r_" before a name is that side alone:
    arm_forward 0 hangs, 90 straight ahead, 180 up      arm_out 35 as the form stands, 90 level to the side       elbow, knee 0 straight
    hip 90 thigh level in front, less than 0 behind     hip_out to the side

Not modelled: muscles and flesh that give way, skin that slides, shoulder blades that lift, a bent back, shoes, a chair under the seat, and cloth
that lies on other cloth of the same garment. It was not compared with anybody who moved in a sewn garment.

    python tools\\poses.py tee --pose arms_up [--measurements FILE] [--reach]
    python tools\\poses.py tee --pose arms_up --film --out up.glb       the movement itself, played by Blender and by 3D viewers in the browser
    python tools\\poses.py --selftest
"""
import argparse
import copy
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

import body3d
from body3d import ARM_ANGLE, CELL, Form

STAND = {"arm_forward": 0.0, "arm_out": math.degrees(ARM_ANGLE), "elbow": 0.0, "hip": 0.0, "hip_out": 0.0, "knee": 0.0}
LIMITS = {"arm_forward": (-60.0, 180.0), "arm_out": (0.0, 175.0), "elbow": (0.0, 145.0), "hip": (-30.0, 125.0), "hip_out": (0.0, 45.0), "knee": (0.0, 140.0)}
POSES = {   # key: (name, what it tries, joints)
    "stand": ("Standing", "as the form stands", {}),
    "arms_forward": ("Arms forward", "reaching for a wheel or a shelf: the back and the back of the armhole", {"arm_forward": 88, "arm_out": 6, "elbow": 8}),
    "arms_up": ("Arms up", "reaching up: the armhole, the sleeve and how far the hem rises", {"arm_forward": 165, "arm_out": 12}),
    "sit": ("Sitting", "the seat, the back of the waist, the knee and the hems", {"hip": 88, "knee": 86, "arm_out": 22, "arm_forward": 25, "elbow": 45}),
    "knee_bend": ("Knees bent", "a deep bend: seat, crotch and knee", {"hip": 105, "knee": 122, "arm_out": 15, "arm_forward": 70, "elbow": 15}),
    "stride": ("Walking", "a long step: the hem's width and the crotch",
               {"l_hip": 28, "l_knee": 6, "r_hip": -18, "r_knee": 14, "arm_out": 14, "l_arm_forward": -22, "r_arm_forward": 25, "elbow": 18}),
}
SIDES = {"l": 1.0, "r": -1.0}                          # the person's left is at +x


class PoseError(ValueError):
    """Why a pose cannot be used, in words."""


def joints(pose):
    """{"l": {joint: degrees}, "r": ...} of a pose: a key of POSES, or a dict of angles. PoseError for what a body cannot do."""
    if isinstance(pose, str):
        if pose not in POSES:
            raise PoseError("there is no pose %r; there are: %s" % (pose, ", ".join(POSES)))
        pose = POSES[pose][2]
    out = {s: dict(STAND) for s in SIDES}
    for k in sorted(pose, key=lambda k: k[:2] in ("l_", "r_")):            # (one side alone counts after both)
        side, name = (k[0], k[2:]) if k[:2] in ("l_", "r_") else (None, k)
        if name not in STAND:
            raise PoseError("there is no joint %r; there are: %s" % (name, ", ".join(STAND)))
        try:
            v = float(pose[k])
        except (TypeError, ValueError):
            raise PoseError("%s is not a number" % k) from None
        lo, hi = LIMITS[name]
        if not lo <= v <= hi:
            raise PoseError("%s: %g degrees; it goes from %g to %g" % (name.replace("_", " "), v, lo, hi))
        for s in SIDES if side is None else side:
            out[s][name] = v
    return out


def between(a, b, t):
    """The joints on the way from a to b."""
    return {s: {k: a[s][k] + (b[s][k] - a[s][k]) * t for k in STAND} for s in SIDES}


def write(path, name, pose, note=""):
    """A pose as a small open file."""
    j = joints(pose)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(dict(format="Sewing Pattern Maker pose", version=1, name=name, note=note, degrees={"%s_%s" % (s, k): v for s in SIDES for k, v in j[s].items()}), f, indent=1)


def read(path):
    """(name, note, joints) of a pose file."""
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
        if got.get("format") != "Sewing Pattern Maker pose" or got.get("version") != 1:
            raise PoseError("that is no pose file of this app")
        return str(got.get("name", "")), str(got.get("note", "")), joints(got["degrees"])
    except (OSError, KeyError, AttributeError, UnicodeDecodeError, json.JSONDecodeError):
        raise PoseError("that pose file cannot be read") from None


# ------------------------------------------------------------------ the body in parts

def _rx(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[1, 0, 0], [0, c, s], [0, -s, c]], float)              # what hangs goes to the front


def _rz(deg):
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], float)              # what hangs goes to +x


def _about(axis, deg):
    a, c, s = np.asarray(axis, float), math.cos(math.radians(deg)), math.sin(math.radians(deg))
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + s * K + (1 - c) * K @ K


class Part:
    """A stiff part's distance field in a box round it, as the form stands (left side)."""
    ROOM = 72.0

    def __init__(self, lo, hi, field):
        lo, hi = np.floor((np.asarray(lo, float) - self.ROOM) / CELL) * CELL, np.asarray(hi, float) + self.ROOM
        self.lo, self.n = lo, np.ceil((hi - lo) / CELL).astype(int) + 1
        X, Y, Z = np.meshgrid(*[(np.arange(self.n[i]) * CELL + lo[i]).astype(np.float32) for i in range(3)], indexing="ij")
        F = field(X, Y, Z)
        self.packed = np.stack([F] + [np.asarray(c, np.float32) for c in np.gradient(F, CELL)], axis=-1).reshape(-1, 4)
        self.hi = lo + (self.n - 1) * CELL

    def sample(self, P):
        """(distance, its slope) at points; beyond the box roughly: ROOM and the way to the box."""
        off = P - np.clip(P, self.lo + 1e-3, self.hi - 1e-3)
        far = np.sqrt(np.einsum("ij,ij->i", off, off))
        near = far == 0
        d, g = far + self.ROOM, off / np.maximum(far, 1e-9)[:, None]
        if near.any():
            s = _trilinear(self.packed, self.n, (P[near] - self.lo) / CELL)
            d[near], g[near] = s[:, 0], s[:, 1:]
        return d, g


def _trilinear(packed, n, q):
    i = np.minimum(q.astype(np.int64), n - 2)
    f = q - i
    base = (i[:, 0] * n[1] + i[:, 1]) * n[2] + i[:, 2]
    out = 0.0
    for dx in (0, 1):
        wx = f[:, 0] if dx else 1 - f[:, 0]
        for dy in (0, 1):
            wxy = wx * (f[:, 1] if dy else 1 - f[:, 1])
            for dz in (0, 1):
                w = wxy * (f[:, 2] if dz else 1 - f[:, 2])
                out = out + w[:, None] * packed[base + (dx * n[1] + dy) * n[2] + dz]
    return np.asarray(out, float)


def _blend(a, ga, b, gb, k):
    """The smooth minimum of two distances (body3d._smooth_min), and its slope."""
    h = np.maximum(k - np.abs(a - b), 0.0) / k
    first = a < b
    wa = np.where(first, 1 - h / 2, h / 2)
    return np.minimum(a, b) - h * h * k * 0.25, wa[:, None] * ga + (1 - wa)[:, None] * gb


class Posed:
    """A form that can bend its joints. It answers what a Form answers (distance, mesh, torso, levels, m ...)."""

    def __init__(self, form):
        self.form = form
        for k in ("m", "H", "torso", "neck", "levels", "estimated", "trouser_waist", "waist", "seat", "crotch", "chest", "hps", "shoulder", "nape", "joint", "axis", "out",
                  "arm", "arm_len", "leg"):
            setattr(self, k, getattr(form, k))
        self.drawn = None
        self.trunk = np.concatenate([form.torso_field[..., None]] + [np.asarray(c, np.float32)[..., None] for c in np.gradient(form.torso_field, CELL)], axis=-1).reshape(-1, 4)
        L = form.m["sleeve"]
        self.elbow_t, self.knee_y = 0.55 * L, 0.275 * form.H
        self.elbow = form.joint + form.axis * self.elbow_t
        a, d, cx, cz = (float(v) for v in form.leg.at(self.knee_y))
        self.knee = np.array([cx, self.knee_y, cz])
        self.r_knee, self.r_elbow, self.r_arm = min(a, d), float(min(form.arm.at(self.elbow_t)[:2])), float(form.arm.at(0.0)[0])
        a, d, cx, cz = (float(v) for v in form.leg.at(form.crotch + 60))
        self.hip, self.r_hip = np.array([cx, form.crotch + 62.0, cz]), min(a, d)
        self.parts = self._cut()
        self.turn({})

    def _cut(self):
        f, lap_a, lap_l = self.form, 0.35 * self.r_elbow, 0.35 * self.r_knee

        def arm(lo, hi, ball=None):
            def field(X, Y, Z):
                qx, qy = X - f.joint[0], Y - f.joint[1]
                t, u = qx * f.axis[0] + qy * f.axis[1], qx * f.out[0] + qy * f.out[1]
                F = Form._tube_distance(f.arm, t, u, Z - f.joint[2], lo, hi)
                if ball:
                    F = np.minimum(F, np.sqrt((t - ball[0]) ** 2 + u ** 2 + (Z - f.joint[2]) ** 2) - ball[1])
                return F.astype(np.float32)
            ends = np.array([f.joint + f.axis * lo, f.joint + f.axis * hi])
            return Part(ends.min(0) - 60, ends.max(0) + 60, field)

        def leg(lo, hi):
            def field(X, Y, Z):
                F = Form._tube_distance(f.leg, Y, X, Z, lo, hi)
                return (-body3d._smooth_min(-F, np.abs(X) - f.PART, 10.0)).astype(np.float32)
            y = np.linspace(max(lo, 1.0), hi, 30)
            a, d, cx, cz = (np.asarray(v, float) for v in f.leg.at(y))
            return Part([0.0, lo, (cz - d).min()], [(cx + a).max(), hi, (cz + d).max()], field)
        return dict(upper=arm(0.0, self.elbow_t + lap_a, (0.0, self.r_arm)), fore=arm(self.elbow_t - lap_a, f.arm_len + 150),
                    thigh=leg(self.knee_y - lap_l, f.crotch + 60), shin=leg(0.0, self.knee_y + lap_l))

    # ---- turning
    def turn(self, pose):
        """Put the joints there. pose: a key, a dict of angles, or what joints() gives."""
        J = self.j = pose if isinstance(pose, dict) and set(pose) == set(SIDES) else joints(pose)
        self.at = {}                                                 # (side, part): (turn, where its joint goes, its joint): x -> turn (x - joint) + there
        for s in SIDES:
            j = J[s]
            A = _rx(j["arm_forward"]) @ _rz(j["arm_out"]) @ _rz(-math.degrees(ARM_ANGLE))
            F = A @ _about(self.out, -j["elbow"])
            T = _rx(j["hip"]) @ _rz(j["hip_out"])
            S = T @ _rx(-j["knee"])
            self.at[s, "upper"] = A, self.joint, self.joint
            self.at[s, "fore"] = F, self.joint + A @ (self.elbow - self.joint), self.elbow
            self.at[s, "thigh"] = T, self.hip, self.hip
            self.at[s, "shin"] = S, self.hip + T @ (self.knee - self.hip), self.knee
        self.drawn = None
        return self

    def _local(self, s, part, P):
        """Points of the world on that part as it stands (left side's place)."""
        R, to, at = self.at[s, part]
        return (P * (SIDES[s], 1.0, 1.0) - to) @ R + at              # (x R is R' x: the way back)

    def _limb(self, s, a, b, P, balls):
        """Distance and slope to one bent limb, in the world."""
        best = np.full(len(P), 1e6)
        g = np.zeros_like(P)
        M = P * (SIDES[s], 1.0, 1.0)
        for part in (a, b):
            d, dg = self.parts[part].sample(self._local(s, part, P))
            on = d < best
            best[on], g[on] = d[on], (dg @ self.at[s, part][0].T)[on]
        for c, r in balls:
            v = M - c
            L = np.sqrt((v ** 2).sum(1))
            on = L - r < best
            best[on], g[on] = (L - r)[on], (v / np.maximum(L, 1e-6)[:, None])[on]
        return best, g * (SIDES[s], 1.0, 1.0)

    def _field(self, P):
        P = np.asarray(P, float)
        f = self.form
        s = _trilinear(self.trunk, f.n, np.clip((P - f.origin) / CELL, 0.0, f.n - 1.001))
        d, g = s[:, 0], s[:, 1:]
        arm = [self._limb(q, "upper", "fore", P, [(self.at[q, "fore"][1], self.r_elbow)]) for q in SIDES]
        leg = []
        for q in SIDES:
            bend = min(1.0, max(abs(self.j[q]["hip"]), self.j[q]["hip_out"]) / 30.0)               # (standing there is no ball at the hip: the form has none)
            leg.append(self._limb(q, "thigh", "shin", P, [(self.at[q, "shin"][1], self.r_knee)] + ([(self.hip, self.r_hip * bend)] if bend > 0.02 else [])))
        near = lambda x: (np.minimum(x[0][0], x[1][0]), np.where((x[0][0] < x[1][0])[:, None], x[0][1], x[1][1]))
        d, g = _blend(d, g, *near(arm), 35.0)
        return _blend(d, g, *near(leg), 25.0)

    def distance(self, P):
        """(signed distance in mm, unit direction away from the body), as Form.distance."""
        d, g = self._field(P)
        L = np.linalg.norm(g, axis=1)
        return d / np.maximum(L, 0.35), g / np.maximum(L, 1e-6)[:, None]

    def drift(self, P, before):
        """How far the skin nearest to each point has moved since the joints were as in before (.at), mm."""
        P = np.asarray(P, float)
        best = _trilinear(self.trunk, self.form.n, np.clip((P - self.form.origin) / CELL, 0.0, self.form.n - 1.001))[:, 0]
        out = np.zeros_like(P)
        for (s, part), (R, to, at) in before.items():
            q = self._local(s, part, P)
            d = self.parts[part].sample(q)[0]
            on = d < best
            if on.any():
                best[on] = d[on]
                out[on] = P[on] - ((q[on] - at) @ R.T + to) * (SIDES[s], 1.0, 1.0)
        return out

    def along(self, s, limb, P):
        """How far along the arm (from the shoulder) or the leg (from the hip) points lie, bent or not, mm."""
        a, b, cut = ("upper", "fore", self.elbow_t) if limb == "arm" else ("thigh", "shin", self.hip[1] - self.knee_y)
        axis, at = (self.axis, self.joint) if limb == "arm" else (np.array([0.0, -1.0, 0.0]), self.hip)
        up, low = (self._local(s, a, P) - at) @ axis, (self._local(s, b, P) - at) @ axis
        return np.where(low > cut, low, np.minimum(up, cut))

    def mesh(self, step=2, bare=False):
        """(vertices, triangles, normals) of the bent body, as Form.mesh. (Without arms only as the form stands.)"""
        ends = [self.at[s, p][0] @ (np.array(e) - self.at[s, p][2]) + self.at[s, p][1] for s in SIDES for p, e in (
            ("fore", self.joint + self.axis * (self.arm_len + 150)), ("fore", self.elbow), ("shin", (self.knee[0], 0.0, self.knee[2] + 20)), ("shin", self.knee))]
        ends = np.array(ends + [e * (-1, 1, 1) for e in ends])
        cell, f = CELL * step, self.form
        lo, hi = np.minimum(ends.min(0) - 110, (f.origin[0], self.crotch - 90, f.origin[2])), np.maximum(ends.max(0) + 110, (
            -f.origin[0], f.origin[1] + (f.n[1] - 1) * CELL, -f.origin[2]))
        lo = np.floor(lo / cell) * cell
        n = np.ceil((hi - lo) / cell).astype(int) + 1
        X = np.stack(np.meshgrid(*[np.arange(n[i]) * cell + lo[i] for i in range(3)], indexing="ij"), -1).reshape(-1, 3)
        F = np.concatenate([self._field(q)[0] for q in np.array_split(X, max(1, len(X) // 200000))]).reshape(n)
        g = copy.copy(self)
        g.field, g.origin = F, lo
        V, T, N = Form.mesh(_Coarse(g, cell), 1)
        return V * (cell / CELL), T, N

    def skin(self, V, N):
        """The standing form's skin (its mesh) taken along with the joints: for a picture on the way, while mesh() would take a second."""
        if getattr(self, "_skin", (None,))[0] is not V:
            f = self.form
            d = [_trilinear(self.trunk, f.n, np.clip((V - f.origin) / CELL, 0.0, f.n - 1.001))[:, 0]]
            names = [(s, p) for s in SIDES for p in ("upper", "fore", "thigh", "shin")]
            home = joints("stand")
            now, _ = self.j, self.turn(home)
            d += [self.parts[p].sample(self._local(s, p, V))[0] for s, p in names]
            self.turn(now)
            w = np.exp(-np.maximum(np.stack(d), 0.0) / 9.0)
            self._skin = V, names, w / w.sum(0)
        _, names, w = self._skin
        P, M = w[0][:, None] * V, w[0][:, None] * N
        for (s, p), k in zip(names, w[1:]):
            on = k > 1e-3
            R, to, at = self.at[s, p]
            S = np.array([SIDES[s], 1.0, 1.0])
            P[on] += k[on, None] * (((V[on] * S - at) @ R.T + to) * S)
            M[on] += k[on, None] * ((N[on] * S) @ R.T * S)
        return P, M / np.maximum(np.linalg.norm(M, axis=1), 1e-9)[:, None]

    def drop(self):
        """How far the lowest point of the bent body is above the floor it stood on, mm (the hips stay where they are)."""
        y = min(self.at[s, "shin"][0][1] @ (np.array([self.knee[0], 0.0, self.knee[2] + dz]) - self.knee) + self.at[s, "shin"][1][1] for s in SIDES for dz in (-30.0, 30.0))
        return float(y)


class _Coarse:
    """Form.mesh reads .field on CELL; here the grid is coarser already."""

    def __init__(self, posed, cell):
        self.field, self.origin, self.cell, self.posed = posed.field, posed.origin / cell * CELL, cell, posed

    def distance(self, V):
        d, g = self.posed.distance(V * (self.cell / CELL))
        return d * CELL / self.cell, g


# ------------------------------------------------------------------ the garment goes along

MOVE, REST = 1.1, 0.7                                    # s of cloth time: the joints turn, then the cloth comes to rest
SLIDE = 40.0                                              # mm a waist may slip down behind when the hips bend, as real ones do
GRIP = 0.3                                                # of the hold cloth has on a body that stands: nobody moves so evenly that it stays where it lies
STILL = 40.0                                              # mm/s: nine tenths of the cloth slower than this hangs
PASSES = 3                                                # the threads worked through so often a step: a body that pushes needs more than gravity does


def move(D, pose, tick=None, seconds=MOVE, rest=REST):
    """The hung garment D taken into a pose: a new drape (D stays as it is). From wherever D's body is now. tick(tag, how far, X, the new drape)
    every 30 steps."""
    J = pose if isinstance(pose, dict) and set(pose) == set(SIDES) else joints(pose)
    t0, T, stands = time.time(), D.twin(), getattr(D, "stands", D)
    if stands is not D:
        T.hung = stands.twin().hung                       # (what holds it is worked out from how it stood)
    body = Posed(D.form.form if isinstance(D.form, Posed) else D.form)
    start = D.form.j if isinstance(D.form, Posed) else joints("stand")
    body.turn(start)
    T.form, T.log, T.tri_stretch = body, D.log, D.tri_stretch
    h = T.hung = dict(T._hang_up())
    h["grip"] = h["grip"] * GRIP
    if max(J[s]["hip"] for s in SIDES) > 45:
        h["floor"] = h["floor"] - np.where(T.welded[:, 2] < float(np.median(T.welded[:, 2])), SLIDE, 0.0)
    h["spr"] = _Often(h["spr"], PASSES)
    X, V = T.welded * 1e-3, np.zeros_like(T.welded)

    def turning(far):
        before = body.at
        body.turn(between(start, J, far * far * (3 - 2 * far)))
        return lambda P: body.drift(P, before)
    if tick is not None:
        given = tick
        tick = lambda tag, far, X: given(tag, far, X, T)
    X, V = T._stage(X, V, h, seconds, 1.0, 4.0, "moving", tick=tick, move=turning)
    X, V = T._stage(X, V, h, rest * 0.6, 1.0, 6.0, "settling", tick=tick)
    X, V = T._stage(X, V, h, rest * 0.4, T.LIGHT, 12.0, "settling", tick=tick)
    T._done(X, V)
    for _ in range(3):                                        # a loose garment swings for longer
        if T.speed <= STILL:
            break
        X, V = T._stage(X, V, h, rest * 0.4, T.LIGHT, 12.0, "settling", tick=tick)
        T._done(X, V)
    T.seconds, T.stands = time.time() - t0, stands
    return T


def problems(Q):
    """What went wrong with a drape in a pose, in words. Where two parts of the body meet (arm and chest, thigh and belly) cloth between them
    is pressed into both: a little of that is no fault."""
    out = [p for p in Q.problems() if "inside the body" not in p]
    deep = float((Q.gap < -5.0).mean())
    if deep > 0.02:
        out.append("%.0f %% of the cloth is inside the body" % (100 * deep))
    return out


class _Often:
    def __init__(self, springs, times):
        self.springs, self.times = springs, times

    def __copy__(self):
        return _Often(copy.copy(self.springs), self.times)

    def set(self, *lengths):
        self.springs.set(*lengths)

    def solve(self, X, dt2):
        for _ in range(self.times):
            self.springs.solve(X, dt2)


# ------------------------------------------------------------------ what it says

PLACES = {"armhole": "the armhole", "cap": "the top of the sleeve", "crotch": "the crotch", "seat seam": "the seat", "inseam": "the inside leg", "side": "the side seam",
          "waist": "the waist", "hem": "the hem", "shoulder": "the shoulder", "yoke seam": "the yoke", "cb": "the middle of the back", "cf": "the middle of the front",
          "neck": "the neck", "underarm back": "the underarm seam", "underarm front": "the underarm seam", "centre": "the middle", "front edge": "the front edge"}
LITTLE, HARD = 0.04, 0.14                                 # the tightest twentieth of a piece, above standing: it pulls a little, it pulls hard (woven cloth)
GUIDE = "A guide only: this body does not give, and nobody has compared it with a sewn garment."
GIVES = 2.5                                               # a knit gives so much more before it pulls


def _edge(p, name):
    """The points of a panel's edges of that name."""
    got = [p.own[id(r)][1] for r, _, _ in p.shape.ring if r.name == name and id(r) in p.own]
    return np.unique(np.concatenate(got)) if got else np.zeros(0, int)


def numbers(D):
    """What report() compares: for each kind of piece how tight its tightest twentieth is and where that is, and where its hem hangs."""
    pull, hems = {}, {}
    j = D.form.j if isinstance(D.form, Posed) else None
    for k, p in enumerate(D.panels):
        name, part = p.inst.piece.name, D.rec["pieces"][p.inst.piece.name]
        sl = slice(D.off[k], D.off[k + 1])
        s, X = D.stretch[sl], D.pos[sl]
        if part in ("front", "back", "side", "sleeve", "skirt", "hung front", "hung back", "leg front", "leg back"):
            v = float(np.percentile(s, 95))
            if v > pull.get(name, (-1,))[0]:
                tight = s >= v                                         # the seam that lies nearest to the tight places
                far = {r.name: float(np.median(np.sqrt(((p.xy[tight][:, None] - p.xy[p.own[id(r)][1]][None]) ** 2).sum(-1)).min(1))) for r, _, _ in p.shape.ring
                       if id(r) in p.own and r.name in PLACES}
                y = float(np.median(X[tight, 1]))
                pull[name] = (v, min(far, key=far.get) if far else "", min(far.values()) if far else 0.0, y)
        hem = _edge(p, "hem")
        if not len(hem) or part in ("band",):
            continue
        side = "l" if X[:, 0].mean() > 0 else "r"
        body = D.form if j is not None else _standing(D.form)
        what, at = ("sleeve", np.median(body.along(side, "arm", X[hem]))) if part == "sleeve" else \
            ("leg", np.median(body.along(side, "leg", X[hem]))) if part.startswith("leg") else ("hem", -np.median(X[hem, 1]))
        hems.setdefault((what, side if what != "hem" else ""), []).append(float(at))
    return dict(pull=pull, hems={k: float(np.mean(v)) for k, v in hems.items()})


def _standing(form):
    if not hasattr(form, "_jointed"):
        form._jointed = Posed(form)
    return form._jointed


def report(D, Q, name=None):
    """What the pose changes: ([sentences], {numbers}). D stands, Q is in the pose. How hard it pulls compares with standing; it is no percentage to
    sew by: the body gives, this form does not, and the figure depends on how finely the cloth is worked out."""
    a, b = numbers(D), numbers(Q)
    soft = GIVES if D.rec["fabric"] in ("knit", "fleece") else 1.0
    more = {k: (v[0] - a["pull"].get(k, v)[0]) / soft for k, v in b["pull"].items()}
    out = []
    order = sorted(more, key=more.get, reverse=True)
    for k in order[:2]:
        if more[k] < LITTLE:
            break
        near = b["pull"][k]
        out.append("The %s pulls %s%s." % (k.lower(), "hard" if more[k] >= HARD else "a little", ", most near %s" % PLACES[near[1]] if near[1] and near[2] < 160 else ""))
    if not out:
        out.append("Nothing pulls more than standing.")
    up = {}
    for k, v in b["hems"].items():
        if k in a["hems"]:
            up.setdefault(k[0], []).append(a["hems"][k] - v)
    up = {k: float(np.max(v)) for k, v in up.items()}
    for k, words in (("hem", "The hem rises %.0f mm."), ("sleeve", "The sleeve ends %.0f mm higher on the arm."), ("leg", "The trouser leg ends %.0f mm higher on the leg.")):
        if up.get(k, 0) >= 15:
            out.append(words % (5 * round(up[k] / 5)))
    return out, dict(pull=more, up=up)


def reach(D, pose, steps=6, limit=HARD, tick=None):
    """Into a pose in steps, until a piece pulls hard: (how far, 0..1; the joint that moves most and its angle there; the piece, or None)."""
    J, S = joints(pose), joints("stand")
    Q, last = D, 0.0
    joint = max(((abs(J[s][k] - S[s][k]), s, k) for s in SIDES for k in STAND))
    before = 0.0
    for n in range(1, steps + 1):
        t = n / steps
        Q = move(Q, between(S, J, t), tick=tick, seconds=MOVE / steps * 1.5, rest=REST * 0.5)
        more = report(D, Q)[1]["pull"]
        k = max(more, key=more.get)
        if more[k] >= limit:                                          # between this step and the one before, in proportion
            t = last + (t - last) * (limit - before) / max(more[k] - before, 1e-9)
            return t, (joint[2], S[joint[1]][joint[2]] + t * (J[joint[1]][joint[2]] - S[joint[1]][joint[2]])), k
        last, before = t, max(0.0, more[k])
    return 1.0, (joint[2], J[joint[1]][joint[2]]), None


# ------------------------------------------------------------------ command line and self-test

def main(argv=None):
    ap = argparse.ArgumentParser(description="The garment on a body that moves (a preview; not compared with a sewn one).")
    ap.add_argument("garment", nargs="?", default="tee")
    ap.add_argument("--pose", default="arms_forward", help="one of %s, or a pose file (.json)" % ", ".join(POSES))
    ap.add_argument("--measurements", default=None)
    ap.add_argument("--reach", action="store_true", help="how far the movement goes before a piece pulls hard")
    ap.add_argument("--out", default=None, help="a picture (.png) or 3D file (.glb, .obj) of it")
    ap.add_argument("--film", action="store_true", help="the way there too, as an animation in the .glb")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    import wardrobe as W
    from drape import Drape
    if a.film and not (a.out or "").lower().endswith(".glb"):
        raise SystemExit("--film needs --out with a name that ends in .glb")
    try:
        pose = read(a.pose)[2] if a.pose.lower().endswith(".json") else joints(a.pose)
    except PoseError as ex:
        raise SystemExit("%s" % ex)
    raw, m = W.load_measurements(a.measurements or W.default_measurements())
    D = Drape(W.build_garment(a.garment, raw, m), Form(m)).run()
    if a.reach:
        if a.pose.lower().endswith(".json"):
            raise SystemExit("--reach takes one of the app's own poses")
        t, (joint, angle), piece = reach(D, a.pose)
        print("%s: %s" % (a.pose, "the %s pulls hard from %.0f degrees at the %s" % (piece.lower(), angle, joint.replace("arm_forward", "shoulder").replace("arm_out", "shoulder").replace("_", " "))
                          if piece else "all the way without pulling hard"))
        return 0
    if a.film:
        import view3d
        Q, parts, way = film(D, pose)
        print("\n".join(report(D, Q)[0] + problems(Q)))
        print("%s: %.1f s, %d moments, %.1f MB" % (view3d.glb(a.out, parts, way), way[0][-1], len(way[0]), os.path.getsize(a.out) / 1e6))
        return 0
    Q = move(D, pose)
    print("\n".join(report(D, Q)[0] + problems(Q)))
    if a.out:
        import view3d
        print(view3d.save(a.out, parts_of(Q)))
    return 0


def parts_of(Q):
    """[(name, points, directions, triangles, colour)] of a drape and its body, feet on the floor, for view3d.save."""
    import pane3d
    down = np.array([0.0, Q.form.drop() if isinstance(Q.form, Posed) else 0.0, 0.0])
    V, T, N = Q.form.mesh()
    nor = Q.normals()
    P, names = Q.drawn(Q.pos, nor) - down, [p.name for p in Q.G.pieces]
    of = np.array([names.index(p.inst.piece.name) for p in Q.panels])[Q.piece][Q.tri[:, 0]]
    return [("body", V - down, N, T, pane3d.SKIN_RGB)] + [(n, P, nor, Q.tri[of == i], pane3d.PALETTE[i % len(pane3d.PALETTE)]) for i, n in enumerate(names) if (of == i).any()]


def film(D, pose, tick=None):
    """The movement itself: (the drape at its end, its first moment as parts_of has it, (seconds, [[(points, directions)] of each later moment])), for view3d.glb.
    The skin is the standing one taken along (Posed.skin), so that every moment has the same points; in the fold of a joint it is not the true one."""
    import pane3d
    skin, stages, took = D.form.mesh(), [MOVE, REST * 0.6] + [REST * 0.4] * 4, []

    def shot(t, T, X):
        body = T.form if isinstance(T.form, Posed) else None
        V, N = body.skin(skin[0], skin[2]) if body else (skin[0], skin[2])
        nor, down = T.normals(X), np.array([0.0, body.drop() if body else 0.0, 0.0])
        took.append((t, [(V - down, N), (T.drawn(X[T.weld], nor) - down, nor)]))
    shot(0.0, D, D.welded)
    seen = [0, 0.0, "moving"]                                   # which stage, how far in it

    def look(tag, far, X, T):
        if tag != seen[2] or far <= seen[1]:
            seen[0] += 1
        seen[1:] = far, tag
        t = sum(stages[:seen[0]]) + far * stages[min(seen[0], len(stages) - 1)]
        if t - took[-1][0] >= (0.05 if tag == "moving" else 0.15) and t > took[-1][0]:
            shot(t, T, X * 1000)
        if tick is not None:
            tick(tag, far, X, T)
    Q = move(D, pose, tick=look)
    shot(max(sum(stages[:seen[0] + 1]), took[-1][0] + 0.05), Q, Q.welded)
    names = [p.name for p in Q.G.pieces]
    of = np.array([names.index(p.inst.piece.name) for p in Q.panels])[Q.piece][Q.tri[:, 0]]
    worn = [(i, n) for i, n in enumerate(names) if (of == i).any()]
    first = took[0][1]
    parts = [("body", *first[0], skin[1], pane3d.SKIN_RGB)] + [(n, *first[1], Q.tri[of == i], pane3d.PALETTE[i % len(pane3d.PALETTE)]) for i, n in worn]
    return Q, parts, ([t for t, _ in took], [[body] + [cloth] * len(worn) for _, (body, cloth) in took[1:]])


def _tape(P, s, part, at, axis, away=1.0):
    """How far it is round a limb, square to its bone at a place on it, mm: where rays from the bone first leave it. Only over the half that faces
    away from the fold of a bent joint (away: +1 the front, -1 the back): deep in a knee bend the calf lies on the thigh and there is no way between."""
    R, to, j = P.at[s, part]
    axis = np.asarray(axis, float)
    u = np.cross(axis, [0.0, 0.0, away])
    u /= np.linalg.norm(u)
    v = np.cross(axis, u)
    v *= np.sign(v[2]) * away
    ang, r = np.linspace(0, math.pi, 61), np.arange(0.0, 150.0, 2.0)
    ray = np.cos(ang)[:, None] * u + np.sin(ang)[:, None] * v
    X = ((at + r[None, :, None] * ray[:, None] - j).reshape(-1, 3) @ R.T + to) * (SIDES[s], 1.0, 1.0)
    d = P._limb(s, *(("upper", "fore") if part in ("upper", "fore") else ("thigh", "shin")), X, [])[0].reshape(61, -1)
    k = np.argmax(d > 0, axis=1)
    a, b = d[np.arange(61), k - 1], d[np.arange(61), k]
    return float(np.linalg.norm(np.diff((r[k - 1] + 2.0 * a / (a - b))[:, None] * ray, axis=0), axis=1).sum())


def _try(job):
    """One garment in one pose, in a process of its own: what the self-test needs of it."""
    import wardrobe as W
    from drape import Drape
    key, who, poses = job
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "%s_sample.json" % who))
    D = Drape(W.build_garment(key, raw, m), Form(m)).run()
    was, out = D.pos.copy(), {}
    again = poses[-1] == poses[0] and len(poses) > 1          # (the same one twice)
    first, played = None, None
    if again:                                                  # (the first time with every moment kept: looking on must not change what comes out)
        import tempfile

        import view3d
        Q, parts, way = film(D, poses[0])
        first = Q.pos
        with tempfile.TemporaryDirectory() as t:
            p = view3d.glb(os.path.join(t, "film.glb"), parts, way)
            size, ends = os.path.getsize(p), [view3d.read_glb(p, at) for at in (0.0, way[0][3], (way[0][3] + way[0][4]) / 2, way[0][4], way[0][-1])]
        far = lambda a, b: float(max(np.abs(x[1] - y[1]).max() for x, y in zip(a, b)))
        stood = {n: np.unique(np.asarray(T)) for n, _V, _N, T, _c in parts}
        off = max([np.abs(ends[0][k][1] - parts[k][1][stood[parts[k][0]]]).max() for k in range(len(parts))] +
                  [np.abs(ends[4][k][1] - way[1][-1][k][0][stood[parts[k][0]]]).max() for k in range(len(parts))])
        mid = max(np.abs(b[1] - (a[1] + c[1]) / 2).max() for a, b, c in zip(*ends[1:4]))
        played = dict(moments=len(way[0]), seconds=way[0][-1], rising=bool((np.diff(way[0]) > 0).all()), size=size, off=float(off), mid=float(mid), moved=far(ends[0], ends[4]))
    for k in poses[1:] if again else poses:
        Q = move(D, k)
        words, n = report(D, Q)
        out[k] = dict(words=words, wrong=problems(Q), numbers=n, seconds=Q.seconds, same=bool((D.pos == was).all()), finite=bool(np.isfinite(Q.pos).all()),
                      twice=float(np.abs(first - Q.pos).max()) if again and k == poses[0] else 0.0)
    return key, D.seconds, dict(out, film=played) if again else out


def selftest():
    import tempfile
    from concurrent.futures import ProcessPoolExecutor

    import live
    import wardrobe as W
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what), flush=True)

    def why(job):
        try:
            job()
        except PoseError as ex:
            return str(ex)
        return ""
    with live.one_thread(), ProcessPoolExecutor(4) as ex:
        garments = [ex.submit(_try, j) for j in (("tee", "mens", ["arms_forward", "arms_forward"]), ("shirt", "mens", ["arms_up"]), ("muslin_pants", "mens", ["sit"]), ("skirt", "womens", ["sit"]))]
        for who in ("mens", "womens"):
            _raw, m = W.load_measurements(os.path.join(PROJECT, "models", "%s_sample.json" % who))
            f = Form(m)
            V, _T, N = f.mesh()
            before = f.field.copy()
            P = Posed(f)
            d = np.abs(P.distance(V)[0])
            check(np.percentile(d, 99) < 0.6 and d.max() < 2.5 and (f.field == before).all(), "%s: standing it is the form itself (its skin within %.2f mm, %.1f at one place), and the form is not touched" % (
                who, np.percentile(d, 99), d.max()))
            tapes = {}
            for k in POSES:
                P.turn(k)
                tapes[k] = [_tape(P, s, *q) for s in SIDES for q in (("fore", P.joint + P.axis * (P.elbow_t + 90), P.axis, -1.0), ("shin", np.array([P.knee[0], P.knee[1] - 110, P.knee[2] - 10]), (0, -1.0, 0)),
                                                                     ("thigh", np.array([P.hip[0], P.knee[1] + 120, P.hip[2]]), (0, -1.0, 0)))]
            off = max(abs(a - b) for k in POSES for a, b in zip(tapes[k], tapes["stand"]))
            check(off < 1.5, "%s: forearm, calf and thigh are as large round in every pose (%.2f mm at most)" % (who, off))
            bones = []
            for k in POSES:
                P.turn(k)
                for s in SIDES:
                    bones.append([np.linalg.norm(P.at[s, "fore"][1] - P.at[s, "upper"][1]), np.linalg.norm(P.at[s, "shin"][1] - P.at[s, "thigh"][1])])
            check(np.ptp(np.array(bones), axis=0).max() < 1e-6, "%s: no bone gets longer or shorter" % who)
        P.turn("sit")
        V, T, N = P.mesh()
        edge = np.sort(np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), axis=1)
        check(np.abs(P.distance(V)[0]).max() < 2.0 and (np.unique(edge, axis=0, return_counts=True)[1] == 2).mean() > 0.999, "the skin of a sitting body is one closed surface")
        knee, hip = P.at["l", "shin"][1], P.hip
        check(abs(knee[1] - hip[1]) < 40 and knee[2] - hip[2] > 300 and P.drop() > 300, "sitting, the thigh is level in front of the hip, and the body comes down by %.0f mm" % P.drop())
        f2 = P.form.mesh()
        S = P.skin(f2[0], f2[2])[0]
        out = float(np.percentile(P.distance(S)[0], 98))        # (what lies inside the body, in the fold of a joint, is not seen)
        check(out < 6.0, "the skin taken along for a quick picture stands out from the true one by %.1f mm at most, but for a fiftieth of it" % out)
        P.turn("arms_up")
        hand = P.at["l", "fore"][0] @ (P.joint + P.axis * P.arm_len - P.elbow) + P.at["l", "fore"][1]
        check(hand[1] > P.hps + 300, "arms up, the wrist is %.0f mm above the shoulder" % (hand[1] - P.hps))
        was = P.at
        P.turn(between(joints("arms_up"), joints("stand"), 0.01))
        q = hand + [0, 0, 30.0]
        now = (P.at["l", "fore"][0] @ (was["l", "fore"][0].T @ (q - was["l", "fore"][1])) + P.at["l", "fore"][1])
        check(np.abs(P.drift(now[None], was)[0] - (now - q)).max() < 1e-6 and np.abs(P.drift(np.array([[0.0, P.waist, 200.0]]), was)).max() == 0, "the skin takes the cloth on an arm along, and none on the trunk")
        check("there is no pose" in why(lambda: joints("fly")) and "goes from" in why(lambda: joints({"knee": 200})) and "no joint" in why(lambda: joints({"tail": 1})) and "number" in why(
            lambda: joints({"hip": "x"})), "what a body cannot do is refused in words (%s)" % why(lambda: joints({"knee": 200})))
        with tempfile.TemporaryDirectory() as t:
            p = os.path.join(t, "step.json")
            write(p, "A step", "stride", "the hem")
            name, note, J = read(p)
            with open(p, "w") as fh:
                fh.write("[1, 2]")
            check(name == "A step" and note == "the hem" and J == joints("stride") and "pose file" in why(lambda: read(p)), "a pose is written to a file and read back; another file is refused")
        got = {k: (sec, out) for k, sec, out in (g.result() for g in garments)}
    F = got["tee"][1].pop("film")
    check(F["moments"] > 12 and F["rising"] and F["off"] < 0.01 and F["mid"] < 0.01 and F["moved"] > 200 and F["size"] < 15e6,
          "the movement in a .glb: %d moments in %.1f s, the first as it stands and the last as it ends (within %.4f mm), half way between two of them for the time between (%.1f MB)" % (
              F["moments"], F["seconds"], F["off"], F["size"] / 1e6))
    everything = [(g, k, r) for g, (_s, out) in got.items() for k, r in out.items()]
    check(all(r["finite"] and r["same"] and not r["wrong"] for _g, _k, r in everything), "the cloth goes along and comes to rest, and the standing garment stays as it was %s" % ([
        (g, k, r["wrong"]) for g, k, r in everything if r["wrong"]] or ""))
    check(max(r["twice"] for _g, _k, r in everything) == 0, "the same movement twice gives the same cloth, to the last digit")
    up, fwd, sit = got["shirt"][1]["arms_up"], got["tee"][1]["arms_forward"], got["muslin_pants"][1]["sit"]
    check(40 < up["numbers"]["up"]["hem"] < 220 and up["numbers"]["up"]["sleeve"] > 15, "arms up: %s" % " ".join(up["words"]))
    check(fwd["numbers"]["pull"]["BACK"] > fwd["numbers"]["pull"]["FRONT"], "arms forward, the back pulls more than the front: %s" % " ".join(fwd["words"]))
    check(sit["numbers"]["pull"]["BACK"] > 0.03 and sit["numbers"]["up"]["leg"] > 5, "sitting, the seat pulls and the trouser legs rise (%.0f mm): %s" % (sit["numbers"]["up"]["leg"], " ".join(sit["words"])))
    check(got["skirt"][1]["sit"]["numbers"]["up"]["hem"] > 20, "a skirt's hem rises when its wearer sits: %s" % " ".join(got["skirt"][1]["sit"]["words"]))
    print("POSES %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
