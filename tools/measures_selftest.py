#!/usr/bin/env python3
"""
measures_selftest.py - measurement files of other programs, written here in their manner, read by measures.py: Seamly and
Valentina (one person, a table of sizes, the older tags), FreeSewing, tables in many shapes; formulas against Python's own
arithmetic; what is written is read back; files that are damaged or do not say their unit.
"""
import json
import math
import os
import random
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import measures as M  # noqa: E402

ANNA = {"height": 1680.0, "chest": 920.0, "waist_body": 740.0, "seat": 985.0, "neck": 365.0, "shoulder": 395.0, "nape_waist": 412.0,
        "sleeve": 585.0, "bicep": 285.0, "wrist": 158.0, "inseam": 775.0, "bust": 920.0}


def put(folder, name, text, enc="utf-8"):
    p = os.path.join(folder, name)
    with open(p, "w", encoding=enc, newline="") as f:
        f.write(text)
    return p


def run():
    ok, n = True, 0

    def check(cond, what):
        nonlocal ok, n
        ok &= bool(cond)
        n += 1
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    def why(job, kind=M.MeasureError):
        try:
            job()
        except kind as ex:
            return str(ex)
        except Exception as ex:                                       # noqa: BLE001 - any other is a fault
            return "!! %s: %s" % (type(ex).__name__, ex)
        return ""
    # ---- formulas
    names = {"a": 3.0, "bust_circ": 92.0, "#x": -2.5, "Line_A'_B": 7.0, "@обхват": 11.0}
    val = lambda k: names[k]
    fixed = [("2+3*4", 14), ("(2+3)*4", 20), ("-2^2", -4), ("2^3^2", 512), ("10-4-3", 3), ("100/5/2", 10), ("bust_circ/4+1.5", 24.5), ("a>2?10:20", 10),
             ("a>2 && #x<0 ? 1 : 0", 1), ("a<2 || #x>0 ? 1 : 0", 0), ("a==3?1:0", 1), ("a>5?1:a>2?2:3", 2), ("max(0;a-5)", 0), ("min(4;2;9)", 2), ("sinD(30)", 0.5),
             ("sqrt(16)", 4), ("rint(2.5)", 3), ("180/3.14159265358979*atan(1)", 45), ("sign(#x)", -1), ("Line_A'_B*2", 14), ("@обхват-1", 10), ("1.5e2", 150),
             ("a=3?1:0", None), ("3+", None), ("(3", None), ("nobody", None), ("1/0", None), ("sqrt(-1)", None), ("(-8)^0.5", None), ("", None), ("2 3", None)]
    bad = []
    for t, want in fixed:
        try:
            got = M.formula(t, val)
        except (M.MeasureError, KeyError):
            got = None
        if (got is None) != (want is None) or want is not None and abs(got - want) > 1e-9:
            bad.append((t, got, want))
    check(not bad, "%d formulas, %d of them with no answer%s" % (len(fixed), sum(w is None for _t, w in fixed), ": %s" % bad if bad else ""))
    rnd, bad = random.Random(5), 0

    def expr(d):
        if d == 0 or rnd.random() < 0.2:
            return rnd.choice(["%.2f" % rnd.uniform(0.1, 20), "a", "bust_circ"])
        o = rnd.choice(["+", "-", "*", "/"])
        x, y = expr(d - 1), expr(d - 1)
        return "(%s)" % (x + o + y) if rnd.random() < 0.5 else x + o + y
    for _ in range(3000):
        t = expr(5)
        try:
            want = eval(t, {"__builtins__": {}}, names)               # noqa: S307 - text made three lines above
        except ZeroDivisionError:
            continue
        bad += abs(M.formula(t, val) - want) > 1e-9 * max(1, abs(want))
    check(not bad, "3000 random formulas come to what Python makes of them")

    with tempfile.TemporaryDirectory() as t:
        # ---- written and read back
        for ext, unit, k in ((".smis", "cm", 11), (".vit", "in", 11), (".vit", "mm", 11), (".csv", "cm", 11), (".csv", "in", 11)):
            p = os.path.join(t, "anna" + ext)
            M.write(p, ANNA, unit)
            got = M.person(M.read(p))[0]
            far = max(abs(got.get(q, 0) - v) for q, v in ANNA.items())
            check(far <= 0.11, "written as %s in %s and read back: %d measurements, %.2f mm off at most" % (ext, unit, len(got), far))
        p = os.path.join(t, "anna.json")
        M.write(p, ANNA)
        got = M.person(M.read(p))[0]
        check(got["bicep"] == 285.0 and got["shoulder"] == 395.0 and "nape_waist" not in got, "for FreeSewing, without the back length, which it measures from another point")
        # ---- Seamly and Valentina
        old = ('<?xml version="1.0"?><vit><version>0.2.0</version><unit>cm</unit><body-measurements><torso><waist_girth value="70"/><bust_girth value="88.5"/>'
               '<hip_girth value="0.0"/></torso><arm><upper_arm_girth value="27"/></arm></body-measurements></vit>')
        got, _taken, _left = M.person(M.read(put(t, "old.vit", old)))
        check(got == {"chest": 885.0, "waist_body": 700.0, "bicep": 270.0, "bust": 885.0}, "an old file, with a tag for each measurement; 0 is not measured")
        rule = ('<vit><unit>inch</unit><body-measurements><m name="waist_circ" value="30"/><m name="hip_circ" value="waist_circ*1.3"/><m name="@mine" value="hip_circ/4"/>'
                '<m name="neck_circ" value="@round"/><m name="@round" value="neck_circ"/><m name="shoulder_slope_neck_side_angle" value="21"/></body-measurements></vit>')
        q = M.read(put(t, "rule.smis", rule))
        check(abs(q.values["hip_circ"] - 990.6) < 1e-6 and abs(q.values["@mine"] - 247.65) < 1e-6 and q.values["shoulder_slope_neck_side_angle"] == 21
              and {w[0] for w in q.wrong} == {"neck_circ", "@round"}, "measurements worked out from others, an angle left in degrees, a circle of two refused")
        size = ('<vst><unit>%s</unit><size base="%s"/><height base="%s"/><body-measurements><m name="bust_circ" base="%s" size_increase="%s" height_increase="0"/>'
                '<m name="neck_back_to_waist_b" base="%s" size_increase="0" height_increase="%s"/></body-measurements></vst>')
        q = M.read(put(t, "s.vst", size % ("cm", 50, 176, 100, 4, 44, 1.5)), at={"size": 540.0, "height": 1820.0})
        q2 = M.read(put(t, "s.smms", size % ("mm", 500, 1760, 1000, 40, 440, 15)), at={"size": 540.0, "height": 1820.0})
        check(abs(q.values["bust_circ"] - 1080) < 1e-6 and abs(q.values["neck_back_to_waist_b"] - 455) < 1e-6 and q2.values == q.values, "a table of sizes in cm and in mm: two sizes up, one height up")
        new = ('<vst><version>0.5.1</version><unit>cm</unit><dimensions><dimension type="x" base="170" min="150" max="190" step="6"/><dimension type="y" base="92" min="80" max="120" step="4"/>'
               '</dimensions><body-measurements><m name="bust_circ" base="92" shiftA="0" shiftB="4"/><m name="height" base="170" shiftA="6" shiftB="0"/></body-measurements></vst>')
        q = M.read(put(t, "n.vst", new), at={"height": 1760.0, "size": 960.0})
        check(abs(q.values["bust_circ"] - 960) < 1e-6 and abs(q.values["height"] - 1760) < 1e-6, "a table of a newer Valentina, with dimensions and steps")
        # ---- tables
        tables = [
            ("a semicolon and a comma in the numbers", "Maß;cm\nChest;92,0\nWaist;74,0\nHips;98,5\n", {}, 985.0, "seat"),
            ("a unit in the heading", "measurement,value (cm)\nchest,92\nwaist,74\nhips,98.5\n", {}, 985.0, "seat"),
            ("a unit beside each", "Chest\t36 1/4\"\nWaist\t740 mm\nHeight\t5'6\"\n", {}, 1676.4, "height"),
            ("a unit column", "name,value,unit\nChest,92,cm\nWaist,740,mm\n", {}, 740.0, "waist_body"),
            ("no unit, but only cm make a person of it", "Chest,92\nWaist,74\nHips,98.5\nHeight,168\n", {}, 985.0, "seat"),
            ("a column for each size", "Size,38,40,42\nChest,88,92,96\nWaist,70,74,78\nHips,94,98,102\n", {"column": "42"}, 1020.0, "seat"),
            ("a line for each person", "name,chest,waist,hips\nEva,88,70,94\nIda,92,74,98\n", {"column": "Ida"}, 980.0, "seat"),
            ("a mark at its start, as Excel writes it", "\ufeffChest,92\nWaist,74\nHips,98.5\n", {}, 985.0, "seat"),
            ("quotes and commas in a name", '"Chest, full",0\n"Waist (natural)","74.5"\nHips,98\nBust,91\n', {"unit": "cm"}, 745.0, "waist_body"),
        ]
        bad = []
        for what, text, kw, want, key in tables:
            try:
                got = M.person(M.read(put(t, "t.csv", text), **kw))[0].get(key)
            except M.MeasureError as ex:
                got = ex
            if not isinstance(got, float) or abs(got - want) > 0.11:
                bad.append("%s: %s, not %s" % (what, got, want))
        check(not bad, "%d shapes of a table%s" % (len(tables), ": " + "; ".join(bad) if bad else ""))
        p = put(t, "cp.csv", "Größe;Wert\nChest;92\nWaist;74\nHips;98\n", "cp1252")
        check(M.person(M.read(p))[0]["chest"] == 920, "letters written the Windows way")
        q = M.read(put(t, "x.csv", "Chest,92\nWaist,74\nHips,98\nThing round the middle,81\n"))
        got, _taken, left = M.person(q)
        q.place = {"Thing round the middle": "pant_waist", "Hips": None}
        again = M.person(q)[0]
        check(left == ["Thing round the middle"] and "pant_waist" not in got and again["pant_waist"] == 810 and "seat" not in again,
              "a name that is not on the list is left out and said; by hand it gets its place, and another is taken from its")
        # ---- FreeSewing
        fs = {"measurements": {"chest": 920, "waist": 740, "seat": 985, "biceps": 285, "shoulderSlope": 13, "hpsToWaistBack": 440, "hips": 860}, "imperial": False}
        got, taken, _left = M.person(M.read(put(t, "fs.json", json.dumps(fs))))
        check(got["bicep"] == 285 and got["seat"] == 985 and got["pant_waist"] == 860 and "about 2 cm less" in dict((k, near) for k, _n, _v, near in taken)["nape_waist"],
              "a FreeSewing set; its back length comes with a word of warning")
        # ---- what cannot be read
        cases = [
            ("no unit, and too little to judge by", lambda: M.read(put(t, "u.csv", "Neck,38\n")), "cm, mm or inches"),
            ("an empty table", lambda: M.read(put(t, "e.csv", "\n\n")), "empty"),
            ("one column", lambda: M.read(put(t, "o.csv", "Chest\nWaist\n")), "one column"),
            ("words for numbers", lambda: M.read(put(t, "w.csv", "Chest,big\nWaist,small\n")), "no column of numbers"),
            ("a pattern, not measurements", lambda: M.read(put(t, "p.smis", "<pattern/>")), "not a measurement file"),
            ("abbreviations that grow", lambda: M.read(put(t, "b.vit", '<!DOCTYPE v [<!ENTITY a "b">]><vit/>')), "abbreviations"),
            ("a list, not a set", lambda: M.read(put(t, "l.json", "[1,2]")), "no measurements"),
            ("lists in lists without end", lambda: M.read(put(t, "d.json", "[" * 100000)), "cannot be read"),
            ("another kind of file", lambda: M.read(put(t, "x.docx", "x")), "not read"),
        ]
        bad = ["%s (%s)" % (what, got) for what, job, words in cases for got in [why(job)] if words not in got]
        check(not bad, "%d files that cannot be read, each with its reason%s" % (len(cases), ": " + "; ".join(bad) if bad else ""))
        q = M.read(put(t, "doll.smis", '<vit><unit>cm</unit><body-measurements><m name="bust_circ" value="34"/><m name="waist_circ" value="23"/></body-measurements></vit>'))
        check(M.person(q)[0] == {} and len(q.values) == 2, "a doll's measurements are read, and none is taken for a person's")
        check(not math.isnan(sum(M.seamly_values(ANNA).values())), "a person under Seamly's names")
    print("MEASUREMENT FILES %s (%d checks)" % ("PASS" if ok else "FAIL", n))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
