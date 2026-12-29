#!/usr/bin/env python3
"""pattern_io_selftest.py - what pattern_io.py makes of files: those of other programs (tests/formats), this app's own
SVG, DXF and AAMA of every garment read back, curves against their formulas, files that are broken or made to do harm,
and imported pieces taken through saving, building and printing. Its parts run side by side.

    python tools/pattern_io.py --selftest
    python tools/pattern_io_selftest.py [part ...]
"""
import json
import math
import os
import random
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import pattern_doc  # noqa: E402
import pattern_io as io  # noqa: E402

FORMATS = os.path.join(io.PROJECT, "tests", "formats")
TRIPS = 4                                   # the garments read back in so many parts


def _area(P_):
    from drafting import signed_area
    return abs(signed_area([np.asarray(p, float) for p in P_]))


def _try(fn):
    """(result, the error in words or None)"""
    try:
        return fn(), None
    except Exception as ex:                              # noqa: BLE001 - which one it was is what is tested
        return None, ex


# ------------------------------------------------------------------ files of other programs

def corpus():
    out = []
    with open(os.path.join(FORMATS, "expected.json"), encoding="utf-8") as f:
        cases = json.load(f)["cases"]
    for c in cases:
        D, ex = _try(lambda: io.read(os.path.join(FORMATS, c["file"])))
        R = None
        if ex is None:
            R, ex = _try(lambda: io.build(D, **c.get("options", {})))
        name = c["file"] + (" %s" % json.dumps(c["options"]) if c.get("options") else "")
        bad = []
        if "needs_scale" in c:
            if not isinstance(ex, io.NeedsScale):
                bad.append("it had to ask for the scale, not: %r" % (ex or "read"))
            else:
                got = {w: (a, b) for w, _k, a, b in ex.choices}
                bad += ["%s: %s" % (w, got.get(w)) for w, q in c["needs_scale"].items() if w not in got or np.abs(np.subtract(got[w], q)).max() > 0.5]
        elif "error" in c:
            if not isinstance(ex, io.FormatError) or c["error"] not in str(ex):
                bad.append("refused with %r" % ex)
        elif ex is not None:
            bad.append(repr(ex))
        else:
            if [d["name"] for d in R.pieces] != [q["name"] for q in c["pieces"]]:
                bad.append("pieces %s" % [d["name"] for d in R.pieces])
            for d, q in zip(R.pieces, c["pieces"]):
                pc = pattern_doc.piece_from_doc(d)
                C = np.asarray(pc.cutline, float)
                have = {"cuts": [list(t) for t in pc.cuts], "notches": len(pc.notches), "lines": len(pc.lines)}
                bad += ["%s %s: %s" % (d["name"], k, v) for k, v in have.items() if k in q and q[k] != v]
                num = {"size": np.ptp(C, axis=0), "area": _area(C) / 100, "sa": (min(pc.sa), max(pc.sa)),
                       "grain": np.hypot(*(np.asarray(pc.grain[1]) - pc.grain[0])),
                       "fold": np.hypot(*(np.asarray(pc.fold[0][1]) - pc.fold[0][0])) if pc.fold else 0.0}
                slack = {"size": 0.1, "area": 0.05, "sa": 1.0, "grain": 0.1, "fold": 0.1}
                bad += ["%s %s: %s" % (d["name"], k, np.round(v, 2)) for k, v in num.items() if k in q and np.abs(np.subtract(v, q[k])).max() > slack[k]]
                bad += ["%s: %s" % (d["name"], w) for w in pattern_doc.validate_piece(d)]
            said = "\n".join(R.words())
            bad += ["does not say: %s" % w for w in c.get("says", []) + c.get("dropped", []) if w not in said]
            got = {n: w for n, w, _p in R.refused}
            bad += ["refused %s" % got for n, w in c.get("refused", {}).items() if w not in got.get(n, "")] + (
                ["refused %s" % got] if set(got) != set(c.get("refused", {})) else [])
            R2 = io.build(D, **c.get("options", {}))
            if json.dumps(R2.pieces) != json.dumps(R.pieces) or R2.words() != R.words():
                bad.append("a second time it is different")
        out.append(("%s%s" % (name, ": " + "; ".join(bad[:4]) if bad else ""), not bad))
    return out


