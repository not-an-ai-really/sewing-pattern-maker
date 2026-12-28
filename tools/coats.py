#!/usr/bin/env python3
"""
coats.py — more garments for the wardrobe, drafted from the same body block as garments.py:

  winter_coat     hip-length lined winter coat: two-piece hood with a drawcord, zip front
                  under a snapped storm flap, two flapped patch pockets, full lining
  summer_jacket   light unlined coach-style jacket: point collar, zip, two welt pockets,
                  drawcord hem
  work_coat       duck work coat in the Dickies style: zip under a snapped storm flap,
                  corduroy point collar, two flapped chest pockets, two big lower pockets
  work_coat_hood  the same coat with a drawcord hood instead of the collar
  pajamas         pajama set: camp-collar button top with a chest pocket + pull-on pants
                  with an elastic/drawstring casing

Shorts are the trouser draft cut off above the knee: see make_pants(inseam=...) in
garments.py. Every builder registers itself in garments.BUILDERS so wardrobe.py,
paper.py and keystone.py see it like any other garment.
"""
import math

import numpy as np

from drafting import (THIGH_BELOW, THIGH_EASE, check_hips, check_legs, crotch_room, elastic_words, fit_legs, leg_width, P, unit, cubic, catmull, plen, point_at,
                      x_at_y, rect, rounded_rect_bottom,
                      Outline, Piece, Garment, GARMENT_BLOCK, body_block, armhole_notch,
                      sleeve_base, one_piece_sleeve, MM_PER_IN, block, fit_inside, PLACE_MIN,
                      sleeve_size, SLEEVE_WORDS, finish)
from fit import scaled_ease, extra
import design
import garments
import linings
from garments import patch_pocket, pocket_flap, rect_piece, stock_zip, inch, sleeve_with_end, sleeve_end_steps

GARMENT_BLOCK.update({
    # ease = finished chest - body chest; coats go over a sweater
    "winter_coat":   dict(ease=280, waist_ease=200, sd_extra=45, neck_extra=14, fnd_extra=8, sh_ext=25,
                          sh_drop=50, cb_len=840, hip_min=80, hem_flare=12),
    "summer_jacket": dict(ease=180, waist_ease=130, sd_extra=25, neck_extra=6, fnd_extra=2, sh_ext=18,
                          sh_drop=50, cb_len=700, hip_min=80, hem_flare=6),
    "work_coat":     dict(ease=240, waist_ease=170, sd_extra=35, neck_extra=10, fnd_extra=4, sh_ext=22,
                          sh_drop=50, cb_len=790, hip_min=80, hem_flare=8),
    "pajama_top":    dict(ease=220, waist_ease=150, sd_extra=25, neck_extra=8, fnd_extra=10, sh_ext=20,
                          sh_drop=50, cb_len=780, hip_min=60, hem_flare=10),
})


# ================================================================== shared pieces

