#!/usr/bin/env python3
"""
needs.py — which measurements a garment is drafted from (IMPROVEMENTS.md, 41).

NEEDS is not written by hand: find() drafts every garment for eight bodies (average, with a belly, pear, apple ...), with every
option, changes one measurement at a time and looks whether a piece changed; the selftest does it again and compares. So the app can
make a skirt from the hips and a length, and asks a shirt's own measurements by name.

    missing(data, garment)   the measurements this garment still lacks for this person
    shown(garment, data)     those worth a field on the form for it: needed, and used when given
    python tools\\needs.py --selftest      python tools\\needs.py --find   (prints the tables anew)

What a garment does not need is filled in from the others where a dress form or a check wants a number (fit.complete).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

import fit

# garment -> the measurements that change its pieces on some body, as it is designed by itself
NEEDS = {
    "tee": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "bicep", "waist_hip"),
    "shirt": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "wrist", "waist_hip"),
    "pants": ("seat", "pant_waist", "inseam", "rise", "thigh", "crotch_length"),
    "vest": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "waist_hip"),
    "jacket": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "waist_hip"),
    "sport_coat": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "waist_hip"),
    "jeans": ("seat", "pant_waist", "inseam", "rise", "thigh", "crotch_length"),
    "winter_coat": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "waist_hip"),
    "summer_jacket": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "waist_hip"),
    "work_coat": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "waist_hip"),
    "work_coat_hood": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "waist_hip"),
    "shorts": ("seat", "pant_waist", "inseam", "rise", "thigh", "crotch_length"),
    "pajamas": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "inseam", "rise", "waist_hip",
             "thigh", "crotch_length"),
    "skirt": ("seat", "skirt_length"),
    "blouse": ("chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "bicep", "high_bust", "apex_depth", "apex_span", "waist_hip"),
    "dress": ("chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "bicep", "high_bust", "apex_depth", "apex_span", "waist_hip",
             "dress_length"),
    "womens_pants": ("seat", "inseam", "rise", "thigh", "crotch_length"),
    "sweatshirt": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "wrist", "waist_hip"),
    "hoodie": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "wrist", "waist_hip"),
    "womens_shirt": ("chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "wrist", "high_bust", "apex_depth",
             "apex_span", "waist_hip"),
    "muslin_top": ("height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "wrist", "waist_hip"),
    "muslin_bodice": ("chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve", "bicep", "wrist", "high_bust", "apex_depth",
             "apex_span", "waist_hip"),
    "muslin_pants": ("seat", "pant_waist", "inseam", "rise", "thigh", "crotch_length"),
}
# garment -> {option: {value: what it needs besides}}
WITH = {
    "tee": {"sleeves": {"three_quarter": ("sleeve",), "long": ("sleeve", "wrist"), "long_band": ("sleeve", "wrist")}},
    "pajamas": {"sleeves": {"long_cuff": ("wrist",), "long_band": ("wrist",)}},
    "blouse": {"sleeves": {"three_quarter": ("sleeve",), "long": ("sleeve", "wrist"), "long_cuff": ("sleeve", "wrist"), "long_band": ("sleeve",
             "wrist"), "bell": ("sleeve",), "bishop": ("sleeve", "wrist")}},
    "dress": {"sleeves": {"three_quarter": ("sleeve",), "long": ("sleeve", "wrist"), "long_cuff": ("sleeve", "wrist"), "long_band": ("sleeve",
             "wrist"), "bell": ("sleeve",), "bishop": ("sleeve", "wrist")}},
}
# garment -> {option: {value: what it does not need then}}
LESS = {"tee": {"sleeves": {"none": ("bicep",)}}, "blouse": {"sleeves": {"none": ("bicep",)}}, "dress": {"sleeves": {"none": ("bicep",)}},
        "womens_shirt": {"sleeves": {"none": ("sleeve", "bicep", "wrist")}}}
# garment -> {a measurement that may stay empty: what its average is worked out from}
INSTEAD = {
    "skirt": {"skirt_length": ("height",)},
    "blouse": {"waist_hip": ("height",)},
    "dress": {"waist_hip": ("height",), "dress_length": ("height",)},
    "womens_shirt": {"waist_hip": ("height",)},
    "muslin_bodice": {"waist_hip": ("height",)},
}
# garment -> only named in its words (how long to cut the elastic): left out, the words tell how to measure it on the spot
WORDS = {"skirt": ("waist_body",), "womens_pants": ("waist_body",), "pajamas": ("pant_waist",)}

KEYS = [k for k in fit.REQUIRED + fit.OPTIONAL if k != "bust"]        # (the bust is the chest's field in the form)


def _given(data, key):
    try:
        return float((data or {}).get(key) or 0) > 0
    except (TypeError, ValueError):
        return False


def _uses(data, garment):
    """Everything the garment is drafted from for this person: with their design of it, and with what stands in for an empty measurement."""
    import design
    want = set(NEEDS.get(garment, KEYS))                 # (one that is not in the table yet: everything)
    if garment in WITH or garment in LESS:
        options = design.for_garment(data or {}, garment)["options"]
        for key, by in WITH.get(garment, {}).items():
            want |= set(by.get(options.get(key), ()))
        for key, by in LESS.get(garment, {}).items():
            want -= set(by.get(options.get(key), ()))
    for k, by in INSTEAD.get(garment, {}).items():
        if k in want and not _given(data, k):
            want |= set(by)
    return want


def missing(data, garment):
    """The measurements without which this garment cannot be drafted for this person, in the form's order."""
    want = _uses(data, garment)
    return [k for k in fit.REQUIRED if k in want and not _given(data, k)]


