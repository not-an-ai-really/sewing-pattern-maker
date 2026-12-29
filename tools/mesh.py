#!/usr/bin/env python3
"""
mesh.py - 3D files of other programs: OBJ out, and a body scan (OBJ or PLY) in, to compare (IMPROVEMENTS.md, 60).

    python tools\\outfits.py shirt jeans --out outfit.obj          # any 3D file this app saves can be .obj instead of .glb
    python tools\\mesh.py scan.ply --measurements models\\anna.json   # the scan's girths beside the measured ones
    python tools\\mesh.py scan.obj --measurements ... --out both.glb  # the dress form and the scan side by side (.glb .obj .png)
    python tools\\mesh.py --selftest

OBJ out: metres, Y up, the front to +Z, as in the GLB; an OBJ cannot say so itself, so the file's first lines do. One object for each
garment and part, colours in the .mtl beside it.

A scan is A REFERENCE ONLY. It is read, turned upright, put on the floor and measured like a person with a tape: the shortest way round
at chest, waist and hips. Nothing of it is kept, no pattern is drafted from it and the 3D view does not dress it: phone scans are good
to a centimetre or two at best, clothes and hair are part of them, and a tape in a hand presses where a scan does not. A number that is
far from the measured one is a reason to measure again (docs/3d_sources.md). Scans are not sent anywhere.
"""
import argparse
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

UNITS = {"m": 1000.0, "cm": 10.0, "mm": 1.0, "in": 25.4, "ft": 304.8}
EXTENSIONS = (".obj", ".ply")
MAX_BYTES = 600 * 1024 * 1024
MAX_POINTS = 6_000_000
HOLE = 60.0                      # mm: a gap in a section that is closed
TALL = (1200.0, 2300.0)          # mm: a standing adult


class MeshError(ValueError):
    pass


# ------------------------------------------------------------------ OBJ out

def _name(s, taken):
    base = s = "".join(c if c.isascii() and c.isalnum() or c in "-_" else "_" for c in s) or "part"
    n = 1
    while s in taken:
        n += 1
        s = "%s_%d" % (base, n)
    taken.add(s)
    return s


def write_obj(path, parts, unit="m"):
    """parts as for view3d.glb: [(name, points in mm, directions, triangles, colour)]. Writes the .mtl beside it."""
    k = 1 / UNITS[unit]
    mtl = os.path.splitext(path)[0] + ".mtl"
    out = ["# Sewing Pattern Maker", "# units: %s (1 unit = %g mm), Y is up, the front faces +Z" % (unit, UNITS[unit]),
           "mtllib %s" % os.path.basename(mtl).replace(" ", "_")]
    colours, taken, o = [], set(), 1
    for name, V, N, T, rgb in parts:
        used, T = np.unique(np.asarray(T), return_inverse=True)
        if not len(used):
            continue
        T = T.reshape(-1, 3) + o
        V = np.asarray(V, float)[used] * k
        N = np.asarray(N, float)[used]
        N = N / np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]
        name = _name(name, taken)
        out.append("o %s" % name)
        out += ["v %.6g %.6g %.6g" % tuple(v) for v in V]
        out += ["vn %.4f %.4f %.4f" % tuple(v) for v in N]
        out += ["usemtl %s" % name, "s 1"]
        out += ["f %d//%d %d//%d %d//%d" % (a, a, b, b, c, c) for a, b, c in T.tolist()]
        colours.append((name, rgb))
        o += len(used)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out) + "\n")
    with open(os.path.join(os.path.dirname(mtl), os.path.basename(mtl).replace(" ", "_")), "w", encoding="ascii", newline="\n") as f:
        f.write("".join("newmtl %s\nKd %.4f %.4f %.4f\nKs 0 0 0\nd 1\nillum 1\n\n" % (n, *[min(1.0, max(0.0, float(v))) for v in rgb]) for n, rgb in colours))
    return path


# ------------------------------------------------------------------ OBJ and PLY in