# ------------------------------------------------------------------ this app's own files, read back

def trip(part, body="womens_sample.json", keys=None):
    """Every garment as SVG, DXF and AAMA, read back: the same pieces, to 0.1 mm."""
    import wardrobe
    import export
    import aama
    from garments import BUILDERS
    raw, m = wardrobe.load_measurements(os.path.join(io.PROJECT, "models", body))
    n, worst, bad = 0, 0.0, []
    with tempfile.TemporaryDirectory() as td:
        for g in (keys or list(BUILDERS)[part::TRIPS]):
            G = wardrobe.build_garment(g, raw, m)
            for kind, write in (("svg", export.write_svg), ("dxf", export.write_dxf), ("aama", aama.write)):
                p = os.path.join(td, "x." + ("svg" if kind == "svg" else "dxf"))
                write(G, p)
                R = io.load(p)
                n += 1
                by = {d["id"]: d for d in R.pieces}
                if R.dropped or R.refused or len(by) != len(G.pieces):
                    bad.append("%s %s: %d of %d pieces, left out %s, refused %s" % (g, kind, len(by), len(G.pieces), dict(R.dropped), [q[:2] for q in R.refused]))
                for pc in G.pieces:
                    if pc.id not in by:
                        continue
                    q = pattern_doc.piece_from_doc(by[pc.id])
                    off = -np.asarray(pc.cutline, float).min(axis=0)
                    A = lambda P_: np.asarray(P_, float) + off
                    far = max(io.apart(q.cutline, A(pc.cutline)), io.apart(q.seam, A(pc.seam)))
                    worst = max(worst, far)
                    wrong = [w for w, a, b in (
                        ("name", q.name, pc.name.upper()), ("folds", len(q.fold), len(pc.fold)),
                        ("notches", sorted((str(t), d2) for _p, t, d2 in q.notches), sorted((str(t), d2) for _p, t, d2 in pc.notches)),
                        ("cuts", q.cuts if kind != "aama" else 0, pc.cuts if kind != "aama" else 0),
                        ("lines", len(q.lines) if kind != "aama" else 0, len(pc.lines) if kind != "aama" else 0),
                        ("words", len(q.texts) if kind != "aama" else 0, len(pc.texts) if kind != "aama" else 0)) if a != b]
                    for (a, b), (c, d) in zip(q.fold, pc.fold):
                        c, d = A([c])[0], A([d])[0]
                        if min(max(np.hypot(*(a - c)), np.hypot(*(b - d))), max(np.hypot(*(a - d)), np.hypot(*(b - c)))) > 0.5:
                            wrong.append("the fold's place")
                    if far > 0.1:
                        wrong.append("%.2f mm off" % far)
                    if wrong:
                        bad.append("%s %s %s: %s" % (g, kind, pc.id, ", ".join(wrong)))
    return [("%d files of this app read back (%s): the same pieces, folds, notches and words; %.3f mm off at most%s" % (
        n, body.split("_")[0], worst, "; ".join([""] + bad[:4])), not bad and n > 0)]


# ------------------------------------------------------------------ curves and lines

