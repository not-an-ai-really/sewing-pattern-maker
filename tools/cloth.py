#!/usr/bin/env python3
"""
cloth.py - what a cloth weighs, how far it stretches and how stiff it is, from three tests at the kitchen table (IMPROVEMENTS_3D.md, 3D-12), as
the numbers the 3D view hangs it with.

  weight     a square of 10 x 10 cm on the kitchen scale: 1.5 g is 150 g/m2
  stretch    a strip 5 cm wide with two marks 10 cm apart, hung up with 500 g on it: how far apart the marks are now; once cut along the
             grain, once across
  stiffness  a strip 2.5 cm wide pushed over the edge of a table until its tip touches a line that goes 7 down for every 8 out
             (41.5 degrees): how far it sticks out. This is Peirce's test (1930), the one behind ASTM D1388

Garments whose cloth was not tested hang in their usual one (drape.FABRICS: our guesses). A tested stiffness goes into the drape as a stiffness of its own
(drape.Plates); the selftest lays the solver's strip over the edge of the same table. On the drape's mesh (a point every 17 mm) the strip agrees with the
test within 10 % where 50 to 150 mm stick out. Limper cloth than that folds more finely than the mesh can (up to about 25 % off), stiffer cloth comes out
about 15 to 20 % too limp.

    python tools\\cloth.py --weight 1.5 --along 103 --across 108 --overhang 45
    python tools\\cloth.py --selftest
"""
import argparse
import math
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

SLOPE = math.radians(41.5)
LOAD = 0.5 * 9.81                                             # N that hangs on the stretch strip
WIDE, MARKS = 0.05, 100.0                                     # its width (m) and the marks on it (mm)
FIELDS = ("weight", "along", "across", "overhang")            # as typed: grams of the square, mm between the marks, mm that stick out
LIMITS = {"weight": (0.3, 12.0), "along": (100.0, 250.0), "across": (100.0, 250.0), "overhang": (15.0, 200.0)}
WORDS = {"weight": "the weight of the square (g)", "along": "the marks after pulling, along the grain (mm)", "across": "the marks after pulling, across the grain (mm)",
         "overhang": "how far the strip sticks out (mm)"}
STIFFEST = 6000.0                                             # N/m: from there on the drape does not show the difference


# ------------------------------------------------------------------ from the table to the solver

def parse(fields):
    """The tests' numbers as typed ("1,5"): {name: number} of those that are filled in. ValueError says which one cannot be."""
    out = {}
    for k in FIELDS:
        t = str((fields or {}).get(k) or "").strip().replace(",", ".")
        if not t:
            continue
        lo, hi = LIMITS[k]
        try:
            v = float(t)
        except ValueError:
            v = -1.0
        if not lo <= v <= hi:
            raise ValueError("%s: a number from %g to %g." % (WORDS[k][0].upper() + WORDS[k][1:], lo, hi))
        out[k] = v
    return out


def numbers(fields):
    """What drape.FABRICS holds, of what was tested: weight in g/m2, stretch along and across in N/m, and reach, how far it sticks out in mm. What was not
    tested is left out: the garment's usual cloth fills it."""
    t = parse(fields)
    out = {}
    if "weight" in t:
        out["weight"] = 100.0 * t["weight"]
    for k in ("along", "across"):
        if k in t:
            out[k] = min(STIFFEST, LOAD / WIDE / max((t[k] - MARKS) / MARKS, 1e-3))
    if "overhang" in t:
        out["reach"] = t["overhang"]
    return out


def rigidity(overhang, weight):
    """Peirce's flexural rigidity in N m of a cloth of that weight (g/m2) that sticks out so far (mm): its weight times the cube of half of that."""
    return weight * 1e-3 * 9.81 * (overhang / 2000.0) ** 3


def of(raw, garment):
    """What a person's garment is sewn from, when it was chosen: (its name, numbers()), else (None, {})."""
    c = ((raw or {}).get("cloth") or {}).get(garment)
    if not isinstance(c, dict):
        return None, {}
    try:
        return str(c.get("name") or "") or None, numbers(c)
    except ValueError:
        return str(c.get("name") or "") or None, {}


# ------------------------------------------------------------------ the strip on the edge of the table, in the drape's own solver