def _obj(raw):
    V, F = [], []
    for ln in raw.decode("utf-8", "replace").splitlines():
        if ln.startswith("v "):
            q = ln.split()
            V.append((float(q[1]), float(q[2]), float(q[3])))
        elif ln.startswith("f "):
            at = [int(q.split("/", 1)[0]) for q in ln.split()[1:]]
            at = [i - 1 if i > 0 else len(V) + i for i in at]
            F += [(at[0], at[j], at[j + 1]) for j in range(1, len(at) - 1)]
        if len(V) > MAX_POINTS or len(F) > 2 * MAX_POINTS:
            raise MeshError("it has more than %d million points" % (MAX_POINTS // 1_000_000))
    return np.array(V, float).reshape(-1, 3), np.array(F, int).reshape(-1, 3)


PLY = {"char": "i1", "int8": "i1", "uchar": "u1", "uint8": "u1", "short": "i2", "int16": "i2", "ushort": "u2", "uint16": "u2",
       "int": "i4", "int32": "i4", "uint": "u4", "uint32": "u4", "float": "f4", "float32": "f4", "double": "f8", "float64": "f8"}


def _ply(raw):
    end = raw.find(b"end_header")
    if end < 0 or end > 100_000:
        raise MeshError("its header has no end")
    body = raw.index(b"\n", end) + 1
    kind, parts = "", []                                  # [(element, how many, [(property, type or (count type, item type))])]
    for ln in raw[:end].decode("ascii", "replace").splitlines():
        q = ln.split()
        if q[:1] == ["format"]:
            kind = q[1]
        elif q[:1] == ["element"]:
            parts.append((q[1], int(q[2]), []))
        elif q[:1] == ["property"] and parts:
            parts[-1][2].append((q[-1], (PLY[q[2]], PLY[q[3]]) if q[1] == "list" else PLY[q[1]]))
    if any(not 0 <= n <= 2 * MAX_POINTS for _e, n, _p in parts):
        raise MeshError("it has more than %d million points" % (MAX_POINTS // 1_000_000))
    V, F = None, np.zeros((0, 3), int)
    fan = lambda f: [(f[0], f[j], f[j + 1]) for j in range(1, len(f) - 1)]
    if kind == "ascii":
        rows = iter(raw[body:].decode("ascii", "replace").split("\n"))
        for name, n, props in parts:
            take = [next(rows).split() for _ in range(n)]
            if name == "vertex":
                at = [[p for p, _t in props].index(a) for a in "xyz"]
                V = np.array([[float(q[i]) for i in at] for q in take], float).reshape(-1, 3)
            elif name == "face" and props and isinstance(props[0][1], tuple):
                F = np.array([t for q in take for t in fan([int(v) for v in q[1:1 + int(q[0])]])], int).reshape(-1, 3)
        return V, F
    end_ = {"binary_little_endian": "<", "binary_big_endian": ">"}.get(kind)
    if end_ is None:
        raise MeshError("its format %r is not known" % kind)
    for name, n, props in parts:
        lists = [t for _p, t in props if isinstance(t, tuple)]
        if not lists:
            dt = np.dtype([(p, end_ + t) for p, t in props])
            a = np.frombuffer(raw, dt, n, body)
            body += dt.itemsize * n
            if name == "vertex":
                V = np.stack([a[c].astype(float) for c in "xyz"], axis=1)
            continue
        # every face a triangle (as scanners write them): one block. Otherwise one by one
        dt = np.dtype([(p, end_ + t) if not isinstance(t, tuple) else (p, [("n", end_ + t[0]), ("v", end_ + t[1], (3,))]) for p, t in props])
        first = next(p for p, t in props if isinstance(t, tuple))
        if len(lists) == 1 and body + dt.itemsize * n <= len(raw):
            a = np.frombuffer(raw, dt, n, body)
            if (a[first]["n"] == 3).all():
                body += dt.itemsize * n
                if name == "face":
                    F = a[first]["v"].astype(int)
                continue
        faces = []
        for _ in range(n):
            for p, t in props:
                if isinstance(t, tuple):
                    c = int(np.frombuffer(raw, end_ + t[0], 1, body)[0])
                    body += np.dtype(t[0]).itemsize
                    if p == first:
                        faces += fan(np.frombuffer(raw, end_ + t[1], c, body).astype(int).tolist())
                    body += np.dtype(t[1]).itemsize * c
                else:
                    body += np.dtype(t).itemsize
        if name == "face":
            F = np.array(faces, int).reshape(-1, 3)
    return V, F


def read(path):
    """(points, triangles) of an OBJ or PLY file, in its own units and axes."""
    ext = os.path.splitext(path)[1].lower()
    if ext not in EXTENSIONS:
        raise MeshError("it is not an OBJ or PLY file")
    if os.path.getsize(path) > MAX_BYTES:
        raise MeshError("it is larger than %d MB; let the scanning app save it with fewer points" % (MAX_BYTES // 1024 // 1024))
    with open(path, "rb") as f:
        raw = f.read()
    if ext == ".ply" and not raw.startswith(b"ply"):
        raise MeshError("it is not a PLY file")
    try:
        V, T = _obj(raw) if ext == ".obj" else _ply(raw)
    except MeshError:
        raise
    except (ValueError, IndexError, KeyError, StopIteration, OverflowError, UnicodeError) as ex:
        raise MeshError("it is damaged or cut off (%s)" % (ex or type(ex).__name__))
    if V is None or len(V) < 4:
        raise MeshError("there are no points in it")
    if not len(T):
        raise MeshError("it holds only points, no surface; save it as a mesh in the scanning app")
    if not np.isfinite(V).all() or T.min() < 0 or T.max() >= len(V):
        raise MeshError("it is damaged: a face uses a point that is not there")
    return V, T


# ------------------------------------------------------------------ a scan

class Scan:
    """A body in this app's axes: mm, x across, y up from the floor, z to the front."""

    def __init__(self, path, height=None, unit=None):
        """height: the person's (mm), to tell the unit where more than one is possible."""
        self.path = path
        V, self.T = read(path)
        V = V[:, :]
        used = np.unique(self.T)
        lo, hi = V[used].min(axis=0), V[used].max(axis=0)
        up = int(np.argmax(hi - lo))
        tall = float((hi - lo)[up])
        if unit is None:
            fit_ = [(u, k) for u, k in UNITS.items() if TALL[0] <= tall * k <= TALL[1]]
            if not fit_:
                raise MeshError("the longest side is %.4g units, which is no standing person in metres, centimetres, millimetres or inches" % tall)
            unit = min(fit_, key=lambda q: abs(tall * q[1] - (height or 1700.0)))[0]
        self.unit = unit
        V = (V - (lo + hi) / 2) * UNITS[unit]
        # up is the longest side; of the other two, the wider one goes across. Which end is up, and the front, from the body itself
        rest = [i for i in range(3) if i != up]
        wide = max(rest, key=lambda i: (hi - lo)[i])
        deep = next(i for i in rest if i != wide)
        P = np.stack([V[:, wide], V[:, up], V[:, deep]], axis=1)
        if np.linalg.det(np.eye(3)[[wide, up, deep]]) < 0:          # (turned, never mirrored)
            P[:, 2] *= -1
        self.up = "XYZ"[up]
        H = tall * UNITS[unit]
        P[:, 1] += H / 2
        U = P[np.unique(self.T)]
        span = lambda lo_, hi_: float(np.ptp(U[(U[:, 1] > lo_ * H) & (U[:, 1] < hi_ * H), 0]) if ((U[:, 1] > lo_ * H) & (U[:, 1] < hi_ * H)).sum() > 3 else 0.0)
        if span(0.93, 1.0) > 1.15 * span(0.0, 0.06):                # the head is narrower than two feet stand
            P[:, 0] *= -1
            P[:, 1] = H - P[:, 1]
            U = P[np.unique(self.T)]
        foot, shin = U[U[:, 1] < 0.03 * H], U[(U[:, 1] > 0.07 * H) & (U[:, 1] < 0.12 * H)]
        ahead = float(((foot[:, 2].min() + foot[:, 2].max()) - (shin[:, 2].min() + shin[:, 2].max())) / 2) if len(foot) > 3 and len(shin) > 3 else 0.0
        self.sure = abs(ahead) > 15.0                               # toes point to the front
        if ahead < 0:
            P[:, 0] *= -1
            P[:, 2] *= -1
        self.V, self.H, self.kept = P, H, {}

    def loops(self, h):
        """The lines in which the plane at height h cuts the surface: [points (x, z)], the pieces that hang together."""
        y = self.V[:, 1] - h
        T = self.T
        s = y[T] > 0
        cut = T[(s.any(axis=1)) & (~s.all(axis=1))]
        if not len(cut):
            return []
        E = np.stack([cut, np.roll(cut, -1, axis=1)], axis=2).reshape(-1, 2)
        E = np.sort(E[(y[E[:, 0]] > 0) != (y[E[:, 1]] > 0)], axis=1)       # two edges of every triangle that is cut
        t = y[E[:, 0]] / (y[E[:, 0]] - y[E[:, 1]])
        P = self.V[E[:, 0]] + (self.V[E[:, 1]] - self.V[E[:, 0]]) * t[:, None]
        # (the same place counts as one point even where a scan has its surface in patches with points of their own)
        ids = np.unique(np.round(P[:, [0, 2]] / 0.5).astype(int), axis=0, return_inverse=True)[1].reshape(-1)
        up = np.arange(ids.max() + 1)

        def top(i):
            while up[i] != i:
                up[i] = up[up[i]]
                i = up[i]
            return i
        for a, b in ids.reshape(-1, 2):
            a, b = top(a), top(b)
            if a != b:
                up[a] = b
        # a hole in the surface leaves open ends: each belongs to the nearest one of another piece
        one = np.where(np.bincount(ids) == 1)[0]
        if 1 < len(one) < 2000:
            at = P[[int(np.argmax(ids == i)) for i in one]][:, [0, 2]]
            far = np.hypot(*(at[:, None] - at[None]).transpose(2, 0, 1))
            own = np.array([top(i) for i in one])
            far[own[:, None] == own[None]] = 1e9
            for i, j in enumerate(far.argmin(axis=1)):
                if far[i, j] < HOLE:
                    up[top(one[i])] = top(one[j])
        roots = np.array([top(i) for i in ids[::2]])
        t = np.linspace(0, 1, 6)[:, None]                          # (places along each side too: a section is a line, not its corners)
        S = P[:, [0, 2]].reshape(-1, 2, 2)
        return [(S[roots == r][:, None, 0] * (1 - t) + S[roots == r][:, None, 1] * t).reshape(-1, 2) for r in np.unique(roots)]

    def trunk(self, h):
        """The section of the trunk at height h: the loop nearest the middle, with whatever hangs together with it. Or None."""
        h = round(h)
        if h not in self.kept:
            L = [q for q in self.loops(h) if np.ptp(q[:, 0]) > 120 and np.ptp(q[:, 1]) > 80]
            self.kept[h] = min(L, key=lambda q: abs(q[:, 0].min() + q[:, 0].max()) - 0.5 * np.ptp(q[:, 0])) if L else None
        return self.kept[h]

    def tape(self, h):
        """(the shortest way round the trunk at height h in mm, were the arms joined to it there), or None. Where they are, the
        section ends as far out as the trunk does just below, where the arms come free: the girth is then about right, not measured."""
        from body3d import _hull_length
        q = self.trunk(h)
        if q is None:
            return None
        wide = np.ptp(q[:, 0])
        for d in range(10, 260, 10):
            below = self.trunk(h - d)
            if below is None:
                break
            w, mid = np.ptp(below[:, 0]), (below[:, 0].min() + below[:, 0].max()) / 2
            if abs(mid - (q[:, 0].min() + q[:, 0].max()) / 2) > 0.2 * w:
                break                                      # (one leg: the trunk ends here)
            if wide - w > 0.12 * w:                        # (a trunk does not grow so much in a centimetre: these are the arms)
                return float(_hull_length(q[np.abs(q[:, 0] - mid) <= w / 2])), True
            wide = w
        return float(_hull_length(q)), False

    def words(self):
        return "%s units, %s is up, %.0f mm tall, %d triangles%s" % (
            {"m": "metres as", "cm": "centimetres as", "mm": "millimetres as", "in": "inches as", "ft": "feet as"}[self.unit], self.up, self.H, len(self.T),
            "" if self.sure else "; which side is the front is a guess")


def compare(scan, m):
    """[(what, measured mm or None, on the scan mm or None, at this height, were the arms joined there)] and what to say about it."""
    import body3d
    form = body3d.Form(m)
    k = scan.H / form.H
    out = []
    for name, key, full in (("Chest / bust", "chest", True), ("Waist", "waist", False), ("Hips", "seat", True)):
        want = {"chest": max(m.get("chest") or 0, m.get("bust") or 0), "waist": m.get("waist_body"), "seat": m.get("seat")}[key] or None
        at = form.levels[key] * k
        got = [(scan.tape(at + d), at + d) for d in range(-40, 41, 10)]
        got = [(q[0], h, q[1]) for q, h in got if q]
        free = [q for q in got if not q[2]]
        best = (max if full else min)(free or got) if got else (None, at, False)      # a tape finds the fullest place, or the narrowest
        out.append((name, want) + best)
    notes = []
    if m.get("height") and abs(scan.H - m["height"]) > 30:
        notes.append("the scan is %.0f mm tall, the person %.0f: shoes, hair, or a scan of the wrong scale" % (scan.H, m["height"]))
    for name, want, got, _h, arms in out:
        if arms:
            notes.append("%s is only about right: the arms touch the body there; scan with the arms held away" % name)
        if want and got and abs(got - want) > (max(25.0, 0.04 * want) if not arms else max(50.0, 0.07 * want)):
            notes.append("%s differs by %.0f mm: measure it again before you believe either (arms that touch the body, clothes and the pose all count)" % (name, got - want))
        if got is None:
            notes.append("%s could not be found on the scan" % name)
    return out, notes


def parts_of(scan, m, gap=250.0):
    """The dress form and the scan beside it, as parts for view3d.save."""
    import body3d
    import pane3d
    V, T, N = body3d.Form(m).with_head().mesh()
    P = scan.V.copy()
    P[:, 0] += V[:, 0].max() - P[:, 0].min() + gap
    a, b, c = (P[scan.T[:, i]] for i in range(3))
    f = np.cross(b - a, c - a)
    nor = np.zeros_like(P)
    for i in range(3):
        np.add.at(nor, scan.T[:, i], f)
    return [("dress form", V, N, T, pane3d.SKIN_RGB), ("scan", P, nor, scan.T, (0.55, 0.62, 0.70))]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scan", nargs="?", help="a body scan: .obj or .ply")
    ap.add_argument("--measurements", default=os.path.join(PROJECT, "models", "measurements.json"))
    ap.add_argument("--unit", choices=list(UNITS), help="the scan's unit (default: the one in which it is a person)")
    ap.add_argument("--out", help="the dress form and the scan side by side: .glb, .obj or .png")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        import mesh_selftest
        return mesh_selftest.main()
    if not args.scan:
        ap.error("name a scan")
    import wardrobe as W
    try:
        m = W.load_measurements(args.measurements)[1]
        S = Scan(args.scan, m.get("height"), args.unit)
        print("read in " + S.words())
        rows, notes = compare(S, m)
        for name, want, got, h, arms in rows:
            print("  %-14s measured %s   scan %s   at %.0f mm%s" % (name, "%5.0f" % want if want else "    -", "%5.0f" % got if got else "    -", h, " (about)" if arms else ""))
        for n in notes:
            print("NOTE " + n)
        print("A scan is a reference only: nothing is drafted from it.")
        if args.out:
            import view3d
            print("wrote " + view3d.save(args.out, parts_of(S, m)))
    except (OSError, ValueError) as ex:
        print("ERROR: %s" % ex)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