def curves():
    out, rnd, rng = [], random.Random(3), np.random.default_rng(3)
    # S and T begin at the point itself after any other command (SVG 2, 9.3.6); flags of an arc may stand without spaces
    first = lambda d: np.round(io.svg_path(d)[0][1][-1][1], 6).tolist()
    a = io.svg_path("M0 0a5 5 0 0110 0")[0][1]
    b = io.svg_path("M 0 0 A 5 5 0 0 1 10 0")[0][1]
    out.append(("path commands: S and T after other ones, reflected after their own, arc flags without spaces, relative moves",
                first("M0 0 L10 0 T20 10") == [10, 0] and first("M0 0 C0 10 10 10 10 0 T20 0") == [10, 0]
                and first("M0 0 L10 0 S15 10 20 0") == [10, 0] and first("M0 0 C0 10 10 10 10 0 S20 5 20 0") == [10, -10]
                and np.allclose(a[-1][-1], b[-1][-1]) and len(a) == len(b)
                and [s[0].tolist() for s in io.svg_path("m1 1h2v2zm5 5h1v1z")] == [[1, 1], [6, 6]]))
    # arcs: every point on the ellipse that the numbers say, the right one of the four
    worst = 0.0
    for _ in range(300):
        rx, ry, phi = rnd.uniform(5, 90), rnd.uniform(5, 90), rnd.uniform(-180, 180)
        c, t0, dt = rng.uniform(-50, 50, 2), rnd.uniform(0, 6.28), rnd.uniform(0.2, 6.0) * rnd.choice((1, -1))
        f = math.radians(phi)
        R = np.array([[math.cos(f), -math.sin(f)], [math.sin(f), math.cos(f)]])
        at = lambda t: c + R @ np.array([rx * math.cos(t), ry * math.sin(t)])
        p, q = at(t0), at(t0 + dt)
        start, segs, _ = io.svg_path("M %r %r A %r %r %r %d %d %r %r" % (*p.tolist(), rx, ry, phi, abs(dt) > math.pi, dt > 0, *q.tolist()))[0]
        P_ = np.vstack([[start]] + io._flat(start, segs, 0.001))
        u = (P_ - c) @ R
        ang = np.unwrap(np.arctan2(u[:, 1] / ry, u[:, 0] / rx))
        worst = max(worst, abs(np.hypot(u[:, 0] / rx, u[:, 1] / ry) - 1).max() * min(rx, ry), abs((ang[-1] - ang[0]) - dt) * rx)
    out.append(("300 arcs lie on their ellipse and go the right way round (%.4f mm off at most)" % worst, worst < 0.01))
    # splines, against the definition of the basis functions
    def exact(C, U, W, k, u):
        def N(i, j):
            if j == 0:
                return 1.0 if U[i] <= u < U[i + 1] or (u == U[-1] and U[i] < U[i + 1] == U[-1]) else 0.0
            a_ = (u - U[i]) / (U[i + j] - U[i]) * N(i, j - 1) if U[i + j] > U[i] else 0.0
            return a_ + ((U[i + j + 1] - u) / (U[i + j + 1] - U[i + 1]) * N(i + 1, j - 1) if U[i + j + 1] > U[i + 1] else 0.0)
        w = np.array([N(i, k) for i in range(len(C))]) * W
        return w @ C / w.sum()
    worst = 0.0
    for n in range(40):
        k = 1 + n % 5
        m = k + 1 + int(rng.integers(0, 6))
        C = np.cumsum(rng.uniform(-60, 90, (m, 2)), axis=0)
        W = rng.uniform(0.5, 3, m) if n % 3 == 0 else np.ones(m)
        U = [0.0] * (k + 1) + sorted(rng.uniform(0.05, 0.95, m - k - 1).tolist()) + [1.0] * (k + 1)
        start, segs, rough = io._spline(dict(ctrl=C.tolist(), knots=U, weights=W.tolist() if n % 3 == 0 else [], degree=k, fit=[]))
        P_ = np.vstack([[start]] + io._flat(start, segs, 0.005))
        Q = np.array([exact(C, U, W, k, u) for u in np.linspace(0, 1, 60)])
        ab = np.diff(P_, axis=0)
        t = np.clip(((Q[:, None] - P_[:-1]) * ab).sum(2) / np.maximum((ab * ab).sum(1), 1e-18), 0, 1)
        worst = max(worst, np.sqrt(((P_[:-1] + ab * t[..., None] - Q[:, None]) ** 2).sum(2)).min(1).max())
    out.append(("40 splines, straight to 5th degree, with and without weights: %.4f mm from their formula at most" % worst, worst < 0.05))
    # a bulge of 1 is half a circle, of tan(a / 4) an arc of a
    q = io._flat(io.P(0, 0), io._bulge(io.P(0, 0), io.P(10, 0), 1.0), 0.001)
    far = abs(np.hypot(*(np.vstack(q) - [5, 0]).T) - 5).max()
    low = np.vstack(q)[:, 1].min()
    out.append(("a polyline's bulge of 1 is half a circle on the right-hand side", far < 0.01 and abs(low + 5) < 0.01))
    return out