def strip(n, weight, reach, across=False, stretch=3000.0):
    """A strip of n rows of the drape's mesh beyond the edge of the table, after the time a garment hangs: (how far it sticks out in mm, the angle down to its
    tip). reach: what its cloth was tested to stick out; across: cut the other way on the mesh. The row on the edge bends for half a row on either side of
    it, so the edge of the table is half a row before it."""
    import drape
    from drape import Drape, Plates, Springs, _edges
    H = drape.H
    step, off = (H, H * 0.866) if across else (H * 0.866, H)
    rows, wide = n + 3, 5
    P, T = [], []
    if not across:                                            # rows of the triangular grid lie across the strip
        for i in range(rows):
            for j in range(wide):
                P.append(((i - 2) * step, 0.0, (j + 0.5 * (i % 2)) * off))
        at = lambda i, j: i * wide + j
        for i in range(rows - 1):
            for j in range(wide - 1):
                a, b, c, d = at(i, j), at(i, j + 1), at(i + 1, j), at(i + 1, j + 1)
                T += [(a, b, c), (b, d, c)] if i % 2 == 0 else [(a, b, d), (a, d, c)]
    else:                                                     # or along it
        for j in range(wide):
            for i in range(rows):
                P.append(((i - 2 + 0.5 * (j % 2)) * step, 0.0, j * off))
        at = lambda i, j: j * rows + i
        for j in range(wide - 1):
            for i in range(rows - 1):
                a, b, c, d = at(i, j), at(i + 1, j), at(i, j + 1), at(i + 1, j + 1)
                T += [(a, b, c), (b, d, c)] if j % 2 == 0 else [(a, b, d), (a, d, c)]
    X, T = np.array(P) * 1e-3, np.array(T)
    E, opp, edge = _edges(T)
    area = 0.5 * np.linalg.norm(np.cross(X[T[:, 1]] - X[T[:, 0]], X[T[:, 2]] - X[T[:, 0]]), axis=1)
    mass = sum(np.bincount(T[:, k], area * weight * 1e-3 / 3, len(X)) for k in range(3))
    w = 1.0 / mass
    size = lambda q: np.linalg.norm(X[q[:, 0]] - X[q[:, 1]], axis=1)
    held = np.where(X[:, 0] <= 1e-6)[0]
    far = types.SimpleNamespace(distance=lambda Q: (np.full(len(Q), 1e3), np.zeros((len(Q), 3))))
    me = types.SimpleNamespace(form=far, FIRM=0, HELD=0.0, log=lambda s: None)
    h = dict(mass=mass, spr=Springs(E, size(E), np.full(len(E), 1.0 / (0.866 * stretch)), w, push=0.02), bend=Springs(opp, size(opp), np.full(len(opp), 1e4), w),
             plates=Plates(np.c_[edge, opp], len(X)), over=[], pins=[(int(i), X[i].copy()) for i in held], skin=np.zeros(len(X)), floor=np.full(len(X), -1e9))
    h["plates"].set(np.full((len(opp), 2), 0.5), np.full(len(opp), rigidity(reach, weight)), w)
    Y, V = X.copy(), np.zeros_like(X)
    for seconds, gravity, drag in ((1.6 * 0.6, 1.0, 1.5), (1.6 * 0.2, 1.0, 5.0), (1.6 * 0.2, Drape.LIGHT, 12.0)):      # (Drape.run's own)
        Y, V = Drape._stage(me, Y, V, h, seconds, gravity, drag, "hanging")
    tip = X[:, 0] > X[:, 0].max() - 0.6 * step * 1e-3
    p = Y[tip].mean(0)
    return (float(X[tip, 0].mean()) * 1000 + step / 2), math.atan2(-p[1], max(p[0] + step / 2000.0, 1e-9))


def _tested(job):
    """The cloth whose strip of n rows touches the line with its tip: (how far that strip sticks out, how far Peirce's formula says that cloth does). job:
    (rows, weight, across)."""
    n, weight, across = job
    lo, hi = 10.0, 400.0
    for _ in range(12):
        mid = math.sqrt(lo * hi)
        out, down = strip(n, weight, mid, across)
        lo, hi = (mid, hi) if down > SLOPE else (lo, mid)
    return out, math.sqrt(lo * hi)


