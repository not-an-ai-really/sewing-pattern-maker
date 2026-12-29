#!/usr/bin/env python3
"""
seamly_selftest.py - patterns in the manner of Seamly2D and Valentina, written here step by step, drafted by seamly.py.

Every drawing tool is used once in a place where its answer can be worked out by hand; that answer stands beside it. A skirt
is drafted from a measurement file, from a table of sizes and from a person of this app, and its pieces have to be as wide,
as long and as curved as its formulas say. Files that are damaged or cannot be drafted have to say why.
"""
import math
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import measures  # noqa: E402
import pattern_io  # noqa: E402
import seamly  # noqa: E402

HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n<pattern>\n<!--Pattern created with Seamly2D-->\n<version>%s</version>\n<unit>%s</unit>\n' \
       '<measurements>%s</measurements>\n%s'


def pattern(calc, model="", pieces="", unit="cm", wants="", own="", version="0.6.8", more="", word=("draftBlock", "pieces")):
    return HEAD % (version, unit, wants, "<variables>%s</variables>" % own if own else "") + (
        '<%s name="Block"><calculation>%s</calculation><modeling>%s</modeling><%s>%s</%s></%s>%s</pattern>' % (
            word[0], calc, model, word[1], pieces, word[1], word[0], more))


def put(folder, name, text):
    p = os.path.join(folder, name)
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return p


def drafted(folder, calc, values=None, own="", unit="cm"):
    """The objects of a draft: name -> point (mm), and the draft itself."""
    P = seamly.Pattern(put(folder, "t.sm2d", pattern(calc, own=own, unit=unit)))
    d = seamly._Draft(P, values or {}, "")
    try:
        d.run(True)
    except seamly.NeedsMeasures:
        pass
    return d


def at(d, name):
    o = d.objs[d.names[name]]
    return None if isinstance(o, Exception) else o


def bez(p, n=20001):
    t = np.linspace(0, 1, n)[:, None]
    q = [np.asarray(v, float) for v in p]
    return (1 - t) ** 3 * q[0] + 3 * (1 - t) ** 2 * t * q[1] + 3 * (1 - t) * t * t * q[2] + t ** 3 * q[3]


def long(P):
    return float(np.hypot(*np.diff(P, axis=0).T).sum())


BASE = ('<point type="single" name="O" id="1" x="0" y="0"/><point type="single" name="X" id="2" x="10" y="0"/>'
        '<point type="single" name="Y" id="3" x="0" y="10"/><point type="single" name="Z" id="4" x="10" y="10"/>'
        '<point type="single" name="M" id="5" x="5" y="3"/>')

