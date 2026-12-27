#!/usr/bin/env python3
"""
sewn.py — what was sewn and how it fitted (IMPROVEMENTS.md, 44).

A person's file keeps, for each garment, what was made of it:

    "sewn": {"muslin_top": [{"date": "2026-12-28", "fabric": "calico", "code": "3F9A1C", "design": "short", "photo": "...",
                             "notes": "...", "fits": false, "seen": ["shoulder_drag"], "changed": {"shoulder_slope": 8}, "for": "all",
                             "view": "same"}]}

SIGNS is what one can see on a garment that does not fit, by place, with the correction (fit.ADJUSTMENTS) and the amount to
start from. view: whether the 3D view showed what the sewn garment does ("same", "other"; nothing when nobody looked); checked() makes the
line under every 3D view of it (IMPROVEMENTS_3D.md, 3D-16). propose() turns what was seen into corrections; record() writes the entry and the corrections, for every garment
or for this one alone; reasons() says for each correction in a pattern which garment it was learnt from; take_back() undoes one.

    python tools\\sewn.py --selftest

The window is sewn_window.py; the pictures of the signs are drawn by make_assets.py.
"""
import copy
import datetime
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fit

TROUSERS = ("pants", "jeans", "shorts", "muslin_pants")
WOMENS_TOPS = ("blouse", "dress", "womens_shirt", "muslin_bodice")
MUSLINS = ("muslin_top", "muslin_bodice", "muslin_pants")
SLEEVELESS = ("vest",)


def parts(garment):
    """What a garment is made of, as SIGNS names it: "top" (cut on the chest and waist alone), "bodice" (on the hips too), "sleeve",
    "trousers", "pullon", "skirt"."""
    if garment in TROUSERS:
        return ("trousers",)
    if garment == "womens_pants":
        return ("pullon",)
    if garment == "skirt":
        return ("skirt",)
    if garment == "pajamas":
        return ("top", "sleeve", "pullon")
    return (("bodice",) if garment in WOMENS_TOPS else ("top",)) + (() if garment in SLEEVELESS else ("sleeve",))


