#!/usr/bin/env python3
"""
fit.py — everything about a person's measurements that is not geometry:

  check_measurements(m)     catch typos before anything is drafted: impossible values,
                            numbers typed in the wrong unit, measurements that disagree
                            with each other (neck vs chest, inseam vs height, ...)
  FIT_STYLES                slim / regular / relaxed: scales the ease of a garment
  ADJUSTMENTS               fit corrections that stick to a person (after a muslin, or
                            after wearing the first garment): +15 mm sleeve, square
                            shoulders, deeper armhole, more seat room ...
  prepare(m, cfg, garment)  the measurements a builder drafts from: corrections applied
                            to the measurements, the rest stored in m["_fit"] for
                            drafting.block() and the builders
  stamp(cfg, name)          "Jeff · 2026-11-07 · #3F9A1C": printed on every piece, page
                            and frame so a pattern is never cut from someone else's (or an
                            old) print. The code changes whenever a measurement, the fit
                            style or a correction changes.

A person's file (models/measurements.json, or Documents/Sewing Patterns/people/<name>.json)
keeps measurements as numbers in mm, plus two optional sections:

    "fit":    {"all": "regular", "shirt": "slim", "winter_coat": "relaxed"}
    "adjust": {"sleeve_length": 15, "shoulder_slope": 8}

Keys starting with "_" are notes and are ignored.
"""
import datetime
import hashlib
import json
import math

MM_PER_IN = 25.4

# ------------------------------------------------------------------ fit styles

FIT_STYLES = {
    # name: (ease multiplier, what it means)
    "slim":    (0.65, "close to the body: about two thirds of the usual ease"),
    "regular": (1.00, "the drafted ease"),
    "relaxed": (1.35, "roomier: about a third more ease"),
}
FIT_ORDER = ["slim", "regular", "relaxed"]
MIN_EASE = 25.0          # mm: no style takes an ease below this (unless drafted smaller)
# floors for the garment block eases under any style + correction (a block drafted with less
# keeps its own value): chest 40, waist 40 (wearing room), hip 50 (room to sit down)
BLOCK_FLOOR = {"ease": 40.0, "waist_ease": 40.0, "hip_ease": 50.0}

# ------------------------------------------------------------------ fit corrections

# (key, label, what you see that calls for it, + means, target, lo, hi)
#   target "m:<measurement>"  added to that measurement before drafting
#          "g:<block param>"   added to the garment block (drafting.GARMENT_BLOCK)
#          "x:<name>"          read by the builders through extra(m, name)
ADJUSTMENTS = [
    ("chest_ease", "Room at chest / bust",
     "Pulls across the chest or back, or buttons gape: add. Too baggy: take away.",
     "more room", "g:ease", -80, 150),
    ("waist_ease", "Room at the waist (tops)",
     "Tight over the tummy or drag lines toward the waist: add.",
     "more room", "g:waist_ease", -60, 150),
    ("hip_ease", "Room at the hips (dresses, skirts, pull-on pants)",
     "Pulls across the hips or the hem rides up: add.",
     "more room", "x:hip_ease", -40, 150),
    ("seat_ease", "Room in the seat (trousers, shorts)",
     "Trousers tight across the seat or thighs, pockets pull open: add.",
     "more room", "x:seat_ease", -30, 120),
    ("shoulder_width", "Shoulder width",
     "Shoulder seam hangs off the shoulder bone: take away. Sleeve pulls at the top of the arm: add.",
     "wider", "m:shoulder", -40, 40),
    ("shoulder_slope", "Shoulder slope",
     "Diagonal drag lines from the neck toward the armpit: add (sloping shoulders). Folds lying "
     "across the upper back or chest just below the collar: take away (square shoulders).",
     "more slope", "g:sh_drop", -25, 25),
    ("armhole_depth", "Armhole depth",
     "Armhole cuts into the armpit: add. Lifting your arm lifts the whole garment: take away.",
     "deeper", "g:sd_extra", -20, 30),
    ("neck_size", "Neck / collar size",
     "Collar or neckline tight or choking: add. Neckline stands away from the neck: take away.",
     "bigger", "m:neck", -20, 30),
    ("back_waist", "Back length to the waist",
     "Horizontal folds across the small of the back: take away. Waist shaping sits too high: add.",
     "longer", "m:nape_waist", -40, 40),
    ("upper_back", "Length over the upper back",
     "The back neckline pulls down, the collar stands away from the neck at the back, the back hem "
     "rides up: add (a rounded upper back). Folds across the back just below the collar: take away "
     "(an erect back). Added at the centre back neck, nothing at the shoulder.",
     "longer", "x:upper_back", -10, 15),
    ("top_length", "Length of tops, jackets and dresses",
     "Simply longer or shorter at the hem.",
     "longer", "x:top_length", -150, 150),
    ("sleeve_length", "Sleeve length",
     "Shirt cuffs should just cover the wrist bone.",
     "longer", "m:sleeve", -60, 60),
    ("bicep_room", "Room in the upper arm",
     "Sleeve tight around the upper arm: add.",
     "more room", "m:bicep", -20, 60),
    ("rise", "Crotch depth (rise)",
     "Trousers pull up into the crotch: add. Crotch hangs low or folds under the seat: take away.",
     "deeper", "m:rise", -30, 30),
    ("seat_shape", "Seat shape (trousers, shorts, pull-on pants)",
     "The back waist pulls down, folds point up under the seat: add (a prominent seat). Loose folds "
     "under the seat, the back waist stands high: take away (a flat seat). Raises the back's centre "
     "seam this much and slants it, and lengthens the back crotch point.",
     "fuller", "x:seat_shape", -15, 25),
    ("leg_length", "Leg length (trousers and pants)",
     "Simply longer or shorter at the hem.",
     "longer", "m:inseam", -100, 100),
    ("skirt_length", "Skirt length",
     "Simply longer or shorter at the hem.",
     "longer", "m:skirt_length", -200, 200),
]
ADJ = {a[0]: a for a in ADJUSTMENTS}

