#!/usr/bin/env python3
"""
shapes_selftest.py - necklines, flat collars, legs, skirts and full sleeves: every shape a garment can be given.

    python tools\\shapes_selftest.py

On twelve made-up bodies (sweep.bodies) every shape is drafted, bare armed and lined too, and goes through the checks of the sweep; on
the sample people it is measured whether each is what its name says, whether the finished measurements in the booklet are those of the
pieces, and whether the 3D view sews and hangs what these shapes brought with them (a V-neck's band, wide legs, a hood without a corner,
a gathered sleeve cap, a flat collar that must not turn up, a skirt on a bodice).
"""
import concurrent.futures
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import assemble3d  # noqa: E402
import design  # noqa: E402
import finished  # noqa: E402
import fit  # noqa: E402
import sweep  # noqa: E402
import wardrobe as W  # noqa: E402
from drafting import hip_depth, plen, unit  # noqa: E402
from garments import BUILDERS  # noqa: E402

MODELS = os.path.join(HERE, "..", "models")
SHAPES = ("neck", "leg", "shape", "front")
FULL = ("puff", "bell", "bishop")                    # the sleeves that are gathered or flared
FLAT = ("flat", "flat_point")                        # the collars that lie flat round a neckline
FACING_LEAST = 33.0          # mm: a neck facing narrower than this rolls out


def shapes():
    """[(garment, {option: value})]: each shape that is not the garment's own form, and with bare arms and a lining where it has them."""
    out = []
    for g, rows in design.OPTIONS.items():
        own = {r[0]: r for r in rows}
        for k in SHAPES:
            for v, _ in own[k][4] if k in own else ():
                if v == own[k][3]:
                    continue
                more = [{}]
                if "sleeves" in own and "none" in dict(own["sleeves"][4]):
                    more.append({"sleeves": "none"})
                if "lining" in own:
                    more.append({"lining": "body" if "body" in dict(own["lining"][4]) else "full"})
                out += [(g, dict({k: v}, **e)) for e in more]
        for v in FLAT:
            if "collar" in own and v in dict(own["collar"][4]):
                out += [(g, {"collar": v, "lining": l, "sleeves": s}) for l, s in (("none", "short"), ("full", "short"), ("body", "none"))]
        for v in FULL:
            if "sleeves" in own and v in dict(own["sleeves"][4]):
                out += [(g, {"sleeves": v, "lining": l}) for l in ("none", "full")]
    return out


def made(garment, options, person="womens_sample", more=None):
    raw, m = W.load_measurements(os.path.join(MODELS, person + ".json"))
    raw = dict(raw, **(more or {}), design={garment: {"options": options}})
    return W.build_garment(garment, raw, dict(m, **(more or {})))


def piece(G, name):
    return next(pc for pc in G.pieces if pc.name == name)


def pull(garment, name, edge, mm, options=None, person="mens_sample", corner=False):
    """A garment with one whole edge pulled out by mm, as the design window does it, and as it was. corner: the corner where that edge begins
    is taken instead, and pulled as far along both of its edges' ways out."""
    import edges
    raw, m = W.load_measurements(os.path.join(MODELS, person + ".json"))
    G0 = made(garment, options or {}, person)
    R = edges.rim(piece(G0, name))
    k = next(k for k, ns in enumerate(R.names) if edge in ns)
    q = R.S[R.spans[k]]
    at, d = edges.along(q, edges.arcs(q), edges.arcs(q)[-1] / 2)[0], R.out(k) * mm
    if corner:
        at, d = q[0], d + R.out((k - 1) % len(R.spans)) * mm
    e = {"piece": name, "at": [float(v) for v in at], "d": [float(v) for v in d], "r": 120.0, "move": "fit", "grab": "corner" if corner else "edge"}
    return G0, W.build_garment(garment, dict(raw, design={garment: {"options": options or {}, "edits": [e], "link": True}}), m)


def off_x(pc, letter, edge, end):
    """How far a notch is from the end of an edge where another edge (`end`) begins, along the stitching line."""
    run = max(pc.edge_runs(edge), key=plen)
    meets = [np.asarray(q, float) for r in pc.edge_runs(end) for q in (r[0], r[-1])]
    run = run if min(np.hypot(*(run[0] - q)) for q in meets) < min(np.hypot(*(run[-1] - q)) for q in meets) else run[::-1]
    p = next(q for q, l, _ in pc.notches if l == letter)
    return design._on_run_k(run, p)[0]


def pleated(check):
    """The pleated trouser front: the waist and the back as without, more room over the seat, the pleat on the crease and into the waistband."""
    for g in ("pants", "shorts"):
        A, B = made(g, {}, "mens_sample"), made(g, {"front": "pleats"}, "mens_sample")
        a, b, fr = dict(A.finished), dict(B.finished), piece(B, "FRONT")
        x, w = fr.pleat
        crease = next((q[0][0] for q, st in fr.lines if st == "crease"), x)
        same = max(np.abs(np.asarray(piece(A, n).seam) - np.asarray(piece(B, n).seam)).max() for n in ("WAISTBAND LEFT", "WAISTBAND RIGHT", "FLY FACING"))
        more = fr.edge_len("waist") - piece(A, "FRONT").edge_len("waist")
        check(abs(a["waist"] - b["waist"]) < 0.1 and 30 < b["seat"] - a["seat"] < 70 and abs(x - crease) < 0.5 and abs(more - w) < 0.5 and same < 0.01
              and "Pleated" in B.blurb and any("pleat" in s["title"].lower() for s in B.steps),
              "%s with pleats: %.0f mm of cloth in each, on the crease; the waist is the same, the seat %.0f mm wider" % (g, w, b["seat"] - a["seat"]))
        views = [preview_width(G) for G in (A, B)]
        check(abs(views[0] - views[1]) < 1.0, "in the sketch the pleats of the %s are folded at the waist (%.0f and %.0f mm wide)" % (g, *views))
    import drape
    form = drape.Form(W.load_measurements(os.path.join(MODELS, "mens_sample.json"))[1])
    said = drape.Drape(made("pants", {"front": "pleats", "lining": "full"}, "mens_sample"), form).run().problems()
    check(not said, "pleated trousers, lined, hang on the body %s" % said)