#          name, the step, where its point is (cm, y down)
r2 = math.sqrt(2)
TOOLS = [
    ("endLine", '<point type="endLine" name="A" id="10" basePoint="1" angle="90" length="4"/>', (0, -4)),
    ("alongLine", '<point type="alongLine" name="A" id="10" firstPoint="1" secondPoint="4" length="CurrentLength/4"/>', (2.5, 2.5)),
    ("alongLine, backwards", '<point type="alongLine" name="A" id="10" firstPoint="1" secondPoint="2" length="-3"/>', (-3, 0)),
    ("normal", '<point type="normal" name="A" id="10" firstPoint="1" secondPoint="2" angle="0" length="3"/>', (0, -3)),
    ("normal, turned", '<point type="normal" name="A" id="10" firstPoint="1" secondPoint="2" angle="90" length="3"/>', (-3, 0)),
    ("bisector", '<point type="bisector" name="A" id="10" firstPoint="2" secondPoint="1" thirdPoint="3" length="%s"/>' % (2 * r2), (2, 2)),
    ("bisector over 0 degrees", '<point type="bisector" name="A" id="10" firstPoint="3" secondPoint="1" thirdPoint="2" length="%s"/>' % (2 * r2), (2, 2)),
    ("shoulder", '<point type="shoulder" name="A" id="10" p1Line="1" p2Line="2" pShoulder="3" length="26"/>', (24, 0)),
    ("pointOfContact, one on the line", '<point type="pointOfContact" name="A" id="10" center="1" radius="6" firstPoint="1" secondPoint="2"/>', (6, 0)),
    ("pointOfContact, two on it", '<point type="pointOfContact" name="A" id="10" center="5" radius="5" firstPoint="2" secondPoint="1"/>', (9, 0)),
    ("lineIntersect", '<point type="lineIntersect" name="A" id="10" p1Line1="1" p2Line1="4" p1Line2="2" p2Line2="3"/>', (5, 5)),
    ("intersectXY", '<point type="intersectXY" name="A" id="10" firstPoint="5" secondPoint="3"/>', (5, 10)),
    ("pointOfIntersection (older)", '<point type="pointOfIntersection" name="A" id="10" firstPoint="5" secondPoint="3"/>', (5, 10)),
    ("height", '<point type="height" name="A" id="10" basePoint="2" p1Line="1" p2Line="4"/>', (5, 5)),
    ("triangle", '<point type="triangle" name="A" id="10" axisP1="5" axisP2="6" firstPoint="1" secondPoint="2"/>', (5, 5)),
    ("lineIntersectAxis", '<point type="lineIntersectAxis" name="A" id="10" basePoint="5" angle="270" p1Line="3" p2Line="4"/>', (5, 10)),
    ("circles, the first", '<point type="pointOfIntersectionCircles" name="A" id="10" c1Center="1" c2Center="2" c1Radius="%s" c2Radius="%s" crossPoint="1"/>' % (5 * r2, 5 * r2), (5, 5)),
    ("circles, the second", '<point type="pointOfIntersectionCircles" name="A" id="10" c1Center="1" c2Center="2" c1Radius="%s" c2Radius="%s" crossPoint="2"/>' % (5 * r2, 5 * r2), (5, -5)),
    ("circle and tangent", '<point type="pointFromCircleAndTangent" name="A" id="10" cCenter="1" cRadius="6" tangent="2" crossPoint="1"/>', (3.6, -4.8)),
    ("arc and tangent", '<arc type="simple" id="9" center="1" radius="6" angle1="0" angle2="90"/>'
                        '<point type="pointFromArcAndTangent" name="A" id="10" arc="9" tangent="2" crossPoint="2"/>', (3.6, -4.8)),
    ("arcs", '<arc type="simple" id="8" center="1" radius="%s" angle1="0" angle2="90"/><arc type="simple" id="9" center="2" radius="%s" angle1="90" angle2="180"/>'
             '<point type="pointOfIntersectionArcs" name="A" id="10" firstArc="8" secondArc="9" crossPoint="1"/>' % (5 * r2, 5 * r2), (5, -5)),
    ("cutArc", '<arc type="simple" id="9" center="1" radius="6" angle1="0" angle2="180"/>'
               '<point type="cutArc" name="A" id="10" arc="9" length="Arc_O/2"/>', (0, -6)),
    ("arcWithLength, against its way", '<arc type="arcWithLength" id="9" center="1" radius="6" angle1="90" length="%s"/>'
                                       '<point type="cutArc" name="A" id="10" arc="9" length="CurrentLength"/>' % (-3 * math.pi), (6, 0)),
    ("ellipse", '<elArc type="simple" id="9" center="1" radius1="8" radius2="4" angle1="0" angle2="180" rotationAngle="0"/>'
                '<point type="curveIntersectAxis" name="A" id="10" curve="9" basePoint="1" angle="90"/>', (0, -4)),
    ("ellipse, turned", '<elArc type="simple" id="9" center="1" radius1="8" radius2="4" angle1="0" angle2="360" rotationAngle="90"/>'
                        '<point type="curveIntersectAxis" name="A" id="10" curve="9" basePoint="1" angle="90"/>', (0, -8)),
    ("curveIntersectAxis, forwards first", '<arc type="simple" id="9" center="1" radius="6" angle1="0" angle2="360"/>'
                                           '<point type="curveIntersectAxis" name="A" id="10" curve="9" basePoint="5" angle="270"/>', (5, math.sqrt(11))),
    ("curveIntersectAxis, backwards when it must", '<arc type="simple" id="9" center="1" radius="6" angle1="0" angle2="180"/>'
                                                   '<point type="curveIntersectAxis" name="A" id="10" curve="9" basePoint="5" angle="270"/>', (5, -math.sqrt(11))),
    ("rotation", '<operation type="rotation" id="9" center="1" angle="90" suffix="r"><source><item idObject="2"/></source><destination><item idObject="10"/></destination></operation>'
                 '<point type="alongLine" name="A" id="11" firstPoint="10" secondPoint="1" length="0"/>', (0, -10)),
    ("moving", '<operation type="moving" id="9" angle="0" length="3" suffix="m"><source><item idObject="4"/></source><destination><item idObject="10"/></destination></operation>'
               '<point type="alongLine" name="A" id="11" firstPoint="10" secondPoint="1" length="0"/>', (13, 10)),
    ("moving and turning", '<operation type="moving" id="9" center="1" angle="0" length="3" rotationAngle="90" suffix="m"><source><item idObject="2"/></source>'
                           '<destination><item idObject="10"/></destination></operation>'
                           '<point type="alongLine" name="A" id="11" firstPoint="10" secondPoint="1" length="0"/>', (3, -10)),
    ("flippingByLine", '<operation type="flippingByLine" id="9" p1Line="1" p2Line="4" suffix="f"><source><item idObject="5"/></source><destination><item idObject="10"/></destination></operation>'
                       '<point type="alongLine" name="A" id="11" firstPoint="10" secondPoint="1" length="0"/>', (3, 5)),
    ("flippingByAxis", '<operation type="flippingByAxis" id="9" center="2" axisType="1" suffix="f"><source><item idObject="5"/></source><destination><item idObject="10"/></destination></operation>'
                       '<point type="alongLine" name="A" id="11" firstPoint="10" secondPoint="1" length="0"/>', (15, 3)),
]


