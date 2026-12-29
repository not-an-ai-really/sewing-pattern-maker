#!/usr/bin/env python3
"""
trust.py - what is known about a pattern, and what is not (IMPROVEMENTS.md, 63). The same words on the garment's card, in the booklet, on
the PDF's first page, in the projector's status line and in a shared project.

    drafted         it was calculated; nothing more
    seam-checked    the edges that are sewn together are as long as they should be, on paper
    muslin sewn     this garment, or the fitting muslin for it, was sewn and written down with "I sewed this..."
    fit recorded    what was seen on it was written down: that it fits, or the corrections it led to
    3D compared     somebody looked whether the 3D view showed what the sewn garment does

An option that nobody has sewn is never said to fit: words() says "not sewn yet" and what to sew first.

    python tools\\trust.py --selftest
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import sewn

STEPS = ("drafted", "seam-checked", "muslin sewn", "fit recorded", "3D compared")


def muslin_of(garment):
    """The fitting muslin that tests what this garment is drafted from; None when there is none for it."""
    if garment in sewn.MUSLINS:
        return None
    kinds = sewn.parts(garment)
    return "muslin_pants" if "trousers" in kinds else "muslin_bodice" if "bodice" in kinds else "muslin_top" if "top" in kinds else None


def failed(G):
    """The checks of a draft that do not hold: [label]. (As wardrobe.failed_checks; here for a draft that is only its checks.)"""
    return [c[0] for c in G.checks if (c[1] < c[2] if c[3] is None else abs(c[1] - c[2]) > c[3])]


def of(data, garment, G=None, code=None):
    """What is known: dict(steps=[those of STEPS that are reached], own=times this garment was sewn, muslin=times its muslin was,
    fits=the last sewing said so, same=the last sewing was cut from this very pattern (None: not known), bad=[checks that fail]).
    G: the draft, when there is one; code: fit.measurement_code of the pattern as it is now."""
    own, muslin = sewn.entries(data, garment), sewn.entries(data, muslin_of(garment)) if muslin_of(garment) else []
    last = own[-1] if own else None
    seen = own + muslin
    bad = failed(G) if G is not None else []
    steps = ["drafted"]
    if G is not None and not bad:
        steps.append("seam-checked")
    if seen:
        steps.append("muslin sewn")
    if any(e.get("fits") or e.get("changed") for e in seen):
        steps.append("fit recorded")
    if any(e.get("view") in ("same", "other") for e in own):
        steps.append("3D compared")
    return dict(steps=steps, own=len(own), muslin=len(muslin), fits=bool(last and last.get("fits")), bad=bad, date=str((last or {}).get("date", "")),
                same=None if last is None or not code or not last.get("code") else str(last["code"]) == str(code))


def words(garment, t):
    """One or two short sentences for what of() found."""
    title = sewn._title
    first = muslin_of(garment)
    out = []
    if t["bad"]:
        out.append("Check first: %s does not match." % t["bad"][0])
    elif "seam-checked" in t["steps"]:
        out.append("Seams checked on paper.")
    if t["own"]:
        what = "Sewn%s" % (" %d times, last" % t["own"] if t["own"] > 1 else "") + (" on %s" % t["date"] if t["date"] else "")
        out.append(what + (" and it fitted" if t["fits"] else "") + ("; the pattern has changed since." if t["same"] is False else "."))
    elif t["muslin"]:
        out.append("Its %s was sewn%s; this garment not yet." % (title(first), " and corrected" if "fit recorded" in t["steps"] else ""))
    else:
        out.append("Not sewn yet: sew the %s first." % title(first) if first else "Not sewn yet: try it in cheap cloth first.")
    return " ".join(out)


def mark(G, raw):
    """On a finished draft: G.trust (of()) and G.trust_words, for the booklet and the PDF's first page."""
    G.trust = of(raw, G.key, G, getattr(G, "code", None))
    G.trust_words = words(G.key, G.trust)


def now(raw, garment):
    """The words for a garment as it is chosen in a person's file, without drafting it: nothing is said of its seams."""
    import design
    import fit
    return words(garment, of(raw, garment, code=fit.measurement_code(design.stamp_cfg(raw, garment))))


def selftest():
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    class Draft:
        def __init__(self, *checks):
            self.checks = list(checks)
    good, bad = Draft(("side seam", 500.0, 500.4, 1.0), ("room", 30.0, 20.0, None)), Draft(("side seam", 500.0, 503.0, 1.0))
    t = of({}, "tee", good)
    check(t["steps"] == ["drafted", "seam-checked"] and words("tee", t) == "Seams checked on paper. Not sewn yet: sew the top muslin first.", words("tee", t))
    t = of({}, "tee", bad)
    check(t["steps"] == ["drafted"] and words("tee", t).startswith("Check first: side seam"), words("tee", t))
    check(of({}, "tee")["steps"] == ["drafted"] and "checked" not in words("tee", of({}, "tee")), "without the draft at hand nothing is said about its seams")
    p = sewn.record({}, "muslin_top", {"date": "2026-11-01", "seen": ["shoulder_drag"]}, {"shoulder_slope": 8}, "all")
    t = of(p, "tee", good)
    check("fit recorded" in t["steps"] and "this garment not yet" in words("tee", t) and "fitted" not in words("tee", t), words("tee", t))
    check(of(p, "jeans")["muslin"] == 0 and of(p, "muslin_top")["own"] == 1, "a top muslin says nothing about trousers")
    p = sewn.record(p, "tee", {"date": "2026-11-20", "fits": True, "code": "AAA111"})
    t = of(p, "tee", good, code="AAA111")
    check(t["same"] is True and words("tee", t) == "Seams checked on paper. Sewn on 2026-11-20 and it fitted.", words("tee", t))
    t = of(p, "tee", good, code="BBB222")
    check("changed since" in words("tee", t), words("tee", t))
    p = sewn.record(p, "tee", {"date": "2026-11-28", "view": "same"})
    t = of(p, "tee", good)
    check(t["steps"] == list(STEPS) and "2 times" in words("tee", t) and "fitted" not in words("tee", t), words("tee", t))
    check(all(isinstance(words(g, of({"sewn": odd}, g)), str) for g in ("skirt", "hoodie", "womens_pants") for odd in (None, [], "x", {"skirt": 5}, {"skirt": [3, {}]})),
          "a file that says something else there does not stop it")
    import wardrobe
    raw, m = wardrobe.load_measurements(os.path.join(os.path.dirname(HERE), "models", "mens_sample.json"))
    G = wardrobe.build_garment("tee", raw, m)
    check(G.trust_words == "Seams checked on paper. Not sewn yet: sew the top muslin first." and now(raw, "tee") == "Not sewn yet: sew the top muslin first.",
          "a draft carries its own words; without one only the sewing is said")
    done = sewn.record(raw, "tee", {"date": "2026-11-20", "fits": True, "code": G.code})
    other = dict(done, chest=raw["chest"] + 20)
    check(now(done, "tee") == "Sewn on 2026-11-20 and it fitted." and "changed since" in now(other, "tee") and "changed since" in wardrobe.build_garment(
        "tee", other, dict(m, chest=m["chest"] + 20)).trust_words, "measured anew after it was sewn: the pattern has changed since")
    odd = [g for g in wardrobe.BUILDERS if g != "custom" and "fits" in words(g, of({}, g))]
    check(not odd, "no garment is said to fit before it was sewn")
    print("TRUST %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(selftest())
