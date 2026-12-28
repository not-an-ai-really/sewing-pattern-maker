#!/usr/bin/env python3
"""
garments.py — the wardrobe's garments, each drafted from ONE shared body block
(drafting.body_block) so shoulders, armholes, collars and sleeves agree across garments.

  tee         knit crew-neck T-shirt, short sleeves, self neckband
  shirt       button-up shirt: back yoke + box pleat, grown-on button band, collar on a
              stand, long sleeves with bound plackets, pleats and barrel cuffs, chest pocket
  pants       flat-front trousers: slant pockets, zip fly, back welt pockets, 2-piece
              waistband (CB seam, so it can be let out), belt loops
  vest        zip-front vest, stand-up collar, flapped patch pockets + chest pocket
  jacket      button-front chore jacket, point collar, patch pockets, unlined (facings)
  sport_coat  2-button sport coat: back / side panel / front, notched lapel, 2-piece sleeve
              with cuff vent, jetted flap pockets, chest welt, centre vent, full lining

Every builder returns a drafting.Garment: pieces (with named edges + lettered notches),
seam-length checks, finished measurements, notions, and the numbered sewing steps.
Notch letters are per garment: the same letter on two pieces = sew those points together.
"""
import math

import numpy as np

from drafting import (ARMHOLE_NOTCH_FRAC, THIGH_BELOW, THIGH_EASE, THIGH_EASE_JEANS, check_hips, check_legs, crotch_room, fit_legs, hip_level, leg_width, P, unit, cubic, catmull, plen, point_at, x_at_y, split_at_y, rot,
                      hline_inside, rect, rounded_rect_bottom, mirror_x, Outline, Piece,
                      Garment, GARMENT_BLOCK, body_block, armhole_notch, sleeve_base,
                      one_piece_sleeve, two_piece_sleeve, puffed, belled, MM_PER_IN, block, fit_inside, PLACE_MIN,
                      sleeve_size, SLEEVE_WORDS, finish)
from fit import scaled_ease, extra
import design
import linings

IN = MM_PER_IN


def inch(mm):
    return "%.0f mm (%.1f in)" % (mm, mm / IN)


def stock_zip(mm, sizes):
    """Shortest stock zip (inches) at least `mm` long."""
    for s in sizes:
        if s * IN >= mm - 3:
            return s
    return sizes[-1]


def patch_pocket(T, name, w, h, r, top, cuts, info=()):
    """Patch pocket with a fold-over top facing (`top` mm above the fold line)."""
    o = Outline(P(0, -top))
    o.to(P(w, -top), 0, "facing top")
    o.to(P(w, 0), 10, "edge")
    o.path(rounded_rect_bottom(w, h, r)[1:], 10, "edge")
    pc = Piece.build(T, name, o, 10, cuts, close_edge="edge",
                     info=["top %.0f mm folds to the inside" % top] + list(info))
    pc.lines.append(([P(0, 0), P(w, 0)], "fold"))
    pc.texts.append((P(8, -8), "FOLD LINE", 10, 0))
    pc.grain = (P(w * 0.25, 15), P(w * 0.25, h - 30))
    pc.label_at = P(w / 2 + 15, h * 0.5)
    return pc


def pocket_flap(G, T, name, w, depth, r, grain, label_at, interfaced=True):
    """A pocket flap, drafted once for every garment (IMPROVEMENTS.md, 24): w wide (the
    pocket + 10 mm), depth deep, its bottom corners rounded r; 10 mm all round; cut 4 (2 per
    flap), one of each pair interfaced. It is sewn on a FLAP LINE drawn on the front by the
    garment, which says how (FLAP_HOW)."""
    fl = rounded_rect_bottom(w, depth, r)
    cuts = [("self", 4, "two")] + ([("interfacing", 2, "two")] if interfaced else [])
    pc = G.add(Piece(T, name, fl, [10] * len(fl), cuts, edges=["top"] + ["edge"] * (len(fl) - 1),
                     info=["2 per flap; one interfaced"] if interfaced else ["2 per flap"]))
    pc.grain = grain
    pc.label_at = label_at
    return pc


FLAP_HOW = ["Sew %s pieces in pairs, right sides together, round the sides and bottom at 10 mm; "
            "leave the top open. Trim, notch the curves, turn, press, topstitch 6 mm.",
            "Lay each flap upside down above its pocket (right side to the front, raw edge on "
            "the FLAP LINE, flap pointing up), stitch at 10 mm, trim to 5 mm, fold the flap "
            "down and topstitch 8 mm from the fold to enclose the raw edge."]


def rect_piece(T, name, w, h, cuts, sa=10.0, info=None, fold_line=None, vertical=None,
               edges=("top", "end", "bottom", "end")):
    pc = Piece(T, name, rect(0, 0, w, h), [sa] * 4, cuts, edges=list(edges), info=info)
    if fold_line is not None:
        pc.lines.append(([P(0, fold_line), P(w, fold_line)], "fold"))
    vertical = h > w if vertical is None else vertical
    pc.grain = (P(15, 15), P(15, h - 15)) if vertical else (P(15, h * 0.25), P(w - 15, h * 0.25))
    pc.label_at = P(w / 2, h / 2)
    if vertical and w < 120:
        pc.label_rot = -90
    return pc


LEG_WORDS = {"slim": "slim legs", "wide": "wide legs", "flared": "legs flared from the knee"}
NECK_WORDS = {"crew": "Crew-neck", "scoop": "Scoop-neck", "v": "V-neck"}


def stretches_along(bd, at=0.9):
    """A knit gives across its grain: a band that is stretched on is cut with the grain ACROSS it. at: where its arrow stands (0 to 1)."""
    x, y = max(p[0] for p in bd.seam), max(p[1] for p in bd.seam)
    e = min(15.0, 0.12 * y)
    bd.grain = (P(x * at, e), P(x * at, y - e))
    return bd


# ------------------------------------------------------------------ shared parts: sleeve ends
# (IMPROVEMENTS.md, 24) a top takes the sleeves design.TAKES says; one drafting of each kind

CUFF_H, CUFF_UNDER, CUFF_PLEATS = 60.0, 20.0, 30.0     # barrel cuff: height, underlap, two 15 mm pleats
BAND_H = 40.0                                          # finished height of a sleeve band
PUFF_H = 22.0                                          # the same of a puff sleeve's
FULLEST = 690.0                                        # a full sleeve is no wider than this: a pair is cut from folded cloth up to 150 cm wide


def sleeve_with_end(G, T, b, m, kind, arm, widths, short_len, B, cap_ease, SA, HEM, cuts, elbow=False,
                    knit=False):
    """A one-piece sleeve of any kind a top takes: short / three-quarter / long, hemmed
    (drafting.sleeve_size); long with a buttoned cuff ("long_cuff": the shirt's placket slit
    and binding, two pleats, a barrel CUFF); long with a band ("long_band": a folded SLEEVE
    BAND with no opening, that slips over the hand; a woven sleeve is gathered into it, a
    knit band is stretched onto the sleeve; knit = how far the knit stretches, 0.35 for 35%).
    Woven ones besides: "puff", short, gathered at the cap (drafting.puffed) and into a narrow band round the upper
    arm; "bell", long, flared from the elbow (drafting.belled); "bishop", long, full below and gathered into a band.
    arm: the garment's full sleeve length; the cuff
    or band takes its height off the sleeve. Returns (sleeve, sleeve base, end): end is None
    for a hemmed sleeve, else what sleeve_end_steps() and the finished list need."""
    if kind == "long_cuff":
        cuff_c = m["wrist"] + 80
        Wc, SL = cuff_c + CUFF_PLEATS, arm - CUFF_H
        s = sleeve_base(b, B, Wc, SL, cap_ease)
        sl = G.add(one_piece_sleeve(T, s, SA, SA, 10.0, cuts, elbow=elbow))
        sx = Wc / 4                                  # placket slit, back half
        sl.lines.append(([P(sx, SL), P(sx, SL - 130)], "slit"))
        sl.texts.append((P(sx + 5, SL - 135), "PLACKET SLIT 130", 11, -90))
        for k, x0 in enumerate((sx - 35, sx - 70)):
            for x in (x0, x0 + 15):
                sl.lines.append(([P(x, SL), P(x, SL - 30)], "dart"))
            sl.texts.append((P(x0 - 4, SL - 36), "PLEAT", 9, 0))
        sl.texts = [t for t in sl.texts if t[1] != "HEM LINE"] + [(P(-60, SL - 8), "CUFF SEAM", 12, 0)]
        sl.info.append("pleats fold toward the slit; slit on the BACK half")
        cw = cuff_c + CUFF_UNDER
        cuff = G.add(rect_piece(T, "CUFF", cw, CUFF_H, [("self", 4, "two"), ("interfacing", 2, "two")],
                                edges=("sleeve edge", "end", "outer", "end"), vertical=False,
                                info=["finished %.0f x %.0f mm; outer cuffs interfaced" % (cw, CUFF_H)]))
        cuff.holes.append((P(5, CUFF_H / 2), P(20, CUFF_H / 2)))
        cuff.buttons.append((P(cw - 10, CUFF_H / 2), 5.5))
        cuff.label_at = P(cw * 0.5, CUFF_H * 0.45)
        pl = G.add(rect_piece(T, "PLACKET BINDING", 2 * 130 + 20, 40, [("self", 2, "two")], sa=0.0,
                              vertical=False, info=["no extra SA: fold lines at 10 / 20 / 30 mm"]))
        for y in (10, 20, 30):
            pl.lines.append(([P(0, y), P(280, y)], "fold"))
        pl.label_at = P(140, 22)
        G.seam3d(pl, "top", place=sl)
        G.check("%s cuff = sleeve hem - pleats + underlap" % G.key.replace("_", " "), cw,
                Wc - CUFF_PLEATS + CUFF_UNDER, 0.5)
        return sl, s, dict(kind=kind, sl=sl, cuff=cuff, pl=pl, cuff_c=cuff_c, SL=SL, length=SL + CUFF_H)
    if kind in ("puff", "bishop"):
        if kind == "puff":
            high, band = PUFF_H, m["bicep"] + 45.0
            s = sleeve_base(b, B, B, short_len - high + 15.0, cap_ease)
            s = puffed(s, max(50.0, min(0.42 * m["bicep"], FULLEST - s["B"])), 28.0)
            s["Wc"] = s["B"]
        else:
            high, band = BAND_H, max(m["wrist"] + 110.0, 250.0)
            s = sleeve_base(b, B, B, arm - high + 25.0, cap_ease)      # (25 mm longer: it falls over the band)
            s["Wc"] = min(max(FULLEST, s["B"]), max(1.75 * band, s["B"] + 50.0))
        SL = s["SL"]
        sl = G.add(one_piece_sleeve(T, s, SA, SA, 10.0, cuts, elbow=elbow))
        sl.texts = [t for t in sl.texts if t[1] != "HEM LINE"] + [(P(-60, SL - 8), "BAND SEAM", 12, 0)]
        bd = G.add(rect_piece(T, "SLEEVE BAND", band, 2 * high, [("self", 2, "two")], edges=("sleeve edge", "end", "sleeve edge", "end"),
                              fold_line=high, vertical=False, info=["fold lengthwise; the ends sew into a ring"]))
        bd.notch(P(band / 2, 0), "U")
        bd.notch(P(band / 2, 2 * high), "U")
        G.seam3d(bd, "end", mode="within_runs")
        G.seam3d(bd, "sleeve edge", sl, "hem", mode="stretch")
        G.seam3d(bd, "sleeve edge", mode="closed")
        G.seam3d(sl, "hem", mode="closed")
        words = G.key.replace("_", " ")
        if kind == "puff":
            G.check("%s sleeve cap without its gathers = the plain cap" % words, sl.edge_len("cap") - s["full"], s["cap_len"], 1)
            G.check_min("%s sleeve cap: what is gathered between B and C, to the armhole there (at least 1.25)" % words,
                        s["gather"][0] / s["gather"][1], 1.25)
            G.check_min("%s sleeve band round the upper arm (mm)" % words, band, m["bicep"] + 35)
        else:
            G.check_min("%s sleeve band slips over the hand (mm)" % words, band, m["wrist"] + 74.5)
        G.check_min("%s sleeve end gathered into its band (at least 1.2)" % words, s["Wc"] / band, 1.2)
        return sl, s, dict(kind=kind, sl=sl, band=bd, band_len=band, knit=False, SL=SL, length=SL + high)
    if kind == "bell":
        s = sleeve_base(b, B, B - 35.0, arm, cap_ease)
        s = belled(s, s["B"] - 35.0, min(max(FULLEST - 40.0, s["B"]), 1.5 * s["B"]))
        return G.add(one_piece_sleeve(T, s, SA, SA, HEM, cuts, elbow=False)), s, None
    if kind == "long_band":
        # woven: the band must slip over the hand, and the sleeve gathers 40 mm into it; knit:
        # the band is 80% of the sleeve end (stretched on) and must stretch over the hand, so
        # a firm knit gets a longer band and a wider sleeve end
        hand = m["wrist"] + 75.0
        if knit:
            band = max(0.8 * widths["long"], hand / (1.0 + float(knit)))
            Wc = band / 0.8
        else:
            band = max(m["wrist"] + 110, 250.0)
            Wc = band + 40.0
        SL = arm - BAND_H
        s = sleeve_base(b, B, Wc, SL, cap_ease)
        sl = G.add(one_piece_sleeve(T, s, SA, SA, 10.0, cuts, elbow=elbow))
        sl.texts = [t for t in sl.texts if t[1] != "HEM LINE"] + [(P(-60, SL - 8), "BAND SEAM", 12, 0)]
        bd = G.add(rect_piece(T, "SLEEVE BAND", band, 2 * BAND_H, [("self", 2, "two")],
                              edges=("sleeve edge", "end", "sleeve edge", "end"), fold_line=BAND_H, vertical=False,
                              info=["fold lengthwise; the ends sew into a ring" +
                                    ("; stretch runs along the band" if knit else "")]))
        if knit:
            stretches_along(bd)
        bd.notch(P(band / 2, 0), "U")
        bd.notch(P(band / 2, 2 * BAND_H), "U")
        G.seam3d(bd, "end", mode="within_runs")
        G.seam3d(bd, "sleeve edge", sl, "hem", mode="stretch")
        G.seam3d(bd, "sleeve edge", mode="closed")
        G.seam3d(sl, "hem", mode="closed")
        G.check_min("%s sleeve band slips over the hand (mm)" % G.key.replace("_", " "),
                    band * (1.0 + float(knit or 0.0)), hand - 0.5)
        return sl, s, dict(kind=kind, sl=sl, band=bd, band_len=band, knit=knit, SL=SL, length=SL + BAND_H)
    s = sleeve_base(b, B, *sleeve_size(kind, arm, widths, short_len), cap_ease)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, HEM, cuts, elbow=elbow))
    return sl, s, None


def cap_line(end, plain):
    """How a sleeve is set in: `plain`, but for one whose cap is gathered (sleeve_with_end's "puff")."""
    if not end or end["kind"] != "puff":
        return plain
    return ("Run two rows of long stitches over the sleeve cap between the B and C notches, 5 and 10 mm from the edge. Pin %s into the armhole right "
            "sides together: D to the shoulder seam, B to the front, C to the back; below B and C it lies flat. Pull up the stitches until the cap "
            "fits, spread the gathers evenly, and sew at 15 mm with the gathers on top. Press the allowance toward the sleeve: it holds the puff "
            "up." % end["sl"].ref)


def sleeve_end_steps(G, end, when, m=None):
    """The steps of a cuff or band: when="before" (cuff placket and pleats, sewn flat before
    the sleeve is set in) or "after" (the cuff or band, once the underarm seam is sewn)."""
    if not end:
        return
    sl = end["sl"]
    if end["kind"] == "puff" and when == "before":           # the gathers, for the 3D view: the lining's sleeve has them too
        for a in G.pieces:
            for b in G.pieces if "cap" in a.edges else ():
                if "armhole" in b.edges and ("LINING" in a.name) == ("LINING" in b.name):
                    G.seam3d(a, "cap", b, "armhole", mode="stretch")
    if end["kind"] == "long_cuff":
        cuff, pl = end["cuff"], end["pl"]
        if when == "before":
            G.step("Sleeve plackets",
                   ["Cut %s up the PLACKET SLIT line. Spread the slit into a straight line and sew one "
                    "long edge of a %s to it, right sides together, at 10 mm (the stitching only just "
                    "catches the top of the slit)." % (sl.ref, pl.ref),
                    "Press the binding over the allowance to the inside along its fold lines and "
                    "edgestitch it down. At the top, fold the front half of the binding to the inside "
                    "and stitch a small diagonal across the top of the placket."],
                   sew=[[(sl, "hem")]], show=[pl])
            G.step("Sleeve pleats",
                   ["Fold the two 15 mm PLEATS at the cuff edge toward the placket (each pair of lines "
                    "meets) and baste them at 8 mm. The cuff edge now measures %.0f mm plus the "
                    "placket underlap." % end["cuff_c"]],
                   sew=[[(sl, "hem")]])
        else:
            G.step("Cuffs",
                   ["Sew each cuff pair (one interfaced) right sides together along the ends and "
                    "outer edge at 10 mm; trim, turn, press.",
                    "Sew the PLAIN cuff's sleeve edge to the sleeve's wrong side at 10 mm, cuff ends "
                    "flush with the placket edges. Turn the interfaced cuff's edge under 10 mm, bring "
                    "it over the seam on the outside and edgestitch all around the cuff."],
                   sew=[[(cuff, "sleeve edge"), (sl, "hem")], [(cuff, "end"), (cuff, "outer")]])
    elif when == "after":
        bd = end["band"]
        G.step("Sleeve bands",
               ["Sew the ends of each %s right sides together at 10 mm into a ring and press the seam "
                "open. Fold it in half lengthwise, wrong sides together, raw edges matching." % bd.ref,
                ("Pin the band to the sleeve end on the right side, raw edges together, its seam on the "
                 "underarm seam and the U notch opposite; stretch the band to fit as you sew at 10 mm with "
                 "%s." % finish(m, "stretch")) if end["knit"] else
                ("Gather the sleeve end with two rows of long stitches until it is as long as the band. "
                 "Pin the band to it on the right side, raw edges together, its seam on the underarm seam "
                 "and the U notch opposite, and sew at 10 mm."),
                "Finish the allowances together and press them toward the sleeve."],
               sew=[[(bd, "end")], [(bd, "sleeve edge"), (sl, "hem")]])


# A top without sleeves (design.py, "none"): its armhole is its edge. The shoulder ends inside the shoulder bone; the underarm stays
# near the armpit, which lies 200 to 230 mm below the high shoulder point (body3d.py). The women's block is that high as it is; the
# T-shirt's hangs 45 to 65 mm lower, and its band takes ARM_BAND_H of the opening, at the shoulder too.
ARM_BAND_H = 18.0
NO_SLEEVES = {"tee": dict(sh_ext=-30.0 - ARM_BAND_H, sd_extra=-5.0), "blouse": dict(sh_ext=-15.0), "dress": dict(sh_ext=-15.0),
              "womens_shirt": dict(sh_ext=-20.0)}
ARM_SA = 10.0                                          # the armhole's allowance without sleeves, bound or banded


def without_sleeves(g, key):
    """The garment's block numbers (drafting.block) for an armhole that stays open."""
    return dict(g, **{k: g[k] + v for k, v in NO_SLEEVES[key].items()})


def armhole_band(G, T, b, stretch):
    """The folded knit band round an open armhole: a little shorter than it, so that it lies flat (longer in proportion than a
    neckband: an armhole that is drawn in cuts). Its seam lies at the underarm; B, D and C as on a sleeve."""
    r = min(0.94, neckband_ratio(stretch) + 0.05)
    w = r * b["ah"]
    bd = G.add(rect_piece(T, "ARMHOLE BAND", w, 2 * ARM_BAND_H, [("self", 2, "pair")], edges=("long edge", "end", "long edge", "end"),
                          fold_line=ARM_BAND_H, vertical=False, info=["fold lengthwise; the ends sew into a ring; stretch runs along the band"]))
    stretches_along(bd)
    f, k = b["front_ah"] / b["ah"], ARMHOLE_NOTCH_FRAC
    for x, letter, double in ((f * k, "B", False), (f, "D", False), (1 - (1 - f) * k, "C", True)):
        for y in (0, 2 * ARM_BAND_H):
            bd.notch(P(w * x, y), letter, double=double)
    G.seam3d(bd, "end", mode="within_runs")
    G.seam3d(bd, "long edge", mode="closed")
    G.check("%s armhole band = %.0f%% of the armhole" % (G.key.replace("_", " "), 100 * r), bd.edge_len("long edge") / 2, r * b["ah"], 1)
    return bd


def armhole_band_step(G, bd, fr, bk, m):
    G.step("Armhole bands",
           ["Sew the ends of each %s right sides together at 10 mm into a ring and press the seam open. Fold it in half lengthwise, wrong "
            "sides together, raw edges matching." % bd.ref,
            "Pin a band to the right side of each armhole, raw edges together: its seam on the side seam, D on the shoulder seam, B to the "
            "front, C to the back. It is shorter than the armhole: stretch the BAND, not the shirt, and sew at 10 mm with %s." % finish(m, "stretch"),
            "Press the allowance toward the shirt; optionally topstitch 6 mm from the seam."],
           sew=[[(bd, "end")], [(bd, "long edge"), (fr, "armhole"), (bk, "armhole")]])


def armhole_tape(b):
    """The shopping list's line for armholes that are bound to the inside."""
    each = b["ah"] + 40
    return ("%.1f m single-fold bias tape, 12 mm, for the armholes (or two bias strips of your own fabric, 32 mm wide and %.0f mm long)"
            % (2 * each / 1000 + 0.1, each))


def armhole_tape_step(G, fr, bk, L=None):
    """Open armholes faced with bias tape that is turned to the inside; a lining is caught in it."""
    G.step("Armholes",
           [L and "Lay the lining flat on the inside of the armholes, shoulder and side seams matching, and baste the edges together at 6 mm.",
            "Try it on first: where the front armhole stands away from the body, take the slack in at the side seam, tapering to nothing below "
            "it. Open one fold of the tape and pin it round the armhole, right sides together, raw edges matching, its ends "
            "overlapping 10 mm at the side seam. Sew at 10 mm; stretch the tape a little round the underarm curve.",
            "Trim to 5 mm and clip the curve. Turn the tape to the inside, roll the seam a hair inward so the tape does not show, press, "
            "and edgestitch its inner fold down."],
           sew=linings.armhole_sew(L, fr, bk) if L else [[(fr, "armhole")], [(bk, "armhole")]])