TOPS = ("top", "bodice")
LEGS = ("trousers", "pullon")
# (key, place, what one sees, {part of the garment: (correction, mm to start from) or None}, how to find your own number)
# None: no correction does it; the last words say what does
SIGNS = [
    ("shoulder_drag", "Shoulders", "Folds run from the neck down towards the armpits", {p: ("shoulder_slope", 8) for p in TOPS},
     "Pin out the fold at the shoulder end: that depth."),
    ("shoulder_fold", "Shoulders", "A fold lies across, just below the collar", {p: ("shoulder_slope", -8) for p in TOPS},
     "Pin out the fold at the neck: that depth."),
    ("shoulder_wide", "Shoulders", "The shoulder seam hangs off the shoulder", {p: ("shoulder_width", -15) for p in TOPS},
     "Twice the distance from the shoulder bone to the seam."),
    ("shoulder_narrow", "Shoulders", "The shoulder seam ends before the shoulder; the sleeve pulls", {p: ("shoulder_width", 15) for p in TOPS},
     "Twice the distance from the seam to the shoulder bone."),
    ("neck_tight", "Neck", "The collar or neckline is tight", {p: ("neck_size", 10) for p in TOPS},
     "How much the collar lacks to close with a finger inside."),
    ("neck_loose", "Neck", "The neckline stands away all round", {p: ("neck_size", -10) for p in TOPS},
     "What you can pinch out at the neckline, all round."),
    ("neck_back", "Neck", "The collar stands away at the back, and the back hem rides up", {p: ("upper_back", 8) for p in TOPS},
     "Open the neck seam at the back until it lies down: that gap."),
    ("chest_tight", "Chest and back", "Pulls across the chest or the back, or gapes at the front", {p: ("chest_ease", 40) for p in TOPS},
     "Let the side seams out until it hangs smooth: four times what you let out."),
    ("chest_loose", "Chest and back", "Too baggy round the chest", {p: ("chest_ease", -40) for p in TOPS},
     "Pin the side seams in: four times what you pinned."),
    ("back_folds", "Chest and back", "Folds lie across the small of the back", {p: ("back_waist", -15) for p in TOPS},
     "Pin out the fold: twice its depth."),
    ("waist_tight", "Waist and hips", "Tight over the tummy, or folds run towards the waist", {p: ("waist_ease", 40) for p in TOPS},
     "Let the side seams out at the waist: four times what you let out."),
    ("waist_loose", "Waist and hips", "Too baggy at the waist", {p: ("waist_ease", -30) for p in TOPS},
     "Pin the side seams in at the waist: four times what you pinned."),
    ("hips_tight", "Waist and hips", "Pulls across the hips, the hem rides up",
     {"top": ("waist_ease", 60), "bodice": ("hip_ease", 40), "skirt": ("hip_ease", 40), "pullon": ("hip_ease", 40)},
     "Let the side seams out: four times what you let out."),
    ("arm_tight", "Armholes and sleeves", "The armhole cuts into the armpit", {p: ("armhole_depth", 10) for p in TOPS},
     "Clip the armhole until it is free: that depth."),
    ("arm_lifts", "Armholes and sleeves", "Lifting an arm lifts the whole garment", {p: ("armhole_depth", -10) for p in TOPS},
     "Half the gap under the arm."),
    ("sleeve_tight", "Armholes and sleeves", "The sleeve is tight round the upper arm", {"sleeve": ("bicep_room", 20)},
     "Open the underarm seam until it is comfortable: that gap."),
    ("sleeve_short", "Armholes and sleeves", "The sleeves are too short", {"sleeve": ("sleeve_length", 20)}, "The missing length."),
    ("sleeve_long", "Armholes and sleeves", "The sleeves are too long", {"sleeve": ("sleeve_length", -20)}, "What is too much."),
    ("top_short", "Length", "The top is too short", {p: ("top_length", 30) for p in TOPS}, "The missing length."),
    ("top_long", "Length", "The top is too long", {p: ("top_length", -30) for p in TOPS}, "What is too much."),
    ("crotch_up", "Crotch", "The seam pulls up into the crotch", {p: ("rise", 10) for p in LEGS},
     "How far the waist is pulled down when you sit, or the gap when you open the crotch seam."),
    ("crotch_low", "Crotch", "The crotch hangs low", {p: ("rise", -10) for p in LEGS}, "Pin out a fold round the hips above the crotch: its depth."),
    ("seat_tight", "Seat", "Pulls across the seat or thighs, the pockets stand open", {"trousers": ("seat_ease", 30)},
     "Let the side seams out: four times what you let out."),
    ("seat_loose", "Seat", "Too baggy at the seat", {"trousers": ("seat_ease", -20), "pullon": ("hip_ease", -20)},
     "Pin the side seams in: four times what you pinned."),
    ("seat_down", "Seat", "The waist is pulled down at the back; folds point up under the seat", {p: ("seat_shape", 10) for p in LEGS},
     "How far the waist is pulled down at the back."),
    ("seat_folds", "Seat", "Loose folds under the seat, and the back waist stands high", {p: ("seat_shape", -8) for p in LEGS},
     "Pin out the fold under the seat: its depth."),
    ("waistband_tight", "Waistband", "The waistband is too tight or too loose", {"trousers": None, "skirt": None},
     "Change %s on the Measurements page by the difference: it is a measurement, not a correction."),
    ("legs_short", "Length", "The legs are too short", {p: ("leg_length", 20) for p in LEGS}, "The missing length."),
    ("legs_long", "Length", "The legs are too long", {p: ("leg_length", -20) for p in LEGS}, "What is too much."),
    ("skirt_short", "Length", "The skirt is too short", {"skirt": ("skirt_length", 50)}, "The missing length."),
    ("skirt_long", "Length", "The skirt is too long", {"skirt": ("skirt_length", -50)}, "What is too much."),
]
SIGN = {s[0]: s for s in SIGNS}