def preview_width(G):
    """How wide the trousers are at the waist in the sketch."""
    import preview
    h = preview._Half(piece(G, "FRONT"))
    return 2 * float(h.T(min((q for q in piece(G, "POCKET SIDE PIECE").seam), key=lambda q: (round(q[1], 3), q[0])))[0])


def sewn_on(check):
    """After a pull a waistband, a collar stand, a hood is as long as what it is sewn to, and its notches are where the seams are."""
    out = []
    for g, o, back in (("pants", {}, "BACK"), ("pants", {"front": "pleats"}, "BACK"), ("jeans", {}, "BACK YOKE")):
        for name, edge, mm in (("FRONT", "side", 15), ("FRONT", "side", 40), ("BACK", "side", -10), ("FRONT", "pocket opening", 15), ("FRONT", "pocket opening", -10)):
            G0, G = pull(g, name, edge, mm, o)
            fr, bk, sd, a, b = (piece(G, n) for n in ("FRONT", back, "POCKET SIDE PIECE", "WAISTBAND LEFT", "WAISTBAND RIGHT"))
            dart = next(np.asarray(q, float) for q, st in bk.lines if st == "dart" and len(q) == 3)
            behind = bk.edge_len("waist") - float(np.hypot(*(dart[2] - dart[0])))
            xs = lambda pc: [q[0] for r in pc.edge_runs("waist") for q in r]
            half = behind + max(xs(fr)) - min(xs(sd)) - (fr.pleat[1] if o else 0.0)                 # (the front's waist is level)
            low = max((q for r in fr.edge_runs("pocket opening") for q in (r[0], r[-1])), key=lambda q: q[1])
            p = [next(q for q, l, _ in piece(G, n).notches if l == "P") for n in ("POCKET SIDE PIECE", "POCKET BAG UNDER", "POCKET BAG FACING")]
            off = dict(left=a.edge_len("waist seam") - half, right=b.edge_len("waist seam") - 40.0 - half, finished=(dict(G.finished)["waist"] - 2 * half) / 2,
                       side_left=off_x(a, "W", "waist seam", "cb end") - behind, side_right=off_x(b, "W", "waist seam", "cb end") - behind,
                       front=off_x(b, "N", "waist seam", "front end") - 40.0, pocket=max(float(np.hypot(*(q - low))) for q in p))
            out += ["%s %s %s %s %+d: %s %+.1f" % (g, o, name, edge, mm, k, v) for k, v in off.items() if abs(v) > 1.5]
            # (a bag's side has 15 mm, its bottom 10: where the one becomes the other the allowance is between the two)
            out += [x for pc in G.pieces for x in sweep.piece_problems(G, pc) if not ("BAG" in pc.name and "allowance" in x)]
            out += assemble3d.seam_graph_problems(G) + [x for x in G.design_notes if x not in G.wear_notes]
    check(not out, "trousers pulled at the side or the pocket: both halves of the waistband fit, its notches are at the side seam and the centre front, the "
                   "pocket's pieces have their notch where its edge ends %s" % out[:4])
    out = []
    for g, band, end, body in (("shirt", "COLLAR STAND", "cb", "YOKE"), ("vest", "STAND COLLAR", "cb", "BACK"), ("jacket", "COLLAR", "cb", "BACK"), ("hoodie", "HOOD", None, "FRONT"),
                               ("winter_coat", "HOOD", None, "FRONT")):
        for name in {body, "FRONT"}:
            G0, G = pull(g, name, "neck", 15 if name == body else -10)
            pc = piece(G, band)
            run = max(pc.edge_runs("neck"), key=plen)
            s = design._on_run_k(run, next(q for q, l, _ in pc.notches if l == "E"))[0]
            want = piece(G, body).edge_len("neck") if body != "FRONT" else piece(G, "FRONT").edge_len("neck")
            off = min(abs(s - want), abs(plen(run) - s - want))
            if off > 1.5:
                out.append("%s, %s pulled: %.1f mm" % (g, name, off))
    for g, name in (("tee", "BACK"), ("tee", "FRONT"), ("sweatshirt", "BACK")):
        G0, G = pull(g, name, "neck", 15)
        for X in (G0, G):
            fr, bk = piece(X, "FRONT"), piece(X, "BACK")
            q = next(q for q, l, _ in fr.notches if l == "Q")
            run = max(fr.edge_runs("neck"), key=plen)
            s = design._on_run_k(run, q)[0]
            s = s if abs(run[0][0]) < abs(run[-1][0]) else plen(run) - s
            if abs(s - (fr.edge_len("neck") + bk.edge_len("neck")) / 2) > 1.0:
                out.append("%s, %s pulled: the quarter mark %.1f mm" % (g, name, s - (fr.edge_len("neck") + bk.edge_len("neck")) / 2))
    check(not out, "a neckline pulled: the quarter marks of a knit neckline are at its quarters, the shoulder notch of collar stand, collar and hood is where the shoulder seam is %s" % out)


