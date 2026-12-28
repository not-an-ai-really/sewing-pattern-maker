#!/usr/bin/env python3
"""
wear.py - can it still be put on? What a pull on the outline did to a garment, in words, when it got too small for the body.

    python tools\\wear.py --selftest

A draft leaves room for the neck, the head, the arms, the hands, the hips and the heels; its checks see to that. A pulled
edge can take it away again, and then the pieces still fit each other and no other note says a word. notes() measures the
garment as it is now (finished.Pieces) against the person's body. wardrobe.build_garment adds what it says to the garment's
notes, which the design window shows and the booklet prints. Only what the design changed is spoken of.
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finished  # noqa: E402

HEAD = 575.0                 # mm round: a neckline that goes over the head opens at least this wide
KNIT = 1.35                  # how far a knit neckline with its rib band stretches
KNITS = ("tee", "sweatshirt", "hoodie")
HEEL = 335.0                 # mm: garments.HEEL, less what nobody would notice
MOVED = 2.0                  # mm: less than this is no change


def _right_of_centre(run):
    """The length of the part of a line that lies on its own half (x >= 0): without a front's lap."""
    out = 0.0
    for a, b in zip(run, run[1:]):
        (ax, ay), (bx, by) = a, b
        if ax < 0 and bx < 0:
            continue
        t = min(1.0, max(0.0, max(ax, bx) / abs(ax - bx))) if min(ax, bx) < 0 else 1.0
        out += t * ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    return out


def neck_round(P):
    """The neckline of a garment that is closed at the front, all round (its overlap once), or None."""
    total = 0.0
    for n in ("FRONT", "TOP FRONT", "BACK", "TOP BACK", "YOKE"):
        pc = P.get(n)
        if pc is None or "neck" not in pc.edges:
            continue
        S = P.S(pc)
        total += sum(_right_of_centre([S[i], S[(i + 1) % len(S)]]) for i in P.segs(pc, "neck"))
    return 2 * total if total else None


def notes(G, all_=False):
    """What the garment got too small for, one sentence each. all_: also when nothing was changed (for the test)."""
    body = getattr(G, "body", None) or {}
    now, was = dict(G.finished), dict(getattr(G, "drafted", G.finished))
    N, D = finished.Pieces(G, False), finished.Pieces(G, True)
    knit, out = G.key in KNITS, []

    def less(v, v0):
        return all_ or (v is not None and v0 is not None and v < v0 - MOVED)

    def say(what, v, part, b, why):
        out.append("%s is now %.0f mm round, %s %.0f mm: %s." % (what, v, part, b, why))

    # the neck and the head
    fr = N.get("FRONT", "TOP FRONT")
    if fr is not None and "lapel" not in fr.edges and "gorge" not in fr.edges and body.get("neck"):
        v, v0 = neck_round(N), neck_round(D)
        if v and less(v, v0):
            slit = next((c[1] - v0 for c in G.checks if "over the head" in c[0]), None)      # (the blouse: with its opening at the back)
            opens = v * KNIT if knit else v + slit if slit is not None else None
            if opens is not None and opens < HEAD:
                say("The neckline%s" % ("" if knit else " with its opening"), v if knit else opens, "a head about", HEAD,
                    "it does not go over it%s" % (", though the knit stretches" if knit else ""))
            elif v < body["neck"] + 8.0:
                say("The neckline", v, "the neck", body["neck"], "it does not go round it" if v < body["neck"] else "hardly any room is left")

    # round the body
    for labels, key, room, part in ((("chest", "bust", "top chest"), "chest", 15.0, "the body"), (("waist",), "waist_body", 5.0, "the body"),
                                    (("hip", "top hip"), "seat", 10.0, "the hips"), (("seat", "pants seat"), "seat", 10.0, "the hips"),
                                    (("thigh", "pants thigh"), "thigh", 5.0, "the thigh")):
        for lab in labels:
            key_ = "bust" if lab == "bust" and body.get("bust") else "pant_waist" if lab == "waist" and "inseam" in now else key
            room_ = -10.0 if key_ == "pant_waist" else room
            if lab in now and body.get(key_) and less(now[lab], was[lab]) and now[lab] < body[key_] * (0.95 if knit else 1.0) + room_:
                what = {"hip": "The hip line"}.get(lab.split()[-1], "The %s" % lab.split()[-1])
                say(what + (" of the trousers" if "pants" in lab else ""), now[lab], part, body[key_], "too tight to close" if key_ == "pant_waist" else "too tight to wear")
    if G.key == "blouse" and body.get("bust") and less(now["waist"], was["waist"]) and now["waist"] < body["bust"] + 15.0:
        say("The waist", now["waist"], "the bust", body["bust"], "it has no opening at the side and does not come down over it")
    for lab in now:
        if "relaxed" in lab and "waist" in lab and body.get("seat") and less(now[lab], was[lab]) and now[lab] < body["seat"] + 10.0:
            say("The top edge before the elastic", now[lab], "the hips", body["seat"], "it does not go over them")

    # arms, hands and feet
    hole, hole0 = finished.RULES["armhole"](N), finished.RULES["armhole"](D)
    if hole and body.get("bicep") and less(hole, hole0) and hole < body["bicep"] + 70.0:
        say("The armhole", hole, "the upper arm", body["bicep"], "too tight to move in")
    sl, end = N.get("SLEEVE"), N.get("CUFF", "SLEEVE BAND")
    long_ = next((now[k] for k in now if k.startswith("sleeve length") or k.startswith("top sleeve")), None)
    if sl is not None and end is None and long_ and body.get("sleeve"):
        v, v0 = N.long(sl, "hem"), D.long(D.get("SLEEVE"), "hem")
        if v and less(v, v0):
            if long_ > 0.85 * body["sleeve"] and body.get("wrist") and v < body["wrist"] + (15.0 if knit else 45.0):
                say("The sleeve's hem", v, "the wrist", body["wrist"], "a hand does not go through")
            elif long_ < 0.5 * body["sleeve"] and body.get("bicep") and v < body["bicep"] + 5.0:
                say("The sleeve's hem", v, "the upper arm", body["bicep"], "too tight")
    for lab in ("hem width", "pants hem width"):
        if lab in now and now.get(lab.replace("hem width", "inseam"), 0.0) > 400.0 and less(now[lab], was[lab]) and now[lab] < HEEL:
            say("The leg's hem", now[lab], "a heel about", HEEL + 5.0, "a foot does not go through")
    return out


