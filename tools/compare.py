#!/usr/bin/env python3
"""
compare.py — copy the fit of a garment you already own and like.

Lay your favourite shirt (trousers, dress ...) flat, measure it, and compare it with the
pattern drafted for you. You get a table (pattern vs yours), the fit style that comes
closest, and the fit corrections that close the rest of the gap; --apply writes them into
the measurements file so every pattern after that follows.

    python tools\\compare.py --garment shirt --flat --unit in --chest 23 --length 30.5 --sleeve 25
    python tools\\compare.py --garment pants --flat --unit cm --hip 56 --inseam 81 --apply
    python tools\\compare.py --garment shirt --chest 1170 --measurements people\\mary.json

Measure the garment buttoned / zipped, lying flat and smooth:
    chest        armpit to armpit across the front           (--flat: x 2)
    waist        across at the narrowest / the waistband     (--flat: x 2)
    hip          across at the fullest, ~20 cm below waist  (--flat: x 2)
    length       tops: back neck seam to hem down the middle; skirts: waist to hem
    sleeve       shoulder seam to the end of the cuff
    inseam       crotch seam to hem along the inside leg
    leg_opening  across the hem of one leg                   (--flat: x 2)
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import fit

MM_PER_IN = 25.4

# key, label, how to measure, circumference? (doubled when measured flat)
FIELDS = [
    ("chest", "Chest / bust", "armpit to armpit across the front", True),
    ("waist", "Waist", "across the narrowest part, or the waistband", True),
    ("hip", "Hips / seat", "across the fullest part, about 20 cm below the waist", True),
    ("length", "Length", "tops: back neck seam to the hem; skirts: waist to hem", False),
    ("sleeve", "Sleeve", "shoulder seam to the end of the cuff", False),
    ("inseam", "Inside leg", "crotch seam to the hem", False),
    ("leg_opening", "Leg opening", "across the hem of one leg", True),
]
FLABEL = {k: l for k, l, _, _ in FIELDS}
TOL = 10.0          # mm: closer than this counts as the same


def finished(G):
    """The garment's finished measurements under the comparison keys."""
    out = {}
    for lab, v in G.finished:
        l = lab.lower()
        if "relaxed" in l or "collar" in l or "cuff" == l or "armhole" in l or "hood" in l:
            continue
        if l in ("chest", "bust", "top chest"):
            out["chest"] = v
        elif l == "waist":
            out["waist"] = v
        elif l in ("hip", "seat", "pants seat"):
            out.setdefault("hip", v)
        elif l.startswith("length") or l.startswith("top length"):
            out.setdefault("length", v)
        elif l.startswith("sleeve"):
            out["sleeve"] = v
        elif l in ("inseam", "pants inseam"):
            out["inseam"] = v
        elif l in ("hem width", "pants hem width"):      # trousers: front + back hem = leg opening
            out["leg_opening"] = v
    return out


def _kind(gname):
    from womens import WOMENS
    if gname in ("pants", "shorts", "muslin_pants"):
        return "trousers"
    if gname in ("skirt",):
        return "skirt"
    if gname in ("womens_pants",):
        return "pull-on"
    if gname in ("dress", "blouse", "muslin_bodice") or gname in WOMENS:
        return "dress"
    return "top"