def folded(check):
    """A band that is folded in half stays a rectangle with its fold in the middle, whichever edge or corner of it is pulled."""
    out = []
    for g, o, name, long_, end in (("tee", {"sleeves": "long_band"}, "SLEEVE BAND", "sleeve edge", "end"), ("hoodie", {}, "HEM BAND", "long edge", "side"),
                                   ("sweatshirt", {}, "NECKBAND", "long edge", "cb end"), ("pants", {}, "WAISTBAND LEFT", "waist seam", "cb end"),
                                   ("jeans", {}, "WAISTBAND LEFT", "waist seam", "front end")):
        for edge, corner_, mm in ((long_, False, 10), (long_, False, -6), (end, False, 10), (long_, True, 8), (end, True, -6)):
            G0, G = pull(g, name, edge, mm, o, corner=corner_)
            pc, was = piece(G, name), piece(G0, name)
            S, S0 = np.asarray(pc.seam, float), np.asarray(was.seam, float)
            fold = next(float(q[0][1]) for q, st in pc.lines if st == "fold")
            wide = float(np.ptp(S[:, 1])) - float(np.ptp(S0[:, 1]))
            off = {"fold": fold - float(S[:, 1].min() + S[:, 1].max()) / 2, "wider": wide - (0.0 if edge == end and not corner_ else 2 * mm),
                   "corners": max(min(float(np.hypot(*(S - q).T).min()) for q in [c]) for c in [(x, y) for x in (S[:, 0].min(), S[:, 0].max()) for y in (S[:, 1].min(), S[:, 1].max())])}
            off["ends"] = max(abs(plen(r) - float(np.ptp(S[:, 1]))) for r in pc.edge_runs(end))       # (straight, not to and fro)
            bad = ["%s %.1f" % (k, v) for k, v in off.items() if abs(v) > 0.6] + assemble3d.seam_graph_problems(G)
            if g in ("pants", "jeans"):                          # (both halves still fit the trousers, the lap is what it was)
                lap = [piece(X, "WAISTBAND RIGHT").edge_len("waist seam") - piece(X, "WAISTBAND LEFT").edge_len("waist seam") for X in (G0, G)]
                both = [piece(X, "WAISTBAND LEFT").edge_len("waist seam") for X in (G0, G)]
                bad += ["%s %.1f" % (k, v) for k, v in (("lap", lap[1] - lap[0]), ("band", both[1] - both[0])) if abs(v) > 0.6]
            out += ["%s %s, %s%s %+d: %s" % (g, name, edge, " corner" if corner_ else "", mm, x) for x in bad]
    G0, G = pull("pants", "WAISTBAND LEFT", "waist seam", 10)
    got = dict(G.finished)["outseam incl. waistband"] - dict(G0.finished)["outseam incl. waistband"]
    check(not out and abs(got - 10.0) < 0.6, "a folded band pulled by an edge or a corner: its two halves stay the same, its ends as long as each other, "
                                             "and a waistband 10 mm wider makes the trousers 10 mm longer, not 20 (%+.1f) %s" % (got, out[:4]))


def waist_line(check):
    """The dress with a waist seam pulled: the finished waist is what the pieces measure with the darts closed, and its lining goes along."""
    from finished import Pieces
    out = []
    for shape in ("waist_gathered", "waist_flared"):
        for name, edge, mm in (("FRONT", "waist", 15), ("BACK", "waist", -10), ("FRONT", "side", 15), ("SKIRT FRONT", "waist", 10), ("SKIRT BACK", "side", -10),
                               ("SKIRT FRONT", "hem", 15), ("BACK", "cb", -8), ("FRONT", "neck", -5)):
            _G0, G = pull("dress", name, edge, mm, {"shape": shape, "lining": "full"}, person="womens_sample")
            T = Pieces(G, False)
            closed = lambda n: T.long(T.get(n), "waist") - T.darts(T.get(n), "waist")
            bad = {"finished waist": dict(G.finished)["waist"] - 2 * (closed("FRONT") + closed("BACK"))}
            for n in ("FRONT", "BACK"):
                bad["%s lining, waist" % n] = closed(n + " LINING") - closed(n)
                bad["skirt %s lining, waist" % n] = T.long(T.get("SKIRT %s LINING" % n), "waist") - T.long(T.get("SKIRT " + n), "waist")
                bad["skirt %s lining, side" % n] = T.long(T.get("SKIRT %s LINING" % n), "side") - T.long(T.get("SKIRT " + n), "side") + 25.0
            out += ["%s %s %s %+d: %s %+.1f" % (shape, name, edge, mm, k, v) for k, v in bad.items() if abs(v) > 1.5]
            out += [x for pc in G.pieces for x in sweep.piece_problems(G, pc)] + assemble3d.seam_graph_problems(G)
            out += ["%s %s %s %+d: %s" % (shape, name, edge, mm, x) for x in G.design_notes if x not in G.wear_notes]
    check(not out, "a dress with a waist seam pulled at waist, sides, hem, back and neck: the finished waist is that of the pieces, the lining goes along %s" % out[:4])


