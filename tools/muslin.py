#!/usr/bin/env python3
"""
muslin.py — fitting muslins (toiles): quick test garments in cheap calico, sewn with long
basting stitches, tried on, read, and turned into fit corrections that every real garment
then inherits (fit.ADJUSTMENTS; enter them on the app's Fit and corrections page, or in the
measurements file's ``adjust`` section when using the command line).

  muslin_top      the men's / unisex top block with the SHIRT's ease: back, fronts (CF pinned
                  closed), long sleeves. No collar, cuffs or pockets.
  muslin_bodice   the women's darted bodice to the hip with the DRESS's ease: back (CB pinned
                  closed), front with bust darts, long sleeves.
  muslin_pants    the trouser legs (trouser_draft): fronts, backs with darts, CF left open
                  above the Z notch. No pockets, fly or waistband.

Every piece carries BALANCE LINES: chest / bust, waist, hip, seat, crotch and knee lines must
sit level on the body, and the vertical lines must hang plumb. Where they tilt or the fabric
drags, the booklet's fitting table says which correction to enter and roughly how much.

Each builder registers itself in garments.BUILDERS.
"""
import numpy as np

from drafting import (THIGH_EASE, check_hips, check_legs, hip_depth, P, unit, cubic, plen, point_at, x_at_y, Outline, Piece, Garment, block,
                      body_block, armhole_notch, sleeve_base, one_piece_sleeve)
import garments
import womens
from garments import trouser_draft, inch
from womens import womens_measurements, bodice

CALICO = ("calico / muslin (cheap plain-weave cotton), an old bed sheet, or any firm woven cotton", 1120)

# (where to look, what you see, correction key or None, which way + how much)
FIT_TOP = [
    ("Chest line", "drag lines pulling across the chest or back; the fronts won't meet on the CF line",
     "chest_ease", "+ the gap at the CF x 2, plus 10-20 mm"),
    ("Chest line", "loose folds hanging below the arms", "chest_ease", "- the pinched-out fold x 2"),
    ("Shoulders", "diagonal drag lines from the side of the neck toward the underarm",
     "shoulder_slope", "+5 to +15 mm (sloping shoulders)"),
    ("Shoulders", "a fold lying across the upper back or chest just below the neck",
     "shoulder_slope", "-5 to -15 mm (square shoulders)"),
    ("Shoulder seam", "ends past the shoulder bone (or short of it)", "shoulder_width",
     "- (or +) twice the distance from the seam end to the bone"),
    ("Armhole", "cuts into the armpit", "armhole_depth", "+10 mm"),
    ("Armhole", "lifting the arms lifts the whole muslin", "armhole_depth", "-10 mm"),
    ("Neckline", "tight at the base of the neck, or stands away from it", "neck_size", "+10 / -10 mm"),
    ("Back", "horizontal folds at the small of the back", "back_waist", "- the fold depth x 2"),
    ("Waist line", "pulls over the tummy, the hem rides up at the front", "waist_ease", "+20 to +40 mm"),
    ("Sleeve", "the hem is above or below the wrist bone", "sleeve_length", "+/- the difference"),
    ("Sleeve", "tight round the upper arm (pinch less than 25 mm of fabric)", "bicep_room", "+20 mm"),
    ("Hem", "longer or shorter than you like your tops", "top_length", "+/- the difference"),
    ("Vertical balance lines", "swing toward the front or back instead of hanging plumb", None,
     "the shoulder slope or back length is off: try the shoulder and back corrections first"),
]
FIT_BODICE = [
    ("Bust line", "drag lines across the bust; CB won't close on the stitch line", "chest_ease",
     "+ the CB gap x 2, plus 10 mm"),
    ("Bust dart", "the dart points above or below the bust point, or is too short / long", None,
     "measure Bust depth and Bust point to bust point again (Measurements page)"),
    ("Bust line", "fabric collapses into hollow folds above the bust", None,
     "High bust is probably too small: measure it again"),
    ("Shoulders", "diagonal drag lines from the neck toward the underarm", "shoulder_slope", "+5 to +15 mm"),
    ("Shoulders", "a fold lying across the upper chest", "shoulder_slope", "-5 to -15 mm"),
    ("Shoulder seam", "ends past (or short of) the shoulder bone", "shoulder_width",
     "- (or +) twice the distance"),
    ("Armhole", "cuts into the armpit, or gapes", "armhole_depth", "+10 mm / -10 mm"),
    ("Waist line", "tight at the waist, or the waist line sits too high", "waist_ease",
     "+ what you let out x 4 (each side seam front and back)"),
    ("Back", "horizontal folds at the small of the back", "back_waist", "- the fold depth x 2"),
    ("Hip line", "pulls across the hips, the hem rides up", "hip_ease", "+ what you let out x 4"),
    ("Sleeve", "the hem is above or below the wrist bone", "sleeve_length", "+/- the difference"),
    ("Sleeve", "tight round the upper arm", "bicep_room", "+20 mm"),
    ("Neckline", "tight, or stands away from the neck", "neck_size", "+10 / -10 mm"),
]
FIT_PANTS = [
    ("Crotch", "the seam pulls up into the crotch; the waist is pulled down at CB when you sit",
     "rise", "+10 to +20 mm"),
    ("Crotch", "the crotch hangs low; folds under the seat", "rise", "-10 to -20 mm"),
    ("Seat line", "drag lines across the seat or thighs; side seams swing back", "seat_ease",
     "+ what you let out x 4"),
    ("Seat line", "loose folds below the seat", "seat_ease", "- the pinched-out fold x 2"),
    ("Waist", "too tight or too loose at the waist line", None,
     "change Pants waist on the Measurements page by the difference"),
    ("Back waist", "gapes at CB above the seat", None, "Pants waist is too big: measure it again"),
    ("Knee / hem", "the legs are too long or short", "leg_length", "+/- the difference"),
    ("Crease lines", "twist round the leg instead of hanging straight", None,
     "check the hip and seat measurements; tell-tale of a very full seat or thighs"),
]


