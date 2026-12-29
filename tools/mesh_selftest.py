"""mesh_selftest.py - OBJ out and scans in: a dress form saved as a scanner would, turned, in other units, and measured (python tools\\mesh.py --selftest)."""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import body3d
import mesh
import view3d
import wardrobe as W

bad = []
count = 0


def check(ok, words):
    global count
    count += 1
    print("  [%s] %s" % ("PASS" if ok else "FAIL", words))
    if not ok:
        bad.append(words)


def ply(path, V, F, kind="binary_little_endian", extra=False):
    """A PLY as scanning apps write them: colours or normals between the numbers, faces of any size."""
    e = {"binary_little_endian": "<", "binary_big_endian": ">"}.get(kind)
    head = ["ply", "format %s 1.0" % kind, "comment a scan", "element vertex %d" % len(V), "property float x", "property float y", "property float z"]
    head += ["property uchar red", "property uchar green", "property uchar blue"] * extra + ["element face %d" % len(F), "property list uchar int vertex_indices", "end_header"]
    with open(path, "wb") as f:
        f.write(("\n".join(head) + "\n").encode())
        for v in V:
            f.write(struct.pack(e + "3f", *v) + b"\x80\x70\x60" * extra if e else (" ".join("%.6g" % c for c in v) + " 128 112 96" * extra + "\n").encode())
        for t in F:
            f.write(struct.pack(e + "B%di" % len(t), len(t), *t) if e else ("%d %s\n" % (len(t), " ".join(map(str, t)))).encode())
    return path


def refused(fn, *a, **k):
    try:
        fn(*a, **k)
    except mesh.MeshError as ex:
        return str(ex)
    return "NOT REFUSED"