def on_body(case):
    """Every shape on one body: [what is wrong]."""
    lab, mm, cfg = case
    out = []
    for g, o in shapes():
        raw = dict(mm)
        raw.update(cfg)
        try:
            m = fit.prepare(mm, raw, g)
            m["_design"] = {"options": o, "edits": [], "link": True}
            G = BUILDERS[g](m)
            bad = ["%s: %.1f / %.1f" % (l, a, b) for l, a, b, tol in G.checks if not ((a >= b) if tol is None else abs(a - b) <= tol)]
            for pc in G.pieces:
                bad += sweep.piece_problems(G, pc)
                if "FACING" in pc.name and "outer edge" in pc.edges and "neck" in pc.edges:
                    n, q = np.asarray(pc.edge_runs("neck")[0]), np.asarray(pc.edge_runs("outer edge")[0])
                    d = min(float(np.hypot(*(q - p).T).min()) for p in n)
                    if d < FACING_LEAST:
                        bad.append("%s is only %.0f mm wide" % (pc.name, d))
            bad += assemble3d.seam_graph_problems(G)
        except Exception as ex:                              # noqa: BLE001 - report every crash
            bad = ["CRASH %s: %s" % (type(ex).__name__, ex)]
        out += ["%s %s, %s: %s" % (g, " ".join(o.values()), lab, b) for b in bad]
    return out


def corner(run):
    """The sharpest turn of a line (degrees) that is made within 12 mm."""
    p = np.asarray(run, float)
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    at = lambda v: np.array([np.interp(v, s, p[:, 0]), np.interp(v, s, p[:, 1])])
    return max(math.degrees(math.acos(max(-1.0, min(1.0, float(unit(at(v) - at(v - 6)) @ unit(at(v + 6) - at(v)))))))
               for v in np.arange(6.0, s[-1] - 6.0, 3.0))


def draped(job):
    """One garment sewn and hung: (what is wrong, how far its seams are open)."""
    import json
    import tempfile
    import drape
    garment, options, person = job
    with open(os.path.join(MODELS, person + ".json"), encoding="utf-8") as f:
        raw = json.load(f)
    raw["design"] = {garment: {"options": options}}
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "person.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        r = drape.drape_garment((garment, path, person))
    return ([r["error"]] if r.get("error") else r["problems"]), float(r.get("open") or 0.0)