def correction(sign, garment):
    """(correction, mm to start from) for a sign on this garment; None when it is no matter of a correction."""
    by = SIGN[sign][3]
    return next((by[p] for p in parts(garment) if p in by), None)


def how(sign, garment):
    """How to find your own number for a sign."""
    words = SIGN[sign][4]
    return words % ("Waist" if garment == "skirt" else "Pants waist") if "%s" in words else words


def idle(data, garment, pairs):
    """Those of the (correction, mm) pairs that would change nothing on this person's garment: sleeves cut short have a length of their
    own, pull-on pants cannot be closer and still go over the hips."""
    import wardrobe as W

    def lines(d):
        return [[tuple(p) for p in pc.seam] for pc in W.build_garment(garment, d, fit.numeric(d)).pieces]
    plain, out = lines(data), []
    for k, mm in pairs:
        d = copy.deepcopy(data)
        own = d.setdefault("adjust_garment", {}).setdefault(garment, {})
        own[k] = _numbers(own).get(k, 0.0) + mm
        if lines(d) == plain:
            out.append((k, mm))
    return out


def signs(garment):
    """[(place, [sign keys])] for a garment, in the order to look at it (the shoulders hold everything else up)."""
    here, out = parts(garment), {}
    for key, place, _words, by, _how in SIGNS:
        if any(p in by for p in here):
            out.setdefault(place, []).append(key)
    order = ("Shoulders", "Neck", "Chest and back", "Armholes and sleeves", "Crotch", "Seat", "Waistband", "Waist and hips", "Length")
    return [(p, out[p]) for p in order if p in out]


def against(sign, garment):
    """The signs that say the opposite (or the same correction by another amount): one of them at a time."""
    c = correction(sign, garment)
    return [s for _, ks in signs(garment) for s in ks if s != sign and c and correction(s, garment) and correction(s, garment)[0] == c[0]
            and (correction(s, garment)[1] > 0) != (c[1] > 0)]


def propose(seen, garment):
    """{correction: mm} for the signs seen (two that ask for the same: the larger)."""
    out = {}
    for s in seen:
        c = correction(s, garment)
        if c and abs(c[1]) > abs(out.get(c[0], 0)):
            out[c[0]] = c[1]
    return out


def _numbers(d):
    out = {}
    for k, v in (d or {}).items():
        try:
            out[k] = float(v)
        except (TypeError, ValueError):
            pass
    return out


def _change(data, garment, scope, amounts):
    """Add the amounts to the person's corrections, for all garments or this one -> what was really added (every correction has a
    range, and is kept in whole mm). `data` is changed."""
    group = data.setdefault("adjust", {}) if scope == "all" else data.setdefault("adjust_garment", {}).setdefault(garment, {})
    was, done = _numbers(group), {}
    typed = _numbers(data.get("adjust"))
    for k, mm in amounts.items():
        if k not in fit.ADJ:
            continue
        lo, hi = fit.ADJ[k][5], fit.ADJ[k][6]
        other = 0.0 if scope == "all" else typed.get(k, 0.0)       # (this garment's own comes on top of the one for all)
        new = int(round(max(lo, min(hi, other + was.get(k, 0.0) + float(mm))) - other))
        if new - was.get(k, 0.0):
            done[k] = int(round(new - was.get(k, 0.0)))
        if new:
            group[k] = new
        else:
            group.pop(k, None)
    if scope == "all":
        if not data["adjust"]:
            data.pop("adjust")
    elif not data["adjust_garment"][garment]:
        data["adjust_garment"].pop(garment)
        if not data["adjust_garment"]:
            data.pop("adjust_garment")
    return done