def needed(data, garments):
    """Everything these garments must have, there or not (fit.check_measurements(needed=...))."""
    want = set().union(*(_uses(data, g) for g in garments)) if garments else set()
    return [k for k in fit.REQUIRED if k in want]


def shown(garment, data=None):
    """The fields to show for a garment: what it is drafted from (needed or not), and what its words use."""
    want = _uses(data, garment) | set(WORDS.get(garment, ()))
    return [k for k in KEYS if k in want]


def names(keys):
    return ", ".join(fit.LABEL[k].lower() for k in keys)


# ------------------------------------------------------------------ finding them

def bodies(garment):
    """The bodies to try a garment on, with every measurement that may stay empty filled in."""
    import womens
    women = [fit.woman(1070, 1630, s) for s in ("average", "pear", "apple", "hourglass")] + [fit.woman(900, 1650, "pear")]
    men = [fit.man(1020, 1780, s) for s in ("average", "belly", "athletic")]
    out = women if garment in womens.WOMENS else men + women
    for n, b in enumerate(out):
        b.setdefault("waist_hip", 0.123 * b["height"])
        b["thigh"], b["crotch_length"] = (0.6 if n % 2 == 0 else 0.76) * b["seat"], fit.crotch_usual(b)
        b.pop("bust", None)
    return out


def designs(garment):
    """[(option, value, the options to build it with)]: each option of the garment by itself at each of its values."""
    import design
    out = []
    for key, _label, kind, default, extra in design.OPTIONS.get(garment, []):
        values = [not default] if kind == "bool" else [v for v, _ in extra if v != default] if kind == "choice" else [v for v in extra if v != default]
        for v in values:
            more = design.WHEN.get(garment, {}).get(key)
            out.append((key, v, dict({more[0]: more[1][0] if isinstance(more[1], tuple) else more[1]} if more else {}, **{key: v})))
    return out


def _lines(garment, body, options):
    import wardrobe as W
    raw = dict(body, design={garment: {"options": options}}) if options else dict(body)
    m = {k: v for k, v in body.items()}
    if "chest" in m:
        raw["bust"] = m["bust"] = m["chest"]
    return outlines(W.build_garment(garment, raw, m))


def outlines(G):
    """Everything drawn on the pieces, without the words."""
    spots = lambda ps: [tuple(np.asarray(p, float).ravel()) for p in ps]
    return [(spots(pc.seam), spots(pc.cutline), [(kind, spots(q)) for q, kind in pc.lines], spots(n[0] for n in pc.notches),
             repr(pc.buttons), repr(pc.holes)) for pc in G.pieces]


def _changed(job):
    """Those of the job's keys that change a piece of the garment on this body."""
    garment, body, options, keys = job
    was, out = _lines(garment, body, options), []
    keys = [k for k in keys if k in body]
    if all(_lines(garment, dict(body, **{k: body[k] + d for k in keys}), options) == was for d in (25.0, -25.0)):
        return out                                          # all of them at once change nothing: no need to try each
    for k in keys:
        if any(_lines(garment, dict(body, **{k: body[k] + d}), options) != was for d in (25.0, -25.0)):
            out.append(k)
    return out


def find_all():
    """(NEEDS, WITH, INSTEAD), found by trying: first the standard designs on an average body, then what else the other bodies, the options and
    the empty measurements bring in."""
    from concurrent.futures import ProcessPoolExecutor
    import wardrobe  # noqa: F401  (registers every garment)
    from garments import BUILDERS
    order = lambda ks: tuple(k for k in KEYS if k in ks)
    with ProcessPoolExecutor(min(12, os.cpu_count() or 1)) as pool:
        run = lambda jobs: list(pool.map(_changed, jobs))
        on = {g: bodies(g) for g in BUILDERS}
        got = {g: set(r) for g, r in zip(on, run([(g, b[0], {}, KEYS) for g, b in on.items()]))}
        more = [(g, b) for g, bs in on.items() for b in bs[1:]]
        for (g, _b), r in zip(more, run([(g, b, {}, [k for k in KEYS if k not in got[g]]) for g, b in more])):
            got[g] = got[g] | set(r)
        options = [(g, key, value, o) for g in on for key, value, o in designs(g)]
        extra, instead = {}, {}
        for (g, key, value, _o), r in zip(options, run([(g, on[g][0], o, [k for k in KEYS if k not in got[g]]) for g, key, value, o in options])):
            if r:
                extra.setdefault(g, {}).setdefault(key, {})[value] = order(r)
        empty = [(g, k, b) for g in on for k in fit.OPTIONAL if k in got[g] for b in on[g][:3]]
        for (g, k, _b), r in zip(empty, run([(g, {q: v for q, v in b.items() if q != k}, {}, [q for q in fit.REQUIRED if q not in got[g]]) for g, k, b in empty])):
            if r:
                instead.setdefault(g, {})[k] = order(set(r) | set(instead.get(g, {}).get(k, ())))
    return {g: order(ks) for g, ks in got.items()}, extra, instead