def basic_back(G, T, b, SA, NSA, HEM, flare=0.0):
    """Back on the fold: CB, hem, side, armhole, shoulder, neck. Notches A (waist) and C."""
    hy, wy, sd, xb = b["hy"], b["wy"], b["sd"], b["xb"]
    sxb = b["side_x"](xb, hy) + flare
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
    bk.lines.append(([P(0, hy), P(sxb, hy)], "fold"))
    bk.texts.append((P(30, hy - 8), "HEM LINE", 12, 0))
    bk.lines.append(([P(0, wy), P(xb, wy)], "ref"))
    bk.texts.append((P(30, wy - 8), "WAIST", 12, 0))
    bk.grain = (P(150, 120), P(150, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 70)
    return bk, sxb


def zip_front(G, T, b, SA, NSA, HEM, fd, flare=0.0, cf_sa=15.0, ext=0.0):
    """Front with the zip on the CF (x = 0): cf, hem, side, armhole, shoulder, neck. ext: closed with snaps or
    buttons instead, the edge ("front edge") that far past the CF.
    Notches A, B, N (CF neck). Returns (front, hem_y(x), side x at the hem)."""
    hy, wy, sd, xf = b["hy"], b["wy"], b["sd"], b["xf"]
    sxf = b["side_x"](xf, hy) + flare
    hem_y = lambda x: hy + fd * (1 - x / sxf)
    o = Outline(P(0, b["fnd"]))
    if ext:
        o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.to(P(-ext, hem_y(-ext)), cf_sa, "front edge" if ext else "cf")
    o.to(P(sxf, hy), HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 2, "pair")]))
    fr.notch(P(xf + (sxf - xf) * (wy - sd) / (hy - sd), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.notch(P(0, b["fnd"]), "N")
    fr.lines.append(([P(0, b["fnd"] + 5), P(0, hem_y(0) - 5)], "cf"))
    fr.texts.append((P(8, b["fnd"] + 70), "CF" if ext else "CF / ZIP", 11, -90))
    fr.lines.append(([P(-ext, hem_y(-ext)), P(sxf, hy)], "fold"))
    fr.texts.append((P(30, hem_y(30) - 8), "HEM LINE", 12, 0))
    fr.lines.append(([P(0, wy), P(xf, wy)], "ref"))
    fr.grain = (P(xf * 0.72, 150), P(xf * 0.72, wy + 60))
    fr.label_at = P(xf * 0.5, b["fnd"] + 130)
    return fr, hem_y, sxf


def facings(G, T, b, hem_y, SA, NSA, HEM, fw=70.0, cf_sa=15.0, depth=90.0, m=None, ext=0.0):
    """Front facing (CF to a curved inner edge, up to 40 mm along the shoulder) and a back
    neck facing on the fold; the two facings' shoulders match (40 mm)."""
    hy, sd = b["hy"], b["sd"]
    s40 = b["hps"] + unit(b["sp"] - b["hps"]) * 40
    inner = catmull([s40, P(fw + 25, sd * 0.45), P(fw, sd + 40), P(fw, hem_y(fw))], 10)
    o = Outline(P(0, b["fnd"]))
    if ext:
        o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.to(P(-ext, hem_y(-ext)), cf_sa, "front edge" if ext else "cf")
    o.to(inner[-1], HEM, "hem")
    o.path(list(reversed(inner)), 0, "inner")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    ff = G.add(Piece.build(T, "FRONT FACING", o, NSA, [("self", 2, "pair"), ("interfacing", 2, "pair")],
                           info=["inner edge: %s, no SA" % finish(m, "facing")]))
    ff.notch(P(0, b["fnd"]), "N")
    ff.grain = (P(fw / 2, b["fnd"] + 60), P(fw / 2, hy - 60))
    ff.label_at = P(fw / 2, (hy + b["fnd"]) / 2)
    ff.label_rot = -90
    s40b = b["hps_b"] + unit(b["sp"] - b["hps_b"]) * 40          # the back's own shoulder
    inner_b = cubic(s40b, s40b + P(-5, 45), P(30, depth), P(0, depth))
    o = Outline(b["nape"])
    o.path(list(reversed(b["back_neck"])), NSA, "neck")
    o.to(s40b, SA, "shoulder")
    o.path(inner_b, 0, "inner")
    nf = G.add(Piece.build(T, "BACK NECK FACING", o, 0, [("self", 1, "fold"), ("interfacing", 1, "fold")],
                           close_edge="cb", fold=[(P(0, depth), b["nape"])],
                           info=["inner edge: %s" % finish(m, "facing")]))
    nf.grain = (P(25, 35), P(25, depth - 10))
    nf.label_at = P(70, depth * 0.6)
    return ff, nf, inner


def point_collar(G, T, Lb, NL, height=88.0, cuts=None, name="COLLAR", info=None):
    """One-piece point collar on the fold at CB: neck edge = NL (CB to the collar end),
    straight along the back neck then curving up to the front; roll line marked."""
    h = height
    edge = [P(0, 0), P(Lb, 0)] + cubic(P(Lb, 0), P(Lb + (NL - Lb) * 0.5, 0),
                                       P(NL - 25, -6), P(NL, -16), 16)[1:]
    for _ in range(10):
        k = NL / plen(edge)
        edge = [P(q[0] * k, q[1]) for q in edge]
    cp_ = edge[-1] + P(0.36 * h, -1.11 * h)
    o = Outline(P(0, 0))
    o.path(edge, 10, "neck")
    o.to(cp_, 10, "end")
    o.path(catmull([cp_, P(NL * 0.6, -1.05 * h), P(0, -h)], 12), 10, "outer")
    col = G.add(Piece.build(T, name, o, 0, cuts or [("self", 2, "fold"), ("interfacing", 1, "fold")],
                            close_edge="cb", fold=[(P(0, -h), P(0, 0))],
                            info=info or ["upper collar interfaced"]))
    col.notch(P(Lb, 0), "E")
    col.texts.append((P(Lb - 30, -14), "SHOULDER", 11, 0))
    col.lines.append(([P(0, -0.45 * h), P(NL - 10, -0.45 * h)], "ref"))
    col.texts.append((P(30, -0.45 * h - 6), "ROLL LINE", 11, 0))
    col.grain = (P(40, -h + 10), P(40, -10))
    col.label_at = P(NL * 0.5, -h * 0.25)
    return col


def hood_piece(G, T, name, NLh, Lb, cuts, face_sa=10.0, H=360.0, lean=55.0, info=()):
    """Half of a two-piece hood (CB seam), y DOWN, CB neck point at the origin. Neck edge =
    NLh (CB to CF, so the hood meets the zip at CF); E notch at the shoulder seam. Height
    H above the neck, face edge leaning `lean` mm forward at the top: room for a head plus
    a hat. The seam goes over the back of the head in one curve: a corner there is worn as a peak.
    The face edge gets a drawcord casing (lined: bagged with the hood lining)."""
    def neck_curve(Wn):
        return cubic(P(0, 0), P(Wn * 0.35, 6), P(Wn * 0.75, 28), P(Wn, 36), 24)
    Wn = NLh
    for _ in range(40):
        Wn *= NLh / plen(neck_curve(Wn))
    neck = neck_curve(Wn)
    F = neck[-1]
    Ft = P(Wn + lean, -H + 45)
    B, top = P(-10, -H + 140), P(min(140.0, 0.45 * Ft[0]), -H - 8)
    back = cubic(P(0, 0), P(-12, -60), B + P(-4, 60), B, 16)
    back += cubic(B, B + P(5.4, -81), top - P(0.55 * (top[0] - B[0]), 0), top, 24)[1:]
    back += cubic(top, top + P(0.4 * (Ft[0] - top[0]), 0), P(Ft[0] - 45, -H + 12), Ft, 20)[1:]
    o = Outline(P(0, 0))
    o.path(back, 10, "cb")
    o.to(F, face_sa, "face")
    o.path(list(reversed(neck)), 10, "neck")
    pc = G.add(Piece.build(T, name, o, 10, cuts, close_edge="neck", info=list(info)))
    pc.notch(point_at(neck, Lb), "E")
    pc.texts.append((point_at(neck, Lb) + P(-32, -14), "SHOULDER", 11, 0))
    pc.notch(F, "N")
    pc.notch(P(0, 0), "V")
    pc.texts.append((P(6, -40), "CB SEAM", 11, -90))
    pc.grain = (P(Wn * 0.45, -H + 90), P(Wn * 0.45, -50))
    pc.label_at = P(Wn * 0.5, -H * 0.5)
    pc.face_len = float(np.hypot(*(Ft - F)))
    return pc


def storm_flap(G, T, length, fw=70.0, snaps=6, cuts=None):
    """Double storm flap for the wearer's LEFT front: cut as one 2x fw wide piece folded
    on the long centre line, snaps down the outer half."""
    pc = G.add(rect_piece(T, "STORM FLAP", 2 * fw, length, cuts or [("self", 1, "single"), ("interfacing", 1, "single")],
                          sa=10.0, edges=("top", "outer", "bottom", "zip edge"), vertical=True,
                          info=["fold on the centre line; zip edge = raw edge, outer = fold"]))
    pc.lines.append(([P(fw, 0), P(fw, length)], "fold"))
    pc.texts.append((P(fw + 6, 40), "FOLD", 11, -90))
    for y in np.linspace(45, length - 45, snaps):
        pc.buttons.append((P(fw / 2, y), 7))
    pc.grain = (P(fw * 1.5, 30), P(fw * 1.5, length - 30))
    pc.label_at = P(fw * 1.5, length * 0.5)
    pc.label_rot = -90
    return pc


def welt_pocket_set(G, T, n, length=170.0, welt=25.0, bag=400.0, prefix=""):
    """Single-welt pocket: WELT (self, folded), POCKET FACING (self, shows in the mouth)
    and POCKET BAG (pocketing, folded in the middle)."""
    w = G.add(rect_piece(T, prefix + "WELT", length + 10, 2 * welt, [("self", n, "two"), ("interfacing", n, "two")],
                         info=["fold lengthwise: %.0f mm welt" % welt], fold_line=welt, vertical=False))
    f = G.add(rect_piece(T, prefix + "POCKET FACING", length + 10, 70, [("self", n, "two")],
                         info=["shows inside the opening"], vertical=False))
    bg = G.add(rect_piece(T, prefix + "POCKET BAG", length + 10, bag, [("pocketing", n, "two")],
                          info=["fold at the middle: %.0f deep" % (bag / 2)], fold_line=bag / 2, vertical=True))
    return w, f, bg


def welt_marks(pc, x0, y, length, label):
    pc.lines.append(([P(x0, y + 7.5), P(x0 + length, y + 7.5)], "pocket"))
    pc.lines.append(([P(x0, y - 7.5), P(x0 + length, y - 7.5)], "pocket"))
    pc.texts.append((P(x0, y + 26), "%s %.0f (welt below, facing above)" % (label, length), 10, 0))


def lining_set(G, T, b, sxb, sxf, hem_y, inner, s, SA, NSA, LHEM, names=("BACK LINING", "FRONT LINING", "SLEEVE LINING")):
    """Full lining: back on the fold with a 20 mm CB pleat, front from the facing's inner
    edge, sleeve lining. Lining hems are LHEM (shorter than the coat's): the difference
    becomes the jump pleat."""
    hy, sd = b["hy"], b["sd"]
    s40 = inner[0]
    ny = b["nape"][1]
    o = Outline(P(-10, ny))
    o.to(P(-10, hy), 0, "cb")
    o.to(P(sxb, hy), LHEM, "hem")
    o.to(b["ub"], SA, "side")
    o.path(list(reversed(b["back_arm"])), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    lbk = G.add(Piece.build(T, names[0], o, NSA, [("lining", 1, "fold")], close_edge="neck",
                            fold=[(P(-10, ny), P(-10, hy))],
                            info=["CB pleat: fold on the dashed line, tack at neck, waist, hem"]))
    lbk.lines.append(([P(0, ny), P(0, hy)], "fold"))
    lbk.notch(armhole_notch(b, "back"), "C", double=True)
    lbk.grain = (P(150, 120), P(150, hy - 80))
    lbk.label_at = P(b["xb"] * 0.55, sd + 60)
    o = Outline(s40)
    o.to(b["sp"], SA, "shoulder")
    o.path(b["front_arm"], SA, "armhole")
    o.to(P(sxf, hy), SA, "side")
    o.to(inner[-1], LHEM, "hem")
    o.path(list(reversed(inner)), SA, "facing seam")
    lfr = G.add(Piece.build(T, names[1], o, SA, [("lining", 2, "pair")], close_edge="facing seam"))
    lfr.notch(armhole_notch(b, "front"), "B")
    lfr.grain = (P(b["xf"] * 0.7, 160), P(b["xf"] * 0.7, hy - 100))
    lfr.label_at = P(b["xf"] * 0.62, hy * 0.55)
    lsl = G.add(one_piece_sleeve(T, s, SA, SA, LHEM, [("lining", 2, "pair")], elbow=False, name=names[2]))
    return lbk, lfr, lsl


SNAP_EXT = 25.0      # mm a coat's snapped front goes past the centre: a 15 mm cap and 17 mm of cloth beyond it
FOLDED = 733.0       # mm: the widest piece that lies on 1500 mm cloth folded in half (wardrobe.py's layouts)


def snap_row(fr, top, bottom, n):
    """n snaps down the centre front, evenly from top to bottom."""
    for y in np.linspace(top, bottom, n):
        fr.buttons.append((P(0, y), 7.5))


def _snaps_step(G, fr, n):
    G.step("Snaps", ["Set %d snaps on the CF where marked, through front and facing: the caps with their sockets on the wearer's "
                     "LEFT front, the studs on the RIGHT, opposite them. Try one on a scrap of the same layers first." % n],
           show=[fr])


def _sentence(parts):
    """['set a', 'thread b'] -> 'Set a and thread b.' (None when there is nothing to say)."""
    if not parts:
        return None
    t = ", ".join(parts[:-1]) + (" and " if len(parts) > 1 else "") + parts[-1]
    return t[0].upper() + t[1:] + "."


def _common_checks(G, key, bk, fr, ff, nf, s, b, m, g, cap_ease):
    G.check("%s side seam back vs front" % key, bk.edge_len("side"), fr.edge_len("side"), 4)
    G.check("%s shoulder seam back vs front" % key, bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("%s sleeve cap vs armhole + %.0f ease" % (key, cap_ease), s["cap_len"], b["ah"] + cap_ease, 2)
    G.check("%s facing shoulders back vs front" % key, nf.edge_len("shoulder"), ff.edge_len("shoulder"), 1)
    edge = "front edge" if "front edge" in fr.edge_names() else "cf"
    G.check("%s facing %s" % (key, "CF vs front CF" if edge == "cf" else "front edge vs front"), ff.edge_len(edge), fr.edge_len(edge), 1)
    G.check_min("%s waist ease (finished - body waist)" % key,
                2 * (b["side_x"](b["xb"], b["wy"]) + b["side_x"](b["xf"], b["wy"])) - m["waist_body"],
                g["waist_ease"] - 1)


# ================================================================== WINTER COAT

def make_winter_coat(m):
    g = block(m, "winter_coat")
    b = body_block(m, g)
    G = Garment("winter_coat", "Winter coat", "W",
                {"self": ("wool melton, waxed canvas, heavy twill or coated shell", 1450),
                 "lining": ("quilted lining, flannel-backed satin, or lining + thin batting", 1400),
                 "interfacing": ("medium fusible interfacing", 1120)},
                "")
    opt = design.opts(m, "winter_coat")
    snaps, n_snaps = opt["closure"] == "buttons", opt["buttons"]
    has_lp, has_sf = opt["lower_pockets"], opt["storm_flap"] and not snaps
    has_fl = has_lp and opt["flaps"]
    ext, FE = (SNAP_EXT, "front edge") if snaps else (0.0, "cf")
    G.blurb = ("Hip-length winter coat: two-piece hood with a drawcord, %s%s, %s"
               "one-piece sleeves, fully lined (bagged) with a jump-pleat hem." % (
                   "a front of %d snaps" % n_snaps if snaps else "separating zip",
                   " under a snapped storm flap" if has_sf else "",
                   ("two flapped patch pockets, " if has_fl else "two patch pockets, ") if has_lp else ""))
    T = G.title.upper()
    SA, NSA, HEM, LHEM = 15.0, 10.0, 40.0, 15.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    fd = max(20.0, b["front_drop"])
    bk, sxb = basic_back(G, T, b, SA, NSA, HEM, flare=12.0)
    fr, hem_y, sxf = zip_front(G, T, b, SA, NSA, HEM, fd, flare=12.0, ext=ext)
    pw, ph, px, py = 230.0, 250.0, 50.0, wy + 40
    if has_lp:
        # a shorter coat: the pocket moves up toward the waist, then gets smaller
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["px"], q["py"]) for x in rounded_rect_bottom(q["pw"], q["ph"], 30)]
                          + ([P(q["px"] - 5, q["py"] - 20), P(q["px"] + q["pw"] + 5, q["py"] - 20)] if has_fl else []),
                          dict(px=px, py=py, pw=pw, ph=ph), [("py", wy - 60), ("ph", 160.0), ("pw", 180.0)])
        pw, ph, px, py = q["pw"], q["ph"], q["px"], q["py"]
        G.check_min("winter coat lower pocket inside the front (mm)", c, PLACE_MIN)
    fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 30)]
    if has_lp:
        fr.lines.append((fin + [fin[0]], "place"))
        fr.texts.append((P(px + 12, py + 32), "POCKET", 13, 0))
    if has_fl:
        fr.lines.append(([P(px - 5, py - 20), P(px + pw + 5, py - 20)], "pocket"))
        fr.texts.append((P(px + 12, py - 28), "FLAP LINE", 11, 0))
    fr.info = ["storm flap + snaps: wearer's LEFT front"] * has_sf + ["zip: separating, see notions"] * (not snaps)
    if snaps:
        snap_row(fr, b["fnd"] + 20, hem_y(0) - 90, n_snaps)
    ff, nf, inner = facings(G, T, b, hem_y, SA, NSA, HEM, fw=75.0, m=m, ext=ext)
    Lb, Lf = plen(b["back_neck"]), plen(b["front_neck"])
    hd = hood_piece(G, T, "HOOD", Lb + Lf, Lb, [("self", 2, "pair")], face_sa=10.0,
                    info=["CB seam; face edge bagged with the hood lining,", "casing 25 mm from the edge"])
    B = m["bicep"] + 130
    s = sleeve_base(b, B, 330.0, m["sleeve"] + 20 - g["sh_ext"], 25.0)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, HEM, [("self", 2, "pair")]))
    flap_len = hem_y(0) - b["fnd"] - 35
    with G.feature(has_sf):
        sf = storm_flap(G, T, flap_len, fw=70.0, snaps=6)
        G.check("coat storm flap vs CF (ends 35 above the hem line)", sf.edge_len("zip edge"), fr.edge_len("cf") - 35, 1)
    with G.feature(has_lp):
        lp = G.add(patch_pocket(T, "LOWER POCKET", pw, ph, 30, 40, [("self", 2, "two")]))
    with G.feature(has_fl):
        fp = pocket_flap(G, T, "POCKET FLAP", pw + 10, 80, 22, (P(30, 10), P(30, 70)), P((pw + 10) / 2 + 20, 40))
        G.check("coat pocket flap vs pocket width + 10", fp.edge_len("top"), pw + 10, 1)
    lbk, lfr, lsl = lining_set(G, T, b, sxb, sxf, hem_y, inner, s, SA, NSA, LHEM)
    hl = hood_piece(G, T, "HOOD LINING", Lb + Lf, Lb, [("lining", 2, "pair")], face_sa=10.0,
                    info=["same as the hood"])

    _common_checks(G, "coat", bk, fr, ff, nf, s, b, m, g, 25.0)
    G.check("coat hood neck vs neckline (CB to CF)", hd.edge_len("neck"), bk.edge_len("neck") + fr.edge_len("neck") - ext, 2)
    G.check("coat hood lining neck vs facing neckline", hl.edge_len("neck"), nf.edge_len("neck") + ff.edge_len("neck") - ext, 2)
    G.check("coat hood face edge shell vs lining", hd.edge_len("face"), hl.edge_len("face"), 1)
    G.check("coat lining front: facing seam vs facing inner edge", lfr.edge_len("facing seam"), ff.edge_len("inner"), 2)
    G.check("coat lining side seams", lbk.edge_len("side"), lfr.edge_len("side"), 4)

    zl = hem_y(0) - b["fnd"]
    zin = stock_zip(zl, [22, 24, 26, 28, 30, 32, 36])
    G.finished = [("chest", b["Cf"]), *check_hips(G, "coat", b, g), ("length, back neck to hem", hy - 20),
                  ("sleeve length from shoulder", s["SL"]), ("hood height / depth", 360)]
    G.notions = ["%d snaps 15 mm, heavy, for the front" % n_snaps if snaps else "1 separating zip, %d in, heavy (needs %s)" % (zin, inch(zl)),
                 "%s2 eyelets + 1.2 m drawcord + 2 cord locks for the hood" % (
                     "6 heavy snaps (15 mm) for the storm flap, " if has_sf else ""),
                 "1 m fusible interfacing", "optional: 2 rib-knit storm cuffs; thin batting cut as the lining pieces",
                 "polyester thread, topstitching thread"]
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neck / hood / collar, 40 mm coat hems, 15 mm lining hems.",
              "Press the hems and the facing fold lines before assembly; coating fabrics need a press cloth."]
    G.step("Interface, mark, pockets",
           ["Fuse interfacing to both %s%s %s%s%s." % (
               ff.ref, "," if (has_sf or has_fl) else " and", nf.ref,
               (", one of each %s pair" % fp.ref) if has_fl else "",
               (", and the whole %s" % sf.ref) if has_sf else ""),
            has_lp and "Make the two %s (fold the top facing in, press the 10 mm allowances under) and edgestitch "
            "them on the POCKET placement of each %s." % (lp.ref, fr.ref),
            has_fl and "Sew the flaps in pairs round the sides and bottom, turn, topstitch, then stitch them on the "
            "FLAP LINE pointing up, trim, fold down and topstitch 8 mm from the fold."],
           sew=[[(lp, "edge")], [(fp, "edge")], [(fp, "top")]], show=[fr])
    G.step("Shell: shoulders, sides, sleeves",
           ["Sew %s to %s at the shoulders and sides, A notches matching, 15 mm; press open." % (fr.ref, bk.ref),
            "Sew each %s underarm seam. Ease-stitch the cap between B and C, set the sleeves (D to the shoulder "
            "seam, B front, C back), easing in the 25 mm; press toward the sleeve." % sl.ref],
           sew=[[(fr, "shoulder"), (bk, "shoulder")], [(fr, "side"), (bk, "side")],
                [(sl, "underarm front"), (sl, "underarm back")], [(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
    G.step("Hood",
           ["Sew the two %s halves along the CB seam (back and crown), 10 mm; press open and topstitch "
            "either side." % hd.ref,
            "Pin the hood to the coat neckline right sides together: V to the CB, E notches on the shoulder "
            "seams, N to N at the CF. Sew at 10 mm, clip, press toward the coat."],
           sew=[[(hd, "cb")], [(hd, "neck"), (fr, "neck"), (bk, "neck")]])
    if not snaps:
        G.step("Storm flap and zip" if has_sf else "Zip",
               [has_sf and "Fold %s on its centre line right sides together, sew the top and bottom ends, turn and press; "
                "topstitch the fold. Lay it on the wearer's LEFT front, raw edges on the CF edge, its top 15 mm "
                "below the neck seam, and baste at 10 mm." % sf.ref,
                "Separate the zip. Baste each half face down on a front's CF edge (teeth inward), bottom stop on "
                "the hem line, with a zipper foot at 10 mm%s." % (
                    "; on the left front it goes over the flap" if has_sf else "")],
               sew=[[(sf, "zip edge"), (fr, "cf")]] if has_sf else [[(fr, "cf")]])
    G.step("Lining unit",
           ["Fold the CB pleat of %s and baste it at the neck. Lay %s on its right side, neck and shoulder "
            "edges level, and edgestitch the facing's finished inner edge down: from here on the two are one "
            "piece." % (lbk.ref, nf.ref),
            "Lay the finished inner edge of each %s 15 mm over the facing seam of a %s, right sides up, so that it lies on the "
            "lining's stitching line, and edgestitch it down (the facing has no allowance there). Sew the shoulders from the neck "
            "to the armhole in one go (the facing and the front lining together are as long as the back's). "
            "Sew the sides and the sleeve underarms, and set the %s into the lining. "
            "Leave a 250 mm gap in one lining sleeve's underarm seam for turning." % (
                ff.ref, lfr.ref, lsl.ref),
            "Sew the %s CB seam and sew the hood lining to the facing + back lining neckline, exactly as the "
            "shell hood." % hl.ref],
           sew=[[(nf, "inner")], [(lfr, "facing seam"), (ff, "inner")], [(nf, "shoulder"), (ff, "shoulder")],
                [(lbk, "shoulder"), (lfr, "shoulder"), (ff, "shoulder")], [(lbk, "side"), (lfr, "side")],
                [(lsl, "cap"), (lfr, "armhole"), (lbk, "armhole")], [(hl, "cb")],
                [(hl, "neck"), (ff, "neck"), (nf, "neck")]])
    G.step("Bag the coat",
           [("Lay the lining unit on the coat right sides together. Sew in one run: from the hem line up one front edge at "
             "15 mm, along the neckline to the N notch and round the hood face edge at 10 mm, and down the other side the "
             "same way to the hem line. Clip to the stitching at the N notches, trim, turn through the lining sleeve gap, press.") if snaps else
            "Lay the lining unit on the coat right sides together, zip %ssandwiched. Sew in one run: " % (
               "and flap " if has_sf else "") +
            "from the hem line up one CF at 15 mm (zipper foot), round the hood face edge at 10 mm, and down "
            "the other CF to the hem line. Trim, clip, turn through the lining sleeve gap, press.",
            "Topstitch 6 mm along the fronts and the hood edge, then a second line 25 mm from the hood edge "
            "to make the drawcord casing; set the eyelets near the CF and thread the cord."],
           sew=[[(fr, FE), (ff, FE)], [(hd, "face"), (hl, "face")]])
    G.step("Hems and finish",
           ["Press the coat hem up 40 mm. Reach in through the gap, pin the lining hem to the coat hem "
            "allowance right sides together, and sew at 15 mm from facing to facing; the lining is shorter, "
            "so a jump pleat forms when it drops. Do the sleeve hems the same way.",
            "Close the lining gap, press.%s" % (" Set 6 snaps through the storm flap and the right front "
            "(sockets on the front, studs on the flap)." if has_sf else "")],
           sew=[[(fr, "hem"), (ff, "hem"), (lfr, "hem")], [(bk, "hem"), (lbk, "hem")], [(sl, "hem"), (lsl, "hem")]])
    if snaps:
        _snaps_step(G, fr, n_snaps)
    # 3D seam-graph hints (IMPROVEMENTS_3D.md, 3D-3)
    if has_sf:
        G.seam3d(sf, "zip edge", fr, "cf", mode="partial_end", keep="start", rev="a")
    G.seam3d(nf, "inner", place=lbk)              # the neck facing is stitched down on the back lining
    return G


# ================================================================== SUMMER JACKET

def make_summer_jacket(m):
    g = block(m, "summer_jacket")
    b = body_block(m, g)
    G = Garment("summer_jacket", "Summer jacket", "L",
                {"self": ("light cotton twill, poplin, linen or nylon taslan", 1450),
                 "pocketing": ("cotton pocketing", 1120),
                 "interfacing": ("light fusible interfacing", 1120)},
                "")
    opt = design.opts(m, "summer_jacket")
    collar, has_wp = opt["collar"], opt["pockets"]
    has_col, stand_up = collar != "none", collar == "stand"
    snaps = opt["closure"] == "buttons"
    lined = opt["lining"]
    ext, FE = (20.0, "front edge") if snaps else (0.0, "cf")
    G.blurb = ("Light %s coach-style jacket: %s, %s, %sone-piece sleeves, drawcord "
               "hem. Front and back neck facings." % (
                   {"none": "unlined", "body": "half-lined", "full": "lined"}[lined],
                   {"point": "point collar", "stand": "stand-up collar", "none": "collarless"}[collar],
                   "a front of %d snaps" % opt["buttons"] if snaps else "separating zip",
                   "two single-welt pockets, " if has_wp else ""))
    T = G.title.upper()
    SA, NSA, HEM, SHEM = 15.0, 10.0, 42.0, 30.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    fd = max(15.0, b["front_drop"])
    bk, sxb = basic_back(G, T, b, SA, NSA, HEM, flare=6.0)
    fr, hem_y, sxf = zip_front(G, T, b, SA, NSA, HEM, fd, flare=6.0, ext=ext)
    # the pockets' bags end above the drawcord's casing: the mouth is as low as 95 mm under the waist where the jacket is
    # long enough, else as much higher as a bag for a hand needs (IMPROVEMENTS.md, 47)
    wl, wx0 = 170.0, 55.0
    low = hem_y(wx0 + wl / 2) - (HEM - 10.0) - 8.0
    wy0 = min(wy + 95.0, max(low - 165.0, sd + 40.0))
    if has_wp and low - wy0 < 110.0:                 # (a very short one: no hand goes into that)
        has_wp, G.blurb = False, G.blurb.replace("two single-welt pockets, ", "")
    if has_wp:
        q, c = fit_inside(fr.seam, lambda q: [P(q["x"], q["y"] - 7.5), P(q["x"] + q["l"], q["y"] - 7.5),
                                              P(q["x"], q["y"] + 7.5), P(q["x"] + q["l"], q["y"] + 7.5)],
                          dict(x=wx0, y=wy0, l=wl), [("y", wy - 40), ("x", 40.0), ("l", 140.0)])
        wl, wy0, wx0 = q["l"], q["y"], q["x"]
        G.check_min("summer jacket welt pocket inside the front (mm)", c, PLACE_MIN)
        welt_marks(fr, wx0, wy0, wl, "WELT POCKET")
    deep = 5.0 * math.floor(min(200.0, low - wy0) / 5.0)
    if snaps:
        snap_row(fr, b["fnd"] + 20, hem_y(0) - 90, opt["buttons"])
    fr.holes.append((P(32, hem_y(32) - 14), P(32, hem_y(32) - 28)))
    fr.texts.append((P(40, hem_y(40) - 20), "CORD EYELET", 9, 0))
    fr.info = ["hem: 42 mm = 10 turn + 32 casing for the drawcord"]
    ff, nf, inner = facings(G, T, b, hem_y, SA, NSA, HEM, fw=65.0, m=m, ext=ext)
    Lb, Lf = plen(b["back_neck"]), plen(b["front_neck"])
    STAND = 60.0                                # stand-up collar height (the shared garments.stand_collar)
    with G.feature(has_col):
        col = (garments.stand_collar(G, T, b, NSA, STAND) if stand_up
               else point_collar(G, T, Lb, Lb + Lf, height=80.0))
        G.check("jacket collar neck vs neckline (CB to CF)", col.edge_len("neck"), bk.edge_len("neck") + fr.edge_len("neck") - ext, 2)
        if stand_up:
            G.check("jacket inner collar vs facing neckline", col.edge_len("neck"),
                    nf.edge_len("neck") + ff.edge_len("neck") - ext, 2)
    B = m["bicep"] + 100
    s = sleeve_base(b, B, 300.0, m["sleeve"] + 10 - g["sh_ext"], 15.0)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, SHEM, [("self", 2, "pair")]))
    with G.feature(has_wp):
        wt, pf, pb = welt_pocket_set(G, T, 2, length=wl, bag=2 * deep)
        G.check("jacket welt = pocket mouth + 10", wt.edge_len("top"), wl + 10, 0.5)
        G.check_min("summer jacket pocket bag above the hem line (mm)", hem_y(wx0 + wl / 2) - wy0 - deep, HEM - 10.0)
    L = None
    if lined != "none":                         # (its hem goes to the edge of the casing: 12 mm shorter leaves a fold of 20 mm)
        L = linings.faced(G, "summer jacket", bk, fr, ff, nf, sl if lined == "full" else None, up=12.0)
        G.fabrics["lining"] = ("cotton lawn, mesh or a thin viscose lining", linings.WIDE)

    _common_checks(G, "jacket", bk, fr, ff, nf, s, b, m, g, 15.0)

    zl = hem_y(0) - b["fnd"] + ((STAND - 10) if stand_up else 0.0)      # a stand-up collar: the zip goes up it
    zin = stock_zip(zl, [20, 22, 24, 26, 28, 30])
    G.finished = [("chest", b["Cf"]), *check_hips(G, "jacket", b, g), ("length, back neck to hem", hy - 20),
                  ("sleeve length from shoulder", s["SL"]), ("hem (before the cord)", 2 * (sxb + sxf))]
    if stand_up:
        G.finished.append(("collar height", STAND))
    G.notions = ["%d snaps 12-15 mm, light, for the front" % opt["buttons"] if snaps else "1 separating zip, %d in, light (needs %s)" % (zin, inch(zl)),
                 "2 eyelets + 1.8 m drawcord + 2 cord locks for the hem", "0.5 m light fusible interfacing"]
    G.notions += ["0.4 m pocketing"] * has_wp + ["polyester thread"]
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neck%s, 42 mm body hem (casing), 30 mm sleeve hems." % (
        " and collar" if has_col else "")]
    if opt["pockets"] and not has_wp:
        G.prep.append("No welt pockets: this jacket ends %.0f mm below the waist, too short for them (their bags would reach the hem)." % (hy - wy))
    if L:
        linings.prep(G)
    shoulders = ["Sew %s to %s at the shoulders, 15 mm; press open." % (fr.ref, bk.ref)] + linings.shoulder_lines(L, ff, nf) if L else [
        "Sew %s to %s at the shoulders, 15 mm; press open. Sew %s to %s at the shoulders." % (fr.ref, bk.ref, ff.ref, nf.ref)]
    shoulder_sew = [[(fr, "shoulder"), (bk, "shoulder")]] + (linings.shoulder_sew(L, ff, nf) if L else [[(ff, "shoulder"), (nf, "shoulder")]])
    faced_with = "facing and lining unit" if L else "facing unit"
    G.step("Interface, mark, welt pockets" if has_wp else "Interface and mark",
           ["Fuse interfacing to both %s%s %s%s%s." % (
               ff.ref, "," if (has_col or has_wp) else " and", nf.ref,
               (", one %s (%s collar)" % (col.ref, "outer" if stand_up else "upper")) if has_col else "",
               (" and both %s" % wt.ref) if has_wp else ""),
            has_wp and "Welt pockets on the WELT POCKET lines of each %s: fold a %s lengthwise, stitch it below the "
            "line; edgestitch a %s to one end of a %s and stitch it above the line; cut between, turn "
            "through, press the welt up, close the bag." % (fr.ref, wt.ref, pf.ref, pb.ref)],
           sew=[[(wt, "top")], [(pf, "top")]], show=[fr, pb])
    if stand_up:
        # the stand-up collar: outer collar on the jacket, inner on the facings, then the facing
        # unit goes on round the collar's top (as the vest's)
        G.step("Shoulders and collar",
               shoulders +
               ["Pin the INTERFACED %s to the jacket neckline right sides together: CB fold to CB, E notches on "
                "the shoulder seams, collar ends at the %s. Sew at 10 mm, clip the neckline allowance, press "
                "it toward the collar. Sew the second %s to the facings' neckline the same way." % (
                    col.ref, "N notches (CF)" if snaps else "CF edges", col.ref)],
               sew=shoulder_sew + [[(col, "neck"), (fr, "neck"), (bk, "neck")], [(col, "neck"), (ff, "neck"), (nf, "neck")]])
        G.step("Face the fronts" if snaps else "Zip and facings",
               [None if snaps else
                "Separate the zip; baste each half face down on a front's CF edge, bottom stop on the hem line, "
                "top stop 10 mm below the collar's top seam line, 10 mm with a zipper foot.",
                ("Lay the %s on the jacket right sides together, collar seams matching. Sew from the hem line "
                 "up the front edge at 15 mm, along the neckline to the N notch, up the collar end, along" if snaps else
                 "Lay the %s on the jacket right sides together (zip sandwiched). Sew from the hem line "
                 "up the CF at 15 mm, up the collar end, along") % faced_with + " the collar top at 10 mm to the CB, and on down the "
                "other side. Trim, clip the corners, turn, press, topstitch 6 mm along the fronts and collar."],
               sew=[[(fr, FE), (ff, FE)], [(col, "end")], [(col, "top")]])
    else:
        G.step("Shoulders and collar" if has_col else "Shoulders",
               shoulders +
               [has_col and "Sew the two %s pieces right sides together along the ends and outer edge, trim, turn, "
                "press, topstitch. Baste the collar to the neckline, under collar down: CB to CB, E notches on the "
                "shoulder seams, ends at the N notches." % col.ref],
               sew=shoulder_sew +
                   ([[(col, "end"), (col, "outer")], [(col, "neck"), (fr, "neck"), (bk, "neck")]] if has_col else []))
        G.step("Face the fronts" if snaps else "Zip and facings",
               [None if snaps else
                "Separate the zip; baste each half face down on a front's CF edge, bottom stop on the hem line, "
                "10 mm with a zipper foot.",
                "Lay the %s on the jacket right sides together%s. Sew from " % (
                    faced_with, (" (collar sandwiched)" if has_col else "") if snaps else
                    " (%szip sandwiched)" % ("collar and " if has_col else "")) +
                "the hem line up the %s at 15 mm, round the neckline at 10 mm, and down the other %s. Trim, "
                "clip, turn, press, topstitch 6 mm." % (("front edge", "front edge") if snaps else ("CF", "CF"))],
               sew=[[(fr, FE), (ff, FE)], [(fr, "neck"), (ff, "neck")], [(bk, "neck"), (nf, "neck")]])
    G.step("Sleeves and sides",
           ["Set each %s flat: D to the shoulder seam, B front, C back, easing 15 mm; sew at 15 mm%s." % (
               sl.ref, "" if not L else ", trim to 10 mm" if L.sl else ", finish it and press it toward the body, where the lining will cover it"),
            "Sew from the sleeve hem through the underarm to the body hem in one seam, A notches matching; "
            "%s." % ("press open" if L and L.sl else finish(m, "Seam") + ", press")] + (linings.side_lines(L) if L else []),
           sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")], [(fr, "side"), (bk, "side")],
                [(sl, "underarm front"), (sl, "underarm back")]] + (linings.cap_sew(L) + linings.side_sew(L) if L else []))
    if L:
        G.step("Hem casing and cuffs",
               ["Work the two CORD EYELETS (or small buttonholes) through the single layer of each front where marked, inside the "
                "facing fold. Press the hem up 42 mm on the HEM LINE and leave its raw edge as it is. Sleeves: press 30 mm up%s." % (
                    " in the same way" if L.sl else ", turn under 10 mm, stitch")] + linings.hem_lines(L, "jacket", 10) +
               ["Stitch the casing from the outside 30 mm above the edge, just below the seam to the lining, from facing to facing, the "
                "lining held out of the way; thread the cord and add cord locks."],
               sew=linings.hem_sew(L, bk, fr, ff, sl) + ([] if L.sl else [[(sl, "hem")]]))
    else:
        G.step("Hem casing and cuffs",
               ["Work the two CORD EYELETS (or small buttonholes) through the single layer of each front where "
                "marked, inside the facing fold. Press the hem up 10 mm then 32 mm, stitch the casing close to "
                "the inner fold from facing to facing, thread the cord and add cord locks.",
                "Sleeves: press 30 mm up, turn under 10 mm, stitch. Press."],
               sew=[[(fr, "hem"), (bk, "hem")], [(sl, "hem")]])
    if snaps:
        _snaps_step(G, fr, opt["buttons"])
    return G


