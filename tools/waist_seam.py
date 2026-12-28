#!/usr/bin/env python3
"""
waist_seam.py - a dress with a seam at the waist: a fitted bodice (bust darts, and a waist dart in front and back) and a skirt, gathered or
flared, sewn to it.

The bodice is the darted block of womens.py, cut off at the waist. What bust and waist differ is taken in at the side seam and in the darts,
so it follows the body where a shift dress hangs past it. The skirt goes on in the same drawing: a point 100 mm below the waist seam is drawn
100 mm below it, so lengths, the sketch and the 3D view can go from one piece to the other.
"""
import math

import numpy as np

from drafting import P, Outline, Piece, armhole_notch, body_block, cubic, plen, split_at_y, unit
from fit import scaled_ease

SKIRTS = {"waist_gathered": "gathered", "waist_flared": "flared"}         # (design.PARTS["skirt"]: the skirt sewn on there)
EASE = 45.0           # mm: the room at the waist (a zip closes it, it has to go over nothing)
SIDE = 45.0           # mm at most taken in at one side seam edge
DART = 45.0           # mm at most in one waist dart (the width of its mouth)
LEAST = 10.0          # mm: a narrower dart is not worth sewing, the side seam takes it
FULL = 1.7            # a gathered skirt: so much wider than the waist seam it is sewn to
WIDEST = 690.0        # mm: a quarter of the skirt is no wider, to be cut from folded cloth
FLARE = 0.62          # rad: how far a quarter of the flared skirt opens (36 degrees: about two fifths of a circle all round)


def take_in(wide, want):
    """How a quarter of the bodice gets from `wide` at the armhole to `want` at the waist: (its width there, the dart's). What the seam and one
    dart cannot take stays as room."""
    off = wide - want
    if off <= 0:
        return want, 0.0
    dart = min(DART, 0.55 * off)
    dart = 0.0 if dart < LEAST else dart
    side = min(SIDE, off - dart)
    dart = min(DART, off - side) if dart else 0.0
    return wide - side, dart


def _dart(pc, line, x, width, tip):
    """A waist dart drawn on a bodice piece, its middle at x on the waist line `line`; its legs are equal. Returns its two ends there."""
    q = np.asarray(line, float)
    q = q[np.argsort(q[:, 0])]
    on = lambda v: P(v, float(np.interp(v, q[:, 0], q[:, 1])))
    lo, hi = on(x - width / 2), on(x + width / 2)
    for _ in range(30):                                       # the tip goes sideways until both legs are as long
        d = float(np.hypot(*(lo - tip)) - np.hypot(*(hi - tip)))
        if abs(d) < 0.02:
            break
        tip = tip + P(-d * float(np.hypot(*(lo - tip))) / max(width, 1.0), 0)
    pc.lines.append(([lo, tip, hi], "dart"))
    pc.notch(lo)
    pc.notch(hi)
    return lo, hi


