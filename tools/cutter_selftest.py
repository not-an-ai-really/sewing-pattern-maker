"""cutter_selftest.py - the machine files of real garments, read back and compared with the pieces (python tools\\cutter.py --selftest)."""
import os
import re
import sys
import tempfile
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import cutter
import pattern_doc
import pattern_io
import wardrobe as W

NS = {"s": "http://www.w3.org/2000/svg"}
bad = []
count = 0


def check(ok, words):
    global count
    count += 1
    print("  [%s] %s" % ("PASS" if ok else "FAIL", words))
    if not ok:
        bad.append(words)


def area(P):
    x, y = np.asarray(P, float).T
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def paths(root, layer):
    """The lines of a layer: [points]."""
    out = []
    for e in root.findall("s:g[@id='%s']/s:path" % layer, NS):
        for d in re.findall(r"M([^M]+)", e.get("d")):
            out.append(np.array([[float(v) for v in q.split()] for q in d.replace("Z", "").split("L")]))
    return out


def dist(ring, p):
    """How far a point is from a closed line."""
    return float(pattern_io._near(np.asarray(ring, float), np.array([p]))[0].min())


def inside(ring, pts):
    from matplotlib.path import Path
    return Path(ring).contains_points(pts)


def main():
    raw, m = W.load_measurements(os.path.join(cutter.PROJECT, "models", "womens_sample.json"))
    made = {}
    folds = halves = 0
    worst = 0.0
    from garments import BUILDERS
    for g in BUILDERS:                                          # every garment: whole pieces of twice the half's area
        G = made[g] = W.build_garment(g, raw, m)
        for pc in G.pieces:
            T = cutter.part(pc)
            if pc.fold:
                folds += 1
                halves += T.half is not None
                if T.half is None:
                    worst = max(worst, abs(abs(area(T.cutline)) / abs(area(pc.cutline)) - 2))
    check(folds > 40 and not halves and worst < 0.002,
          "%d pieces of %d garments cut on the fold are opened out: twice the half's area (to %.2f%%)" % (folds, len(made), worst * 100))

    G = made["shirt"]
    with tempfile.TemporaryDirectory() as td:
        svg, plt = cutter.write(G, td)
        text = open(svg, encoding="utf-8").read()
        root = ET.fromstring(text)
        vb = [float(v) for v in root.get("viewBox").split()]
        cut = paths(root, "cut")
        check(root.get("width") == "%.3fmm" % vb[2] and len(cut) == len(G.pieces) and "<text" not in text and "transform" not in text
              and "dash" not in text and [e.get("id") for e in root.findall("s:g", NS)] == ["check-100mm", "draw", "score", "notch", "cut"],
              "the SVG is in mm, its cut layer holds one line for each of the %d pieces, and no text, dashes or transforms" % len(cut))
        sq = paths(root, "check-100mm")[0]
        check(np.allclose(np.ptp(sq, axis=0), 100.0, atol=1e-6), "a square of 100 mm on a layer of its own")
        # a slit starts on the cut line and ends in the allowance, never at the stitching line
        far = []
        for a, b in paths(root, "notch"):
            ring = min(cut, key=lambda r: dist(r, a))
            far.append((dist(ring, a), float(np.hypot(*(b - a))), bool(inside(ring, [b])[0])))
        check(len(far) > 20 and max(f[0] for f in far) < 0.3 and max(f[1] for f in far) <= cutter.SLIT + 0.002 and all(f[2] for f in far),
              "%d notch slits start on the cut line (to %.2f mm) and go %.0f mm in at most" % (len(far), max(f[0] for f in far), cutter.SLIT))
        near = []
        for pc in G.pieces:
            T = cutter.part(pc)
            near += [dist(T.lines["DRAW"][0][0], b) for (_a, b), _c in T.lines["NOTCH"]]
        check(min(near) > cutter.SAFE - 0.5, "and stay %.1f mm or more from the stitching line" % min(near))
        # names and letters lie within their pieces
        out = 0
        for g, Gx in made.items():
            for pc in Gx.pieces:
                T = cutter.part(pc)
                n = {k: len(v) for k, v in T.lines.items()}
                ink = [p for p, _c in T.moved(0, 0)["DRAW"][n["DRAW"]:]]
                out += not ink or not inside(T.cutline, np.vstack(ink)).all()
        check(out == 0, "every piece's name lies inside it (%d garments, %d outside or too large)" % (len(made), out))

        P = cutter.read_hpgl(open(plt, encoding="ascii").read())
        rings = P[1]
        same = len(rings) == len(cut) and max(max(pattern_io.apart(a, b), pattern_io.apart(b, a)) for a, b in zip(rings, cut))
        turned = [np.sign(area(a)) == np.sign(area(b)) for a, b in zip(rings, cut)]
        check(same is not False and same < 0.03 and all(turned), "the HPGL has the same cut lines, to %.3f mm, and nothing is mirrored" % same)
        first = open(plt, encoding="ascii").read()
        check(first.rindex("SP1;") > first.index("SP2;") > first.index("SP4;") and first.endswith("SP0;\n"), "what is cut comes after what is drawn")

        # the cut file read by the importer: the same pieces, and the square is not one of them
        D = pattern_io.read(svg)
        R = pattern_io.build(D, layers=["CUT"])
        sizes = sorted(abs(area(pattern_doc.piece_from_doc(d).cutline)) for d in R.pieces)
        want = sorted(abs(area(c)) for c in cut)
        check(len(R.pieces) == len(cut) and np.allclose(sizes, want, rtol=1e-3) and abs(D.square * D.mm - 100) < 0.01,
              "read back as a pattern: %d pieces of the same size" % len(R.pieces))
        small = os.path.join(td, "small.svg")                   # as Illustrator's 72 dots for Inkscape's 96 would have it
        with open(small, "w", encoding="utf-8") as f:
            f.write(re.sub(r'width="([\d.]+)mm" height="([\d.]+)mm"', lambda q: 'width="%.3fmm" height="%.3fmm"' % (
                float(q[1]) * .75, float(q[2]) * .75), text, count=1))
        said = [n for n in pattern_io.load(small, layers=["CUT"]).notes if "CHECK THE SIZE" in str(n)]
        check(len(said) == 1 and "75.0 mm" in str(said[0]), "a file that another program made smaller is noticed by its square")

        # from the fabric: every copy, pairs mirrored, grain along the roll, nothing over anything else
        T = made["tee"]
        want = {pc.ref: sum(n for f, n, _h in pc.cuts if f == "self") for pc in T.pieces}
        S = cutter.sheets(cutter.parts(T, "self"), 1400, turn=False)
        got = {}
        for q, _dx, _dy in S[0].placed:
            got[q.ref] = got.get(q.ref, 0) + 1
        check(len(S) == 1 and {k: v for k, v in want.items() if v} == {k: v for k, v in got.items() if k != "check square"},
              "from the fabric: each piece as often as it is cut (%d in all)" % sum(want.values()))
        sleeves = [q for q, _x, _y in S[0].placed if "SLEEVE" in q.ref]
        check(len(sleeves) == 2 and np.sign(area(sleeves[0].cutline)) != np.sign(area(sleeves[1].cutline)), "the second sleeve is the mirror image of the first")
        tilted = [q.ref for gx in made.values() for q in cutter.parts(gx, cutter.fabrics(gx)[0]) if abs(q.up[0]) > 1e-6 or q.up[1] > 0]
        check(not tilted, "the grain of every piece of every garment runs along the roll")
        over = 0
        for A in (S, cutter.sheets(cutter.parts(G), 900)):
            L = [q.cutline + [x, y] for q, x, y in A[0].placed]
            over += sum(bool(inside(a, b).any()) for i, a in enumerate(L) for j, b in enumerate(L) if i != j)
            over += sum(p.min() < 0 or p[:, 0].max() > A[0].w or p[:, 1].max() > A[0].h for p in L)
        check(over == 0, "no piece lies on another or over the edge")

        # mats: as many as it takes, each with its square; too small a machine is refused with the size of the piece
        S = cutter.sheets(cutter.parts(G), 900, 800)
        refs = sorted(q.ref for s in S for q, _x, _y in s.placed if q.ref != "check square")
        check(len(S) > 1 and refs == sorted(pc.ref for pc in G.pieces) and all(s.h == 800 and any(q.ref == "check square" for q, _x, _y in s.placed) and
              all(q.bbox[3] + y <= 800 for q, _x, y in s.placed) for s in S), "mats of 900 x 800 mm: %d, each piece on one of them, a square on each" % len(S))
        try:
            cutter.sheets(cutter.parts(G), 305, 305)
            said = ""
        except cutter.CutError as ex:
            said = str(ex)
        check("too large for a machine that takes 305 x 305 mm" in said, "a mat that is too small is refused: %s" % said)
        cutter.write(G, td, length=800)
        one = set(os.listdir(td))
        cutter.write(G, td)
        check("shirt_cut_2.svg" in one and "shirt_cut.svg" not in one and "shirt_cut_2.svg" not in os.listdir(td) and "shirt_sheet_2.plt" not in os.listdir(td),
              "files of an earlier run with other mats do not stay behind")
    print("MACHINE FILES %s (%d checks)" % ("FAIL: %d" % len(bad) if bad else "PASS", count))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