def joiner():
    """Loose lines that make outlines: the way round the outside, whatever hangs on it or crosses inside."""
    from matplotlib.path import Path

    def line(*p):
        s = io.Shape("path", is_=None)
        s.start, s.segs = np.array(p[0], float), [("L", np.array(q, float)) for q in p[1:]]
        return s
    loops = lambda sh: (lambda m, o: (sorted(round(_area([J.start] + [q[-1] for q in J.segs[:-1]])) for J in m), len(o)))(*io._chain(sh, 1.0, 0.1))
    sq = lambda x, y, a: [line((x, y), (x + a, y)), line((x + a, y), (x + a, y + a)), line((x, y + a), (x + a, y + a)), line((x, y + a), (x, y))]
    a = sq(0, 0, 100)
    want = [([10000], 0), ([10000], 1), ([10000], 1), ([10000], 1), ([2500, 10000], 0), ([2500, 10000], 1), ([2500, 10000], 1), ([15000], 1)]
    got = [loops(q) for q in (a, a + [line((100, 0), (0, 0))], a + [line((0, 0), (50, 40), (100, 100))], a + [line((100, 0), (60, 50))],
                              a + sq(100, 100, 50), a + sq(200, 0, 50) + [line((100, 0), (200, 0))], a + sq(20, 20, 50) + [line((0, 0), (20, 20))],
                              a + [line((100, 0), (150, 0)), line((150, 0), (150, 100)), line((150, 100), (100, 100))])]
    out = [("loose lines: a side drawn twice, a line across, a loose end, two outlines at one corner or tied together, a shared side%s" % (
        "" if got == want else ": %s" % got), got == want)]
    r, bad, n, t0 = random.Random(1), 0, 0, time.time()
    while n < 1500 and time.time() - t0 < 10:
        n += 1
        w = r.randint(1, 6)
        cells = {(r.randrange(w), r.randrange(w)) for _ in range(r.randint(1, 14))}
        E = {e for x, y in cells for e in (((x, y), (x + 1, y)), ((x + 1, y), (x + 1, y + 1)), ((x, y + 1), (x + 1, y + 1)), ((x, y), (x, y + 1)))}
        sh = [line(*[np.array(p) * 30.0 for p in e][::r.choice((1, -1))]) for e in sorted(E)]
        r.shuffle(sh)
        m, o = io._chain(sh, 1.0, 0.1)
        P_ = [np.array([J.start] + [q[-1] for q in J.segs[:-1]]) for J in m]
        bad += not (all(any(Path(q).contains_point((x * 30 + 15, y * 30 + 15)) for q in P_) for x, y in cells)
                    and sum(len(J.segs) for J in m) + len(o) == len(sh) and all(len({tuple(p) for p in q}) == len(q) for q in P_))
    out.append(("%d random maps of lines: every field is inside an outline, no line is used twice (%d wrong)" % (n, bad), not bad and n > 200))
    th = np.linspace(0, 2 * math.pi, 10001)
    P_ = np.column_stack([np.cos(th), np.sin(th) * 0.7]) * 500
    sh = [line(p, q) if r.random() < 0.5 else line(q, p) for p, q in zip(P_, P_[1:])]
    r.shuffle(sh)
    t0 = time.time()
    m, o = io._chain(sh, 1.0, 0.1)
    out.append(("an outline of 10000 short lines in no order is one outline (%.1f s)" % (time.time() - t0), len(m) == 1 and not o))
    return out


# ------------------------------------------------------------------ files that are broken, or made to do harm

SVG = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" width="100mm" height="100mm" viewBox="0 0 100 100">%s</svg>'