def bodice(G, T, w, g, SA, NSA, arm_sa=None):
    """BACK (a pair) and FRONT (on the fold) down to the waist seam. Returns (back, front, b, d); d has the widths and the darts."""
    from womens import dart_intake, side_line
    arm_sa = SA if arm_sa is None else arm_sa
    b = body_block(w, g)
    sd, wy, xb, xf = b["sd"], b["wy"], b["xb"], b["xf"]
    W = w["waist_body"] + scaled_ease(w, EASE, floor=30.0, extra_name="waist_more")
    xwb, db = take_in(xb, W / 4 - 10)
    xwf, df = take_in(xf, W / 4 + 10)
    side = lambda xu, xw: split_at_y(side_line(xu, sd, xw, wy, xw + 5.0, wy + 60.0, wy + 120.0), wy)[0]
    sb, sf = side(xb, xwb), side(xf, xwf)

    # ---- back
    o = Outline(b["nape"])
    o.to(P(0, wy), SA, "cb")
    o.to(P(xwb, wy), SA, "waist")
    o.path(list(reversed(sb)), SA, "side")
    o.path(list(reversed(b["back_arm"])), arm_sa, "armhole")
    o.to(b["hps_b"], SA, "shoulder")
    o.path(b["back_neck"], NSA, "neck")
    bk = G.add(Piece.build(T, "BACK", o, NSA, [("self", 2, "pair")]))
    bk.notch(armhole_notch(b, "back"), "C", double=True)
    if db:
        _dart(bk, [P(0, wy), P(xwb, wy)], 0.47 * xwb, db, P(0.47 * xwb, sd + 25.0))
        bk.texts.append((P(0.47 * xwb + 10, (sd + wy) / 2), "WAIST DART", 11, 90))
    bk.grain = (P(xb * 0.2, sd - 20), P(xb * 0.2, wy - 30))
    bk.label_at = P(xb * 0.55, sd - 40)

    # ---- front: the bust dart as in womens.bodice, everything below it lower by what it takes in
    gdart = dart_intake(w)
    apx, apy = w["apex_span"] / 2, w["apex_depth"]
    ymid = max(sd + 40 + gdart / 2, apy)
    ymid = min(ymid, wy - 45.0 - gdart / 2)                   # (a short bodice: the dart stays clear of the waist)
    tx = min(apx + 30, xf - 60)
    rise = min(max(0.0, ymid - apy), 2.0 * (xf - tx) / gdart)
    tip = P(tx, ymid - rise)
    upper, lower = split_at_y(sf, ymid - gdart / 2)
    lower = [p + P(0, gdart) for p in lower]
    U, L = upper[-1], lower[0]
    fd = max(0.0, b["front_drop"] * 0.5)
    low = wy + gdart + fd
    end = lower[-1]
    waist = cubic(P(0, low), P(0.4 * end[0], low), end + P(-0.35 * end[0], 0), end, 24)
    o = Outline(P(0, b["fnd"]))
    o.to(P(0, low), 0, "cf")
    o.path(waist, SA, "waist")
    o.path(list(reversed(lower)), SA, "side")
    o.to(U, SA, "dart mouth")
    o.path(list(reversed(upper)), SA, "side")
    o.path(list(reversed(b["front_arm"])), arm_sa, "armhole")
    o.to(b["hps"], SA, "shoulder")
    o.path(b["front_neck"], NSA, "neck")
    fr = G.add(Piece.build(T, "FRONT", o, NSA, [("self", 1, "fold")], fold=[(P(0, b["fnd"]), P(0, low))]))
    fr.lines.append(([U, tip, L], "dart"))
    fr.texts.append((tip + P(-115, -12), "BUST DART", 11, 0))
    fr.notch(U, None)
    fr.notch(L, None)
    fr.notch(armhole_notch(b, "front"), "B")
    fr.buttons.append((P(apx, apy), 5))
    fr.texts.append((P(apx - 30, apy - 14), "BUST POINT", 9, 0))
    if df:
        # below the bust point, and clear of the bust dart's tip
        top = max(apy + 25.0, tip[1] + 18.0)
        x = min(apx, xwf - df / 2 - 35.0)
        _dart(fr, waist, x, df, P(x, min(top, low - 70.0)))
        fr.texts.append((P(x + 10, (top + low) / 2 + 20), "WAIST DART", 11, 90))
    fr.grain = (P(xf * 0.14, b["fnd"] + 50), P(xf * 0.14, low - 30))
    fr.label_at = P(xf * 0.55, sd - 10)
    fr.info = ["bust dart %.0f mm%s: fold the legs together, sew to the tip" % (gdart, ", waist dart %.0f mm" % df if df else "")]
    d = dict(sd=sd, wy=wy, W=2 * (xwb - db + plen(waist) - df), xwb=xwb, xwf=xwf, db=db, df=df, gdart=gdart, U=U, L=L, tip=tip, low=low,
             qb=xwb - db, qf=plen(waist) - df)
    return bk, fr, b, d


