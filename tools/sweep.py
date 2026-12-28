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
  * every cut line goes round once without turning back on itself and keeps the drafted allowance; a turned-up hem
    is as wide at its raw edge as the piece is where that edge lands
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
from drafting import HEM_MIRROR, PLACE_MIN, crossings, hline_inside, signed_area, turns_back, unit
from garments import BUILDERS

RES, GAP = 5.0, 1            # wardrobe.py layout raster (mm, cells)
WIDEST = 1500.0              # wardrobe.STANDARD_WIDTHS[-1]: the layouts step up to this
WIDEST_KNIT = 1800.0         # wardrobe.KNIT_WIDTHS[-1]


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
    return len(crossings(pts))


def _reach(pc, step=6.0):
    """How far the cut line is, straight out of the stitching line: [(place, allowance, distance)] every few mm along every edge
    that has an allowance (hems aside: hem_problems), away from its corners, where another edge's allowance begins."""
    S, C = np.asarray(pc.seam, float), np.asarray(pc.cutline, float)
    n, sg = len(S), 1.0 if signed_area(S) > 0 else -1.0
    e = np.roll(C, -1, axis=0) - C
    out = []

    def folded(p):                                            # out over the fold: the piece's other half goes on there
        return any(abs(cross2(unit(np.subtract(g, f)), p - f)) < 0.06 for f, g in pc.fold or ())
    for i in range(n):
        a, b = S[i], S[(i + 1) % n]
        L = float(np.hypot(*(b - a)))
        if pc.sa[i] <= 0 or L < 1e-6 or (pc.edges[i] or "").endswith("hem"):
            continue
        u = (b - a) / L
        o = sg * np.array([u[1], -u[0]])
        clear = []
        for k in ((i - 1) % n, (i + 1) % n):                  # (between two allowances the mitre begins this far from the corner)
            v = unit(S[(k + 1) % n] - S[k]) if np.hypot(*(S[(k + 1) % n] - S[k])) > 1e-6 else u
            c, sn = float(u @ v), abs(cross2(u, v))
            same = abs(pc.sa[k] - pc.sa[i]) < 0.01
            clear.append(0.0 if c > 0.985 and same else max(pc.sa[i], pc.sa[k], min(60.0, abs(pc.sa[k] - pc.sa[i] * c) / max(sn, 1e-6))))
        for t in np.arange(clear[0] + 0.5, L - clear[1], step):
            q = a + u * t
            w = C - q
            det = o[0] * e[:, 1] - o[1] * e[:, 0]
            ok = np.abs(det) > 1e-9
            d = np.where(ok, det, 1.0)
            far, at = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / d, (w[:, 0] * o[1] - w[:, 1] * o[0]) / d
            far = far[ok & (at >= -1e-9) & (at <= 1 + 1e-9) & (far > -0.01)]
            if len(far) and folded(q + o * float(far.min())):
                continue
            out.append((q, pc.sa[i], float(far.min()) if len(far) else 0.0))
    return out


def cut_problems(pc):
    """The cut line goes round the piece once, without crossing itself or going back over itself, and keeps the allowance
    that was drafted (IMPROVEMENTS.md, 38)."""
    out = []
    x = crossings(pc.cutline)
    if x:
        out.append("%s: cut line crosses itself at %.0f, %.0f" % (pc.ref, *x[0][2]))
    b = turns_back(pc.cutline)
    if b:
        out.append("%s: cut line turns back on itself at %.0f, %.0f" % (pc.ref, *pc.cutline[b[0][0]]))
    short = [r for r in _reach(pc) if r[2] < r[1] - 0.5]
    if short:
        q, sa, far = min(short, key=lambda r: r[2] - r[1])
        out.append("%s: allowance %.1f mm of %.1f at %.0f, %.0f" % (pc.ref, far, sa, *q))
    return out


