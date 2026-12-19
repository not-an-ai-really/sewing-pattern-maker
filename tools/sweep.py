#!/usr/bin/env python3
"""
sweep.py — draft every garment for a range of made-up bodies and check that nothing breaks.

    python tools\\sweep.py              # ~40 bodies x every garment x the fit styles
    python tools\\sweep.py --quick      # 12 bodies, regular fit only (seconds)
    python tools\\sweep.py --list       # the bodies, as a table
    python tools\\sweep.py --only shirt dress

The people who use the app will type in bodies nobody drafted for. This makes them up on
purpose: men XS..4XL and women US 2..24 from average proportions, then the shapes that break
patterns: a big belly with a small chest, pear, apple, hourglass, a large cup, very tall and
very short, plus every fit style and the extreme fit corrections. For each draft:

  * the builder must not crash
  * every seam check must pass (the same checks as wardrobe.py --check)
  * every piece: finite coordinates, a seam line that does not cross itself, a sane size
  * every piece must fit its fabric folded lengthwise (the cutting layout needs that)
  * every pocket placement is at least PLACE_MIN inside its piece, buttons are on it, and
    no two placements overlap (design.marks)
  * the 3D seam graph is complete and sound (assemble3d.seam_graph_problems: every edge run
    has a role, no seam is twisted or length-disagreeing, the shell is one connected piece)
  * the made-up measurements must pass fit.check_measurements without an ERROR (so the
    checker does not reject real people of these sizes)

and, for the quick bodies, every garment once more with all its optional details switched on
(options_problems); and, once per garment with a back length: the same man and woman at three heights must get
a garment that reaches further below the waist the taller they are, in proportion to height
(length_problems).

Prints a garment x body-group table and the first failures; ends SWEEP PASS / SWEEP FAIL.
"""
import argparse
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import assemble3d
import design
import fit
from drafting import PLACE_MIN
from garments import BUILDERS

RES, GAP = 5.0, 1            # wardrobe.py layout raster (mm, cells)
WIDEST = 1500.0              # wardrobe.STANDARD_WIDTHS[-1]: the layouts step up to this


# ------------------------------------------------------------------ made-up bodies

man, woman = fit.man, fit.woman            # made-up bodies (fit.py: the app's standard sizes too)


def bodies(quick=False):
    """[(group, label, measurements, cfg)]; cfg = the fit / adjust sections of a person file."""
    out = []
    msz = [860, 920, 990, 1060, 1140, 1220, 1320, 1420]
    wsz = [800, 860, 930, 1000, 1070, 1150, 1250, 1360, 1460]
    if quick:
        msz, wsz = [860, 1060, 1420], [800, 1070, 1460]
    for c in msz:
        out.append(("men", "man chest %d" % c, man(c), {}))
    for b in wsz:
        out.append(("women", "woman bust %d" % b, woman(b), {}))
    shapes = [("belly", "man belly %d" % c, man(c, shape="belly")) for c in (1060, 1220, 1420)]
    shapes += [("athletic", "man athletic %d" % c, man(c, shape="athletic")) for c in (990, 1140)]
    shapes += [("pear", "woman pear %d" % b, woman(b, shape="pear")) for b in (930, 1150, 1360)]
    shapes += [("apple", "woman apple %d" % b, woman(b, shape="apple")) for b in (1070, 1360)]
    shapes += [("hourglass", "woman hourglass %d" % b, woman(b, shape="hourglass")) for b in (930, 1150)]
    shapes += [("cup", "woman cup+130 %d" % b, woman(b, cup=130.0)) for b in (1000, 1250)]
    shapes += [("height", "man tall %d" % c, man(c, height=1990.0)) for c in (990, 1220)]
    shapes += [("height", "man short %d" % c, man(c, height=1600.0)) for c in (920, 1140)]
    shapes += [("height", "woman tall %d" % b, woman(b, height=1800.0)) for b in (1000,)]
    shapes += [("height", "woman short %d" % b, woman(b, height=1500.0)) for b in (930, 1250)]
    if quick:
        shapes = [s for s in shapes if s[1] in ("man belly 1420", "woman pear 1360", "man tall 990",
                                                "woman short 930", "woman cup+130 1000", "man athletic 990")]
    out += [(g, lab, mm, {}) for g, lab, mm in shapes]
    if not quick:
        # fit styles and the extreme corrections, on a few bodies
        for st in ("slim", "relaxed"):
            for lab, mm in (("man chest 990", man(990)), ("man belly 1220", man(1220, shape="belly")),
                            ("woman bust 1000", woman(1000)), ("woman pear 1360", woman(1360, shape="pear"))):
                out.append(("fit " + st, "%s %s" % (lab, st), mm, {"fit": {"all": st}}))
        for pick, name in ((0, "first"), (2, "last")):
            fig = {k: opts[pick][0] for k, _, opts, _ in fit.FIGURES}
            for lab, mm in (("man belly 1220", man(1220, shape="belly")), ("woman pear 1360", woman(1360, shape="pear"))):
                out.append(("figure", "%s, every shape %s" % (lab, name), mm, {"figure": fig}))
        for sign, name in ((1, "max"), (-1, "min")):
            adj = {a[0]: (a[6] if sign > 0 else a[5]) for a in fit.ADJUSTMENTS}
            for lab, mm in (("man chest 1060", man(1060)), ("woman bust 1070", woman(1070))):
                out.append(("corrections", "%s, all corrections %s" % (lab, name), mm, {"adjust": adj}))
    return out