def skirt(G, T, w, g, d, length, kind, SA, HEM, back):
    """SKIRT BACK (a pair, the zip goes on into it) or SKIRT FRONT (on the fold), `length` mm from the waist seam to the hem."""
    q = d["qb"] if back else d["qf"]
    y0 = d["wy"] if back else d["low"]
    hip = (w["seat"] + max(60.0, g["hip_ease"])) / 4 + (-10.0 if back else 10.0)
    if kind == "gathered":
        wide = min(max(FULL * q, hip), WIDEST - 30.0)
        out = min(20.0, WIDEST - wide)
        top = [P(0, y0), P(wide, y0)]
        u = unit(P(out, length))
        end = top[-1] + u * length
        hem = cubic(end, end + P(-u[1], u[0]) * 0.35 * wide, P(0.5 * wide, y0 + length), P(0, y0 + length), 24)
        turn = 0.0
    else:
        # a part of a ring: the waist seam is its inner edge, the hem runs beside it, `length` further out
        turn = max(FLARE, (hip - q) / max(60.0, min(w["waist_hip"], length)))
        for _ in range(60):
            if (q / turn + length) * math.sin(min(turn, math.pi / 2)) <= WIDEST:
                break
            turn *= 0.97
        r = q / turn
        ring = lambda rad: [P(rad * math.sin(a), y0 - r + rad * math.cos(a)) for a in np.linspace(0.0, turn, 33)]
        top, hem = ring(r), ring(r + length)[::-1]
    o = Outline(top[0])
    o.path(top, SA, "waist")
    o.to(hem[0], SA, "side")
    o.path(hem, HEM, "hem")
    name = "SKIRT BACK" if back else "SKIRT FRONT"
    if back:
        pc = G.add(Piece.build(T, name, o, SA, [("self", 2, "pair")], close_edge="cb"))
    else:
        pc = G.add(Piece.build(T, name, o, 0.0, [("self", 1, "fold")], close_edge="cf", fold=[(P(0, y0 + length), P(0, y0))]))
    pc.lines.append((hem, "fold"))
    pc.texts.append((P(30, y0 + length - 8), "HEM LINE", 12, 0))
    x = top[-1][0]
    pc.grain = (P(x * 0.35, y0 + 60), P(x * 0.35, y0 + length - 60))
    pc.label_at = P(x * 0.55, y0 + length * 0.45)
    if kind == "gathered":
        pc.info = [_gather_info(plen(top), q)]
    pc.ring = (y0 - q / turn, q / turn, turn) if turn else None      # (its middle, the waist seam's radius, how far round: drape.py)
    return pc


def seams(G, d, bk, fr, sb, sf, kind):
    """The checks and the 3D hints of the waist seam."""
    for a, s, q, n in ((bk, sb, d["qb"], "back"), (fr, sf, d["qf"], "front")):
        G.seam3d(a, "waist", s, "waist", mode="stretch")
        if kind == "gathered":
            G.check_min("dress %s: skirt gathered into the waist seam (at least 1.3)" % n, s.edge_len("waist") / q, 1.3)
        else:
            G.check("dress %s: skirt vs the bodice's waist, dart closed" % n, s.edge_len("waist"), q, 1.0)
    G.check("dress skirt side seam back vs front", sb.edge_len("side"), sf.edge_len("side"), 1.0)
    for pc, name in ((bk, "back"), (fr, "front")):
        for pts, st in pc.lines:
            if st == "dart":
                a, tip, b = (np.asarray(p, float) for p in pts)
                G.check("dress %s dart legs equal" % name, float(np.hypot(*(a - tip))), float(np.hypot(*(b - tip))), 3)


def hip_round(w, sb, sf, d):
    """The skirt's width round the hips."""
    from drafting import hline_inside
    down = w["waist_hip"]
    at = lambda pc, y: sum(b - a for a, b in hline_inside([tuple(p) for p in pc.seam], y, 0.0, 1e5))
    return 2 * (at(sb, d["wy"] + down) + at(sf, d["low"] + down))


