#!/usr/bin/env python3
"""
yards.py — how far a length of muslin goes (IMPROVEMENTS.md, 51): what to sew first, what is cut together, what is left.

    python tools\\yards.py --length 10yd --width 45in [--then shirt] [--out plan.pdf] [--measurements models\\mens_sample.json]
    python tools\\yards.py --selftest

Three rounds, in the order in which each teaches the most:
    1. the two fitting muslins, top and trousers, laid out together: shoulders, chest and armholes of everything on the block, crotch and seat
       of everything with legs
    2. both once more, with the corrections the first ones taught. They cannot be cut before the first are sewn and read, so they get
       a stretch of their own (as long as the first: the corrections are not known yet)
    3. a garment of your own in muslin before its good cloth is cut (its shell only)
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

YARD = 914.4
MARGIN = 25.0             # mm between two rounds: a straight cut across the cloth
WHY = {
    "muslin_top": "tests the shoulders, neck, chest and armholes that every top, vest, coat and shirt here is built on",
    "muslin_bodice": "tests the shoulders, bust darts, waist and armholes that the dress, blouse and women's shirt are built on",
    "muslin_pants": "tests the rise, crotch and seat of all trousers, jeans and shorts",
}


def muslins(raw):
    """The two fitting muslins for this person."""
    from fit import has_bust_block
    return ["muslin_bodice" if has_bust_block(raw) else "muslin_top", "muslin_pants"]


def in_muslin(G):
    """Can this garment be tried in muslin? Not when it is cut from something that stretches."""
    words = " ".join([G.fabrics[main_cloth(G)][0], G.title]).lower()
    return not any(w in words for w in ("knit", "jersey", "stretches", "fleece", "sweatshirt"))


def main_cloth(G):
    """The fabric most of it is cut from."""
    size = {}
    for pc in G.pieces:
        for fab, n, how in pc.cuts:
            x0, x1, y0, y1 = pc.bbox
            size[fab] = size.get(fab, 0.0) + n * (x1 - x0) * (y1 - y0)
    return max(size, key=size.get)


def items(G):
    out = []
    main = main_cloth(G)
    for pc in G.pieces:
        for fab, n, how in pc.cuts:
            if fab == main:
                out += [(pc, how)] * (n // 2) + [(pc, "single")] * (n % 2) if how in ("pair", "two") else [(pc, how)] * n
    return out


FLAT_SAVES = 0.94         # opened out flat has to save this much: folded is half the cutting


class Flat:
    """One copy of a piece as it lies on cloth that is not folded: opened out where it is cut on the fold, or turned over."""

    def __init__(self, pc, how, over=False):
        cut = np.asarray(pc.cutline, float)
        grain = np.asarray(pc.grain if pc.grain is not None else ((0, 0), (0, 1)), float)
        if how == "fold":
            a, b = (np.asarray(p, float) for p in max(pc.fold, key=lambda f: np.hypot(*(np.asarray(f[1], float) - np.asarray(f[0], float)))))
            d = (b - a) / np.hypot(*(b - a))
            other = a + 2 * ((cut - a) @ d)[:, None] * d - (cut - a)
            on = np.abs((cut - a) @ np.array([-d[1], d[0]])) < 0.6                  # the edge on the fold: left out, so that the halves join there
            k = np.where(on)[0]
            if len(k) >= 2:
                k0 = max(k, key=lambda i: not on[(i + 1) % len(cut)])               # the last point on the fold: the outline leaves it here
                run = [(k0 + i) % len(cut) for i in range(len(cut))]
                last = next(i for i in range(1, len(run)) if on[run[i]])
                half = cut[run[:last + 1]]
                cut = np.vstack([half, other[run[:last + 1]][::-1][1:-1]])
        elif over:
            cut, grain = cut * [-1.0, 1.0], grain * [-1.0, 1.0]
        self.cutline, self.grain, self.fold, self.notches = cut, grain, [], []
        self.id, self.name, self.ref, self.piece, self.over = pc.id, pc.name, pc.ref, pc, over
        lo, hi = cut.min(axis=0), cut.max(axis=0)
        self.bbox = (lo[0], hi[0], lo[1], hi[1])


def lay_out(Gs, width):
    """(placed, length, flat): these garments cut together, on the cloth folded lengthwise or opened out flat, whichever takes clearly less."""
    import wardrobe as W
    todo = [it for G in Gs for it in items(G)]
    placed, length = W.pack(todo, width / 2)
    singles = []
    for pc, how in todo:
        singles += [Flat(pc, how), Flat(pc, how, True)] if how in ("pair", "two") else [Flat(pc, how)]
    laid, long_ = W.pack([(f, "single") for f in singles], width)
    if long_ < FLAT_SAVES * length:
        return laid, long_, True
    return placed, length, False


def plan(raw, m, length, width, then=None, builds=None):
    """The rounds: [dict(title, keys, why, length, placed, flat, start, fits)], and what is left (mm, never below 0). length, width: mm of the
    cloth. then: a garment for round 3."""
    import wardrobe as W
    build = lambda k: (builds or {}).get(k) or W.build_garment(k, raw, m)
    first = [build(k) for k in muslins(raw)]
    todo = [("Round 1: the fitting muslins", first, "Sew both, try them on, and write down what you see with \"I sewed this\"."),
            ("Round 2: both again, corrected", first, "Make the patterns anew first: they follow the corrections. Leave out the one that already fits.")]
    if then:
        G = build(then)
        todo.append(("Round 3: %s, in muslin" % G.title.lower(), [G], "Its main pieces, before you cut the good cloth. Without lining, interfacing or pockets' insides."))
    out, at, laid = [], 0.0, {}
    for title, Gs, why in todo:
        keys = tuple(G.key for G in Gs)
        if keys not in laid:
            laid[keys] = lay_out(Gs, width)
        placed, long_, flat = laid[keys]
        start = at + (MARGIN if at else 0.0)
        out.append(dict(title=title, keys=list(keys), names=[G.title for G in Gs], why=why, length=long_, placed=placed, flat=flat, start=start,
                        fits=start + long_ <= length + 1e-6))
        if out[-1]["fits"]:
            at = start + long_
    return out, max(0.0, length - at)


FOLDED = "Fold the cloth lengthwise and cut through both layers."
FLAT = "Open the cloth out flat, one layer: trace each piece, then turn it over for the other side. It takes clearly less cloth than folded."


def say(mm, unit="in"):
    return "%.2f m" % (mm / 1000) if unit == "cm" else "%.1f yd" % (mm / YARD)


def words(rounds, left, unit="in"):
    """The plan in lines of text."""
    out = []
    for r in rounds:
        out.append("%s  (%s)%s" % (r["title"], say(r["length"], unit), "" if r["fits"] else "  DOES NOT FIT any more"))
        for k, name in zip(r["keys"], r["names"]):
            if r is rounds[0]:
                out.append("    %s: %s." % (name, WHY[k]))
        out.append("    %s" % r["why"])
        if r["fits"]:
            out.append("    " + (FLAT if r["flat"] else FOLDED))
    out.append("Left over: %s." % say(left, unit))
    return out


def draw(rounds, left, width, path, unit="in", who=""):
    """The plan as a PDF or PNG: the cloth folded lengthwise, one round under the other."""
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib.figure import Figure
    from matplotlib.patches import Polygon, Rectangle
    shown = [r for r in rounds if r["fits"]] or rounds[:1]
    fig = Figure(figsize=(11, 8.5))
    fig.text(0.04, 0.955, "Your muslin, laid out%s" % (" for %s" % who if who else ""), fontsize=16, fontweight="bold")
    fig.text(0.04, 0.925, "%s wide. %s are left over. Cut one round at a time: the second waits for what the first one teaches." % (
        "%.0f cm" % (width / 10) if unit == "cm" else '%.0f"' % (width / 25.4), say(left, unit)), fontsize=9)
    longest = max(r["length"] for r in shown)
    h = 0.86 / len(shown)
    tints = ("#cfe3f7", "#f7dfc6", "#d9efd3")
    for i, r in enumerate(shown):
        ax = fig.add_axes([0.04, 0.90 - (i + 1) * h + 0.035, 0.92, h - 0.075])
        ax.set_xlim(-10, longest + 10)
        wide = width if r["flat"] else width / 2
        ax.set_ylim(-width * 0.02, wide + width * 0.02)
        ax.set_aspect("equal", anchor="NW")
        ax.axis("off")
        ax.set_title("%s: %s, %s" % (r["title"], say(r["length"], unit), "opened out flat, one layer" if r["flat"] else "folded lengthwise, the fold below"),
                     loc="left", fontsize=11, fontweight="bold")
        ax.add_patch(Rectangle((0, 0), r["length"], wide, facecolor="white", edgecolor="0.3", lw=1.0))
        if not r["flat"]:
            ax.plot([0, r["length"]], [0, 0], color="0.1", lw=2.5)
        prefix = {k[0]: n for n, k in enumerate(sorted({pc.id.rstrip("0123456789") for pc, _, _ in r["placed"]}))}
        for pc, how, poly in r["placed"]:
            ax.add_patch(Polygon(poly, closed=True, facecolor=tints[prefix[pc.id[0]] % 3], edgecolor="0.25", lw=0.7))
            lo, hi = poly.min(axis=0), poly.max(axis=0)
            note = "\nturned over" if getattr(pc, "over", False) else "" if how in ("pair", "two") or r["flat"] else "\non the fold" if how == "fold" else "\none layer"
            ax.text(*((lo + hi) / 2), "%s %s%s" % (pc.id, pc.name.lower(), note), ha="center", va="center", fontsize=6.5)
    fig.savefig(path, dpi=110)


def selftest():
    import tempfile
    import wardrobe as W
    ok = True

    def check(good, what):
        nonlocal ok
        ok &= bool(good)
        print("  [%s] %s" % ("PASS" if good else "FAIL", what))
    here = os.path.join(os.path.dirname(HERE), "models")
    for who, then, no in (("mens", "shirt", "tee"), ("womens", "dress", "hoodie")):
        raw, m = W.load_measurements(os.path.join(here, who + "_sample.json"))
        B = {k: W.build_garment(k, raw, m) for k in muslins(raw) + [then, no]}
        rounds, left = plan(raw, m, 10 * YARD, 45 * 25.4, then, B)
        half, used = 45 * 25.4 / 2, 0.0
        area = lambda p: abs(float(np.sum(p[:, 0] * np.roll(p[:, 1], -1) - np.roll(p[:, 0], -1) * p[:, 1]))) / 2
        for r in rounds:
            pts = np.vstack([p for _, _, p in r["placed"]])
            used += r["length"] if r["fits"] else 0.0
            # cloth used by all copies: the same as the pieces' own
            need = sum(area(np.asarray(pc.cutline)) * (2 if how in ("pair", "two", "fold") else 1) for k in r["keys"] for pc, how in items(B[k]))
            have = sum(area(p) * (2 if how in ("pair", "two", "fold") else 1) for _, how, p in r["placed"])
            grid = np.zeros((int(2 * half) // 4 + 2, int(r["length"]) // 4 + 2), int)
            for _, _, p in r["placed"]:
                xs, ys = np.meshgrid(np.arange(grid.shape[1]) * 4.0, np.arange(grid.shape[0]) * 4.0)
                grid += W.MplPath(p).contains_points(np.c_[xs.ravel(), ys.ravel()]).reshape(grid.shape)
            check(pts.min() > -1e-6 and pts[:, 1].max() <= half * (2 if r["flat"] else 1) + 1e-6 and pts[:, 0].max() <= r["length"] + 1e-6 and
                  grid.max() <= 1 and abs(have - need) < 0.002 * need, "%s, %s: every piece is on the cloth and none on another, %s%s" % (
                      who, r["title"].lower(), say(r["length"]), ", flat" if r["flat"] else ""))
        alone = sum(W.pack(items(B[k]), half)[1] for k in rounds[0]["keys"])
        check(rounds[0]["length"] <= alone + 1e-6 and all(r["fits"] for r in rounds[:2]) and abs(10 * YARD - used - (sum(r["fits"] for r in rounds) - 1) * MARGIN - left) < 1,
              "%s: cut together they take %s, folded and one after the other %s; ten yards hold both rounds, %s are left" % (
                  who, say(rounds[0]["length"]), say(alone), say(left)))
        short, rest = plan(raw, m, rounds[0]["length"] + 100, 45 * 25.4, then, B)
        check([r["fits"] for r in short] == [True, False, False] and abs(rest - 100) < 1 and any("DOES NOT FIT" in w for w in words(short, rest)),
              "%s: on a shorter piece only the first round fits, and the plan says so" % who)
        check(in_muslin(B[then]) and not in_muslin(B[no]), "%s: a %s can be tried in muslin, a %s cannot (it stretches)" % (who, then, no))
    with tempfile.TemporaryDirectory() as d:
        draw(rounds, left, 45 * 25.4, os.path.join(d, "plan.pdf"))
        check(os.path.getsize(os.path.join(d, "plan.pdf")) > 5000, "the plan as a PDF")
    print("YARDS SELFTEST", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--length", default="10yd", help="how much muslin there is, e.g. 10yd or 9m")
    ap.add_argument("--width", default="45in", help="how wide it is, e.g. 45in or 150cm")
    ap.add_argument("--then", help="a garment to try in muslin after the fitting muslins, e.g. shirt")
    ap.add_argument("--measurements")
    ap.add_argument("--out", help="the plan as a .pdf or .png")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    import wardrobe as W
    path = a.measurements or W.default_measurements()
    raw, m = W.load_measurements(path)
    length, width = parse_length(a.length), W.parse_width(a.width)
    rounds, left = plan(raw, m, length, width, a.then)
    unit = "cm" if a.length.strip().lower().endswith("m") else "in"
    print("\n".join(words(rounds, left, unit)))
    if a.out:
        draw(rounds, left, width, a.out, unit)
        print("wrote", a.out)
    return 0


def parse_length(text):
    """'10yd', '10 yards', '9m', '9,5 m', or a plain number of yards -> mm."""
    import re
    got = re.fullmatch(r"\s*([0-9]+(?:[.,][0-9]+)?)\s*(yd|yds|yard|yards|m|metre|metres|meter|meters)?\s*", str(text).lower())
    v = float(got.group(1).replace(",", ".")) if got else 0.0
    if not 0 < v <= 200:
        raise ValueError("How much muslin? For example 10 yd or 9 m.")
    return v * (1000.0 if (got.group(2) or "yd").startswith("m") else YARD)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
