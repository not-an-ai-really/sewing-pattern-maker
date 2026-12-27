#!/usr/bin/env python3
"""
lengths.py - every length the app reads or writes goes through here (IMPROVEMENTS.md, 40).

    parse(text, unit)        what somebody typed -> mm.  "18 1/8", "18-1/8", "1/2", "18⅛", "46,2", "-1/2" (signed=True);
                             a unit typed behind the number counts, whatever the field is in: "46 cm" in an inch field
    show(mm, unit)           mm -> what a field shows: inches to the nearest eighth ("18 1/8"), cm to 0.1, mm to 1
    restated(text, stored, old, new)   the same field after the units change (the stored length is never rounded)
    limits(lo, hi, unit)     "-3 1/8..+5 7/8 in"
    typed(text, stored, unit)          mm of a field; the stored length itself when the field still shows that
    in_inches(text)          "sew at 15 mm" -> "sew at 15 mm (5/8 in)": the sewing steps for a machine marked in inches

No tkinter in here, so all of it is tested without a window:   python tools\\lengths.py --selftest
"""
import math
import re
import sys

MM_PER_IN = 25.4
PER = {"in": MM_PER_IN, "cm": 10.0, "mm": 1.0, "m": 1000.0}
FRACTIONS = {"⅛": 0.125, "¼": 0.25, "⅜": 0.375, "½": 0.5, "⅝": 0.625, "¾": 0.75, "⅞": 0.875}
MINUS = "-−–"                 # a hyphen, a minus sign, a dash: all typed for "less"
_UNIT = re.compile(r"\s*(inches|inch|in\.?|\"|”|''|cm|mm|m)$", re.I)


def parse(text, unit, signed=False):
    """A length as typed, in `unit` unless it says another one -> mm. ValueError with the reason otherwise."""
    raw, t = str(text), str(text).strip().replace(",", ".")
    mo = _UNIT.search(t)
    if mo:
        said, t = mo.group(1).lower(), t[:mo.start()].strip()
        unit = said if said in PER else "in"
    sign = 1.0
    if t[:1] and t[0] in MINUS + "+":
        sign, t = (-1.0 if t[0] in MINUS else 1.0), t[1:].strip()
        if sign < 0 and not signed:
            raise ValueError("'%s': a length cannot be less than nothing" % raw.strip())
    whole, frac = 0.0, 0.0
    if t and t[-1] in FRACTIONS:
        frac, t = FRACTIONS[t[-1]], t[:-1].rstrip(" -")
    mo = re.fullmatch(r"(?:(\d+)[ -]+)?(\d+)\s*[/⁄]\s*(\d+)", t)
    if mo and not frac:
        if int(mo.group(3)) == 0:
            raise ValueError("'%s': a fraction needs a number under the line" % raw.strip())
        whole, frac = float(mo.group(1) or 0), int(mo.group(2)) / int(mo.group(3))
    elif re.fullmatch(r"\d+(\.\d*)?|\.\d+", t):
        whole = float(t)
    elif t or not frac:
        raise ValueError("'%s' is not a length" % raw.strip())
    mm = sign * (whole + frac) * PER[unit]
    if not math.isfinite(mm):
        raise ValueError("'%s' is not a finite length" % raw.strip())
    return mm