def _gather_info(top, q):
    return "gather its top edge, %.0f mm, to %.0f mm" % (top, q)


def follow(G):
    """After a pull: a flared skirt, and its lining, is fanned a little wider or narrower round the middle of its ring, until its top edge is as long as the
    bodice's waist with the darts closed; the note on a gathered one gets the lengths there are now. -> info lines."""
    from finished import Pieces
    T, out = Pieces(G, False), []
    for name, body in [(s + x, b + x) for x in ("", " LINING") for s, b in (("SKIRT FRONT", "FRONT"), ("SKIRT BACK", "BACK"))]:
        pc, on = T.get(name), T.get(body)
        if pc is None or on is None:
            continue
        want, was = T.long(on, "waist") - T.darts(on, "waist"), T.long(pc, "waist")
        if not pc.ring:
            pc.info = [_gather_info(was, want) if s.startswith("gather its top") else s for s in pc.info]
            continue
        mid, r, turn = pc.ring
        if abs(want - was) >= 0.3 and 0.4 < want / was < 1.8:
            if not hasattr(pc, "seam0"):
                pc.seam0 = [np.array(q) for q in pc.seam]
            for _ in range(4):
                k = 1 + (want - T.long(pc, "waist")) / was

                def fan(p, k=k):
                    x, y = float(p[0]), float(p[1]) - mid
                    a, far = k * math.atan2(x, y), math.hypot(x, y)
                    return P(far * math.sin(a), mid + far * math.cos(a))
                pc.transform(fan)
                turn *= k
            pc.refitted = True
            out.append("%s waist re-drafted to %.0f mm (was %.0f) to fit %s" % (pc.ref, T.long(pc, "waist"), was, on.ref))
        pc.ring = (mid, T.centre(pc, "waist") - mid, turn)
    return out


def steps(G, bk, fr, sb, sf, d, kind, L=None):
    """The steps that put skirt and bodice together flat, before the zip and the side seams: from there on it is sewn as the dress without a seam.
    L: its lining (linings.dressed), put together the same way."""
    waists = [r for pc, r, k in ((fr, fr.ref, d["df"]), (bk, bk.ref, d["db"])) if k]
    if waists:
        G.step("Waist darts",
               ["On %s sew the waist darts from the waist edge to the tip, tie the threads there, and press them toward the middle." % " and ".join(waists),
                "Lining: the same darts, pressed toward the sides: the two then do not lie on each other." if L else None])
    how = ("Run two rows of long stitches along the top edge of %s and each %s, 8 and 12 mm from it. Pin %s to %s and each %s to its %s, right sides together, "
           "the middles and the sides matching. Pull up the stitches until the skirt fits, spread the gathers evenly, and sew at 15 mm with the "
           "gathers on top." if kind == "gathered" else
           "Stay-stitch the top edge of %s and each %s at 12 mm: it is cut on a curve and stretches. Pin %s to %s and each %s to its %s, right sides together, the "
           "middles and the sides matching; clip the skirt's allowance where it does not lie flat, and sew at 15 mm.")
    G.step("Waist seams",
           [how % (sf.ref, sb.ref, sf.ref, fr.ref, sb.ref, bk.ref),
            "%s and press them up, toward the bodice." % ("Trim the allowances to 10 mm" if L else "Finish the allowances together"),
            "Lining: sew %s to %s and each %s to its %s the same way, but press the allowances down, toward its skirt." % (
                L.sf.ref, L.fr.ref, L.sb.ref, L.bk.ref) if L else None],
           sew=[[(fr, "waist"), (sf, "waist")], [(bk, "waist"), (sb, "waist")]]
           + ([[(L.fr, "waist"), (L.sf, "waist")], [(L.bk, "waist"), (L.sb, "waist")]] if L else []))


if __name__ == "__main__":
    print(__doc__)