def selftest():
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what), flush=True)
        if not ok:
            fails.append(what)
    from live import one_thread
    with one_thread():
        ex = concurrent.futures.ProcessPoolExecutor(6)
        hung = [ex.submit(draped, j) for j in (("tee", {"neck": "v"}, "womens_sample"), ("sweatshirt", {"neck": "v"}, "mens_sample"),
                                               ("pants", {"leg": "wide"}, "mens_sample"), ("blouse", {"sleeves": "puff"}, "womens_sample"),
                                               ("dress", {"sleeves": "bishop"}, "womens_sample"), ("blouse", {"collar": "flat", "sleeves": "puff"}, "womens_sample"),
                                               ("dress", {"collar": "flat_point"}, "womens_sample"), ("dress", {"shape": "waist_flared"}, "womens_sample"),
                                               ("dress", {"shape": "waist_gathered", "sleeves": "none"}, "womens_sample"))]
        cases = [ex.submit(on_body, (lab, mm, cfg)) for _, lab, mm, cfg in sweep.bodies(quick=True)]

    # ---- each shape is what its name says
    F = {n: piece(made("blouse", {"neck": n}), "FRONT") for n in ("round", "scoop", "v", "square", "boat")}
    neck = {n: np.asarray(pc.edge_runs("neck")[0], float) for n, pc in F.items()}
    low, wide = {n: v[:, 1].max() for n, v in neck.items()}, {n: v[:, 0].max() for n, v in neck.items()}
    check(low["scoop"] > low["round"] + 30 and low["v"] > low["round"] + 30 and low["boat"] < low["round"] and wide["boat"] > wide["scoop"] > wide["round"],
          "blouse necklines: deep in front %s mm, half as wide as %s mm" % (
              ", ".join("%s %.0f" % (n, low[n]) for n in F), ", ".join("%s %.0f" % (n, wide[n]) for n in F)))
    check(corner(neck["square"]) > 75 and max(corner(neck[n]) for n in ("round", "scoop", "boat")) < 40,
          "the square neckline has a corner (%.0f degrees), the round ones have none" % corner(neck["square"]))
    least = {n: plen(max(pc.edge_runs("shoulder"), key=len)) for n, pc in F.items()}
    check(min(least.values()) > 55, "enough shoulder is left at every neckline: %s mm" % ", ".join("%s %.0f" % kv for kv in least.items()))
    hem = {v: dict(made("pants", {"leg": v}, "mens_sample").finished)["hem width"] for v in ("slim", "regular", "wide", "flared")}
    check(hem["slim"] < hem["regular"] < hem["flared"] and hem["regular"] < hem["wide"], "trouser hems: %s mm" % ", ".join("%s %.0f" % kv for kv in hem.items()))
    S = {v: made("skirt", {"shape": v}) for v in ("straight", "a_line", "flared", "gathered")}
    round_ = {v: dict(G.finished)["hem circumference"] for v, G in S.items()}
    check(round_["straight"] < round_["a_line"] < round_["flared"] and dict(S["gathered"].finished)["waist, relaxed (before elastic)"] >
          1.3 * dict(S["straight"].finished)["waist, relaxed (before elastic)"], "skirt hems: %s mm" % ", ".join("%s %.0f" % kv for kv in round_.items()))
    pleated(check)
    sewn_on(check)
    folded(check)
    waist_line(check)
    words = lambda G: " ".join(str(s) for s in G.steps)
    long_ = made("skirt", {"shape": "straight"}, more={"skirt_length": 800.0})
    check("slits" in words(long_) and "slits" not in words(S["straight"]), "a long straight skirt has side slits to walk in, a short one has none")

    # ---- the booklet's finished measurements are those of the pieces
    raw, m = W.load_measurements(os.path.join(MODELS, "womens_sample.json"))
    off = []
    for v, G in S.items():
        side = np.asarray(sorted(piece(G, "FRONT AND BACK").edge_runs("side")[0], key=lambda p: p[1]), float)
        real = 4 * float(np.interp(hip_depth(m), side[:, 1], side[:, 0]))
        if abs(real - dict(G.finished)["hip"]) > 3:
            off.append("%s skirt: hip %.0f, on the pieces %.0f" % (v, dict(G.finished)["hip"], real))
    tops = [(g, {"neck": n}) for g in ("tee", "sweatshirt", "blouse", "dress") for n, _ in next(r for r in design.OPTIONS[g] if r[0] == "neck")[4]]
    for g, o in tops + [("hoodie", {}), ("womens_shirt", {}), ("shirt", {}), ("jacket", {}), ("vest", {})]:
        G = made(g, o)
        for l, v in G.finished:
            if l.startswith("length, back neck to hem"):
                real = finished.RULES[l](finished.Pieces(G, False))
                if real is not None and abs(real - v) > 1.0:
                    off.append("%s %s: length %.0f, on the pieces %.0f" % (g, " ".join(o.values()), v, real))
    check(not off, "the hips of a skirt and the length of a top are stated as they are on the pieces %s" % off[:4])

    # ---- the cut line at the fold: a V keeps its allowance up to the middle (the other half goes on from there)
    pc = F["v"]
    cut, both = np.asarray(pc.cutline, float), np.vstack([neck["v"], neck["v"][::-1] * [-1, 1]])
    fine = lambda q: np.vstack([a + np.linspace(0, 1, 40)[:, None] * (b - a) for a, b in zip(q, q[1:])])
    ring = np.vstack([cut, cut[:1]])
    near = [c for c in fine(ring) if 0.5 < c[0] < 60 and c[1] < low["v"]]           # (not the fold itself, which ends at the point)
    d = min(float(np.hypot(*(fine(both) - c).T).min()) for c in near)
    check(d > 9.4 and cut[:, 0].min() > -0.1, "a V-neck's cut line keeps %.1f of 10 mm up to the fold" % d)

    # ---- a V-neck's band closes on the point of the V, not at the back
    off = []
    for g, p in (("tee", "womens_sample"), ("sweatshirt", "mens_sample")):
        G = made(g, {"neck": "v"}, p)
        band, front = piece(G, "NECKBAND"), piece(G, "FRONT")
        half = plen(front.edge_runs("neck")[0])
        ends = [s for sm in assemble3d.seam_graph(G).seams for a, b in (sm.sides, sm.sides[::-1])
                if a.run.inst.piece is band and a.run.name == "long edge" and b.run.inst.piece is front and min(a.a, a.b) < 1.0 for s in (b.a, b.b)]
        if not ends or min(abs(s - half) for s in ends) > 1.0:
            off.append("%s: the band's end is sewn at %s of the front's neckline, its point is at %.0f" % (g, [round(s) for s in ends], half))
    check(not off, "a V-neck's band is sewn together at the point of the V %s" % off)

    # ---- full sleeves: a puff is gathered between its notches only, a bell is narrow at the elbow, a bishop's end goes into its band
    from drafting import cum_at
    sl = {v: piece(made("blouse", {"sleeves": v}), "SLEEVE") for v in ("short", "long") + FULL}
    mark = {v: {l: cum_at(pc.edge_runs("cap")[0], q) for q, l, _ in pc.notches if l in ("B", "C", "D")} for v, pc in sl.items()}
    cap = {v: pc.edge_len("cap") for v, pc in sl.items()}
    flat = {v: (min(mark[v]["B"], mark[v]["C"]), cap[v] - max(mark[v]["B"], mark[v]["C"])) for v in sl}
    check(max(abs(a - b) for a, b in zip(flat["puff"], flat["short"])) < 2.0 and cap["puff"] > cap["short"] + 60,
          "a puff sleeve's cap is as long as a plain one's below its B and C notches (%.0f, %.0f mm) and %.0f mm longer between them" % (
              *flat["puff"], cap["puff"] - cap["short"]))
    share = {v: (mark[v]["D"] - mark[v]["B"]) / (mark[v]["C"] - mark[v]["B"]) for v in ("short", "puff")}
    d_ = next(np.asarray(q, float) for q, l, _ in sl["puff"].notches if l == "D")
    away = float(np.hypot(*(np.vstack([a + np.linspace(0, 1, 20)[:, None] * (b - a) for a, b in zip(*(lambda c: (c, c[1:]))(np.asarray(
        sl["puff"].edge_runs("cap")[0], float)))]) - d_).T).min())
    check(abs(share["short"] - share["puff"]) < 0.002 and away < 0.5, "its D notch is on the seam, where evenly spread gathers bring the shoulder seam: %.4f, %.4f" % (
        share["short"], share["puff"]))
    side = np.asarray(sl["bell"].edge_runs("underarm back")[0], float)
    at = int(np.argmin(np.abs(side[:, 0])))
    hem_ = np.asarray(sl["bell"].edge_runs("hem")[0], float)
    hem_ = hem_ if np.hypot(*(hem_[0] - side[-1])) < 0.1 else hem_[::-1]
    square = abs(math.degrees(math.acos(float(unit(side[-1] - side[-2]) @ unit(hem_[1] - hem_[0])))) - 90.0) if np.hypot(*(hem_[0] - side[-1])) < 0.1 else 99.0
    check(0 < at < len(side) - 1 and abs(side[-1][0]) > 1.4 * abs(side[at][0]) and square < 6.0 and hem_[:, 1].max() - hem_[len(hem_) // 2][1] < 1.0,
          "a bell sleeve is narrowest at the elbow (%.0f mm, hem %.0f), its hem square to the seam (%.1f degrees off) and lowest in the middle" % (
              2 * abs(side[at][0]), 2 * abs(side[-1][0]), square))
    off = []
    for g, v in (("blouse", "puff"), ("womens_shirt", "puff"), ("dress", "bishop")):
        G = made(g, {"sleeves": v})
        band, s = piece(G, "SLEEVE BAND"), piece(G, "SLEEVE")
        if s.edge_len("hem") < 1.2 * max(plen(r) for r in band.edge_runs("sleeve edge")):
            off.append("%s %s: %.0f mm into a band of %.0f" % (g, v, s.edge_len("hem"), max(plen(r) for r in band.edge_runs("sleeve edge"))))
        if ("gathers evenly" in words(G)) != (v == "puff"):
            off.append("%s %s: the step for the cap" % (g, v))
    for g in ("blouse", "dress"):
        for l in ("none", "full"):
            if [("raw edge is longer" in words(made(g, {"sleeves": v, "lining": l}))) for v in ("long", "bell")] != [False, True]:
                off.append("%s, lining %s: how a curved hem is turned up" % (g, l))
    check(not off, "full sleeves are gathered into their bands, only a puff's cap is said to be gathered, a bell's hem to be drawn in %s" % off)

    # ---- a flat collar: as long as the neckline, its halves meet in front, it lies where it was drafted, and it goes along with a pulled neckline
    import designer
    import edges
    import flat_collar
    off, said = [], []
    for g, v in (("blouse", "flat"), ("dress", "flat_point")):
        G = made(g, {"collar": v})
        co, fr, bk = (piece(G, n) for n in ("FLAT COLLAR", "FRONT", "BACK"))
        neck_ = np.asarray(co.edge_runs("neck")[0], float)
        neck_ = neck_ if abs(neck_[0][0]) < abs(neck_[-1][0]) else neck_[::-1]
        want = fr.edge_len("neck") + bk.edge_len("neck") - flat_collar.GAP
        front_, back_ = (np.asarray(q, float) for q in flat_collar.on_garment(co))
        if abs(co.edge_len("neck") - want) > 1.0 or abs(neck_[0][0]) > 0.1 or min(p[0] for p in co.seam) < -0.1:
            off.append("%s: neck edge %.1f for %.1f, its front end at %.1f" % (g, co.edge_len("neck"), want, neck_[0][0]))
        nape = max(np.asarray(bk.edge_runs("neck")[0], float), key=lambda p: -p[0])
        near = float(np.hypot(*(back_ - nape).T).min())
        if not 3.0 < near < 7.0 or back_[:, 0].min() < 2.0 or front_[:, 0].min() < -0.1:
            off.append("%s: at the back it ends %.1f mm from the middle" % (g, near))
        e_ = next(np.asarray(q, float) for q, l, _ in co.notches if l == "E")
        hps = flat_collar.Laid(fr, bk).f0
        if np.hypot(*(e_ - hps)) > 3.0:
            off.append("%s: the E notch is %.1f mm from the shoulder seam" % (g, np.hypot(*(e_ - hps))))
        raw_, m_ = W.load_measurements(os.path.join(MODELS, "womens_sample.json"))
        for name, far in (("FRONT", -30.0), ("BACK", 40.0), ("FRONT", 30.0)):
            R = edges.rim(piece(G, name))
            k = next(k for k, ns in enumerate(R.names) if "neck" in ns)
            q = R.S[R.spans[k]]
            at_ = edges.along(q, edges.arcs(q), edges.arcs(q)[-1] / 2)[0]
            es = [dict(piece=name, at=[float(x) for x in at_], d=[float(x) for x in R.out(k) * far], r=120.0, move="fit", grab="edge")]
            G2 = W.build_garment(g, dict(raw_, design={g: {"options": {"collar": v}, "edits": es, "link": True}}), m_)
            c2 = piece(G2, "FLAT COLLAR")
            want = piece(G2, "FRONT").edge_len("neck") + piece(G2, "BACK").edge_len("neck") - flat_collar.GAP
            if abs(c2.edge_len("neck") - want) > 2.0 or sweep.piece_problems(G2, c2) or corner(c2.edge_runs("outer edge")[0]) > 60:
                off.append("%s, %s neckline pulled %+.0f: %.1f for %.1f mm, turn %.0f %s" % (
                    g, name.lower(), far, c2.edge_len("neck"), want, corner(c2.edge_runs("outer edge")[0]), sweep.piece_problems(G2, c2)))
        M = designer.Model(dict(raw_, design={g: {"options": {"collar": v}}}), m_, g)
        said.append((M.without("FLAT COLLAR")[:2], sum(k == "collar" for k, _, _ in M.details())))
        was = dict(M.options)
        M.set_option("neck", "v")
        said.append((M.piece("FLAT COLLAR") is None, "goes only with: round neckline" in (M.went_with(was) or ""), any(k == "collar" for k, _, _ in M.details())))
        M.set_option("neck", "round")
        said.append(M.piece("FLAT COLLAR") is not None)
        if "between them" not in words(G) or "collar" in words(made(g, {})):
            off.append("%s: the steps" % g)
    check(not off and said == [(("collar", "none"), 1), (True, True, False), True] * 2,
          "a flat collar fits its neckline, also a pulled one, parts in front and at the back, comes off by itself, and goes with the round neckline %s %s" % (off, said))

    # ---- a dress with a waist seam: skirt and bodice fit with the darts closed, also when a line was pulled; each half of the bodice is sewn
    # to the skirt from the middle to the side, the darts left out
    import drape
    raw_, m_ = W.load_measurements(os.path.join(MODELS, "womens_sample.json"))
    off, eased = [], {}

    def waist(G):
        P = finished.Pieces(G, False)
        return [(P.long(piece(G, n), "waist") - P.darts(piece(G, n), "waist"), piece(G, "SKIRT " + n).edge_len("waist")) for n in ("FRONT", "BACK")]
    for v in ("waist_gathered", "waist_flared"):
        G = made("dress", {"shape": v})
        eased[v] = dict(G.finished)["waist"] - m_["waist_body"]
        if abs(2 * sum(a for a, _ in waist(G)) - dict(G.finished)["waist"]) > 0.5:
            off.append("%s: the finished waist is not that of the pieces" % v)
        if sum(len(drape.dart_paths(piece(G, n))) for n in ("FRONT", "BACK")) != 3:
            off.append("%s: a bust dart and two waist darts" % v)
        g_ = assemble3d.seam_graph(G)
        sewn = [s for s in g_.seams if {sd.run.name for sd in s.sides} == {"waist"}]
        got = sum(s.sides[0].length for s in sewn), sum(s.sides[1].length for s in sewn)
        want = [2 * sum(x[k] for x in waist(G)) for k in (0, 1)]
        if max(abs(a - b) for a, b in zip(sorted(got), sorted(want))) > 1.0:
            off.append("%s: %.0f mm sewn to %.0f, there are %.0f and %.0f" % ((v,) + got + tuple(want)))
        for name, edge, far, move in (("FRONT", "waist", 25.0, "line"), ("BACK", "waist", -20.0, "fit"), ("SKIRT FRONT", "waist", 20.0, "line"),
                                      ("SKIRT BACK", "side", 15.0, "fit"), ("FRONT", "side", -12.0, "line"), ("BACK", "cb", 12.0, "fit")):
            M = designer.Model(dict(raw_, design={"dress": {"options": {"shape": v}}}), m_, "dress")
            R = M.rim(name)
            q = R.S[R.spans[next(k for k, ns in enumerate(R.names) if edge in ns)]]
            k = M.grab_edge(M.edge_under(name, *edges.along(q, edges.arcs(q), edges.arcs(q)[-1] / 2)[0], 6.0, 0.0), move)
            at_ = M.handle_pos(k)
            out_ = R.out(next(k for k, ns in enumerate(R.names) if edge in ns))
            M.start_drag(k, *at_)
            M.drag_to(k, *(at_ + out_ * far))
            fit_ = waist(M.G)
            if any(abs(a - b) > 1.0 for a, b in fit_) if v == "waist_flared" else any(b < 1.3 * a for a, b in fit_):
                off.append("%s, %s of %s %+.0f: %s" % (v, edge, name, far, ["%.0f:%.0f" % p for p in fit_]))
            if any(sweep.piece_problems(M.G, piece(M.G, n)) for n in ("FRONT", "BACK", "SKIRT FRONT", "SKIRT BACK")):
                off.append("%s, %s of %s %+.0f: %s" % (v, edge, name, far, [p for pc in M.G.pieces for p in sweep.piece_problems(M.G, pc)][:2]))
            notes_ = [s for n in ("FRONT", "BACK") for s in piece(M.G, "SKIRT " + n).info if s.startswith("gather")]
            if v == "waist_gathered" and not all("to %.0f mm" % a in s for (a, _), s in zip(fit_, notes_)):
                off.append("%s: the note says %s, there are %s" % (v, notes_, fit_))
    check(not off and all(30 <= e <= 60 for e in eased.values()),
          "a skirt sewn on at the waist is as long there as the bodice with its darts closed, or gathered into it, also after a pull; room at the waist %s mm %s" % (
              ", ".join("%.0f" % e for e in eased.values()), off[:4]))
    M = designer.Model(dict(raw_, design={"dress": {"options": {"lining": "body"}}}), m_, "dress")
    one = [pc.name for pc in M.G.pieces if "LINING" in pc.name]
    M.set_option("shape", "waist_flared")
    check(one == ["BACK LINING", "FRONT LINING"] and [pc.name for pc in M.G.pieces if "LINING" in pc.name] == one + ["SKIRT BACK LINING", "SKIRT FRONT LINING"]
          and abs(M.piece("SKIRT BACK").edge_len("cb") - M.piece("SKIRT BACK LINING").edge_len("cb") - 25.0) < 0.5
          and "hem" not in M.piece("FRONT LINING").edges, "a lined dress cut at the waist has a lining of bodice and skirt, 25 mm shorter")
    # ... and the skirt is a piece like any other: pockets go on it, the garment's own are painted on the body, the sketch says the room
    import parts
    import preview
    import trim3d
    cloth_ = {"front", "back", "side", "sleeve", "leg front", "leg back", "skirt", "hung front", "hung back"}
    lost = sorted({n for r in drape.RECIPES.values() for n, k in r["pieces"].items() if k in cloth_ and n not in parts.HOSTS} - {"POCKET SIDE PIECE"})
    off = []
    for v in ("waist_gathered", "waist_flared"):
        M = designer.Model(dict(raw_, design={"dress": {"options": {"shape": v, "patch_pockets": True}}}), m_, "dress")
        own = [s.piece for s in trim3d.shapes(M.G) if s.kind == "patch"]
        S_ = np.asarray(M.piece("SKIRT BACK").seam, float)
        k, why = M.add_part(M.new_part("patch"), "SKIRT BACK", S_.min(0) + np.ptp(S_, axis=0) * [0.45, 0.4])
        bands = {b["what"]: b["word"] for b in preview.ease_bands(M.G)}
        if set(own) != {"SKIRT FRONT"} or k is None or M.piece("POCKET A") is None or [bands.get(n) for n in ("chest", "waist", "hip")] != ["as drafted"] * 3:
            off.append((v, own, why, bands))
    check(not lost and not off, "pockets go on every piece of the body, a sewn-on skirt too, and the sketch says the room at waist and hips %s %s" % (lost, off))
    ends = {}
    for lab, mm, cfg in (b[1:] for b in sweep.bodies() if b[1] in ("man tall 990", "woman short 930")):
        for v in ("shift", "waist_flared"):
            m = fit.prepare(mm, dict(mm, **cfg), "dress")
            m["_design"] = {"options": {"shape": v}, "edits": [], "link": True}
            G = BUILDERS["dress"](m)
            on, z = piece(G, "BACK" if v == "shift" else "SKIRT BACK"), None
            z = next(p[1] for p, l, _ in on.notches if l == "Z")
            ends[(lab, v)] = (G.notions[0][:5], z - (m["nape_waist"] + 20.0))
    check(all(e[1] > 55 for e in ends.values()) and len({e[0] for e in ends.values()}) == 2,
          "the zip goes on below the waist, a longer one on a long back: %s" % ", ".join("%s %s %s %.0f mm" % (k + e) for k, e in ends.items()))

    # ---- a notch beside a dart by chance does not turn a side seam upside down (one of the 54 bodies: the lining's back shorter than its dart)
    lab, mm, cfg = next(b[1:] for b in sweep.bodies() if b[1] == "woman bust 1070, all corrections min")
    off = []
    for g in ("blouse", "womens_shirt"):
        m = fit.prepare(mm, dict(mm, **cfg), g)
        m["_design"] = {"options": {"lining": "full"}, "edits": [], "link": True}
        off += assemble3d.seam_graph_problems(BUILDERS[g](m))
    check(not off, "a lining's side seam is sewn the right way up where a notch lies near a dart %s" % off[:2])

    # ---- a hood goes round the head: no corner in its middle seam
    turn = {g: corner(max(piece(made(g, {}, "mens_sample"), "HOOD").edge_runs("cb"), key=len)) for g in ("hoodie", "winter_coat", "work_coat_hood")}
    check(max(turn.values()) < 20, "the seam over the head has no corner: %s degrees at most" % ", ".join("%s %.0f" % kv for kv in turn.items()))

    # ---- wide legs start beside each other in 3D, not pressed flat against the middle
    raw, m = W.load_measurements(os.path.join(MODELS, "mens_sample.json"))
    form, flat = drape.Form(m), {}
    for v in ("wide", "flared"):
        P = drape.Drape(made("pants", {"leg": v}, "mens_sample"), form).start
        P = P[P[:, 1] < form.crotch - 400.0]
        flat[v] = int((np.abs(P[:, 0]) < 3.05).sum())
    check(not any(flat.values()), "wide legs are put on round the shins: %s points against the middle" % flat)

    got = [h.result() for h in hung]
    check(not any(p for p, _ in got) and max(o for _, o in got) < 4.0, "V-necks, wide trousers, full sleeves and flat collars hang without trouble, seams %s mm open when they are joined %s" % (
        ", ".join("%.1f" % o for _, o in got), [p for p, _ in got if p]))
    bad = [b for c in cases for b in c.result()]
    ex.shutdown()
    n = len(cases) * len(shapes())
    check(not bad, "%d drafts, %d shapes on %d bodies: seams, allowances, facings and the seam graph hold %s" % (n, len(shapes()), len(cases), bad[:6]))
    print("ALL PASS" if not fails else "%d FAILED" % len(fails))
    return not fails


if __name__ == "__main__":
    sys.exit(0 if selftest() else 1)