# ------------------------------------------------------------------ per-piece geometry checks

def _crossings(pts):
    """Number of proper crossings between non-adjacent segments of a closed polyline."""
    P = np.asarray(pts, float)
    n = len(P)
    A, B = P, np.roll(P, -1, axis=0)
    i, j = np.triu_indices(n, 2)
    keep = ~((i == 0) & (j == n - 1))                   # first and last segment share a point
    i, j = i[keep], j[keep]
    # bbox prefilter
    lo1, hi1 = np.minimum(A[i], B[i]), np.maximum(A[i], B[i])
    lo2, hi2 = np.minimum(A[j], B[j]), np.maximum(A[j], B[j])
    near = np.all((lo1 <= hi2 + 1e-9) & (lo2 <= hi1 + 1e-9), axis=1)
    i, j = i[near], j[near]
    if not len(i):
        return 0
    d1, d2 = B[i] - A[i], B[j] - A[j]
    cr = lambda u, v: u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]
    den = cr(d1, d2)
    ok = np.abs(den) > 1e-12
    w = A[j] - A[i]
    t = np.where(ok, cr(w, d2) / np.where(ok, den, 1), -1)
    u = np.where(ok, cr(w, d1) / np.where(ok, den, 1), -1)
    eps = 1e-6
    return int(np.sum(ok & (t > eps) & (t < 1 - eps) & (u > eps) & (u < 1 - eps)))


def piece_problems(G, pc):
    out = []
    cut, seam = np.array(pc.cutline, float), np.array(pc.seam, float)
    if not (np.all(np.isfinite(cut)) and np.all(np.isfinite(seam))):
        return ["%s: coordinates are not finite" % pc.ref]
    if _crossings(seam):
        out.append("%s: seam line crosses itself" % pc.ref)
    x0, x1, y0, y1 = pc.bbox
    if min(x1 - x0, y1 - y0) < 8 or max(x1 - x0, y1 - y0) > 2200:
        out.append("%s: odd size %.0f x %.0f mm" % (pc.ref, x1 - x0, y1 - y0))
    g0, g1 = pc.grain if pc.grain is not None else ((0, 0), (0, 1))
    gd = np.asarray(g1, float) - np.asarray(g0, float)
    gd = gd / max(1e-9, np.hypot(*gd))
    for fab, n, how in pc.cuts:
        width = G.fabrics.get(fab, (None, None))[1]
        if not width:
            continue
        width = max(width, WIDEST)
        d = gd
        if how == "bias":
            c, s = math.cos(math.radians(45)), math.sin(math.radians(45))
            d = np.array([c * gd[0] - s * gd[1], s * gd[0] + c * gd[1]])
        perp = np.array([-d[1], d[0]])
        across = float(np.ptp(cut @ perp))
        room = width / 2 - RES * (GAP if how == "fold" else 2 * GAP) - RES
        if across > room:
            out.append("%s: %.0f mm across the grain, even %.0f mm wide %s folded takes only %.0f" % (
                pc.ref, across, width, fab, room))
    boxes = []
    for mk in design.marks(pc):
        c = design.mark_clearance(pc, mk)
        if c < (PLACE_MIN if mk["kind"] == "place" else 0.0):
            out.append("%s: %s %s the stitching line (%.1f mm inside)" % (
                pc.ref, mk["name"], "crosses" if c < 0 else "is too close to", c))
        if mk["kind"] == "place":
            q = design.mark_points(pc, mk, with_texts=False)
            b = (q[:, 0].min(), q[:, 1].min(), q[:, 0].max(), q[:, 1].max())
            for nm, o in boxes:
                if b[0] < o[2] and o[0] < b[2] and b[1] < o[3] and o[1] < b[3]:
                    out.append("%s: %s overlaps %s" % (pc.ref, mk["name"], nm))
            boxes.append((mk["name"], b))
    return out