def hem_problems(pc):
    """A turned-up hem is as wide at its raw edge as the piece is where that edge lands (IMPROVEMENTS.md, 34). Not asked of
    hems with a vent or a curved front beside them, or curved themselves."""
    out = []
    for run in pc.edge_runs("hem"):
        r = np.asarray(run, float)
        L = float(np.hypot(*(r[-1] - r[0])))
        h = max([sa for sa, e in zip(pc.sa, pc.edges) if e == "hem"])
        if h < HEM_MIRROR or L < 3 * h or "vent" in pc.edges:
            continue
        u = (r[-1] - r[0]) / L
        v = np.array([-u[1], u[0]]) * (1.0 if signed_area(pc.seam) < 0 else -1.0)          # out of the hem
        if np.abs((r - r[0]) @ v).max() > 0.1:
            continue
        C = np.asarray(pc.cutline, float) - r[0]
        Q = np.c_[C @ u, C @ v]

        def ends(y):
            segs = hline_inside(Q, y, -5000, 5000)
            return np.array([min(a for a, _ in segs), max(b for _, b in segs)]) if segs else None
        up, raw = ends(-h + 0.2), ends(h - 0.2)
        if up is None or raw is None:
            out.append("%s: no hem allowance" % pc.ref)
            continue
        off = raw - up
        S = np.asarray(pc.seam, float)
        for k, corner in enumerate((r[0], r[-1])):
            i = int(np.argmin(np.hypot(*(S - corner).T)))
            beside = next((e for e, a in ((pc.edges[i], S[(i + 1) % len(S)]), (pc.edges[i - 1], S[i - 1])) if e != "hem"), None)
            fold = any(abs(cross2(corner - np.asarray(a, float), unit(np.asarray(b, float) - np.asarray(a, float)))) < 0.5 for a, b in pc.fold)
            curved = abs(up[k] - (corner - r[0]) @ u) > h + max(pc.sa)
            if fold or curved or beside is None:
                off[k] = 0.0
        if np.abs(off).sum() > 2.0:
            out.append("%s: hem of %.0f mm is %+.1f / %+.1f mm off the place it is turned up to" % (pc.ref, h, -off[0], off[1]))
    return out


def cross2(a, b):
    return float(a[0] * b[1] - a[1] * b[0])


def piece_problems(G, pc):
    out = []
    cut, seam = np.array(pc.cutline, float), np.array(pc.seam, float)
    if not (np.all(np.isfinite(cut)) and np.all(np.isfinite(seam))):
        return ["%s: coordinates are not finite" % pc.ref]
    if _crossings(seam):
        out.append("%s: seam line crosses itself" % pc.ref)
    out += cut_problems(pc) + hem_problems(pc)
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
        width = max(width, WIDEST_KNIT if getattr(G, "stretch", None) and fab != "lining" else WIDEST)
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

def side_by_side(jobs, workers):
    """[(function, arguments)] each in a process of its own, `workers` at once -> their results in order."""
    from concurrent.futures import ProcessPoolExecutor
    if workers < 2 or len(jobs) < 2:
        return [fn(*a) for fn, a in jobs]
    with ProcessPoolExecutor(min(workers, len(jobs))) as ex:
        return [f.result() for f in [ex.submit(fn, *a) for fn, a in jobs]]


def run_all(cases, names, workers, verbose=True):
    """run() over the bodies, several at once. The same answer as run(): the failures in the order of the bodies."""
    t0 = time.time()
    parts = side_by_side([(run, ([c], names, False)) for c in cases], workers)
    fails, table = [f for fs, _ in parts for f in fs], {}
    for _, t in parts:
        for k, (ok, tot) in t.items():
            c = table.setdefault(k, [0, 0])
            c[0] += ok
            c[1] += tot
    if verbose:
        _print_table(cases, names, table, time.time() - t0)
    return fails, table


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
    if verbose:
        _print_table(cases, names, table, time.time() - t0)
    return fails, table


def _print_table(cases, names, table, sec):
    groups = list(dict.fromkeys(g for g, _, _, _ in cases))
    w = max(len(n) for n in names) + 2
    print("%-*s" % (w, "") + " ".join("%-11s" % g[:11] for g in groups))
    for n in names:
        row = []
        for g in groups:
            ok, tot = table.get((n, g), [0, 0])
            row.append("%-11s" % (("ok %d" % tot) if ok == tot else "FAIL %d/%d" % (tot - ok, tot)))
        print("%-*s" % (w, n) + " ".join(row))
    print("%d bodies x %d garments in %.0f s" % (len(cases), len(names), sec))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--quick", action="store_true", help="12 bodies, regular fit only")
    ap.add_argument("--only", nargs="*", choices=list(BUILDERS), help="garments (default all)")
    ap.add_argument("--list", action="store_true", help="print the made-up bodies and stop")
    ap.add_argument("--max", type=int, default=40, help="failures to print (default 40)")
    ap.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1), help="bodies drafted at once (default 6)")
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
    fails, _ = run_all(cases, names, args.workers)
    quick = bodies(quick=True)
    got = side_by_side([(options_problems, (names, [c])) for c in quick] + [(nest_problems, ([n],)) for n in names]
                       + [(length_problems, ([n],)) for n in names], args.workers)
    of, nf, lf = ([f for fs in got[a:b] for f in fs] for a, b in (
        (0, len(quick)), (len(quick), len(quick) + len(names)), (len(quick) + len(names), len(got))))
    print("every optional detail on: %s" % ("ok" if not of else "%d problems" % len(of)))
    print("larger sizes nest outside smaller ones: %s" % ("ok" if not nf else "%d problems" % len(nf)))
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