# ------------------------------------------------------------------ measurement checks

REQUIRED = ["height", "chest", "waist_body", "seat", "neck", "shoulder", "nape_waist", "sleeve",
            "bicep", "wrist", "pant_waist", "inseam", "rise"]
OPTIONAL = ["bust", "high_bust", "apex_depth", "apex_span", "waist_hip", "skirt_length", "dress_length", "thigh", "crotch_length"]

LABEL = {
    "height": "Height", "chest": "Bust / chest", "bust": "Bust", "high_bust": "High bust",
    "waist_body": "Waist", "seat": "Hips", "neck": "Neck", "shoulder": "Shoulder width",
    "nape_waist": "Back length", "apex_depth": "Bust depth", "apex_span": "Bust point to bust point",
    "waist_hip": "Waist to hip", "sleeve": "Arm length", "bicep": "Upper arm", "wrist": "Wrist",
    "pant_waist": "Pants waist", "inseam": "Inside leg", "rise": "Seated rise",
    "skirt_length": "Skirt length", "dress_length": "Dress length", "thigh": "Thigh", "crotch_length": "Crotch length",
}

# key: (hard_lo, hard_hi, usual_lo, usual_hi) in mm, adults. Outside hard = an error (the
# pattern would be nonsense); outside usual = a warning (possible, but check the tape).
RANGES = {
    "height":       (1200, 2300, 1450, 2050),
    "chest":        (650, 1850, 780, 1450),
    "bust":         (650, 1850, 780, 1450),
    "high_bust":    (600, 1750, 740, 1400),
    "waist_body":   (480, 1850, 580, 1400),
    "seat":         (680, 1950, 800, 1450),
    "neck":         (270, 600, 310, 500),
    "shoulder":     (290, 620, 340, 540),
    "nape_waist":   (290, 620, 350, 540),
    "apex_depth":   (170, 400, 210, 340),
    "apex_span":    (110, 300, 140, 240),
    "waist_hip":    (110, 320, 150, 260),
    "sleeve":       (420, 820, 500, 720),
    "bicep":        (190, 620, 230, 480),
    "wrist":        (115, 270, 135, 220),
    "pant_waist":   (480, 1850, 620, 1400),
    "inseam":       (520, 1020, 640, 930),
    "rise":         (170, 400, 200, 340),
    "skirt_length": (280, 1150, 380, 1000),
    "dress_length": (550, 1550, 750, 1300),
    "thigh":        (330, 1100, 460, 860),
    "crotch_length": (450, 1250, 580, 1000),
}

# (a, b, lo, hi, what to say): the ratio a / b is usually within lo..hi
RATIOS = [
    ("neck", "chest", 0.31, 0.49, "The neck is usually about 0.4 x the chest."),
    ("shoulder", "chest", 0.32, 0.56, "Shoulder width is usually about 0.45 x the chest."),
    ("bicep", "chest", 0.23, 0.46, "The upper arm is usually about 0.33 x the chest."),
    ("wrist", "bicep", 0.36, 0.78, "The wrist is usually about half the upper arm."),
    ("sleeve", "height", 0.29, 0.41, "Arm length (shoulder to wrist) is usually about 0.35 x height."),
    ("inseam", "height", 0.37, 0.53, "The inside leg is usually about 0.45 x height."),
    ("nape_waist", "height", 0.21, 0.32, "Back length is usually about 0.26 x height."),
    ("rise", "height", 0.115, 0.20, "The seated rise is usually about 0.15 x height."),
    ("seat", "waist_body", 0.82, 1.65, "Hips and waist are rarely this far apart."),
    ("waist_body", "chest", 0.62, 1.40, "Waist and chest are rarely this far apart."),
    ("apex_span", "chest", 0.12, 0.23, "Bust point to bust point is usually about 0.18 x the bust."),
    ("apex_depth", "nape_waist", 0.48, 0.85, "Bust depth is usually about 2/3 of the back length."),
    ("skirt_length", "height", 0.18, 0.66, "That skirt length is unusual for the height."),
    ("dress_length", "height", 0.40, 0.86, "That dress length is unusual for the height."),
    ("thigh", "seat", 0.48, 0.74, "The thigh is usually about 0.6 x the hips."),
]

