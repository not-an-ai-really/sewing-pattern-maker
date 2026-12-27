#!/usr/bin/env python3
"""
same.py - did a change in the code change a printed pattern?

    python tools\\same.py keep  before        every garment as it is drafted now, kept as out\\same\\before.json
    python tools\\same.py check before        drafted again and compared: which pieces changed, and what about them
    python tools\\same.py check before --only cut   just one aspect (seam, cut, marks, words, steps, finished)

What is drafted: every garment for the three sample files, every option of every garment one at a time, and a few
made-up bodies that are hard to fit. Compared to the last digit that matters (0.001 mm), aspect by aspect, so "the
stitching lines are the same, the cut lines of these pieces are not" is a line of the answer.
"""
import argparse
import hashlib
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
KEPT = os.path.join(HERE, "..", "out", "same")
ASPECTS = ("seam", "cut", "marks", "words", "steps", "finished")


def people():
    """{name: (the person's file, measurements)}: the samples, and bodies that are hard to fit."""
    import fit
    import wardrobe as W
    out = {}
    for f in ("measurements", "mens_sample", "womens_sample"):
        out[f] = W.load_measurements(os.path.join(HERE, "..", "models", f + ".json"))
    for name, m in (("man belly 1220", fit.man(1220, shape="belly")), ("man short 920", fit.man(920, height=1600.0)),
                    ("woman pear 930", fit.woman(930, shape="pear")), ("woman hourglass 1150", fit.woman(1150, shape="hourglass"))):
        out[name] = (dict(m), dict(m))
    return out


def jobs():
    """[(garment, person, options)]"""
    import design
    import sweep
    from garments import BUILDERS
    out = []
    for g in BUILDERS:
        for p in people():
            out.append((g, p, {}))
        who = "womens_sample" if sweep._is_womens(g) else "mens_sample"
        for key, _label, kind, default, extra in design.OPTIONS.get(g, []):
            values = [not default] if kind == "bool" else list(extra) if kind == "int" else [v[0] for v in extra]
            out += [(g, who, {key: v}) for v in values if v != default]
    return out


def _digest(*things):
    h = hashlib.sha1()

    def put(a):
        if isinstance(a, (str, bool)) or a is None:
            h.update(repr(a).encode())
        elif isinstance(a, (int, float)) or hasattr(a, "dtype") and getattr(a, "ndim", 1) == 0:
            h.update(("%.3f" % (round(float(a), 3) + 0.0)).encode())
        else:
            h.update(b"(")
            for x in a:
                put(x)
            h.update(b")")
    for t in things:
        put(t)
    return h.hexdigest()[:12]


def one(job):
    """{piece or "garment": {aspect: digest}} of one garment, or the error."""
    import wardrobe as W
    g, p, opts = job
    raw, m = people()[p]
    raw = dict(raw)
    raw.pop("design", None)
    if opts:
        raw["design"] = {g: {"options": opts, "edits": [], "link": True}}
    try:
        G = W.build_garment(g, raw, m)
    except Exception as ex:                              # noqa: BLE001 - an error is an answer too
        return {"error": "%s: %s" % (type(ex).__name__, ex)}
    out = {}
    for pc in G.pieces:
        out[pc.name] = {"seam": _digest(pc.seam, pc.edges), "cut": _digest(pc.cutline, pc.sa),
                        "marks": _digest(pc.lines, pc.notches, pc.buttons, pc.holes, pc.grain),
                        "words": _digest([(t, s, r) for _, t, s, r in pc.texts], pc.info, repr(pc.cuts), repr(sorted(pc.joins.items())))}
    out["(garment)"] = {"steps": _digest([(s["title"], s["body"]) for s in G.steps], G.notions, G.prep[:]),
                        "finished": _digest([(a, b) for a, b in G.finished]),
                        "seam": _digest([pc.name for pc in G.pieces])}
    return out


def name_of(job):
    g, p, opts = job
    return "%s / %s%s" % (g, p, "".join(" / %s=%s" % kv for kv in opts.items()))


def draft_all(workers=None):
    todo = jobs()
    with ProcessPoolExecutor(workers or max(1, (os.cpu_count() or 2) - 2)) as ex:
        return {name_of(j): r for j, r in zip(todo, ex.map(one, todo, chunksize=2))}


def compare(old, new):
    """[(garment build, piece, [aspects])]: what is not the same."""
    out = []
    for k in sorted(set(old) | set(new)):
        a, b = old.get(k), new.get(k)
        if a is None or b is None:
            out.append((k, "(build)", ["only " + ("now" if a is None else "before")]))
            continue
        for pc in dict.fromkeys(list(a) + list(b)):
            x, y = a.get(pc), b.get(pc)
            if x == y:
                continue
            if not isinstance(x, dict) or not isinstance(y, dict):
                out.append((k, pc, ["only " + ("now" if x is None else "before") if x is None or y is None else str(y)]))
            else:
                out.append((k, pc, [s for s in ASPECTS if x.get(s) != y.get(s)]))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("what", choices=["keep", "check"])
    ap.add_argument("name")
    ap.add_argument("--only", choices=ASPECTS, help="compare one aspect")
    ap.add_argument("--all", action="store_true", help="print every build, not the pieces summed up")
    args = ap.parse_args(argv)
    path = os.path.join(KEPT, args.name + ".json")
    now = draft_all()
    if args.what == "keep":
        os.makedirs(KEPT, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(now, f, indent=0, sort_keys=True)
        print("%d builds kept in %s (%d with an error)" % (len(now), os.path.normpath(path), sum("error" in v for v in now.values())))
        return 0
    with open(path, encoding="utf-8") as f:
        old = json.load(f)
    diff = [(k, pc, [a for a in asp if not args.only or a == args.only or a not in ASPECTS]) for k, pc, asp in compare(old, now)]
    diff = [d for d in diff if d[2]]
    if args.all:
        for k, pc, asp in diff:
            print("%-60s %-26s %s" % (k, pc, ", ".join(asp)))
    else:
        seen = {}
        for k, pc, asp in diff:
            seen.setdefault((k.split(" / ")[0], pc, ", ".join(asp)), []).append(k)
        for (g, pc, asp), ks in sorted(seen.items()):
            print("%-14s %-26s %-28s in %d builds, e.g. %s" % (g, pc, asp, len(ks), ks[0]))
    print("%d builds: %s" % (len(now), "every one the same" if not diff else "%d differences" % len(diff)))
    return 1 if diff else 0


if __name__ == "__main__":
    sys.exit(main())