def skirt(version, words):
    """Half a flared front skirt on the fold, curved at waist and hem, in the words of an old file or a new one."""
    old = words == "old"
    line = 'typeLine="hair" lineColor="black"' if old else 'lineType="solidLine" lineColor="black"'
    calc = ('<point type="single" name="A" id="1" x="1" y="2"/>'
            '<point type="endLine" name="B" id="2" basePoint="1" angle="270" length="#Long" %s/>'
            '<point type="endLine" name="C" id="3" basePoint="1" angle="0" length="waist_circ/4+#Ease" %s/>'
            '<point type="endLine" name="C1" id="4" basePoint="3" angle="90" length="1.5" %s/>'
            '<point type="endLine" name="D" id="5" basePoint="2" angle="0" length="hip_circ/4+#Ease+6" %s/>'
            '<point type="endLine" name="D1" id="6" basePoint="5" angle="90" length="2" %s/>'
            '<spline type="simpleInteractive" id="7" point1="1" point4="4" angle1="0" angle2="200" length1="Line_A_C/3" length2="Line_A_C/3"/>'
            '<spline type="simpleInteractive" id="8" point1="2" point4="6" angle1="0" angle2="196" length1="Line_B_D/3" length2="Line_B_D/3"/>'
            '<point type="alongLine" name="N" id="9" firstPoint="4" secondPoint="6" length="CurrentLength*0.3" %s/>' % ((line,) * 6))
    model = "".join('<point type="modeling" id="%d" idObject="%d" inUse="true"/>' % q for q in ((21, 2), (22, 1), (24, 4), (25, 9), (26, 6))) + \
        '<spline type="modelingSpline" id="23" idObject="7"/><spline type="modelingSpline" id="27" idObject="8"/>'
    node = lambda i, kind, more="": '<node idObject="%d" type="%s" %s/>' % (i, kind, 'nodeType="Contour" mx="0" my="0" ' + more if old else more)
    nodes = (node(21, "NodePoint", 'after="0" foldLine="begin"' if not old else "") + node(22, "NodePoint", 'before="0" foldLine="end"' if not old else "")
             + node(23, "NodeSpline", 'reverse="0"') + node(24, "NodePoint")
             + node(25, "NodePoint", 'notch="true"' if not old else "") + node(26, "NodePoint", 'after="3"' if not old else "") + node(27, "NodeSpline", 'reverse="1"'))
    if old:
        piece = '<detail name="Front" id="40" closed="1" supplement="1" width="1" mx="30" my="0">%s</detail>' % nodes
        return pattern(calc, model, piece, wants="anna.smis", own="", version=version, more="", word=("draw", "details")).replace(
            "</measurements>\n", '</measurements>\n<increments><increment name="#Long" formula="60"/><increment name="#Ease" formula="hip_circ/100"/></increments>')
    piece = ('<piece name="Front" id="40" seamAllowance="true" width="1" mx="30" my="0"><data letter="F" onFold="true" quantity="1"/>'
             '<grainline visible="true" length="20" rotation="90" mx="5" my="50"/><nodes>%s</nodes></piece>' % nodes)
    return pattern(calc, model, piece, wants="anna.smis", version=version,
                   own='<variable name="#Long" formula="60"/><variable name="#Ease" formula="hip_circ/100"/>')