# what a usual ratio predicts (RATIOS): (a, b) -> a / b for most people
TYPICAL = {("neck", "chest"): 0.40, ("shoulder", "chest"): 0.45, ("bicep", "chest"): 0.33,
           ("wrist", "bicep"): 0.50, ("sleeve", "height"): 0.35, ("inseam", "height"): 0.45,
           ("nape_waist", "height"): 0.26, ("rise", "height"): 0.15, ("apex_span", "chest"): 0.18,
           ("apex_depth", "nape_waist"): 0.67, ("thigh", "seat"): 0.60}

# the question to ask when a measurement looks off: the usual way it goes wrong
QUESTIONS = {
    "chest": "Was the tape over a jumper, or not level across the back?",
    "bust": "Was the tape over a padded bra or a jumper, or not level across the back?",
    "waist_body": "Was it at the natural waist (where you bend sideways), breathing out normally?",
    "seat": "Was it round the fullest part of the seat, tape level all round?",
    "neck": "Was it round the base of the neck, snug but not tight?",
    "shoulder": "Was it across the back from shoulder bone to shoulder bone, not over the arm?",
    "nape_waist": "Was it from the bone at the back of the neck to the natural waist?",
    "sleeve": "Was it from the shoulder bone to the wrist bone, arm hanging straight?",
    "bicep": "Was it round the fullest part of the upper arm, arm relaxed?",
    "wrist": "Was it over the wrist bones?",
    "inseam": "Was it from the crotch to the floor, without shoes?",
    "rise": "Were you sitting on a hard chair, measuring from the side of the waist straight down?",
    "pant_waist": "Was it where your trousers actually sit?",
    "height": "Was it standing straight, without shoes?",
    "thigh": "Was it round the fullest part, just below the crotch, standing with the weight on both legs?",
    "crotch_length": "Was it from the front of the waist through the legs to the back of the waist, where your trousers sit, not pulled tight?",
}


def crotch_usual(m):
    """How long the crotch seam is on people of this seat and rise, from waist to waist where their trousers sit (mm): ANSUR II,
    4082 men; people of one seat differ by 34 mm either way (one standard deviation)."""
    return 2 * float(m["rise"]) + 201.0 + 0.397 * (float(m["seat"]) - 1020.0)

# ------------------------------------------------------------------ standard sizes

def man(chest, height=1780.0, shape="average"):
    """A man of average proportions for his chest and height (mm), or a shape that breaks
    patterns: belly, athletic. sweep.py drafts every garment for many of these."""
    C = float(chest)
    waist = {"average": 0.87, "belly": 1.16, "athletic": 0.78}[shape] * C
    seat = {"average": 1.00, "belly": 1.05, "athletic": 0.95}[shape] * C
    return dict(height=height, chest=C, bust=C, waist_body=waist, seat=seat,
                neck=0.33 * C + 60, shoulder=0.20 * C + 255, nape_waist=0.26 * height,
                sleeve=0.36 * height, bicep=0.30 * C + 35, wrist=0.08 * C + 95,
                pant_waist=0.475 * (waist + seat), inseam=0.455 * height,
                rise=0.12 * height + 0.05 * seat)


def woman(bust, height=1630.0, shape="average", cup=50.0):
    """A woman of average proportions for her bust and height (mm), or a shape: pear,
    apple, hourglass; cup = bust - high bust."""
    B = float(bust)
    waist = {"average": 0.83, "pear": 0.80, "apple": 1.00, "hourglass": 0.70}[shape] * B
    seat = {"average": 1.05, "pear": 1.25, "apple": 1.02, "hourglass": 1.08}[shape] * B
    nape = 0.25 * height
    return dict(height=height, chest=B, bust=B, high_bust=B - cup, waist_body=waist, seat=seat,
                neck=0.22 * B + 145, shoulder=0.15 * B + 240, nape_waist=nape,
                apex_depth=0.62 * nape + 0.05 * cup + 10, apex_span=B / 5.4,
                waist_hip=0.125 * height, sleeve=0.355 * height, bicep=0.32 * B - 12,
                wrist=0.07 * B + 90, pant_waist=1.03 * waist, inseam=0.44 * height,
                rise=0.12 * height + 0.065 * seat, skirt_length=0.38 * height,
                dress_length=0.58 * height)


# chest / bust (mm) of the usual ready-to-wear sizes
SIZES = {
    "men": [("XS", 860), ("S", 920), ("M", 990), ("L", 1060), ("XL", 1140), ("XXL", 1220),
            ("3XL", 1320), ("4XL", 1420)],
    "women": [("US 2", 820), ("US 4", 845), ("US 6", 870), ("US 8", 895), ("US 10", 920),
              ("US 12", 955), ("US 14", 990), ("US 16", 1030), ("US 18", 1080), ("US 20", 1130),
              ("US 22", 1180), ("US 24", 1230)],
}
FIRST_TO_MEASURE = ("chest", "waist_body", "nape_waist", "shoulder")   # they shape most of a pattern


def standard_body(kind, size, height):
    """A person's file for a standard size: kind 'men' / 'women', a size from SIZES, height
    (mm). Every value is listed in "_estimated" until it is measured (the app takes a value
    off the list when you type your own)."""
    chest = dict(SIZES[kind])[size]
    b = (man if kind == "men" else woman)(chest, height=float(height))
    keys = REQUIRED + (["high_bust", "apex_depth", "apex_span", "waist_hip"] if kind == "women" else [])
    d = {k: round(float(b[k]), 1) for k in keys}
    d["bust"] = d["chest"]
    d["_size"] = "%s %s, %.0f mm tall" % (kind, size, float(height))
    d["_estimated"] = list(keys)
    return d