def record(data, garment, entry, amounts=None, scope="all"):
    """A copy of the person's data with this sewing written down and its corrections made. entry: date, fabric, notes, photo, code,
    design, fits, seen."""
    out = copy.deepcopy(data)
    e = {k: v for k, v in entry.items() if v not in (None, "", [])}
    e.setdefault("date", datetime.date.today().isoformat())
    e["fits"] = bool(entry.get("fits"))
    done = _change(out, garment, scope, {k: v for k, v in (amounts or {}).items() if v})
    if done:
        e["changed"], e["for"] = done, scope
    out.setdefault("sewn", {}).setdefault(garment, []).append(e)
    out["sewn"][garment].sort(key=lambda x: str(x.get("date", "")))
    return out


def take_back(data, garment, n):
    """A copy of the data without sewing number n of a garment and without the corrections it led to."""
    out = copy.deepcopy(data)
    e = entries(out, garment)[n]
    _change(out, garment, e.get("for", "all"), {k: -v for k, v in _numbers(e.get("changed")).items()})
    out["sewn"][garment].remove(e)
    if not out["sewn"][garment]:
        out["sewn"].pop(garment)
        if not out["sewn"]:
            out.pop("sewn")
    return out


def entries(data, garment):
    """The sewings of a garment, oldest first ([] for a file that says something else there)."""
    got = (data or {}).get("sewn")
    got = got.get(garment) if isinstance(got, dict) else None
    return [e for e in got if isinstance(e, dict)] if isinstance(got, list) else []


def status(data, garment):
    """What the garment's card says: "Sewn 2026-11-28, fits"; "" when it was not sewn."""
    e = (entries(data, garment) or [None])[-1]
    if e is None:
        return ""
    n = len(e.get("changed") or {})
    return "Sewn %s%s" % (e.get("date", "?"), ", fits" if e.get("fits") else ", %d correction%s" % (n, "" if n == 1 else "s") if n else "")


def checked(data, garment):
    """How far the 3D view of this person's garment can be believed: what was found when it was compared with sewn ones."""
    seen = [e["view"] for e in entries(data, garment) if e.get("view") in ("same", "other")]
    if not seen:
        return "3D not compared with a sewn one yet: it shows how it looks, not how it fits."
    ok = seen.count("same")
    return "3D compared with %d sewn: %s." % (len(seen), "it showed the same" if ok == len(seen) else "it showed something else" if not ok else "it showed the same on %d" % ok)


def _title(garment):
    return {"muslin_top": "top muslin", "muslin_bodice": "bodice muslin", "muslin_pants": "trouser muslin"}.get(garment, garment.replace("_", " "))


def reasons(data, garment, title=_title, length=lambda mm: "%+.0f mm" % mm):
    """{correction: ["+8 mm after the top muslin of 2026-12-28 (folds run ...)"]}: where the corrections in this garment's pattern
    were learnt."""
    out = {}
    sewn = (data or {}).get("sewn")
    for g in (sewn if isinstance(sewn, dict) else {}):
        for e in entries(data, g):
            if e.get("for", "all") != "all" and g != garment:
                continue
            for k, mm in _numbers(e.get("changed")).items():
                if k not in fit.ADJ:
                    continue
                seen = [SIGN[s][2] for s in e.get("seen") or [] if s in SIGN and (correction(s, g) or ("",))[0] == k]
                out.setdefault(k, []).append("%s after the %s of %s%s" % (
                    length(mm), title(g), e.get("date", "?"), " (%s)" % "; ".join(w[0].lower() + w[1:] for w in seen) if seen else ""))
    return out


def photo_name(garment, date, old, ext):
    """A file name for a photo that is not taken yet: "vest 2026-11-28.jpg", then "vest 2026-11-28 (2).jpg"."""
    base = re.sub(r"[^\w -]", "", "%s %s" % (garment.replace("_", " "), date)).strip()
    n, name = 1, base + ext.lower()
    while name.lower() in {o.lower() for o in old}:
        n += 1
        name = "%s (%d)%s" % (base, n, ext.lower())
    return name