SMIS = ('<?xml version="1.0"?><vit><version>0.3.3</version><unit>cm</unit><personal><family-name>Not told</family-name></personal><body-measurements>'
        '<m name="waist_circ" value="72"/><m name="hip_circ" value="waist_circ+28"/></body-measurements></vit>')
SMMS = ('<?xml version="1.0"?><vst><version>0.4.4</version><unit>cm</unit><size base="44"/><height base="170"/><body-measurements>'
        '<m name="waist_circ" base="72" size_increase="4" height_increase="0"/><m name="hip_circ" base="100" size_increase="4" height_increase="0"/>'
        '</body-measurements></vst>')


def run():
    ok, n = True, 0

    def check(cond, what):
        nonlocal ok, n
        ok &= bool(cond)
        n += 1
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))
    with tempfile.TemporaryDirectory() as t:
        # ---- the tools one by one
        bad = []
        for what, step, want in TOOLS:
            extra = '<point type="single" name="Q" id="6" x="5" y="9"/>'
            d = drafted(t, BASE + extra + step)
            p = at(d, "A")
            if p is None or np.hypot(*(p / 10 - want)) > 1e-4:
                bad.append("%s: %s, not %s" % (what, None if p is None else (p / 10).round(3).tolist(), want))
        check(not bad, "%d ways of finding a point, each where it is worked out to be by hand%s" % (len(TOOLS), ": " + "; ".join(bad) if bad else ""))
        d = drafted(t, BASE + '<point type="endLine" name="A" id="10" basePoint="1" angle="0" length="4"/>', unit="inch")
        check(abs(at(d, "A")[0] - 101.6) < 1e-6, "a pattern in inches")
        d = drafted(t, BASE + '<point type="trueDarts" id="20" name1="E" name2="F" point1="21" point2="22" baseLineP1="1" baseLineP2="2" dartP1="11" dartP2="12" dartP3="13"/>'.join(
            ('<point type="single" name="D1" id="11" x="4" y="0"/><point type="single" name="D2" id="12" x="5" y="6"/><point type="single" name="D3" id="13" x="6" y="0"/>', "")))
        e, f, tip = at(d, "E"), at(d, "F"), np.array([50.0, 60.0])
        turn = math.atan2(1, 6) * 2                                       # the dart closed: F comes to lie on E, and X on one line with O and E
        c, s = math.cos(-turn), math.sin(-turn)
        R = np.array([[c, -s], [s, c]])
        fold = lambda p: tip + R @ (p - tip)
        x1 = fold(np.array([100.0, 0.0]))
        line = abs(x1[0] * e[1] - x1[1] * e[0]) / np.hypot(*x1)
        check(np.hypot(*(fold(f) - e)) < 1e-6 and line < 1e-6 and abs(np.hypot(*(e - tip)) - np.hypot(*(f - tip))) < 1e-6,
              "a dart trued: its legs are equal, and closed it leaves a straight edge")
        # ---- curves
        q = [(0, 0), (30, 0), (100, 60), (100, 100)]
        d = drafted(t, BASE + '<spline type="simpleInteractive" id="8" point1="1" point4="4" angle1="0" angle2="90" length1="3" length2="4"/>'
                    '<point type="cutSpline" name="K" id="9" spline="8" length="Spl_O_Z*0.4"/>'
                    '<point type="endLine" name="L" id="12" basePoint="1" angle="0" length="Spl_O_K+Spl_K_Z"/>'
                    '<point type="endLine" name="L2" id="13" basePoint="1" angle="Angle2Spl_O_Z" length="C1LengthSpl_O_Z"/>')
        P = bez(q)
        L = long(P)
        run_ = np.concatenate([[0], np.cumsum(np.hypot(*np.diff(P, axis=0).T))])
        there = P[int(np.searchsorted(run_, 0.4 * L))]
        check(np.hypot(*(at(d, "K") - there)) < 0.02 and abs(at(d, "L")[0] - L) < 0.01 and abs(at(d, "L2")[1] + 30) < 1e-6,
              "a curve: its length, a point along it, its two parts, angles and handles by name (%.3f and %.3f mm)" % (at(d, "L")[0], L))
        # the older way of writing the same: a quarter circle has factors of 1
        d = drafted(t, BASE + '<spline type="simple" id="8" point1="2" point4="3" angle1="270" angle2="0" kAsm1="1" kAsm2="1" kCurve="1"/>'
                    '<spline type="path" id="9" kCurve="1"><pathPoint kAsm1="1" kAsm2="1" pSpline="2" angle="270"/><pathPoint kAsm1="1" kAsm2="1" pSpline="3" angle="180"/></spline>'
                    '<point type="endLine" name="L" id="12" basePoint="1" angle="0" length="Spl_X_Y"/><point type="endLine" name="L2" id="13" basePoint="1" angle="0" length="SplPath_X_Y"/>'
                    '<point type="endLine" name="L3" id="14" basePoint="1" angle="0" length="SplPath_X_Y_Seg_1"/>')
        want = 100 * math.pi / 2
        got = [at(d, k)[0] for k in ("L", "L2", "L3")]
        check(max(abs(g - want) for g in got) < 0.05, "curves of old files, by factors: a quarter circle of 100 mm is %.2f mm long (%s)" % (want, ", ".join("%.2f" % g for g in got)))
        d = drafted(t, BASE + '<spline type="simpleInteractive" id="8" point1="1" point4="2" angle1="60" angle2="120" length1="2" length2="2" lengthMode="3" length="13"/>'
                    '<point type="endLine" name="L" id="12" basePoint="1" angle="0" length="Spl_O_X"/>'
                    '<spline type="simpleInteractive" id="9" point1="2" point4="3" angle1="270" angle2="0" length1="1" length2="1" autoSmooth="true"/>'
                    '<point type="endLine" name="L2" id="13" basePoint="1" angle="0" length="Spl_X_Y"/>')
        check(abs(at(d, "L")[0] - 130) < 0.01 and abs(at(d, "L2")[0] - want) < 0.1, "a curve of a given length, and one made smooth")
        d = drafted(t, BASE + '<spline type="simpleInteractive" id="8" point1="1" point4="4" angle1="0" angle2="90" length1="3" length2="4"/>'
                    '<operation type="rotation" id="9" center="1" angle="90" suffix="a1"><source><item idObject="8"/><item idObject="4"/></source><destination><item idObject="10"/><item idObject="11"/></destination></operation>'
                    '<point type="endLine" name="L" id="12" basePoint="1" angle="0" length="Spl_O_Za1"/><point type="endLine" name="L2" id="13" basePoint="1" angle="AngleLine_O_Za1" length="1"/>')
        check(abs(at(d, "L")[0] - L) < 0.01 and abs(at(d, "L2")[1] + at(d, "L2")[0]) < 1e-6 and at(d, "L2")[1] < 0, "a turned curve goes by its name and the suffix")
        # ---- the names of a second block hide those of the first only from there on
        a = pattern(BASE + '<point type="endLine" name="A" id="10" basePoint="1" angle="0" length="Line_O_X"/>')
        a = a.replace("</pattern>", '<draftBlock name="Second"><calculation><point type="single" name="O" id="50" x="0" y="0"/><point type="single" name="X" id="51" x="7" y="0"/>'
                      '<point type="endLine" name="A2" id="52" basePoint="50" angle="0" length="Line_O_X"/></calculation></draftBlock></pattern>')
        P = seamly.Pattern(put(t, "two.val", a))
        d = seamly._Draft(P, {}, "")
        d.run(True)
        check(abs(at(d, "A")[0] - 100) < 1e-6 and abs(at(d, "A2")[0] - 70) < 1e-6, "two blocks that use the same names for their points")

        # ---- a skirt, from measurements
        put(t, "anna.smis", SMIS)
        put(t, "sizes.smms", SMMS)
        for version, words in (("0.2.4", "old"), ("0.6.8", "new")):
            p = put(t, "skirt_%s.sm2d" % words, skirt(version, words))
            R = pattern_io.build(pattern_io.read(p))
            d = R.pieces[0]
            S = np.asarray(d["seam"], float)
            w, h = np.ptp(S, axis=0)
            hem = (100 / 4 + 1 + 6) * 10
            v = lambda a, k: np.array([math.cos(math.radians(a)), -math.sin(math.radians(a))]) * k
            top = bez([(0, 0), v(0, 190 / 3), np.array([190, -15]) + v(200, 190 / 3), (190, -15)])
            low = bez([(0, 600), np.array([0, 600]) + v(0, hem / 3), np.array([hem, 580]) + v(196, hem / 3), (hem, 580)])
            deep = low[:, 1].max() - top[:, 1].min()
            curves = [s for s in d["path"]["segments"] if s["kind"] == "cubic"]
            check(len(R.pieces) == 1 and not R.refused and abs(w - hem) < 0.1 and abs(h - deep) < 0.1 and len(curves) == 2,
                  "a skirt from %s words, with the measurement file it names: %.1f x %.1f mm, its two curves still curves" % (words, w, h))
            if words == "new":
                pc = __import__("pattern_doc").piece_from_doc(d)
                C = np.asarray(pc.cutline, float)
                side, low = np.asarray(d["notches"][0]["at"]), S[:, 1].max()
                check(d["fold"] and d["cuts"] == [{"fabric": "self", "count": 1, "how": "fold"}] and len(d["notches"]) == 1
                      and abs(C[:, 0].min() - S[:, 0].min()) < 0.05 and abs(C[:, 1].max() - low - 30) < 0.3
                      and abs(abs(d["grain"]["b"][1] - d["grain"]["a"][1]) - 200) < 0.1 and abs(d["grain"]["b"][0] - d["grain"]["a"][0]) < 1e-6 and side[0] > 150,
                      "its fold without allowance, 3 cm at the hem, the notch, the grain line, one cut on the fold")
        D = pattern_io.read(p, source=os.path.join(t, "sizes.smms"), at={"size": 480.0})
        w = np.ptp(np.asarray(pattern_io.build(D).pieces[0]["seam"], float), axis=0)[0]
        check(abs(w - ((108 / 4) + 1.08 + 6) * 10) < 0.1, "the same from a table of sizes, two sizes up: %.1f mm wide" % w)
        me = {"waist_body": 800.0, "seat": 1040.0, "_size": "Someone"}
        w = np.ptp(np.asarray(pattern_io.build(pattern_io.read(p, source=me)).pieces[0]["seam"], float), axis=0)[0]
        check(abs(w - ((104 / 4) + 1.04 + 6) * 10) < 0.1, "and from a person of this app: %.1f mm wide" % w)
        R = pattern_io.build(D, allowance=20.0)
        check(all(abs(v - 20) < 1e-6 or v == 0 for v in R.pieces[0]["sa"]) and 0.0 in R.pieces[0]["sa"], "an allowance typed for the whole pattern goes before its own, but not on the fold")
        os.remove(os.path.join(t, "anna.smis"))
        P = seamly.Pattern(p)
        try:
            P.draw({"hip_circ": 1000.0})
            ex = None
        except seamly.NeedsMeasures as e_:
            ex = e_
        check(sorted(P.needs) == ["hip_circ", "waist_circ"] and ex is not None and ex.names == ["waist_circ"] and "anna.smis" in str(ex),
              "without its measurements it says which are missing (%s)" % ex)
        D = pattern_io.read(p, more={"waist_circ": 720.0, "hip_circ": 1000.0})
        check(len(pattern_io.build(D).pieces) == 1, "and takes them typed by hand")

        # ---- outlines that are not simple
        pts = lambda q: "".join('<point type="single" name="P%d" id="%d" x="%s" y="%s"/>' % (i, i + 1, x, y) for i, (x, y) in enumerate(q))
        mods = lambda k: "".join('<point type="modeling" id="%d" idObject="%d"/>' % (100 + i, i + 1) for i in range(k))
        node = lambda ids: "".join('<node idObject="%d" type="NodePoint"/>' % (100 + i) for i in ids)
        # a dart inside the piece, reached along a line from the hem and back
        q = [(0, 0), (20, 0), (20, 40), (10, 40), (10, 30), (8, 20), (10, 10), (12, 20), (0, 40)]
        f = pattern(pts(q), mods(9), '<piece name="Panel" id="90" seamAllowance="1" width="1"><nodes>%s</nodes></piece>' % node([0, 1, 2, 3, 4, 5, 6, 7, 4, 3, 8]))
        R = pattern_io.build(pattern_io.read(put(t, "dart.sm2d", f)))
        d = R.pieces[0] if R.pieces else {"seam": [[0, 0]], "lines": []}
        check(len(R.pieces) == 1 and abs(np.ptp(np.asarray(d["seam"]), axis=0) - [200, 400]).max() < 1e-6 and len(d["lines"]) == 1 and len(d["lines"][0]["points"]) == 5
              and any("there and back" in w for w in R.notes), "a dart inside a piece, reached by a line there and back, becomes a mark, and that is said")
        q = [(0, 0), (20, 0), (0, 30), (20, 30)]
        f = pattern(pts(q), mods(4), '<piece name="Bow" id="90" seamAllowance="1" width="1"><nodes>%s</nodes></piece>' % node([0, 1, 2, 3]))
        R = pattern_io.build(pattern_io.read(put(t, "bow.sm2d", f)))
        check(not R.pieces and "crosses itself" in R.refused[0][1], "an outline that crosses itself is refused")
        # the edge follows a longer curve only between the points of the outline
        f = pattern(BASE + '<arc type="simple" id="8" center="1" radius="10" angle1="0" angle2="180"/><point type="curveIntersectAxis" name="K" id="9" curve="8" basePoint="1" angle="45"/>',
                    '<point type="modeling" id="100" idObject="1"/><point type="modeling" id="101" idObject="2"/><arc type="modeling" id="102" idObject="8"/><point type="modeling" id="103" idObject="9"/>',
                    '<piece name="Cake" id="90" seamAllowance="0"><nodes><node idObject="100" type="NodePoint"/><node idObject="101" type="NodePoint"/>'
                    '<node idObject="102" type="NodeArc" reverse="0"/><node idObject="103" type="NodePoint"/></nodes></piece>')
        R = pattern_io.build(pattern_io.read(put(t, "cake.sm2d", f)))
        from drafting import signed_area
        A = abs(signed_area(np.asarray(R.pieces[0]["seam"], float))) if R.pieces else 0
        check(abs(A - math.pi * 100 ** 2 / 8) < 3.0, "an edge along part of a curve: an eighth of a circle, %.0f mm2 (%.0f)" % (A, math.pi * 1250))

        # ---- what cannot be drafted says why
        def says(text, *words, name="bad.sm2d"):
            try:
                R_ = pattern_io.build(pattern_io.read(put(t, name, text)))
                told = " ".join(w for _n, w, _p in R_.refused)
            except pattern_io.FormatError as ex_:
                told = str(ex_)
            except Exception as ex_:                              # noqa: BLE001 - anything else is a fault here
                return "%s: %s" % (type(ex_).__name__, ex_)
            return "" if all(w in told for w in words) else told or "nothing"
        one = '<piece name="One" id="90"><nodes>%s</nodes></piece>'
        tri = BASE + '<point type="%s" name="A" id="10" %s/>'
        mod = mods(5) + '<point type="modeling" id="110" idObject="10"/>'
        ends = one % (node([0, 1]) + '<node idObject="110" type="NodePoint"/>')
        cases = [
            ("lines that do not meet", pattern(tri % ("lineIntersect", 'p1Line1="1" p2Line1="2" p1Line2="3" p2Line2="4"'), mod, ends), ("step A", "parallel")),
            ("a formula that breaks off", pattern(tri % ("endLine", 'basePoint="1" angle="0" length="3+"'), mod, ends), ("step A", "too early")),
            ("a value worked out from itself", pattern(tri % ("endLine", 'basePoint="1" angle="0" length="#a"'), mod, ends, own='<variable name="#a" formula="#b"/><variable name="#b" formula="#a"/>'), ("from itself",)),
            ("division by nothing", pattern(tri % ("endLine", 'basePoint="1" angle="0" length="1/(2-2)"'), mod, ends), ("no value",)),
            ("a tool nobody knows", pattern(tri % ("folding", ""), mod, ends), ("not known",)),
            ("a draft without pieces", pattern(BASE), ("without pieces",)),
            ("another kind of file", "<svg/>", ("not a Seamly",)),
            ("a damaged file", "<pattern><draw>", ("damaged",)),
            ("abbreviations that grow", '<!DOCTYPE x [<!ENTITY a "b">]><pattern/>', ("abbreviations",)),
            ("a hundred brackets", pattern(tri % ("endLine", 'basePoint="1" angle="0" length="%s1%s"' % ("(" * 5000, ")" * 5000)), mod, ends), ("too deep",)),
            ("a piece joined of two", pattern(BASE, mods(3), one % (node([0, 1]) + '<node idObject="777" type="NodePoint"/>')).replace("</modeling>", '<tools type="unionDetails" id="7"/></modeling>'), ("joined",)),
        ]
        wrong = ["%s (%s)" % (what, got) for what, text, words in cases for got in [says(text, *words)] if got]
        check(not wrong, "%d kinds of file that cannot be drafted, each with its reason%s" % (len(cases), ": " + "; ".join(wrong) if wrong else ""))
    print("SEAMLY PATTERNS %s (%d checks)" % ("PASS" if ok else "FAIL", n))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(run())