# the stock sample people (models/*_sample.json), to tell a number that is still theirs from one that was measured
SAMPLES = {
    "Sample man": dict(height=1780, chest=1020, waist_body=890, seat=1020, neck=395, shoulder=460, nape_waist=460, sleeve=640, bicep=340,
                       wrist=175, pant_waist=890, inseam=810, rise=265),
    "Sample woman": dict(height=1630, chest=1070, high_bust=1000, waist_body=910, seat=1120, neck=380, shoulder=400, nape_waist=410,
                         apex_depth=270, apex_span=190, waist_hip=200, sleeve=580, bicep=330, wrist=165, pant_waist=940, inseam=710, rise=270,
                         skirt_length=620, dress_length=950),
}


def still_sample(raw):
    """(the sample person's name, [keys]): measurements that are exactly the stock sample's, in a file that does not say they are
    estimates: people start from the sample and type over it, and what they leave cannot be told from what they measured. A second
    reading, or "_measured" (they said it is theirs), settles it."""
    raw = raw or {}
    settled = set(raw.get("_estimated") or []) | set(raw.get("_measured") or []) | set(raw.get("_second") or {})
    best = ("", [])
    for who, stock in SAMPLES.items():
        same = []
        for k, v in stock.items():
            try:
                if k in raw and k not in settled and abs(float(raw[k]) - v) <= 0.15:
                    same.append(k)
            except (TypeError, ValueError):
                pass
        if len(same) > len(best[1]):
            best = (who, same)
    return best


def sample_issues(raw):
    """[(key, message)] for still_sample."""
    who, keys = still_sample(raw)
    return [(k, "Still the %s's? It is exactly that number." % who) for k in keys]


def unmeasured(raw):
    """The measurements nobody has said they measured: estimates, and those that are still the sample's."""
    return [k for k, _ in estimated_issues(raw) + sample_issues(raw)]


def estimated_issues(raw):
    """[(key, message)]: values still estimated from a standard size (or from the sample person)."""
    est = (raw or {}).get("_estimated") or []
    size = (raw or {}).get("_size", "a standard size")
    return [(k, "Estimated from %s: measure it%s." % (
        size, " (one of the four that shape a pattern most: measure these first)" if k in FIRST_TO_MEASURE else ""))
        for k in est if k in (raw or {})]


# the seam allowance a person chose ("pattern": {"sa": mm}); wardrobe.set_seam_allowance applies it
SA_CHOICES = [(None, "As drafted"), (6.0, "6 mm (overlocker)"), (10.0, "1 cm"), (15.0, "1.5 cm"),
              (15.9, "5/8 in"), (0.0, "None: stitching line only")]


def sa_choice(raw):
    """The person's seam allowance (mm; 0 = none), or None for the drafted ones."""
    v = ((raw or {}).get("pattern") or {}).get("sa")
    try:
        return None if v is None else max(0.0, float(v))
    except (TypeError, ValueError):
        return None


# the sewing machine a person has ("machine" in the person's file, IMPROVEMENTS.md 28):
# the steps name one method instead of "zigzag or a serger", and the finishers below choose it
MACHINE_DEFAULT = {"serger": False, "coverstitch": False, "buttonhole": "four-step"}
MACHINE_CHOICES = [
    ("serger", "Overlocker / serger", "bool", False, None),
    ("coverstitch", "Coverstitch machine", "bool", False, None),
    ("buttonhole", "Buttonholes", "choice", "four-step", ["four-step", "one-step"]),
]


def machine(raw):
    """The person's machine settings, every key filled in (old files get the defaults)."""
    out = dict(MACHINE_DEFAULT)
    for k, v in (((raw or {}).get("machine")) or {}).items():
        if k == "buttonhole":
            out[k] = "one-step" if v == "one-step" else "four-step"
        elif k in out:
            out[k] = bool(v)
    return out


SECOND_REL, SECOND_ABS = 0.02, 6.0       # two readings further apart than this: measure again


def numeric(raw):
    """The measurements a pattern is drafted from (mm): every number in the person's file
    (keys starting with _ are notes), and where there is a second reading ("_second"), the
    average of the two."""
    m = {k: float(v) for k, v in (raw or {}).items()
         if not str(k).startswith("_") and not isinstance(v, (dict, list, str, bool)) and v is not None}
    second = (raw or {}).get("_second") or {}
    if isinstance(second, dict):
        for k, v in second.items():
            try:
                v2 = float(v)
                if k in m and math.isfinite(v2) and v2 > 0:
                    m[k] = (m[k] + v2) / 2
            except (TypeError, ValueError):
                pass
    if "bust" in m and "chest" in (raw or {}).get("_second", {}) and "bust" not in (raw or {}).get("_second", {}):
        m["bust"] = m.get("chest", m["bust"])
    return m