def options_problems(names, cases):
    """[(group, body, garment, message)]: every garment with every on/off detail switched on
    (all the pockets, flaps, loops ...), on the given bodies."""
    fails = []
    for grp, lab, mm, cfg in cases:
        raw = dict(mm)
        raw.update(cfg)
        for gname in names:
            opts = {k: (True if kind == "bool" else d) for k, _, kind, d, _ in design.OPTIONS.get(gname, [])}
            if not any(v is True for v in opts.values()):
                continue
            try:
                m = fit.prepare(mm, raw, gname)
                m["_design"] = {"options": opts, "edits": [], "link": True}
                G = BUILDERS[gname](m)
                probs = ["check failed: %s" % label for label, a, b, tol in G.checks
                         if not ((a >= b) if tol is None else abs(a - b) <= tol)]
                for pc in G.pieces:
                    probs += piece_problems(G, pc)
                probs += assemble3d.seam_graph_problems(G)
            except Exception as ex:                      # noqa: BLE001 — report every crash
                probs = ["CRASH %s: %s" % (type(ex).__name__, ex)]
            fails += [("all details", lab + ", all details on", gname, p_) for p_ in probs]
    return fails


# ------------------------------------------------------------------ lengths follow height

LENGTH_BODIES = [("man chest 1060", lambda h: man(1060, height=h), (1600.0, 1780.0, 1990.0)),
                 ("woman bust 1000", lambda h: woman(1000, height=h), (1500.0, 1630.0, 1800.0))]


def length_problems(names):
    """[(group, body, garment, message)]: for every garment that reports a back-neck-to-hem
    length, the length below the waist must grow with height and stay within 5% of the same
    fraction of height (a fixed nape-to-hem length once made short people's tops longer)."""
    fails = []
    for label, body, heights in LENGTH_BODIES:
        for gname in names:
            below = []
            for h in heights:
                mm = body(h)
                try:
                    G = BUILDERS[gname](fit.prepare(mm, dict(mm), gname))
                except Exception:                        # noqa: BLE001 — run() reports crashes
                    below = []
                    break
                L = [v for lab, v in G.finished if "back neck to hem" in lab]
                if not L:
                    break
                below.append(L[0] - mm["nape_waist"])
            if len(below) != len(heights):
                continue
            frac = [b / h for b, h in zip(below, heights)]
            grows = all(b1 > b0 for b0, b1 in zip(below, below[1:]))
            if not grows or max(frac) > 1.05 * min(frac):
                fails.append(("length", label, gname, "below the waist at %s mm tall: %s mm" % (
                    " / ".join("%.0f" % h for h in heights), " / ".join("%.0f" % b for b in below))))
    return fails


# ------------------------------------------------------------------ sizes side by side

MEN_SIZES = [860, 920, 990, 1060, 1140, 1220, 1320, 1420]
WOMEN_SIZES = [800, 860, 930, 1000, 1070, 1150, 1250, 1360, 1460]


def _is_womens(gname):
    from womens import WOMENS
    return gname in WOMENS or gname == "muslin_bodice"