def added_patch_pockets(G, T, fr, x, y, w, h, n, name, where, top=30.0, r=14.0, m=None):
    """A patch pocket the standard design does not have: its placement on `fr`, the piece,
    and its own sewing step (so call this where that step belongs in the order). On a
    piece too small for it, it moves toward x = 0 and down, then gets smaller (fit_inside)."""
    q, c = fit_inside(fr.seam, lambda q: [p + P(q["x"], q["y"]) for p in rounded_rect_bottom(q["w"], q["h"], r)],
                      dict(x=x, y=y, w=w, h=h), [("x", min(x, 40.0)), ("y", y + 40), ("w", 0.75 * w), ("h", 0.8 * h)])
    x, y, w, h = q["x"], q["y"], q["w"], q["h"]
    G.check_min("%s inside %s (mm)" % (name.lower(), fr.name.lower()), c, PLACE_MIN)
    fin = [q + P(x, y) for q in rounded_rect_bottom(w, h, r)]
    fr.lines.append((fin + [fin[0]], "place"))
    fr.texts.append((P(x + 6, y + 24), name, 11, 0))
    pk = G.add(patch_pocket(T, name, w, h, r, top, [("self", n, "single" if n == 1 else "two")]))
    G.step(name.capitalize() + ("s" if n > 1 else ""),
           [pocket_how(m)[0] % (pk.ref if n == 1 else "each " + pk.ref), pocket_how(m)[1],
            "Pin %s on the %s placement %s and edgestitch the sides and bottom; reinforce the top "
            "corners with small triangles." % ("it" if n == 1 else "them", name, where)],
           sew=[[(pk, "edge")]], show=[fr])
    return pk


def pocket_how(m=None):
    """How to make a patch pocket, finished the way this machine can."""
    return ["%s the top edge of %%s. Fold the top facing to the RIGHT side along the fold "
            "line and stitch its sides at 10 mm; turn it right side out." % finish(m, "Seam"),
            "Press the remaining 10 mm allowances under (run a gathering stitch round the "
            "curves to ease them flat)."]


# ================================================================== T-SHIRT

def neckband_ratio(stretch):
    """Neckband length / neckline for a knit that stretches `stretch` % (100 mm -> 100 + s):
    a firm knit needs a longer band, a stretchy one a shorter band. 20% -> 0.90, 35% (a
    usual cotton jersey) -> 0.85, 60% and more -> 0.80."""
    s = max(20.0, min(60.0, float(stretch)))
    return 0.90 - (s - 20.0) / 15.0 * 0.05 if s <= 35.0 else 0.85 - (s - 35.0) / 25.0 * 0.05


def knit_neckband(G, T, b, fr, bk, stretch, fabric="self", name="NECKBAND"):
    """A folded knit neckband, a shared part (the T-shirt, the sweatshirt): half band on the
    fold at CF, seam at CB, shorter than the neckline so it hugs (neckband_ratio of the knit's
    stretch); Q notches halfway, and the neckline's own Q mark on the front (or the back).
    A V-neck's is on the fold at CB, and its ends are cut to the angle of the V: sewn together they
    are its mitre. It is stretched half as much, or the point would pucker.
    Returns (band, half neckline, ratio, half band length)."""
    NLh = plen(b["back_neck"]) + plen(b["front_neck"])
    nbr = neckband_ratio(stretch)
    bw, vee = 18.0, b.get("neckline") == "v"
    if vee:
        nbr = (1.0 + nbr) / 2
        Lh = nbr * NLh
        up = unit(b["front_neck"][-2] - b["front_neck"][-1])          # the V's edge, from its point: up[0] across, -up[1] up
        nip = bw * -up[1] / up[0]                                     # the band's free edge meets the middle this much further along
        o = Outline(P(Lh, 0))
        o.to(P(0, 0), 10.0, "long edge")
        o.path([P(nip, bw), P(0, 2 * bw)], 10.0, "cf end")
        o.to(P(Lh, 2 * bw), 10.0, "long edge")
        nb = G.add(Piece.build(T, name, o, 0.0, [(fabric, 1, "fold")], close_edge="cb", fold=[(P(Lh, 2 * bw), P(Lh, 0))],
                               info=["fold lengthwise; stretch runs along the band", "the pointed ends are the V's mitre"]))
    else:
        Lh = nbr * NLh
        nb = G.add(rect_piece(T, name, Lh, 2 * bw, [(fabric, 1, "fold")], sa=10.0,
                              edges=("long edge", "cb end", "long edge", "cf"), vertical=True,
                              info=["fold lengthwise; stretch runs along the band"]))
        nb.sa[3] = 0.0
        nb.fold = [(P(0, 2 * bw), P(0, 0))]
        nb.refresh()
    nb.lines.append(([P(nip if vee else 0, bw), P(Lh, bw)], "fold"))
    nb.grain = (P(Lh * 0.7, 4), P(Lh * 0.7, 2 * bw - 4))
    nb.label_at = P(Lh * 0.42, bw)
    nb.notch(P(Lh / 2, 0), "Q")
    nb.notch(P(Lh / 2, 2 * bw), "Q")
    # neckline quarter mark (half of the half-neckline from CF): on the front from CF to the
    # shoulder, then on the back from its own shoulder point
    Lfn = plen(b["front_neck"])
    if NLh / 2 < Lfn - 1:
        fr.notch(point_at(list(reversed(b["front_neck"])), NLh / 2), "Q")
    else:
        bk.notch(point_at(b["back_neck"], max(0.0, NLh / 2 - Lfn)), "Q")
    return nb, NLh, nbr, Lh


def neckband_steps(G, nb, fr, bk, garment="shirt"):
    """The two steps of a knit_neckband()."""
    vee = "cf end" in nb.edges
    G.seam3d(nb, "long edge", mode="closed", **({"meets": fr} if vee else {}))
    for pc in (fr, bk) if vee else ():                       # (so little that it could pass for ease)
        G.seam3d(nb, "long edge", pc, "neck", mode="stretch")
    G.seam3d(fr, "neck", mode="closed")
    G.seam3d(bk, "neck", mode="closed")
    if vee:
        G.step("Make the neckband",
               ["Fold %s in half right sides together, its two pointed ends on each other. Sew them at 10 mm from the edge to the fold "
                "line, pivot there with the needle down, and sew on to the other edge. Clip the allowance to the pivot; finger-press "
                "open." % nb.ref,
                "Fold the band lengthwise, wrong sides together, raw edges level: the ends make a V."],
               sew=[[(nb, "cf end")]])
        G.step("Sew the neckband on",
               ["Stay-stitch the V of %s at 9 mm, 50 mm up each side from the point, with short stitches (1.5 mm). Clip the allowance "
                "straight down to 1 mm from the point." % fr.ref,
                "Pin the band to the right side of the neckline, raw edges together: its seam on the point of the V, its fold at CB, the Q "
                "notches together. Sew from the point up one side and round to CB at 10 mm, stretching the band a little (not the neckline); "
                "then from the point up the other side. The clip opens so that both sides lie straight.",
                "Press the allowance toward the %s; optionally topstitch 6 mm from the seam." % garment],
               sew=[[(nb, "long edge"), (fr, "neck"), (bk, "neck")]])
        return
    G.step("Make the neckband",
           ["Fold %s right sides together, short ends matching, and sew the CB end at 10 mm "
            "to make a ring. Finger-press open." % nb.ref,
            "Fold the ring in half lengthwise, wrong sides together, so the long raw edges meet."],
           sew=[[(nb, "cb end")]])
    G.step("Sew the neckband on",
           ["Mark the ring in quarters: band seam = CB, fold opposite = CF, the two Q notches "
            "between. Mark the neckline the same way: CB, CF and the Q notches on %s." % fr.ref,
            "Pin the band to the right side of the neckline with all raw edges together, "
            "matching the quarter marks. The band is shorter than the neckline: stretch the "
            "BAND (not the neckline) to fit between pins and sew at 10 mm.",
            "Press the allowance toward the %s; optionally topstitch 6 mm from the seam." % garment],
           sew=[[(nb, "long edge"), (fr, "neck"), (bk, "neck")]])