def complete(m, women=None):
    """(the measurements with every one of REQUIRED filled in, [those that were]): what a garment does not need (needs.py) is worked out from
    what is there, as on an average person of that chest (or hips, or waist) and height. A complete set comes back as it is."""
    gone = [k for k in REQUIRED if not m.get(k)]
    if not gone:
        return m, []
    women = any(m.get(k) for k in ("high_bust", "apex_depth", "apex_span", "skirt_length", "dress_length")) if women is None else women
    body = woman if women else man
    one = body(1000.0, 1700.0)                                    # what each measurement is for a chest of 1000 and a height of 1700
    girth = next((float(m[k]) / one[k] * 1000.0 for k in ("chest", "bust", "seat", "waist_body", "pant_waist") if m.get(k)), 1070.0 if women else 1020.0)
    tall = next((float(m[k]) / one[k] * 1700.0 for k in ("height", "inseam", "nape_waist", "sleeve") if m.get(k)), 1630.0 if women else 1780.0)
    guess = body(max(700.0, min(1700.0, girth)), max(1300.0, min(2200.0, tall)))
    if m.get("waist_body") and "pant_waist" in gone:
        guess["pant_waist"] = 1.03 * float(m["waist_body"])
    if m.get("pant_waist") and "waist_body" in gone:
        guess["waist_body"] = float(m["pant_waist"]) / 1.03
    out = dict(m)
    for k in gone:
        out[k] = round(guess[k], 1)
    return out, gone


def second_issues(raw, unit="mm"):
    """[(key, message)] for measurements whose two readings disagree (more than SECOND_REL,
    and more than SECOND_ABS mm, apart)."""
    out = []
    second = (raw or {}).get("_second") or {}
    if not isinstance(second, dict):
        return out
    for k, v2 in sorted(second.items()):
        try:
            a, b = float(raw[k]), float(v2)
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(a) and math.isfinite(b)):
            continue
        if a <= 0 or b <= 0:
            continue
        mean = (a + b) / 2
        if abs(a - b) > max(SECOND_REL * mean, SECOND_ABS):
            out.append((k, "%s: your two readings are %s and %s, %.0f%% apart. Measure a third time "
                           "before cutting; the pattern uses the average (%s). %s" % (
                               LABEL.get(k, k), _fmt(a, unit), _fmt(b, unit), 100 * abs(a - b) / mean,
                               _fmt(mean, unit), QUESTIONS.get(k, ""))))
    return out


def has_bust_block(data):
    """True when a person's patterns use the women's darted block: chosen on the form
    ("_block"), or else when any women's measurement is filled in."""
    b = (data or {}).get("_block")
    if b in ("darts", "plain"):
        return b == "darts"
    return any((data or {}).get(k) is not None for k in ("high_bust", "apex_depth", "apex_span", "waist_hip"))


def verification(raw, used=None):
    """(what has been checked, what not yet): measured twice, compared with a garment you own,
    a fitting muslin (corrections recorded). For the cover page and the booklet. used: only these measurements matter (needs.shown)."""
    raw = raw or {}
    if used is not None:
        raw = {k: v for k, v in raw.items() if k in used or k not in LABEL}
    sec = raw.get("_second") or {}
    have = [k for k in REQUIRED if k in raw]
    twice = bool(have) and sum(1 for k in have if k in sec) >= 0.8 * len(have)
    checks = raw.get("_checks") or {}
    done, todo = [], []
    est = [k for k in (raw.get("_estimated") or []) if k in raw]
    if est:
        todo.append("measuring: %d of the measurements are estimated from %s" % (
            len(est), raw.get("_size", "a standard size")))
    who, same = still_sample(raw)
    if same:
        todo.append("measuring: %s %s exactly the %s's" % (
            ", ".join(LABEL[k].lower() for k in same) if len(same) <= 3 else "%d of the measurements" % len(same),
            "is" if len(same) == 1 else "are", who))
    (done if twice else todo).append("measured twice")
    (done if checks.get("compared") else todo).append("compared with a garment you own")
    (done if raw.get("adjust") or checks.get("muslin") else todo).append("a fitting muslin")
    return done, todo


UNIT_HINTS = {
    # factor that makes the value plausible -> what probably happened
    "cm": [(2.54, "this looks like INCHES, but Centimetres is selected")],
    "in": [(1 / 2.54, "this looks like CENTIMETRES, but Inches is selected")],
    "mm": [(10.0, "this looks like centimetres: the file is in mm (multiply by 10)"),
           (25.4, "this looks like inches: the file is in mm (multiply by 25.4)"),
           (0.1, "this looks 10x too big for mm")],
}


def _fmt(mm, unit):
    if unit == "in":
        return "%.1f in" % (mm / MM_PER_IN)
    if unit == "cm":
        return "%.1f cm" % (mm / 10.0)
    return "%.0f mm" % mm


