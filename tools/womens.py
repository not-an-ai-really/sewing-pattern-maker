#!/usr/bin/env python3
"""
womens.py — women's garments, drafted on the shared body block (drafting.body_block) with a
BUST DART added to the front and an hourglass side seam (bust -> waist -> hip).

  skirt          pull-on A-line skirt: elastic casing, in-seam pockets, front = back
  blouse         shell blouse: bust darts, round neck with facings, back keyhole + loop,
                 short set-in sleeves, pull-on (no zip, no buttonholes)
  dress          shift dress: bust darts, shaped side seams, CB invisible zip, neck
                 facings, short sleeves, knee length
  womens_pants   pull-on pants: elastic + drawstring casing, straight leg

Extra measurements these use (all optional, mm; sensible defaults from the others):
  bust           fullest part of the bust (falls back to "chest")
  high_bust      under the arms, above the bust: bust - high_bust sets the bust dart size
  apex_depth     high shoulder point (by the neck) straight down to the bust point
  apex_span      bust point to bust point
  waist_hip      natural waist down to the fullest hip ("seat"), default 12.3% of height (200 mm at 1630)
  skirt_length   waist to hem for the skirt, default 37% of height
  dress_length   back neck to hem for the dress, default 56% of height
Every builder registers itself in garments.BUILDERS.
"""
import math

import numpy as np

from drafting import (curved_end, elastic_words, P, unit, cubic, catmull, plen, split_at_y, rect, Outline, Piece, Garment,
                      GARMENT_BLOCK, body_block, armhole_notch, sleeve_base, one_piece_sleeve,
                      MM_PER_IN, block, sleeve_size, SLEEVE_WORDS, finish, hip_depth)
from fit import scaled_ease, extra
import design
import flat_collar
import waist_seam
import linings

GARMENT_BLOCK.update({
    # ease = finished bust - body bust; waist_ease / hip_ease likewise
    "blouse": dict(ease=100, waist_ease=110, hip_ease=90, sd_extra=-15, neck_extra=18, fnd_extra=40,
                   sh_ext=0, sh_drop=50, cb_len=0),
    "dress":  dict(ease=90, waist_ease=90, hip_ease=80, sd_extra=-20, neck_extra=8, fnd_extra=20,
                   sh_ext=0, sh_drop=50, cb_len=0),
})


def womens_measurements(m):
    """Copy of m with the women's keys filled in (bust drives the block's 'chest')."""
    w = dict(m)
    w["bust"] = float(m.get("bust", m["chest"]))
    w["chest"] = w["bust"]
    w.setdefault("high_bust", w["bust"] - 50.0)
    w.setdefault("apex_depth", 0.62 * m["nape_waist"] + 10.0)
    w.setdefault("apex_span", w["bust"] / 5.4)
    w.setdefault("waist_hip", round(0.123 * m["height"]))      # 200 mm at 1630 mm tall
    w.setdefault("skirt_length", round(0.37 * m["height"]) + extra(m, "skirt_length"))
    w.setdefault("dress_length", round(0.56 * m["height"]))
    return w


def dart_intake(w):
    """Side bust dart intake (mm, the gap at the side seam) from the cup: half of bust minus
    high bust, 12..70 mm (a B cup, 2 in difference, gives 25 mm)."""
    return float(min(70.0, max(12.0, 0.5 * (w["bust"] - w["high_bust"]))))


def side_line(xu, sd, xw, wy, xh, hipy, hemy, flare=0.0):
    """Side seam from the underarm (xu, sd) through the waist and hip down to the hem, as a
    smooth curve. A hem above the hip line stops on the waist->hip line."""
    if hemy <= hipy:
        xe = xw + (xh - xw) * (hemy - wy) / (hipy - wy)
        return catmull([P(xu, sd), P(xw, wy), P(xe + flare, hemy)], 16)
    pts = [P(xu, sd), P(xw, wy), P(xh, hipy)]
    if 5 < hemy - hipy < 0.35 * (hipy - wy):
        # a hem just below the hip: the curve ends at the hip in the direction of the hem, and from there it is
        # straight (one curve through all four points swings out and back in the last few mm)
        end = P(xh + flare, hemy)
        return (catmull(pts, 16)[:17] + list(cubic(pts[1], pts[1] + (pts[2] - pts[0]) / 6,
                                                   pts[2] - unit(end - pts[2]) * (hipy - wy) / 3, pts[2], 16))[1:] + [end])
    if hemy > hipy + 5:
        pts.append(P(xh + flare, hemy))
    return catmull(pts, 16)


def round_hem(side_end, before, low, width):
    """A flared skirt's hem, from the side seam (it ends at side_end, coming from `before`), square to it, to the centre at the height `low`."""
    d = unit(np.asarray(side_end, float) - before)
    return cubic(side_end, side_end + P(-d[1], d[0]) * 0.35 * width, P(0.5 * width, low), P(0, low), 24)