# ================================================================== WORK COAT (DICKIES STYLE)

def make_work_coat(m, hood=False):
    g = block(m, "work_coat")
    b = body_block(m, g)
    key = "work_coat_hood" if hood else "work_coat"
    G = Garment(key, "Work coat" + (" (hooded)" if hood else ""), "D",
                {"self": ("12 oz cotton duck or heavy canvas", 1450),
                 "corduroy": ("corduroy (or self) for the collar", 1120),
                 "interfacing": ("medium fusible interfacing", 1120)},
                "")
    opt = design.opts(m, key)
    snaps, n_snaps = opt["closure"] == "buttons", opt["buttons"]
    has_cp, has_lp, has_sf = opt["chest_pockets"], opt["lower_pockets"], opt["storm_flap"] and not snaps
    has_cf = has_cp and opt["chest_flaps"]
    lined = opt["lining"]
    ext, FE = (SNAP_EXT, "front edge") if snaps else (0.0, "cf")
    G.blurb = ("Duck work coat in the Dickies style: %s%s, %s, %s%sone-piece sleeves, %s "
               "with facings." % (
                   "a front of %d snaps" % n_snaps if snaps else "separating zip",
                   " under a snapped storm flap" if has_sf else "",
                   "drawcord hood" if hood else "corduroy point collar",
                   ("two flapped chest pockets, " if has_cf else "two chest pockets, ") if has_cp else "",
                   "two large lower patch pockets, " if has_lp else "",
                   {"none": "unlined", "body": "a lined body", "full": "fully lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 40.0
    hy, wy, sd = b["hy"], b["wy"], b["sd"]
    fd = max(20.0, b["front_drop"])
    bk, sxb = basic_back(G, T, b, SA, NSA, HEM, flare=8.0)
    fr, hem_y, sxf = zip_front(G, T, b, SA, NSA, HEM, fd, flare=8.0, ext=ext)
    pw, ph, px, py = 220.0, 240.0, 50.0, wy + 45
    if has_lp:
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["px"], q["py"]) for x in rounded_rect_bottom(q["pw"], q["ph"], 25)],
                          dict(px=px, py=py, pw=pw, ph=ph), [("py", wy - 60), ("ph", 150.0), ("pw", 170.0)])
        pw, ph, px, py = q["pw"], q["ph"], q["px"], q["py"]
        G.check_min("work coat lower pocket inside the front (mm)", c, PLACE_MIN)
    fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 25)]
    if has_lp:
        fr.lines.append((fin + [fin[0]], "place"))
        fr.texts.append((P(px + 12, py + 32), "LOWER POCKET", 13, 0))
    cw, ch, cx, cy = 150.0, 170.0, 70.0, sd - 60
    if has_cp or has_cf:
        # a small front: toward the centre front, then lower, then smaller (flap line included)
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["cx"], q["cy"]) for x in rounded_rect_bottom(q["cw"], q["ch"], 15)]
                          + ([P(q["cx"] - 5, q["cy"] - 18), P(q["cx"] + q["cw"] + 5, q["cy"] - 18)] if has_cf else []),
                          dict(cx=cx, cy=cy, cw=cw, ch=ch), [("cx", 40.0), ("cy", sd - 10), ("cw", 110.0), ("ch", 130.0)])
        cw, ch, cx, cy = q["cw"], q["ch"], q["cx"], q["cy"]
        G.check_min("work coat chest pocket inside the front (mm)", c, PLACE_MIN)
    cfin = [q + P(cx, cy) for q in rounded_rect_bottom(cw, ch, 15)]
    if has_cp:
        fr.lines.append((cfin + [cfin[0]], "place"))
        fr.texts.append((P(cx + 8, cy + 28), "CHEST POCKET", 11, 0))
    if has_cf:
        fr.lines.append(([P(cx - 5, cy - 18), P(cx + cw + 5, cy - 18)], "pocket"))
        fr.texts.append((P(cx + 8, cy - 26), "FLAP LINE", 10, 0))
    fr.info = ["storm flap + snaps: wearer's LEFT front"] * has_sf
    if snaps:
        snap_row(fr, b["fnd"] + 20, hem_y(0) - 90, n_snaps)
    ff, nf, inner = facings(G, T, b, hem_y, SA, NSA, HEM, fw=70.0, m=m, ext=ext)
    Lb, Lf = plen(b["back_neck"]), plen(b["front_neck"])
    if hood:
        neck = hood_piece(G, T, "HOOD", Lb + Lf, Lb, [("self", 2, "pair")], face_sa=35.0,
                          info=["CB seam; face edge: 35 mm = 10 turn + 25 casing"])
    else:
        neck = point_collar(G, T, Lb, Lb + Lf, height=90.0,
                            cuts=[("corduroy", 1, "fold"), ("self", 1, "fold"), ("interfacing", 1, "fold")],
                            info=["upper collar corduroy (interfaced), under collar self"])
    B = m["bicep"] + 120
    s = sleeve_base(b, B, 320.0, m["sleeve"] + 15 - g["sh_ext"], 20.0)
    sl = G.add(one_piece_sleeve(T, s, SA, SA, HEM, [("self", 2, "pair")]))
    with G.feature(has_sf):
        sf = storm_flap(G, T, hem_y(0) - b["fnd"] - 35, fw=65.0, snaps=6)
        G.check("work coat storm flap vs CF (ends 35 above the hem line)", sf.edge_len("zip edge"), fr.edge_len("cf") - 35, 1)
    with G.feature(has_cp):
        cp = G.add(patch_pocket(T, "CHEST POCKET", cw, ch, 15, 35, [("self", 2, "two")]))
    with G.feature(has_cf):
        cfp = pocket_flap(G, T, "CHEST POCKET FLAP", cw + 10, 65, 15, (P(25, 8), P(25, 55)), P((cw + 10) / 2 + 15, 32))
        G.check("work coat chest flap vs pocket width + 10", cfp.edge_len("top"), cw + 10, 1)
    with G.feature(has_lp):
        lp = G.add(patch_pocket(T, "LOWER POCKET", pw, ph, 25, 40, [("self", 2, "two")]))
    L = None
    if lined != "none":
        L = linings.faced(G, "work coat", bk, fr, ff, nf, sl if lined == "full" else None)
        G.fabrics["lining"] = ("blanket wool, flannel or quilted lining for the body%s" % (
            "; a smooth quilted or satin lining for the sleeves" if L.sl else ""), linings.WIDE)

    _common_checks(G, "work coat", bk, fr, ff, nf, s, b, m, g, 20.0)
    G.check("work coat %s neck vs neckline (CB to CF)" % ("hood" if hood else "collar"),
            neck.edge_len("neck"), bk.edge_len("neck") + fr.edge_len("neck") - ext, 2)

    zl = hem_y(0) - b["fnd"]
    zin = stock_zip(zl, [22, 24, 26, 28, 30, 32])
    G.finished = [("chest", b["Cf"]), *check_hips(G, "work coat", b, g), ("length, back neck to hem", hy - 20),
                  ("sleeve length from shoulder", s["SL"])]
    G.notions = ["%d snaps 15 mm, heavy, for the front" % n_snaps if snaps else "1 separating zip, %d in, heavy brass (needs %s)" % (zin, inch(zl)),
                 "; ".join(["6 heavy snaps (15 mm) for the storm flap"] * has_sf +
                           ["4 snaps or buttons for the pocket flaps"] * has_cf) or None,
                 "0.8 m fusible interfacing", "0.3 m corduroy for the collar" if not hood
                 else "2 eyelets + 1.2 m drawcord for the hood",
                 "topstitching thread (contrast if you like)"]
    G.notions = [n for n in G.notions if n]
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neck and collar, 40 mm hems. Topstitch every seam "
              "6 mm from the edge after pressing: it is what makes a work coat look like one.",
              "Duck is thick: a 100/16 jeans needle and a longer stitch (3 mm)."]
    if L:
        linings.prep(G)
    pocket_refs = " and ".join([cp.ref] * has_cp + [lp.ref] * has_lp)
    G.step("Interface, mark, pockets" if pocket_refs else "Interface and mark",
           ["Fuse interfacing to both %s%s %s%s%s%s." % (
               ff.ref, "," if (has_sf or has_cf) else " and", nf.ref, (", the %s" % sf.ref) if has_sf else "",
               " and one of each flap pair" if has_cf else "", "" if hood else "; the corduroy collar too"),
            pocket_refs and "Make the %s (fold the top facing, press allowances under) and edgestitch them on "
            "their placements on each %s; bar-tack the corners.%s" % (
                pocket_refs, fr.ref, (" Make the %s in pairs, stitch them on the "
                                      "FLAP LINE pointing up, trim, fold down, topstitch." % cfp.ref) if has_cf else "")],
           sew=[[(cp, "edge")], [(lp, "edge")], [(cfp, "edge")], [(cfp, "top")]], show=[fr])
    G.step("Shoulders",
           ["Sew %s to %s at the shoulders, 15 mm; press open, topstitch." % (fr.ref, bk.ref)] + linings.shoulder_lines(L, ff, nf) if L else
           ["Sew %s to %s at the shoulders, 15 mm; press open, topstitch. Sew %s to %s the same way." % (
               fr.ref, bk.ref, ff.ref, nf.ref)],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + (linings.shoulder_sew(L, ff, nf) if L else
                                                         [[(ff, "shoulder"), (nf, "shoulder")]]))
    if hood:
        G.step("Hood",
               ["Sew the %s CB seam, 10 mm; press open and topstitch. Press the face edge under 10 mm then "
                "25 mm and stitch the casing (the ends stay open for the cord until the coat is finished)." % neck.ref,
                "Baste the hood to the neckline right sides together: V at CB, E notches on the shoulder "
                "seams, N to N at the CF."],
               sew=[[(neck, "cb")], [(neck, "face")], [(neck, "neck"), (fr, "neck"), (bk, "neck")]])
    else:
        G.step("Collar",
               ["Sew the corduroy upper collar to the self under collar right sides together along the ends "
                "and outer edge, 10 mm; trim, turn, press, topstitch. Baste it to the neckline, under collar "
                "down: CB to CB, E notches on the shoulder seams, ends at the N notches."],
               sew=[[(neck, "end"), (neck, "outer")], [(neck, "neck"), (fr, "neck"), (bk, "neck")]])
    G.step("Face the fronts" if snaps else "Storm flap, zip, facings" if has_sf else "Zip and facings",
           [has_sf and "Fold %s on its centre line right sides together, sew the ends, turn, press, topstitch. Baste it "
            "to the wearer's LEFT front's CF edge, top 15 mm below the neck seam." % sf.ref,
            not snaps and "Baste the separated zip halves face down on the CF edges%s, bottom "
            "stop on the hem line." % (" (over the flap on the left)" if has_sf else ""),
            "%s unit on the coat right sides together: sew up one %s at 15 mm, round the neck at 10 mm "
            "(catching the %s), down the other %s. Trim, clip, turn, press, topstitch 6 mm." % (
                "Facing and lining" if L else "Facing", "front edge" if snaps else "CF", "hood" if hood else "collar", "front edge" if snaps else "CF")],
           sew=([] if snaps else [[(sf, "zip edge"), (fr, "cf")]]) + [
               [(fr, FE), (ff, FE)], [(fr, "neck"), (ff, "neck")], [(bk, "neck"), (nf, "neck")]])
    G.step("Sleeves and sides",
           ["Set each %s flat (D to the shoulder seam, B front, C back, ease 20 mm), 15 mm; press toward "
            "the body and topstitch it there, 6 mm from the seam." % sl.ref,
            "Sew from the sleeve hem through the underarm to the body hem in one seam, A notches matching. "
            "%s." % ("Press open" if L and L.sl else finish(m, "Unlined") + ", press")] + (linings.side_lines(L) if L else []),
           sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")], [(fr, "side"), (bk, "side")],
                [(sl, "underarm front"), (sl, "underarm back")]] + (linings.cap_sew(L) + linings.side_sew(L) if L else []))
    G.step("Hems, snaps, finish",
           (["Press the body hem up 40 mm on the HEM LINE and leave its raw edge as it is. Sleeves: press 40 mm up%s." % (
               " in the same way" if L.sl else ", turn the raw edge under 10 mm and stitch")] + linings.hem_lines(L, "coat") if L else
            ["Press the body and sleeve hems up 40 mm, turn the raw edge under 10 mm and stitch; tack the "
             "facings over the hem."]) +
           [_sentence(["set the 6 storm-flap snaps (sockets on the right front, studs on the flap)"] * has_sf +
                      ["set the pocket-flap snaps"] * has_cf + ["thread the hood cord"] * hood)],
           sew=linings.hem_sew(L, bk, fr, ff, sl) + ([] if L.sl else [[(sl, "hem")]]) if L else [[(fr, "hem"), (bk, "hem")], [(sl, "hem")]])
    if snaps:
        _snaps_step(G, fr, n_snaps)
    # 3D seam-graph hints (IMPROVEMENTS_3D.md, 3D-3)
    if has_sf:
        G.seam3d(sf, "zip edge", fr, "cf", mode="partial_end", keep="start", rev="a")
    if hood:
        G.seam3d(neck, "face", role="free")       # casing turned under, not a seam
    return G


