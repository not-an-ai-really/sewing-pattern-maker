#!/usr/bin/env python3
r"""
measures.py - measurements from and for other programs (IMPROVEMENTS.md, 60).

    python tools\measures.py anna.smis                         what is in the file, and which of it this app uses
    python tools\measures.py sizes.csv --unit cm --column 40
    python tools\measures.py people\anna.json --out anna.smis  (.vit, .csv, .json: for other programs)
    python tools\measures.py --selftest

What it reads
    .vit .smis    Seamly2D and Valentina, one person: old files with a tag per measurement and new ones with <m>;
                  values that are formulas of other measurements
    .vst .smms    the same for a table of sizes: a base size and what each step of size and height adds
    .csv .txt     two columns (name, value), or a table with a column per person or size; comma, semicolon or tab;
                  1.5 or 1,5; a unit beside the value, in the heading, or asked for
    .json         FreeSewing's measurement sets, or any flat list of names and numbers

    M = read(path)           a Measures: .values {the file's own name: mm, or degrees}, .kind, .unit, .columns
    person(M)                {this app's name: mm}, and what was taken from where, in words

Names are matched by a list, never by likeness: a name that is not on it is shown as not used, and can be given a
place by hand. Written from the public format; no code from any other program.
"""
import argparse
import csv
import io
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections import OrderedDict

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import fit  # noqa: E402

ONE, SIZES = (".vit", ".smis"), (".vst", ".smms")
EXTENSIONS = ONE + SIZES + (".csv", ".tsv", ".txt", ".json")
MAX_BYTES = 8 * 1024 * 1024
UNITS = {"mm": 1.0, "cm": 10.0, "inch": 25.4, "in": 25.4, "inches": 25.4, '"': 25.4, "m": 1000.0}
MEASURES = tuple(fit.REQUIRED) + tuple(fit.OPTIONAL)

# this app's name -> what others call the same measurement, the best first
SEAMLY = {
    "height": ["height"],
    "chest": ["bust_circ"],
    "bust": ["bust_circ"],
    "high_bust": ["highbust_circ"],
    "waist_body": ["waist_circ", "waist_natural_circ"],
    "seat": ["hip_circ"],
    "neck": ["neck_circ"],
    "shoulder": ["shoulder_tip_to_shoulder_tip_b", "width_shoulder"],
    "nape_waist": ["neck_back_to_waist_b"],
    "apex_depth": ["bustpoint_to_neck_side"],
    "apex_span": ["bustpoint_to_bustpoint"],
    "waist_hip": ["height_waist_side_to_hip", "waist_to_hip_side"],
    "sleeve": ["arm_shoulder_tip_to_wrist", "arm_shoulder_tip_to_wrist_bent"],
    "bicep": ["arm_upper_circ"],
    "wrist": ["arm_wrist_circ"],
    "inseam": ["leg_crotch_to_floor"],
    "rise": ["rise_length_side_sitting"],
    "thigh": ["leg_thigh_upper_circ"],
    "crotch_length": ["crotch_length"],
}
FREESEWING = {
    "height": ["height"], "chest": ["chest"], "bust": ["chest"], "high_bust": ["highBust"], "waist_body": ["waist"],
    "seat": ["seat"], "neck": ["neck"], "shoulder": ["shoulderToShoulder"], "nape_waist": ["hpsToWaistBack"],
    "apex_depth": ["hpsToBust"], "apex_span": ["bustSpan"], "waist_hip": ["waistToSeat"],
    "sleeve": ["shoulderToWrist"], "bicep": ["biceps"], "wrist": ["wrist"], "inseam": ["inseam"], "thigh": ["upperLeg"],
    "crotch_length": ["crossSeam"], "pant_waist": ["hips"],
}
FREESEWING_ONLY = {"highBust", "shoulderToShoulder", "hpsToWaistBack", "hpsToBust", "bustSpan", "waistToSeat", "shoulderToWrist",
                   "upperLeg", "crossSeam", "waistToHips", "waistToFloor", "waistToKnee"}
# hpsToWaistBack starts at the side of the neck, this app's back length at the bone in the middle of the back neck
NEAR = {"hpsToWaistBack": "measured from the side of the neck; this app measures from the bone in the middle of the neck, usually "
                          "about 2 cm less. Measure it again",
        "arm_shoulder_tip_to_wrist_bent": "measured over the bent elbow, a little longer than with the arm hanging",
        "hips": "FreeSewing's hips are where trousers sit"}
