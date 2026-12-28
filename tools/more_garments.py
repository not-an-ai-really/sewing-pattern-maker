#!/usr/bin/env python3
"""
more_garments.py — garments made mostly of parts drafted elsewhere (IMPROVEMENTS.md, 27).

    sweatshirt   the T-shirt's body block with more ease, set-in sleeves with rib bands
                 (garments.sleeve_with_end), the shared knit neckband (garments.knit_neckband)
                 in rib, a rib hem band
    hoodie       the same with a lined two-piece hood (coats.hood_piece, the work coat's) and
                 a kangaroo pocket

Every part keeps its own steps and seam checks; the builders here only place them. They
register themselves in garments.BUILDERS like coats.py and womens.py.
"""
import numpy as np

from drafting import (check_hips, P, plen, Outline, Piece, Garment, GARMENT_BLOCK, body_block, armhole_notch, block,
                      SLEEVE_WORDS)
import design
import garments
from garments import rect_piece, sleeve_with_end, sleeve_end_steps, knit_neckband, neckband_steps, finish
import coats
import linings

GARMENT_BLOCK.update({
    # a roomy knit top that ends in a rib band at the hip (cb_len: the body, without the band)
    "sweatshirt": dict(ease=160, waist_ease=110, sd_extra=30, neck_extra=14, fnd_extra=25, sh_ext=20,
                       sh_drop=50, cb_len=690, hip_min=20),
})

RIB = ("cotton/elastane rib knit (1x1 or 2x2), about the weight of the body fabric", 1120)      # (a 56 cm tube is that, folded)
RIB_STRETCH = 80.0          # % a rib stretches: its bands are sized for it
HEM_BAND = 65.0             # finished height of the hem band (mm)
HEM_BAND_RATIO = 0.85       # hem band / the body's hem: it pulls the hem in a little