def hostile():
    laughs = "".join('<!ENTITY a%d "%s">' % (i, "&a%d;" % (i - 1) * 10) for i in range(1, 12))
    uses = "".join('<g id="u%d">%s</g>' % (i, '<use xlink:href="#u%d"/>' % (i - 1) * 10) for i in range(1, 8))
    dxf = lambda *q: "\n".join(["0", "SECTION", "2", "ENTITIES"] + [str(v) for v in q] + ["0", "ENDSEC", "0", "EOF"]) + "\n"
    ring = "\n".join("0 SECTION 2 BLOCKS 0 BLOCK 2 A 0 INSERT 2 A 0 INSERT 2 A 0 INSERT 2 A 0 LINE 8 0 10 0 20 0 11 5 21 5 0 ENDBLK 0 ENDSEC "
                     "0 SECTION 2 ENTITIES 0 INSERT 2 A 0 ENDSEC 0 EOF".split(" "))
    files = {
        "empty.svg": "", "cut_short.svg": SVG[:60], "a_web_page.svg": "<html><body>404</body></html>",
        "laughs.svg": '<!DOCTYPE svg [<!ENTITY a0 "ha">%s]>' % laughs + SVG % "<text>&a11;</text>",
        "copies.svg": SVG % ('<g id="u0"><path d="M0 0h9v9z"/></g>' + uses),
        "deep.svg": SVG % ("<g>" * 5000 + '<path d="M0 0h50v50z"/>' + "</g>" * 5000),
        "endless_number.svg": SVG % '<path d="M0 0H1e999V50Z"/>',
        "bad_path.svg": SVG % '<path d="M 10 10 L 20 banana Z"/>', "no_move.svg": SVG % '<path d="L 5 5 Z"/>',
        "bad_transform.svg": SVG % '<g transform="matrix(1,2)"><path d="M0 0h50v50z"/></g>',
        "flat.svg": SVG % '<g transform="scale(0)"><path d="M0 0h50v50z"/></g>',
        "itself.svg": SVG % '<g id="s"><use xlink:href="#s"/></g>',
        "words.dxf": "hello\nworld\nthis is no drawing\n", "binary.dxf": b"AutoCAD Binary DXF\r\n\x1a\x00" + bytes(200), "a_dwg.dxf": b"AC1032" + bytes(200),
        "cut_short.dxf": dxf(0, "LINE", 10, 1, 20)[:40], "bad_number.dxf": dxf(0, "LINE", 8, 0, 10, "x1", 20, 0, 11, 5, 21, 5),
        "not_a_number.dxf": dxf(0, "CIRCLE", 8, 0, 10, "nan", 20, 0, 40, "inf"), "itself.dxf": ring, "pages.pdf": b"%PDF-1.7", "picture.png": b"\x89PNG"}
    bad, slow = [], 0.0
    with tempfile.TemporaryDirectory() as td:
        for name, data in files.items():
            p = os.path.join(td, name)
            with open(p, "wb") as f:
                f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
            t0 = time.time()
            R, ex = _try(lambda: io.load(p, mm=1.0))
            slow = max(slow, time.time() - t0)
            if not isinstance(ex, io.FormatError):
                bad.append("%s: %r" % (name, ex if ex is not None else "%d pieces" % len(R.pieces)))
        out = [("%d broken or harmful files are refused, each with a reason (the slowest after %.1f s)%s" % (
            len(files), slow, "; ".join([""] + bad)), not bad and slow < 20)]
        p = os.path.join(td, "ok.svg")
        with open(p, "w") as f:
            f.write(SVG % '<path d="M0 0h50v50h-50z"/>')
        wrong = [_try(lambda: io.load(p, **kw))[1] for kw in (dict(mm=0), dict(mm=float("nan")), dict(mm=-1), dict(allowance=-5), dict(allowance=500),
                                                             dict(allowance=40), dict(layers=["no such"]), dict(roles={"": "hat"}))]
        R = io.load(p, allowance=40)
        out.append(("a scale of nothing, an allowance there is no room for, a layer or role that does not exist",
                    all(isinstance(w, io.FormatError) for i, w in enumerate(wrong) if i != 5) and wrong[5] is None
                    and not R.pieces and "no room" in R.refused[0][1]))
    return out


# ------------------------------------------------------------------ in the app