def selftest():
    from concurrent.futures import ProcessPoolExecutor
    import drape
    import live
    import wardrobe as W
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    t = numbers(dict(weight="1,5", along="103", across=108, overhang="45"))
    check(abs(t["weight"] - 150) < 1e-6 and abs(t["along"] - 3270) < 1 and abs(t["across"] - 1226.25) < 0.1 and t["reach"] == 45.0,
          "the kitchen-table tests: 1.5 g a square is 150 g/m2; 3 and 8 mm longer under 500 g are %.0f and %.0f N/m" % (t["along"], t["across"]))
    said = []
    for bad in (dict(weight="0"), dict(along="90"), dict(overhang="abc")):
        try:
            numbers(bad)
        except ValueError as ex:
            said.append(str(ex))
    check(numbers({}) == {} and numbers(dict(weight=" ")) == {} and len(said) == 3 and "from 100 to 250" in said[1], "what is not filled in is left to the usual cloth; what cannot be says so")
    check(abs(rigidity(80, 380) * 1e6 - 238.6) < 0.5, "a denim of 380 g/m2 that sticks out 80 mm: %.0f uN m by Peirce's formula" % (rigidity(80, 380) * 1e6))
    good = [(n, w, a) for n, w in ((3, 120.0), (4, 380.0), (5, 200.0), (6, 380.0), (8, 250.0)) for a in (False, True)]      # 50 to 150 mm, both ways of the mesh
    jobs = good + [(n, 200.0, a) for n in (2, 11) for a in (False, True)]                                             # and what lies outside
    raw, m = W.load_measurements(os.path.join(HERE, "..", "models", "mens_sample.json"))
    soft, firm = (dict(raw, cloth={"skirt": dict(name=n, **f)}) for n, f in (("voile", dict(weight="0.8", overhang="30")), ("denim", dict(weight="3.8", overhang="85"))))
    with live.one_thread(), ProcessPoolExecutor(min(8, max(1, (os.cpu_count() or 4) - 2))) as ex:
        hung = [ex.submit(_hem, (cfg, m)) for cfg in (raw, soft, firm)]
        got = list(ex.map(_tested, jobs))
        hung = [h.result() for h in hung]
    off = [100 * (out / reach - 1) for out, reach in got]
    said = lambda qs: ", ".join("%.0f for %.0f mm" % q for q in qs)
    n = len(good)
    check(max(abs(q) for q in off[:n]) < 10.0, "the solver's own strip over the edge of the table sticks out as far as the cloth that was tested, within 10%% from 50 to 150 mm: %s" % said(got[:n]))
    check(max(abs(q) for q in off[n:]) < 30.0, "... and within 30%% where the mesh is too coarse or the cloth very stiff: %s" % said(got[n:]))
    check(of(firm, "skirt")[0] == "denim" and of(firm, "tee") == (None, {}) and of({"cloth": {"skirt": 3}}, "skirt") == (None, {}), "a garment knows what it is sewn from")
    check(hung[1][0] == "" == hung[2][0] and hung[2][1] < 0.9 * hung[1][1], "a skirt in stiff denim falls in shallower folds than in voile: its hem goes in and out by %.0f and %.0f mm (usual cloth %.0f)" % (
        hung[2][1], hung[1][1], hung[0][1]))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def _hem(job):
    """(what is wrong with it, how much deeper its hem's folds are than a smooth curve, mm) of a skirt."""
    import body3d
    import drape
    import wardrobe as W
    cfg, m = job
    D = drape.Drape(W.build_garment("skirt", cfg, m), body3d.Form(m)).run()
    low = D.pos[D.pos[:, 1] < D.pos[:, 1].min() + 25]
    a, r = np.arctan2(low[:, 0], low[:, 2]), np.hypot(low[:, 0], low[:, 2])
    o = np.argsort(a)
    a, r = a[o], r[o]
    F = np.c_[np.ones(len(a)), np.cos(a), np.sin(a), np.cos(2 * a), np.sin(2 * a)]
    left = r - F @ np.linalg.lstsq(F, r, rcond=None)[0]
    return "; ".join(D.problems()), float(np.percentile(left, 95) - np.percentile(left, 5))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for k in FIELDS:
        ap.add_argument("--" + k, help=WORDS[k])
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    try:
        t = numbers({k: getattr(a, k) for k in FIELDS})
    except ValueError as ex:
        ap.error(str(ex))
    if not t:
        ap.error("say what was tested")
    for k, unit in (("weight", "g/m2"), ("along", "N/m along the grain"), ("across", "N/m across it"), ("reach", "mm over the edge of the table")):
        if k in t:
            print("%8.0f %s" % (t[k], unit))
    if "reach" in t and "weight" in t:
        print("%8.0f uN m of stiffness" % (rigidity(t["reach"], t["weight"]) * 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