def bodice(G, T, w, g, hem_y, flare, SA, NSA, HEM, back_cb="fold", min_waist=0.0, arm_sa=None, a_line=False):
    """Darted bodice block: back (CB on fold, or a CB seam) + front on the fold with a side
    bust dart. The dart is made by cutting the front across at dart level and dropping
    everything below by the intake, so the front gains exactly the intake in length (bust
    room) and the side seam, dart closed, matches the back. arm_sa: the armhole's allowance, where it is not SA. a_line: `flare` is
    a skirt's, its hem is curved so that it hangs level. Returns (back, front, b, d)."""
    arm_sa = SA if arm_sa is None else arm_sa
    b = body_block(w, g)
    sd, wy, xb, xf = b["sd"], b["wy"], b["xb"], b["xf"]
    hipy = wy + w["waist_hip"]
    Wf = max(w["waist_body"] + g["waist_ease"], min_waist)
    Hf = w["seat"] + g["hip_ease"]
    # shaping at the side seams is limited to 50 mm in per seam edge (more needs waist darts)
    xwb, xwf = max(Wf / 4 - 10, xb - 50), max(Wf / 4 + 10, xf - 50)
    more = extra(w, "waist_more")                                 # asked for at the waist: on top of what it has without
    if more > 0:
        W0 = max(Wf - more, min_waist)
        xwb, xwf = max(xwb, max(W0 / 4 - 10, xb - 50) + more / 4), max(xwf, max(W0 / 4 + 10, xf - 50) + more / 4)
    xhb, xhf = max(Hf / 4 - 10, xwb), max(Hf / 4 + 10, xwf)
    end_y = hem_y
    if a_line:                                                    # the side seam as long below the hip as the centre
        k = (hem_y - hipy) / math.hypot(flare, hem_y - hipy)
        end_y, flare = hipy + (hem_y - hipy) * k, flare * k
    sb = side_line(xb, sd, xwb, wy, xhb, hipy, end_y, flare)
    sf = side_line(xf, sd, xwf, wy, xhf, hipy, end_y, flare)
    hem_of = lambda side, low: round_hem(side[-1], side[-2], low, side[-1][0]) if a_line else [side[-1], P(0, low)]

    # ---- back
    cb_sa = 0.0 if back_cb == "fold" else 15.0
    o = Outline(b["nape"])
    o.to(P(0, hem_y), cb_sa, "cb")
    o.path(list(reversed(hem_of(sb, hem_y))), HEM, "hem")
    o.path(list(reversed(sb)), SA, "side")
    o.path(list(reversed(b["back_arm"])), arm_sa, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    cuts = [("self", 1, "fold")] if back_cb == "fold" else [("self", 2, "pair")]
    bk = G.add(Piece.build(T, "BACK", o, NSA, cuts,
                           fold=[(b["nape"], P(0, hem_y))] if back_cb == "fold" else None))
    bk.notch(P(xwb, wy), "A")
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    bk.lines.append((list(reversed(hem_of(sb, hem_y))), "fold"))
    bk.texts.append((P(30, hem_y - 8), "HEM LINE", 12, 0))
    bk.lines.append(([P(0, wy), P(xwb - 4, wy)], "ref"))
    bk.texts.append((P(30, wy - 8), "WAIST", 11, 0))
    bk.grain = (P(xb * 0.45, sd), P(xb * 0.45, hem_y - 80))
    bk.label_at = P(xb * 0.55, sd + 70)

    # ---- front with the side bust dart
    gdart = dart_intake(w)
    apx, apy = w["apex_span"] / 2, w["apex_depth"]
    ymid = max(sd + 40 + gdart / 2, apy)
    tx = min(apx + 30, xf - 60)
    # the lower side is moved straight down, so the legs are equal only for a level dart; let
    # the tip rise toward the bust point only as far as keeps them within 2 mm
    rise = min(ymid - apy, 2.0 * (xf - tx) / gdart)
    tip = P(tx, ymid - rise)
    yU = ymid - gdart / 2
    upper, lower = split_at_y(sf, yU)
    lower = [p + P(0, gdart) for p in lower]
    U, L = upper[-1], lower[0]
    fd = max(0.0, b["front_drop"] * 0.5)
    cf_hem = hem_y + gdart + fd
    o = Outline(P(0, b["fnd"]))
    o.to(P(0, cf_hem), 0, "cf")
    o.path(list(reversed(hem_of(lower, cf_hem))), HEM, "hem")
    o.path(list(reversed(lower)), SA, "side")
    o.to(U, SA, "dart mouth")
    o.path(list(reversed(upper)), SA, "side")
    o.path(list(reversed(b["front_arm"])), arm_sa, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 1, "fold")],
                           fold=[(P(0, b["fnd"]), P(0, cf_hem))]))
    fr.lines.append(([U, tip, L], "dart"))
    fr.texts.append((tip + P(-115, -12), "BUST DART", 11, 0))
    fr.notch(U, None)
    fr.notch(L, None)
    fr.notch(P(xwf, wy + gdart), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.buttons.append((P(apx, apy), 5))
    fr.texts.append((P(apx - 30, apy - 14), "BUST POINT", 9, 0))
    fr.lines.append((list(reversed(hem_of(lower, cf_hem))), "fold"))
    fr.texts.append((P(30, cf_hem - 8), "HEM LINE", 12, 0))
    fr.lines.append(([P(0, wy + gdart), P(xwf - 4, wy + gdart)], "ref"))
    fr.texts.append((P(30, wy + gdart - 8), "WAIST", 11, 0))
    fr.grain = (P(xf * 0.3, b["fnd"] + 60), P(xf * 0.3, cf_hem - 80))
    fr.label_at = P(xf * 0.55, wy + gdart + 70 if hem_y > wy + 200 else (sd + wy) / 2 + 40)
    fr.info = ["bust dart %.0f mm: fold the legs together, sew to the tip, press down" % gdart]
    d = dict(sd=sd, wy=wy, hipy=hipy, Wf=Wf, Hf=Hf, xwb=xwb, xwf=xwf, xhb=xhb, xhf=xhf,
             gdart=gdart, U=U, L=L, tip=tip, sb=sb, sf=sf)
    return bk, fr, b, d


NECK_SAID = {"scoop": "scoop neck", "v": "V-neck", "square": "square neckline", "boat": "boat neck"}
V_DEPTH = 95.0        # mm: a V's facing at the point, measured down the middle: there its sides are steep


def facing_depth(b, depth):
    """How deep a neck facing is along the shoulder: `depth`, or what a wide neckline leaves of the seam."""
    return min(depth, float(np.hypot(*(b["sp"] - b["hps"]))) - 15.0) if b.get("neckline") in ("scoop", "v", "square", "boat") else depth


def corner_line(neck):
    """What a neckline with a corner needs besides."""
    what = {"v": "the point of the V", "square": "each corner"}.get(neck)
    return what and ("At %s shorten the stitch to 1.5 mm for 20 mm on both sides, and pivot with the needle down. Before you turn the facing, clip "
                     "the allowance to 1 mm from the stitching there, or it puckers." % what)


def shaped_edge(b, depth, plain):
    """The outer edge of a front neck facing, from the shoulder to the middle, for another neckline than the round one (`plain`: the edge as
    neck_facing draws it): along the V, square round a square one, and nowhere near the armhole."""
    kind, low, s = b.get("neckline"), b["fnd"], np.asarray(plain[0], float)
    if kind == "v":
        foot = P(0, low + V_DEPTH)
        plain = cubic(s, s + P(0, 0.22 * (foot[1] - s[1])), foot + (s - foot) * 0.45, foot)
    arm = np.asarray([p for p in b["front_arm"] if p[1] < b["sd"] - 1.0], float)
    room = lambda y: float(np.interp(y, arm[:, 1], arm[:, 0])) - 12.0
    if kind == "square":
        k = P(b["hps"][0] * 0.93 + depth, low + depth)
        k = P(min(k[0], min(room(y) for y in np.linspace(s[1] + 30.0, k[1], 9))), k[1])
        up, along, r = unit(s - k), P(-1.0, 0), 45.0
        plain = [s] + cubic(k + up * r, k + up * 0.45 * r, k + along * 0.45 * r, k + along * r, 12) + [P(0, k[1])]
    elif kind in NECK_SAID:
        plain = [s] + [P(min(p[0], room(p[1])) if p[1] > s[1] + 20.0 else p[0], p[1]) for p in plain[1:]]
    return plain


def neck_facing(G, T, name, neck, sdir, depth, cuts, centre="fold", centre_sa=15.0, centre_depth=None, m=None, b=None):
    """Facing that follows a neckline. `neck` runs from the high shoulder point to the centre
    (x = 0); the facing is `depth` mm deep, along the shoulder at the HPS end, and
    `centre_depth` (default `depth`) deep at the centre. b: the block, for a front whose neckline has a shape (shaped_edge)."""
    cdep = depth if centre_depth is None else centre_depth
    neck = [np.asarray(p, float) for p in neck]
    inner = []
    for i, p in enumerate(neck):
        a, c = neck[max(0, i - 1)], neck[min(len(neck) - 1, i + 1)]
        dd = unit(c - a)
        f = i / max(1, len(neck) - 1)
        inner.append(p + np.array([dd[1], -dd[0]]) * (depth + (cdep - depth) * f * f))
    inner[0] = neck[0] + sdir * depth
    inner[-1] = P(0, neck[-1][1] + cdep)
    k = len(inner) - 1
    inner = catmull([inner[int(round(k * f))] for f in (0, 0.25, 0.5, 0.75, 1.0)], 10)
    if b is not None:
        inner = shaped_edge(b, depth, inner)
    yc = neck[-1][1]
    o = Outline(P(0, yc))
    o.path(list(reversed(neck)), 10.0, "neck")
    o.to(inner[0], 15.0, "shoulder")
    o.path(inner, 0.0, "outer edge")
    if centre == "fold":
        pc = Piece.build(T, name, o, 0.0, cuts, close_edge="centre", fold=[(P(0, yc + cdep), P(0, yc))],
                         info=["outer edge: %s" % finish(m, "facing")])
    else:
        pc = Piece.build(T, name, o, centre_sa, cuts, close_edge="centre",
                         info=["outer edge: %s" % finish(m, "facing")])
    mid = inner[len(inner) // 2]
    pc.grain = (P(max(12.0, mid[0] * 0.3), yc + 8), P(max(12.0, mid[0] * 0.3), yc + min(depth, cdep) - 8))
    pc.label_at = (neck[len(neck) // 2] + inner[len(inner) // 2]) / 2
    return pc


# ================================================================== SKIRT

SKIRT_WORDS = {"a_line": "A-line", "straight": "Straight", "flared": "Flared", "gathered": "Gathered"}
FULL = 1.4            # a gathered skirt: so much wider than the hips need
SLIT_FROM = 680.0     # mm: a straight skirt longer than this needs slits to walk in


def make_skirt(m):
    w = womens_measurements(m)
    shape = design.opts(m, "skirt")["shape"]
    G = Garment("skirt", SKIRT_WORDS[shape] + " skirt", "A",
                {"self": ("cotton, linen, chambray, rayon challis or light denim", 1120)},
                "")
    has_pk, lined = design.opts(m, "skirt")["pockets"], design.opts(m, "skirt")["lining"] != "none"
    G.blurb = ("Pull-on %s skirt with an elastic waist%s%s. One pattern piece for "
               "the front and the back, so it is the easiest garment here." % (
                   SKIRT_WORDS[shape] if shape == "a_line" else SKIRT_WORDS[shape].lower(),
                   " and in-seam pockets" if has_pk else "", ", lined" if lined else ""))
    T = G.title.upper()
    SA, HEM = 15.0, 30.0
    E = max(65.0, scaled_ease(w, 90.0, extra_name="hip_ease"))   # hip ease: it has to pull over the hips
    hip = w["seat"]
    Lsk = float(w["skirt_length"])
    cas, turn = 38.0, 10.0                       # 32 mm elastic casing + turn-under
    top = cas + turn
    xt = (hip + E) / 4 * (FULL if shape == "gathered" else 1.0)      # quarter at the top = quarter at the hip
    # out this much per side seam at the hem
    flare = {"straight": 12.0, "gathered": 12.0, "flared": max(110.0, 0.28 * Lsk)}.get(shape, max(60.0, 0.16 * Lsk))
    slit = shape == "straight" and Lsk > SLIT_FROM
    d = unit(P(flare, Lsk))
    side_end = P(xt, 0) + d * Lsk                # side seam as long as CF
    if shape == "flared":                        # (so wide that the casing above counts too)
        d = unit(P(flare, Lsk + top))
        side_end = P(xt, -top) + d * (Lsk + top)
    inward = P(-d[1], d[0])                      # perpendicular to the side seam, toward CF
    hem = cubic(side_end, side_end + inward * 0.35 * xt, P(0.5 * xt, Lsk), P(0, Lsk), 24)
    o = Outline(P(0, -top))
    o.to(P(0, Lsk), 0, "centre")
    o.path(list(reversed(hem)), HEM, "hem")
    o.to(P(xt, -top), SA, "side")
    sk = G.add(Piece.build(T, "FRONT AND BACK", o, 0, [("self", 2, "fold")], close_edge="waist",
                           fold=[(P(0, -top), P(0, Lsk))],
                           info=["top %.0f mm folds to the inside: casing for 32 mm elastic" % top,
                                 "cut one on the fold for the front, one for the back"]))
    sk.lines.append(([P(0, 0), P(xt if shape != "flared" else xt + top * d[0] / d[1], 0)], "fold"))
    sk.texts.append((P(20, -8), "FOLD LINE = finished top", 11, 0))
    sk.lines.append(([P(0, cas), P(xt + (flare * cas / Lsk if shape != "flared" else (cas + top) * d[0] / d[1]), cas)], "ref"))
    sk.texts.append((P(20, cas + 18), "CASING STITCH LINE", 10, 0))
    sk.lines.append(([P(0, Lsk), side_end], "ref"))
    sk.texts.append((P(30, Lsk - HEM - 10), "HEM LINE (turn up %.0f mm)" % HEM, 11, 0))
    # pocket opening on the side seam: P notches 90 and 250 mm below the waist fold, along the seam as it is cut
    ys = (90.0, 250.0)
    down = unit(side_end - P(xt, -top))
    side_pt = lambda y: P(xt, -top) + down * (top / down[1] + y)
    for y in ys if has_pk else ():
        sk.notch(side_pt(y), "P")
    sk.grain = (P(xt * 0.35, 120), P(xt * 0.35, Lsk - 120))
    sk.label_at = P(xt * 0.55, Lsk * 0.45)

    # in-seam pocket bag: the straight edge sews to the side seam between 70 and 270 mm
    Lp = 200.0
    bag = catmull([P(0, Lp), P(40, Lp + 70), P(150, Lp + 60), P(190, Lp - 40), P(170, 50), P(90, 0)], 10)
    with G.feature(has_pk):
        o = Outline(P(0, 0))
        o.to(P(0, Lp), 10.0, "side")
        o.path(bag, 10.0, "bag")
        pk = G.add(Piece.build(T, "POCKET BAG", o, 10.0, [("self", 4, "pair")], close_edge="bag",
                               info=["2 pairs: one pair for each side seam"]))
        for y in (ys[0] - 70, ys[1] - 70):
            pk.notch(P(0, y), "P")
        pk.grain = (P(110, 40), P(110, Lp))
        pk.label_at = P(95, Lp * 0.5)
        G.check("skirt pocket bag edge vs side seam opening", pk.edge_len("side"), 200.0, 1)
    lsk = None
    if lined:
        lsk = linings.hung(G, sk, 25.0, top)
        G.fabrics["lining"] = ("viscose or cupro lining, or cotton batiste", linings.WIDE)
    G.check_min("skirt top (pull-on) vs hip + 60", 4 * xt, hip + 60)
    G.check("skirt side seam = CF length", sk.edge_len("side"), Lsk + top, 1.0)
    G.finished = [("hip", 4 * float(xt + down[0] / down[1] * (top + min(hip_depth(w), Lsk)))), ("waist, relaxed (before elastic)", 4 * xt),       # (it is wider at the hips than at its top)
                  ("length, waist to hem", Lsk), ("hem circumference", 4 * float(side_end[0]))]
    G.notions = ["%s of 32 mm knit elastic (%s)" % elastic_words(w, "waist_body", -50, inch), "a large safety pin to thread the elastic",
        "polyester thread"]
    G.prep = ["Seam allowances: 15 mm side seams, %s30 mm hem. The skirt's top edge has no " % (
        "10 mm pockets, " if has_pk else "") +
              "allowance: the part above the FOLD LINE is the casing.",
              "Finish the side-seam edges with %s before you start: it is easier flat." % finish(m, "seam")]
    if lined:
        linings.prep(G, thick="a thin one here, or more hip ease")
    side_slit = "Stop %.0f mm above the HEM LINE at both sides: the slits are the room to walk. Press the allowances open right down " \
                "to the hem and topstitch them 10 mm from the slit." % (Lsk / 4) if slit else None
    if has_pk:
        G.step("Pockets onto the side seams",
               ["Lay a %s on each side edge of both skirt pieces, right sides together, matching its P notches "
                "to the skirt's P notches. Sew 10 mm; press the bags outward, away from the skirt." % pk.ref],
               sew=[[(pk, "side"), (sk, "side")]])
        G.step("Side seams round the pockets",
               ["Put the front on the back, right sides together, pockets matching. Sew each side seam at 15 mm "
                "from the top down to the first P notch, pivot and sew round the pocket bag at 10 mm, pivot at "
                "the second P notch and carry on down to the hem.",
                "Press the pockets toward the front.", side_slit],
               sew=[[(sk, "side")], [(pk, "bag")]])
    else:
        G.step("Side seams",
               ["Put the front on the back, right sides together. Sew each side seam at 15 mm from the top "
                "edge down to the hem. Press open.", side_slit],
               sew=[[(sk, "side")]])
    if lined:
        G.step("Lining",
               ["Sew the two %s together at the sides, 15 mm; press open. Turn its hem up 10 mm twice and stitch: it ends 25 mm above "
                "the skirt's." % lsk.ref,
                "Put it in the skirt, wrong sides together, side seams matching, the pockets between the two. Pin its raw top edge 10 mm "
                "above the CASING STITCH LINE."],
               sew=[[(lsk, "side")], [(lsk, "hem")]])
        G.seam3d(lsk, "waist", place=sk)
    G.step("Elastic casing",
           ["Press the top edge under 10 mm, then fold the casing to the inside on the FOLD LINE and "
            "stitch close to the lower fold%s, leaving 50 mm open at a side seam." % (", catching the top of the lining" if lined else ""),
            "Thread the elastic through with the safety pin, overlap the ends 20 mm and zigzag them "
            "together. Close the opening. Spread the gathers evenly and stitch in the ditch of each "
            "side seam through the elastic so it can't twist."],
           sew=[[(sk, "waist")]])
    G.step("Hem",
           ["Let it hang for a day: a flared skirt drops at the sides. Then try it on, level the hem and check the length." if shape == "flared"
            else "Try it on and check the length.",
            "Press the hem up 30 mm, tuck the raw edge under 10 mm%s and stitch close to the fold." % (
                ", easing in what is too wide," if shape == "flared" else "")],
           sew=[[(sk, "hem")]])
    return G


# ================================================================== BLOUSE

def make_blouse(m):
    w = womens_measurements(m)
    kind, lined = design.opts(m, "blouse")["sleeves"], design.opts(m, "blouse")["lining"]
    bare = kind == "none"
    g = block(w, "blouse") if not bare else garments.without_sleeves(block(w, "blouse"), "blouse")
    neck = g["neckline"] = design.opts(m, "blouse")["neck"]
    collar = design.opts(m, "blouse")["collar"] if neck == "round" else "none"
    G = Garment("blouse", "Shell blouse", "B",
                {"self": ("light woven: cotton lawn, voile, rayon, crepe, linen", 1120),
                 "interfacing": ("light fusible interfacing (facings)", 1120)},
                "")
    G.blurb = ("Pull-on shell blouse: bust darts, gently shaped sides, %s finished with "
               "facings%s, a back keyhole with a thread loop and button, and %s%s." % (
                   NECK_SAID.get(neck, "round neckline"), ", " + flat_collar.SAID[collar] if collar != "none" else "", "no sleeves" if bare else SLEEVE_WORDS[kind] + " set-in sleeves", {"none": "", "body": "; the body lined", "full": "; lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 25.0
    tmp = body_block(w, g)
    hem_y = tmp["wy"] + w["waist_hip"] + extra(w, "top_length")   # hip length
    bk, fr, b, d = bodice(G, T, w, g, hem_y, 10.0, SA, NSA, HEM, back_cb="fold",
                          min_waist=w["bust"] + 40, arm_sa=garments.ARM_SA if bare else None)
    slit = 110.0
    bk.lines.append(([b["nape"], b["nape"] + P(0, slit)], "slit"))
    bk.texts.append((b["nape"] + P(12, slit + 4), "KEYHOLE SLIT (cut on the fold)", 10, 0))
    bk.buttons.append((b["nape"] + P(8, 12), 6))
    sdir = unit(b["sp"] - b["hps"])
    deep = facing_depth(b, 60.0)
    ff = G.add(neck_facing(G, T, "FRONT FACING", b["front_neck"], sdir, deep,
                           [("self", 1, "fold"), ("interfacing", 1, "fold")], centre_depth=V_DEPTH if neck == "v" else None, m=m, b=b))
    bf = G.add(neck_facing(G, T, "BACK FACING", b["back_neck"], unit(b["sp"] - b["hps_b"]), deep,
                           [("self", 1, "fold"), ("interfacing", 1, "fold")], centre_depth=slit + 30, m=m))
    bf.lines.append(([b["nape"], b["nape"] + P(0, slit)], "slit"))
    B = w["bicep"] + 60
    sl, s, send = (None, None, None) if bare else garments.sleeve_with_end(
                                           G, T, b, w, kind, w["sleeve"] + 15 - g["sh_ext"],
                                           {"short": B - 25, "three_quarter": B - 70,
                                            "long": max(w["wrist"] + 80, 230.0)}, 220.0, B, 25.0, SA, HEM,
                                           [("self", 2, "pair")], elbow=False)
    L = None
    co = flat_collar.flat_collar(G, T, fr, bk, collar) if collar != "none" else None
    if lined != "none":
        L = linings.dressed(G, "blouse", bk, fr, bf, ff, sl if lined == "full" else None, up=20.0)
        G.fabrics["lining"] = ("cotton voile or batiste, or a thin cupro", linings.WIDE)

    G.check("blouse shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("blouse side seam back vs front (dart closed)", bk.edge_len("side"), fr.edge_len("side"), 3)
    G.check("blouse dart legs equal", plen([d["U"], d["tip"]]), plen([d["L"], d["tip"]]), 3)
    if not bare:
        G.check("blouse sleeve cap vs armhole + 25", s["cap_len"], b["ah"] + 25, 2)
    G.check("blouse facing shoulders vs 60 mm", ff.edge_len("shoulder"), bf.edge_len("shoulder"), 0.5)
    G.check_min("blouse waist (pull-on) vs bust + 40", 2 * (d["xwb"] + d["xwf"]), w["bust"] + 39)
    neckline = 2 * (plen(b["back_neck"]) + plen(b["front_neck"]))
    G.check_min("blouse neckline + keyhole vs 600 mm (fits over the head)", neckline + 2 * slit, 600)
    G.finished = [("bust", b["Cf"]), ("waist", 2 * (d["xwb"] + d["xwf"])), ("hip", 2 * (d["xhb"] + d["xhf"])),
                  ("length, back neck to hem", hem_y - 20 - b["back_low"]),
                  ("armhole", b["ah"]) if bare else ("sleeve length", send["length"] if send else s["SL"])]
    G.notions = ["1 small button (10-12 mm) for the back neck", "%s m light fusible interfacing" % ("0.4" if co else "0.3"),
                 "polyester thread"]
    if send and send["kind"] == "long_cuff":
        G.notions[-1:-1] = ["2 buttons 11 mm for the cuffs (+ 0.2 m fusible interfacing)"]
    if bare:
        G.notions[-1:-1] = [garments.armhole_tape(b)]
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neckline%s, 25 mm hem%s." % ((" and armholes", "") if bare else ("", "s")),
              "Interface the facings%s.%s" % (flat_collar.PREP if co else "", " Finish the side and shoulder edges with %s." % finish(m, "seam") if not L else
                                            "" if L.sl or bare else " Finish the sleeves' long edges with %s." % finish(m, "seam")),
              "Mark the dart legs and the tip (a pin through the tip, chalk both sides)."]
    if L:
        linings.prep(G)
    G.step("Bust darts",
           ["On %s fold each dart right sides together so the two dart legs lie on top of each other. Sew "
            "from the side edge to the tip, finishing exactly at the tip; leave long thread tails and tie "
            "them instead of backstitching." % fr.ref,
            "Press the darts down toward the hem.", L and linings.dart_line(L)],
           sew=[[(fr, "dart mouth")]] + ([[(L.fr, "dart mouth")]] if L else []))
    G.step("Shoulders",
           ["Sew %s to %s at the shoulders, 15 mm. Press open." % (fr.ref, bk.ref)] + linings.facing_lines(L, ff, bf) if L else
           ["Sew %s to %s at the shoulders, 15 mm. Press open. Sew the facings' shoulders the same way "
            "and %s their outer edge." % (fr.ref, bk.ref, finish(m, "facing"))],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + (linings.facing_sew(L, ff, bf) if L else [[(ff, "shoulder"), (bf, "shoulder")]]))
    if co:
        flat_collar.steps(G, co)
    G.step("Neckline and keyhole",
           ["Pin the facing to the neckline right sides together, shoulder seams matching%s. Stitch round "
            "the neck at 10 mm. At the back, stitch down one side of the KEYHOLE SLIT 4 mm from it, "
            "pivot at the bottom, and back up the other side." % (", the collar between them" if co else ""), corner_line(neck),
            "Cut the slit between the stitching to 2 mm from the point, clip the neck curve, turn the "
            "facing to the inside and press. Understitch the facing as far as you can.",
            "Work a thread loop (or a small fabric loop) at the top of the keyhole and sew the button "
            "on the other side."],
           sew=[[(ff, "neck"), (bf, "neck"), (fr, "neck"), (bk, "neck")]])
    garments.sleeve_end_steps(G, send, "before")
    if bare:
        G.step("Side seams",
               ["Sew each side seam from the armhole down to the hem, 15 mm, A notches matching, the darts pressed down. Press open."],
               sew=[[(fr, "side"), (bk, "side")]])
    else:
        G.step("Sleeves",
               [garments.cap_line(send, "Run two rows of long stitches over the sleeve cap between the B and C notches. Pin %s into "
                "the armhole right sides together: D to the shoulder seam, B to the front, C to the back. Pull "
                "up the long stitches so the cap eases in without tucks, sew at 15 mm." % sl.ref) + linings.armhole_end(L)],
               sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
        G.step("Side seams",
               ["Sew from the sleeve %s through the underarm down to the body hem in one seam, A notches "
                "matching, the darts pressed down." % ("end" if send else "hem")],
               sew=[[(fr, "side"), (bk, "side")], [(sl, "underarm front"), (sl, "underarm back")]])
    if L:
        linings.lining_step(G, L, bk, fr, send, bare=bare)
    if bare:
        garments.armhole_tape_step(G, fr, bk, L)
    garments.sleeve_end_steps(G, send, "after")
    closed = bare or send or (L and L.sl)
    G.step("Hem" if bare else "Hems",
           ["Press the %s up 25 mm, tuck the raw edge under 10 mm and stitch. Tack the "
            "facings to the shoulder seams by hand." % ("body hem" if closed else "sleeve and body hems"), None if closed else curved_end(sl),
            L and linings.free_hem_line("blouse", 20)],
           sew=([] if closed else [[(sl, "hem")]]) + [[(fr, "hem"), (bk, "hem")]] + ([[(L.fr, "hem"), (L.bk, "hem")]] if L else []))
    return G


# ================================================================== DRESS

def make_dress(m):
    w = womens_measurements(m)
    opt = design.opts(m, "dress")
    cut = waist_seam.SKIRTS.get(opt["shape"])                      # a seam at the waist, and which skirt on it
    kind, has_pp, lined = opt["sleeves"], opt["patch_pockets"], opt["lining"]
    bare = kind == "none"
    g = block(w, "dress") if not bare else garments.without_sleeves(block(w, "dress"), "dress")
    neck, a_line = opt["neck"], opt["shape"] == "a_line"
    g["neckline"] = neck
    collar = opt["collar"] if neck == "round" else "none"
    G = Garment("dress", "A-line dress" if a_line else "Shift dress" if not cut else "Dress with a %s skirt" % cut, "E",
                {"self": ("medium woven: cotton sateen, linen, ponte-free crepe, chambray", 1450),
                 "interfacing": ("light fusible interfacing (facings)", 1120)},
                "")
    G.blurb = ("%s, an "
               "invisible zip in the back seam, a %s with facings%s, %s sleeves%s%s." % (
                   "Knee-length %s dress: bust darts, side seams shaped to the waist and hip%s" % (
                       "A-line" if a_line else "shift", " and flared below it" if a_line else "") if not cut else
                   "Dress with a fitted bodice, bust and waist darts, and a %s skirt sewn on at the waist" % cut, NECK_SAID.get(neck, "jewel neckline"), " and " + flat_collar.SAID[collar] if collar != "none" else "", SLEEVE_WORDS[kind], ", two patch pockets at the hip" if has_pp else "",
                   {"none": "", "body": "; the body lined", "full": "; fully lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 25.0 if a_line or cut == "flared" else 40.0
    hem_y = 20.0 + float(w["dress_length"]) + extra(w, "top_length")
    below = hem_y - body_block(w, g)["wy"] - w["waist_hip"]        # the skirt, from the hips down
    a_line = a_line and below > 120.0
    if cut:
        bk, fr, b, d = waist_seam.bodice(G, T, w, g, SA, NSA, garments.ARM_SA if bare else None)
        long_ = max(hem_y - d["wy"], 250.0)
        sb = waist_seam.skirt(G, T, w, g, d, long_, cut, SA, HEM, back=True)
        sf = waist_seam.skirt(G, T, w, g, d, long_, cut, SA, HEM, back=False)
    else:
        bk, fr, b, d = bodice(G, T, w, g, hem_y, max(90.0, 0.28 * below) if a_line else 40.0, SA, NSA, HEM, back_cb="seam",
                              arm_sa=garments.ARM_SA if bare else None, a_line=a_line)
        sb, sf = bk, fr
    # an invisible zip as they are sold; it has to go on below the waist, or there is no stepping into the dress
    zip_in = next((n for n in (22, 24, 26) if b["back_low"] + 10.0 * round(2.54 * n) >= b["wy"] + 60.0), 28)
    zip_len = 10.0 * round(2.54 * zip_in)
    zip_end = b["back_low"] + zip_len
    sb.notch(P(0, zip_end), "Z")
    sb.texts.append((P(12, zip_end - 30), "ZIP ENDS", 10, 0))
    bk.lines.append(([b["nape"] + P(0, 0), P(0, zip_end if not cut else d["wy"])], "place"))
    if cut:
        sb.lines.append(([P(0, d["wy"]), P(0, zip_end)], "place"))
    sdir = unit(b["sp"] - b["hps"])
    deep = facing_depth(b, 65.0)
    ff = G.add(neck_facing(G, T, "FRONT FACING", b["front_neck"], sdir, deep,
                           [("self", 1, "fold"), ("interfacing", 1, "fold")], centre_depth=V_DEPTH if neck == "v" else None, m=m, b=b))
    bf = G.add(neck_facing(G, T, "BACK FACING", b["back_neck"], unit(b["sp"] - b["hps_b"]), deep,
                           [("self", 2, "pair"), ("interfacing", 2, "pair")], centre="seam", m=m))
    B = w["bicep"] + 55
    sl, s, send = (None, None, None) if bare else garments.sleeve_with_end(
                                           G, T, b, w, kind, w["sleeve"] + 15 - g["sh_ext"],
                                           {"short": B - 25, "three_quarter": B - 70,
                                            "long": max(w["wrist"] + 80, 230.0)}, 240.0, B, 25.0, SA, 25.0,
                                           [("self", 2, "pair")], elbow=False)
    L = None
    co = flat_collar.flat_collar(G, T, fr, bk, collar) if collar != "none" else None
    if lined != "none":
        L = linings.dressed(G, "dress", bk, fr, bf, ff, sl if lined == "full" else None, skirt=(sb, sf) if cut else None)
        G.fabrics["lining"] = ("viscose, cupro or acetate lining, or cotton batiste", linings.WIDE)

    G.check("dress shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("dress side seam back vs front (dart closed)", bk.edge_len("side"), fr.edge_len("side"), 3)
    G.check("dress dart legs equal", plen([d["U"], d["tip"]]), plen([d["L"], d["tip"]]), 3)
    if not bare:
        G.check("dress sleeve cap vs armhole + 25", s["cap_len"], b["ah"] + 25, 2)
    if cut:
        waist_seam.seams(G, d, bk, fr, sb, sf, cut)
        waist, hip = d["W"], waist_seam.hip_round(w, sb, sf, d)
    else:
        waist, hip = 2 * (d["xwb"] + d["xwf"]), 2 * (d["xhb"] + d["xhf"])
    G.check_min("dress: the zip goes on below the waist, to step into it (mm)", zip_end - d["wy"], 60)
    G.check_min("dress hip ease", hip - w["seat"], 50)
    G.check_min("dress waist ease", waist - w["waist_body"], 25 if cut else 40)
    G.finished = [("bust", b["Cf"]), ("waist", waist), ("hip", hip),
                  ("length, back neck to hem", (d["wy"] + long_ if cut else hem_y) - 20 - b["back_low"]),
                  ("armhole", b["ah"]) if bare else ("sleeve length", send["length"] if send else s["SL"])]
    G.notions = ["%d in (%.0f cm) invisible zip and an invisible-zip presser foot" % (zip_in, zip_len / 10),
                 "%s m light fusible interfacing" % ("0.4" if co else "0.3"), "a hook and eye for the top of the zip", "polyester thread"]
    if send and send["kind"] == "long_cuff":
        G.notions[-1:-1] = ["2 buttons 11 mm for the cuffs (+ 0.2 m fusible interfacing)"]
    if bare:
        G.notions[-1:-1] = [garments.armhole_tape(b)]
    G.prep = ["Seam allowances: 15 mm seams (the zip seam too), 10 mm neckline%s, %.0f mm hem." % (" and armholes" if bare else "", HEM),
              "Interface the facings%s.%s" % (flat_collar.PREP if co else "", " Finish all the seam edges with %s before sewing." % finish(m, "seam") if not L else
                                            "" if L.sl or bare else " Finish the sleeves' long edges with %s." % finish(m, "seam")),
              "Mark the dart legs and tips and the Z notch at the bottom of the zip."]
    if L:
        linings.prep(G)
    G.step("Bust darts",
           ["On %s fold each dart right sides together, legs on top of each other, and sew from the side "
            "edge to the tip. Tie the threads at the tip. Press the darts down." % fr.ref, L and linings.dart_line(L)],
           sew=[[(fr, "dart mouth")]] + ([[(L.fr, "dart mouth")]] if L else []))
    if cut:
        waist_seam.steps(G, bk, fr, sb, sf, d, cut, L)
    if has_pp:
        garments.added_patch_pockets(G, T, sf, 45.0, d["low"] + 85 if cut else d["wy"] + 70, 140.0, 155.0, 2, "PATCH POCKET",
                                     "on each side of the front%s (the placement is drawn on the half "
                                     "pattern: mark it on both halves)" % (" skirt" if cut else ""), m=m)
    G.step("Invisible zip",
           ["Open the zip and press its coils flat. With the invisible-zip foot, sew each zip tape to one "
            "%s's CB edge, right sides together, coil on the 15 mm seam line, from the neck down to the Z "
            "notch%s." % (bk.ref, " on %s, the waist seams at the same height" % sb.ref if cut else ""),
            "Close the zip. Sew the rest of the CB seam from the hem up to the Z notch, finishing just "
            "above the end of the zip stitching. Press open."],
           sew=[[(bk, "cb")]] + ([[(sb, "cb")]] if cut else []))
    G.step("Shoulders and facings",
           ["Sew %s to the backs at the shoulders, 15 mm, press open." % fr.ref] + linings.facing_lines(L, ff, bf) if L else
           ["Sew %s to the backs at the shoulders, 15 mm, press open. Join the facings at the shoulders, "
            "%s their outer edge." % (fr.ref, finish(m, "facing"))],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + (linings.facing_sew(L, ff, bf) if L else [[(ff, "shoulder"), (bf, "shoulder")]]))
    if co:
        flat_collar.steps(G, co)
    G.step("Neckline",
           ["Pin the facing to the neckline right sides together%s. At the back, fold the facing's CB ends "
            "back over the zip so they sit 5 mm from the zip teeth. Stitch round the neck at 10 mm, clip "
            "the curve, turn, understitch, press. Hand-tack the facing ends to the zip tape and sew the "
            "hook and eye at the top." % (", the collar between them" if co else ""), corner_line(neck)],
           sew=[[(ff, "neck"), (bf, "neck"), (fr, "neck"), (bk, "neck")]])
    garments.sleeve_end_steps(G, send, "before")
    if not bare:
        G.step("Sleeves",
               [garments.cap_line(send, "Ease-stitch the sleeve cap between B and C. Set %s into the armhole: D to the shoulder seam, "
                "B front, C back; sew at 15 mm." % sl.ref) + linings.armhole_end(L)],
               sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
    G.step("Side seams",
           ["Sew from the %s to the dress hem, %s matching. Try the "
            "dress on now: take the side seams in or let them out at the waist if you need to."
            % ("armhole down" if bare else "sleeve %s through the underarm" % ("end" if send else "hem"), "the waist seams" if cut else "A notches")],
           sew=[[(fr, "side"), (bk, "side")]] + ([[(sf, "side"), (sb, "side")]] if cut else []) + ([] if bare else [[(sl, "underarm front"), (sl, "underarm back")]]))
    if L:
        linings.lining_step(G, L, bk, fr, send, bare=bare, first=[
            "Sew the lining's CB seam from the hem up to 10 mm below the Z notch, 15 mm; press open. Above it press the edges under 18 mm, so "
            "that they lie clear of the zip's teeth, and fell them to the zip tape."] + (
                ["Tack the lining's waist seam to the garment's at the side seams with a few loose stitches, once those are sewn."] if cut else []),
            sew=[[(L.bk, "cb")]] + ([[(L.sb, "cb")], [(L.sf, "side"), (L.sb, "side")]] if cut else []))
    if bare:
        garments.armhole_tape_step(G, fr, bk, L)
    garments.sleeve_end_steps(G, send, "after")
    closed = bare or send or (L and L.sl)
    G.step("Hem" if closed else "Hems",
           [("" if closed else "Sleeves: press up 25 mm, tuck under 10 mm, stitch. ") +
            ("Dress: let it hang for a day (a flared skirt drops at the sides) and level the hem. Press up 25 mm, tuck the raw edge under 10 mm, "
             "easing in what is too wide, and stitch by machine or by hand." if a_line or cut == "flared" else
             "Dress: press up 40 mm, tuck the raw edge under, and hem by hand with a blind stitch or by machine."), None if closed else curved_end(sl),
            L and linings.free_hem_line("dress", 25)],
           sew=([] if closed else [[(sl, "hem")]]) + [[(sf, "hem"), (sb, "hem")]] + ([[(L.sf or L.fr, "hem"), (L.sb or L.bk, "hem")]] if L else []))
    return G


# ================================================================== PULL-ON PANTS

def make_womens_pants(m):
    w = womens_measurements(m)
    G = Garment("womens_pants", "Pull-on pants", "N",
                {"self": ("medium woven with a little stretch: cotton twill, linen blend, crepe", 1450)},
                "")
    has_ds, lined = design.opts(m, "womens_pants")["drawstring"], design.opts(m, "womens_pants")["lining"]
    leg = design.opts(m, "womens_pants")["leg"]
    G.blurb = ("Comfortable pull-on pants with %s and an elastic waist%s%s. "
               "No zip, no buttons: just two leg seams and a casing." % (
                   {"slim": "slim legs", "wide": "wide legs"}.get(leg, "a straight leg"),
                   " with a drawstring" if has_ds else "", {"none": "", "knee": ", lined to below the knee", "full": ", lined"}[lined]))
    T = G.title.upper()
    SA = 15.0
    hem = {"slim": max(garments.HEEL + 30.0, 0.06 * w["seat"] + 325.0), "wide": 0.35 * w["seat"] + 300.0}.get(leg, 500.0)
    pf, pb, d = pull_on_pants(G, T, w, SA, E=110.0, Hmf=hem / 2 - 15.0, Hmb=hem / 2 + 15.0, names=("FRONT", "BACK"))
    if not has_ds:
        pf.holes = []
        pf.texts = [t for t in pf.texts if t[1] != "DRAWSTRING HOLE"]
    L = linings.pull_on(G, "pants", pf, pb, w, lined) if lined != "none" else None
    G.check("pants side seam front vs back", pf.edge_len("side"), pb.edge_len("side"), 4)
    G.check("pants inseam front vs back", pf.edge_len("inseam"), pb.edge_len("inseam"), 4)
    G.check_min("pants waist (pull-on) vs hip + 60", 2 * (d["Hf"] + d["Hb"] - 25), w["seat"] + 60)
    G.finished = [("waist, relaxed (before elastic)", 2 * (d["Hf"] + d["Hb"] - 25)),
                  ("hip", d["S"] + d["E"]), *d["legs"], ("inseam", w["inseam"]), ("hem width", d["Hmf"] + d["Hmb"])]
    G.notions = ["%s of 32 mm knit elastic (%s)" % elastic_words(w, "waist_body", -50, inch)] + [
        "1.5 m drawstring or cord", "a scrap of fusible interfacing for the drawstring holes"] * has_ds + [
        "polyester thread"]
    G.prep = ["Seam allowances: 15 mm seams, 30 mm hems; the top edge has no allowance: above the FOLD "
              "LINE is the casing.",
              "Finish every seam edge with %s before sewing." % finish(m, "seam")]
    if L:
        linings.prep(G, thick="a thin one here, or more hip ease")
    if has_ds:
        G.step("Drawstring holes",
               ["On each %s, iron a small square of interfacing behind the DRAWSTRING HOLE mark and sew a "
                "vertical buttonhole there." % pf.ref], show=[pf])
    G.step("Crotch seams",
           ["Sew the two %s together along the front crotch seam, and the two %s along the back seat seam, "
            "15 mm. Stitch the curves twice and clip them." % (pf.ref, pb.ref)],
           sew=[[(pf, "crotch")], [(pb, "seat seam")]])
    G.step("Inseam and side seams",
           ["Open the pants out. Sew the inseam in one long seam from one hem, through the crotch, to the "
            "other hem (J notches matching). Sew both side seams (S notches at the hip)."],
           sew=[[(pf, "inseam"), (pb, "inseam")], [(pf, "side"), (pb, "side")]])
    if L:
        linings.pull_on_step(G, L, pf, pb, "Lining")
    G.step("Casing and hems",
           ["Press the top edge under 10 mm, fold the casing inside on the FOLD LINE and stitch close to "
            "the lower fold%s, leaving 50 mm open at the back. Thread the elastic, overlap the ends 20 mm, "
            "zigzag, close the opening.%s" % (", catching the top of the lining" if L else "",
                                              " Thread the drawstring in through the holes." if has_ds else ""),
            "Try them on, then press the hems up 30 mm, tuck under 10 mm and stitch."],
           sew=[[(pf, "waist"), (pb, "waist")], [(pf, "hem"), (pb, "hem")]])
    return G


WOMENS = ["skirt", "blouse", "dress", "womens_pants"]

# Imported after the builders above so ``import womens`` works on its own: garments imports
# womens at the bottom of its own module, and muslin imports both.
import garments  # noqa: E402
from garments import inch  # noqa: E402
from coats import pull_on_pants  # noqa: E402

garments.BUILDERS.update({
    "skirt": make_skirt,
    "blouse": make_blouse,
    "dress": make_dress,
    "womens_pants": make_womens_pants,
})