WORDS = {                       # words in a table (small letters, no signs)
    "height": "height;body height;stature", "chest": "chest;bust chest;chest girth;chest circumference;chest circ",
    "bust": "bust;full bust;bust girth;bust circumference;bust circ", "high_bust": "high bust;upper bust;high bust circumference",
    "waist_body": "waist;natural waist;waist girth;waist circumference;waist circ",
    "seat": "hip;hips;seat;full hip;hip girth;hip circumference;hip circ;hips seat",
    "neck": "neck;neck girth;neck circumference;neck circ;neck base",
    "shoulder": "shoulder width;shoulders;back shoulder width;shoulder to shoulder;across shoulders",
    "nape_waist": "back length;nape to waist;back waist length;centre back length;center back length;back neck to waist",
    "apex_depth": "bust depth;bust point depth;shoulder to bust;apex depth;neck side to bust point",
    "apex_span": "bust point to bust point;bust span;apex to apex;bust point distance;apex span",
    "waist_hip": "waist to hip;waist to hips;hip depth;hip drop", "sleeve": "arm length;sleeve length;shoulder to wrist;sleeve;arm",
    "bicep": "upper arm;bicep;biceps;upper arm girth;upper arm circumference;arm circumference",
    "wrist": "wrist;wrist girth;wrist circumference", "pant_waist": "pants waist;trouser waist;pant waist;trousers waist",
    "inseam": "inside leg;inseam;inner leg;inside leg length;inseam length",
    "rise": "seated rise;rise;body rise;crotch depth;sitting rise", "skirt_length": "skirt length", "dress_length": "dress length",
    "thigh": "thigh;thigh girth;thigh circumference;upper leg", "crotch_length": "crotch length;crotch seam;total rise;full rise",
}
# files before 0.3.0 have a tag per measurement, with older names
OLD = {
    "head_girth": "head_circ", "mid_neck_girth": "neck_mid_circ", "neck_base_girth": "neck_circ",
    "center_front_waist_length": "neck_front_to_waist_f", "center_back_waist_length": "neck_back_to_waist_b",
    "upper_chest_girth": "highbust_circ", "bust_girth": "bust_circ", "under_bust_girth": "lowbust_circ",
    "waist_girth": "waist_circ", "high_hip_girth": "highhip_circ", "hip_girth": "hip_circ",
    "front_chest_width": "across_chest_f", "back_width": "across_back_b",
    "across_front_shoulder_width": "shoulder_tip_to_shoulder_tip_f", "across_back_shoulder_width": "shoulder_tip_to_shoulder_tip_b",
    "neck_to_bustpoint": "bustpoint_to_neck_side", "rise_height": "rise_length_side_sitting", "armscye_girth": "armscye_circ",
    "elbow_girth": "arm_elbow_circ", "upper_arm_girth": "arm_upper_circ", "wrist_girth": "arm_wrist_circ",
    "shoulder_to_elbow_length": "arm_shoulder_tip_to_elbow_bent", "arm_length": "arm_shoulder_tip_to_wrist_bent",
    "underarm_length": "arm_armpit_to_wrist", "thigh_girth": "leg_thigh_upper_circ", "mid_thigh_girth": "leg_thigh_mid_circ",
    "knee_girth": "leg_knee_circ", "calf_girth": "leg_calf_circ", "ankle_girth": "leg_ankle_circ", "knee_height": "height_knee",
    "ankle_height": "height_ankle", "cervicale_height": "height_neck_back", "waist_height": "height_waist_side",
    "hip_height": "height_hip", "high_hip_height": "height_highhip", "waist_to_hip_height": "height_waist_side_to_hip",
    "waist_to_knee_height": "height_waist_side_to_knee", "crotch_height": "leg_crotch_to_floor",
    "height_scapular_point": "height_scapula", "height_nipple_point": "height_bustpoint", "height_shoulder_point": "height_shoulder_tip",
}


class MeasureError(ValueError):
    """The file cannot be read; the words are for the person at the screen."""


class NoValue(MeasureError):
    """A name in a formula that has no value, and why."""