def compare(gname, raw, m, fav, name=None):
    """fav: {key: mm, finished circumference / length}. Returns dict(rows, style, adjust, notes):
    rows = [(key, label, pattern_mm, yours_mm, diff_mm)] for the pattern as drafted now (the
    person's current fit style and corrections); style = the closest fit style; adjust = the
    person's corrections with the suggested changes added (ready to save)."""
    import wardrobe as W
    cur_style = fit.style_for(raw, gname)
    now = finished(W.build_garment(gname, raw, m, cur_style, name))
    rows = []
    for k, lab, _, _ in FIELDS:
        if k in fav and k in now:
            rows.append((k, lab, now[k], fav[k], fav[k] - now[k]))
    kind = _kind(gname)
    girth = "chest" if ("chest" in fav and "chest" in now) else ("hip" if ("hip" in fav and "hip" in now) else None)
    notes = []
    style, adj = cur_style, dict(fit.adjustments(raw))
    base = now                                   # what the other differences are measured against
    if girth:
        drafts = {st: finished(W.build_garment(gname, raw, m, st, name)) for st in fit.FIT_ORDER}
        by_style = {st: drafts[st].get(girth) for st in fit.FIT_ORDER}
        style = min(fit.FIT_ORDER, key=lambda st: abs(fav[girth] - by_style[st]))
        base = drafts[style]
        resid = fav[girth] - by_style[style]
        if abs(resid) > 20:
            key = {"top": "chest_ease", "dress": "chest_ease", "trousers": "seat_ease", "skirt": "hip_ease",
                   "pull-on": "hip_ease"}[kind] if girth == "chest" else \
                {"trousers": "seat_ease"}.get(kind, "hip_ease")
            adj[key] = adj.get(key, 0.0) + resid
            notes.append("%s: '%s' fit comes closest (%.0f mm); %s %+.0f mm makes up the rest." % (
                FLABEL[girth], style, by_style[style], fit.ADJ[key][1], resid))
        else:
            notes.append("%s: '%s' fit matches yours within %.0f mm." % (FLABEL[girth], style, abs(resid)))
    for k, lab, pat, yours, _ in rows:
        diff = yours - base[k]                   # against the recommended style's draft
        if abs(diff) < TOL or k == girth:
            continue
        key = None
        if k == "waist" and kind in ("top", "dress"):
            key = "waist_ease"
        elif k == "hip" and kind in ("dress", "skirt", "pull-on"):
            key = "hip_ease"
        elif k == "hip" and kind == "trousers":
            key = "seat_ease"
        elif k == "length":
            key = "skirt_length" if kind == "skirt" else ("top_length" if kind in ("top", "dress") else None)
        elif k == "sleeve":
            key = "sleeve_length"
        elif k == "inseam":
            key = "leg_length"
        if key:
            adj[key] = adj.get(key, 0.0) + diff
            notes.append("%s: yours is %+.0f mm: %s %+.0f mm." % (lab, diff, fit.ADJ[key][1], diff))
        else:
            notes.append("%s: yours is %+.0f mm (no correction for this; change the measurement or the "
                         "garment's constants)." % (lab, diff))
    for k in list(adj):
        lo, hi = fit.ADJ[k][5], fit.ADJ[k][6]
        if not lo <= adj[k] <= hi:
            notes.append("%s %+.0f mm is past the limit (%+d..%+d): capped. Check the measurement." % (
                fit.ADJ[k][1], adj[k], lo, hi))
            adj[k] = max(lo, min(hi, adj[k]))
        adj[k] = round(adj[k])
        if not adj[k]:
            del adj[k]
    notes.append("Fit corrections apply to every garment you make; the fit style only to this one.")
    return dict(rows=rows, style=style, current_style=cur_style, adjust=adj, notes=notes)


def apply(raw, gname, result):
    """Write the suggestion into a person dict (in place): fit style for this garment + corrections."""
    raw.setdefault("fit", {})[gname] = result["style"]
    if result["adjust"]:
        raw["adjust"] = dict(result["adjust"])
    else:
        raw.pop("adjust", None)
    return raw


def main(argv=None):
    from garments import BUILDERS
    import wardrobe as W
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--garment", required=True, choices=list(BUILDERS))
    ap.add_argument("--measurements", default=W.default_measurements())
    ap.add_argument("--unit", choices=["mm", "cm", "in"], default="mm")
    ap.add_argument("--flat", action="store_true", help="chest / waist / hip / leg opening were measured "
                                                         "across the flat garment (doubled)")
    for k, lab, how, _ in FIELDS:
        ap.add_argument("--" + k.replace("_", "-"), dest=k, type=float, help="%s: %s" % (lab, how))
    ap.add_argument("--apply", action="store_true", help="save the suggestion in the measurements file")
    args = ap.parse_args(argv)
    f = {"mm": 1.0, "cm": 10.0, "in": MM_PER_IN}[args.unit]
    fav = {}
    for k, _, _, circ in FIELDS:
        v = getattr(args, k)
        if v:
            fav[k] = v * f * (2 if (circ and args.flat) else 1)
    if not fav:
        raise SystemExit("give at least one measurement of your garment (--chest, --length, ...)")
    raw, m = W.load_measurements(args.measurements)
    print("Measurements: %s" % args.measurements)
    res = compare(args.garment, raw, m, fav)
    u = lambda mm: ("%.1f in" % (mm / MM_PER_IN)) if args.unit == "in" else (
        "%.1f cm" % (mm / 10) if args.unit == "cm" else "%.0f mm" % mm)
    print("%-14s %12s %12s %12s" % ("", "pattern", "yours", "difference"))
    for k, lab, pat, yours, diff in res["rows"]:
        print("%-14s %12s %12s %12s" % (lab, u(pat), u(yours), ("+" if diff >= 0 else "-") + u(abs(diff))))
    print("Fit style for %s: %s (now %s)" % (args.garment, res["style"], res["current_style"]))
    for n in res["notes"]:
        print("  " + n)
    if args.apply:
        apply(raw, args.garment, res)
        with open(args.measurements, "w") as fh:
            json.dump(raw, fh, indent=2)
        print("saved to %s" % args.measurements)
    return 0


if __name__ == "__main__":
    sys.exit(main())