# ------------------------------------------------------------------ selftest

def selftest():
    import json
    import wardrobe as W
    failures = []

    def check(name, ok, detail=""):
        print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, "  " + detail if detail and not ok else ""))
        if not ok:
            failures.append(name)
    got, extra, instead = find_all()
    odd = ["%s: %s" % (g, [t for t in (got[g], extra.get(g), instead.get(g))]) for g in got
           if (got[g], extra.get(g), instead.get(g)) != (NEEDS.get(g), WITH.get(g), INSTEAD.get(g))]
    check("the tables are what drafting shows (%d garments; if a draft changed, run --find and paste them)" % len(got), not odd, "; ".join(odd))
    with open(os.path.join(HERE, "..", "models", "womens_sample.json"), encoding="utf-8") as f:
        full = json.load(f)
    # every garment from its own measurements alone is the garment from all of them
    differs = []
    for g in got:
        few = {k: v for k, v in full.items() if k in shown(g, full) or k.startswith("_")}
        if "chest" in few:
            few["bust"] = full.get("bust", few["chest"])
        lines = lambda d: outlines(W.build_garment(g, d, fit.numeric(d)))
        if missing(few, g) or lines(few) != lines(full):
            differs.append("%s (%s)" % (g, missing(few, g)))
    check("a garment drafted from its own measurements alone is the same to the last point", not differs, "; ".join(differs))
    two = {"seat": 1120.0, "skirt_length": 620.0}
    G = W.build_garment("skirt", two, fit.numeric(two))
    said = " ".join(G.notions + [t for s in G.steps for t in s["body"]])
    check("a skirt from the hips and a length; its elastic is measured on the spot", missing(two, "skirt") == [] and len(G.pieces) >= 1
          and "round your waist" in said and G.guessed and not [c for c in G.checks if (c[1] < c[2] if c[3] is None else abs(c[1] - c[2]) > c[3])], said)
    check("a shirt then asks for its own by name", names(missing(two, "shirt")).startswith("height, bust / chest, waist, neck, shoulder width"), names(missing(two, "shirt")))
    check("without a skirt length the height is asked for", missing({"seat": 1120.0}, "skirt") == ["height"])
    long = dict(full, design={"tee": {"options": {"sleeves": "long"}}})
    check("a T-shirt asks for the arm and the wrist only with long sleeves", "sleeve" not in shown("tee", full) and {"sleeve", "wrist"} <= set(shown("tee", long)),
          str((shown("tee", full), shown("tee", long))))
    # an option that needs less: its patterns do not change with what is left out, and draft without it
    odd = []
    for g, by in LESS.items():
        for key, values in by.items():
            for v, less in values.items():
                body, opt = bodies(g)[0], {key: v}
                odd += ["%s without %s: %s" % (g, key, k) for k in _changed((g, body, opt, [k for k in less if k in body]))]
                few = dict({k: q for k, q in full.items() if k not in less}, design={g: {"options": opt}})
                if missing(few, g) or set(less) & set(shown(g, few)) or not W.build_garment(g, few, fit.numeric(few)).pieces:
                    odd.append("%s asks for %s" % (g, missing(few, g)))
    check("a top without sleeves does not ask for the arm", not odd, "; ".join(odd))
    m, guessed = fit.complete(fit.numeric(full))
    check("nothing is filled in where nothing is missing", guessed == [] and m == fit.numeric(full))
    m, guessed = fit.complete(two)
    check("what is filled in is a possible person", not [i for i in fit.check_measurements(m) if i[0] == "error"] and m["seat"] == 1120.0 and "height" in guessed, str(guessed))
    print("NEEDS SELFTEST", "FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    if "--find" in sys.argv:
        for NAME, FOUND in zip(("NEEDS", "WITH", "INSTEAD"), find_all()):
            print("%s = {" % NAME)
            for G_, R_ in FOUND.items():
                print('    "%s": %s,' % (G_, str(R_).replace("'", '"')))
            print("}")
        sys.exit(0)
    print(__doc__)