# ================================================================== PAJAMAS

def _pull_on_draft(m, E, Hmf, Hmb, more, wider):
    """The seam lines of pull_on_pants() (drafting.fit_legs: more crotch length, a wider leg at the crotch)."""
    S = m["seat"]
    # seat ease under the fit style; an elastic waist must still pull over the hips, which
    # needs E >= 110 (finished waist S + E - 50 >= hip + 60)
    E = max(110.0, scaled_ease(m, E, extra_name="hip_ease"))
    R = m["rise"] + 30.0                        # crotch depth with sitting ease
    ycl = R
    yh = ycl - R / 4
    yhem = ycl + m["inseam"]
    Hf, Hb = (S + E) / 4 - 10, (S + E) / 4 + 10
    fs = extra(m, "seat_shape")                 # prominent (+) / flat (-) seat, as in trouser_draft
    room_f, room_b, room_up = crotch_room(S, more)
    ext_f, ext_b = S / 16 + 10 + room_f, S / 10 + 25 + 0.6 * fs + room_b
    xc, xcb = (Hf + ext_f) / 2, (Hb + ext_b) / 2
    ext_f, ext_b = ext_f + wider / 2, ext_b + wider / 2

    def inseam_curve(x_top, x_hem, y_end=None):
        """Crotch point to hem: the straight line bowed 8 mm outward 200 mm below the crotch."""
        y_end = yhem if y_end is None else y_end
        xm = x_top + (x_hem - x_top) * 200.0 / (y_end - ycl) + 8.0
        return catmull([P(x_top, ycl), P(xm, ycl + 200), P(x_hem, y_end)], 12)

    crotch = cubic(P(Hf, yh), P(Hf, yh + 0.6 * (ycl - yh)), P(Hf + 0.35 * ext_f, ycl), P(Hf + ext_f, ycl), 16)
    inseam = inseam_curve(Hf + ext_f, xc + Hmf / 2)
    cb_top = P(Hb - 25 - 0.6 * fs, -40 - fs - room_up)
    seat = [cb_top, P(Hb, yh)] + cubic(P(Hb, yh), P(Hb, yh + 0.6 * (ycl - yh)), P(Hb + 0.4 * ext_b, ycl),
                                       P(Hb + ext_b, ycl), 16)[1:]
    # TRUE the back to the front: its leg slants further out (bigger crotch extension), so
    # its side seam and inseam come out longer, more so the bigger the hips. Each back hem
    # corner slides along its own seam until that seam is exactly the front's length.
    side_len = plen([P(0, yh), P(xc - Hmf / 2, yhem)])
    side_hem_b = P(0, yh) + unit(P(xcb - Hmb / 2, yhem) - P(0, yh)) * side_len
    lo, hi = yhem - 150.0, yhem + 150.0
    for _ in range(50):
        mid = (lo + hi) / 2
        if plen(inseam_curve(Hb + ext_b, xcb + Hmb / 2, mid)) < plen(inseam):
            lo = mid
        else:
            hi = mid
    inseamb = inseam_curve(Hb + ext_b, xcb + Hmb / 2, (lo + hi) / 2)
    yt = ycl + THIGH_BELOW
    return dict(S=S, E=E, ycl=ycl, yh=yh, yhem=yhem, Hf=Hf, Hb=Hb, fs=fs, room_up=room_up, ext_f=ext_f, ext_b=ext_b, xc=xc, xcb=xcb, crotch=crotch,
                inseam=inseam, cb_top=cb_top, seat=seat, side_hem_b=side_hem_b, inseamb=inseamb, ythigh=yt,
                seam=yh + plen(crotch) + plen(seat),
                thigh=leg_width(([P(0, yh), P(xc - Hmf / 2, yhem)], inseam), ([P(0, yh), side_hem_b], inseamb), yt))