def make_sweatshirt(m, hood=False):
    key = "hoodie" if hood else "sweatshirt"
    g = dict(block(m, "sweatshirt"), neckline=design.opts(m, key).get("neck"))
    b = body_block(m, g)
    G = Garment(key, "Hoodie" if hood else "Sweatshirt", "X" if hood else "R",
                {"self": ("sweatshirt fleece, French terry or a heavy jersey", 1500), "rib": RIB}, "")
    opt = design.opts(m, key)
    kind, stretch, pocket, lined = opt["sleeves"], opt["stretch"], opt["pocket"], opt["lining"]
    G.stretch = stretch                     # page 1 of the PDF prints a gauge for it
    G.fabrics["self"] = ("sweatshirt fleece, French terry or a heavy jersey that stretches about %d%% across "
                         "(100 mm to %d mm)" % (stretch, 100 + stretch), G.fabrics["self"][1])
    G.blurb = ("%s in knit fleece: front and back on the fold, %s set-in sleeves%s, %s, a rib hem band%s%s." % (
        "Pullover hoodie" if hood else garments.NECK_WORDS[opt["neck"]] + " sweatshirt", SLEEVE_WORDS[kind],
        " with rib bands" if kind == "long_band" else "",
        "a lined two-piece hood" if hood else "a rib neckband", ", a kangaroo pocket" if pocket else "",
        {"none": "", "body": "; the body lined", "full": "; body and sleeves lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 10.0, 10.0, 25.0
    hy, wy, sd, xb, xf = b["hy"], b["wy"], b["sd"], b["xb"], b["xf"]
    fd = max(10.0, b["front_drop"])                   # belly: extra front length at CF

    # ---- BACK and FRONT: the T-shirt's, straight to a band seam (no turned hem)
    o = Outline(b["nape"])
    o.to(P(0, hy), 0, "cb")
    sxb = b["side_x"](xb, hy)
    o.to(P(sxb, hy), SA, "hem")
    o.to(b["ub"], SA, "side")
    o.path(list(reversed(b["back_arm"])), SA, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 1, "fold")], fold=[(b["nape"], P(0, hy))]))
    bk.notch(P(xb + (sxb - xb) * (wy - sd) / (hy - sd), wy), "A")
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    bk.texts.append((P(30, hy - 8), "BAND SEAM", 12, 0))
    bk.grain = (P(150, 120), P(150, hy - 60))
    bk.label_at = P(xb * 0.55, sd + 60)

    sxf = b["side_x"](xf, hy)
    hem_y = lambda x: hy + fd * (1 - x / sxf)
    o = Outline(P(0, b["fnd"]))
    o.to(P(0, hem_y(0)), 0, "cf")
    o.to(P(sxf, hy), SA, "hem")
    o.to(b["uf"], SA, "side")
    o.path(list(reversed(b["front_arm"])), SA, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 1, "fold")], fold=[(P(0, b["fnd"]), P(0, hem_y(0)))]))
    fr.notch(P(xf + (sxf - xf) * (wy - sd) / (hy - sd), wy), "A")
    fr.notch(armhole_notch(b, "front"), "B")
    fr.texts.append((P(30, hem_y(30) - 8), "BAND SEAM", 12, 0))
    fr.grain = (P(150, b["fnd"] + 100), P(150, hy - 60))
    fr.label_at = P(xf * 0.55, sd + 60)

    # ---- sleeves: shared, banded in rib by default
    B = m["bicep"] + 90
    sl, s, send = sleeve_with_end(G, T, b, m, kind, m.get("sleeve", 620.0) + 15 - g["sh_ext"],
                                  {"short": B - 30, "three_quarter": B - 55, "long": m.get("wrist", 170.0) + 70},
                                  250.0, B, 0.0, SA, HEM, [("self", 2, "pair")], elbow=False,
                                  knit=RIB_STRETCH / 100.0)
    if send and send.get("band") is not None:
        send["band"].cuts = [("rib", 2, "two")]

    # ---- the neck: a rib neckband, or the hood
    Lb, Lf = plen(b["back_neck"]), plen(b["front_neck"])
    NLh = Lb + Lf
    nb = hd = None
    if hood:
        hd = coats.hood_piece(G, T, "HOOD", NLh, Lb, [("self", 4, "pair")], face_sa=10.0, H=340.0, lean=45.0,
                              info=["2 for the outside, 2 for the lining"])
        G.check("hoodie hood neck vs neckline (CB to CF)", hd.edge_len("neck"), bk.edge_len("neck") + fr.edge_len("neck"), 2)
    else:
        nb, _, nbr, Lh = knit_neckband(G, T, b, fr, bk, RIB_STRETCH, fabric="rib")
        G.check("sweatshirt neckband = %.0f%% of neckline (rib)" % (100 * nbr), 2 * Lh, nbr * 2 * NLh, 1)

    # ---- kangaroo pocket: on the fold at CF, its bottom caught in the band seam
    kp = None
    if pocket:
        c = min(0.62 * sxf, 175.0)                 # half width at the bottom
        a = c - 45.0                               # half width at the top
        h0 = min(220.0, 0.36 * (hem_y(0) - b["fnd"]))
        y0, ys = hem_y(0) - h0, hem_y(c) - 60.0
        bottom = [P(x, hem_y(x)) for x in np.linspace(c, 0, 8)]
        o = Outline(P(0, hem_y(0)))
        o.to(P(0, y0), 0, "cf")
        o.to(P(a, y0), 10, "top")
        o.to(P(c, ys), 20, "opening")
        o.to(P(c, hem_y(c)), 10, "side")
        o.path(bottom[1:], 10, "bottom")
        kp = G.add(Piece.build(T, "KANGAROO POCKET", o, 10, [("self", 1, "fold")], close_edge="bottom",
                               fold=[(P(0, hem_y(0)), P(0, y0))],
                               info=["openings: 20 mm, turned under twice"]))
        kp.grain = (P(a * 0.45, y0 + 20), P(a * 0.45, hem_y(0) - 20))
        kp.label_at = P(a * 0.5, y0 + h0 * 0.45)
        place = [P(0, y0), P(a, y0), P(c, ys), P(c, hem_y(c))] + bottom[1:]
        fr.lines.append((place, "place"))
        fr.texts.append((P(14, y0 + 26), "KANGAROO POCKET", 11, 0))
        for e_ in ("opening", "top", "side", "bottom"):
            G.seam3d(kp, e_, place=fr)

    # ---- the hem band: two halves in rib, seams at the sides, stretch along the band
    hem_c = 2 * (sxb + sxf)
    Lband = HEM_BAND_RATIO * hem_c / 2
    hb = G.add(rect_piece(T, "HEM BAND", Lband, 2 * HEM_BAND, [("rib", 2, "two")], sa=10.0,
                          edges=("long edge", "side", "long edge", "side"), fold_line=HEM_BAND, vertical=False,
                          info=["fold lengthwise; stretch runs along the band", "front and back alike"]))
    hb.label_rot = 0
    garments.stretches_along(hb)
    hb.notch(P(Lband / 2, 0), "Z")
    hb.notch(P(Lband / 2, 2 * HEM_BAND), "Z")
    G.seam3d(hb, "long edge", mode="closed")
    G.seam3d(fr, "hem", mode="closed")
    G.seam3d(bk, "hem", mode="closed")
    if hd is not None:
        G.seam3d(hd, "face", mode="slot_copies")
    L = None
    if lined != "none":
        L = linings.doubled(G, key, bk, fr, sl if lined == "full" else None, False, not send)
        G.fabrics["lining"] = ("a thin jersey that stretches at least %d%% across" % stretch, 1500)

    G.check("%s shoulder back vs front" % key, bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("%s side seam back vs front" % key, bk.edge_len("side"), fr.edge_len("side"), 2)
    G.check("%s sleeve cap vs armhole (knit, no ease)" % key, s["cap_len"], b["ah"], 2)
    G.check("%s hem band = %.0f%% of the hem" % (key, 100 * HEM_BAND_RATIO), 2 * Lband, HEM_BAND_RATIO * hem_c, 1)
    G.check_min("%s waist ease (finished - body waist)" % key,
                2 * (b["side_x"](xb, wy) + b["side_x"](xf, wy)) - m["waist_body"], g["waist_ease"] - 1)

    G.finished = [("chest", b["Cf"]), *check_hips(G, key, b, g), ("length, back neck to hem", hy - 20 - b["back_low"]),
                  ("length incl. hem band", hy - 20 - b["back_low"] + HEM_BAND),
                  ("sleeve length from shoulder", send["length"] if send else s["SL"]),
                  ("hem band (relaxed)", 2 * Lband)]
    G.notions = ["ballpoint or stretch machine needle (80/12 or 90/14)",
                 "%.0f mm of stay tape for the shoulders" % (2 * bk.edge_len("shoulder") + 40),
                 "polyester thread" + ("" if (m.get("_machine") or {}).get("serger") else
                                       " (the seams are zigzagged and trimmed)")]
    G.prep = ["Pre-wash and dry the fleece and the rib the way you will launder the %s." % key,
              "Use %s for every seam so the seams stretch with the fabric. Cut the rib with its "
              "stretch along the bands." % finish(m, "stretch")]
    if L:
        linings.knit_prep(G, key, stretch)

    if kp is not None:
        G.step("Kangaroo pocket",
               ["Turn the two OPENING edges of %s under 10 mm twice and topstitch. Press the top edge under 10 mm."
                % kp.ref,
                "Pin the pocket on the KANGAROO POCKET placement of %s, its fold on the CF. Topstitch the top edge "
                "and the two short sides below the openings; baste the bottom edge to the front at 6 mm (the "
                "band seam catches it)." % fr.ref],
               sew=[[(kp, "opening")], [(kp, "top")], [(kp, "side")], [(kp, "bottom"), (fr, "hem")]], show=[fr])
    inner = L is not None and L.sl is not None              # a lining with sleeves is a garment of its own, put in before the neck is closed
    if L and not inner:
        linings.doubled_step(G, L, bk, fr, sl, False)
    G.step("Sew the shoulders",
           ["Place %s on %s right sides together and sew both shoulders at 10 mm with the stay tape "
            "caught in the seam. Press the allowances toward the back." % (fr.ref, bk.ref),
            inner and "Lining: sew %s to %s the same way, without the tape." % (L.fr.ref, L.bk.ref)],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + ([[(L.fr, "shoulder"), (L.bk, "shoulder")]] if inner else []))

    def neck_steps():
        if not hood:
            return neckband_steps(G, nb, fr, bk, garment="sweatshirt")
        G.step("Make the hood",
               ["Sew the CB seam of the outer hood pair (two %s pieces) right sides together at 10 mm, V notches "
                "at the neck; then the lining pair the same way. Press the seams open." % hd.ref,
                "Put the lining in the hood, right sides together, CB seams matching. Sew the face edges at 10 mm, "
                "turn the lining inside, press and topstitch 10 mm from the face edge. Baste the neck edges "
                "together at 6 mm."],
               sew=[[(hd, "cb")], [(hd, "face")]])
        G.step("Hood on",
               ["Pin the hood to the neckline right sides together: CB seam to CB, E notches on the shoulder "
                "seams, the hood's front corners (N) meeting at the CF. Sew at 10 mm through all layers, %s, "
                "press toward the body; a strip of tape over the back neck seam from shoulder to shoulder makes "
                "it neat." % finish(m, "seam")],
               sew=[[(hd, "neck"), (fr, "neck"), (bk, "neck")]])

    if not inner:
        neck_steps()
    G.step("Set in the sleeves (flat)",
           ["Pin %s to the armhole right sides together: notch D to the shoulder seam, single notch B to "
            "the front, double notch C to the back." % sl.ref,
            "Sew at 10 mm with the body on top; press toward the body.",
            inner and "Lining: set each %s into its armholes the same way." % L.sl.ref],
           sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")]] + (linings.cap_sew(L) if inner else []))
    G.step("Side seams and underarms in one",
           ["Right sides together, sew from the sleeve %s through the underarm to the band seam at 10 mm, "
            "matching the armhole seams and the A notches." % ("end" if send else "hem"),
            inner and "Lining: the same."],
           sew=[[(fr, "side"), (bk, "side")], [(sl, "underarm front"), (sl, "underarm back")]] + (linings.side_sew(L) if inner else []))
    if inner:
        linings.inner_step(G, L, bk, fr, sl, key, bool(send))
        neck_steps()
    sleeve_end_steps(G, send, "after")
    if not send:
        G.step("Sleeve hems",
               ["Press 25 mm up on the sleeves along the HEM LINE%s and stitch 20 mm from the fold with %s."
                % (", over the edge of the lining," if inner else "", finish(m, "hem"))],
               sew=[[(sl, "hem")]])
    G.step("Hem band",
           ["Sew the two %s pieces right sides together at the SIDE ends, 10 mm, into a ring; press the seams "
            "open. Fold it in half lengthwise, wrong sides together." % hb.ref,
            "Pin the band to the right side of the body's hem, raw edges together: its seams on the side "
            "seams, the Z notches on the CF and CB%s. The band is shorter: stretch it to fit as you sew at "
            "10 mm. Press the allowance toward the body." % (" (the pocket's bottom edge in the seam)"
                                                              if kp is not None else "")],
           sew=[[(hb, "side")], [(hb, "long edge"), (fr, "hem"), (bk, "hem")]])
    return G


# ================================================================== WOMEN'S SHIRT

GARMENT_BLOCK.update({
    # the blouse's darted block with a neckline that takes a collar stand (high and close)
    "womens_shirt": dict(ease=110, waist_ease=100, hip_ease=90, sd_extra=-10, neck_extra=1, fnd_extra=1,
                         sh_ext=5, sh_drop=50, cb_len=0),
})


def button_front(fr, ext, fw, NSA, HEM):
    """Take a front cut on the fold at CF (x = 0) off the fold: a button extension `ext` mm past
    the CF and a grown-on facing `fw` mm wide beyond it (as the shirt's), cut as a pair.
    Returns the x of the front edge fold."""
    i = fr.edges.index("cf")
    top, bot = np.asarray(fr.seam[i], float), np.asarray(fr.seam[(i + 1) % len(fr.seam)], float)
    if top[1] > bot[1]:
        top, bot = bot, top
    xe, xfa = -ext, -ext - fw
    fr.seam[i + 1:i + 1] = [P(xe, top[1]), P(xfa, top[1]), P(xfa, bot[1]), P(xe, bot[1])]
    fr.edges[i:i + 1] = ["neck", "facing top", "facing edge", "hem", "hem"]
    fr.sa[i:i + 1] = [NSA, NSA, 10.0, HEM, HEM]
    fr.fold = []
    fr.cuts = [("self", 2, "pair")]
    fr.refresh()
    fr.lines.append(([P(xe, top[1] + 4), P(xe, bot[1] - 4)], "fold"))
    fr.texts.append((P(xe + 11, top[1] + 300), "FRONT EDGE: FOLD BAND TO INSIDE", 10, -90))
    fr.lines.append(([P(0, top[1] + 4), P(0, bot[1] - 4)], "cf"))
    fr.lines.append(([P(xfa, bot[1]), P(0, bot[1])], "fold"))
    fr.notch(P(0, top[1]), "N")
    return xe


def make_womens_shirt(m):
    import womens
    from fit import extra
    w = womens.womens_measurements(m)
    bare = design.opts(m, "womens_shirt")["sleeves"] == "none"
    g = block(w, "womens_shirt") if not bare else garments.without_sleeves(block(w, "womens_shirt"), "womens_shirt")
    G = Garment("womens_shirt", "Button-up shirt (women's)", "C",
                {"self": ("cotton shirting, poplin, chambray, linen or rayon", 1120),
                 "interfacing": ("light fusible interfacing (stand, collar, cuffs, front bands)", 1120)}, "")
    opt = design.opts(m, "womens_shirt")
    kind, has_collar, lined = opt["sleeves"], opt["collar"] == "classic", opt["lining"]
    G.blurb = ("Button-up shirt on the darted block: bust darts, gently shaped sides, a grown-on button "
               "band, %s, and %s sleeves%s%s." % ("a collar on a stand" if has_collar else "a band collar",
                                                  SLEEVE_WORDS[kind], "" if kind in ("long_cuff", "none", "puff", "bishop") else " (hemmed)",
                                                  {"none": "", "body": "; the body lined", "full": "; body and sleeves lined"}[lined]))
    T = G.title.upper()
    SA, NSA, HEM = 15.0, 10.0, 10.0
    tmp = body_block(w, g)
    hem_y = tmp["wy"] + w["waist_hip"] + extra(w, "top_length")
    bk, fr, b, d = womens.bodice(G, T, w, g, hem_y, 8.0, SA, NSA, HEM, back_cb="fold", arm_sa=garments.ARM_SA if bare else None)
    ext, fw = 15.0, 45.0
    button_front(fr, ext, fw, NSA, HEM)
    cf_hem = max(p[1] for p in fr.seam if abs(p[0]) < 0.01)
    # buttons on the CF, one at the bust point so the front does not gape there
    top_b, bot_b = b["fnd"] + 70.0, cf_hem - 120.0
    apy = w["apex_depth"]
    want = opt["buttons"]
    if top_b + 40 < apy < bot_b - 40:                 # evenly above it and below it
        n1, n2 = max(1, int(round((apy - top_b) / 85.0))), max(1, int(round((bot_b - apy) / 85.0)))
        if want:
            want = design.button_count(want, 0)
            n1 = min(want - 2, max(1, int(round((want - 1) * (apy - top_b) / (bot_b - top_b)))))
            n2 = want - 1 - n1
        ys = list(np.linspace(top_b, apy, n1 + 1)) + list(np.linspace(apy, bot_b, n2 + 1))[1:]
    else:
        ys = list(np.linspace(top_b, bot_b, design.button_count(want, int(round((bot_b - top_b) / 85.0)) + 1)))
    n = len(ys)
    for y in ys:
        fr.buttons.append((P(0, y), 5.5))
        fr.holes.append((P(0, y - 3), P(0, y + 13)))
    fr.info = list(fr.info) + ["buttonholes (vertical, on CF): wearer's RIGHT front", "buttons on CF: LEFT front"]

    st, co, Ltop, NLh, Lb = garments.shirt_collar(G, T, b, NSA, ext, has_collar)
    B = w["bicep"] + 70
    sl, s, send = (None, None, None) if bare else sleeve_with_end(
                                  G, T, b, w, kind, w["sleeve"] + 20 - g["sh_ext"], {"short": B - 25, "three_quarter": B - 65, "long": max(w["wrist"] + 80, 230.0)},
                                  220.0, B, 20.0, SA, 25.0, [("self", 2, "pair")], elbow=False)
    L = None
    if lined != "none":
        L = linings.shirt(G, "women's shirt", bk, fr, sl if lined == "full" else None, -ext)
        G.fabrics["lining"] = ("cotton batiste or voile, or a thin cupro", linings.WIDE)

    G.check("women's shirt shoulder back vs front", bk.edge_len("shoulder"), fr.edge_len("shoulder"), 1)
    G.check("women's shirt side seam back vs front (dart closed)", bk.edge_len("side"), fr.edge_len("side"), 3)
    G.check("women's shirt dart legs equal", plen([d["U"], d["tip"]]), plen([d["L"], d["tip"]]), 3)
    if not bare:
        G.check("women's shirt sleeve cap vs armhole + 20", s["cap_len"], b["ah"] + 20, 2)
    G.check("women's shirt stand vs neckline (CB to the front edge)", st.edge_len("neck"),
            bk.edge_len("neck") + fr.edge_len("neck"), 2)
    if has_collar:
        G.check("women's shirt collar neck edge vs stand top (CB->CF)", co.edge_len("neck"), Ltop, 1.5)
    G.check("women's shirt collar size - neck = ~20 mm ease", 2 * NLh - w["neck"], 20, 12)
    G.finished = [("bust", b["Cf"]), ("waist", 2 * (d["xwb"] + d["xwf"])), ("hip", 2 * (d["xhb"] + d["xhf"])),
                  ("collar size (button to buttonhole)", 2 * NLh), ("length, back neck to hem", hem_y - 20),
                  ("armhole", b["ah"]) if bare else ("sleeve length", send["length"] if send else s["SL"])]
    G.notions = ["%d shirt buttons 11 mm (front %d + stand 1%s + 2 spare)" % (
        n + 3 + (2 if send and send["kind"] == "long_cuff" else 0), n,
        " + cuffs 2" if send and send["kind"] == "long_cuff" else ""),
        "0.6 m light fusible interfacing", "polyester thread"]
    if bare:
        G.notions[-1:-1] = [garments.armhole_tape(b)]
    G.prep = ["Seam allowances: 15 mm seams, 10 mm neckline, collar and %s, 10 mm narrow hem." % ("armholes" if bare else "cuffs"),
              ("Finish the side and shoulder edges with %s as you go." if bare else "Finish the side, shoulder and armhole edges with %s as you go (or flat-fell).") % finish(m, "seam") if not L else
              "Mark the lining's pieces on the wrong side: they look much like the shirt's.",
              "Mark the dart legs and the tip, the bust point and the buttonholes."]
    if L:
        linings.prep(G)
    outer = " and ".join(["ONE collar"] * has_collar + ["ONE collar stand"] +
                         ["TWO cuffs"] * bool(send and send["kind"] == "long_cuff"))
    G.step("Interface and mark",
           ["Fuse interfacing to %s (the outer pieces), and a 30 mm strip on the wrong side of each front's "
            "band, between the FRONT EDGE fold and the CF." % outer,
            "Mark the darts and the buttonholes."],
           sew=[], show=[fr, st])
    G.step("Bust darts",
           ["On each %s fold the dart right sides together so its legs lie on top of each other. Sew from the "
            "side edge to the tip, finishing exactly at the tip; tie the threads. Press the darts down." % fr.ref,
            L and linings.dart_line(L)],
           sew=[[(fr, "dart mouth")]] + ([[(L.fr, "dart mouth")]] if L else []))
    G.step("Button bands",
           linings.band_lines(L, fr) if L else
           ["On each front, press the band to the inside along the FRONT EDGE fold line, turn the facing edge "
            "under 10 mm, and edgestitch it down from neck to hem. Edgestitch the folded front edge too."],
           sew=[[(fr, "facing edge")]] + linings.band_sew(G, L, fr))
    G.step("Shoulders",
           ["Sew %s to %s at the shoulders, 15 mm; press toward the back and finish the edges." % (fr.ref, bk.ref)] if not L else
           ["Sew %s to %s at the shoulders, 15 mm, the lining out of the way; press open." % (fr.ref, bk.ref),
            "Lining: sew %s to %s at the shoulders the same way. Baste it to the back neck at 8 mm, wrong sides together, the shoulder seams "
            "on each other." % (L.fr.ref, L.bk.ref)],
           sew=[[(fr, "shoulder"), (bk, "shoulder")]] + ([[(L.fr, "shoulder"), (L.bk, "shoulder")], [(L.bk, "neck"), (bk, "neck")]] if L else []))
    garments.shirt_collar_steps(G, st, co, has_collar, fr, bk)
    sleeve_end_steps(G, send, "before")
    if not bare:
        G.step("Set in the sleeves",
           [garments.cap_line(send, "Run two rows of long stitches over the sleeve cap between the B and C notches. Pin %s into the "
            "armhole right sides together: D to the shoulder seam, B to the front, C to the back. Ease the cap "
            "in without tucks and sew at 15 mm%s" % (
                sl.ref, "; finish and press toward the sleeve." if not L else ", the lining out of the way.")) + (linings.armhole_end(L) if L else "")],
           sew=[[(sl, "cap"), (fr, "armhole"), (bk, "armhole")]])
    G.step("Side seams",
           ["Sew from the %s down to the hem in one seam, A notches matching, "
            "the darts pressed down; %s." % ("armhole" if bare else "sleeve %s through the underarm" % ("end" if send else "hem"),
                                             "finish" if not L else "the lining stays out of it. Press open" + (
                "" if L.sl or bare else ", and %s the sleeve's edges" % finish(m, "seam")))],
           sew=[[(fr, "side"), (bk, "side")]] + ([] if bare else [[(sl, "underarm front"), (sl, "underarm back")]]))
    if L:
        linings.lining_step(G, L, bk, fr, send, bare=bare)
    if bare:
        garments.armhole_tape_step(G, fr, bk, L)
    sleeve_end_steps(G, send, "after")
    closed = bare or send or (L and L.sl)
    G.step("Hem",
           ["Turn the hem up 5 mm and again 5 mm and stitch, folding the button band ends neatly at the front.",
            (not closed) and "Sleeves: press 25 mm up, turn the raw edge under 10 mm and stitch.",
            L and linings.band_hem_line("shirt", 20)],
           sew=[[(fr, "hem"), (bk, "hem")]] + ([] if closed else [[(sl, "hem")]]) + ([[(L.fr, "hem"), (L.bk, "hem")]] if L else []))
    G.step("Buttons and buttonholes",
           ["Work the buttonholes with %s." % finish(m, "buttonhole"),
            "Vertical buttonholes on the CF of the wearer's RIGHT front where marked (one at the bust point), "
            "plus one horizontal hole on the right end of the stand%s." % (
                " and one on each cuff" if send and send["kind"] == "long_cuff" else ""),
            "Sew the buttons to the LEFT front's CF, the stand%s, opposite the holes. Press." % (
                " and the cuffs" if send and send["kind"] == "long_cuff" else "")],
           show=[fr, st])
    return G


garments.BUILDERS.update({
    "sweatshirt": lambda m: make_sweatshirt(m, hood=False),
    "hoodie": lambda m: make_sweatshirt(m, hood=True),
    "womens_shirt": make_womens_shirt,
})
import womens  # noqa: E402  the women's shirt is on the bust-darted block: the women's fields apply
if "womens_shirt" not in womens.WOMENS:
    womens.WOMENS.append("womens_shirt")