def main():
    _, m = W.load_measurements(os.path.join(mesh.PROJECT, "models", "womens_sample.json"))
    form = body3d.Form(m).with_head()
    V, T, N = form.mesh()
    V, T = np.asarray(V, float), np.asarray(T)
    with tempfile.TemporaryDirectory() as td:
        at = lambda n: os.path.join(td, n)
        parts = [("body", V, N, T, (0.8, 0.7, 0.6)), ("T-shirt \u00e9", V, N, T[: len(T) // 2], (0.1, 0.4, 0.9)), ("body", V, N, T[:9], (1, 0, 0)), ("nothing", V, N, T[:0], (0, 0, 0))]
        p = view3d.save(at("my outfit.obj"), parts)
        text = open(p, encoding="ascii").read()
        Q, F = mesh.read(p)
        names = [ln[2:] for ln in text.splitlines() if ln.startswith("o ")]
        lib = text.split("mtllib ")[1].split("\n")[0]
        used = {ln.split()[1] for ln in text.splitlines() if ln.startswith("usemtl")}
        have = {ln.split()[1] for ln in open(at(lib)).read().splitlines() if ln.startswith("newmtl")}
        check("units: m " in text and "Y is up" in text and "+Z" in text and names == ["body", "T-shirt__", "body_2"] and used == have == set(names),
              "an OBJ says its unit and axes, has an object and a colour for each part (%s), and its .mtl is found" % ", ".join(names))
        corner = np.abs(Q[F[: len(T)]] * 1000 - V[T]).max()
        check(len(F) == len(T) + len(T) // 2 + 9 and corner < 0.02, "every triangle comes back where it was, to %.3f mm" % corner)
        g = view3d.read_glb(view3d.save(at("o.glb"), parts[:1]))
        check(len(g) == 1 and len(g[0][2]) == len(T), "the same call writes a GLB when the name says so")

        # the form as scanners save bodies: other units, other axes, upside down, facing away
        want = {k: form.tape(k) for k in ("chest", "waist", "seat")}
        z_up = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float)
        x_up = np.array([[0, 1, 0], [1, 0, 0], [0, 0, -1]], float)
        away = np.diag([-1.0, 1, -1])
        down = np.diag([1.0, -1, -1])
        quads = [list(t) for t in T[:-40]] + [[t[0], t[1], t[2], t[2]] for t in T[-40:]]
        ways = [("OBJ, metres", at("a.obj"), "m", lambda P: P), ("binary PLY, millimetres, Z up", at("b.ply"), "mm", lambda P: P @ z_up.T + [300, -2000, 900]),
                ("binary PLY with colours, metres, facing away", at("c.ply"), "m", lambda P: P @ away.T), ("text PLY, centimetres, X up", at("d.ply"), "cm", lambda P: P @ x_up.T),
                ("big-endian PLY, inches, upside down", at("e.ply"), "in", lambda P: P @ down.T), ("PLY with faces of four corners", at("f.ply"), "m", lambda P: P)]
        for i, (what, path, unit, to) in enumerate(ways):
            P = to(V) / mesh.UNITS[unit]
            if path.endswith(".obj"):
                with open(path, "w") as f:
                    f.write("".join("v %.6f %.6f %.6f\n" % tuple(v) for v in P) + "".join("f %d/1/1 %d/2/2 %d\n" % tuple(t + 1) for t in T))
            else:
                ply(path, P, quads if i == 5 else T, ["", "binary_little_endian", "binary_little_endian", "ascii", "binary_big_endian", "binary_little_endian"][i], i in (2, 3))
            S = mesh.Scan(path, m["height"])
            rows, notes = mesh.compare(S, m)
            off = [abs(r[2] - want[k]) for r, k in zip(rows, ("chest", "waist", "seat"))]
            told = [n for n in notes if "only about right" in n]
            nose = S.V[S.V[:, 1] > 0.02 * S.H]
            same = np.abs(np.sort(S.V[:, 2] - S.V[:, 2].min()) - np.sort(V[:, 2] - V[:, 2].min())).max()
            check(S.unit == unit and abs(S.H - np.ptp(V[:, 1])) < 1 and max(off[1:]) < 12 and off[0] < 0.05 * want["chest"] and same < 2.5 and len(nose)
                  and len(notes) == len(told) == 1 and rows[0][4] and not rows[1][4],
                  "%s: upright, %.0f mm tall, facing us; waist and hips within %.0f mm of the form's own tape, the chest, where the arms join, within %.0f and said so" % (
                      what, S.H, max(off[1:]), off[0]))
        # it is turned, never mirrored: a mark on the left stays on the left
        q = V.copy()
        lump = (V[:, 0] > 0) & (V[:, 1] > form.waist - 30) & (V[:, 1] < form.waist + 30) & (np.abs(V[:, 0]) > 80) & (np.abs(V[:, 0]) < 200)
        q[lump, 0] += 40
        S = mesh.Scan(ply(at("g.ply"), q @ x_up.T / 1000, T), m["height"])
        near = np.abs(S.V[:, 1] - form.waist) < 25
        mid = S.V[near & (np.abs(S.V[:, 0]) < 260)]
        check(mid[:, 0].max() > -mid[:, 0].min() + 15, "a scan is turned, never mirrored: what is on the left stays there")
        # a scan with noise and holes, and another person's: said, not adapted
        R = np.random.default_rng(3)
        keep = R.random(len(T)) > 0.02
        S = mesh.Scan(ply(at("h.ply"), (V + R.normal(0, 1.5, V.shape)) / 1000, T[keep]), m["height"])
        rows, _n = mesh.compare(S, m)
        off = [abs(r[2] - want[k]) for r, k in zip(rows, ("chest", "waist", "seat"))]
        check(off[1] < 0.02 * want["waist"] and off[2] < 0.02 * want["seat"] and off[0] < 0.06 * want["chest"], "with holes and 1.5 mm of noise the girths still come within %s mm" % "/".join("%.0f" % v for v in off))
        rows, notes = mesh.compare(S, dict(m, waist_body=m["waist_body"] - 90, height=m["height"] - 80))
        check(any("Waist differs by" in n for n in notes) and any("tall" in n for n in notes), "a waist that is 9 cm off and a wrong height are said")
        before = dict(m)
        mesh.compare(S, m)
        check(m == before, "the person's measurements are not touched")
        P = view3d.save(at("both.glb"), mesh.parts_of(S, m))
        g = view3d.read_glb(P)
        check([q_[0] for q_ in g] == ["dress form", "scan"] and g[1][1][:, 0].min() > g[0][1][:, 0].max() + 200, "form and scan side by side in one 3D file")

        # what cannot be used
        open(at("p.ply"), "wb").write(open(at("b.ply"), "rb").read()[:5000])
        open(at("q.obj"), "w").write("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 9\n")
        open(at("r.obj"), "w").write("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\n")
        open(at("s.obj"), "w").write("v 0 0 0\nv 50000 0 0\nv 0 1 0\nv 0 0 1\nf 1 2 3\nf 1 2 4\n")
        open(at("t.ply"), "wb").write(b"solid something")
        open(at("u.stl"), "wb").write(b"solid something")
        open(at("v.obj"), "w").write("v 0 zero 0\n")
        ply(at("w.ply"), [(0, 0, 0)] * 5, [(0, 1, 2)])
        said = [refused(mesh.Scan, at(n)) for n in ("p.ply", "q.obj", "r.obj", "s.obj", "t.ply", "u.stl", "v.obj", "w.ply")]
        words = ["damaged", "not there", "only points", "no standing person", "not a PLY", "not an OBJ", "damaged", "no standing person"]
        check(all(w in s for w, s in zip(words, said)), "refused with words: %s" % "; ".join(s[:48] for s in said))
    print("3D FILES %s (%d checks)" % ("FAIL: %d" % len(bad) if bad else "PASS", count))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