class NeedsUnit(MeasureError):
    """The file does not say in which unit it is. .guess: the unit that makes people of the numbers, or None."""

    def __init__(self, why, guess=None):
        MeasureError.__init__(self, why)
        self.guess = guess


# ------------------------------------------------------------------ formulas, as Seamly and Valentina write them

_TOKEN = re.compile(r"\s*(?:(?P<num>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|(?P<op>&&|\|\||==|!=|<=|>=|[-+*/^?:<>();,])"
                    r"|(?P<name>[#@]?[^\s\d+\-*/^?:<>=&|!();,.][^\s+\-*/^?:<>=&|!();,.]*))")
_BEFORE = {"||": 1, "&&": 2, "==": 3, "!=": 3, "<": 3, ">": 3, "<=": 3, ">=": 3, "+": 4, "-": 4, "*": 5, "/": 5, "^": 7}
_deg, _rad = math.degrees, math.radians
FUNCTIONS = {
    "degTorad": _rad, "radTodeg": _deg, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin, "acos": math.acos,
    "atan": math.atan, "atan2": math.atan2, "sinD": lambda a: math.sin(_rad(a)), "cosD": lambda a: math.cos(_rad(a)),
    "tanD": lambda a: math.tan(_rad(a)), "asinD": lambda a: _deg(math.asin(a)), "acosD": lambda a: _deg(math.acos(a)),
    "atanD": lambda a: _deg(math.atan(a)), "sinh": math.sinh, "cosh": math.cosh, "tanh": math.tanh, "asinh": math.asinh,
    "acosh": math.acosh, "atanh": math.atanh, "log2": math.log2, "log10": math.log10, "log": math.log10, "ln": math.log,
    "exp": math.exp, "sqrt": math.sqrt, "sign": lambda a: (a > 0) - (a < 0), "rint": lambda a: math.floor(a + 0.5), "abs": abs,
    "fmod": math.fmod, "sum": lambda *a: sum(a), "avg": lambda *a: sum(a) / len(a), "min": min, "max": max,
    "csrCm": lambda v, s, r: math.floor(v / (s or 1) + 0.5) * s if r else v, "r2cm": lambda a: math.floor(a * 10 + 0.5) / 10,
}
CONSTANTS = {"_pi": math.pi, "_e": math.e, "M_PI": math.pi, "pi": math.pi}


def tokens(text):
    out, i, text = [], 0, text.rstrip()
    while i < len(text):
        m = _TOKEN.match(text, i)
        if not m or m.end() == i:
            raise MeasureError("the formula %r cannot be read at %r" % (text[:80], text[i:i + 12]))
        out.append((m.lastgroup, m.group(m.lastgroup)))
        i = m.end()
    return out


def formula(text, value):
    """What a formula comes to. value(name) -> number, for every name that is not a function."""
    text = str(text).strip()
    try:
        return float(text)
    except ValueError:
        pass
    if len(text) > 20000:
        raise MeasureError("a formula of %d characters cannot be read" % len(text))
    T, at = tokens(text), [0]

    def peek():
        return T[at[0]] if at[0] < len(T) else (None, None)

    def take(want=None):
        k = peek()
        if k[0] is None or (want and k[1] != want):
            raise MeasureError("the formula %r ends or breaks off before %r" % (text[:80], want or "a number"))
        at[0] += 1
        return k[1]

    def one(depth):
        if depth > 60:
            raise MeasureError("the brackets in the formula %r go too deep" % text[:80])
        kind, t = peek()
        if t in ("-", "+", "!"):
            take()
            v = expr(6, depth + 1)
            return -v if t == "-" else v
        if t == "(":
            take()
            v = choice(depth + 1)
            take(")")
            return v
        if kind == "num":
            return float(take())
        if kind == "name":
            take()
            if peek()[1] == "(" and t in FUNCTIONS:
                take()
                args = [choice(depth + 1)]
                while peek()[1] in (";", ","):
                    take()
                    args.append(choice(depth + 1))
                take(")")
                return float(FUNCTIONS[t](*args))
            return CONSTANTS[t] if t in CONSTANTS else float(value(t))
        raise MeasureError("the formula %r cannot be read%s" % (text[:80], " at %r" % t if t else ": it ends too early"))

    def expr(least, depth):
        v = one(depth)
        while True:
            t = peek()[1]
            p = _BEFORE.get(t, 0)
            if not p or p < least:
                return v
            take()
            w = expr(p if t == "^" else p + 1, depth + 1)
            if t in "+-*/^":
                v = v + w if t == "+" else v - w if t == "-" else v * w if t == "*" else v / w if t == "/" else v ** w
                if isinstance(v, complex):
                    raise ValueError("no real number")
            else:
                near = abs(v - w) <= 1e-9 * max(1.0, abs(v), abs(w))
                v = float({"||": bool(v) or bool(w), "&&": bool(v) and bool(w), "==": near, "!=": not near, "<": v < w and not near,
                           ">": v > w and not near, "<=": v <= w or near, ">=": v >= w or near}[t])

    def choice(depth):
        v = expr(1, depth)
        if peek()[1] == "?":
            take()
            # only the side that is taken has to come to a number: the other may divide by nothing
            sides = []
            for sign in (":", None):
                try:
                    sides.append(choice(depth + 1))
                except (ArithmeticError, ValueError) as ex:
                    if isinstance(ex, MeasureError):
                        raise
                    raise MeasureError("the formula %r has no value (%s)" % (text[:80], ex))
                if sign:
                    take(sign)
            v = sides[0] if v else sides[1]
        return v

    try:
        v = choice(0)
        if at[0] != len(T):
            raise MeasureError("the formula %r cannot be read at %r" % (text[:80], T[at[0]][1]))
        if not math.isfinite(v):
            raise ValueError("it has no end")
    except MeasureError:
        raise
    except (ArithmeticError, ValueError, TypeError) as ex:
        raise MeasureError("the formula %r has no value (%s)" % (text[:80], ex))
    return float(v)