def _fraction(n, d):
    """n d-ths of an inch in words: 145, 8 -> '18 1/8'."""
    w, f = divmod(n, d)
    if not f:
        return "%d" % w
    g = math.gcd(f, d)
    return "%s%d/%d" % (("%d " % w) if w else "", f // g, d // g)


def show(mm, unit, parts=8, plus=False):
    """mm -> the text of a field in that unit: inches to the nearest 1/`parts`, cm to 0.1, mm to whole ones."""
    try:
        mm = float(mm)
    except (TypeError, ValueError):
        return str(mm)
    if not math.isfinite(mm):
        return str(mm)
    if unit == "in":
        n = int(round(abs(mm) / MM_PER_IN * parts))
        t = _fraction(n, parts)
    elif unit == "cm":
        t = ("%.1f" % (abs(mm) / 10.0)).rstrip("0").rstrip(".") if abs(mm) >= 0.05 else "0"
    else:
        t = "%.0f" % abs(mm)
    return ("" if t == "0" else "-" if mm < 0 else "+" if plus else "") + t


def restated(text, stored, old, new, parts=8, signed=False):
    """What a length field shows after the units change: the stored length where the field still shows that
    (rounded to an eighth of an inch it would otherwise come back a millimetre off), else what was typed."""
    if stored is not None and text.strip() == show(float(stored), old, parts):
        return show(float(stored), new, parts)
    return show(parse(text, old, signed), new, parts)


def typed(text, stored, unit, parts=8, signed=False):
    """The mm a field stands for: the stored length itself as long as the field shows that, else what was typed."""
    if stored is not None and text.strip() == show(float(stored), unit, parts):
        return float(stored)
    return parse(text, unit, signed)


class Field:
    """One length field: its text shows a length rounded to what a tape shows, the length itself is kept beside it. Only
    typing changes it, never the units, however often they change."""

    def __init__(self, parts=8, signed=False):
        self.parts, self.signed, self.stored, self.mm = parts, signed, None, None

    def put(self, mm, unit):
        """The stored length (or None) -> the text to show."""
        self.stored = self.mm = None if mm is None else float(mm)
        return "" if mm is None else show(self.mm, unit, self.parts)

    def read(self, text, unit):
        """The text as it is now -> mm, None when it is empty; ValueError when it is no length. (Reading changes nothing: a
        length typed and then typed over is not what the box shows.)"""
        t = str(text).strip()
        if not t:
            return None
        for v in (self.stored, self.mm):
            if v is not None and t == show(v, unit, self.parts):
                return v
        return parse(t, unit, self.signed)

    def turn(self, text, old, new):
        """The text in the new units."""
        v = self.read(text, old)
        if v is not None:
            self.mm = v
        return "" if v is None else show(v, new, self.parts)


def limits(lo, hi, unit):
    """An allowed range in the unit shown: '-80..+150 mm', '-3 1/8..+5 7/8 in'."""
    return "%s..%s %s" % (show(lo, unit, plus=True), show(hi, unit, plus=True), unit)


# ------------------------------------------------------------------ inches beside the millimetres of the steps

STITCH = 3.0                  # mm: a decimal below this is a stitch setting ("0.5 x 2.5 mm"): machines show those in mm everywhere


def near(mm):
    """The plainest fraction of an inch that is as good as `mm`: 15 -> '5/8', 10 -> '3/8', 8 -> '5/16', 1 -> '1/32'."""
    tol = min(1.0, 0.35 * mm) if mm <= 100 else 1.6
    for d in (4, 8, 16, 32):
        n = int(round(mm / MM_PER_IN * d))
        if n and abs(n * MM_PER_IN / d - mm) <= tol:
            return _fraction(n, d)
    return _fraction(int(round(mm / MM_PER_IN * 32)), 32)


_NUM = r"\d+(?:\.\d+)?"
_MM = re.compile(r"(?<![\w.])((?:(?<!\S)[+-])?%s(?:\s?(?:-|–|x|×|/|to|or|and)\s?[+-]?%s)*)(\s?)mm\b(?!\s*[(\[/=][^)\]]{0,14}\bin\b)" % (_NUM, _NUM))


def in_inches(text):
    """The text with inches behind every length in mm, for somebody whose machine and tape are in inches. Lengths that
    have them already stay; so do stitch settings. In round brackets the inches come in square ones."""
    def put(mo):
        nums = re.findall(_NUM, mo.group(1))
        if all("." in n or float(n) < 1 for n in nums) and max(map(float, nums)) < STITCH:
            return mo.group(0)
        words = re.sub(_NUM, lambda n: near(float(n.group(0))) if float(n.group(0)) else "0", mo.group(1))
        before = text[:mo.start()]
        a, b = "[]" if before.count("(") > before.count(")") else "()"
        return "%s %s%s in%s" % (mo.group(0), a, words, b)
    return _MM.sub(put, text)


def bare_mm(text):
    """The lengths in mm of a text that have no inches (what in_inches would still add): [] when all have."""
    done = in_inches(text)
    return [] if done == text else [mo.group(0) for mo in _MM.finditer(text)]


# ------------------------------------------------------------------ selftest

def selftest():
    bad = []

    def is_(what, got, want):
        if got != want:
            bad.append("%s: %r, not %r" % (what, got, want))
    I = MM_PER_IN
    for t, unit, want in (("18 1/8", "in", 18.125 * I), ("18-1/8", "in", 18.125 * I), ('18 1/8"', "in", 18.125 * I), ("1/2", "in", 0.5 * I),
                          ("18⅛", "in", 18.125 * I), ("⅝", "in", 0.625 * I), ("18.5", "in", 18.5 * I), ("18,5", "in", 18.5 * I), (" 46,2 ", "cm", 462.0),
                          ("46 cm", "in", 460.0), ("15mm", "in", 15.0), ("18 in", "cm", 18 * I), ("18 1/2 inches", "mm", 18.5 * I), ("1.2 m", "cm", 1200.0),
                          ("+3", "mm", 3.0), (".5", "in", 0.5 * I), ("1/2 cm", "in", 5.0)):
        is_("parse %r in %s" % (t, unit), round(parse(t, unit), 6), round(want, 6))
    for t, unit, want in (("-1/2", "in", -0.5 * I), ("−3", "mm", -3.0), ("- 1 3/8", "in", -1.375 * I), ("+1/4", "in", 0.25 * I)):
        is_("parse %r signed" % t, round(parse(t, unit, signed=True), 6), round(want, 6))
    for t in ("", "x", "1/0", "1 2", "1/2/3", "nan", "inf", "-5", "1e3", "in", "--3", "1.5 1/2"):
        try:
            bad.append("parse %r is taken for %s" % (t, parse(t, "in")))
        except ValueError:
            pass
    for mm, unit, want in ((460.375, "in", "18 1/8"), (460.0, "in", "18 1/8"), (0.0, "in", "0"), (12.7, "in", "1/2"), (-12.7, "in", "-1/2"), (462.0, "cm", "46.2"),
                           (460.0, "cm", "46"), (460.4, "mm", "460"), (-0.01, "cm", "0"), (float("nan"), "in", "nan")):
        is_("show %s %s" % (mm, unit), show(mm, unit), want)
    is_("show, sixteenths", show(5.0, "in", 16), "3/16")
    is_("limits", (limits(-80, 150, "in"), limits(-80, 150, "mm"), limits(0, 45, "cm")), ("-3 1/8..+5 7/8 in", "-80..+150 mm", "0..+4.5 cm"))
    # any number of unit changes leaves a stored length as it was, and a typed one within what is shown
    for mm in [x * 0.7 + 3 for x in range(900)]:
        t, u = show(mm, "in"), "in"
        for new in ("cm", "in", "mm", "in", "cm", "mm", "cm", "in"):
            t, u = restated(t, mm, u, new), new
        if typed(t, mm, u) != mm:
            bad.append("%.1f mm comes back as %s" % (mm, t))
    f = Field()
    t = f.put(460.0, "in")
    for a, b in (("in", "cm"), ("cm", "in"), ("in", "mm"), ("mm", "in")):
        t = f.turn(t, a, b)
    is_("a stored 460 after the units went round", (t, f.read(t, "in")), ("18 1/8", 460.0))
    t = "18.3"
    for a, b in (("in", "cm"), ("cm", "in")):
        t = f.turn(t, a, b)
    is_("a typed 18.3 in after the units went round", (t, round(f.read(t, "in"), 3)), ("18 1/4", round(18.3 * I, 3)))
    is_("... and the old text typed again is the stored length", f.read("18 1/8", "in"), 460.0)
    f.put(500.0, "in"), f.read("64.5 cm", "in")
    is_("25 3/8 typed over a 64.5 cm nobody kept", round(f.read("25 3/8", "in"), 3), 644.525)
    is_("an empty field", (f.put(None, "in"), f.read(" ", "in"), f.turn("", "in", "cm")), ("", None, ""))
    # the inches beside the steps' millimetres
    for t, want in (("Sew at 15 mm, press.", "Sew at 15 mm (5/8 in), press."), ("sew at 10 mm (the stitching)", "sew at 10 mm (3/8 in) (the stitching)"),
                    ("(20 mm wide, 110 mm long)", "(20 mm [3/4 in] wide, 110 mm [4 3/8 in] long)"), ("a 10-15 mm pleat", "a 10-15 mm (3/8-5/8 in) pleat"),
                    ("finished 105 x 25 mm", "finished 105 x 25 mm (4 1/8 x 1 in)"), ("zigzag (0.5 x 2.5 mm)", "zigzag (0.5 x 2.5 mm)"),
                    ("a 100 mm (4 in) square", "a 100 mm (4 in) square"), ("3 mm into it", "3 mm (1/8 in) into it"), ("H12 and 1 to 2 mm", "H12 and 1 to 2 mm (1/32 to 1/16 in)"),
                    ("up 5 mm and again 5 mm", "up 5 mm (3/16 in) and again 5 mm (3/16 in)"), ("no length 12", "no length 12"),
                    ("-5 to -15 mm", "-5 to -15 mm (-3/16 to -5/8 in)"), ("+10 / -10 mm", "+10 / -10 mm (+3/8 / -3/8 in)"), ("a 80/12 needle", "a 80/12 needle")):
        is_("in_inches", in_inches(t), want)
        is_("in_inches twice", in_inches(in_inches(t)), want)
        is_("bare_mm after", bare_mm(want), [])
    is_("bare_mm", bare_mm("Sew at 15 mm (5/8 in), trim to 6 mm"), ["6 mm"])
    off = max(abs(sum(float(a) / float(b) if b else float(a) for a, _, b in re.findall(r"(\d+)(/(\d+))?", near(x))) * I - x) for x in range(2, 400))
    if off > 1.61:
        bad.append("near() is up to %.2f mm off" % off)
    for b in bad:
        print("  [FAIL] " + b)
    print("  [%s] lengths typed with fractions, decimals, signs and units; shown and read back exactly through any change of units; "
          "inches beside the steps' mm (at most %.1f mm off)" % ("FAIL" if bad else "PASS", off))
    print("SELFTEST " + ("FAIL" if bad else "PASS"))
    return 1 if bad else 0


if __name__ == "__main__":
    if "--selftest" in sys.argv[1:]:
        sys.exit(selftest())
    print(__doc__)