def pull_on_pants(G, T, m, SA, E=140.0, Hmf=250.0, Hmb=280.0, names=("PANTS FRONT", "PANTS BACK"), what="pants"):
    """Pull-on pants with a grown-on casing for 32 mm elastic + a drawstring (pajamas, and the
    women's pull-on pants). E = seat ease; Hmf / Hmb = front / back hem widths.
    Returns (front, back, dims)."""
    E0 = E                                      # seat ease as designed (before the fit style)
    D = fit_legs(m, lambda more, wider: _pull_on_draft(m, E0, Hmf, Hmb, more, wider), THIGH_EASE, 33.0)
    S, E, ycl, yh, yhem, Hf, Hb, fs, room_up, ext_f, ext_b, xc, xcb, crotch, inseam, cb_top, seat, side_hem_b, inseamb = (D[k] for k in (
        "S", "E", "ycl", "yh", "yhem", "Hf", "Hb", "fs", "room_up", "ext_f", "ext_b", "xc", "xcb", "crotch", "inseam", "cb_top", "seat",
        "side_hem_b", "inseamb"))
    cas, turn = 38.0, 10.0                      # 32 mm elastic casing + turn-under
    top = cas + turn
    G.ease_ref["seat"] = dict(y=yh, ease=E0)
    PHEM = 30.0
    o = Outline(P(0, -top))
    o.to(P(0, yh), SA, "side")
    o.to(P(xc - Hmf / 2, yhem), SA, "side")
    o.to(P(xc + Hmf / 2, yhem), PHEM, "hem")
    o.path(list(reversed(inseam)), SA, "inseam")
    o.path(list(reversed(crotch)), SA, "crotch")
    o.to(P(Hf, -top), SA, "cf")
    pf = G.add(Piece.build(T, names[0], o, 0, [("self", 2, "pair")], close_edge="waist",
                           info=["top %.0f mm folds to the inside: casing for 32 mm elastic" % top]))
    pf.lines.append(([P(0, 0), P(Hf, 0)], "fold"))
    pf.texts.append((P(20, -6), "FOLD LINE = finished top", 11, 0))
    pf.lines.append(([P(0, cas), P(Hf, cas)], "ref"))
    pf.texts.append((P(20, cas + 16), "CASING STITCH LINE", 10, 0))
    pf.holes.append((P(Hf - 25, cas / 2 - 7), P(Hf - 25, cas / 2 + 7)))
    pf.texts.append((P(Hf - 95, cas / 2 + 5), "DRAWSTRING HOLE", 9, 0))
    for y, t in ((yh, "SEAT"), (ycl, "CROTCH")):
        pf.lines.append(([P(0, y), P(Hf + (ext_f if y >= ycl else 0), y)], "ref"))
        pf.texts.append((P(xc - 110, y - 7), t, 11, 0))
    pf.notch(P(0, yh), "S")
    pf.notch(point_at(inseam, 200.0), "J")
    pf.grain = (P(xc, ycl + 300), P(xc, yhem - 200))
    pf.label_at = P(xc - 20, ycl + 420)
    o = Outline(P(0, -top))
    o.to(P(0, yh), SA, "side")
    o.to(side_hem_b, SA, "side")
    o.to(inseamb[-1], PHEM, "hem")
    o.path(list(reversed(inseamb)), SA, "inseam")
    o.path(list(reversed(seat)), SA, "seat seam")
    o.to(cb_top + P(0, -top), SA, "seat seam")
    pb = G.add(Piece.build(T, names[1], o, 0, [("self", 2, "pair")], close_edge="waist",
                           info=["CB rises %.0f mm; casing follows the slope" % (40 + fs + room_up)]))
    pb.lines.append(([P(0, 0), cb_top], "fold"))
    pb.texts.append((P(20, -6), "FOLD LINE = finished top", 11, 0))
    pb.lines.append(([P(0, cas), cb_top + P(0, cas)], "ref"))
    pb.texts.append((P(20, cas + 16), "CASING STITCH LINE", 10, 0))
    for y, t in ((yh, "SEAT"), (ycl, "CROTCH")):
        pb.lines.append(([P(0, y), P(Hb + (ext_b if y >= ycl else 0), y)], "ref"))
        pb.texts.append((P(xcb - 120, y - 7), t, 11, 0))
    pb.notch(P(0, yh), "S")
    pb.notch(point_at(inseamb, 200.0), "J")
    pb.grain = (P(xcb, ycl + 300), P(xcb, yhem - 200))
    pb.label_at = P(xcb - 20, ycl + 420)
    # 3D seam-graph hint: the front centre seam is the straight CF edge above the crotch curve
    G.seam3d(pf, "cf", mode="self_seam")

    return pf, pb, dict(S=S, E=E, Hf=Hf, Hb=Hb, Hmf=Hmf, Hmb=Hmb, PHEM=PHEM, legs=check_legs(G, what, D, m, THIGH_EASE))