def _main_piece(G, name=None):
    """The piece to compare across sizes: the front (of the body, or a leg), never a sleeve."""
    if name:
        return next((pc for pc in G.pieces if pc.name == name), None)
    byname = {pc.name: pc for pc in G.pieces}
    for n in ("FRONT", "TOP FRONT", "FRONT AND BACK", "BACK"):
        if n in byname:
            return byname[n]
    pcs = [pc for pc in G.pieces if "cap" not in pc.edges] or G.pieces
    return max(pcs, key=lambda pc: (pc.bbox[1] - pc.bbox[0]) * (pc.bbox[3] - pc.bbox[2]))


def _levels(pc):
    """Chest, waist and hem heights of a piece: from its side seam and waist notch when it has
    them, else at 30 / 60 / 95% of its height."""
    if "side" in pc.edges:
        r = np.array(max(pc.edge_runs("side"), key=len), float)
        top, bot = r[:, 1].min(), r[:, 1].max()
        waist = next((p_[1] for p_, l_, _ in pc.notches if l_ == "A"), (top + bot) / 2)
        return [top + 15, waist, bot - 5]
    y0, y1 = pc.bbox[2], pc.bbox[3]
    return [y0 + f * (y1 - y0) for f in (0.3, 0.6, 0.95)]


def _anchor(pc):
    """The point a piece is nested at: its top (the neck point of a body, the waist of a leg)."""
    S = np.array(pc.seam, float)
    top = S[:, 1].min()
    near = S[S[:, 1] <= top + 0.5]
    return near[np.argmin(near[:, 0])]


def size_series(gname, kind="sizes"):
    """[(label, piece seam relative to its anchor)] for every size (kind 'sizes') or for one
    size at several heights (kind 'heights')."""
    women = _is_womens(gname)
    if kind == "sizes":
        bodies_ = [("%d" % c, (woman if women else man)(c)) for c in (WOMEN_SIZES if women else MEN_SIZES)]
    else:
        hs = (1500.0, 1630.0, 1800.0) if women else (1600.0, 1780.0, 1990.0)
        bodies_ = [("%.0f tall" % h, (woman(1000, height=h) if women else man(1060, height=h))) for h in hs]
    out = []
    for lab, mm in bodies_:
        G = BUILDERS[gname](fit.prepare(mm, dict(mm), gname))
        pc = _main_piece(G)
        out.append((lab, pc, np.array(pc.seam, float) - _anchor(pc)))
    return out


def _widths(pc, ys):
    from drafting import hline_inside
    return [sum(b - a for a, b in hline_inside(pc.seam, y, -5000, 5000)) for y in ys]


def nest_problems(names):
    """[(group, body, garment, message)]: the main piece of each garment drafted for every
    size must be at least as wide as the next smaller size's at chest, waist and hem
    (measured at the same fractions of its height from its top)."""
    fails = []
    for g in names:
        series = size_series(g, "sizes")
        prev = None
        for lab, pc, rel in series:
            w = _widths(pc, _levels(pc))
            if prev and any(a < b - 1.0 for a, b in zip(w, prev[1])):
                fails.append(("nesting", "size %s" % lab, g, "%s narrower than size %s at chest / waist / hem: "
                              "%s vs %s mm" % (pc.name, prev[0], " / ".join("%.0f" % v for v in w),
                                               " / ".join("%.0f" % v for v in prev[1]))))
            prev = (lab, w)
    return fails