def used():
    """Imported pieces on the board: saved, built, printed, exported again, at the size they had in the file."""
    import designer
    import freeform_edit
    import wardrobe
    import export
    import paper
    out = []
    raw, m = wardrobe.load_measurements(os.path.join(io.PROJECT, "models", "womens_sample.json"))
    R = io.load(os.path.join(FORMATS, "freesewing_style.svg"))
    M = designer.Model(json.loads(json.dumps(raw)), m, "custom")
    names = M.import_pieces(R.pieces)
    again = M.import_pieces(R.pieces)
    at = [d["name"] for d in M.freeform["pieces"]]
    M.step()
    out.append(("two pieces imported are one step to undo; imported again they get names of their own (%s)" % ", ".join(again),
                names == ["FRONT", "POCKET"] and again == ["FRONT 2", "POCKET 2"] and at == names + again
                and [d["name"] for d in M.freeform["pieces"]] == names))
    before = json.dumps(M.freeform)
    crossed = dict(R.pieces[1], name="BAD", path=None, seam=[[0, 0], [100, 100], [100, 0], [0, 100]], sa=[0] * 4, edges=["a"] * 4)
    _, ex = _try(lambda: M.import_pieces([R.pieces[0], crossed]))
    out.append(("one that cannot be cut: none of them is put on the board", isinstance(ex, ValueError) and json.dumps(M.freeform) == before))
    M.commit()
    kept = json.loads(json.dumps(M.raw))
    G = wardrobe.build_garment("custom", kept, m)
    far = [io.apart(pc.cutline, pattern_doc.piece_from_doc(d).cutline) for pc, d in zip(G.pieces, R.pieces)]
    out.append(("saved, opened again and built: the cut lines are the file's (%.3f mm)" % max(far), len(far) == 2 and max(far) < 0.01))
    with tempfile.TemporaryDirectory() as td:
        p = os.path.join(td, "back.svg")
        export.write_svg(G, p)
        R2 = io.load(p)
        far = [io.apart(pattern_doc.piece_from_doc(a).cutline, pattern_doc.piece_from_doc(b).cutline) for a, b in zip(R2.pieces, R.pieces)]
        pdf = os.path.join(td, "custom.pdf")
        rep = paper.write_garment_pdf(G, td, "letter")
        pdfs = [os.path.join(a, f) for a, _d, fs in os.walk(td) for f in fs if f.endswith(".pdf")]
        out.append(("exported and imported once more: the same (%.3f mm); a PDF of it is written" % max(far),
                    max(far) < 0.01 and R2.pieces[0]["cuts"] == R.pieces[0]["cuts"] and bool(pdfs) and os.path.getsize(pdfs[0]) > 2000 and rep is not None and pdf is not None))
    # everything Make writes, for a pattern of imported pieces: also one with darts, buttonholes and marks of any style
    import freeform
    for f in ("inkscape_layers.svg", "aama_inches.dxf", "cad_blocks_mm.dxf"):
        M = designer.Model(json.loads(json.dumps(raw)), m, "custom")
        M.import_pieces(io.load(os.path.join(FORMATS, f), allowance=10).pieces)
        M.edit_freeform(freeform.add_internal_line, M.freeform["pieces"][0]["name"], [[40, 60], [80, 90]], style="no such style")
        darts = [pc.name for pc in M.G.pieces if freeform.dart_lines(pc)]
        with tempfile.TemporaryDirectory() as td:
            got, ex = _try(lambda: wardrobe.write_garment(M.G, td, log=lambda s: None))
            names = sorted(os.listdir(os.path.join(td, "pieces"))) if os.path.isdir(os.path.join(td, "pieces")) else []
            pdf, ex2 = _try(lambda: paper.write_garment_pdf(M.G, td, "letter"))
            out.append(("%s: Make writes its %d pieces, the layout, the booklet and the PDF%s%s" % (
                f, len(M.G.pieces), ", with the dart of %s" % darts[0] if darts else "", "".join(": %r" % e for e in (ex, ex2) if e)),
                ex is None and ex2 is None and len(names) >= len(M.G.pieces) and (f != "inkscape_layers.svg" or darts == ["SKIRT FRONT"])))
    M = designer.Model(json.loads(json.dumps(raw)), m, "custom")
    M.import_pieces(io.load(os.path.join(FORMATS, "crosswise_fold.svg")).pieces)
    _, ex = _try(lambda: wardrobe.garment_layouts(M.G))
    M.remove_freeform_piece("YOKE")
    lay, ex2 = _try(lambda: wardrobe.garment_layouts(M.G))
    out.append(("a fold across the grain: the layout says that, and not that the piece is too large; along it there is one",
                ex is not None and "does not run along its grain" in str(ex) and ex2 is None and bool(lay)))
    # a cut line of its own goes along when the piece is moved or mirrored, and gives way when the outline is changed
    d = next(q for q in io.load(os.path.join(FORMATS, "inkscape_layers.svg")).pieces if q["name"] == "POCKET")
    d = pattern_doc.give_cut(d, d.get("cut") or pattern_doc.piece_from_doc(d).cutline)
    mir = freeform_edit.mirror_doc(d)
    M2 = [np.asarray(q["cut"], float) for q in (d, mir)]
    moved = freeform_edit.move_anchor(d, 0, [5, 5]) if hasattr(freeform_edit, "move_anchor") else None
    out.append(("a file's own cut line is mirrored with its piece, and worked out anew when a corner is moved",
                bool(mir.get("explicit_cut")) and abs(_area(M2[0]) - _area(M2[1])) < 0.01 and (moved is None or not moved.get("explicit_cut"))))
    # on the projector: at true size
    ok, n = True, 0
    for f, kw in (("inkscape_layers.svg", {}), ("cad_blocks_mm.dxf", {}), ("aama_inches.dxf", {})):
        R = io.load(os.path.join(FORMATS, f), **kw)
        for (arr, mpp, _box, name), d in zip(io.items(R), R.pieces):
            C = np.asarray(pattern_doc.piece_from_doc(d).cutline, float)
            arr, mpp = io.picture(dict(d, notches=[]))       # (a notch goes on past the cut line)
            ys, xs = np.nonzero(arr[:, :, 0])
            ok &= abs(np.ptp(xs) * mpp - np.ptp(C[:, 0])) < 1.2 and abs(np.ptp(ys) * mpp - np.ptp(C[:, 1])) < 1.2 and d["name"] in name
            n += 1
    out.append(("%d imported pieces drawn for the projector are as large as in the file" % n, ok and n == 7))
    import keystone
    a = keystone.live_items([os.path.join(FORMATS, "sizes_in_layers.svg")], show=["Size 10"])
    b, ex = _try(lambda: keystone.live_items([os.path.join(FORMATS, "cad_lines_r12.dxf")]))
    c = keystone.live_items([os.path.join(FORMATS, "cad_lines_r12.dxf")], scale=25.4)
    out.append(("keystone.py live: one size of an SVG; a DXF without units is asked about, and shown with --file-unit",
                len(a) == 1 and "SIZE 10" in a[0][3] and isinstance(ex, io.NeedsScale) and len(c) == 1 and b is None))
    return out