def make_pajamas(m):
    g = block(m, "pajama_top")
    b = body_block(m, g)
    G = Garment("pajamas", "Pajama set", "Y",
                {"self": ("cotton flannel, lawn, seersucker or soft poplin", 1120),
                 "interfacing": ("light fusible interfacing (collar)", 1120)},
                "")
    opt = design.opts(m, "pajamas")
    nbut, has_cp, kind = opt["buttons"], opt["chest_pocket"], opt["sleeves"]
    lined, legs = opt["lining"], opt["pants_lining"]
    G.blurb = ("Classic pajamas: camp-collar button-front top with %s%s sleeves, and "
               "pull-on pants with an elastic + drawstring casing%s." % (
                   "a chest pocket and " if has_cp else "", SLEEVE_WORDS[kind],
                   "" if lined == legs == "none" else "; lined: %s" % " and ".join(w for w in (
                       {"body": "the top's body", "full": "the top"}.get(lined),
                       {"knee": "the pants to below the knee", "full": "the pants"}.get(legs)) if w)))
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 25.0
    hy, wy, sd, xb, xf = b["hy"], b["wy"], b["sd"], b["xb"], b["xf"]
    fd = max(15.0, b["front_drop"])
    # ---- TOP
    bk, sxb = basic_back(G, T, b, SA, NSA, HEM, flare=10.0)
    ext, fw = 15.0, 60.0
    sxf = b["side_x"](xf, hy) + 10.0
    hem_y = lambda x: hy + fd * (1 - (x + ext + fw) / (sxf + ext + fw))
    # the facing is grown on: the front turned over at its edge, with the neckline and 40 mm of the shoulder, so that it
    # meets the back neck facing there (less on the largest bodies, where the front would no longer lie on folded cloth)
    over = lambda p: P(-2 * ext - p[0], p[1])
    down = unit(b["front_arm"][0] - b["hps"])
    fsh = max(20.0, 40.0 - max(0.0, sxf - over(b["hps"] + down * 40)[0] + 35.0 - FOLDED) / abs(down[0]))
    s40f = over(b["hps"] + down * fsh)
    low = P(-ext - fw, min(b["fnd"] + 170.0, sd + 40.0))
    o = Outline(b["hps"])
    o.path(b["front_neck"], NSA, "neck")
    o.to(P(-ext, b["fnd"]), NSA, "neck")
    o.path([over(p) for p in reversed(b["front_neck"])], NSA, "facing neck")
    o.to(s40f, SA, "facing shoulder")
    o.path(cubic(s40f, s40f + P(3, 60), low + P(0, -70), low), 10, "facing edge")
    o.to(P(-ext - fw, hem_y(-ext - fw)), 10, "facing edge")
    o.to(P(sxf, hy), HEM, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    fr = G.add(Piece.build(T, "TOP FRONT", o, SA, [("self", 2, "pair")], close_edge="shoulder"))
    fr.over = -ext                                        # (edges.py: the facing's neckline goes as the front's, turned over here)
    fr.notch(P(b["side_x"](xf, wy) + 10.0 * (wy - sd) / (hy - sd), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.notch(P(-ext, b["fnd"]), "N")
    fr.lines.append(([P(-ext, b["fnd"] + 4), P(-ext, hem_y(-ext) - 4)], "fold"))
    fr.texts.append((P(-ext + 11, b["fnd"] + 300), "FRONT EDGE: FOLD FACING TO INSIDE", 10, -90))
    fr.lines.append(([P(0, b["fnd"] + 4), P(0, hem_y(0) - 4)], "cf"))
    fr.texts.append((P(6, b["fnd"] + 420), "CF", 11, -90))
    for y in np.linspace(b["fnd"] + 70, hem_y(0) - 140, nbut):
        fr.buttons.append((P(0, y), 7))
        fr.holes.append((P(0, y - 3), P(0, y + 15)))
    pw, ph, px, py = 130.0, 150.0, 80.0, sd - 60
    if has_cp:
        q, c = fit_inside(fr.seam, lambda q: [x + P(q["px"], q["py"]) for x in rounded_rect_bottom(q["pw"], q["ph"], 15)],
                          dict(px=px, py=py, pw=pw, ph=ph), [("px", 40.0), ("py", sd - 20), ("pw", 100.0), ("ph", 120.0)])
        pw, ph, px, py = q["pw"], q["ph"], q["px"], q["py"]
        G.check_min("pajama chest pocket inside the front (mm)", c, PLACE_MIN)
    pk_fin = [q + P(px, py) for q in rounded_rect_bottom(pw, ph, 15)]
    if has_cp:
        fr.lines.append((pk_fin + [pk_fin[0]], "place"))
        fr.texts.append((P(px + 8, py + 26), "CHEST POCKET", 11, 0))
        fr.texts.append((P(px + 8, py + 46), "LEFT FRONT ONLY", 11, 0))
    fr.grain = (P(xf * 0.7, 160), P(xf * 0.7, wy + 80))
    fr.label_at = P(xf * 0.5, wy - 40)
    fr.info = ["buttonholes: wearer's LEFT front", "buttons on CF: RIGHT front"]
    bk.name = "TOP BACK"
    s40 = b["hps_b"] + unit(b["sp"] - b["hps_b"]) * fsh
    inner_b = cubic(s40, s40 + P(-5, 45), P(30, 85), P(0, 85))
    o = Outline(b["nape"])
    o.path(list(reversed(b["back_neck"])), NSA, "neck")
    o.to(s40, SA, "shoulder")
    o.path(inner_b, 0, "inner")
    nf = G.add(Piece.build(T, "BACK NECK FACING", o, 0, [("self", 1, "fold")], close_edge="cb",
                           fold=[(P(0, 85), b["nape"])], info=["inner edge: %s" % finish(m, "facing")]))
    nf.grain = (P(25, 35), P(25, 75))
    nf.label_at = P(70, 50)
    Lb, Lf = plen(b["back_neck"]), plen(b["front_neck"])
    col = point_collar(G, T, Lb, Lb + Lf + ext, height=78.0,
                       info=["camp collar: ends at the FRONT EDGE fold line; one interfaced"])
    B = m["bicep"] + 110
    sl, s, send = sleeve_with_end(G, T, b, m, kind, m["sleeve"] + 10 - g["sh_ext"],
                                  {"short": B - 30, "three_quarter": B - 70, "long": 300.0}, 240.0, B, 10.0, SA, HEM,
                                  [("self", 2, "pair")], elbow=kind.startswith("long"))
    with G.feature(has_cp):
        cp = G.add(patch_pocket(T, "CHEST POCKET", pw, ph, 15, 30, [("self", 1, "single")], info=["left front"]))

    # ---- PANTS (pull-on)
    pf, pb, d = pull_on_pants(G, T, m, SA, what="pj pants")
    S, E, Hf, Hb, Hmf, Hmb = d["S"], d["E"], d["Hf"], d["Hb"], d["Hmf"], d["Hmb"]
    L = linings.turned(G, "pj top", bk, fr, nf, sl if lined == "full" else None, -ext) if lined != "none" else None
    PL = linings.pull_on(G, "pj pants", pf, pb, m, legs) if legs != "none" else None
    if L or PL:
        G.fabrics["lining"] = ("cotton batiste or voile, thin flannel, or silk habotai", linings.WIDE)

    G.check("pj top shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("pj top side seam back vs front", bk.edge_len("side"), fr.edge_len("side"), 3)
    G.check("pj top sleeve cap vs armhole + 10", s["cap_len"], b["ah"] + 10, 2)
    G.check("pj top collar vs neckline CB to front edge", col.edge_len("neck"), Lb + Lf + ext, 1.5)
    G.check("pj top facing shoulders", nf.edge_len("shoulder"), fsh, 1)
    G.check("pj top front facing shoulder vs back neck facing's", fr.edge_len("facing shoulder"), nf.edge_len("shoulder"), 1)
    G.check("pj top facing neck vs front neck", fr.edge_len("facing neck"), fr.edge_len("neck"), 1)
    G.check_min("pj top waist ease", 2 * (b["side_x"](xb, wy) + b["side_x"](xf, wy)) - m["waist_body"], g["waist_ease"] - 1)
    G.check("pj pants side seam front vs back", pf.edge_len("side"), pb.edge_len("side"), 4)
    G.check("pj pants inseam front vs back", pf.edge_len("inseam"), pb.edge_len("inseam"), 4)
    G.check_min("pj pants waist (pull-on) vs seat + 60", 2 * (Hf + Hb - 25), S + 60)

    G.finished = [("top chest", b["Cf"]), *[("top " + l_, v) for l_, v in check_hips(G, "pj top", b, g)], ("top length, back neck to hem", hy - 20),
                  ("pants waist, relaxed (before elastic)", 2 * (Hf + Hb - 25)), ("pants seat", S + E), *[("pants " + l_, v) for l_, v in d["legs"]],
                  ("pants inseam", m["inseam"]), ("pants hem width", Hmf + Hmb)]
    G.notions = ["%d buttons 15 mm" % nbut, "%s of 32 mm knit elastic (%s)" % elastic_words(m, "pant_waist", 20, inch), "1.6 m cotton drawstring",
        "0.3 m light fusible interfacing (collar)", "polyester thread"]
    if send and send["kind"] == "long_cuff":
        G.notions[-1:-1] = ["2 buttons 11 mm for the cuffs (+ 0.2 m fusible interfacing)"]
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neck and collar, 25 mm top hem, 30 mm pants hems; the "
              "pants' top edge has no allowance: the extension IS the casing.",
              (not L or not PL) and "French seams or flat-felled seams suit %s (no lining, worn against the skin)." % (
                  "pajamas" if not L and not PL else "the pants" if L else "the top")]
    G.prep = [t for t in G.prep if t]
    if L or PL:
        linings.prep(G)
    G.step("Top: pocket, shoulders, collar" if has_cp else "Top: shoulders, collar",
           [has_cp and "Make %s (fold the top facing in, press the allowances under) and edgestitch it on the LEFT "
            "front's placement." % cp.ref,
            "Sew %s to %s at the shoulders, 15 mm; press open.%s" % (
                fr.ref, bk.ref, "" if L else " Sew the short shoulder ends of %s to those of the two front facings (they are grown on: the "
                "strip beyond the FRONT EDGE fold line), right sides together, 15 mm; press open." % nf.ref),
            L and "Lining: sew the top edge of %s to the lower edge of %s, right sides together, 15 mm. Sew the facing seam of each %s to the "
            "free edge of a front's facing (it is grown on: the strip beyond the FRONT EDGE fold line), right sides together, 10 mm, from "
            "the shoulder down to the lining's HEM LINE. Clip the curves and press toward the lining. Then sew the shoulders of that unit, "
            "facing and lining in one seam, 15 mm; press open." % (L.bk.ref, nf.ref, L.fr.ref),
            "Interface one %s. Sew the pair along the ends and outer edge, trim, turn, press, topstitch. "
            "Baste the collar to the neckline, under collar down: CB to CB, E notches on the shoulder seams, "
            "ends exactly on the FRONT EDGE fold lines (N)." % col.ref],
           sew=[[(cp, "edge")], [(fr, "shoulder"), (bk, "shoulder")], [(fr, "facing shoulder"), (nf, "shoulder")]] +
               ([[(L.bk, "facing seam"), (nf, "inner")], [(L.fr, "facing seam"), (fr, "facing edge")],
                 [(L.fr, "shoulder"), (L.bk, "shoulder")]] if L else []) +
               [[(col, "end"), (col, "outer")], [(col, "neck"), (fr, "neck"), (bk, "neck")]])
    G.step("Top: facings over the collar",
           ["Fold each front facing back on the FRONT EDGE line over the collar, right sides together, "
            "with %s continuing across the back neck. Sew round the neck at 10 mm through facing, collar "
            "and top; clip, turn the facings to the inside, press. %s" % (
                nf.ref, "Turn the facing edge under 10 mm and "
                "edgestitch it down from the hem to the shoulder; stitch in the ditch of the shoulder seams." if not L else
                "The lining goes in with them, wrong sides together. Catch the shoulder seams to each other with a few stitches.")],
           sew=[[(fr, "facing neck"), (fr, "neck")], [(bk, "neck"), (nf, "neck")]] + ([] if L else [[(fr, "facing edge")]]))
    sleeve_end_steps(G, send, "before")
    set_in = "Set each %s flat (D to the shoulder seam, B front, C back), 15 mm.%s Sew from the %s through the underarm to the hem in one " \
             "seam, A notches matching%s." % (sl.ref, linings.armhole_end(L), "sleeve end" if send else "cuff", "" if not L else
                                              "; the lining stays out of both seams. Press open" + ("" if L.sl else "; %s the sleeves' edges" % finish(m, "seam")))
    seams = [[(sl, "cap"), (fr, "armhole"), (bk, "armhole")], [(fr, "side"), (bk, "side")], [(sl, "underarm front"), (sl, "underarm back")]]
    if L:
        G.step("Top: sleeves and sides", [set_in], sew=seams)
        linings.lining_step(G, L, bk, fr, send, title="Top: lining")
        sleeve_end_steps(G, send, "after")
    closed = send or (L and L.sl)
    G.step("Top: hem and buttons" if L else "Top: sleeves, sides, hem, buttons",
           [not L and set_in,
            "Press the hem %sup 25 mm, turn under 10 mm, stitch.%s Work the buttonholes with %s. Vertical buttonholes on the CF of the "
            "wearer's LEFT front; buttons on the RIGHT front." % (
                "" if closed else "and cuffs ", " Below the lining turn the facing's edge under and fell it down." if L else "", finish(m, "buttonhole")),
            L and linings.free_hem_line("top", 20)],
           sew=([] if L else seams) + [[(fr, "hem"), (bk, "hem")]] + ([] if closed else [[(sl, "hem")]]) +
               ([[(L.fr, "hem"), (L.bk, "hem")]] if L else []))
    if not L:
        sleeve_end_steps(G, send, "after")
    G.step("Pants: seams",
           ["Work the two DRAWSTRING HOLES (vertical buttonholes) on the fronts where marked, through a "
            "small patch of interfacing.",
            "Sew the two %s together along the CF crotch seam and the two %s along the seat seam, 15 mm; "
            "stitch each twice. Sew the inseams (J notches) and the side seams (S notches at the hip) "
            "as one long seam each, front to back." % (pf.ref, pb.ref)],
           sew=[[(pf, "crotch")], [(pb, "seat seam")], [(pf, "inseam"), (pb, "inseam")], [(pf, "side"), (pb, "side")]])
    if PL:
        linings.pull_on_step(G, PL, pf, pb, "Pants: lining")
    G.step("Pants: casing and hems",
           ["Press the top edge under 10 mm, then fold the casing to the inside on the FOLD LINE and "
            "stitch close to the inner fold%s, leaving 50 mm open at a side seam. Thread the elastic, "
            "overlap its ends 20 mm and zigzag them together; close the opening. Thread the drawstring "
            "through the holes beside the elastic." % (", catching the top of the lining" if PL else ""),
            "Press the hems up 30 mm, turn under 10 mm, stitch."],
           sew=[[(pf, "waist"), (pb, "waist")], [(pf, "hem"), (pb, "hem")]])
    return G


garments.BUILDERS.update({
    "winter_coat": make_winter_coat,
    "summer_jacket": make_summer_jacket,
    "work_coat": lambda m: make_work_coat(m, hood=False),
    "work_coat_hood": lambda m: make_work_coat(m, hood=True),
    "shorts": lambda m: garments.make_pants(m, inseam=230.0, key="shorts", title="Shorts", prefix="K"),
    "pajamas": make_pajamas,
})