def make_tee(m):
    g = dict(block(m, "tee"), neckline=design.opts(m, "tee")["neck"])
    bare = design.opts(m, "tee")["sleeves"] == "none"
    if bare:
        g = without_sleeves(g, "tee")
    b = body_block(m, g)
    G = Garment("tee", "T-shirt", "T",
                {"self": ("cotton or cotton/elastane jersey with at least 30% crosswise "
                          "stretch", 1500)},
                "")
    opt = design.opts(m, "tee")
    kind, lined = opt["sleeves"], opt["lining"]
    stretch = opt["stretch"]
    G.stretch = stretch                     # page 1 of the PDF prints a gauge for it
    G.fabrics["self"] = ("cotton or cotton/elastane jersey that stretches about %d%% across "
                         "(100 mm to %d mm)" % (stretch, 100 + stretch), G.fabrics["self"][1])
    G.blurb = (NECK_WORDS[opt["neck"]] + " T-shirt in knit jersey: front and back on the fold, %s, a "
               "folded self-fabric neckband%s%s." % ("no sleeves but a knit band round each armhole" if bare else SLEEVE_WORDS[kind] + " set-in sleeves", ", a chest pocket" if opt["chest_pocket"] else "",
                                                     {"none": "", "body": "; the body lined", "full": "; lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 10.0, 10.0, 25.0
    hy, wy, sd, xb, xf = b["hy"], b["wy"], b["sd"], b["xb"], b["xf"]
    flare, fd = 10.0, 15.0
    fd = max(fd, b["front_drop"])                  # belly: extra front length at CF

    o = Outline(b["nape"])
    o.to(P(0, hy), 0, "cb")
    sxb = b["side_x"](xb, hy) + flare
    o.to(P(sxb, hy), HEM, "hem")
    o.to(b["ub"], SA, "side")
    o.path(list(reversed(b["back_arm"])), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 1, "fold")], fold=[(b["nape"], P(0, hy))]))
    bk.notch(P(xb + (sxb - xb) * (wy - sd) / (hy - sd), wy), "A")
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    bk.lines.append(([P(0, hy), P(sxb, hy)], "fold"))
    bk.texts.append((P(30, hy - 8), "HEM LINE", 12, 0))
    bk.grain = (P(150, 120), P(150, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 60)

    sxf = b["side_x"](xf, hy) + flare
    hem_y = lambda x: hy + fd * (1 - x / sxf)
    o = Outline(P(0, b["fnd"]))
    o.to(P(0, hem_y(0)), 0, "cf")
    o.to(P(sxf, hy), HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 1, "fold")],
                           fold=[(P(0, b["fnd"]), P(0, hem_y(0)))]))
    fr.notch(P(xf + (sxf - xf) * (wy - sd) / (hy - sd), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.lines.append(([P(0, hem_y(0)), P(sxf, hy)], "fold"))
    fr.texts.append((P(30, hem_y(30) - 8), "HEM LINE", 12, 0))
    fr.grain = (P(150, b["fnd"] + 100), P(150, hy - 60))
    fr.label_at = P(xf * 0.55, sd + 60)

    B = m["bicep"] + 60
    sl, s, send = (None, None, None) if bare else sleeve_with_end(
        G, T, b, m, kind, m.get("sleeve", 620.0) + 15 - g["sh_ext"],
        {"short": B - 30, "three_quarter": B - 55, "long": m.get("wrist", 170.0) + 50},
        240.0, B, 0.0, SA, HEM, [("self", 2, "pair")], elbow=False, knit=stretch / 100.0)
    ab = armhole_band(G, T, b, stretch) if bare else None

    nb, NLh, nbr, Lh = knit_neckband(G, T, b, fr, bk, stretch)
    L = None
    if lined != "none":
        L = linings.doubled(G, "tee", bk, fr, sl if lined == "full" else None, True, not send)
        G.fabrics["lining"] = ("a thin jersey or mesh that stretches at least %d%% across" % stretch, 1500)

    G.check("tee shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("tee side seam back vs front", bk.edge_len("side"), fr.edge_len("side"), 2)
    if not bare:
        G.check("tee sleeve cap vs armhole (knit, no ease)", s["cap_len"], b["ah"], 2)
    G.check("tee neckband = %.0f%% of neckline (%d%% stretch knit)" % (100 * nbr, stretch), 2 * Lh,
            nbr * 2 * NLh, 1)
    G.check_min("tee waist ease (finished - body waist)", 2 * (b["side_x"](xb, wy) + b["side_x"](xf, wy)) - m["waist_body"], g["waist_ease"] - 1)

    G.finished = [("chest", b["Cf"]), *check_hips(G, "tee", b, g), ("length, back neck to hem", hy - 20 - b["back_low"]),
                  ("armhole", b["ah"]) if bare else ("sleeve length from shoulder", send["length"] if send else s["SL"]), ("neckline", 2 * NLh)]
    G.notions = ["ballpoint or stretch machine needle (75/11 or 80/12)",
                 "%.0f mm of 6 mm clear elastic or stay tape for the shoulders" % (2 * bk.edge_len("shoulder") + 40),
                 "polyester thread" + ("" if (m.get("_machine") or {}).get("serger") else
                                       " (the seams are zigzagged and trimmed)")]
    G.prep = ["Pre-wash and dry the knit the way you will launder the shirt.",
              "Use %s for every seam so the seams stretch with the fabric." % finish(m, "stretch")]
    if L:
        linings.knit_prep(G, "shirt", stretch)

    if opt["chest_pocket"]:
        added_patch_pockets(G, T, fr, 70.0, sd - 55, 105.0, 120.0, 1, "CHEST POCKET",
                            "(the wearer's LEFT chest only; stabilise the top edge with a strip of "
                            "fusible so the knit does not stretch)", top=25.0, r=10.0, m=m)
    if L:
        linings.doubled_step(G, L, bk, fr, sl, True)
    G.step("Stabilise the shoulders",
           ["Cut two strips of clear elastic or stay tape the length of the shoulder seam."],
           sew=[[(fr, "shoulder")], [(bk, "shoulder")]])
    G.step("Sew the shoulders",
           ["Place %s on %s right sides together and sew both shoulders at 10 mm, "
            "laying the elastic over the seam line so it is caught in the stitching." % (fr.ref, bk.ref),
            "Press the allowances toward the back."],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]])
    neckband_steps(G, nb, fr, bk)
    if bare:
        G.step("Side seams",
               ["Right sides together, sew each side seam from the armhole to the body hem at 10 mm, matching the A notches."],
               sew=[[(fr, "side"), (bk, "side")]])
        armhole_band_step(G, ab, fr, bk, m)
    else:
        G.step("Set in the sleeves (flat)",
               ["Pin %s to the armhole right sides together: notch D to the shoulder seam, "
                "single notch B to the front, double notch C to the back." % sl.ref,
                "Sew at 10 mm with the body on top; press toward the body."],
               sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
        G.step("Side seams and underarms in one",
               ["Right sides together, sew from the sleeve %s through the underarm to the "
                "body hem at 10 mm, matching the armhole seams and the A notches." % ("end" if send else "hem")],
               sew=[[(fr, "side"), (bk, "side")], [(sl, "underarm front"), (sl, "underarm back")]])
    sleeve_end_steps(G, send, "after")
    G.step("Hem" if bare else "Hems",
           ["Press 25 mm up on the %s along the HEM LINE%s." % (
               "body" if send or bare else "sleeves and body", ", over the edge of the lining" if L else ""),
            "Stitch 20 mm from the fold with %s, from the right side." % finish(m, "hem")],
           sew=([] if send or bare else [[(sl, "hem")]]) + [[(fr, "hem"), (bk, "hem")]])
    return G


# ================================================================== SHIRT

def make_shirt(m):
    g = block(m, "shirt")
    b = body_block(m, g)
    G = Garment("shirt", "Button-up shirt", "H",
                {"self": ("shirting: cotton poplin, oxford, chambray or flannel", 1450),
                 "interfacing": ("light shirt-weight fusible interfacing", 1120)},
                "")
    opt = design.opts(m, "shirt")
    short_sl, has_collar, has_pocket = opt["sleeves"] == "short", opt["collar"] == "classic", opt["chest_pocket"]
    lined = opt["lining"]
    G.blurb = ("%s button-up shirt: back yoke with a box pleat, grown-on button band, %s, %s%s%s." % (
        "Short-sleeved" if short_sl else "Long-sleeved",
        "collar on a stand" if has_collar else "band collar",
        "hemmed sleeves" if short_sl else "bound sleeve plackets, two cuff pleats, barrel cuffs",
        " and a left chest pocket" if has_pocket else "",
        {"none": "", "body": "; the body lined", "full": "; body and sleeves lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 10.0
    hy, wy, sd, xb, xf = b["hy"], b["wy"], b["sd"], b["xb"], b["xf"]
    Lp, yy, tail, fd = 20.0, 130.0, 70.0, 15.0     # half pleat, yoke seam level, shirttail rise, front drop
    fd = max(fd, b["front_drop"])                  # belly: extra front length at CF
    upper_b, lower_b = split_at_y(b["back_arm"], yy)
    Yp = upper_b[-1]
    S = lambda p: np.asarray(p) + P(Lp, 0)

    # ---- BACK (below the yoke), pleat extension at CB
    sxb = b["side_x"](xb, hy - tail) + Lp
    hemb = cubic(P(0, hy), P(sxb * 0.5, hy), P(sxb * 0.85, hy - tail * 0.35), P(sxb, hy - tail), 20)
    o = Outline(P(0, yy))
    o.to(P(0, hy), 0, "cb")
    o.path(hemb, HEM, "hem")
    o.to(S(b["ub"]), SA, "side")
    o.path([S(p) for p in reversed(lower_b)], SA, "armhole")
    o.to(P(0, yy), SA, "yoke seam")
    bk = G.add(Piece.build(T, "BACK", o, SA, [("self", 1, "fold")], fold=[(P(0, yy), P(0, hy))]))
    bk.lines.append(([P(Lp, yy), P(Lp, yy + 140)], "fold"))
    bk.texts.append((P(Lp + 6, yy + 150), "PLEAT FOLD: bring to CB", 11, -90))
    bk.notch(P(Lp, yy), "X")
    bk.notch(S(armhole_notch(b, "back")), "C", double=True)
    bk.notch(P(b["side_x"](xb, wy) + Lp, wy), "A")
    bk.grain = (P(160, yy + 60), P(160, hy - 80))
    bk.label_at = P((xb + Lp) * 0.55, yy + 200)
    bk.info = ["box pleat %.0f mm total at CB under the yoke" % (2 * Lp)]

    # ---- YOKE
    o = Outline(b["nape"])
    o.to(P(0, yy), 0, "cb")
    o.to(Yp, SA, "yoke seam")
    o.path(list(reversed(upper_b)), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    yk = G.add(Piece.build(T, "YOKE", o, NSA, [("self", 2, "fold")], fold=[(b["nape"], P(0, yy))],
                           info=["cut 2: outer yoke + inner yoke"]))
    yk.grain = (P(Yp[0] * 0.6, 40), P(Yp[0] * 0.6, yy - 15))
    yk.label_at = P(Yp[0] * 0.45, (yy + 40) / 2)

    # ---- FRONT with a grown-on button band (fold-back self facing)
    ext, fw = 18.0, 36.0
    xe, xfa = -ext, -ext - fw
    sxf = b["side_x"](xf, hy - tail)
    hemf = cubic(P(0, hy + fd), P(sxf * 0.45, hy + fd), P(sxf * 0.85, hy - tail * 0.35),
                 P(sxf, hy - tail), 20)
    o = Outline(b["hps"])
    o.path(b["front_neck"], NSA, "neck")
    o.to(P(xe, b["fnd"]), NSA, "neck")
    o.to(P(xfa, b["fnd"]), NSA, "facing top")
    o.to(P(xfa, hy + fd), 10, "facing edge")
    o.to(P(0, hy + fd), HEM, "hem")
    o.path(hemf, HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    fr = G.add(Piece.build(T, "FRONT", o, SA, [("self", 2, "pair")], close_edge="shoulder"))
    fr.notch(P(b["side_x"](xf, wy), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.notch(P(0, b["fnd"]), "N")
    fr.lines.append(([P(xe, b["fnd"] + 4), P(xe, hy + fd - 4)], "fold"))
    fr.texts.append((P(xe + 11, b["fnd"] + 300), "FRONT EDGE: FOLD BAND TO INSIDE", 10, -90))
    fr.lines.append(([P(0, b["fnd"] + 4), P(0, hy + fd - 4)], "cf"))
    fr.texts.append((P(6, b["fnd"] + 380), "CF", 11, -90))
    top_b, bot_b = b["fnd"] + 75, hy + fd - 160
    nbtn = design.button_count(opt["buttons"], int(round((bot_b - top_b) / 95.0)) + 1)
    for y in np.linspace(top_b, bot_b, nbtn):
        fr.buttons.append((P(0, y), 5.5))
        fr.holes.append((P(0, y - 3), P(0, y + 13)))
    pw, ph, px, py = 125.0, 145.0, 75.0, sd - 70
    shape = lambda q: [x + P(q["px"], q["py"]) for x in [P(0, 0), P(q["pw"], 0), P(q["pw"], q["ph"] - 18),
                                                         P(q["pw"] / 2, q["ph"]), P(0, q["ph"] - 18)]]
    if has_pocket:
        # a small front: toward the centre front, then lower, then smaller
        q, c = fit_inside(fr.seam, shape, dict(px=px, py=py, pw=pw, ph=ph),
                          [("px", 40.0), ("py", sd - 30), ("pw", 100.0), ("ph", 120.0)])
        pw, ph, px, py = q["pw"], q["ph"], q["px"], q["py"]
        G.check_min("shirt chest pocket inside the front (mm)", c, PLACE_MIN)
    pk_fin = shape(dict(px=px, py=py, pw=pw, ph=ph))
    if has_pocket:
        fr.lines.append((pk_fin + [pk_fin[0]], "place"))
        fr.texts.append((P(px + 8, py + 25), "CHEST POCKET", 11, 0))
        fr.texts.append((P(px + 8, py + 45), "LEFT FRONT ONLY", 11, 0))
    fr.grain = (P(250, b["fnd"] + 140), P(250, wy + 100))
    fr.label_at = P(xf * 0.55, wy - 60)
    fr.info = ["buttonholes (vertical, on CF): wearer's LEFT front",
               "buttons on CF: RIGHT front"]

    st, co, Ltop, NLh, Lb = shirt_collar(G, T, b, NSA, ext, has_collar)

    # ---- SLEEVE: short and hemmed, or long with the shared barrel cuff (sleeve_with_end)
    B = m["bicep"] + 100
    if short_sl:
        s = sleeve_base(b, B, B - 40, 260.0, 10.0)
        sl = G.add(one_piece_sleeve(T, s, SA, SA, 25.0, [("self", 2, "pair")], elbow=False))
        end = cuff = None
    else:
        sl, s, end = sleeve_with_end(G, T, b, m, "long_cuff", m["sleeve"] + 25 - g["sh_ext"], None, None, B,
                                     10.0, SA, HEM, [("self", 2, "pair")], elbow=True)
        cuff = end["cuff"]

    with G.feature(has_pocket):
        o = Outline(P(0, -30))
        o.to(P(pw, -30), 0, "facing top")
        o.to(P(pw, 0), 10, "edge")
        o.path([P(pw, ph - 18), P(pw / 2, ph), P(0, ph - 18)], 10, "edge")
        pk = G.add(Piece.build(T, "CHEST POCKET", o, 10, [("self", 1, "single")], close_edge="edge",
                               info=["top 30 mm folds to the inside; left front"]))
        pk.lines.append(([P(0, 0), P(pw, 0)], "fold"))
        pk.grain = (P(pw * 0.25, 10), P(pw * 0.25, ph - 40))
        pk.label_at = P(pw / 2 + 12, ph * 0.45)

    bi = G.add(rect_piece(T, "BAND INTERFACING", fw, hy + fd - b["fnd"], [("interfacing", 2, "two")],
                          sa=0.0, vertical=True, info=["fuse to the band facing"]))
    L = None
    if lined != "none":
        L = linings.shirt(G, "shirt", bk, fr, sl if lined == "full" else None, xe, yoke=yk)
        G.fabrics["lining"] = ("cotton batiste or voile; brushed cotton or thin flannel for a warm shirt", linings.WIDE)

    G.check("shirt shoulder: yoke vs front", yk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("shirt yoke seam: back = yoke + pleat %.0f" % Lp, bk.edge_len("yoke seam"),
            yk.edge_len("yoke seam") + Lp, 1)
    G.check("shirt side seam back vs front", bk.edge_len("side"), fr.edge_len("side"), 2)
    G.check("shirt sleeve cap vs armhole + 10 ease", s["cap_len"], b["ah"] + 10, 2)
    if has_collar:
        G.check("shirt collar neck edge vs stand top (CB->CF)", co.edge_len("neck"), Ltop, 1.5)
    G.check("shirt collar size - neck = ~20 mm ease", 2 * NLh - m["neck"], 20, 12)
    G.check_min("shirt waist ease (finished - body waist)", 2 * (b["side_x"](xb, wy) + b["side_x"](xf, wy)) - m["waist_body"], g["waist_ease"] - 1)

    G.finished = [("chest", b["Cf"]), *check_hips(G, "shirt", b, g), ("collar size (button to buttonhole)", 2 * NLh),
                  ("length, back neck to hem (CB)", hy - 20)]
    G.finished += ([("sleeve length from shoulder", s["SL"])] if short_sl else
                   [("sleeve + cuff from shoulder", end["length"]), ("cuff", end["cuff_c"])])
    G.notions = [("%d shirt buttons 11 mm (front %d + stand 1 + 2 spare)" % (nbtn + 3, nbtn)) if short_sl else
                 "%d shirt buttons 11 mm (front %d + stand 1 + cuffs 2 + 2 spare)" % (nbtn + 5, nbtn),
                 "0.6 m light shirt-weight fusible interfacing",
                 "polyester thread"]
    G.prep = ["Pre-wash the shirting.",
              "Use 2.5 mm stitches; edgestitch = 2 mm from an edge, topstitch = 6 mm."]
    if L:
        linings.prep(G)

    outer = " and ".join(["ONE collar"] * has_collar + ["ONE collar stand"] + ["TWO cuffs"] * (not short_sl))
    G.step("Interface and mark",
           ["Fuse interfacing to %s (%s), and fuse %s to the band facing area of each front (between the "
            "FRONT EDGE fold line and the facing edge)." % (
                outer.replace(" and ONE collar stand and", ", ONE collar stand and"),
                "these become the outer pieces" if " and " in outer else "it becomes the outer stand", bi.ref),
            "Staystitch the necklines of %s, %s and both yokes at 8 mm." % (fr.ref, bk.ref)],
           sew=[[(fr, "facing edge")], [(fr, "neck")], [(bk, "yoke seam")]], show=[co, st, cuff])
    with G.feature(has_pocket):
        G.step("Chest pocket",
               ["Fold the top 30 mm of %s to the inside along the fold line, then turn the raw edge "
                "under 10 mm and edgestitch. Press the remaining 10 mm allowances to the inside, "
                "folding the point neatly." % pk.ref,
                "Pin it on the LEFT front (lay the front right side up with the CF on your left) "
                "on the dashed placement and edgestitch the sides and point; reinforce the top "
                "corners with small triangles."],
               sew=[[(pk, "edge")]], show=[fr])
    G.step("Button bands",
           linings.band_lines(L, fr, "the neck and the shoulder") if L else
           ["On each front, press the band to the inside along the FRONT EDGE fold line, turn "
            "the facing edge under 10 mm, and edgestitch it down from neck to hem. Edgestitch "
            "the folded front edge too."],
           sew=[[(fr, "facing edge")]] + linings.band_sew(G, L, fr))
    G.step("Back pleat",
           ["On %s fold each PLEAT FOLD line to the CB (the X notch meets the fold) to make a "
            "%.0f mm box pleat under the yoke; baste across the top at 8 mm." % (bk.ref, 2 * Lp),
            L and "Fold and baste the pleat of %s the same way. Lay it on the wrong side of the back, wrong sides together, and baste the "
            "two together along the yoke seam at 8 mm." % L.bk.ref],
           sew=[[(bk, "yoke seam")]])
    G.step("Yoke to back",
           ["Lay %s right side up. Place the OUTER yoke on it right sides together and the INNER "
            "yoke under it (its right side against the %s), all yoke seam "
            "edges matching. Sew through all %s layers at 15 mm." % (
                (bk.ref, "lining's right side", "four") if L else (bk.ref, "back's wrong side", "three")),
            "Press both yokes up, away from the back; edgestitch the outer yoke along the seam."],
           sew=[[(yk, "yoke seam"), (bk, "yoke seam")]] + ([[(yk, "yoke seam"), (L.bk, "yoke seam")]] if L else []))
    G.step("Shoulders",
           ["Sew the OUTER yoke shoulders to the %s shoulders right sides together at 15 mm; "
            "press the allowance into the yoke." % fr.ref,
            "Press the INNER yoke's shoulder allowances under 15 mm, lay the folds over the "
            "seams on the inside, pin, and edgestitch from the outside through all layers."],
           sew=[[(yk, "shoulder"), (fr, "shoulder")]] + ([[(yk, "shoulder"), (L.fr, "shoulder")]] if L else []))
    shirt_collar_steps(G, st, co, has_collar, fr, yk)
    G.seam3d(yk, "yoke seam", bk, "yoke seam", mode="all_copies")
    G.seam3d(yk, "yoke seam", bk, "yoke seam", mode="stretch")
    if L:
        G.seam3d(yk, "yoke seam", L.bk, "yoke seam", mode="stretch")
    sleeve_end_steps(G, end, "before")
    G.step("Set in the sleeves (flat)",
           ["Pin %s to the armhole right sides together: D to the shoulder seam, single B to "
            "the front, double C to the back; ease the cap between B and C. Sew at 15 mm.%s" % (
                sl.ref, "" if not L else " Keep the lining out of the seam%s.%s" % (
                    ", and the INNER yoke's armhole edge too: the sleeve's lining is sewn to that one" if L.sl else "", linings.armhole_end(L))),
            not L and "Flat-fell (trim the sleeve allowance to 6 mm, fold the body allowance over it, "
            "stitch flat) or %s; press toward the body." % finish(m, "seam")],
           sew=[[(sl, "cap"), (fr, "armhole"), (yk, "armhole"), (bk, "armhole")]])
    G.step("Side seams and underarms in one",
           ["Right sides together, sew from the %s edge through the underarm to the hem at "
            "15 mm, matching the armhole seams and the A notches; %s." % (
                "sleeve hem" if short_sl else "cuff", finish(m, "unlined") if not L else
                "the lining stays out of it. Press open" + ("" if L.sl else "; %s the sleeve's edges" % finish(m, "seam")))],
           sew=[[(fr, "side"), (bk, "side")], [(sl, "underarm front"), (sl, "underarm back")]])
    if L:
        linings.lining_step(G, L, bk, fr, end)
    sleeve_end_steps(G, end, "after")
    open_sl = short_sl and not (L and L.sl)
    G.step("Hems" if short_sl else "Hem",
           ["Turn the curved hem up 5 mm and again 5 mm (a narrow double hem) and stitch, "
            "folding the button band ends neatly at the front.",
            open_sl and "Sleeves: press 25 mm up on the HEM LINE, turn the raw edge under 10 mm and stitch.",
            L and linings.band_hem_line("shirt", 20)],
           sew=[[(fr, "hem"), (bk, "hem")]] + ([[(sl, "hem")]] if open_sl else []) + ([[(L.fr, "hem"), (L.bk, "hem")]] if L else []))
    G.step("Buttons and buttonholes",
           ["Work the buttonholes with %s." % finish(m, "buttonhole"),
            "Vertical buttonholes on the CF of the wearer's LEFT front where marked, plus one "
            "horizontal hole on the left end of the stand%s." % ("" if short_sl else " and one on each cuff"),
            "Sew the buttons to the RIGHT front's CF%s opposite the "
            "holes. Press the whole shirt." % (" and the stand" if short_sl else ", the stand, and the cuffs")],
           show=[fr, st, cuff])
    return G


# ================================================================== VEST

def shirt_collar(G, T, b, NSA, ext, has_collar=True):
    """The shirt's collar on a stand, a shared part (the shirt, the women's shirt): a COLLAR
    STAND on the fold at CB whose neck edge runs from CB past the CF to the front edge (ext mm
    beyond it), with its buttonhole and button, and a COLLAR on its top edge between the CF
    marks (M), when has_collar (a band collar is the stand alone). Returns (stand, collar,
    the stand's top from CB to CF, the half neckline, the back neck).
    """
    Lb, Lf = plen(b["back_neck"]), plen(b["front_neck"])
    NLh = Lb + Lf
    Ls = NLh + ext
    hs_cb, hs_f, rise = 32.0, 28.0, 14.0
    ts = np.linspace(0, 1, 80)
    raw = [P(t, -rise * max(0.0, (t - 0.4) / 0.6) ** 2) for t in ts]
    k = 1.0
    for _ in range(30):
        neck = [P(q[0] * Ls * k, q[1]) for q in raw]
        k *= Ls / plen(neck)
    neck = [P(q[0] * Ls * k, q[1]) for q in raw]
    top = [q + P(0, -(hs_cb + (hs_f - hs_cb) * t)) for q, t in zip(neck, ts)]
    o = Outline(neck[0])
    o.path(neck, NSA, "neck")
    o.path(cubic(neck[-1], neck[-1] + P(12, -3), top[-1] + P(12, 3), top[-1], 10), NSA, "front end")
    o.path(list(reversed(top)), NSA, "top")
    st = G.add(Piece.build(T, "COLLAR STAND", o, 0, [("self", 2, "fold"), ("interfacing", 1, "fold")],
                           close_edge="cb", fold=[(top[0], neck[0])],
                           info=["outer stand interfaced; band extends %.0f mm past CF" % ext]))
    cf_i = int(np.argmin([abs(plen(neck[:i + 1]) - NLh) for i in range(len(neck))]))
    st.notch(point_at(neck, Lb), "E")
    st.notch(neck[cf_i], "N")
    st.notch(top[cf_i], "M")
    st.texts.append((point_at(neck, Lb) + P(-35, -8), "SHOULDER", 10, 0))
    st.lines.append(([top[0] + P(0, 0), top[cf_i]], "ref"))
    st.grain = (P(25, -hs_cb + 6), P(25, -6))
    st.label_at = P(Ls * 0.5, -hs_cb * 0.55)
    Ltop = plen(top[:cf_i + 1])
    # buttonhole on the stand (left) / button (right)
    st.holes.append((P(NLh - 2, -hs_f * 0.5 - 7), P(NLh + 14, -hs_f * 0.5 - 7)))
    st.buttons.append((P(NLh, -hs_f * 0.5 - 7), 5.5))

    # ---- COLLAR (on fold at CB)
    tc = np.linspace(0, 1, 60)
    raw = [P(t, -8 * max(0.0, (t - 0.5) / 0.5) ** 2) for t in tc]
    k = 1.0
    for _ in range(30):
        edge = [P(q[0] * Ltop * k, q[1]) for q in raw]
        k *= Ltop / plen(edge)
    edge = [P(q[0] * Ltop * k, q[1]) for q in raw]
    hc = 45.0
    CP = edge[-1] + P(24, -74)
    with G.feature(has_collar):
        o = Outline(edge[0])
        o.path(edge, NSA, "neck")
        o.to(CP, NSA, "end")
        o.path(catmull([CP, P(Ltop * 0.55, -hc - 3), P(0, -hc)], 14), NSA, "outer")
        co = G.add(Piece.build(T, "COLLAR", o, 0, [("self", 2, "fold"), ("interfacing", 1, "fold")],
                               close_edge="cb", fold=[(P(0, -hc), edge[0])],
                               info=["upper collar interfaced"]))
        co.notch(point_at(edge, Lb * Ltop / NLh), "E")
        co.notch(edge[-1], "M")
        co.grain = (P(30, -hc + 8), P(30, -8))
        co.label_at = P(Ltop * 0.5, -hc * 0.5)
    return st, co, Ltop, NLh, Lb


def shirt_collar_steps(G, st, co, has_collar, fr, back):
    """The steps of a shirt_collar(): the collar into the stand (or the band alone), then the
    stand onto the neckline (back: the piece with the back neckline, the yoke or the back)."""
    if has_collar:
        G.step("Make the collar",
               ["Put the two %s pieces right sides together (interfaced one on top) and sew the "
                "ends and outer edge at 10 mm. Trim, clip the points, turn, press, and topstitch "
                "6 mm from the edge." % co.ref],
               sew=[[(co, "end"), (co, "outer")]])
        G.step("Collar into the stand",
               ["Sandwich the collar between the two %s pieces: interfaced stand against the upper "
                "collar, plain stand against the under collar, collar neck edge on the stand's "
                "top edge between the M notches (CF), CB folds matching." % st.ref,
                "Sew along the stand top and around the rounded front ends at 10 mm, stopping 10 mm "
                "short of the neck edge. Trim, turn, press."],
               sew=[[(co, "neck"), (st, "top")], [(st, "front end")]])
    else:
        G.step("Make the band collar",
               ["Put the two %s pieces right sides together (interfaced one on top), CB folds "
                "matching. Sew along the top edge and around the rounded front ends at 10 mm, "
                "stopping 10 mm short of the neck edge. Trim, clip the curves, turn, press." % st.ref],
               sew=[[(st, "top")], [(st, "front end")]])
    G.step("Stand to the neckline",
           ["Pin the PLAIN stand's neck edge to the shirt neckline: its right side to the "
            "shirt's WRONG side, E notches on the shoulder seams, CB to CB, and the stand ends "
            "flush with the folded front edges (N notches on the CF). Sew at 10 mm and clip "
            "the neckline allowance.",
            "Press the allowance into the stand. Turn the interfaced stand's neck edge under "
            "10 mm, bring it to the outside just covering the stitching, and edgestitch all "
            "around the stand."],
           sew=[[(st, "neck"), (fr, "neck"), (back, "neck")]])


def stand_collar(G, T, b, NSA, stand=65.0):
    """Stand-up collar, outer + inner, each cut on the fold; neck edge = CB to CF."""
    NL = plen(b["back_neck"]) + plen(b["front_neck"])
    xs = np.linspace(0, 1, 50)
    lift = lambda t: -12 * (0 if t < 0.55 else ((t - 0.55) / 0.45) ** 2)
    raw = [P(t, lift(t)) for t in xs]
    scale = 1.0
    for _ in range(20):
        edge = [P(q[0] * NL * scale, q[1]) for q in raw]
        scale *= NL / plen(edge)
    edge = [P(q[0] * NL * scale, q[1]) for q in raw]
    top = [q + P(0, -stand) for q in reversed(edge)]
    o = Outline(edge[0])
    o.path(edge, NSA, "neck")
    o.to(top[0], NSA, "end")
    o.path(top, NSA, "top")
    co = G.add(Piece.build(T, "STAND COLLAR", o, 0, [("self", 2, "fold"), ("interfacing", 1, "fold")],
                           close_edge="cb", fold=[(top[-1], edge[0])],
                           info=["outer collar interfaced; finished height %.0f mm" % stand]))
    co.notch(point_at(edge, plen(b["back_neck"])), "E")
    co.texts.append((point_at(edge, plen(b["back_neck"])) + P(-30, -12), "SHOULDER", 11, 0))
    co.grain = (P(30, -stand + 10), P(30, -10))
    co.label_at = P(NL * 0.5, -stand * 0.55)
    return co


def point_collar(G, T, b, NSA):
    """One-piece fold-over point collar (upper + under, each on the fold); neck edge = CB to CF."""
    NL = plen(b["back_neck"]) + plen(b["front_neck"])
    Lb = plen(b["back_neck"])
    edge = [P(0, 0), P(Lb, 0)] + cubic(P(Lb, 0), P(Lb + (NL - Lb) * 0.5, 0),
                                       P(NL - 25, -6), P(NL, -16), 16)[1:]
    for _ in range(10):
        k = NL / plen(edge)
        edge = [P(q[0] * k, q[1]) for q in edge]
    cp_ = edge[-1] + P(32, -98)
    o = Outline(P(0, 0))
    o.path(edge, NSA, "neck")
    o.to(cp_, NSA, "end")
    o.path(catmull([cp_, P(NL * 0.6, -92), P(0, -88)], 12), NSA, "outer")
    col = G.add(Piece.build(T, "COLLAR", o, 0, [("self", 2, "fold"), ("interfacing", 1, "fold")],
                            close_edge="cb", fold=[(P(0, -88), P(0, 0))],
                            info=["upper collar interfaced"]))
    col.notch(P(Lb, 0), "E")
    col.texts.append((P(Lb - 30, -14), "SHOULDER", 11, 0))
    col.lines.append(([P(0, -40), P(NL - 10, -40)], "ref"))
    col.texts.append((P(30, -46), "ROLL LINE", 11, 0))
    col.grain = (P(40, -80), P(40, -10))
    col.label_at = P(NL * 0.5, -22)
    return col


def make_vest(m):
    g = block(m, "vest")
    b = body_block(m, g)
    opt = design.opts(m, "vest")
    collar, zipped, nbut = opt["collar"], opt["closure"] == "zip", opt["buttons"]
    lower, chest = opt["lower_pockets"], opt["chest_pocket"]
    flaps = lower and opt["flaps"]
    lined = opt["lining"] != "none"
    def blurb():
        pockets = [s for s, on in (("two flapped patch pockets" if flaps else "two patch pockets", lower),
                                   ("a chest pocket", chest)) if on]
        return "%s vest%s%s. %s: front and back neck facings, bias-bound armholes." % (
            "Zip-front" if zipped else "Button-front",
            {"stand": " with a stand-up collar", "point": " with a point collar", "none": ", collarless"}[collar],
            (("," if collar != "none" else " with") + " " + " and ".join(pockets)) if pockets else "",
            "Lined" if lined else "Unlined")
    G = Garment("vest", "Vest", "V",
                {"self": ("medium-weight twill, canvas, corduroy or wool", 1450),
                 "interfacing": ("light-medium fusible interfacing", 1120)}, blurb())
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 15.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    fd = 15.0                                         # front hem drop at CF (belly room)
    fd = max(fd, b["front_drop"])                  # belly: extra front length at CF
    xb, xf = b["xb"], b["xf"]
    ext = 0.0 if zipped else 20.0                     # button overlap past the CF
    FE = "cf" if zipped else "front edge"

    o = Outline(b["nape"])
    o.to(P(0, hy), 0, "cb")
    sxb = b["side_x"](xb, hy) + 8
    o.to(P(sxb, hy), HEM, "hem")
    o.to(b["ub"], SA, "side")
    o.path(list(reversed(b["back_arm"])), NSA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 1, "fold")], fold=[(b["nape"], P(0, hy))]))
    bk.notch(P(xb + (sxb - xb) * (wy - sd) / (hy - sd), wy), "A")
    bk.lines.append(([P(0, wy), P(xb, wy)], "ref"))
    bk.texts.append((P(30, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(140, 120), P(140, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 60)

    sxf = b["side_x"](xf, hy) + 8
    hem_y = lambda x: hy + fd * (1 - (x + ext) / (sxf + ext))
    o = Outline(P(0, b["fnd"]))
    if ext:
        o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.to(P(-ext, hem_y(-ext)), SA, FE)
    o.to(P(sxf, hy), HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), NSA, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 2, "pair")]))
    fr.notch(P(xf + (sxf - xf) * (wy - sd) / (hy - sd), wy), "A")
    cw, ch, cx, cy = 130.0, 150.0, 75.0, sd - 15
    if chest:
        # a small front: toward the centre front, then lower, then narrower (fit_inside)
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["cx"], q["cy"]) for x in rounded_rect_bottom(q["cw"], q["ch"], 15)],
                          dict(cx=cx, cy=cy, cw=cw, ch=ch), [("cx", 32.0), ("cy", sd + 40), ("cw", 90.0), ("ch", 110.0)])
        cw, ch, cx, cy = q["cw"], q["ch"], q["cx"], q["cy"]
        G.check_min("vest chest pocket inside the front (mm)", c, PLACE_MIN)
    pw, ph, px, py = 190.0, 210.0, 60.0, wy - 30
    if lower:
        # a shorter vest: the pocket moves up toward the waist (never closer than 25 mm to the
        # chest pocket), then gets smaller; a vest too short for it has none
        top = max(wy - 120, (cy + ch + 25 + (18 if flaps else 0)) if chest else 0)
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["px"], q["py"]) for x in rounded_rect_bottom(q["pw"], q["ph"], 30)]
                          + ([P(q["px"] - 5, q["py"] - 18), P(q["px"] + q["pw"] + 5, q["py"] - 18)] if flaps else []),
                          dict(px=px, py=py, pw=pw, ph=ph), [("py", min(py, top)), ("ph", 120.0), ("pw", 150.0)])
        pw, ph, px, py = q["pw"], q["ph"], q["px"], q["py"]
        if c < PLACE_MIN:
            lower = flaps = False
            G.blurb = blurb()
            G.prep.append("No lower pockets: this vest ends %.0f mm below the waist, too short for them "
                          "(they would reach the hem)." % (hy - wy))
    if lower:
        fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 30)]
        fr.lines.append((fin + [fin[0]], "place"))
        fr.texts.append((P(px + 10, py + 30), "POCKET", 13, 0))
    if flaps:
        fr.lines.append(([P(px - 5, py - 18), P(px + pw + 5, py - 18)], "pocket"))
        fr.texts.append((P(px + 10, py - 26), "FLAP LINE", 11, 0))
    if chest:
        cfin = [q + P(cx, cy) for q in rounded_rect_bottom(cw, ch, 15)]
        fr.lines.append((cfin + [cfin[0]], "place"))
        fr.texts.append((P(cx + 6, cy + 25), "CHEST POCKET", 11, 0))
        fr.texts.append((P(cx + 6, cy + 45), "LEFT FRONT ONLY", 11, 0))
    fr.lines.append(([P(0, b["fnd"] + 5), P(0, hem_y(0) - 5)], "cf"))
    if zipped:
        fr.texts.append((P(8, b["fnd"] + 60), "CF / ZIP EDGE", 11, -90))
    else:
        fr.texts.append((P(8, b["fnd"] + 60), "CF", 11, -90))
        if collar != "none":
            fr.notch(P(0, b["fnd"]), "N")
        for y in np.linspace(b["fnd"] + 18, hy - 70, nbut):
            fr.buttons.append((P(0, y), 7.5))
            fr.holes.append((P(-3, y), P(16, y)))
        fr.info = ["buttonholes: wearer's LEFT front", "buttons: RIGHT front on CF"]
    fr.lines.append(([P(0, wy), P(xf, wy)], "ref"))
    fr.grain = (P(270, 140), P(270, wy - 40))
    fr.label_at = P(xf * 0.5, b["fnd"] + 140)

    NL = plen(b["back_neck"]) + plen(b["front_neck"])
    stand = 65.0
    co = None
    if collar == "stand":
        co = stand_collar(G, T, b, NSA, stand)
    elif collar == "point":
        co = point_collar(G, T, b, NSA)

    # FRONT FACING — reaches the shoulder so it joins the back neck facing
    fw = 70.0
    s40f = b["hps"] + unit(b["sp"] - b["hps"]) * 40
    inner = catmull([s40f, P(fw + 25, sd * 0.45), P(fw, sd + 40), P(fw, hem_y(fw))], 10)
    o = Outline(P(0, b["fnd"]))
    if ext:
        o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.to(P(-ext, hem_y(-ext)), SA, FE)
    o.to(inner[-1], HEM, "hem")
    o.path(list(reversed(inner)), 0, "inner")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    ff = G.add(Piece.build(T, "FRONT FACING", o, NSA, [("self", 2, "pair"), ("interfacing", 2, "pair")],
                           info=["inner edge: %s, no SA" % finish(m, "facing")]))
    if ext and collar != "none":
        ff.notch(P(0, b["fnd"]), "N")
    ff.grain = (P(fw / 2, b["fnd"] + 60), P(fw / 2, hy - 60))
    ff.label_at = P(fw / 2, (hy + b["fnd"]) / 2)
    ff.label_rot = -90

    s40 = b["hps_b"] + unit(b["sp"] - b["hps_b"]) * 40
    inner_b = cubic(s40, s40 + P(-5, 45), P(30, 90), P(0, 90))
    o = Outline(b["nape"])
    o.path(list(reversed(b["back_neck"])), NSA, "neck")
    o.to(s40, SA, "shoulder")
    o.path(inner_b, 0, "inner")
    nf = G.add(Piece.build(T, "BACK NECK FACING", o, 0, [("self", 1, "fold"), ("interfacing", 1, "fold")],
                           close_edge="cb", fold=[(P(0, 90), b["nape"])], info=["inner edge: %s" % finish(m, "facing")]))
    nf.grain = (P(25, 35), P(25, 80))
    nf.label_at = P(70, 55)

    lp = fp = cp = None
    if lower:
        lp = G.add(patch_pocket(T, "LOWER POCKET", pw, ph, 30, 35, [("self", 2, "two")]))
    if flaps:
        fp = pocket_flap(G, T, "POCKET FLAP", pw + 10, 75, 20, (P(30, 10), P(30, 65)), P((pw + 10) / 2 + 20, 38),
                         interfaced=False)
    if chest:
        cp = G.add(patch_pocket(T, "CHEST POCKET", cw, ch, 15, 30, [("self", 1, "single")],
                                info=["left front only"]))
    L = None
    if lined:                                         # 5 mm shorter, so that its seam along the hem lies inside
        L = linings.faced(G, "vest", bk, fr, ff, nf, up=5.0)
        G.fabrics["lining"] = ("viscose or cupro lining, cotton lawn or a print", linings.WIDE)

    G.check("vest side seam back vs front", bk.edge_len("side"), fr.edge_len("side"), 3)
    G.check("vest shoulder seam back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    if co is not None:
        G.check("vest collar neck vs back+front neckline", co.edge_len("neck"),
                bk.edge_len("neck") + fr.edge_len("neck") - ext, 2)
        G.check("vest inner collar vs facing neckline", co.edge_len("neck"),
                nf.edge_len("neck") + ff.edge_len("neck") - ext, 2)
    G.check("vest facing neckline vs vest neckline", nf.edge_len("neck") + ff.edge_len("neck"),
            bk.edge_len("neck") + fr.edge_len("neck"), 1)
    G.check("vest facing shoulders back vs front", nf.edge_len("shoulder"), ff.edge_len("shoulder"), 1)
    G.check_min("vest waist ease (finished - body waist)", 2 * (b["side_x"](xb, wy) + b["side_x"](xf, wy)) - m["waist_body"], g["waist_ease"] - 1)

    zl = (hem_y(0) - b["fnd"]) + ((stand - 10) if collar == "stand" else -10)
    zin = stock_zip(zl, [14, 16, 18, 20, 22, 24, 26, 28, 30])
    G.finished = [("chest", b["Cf"]), *check_hips(G, "vest", b, g), ("length, back neck to hem", hy - 20), ("armhole", b["ah"])]
    if collar == "stand":
        G.finished.append(("collar height", stand))
    G.notions = [("1 separating zip, %d in (needs %s: shorten from the top)" % (zin, inch(zl))) if zipped
                 else "%d buttons 15 mm (5/8 in)" % nbut,
                 "%.1f m double-fold bias tape, 12 mm, for the armholes" % (2 * (b["ah"] + 60) / 1000),
                 "0.5 m fusible interfacing"]
    if flaps:
        G.notions.append("2 snaps or 15 mm buttons for the pocket flaps (optional)")
    G.notions.append("polyester thread")
    if zipped:
        G.notes["zip_mm"] = zl
    G.prep = ["Seam allowances: 15 mm seams, 10 mm necklines, armholes%s, 15 mm hem." % (
        " and collar" if co is not None else "")]

    fuse = "both %s and %s" % (ff.ref, nf.ref)
    if co is not None:
        fuse = "ONE %s (the %s collar), %s" % (co.ref, "outer" if collar == "stand" else "upper", fuse)
    first = ["Fuse interfacing to %s." % fuse,
             "Staystitch the necklines of %s and %s at 8 mm." % (bk.ref, fr.ref)]
    if L:
        linings.prep(G)
    else:
        first.append("%s the inner (free) edges of the facings." % finish(m, "Seam"))
    if not zipped:
        first.append("Mark the buttonholes and buttons on the fronts.")
    G.step("Interface, staystitch" if L else "Interface, staystitch, finish edges", first,
           sew=([] if L else [[(ff, "inner")], [(nf, "inner")]]) + [[(fr, "neck")], [(bk, "neck")]],
           show=[co] if co is not None else [])
    made_one = False
    if chest:
        G.step("Chest pocket",
               [pocket_how(m)[0] % cp.ref, pocket_how(m)[1],
                "Pin it on the LEFT front (lay the front right side up with the CF on your left) on "
                "the CHEST POCKET placement and edgestitch the sides and bottom; reinforce the top "
                "corners with small triangles."],
               sew=[[(cp, "edge")]], show=[fr])
        made_one = True
    if lower:
        if made_one:
            body = ["Make the two %s the same way and edgestitch one to each front on the POCKET "
                    "placement." % lp.ref]
        else:
            body = [pocket_how(m)[0] % ("each " + lp.ref), pocket_how(m)[1],
                    "Pin one on each front on the POCKET placement and edgestitch the sides and "
                    "bottom; reinforce the top corners with small triangles."]
        G.step("Lower patch pockets", body, sew=[[(lp, "edge")]], show=[fr])
    if flaps:
        G.step("Pocket flaps", [FLAP_HOW[0] % fp.ref, FLAP_HOW[1]],
               sew=[[(fp, "edge")], [(fp, "top")]], show=[fr])
    G.step("Shoulders",
           ["Sew %s to %s at the shoulders, right sides together, 15 mm; press open." % (fr.ref, bk.ref)] +
           (linings.shoulder_lines(L, ff, nf) if L else ["Do the same with the facings: %s to %s." % (ff.ref, nf.ref)]),
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + (linings.shoulder_sew(L, ff, nf) if L else
                                                         [[(ff, "shoulder"), (nf, "shoulder")]]))
    faced_with = "facing and lining unit" if L else "facing unit"
    ends = "collar ends at the CF edges" if zipped else "collar ends on the N notches (CF)"
    if collar == "stand":
        G.step("Outer collar to the vest",
               ["Pin the INTERFACED %s to the vest neckline right sides together: CB fold to CB, E "
                "notches on the shoulder seams, %s. Sew at 10 mm, clip the "
                "neckline allowance, press it toward the collar." % (co.ref, ends)],
               sew=[[(co, "neck"), (fr, "neck"), (bk, "neck")]])
        G.step("Inner collar to the facings",
               ["Sew the second %s to the joined facings' neckline the same way." % co.ref],
               sew=[[(co, "neck"), (ff, "neck"), (nf, "neck")]])
    elif collar == "point":
        G.step("Make the collar",
               ["Sew the two %s pieces right sides together along the ends and outer edge at 10 mm. "
                "Trim, clip the points, turn, press with the seam rolled slightly to the under "
                "collar, topstitch 6 mm." % co.ref],
               sew=[[(co, "end"), (co, "outer")]])
        G.step("Baste the collar on",
               ["Baste the collar to the vest neckline with the UNDER collar against the vest's "
                "right side: CB to CB, E notches on the shoulder seams, %s%s." % (
                    ends, " (keep the ends 15 mm clear of the raw CF edges: the zip goes there)"
                    if zipped else "")],
               sew=[[(co, "neck"), (fr, "neck"), (bk, "neck")]])
    if zipped:
        top_stop = ("10 mm below the collar's top seam line" if collar == "stand"
                    else "20 mm below the raw neck edge")
        G.step("Baste the zip",
               ["Separate the zip. Lay each half face down on the right side of a front along the CF "
                "edge, teeth pointing in, tape edge on the raw edge; the bottom stop sits on the "
                "hem line (15 mm above the raw hem) and the top stop %s. Fold the tape tops out at "
                "45 deg. Baste at 6 mm with a zipper foot." % top_stop],
               sew=[[(fr, "cf")]])
    edge_txt = "up the CF at 15 mm (zipper foot)" if zipped else "up the front edge at 15 mm"
    between = "zip in between" if zipped else "edges matching"
    if collar == "stand":
        G.step("Facings on (zip sandwiched)" if zipped else "Face the fronts",
               ["Lay the %s on the vest right sides together, %s. Sew in one "
                "pass per side: across the facing bottom on the hem line, %s, %sup the collar end, "
                "along the collar top at 10 mm to the CB, and on down the other side." % (
                    faced_with, between, edge_txt, "" if zipped else "along the neckline to the N notch, "),
                "Trim and clip the corners, turn right side out, press, and topstitch 6 mm along "
                "the fronts and collar."],
               sew=[[(fr, FE), (ff, FE)], [(fr, "hem"), (ff, "hem")], [(co, "end")], [(co, "top")]])
    else:
        G.step("Facings on (zip sandwiched)" if zipped else "Face the fronts",
               ["Lay the %s on the vest right sides together, %s%s, shoulder seams "
                "matching. Sew in one pass per side: across the facing bottom on the hem line, %s, "
                "round the neckline at 10 mm to the CB, and on down the other side." % (
                    faced_with, between, ", the collar sandwiched too" if co is not None else "", edge_txt),
                "Trim, clip the corners and the neckline curve, turn right side out, understitch "
                "the facing round the neck where you can, press, and topstitch 6 mm along the "
                "fronts%s." % ("" if co is not None else " and neckline")],
               sew=[[(fr, FE), (ff, FE)], [(fr, "hem"), (ff, "hem")],
                    [(fr, "neck"), (bk, "neck"), (ff, "neck"), (nf, "neck")]])
    G.step("Side seams",
           ["Sew %s to %s at the sides, right sides together, matching the A notches, 15 mm. "
            "Press open%s." % (fr.ref, bk.ref, "" if L else " and %s each allowance" % finish(m, "seam")),
            L and "Sew %s to %s at the sides the same way." % (L.fr.ref, L.bk.ref)],
           sew=[[(fr, "side"), (bk, "side")]] + (linings.side_sew(L) if L else []))
    if L:
        G.step("Hem",
               ["Through an open armhole, between the vest and its lining, pin the two hems right sides together, side seams matching, "
                "and sew at 15 mm from facing to facing. Turn it back right side out and press: the lining is 5 mm shorter, so the "
                "seam lies just inside.",
                "Close the last 50 mm of the facing seams by hand."],
               sew=[[(fr, "hem"), (ff, "hem"), (L.fr, "hem")], [(bk, "hem"), (L.bk, "hem")]])
    G.step("Bind the armholes",
           [L and "Lay the vest and its lining flat on each other, shoulder and side seams matching, and baste the armholes together 6 mm "
            "from the edge: from here on the two are one.",
            "Open one fold of the bias tape and sew it to the right side of each armhole along "
            "the 10 mm seam line, overlapping the ends 10 mm at the side seam.",
            "Trim the allowance to 5 mm, clip the curve, turn the tape completely to the inside "
            "and edgestitch it down from the outside."],
           sew=linings.armhole_sew(L, fr, bk) if L else [[(fr, "armhole")], [(bk, "armhole")]])
    if L:
        G.step("Finish",
               ["Stitch in the ditch of the shoulder seams to hold the facings and the lining. %sPress." % (
                   "Add snaps to the flaps if wanted. " if flaps else "")],
               show=[fr])
    else:
        G.step("Hem and finish",
               ["Turn the hem up 15 mm (raw edge tucked under 5 mm) and stitch, from facing to "
                "facing.",
                "Stitch in the ditch of the shoulder seams to hold the facings; tack the facing "
                "edges to the hem. %sPress." % ("Add snaps to the flaps if wanted. " if flaps else "")],
               sew=[[(fr, "hem"), (bk, "hem")]])
    if not zipped:
        G.step("Buttonholes and buttons",
               ["Work the buttonholes with %s." % finish(m, "buttonhole"),
                "%d horizontal 19 mm buttonholes on the wearer's LEFT front where marked (they "
                "start 3 mm past the CF toward the edge); buttons on the RIGHT front on the CF." % nbut],
               show=[fr])
    return G


# ================================================================== JACKET

def make_jacket(m):
    g = block(m, "jacket")
    b = body_block(m, g)
    opt = design.opts(m, "jacket")
    collar, nbut, lower, chest = opt["collar"], opt["buttons"], opt["lower_pockets"], opt["chest_pocket"]
    zipped = opt["closure"] == "zip"
    flaps = lower and opt["flaps"]
    lined = opt["lining"]
    words = {4: "four", 5: "five", 6: "six", 7: "seven", 8: "eight", 9: "nine"}
    def blurb():
        lp_ = "two flapped lower patch pockets" if flaps else "two lower patch pockets"
        return "%s %s-front work jacket: %s, %s, %sone-piece set-in sleeves." % (
            {"none": "Unlined", "body": "Lined (the body)", "full": "Fully lined"}[lined],
            "zip" if zipped else "button", {"point": "point collar", "stand": "stand-up collar", "none": "no collar"}[collar],
            "a separating zip" if zipped else words[nbut] + " buttons",
            {(True, True): lp_ + " and a chest pocket, ",
             (True, False): lp_ + ", ", (False, True): "a chest pocket, ",
             (False, False): ""}[(lower, chest)])
    G = Garment("jacket", "Chore jacket", "J",
                {"self": ("cotton canvas, duck, denim or heavy twill", 1450),
                 "interfacing": ("medium fusible interfacing", 1120)}, blurb())
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 35.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    ext, fd = 0.0 if zipped else 25.0, 20.0        # button overlap past the CF
    FE = "cf" if zipped else "front edge"
    fd = max(fd, b["front_drop"])                  # belly: extra front length at CF
    xb, xf = b["xb"], b["xf"]

    o = Outline(b["nape"])
    o.to(P(0, hy), 0, "cb")
    sxb = b["side_x"](xb, hy)
    o.to(P(sxb, hy), HEM, "hem")
    o.to(b["ub"], SA, "side")
    o.path(list(reversed(b["back_arm"])), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 1, "fold")], fold=[(b["nape"], P(0, hy))]))
    bk.notch(P(b["side_x"](xb, wy), wy), "A")
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    bk.lines.append(([P(0, hy), P(sxb, hy)], "fold"))
    bk.texts.append((P(30, hy - 8), "HEM LINE", 12, 0))
    bk.lines.append(([P(0, wy), P(xb, wy)], "ref"))
    bk.texts.append((P(30, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(150, 120), P(150, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 70)

    sxf = b["side_x"](xf, hy)
    hem_y = lambda x: hy + fd * (1 - (x + ext) / (sxf + ext))
    o = Outline(P(0, b["fnd"]))
    if ext:
        o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.to(P(-ext, hem_y(-ext)), SA, FE)
    o.to(P(sxf, hy), HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 2, "pair")]))
    fr.notch(P(b["side_x"](xf, wy), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    if collar != "none":
        fr.notch(P(0, b["fnd"]), "N")
    fr.lines.append(([P(0, b["fnd"] + 4), P(0, hem_y(0) - 4)], "cf"))
    fr.texts.append((P(6, b["fnd"] + 70), "CF / ZIP EDGE" if zipped else "CF", 12, -90))
    fr.lines.append(([P(-ext, hem_y(-ext)), P(sxf, hy)], "fold"))
    by = np.linspace(b["fnd"] + 20, hy - 130, nbut)
    for y in () if zipped else by:
        fr.buttons.append((P(0, y), 11))
        fr.holes.append((P(-3, y), P(22, y)))
    cw, ch, cx, cy = 150.0, 170.0, 60.0, sd - 50
    if chest:
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["cx"], q["cy"]) for x in rounded_rect_bottom(q["cw"], q["ch"], 15)],
                          dict(cx=cx, cy=cy, cw=cw, ch=ch), [("cx", 40.0), ("cy", sd), ("cw", 110.0), ("ch", 130.0)])
        cw, ch, cx, cy = q["cw"], q["ch"], q["cx"], q["cy"]
        G.check_min("jacket chest pocket inside the front (mm)", c, PLACE_MIN)
    pw, ph, px, py = 210.0, 230.0, 45.0, wy + 25
    if lower:
        top = max(wy - 60, (cy + ch + 25 + (18 if flaps else 0)) if chest else 0)
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["px"], q["py"]) for x in rounded_rect_bottom(q["pw"], q["ph"], 25)]
                          + ([P(q["px"] - 5, q["py"] - 18), P(q["px"] + q["pw"] + 5, q["py"] - 18)] if flaps else []),
                          dict(px=px, py=py, pw=pw, ph=ph), [("py", min(py, top)), ("ph", 140.0), ("pw", 170.0)])
        pw, ph, px, py = q["pw"], q["ph"], q["px"], q["py"]
        if c < PLACE_MIN:
            lower = flaps = False
            G.blurb = blurb()
            G.prep.append("No lower pockets: this jacket ends %.0f mm below the waist, too short for "
                          "them (they would reach the hem)." % (hy - wy))
    if lower:
        fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 25)]
        fr.lines.append((fin + [fin[0]], "place"))
        fr.texts.append((P(px + 12, py + 30), "PATCH POCKET", 13, 0))
    if flaps:
        fr.lines.append(([P(px - 5, py - 18), P(px + pw + 5, py - 18)], "pocket"))
        fr.texts.append((P(px + 12, py - 26), "FLAP LINE", 11, 0))
    if chest:
        cfin = [q + P(cx, cy) for q in rounded_rect_bottom(cw, ch, 15)]
        fr.lines.append((cfin + [cfin[0]], "place"))
        fr.texts.append((P(cx + 8, cy + 26), "CHEST POCKET", 11, 0))
        fr.texts.append((P(cx + 8, cy + 46), "LEFT FRONT ONLY", 11, 0))
    fr.grain = (P(290, 150), P(290, wy))
    fr.label_at = P(xf * 0.55, b["fnd"] + 120)
    if not zipped:
        fr.info = ["buttonholes: wearer's LEFT front", "buttons: RIGHT front on CF"]

    s40 = b["hps"] + unit(b["sp"] - b["hps"]) * 40
    inner = catmull([s40, P(105, sd), P(85, hy - 100), P(85, hem_y(85))], 10)
    o = Outline(P(0, b["fnd"]))
    if ext:
        o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.to(P(-ext, hem_y(-ext)), SA, FE)
    o.to(inner[-1], HEM, "hem")
    o.path(list(reversed(inner)), 0, "inner")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    ff = G.add(Piece.build(T, "FRONT FACING", o, NSA, [("self", 2, "pair"), ("interfacing", 2, "pair")],
                           info=["inner edge: %s, no SA" % finish(m, "facing")]))
    if collar != "none":
        ff.notch(P(0, b["fnd"]), "N")
    ff.lines.append(([P(-ext, hem_y(-ext)), inner[-1]], "fold"))
    ff.grain = (P(30, 200), P(30, hy - 100))
    ff.label_at = P(40, (sd + hy) / 2)
    ff.label_rot = -90

    s40b = b["hps_b"] + unit(b["sp"] - b["hps_b"]) * 40          # the back's own shoulder
    inner_b = cubic(s40b, s40b + P(-5, 45), P(30, 95), P(0, 95))
    o = Outline(b["nape"])
    o.path(list(reversed(b["back_neck"])), NSA, "neck")
    o.to(s40b, SA, "shoulder")
    o.path(inner_b, 0, "inner")
    nf = G.add(Piece.build(T, "BACK NECK FACING", o, 0, [("self", 1, "fold"), ("interfacing", 1, "fold")],
                           close_edge="cb", fold=[(P(0, 95), b["nape"])]))
    nf.grain = (P(25, 35), P(25, 85))
    nf.label_at = P(75, 60)

    NL = plen(b["back_neck"]) + plen(b["front_neck"])
    stand = 60.0
    col = None
    if collar == "point":
        col = point_collar(G, T, b, NSA)
    elif collar == "stand":
        col = stand_collar(G, T, b, NSA, stand)

    B = m["bicep"] + 110
    s = sleeve_base(b, B, 310.0, m["sleeve"] + 15 - g["sh_ext"], 15.0)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, 40.0, [("self", 2, "pair")]))

    lp = cp = fp = None
    if lower:
        lp = G.add(patch_pocket(T, "LOWER POCKET", pw, ph, 25, 40, [("self", 2, "two")]))
    if flaps:
        fp = pocket_flap(G, T, "POCKET FLAP", pw + 10, 75, 20, (P(30, 10), P(30, 65)), P((pw + 10) / 2 + 20, 38))
        G.check("jacket pocket flap vs pocket width + 10", fp.edge_len("top"), pw + 10, 1)
    if chest:
        cp = G.add(patch_pocket(T, "CHEST POCKET", cw, ch, 15, 35, [("self", 1, "single")],
                                info=["left front only"]))
    L = None
    if lined != "none":
        L = linings.faced(G, "jacket", bk, fr, ff, nf, sl if lined == "full" else None)
        G.fabrics["lining"] = ("flannel, cotton lawn or viscose twill%s" % (
            "; a smooth one lets the sleeves slide over a sweater" if L.sl else ""), linings.WIDE)

    G.check("jacket side seam back vs front", bk.edge_len("side"), fr.edge_len("side"), 4)
    G.check("jacket shoulder seam back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    if col is not None:
        G.check("jacket collar neck vs neckline (CB to CF)", col.edge_len("neck"), NL, 2)
    G.check("jacket sleeve cap vs armhole + 15 ease", s["cap_len"], b["ah"] + 15, 2)
    G.check("jacket facing shoulders back vs front", nf.edge_len("shoulder"), ff.edge_len("shoulder"), 1)
    G.check_min("jacket waist ease (finished - body waist)", 2 * (b["side_x"](xb, wy) + b["side_x"](xf, wy)) - m["waist_body"], g["waist_ease"] - 1)

    G.finished = [("chest", b["Cf"]), *check_hips(G, "jacket", b, g), ("length, back neck to hem", hy - 20),
                  ("sleeve length from shoulder", s["SL"]), ("armhole", b["ah"])]
    if collar == "stand":
        G.finished.append(("collar height", stand))
    zl = hem_y(0) - b["fnd"] + ((stand - 10) if collar == "stand" else -10.0)      # a stand-up collar: the zip goes up it
    zin = stock_zip(zl, [18, 20, 22, 24, 26, 28, 30, 32])
    G.notions = [("1 separating zip, %d in (needs %s: shorten from the top)" % (zin, inch(zl))) if zipped
                 else "%d buttons 22 mm (7/8 in)" % nbut, "0.7 m fusible interfacing",
                 "polyester thread + topstitching thread"]
    if flaps:
        G.notions.insert(1, "2 buttons 15 mm (5/8 in) for the pocket flaps (optional)")
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neck%s, 35 mm body hem, 40 mm "
              "sleeve hems." % (" and collar" if col is not None else "")]

    if L:
        linings.prep(G)
    fuse = "both %s and %s" % (ff.ref, nf.ref)
    if col is not None:
        fuse = "both %s, %s and ONE %s (the %s collar)" % (
            ff.ref, nf.ref, col.ref, "upper" if collar == "point" else "outer")
    if flaps:
        fuse += ", and one of each %s pair" % fp.ref
    G.step("Interface and mark",
           ["Fuse interfacing to %s." % fuse,
            "Staystitch the necklines at 8 mm.%s" % ("" if L else " %s the facings' inner edges." % finish(m, "Seam")),
            ("Mark the pocket placements." if (lower or chest) else None) if zipped else
            "Mark the %sbuttonholes and buttons." % ("pocket placements, " if (lower or chest) else "")],
           sew=[] if L else [[(ff, "inner")], [(nf, "inner")]], show=[col] if col is not None else [])
    if lower or chest:
        where = " and ".join(t for t, on in (("%s to each front" % (lp.ref if lp else ""), lower),
                                             ("%s to the LEFT front (front right side up, CF on "
                                              "your left)" % (cp.ref if cp else ""), chest)) if on)
        G.step("Patch pockets",
               ["%s each pocket's top edge, fold the top facing to the RIGHT side on the fold "
                "line, stitch the sides at 10 mm, turn, press the 10 mm allowances under." % finish(m, "Seam"),
                "Edgestitch %s on the placement%s; bar-tack the top corners." % (
                    where, "s" if (lower and chest) else "")],
               sew=[[(p_, "edge")] for p_ in (lp, cp) if p_ is not None], show=[fr])
    if flaps:
        G.step("Pocket flaps", [FLAP_HOW[0] % fp.ref, FLAP_HOW[1],
                                "Sew a button on each pocket under its flap and a buttonhole in the flap, "
                                "if you want them closed."],
               sew=[[(fp, "edge")], [(fp, "top")]], show=[fr])
    G.step("Shoulders",
           ["Sew %s to %s at the shoulders, 15 mm; press open." % (fr.ref, bk.ref)] + linings.shoulder_lines(L, ff, nf) if L else
           ["Sew %s to %s at the shoulders, 15 mm; press open and %s." % (fr.ref, bk.ref, finish(m, "unlined")),
            "Sew %s to %s at the shoulders the same way." % (ff.ref, nf.ref)],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + (linings.shoulder_sew(L, ff, nf) if L else
                                                         [[(ff, "shoulder"), (nf, "shoulder")]]))
    faced_with = "facing and lining unit" if L else "facing unit"
    if collar == "point":
        G.step("Make the collar",
               ["Sew the two %s pieces right sides together along the ends and outer edge at 10 mm. "
                "Trim, clip the points, turn, press with the seam rolled slightly to the under "
                "collar, topstitch 6 mm." % col.ref],
               sew=[[(col, "end"), (col, "outer")]])
        G.step("Baste the collar on",
               ["Baste the collar to the jacket neckline with the UNDER collar against the jacket's "
                "right side: CB to CB, E notches on the shoulder seams, collar ends on the N "
                "notches (CF)."],
               sew=[[(col, "neck"), (fr, "neck"), (bk, "neck")]])
    elif collar == "stand":
        G.step("Outer collar to the jacket",
               ["Pin the INTERFACED %s to the jacket neckline right sides together: CB fold to CB, "
                "E notches on the shoulder seams, collar ends on the N notches (CF). Sew at 10 mm, "
                "clip the neckline allowance, press it toward the collar." % col.ref],
               sew=[[(col, "neck"), (fr, "neck"), (bk, "neck")]])
        G.step("Inner collar to the facings",
               ["Sew the second %s to the joined facings' neckline the same way." % col.ref],
               sew=[[(col, "neck"), (ff, "neck"), (nf, "neck")]])
    if zipped:
        G.notes["zip_mm"] = zl
        G.step("Baste the zip",
               ["Separate the zip. Lay each half face down on the right side of a front along the CF edge, teeth pointing in, "
                "tape edge on the raw edge; the bottom stop sits on the HEM LINE and the top stop %s. Fold the tape tops out at "
                "45 deg. Baste at 6 mm with a zipper foot." % (
                    "10 mm below the collar's top seam line" if collar == "stand" else "20 mm below the raw neck edge")],
               sew=[[(fr, "cf")]])
    faced = "Facings on (zip sandwiched)" if zipped else "Face the fronts"
    if collar == "stand":
        G.step(faced,
               ["Lay the %s on the jacket right sides together, %scollar seams matching. Sew "
                "from the hem %s, %sup the "
                "collar end, along the collar top at 10 mm to the CB, and on down the other side." % (
                    (faced_with, "zip in between, ", "up the CF at 15 mm (zipper foot)", "") if zipped else
                    (faced_with, "", "up the front edge at 15 mm", "along the neckline to the N notch, ")),
                "At each front's bottom, sew across the facing on the HEM LINE so the corner turns "
                "cleanly. Trim, clip the corners, turn, press."],
               sew=[[(fr, FE), (ff, FE)], [(col, "end")], [(col, "top")],
                    [(fr, "hem"), (ff, "hem")]])
    else:
        G.step(faced,
               ["Lay the %s on the jacket right sides together, %s%sshoulder seams%s "
                "matching. Sew from the hem up the front edge%s, round "
                "the neckline and down the other front at 15 mm (10 mm at the neck)." % (
                    faced_with, "zip in between, " if zipped else "",
                    "collar sandwiched, " if col is not None else "",
                    " and N notches" if col is not None else "", " (zipper foot)" if zipped else ""),
                "At each front's bottom, sew across the facing on the HEM LINE so the corner turns "
                "cleanly. Trim, clip the neckline, turn, understitch the facing where you can, "
                "press."],
               sew=[[(fr, FE), (ff, FE)], [(fr, "neck"), (ff, "neck")], [(bk, "neck"), (nf, "neck")],
                    [(fr, "hem"), (ff, "hem")]])
    G.step("Set in the sleeves (flat)",
           ["Run two rows of long stitches in the cap allowance between B and C. Pin %s to the "
            "armhole right sides together: D to the shoulder seam, B to B, C to C. Pull up the "
            "ease (15 mm) evenly, sew at 15 mm, %s, press toward the %s." % (
                sl.ref, "trim to 10 mm" if L and L.sl else finish(m, "seam"), "body, where the lining will cover it" if L and not L.sl else "sleeve")],
           sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
    G.step("Side seams and underarms in one",
           ["Sew from the sleeve hem through the underarm to the body hem at 15 mm, matching A "
            "and the armhole seams. %s." % ("Press open" if L and L.sl else finish(m, "Seam") + ", press")] +
           (linings.side_lines(L) if L else []),
           sew=[[(fr, "side"), (bk, "side")], [(sl, "underarm front"), (sl, "underarm back")]] +
               (linings.cap_sew(L) + linings.side_sew(L) if L else []))
    if L:
        G.step("Hems",
               ["Press the body hem up 35 mm on the HEM LINE and leave its raw edge as it is. Sleeves: press 40 mm up%s." % (
                   " in the same way" if L.sl else ", turn the raw edge under 10 mm, stitch")] + linings.hem_lines(L, "jacket"),
               sew=linings.hem_sew(L, bk, fr, ff, sl) + ([] if L.sl else [[(sl, "hem")]]))
    else:
        G.step("Hems",
               ["Sleeves: press 40 mm up on the HEM LINE, turn the raw edge under 10 mm, stitch.",
                "Body: press 35 mm up on the HEM LINE, turn the raw edge under 10 mm, stitch from "
                "facing to facing; tack the facings down over the hem."],
               sew=[[(sl, "hem")], [(fr, "hem"), (bk, "hem")]])
    G.step("Topstitch" if zipped else "Topstitch, buttonholes, buttons",
           ["Topstitch 6 mm round the front edges and neckline."] + ([] if zipped else [
            "Work the buttonholes with %s." % finish(m, "buttonhole"),
            "%s 25 mm horizontal buttonholes on the wearer's LEFT front where marked (they start "
            "3 mm past the CF toward the edge); buttons on the RIGHT front on the CF." % words[nbut].capitalize()]),
           show=[fr])
    return G


# ================================================================== SPORT COAT

def make_sport_coat(m):
    g = block(m, "sport_coat")
    b = body_block(m, g)
    G = Garment("sport_coat", "Sport coat", "S",
                {"self": ("wool suiting, tweed, linen or cotton twill", 1450),
                 "lining": ("viscose (Bemberg) lining", 1400),
                 "interfacing": ("medium weft-insertion fusible (tailoring)", 1120),
                 "pocketing": ("cotton pocketing or lining", 1120),
                 "felt": ("melton undercollar felt", None)},
                "")
    opt = design.opts(m, "sport_coat")
    has_flaps, has_chest = opt["flaps"], opt["chest_pocket"]
    G.blurb = ("Two-button single-breasted sport coat: three-piece body (back / side panel / "
               "front), notched lapel, two-piece sleeves with a buttoned cuff vent, jetted %s"
               "pockets, %sa centre-back vent and a full lining. Fusible "
               "(not hand-padded) construction." % ("flap " if has_flaps else "",
                                                    "a chest welt pocket, " if has_chest else ""))
    T = G.title.upper()
    SA, NSA, HEM, LHEM = 15.0, 10.0, 40.0, 15.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    Wt = b["Cf"] / 2
    ext, fd = 20.0, 20.0
    fd = max(fd, b["front_drop"])                  # belly: extra front length at CF

    def f_sup(y, yt):
        if y <= yt:
            return 0.0
        if y <= wy:
            return math.sin(math.pi / 2 * (y - yt) / (wy - yt))
        return math.cos(math.pi / 2 * min(1.0, (y - wy) / (hy - wy)))

    def hem_X(X):
        return hy if X <= b["xb"] else hy + fd * (X - b["xb"]) / (Wt - b["xb"])

    ytb = sd - 40
    upper_b, lower_b = split_at_y(b["back_arm"], ytb)
    Pb = upper_b[-1]
    xcb = lambda y: Pb[0] + 3 * min(1, (y - ytb) / (wy - ytb)) + 2 * max(0, (y - wy) / (hy - wy))
    # waist suppression (back seam, both panel seams, dart) is scaled down if the full amount
    # would leave less than waist_ease over the body waist; the 15 mm CB swayback stays
    sup0 = dict(back=20.0, pan_b=15.0, front=20.0, pan_f=15.0, dart=16.0)
    s_max = (b["Cf"] - m["waist_body"] - g["waist_ease"]) / 2 - 15.0
    ksup = min(1.0, s_max / sum(sup0.values()))
    if ksup >= 0:
        sup = {k: v * ksup for k, v in sup0.items()}
    else:   # not even a straight coat is enough: no dart, the four panel seams flare out
        seams = sum(v for k, v in sup0.items() if k != "dart")
        sup = {k: (0.0 if k == "dart" else v * s_max / seams) for k, v in sup0.items()}
    s_back, s_pan_b = sup["back"], sup["pan_b"]
    # hips wider than the coat: below the waist the four panel seams flare out, just enough for the smallest hip ease
    at = hip_level(m, g, wy, hy)
    suppressed = sum(v for k, v in sup.items() if k != "dart")
    hip_plain = b["Cf"] - 2 * (15.0 + suppressed * f_sup(at[0], ytb)) if at else 0.0       # (15: the centre back seam)
    flare = max(0.0, (at[1] + g["hip_min"] - hip_plain) / 8) if at else 0.0
    out = lambda y: flare * (1 - math.cos(math.pi * min(1.0, max(0.0, y - wy) / (at[0] - wy)))) / 2 if flare else 0.0
    b.update(hip=hip_plain + 8 * flare if at else None, hip_body=at[1] if at else None, at_hips=bool(at and at[2]))
    ys = np.linspace(ytb, hy, 50)
    back_edge = [P(xcb(y) - s_back * f_sup(y, ytb) + out(y), y) for y in ys]
    panel_b_edge = [P(xcb(y) + s_pan_b * f_sup(y, ytb) - out(y), y) for y in ys]
    back_edge[-1] = P(back_edge[-1][0], hy)
    panel_b_edge[-1] = P(panel_b_edge[-1][0], hem_X(panel_b_edge[-1][0]))

    ytf = sd - 35
    upper_f, lower_f = split_at_y(b["front_arm"], ytf)
    Pf = upper_f[-1]
    xcf = lambda y: Pf[0] + 5 * min(1, (y - ytf) / (wy - ytf)) + 5 * max(0, (y - wy) / (hy - wy))
    s_front, s_pan_f = sup["front"], sup["pan_f"]
    front_edge_f = [P(xcf(y) - s_front * f_sup(y, ytf) + out(y), y) for y in np.linspace(ytf, hy, 50)]
    panel_f_edge_X = [P(Wt - (xcf(y) + s_pan_f * f_sup(y, ytf)) + out(y), y) for y in np.linspace(ytf, hy, 50)]
    fh = lambda x: hy + fd * (1 - x / (Wt - b["xb"]))
    front_edge_f[-1] = P(front_edge_f[-1][0], fh(front_edge_f[-1][0]))
    panel_f_edge_X[-1] = P(panel_f_edge_X[-1][0], hem_X(panel_f_edge_X[-1][0]))

    # ---- BACK (CB seam with swayback + centre vent), cut 2
    cbx = lambda y: 0 if y <= b["ab"][1] else 15 * math.sin(math.pi / 2 * min(1, (y - b["ab"][1]) / (wy - b["ab"][1])))
    vent_top = hy - 260
    o = Outline(b["nape"])
    o.path([P(cbx(y), y) for y in np.linspace(b["nape"][1], vent_top, 40)], SA, "cb")
    o.to(P(15 - 40, vent_top + 40), SA, "vent")
    o.to(P(15 - 40, hy), SA, "vent")
    o.to(back_edge[-1], HEM, "hem")
    o.path(list(reversed(back_edge)), SA, "panel seam")
    o.path(list(reversed(upper_b)), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 2, "pair")]))
    bk.notch(P(xcb(wy) - s_back, wy), "H", double=True)
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    bk.notch(P(15, vent_top), "V")
    bk.lines.append(([P(15, vent_top), P(15, hy)], "cf"))
    bk.texts.append((P(22, vent_top + 30), "CB / VENT FOLD", 11, -90))
    bk.lines.append(([P(-25, hy), back_edge[-1]], "fold"))
    bk.texts.append((P(40, hy - 8), "HEM LINE", 12, 0))
    bk.lines.append(([P(cbx(wy), wy), P(xcb(wy) - s_back, wy)], "ref"))
    bk.texts.append((P(40, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(120, 120), P(120, hy - 80))
    bk.label_at = P(130, sd + 40)
    bk.info = ["vent: RIGHT back's extension folds under,", "LEFT back's lies flat (underlap)"]

    def side_panel(name, hem_sa, cuts):
        lower_f_X = [P(Wt - q[0], q[1]) for q in lower_f]
        o = Outline(Pb)
        o.path(panel_b_edge, SA, "back seam")
        o.to(panel_f_edge_X[-1], hem_sa, "hem")
        o.path(list(reversed(panel_f_edge_X)), SA, "front seam")
        o.path(lower_f_X, SA, "armhole")
        o.path(list(reversed(lower_b)), SA, "armhole")
        pts, sa, edges = o.close(SA, "armhole")
        dx = -Pb[0] + 20
        pc = Piece(T, name, [q + P(dx, 0) for q in pts], sa, cuts, edges=edges)
        pc.notch(P(xcb(wy) + s_pan_b + dx, wy), "H", double=True)
        pc.notch(P(Wt - (xcf(wy) + s_pan_f) + dx, wy), "A")
        pc.notch(P(b["xb"] + dx, sd), "U")
        pc.texts.append((P(b["xb"] + dx - 30, sd + 22), "SIDE SEAM PT", 10, 0))
        pc.grain = (P(b["xb"] + dx, sd + 60), P(b["xb"] + dx, hy - 80))
        pc.label_at = P(b["xb"] + dx, wy - 60)
        pc.label_rot = -90
        pc.combined_dx = dx
        return pc

    sp_ = G.add(side_panel("SIDE PANEL", HEM, [("self", 2, "pair")]))
    sp_.lines.append(([P(sp_.bbox[0] + 15, hem_X(Wt / 2)), P(sp_.bbox[1] - 15, hem_X(Wt / 2))], "ref"))

    # ---- FRONT with notched lapel (front coords: x from CF, lapel side = -x)
    hps, spt = b["hps"], b["sp"]
    R0 = hps + unit(hps - spt) * 20
    y_break = wy
    Bp = P(-ext, y_break)
    r = unit(Bp - R0)
    nl = np.array([-r[1], r[0]])
    pp = lambda u, v: R0 + r * u + nl * v
    Lr = float(np.hypot(*(Bp - R0)))
    Wl = 88.0                                       # lapel width (~3.5 in)
    Gc = pp(55, 0)
    Tp = pp(95, Wl + 4)
    gdir = unit(Tp - Gc)
    Nk = Gc - gdir * 25
    Nc = Tp - gdir * 38                             # collar notch (collar ends here)
    neck = cubic(hps, hps + P(-2, 22), Nk + P(8, -18), Nk, 12)
    lapel = cubic(Tp, pp(95 + 130, Wl + 2), pp(Lr * 0.70, Wl * 0.55), Bp, 30)
    hyf = hy + fd
    cut0 = P(-ext, hyf - 90)
    xcut = -ext + 85
    cutaway = cubic(cut0, P(-ext, hyf - 35), P(-ext + 30, fh(xcut)), P(xcut, fh(xcut)), 14)
    hem_front = [P(x, fh(x)) for x in np.linspace(xcut, front_edge_f[-1][0], 6)]
    o = Outline(hps)
    o.to(spt, SA, "shoulder")
    o.path(upper_f, SA, "armhole")
    o.path(front_edge_f, SA, "panel seam")
    o.path(list(reversed(hem_front)), HEM, "hem")
    o.path(list(reversed(cutaway)), SA, "front edge")
    o.to(Bp, SA, "front edge")
    o.path(list(reversed(lapel)), SA, "lapel")
    o.to(Nc, NSA, "lapel top")
    o.to(Nk, NSA, "gorge")
    o.path(list(reversed(neck)), NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 2, "pair"), ("interfacing", 2, "pair")]))
    fr.notch(P(xcf(wy) - s_front, wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.notch(Nc, "N")
    fr.notch(Bp, "K")
    fr.lines.append(([R0, Bp], "roll"))
    fr.texts.append(((R0 + Bp) / 2 + P(12, 0), "ROLL LINE", 11, -math.degrees(math.atan2(r[1], r[0]))))
    fr.lines.append(([P(0, b["fnd"] + 40), P(0, hy + fd - 5)], "cf"))
    # two buttons 100 mm apart, closer on a coat cut short (the second stays 45 mm above the hem)
    for y in (y_break, y_break + max(60.0, min(100.0, hy - 45 - y_break))):
        fr.buttons.append((P(0, y), 10))
        fr.holes.append((P(-3, y), P(24, y)))
    yp = wy + 75
    xd, dart_w = 125.0, sup["dart"]
    d_top = P(xd, sd + 50)
    dl = catmull([d_top, P(xd - dart_w / 2, wy), P(xd - 4, yp)], 10)
    dr = catmull([d_top, P(xd + dart_w / 2, wy), P(xd + 4, yp)], 10)
    if dart_w >= 3:
        fr.lines.append((dl, "dart"))
        fr.lines.append((dr, "dart"))
    if dart_w >= 3:
        fr.texts.append((d_top + P(-12, -10), "DART", 11, 0))
    pk_x0, pk_len = 75.0, 170.0
    spoly = [q - P(sp_.combined_dx, 0) for q in sp_.seam]
    # the mouth is pk_len long as sewn (the flap, jetting and bag): from pk_x0 on the front
    # to the panel seam, the rest on across the side panel from its seam. (Laid flat the two
    # differ from the block there: the waist shaping takes cloth out between them, or on a
    # straight coat adds it.) The panel's front seam is its edge toward Wt - x.
    # A small coat's side panel is too narrow there for the full length: the pocket gets
    # shorter (flap, jetting and bag with it), its end 20 mm clear of the back panel seam.
    pan = hline_inside(spoly, yp, -1e5, 1e5)
    f_len = sum(c - a for a, c in hline_inside(fr.seam, yp, pk_x0, pk_x0 + pk_len))
    if pan and f_len < pk_len:
        pk_len = min(pk_len, f_len + (pan[-1][1] - pan[-1][0]) - 20.0)
    G.check_min("sport coat pocket mouth (mm, 170 where it fits)", pk_len, 130.0)
    on_front = hline_inside(fr.seam, yp, pk_x0, pk_x0 + pk_len)
    rest = pk_len - sum(c - a for a, c in on_front)
    on_panel = [(max(pan[-1][0], pan[-1][1] - rest), pan[-1][1])] if rest > 0.5 and pan else []
    G.check("sport coat pocket mouth sewn (front + side panel) vs flap",
            sum(c - a for a, c in on_front + on_panel), pk_len, 1)
    for a, c in on_front:
        fr.lines.append(([P(a, yp), P(c, yp)], "pocket"))
    fr.texts.append((P(pk_x0, yp + 18), "FLAP POCKET MOUTH" if has_flaps else "JETTED POCKET MOUTH", 11, 0))
    for a, c in on_panel:
        sp_.lines.append(([P(a + sp_.combined_dx, yp), P(c + sp_.combined_dx, yp)], "pocket"))
    wy0 = sd - 20
    cwl = 105.0                                   # chest welt length (the CHEST WELT piece)
    if has_chest:
        # on a narrow front the welt moves toward the centre front, then lower, then gets
        # shorter, until it is clear of the armhole
        welt_at = lambda q: [P(q["x"], wy0 + 8 + q["dy"]), P(q["x"] + q["l"], wy0 - 10 + q["dy"])]
        q, c = fit_inside(fr.seam, welt_at, dict(x=150.0, dy=0.0, l=cwl), [("x", 95.0), ("dy", 45.0), ("x", 45.0),
                                                                        ("l", 85.0)])
        cwl = q["l"]
        G.check_min("sport coat chest welt inside the front (mm)", c, PLACE_MIN)
        fr.lines.append((welt_at(q), "pocket"))
        fr.texts.append((P(q["x"], wy0 + 30 + q["dy"]), "CHEST WELT (LEFT)", 11, 0))
    fr.grain = (P(60, 160), P(60, wy - 40))
    fr.label_at = P(118, wy + 200)          # centred in the width below the pocket mouth
    fr.info = ["lapel %.0f mm; break (K) at top button" % Wl, "holes: wearer's LEFT front"]

    # ---- FRONT FACING (includes lapel); inner edge clear of the dart and pocket mouth
    s40 = hps + unit(spt - hps) * 40
    xin = 72.0
    inner = catmull([s40, P(130, 160), P(100, sd + 20), P(62, wy + 60), P(xin, hyf - 25)], 12)
    inner_full = inner + [P(xin, fh(xin))]
    o = Outline(hps)
    o.to(s40, SA, "shoulder")
    o.path(inner_full, SA, "inner")
    o.path([P(x, fh(x)) for x in np.linspace(xin, xcut, 3)], HEM, "hem")
    o.path(list(reversed(cutaway)), SA, "front edge")
    o.to(Bp, SA, "front edge")
    o.path(list(reversed(lapel)), SA, "lapel")
    o.to(Nc, NSA, "lapel top")
    o.to(Nk, NSA, "gorge")
    o.path(list(reversed(neck)), NSA, "neck")
    fc = G.add(Piece.build(T, "FRONT FACING", o, NSA, [("self", 2, "pair"), ("interfacing", 2, "pair")],
                           info=["add 3 mm at the lapel edge for turn of cloth"]))
    fc.notch(Nc, "N")
    fc.notch(Bp, "K")
    fc.lines.append(([R0, Bp], "roll"))
    fc.grain = (P(20, 220), P(20, hy - 120))
    fc.label_at = P(30, (sd + hy) / 2)
    fc.label_rot = -90

    # ---- NOTCHED COLLAR
    Lb = plen(b["back_neck"])
    Lf = plen(neck) + float(np.hypot(*(Nc - Nk)))
    NL = Lb + Lf
    stand, fall = 30.0, 45.0
    H = stand + fall
    edge = [P(0, 0), P(Lb, 0)] + cubic(P(Lb, 0), P(Lb + Lf * 0.45, 0), P(NL - 30, 10), P(NL, 22), 16)[1:]
    for _ in range(10):
        k = NL / plen(edge)
        edge = [P(q[0] * k, q[1]) for q in edge]
    E = edge[-1]
    CP = E + P(22, -50)
    o = Outline(P(0, 0))
    o.path(edge, NSA, "neck")
    o.to(CP, NSA, "end")
    o.path(catmull([CP, P(Lb + 30, -H), P(0, -H)], 14), NSA, "outer")
    col = G.add(Piece.build(T, "COLLAR", o, 0, [("self", 1, "fold"), ("interfacing", 1, "fold"),
                                                ("felt", 2, "bias")],
                            close_edge="cb", fold=[(P(0, -H), P(0, 0))],
                            info=["UNDER collar: 2 felt halves on the bias, butted at CB;",
                                  "trim 3 mm off their outer edge and ends"]))
    col.notch(P(Lb, 0), "E")
    col.notch(E, "N")
    col.lines.append(([P(0, -stand), P(Lb, -stand)] + [q + P(0, -stand) for q in edge[2:-3]], "roll"))
    col.texts.append((P(NL * 0.62, -stand - 6), "ROLL LINE", 11, 0))
    col.grain = (P(NL * 0.85, -H + 14), P(NL * 0.85, -10))
    col.label_at = P(NL * 0.42, -H * 0.6)

    # ---- TWO-PIECE SLEEVE
    Bs = m["bicep"] + 90
    s = sleeve_base(b, Bs, 300.0, m["sleeve"] + 10 - g["sh_ext"] + 15, 35.0)
    tp, us = two_piece_sleeve(T, s, NSA, SA, HEM, [("self", 2, "pair")], elbow_ease=8.0, vent=True)
    G.add(tp)
    G.add(us)

    # ---- pockets
    flap_pts = rounded_rect_bottom(pk_len, 58, 12)
    with G.feature(has_flaps):
        flap = G.add(Piece(T, "POCKET FLAP", flap_pts, [10] * len(flap_pts),
                           [("self", 2, "two"), ("lining", 2, "two"), ("interfacing", 2, "two")],
                           edges=["top"] + ["edge"] * (len(flap_pts) - 1),
                           info=["finished %.0f x 58 mm" % pk_len]))
        flap.grain = (P(15, 10), P(15, 48))
        flap.label_at = P(pk_len / 2 + 10, 29)
    jet = G.add(rect_piece(T, "JETTING", pk_len + 40, 50, [("self", 4, "two"), ("interfacing", 4, "two")],
                           info=["fold lengthwise: 5 mm jets"], vertical=False))
    with G.feature(has_chest):
        welt = G.add(rect_piece(T, "CHEST WELT", cwl, 50, [("self", 1, "single"), ("interfacing", 1, "single")],
                                info=["finished %.0f x 25" % cwl], fold_line=25, vertical=False))
    fbag = G.add(rect_piece(T, "FLAP POCKET BAG" if has_flaps else "HIP POCKET BAG", pk_len + 30, 460,
                            [("pocketing", 2, "two")],
                            info=["fold at the middle: 230 deep"], fold_line=230))
    with G.feature(has_chest):
        cbag = G.add(rect_piece(T, "CHEST POCKET BAG", cwl + 30, 330, [("pocketing", 1, "single")],
                                info=["fold at the middle"], fold_line=165))

    # ---- LINING
    ny = b["nape"][1]
    o = Outline(P(-10, ny))
    o.to(P(-10, hy), 0, "cb")
    o.to(back_edge[-1], LHEM, "hem")
    o.path(list(reversed(back_edge)), SA, "panel seam")
    o.path(list(reversed(upper_b)), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    lbk = G.add(Piece.build(T, "BACK LINING", o, NSA, [("lining", 1, "fold")], close_edge="neck",
                            fold=[(P(-10, ny), P(-10, hy))],
                            info=["CB pleat: fold on the dashed line, tack at neck, waist, hem"]))
    lbk.lines.append(([P(0, ny), P(0, hy)], "fold"))
    lbk.notch(P(xcb(wy) - s_back, wy), "H", double=True)
    lbk.notch(armhole_notch(b, "back"), "C", double=True)
    lbk.grain = (P(120, 120), P(120, hy - 80))
    lbk.label_at = P(130, sd + 40)
    lsp = G.add(side_panel("SIDE PANEL LINING", LHEM, [("lining", 2, "pair")]))
    o = Outline(s40)
    o.to(spt, SA, "shoulder")
    o.path(upper_f, SA, "armhole")
    o.path(front_edge_f, SA, "panel seam")
    o.path([P(x, fh(x)) for x in np.linspace(front_edge_f[-1][0], xin, 6)], LHEM, "hem")
    o.path(list(reversed(inner_full)), SA, "facing seam")
    lfr = G.add(Piece.build(T, "FRONT LINING", o, SA, [("lining", 2, "pair")], close_edge="facing seam",
                            info=["sew the dart as on the coat, or fold it as a pleat"]))
    if dart_w >= 3:
        lfr.lines.append((dl, "dart"))
        lfr.lines.append((dr, "dart"))
    lfr.notch(P(xcf(wy) - s_front, wy), "A")
    lfr.notch(armhole_notch(b, "front"), "B")
    lfr.grain = (P(200, 160), P(200, wy + 100))
    lfr.label_at = P(220, wy + 40)
    ltp, lus = two_piece_sleeve(T, s, NSA, SA, LHEM, [("lining", 2, "pair")], elbow_ease=8.0,
                                vent=False, names=("TOP SLEEVE LINING", "UNDER SLEEVE LINING"))
    G.add(ltp)
    G.add(lus)

    tps = s["two_piece"]["TOP SLEEVE"]
    G.check("coat back-panel seam: back vs side panel", bk.edge_len("panel seam"), sp_.edge_len("back seam"), 5)
    G.check("coat front-panel seam: front vs side panel", fr.edge_len("panel seam"), sp_.edge_len("front seam"), 5)
    G.check("coat shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("coat collar neck vs back neck + front neck + gorge", col.edge_len("neck"),
            bk.edge_len("neck") + fr.edge_len("neck") + fr.edge_len("gorge"), 2)
    G.check("coat facing = front along lapel + front edge",
            fc.edge_len("lapel") + fc.edge_len("front edge"), fr.edge_len("lapel") + fr.edge_len("front edge"), 1)
    G.check("coat lining-to-facing seam lengths", lfr.edge_len("facing seam"), fc.edge_len("inner"), 2)
    G.check("coat sleeve cap vs armhole + 35 ease", s["cap_len"], b["ah"] + 35, 2)
    G.check("coat 2-pc sleeve front seam top vs under", tps["front_top"], tps["front_under"], 1)
    G.check("coat 2-pc sleeve back seam top - under = elbow ease 8",
            tp.edge_len("back seam") - us.edge_len("back seam"), 8.0, 2)
    G.check("coat 2-pc sleeve front seam top vs under (pieces)",
            tp.edge_len("front seam"), us.edge_len("front seam"), 1)
    G.check("coat lining sleeve back seam top - under = 8", ltp.edge_len("back seam") - lus.edge_len("back seam"), 8.0, 2)
    G.check("coat 2-pc cap total vs one-piece cap", tps["cap_total"], s["cap_len"], 2)
    waist_half = (xcb(wy) - s_back - cbx(wy)) + ((Wt - (xcf(wy) + s_pan_f)) - (xcb(wy) + s_pan_b)) \
        + (xcf(wy) - s_front - dart_w)
    G.check_min("coat waist ease (finished - body waist)", 2 * waist_half - m["waist_body"],
                g["waist_ease"] - 1)
    if 0 <= ksup < 1.0:
        G.prep.append("Waist shaping is reduced to %.0f%% of the standard amount so the coat "
                      "keeps %.0f mm of ease over your waist." % (100 * ksup, g["waist_ease"]))
    elif ksup < 0:
        G.prep.append("No waist shaping and no front dart: the panel seams curve OUT at the "
                      "waist to give %.0f mm of ease over your waist." % g["waist_ease"])
    G.finished = [("chest", b["Cf"]), ("waist", 2 * waist_half), *check_hips(G, "coat", b, g), ("length, back neck to hem", hy - 20),
                  ("sleeve length from shoulder", s["SL"]), ("lapel width", Wl)]
    G.notions = ["2 buttons 20 mm (front) + 8 buttons 15 mm (cuff vents, 4 each)",
                 "1 pair tailoring shoulder pads, 10-12 mm", "1 pair sleeve heads",
                 "1.5 m 6 mm cotton or linen tape (roll lines)",
                 "undercollar felt (melton) 20 x 50 cm",
                 "1.5 m fusible interfacing (tailoring weight)",
                 "polyester thread; silk or polyester hand-sewing thread"]
    G.prep = ["Make a muslin first: this is the most fit-sensitive garment in the wardrobe.",
              "Seam allowances: 15 mm seams, 10 mm neckline, collar, gorge and sleeve caps, "
              "40 mm coat hems (15 mm on lining hems — the difference makes the jump pleat)."]

    G.step("Fuse and mark",
           ["Fuse interfacing to the whole of both %s and both %s, the top %s, %s." % (
               fr.ref, fc.ref, col.ref, " and ".join(
                   ["the " + flap.ref] * has_flaps + [jet.ref] + [welt.ref] * has_chest).replace(
                       " and ", ", ", has_flaps and has_chest)),
            "Thread-trace or chalk on the fronts: dart, pocket mouth, %sroll line, "
            "buttonholes; and the vent fold on the backs." % ("chest welt, " if has_chest else "")],
           show=[fr, fc, col, flap, jet, welt])
    G.step("Front darts",
           ["Fold each dart right sides together and sew from the point down to the pocket "
            "mouth line. Slash it open to 25 mm from the point and press open."],
           show=[fr])
    G.step("Join front and side panel",
           ["Sew %s to %s right sides together along the front seam, A notches matching, 15 mm. "
            "Press open. The pocket mouth now runs across the seam." % (sp_.ref, fr.ref)],
           sew=[[(fr, "panel seam"), (sp_, "front seam")]])
    G.step("Flap pockets (jetted)" if has_flaps else "Jetted pockets",
           [has_flaps and "Make two flaps: %s self + lining pieces right sides together, sew round the sides "
            "and bottom at 10 mm, trim, turn, press." % flap.ref,
            "Fold each %s lengthwise wrong sides together and press. Lay two on the coat right "
            "side, folds meeting on the pocket mouth line, raw edges outward. Stitch each 5 mm "
            "from its fold for exactly the mouth length (%.0f mm)." % (jet.ref, pk_len),
            "From the wrong side, cut along the mouth line between the stitch lines, stopping "
            "10 mm from each end, then snip diagonally into the four corners right up to (not "
            "through) the stitches. Push the jettings through, press the 5 mm jets so they meet, "
            "and stitch the end triangles to the jettings.",
            "%sSew one end of %s to each jetting allowance and "
            "close the bag sides at 10 mm." % (
                "Slip the flap into the opening from the right side and stitch through the upper "
                "jetting's allowance to hold it. " if has_flaps else "", fbag.ref)],
           show=[fr, sp_, flap, jet, fbag])
    if has_chest:
        G.step("Chest welt pocket (left front)",
               ["Fold %s right sides together on its fold line, sew the ends at 10 mm, turn, press "
                "(finished %.0f x 25 mm)." % (welt.ref, cwl),
                "Lay it below the chest welt line on the LEFT front, raw edges on the line, and "
                "stitch at 10 mm. Lay one end of %s above the line and stitch 10 mm away. Cut "
                "between, snip the corners, turn the bag through, press the welt up, and stitch its "
                "ends down invisibly. Close the bag." % cbag.ref],
               show=[fr, welt, cbag])
    G.step("Centre back and vent",
           ["Sew the two %s pieces together along the CB from the neck to the V notch at 15 mm, "
            "pivot and sew the diagonal top of the vent extensions." % bk.ref,
            "Press the CB open above the vent. RIGHT back (as worn): fold its extension to the "
            "inside on the VENT FOLD. LEFT back: its extension lies flat underneath as the "
            "underlap."],
           sew=[[(bk, "cb")], [(bk, "vent")]])
    G.step("Back to side panels",
           ["Sew %s to %s along the back seam, double H notches matching, 15 mm; press open." % (bk.ref, sp_.ref)],
           sew=[[(bk, "panel seam"), (sp_, "back seam")]])
    G.step("Shoulders",
           ["Sew %s to %s at the shoulders at 15 mm, easing the back slightly if needed; press "
            "open over a ham." % (fr.ref, bk.ref)],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]])
    G.step("Tape the roll line",
           ["On the wrong side of each front lay cotton tape along the ROLL LINE, pulling it "
            "6 mm tighter over the middle third (chest), and hand-stitch or fuse it down. This "
            "keeps the lapel lying close to the chest."],
           show=[fr])
    G.step("Under collar to the coat",
           ["Butt the two felt under collar halves at CB and zigzag them together; trim 3 mm off "
            "their outer edges and ends.",
            "Sew the under collar to the coat neckline from N notch to N notch (E notches on the "
            "shoulder seams), starting and stopping exactly at N with a backstitch, 10 mm. Clip "
            "to N and along the neck curve; press open."],
           sew=[[(col, "neck"), (fr, "neck"), (fr, "gorge"), (bk, "neck")]])
    G.step("Build the lining",
           ["Sew %s to each %s along the facing seam, 15 mm; press toward the lining." % (lfr.ref, fc.ref),
            "Fold and baste the CB pleat in %s. Join %s to the back lining and the front "
            "linings (H and A notches), and sew the shoulders (facing + lining to back lining)."
            % (lbk.ref, lsp.ref)],
           sew=[[(lfr, "facing seam"), (fc, "inner")], [(lsp, "back seam"), (lbk, "panel seam")],
                [(lsp, "front seam"), (lfr, "panel seam")], [(lbk, "shoulder"), (lfr, "shoulder"), (fc, "shoulder")]])
    G.step("Top collar to the lining unit",
           ["Sew the top %s to the facing + back lining neckline from N to N, exactly as the "
            "under collar, 10 mm; clip and press open." % col.ref],
           sew=[[(col, "neck"), (fc, "neck"), (fc, "gorge"), (lbk, "neck")]])
    G.step("Bag the collar, lapels and fronts",
           ["Lay the lining unit on the coat right sides together. Sew the collar's outer edge "
            "and ends (top collar to under collar) from N round to N.",
            "Then, on each side, sew from N along the lapel top, round the lapel to the K "
            "(break) notch, down the front edge and round the cutaway to the hem line, stopping "
            "at the facing's hem; 15 mm (10 mm at the lapel top).",
            "Grade the allowances, clip to N and to K, turn right side out. Press with the seam "
            "rolled 1-2 mm to the hidden side: toward the facing ABOVE the break, toward the "
            "coat BELOW it."],
           sew=[[(col, "outer"), (col, "end")], [(fr, "lapel top"), (fc, "lapel top")],
                [(fr, "lapel"), (fc, "lapel")], [(fr, "front edge"), (fc, "front edge")]])
    G.step("Make the sleeves",
           ["Shell: sew %s to %s along the front seam (F notches), press open. Sew the back "
            "seam down to the vent, easing the top sleeve between the double G notches; mitre "
            "the vent corners, press the vent toward the top sleeve. Turn up the 40 mm hem." % (tp.ref, us.ref),
            "Lining: sew %s to %s the same way (no vent), but leave a 250 mm gap in one back "
            "seam for turning." % (ltp.ref, lus.ref)],
           sew=[[(tp, "front seam"), (us, "front seam")], [(tp, "back seam"), (us, "back seam")],
                [(tp, "vent"), (us, "vent")], [(ltp, "front seam"), (lus, "front seam")],
                [(ltp, "back seam"), (lus, "back seam")]])
    G.step("Set the sleeves",
           ["Run two rows of ease-stitching in each shell cap between B and C and shrink out the "
            "35 mm of ease with steam over a ham. Pin into the armhole: D to the shoulder seam, "
            "B to the front, double C to the back; sew at 10 mm with the sleeve on top.",
            "Hand-stitch a sleeve head into the cap and the shoulder pad to the shoulder seam "
            "allowance (pad edge 10 mm past the armhole seam).",
            "Set the lining sleeves into the lining armholes the same way (no head, no pad)."],
           sew=[[(tp, "cap"), (us, "cap"), (fr, "armhole"), (sp_, "armhole"), (bk, "armhole")],
                [(ltp, "cap"), (lus, "cap"), (lfr, "armhole"), (lsp, "armhole"), (lbk, "armhole")]])
    G.step("Join the hems (jump pleats)",
           ["Sleeves: reach in through the lining gap, turn the lining sleeve over the shell "
            "sleeve right sides together at the cuff and sew the lining's hem to the raw edge "
            "of the shell hem allowance, 10 mm.",
            "Body: sew the lining hem to the raw edge of the coat's hem allowance the same way, "
            "from facing to facing. Because the lining's hem is shorter than the coat's, it "
            "forms a 10-15 mm jump pleat when pressed down: that pleat is wearing ease, keep it."],
           sew=[[(lbk, "hem"), (lsp, "hem"), (lfr, "hem")], [(ltp, "hem"), (lus, "hem")]])
    G.step("Vent lining, turn, close",
           ["At the CB vent, slash the back lining pleat up to the vent top, turn its edges "
            "under and slipstitch them round the vent.",
            "Turn the coat right side out through the sleeve-lining gap and close the gap by "
            "machine. Tack the lining to the shoulder pads and underarm seams."],
           sew=[[(lbk, "cb")]])
    G.step("Buttonholes, buttons, press",
           ["Work the buttonholes with %s." % finish(m, "buttonhole"),
            "Two 24 mm keyhole buttonholes on the wearer's LEFT front where marked; buttons on "
            "the RIGHT front on the CF. Four 15 mm buttons on each cuff vent.",
            "Final press with a press cloth; roll the lapels over your hand and steam them along "
            "the roll line, then let them cool."],
           show=[fr, tp])
    # 3D seam-graph hints (IMPROVEMENTS_3D.md, 3D-3): the felt halves are butted at the CB; the
    # two-piece sleeves go into closed armholes, turned to meet the B and C notches
    G.seam3d(col, "cb", mode="self_seam")
    for sleeve, hole in (((tp, us), (fr, sp_, bk)), ((ltp, lus), (lfr, lsp, lbk))):
        for pc in sleeve:
            G.seam3d(pc, "cap", mode="closed")
        for pc in hole:
            G.seam3d(pc, "armhole", mode="closed")
    return G


# ================================================================== PANTS

def square_to(inseam, reach):
    """The handle, `reach` mm long, with which a crotch curve ends square to the inseam: sewn together, front and back
    crotch are one smooth line across it, however much the inseam slopes in (a large seat over the same knee)."""
    t = unit(inseam[1] - inseam[0])
    tilt = max(-0.42, min(0.42, float(t[0])))                 # (25 degrees at most)
    return inseam[0] + P(-math.sqrt(1 - tilt * tilt), tilt) * reach


HEEL = 340.0          # mm: a heel and instep go through this (a trouser leg without a slit is never narrower at the hem)


def leg_shape(kind, seat, thigh):
    """(knee, hem): how wide a leg is there all round, for a body's seat and the drafted thigh. A knee is about 0.22 of the seat + 165 mm round
    (ANSUR II, the average): slim legs leave it 70 mm to bend in, flared ones 95; wide legs fall from the thigh."""
    knee = 0.22 * seat + 165.0
    if kind == "slim":
        return knee + 70.0, max(HEEL + 10.0, 0.06 * seat + 300.0)
    if kind == "flared":
        return knee + 95.0, knee + 185.0
    wide = min(thigh - 10.0, 0.35 * seat + 330.0)
    return wide, wide - 15.0


def pleat_width(seat):
    """How much cloth the pleat of a trouser front takes at the waist, mm."""
    return round(max(28.0, min(42.0, 0.035 * seat)))


PLEAT_UP = 60.0        # mm: how far the two lines of a pleat are drawn down from the waist


def pleat_open(y, knee):
    """How much of its pleat a trouser front is wider by at the height y: all at the waist, nothing from the knee down, no corner there."""
    return max(0.0, min(1.0, 1.0 - y / knee)) ** 1.5


def trouser_draft(m, inseam=None, se0=60.0, thigh_ease=THIGH_EASE, leg="regular", pleat=0.0):
    """_trouser_draft(), its crotch and its legs fitted to the crotch length and the thigh where they are measured (drafting.fit_legs). leg:
    leg_shape's, "regular" for the width all sizes have always had. pleat: pleat_width() for a pleated front."""
    fit = lambda wide: fit_legs(m, lambda more, wider: _trouser_draft(m, inseam, se0, more, wider, wide, pleat), thigh_ease, -85.0)
    D = fit((580.0, 450.0))
    return D if leg == "regular" else fit(leg_shape(leg, m["seat"], D["thigh"]))


KNEE_FROM, KNEE_FULL, KNEE_REACH = 4.0, 8.0, 60.0         # degrees, degrees, mm: see round_knee


def round_knee(pts):
    """A leg edge (its last point the hem, the one before it the knee) with a short curve in place of a corner at the knee: from 4 degrees on, and
    reaching 60 mm up and down from 8 degrees on. The seam is less than a millimetre shorter for it."""
    pts = [np.asarray(p, float) for p in pts]
    knee, hem = pts[-2], pts[-1]
    a, b = unit(knee - pts[-3]), unit(hem - knee)
    turn = math.degrees(abs(math.atan2(a[0] * b[1] - a[1] * b[0], a @ b)))
    r = KNEE_REACH * min(1.0, (turn - KNEE_FROM) / (KNEE_FULL - KNEE_FROM))
    if r <= 0.5:
        return pts
    up = pts[:-1]
    L = plen(up)
    start, way = point_at(up, L - r), unit(point_at(up, L - r + 1.0) - point_at(up, L - r - 1.0))
    end = knee + b * r
    c = way[0] * b[1] - way[1] * b[0]                     # the curve's two tangents meet here
    mid = start + way * (((end - start)[0] * b[1] - (end - start)[1] * b[0]) / c) if abs(c) > 1e-6 else (start + end) / 2
    acc, keep = 0.0, [up[0]]
    for p, q in zip(up, up[1:]):
        acc += math.hypot(*(q - p))
        if acc >= L - r - 1.0:
            break
        keep.append(q)
    t = np.linspace(0.0, 1.0, 13)[:, None]
    return keep + list((1 - t) ** 2 * start + 2 * t * (1 - t) * mid + t ** 2 * end) + [hem]


def _trouser_draft(m, inseam, se0, more, wider, wide=(580.0, 450.0), pleat=0.0):
    """The trouser legs, shared by the trousers, the shorts and the trouser muslin: front and
    back side seams, crotch / seat curves and inseams (seam lines, mm, y down from the waist
    seam), the back trued to the front. inseam=<mm> cuts the legs square at that inseam. wide: a leg all round at knee and hem.
    pleat: the front is slashed down its crease to the knee and opened by this much at the waist: its side seam lies further out (pleat_open).
    Returns a dict of every value the builders use."""
    short = inseam is not None
    S = m["seat"]
    W = m["pant_waist"] + 15                 # finished waist (15 mm ease)
    R = m["rise"]
    band = 40.0
    ycl = R - band + 10                      # crotch line below the waist seam
    yh = ycl - R / 4                         # seat line
    yk = ycl + m["inseam"] / 2 - 50          # knee (of the full-length draft)
    yhem_full = ycl + m["inseam"]
    yhem = ycl + (inseam if short else m["inseam"])

    def leg(pts):
        """A leg edge drafted to the full length, cut square at the shorts hem."""
        pts = round_knee(pts)
        if not short:
            return pts
        return [q for q in pts if q[1] < yhem - 1e-6] + [P(x_at_y(pts, yhem, last=False), yhem)]

    # ---- FRONT (side seam on the left, CF on the right; = wearer's RIGHT front as printed)
    SE0 = float(se0)                           # seat ease as designed (before the fit style): 60, jeans 35
    SE = scaled_ease(m, SE0, floor=min(30.0, SE0 * 0.6), extra_name="seat_ease")   # seat ease
    Hf = (S + SE) / 4 - 15
    room_f, room_b, room_up = crotch_room(S, more)
    ext_f = S / 16 + 5 + room_f
    cf_w = P(Hf - 12, 0)
    xc = (Hf + ext_f) / 2 - 5                # crease
    w4 = wider / 4                           # a full thigh: each edge of the leg this much further out at the crotch, nothing at seat line and knee
    ext_f += w4
    Kf, Hmf = wide[0] / 2 - 20.0, wide[1] / 2 - 15.0
    wf = W / 4 - 10
    side_w = cf_w + P(-wf, 0)
    side = catmull([side_w, P(-2, yh * 0.55), P(0, yh), P(5 - w4, ycl), P(xc - Kf / 2, yk)], 12)
    if pleat:
        side = [p - P(pleat * pleat_open(p[1], yk), 0) for p in side]
        side_w = side[0]
    side = leg(side + [P(xc - Hmf / 2, yhem_full)])
    inseam_f = leg(catmull([P(Hf + ext_f, ycl), P(xc + Kf / 2 + 25 + 0.6 * w4, ycl + 160), P(xc + Kf / 2, yk)], 12)
                   + [P(xc + Hmf / 2, yhem_full)])
    crotch = cubic(P(Hf, yh), P(Hf, yh + 0.6 * (ycl - yh)), square_to(inseam_f, 0.65 * ext_f), P(Hf + ext_f, ycl), 16)
    hem_fx = inseam_f[-1][0]

    Hb = (S + SE) / 4 + 15
    # seat shape (fit correction seat_shape): a prominent seat (+) needs the back's centre
    # seam raised and slanted more (the seat angle) and a longer back crotch point; a flat
    # seat (-) less. The back waist still meets the side seam where it did.
    fs = extra(m, "seat_shape")
    lift = 35.0 + fs + room_up                # CB waist above the side waist
    ext_b = S / 10 + 15 + 0.6 * fs + room_b
    cb_w = P(Hb - 40 - 0.6 * fs, -lift)
    wb_ = W / 4 + 10 + 20                     # +20 dart
    dxw = math.sqrt(wb_ ** 2 - lift ** 2)
    side_wb = cb_w + P(-dxw, lift)
    xcb_ = (Hb + ext_b) / 2 - 10
    ext_b += w4
    Kb, Hmb = wide[0] / 2 + 20.0, wide[1] / 2 + 15.0
    sideb = leg(catmull([side_wb, P(-6, yh * 0.55), P(-8, yh), P(0 - w4, ycl), P(xcb_ - Kb / 2, yk)], 12)
                + [P(xcb_ - Hmb / 2, yhem_full)])
    slope = (Hb - cb_w[0]) / (yh - cb_w[1])
    ymid = yh + 0.45 * (ycl - yh)
    cbm = P(Hb + slope * (ymid - yh), ymid)

    def back_inseam(drop):
        return leg(catmull([P(Hb + ext_b, ycl + drop), P(xcb_ + Kb / 2 + 45 + 0.6 * w4, ycl + 160 + drop),
                            P(xcb_ + Kb / 2, yk)], 12) + [P(xcb_ + Hmb / 2, yhem_full)])

    # TRUE the back inseam: it is drafted 10 mm below the crotch line so it comes out a few mm
    # shorter than the front (stretched to fit when sewn). Very full seats push the back crotch
    # point out and make it LONGER; then drop it further (as a tailor would) until the front is
    # 5 mm longer again.
    drop = 10.0
    fr_in = plen(inseam_f)
    aim, less = 5.0, fr_in - plen(back_inseam(drop))
    if more or wider:                           # searched for (fit_legs): only as far as needed, so that nothing jumps on the way
        aim = max(0.5, min(9.5, less))
    if not 0.0 <= less <= 10.0 or aim not in (5.0, less):
        lo, hi = -40.0, 80.0
        for _ in range(50):
            mid = (lo + hi) / 2
            if fr_in - plen(back_inseam(mid)) < aim:
                lo = mid
            else:
                hi = mid
        drop = (lo + hi) / 2
    inseamb = back_inseam(drop)
    # TRUE the back side seam: front and back waist corners sit at different distances from
    # the seat line, so a big belly (waist > seat) makes the back side seam longer and a pear
    # shape (seat >> waist) makes it shorter. Past 4 mm, the back's waist corner slides along
    # its side seam to bring it within 4 mm; the back dart takes up the change in waist length
    # so the waistband still fits.
    dart = 20.0
    dlen = plen(sideb) - plen(side)
    if abs(dlen) > 4.0:
        t = dlen - math.copysign(4.0, dlen)          # + trims the top, - extends it
        if t > 0:
            acc = 0.0
            for i in range(len(sideb) - 1):
                seg = float(np.hypot(*(sideb[i + 1] - sideb[i])))
                if acc + seg >= t and seg > 0:
                    new_top = sideb[i] + (sideb[i + 1] - sideb[i]) * ((t - acc) / seg)
                    sideb = [new_top] + list(sideb[i + 1:])
                    break
                acc += seg
        else:
            new_top = sideb[0] + unit(sideb[0] - sideb[1]) * (-t)
            sideb = [new_top] + list(sideb)
        side_wb = sideb[0]
        dart = max(8.0, min(40.0, 20.0 + float(np.hypot(*(cb_w - side_wb))) - wb_))
    seat = [cb_w, P(Hb, yh), cbm] + cubic(cbm, cbm + P(slope * 40, 40), square_to(inseamb, 70.0),
                                          P(Hb + ext_b, ycl + drop), 16)[1:]
    yt = min(ycl + THIGH_BELOW, yhem - 5.0)
    return dict(seam=plen([cf_w, P(Hf, yh)]) + plen(crotch) + plen(seat), thigh=leg_width((side, inseam_f), (sideb, inseamb), yt), ythigh=yt, S=S, W=W, R=R, band=band, ycl=ycl, yh=yh, yk=yk, yhem_full=yhem_full, yhem=yhem, SE=SE + 2 * pleat * pleat_open(yh, yk), SE0=SE0 + 2 * pleat * pleat_open(yh, yk), Hf=Hf, ext_f=ext_f, cf_w=cf_w, xc=xc, Kf=Kf, Hmf=Hmf, wf=wf, side_w=side_w, side=side, crotch=crotch, inseam_f=inseam_f, hem_fx=hem_fx, Hb=Hb, ext_b=ext_b, cb_w=cb_w, wb_=wb_, side_wb=side_wb, xcb_=xcb_, Kb=Kb, Hmb=Hmb, sideb=sideb, slope=slope, cbm=cbm, drop=drop, inseamb=inseamb, dart=dart, seat=seat)


def make_pants(m, inseam=None, key="pants", title="Trousers", prefix="P", jeans=False):
    """Flat-front trousers. inseam=<mm> cuts the same draft off above the knee for SHORTS
    (same waist, pockets, fly and welts; the legs end square at that inseam). jeans: the same
    draft closer at the seat, with scoop front pockets and a coin pocket, a back yoke that takes
    the dart, patch back pockets and flat-felled seams (IMPROVEMENTS.md, 27)."""
    short = inseam is not None
    G = Garment(key, title, prefix,
                {"self": (("denim, 10-14 oz (with 1-2% elastane it fits closer)" if jeans else
                           "cotton twill, chino, denim, wool flannel or suiting"), 1450),
                 "interfacing": ("medium fusible interfacing", 1120),
                 "pocketing": ("cotton pocketing", 1120)},
                ("Five-pocket jeans: scoop front pockets, a coin pocket, " if jeans else
                 "Flat-front shorts, %.0f in inseam: " % (inseam / IN) if short else "Flat-front trousers: ")
                + ("" if jeans else "slant front pockets, ") + "zip fly, ")
    opt = design.opts(m, key)
    has_back, has_loops, lined = opt["back_pockets"], opt["belt_loops"], opt["lining"]
    pleat = pleat_width(m["seat"]) if opt.get("front") == "pleats" else 0.0
    has_coin = jeans and opt.get("coin_pocket", True)
    G.blurb += ("%s%sa two-piece waistband with a CB seam%s%s%s." % (
        "a back yoke, " if jeans else "",
        ("patch back pockets, " if jeans else "single-welt back pockets, ") if has_back else "",
        "" if jeans else " (easy to let out)", " and seven belt loops" if has_loops else "",
        {"none": "", "knee": ", lined to below the knee", "full": ", lined"}[lined]))
    if jeans and not has_coin:
        G.blurb = G.blurb.replace("a coin pocket, ", "")
    if pleat:
        G.blurb = G.blurb.replace("Flat-front", "Pleated")
    T = G.title.upper()
    least = THIGH_EASE_JEANS if jeans else THIGH_EASE
    leg = opt.get("leg", "regular")
    if leg != "regular":
        G.blurb = G.blurb.replace("jeans:", "jeans, %s:" % LEG_WORDS[leg]).replace("trousers:", "trousers, %s:" % LEG_WORDS[leg])
    D = trouser_draft(m, inseam, se0=35.0 if jeans else 60.0, thigh_ease=least, leg=leg, pleat=pleat)
    if leg != "regular":
        G.check_min("%s hem goes over the heel" % key, D["Hmf"] + D["Hmb"], HEEL)
    G.ease_ref["seat"] = dict(y=D["yh"], ease=D["SE0"])
    (S, W, R, band, ycl, yh, yk, yhem_full, yhem, SE, Hf, ext_f, cf_w, xc, Kf, Hmf, wf, side_w, side,
     crotch, inseam_f, hem_fx) = (D[k] for k in ("S", "W", "R", "band", "ycl", "yh", "yk", "yhem_full",
                                                 "yhem", "SE", "Hf", "ext_f", "cf_w", "xc", "Kf", "Hmf",
                                                 "wf", "side_w", "side", "crotch", "inseam_f", "hem_fx"))
    SA, WSA, CBSA, HEM = 15.0, 10.0, (15.0 if jeans else 25.0), (30.0 if short or jeans else 50.0)

    # ---- FRONT (side seam on the left, CF on the right; = wearer's RIGHT front as printed)
    if jeans:                                    # a scoop: down from the waist, round to the side
        op_top = side_w + P(100, 0)
        op_y = 75.0
        op_bot = P(x_at_y(side, op_y, last=False), op_y)
        opening = cubic(op_top, op_top + P(0, 45), op_bot + P(50, 0), op_bot, 12)
    else:
        op_top = side_w + P(42, 0)
        op_y = 180.0
        op_bot = P(x_at_y(side, op_y, last=False), op_y)
        opening = [op_top, op_bot]
    o = Outline(op_top)
    o.path(opening[1:], 10, "pocket opening")
    o.path([op_bot] + [q for q in side if q[1] > op_y + (0.5 if leg == "regular" else 4.0)], SA, "side")
    o.to(P(hem_fx, yhem), HEM, "hem")
    o.path(list(reversed(inseam_f)), SA, "inseam")
    o.path(list(reversed(crotch)), SA, "crotch")
    o.to(cf_w, SA, "cf")
    fr = G.add(Piece.build(T, "FRONT", o, WSA, [("self", 2, "pair")], close_edge="waist"))
    if not short:
        fr.lines.append(([P(xc, 15), P(xc, yhem - 15)], "crease"))
        fr.texts.append((P(xc + 8, ycl + 180), "CREASE / GRAIN", 12, -90))
    for y, t in ((yh, "SEAT"), (ycl, "CROTCH"), (yk, "KNEE")):
        if y >= yhem - 20:
            continue
        x0 = x_at_y(side, y, last=False) if y > op_y else op_bot[0]
        fr.lines.append(([P(x0, y), P(min(x_at_y(inseam_f, y) if y >= ycl else Hf, Hf + ext_f), y)], "ref"))
        fr.texts.append((P(xc - 110, y - 7), t, 11, 0))
    fly = [P(Hf - 12 - 40, 0), P(Hf - 12 - 40 + 1.5, 150)] + \
        cubic(P(Hf - 12 - 38.5, 150), P(Hf - 38, 195), P(Hf - 15, 205), P(Hf, 205), 8)[1:]
    fr.lines.append((fly, "pocket"))
    fr.texts.append((P(Hf - 110, 120), "FLY STITCH (LEFT)", 11, -90))
    if not short:
        fr.notch(P(x_at_y(side, yk, last=False), yk), "K")
        fr.notch(P(x_at_y(inseam_f, yk), yk), "J")
    fr.notch(op_bot, "P")
    fr.notch(P(Hf, 205), "Z")
    fr.grain = (P(xc, ycl + (40 if short else 400)), P(xc, yhem - (40 if short else 200)))
    fr.label_at = P(xc - 30, ycl + 330) if not short else P(xc - 10, (ycl + yhem) / 2 + 20)
    fr.info = ["waist %.0f finished (+15 ease)" % W, "seat %.0f finished" % (S + SE)]
    if pleat:
        # on the crease, which it runs into; a narrow waist over wide hips brings the pocket near: then beside it
        x_pl = max(xc, op_top[0] + pleat + 14.0)
        for x in (x_pl - pleat, x_pl):
            fr.lines.append(([P(x, 0), P(x, PLEAT_UP)], "dart"))
        fr.texts.append((P(x_pl - pleat + 2, PLEAT_UP + 12), "PLEAT", 9, 0))
        fr.pleat = (x_pl, pleat)
        fr.info.append("pleat %.0f mm at the waist, folded toward the side" % pleat)
        G.check_min("%s pleat clear of the zip" % key, cf_w[0] - x_pl, 20.0)
    fr_waist = float(np.hypot(*(cf_w - side_w))) - pleat

    # ---- BACK (trued to the front in trouser_draft)
    (Hb, ext_b, cb_w, wb_, side_wb, xcb_, Kb, Hmb, sideb, slope, cbm, drop, inseamb, dart, seat) = (
        D[k] for k in ("Hb", "ext_b", "cb_w", "wb_", "side_wb", "xcb_", "Kb", "Hmb", "sideb", "slope",
                       "cbm", "drop", "inseamb", "dart", "seat"))
    yoke = None
    if jeans:
        # five-pocket jeans: the back is cut in two at the yoke, and the yoke carries the dart
        y_yoke = min(90.0, max(45.0, 0.34 * ycl))
        p_side = P(x_at_y(sideb, y_yoke, last=False), y_yoke)
        p_cb = P(x_at_y(seat, y_yoke, last=False), y_yoke)
        o = Outline(p_side)
        o.path([p_side] + list(reversed([q for q in sideb if q[1] < y_yoke - 0.5])), SA, "side")
        o.to(cb_w, WSA, "waist")
        o.path([cb_w, p_cb], CBSA, "seat seam")
        yoke = G.add(Piece.build(T, "BACK YOKE", o, SA, [("self", 2, "pair")],
                                 close_edge="yoke seam"))
        yoke.grain = (P((p_side[0] + p_cb[0]) / 2, y_yoke - 30),
                      P((p_side[0] + p_cb[0]) / 2, y_yoke - 6))
        yoke.label_at = P((p_side[0] + cb_w[0]) / 2, (y_yoke + cb_w[1]) / 2)
        o = Outline(p_side)
        o.path([p_side] + [q for q in sideb if q[1] > y_yoke + 0.5], SA, "side")
        o.to(P(inseamb[-1][0], yhem), HEM, "hem")
        o.path(list(reversed(inseamb)), SA, "inseam")
        o.path(list(reversed([p_cb] + [q for q in seat if q[1] > y_yoke + 0.5])), CBSA, "seat seam")
    else:
        o = Outline(side_wb)
        o.path(sideb, SA, "side")
        o.to(P(inseamb[-1][0], yhem), HEM, "hem")
        o.path(list(reversed(inseamb)), SA, "inseam")
        o.path(list(reversed(seat)), CBSA, "seat seam")
    bk = G.add(Piece.build(T, "BACK", o, WSA, [("self", 2, "pair")],
                           close_edge="yoke seam" if jeans else "waist"))
    if not short:
        bk.lines.append(([P(xcb_, 30), P(xcb_, yhem - 15)], "crease"))
        bk.texts.append((P(xcb_ + 8, ycl + 200), "CREASE / GRAIN", 12, -90))
    for y, t in ((yh, "SEAT"), (ycl, "CROTCH"), (yk, "KNEE")):
        if y >= yhem - 20:
            continue
        x1 = x_at_y(inseamb, y) if y >= ycl + drop else Hb + slope * (y - yh)
        bk.lines.append(([P(x_at_y(sideb, y, last=False), y), P(x1, y)], "ref"))
        bk.texts.append((P(xcb_ - 130, y - 7), t, 11, 0))
    waist_pc = yoke if jeans else bk                       # the piece with the waist edge + dart
    wdir = unit(cb_w - side_wb)
    dn = np.array([-wdir[1], wdir[0]])
    if dn[1] < 0:
        dn = -dn
    dc = side_wb + wdir * (float(np.hypot(*(cb_w - side_wb))) / 2)
    tip = dc + dn * 110
    waist_pc.lines.append(([dc - wdir * dart / 2, tip, dc + wdir * dart / 2], "dart"))
    waist_pc.texts.append((tip + P(6, 10), "DART", 11, 0))
    pc_c = dc + dn * 65
    pw2 = ph2 = 0.0
    if jeans:
        if has_back:
            # a patch back pocket: 25-40 mm below the yoke seam, its bottom level with the crotch (a short rise
            # has a shorter pocket), in the middle between the side seam (at the smaller x) and the seat seam
            to5 = lambda v, lo, hi: 5.0 * round(min(hi, max(lo, v)) / 5.0)
            room = max(q[1] for q in seat) - y_yoke
            ph2 = to5(room - 40.0, 135.0, 150.0)
            ytop = y_yoke + min(40.0, max(25.0, room - ph2))
            xs, xe = x_at_y(sideb, ytop, last=False), x_at_y(seat, ytop, last=False)
            pw2 = to5(0.53 * (xe - xs), 110.0, ph2 + 5.0)
            xl = (xs + xe - pw2) / 2

            def _bp(q):
                return [P(q["x"], q["y"]) + P(dx, dy) for dx, dy in rounded_rect_bottom(q["w"], q["h"], 18.0)]
            q, _c = fit_inside(bk.seam, _bp, dict(x=xl, y=ytop, w=pw2, h=ph2),
                               [("y", ytop - 15.0), ("h", 110.0), ("w", 95.0)])
            xl, ytop, pw2, ph2 = q["x"], q["y"], q["w"], q["h"]
            place = _bp(q)
            bk.lines.append((place + [place[0]], "place"))
            bk.texts.append((P(xl + 4, ytop + 16), "BACK POCKET", 10, 0))
            bk.info.append("back pocket placement %.0f x %.0f" % (pw2, ph2))
    elif has_back:
        for off, txt in ((7.5, "WELT STITCH LINE"), (-7.5, "FACING STITCH LINE")):
            c = pc_c + dn * off
            bk.lines.append(([c - wdir * 70, c + wdir * 70], "pocket"))
        bk.texts.append((pc_c + dn * 26 - wdir * 70, "WELT POCKET 140 (welt below, facing above)", 10, 0))
    if not short:
        bk.notch(P(x_at_y(sideb, yk, last=False), yk), "K")
        bk.notch(P(x_at_y(inseamb, yk), yk), "J")
    bk.notch(P(Hb, yh), "S")
    bk.grain = (P(xcb_, ycl + (40 if short else 400)), P(xcb_, yhem - (40 if short else 200)))
    bk.label_at = P(xcb_ - 30, ycl + 330) if not short else P(xcb_ - 10, (ycl + yhem) / 2 + 20)
    bk.info = ["CB seat seam: 25 mm SA (let-out)"] + ([] if jeans else ["dart %.0f x 110" % dart]) + bk.info
    if jeans:
        yoke.info = ["dart %.0f x 110 (the yoke shapes the waist)" % dart]
    if jeans:
        G.check("jeans back yoke seam vs yoke", bk.edge_len("yoke seam"), yoke.edge_len("yoke seam"), 1)
        G.check("jeans yoke + back seat seam = one line", yoke.edge_len("seat seam") + bk.edge_len("seat seam"),
                plen(seat), 2)
    bk_waist = waist_pc.edge_len("waist") - dart

    # ---- WAISTBAND halves (left ends at the fly edge, right extends under the fly)
    half = W / 2
    wbs = []
    for nm, L, note in (("WAISTBAND LEFT", half, "wearer's left: ends at the fly front edge"),
                        ("WAISTBAND RIGHT", half + 40, "wearer's right: 40 mm extension under the fly")):
        # as it is worn, seen from outside: the CB is on the left of the right half and on the right of the
        # left half, so the two are mirror images (each is cut once, print side up)
        left = nm.endswith("LEFT")
        at = lambda x: L - x if left else x                        # x from the CB
        pc = G.add(rect_piece(T, nm, L, 2 * band, [("self", 1, "single"), ("interfacing", 1, "single")],
                              edges=("inside edge", "cb end", "waist seam", "front end") if left else
                              ("inside edge", "front end", "waist seam", "cb end"), vertical=False,
                              info=["finished 40 mm; " + note]))
        pc.lines.append(([P(0, band), P(L, band)], "fold"))
        pc.texts.append((P(8, band - 6), "FOLD LINE", 10, 0))
        pc.notch(P(at(bk_waist), 2 * band), "W")
        pc.notch(P(at(half), 2 * band), "N")
        pc.texts.append((P(at(bk_waist) + (4 if left else -30), 2 * band - 8), "SIDE", 11, 0))
        pc.texts.append((P(at(half) + (4 if left else -22), 2 * band - 8), "CF", 11, 0))
        pc.label_at = P(at(bk_waist * 0.5), band * 1.45)            # (clear of the W notch)
        wbs.append(pc)
    wbl, wbr = wbs

    # ---- FLY FACING (left front; mirrored so it lies right when flipped onto the left front)
    ff_pts = mirror_x([P(0, 0), P(45, 0), P(46.5, 150)] + cubic(P(46.5, 150), P(47, 195), P(25, 205), P(0, 205), 8)[1:])
    n_ff = len(ff_pts)
    ffc = G.add(Piece(T, "FLY FACING", ff_pts, [WSA] + [0] * (n_ff - 2) + [SA],
                      [("self", 1, "single"), ("interfacing", 1, "single")],
                      edges=["waist"] + ["curve"] * (n_ff - 2) + ["cf"],
                      info=["left front; curved edge %s" % finish(m, "seam")]))
    ffc.grain = (P(-15, 20), P(-15, 170))
    ffc.label_at = P(-28, 100)
    ffc.label_rot = -90
    fs = G.add(rect_piece(T, "FLY SHIELD", 110, 215, [("self", 1, "single")],
                          info=["fold lengthwise (55 wide)"]))
    fs.lines.append(([P(55, 0), P(55, 215)], "fold"))
    fs.label_at = P(82, 108)

    # ---- POCKET SIDE PIECE (self, behind the slant opening) + 2 bag pieces
    s_part = [q for q in side if q[1] <= 230] + [P(x_at_y(side, 230, last=False), 230)]
    xr = op_top[0] + 70
    o = Outline(s_part[0])
    o.path(s_part, SA, "side")
    o.to(P(xr, 230), 0, "bottom")
    o.to(P(xr, 0), 0, "inner")
    psp = G.add(Piece.build(T, "POCKET SIDE PIECE", o, WSA, [("self", 2, "pair")], close_edge="waist",
                            info=["bottom + inner edges %s onto the bag" % finish(m, "seam")]))
    psp.lines.append((list(opening), "pocket"))
    psp.notch(op_bot, "P")
    psp.grain = (P(xr - 20, 30), P(xr - 20, 200))
    psp.label_at = P((side_w[0] + xr) / 2 + 10, 150 if jeans else 110)      # (below the scoop)
    psp.label_rot = -90

    bag_side = [q for q in side if q[1] <= 300] + [P(x_at_y(side, 300, last=False), 300)]
    xr2 = min(op_top[0] + 120, cf_w[0] - pleat - 12)            # (its 10 mm allowance ends before the zip's seam, on a narrow waist too)
    bottom = cubic(bag_side[-1], bag_side[-1] + P(0, 60), P(xr2, 380), P(xr2, 300), 10)
    o = Outline(bag_side[0])
    o.path(bag_side, SA, "side")
    o.path(bottom, 10, "bottom")
    o.to(P(xr2, 0), 10, "inner")
    pbu = G.add(Piece.build(T, "POCKET BAG UNDER", o, WSA, [("pocketing", 2, "pair")], close_edge="waist",
                            info=["carries the pocket side piece"]))
    pbu.lines.append((list(opening), "ref"))
    pbu.notch(op_bot, "P")
    pbu.grain = (P(xr2 - 25, 30), P(xr2 - 25, 300))
    pbu.label_at = P((side_w[0] + xr2) / 2, 200)
    pbu.label_rot = -90
    o = Outline(op_top)
    o.path(opening[1:], 10, "pocket opening")            # the front's own opening: the scoop on jeans
    o.path([op_bot] + [q for q in bag_side if q[1] > op_y + (0.5 if leg == "regular" else 4.0)], SA, "side")
    o.path(bottom, 10, "bottom")
    o.to(P(xr2, 0), 10, "inner")
    pbf = G.add(Piece.build(T, "POCKET BAG FACING", o, WSA, [("pocketing", 2, "pair")], close_edge="waist",
                            info=["faces the pocket opening"]))
    pbf.notch(op_bot, "P")
    pbf.grain = (P(xr2 - 25, 30), P(xr2 - 25, 300))
    pbf.label_at = P((op_top[0] + xr2) / 2 + 5, 200)
    pbf.label_rot = -90

    cpk = bpk = None
    if has_coin:
        # a coin pocket: a small patch on the right pocket side piece, its top edge showing in the scoop, the rest
        # behind the front. 12 mm above its fold line are turned to the inside.
        y0 = 20.0
        x0 = x_at_y(side, y0, last=False) + 18.0

        def _cp(q):
            return [P(q["x"], q["y"]) + p for p in rect(0, 0, q["w"], q["h"])]
        q, c_place = fit_inside(psp.seam, _cp, dict(x=x0, y=y0, w=58.0, h=50.0),
                                [("x", x0 + 20.0), ("w", 45.0), ("h", 40.0)])
        if c_place >= PLACE_MIN:
            x0, y0 = q["x"], q["y"]
            G.check_min("coin pocket inside the pocket side piece (mm)", c_place, PLACE_MIN)
            cpk = G.add(rect_piece(T, "COIN POCKET", q["w"], q["h"] + 12.0, [("self", 1, "single")], sa=8.0,
                                   info=["right front pocket only"]))
            cpk.lines.append(([P(0, 12), P(q["w"], 12)], "fold"))
            cpk.texts.append((P(4, 10), "FOLD LINE", 7, 0))
            cpk.label_at = P(q["w"] / 2, q["h"] * 0.7)
            place = _cp(q)
            psp.lines.append((place + [place[0]], "place"))
            psp.texts.append((P(x0 + 4, y0 + 16), "COIN POCKET", 7, 0))
            psp.texts.append((P(x0 + 4, y0 + 28), "RIGHT ONLY", 7, 0))
    if jeans:
        if has_back:
            bpk = G.add(patch_pocket(T, "BACK POCKET", pw2, ph2, 18, 25, [("self", 2, "two")],
                                     info=["five-pocket jeans"]))
    else:
        with G.feature(has_back):
            bw_ = G.add(rect_piece(T, "BACK WELT", 180, 50, [("self", 2, "two"), ("interfacing", 2, "two")],
                                   info=["fold lengthwise: 15 mm welt"], fold_line=25, vertical=False))
            bpf = G.add(rect_piece(T, "BACK POCKET FACING", 180, 70, [("self", 2, "two")],
                                   info=["shows inside the opening"], vertical=False))
            bpb = G.add(rect_piece(T, "BACK POCKET BAG", 180, 420, [("pocketing", 2, "two")],
                                   info=["fold at the middle: 210 deep"], fold_line=210, vertical=True))
    with G.feature(has_loops):
        loops = G.add(rect_piece(T, "BELT LOOP STRIP", 48, 700, [("self", 1, "single")], sa=0.0,
                                 info=["fold in quarters: 12 mm wide; cut 7 x 95 mm"], vertical=True))
    L = None
    if lined != "none":
        # the front's corner at the pocket is filled in from the pieces behind the pocket; jeans have their yoke in one
        # with the back, the dart in it
        whole = bk
        if jeans:
            o = Outline(side_wb)
            o.path(sideb, SA, "side")
            o.to(P(inseamb[-1][0], yhem), HEM, "hem")
            o.path(list(reversed(inseamb)), SA, "inseam")
            o.path(list(reversed(seat)), CBSA, "seat seam")
            whole = Piece.build(T, "BACK", o, WSA, [("self", 2, "pair")], close_edge="waist")
            whole.notches, whole.label_at = list(bk.notches), bk.label_at
            whole.lines, whole.texts = list(yoke.lines), list(yoke.texts)
        L = linings.trousers(G, key, fr, whole, ["BACK", "BACK YOKE"] if jeans else ["BACK"],
                             [([op_top, side_w], "waist"), ([q for q in side if q[1] < op_y - 0.5] + [op_bot], "side")],
                             20.0 if lined == "full" else linings.knee(m), CBSA, 10 if short else 8)
        G.fabrics["lining"] = ("viscose or cupro lining, or cotton batiste%s" % ("; flannel for warm ones" if jeans else ""), linings.WIDE)

    # the front side swings out to feed the slant pocket; the few mm are eased onto the back
    # above the P notch (the full-length leg balances most of it back out)
    G.check("%s side seam front vs back" % key, plen(side),
            bk.edge_len("side") + (yoke.edge_len("side") if jeans else 0.0), 10 if short else 8)
    G.check("%s inseam front - back (back 0-10 shorter, stretched)" % key,
            fr.edge_len("inseam") - bk.edge_len("inseam"), 5.0, 5.0 if short else 6.0)
    G.check("%s waistband to CF vs front + back waist" % key, half, fr_waist + bk_waist, 3)
    G.check("%s pocket side piece covers the opening (side length to P)" % key,
            psp.edge_len("side"), plen(s_part), 1)
    G.check("%s pocket opening: front vs the bag that faces it" % key,
            fr.edge_len("pocket opening"), pbf.edge_len("pocket opening"), 0.5)

    zin = 7 if short else 9
    G.finished = [("waist", W), ("seat", S + SE), *check_legs(G, title.lower(), D, m, least), ("inseam", yhem - ycl),
                  ("outseam incl. waistband", band + yhem), ("hem width", hem_fx - side[-1][0] + inseamb[-1][0] - sideb[-1][0])]
    G.notions = ["1 trouser zip, %d in metal (shorten from the top)" % zin,
                 "1 trouser hook & bar + 1 15 mm inside button",
                 "0.5 m fusible interfacing, 0.6 m pocketing",
                 "polyester thread"]
    G.prep = ["Seam allowances: 15 mm seams, 25 mm on the back seat seam (room to let out), "
              "10 mm waist and pocket edges, 50 mm hems.",
              "The FRONT pattern as printed is the wearer's RIGHT front; its mirror is the left."]
    if has_coin and cpk is None:
        G.prep.append("The coin pocket is left out: this front is too small for it.")
    if L:
        linings.prep(G)

    if jeans:
        G.step("Interface and finish edges",
               ["Fuse interfacing to %s, %s and %s." % (wbl.ref, wbr.ref, ffc.ref),
                "%s the fly facing's curved edge, the crotch edges and the bag pieces. The side "
                "and inseam edges are flat-felled later, so they are not finished now." % finish(m, "Seam")],
               sew=[[(ffc, "curve")]], show=[psp])
    else:
        G.step("Interface and finish edges",
               [("Fuse interfacing to %s, %s, %s and both %s." % (wbl.ref, wbr.ref, ffc.ref, bw_.ref)) if has_back
                else "Fuse interfacing to %s, %s and %s." % (wbl.ref, wbr.ref, ffc.ref),
                "%s the side, inseam and crotch edges of %s and %s, the curved edge of %s, "
                "and the bottom/inner edges of %s." % (finish(m, "Seam"), fr.ref, bk.ref, ffc.ref, psp.ref)],
               sew=[[(fr, "side")], [(fr, "inseam")], [(bk, "side")], [(bk, "inseam")], [(ffc, "curve")]],
               show=[psp])
    G.step("Back darts",
           ["Sew the dart on each %s from the waist to the point (20 mm wide, 110 mm long); press "
            "toward the CB." % waist_pc.ref],
           show=[waist_pc])
    if jeans:
        if has_back:
            G.step("Back patch pockets",
                   ["Fold the top of each %s down 25 mm to the inside and topstitch 12 mm from the "
                    "fold. Press the 10 mm allowances under." % bpk.ref,
                    "Pin them on the BACK POCKET placements, top and sides matching, and topstitch "
                    "2 mm from the edge round the sides and bottom; bar-tack the top corners."],
                   sew=[[(bpk, "edge")]], show=[bk, bpk])
    elif has_back:
        G.step("Back welt pockets",
               ["Fold %s lengthwise wrong sides together. On the back's right side lay it BELOW "
                "the welt line, raw edges up, and stitch on the WELT STITCH LINE (140 mm, "
                "backstitched exactly at the ends)." % bw_.ref,
                "Edgestitch %s onto one end of %s. Lay that end face down ABOVE the welt line, raw "
                "edge down, and stitch on the FACING STITCH LINE, 15 mm above the first stitching "
                "and the same length." % (bpf.ref, bpb.ref),
                "From the wrong side cut between the lines, stopping 10 mm short, snip into the "
                "corners, and push everything through. Press the welt up over the opening; stitch "
                "the end triangles. Fold the bag up, sew its free end to the welt allowance, sew "
                "the sides, and topstitch or bar-tack the welt ends."],
               show=[bk, bw_, bpf, bpb])
    if pleat:
        G.step("Front pleats",
               ["On the right side of each %s bring the PLEAT line nearer the CF (the CREASE runs into it) over the other one, so that the fold "
                "opens toward the pocket: %.0f mm of cloth lie under it. Pin it, and baste across it at the waist at 8 mm." % (fr.ref, pleat),
                "Press the fold %.0f mm down from the waist and let it run out into the crease. It is not sewn down: the waistband holds "
                "it." % PLEAT_UP],
               sew=[[(fr, "waist")]], show=[fr])
    if cpk is not None:
        G.step("Coin pocket",
               ["Fold the top of %s down 12 mm to the inside and topstitch; press the 8 mm allowances of its sides and "
                "bottom under." % cpk.ref,
                "Pin it on the COIN POCKET placement of the RIGHT %s (the one that lies like the printed piece, right side "
                "up) and edgestitch its sides and bottom; the top stays open. Do it now: once the front pocket is made "
                "this place cannot be reached." % psp.ref],
               sew=[[(cpk, "top")]], show=[psp, cpk])
    G.step("Scoop front pockets" if jeans else "Slant front pockets",
           ["Lay %s right side up on %s, side and waist edges matching, and edgestitch its "
            "finished bottom and inner edges to the bag." % (psp.ref, pbu.ref),
            "Sew %s to the front's pocket opening right sides together at 10 mm. Understitch, "
            "turn to the inside, press, topstitch 8 mm." % pbf.ref,
            "Lay the under bag behind it, P notches and waist matching, and sew the two bag "
            "pieces together along the bottom (French seam: 6 mm wrong sides together, then "
            "8 mm right sides together). Baste the bag to the front at the waist%s and side, and "
            "bar-tack the top and bottom (P) of the opening." % (" (it lies flat behind the folded pleat)" if pleat else "")],
           sew=[[(fr, "pocket opening"), (pbf, "pocket opening")], [(pbf, "bottom"), (pbu, "bottom")]],
           show=[psp])
    G.step("Fly facing (left front)",
           ["Sew %s to the LEFT front's CF edge right sides together, from the waist to the Z "
            "notch, 15 mm. Understitch and fold it to the inside." % ffc.ref],
           sew=[[(ffc, "cf"), (fr, "cf")]])
    G.step("Front crotch seam",
           ["Right sides together, sew the two fronts' crotch seam from the Z notch down to the "
            "inseam point, 15 mm; stitch it twice."],
           sew=[[(fr, "crotch")]])
    G.step("Zip and fly shield (right front)",
           ["Fold %s lengthwise wrong sides together and %s its long raw edges together." % (
               fs.ref, finish(m, "seam")),
            "On the RIGHT front press the CF allowance under 12 mm (3 mm proud of the seam "
            "line). Lay the zip under the fold with the teeth beside it and the stop at Z, the "
            "shield under the zip; edgestitch through front, tape and shield.",
            "Lap the left front over the right by 3 mm past the CF. From the inside, stitch the "
            "free zip tape to the fly FACING only.",
            "From the outside, topstitch the FLY STITCH line through the left front and facing "
            "(keep the shield out of the way); bar-tack the bottom of the curve."],
           sew=[[(fr, "cf")]], show=[fs, ffc])
    G.step("Side seams",
           ["Sew %s to %s at the sides right sides together, %s, 15 mm. Above "
            "the P notch the front edge is the pocket side piece + bag (basted). %s."
            % (fr.ref, bk.ref, "hems matching" if short else "K notches matching",
               "Trim the front allowance to 8 mm, fold the back allowance over it and edgestitch "
               "through all layers (flat-fell)" if jeans else "Press open")],
           sew=[[(fr, "side"), (bk, "side"), (psp, "side"), (pbu, "side")]])
    G.step("Inseams",
           ["Sew the inseams%s; the back is a few mm shorter: stretch it slightly "
            "below the crotch. %s." % ("" if short else ", J notches matching",
                                       "Trim the back allowance to 8 mm and flat-fell the front "
                                       "allowance over it" if jeans else "Press open")],
           sew=[[(fr, "inseam"), (bk, "inseam")]])
    if has_loops:
        G.step("Belt loops",
               ["Fold %s in quarters lengthwise to 12 mm and edgestitch both sides. Cut seven 95 mm "
                "loops. Baste them to the waist: one each over the front creases, one at each side "
                "seam, one either side of the back darts, one at CB later." % loops.ref],
               show=[loops])
    if L:
        linings.legs_step(G, L, fr, waist_pc, lined, "shorts" if short else "jeans" if jeans else "trousers")
    G.step("Waistband halves",
           ["Sew %s to the left half and %s to the right half of the trousers: band's waist "
            "seam edge to the trouser waist, right sides together, W notches on the side seams, "
            "N at the CF, 10 mm. The left band ends at the fly front edge; the right band's "
            "40 mm extension runs past the CF over the shield.%s" % (wbl.ref, wbr.ref, " The lining is caught in the seam." if L else "")],
           sew=[[(wbl, "waist seam"), (fr, "waist"), (waist_pc, "waist")], [(wbr, "waist seam")]])
    G.step("Seat seam (through the waistband)",
           ["Right sides together, sew the CB from the top of the waistband%s down the seat "
            "curve, S notches matching, to meet the front crotch stitching: 25 mm at the waist "
            "tapering to 15 mm at the crotch; stitch the curve twice. Press open (the 25 mm "
            "allowance is the let-out room)." % (", through the yoke" if jeans else "") +
            (" Keep the lining out of the way." if L else "")],
           sew=[[(bk, "seat seam")] + ([(yoke, "seat seam")] if jeans else []),
                [(wbl, "cb end"), (wbr, "cb end")]])
    if L:
        linings.crotch_step(G, L)
    G.step("Finish the waistband",
           ["Fold each band right sides together on the FOLD LINE, sew across the front ends "
            "at 10 mm, trim and turn. Press the inside edge under 10 mm, pin it just past the "
            "waist seam on the inside%s and stitch in the ditch from the outside." % (
                ", the lining's loose edge at the CB under it," if L else ""),
            "Sew the hook to the left band's end and the bar to the right extension; an inside "
            "button on the extension holds the shield.%s" % (
                " Fold the loops up and bar-tack them at the top edge." if has_loops else "")],
           sew=[[(wbl, "front end"), (wbr, "front end")], [(wbl, "inside edge"), (wbr, "inside edge")]])
    G.step("Hems and press",
           ["Try on and check the length. Press %.0f mm up, %s." % (
               HEM, "turn under 10 mm and topstitch" if short else "blind-stitch by hand or machine")]
           + ([] if short else ["Press the creases (front and back CREASE lines) with a press cloth."]),
           sew=[[(fr, "hem"), (bk, "hem")]])
    # 3D seam-graph hints (IMPROVEMENTS_3D.md, 3D-3): where the steps cannot say it
    G.seam3d(ffc, "cf", fr, "cf", mode="stretch")
    G.seam3d(fr, "inseam", bk, "inseam", mode="stretch")
    for wb_ in (wbl, wbr):
        G.seam3d(wb_, "front end", role="free")
        G.seam3d(wb_, "inside edge", role="free")
    if has_loops:
        G.seam3d(loops, "top", place=fr)
    if jeans:
        G.seam3d(yoke, "yoke seam", bk, "yoke seam", mode="sew")
        G.seam3d(yoke, "seat seam", mode="self_copies")
        G.seam3d(bk, "seat seam", mode="self_copies")
    return G


BUILDERS = {"tee": make_tee, "shirt": make_shirt, "pants": make_pants, "vest": make_vest,
            "jacket": make_jacket, "sport_coat": make_sport_coat,
            "jeans": lambda m: make_pants(m, key="jeans", title="Jeans", prefix="J", jeans=True)}

# the coats, shorts and pajamas live in coats.py and register themselves here
import coats  # noqa: E402,F401
import womens  # noqa: E402,F401  (women's garments)
import more_garments  # noqa: E402,F401  (sweatshirt, hoodie, ... from the shared parts)
import muslin  # noqa: E402,F401  (fitting muslins)