def check_measurements(m, unit="mm", women=None, needed=None):
    """-> [(level, key, message)], level "error" (the pattern would be nonsense; fix it) or
    "warning" (possible, but worth a second look with the tape). `unit` is what the person
    typed in ("in", "cm"; "mm" for a json file) so a number in the wrong unit can be named.
    women=None: check the women's measurements only if present. needed: the measurements that must be there (default: all of REQUIRED)."""
    out = []
    raw_ = m
    m = {k: v for k, v in m.items() if not str(k).startswith("_")}
    vals = {}
    for k, v in m.items():
        if isinstance(v, (dict, list)):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            out.append(("error", k, "%s: '%s' is not a number." % (LABEL.get(k, k), v)))
            continue
        if not math.isfinite(f) or f <= 0:
            out.append(("error", k, "%s: must be a positive number." % LABEL.get(k, k)))
            continue
        vals[k] = f
    second = raw_.get("_second") if isinstance(raw_, dict) else None
    if second is not None and not isinstance(second, dict):
        out.append(("error", "_second", "Second readings must be a set of numbers."))
    elif isinstance(second, dict):
        for k, v in second.items():
            if k not in LABEL and k not in RANGES:
                continue                     # notes, not measurements
            try:
                f2 = float(v)
            except (TypeError, ValueError):
                out.append(("error", k, "%s (second reading): '%s' is not a number." % (
                    LABEL.get(k, k), v)))
                continue
            if not math.isfinite(f2) or f2 <= 0:
                out.append(("error", k, "%s (second reading): must be a positive number." % LABEL.get(k, k)))
                continue
            if k in RANGES:
                hlo, hhi, ulo, uhi = RANGES[k]
                if not hlo <= f2 <= hhi:
                    out.append(("error", k, "%s (second reading): %s is not possible for an adult (%s to %s)." % (
                        LABEL[k], _fmt(f2, unit), _fmt(hlo, unit), _fmt(hhi, unit))))
                elif not ulo <= f2 <= uhi:
                    out.append(("warning", k, "%s (second reading): %s is unusual (most adults: %s to %s)." % (
                        LABEL[k], _fmt(f2, unit), _fmt(ulo, unit), _fmt(uhi, unit))))
    for k in REQUIRED if needed is None else needed:
        if k not in vals and not any(i[1] == k for i in out):
            out.append(("error", k, "%s is missing." % LABEL[k]))
    if women:
        for k in ("high_bust", "apex_depth", "apex_span", "waist_hip"):
            if k not in vals:
                out.append(("warning", k, "%s is empty: an average is used instead." % LABEL[k]))
    bad = set()
    for k, f in vals.items():
        if k not in RANGES:
            continue
        hlo, hhi, ulo, uhi = RANGES[k]
        if hlo <= f <= hhi:
            if not ulo <= f <= uhi:
                out.append(("warning", k, "%s: %s is unusual (most adults: %s to %s). Please measure "
                            "again." % (LABEL[k], _fmt(f, unit), _fmt(ulo, unit), _fmt(uhi, unit))))
            continue
        bad.add(k)
        hint = next((h for fac, h in UNIT_HINTS.get(unit, []) if hlo <= f * fac <= hhi), None)
        out.append(("error", k, "%s: %s is not possible for an adult (%s to %s)%s." % (
            LABEL[k], _fmt(f, unit), _fmt(hlo, unit), _fmt(hhi, unit), (": " + hint) if hint else "")))
    if all(k in vals and k not in bad for k in ("crotch_length", "rise", "seat")):
        far = vals["crotch_length"] - crotch_usual(vals)
        if abs(far) > 70.0:
            out.append(("warning", "crotch_length", "%s: %s is %s %s than usual with your hips and seated rise. %s%s" % (
                LABEL["crotch_length"], _fmt(vals["crotch_length"], unit), _fmt(abs(far), unit), "longer" if far > 0 else "shorter",
                QUESTIONS["crotch_length"], " The pattern follows it up to %s." % _fmt(100.0, unit) if abs(far) > 100.0 else "")))
    # ratios only between values that passed the range test (one typo, one message)
    chest = vals.get("bust", vals.get("chest")) if women else vals.get("chest")
    v2 = dict(vals)
    if chest:
        v2["chest"] = chest
    for a, b, lo, hi, why in RATIOS:
        if a in v2 and b in v2 and a not in bad and b not in bad:
            r = v2[a] / v2[b]
            if not lo <= r <= hi:
                t = TYPICAL.get((a, b))
                pred = (" From your %s, the %s would be about %s." % (
                    LABEL[b].lower(), LABEL[a].lower(), _fmt(t * v2[b], unit))) if t else ""
                out.append(("warning", a, ("%s (%s) vs %s (%s): %s%s Check both. %s" % (
                    LABEL[a], _fmt(v2[a], unit), LABEL[b].lower(), _fmt(v2[b], unit), why, pred,
                    QUESTIONS.get(a, ""))).rstrip()))
    for k, msg in second_issues(raw_, unit):
        out.append(("warning", k, msg))
    for k, msg in estimated_issues(raw_) + sample_issues(raw_):
        out.append(("warning", k, msg))
    if "high_bust" in vals and "high_bust" not in bad:
        bust = vals.get("bust", vals.get("chest"))
        if bust and vals["high_bust"] > bust + 15:
            out.append(("warning", "high_bust", "High bust (%s) is bigger than the bust (%s): it is "
                        "measured above the bust, under the arms, and is normally smaller." % (
                            _fmt(vals["high_bust"], unit), _fmt(bust, unit))))
        elif bust and bust - vals["high_bust"] > 260:
            out.append(("warning", "high_bust", "Bust is %s more than the high bust: unusually large; "
                        "check both." % _fmt(bust - vals["high_bust"], unit)))
    if {"pant_waist", "waist_body", "seat"} <= set(vals) and not bad & {"pant_waist", "waist_body", "seat"}:
        lo = 0.80 * min(vals["waist_body"], vals["seat"])
        hi = 1.08 * max(vals["waist_body"], vals["seat"])
        if not lo <= vals["pant_waist"] <= hi:
            out.append(("warning", "pant_waist", "Pants waist (%s) should be between the waist and the "
                        "hips, or a little under the waist: check it." % _fmt(vals["pant_waist"], unit)))
    return out