# ------------------------------------------------------------------ selftest
def _drafts(case):
    """What notes() says of every garment as it is drafted for one body: nothing, or a limit is wrong."""
    import fit
    import sweep
    from garments import BUILDERS
    lab, mm, cfg = case
    out, n = [], 0
    for g in BUILDERS:
        if sweep._is_womens(g) != lab.startswith("woman"):
            continue
        G = BUILDERS[g](fit.prepare(mm, dict(mm, **cfg), g))
        G.body, n = dict(fit.numeric(mm)), n + 1
        out += ["%s for %s: %s" % (g, lab, x) for x in notes(G, all_=True) if "hardly any" not in x]      # (somebody's own correction of the neck)
    return n, out


def selftest():
    import concurrent.futures
    import shapes_selftest as S
    import sweep
    ok = [True]

    def check(cond, what):
        ok[0] &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))
    with concurrent.futures.ProcessPoolExecutor(6) as ex:
        got = list(ex.map(_drafts, [(l, m, c) for _, l, m, c in sweep.bodies()], chunksize=4))
    bad = [x for _, o in got for x in o]
    check(not bad, "%d drafts on %d bodies are all large enough to put on %s" % (sum(n for n, _ in got), len(got), bad[:4]))
    want = [("vest", "BACK", "neck", 25, {}, "The neckline", "hardly any room"), ("vest", "FRONT", "neck", 40, {}, "The neckline", "does not go round"),
            ("tee", "FRONT", "neck", 25, {}, "The neckline", "over it"),
            ("blouse", "FRONT", "side", -60, {}, "The waist", "over it"), ("pants", "FRONT", "side", -40, {}, "The seat", "too tight"),
            ("skirt", "FRONT AND BACK", "side", -45, {}, "The top edge", "over them")]
    for g, name, edge, mm, o, what, why in want:
        try:
            _, G = S.pull(g, name, edge, mm, o, "womens_sample" if sweep._is_womens(g) else "mens_sample")
        except StopIteration:
            check(False, "%s has no %s %s to pull" % (g, name, edge))
            continue
        said = [x for x in G.design_notes if x.startswith(what) and why in x]
        check(said, "%s, %s %s pulled %+d mm: %s" % (g, name, edge, mm, said[:1] or G.design_notes))
    quiet = [(g, n, e, mm) for g, n, e, mm in (("tee", "FRONT", "neck", -15), ("tee", "FRONT", "side", 15), ("tee", "FRONT", "side", -8), ("shirt", "FRONT", "side", -8), ("vest", "BACK", "neck", 4),
                                               ("pants", "FRONT", "side", -4), ("dress", "BACK", "side", 10))
             if [x for x in S.pull(g, n, e, mm, {}, "womens_sample" if sweep._is_womens(g) else "mens_sample")[1].design_notes if " mm round, " in x]]
    check(not quiet, "a pull that leaves room enough is not spoken of %s" % quiet)
    print("ALL PASS" if ok[0] else "FAILED")
    return ok[0]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    if ap.parse_args().selftest:
        sys.exit(0 if selftest() else 1)
    ap.print_help()