# ------------------------------------------------------------------ selftest

def selftest():
    from concurrent.futures import ProcessPoolExecutor
    from garments import BUILDERS
    import coats, more_garments, muslin, womens  # noqa: F401  (they register their garments)
    failures = []

    def check(name, ok, detail=""):
        print("  [%s] %s%s" % ("PASS" if ok else "FAIL", name, "  " + detail if detail and not ok else ""))
        if not ok:
            failures.append(name)
    wrong = [s[0] for s in SIGNS for c in s[3].values() if c and (c[0] not in fit.ADJ or not fit.ADJ[c[0]][5] <= c[1] <= fit.ADJ[c[0]][6])]
    check("every sign names a correction and an amount within its range", not wrong, str(wrong))
    check("every garment has signs to choose from; the pajamas have a top's and trousers'", all(len(signs(g)) >= 2 for g in BUILDERS)
          and {"shoulder_drag", "crotch_up"} <= {k for _, ks in signs("pajamas") for k in ks})
    used = {c[0] for s in SIGNS for c in s[3].values() if c}
    check("every correction of the Fit page has a sign", used == set(fit.ADJ), str(set(fit.ADJ) ^ used))
    check("a sign and its opposite exclude each other", against("sleeve_short", "shirt") == ["sleeve_long"]
          and against("waist_tight", "shirt") == ["waist_loose"] and "waist_loose" in against("hips_tight", "shirt") and against("waistband_tight", "pants") == [])
    check("two signs for one correction: the larger amount", propose(["waist_tight", "hips_tight"], "tee") == {"waist_ease": 60})
    # what a sign proposes changes the pattern of the garment it is offered for
    jobs = [(g, c) for g in BUILDERS for c in sorted({correction(s, g) for _, ks in signs(g) for s in ks if correction(s, g)})]
    with ProcessPoolExecutor(min(8, os.cpu_count() or 1)) as pool:
        same = [w for w in pool.map(_moves, jobs, chunksize=6) if w]
    alone = {"tee: sleeve_length -20", "tee: sleeve_length +20", "blouse: sleeve_length -20", "blouse: sleeve_length +20", "dress: sleeve_length -20",
             "dress: sleeve_length +20", "blouse: waist_ease -30", "womens_pants: hip_ease -20", "muslin_bodice: top_length -30", "muslin_bodice: top_length +30"}
    check("what each sign proposes changes the garment it is offered for (%d tried; short sleeves and what has to go over the head or the hips "
          "stay, and the window says so)" % len(jobs), set(same) == alone, "; ".join(sorted(set(same) ^ alone)))
    # room asked for at the waist is that much room, on a straight-sided top too
    import json
    import finished
    import wardrobe as W
    with open(os.path.join(HERE, "..", "models", "mens_sample.json"), encoding="utf-8") as fh:
        man = json.load(fh)

    def waist(g, **kw):
        G = W.build_garment(g, dict(man, **kw), fit.numeric(man))
        return finished.RULES["waist"](finished.Pieces(G, False)), [c[0] for c in G.checks if (c[1] < c[2] if c[3] is None else abs(c[1] - c[2]) > c[3])]
    odd = []
    for g in ("tee", "shirt", "vest", "jacket", "winter_coat", "sweatshirt", "muslin_top"):
        plain, got = waist(g)[0], {mm: waist(g, adjust={"waist_ease": mm}) for mm in (40, 60, -30)}
        odd += ["%s %+d: %+.0f %s" % (g, mm, w - plain, bad) for mm, (w, bad) in got.items() if abs(w - plain - mm) > 2 or bad]
        if abs(waist(g, figure={"tummy": "round"})[0] - plain) > 0.5:
            odd.append("%s: a round tummy widens a top that has the room" % g)
    check("room asked for at the waist is that much room; a round tummy is only a minimum", not odd, "; ".join(odd))
    who = {"chest": 1000, "adjust": {"shoulder_slope": 20, "rise": 5}}
    one = record(who, "muslin_top", {"date": "2026-12-28", "seen": ["shoulder_drag"], "fabric": "calico"}, {"shoulder_slope": 8}, "all")
    check("a correction is added to what is there, up to its range, and the record says what was really added", one["adjust"] == {
        "shoulder_slope": 25, "rise": 5} and one["sewn"]["muslin_top"][0]["changed"] == {"shoulder_slope": 5} and "sewn" not in who, str(one))
    two = record(one, "vest", {"date": "2026-11-28", "fits": True}, {}, "this")
    check("the card says when, and that it fits", status(two, "vest") == "Sewn 2026-11-28, fits" and status(two, "muslin_top") == "Sewn 2026-12-28, 1 correction"
          and status(two, "shirt") == "")
    three = record(two, "shirt", {"date": "2027-01-04", "seen": ["sleeve_long"]}, {"sleeve_length": -20}, "this")
    check("a correction for one garment stays with it", three["adjust_garment"] == {"shirt": {"sleeve_length": -20}} and "sleeve_length" not in three["adjust"]
          and fit.adjustments(three, "shirt").get("sleeve_length") == -20 and "sleeve_length" not in fit.adjustments(three, "tee"))
    check("a pattern says where its corrections come from", list(reasons(three, "shirt")) == ["shoulder_slope", "sleeve_length"] and list(reasons(three, "tee")) == [
        "shoulder_slope"] and reasons(three, "tee")["shoulder_slope"] == [
        "+5 mm after the top muslin of 2026-12-28 (folds run from the neck down towards the armpits)"], str(reasons(three, "shirt")))
    back = take_back(take_back(take_back(three, "shirt", 0), "vest", 0), "muslin_top", 0)
    check("taking them back leaves the person as before", back == who, str(back))
    check("the stamp code changes with a correction, not with a note", fit.measurement_code(two) == fit.measurement_code(one) != fit.measurement_code(who))
    looked = record(record(two, "vest", {"date": "2026-12-20", "fits": True, "view": "same"}), "vest", {"date": "2026-12-24", "fits": True, "view": "other"})
    said = [checked(d, "vest") for d in (two, take_back(looked, "vest", 2), looked, take_back(looked, "vest", 1))]
    check("the 3D view says how often it was compared with a sewn one, and what came of it", said[0].startswith("3D not compared") and said[1:] == [
        "3D compared with 1 sewn: it showed the same.", "3D compared with 2 sewn: it showed the same on 1.", "3D compared with 1 sewn: it showed something else."]
        and checked({"sewn": {"vest": [{"view": 3}, 5]}}, "vest") == said[0] and fit.measurement_code(looked) == fit.measurement_code(two), str(said))
    check("a file that says something else there does no harm", status({"sewn": [1]}, "vest") == "" and reasons({"sewn": {"vest": 5, "tee": ["x"]}}, "vest") == {})
    check("photos do not overwrite each other", photo_name("work_coat", "2026-12-28", ["Work coat 2026-12-28.jpg"], ".JPG") == "work coat 2026-12-28 (2).jpg")
    json.dumps(three)
    print("SEWN SELFTEST", "FAIL" if failures else "PASS")
    return 1 if failures else 0


def _moves(job):
    """'' when a correction changes a garment, else which (a process of its own)."""
    import json
    import womens
    g, (key, mm) = job
    name = "womens_sample.json" if g in womens.WOMENS else "mens_sample.json"
    with open(os.path.join(HERE, "..", "models", name), encoding="utf-8") as fh:
        raw = json.load(fh)
    return "" if idle(raw, g, [(key, mm)]) == [] else "%s: %s %+d" % (g, key, mm)


if __name__ == "__main__":
    sys.exit(selftest() if "--selftest" in sys.argv else (print(__doc__) or 0))