def has_errors(issues):
    return any(lv == "error" for lv, _, _ in issues)


def report(issues):
    """Issues as printable lines."""
    return ["%s: %s" % ("ERROR" if lv == "error" else "check", msg) for lv, _, msg in issues]


class MeasurementError(ValueError):
    """Raised when a measurement file has errors and the caller did not force a build."""

    def __init__(self, issues, path=None):
        self.issues = list(issues)
        self.path = path
        super().__init__("measurements need fixing%s" % ((" in " + path) if path else ""))


def validate_measurements(m, unit="mm", women=None, force=False, path=None, needed=None):
    """Run check_measurements and refuse impossible values unless force is set.

    Returns the issue list (warnings included) so every entry point can print the same
    advisory lines. Raises MeasurementError with the full issue list on errors.
    """
    issues = check_measurements(m, unit, women=women, needed=needed)
    if has_errors(issues) and not force:
        raise MeasurementError(issues, path)
    return issues


# ------------------------------------------------------------------ applying fit to a draft

def style_for(cfg, garment):
    f = (cfg or {}).get("fit") or {}
    s = f.get(garment) or f.get("all") or "regular"
    return s if s in FIT_STYLES else "regular"


# Your shape: figure differences known before any muslin, chosen from three each; a choice
# presets corrections (ADJUSTMENTS), and the corrections typed on the Fit page add on top.
# (key, label, [(value, label, {correction: mm})], default)
FIGURES = [
    ("shoulders", "Shoulders", [("sloping", "Sloping", {"shoulder_slope": 12.0}),
                                ("average", "Average", {}),
                                ("square", "Square", {"shoulder_slope": -12.0})], "average"),
    ("back", "Upper back", [("erect", "Erect", {"upper_back": -8.0}),
                            ("average", "Average", {}),
                            ("rounded", "Rounded", {"upper_back": 12.0})], "average"),
    ("tummy", "Tummy", [("flat", "Flat", {"waist_ease": -20.0}),
                        ("average", "Average", {}),
                        ("round", "Round", {"waist_ease": 40.0})], "average"),
    ("seat", "Seat", [("flat", "Flat", {"seat_ease": -15.0, "seat_shape": -8.0}),
                      ("average", "Average", {}),
                      ("full", "Full", {"seat_ease": 25.0, "seat_shape": 12.0})], "average"),
    ("arms", "Upper arms", [("slim", "Slim", {"bicep_room": -8.0}),
                            ("average", "Average", {}),
                            ("full", "Full / muscular", {"bicep_room": 20.0})], "average"),
]
FIG = {f[0]: f for f in FIGURES}


def figure_adjust(cfg):
    """{correction: mm} that the person's shape choices ("figure") preset."""
    out = {}
    for key, value in ((cfg or {}).get("figure") or {}).items():
        if key not in FIG:
            continue
        for v, _label, adj in FIG[key][2]:
            if v == value:
                for k, mm in adj.items():
                    out[k] = out.get(k, 0.0) + mm
    return out


# a finished measurement you can type in (G.finished label) -> the correction that moves it
FINISHED_EDIT = {
    "chest": "chest_ease", "top chest": "chest_ease", "bust": "chest_ease",
    "length, back neck to hem": "top_length", "length, back neck to hem (CB)": "top_length",
    "top length, back neck to hem": "top_length",
    "sleeve length": "sleeve_length", "sleeve length from shoulder": "sleeve_length",
    "sleeve + cuff from shoulder": "sleeve_length",
    "hip": "hip_ease", "seat": "seat_ease", "pants seat": "seat_ease",
    "inseam": "leg_length", "pants inseam": "leg_length", "length, waist to hem": "skirt_length",
}
WAISTED = ("sport_coat", "blouse", "dress", "womens_shirt", "muslin_bodice")       # tops drafted to a waist: their "waist" can be typed too


def edit_key(garment, label):
    """The correction that moves a garment's finished measurement, or None: it cannot be typed. (The waist of trousers comes from the body's.)"""
    return "waist_ease" if label == "waist" and garment in WAISTED else FINISHED_EDIT.get(label)


def adjustments(cfg, garment=None):
    """{key: mm} of the person's fit corrections (the shape presets plus what was typed on the
    Fit page, plus, for `garment`, its own corrections from a changed finished measurement:
    "adjust_garment"), clamped to their allowed range."""
    out = {}
    typed = dict((cfg or {}).get("adjust") or {})
    own = (((cfg or {}).get("adjust_garment") or {}).get(garment) or {}) if garment else {}
    for k, v in own.items():
        try:
            typed[k] = float(typed.get(k, 0.0) or 0.0) + float(v)
        except (TypeError, ValueError):
            pass
    for k in set(typed) | set(figure_adjust(cfg)):
        if k not in ADJ:
            continue
        try:
            f = float(typed.get(k, 0.0) or 0.0) + figure_adjust(cfg).get(k, 0.0)
        except (TypeError, ValueError):
            continue
        lo, hi = ADJ[k][5], ADJ[k][6]
        if f:
            out[k] = max(lo, min(hi, f))
    return out