# ------------------------------------------------------------------ files

class Measures:
    """What a measurement file holds. values: {name in the file: mm, or degrees for an angle}."""

    def __init__(self, path, kind):
        self.path, self.kind = path, kind
        self.unit, self.values, self.wrong = "mm", OrderedDict(), []      # wrong: (name, why)
        self.columns, self.column = [], None                              # a table: its people or sizes
        self.dims = OrderedDict()                                         # a size table: {"size": (base mm, step mm), "height": ...}
        self.at = {}                                                      # and the ones that were chosen, mm
        self.place = {}                                                   # name in the file -> this app's name, given by hand

    def words(self):
        q = "%s, in %s" % (self.kind, self.unit)
        if self.at:
            q += ", for " + " and ".join("%s %g cm" % (k, v / 10.0) for k, v in self.at.items())
        return q + (", column %s" % self.column if self.column else "")


def is_angle(name):
    return "_angle" in name


def _root(path):
    if os.path.getsize(path) > MAX_BYTES:
        raise MeasureError("the file is larger than %d MB" % (MAX_BYTES // 1024 // 1024))
    with open(path, "rb") as f:
        raw = f.read()
    if re.search(rb"<!(ENTITY|DOCTYPE)", raw[:4096], re.I):
        raise MeasureError("the file defines its own abbreviations (<!ENTITY>); such a file is not opened")
    try:
        return ET.fromstring(raw)
    except ET.ParseError as ex:
        raise MeasureError("the file is damaged or is not what its name says (%s)" % ex)


def unit_of(words):
    u = str(words or "").strip().lower()
    if u not in UNITS:
        raise MeasureError("the unit %r is not known" % words)
    return u


def read_vit(path, at=None):
    """A Seamly or Valentina measurement file. at: {"size": mm, "height": mm} for a table of sizes."""
    r = _root(path)
    if r.tag not in ("vit", "vst", "smis", "smms"):
        raise MeasureError("this is not a measurement file (it begins with <%s>)" % r.tag)
    many = r.tag in ("vst", "smms")
    M = Measures(path, "a Seamly or Valentina %s" % ("table of sizes" if many else "measurement file"))
    M.unit = unit_of(r.findtext("unit") or "cm")
    k = UNITS[M.unit]
    body = r.find("body-measurements")
    items = list(body.iter()) if body is not None else []
    raw = OrderedDict()
    if many:
        def dim(name, base, step):
            M.dims[name] = (base, step)
            M.at[name] = float((at or {}).get(name, base))
        ds = [d for d in r.iter("dimension")]
        if ds:                                                    # Valentina since 0.5: up to three dimensions, each with its step
            for d, name in zip(ds, "abc"):
                name = {"x": "height", "y": "size"}.get((d.get("type") or "").lower(), "dimension " + name)
                dim(name, float(d.get("base") or 0) * k, float(d.get("step") or 0) * k)
        else:
            for name in ("size", "height"):                       # 2 cm of chest and 6 cm of height a step; an inch and two in inches
                e = r.find(name)
                if e is not None and float(e.get("base") or 0):
                    inch = k == 25.4
                    dim(name, float(e.get("base")) * k, {"size": 25.4 if inch else 20.0, "height": 50.8 if inch else 60.0}[name])
        steps = {n: (M.at[n] - b) / s if s else 0.0 for n, (b, s) in M.dims.items()}
        for e in items:
            if e.tag != "m" or not e.get("name"):
                continue
            try:
                v = float(e.get("base") or 0)
                adds = [float(e.get(a) or 0) for a in ("shiftA", "shiftB", "shiftC")] if ds else [
                    float(e.get(a) or 0) for a in ("size_increase", "height_increase")]
                for n, add in zip(M.dims if ds else ("size", "height"), adds):
                    v += steps.get(n, 0.0) * add
                raw[e.get("name")] = v
            except ValueError as ex:
                M.wrong.append((e.get("name"), str(ex)))
    else:
        for e in items:
            if e.tag == "m" and e.get("name"):
                raw[e.get("name")] = e.get("value") or "0"
            elif e.tag != "m" and e.get("value") is not None:
                raw[OLD.get(e.tag, e.tag)] = e.get("value")
    busy, done = set(), {}

    def value(name):
        if name in done:
            return done[name]
        if name not in raw:
            raise MeasureError("%s is not in the file" % name)
        if name in busy:
            raise MeasureError("%s is worked out from itself" % name)
        busy.add(name)
        try:
            done[name] = formula(raw[name], value)
        finally:
            busy.discard(name)
        return done[name]
    for name in raw:
        try:
            v = value(name)
        except (MeasureError, RecursionError) as ex:
            M.wrong.append((name, str(ex) or "it is worked out in too many steps"))
            continue
        if v:                                                     # 0 is how these files write "not measured"
            M.values[name] = v * (1.0 if is_angle(name) else k)
    return M


def _plain(name):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", re.sub(r"\(.*?\)|\[.*?\]", " ", str(name).lower())).split())


_NAMES = None


def ours(name, freesewing=False):
    """(this app's names for a measurement called `name`, how near it is in words or ""): [] when it is not on the list."""
    global _NAMES
    if _NAMES is None:
        _NAMES = {}
        for k in MEASURES:
            for w in [k, fit.LABEL[k]] + WORDS.get(k, "").split(";"):
                _NAMES.setdefault(_plain(w), []).append(k)
        for key in list(_NAMES):
            _NAMES[key] = list(OrderedDict.fromkeys(_NAMES[key]))
    name = str(name).strip()
    for table in ([FREESEWING] if freesewing else [SEAMLY] + ([FREESEWING] if name in FREESEWING_ONLY else [])):
        got = [k for k, names in table.items() if name in names]
        if got:
            return got, NEAR.get(name, "")
    return _NAMES.get(_plain(name), []), ""


def _number(text):
    """'92,5', '36 1/2', "5'4", '92 cm' -> (number, unit or None); None when it is no number."""
    t = str(text).strip().replace("\u201d", '"').replace("\u2033", '"').replace("\u00a0", " ")
    m = re.match(r"^(\d+)\s*(?:'|ft)\s*(\d+(?:[.,]\d+)?)?\s*(?:\"|in)?$", t)
    if m:
        return int(m.group(1)) * 12 + float((m.group(2) or "0").replace(",", ".")), "in"
    m = re.match(r"^([+-]?\d+(?:[.,]\d+)?)(?:\s+(\d+)/(\d+))?\s*(mm|cm|m|in|inch|inches|\")?$", t, re.I)
    if not m or (m.group(3) and int(m.group(3)) == 0):
        return None
    v = float(m.group(1).replace(",", "."))
    return v + (int(m.group(2)) / int(m.group(3)) if m.group(2) else 0.0), (m.group(4) or "").lower() or None


def _guess_unit(pairs):
    """The unit in which most of these (name, number) are a person's: (unit, sure)."""
    score = {}
    for u in ("mm", "cm", "in"):
        n = [0, 0]
        for name, v in pairs:
            for k in ours(name)[0][:1]:
                lo, hi, a, b = fit.RANGES[k]
                n[0] += a <= v * UNITS[u] <= b
                n[1] += lo <= v * UNITS[u] <= hi
        score[u] = tuple(n)
    best = sorted(score, key=score.get, reverse=True)
    return (best[0], score[best[0]][0] >= 2 and score[best[1]][0] == 0) if score[best[0]][0] else (None, False)


def read_table(path, unit=None, column=None):
    """A CSV: names in one column, numbers in the others."""
    if os.path.getsize(path) > MAX_BYTES:
        raise MeasureError("the file is larger than %d MB" % (MAX_BYTES // 1024 // 1024))
    with open(path, "rb") as f:
        raw = f.read()
    for enc in (("utf-16",) if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig", "cp1252", "latin-1")):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise MeasureError("the letters in this file cannot be read")
    lines = [q for q in text.splitlines() if q.strip()]
    if not lines:
        raise MeasureError("the file is empty")
    sep = max("\t;,", key=lambda c: (sum(c in q for q in lines), "\t;,".index(c) * -1))
    if not any(sep in q for q in lines):
        sep = ":" if sum(":" in q for q in lines) > len(lines) / 2 else sep
    try:
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), delimiter=sep) if any(c.strip() for c in r)]
    except csv.Error as ex:
        raise MeasureError("the table cannot be read (%s)" % ex)
    n = max(len(r) for r in rows)
    rows = [r + [""] * (n - len(r)) for r in rows]
    if n < 2:
        raise MeasureError("the table has one column; it needs a name and a number on each line")
    if sum(bool(ours(c)[0]) for c in rows[0]) >= 2 and not sum(bool(ours(r[0])[0]) for r in rows[1:]) >= 2:
        rows = [list(r) for r in zip(*rows)]                      # a person on each line: turned round
        n = len(rows[0])
    head = rows[0] if not any(_number(c) for c in rows[0][1:]) or not ours(rows[0][0])[0] and _plain(rows[0][0]) in (
        "", "name", "measurement", "measurements", "measure", "size", "sizes", "unit") else None
    body = rows[1:] if head else rows
    ucol = next((i for i in range(1, n) if head and _plain(head[i]) in ("unit", "units")
                 or body and all(r[i].lower() in UNITS for r in body if r[i])
                 and any(r[i] for r in body)), None)
    cols = [i for i in range(1, n) if i != ucol and sum(_number(r[i]) is not None for r in body) >= max(1, 0.5 * sum(
        bool(r[i]) for r in body))]
    if not cols:
        raise MeasureError("no column of numbers was found in the table")
    M = Measures(path, "a table")
    M.columns = [(head[i] if head and head[i] else "column %d" % i) for i in cols]
    for i, name in enumerate(M.columns):                         # two columns of one name are told apart
        if name in M.columns[:i]:
            M.columns[i] = "%s (%d)" % (name, i + 1)
    if column is not None and column not in M.columns:
        raise MeasureError("there is no column %r; the table has %s" % (column, ", ".join(M.columns)))
    at = M.columns.index(column) if column is not None else 0
    M.column = M.columns[at] if len(cols) > 1 else None
    c = cols[at]
    said = None
    for q in ([head[c], head[0]] if head else []):
        m = re.search(r"\b(mm|cm|inch|inches|in)\b", q, re.I)
        said = said or (m and m.group(1).lower())
    found, bare = [], []
    for r in body:
        v = _number(r[c])
        if not r[0] or v is None or not v[0]:
            if r[0] and r[c] and v is None:
                M.wrong.append((r[0], "%r is not a number" % r[c][:30]))
            continue
        m = re.search(r"[(\[]\s*(mm|cm|inch|inches|in|\")\s*[)\]]", r[0], re.I)
        u = v[1] or (m and m.group(1).lower()) or (ucol is not None and r[ucol].lower() in UNITS and r[ucol].lower()) or None
        found.append((r[0], v[0], u))
        if u is None:
            bare.append((r[0], v[0]))
    if not found:
        raise MeasureError("there is no measurement in the table")
    default = unit or said
    if bare and not default:
        guess, sure = _guess_unit(bare)
        if not sure:
            raise NeedsUnit("the table does not say whether it is in cm, mm or inches", guess)
        default = guess
        M.guessed = True
    M.unit = default or found[0][2]
    for name, v, u in found:
        M.values[name] = v * (1.0 if is_angle(name) else UNITS[u or default])
    return M


def read_json(path, unit=None):
    """A flat list of names and numbers. FreeSewing writes mm; its sets may keep them under "measurements"."""
    if os.path.getsize(path) > MAX_BYTES:
        raise MeasureError("the file is larger than %d MB" % (MAX_BYTES // 1024 // 1024))
    try:
        with open(path, encoding="utf-8-sig") as f:
            d = json.load(f)
    except (ValueError, RecursionError) as ex:
        raise MeasureError("the file cannot be read (%s)" % ex)
    said = None
    while isinstance(d, dict):
        said = said or d.get("unit") or d.get("units")
        if d.get("imperial") is True:                             # FreeSewing: how they are shown; the numbers stay mm
            pass
        inner = next((d[k] for k in ("measurements", "measies", "settings", "set", "body") if isinstance(d.get(k), dict)), None)
        if inner is None:
            break
        d = inner
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v
    vals = [(str(k), float(v)) for k, v in d.items() if num(v) and not str(k).startswith("_")] if isinstance(d, dict) else []
    if not vals:
        raise MeasureError("there are no measurements in this file")
    free = any(k in FREESEWING_ONLY or k == "biceps" for k, _ in vals) or any("shoulderSlope" in k for k, _ in vals)
    M = Measures(path, "FreeSewing measurements" if free else "a list of measurements")
    M.free = free
    if not unit and str(said or "").lower() in UNITS:
        unit = str(said).lower()
    if not unit:
        if free:
            unit = "mm"
        else:
            guess, sure = _guess_unit(vals)
            if not sure:
                raise NeedsUnit("the file does not say whether it is in cm, mm or inches", guess)
            unit = guess
    M.unit = unit
    for k, v in vals:
        M.values[k] = v * (1.0 if is_angle(k) or "Slope" in k else UNITS[unit])
    return M


def read(path, unit=None, column=None, at=None):
    """A measurement file of any of the kinds above. -> Measures. MeasureError and NeedsUnit in words."""
    ext = os.path.splitext(path)[1].lower()
    if unit is not None:
        unit = unit_of(unit)
    if ext in ONE + SIZES:
        M = read_vit(path, at)
    elif ext == ".json":
        M = read_json(path, unit)
    elif ext in (".csv", ".tsv", ".txt"):
        M = read_table(path, unit, column)
    else:
        raise MeasureError("%s files are not read; use .smis, .vit, .smms, .vst, .csv or .json" % (ext or "such"))
    if not M.values:
        raise MeasureError("every measurement in this file is empty")
    return M


# ------------------------------------------------------------------ to and from a person of this app

def person(M):
    """What of a file this app uses: ({name: mm}, [(name, the file's name, mm, words or "")], [the file's names left over])."""
    out, taken, best = OrderedDict(), [], {}
    free = getattr(M, "free", False)
    for name, v in M.values.items():
        keys, near = ([M.place[name]] if M.place[name] else [], "") if name in M.place else ours(name, free)
        for k in keys:
            table = (FREESEWING if free else SEAMLY).get(k, [])
            rank = -1 if name in M.place else table.index(name) if name in table else 50
            if k not in best or rank < best[k][0]:
                best[k] = (rank, name, v, near)
    for k in MEASURES:
        if k in best:
            _r, name, v, near = best[k]
            if fit.RANGES[k][0] <= v <= fit.RANGES[k][1]:
                out[k] = round(v, 1)
                taken.append((k, name, out[k], near))
            else:
                taken.append((k, name, None, "%.0f mm cannot be right; it was left out" % v))
    if "chest" in out and "bust" not in out and "bust" in best and best["bust"][1] == best["chest"][1]:
        out["bust"] = out["chest"]
    used = {name for _k, name, _v, _n in taken}
    return out, taken, [n for n in M.values if n not in used and not (n in M.place and not M.place[n])]


def seamly_values(data):
    """A person of this app under Seamly's names: {name: mm}. Measurements that differ in how they are taken are not given."""
    out = OrderedDict()
    v = lambda k: data.get(k) if isinstance(data.get(k), (int, float)) and not isinstance(data.get(k), bool) else None
    for k, names in SEAMLY.items():
        if v(k) and names[0] not in out:
            out[names[0]] = float(v("bust") or v("chest")) if names[0] == "bust_circ" else float(v(k))
    if v("shoulder"):
        out["shoulder_tip_to_shoulder_tip_half_b"] = v("shoulder") / 2.0
    if v("seat"):
        out["hip_arc_half_f"] = out["hip_arc_half_b"] = v("seat") / 4.0
    return out


def write(path, data, unit="cm"):
    """A person's measurements for another program: .smis or .vit (Seamly, Valentina), .json (FreeSewing), .csv. -> how many."""
    ext = os.path.splitext(path)[1].lower()
    k = UNITS[unit_of(unit)]
    num = lambda v: ("%.3f" % (v / k)).rstrip("0").rstrip(".")
    has = [(n, float(data[n])) for n in MEASURES if isinstance(data.get(n), (int, float)) and not isinstance(data.get(n), bool)]
    if ext in ONE:
        vals = [(n, v) for n, v in seamly_values(data).items() if not n.startswith("hip_arc") and not n.endswith("_half_b")]
        q = ['<?xml version="1.0" encoding="UTF-8"?>', "<vit>", "    <version>0.3.3</version>", "    <read-only>false</read-only>",
             "    <notes/>", "    <unit>%s</unit>" % ("inch" if k == 25.4 else unit), "    <pm_system>998</pm_system>", "    <personal>",
             "        <family-name/>", "        <given-name/>", "        <birth-date>1800-01-01</birth-date>",
             "        <gender>unknown</gender>", "        <email/>", "    </personal>", "    <body-measurements>"]
        q += ['        <m name="%s" value="%s"/>' % (n, num(v)) for n, v in vals] + ["    </body-measurements>", "</vit>", ""]
        text = "\n".join(q)
    elif ext == ".json":
        vals = OrderedDict()
        for n, v in has:
            for f in FREESEWING.get(n, []):
                if f not in NEAR and f not in vals:
                    vals[f] = round(v, 1)
        text = json.dumps({"measurements": vals, "units": "mm"}, indent=1) + "\n"
    elif ext == ".csv":
        vals = has
        text = "measurement,value,unit,name\n" + "".join('"%s",%s,%s,%s\n' % (fit.LABEL[n], num(v), unit, n) for n, v in has)
    else:
        raise MeasureError("measurements are written as .smis, .vit, .json or .csv")
    if not vals:
        raise MeasureError("this person has no measurement yet")
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return len(vals)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Measurements from and for other programs")
    ap.add_argument("file", nargs="?")
    ap.add_argument("--unit", help="the unit of a table that does not say it, or of --out")
    ap.add_argument("--column", help="a table: which person or size")
    ap.add_argument("--size", type=float, help="a table of sizes: the chest or bust it is for, cm")
    ap.add_argument("--height", type=float, help="and the height, cm")
    ap.add_argument("--out", help="a person of this app, written for another program")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        import measures_selftest
        return measures_selftest.run()
    if not a.file:
        ap.error("which file?")
    try:
        if a.out:
            with open(a.file, encoding="utf-8") as f:
                n = write(a.out, json.load(f), a.unit or "cm")
            print("%d measurements written to %s" % (n, a.out))
            return 0
        M = read(a.file, a.unit, a.column, {k: v * 10 for k, v in (("size", a.size), ("height", a.height)) if v})
    except (MeasureError, OSError, ValueError) as ex:
        print("%s" % ex)
        return 1
    print(M.words() + (" (the unit was judged by the numbers)" if getattr(M, "guessed", False) else ""))
    if len(M.columns) > 1:
        print("columns: " + ", ".join(M.columns))
    _p, taken, left = person(M)
    for k, name, v, near in taken:
        print("  %-24s %8s   from %s%s" % (fit.LABEL[k], "-" if v is None else "%.1f cm" % (v / 10), name, ": " + near if near else ""))
    if left:
        print("not used here: " + ", ".join(left))
    for name, why in M.wrong:
        print("NOT READ %s: %s" % (name, why))
    return 0


if __name__ == "__main__":
    sys.modules.setdefault("measures", sys.modules["__main__"])
    sys.exit(main())