def sample_png(gname, out_dir):
    """Two pictures of a garment's main piece: every size nested at its top, and one size at
    three heights. Returns the two paths."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    paths = []
    for kind in ("sizes", "heights"):
        series = size_series(gname, kind)
        fig, ax = plt.subplots(figsize=(7, 8), dpi=90)
        cmap = plt.get_cmap("viridis")
        for i, (lab, pc, rel) in enumerate(series):
            c = cmap(i / max(1, len(series) - 1))
            q = np.vstack([rel, rel[:1]])
            ax.plot(q[:, 0], q[:, 1], color=c, lw=1.2, label=lab)
        ax.set_aspect("equal")
        ax.invert_yaxis()
        ax.set_title("%s: %s, %s" % (gname, series[0][1].name, "every size (chest / bust mm)" if kind == "sizes"
                                     else "one size, three heights"), fontsize=10)
        ax.legend(fontsize=7, loc="lower right")
        ax.grid(alpha=0.3)
        path = os.path.join(out_dir, "%s_%s.png" % (gname, kind))
        fig.savefig(path)
        plt.close(fig)
        paths.append(path)
    return paths


# ------------------------------------------------------------------ driver

def run(cases, names, verbose=True):
    fails = []                     # (group, body, garment, message)
    table = {}                     # (garment, group) -> [ok, total]
    t0 = time.time()
    for grp, lab, mm, cfg in cases:
        raw = dict(mm)
        raw.update(cfg)
        for lv, k, msg in fit.check_measurements(raw, "mm", women="bust" in mm and "high_bust" in mm):
            if lv == "error":
                fails.append((grp, lab, "(measurements)", msg))
        for gname in names:
            probs = []
            try:
                G = BUILDERS[gname](fit.prepare(mm, raw, gname))
                for label, a, b, tol in G.checks:
                    ok = (a >= b) if tol is None else abs(a - b) <= tol
                    if not ok:
                        probs.append("check failed: %s: %.1f vs %s" % (
                            label, a, (">= %.1f" % b) if tol is None else "%.1f (tol %.1f)" % (b, tol)))
                for pc in G.pieces:
                    probs += piece_problems(G, pc)
                probs += assemble3d.seam_graph_problems(G)
            except Exception as ex:                      # noqa: BLE001 — report every crash
                probs.append("CRASH %s: %s" % (type(ex).__name__, ex))
            cell = table.setdefault((gname, grp), [0, 0])
            cell[1] += 1
            if probs:
                fails += [(grp, lab, gname, p) for p in probs]
            else:
                cell[0] += 1
    groups = list(dict.fromkeys(g for g, _, _, _ in cases))
    if verbose:
        w = max(len(n) for n in names) + 2
        print("%-*s" % (w, "") + " ".join("%-11s" % g[:11] for g in groups))
        for n in names:
            row = []
            for g in groups:
                ok, tot = table.get((n, g), [0, 0])
                row.append("%-11s" % (("ok %d" % tot) if ok == tot else "FAIL %d/%d" % (tot - ok, tot)))
            print("%-*s" % (w, n) + " ".join(row))
        print("%d bodies x %d garments in %.0f s" % (len(cases), len(names), time.time() - t0))
    return fails, table


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="12 bodies, regular fit only")
    ap.add_argument("--only", nargs="*", choices=list(BUILDERS), help="garments (default all)")
    ap.add_argument("--list", action="store_true", help="print the made-up bodies and stop")
    ap.add_argument("--max", type=int, default=40, help="failures to print (default 40)")
    ap.add_argument("--sample", nargs="*", help="garments (or 'all') to draw for every size and height: "
                                                "PNGs in --sample-out")
    ap.add_argument("--sample-out", default=os.path.join(HERE, "..", "out", "sample"))
    args = ap.parse_args(argv)
    if args.sample is not None:
        os.makedirs(args.sample_out, exist_ok=True)
        for g in (list(BUILDERS) if not args.sample or args.sample == ["all"] else args.sample):
            print("  ".join(sample_png(g, args.sample_out)))
        return 0
    cases = bodies(args.quick)
    if args.list:
        keys = ["height", "chest", "waist_body", "seat", "neck", "shoulder", "sleeve", "inseam", "rise"]
        print("%-34s" % "body" + "".join("%9s" % k[:8] for k in keys))
        for g, lab, mm, cfg in cases:
            print("%-34s" % lab + "".join("%9.0f" % mm[k] for k in keys))
        return 0
    names = args.only or list(BUILDERS)
    fails, _ = run(cases, names)
    of = options_problems(names, bodies(quick=True))
    print("every optional detail on: %s" % ("ok" if not of else "%d problems" % len(of)))
    nf = nest_problems(names)
    print("larger sizes nest outside smaller ones: %s" % ("ok" if not nf else "%d problems" % len(nf)))
    lf = length_problems(names)
    print("lengths follow height: %s" % ("ok" if not lf else "%d garments FAIL" % len(lf)))
    fails += of + nf + lf
    for grp, lab, gname, msg in fails[:args.max]:
        print("  [FAIL] %-30s %-15s %s" % (lab, gname, msg))
    if len(fails) > args.max:
        print("  ... and %d more" % (len(fails) - args.max))
    print("SWEEP %s" % ("PASS" if not fails else "FAIL (%d problems)" % len(fails)))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