def prepare(m, cfg, garment, style=None):
    """Measurements for drafting `garment`: corrections that change a measurement are added
    to it; the fit style and the remaining corrections ride along in m["_fit"]."""
    m2 = {k: v for k, v in m.items() if k != "_fit"}
    adj = adjustments(cfg, garment)
    st = style if style in FIT_STYLES else style_for(cfg, garment)
    fit = {"style": st, "k": FIT_STYLES[st][0]}
    for k, v in adj.items():
        kind, name = ADJ[k][4].split(":")
        if kind == "m":
            if name in m2:
                m2[name] = float(m2[name]) + v
            if k == "shoulder_width" and "sleeve" in m2:
                m2["sleeve"] = float(m2["sleeve"]) - v / 2     # the cuff stays at the wrist
            elif name == "skirt_length":
                fit["skirt_length"] = v      # no skirt length given: added to the default
        elif kind == "g":
            fit.setdefault("g", {})[name] = v
        else:
            fit[name] = v
    # room at the waist that somebody asked for (typed, or learnt from a garment), without what their shape presets: it is added to what the
    # garment has there, where the preset and the drafted ease are only the least it must have (drafting.body_block, womens.bodice)
    if adj.get("waist_ease"):
        fit["waist_more"] = adj["waist_ease"] - figure_adjust(cfg).get("waist_ease", 0.0)
    # a measured crotch length: how much longer than the usual one the crotch seam is drafted (drafting.crotch_room). From the measurements
    # themselves: a correction of the crotch depth comes on top of it
    if m.get("crotch_length") and m.get("seat") and m.get("rise"):
        fit["crotch_more"] = float(m["crotch_length"]) - crotch_usual(m)
    m2["_fit"] = fit
    m2["_machine"] = machine(cfg)
    return m2


def ease_k(m):
    return float((m.get("_fit") or {}).get("k", 1.0))


def extra(m, name):
    """A correction the builders read directly (hip_ease, seat_ease, top_length, ...), mm."""
    return float((m.get("_fit") or {}).get(name, 0.0))


def scaled_ease(m, base, floor=MIN_EASE, extra_name=None):
    """base ease (mm) under the person's fit style, plus a correction, never below floor."""
    e = base * ease_k(m) + (extra(m, extra_name) if extra_name else 0.0)
    return max(min(floor, base), e)


def apply_block(m, g):
    """Garment block params (a copy) under the fit style and the block corrections."""
    g0, g = g, dict(g)
    k = ease_k(m)
    for name in ("ease", "waist_ease", "hip_ease"):
        if name in g:
            g[name] = g[name] * k
    for name, v in ((m.get("_fit") or {}).get("g") or {}).items():
        if name in g:
            g[name] = g[name] + v
    if "hip_ease" in g:
        g["hip_ease"] += extra(m, "hip_ease")
    for name, fl in BLOCK_FLOOR.items():
        if name in g:
            g[name] = max(min(fl, g0[name]), g[name])
    if g.get("cb_len"):
        g["cb_len"] = g["cb_len"] + extra(m, "top_length")
    return g


# ------------------------------------------------------------------ stamp

def measurement_code(cfg):
    """6-character code of everything that shapes the pattern: measurements (and second
    readings: the pattern uses the average), fit, corrections, design."""
    keep = {k: v for k, v in (cfg or {}).items()
            if (not str(k).startswith("_") or k == "_second") and
            (k in ("fit", "adjust", "adjust_garment", "design", "figure", "pattern", "_second") or
             not isinstance(v, (dict, list)))}
    blob = json.dumps(keep, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(blob).hexdigest()[:6].upper()


def stamp(cfg, name, style=None, date=None):
    """'Jeff · 2026-11-07 · #3F9A1C' (+ ' · slim' when the fit is not regular)."""
    d = date or datetime.date.today().isoformat()
    parts = [name or "?", d, "#" + measurement_code(cfg)]
    if style and style != "regular":
        parts.append(style)
    return " · ".join(parts)


def person_name(cfg, path=None):
    import os
    n = (cfg or {}).get("_person") or (cfg or {}).get("_name")
    if n:
        return str(n)
    if path:
        stem = os.path.splitext(os.path.basename(path))[0]
        return stem if stem != "measurements" else "me"
    return "me"


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else None
    if not path:
        raise SystemExit("usage: python tools\\fit.py <measurements.json>   (checks the measurements)")
    with open(path) as f:
        cfg = json.load(f)
    iss = check_measurements(cfg, "mm", women=any(k in cfg for k in ("high_bust", "apex_depth")))
    for line in report(iss) or ["all measurements look plausible"]:
        print(line)
    print("code #%s" % measurement_code(cfg))
    sys.exit(1 if has_errors(iss) else 0)