def _bal(pc, pts, label, at, rot=0, size=10):
    """A balance line + its label on a piece."""
    pc.lines.append(([np.asarray(p, float) for p in pts], "balance"))
    pc.texts.append((np.asarray(at, float), label, size, rot))


def _fit_steps(G, sew_pieces, closing):
    G.prep = ["Seam allowances as marked (15 mm on most edges). Cheap calico is fine: this is a test.",
              "Copy every BALANCE LINE (the long dash-dot lines) onto the RIGHT side of the fabric with a "
              "felt pen: they are what you read when you try it on.",
              "Set the machine to its longest straight stitch (4-5 mm): basting is quick to unpick when "
              "you let a seam out."]
    G.step("Mark and staystitch",
           ["Draw the balance lines on every piece with a felt pen, ruler-straight. Mark the notches.",
            "Staystitch the curved edges (neckline, armholes, crotch) 10 mm from the edge so they don't "
            "stretch while you try it on."], show=sew_pieces)
    return G


def _write_fitting(G, table, intro):
    G.fitting = table
    G.fitting_intro = intro


# ================================================================== TOP (men's / unisex)

def make_muslin_top(m):
    g = dict(block(m, "shirt"), side_up=0.0, hip_extra=0.0)              # (no shirt tail, no pleat)
    b = body_block(m, g)
    G = Garment("muslin_top", "Fitting muslin: top", "M", {"self": CALICO},
                "A quick test top in calico with the button-up shirt's ease: back, fronts and long "
                "sleeves, no collar or cuffs. Baste it, pin the fronts closed on the CF line, read the "
                "balance lines, then enter what you find as fit corrections.")
    T = G.title.upper()
    SA, NSA, HEM, CFSA = 15.0, 10.0, 20.0, 25.0
    hy, wy, sd, xb, xf = b["hy"], b["wy"], b["sd"], b["xb"], b["xf"]
    fd = max(10.0, b["front_drop"])
    hipy = wy + hip_depth(m)

    # ---- back on the fold
    sxb = b["side_x"](xb, hy)
    o = Outline(b["nape"])
    o.to(P(0, hy), 0, "cb")
    o.to(P(sxb, hy), HEM, "hem")
    o.to(b["ub"], SA, "side")
    o.path(list(reversed(b["back_arm"])), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 1, "fold")], fold=[(b["nape"], P(0, hy))]))
    bk.notch(P(xb + (sxb - xb) * (wy - sd) / (hy - sd), wy), "A")
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    side_b = lambda y: xb + (sxb - xb) * (y - sd) / (hy - sd)
    _bal(bk, [P(0, sd), b["ub"] + P(-3, 0)], "CHEST LINE - level", P(25, sd - 8))
    _bal(bk, [P(0, b["ab"][1]), b["ab"]], "ACROSS BACK", P(25, b["ab"][1] - 8), size=9)
    _bal(bk, [P(0, wy), P(side_b(wy) - 3, wy)], "WAIST LINE - level", P(25, wy - 8))
    if hipy < hy - 30:
        _bal(bk, [P(0, hipy), P(side_b(hipy) - 3, hipy)], "HIP LINE - level", P(25, hipy - 8))
    vx = min(140.0, xb * 0.45)
    _bal(bk, [P(vx, 60), P(vx, hy - 25)], "PLUMB LINE - hangs straight", P(vx + 10, sd + 140), rot=-90)
    bk.lines.append(([P(0, hy), P(sxb, hy)], "fold"))
    bk.grain = (P(vx * 0.5 + 10, sd + 60), P(vx * 0.5 + 10, hy - 80))
    bk.label_at = P(xb * 0.6, (sd + wy) / 2)

    # ---- fronts: CF with a wide allowance to pin closed
    sxf = b["side_x"](xf, hy)
    hem_y = lambda x: hy + fd * (1 - x / sxf)
    o = Outline(P(0, b["fnd"]))
    o.to(P(0, hem_y(0)), CFSA, "cf")
    o.to(P(sxf, hy), HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 2, "pair")]))
    fr.notch(P(xf + (sxf - xf) * (wy - sd) / (hy - sd), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    side_f = lambda y: xf + (sxf - xf) * (y - sd) / (hy - sd)
    fr.lines.append(([P(0, b["fnd"] + 4), P(0, hem_y(0) - 4)], "cf"))
    fr.texts.append((P(8, b["fnd"] + 60), "CF - PIN CLOSED HERE", 11, -90))
    _bal(fr, [P(0, sd), b["uf"] + P(-3, 0)], "CHEST LINE - level", P(40, sd - 8))
    _bal(fr, [P(0, wy), P(side_f(wy) - 3, wy)], "WAIST LINE - level", P(40, wy - 8))
    if hipy < hy - 30:
        _bal(fr, [P(0, hipy), P(side_f(hipy) - 3, hipy)], "HIP LINE - level", P(40, hipy - 8))
    vx = min(xf * 0.45, b["af"][0] - 40)
    _bal(fr, [P(vx, b["fnd"] + 30), P(vx, hy - 25)], "PLUMB LINE - hangs straight", P(vx + 10, sd + 140),
         rot=-90)
    fr.lines.append(([P(0, hem_y(0)), P(sxf, hy)], "fold"))
    fr.grain = (P(vx + 40, sd + 60), P(vx + 40, hy - 80))
    fr.label_at = P(xf * 0.62, (sd + wy) / 2)
    fr.info = ["pin the two fronts together on the CF lines"]

    # ---- sleeve: long, no cuff, with bicep / elbow / centre lines
    B = m["bicep"] + 100
    SL = m["sleeve"] + 25 - g["sh_ext"]
    s = sleeve_base(b, B, m["wrist"] + 110, SL, 10.0)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, HEM, [("self", 2, "pair")], elbow=True))
    _bal(sl, [P(0, 12), P(0, s["SL"] - 15)], "CENTRE - hangs straight", P(10, s["CH"] + 80), rot=-90)

    G.check("muslin shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("muslin side seam back vs front", bk.edge_len("side"), fr.edge_len("side"), 2)
    G.check("muslin sleeve cap vs armhole + 10 ease", s["cap_len"], b["ah"] + 10, 2)
    G.finished = [("chest", b["Cf"]), *check_hips(G, "muslin top", b, g), ("length, back neck to hem", hy - 20),
                  ("sleeve length from shoulder", s["SL"]), ("armhole", b["ah"])]
    G.notions = ["thread in a contrasting colour (easy to unpick)", "a felt pen", "safety pins or pins",
                 "a helper for the back"]
    _fit_steps(G, [bk, fr, sl], "fronts")
    G.step("Baste the body",
           ["Fronts to the back at the shoulders and side seams, right sides together, A notches matching. "
            "Long stitches, no backstitching. Press the seams open."],
           sew=[[(fr, "shoulder"), (bk, "shoulder")], [(fr, "side"), (bk, "side")]])
    G.step("Baste the sleeves in",
           ["Sew each sleeve's underarm seam. Pin %s into the armhole: D to the shoulder seam, B to the front, "
            "C to the back; ease the 10 mm of cap fullness between B and C; baste." % sl.ref],
           sew=[[(sl, "underarm front"), (sl, "underarm back")], [(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
    G.step("Try it on and read it",
           ["Put it on over a thin T-shirt. Lap the fronts and pin them together exactly on the two CF lines "
            "from the neck down. Stand relaxed in front of a mirror (a phone photo from the front, side and "
            "back helps).",
            "Read it top to bottom with the fitting table below. Pin out folds, unpick and let out what "
            "pulls, and measure what you changed: those numbers are your fit corrections."],
           show=[bk, fr, sl])
    _write_fitting(G, FIT_TOP, "Check in this order: shoulders first (they hold everything else up), then "
                   "the chest, the armholes, the back, the waist and the sleeves.")
    return G


# ================================================================== BODICE (women's)

def make_muslin_bodice(m):
    w = womens_measurements(m)
    g = block(w, "dress")
    G = Garment("muslin_bodice", "Fitting muslin: bodice", "F", {"self": CALICO},
                "A quick test bodice in calico with the shift dress's ease and bust darts, to the hip, with "
                "long sleeves. Baste it, have a helper pin the centre back closed, read the balance lines, "
                "then enter what you find as fit corrections.")
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 20.0
    tmp = body_block(w, g)
    hem_y = tmp["wy"] + w["waist_hip"] + 30.0
    bk, fr, b, d = bodice(G, T, w, g, hem_y, 0.0, SA, NSA, HEM, back_cb="seam")
    sd, wy, hipy, gd = d["sd"], d["wy"], d["hipy"], d["gdart"]
    apx, apy = w["apex_span"] / 2, w["apex_depth"]
    # back: chest, hip, plumb (the bodice already draws the waist)
    _bal(bk, [P(0, sd), P(b["xb"] - 3, sd)], "CHEST LINE - level", P(25, sd - 8))
    if hipy < hem_y - 10:
        _bal(bk, [P(0, hipy), P(x_at_y(d["sb"], hipy) - 3, hipy)], "HIP LINE - level", P(25, hipy - 8))
    vx = b["xb"] * 0.45
    _bal(bk, [P(vx, 50), P(vx, hem_y - 25)], "PLUMB LINE - hangs straight", P(vx + 10, sd + 120), rot=-90)
    bk.lines.append(([b["nape"], P(0, hem_y - 4)], "cf"))
    bk.texts.append((P(8, 80), "CB - PIN CLOSED HERE", 11, -90))
    # front: bust line through the bust point, hip, plumb through the bust point
    yb = apy if apy < d["U"][1] - 15 else d["U"][1] - 15
    # a full bust can sit above the underarm: then the line ends at the armhole
    xe = x_at_y(d["sf"], yb) if yb > sd + 1 else x_at_y(b["front_arm"], yb)
    _bal(fr, [P(0, yb), P(xe - 3, yb)], "BUST LINE - level", P(apx + 22, yb - 8))
    if hipy < hem_y - 10:
        _bal(fr, [P(0, hipy + gd), P(x_at_y(d["sf"], hipy) - 3, hipy + gd)], "HIP LINE - level",
             P(25, hipy + gd - 8))
    _bal(fr, [P(apx, b["fnd"] + 40), P(apx, hem_y + gd - 25)], "PLUMB LINE through the bust point",
         P(apx + 10, apy + 60), rot=-90)
    B = w["bicep"] + 55
    s = sleeve_base(b, B, w["wrist"] + 90, w["sleeve"] + 10, 25.0)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, HEM, [("self", 2, "pair")], elbow=True))
    _bal(sl, [P(0, 12), P(0, s["SL"] - 15)], "CENTRE - hangs straight", P(10, s["CH"] + 80), rot=-90)

    G.check("bodice muslin shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("bodice muslin side seam back vs front (dart closed)", bk.edge_len("side"), fr.edge_len("side"), 3)
    G.check("bodice muslin dart legs equal", plen([d["U"], d["tip"]]), plen([d["L"], d["tip"]]), 3)
    G.check("bodice muslin sleeve cap vs armhole + 25", s["cap_len"], b["ah"] + 25, 2)
    G.finished = [("bust", b["Cf"]), ("waist", 2 * (d["xwb"] + d["xwf"])), ("hip", 2 * (d["xhb"] + d["xhf"])),
                  ("length, back neck to hem", hem_y - 20), ("sleeve length from shoulder", s["SL"])]
    G.notions = ["thread in a contrasting colour", "a felt pen", "pins", "a helper to pin the back closed"]
    _fit_steps(G, [bk, fr, sl], "back")
    G.step("Darts, shoulders, side seams",
           ["Baste the bust darts on %s (fold the legs together, sew to the tip). Baste the backs to the front "
            "at the shoulders and side seams, A notches matching. Leave the CB open." % fr.ref],
           sew=[[(fr, "dart mouth")], [(fr, "shoulder"), (bk, "shoulder")], [(fr, "side"), (bk, "side")]])
    G.step("Baste the sleeves in",
           ["Sew each underarm seam, then set %s into the armhole: D to the shoulder seam, B front, C back, "
            "easing the cap." % sl.ref],
           sew=[[(sl, "underarm front"), (sl, "underarm back")], [(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
    G.step("Try it on and read it",
           ["Put it on over the bra you'll wear. Your helper laps the backs and pins them exactly on the two "
            "CB lines, neck to hem.",
            "Read it top to bottom with the fitting table below; pin out folds, let out what pulls, and "
            "measure what you changed."], show=[bk, fr, sl])
    _write_fitting(G, FIT_BODICE, "Check the shoulders first, then the bust (darts pointing at the bust "
                   "point), the waist and hips, then the sleeves.")
    return G


# ================================================================== TROUSERS

def make_muslin_pants(m):
    D = trouser_draft(m)
    G = Garment("muslin_pants", "Fitting muslin: trousers", "Q", {"self": (CALICO[0], 1450)},
                "The trouser legs in calico, no pockets or fly: the CF is left open at the top and pinned "
                "closed. Baste it, tie a ribbon round the waist, read the balance lines, then enter what "
                "you find as fit corrections.")
    T = G.title.upper()
    G.ease_ref["seat"] = dict(y=D["yh"], ease=D["SE0"])
    SA, WSA, CBSA, HEM = 15.0, 10.0, 25.0, 30.0
    ycl, yh, yk, yhem, Hf, xc = D["ycl"], D["yh"], D["yk"], D["yhem"], D["Hf"], D["xc"]
    side, crotch, inseam_f = D["side"], D["crotch"], D["inseam_f"]
    o = Outline(D["side_w"])
    o.path(side, SA, "side")
    o.to(P(D["hem_fx"], yhem), HEM, "hem")
    o.path(list(reversed(inseam_f)), SA, "inseam")
    o.path(list(reversed(crotch)), SA, "crotch")
    o.to(D["cf_w"], SA, "crotch")
    fr = G.add(Piece.build(T, "FRONT", o, WSA, [("self", 2, "pair")], close_edge="waist"))
    for y, t in ((yh, "SEAT LINE - level"), (ycl, "CROTCH LINE - level"), (yk, "KNEE LINE - level")):
        x1 = min(x_at_y(inseam_f, y) if y >= ycl else Hf, Hf + D["ext_f"])
        _bal(fr, [P(x_at_y(side, y, last=False) + 3, y), P(x1 - 3, y)], t, P(x_at_y(side, y, last=False) + 20,
                                                                               y - 8))
    _bal(fr, [P(xc, 15), P(xc, yhem - 15)], "CREASE / PLUMB - hangs straight", P(xc + 10, ycl + 160), rot=-90)
    fr.notch(P(Hf, 205), "Z")
    fr.texts.append((P(Hf - 150, 120), "OPEN ABOVE Z: PIN", 11, 0))
    fr.notch(P(x_at_y(side, yk, last=False), yk), "K")
    fr.notch(P(x_at_y(inseam_f, yk), yk), "J")
    fr.grain = (P(xc - 40, ycl + 300), P(xc - 40, yhem - 200))
    fr.label_at = P(xc - 30, ycl + 480)

    sideb, inseamb, seat = D["sideb"], D["inseamb"], D["seat"]
    o = Outline(D["side_wb"])
    o.path(sideb, SA, "side")
    o.to(P(inseamb[-1][0], yhem), HEM, "hem")
    o.path(list(reversed(inseamb)), SA, "inseam")
    o.path(list(reversed(seat)), CBSA, "seat seam")
    bk = G.add(Piece.build(T, "BACK", o, WSA, [("self", 2, "pair")], close_edge="waist"))
    xcb, Hb, slope = D["xcb_"], D["Hb"], D["slope"]
    for y, t in ((yh, "SEAT LINE - level"), (ycl, "CROTCH LINE - level"), (yk, "KNEE LINE - level")):
        x1 = x_at_y(inseamb, y) if y >= ycl + D["drop"] else Hb + slope * (y - yh)
        _bal(bk, [P(x_at_y(sideb, y, last=False) + 3, y), P(x1 - 3, y)], t,
             P(x_at_y(sideb, y, last=False) + 20, y - 8))
    _bal(bk, [P(xcb, 40), P(xcb, yhem - 15)], "CREASE / PLUMB - hangs straight", P(xcb + 10, ycl + 180), rot=-90)
    wdir = unit(D["cb_w"] - D["side_wb"])
    dn = np.array([-wdir[1], wdir[0]])
    if dn[1] < 0:
        dn = -dn
    dc = D["side_wb"] + wdir * (float(np.hypot(*(D["cb_w"] - D["side_wb"]))) / 2)
    tip = dc + dn * 110
    bk.lines.append(([dc - wdir * D["dart"] / 2, tip, dc + wdir * D["dart"] / 2], "dart"))
    bk.texts.append((tip + P(6, 10), "DART", 11, 0))
    bk.notch(P(x_at_y(sideb, yk, last=False), yk), "K")
    bk.notch(P(x_at_y(inseamb, yk), yk), "J")
    bk.grain = (P(xcb - 40, ycl + 300), P(xcb - 40, yhem - 200))
    bk.label_at = P(xcb - 30, ycl + 480)
    bk.info = ["dart %.0f x 110" % D["dart"]]

    G.check("trouser muslin side seam front vs back", fr.edge_len("side"), bk.edge_len("side"), 8)
    G.check("trouser muslin inseam front - back (back 0-10 shorter, stretched)",
            fr.edge_len("inseam") - bk.edge_len("inseam"), 5.0, 6.0)
    G.finished = [("waist", D["W"]), ("seat", D["S"] + D["SE"]), *check_legs(G, "trouser muslin", D, m, THIGH_EASE), ("inseam", yhem - ycl),
                  ("outseam to the waist seam", yhem)]
    G.notions = ["thread in a contrasting colour", "a felt pen", "pins",
                 "a 25 mm ribbon or elastic to tie round the waist"]
    _fit_steps(G, [fr, bk], "CF")
    G.step("Darts and leg seams",
           ["Baste the back darts. Sew each front to its back at the side seam and the inseam (K and J notches "
            "matching): two legs."],
           sew=[[(fr, "side"), (bk, "side")], [(fr, "inseam"), (bk, "inseam")]])
    G.step("Crotch seam",
           ["Turn one leg right side out and slip it inside the other, right sides together. Baste the "
            "crotch seam from the back waist round to the Z notch at the front; leave the front open above Z."],
           sew=[[(fr, "crotch"), (bk, "seat seam")]])
    G.step("Try them on and read them",
           ["Put them on, pin the front closed above Z on the stitch line, and tie the ribbon round your waist "
            "on the waist seam line. Stand, then sit, then climb a step.",
            "Read them with the fitting table below; let out or pin out and measure what you changed."],
           show=[fr, bk])
    _write_fitting(G, FIT_PANTS, "Check the crotch depth first (it moves everything else), then the seat, "
                   "the waist, and the length.")
    # 3D seam-graph hints: the back is a few mm shorter at the inseam; the crotch
    # seam runs from the back waist to the front one, each rise sewn to the other leg's own
    G.seam3d(fr, "inseam", bk, "inseam", mode="stretch")
    G.seam3d(fr, "crotch", mode="self_copies")
    G.seam3d(bk, "seat seam", mode="self_copies")
    return G


MUSLINS = ["muslin_top", "muslin_bodice", "muslin_pants"]
womens.WOMENS.append("muslin_bodice")   # drafted from the women's measurements (bust, darts)

garments.BUILDERS.update({
    "muslin_top": make_muslin_top,
    "muslin_bodice": make_muslin_bodice,
    "muslin_pants": make_muslin_pants,
})