PARTS = dict([("corpus", corpus), ("curves", curves), ("joiner", joiner), ("hostile", hostile), ("used", used)])


def run(part):
    t0 = time.time()
    if part.startswith("trip"):
        k = int(part[4:])
        got, ex = _try(lambda: trip(k) if k < TRIPS else trip(0, "mens_sample.json", ["blouse", "shirt", "sport_coat", "winter_coat"]))
    else:
        got, ex = _try(PARTS[part])
    if ex is not None:
        import traceback
        got = [("%s stopped: %s" % (part, "".join(traceback.format_exception(ex))), False)]
    return part, time.time() - t0, got


def main(argv=None):
    parts = [p for p in (argv if argv is not None else sys.argv[1:]) if not p.startswith("-")] or (
        ["trip%d" % k for k in range(TRIPS + 1)] + list(PARTS))
    ok, n = True, 0
    with ProcessPoolExecutor(max(1, min(len(parts), (os.cpu_count() or 2) // 2, 8))) as ex:
        for part, took, got in ex.map(run, parts):
            for words, good in got:
                print("  [%s] %s" % ("PASS" if good else "FAIL", words))
                ok &= bool(good)
                n += 1
    print("PATTERN IMPORT %s (%d checks)" % ("PASS" if ok else "FAIL", n))
    return 0 if ok else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
