#!/usr/bin/env python3
"""
drafting.py — geometry + pattern-piece model shared by every garment in garments.py.

Coordinates are mm, y DOWN (top of the body = 0). A piece is a closed SEAM line built
edge by edge; every edge carries its own seam allowance (SA) and a NAME ("side",
"shoulder", "armhole", ...). The cut line is the seam line offset outward by each edge's
SA. Edge names are what the sewing instructions refer to ("sew V2 FRONT side to V1 BACK
side"), what the step diagrams highlight, and what the "STEP n -> sew to ..." labels on
the printed pattern are attached to.

Cutting is structured, not free text: each piece has a list of (fabric, count, how)
entries, how in
    pair    mirror pairs: on folded fabric one placement gives a left + a right
    two     symmetric piece, cut in twos on folded fabric
    fold    "place on fold": the fold edge (SA 0) goes on the fabric fold
    single  single layer, print side up (asymmetric piece used once)
    bias    single layer at 45 deg to the grain
so the cutting layouts and the cut tables are generated from the same data.
"""
import contextlib
import math
import re

import numpy as np

import fit

MM_PER_IN = 25.4


# ------------------------------------------------------------------ geometry helpers

def P(x, y):
    return np.array([float(x), float(y)])


def unit(v):
    v = np.asarray(v, float)
    return v / np.hypot(v[0], v[1])


def finish(m, kind="seam"):
    """One phrase naming how to finish a seam with the machine this person has
    (IMPROVEMENTS.md 28; "machine" in the person's file, filled in by fit.prepare).

    kind: "seam" / "Seam" (a woven seam allowance), "stretch" / "Stretch" (a knit seam),
    "unlined" / "Unlined" (inside a garment with no lining), "hem" (a knit hem),
    "buttonhole", "facing" (a facing's free inner edge)."""
    mc = (m or {}).get("_machine") or {}
    serger, cover = bool(mc.get("serger")), bool(mc.get("coverstitch"))
    if kind == "seam":
        return "overlock" if serger else "zigzag and trim"
    if kind == "Seam":
        return "Overlock" if serger else "Zigzag and trim"
    if kind == "stretch":
        return "a serger" if serger else "a narrow zigzag (0.5 x 2.5 mm)"
    if kind == "Stretch":
        return "Overlock" if serger else "Zigzag"
    if kind == "unlined":
        return "overlock" if serger else "flat-fell"
    if kind == "Unlined":
        return "Overlock" if serger else "Flat-fell"
    if kind == "hem":
        return "a coverstitch" if cover else "a twin needle or a long narrow zigzag"
    if kind == "buttonhole":
        return "the one-step buttonhole foot" if mc.get("buttonhole") == "one-step" else \
            "the four-step buttonhole (1-2-3-4, then 1-2 to secure)"
    if kind == "facing":
        return "overlock" if serger else "zigzag"
    return "overlock" if serger else "zigzag"


def cubic(p0, p1, p2, p3, n=24):
    p0, p1, p2, p3 = map(np.asarray, (p0, p1, p2, p3))
    t = np.linspace(0.0, 1.0, n + 1)[:, None]
    u = 1 - t
    pts = u**3 * p0 + 3 * u**2 * t * p1 + 3 * u * t**2 * p2 + t**3 * p3
    return [np.array(q) for q in pts]


CROTCH_LEAST, CROTCH_MOST = -300.0, 700.0            # crotch_room's `more`: beyond these the curve is no trouser's
CROTCH_FAR = 100.0           # mm: a measured crotch length is followed this far from the usual one (three standard deviations), no further
THIGH_EASE = 40.0            # the least a trouser leg is wider than the thigh, just below the crotch; jeans THIGH_EASE_JEANS
THIGH_EASE_JEANS = 25.0
THIGH_BELOW = 40.0           # mm below the crotch line: where the leg is measured for it


def leg_width(front, back, y):
    """The width of a leg all round at the height y: [(side seam, inseam)] of the front and of the back (point lists, y down)."""
    return sum(x_at_y(inner, y) - x_at_y(side, y, last=False) for side, inner in (front, back))


def fit_legs(m, draft, least, room):
    """Trousers drafted to a measured crotch length and thigh: draft(more, out) -> dict with "seam" (the crotch seam from waist to waist) and
    "thigh" (leg_width there); more: crotch_room's, out: how much wider the leg is at the crotch, shared by its four edges. `least`:
    the smallest thigh ease; `room`: how much longer than the body's crotch length the seam is drafted (at a seat of 1020 mm, where the
    plain draft is right; the waistband counts against it). Without the two measurements it is draft(0, 0), exactly."""
    D = draft(0.0, 0.0)
    longer, thigh = (m.get("_fit") or {}).get("crotch_more"), m.get("thigh")
    if longer is None and not thigh:
        return D
    want, k, w = fit.crotch_usual(m) + max(-CROTCH_FAR, min(CROTCH_FAR, longer or 0.0)) + room, 0.0, 0.0
    for _ in range(60):
        off = want - D["seam"] if longer is not None else 0.0
        short = thigh + least - D["thigh"] if thigh else 0.0
        done = abs(off) < 0.05 or k == CROTCH_LEAST and off < 0 or k == CROTCH_MOST and off > 0
        if done and (abs(short) < 0.05 or w == 0.0 and short <= 0):
            break
        k = max(CROTCH_LEAST, min(CROTCH_MOST, k + off / 0.32))
        w = max(0.0, w + short)
        D = draft(k, w)
    if longer is not None:
        D.update(want_seam=want, body_seam=D["seam"] - room, at_limit=k in (CROTCH_LEAST, CROTCH_MOST))
    return D


def check_legs(G, name, D, m, least):
    """The checks for a measured crotch length and thigh, the finished measurements for them, and what the sketch needs to show the thigh."""
    own = []
    if D.get("want_seam") is not None:
        if not D["at_limit"]:                    # (at the limit it is as near as trousers go: the finished list says how long a body it fits)
            G.check("%s crotch seam vs the measured crotch length" % name, D["seam"], D["want_seam"], 2.0)
        own = [("crotch length it is cut for", D["body_seam"])]
    if m.get("thigh"):
        G.check_min("%s thigh ease (finished - body)" % name, D["thigh"] - m["thigh"], least - 1)
        G.ease_ref["thigh"] = dict(y=D["ythigh"], ease=max(20.0, D["thigh"] - m["thigh"]))
    G.leg_y = D["ythigh"]
    return [("thigh", D["thigh"])] + own


def crotch_room(seat, more=0.0):
    """(front crotch point, back crotch point, back waist): how much further out and higher than the plain rule trousers are
    drafted for this seat, mm. A body gets deeper with its seat faster than seat / 16 and seat / 10 do: from waist to waist
    through the crotch people need about 40 mm (men) or 31 mm (women) more for every 100 mm of seat, beside the height
    of their waist (ANSUR II, 4082 men and 1986 women), the plain rule gives 11. At 1020 mm it is right as it is, and
    smaller seats keep it: there it errs on the long side, which does not bind. With this trousers come out a little under
    the average; people of one seat differ by 34 mm either way. more: as if the seat were this much larger (fit_legs: somebody's
    own crotch length)."""
    e = max(0.0, min(250.0, seat - 1020.0)) + more
    return 0.05 * e, 0.07 * e, 0.12 * max(-250.0, e)            # (the back's centre stays a little higher than its side)


def catmull(pts, n=14):
    """Catmull-Rom spline THROUGH the given points (endpoints included)."""
    pts = [np.asarray(p, float) for p in pts]
    Q = [pts[0]] + pts + [pts[-1]]
    out = [pts[0]]
    for i in range(1, len(Q) - 2):
        p0, p1, p2, p3 = Q[i - 1], Q[i], Q[i + 1], Q[i + 2]
        for t in np.linspace(0, 1, n + 1)[1:]:
            out.append(0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t ** 3))
    return out


def plen(pts):
    """Length of a polyline. (Added up in order, so it is the same number to the last bit as adding the
    pieces one by one, which every draft was made with.)"""
    if len(pts) < 2:
        return 0.0
    a = np.asarray(pts, float)
    d = a[1:] - a[:-1]
    return float(np.cumsum(np.hypot(d[:, 0], d[:, 1]))[-1])


def point_at(pts, d):
    """Point at arc distance d along a polyline (clamped)."""
    if len(pts) > 1:
        p = np.asarray(pts, float)
        v = p[1:] - p[:-1]
        L = np.hypot(v[:, 0], v[:, 1])
        far = np.cumsum(L)
        i = np.flatnonzero((far >= d) & (L > 0))
        if len(i):
            i = int(i[0])
            return p[i] + v[i] * (d - (float(far[i - 1]) if i else 0.0)) / float(L[i])
    return np.asarray(pts[-1])


def x_at_y(pts, y, last=True):
    """x where a polyline crosses height y (last or first crossing)."""
    hits = []
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if (a[1] - y) * (b[1] - y) <= 0 and a[1] != b[1]:
            t = (y - a[1]) / (b[1] - a[1])
            hits.append(a[0] + t * (b[0] - a[0]))
    if not hits:
        raise ValueError("no crossing at y=%.1f" % y)
    return hits[-1] if last else hits[0]


def split_at_y(pts, y):
    """Split a polyline that runs downward-ish at its LAST crossing of y -> (upper, lower)."""
    idx = None
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        if (a[1] - y) * (b[1] - y) <= 0 and a[1] != b[1]:
            idx = i
    a, b = pts[idx], pts[idx + 1]
    t = (y - a[1]) / (b[1] - a[1])
    m = a + t * (b - a)
    return list(pts[:idx + 1]) + [m], [m] + list(pts[idx + 1:])


def rot(p, c, ang):
    c_, s_ = math.cos(ang), math.sin(ang)
    d = np.asarray(p) - c
    return c + np.array([c_ * d[0] - s_ * d[1], s_ * d[0] + c_ * d[1]])


def signed_area(pts):
    a = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        a += x1 * y2 - x2 * y1
    return a / 2


def _isect(p, u, q, v):
    cr = u[0] * v[1] - u[1] * v[0]
    if abs(cr) < 1e-9:
        return None
    t = ((q[0] - p[0]) * v[1] - (q[1] - p[1]) * v[0]) / cr
    return p + u * t


HEM_MIRROR = 15.0        # mm: a hem turned up this much or more is cut to the width of the place it is turned up to
HEM_NEAR = 1.0           # mm: a corner that is out by less stays as it is


def offset_outline(pts, sas, edges=None, fold=()):
    """Cut line: offset every seam edge outward by its own seam allowance (mitred; where the mitre
    would overshoot, a sharp tip is cut off square, the full allowance outside its corner). Where the allowance changes
    at a shallow corner, or a curve is tighter than its allowance, it goes on without turning back on itself. With
    the names of the edges, hems that are turned up are cut to fit where they land (hem_up)."""
    n = len(pts)
    s = 1.0 if signed_area(pts) > 0 else -1.0
    lines = []
    for i in range(n):
        a, b = pts[i], pts[(i + 1) % n]
        u = unit(b - a)
        nrm = s * np.array([u[1], -u[0]])
        lines.append((a + nrm * sas[i], b + nrm * sas[i], u))
    at = []                                                   # the points of the cut line at each corner
    for i in range(n):
        pa, pb, pu = lines[i - 1]
        ca, cb, cu = lines[i]
        x = _isect(pa, pu, ca, cu)
        lim = 2.5 * max(sas[i - 1], sas[i], 2.0)
        if x is None or np.hypot(*(x - pts[i])) > lim:
            if np.hypot(*(pb - ca)) < 0.05:
                at.append([ca])
            else:
                at.append(_square_tip(pts[i], pb, pu, ca, cu, max(sas[i - 1], sas[i])))
        else:
            at.append([x])
    back = [i for i in range(n) if (at[(i + 1) % n][0] - at[i][-1]) @ lines[i][2] < -1e-6]
    if edges is not None:
        hem_up(pts, sas, edges, at, s, fold)
    if not back:
        return [q for v in at for q in v]
    old = list(at)
    for i in sorted({i for k in back for i in (k, (k + 1) % n)}):         # an edge whose two corners changed places
        if len(at[i]) == 1:
            at[i] = _step(pts[i], lines[i - 1], lines[i], old[i][0], s)
    return cut_loops([q for v in at for q in v])


def _step(p, before, after, x, s):
    """The cut line round a corner p whose two offset lines meet somewhere beyond them: to the end of the one, and straight
    across to the other (which it meets where it is already, at an inner corner)."""
    (pa, pb, pu), (ca, cb, cu) = before, after
    if 0 <= (x - pa) @ pu <= (pb - pa) @ pu and 0 <= (x - ca) @ cu <= (cb - ca) @ cu:
        return [x]                                            # (they do meet: a plain inner corner)
    if s * (pu[0] * cu[1] - pu[1] * cu[0]) >= 0:              # an outer corner
        return [pb, ca] if np.hypot(*(pb - ca)) > 0.05 else [ca]
    dp, dc = pb - p, ca - p
    if np.hypot(*dp) >= np.hypot(*dc) > 1e-9:
        q = _isect(p, unit(dp), ca, cu)
        return [pb, q] if q is not None and 0 <= (q - p) @ dp <= dp @ dp else [pb, ca]
    if np.hypot(*dp) > 1e-9:
        q = _isect(p, unit(dc), pa, pu)
        return [q, ca] if q is not None and 0 <= (q - p) @ dc <= dc @ dc else [pb, ca]
    return [pb, ca]


def crossings(pts):
    """[(i, j, where)]: the segments of a closed line that cross each other, i before j."""
    P = np.asarray(pts, float)
    n = len(P)
    A, B = P, np.roll(P, -1, axis=0)
    i, j = np.triu_indices(n, 2)
    keep = ~((i == 0) & (j == n - 1))                         # (first and last segment share a point)
    i, j = i[keep], j[keep]
    lo, hi = np.minimum(A, B), np.maximum(A, B)
    near = np.all((lo[i] <= hi[j] + 1e-9) & (lo[j] <= hi[i] + 1e-9), axis=1)
    i, j = i[near], j[near]
    d1, d2, w = B[i] - A[i], B[j] - A[j], A[j] - A[i]
    den = d1[:, 0] * d2[:, 1] - d1[:, 1] * d2[:, 0]
    ok = np.abs(den) > 1e-12
    den = np.where(ok, den, 1.0)
    t = (w[:, 0] * d2[:, 1] - w[:, 1] * d2[:, 0]) / den
    u = (w[:, 0] * d1[:, 1] - w[:, 1] * d1[:, 0]) / den
    ok &= (t > 1e-6) & (t < 1 - 1e-6) & (u > 1e-6) & (u < 1 - 1e-6)
    return [(int(a), int(b), A[a] + d1[k] * t[k]) for k, (a, b) in enumerate(zip(i, j)) if ok[k]]


def turns_back(pts, deg=150.0, within=15.0):
    """The points of a closed line where it turns by more than deg to one side within a few mm: a cutting machine
    would go back over what it has cut. -> [(index of the first point, of the last)]"""
    P = np.asarray(pts, float)
    d = np.roll(P, -1, axis=0) - P
    L = np.hypot(*d.T)
    ix = np.flatnonzero(L > 1e-6)
    a, L, n, out = np.arctan2(d[ix, 1], d[ix, 0]), L[ix], len(ix), []
    turn = (a - np.roll(a, 1) + math.pi) % (2 * math.pi) - math.pi        # at the start of segment k
    for i in np.flatnonzero(np.abs(turn) > math.radians(5.0)):
        t, far, k = turn[i], 0.0, 0
        while abs(t) <= math.radians(deg) and k < n - 1:
            far += L[(i + k) % n]
            if far > within:
                break
            k += 1
            t += turn[(i + k) % n]
        else:
            if abs(t) > math.radians(deg):
                out.append((int(ix[i]), int(ix[(i + k) % n])))
    return out


def cut_loops(cut, most=120.0):
    """A cut line without the small loops an offset line makes at tight inner corners: each is cut off where the line
    crosses itself, and what then still doubles back on itself is taken out."""
    cut = [np.asarray(q, float) for q in cut]
    for _ in range(60):
        best = None
        for i, j, x in crossings(cut):
            inner = plen([x] + cut[i + 1:j + 1] + [x])
            outer = plen([x] + cut[j + 1:] + cut[:i + 1] + [x])
            if min(inner, outer) < most and (best is None or min(inner, outer) < best[0]):
                best = (min(inner, outer), i, j, x, inner <= outer)
        if best is None:
            break
        _, i, j, x, inside = best
        cut = cut[:i + 1] + [x] + cut[j + 1:] if inside else cut[i + 1:j + 1] + [x]
    for _ in range(20):
        P = np.asarray(cut)
        d = np.roll(P, -1, axis=0) - P
        L = np.hypot(*d.T)
        keep = L > 1e-6
        if not keep.all():
            cut = [q for q, k in zip(cut, keep) if k]
            continue
        c = (d * np.roll(d, 1, axis=0)).sum(1) / (L * np.roll(L, 1))      # a point the line only runs out to and back from
        i = int(np.argmin(c))
        if c[i] > math.cos(math.radians(150.0)):
            break
        del cut[i]
    return cut


def hem_up(pts, sas, edges, at, s, fold=()):
    """A hem that is turned up lies on the garment above it, so past the hem line the piece is cut as wide as it is
    there: the cut line of the two edges beside the hem is mirrored about the hem line, as if the hem had been folded up when
    the side was cut. On a sleeve or a leg that gets narrower toward its hem the allowance gets wider again. at: the points of
    the cut line at each corner, changed in place. Not at a fold or a vent, not where the hem is curved, nor where it is
    out by less than HEM_NEAR."""
    n = len(pts)
    hem = lambda i: edges[i % n] == "hem" and sas[i % n] >= HEM_MIRROR
    folds = [(np.asarray(a, float), unit(np.asarray(b, float) - np.asarray(a, float))) for a, b in fold or ()]
    on_fold = lambda q: any(abs((q - a) @ np.array([-u[1], u[0]])) < 0.5 for a, u in folds)
    for i0 in [i for i in range(n) if hem(i) and not hem(i - 1)]:
        i1 = i0
        while i1 - i0 < n and hem(i1):
            i1 += 1
        h, run = float(sas[i0]), np.array([pts[k % n] for k in range(i0, i1 + 1)], float)
        L = plen(run)
        if L < 1.0 or i1 - i0 >= n or any(abs(sas[k % n] - h) > 1e-6 for k in range(i0, i1)):
            continue
        ends, under = [None, None], [[], []]
        for w, (corner, step, R) in enumerate(((i0, -1, run), (i1 % n, 1, run[::-1]))):
            e = (corner - 1) % n if step < 0 else corner      # the edge beside the hem
            if edges[e] == "vent" or len(at[corner]) != 1 or (on_fold(R[0]) and on_fold(np.asarray(pts[(corner + step) % n], float))):
                continue
            along_, far = unit(R[1] - R[0]), 0.0              # the straight stretch of the hem at this corner
            side = np.array([-along_[1], along_[0]])
            for q in R[1:]:
                if abs((q - R[0]) @ side) > 0.1:
                    break
                far = float((q - R[0]) @ along_)
            if far < min(h, 0.98 * L):                        # (after a pull it bends by hundredths of a mm: from the corner to where it is still straight)
                for j in range(len(R) - 1, 1, -1):
                    along_ = unit(R[j] - R[0])
                    side = np.array([-along_[1], along_[0]])
                    far = float((R[j] - R[0]) @ along_)
                    if far < min(h, 0.98 * L) or np.abs((R[:j] - R[0]) @ side).max() <= 0.1:
                        break
            if far < min(h, 0.98 * L):
                continue
            out = side if side @ (s * np.array([(R[1] - R[0])[1], -(R[1] - R[0])[0]])) * (1 if step < 0 else -1) > 0 else -side
            # the side's cut line going up from the hem, and how high above the hem line each point of it is
            line, k, of = [at[corner][0]], corner, [corner]
            while -(line[-1] - R[0]) @ out < h and len(line) < n:
                if edges[(k - 1) % n if step < 0 else k % n] != edges[e]:
                    break
                k += step
                line.append(at[k % n][-1 if step < 0 else 0])
                of.append(k % n)
            up = [-float((q - R[0]) @ out) for q in line]
            if len(line) < 2 or up[1] <= up[0] + 1e-6:
                continue
            if up[-1] < h:                                    # a short side: it goes on the way it ends
                q, r = line[-1], line[-2]
                line.append(q + (q - r) * (h - up[-1]) / max(up[-1] - up[-2], 1e-6))
                up.append(h)
            if any(v <= t for v, t in zip(up[1:], up)):       # (it comes down again: not a side seam)
                continue
            place = lambda v: np.array([np.interp(v, up, [q[0] for q in line]), np.interp(v, up, [q[1] for q in line])])
            low, top = place(0.0), place(h)
            under[w] = [q for q, v in zip(of[1:], up[1:]) if v <= 1e-3]      # (on a slanted side the first points lie past the hem line)
            if abs((top - line[0]) @ along_) < HEM_NEAR or abs((top - low) @ along_) > h:
                continue                                      # (as good as right; or a curved front, which is faced)
            ends[w] = [low] + [q - 2 * out * float((q - R[0]) @ out) for q in [q for q, v in zip(line, up) if 1e-3 < v < h - 1e-3] + [top]]
        u = unit(run[-1] - run[0])
        if ((ends[1] or at[i1 % n])[-1 if ends[1] else 0] - (ends[0] or at[i0])[-1]) @ u < 0.4 * L:      # (too short a hem to go by)
            continue
        if ends[0]:
            at[i0] = ends[0]
        if ends[1]:
            at[i1 % n] = ends[1][::-1]
        for w in (0, 1):
            for k in under[w] if ends[w] else ():
                at[k] = []


def to_fold(cut, seam, fold):
    """A cut line that ends at the fold: what an edge running into it at a slant leaves beyond is cut off where the line crosses it (the
    other half of the piece goes on from there), so the edge keeps its allowance right up to the fold."""
    for a, b in fold or ():
        a, u = np.asarray(a, float), unit(np.asarray(b, float) - np.asarray(a, float))
        off = lambda q: (np.asarray(q, float) - a) @ np.array([-u[1], u[0]])
        d = off(seam)
        if d.max() > 1.0 and d.min() < -1.0:                  # (cloth on both sides: not this piece's edge)
            continue
        e = off(cut) * (1.0 if d.max() > -d.min() else -1.0)
        if e.min() < -0.5:
            kept = []
            for i, (q, x) in enumerate(zip(cut, e)):
                p, w = np.asarray(cut[i - 1], float), e[i - 1]
                if (w < -0.05) != (x < -0.05) and max(w, x) > 0.05:
                    kept.append(p + (np.asarray(q, float) - p) * (w / (w - x)))
                if x >= -0.05:
                    kept.append(q)
            cut = kept
    return cut


def _square_tip(p, pb, pu, ca, cu, far):
    """The two corners of the cut line round a sharp tip p: both offset edges (ending at pb, starting at
    ca) run on to a cut square across the tip, `far` outside it."""
    if pu @ cu > -0.1 or far <= 0:                           # not a tip: the allowance changes along the edge
        return [pb, ca]
    b = unit(pu - cu)                                        # out of the tip, halfway between its two edges
    if (pb - p) @ b < -1e-6 or (ca - p) @ b < -1e-6:         # an inner corner
        return [pb, ca]
    t1, t2 = (far - (pb - p) @ b) / (pu @ b), (far - (ca - p) @ b) / -(cu @ b)
    return [pb + pu * max(t1, 0.0), ca - cu * max(t2, 0.0)]


def hline_inside(poly, y, x0, x1):
    """Segments of the horizontal line y (between x0..x1) that lie inside poly."""
    xs = []
    n = len(poly)
    for i in range(n):
        a, b = poly[i], poly[(i + 1) % n]
        if (a[1] <= y) != (b[1] <= y):                        # (a corner exactly at y counts once)
            xs.append(a[0] + (y - a[1]) / (b[1] - a[1]) * (b[0] - a[0]))
    xs.sort()
    lo, hi = min(x0, x1), max(x0, x1)
    segs = []
    for i in range(0, len(xs) - 1, 2):
        a, b = max(xs[i], lo), min(xs[i + 1], hi)
        if b > a:
            segs.append((a, b))
    return segs


def depths(seam, pts):
    """How far each point lies inside the closed seam line (mm); negative outside it."""
    from matplotlib.path import Path as MplPath
    S = np.asarray(seam, float)
    Q = np.asarray(pts, float).reshape(-1, 2)
    AB = np.roll(S, -1, axis=0) - S
    L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)
    t = np.clip(((Q[:, None] - S) * AB).sum(axis=2) / L2, 0.0, 1.0)
    G = S + AB * t[..., None] - Q[:, None]
    return np.hypot(G[..., 0], G[..., 1]).min(axis=1) * np.where(MplPath(S).contains_points(Q), 1.0, -1.0)


def inside_by(seam, pts):
    """How far the points lie inside the closed seam line at the closest one (mm); negative
    when a point is outside it."""
    return float(depths(seam, pts).min()) if len(np.asarray(pts, float).reshape(-1, 2)) else float("inf")


PLACE_CLEAR = 6.0       # mm: pocket placements are drafted at least this far inside a piece
PLACE_MIN = 3.0         # mm: below this a builder's seam check fails (a pocket over the edge)


def fit_inside(seam, make, p, moves, clear=PLACE_CLEAR, step=2.0):
    """Fit a placement (a pocket, a welt, a flap line) inside a piece. make(p) gives its
    points for the parameters p (a dict). When it is less than `clear` mm inside the seam
    line, each (key, limit) of `moves` in turn is stepped toward its limit until it fits:
    move it first, make it smaller last, so a body the placement fits as drafted keeps it
    exactly. A move is stopped as soon as a step makes the fit worse (moving a pocket down
    helps on a narrow front and hurts on a short one). Returns (p, how far inside it is)."""
    p = dict(p)
    c = inside_by(seam, make(p))
    for key, lim in moves:
        while c < clear and abs(p[key] - lim) > 1e-9:
            was = p[key]
            p[key] += max(-step, min(step, lim - p[key]))
            c2 = inside_by(seam, make(p))
            if c2 < c - 1e-9:
                p[key] = was
                break
            c = c2
    return p, c


def rect(x0, y0, w, h):
    return [P(x0, y0), P(x0 + w, y0), P(x0 + w, y0 + h), P(x0, y0 + h)]


def rounded_rect_bottom(w, h, r, n=10):
    """Finished patch shape, origin top-left, y down, bottom corners rounded."""
    pts = [P(0, 0), P(w, 0)]
    pts += cubic(P(w, h - r), P(w, h - 0.45 * r), P(w - 0.45 * r, h), P(w - r, h), n)
    pts += cubic(P(r, h), P(0.45 * r, h), P(0, h - 0.45 * r), P(0, h - r), n)
    return pts


# ------------------------------------------------------------------ outline builder

class Outline:
    """Closed seam line built edge by edge; every segment carries its seam allowance and
    the name of the edge it belongs to."""

    def __init__(self, start):
        self.pts = [np.asarray(start, float)]
        self.sa = []
        self.edges = []

    def to(self, p, sa, edge=None):
        p = np.asarray(p, float)
        if np.hypot(*(p - self.pts[-1])) > 0.05:
            self.pts.append(p)
            self.sa.append(sa)
            self.edges.append(edge)
        return self

    def path(self, pts, sa, edge=None):
        for p in list(pts)[1:] if np.hypot(*(np.asarray(pts[0]) - self.pts[-1])) < 0.5 else pts:
            self.to(p, sa, edge)
        return self

    def close(self, sa, edge=None):
        """-> (seam points, SA per segment, edge name per segment). If the path already
        returned to the start, the last segment is the closing one and keeps its SA and
        name."""
        if np.hypot(*(self.pts[-1] - self.pts[0])) < 0.05:
            self.pts.pop()
        else:
            self.sa.append(sa)
            self.edges.append(edge)
        assert len(self.sa) == len(self.pts) == len(self.edges)
        return self.pts, self.sa, self.edges


class Piece:
    def __init__(self, garment, name, seam, sa, cuts, edges=None, fold=None, info=None):
        self.garment = garment
        self.name = name
        self.id = None                  # set by Garment.add (V1, V2, ...)
        self.seam = [np.asarray(p, float) for p in seam]
        self.sa = list(sa)
        self.edges = list(edges) if edges is not None else [None] * len(self.sa)
        self.cuts = list(cuts)          # [(fabric, count, how)]
        self.fold = fold or []          # [(p0, p1)] fold edges (SA 0)
        self.info = info or []
        self.lines = []                 # (pts, style) construction lines
        self.notches = []               # (seam point, letter or None, double?)
        self.texts = []                 # (xy, text, size, rot)
        self.grain = None
        self.label_at = None
        self.label_rot = 0
        self.buttons = []
        self.holes = []                 # buttonholes as (p0, p1)
        self.joins = {}                 # edge name -> "STEP n: sew to V1 BACK"
        self.refresh()

    @classmethod
    def build(cls, garment, name, outline, close_sa, cuts, close_edge=None, **kw):
        pts, sa, edges = outline.close(close_sa, close_edge)
        return cls(garment, name, pts, sa, cuts, edges=edges, **kw)

    def notch(self, p, letter=None, double=False):
        self.notches.append((np.asarray(p, float), letter, double))
        return self

    def tick(self, p):
        """Where a notch marked at p is drawn: (the nearest place on the stitching line, the direction along it,
        straight out of the piece, how far out the cut line is). At a corner: out along its middle; where one side
        of the corner has no allowance (a fold), straight out of the other."""
        S = np.asarray(self.seam, float)
        n = len(S)
        ab = np.roll(S, -1, axis=0) - S
        L = np.hypot(*ab.T)
        t = np.clip(((np.asarray(p, float) - S) * ab).sum(axis=1) / np.maximum(L * L, 1e-12), 0.0, 1.0)
        near = S + ab * t[:, None]
        far = np.hypot(*(near - p).T) + np.where(L < 1e-6, 1e9, 0.0)      # (points on top of each other make no direction)
        j = int(np.argmin(far))
        q, u = near[j], ab[j] / L[j]
        for k, step in ((j, -1), ((j + 1) % n, 1)):
            if math.hypot(*(S[k] - q)) < 0.5:
                i = (j + step) % n                        # the side on the other side of this corner
                while L[i] < 1e-6:
                    i = (i + step) % n
                v = ab[i] / L[i]
                if v @ u < 0.9 and (self.sa[i] > 0) != (self.sa[j] > 0):
                    u = v if self.sa[i] > 0 else u
                elif math.hypot(*(u + v)) > 1e-3:
                    u = unit(u + v)
                break
        out = (1.0 if signed_area(self.seam) > 0 else -1.0) * np.array([u[1], -u[0]])
        # how far the cut line is, straight out
        C = np.asarray(self.cutline, float)
        e = np.roll(C, -1, axis=0) - C
        w = C - q
        det = out[0] * e[:, 1] - out[1] * e[:, 0]
        ok = np.abs(det) > 1e-9
        d = np.where(ok, det, 1.0)
        a = (w[:, 0] * e[:, 1] - w[:, 1] * e[:, 0]) / d
        b = (w[:, 0] * out[1] - w[:, 1] * out[0]) / d
        a = a[ok & (b >= -1e-9) & (b <= 1 + 1e-9) & (a > -0.01)]
        sa = max(self.sa[j], 0.0)
        return q, u, out, (float(a.min()) if len(a) and a.min() < 2.5 * sa + 1.0 else sa)

    def ticks(self, p, double=False):
        """The lines drawn for a notch at p: from inside the stitching line to the cut line, 10 mm long at least."""
        q, u, out, far = self.tick(p)
        return [(q + u * k - out * max(4.0, 10.0 - far), q + u * k + out * (far + 1)) for k in ((-4.0, 4.0) if double else (0.0,))]

    def keep_grain_inside(self, clear=6.0):
        """A grain arrow that runs over the edge: as much of it as lies inside, moved sideways where that shows more of it."""
        if self.grain is None or inside_by(self.seam, self.grain) > 0:
            return
        g0, g1 = (np.asarray(g, float) for g in self.grain)
        L = math.hypot(*(g1 - g0))
        d = (g1 - g0) / L
        side = np.array([-d[1], d[0]])
        t = np.arange(0.0, L + 1e-6, 5.0)
        S = np.asarray(self.seam, float)
        level = S @ d
        room = min(g1 @ d, level.max() - clear) - max(g0 @ d, level.min() + clear)          # no arrow that lies inside is longer
        best = None
        for s in range(0, 201, 10):
            for k in ((s, -s) if s else (0,)):
                line = g0 + side * k + d * t[:, None]
                ok = depths(S, line) >= clear
                run = max((r for r in np.split(np.arange(len(t)), np.where(np.diff(ok.astype(int)) != 0)[0] + 1) if ok[r[0]]), key=len, default=None)
                if run is not None:
                    score = t[run[-1]] - t[run[0]] - 0.6 * s
                    if best is None or score > best[0]:
                        best = (score, line[run[0]], line[run[-1]])
            if best is not None and best[0] >= min(L - 6.0 - 0.6 * s, room - 0.6 * (s + 10)):
                break
        if best is not None and math.hypot(*(best[2] - best[1])) >= 20.0:
            self.grain = (best[1], best[2])

    given = None              # an imported piece's own cut line: (stitching line, allowances, fold, cut line) as read

    def give_cut(self, cut):
        """The cut line as a file has it (pattern_io.py), corners and all, instead of the one worked out from the
        allowances. It counts for as long as the stitching line, the allowances and the fold stay as they are now."""
        self.given = ([np.array(p, float) for p in self.seam], list(self.sa),
                      [(np.array(a, float), np.array(b, float)) for a, b in self.fold], [np.array(p, float) for p in cut])
        self.refresh()
        return self

    def _given_holds(self):
        if self.given is None:
            return False
        seam, sa, fold, _cut = self.given
        return (len(seam) == len(self.seam) and len(fold) == len(self.fold) and list(sa) == list(self.sa)
                and np.allclose(seam, self.seam, atol=1e-6)
                and (not fold or np.allclose([list(f) for f in fold], [list(f) for f in self.fold], atol=1e-6)))

    def transform(self, fn):
        """Apply a rigid point map to everything drawn on the piece."""
        if self._given_holds():
            seam, sa, fold, cut = self.given
            to = [np.asarray(fn(p), float) for p in seam]
            size = lambda S: np.hypot(*(np.asarray(S) - np.roll(np.asarray(S), 1, axis=0)).T)
            # (made larger for shrinkage: the allowances stay what they are, so the cut line is worked out anew)
            self.given = ((to, sa, [(fn(a), fn(b)) for a, b in fold], [np.asarray(fn(p), float) for p in cut])
                          if np.allclose(size(seam), size(to), atol=1e-6) else None)
        self.seam = [fn(p) for p in self.seam]
        self.notches = [(fn(p), l, d) for p, l, d in self.notches]
        self.lines = [([fn(p) for p in pts], st) for pts, st in self.lines]
        self.texts = [(fn(p), t, sz, r) for p, t, sz, r in self.texts]
        self.buttons = [(fn(p), r) for p, r in self.buttons]
        self.holes = [(fn(a), fn(b)) for a, b in self.holes]
        self.fold = [(fn(a), fn(b)) for a, b in self.fold]
        if self.grain is not None:
            self.grain = (fn(self.grain[0]), fn(self.grain[1]))
        if self.label_at is not None:
            self.label_at = fn(self.label_at)
        self.refresh()

    def refresh(self):
        """The cut line anew, from the stitching line and its allowances (or as it was given: give_cut)."""
        if self._given_holds():
            self.cutline = [p.copy() for p in self.given[3]]
            return
        self.cutline = to_fold(offset_outline(self.seam, self.sa, self.edges, self.fold), self.seam, self.fold)

    def fingerprint(self):
        """12 hex digits that change when anything printed on the piece changes (cut and
        stitching lines, notches, marks, words, buttons, grain, how many to cut; to 0.5 mm),
        except the stamp: a print of the piece is still good while this stays the same."""
        import hashlib
        h = hashlib.sha1()

        def add(a):
            h.update((np.round(np.asarray(a, float) * 2) / 2 + 0.0).tobytes())
        add(self.cutline)
        add(self.seam)
        for p, letter, double in self.notches:
            add(p)
            h.update(repr((letter, double)).encode())
        for pts, st in self.lines:
            add(pts)
            h.update(str(st).encode())
        for p, t, sz, r in self.texts:
            add(p)
            h.update(("%s|%s|%s" % (t, sz, r)).encode())
        for p, r in self.buttons:
            add(list(p) + [r])
        for a, b in self.holes:
            add([a, b])
        if self.grain is not None:
            add(self.grain)
        h.update(repr((self.cuts, self.name)).encode())
        return h.hexdigest()[:12]

    @property
    def bbox(self):
        a = np.array(self.cutline)
        return a[:, 0].min(), a[:, 0].max(), a[:, 1].min(), a[:, 1].max()

    def edge_runs(self, name):
        """Contiguous seam polylines of the segments named `name`."""
        n = len(self.seam)
        idx = [i for i in range(n) if self.edges[i] == name]
        runs, cur = [], []
        # start scanning just after a segment that is NOT this edge, so wrap-around
        # runs stay in one piece
        start = next((i for i in range(n) if self.edges[i] != name), 0)
        for k in range(n):
            i = (start + 1 + k) % n
            if self.edges[i] == name:
                if not cur:
                    cur = [self.seam[i]]
                cur.append(self.seam[(i + 1) % n])
            elif cur:
                runs.append(cur)
                cur = []
        if cur:
            runs.append(cur)
        return runs if idx else []

    def edge_len(self, name):
        return sum(plen(r) for r in self.edge_runs(name))

    def edge_names(self):
        out = []
        for e in self.edges:
            if e and e not in out:
                out.append(e)
        return out

    @property
    def ref(self):
        return "%s %s" % (self.id, self.name)

    @property
    def slug(self):
        return "%s_%s" % (self.id.lower(), self.name.lower().replace(" ", "_").replace("/", "_"))

    def cut_text(self, short=False):
        return cut_text(self.cuts, short)


HOW_TEXT = {"pair": "mirror pair", "two": "", "fold": "on fold",
            "single": "single layer, print side up", "bias": "on the bias"}


def cut_lines(cuts):
    """One line per fabric, for the label printed on the piece."""
    out = []
    for fab, n, how in cuts:
        extra = {"pair": "mirror pair" if n == 2 else "%d mirror pairs" % (n // 2),
                 "two": "", "fold": "on fold", "single": "1 layer, print side up",
                 "bias": "on the bias"}[how]
        out.append("CUT %d %s%s" % (n, "FABRIC" if fab == "self" else fab.upper(),
                                     (" (%s)" % extra) if extra else ""))
    return out


def cut_text(cuts, short=False):
    parts = []
    for k, (fab, n, how) in enumerate(cuts):
        what = "" if fab == "self" else " " + fab
        extra = HOW_TEXT[how]
        if how == "pair":
            extra = "%d mirror pair%s" % (n // 2, "" if n == 2 else "s")
        if short:
            parts.append("%d%s%s" % (n, what, " " + HOW_TEXT[how] if how == "fold" else ""))
        else:
            parts.append("%d%s%s" % (n, what, (" (%s)" % extra) if extra else ""))
    return "CUT " + " + ".join(parts)


# ------------------------------------------------------------------ garment container

AN = re.compile(r"\b([Aa]) (?=[AEFHILMNORSX]\d)")      # "a" before a piece's number that is said with a vowel: an E4


class Garment:
    """Pieces + seam checks + instructions for one garment. Pieces get IDs in the order
    they are added (prefix + number). Steps are numbered in order; a step's `sew` groups
    are lists of (piece, edge name) that get sewn together — each group gets one colour
    in the step diagram, and the edges are labelled "STEP n" on the printed pattern."""

    def __init__(self, key, title, prefix, fabrics, blurb):
        self.key = key
        self.title = title
        self.prefix = prefix
        self.fabrics = fabrics          # name -> (description, usable width mm or None)
        self.blurb = blurb
        self.pieces = []
        self.checks = []
        self.steps = []
        self.notions = []
        self.finished = []              # (label, mm)
        self.notes = {}
        self.prep = []                  # garment-specific "before you sew" lines
        self.ease_ref = {}              # ease a draft is designed with, for the sketch's bands (preview.ease_bands)
        self.seam_hints = []            # 3D-3: seams, edge roles and placements the steps cannot say (assemble3d)

    def add(self, pc):
        pc.id = "%s%d" % (self.prefix, len(self.pieces) + 1)
        self.pieces.append(pc)
        return pc

    def check(self, label, a, b, tol):
        self.checks.append((label, float(a), float(b), float(tol)))

    def check_min(self, label, value, minimum):
        """Passes when value >= minimum (stored with tol None)."""
        self.checks.append((label, float(value), float(minimum), None))

    def seam3d(self, a, ea, b=None, eb=None, **kw):
        """Record one seam-graph hint for the 3D preview (assemble3d.py, 3D-3). `a`, `b` are
        Pieces; `ea`, `eb` their edge names. With b omitted it assigns a role to the edge
        (`role=...`), or declares a placement (`place=host_piece`). With b given it declares a
        seam the steps do not state (or states in a way the draft cannot read). Kw:
        mode: 'sew', 'stretch' (ease or knit ratio on a pair), 'partial_end' (one known
        stretch of the longer edge: keep='start'/'end' or {'a':..., 'b':...}, rev='a'/'b'),
        'closed' (an edge run closes into a loop; meets=piece: its ends belong on that piece's middle), 'within_runs' (a band's own ends),
        'slot_copies' (copies in one slot, e.g. outer hood to lining), 'self_copies' (mirror
        copies along an edge), 'self_seam' (one edge of each copy to its mirror), 'all_copies'
        (every layer copy to the same partner),
        'skip' (ignore that step group), 'layer' (step=n, layer='shell'/'lining': that step sews only the copies of
        this layer), 'ratio'/'ease'/'attached'; with b omitted:
        role=..., place=host_piece, or mode='closed'/'within_runs'/'self_seam'. Hints are
        read only by assemble3d and never change the 2D draft."""
        self.seam_hints.append(dict(a=a, ea=ea, b=b, eb=eb, kw=dict(kw)))
        return self

    @contextlib.contextmanager
    def feature(self, on=True):
        """An optional detail of the design (a pocket, a collar, cuffs ...). Draft it inside
        the block as usual; when `on` is false everything the block added is taken out
        again at its end: new pieces, new steps and seam checks, and the marks, notches,
        notes and step labels it put on pieces that already existed. Pieces and steps
        added afterwards are numbered as if it had never been there."""
        if on:
            yield
            return
        np_, ns, nc = len(self.pieces), len(self.steps), len(self.checks)
        nh = len(self.seam_hints)
        snap = [(pc, list(pc.lines), list(pc.texts), list(pc.buttons), list(pc.holes),
                 list(pc.notches), list(pc.info), {e: list(v) for e, v in pc.joins.items()})
                for pc in self.pieces]
        yield
        del self.pieces[np_:], self.steps[ns:], self.checks[nc:], self.seam_hints[nh:]
        for pc, lines, texts, buttons, holes, notches, info, joins in snap:
            pc.lines, pc.texts, pc.buttons, pc.holes = lines, texts, buttons, holes
            pc.notches, pc.info, pc.joins = notches, info, joins

    def step(self, title, body, sew=(), show=(), marks=()):
        """Lines of `body` that are empty / None are left out, and so are pieces that are not
        (or no longer) part of the garment, so a step can name optional details freely."""
        n = len(self.steps) + 1
        has = lambda pc: pc is not None and any(pc is q for q in self.pieces)
        groups = [[(pc, e) for pc, e in g if has(pc)] for g in sew]
        groups = [g for g in groups if g]
        show = [pc for pc in show if has(pc)]
        body = [body] if isinstance(body, str) else [t for t in body if t]
        body = [AN.sub(r"\1n ", t) for t in body]
        for g in groups:
            for pc, e in g:
                assert e in pc.edges, "%s has no edge %r (has %s)" % (pc.ref, e, pc.edge_names())
                others = list(dict.fromkeys(o.id for o, _ in g if o is not pc))
                txt = ("STEP %d to %s" % (n, "+".join(others))) if others else "STEP %d" % n
                if txt not in pc.joins.setdefault(e, []):
                    pc.joins[e].append(txt)
        pieces = []
        for pc in list(show) + [pc for g in groups for pc, _ in g]:
            if pc not in pieces:
                pieces.append(pc)
        self.steps.append(dict(n=n, title=title, body=list(body), sew=groups, show=pieces,
                               marks=list(marks)))
        return n


# ------------------------------------------------------------------ body block

GARMENT_BLOCK = {
    # ease = finished chest minus body chest (mm); waist_ease = minimum finished waist minus
    # body waist (the side seams flare for a belly when the chest width can't give it);
    # sd_extra deepens the armhole;
    # sh_ext extends (+) / narrows (-) the shoulder; sh_drop = shoulder slope; cb_len =
    # nape to hem ON THE REFERENCE BODY (LENGTH_REF below): every other body gets
    # garment_length(), so these are not the lengths a person's pattern comes out at.
    # hip_min: the least a top that reaches the hips is wider than they are (body_block flares the side seams for it);
    # hem_flare: what the builder adds to each side seam at the hem; side_up: how far above the hem a side seam ends;
    # hip_extra: other cloth round the hips (the shirt's pleat).
    "tee":       dict(ease=90, waist_ease=60, sd_extra=15, neck_extra=12, fnd_extra=22, sh_ext=10,
                       sh_drop=50, cb_len=780, hip_min=20, hem_flare=10),
    "shirt":      dict(ease=150, waist_ease=100, sd_extra=20, neck_extra=2, fnd_extra=0, sh_ext=15,
                       sh_drop=50, cb_len=800, hip_min=60, side_up=70, hip_extra=40),
    "vest":       dict(ease=100, waist_ease=80, sd_extra=25, neck_extra=6, fnd_extra=10, sh_ext=-5,
                       sh_drop=55, cb_len=690, hip_min=60, hem_flare=8),
    "jacket":     dict(ease=200, waist_ease=150, sd_extra=30, neck_extra=8, fnd_extra=0, sh_ext=20,
                       sh_drop=50, cb_len=760, hip_min=80),
    "sport_coat": dict(ease=130, waist_ease=80, sd_extra=10, neck_extra=5, fnd_extra=0, sh_ext=15,
                       sh_drop=40, cb_len=800, hip_min=40),
}


# The body the cb_len values were drafted and size-checked on (2026-10-17 review).
LENGTH_REF = dict(height=1880.0, nape_waist=508.0)


def garment_length(m, cb_len):
    """Nape-to-hem length (mm) for this body of a garment that is cb_len long on LENGTH_REF.
    The waist is drafted at the person's own back length, so that part is theirs; the part
    below the waist scales with height. (A fixed nape-to-hem length did the opposite: the
    longer the back, the less was left below the waist, so the shorter the person, the
    longer the shirt tail.) The reference body gets cb_len unchanged."""
    h, nw = m.get("height"), m.get("nape_waist")
    if not h or not nw:
        return float(cb_len)
    below = (cb_len - LENGTH_REF["nape_waist"]) * float(h) / LENGTH_REF["height"]
    return float(nw) + below


def block(m, key):
    """GARMENT_BLOCK[key] (a copy), its length scaled to the body (garment_length), under the
    person's fit style and fit corrections, which fit.prepare() put in m["_fit"]. Builders
    draft from this, never from GARMENT_BLOCK."""
    g = dict(GARMENT_BLOCK[key])
    if g.get("cb_len"):
        g["cb_len"] = garment_length(m, g["cb_len"])
    return fit.apply_block(m, g)


def elastic_words(m, key, off, inch):
    """("1.2 m", "cut to your waist 910 mm (35.8 in) minus 50 mm") for a waist elastic; where that measurement was left out (needs.WORDS), how to
    find the length on the spot. off: how much shorter (-) or longer (+) than the waist."""
    more = "" if not off else " %s %d mm" % ("minus" if off < 0 else "plus", abs(off))
    if key in (m.get("_guessed") or ()):
        return "%.1f m" % (max(m[key], m["seat"]) / 1000 + 0.1), "measure round your waist where it will sit: cut it to that%s" % more
    return "%.1f m" % ((m[key] + 100) / 1000), "cut to %s%s%s" % ("your waist " if off < 0 else "", inch(m[key]), more.replace("plus", "+") if off > 0 else more)


def hip_depth(m):
    """From the natural waist down to the fullest part of the hips (mm): measured, or 12.3% of the height."""
    return float(m.get("waist_hip") or 0.123 * (m.get("height") or 1700.0))


def hip_level(m, g, wy, end):
    """(y, the body round there, is it the hips themselves) of the lowest place at which a top must go round the body: the hips, or
    the garment's end where that is higher, with the body in proportion between waist and hips. None: it ends at the waist."""
    d = hip_depth(m)
    if not m.get("seat") or end <= wy + 1.0:
        return None
    y = min(wy + d, end)
    return y, m["waist_body"] + (m["seat"] - m["waist_body"]) * (y - wy) / d, wy + d <= end


def check_hips(G, name, b, g):
    """The seam check that a top goes over the hips, and its finished hip measurement ([("hip", mm)], [] for a top that ends above them)."""
    if b.get("hip") is None:
        return []
    G.check_min("%s hip ease (finished - body)" % name, b["hip"] - b["hip_body"], g["hip_min"] - 1)
    return [("hip", b["hip"])] if b["at_hips"] else []


# mm against the garment's own round neckline: how far out along the shoulder it goes, how much lower it is in front (None: a boat neck,
# which is measured from the shoulder) and at the back
NECK_SHAPES = {"scoop": (22.0, 55.0, 12.0), "v": (8.0, 55.0, 0.0), "square": (18.0, 30.0, 6.0), "boat": (48.0, None, 12.0)}
SHOULDER_LEAST = 60.0     # mm: the shoulder seam that a wide neckline leaves


def neck_shape(kind, hps, hps_b, sp, nape, fnd):
    """Another neckline (NECK_SHAPES) for a block: -> (HPS, the back's HPS, nape, back neck, front neck, front depth). The shoulder seams stay on
    their lines and alike; at them the neckline leaves square to the seam, so front and back run on into each other."""
    out, deep, back = NECK_SHAPES[kind]
    out = max(0.0, min(out, float(np.hypot(*(sp - hps))) - SHOULDER_LEAST))
    square_off = lambda u: np.array([-u[1], u[0]])
    h, hb = hps + unit(sp - hps) * out, hps_b + unit(sp - hps_b) * out
    W, y0 = float(h[0]), float(h[1])
    n = P(0, max(nape[1] + back, hb[1] + 10.0 if kind == "boat" else -1e9))
    back_neck = cubic(hb, hb + square_off(unit(sp - hps_b)) * 0.65 * (n[1] - hb[1]), P(hb[0] * 0.5, n[1]), n)
    low = min(fnd, y0 + 45.0) if deep is None else fnd + deep
    foot = P(0, low)
    if kind == "boat":
        front = cubic(h, h + square_off(unit(sp - hps)) * 20.0, P(W * 0.6, low), foot)
    elif kind == "v":
        front = cubic(h, h + P(0, 0.22 * (low - y0)), foot + (h - foot) * 0.45, foot)
    elif kind == "square":
        corner = P(W * 0.93, low)
        front = [h + (corner - h) * t for t in np.linspace(0, 1, 13)] + [P(corner[0] * (1 - t), low) for t in np.linspace(0, 1, 13)[1:]]
    else:
        front = cubic(h, P(W, y0 + 0.6 * (low - y0)), P(W * 0.6, low), foot)
    return h, hb, n, back_neck, front, low


def body_block(m, g):
    """Shared torso block (half body). y DOWN; y=0 = high shoulder point (HPS) level.
    Back: x from CB (0) to side. Front: x from CF (0) to side. g["neckline"]: another neckline than the garment's own round one
    (NECK_SHAPES). Returns key points + curves."""
    C = m["chest"]
    Cf = C + g["ease"]
    sd = C / 8 + 125 + g["sd_extra"]                 # HPS level -> underarm
    bnw = m["neck"] / 5 - 4 + g["neck_extra"]        # neck width (back = front)
    fnd = m["neck"] / 5 + 5 + g["fnd_extra"]         # front neck depth
    hps, nape = P(bnw, 0), P(0, 20)
    spx = m["shoulder"] / 2 + g["sh_ext"]
    sp = P(spx, g["sh_drop"])
    xb, xf = Cf / 4 - 10, Cf / 4 + 10                # side seam 10 mm toward the back
    ub, uf = P(xb, sd), P(xf, sd)
    ab = P(spx - 15, 20 + (sd - 20) * 0.5)           # across-back point
    af = P(spx - 30, sd * 0.62)                      # across-front point
    d = unit(sp - hps)
    perp = np.array([-d[1], d[0]])                   # down/inward from the shoulder line

    k = 0.4 * (ab[1] - sp[1])
    back_arm = cubic(sp, sp + perp * k, P(ab[0], ab[1] - 0.8 * k), ab) + \
        cubic(ab, P(ab[0], ab[1] + 0.55 * (sd - ab[1])), P(ab[0] + 0.45 * (xb - ab[0]), sd), ub)[1:]
    kf = 0.4 * (af[1] - sp[1])
    front_arm = cubic(sp, sp + perp * kf, P(af[0], af[1] - 0.8 * kf), af) + \
        cubic(af, P(af[0], af[1] + 0.5 * (sd - af[1])), P(af[0] + 0.35 * (xf - af[0]), sd), uf)[1:]
    back_neck = cubic(hps, P(bnw * 0.9, 15), P(bnw * 0.5, 20), nape)
    front_neck = cubic(hps, P(bnw, fnd * 0.55), P(bnw * 0.55, fnd), P(0, fnd))
    # the back's own high shoulder point: a rounded upper back (fit correction upper_back)
    hps_b, back_neck, nape = round_back(hps, sp, back_neck, P(bnw * 0.9, 15), fit.extra(m, "upper_back"))
    neckline, nape0 = g.get("neckline"), float(nape[1])
    if neckline in NECK_SHAPES:
        hps, hps_b, nape, back_neck, front_neck, fnd = neck_shape(neckline, hps, hps_b, sp, nape, fnd)
        bnw = float(hps[0])
    wy = 20 + m["nape_waist"]
    hy = 20 + g["cb_len"]
    # belly room: extra width per side seam (back AND front piece) at the waist so the
    # finished waist is at least body waist + waist_ease; side_x(x, y) moves a side-seam
    # point at height y outward on a straight line from the underarm
    need_half = (m["waist_body"] + g["waist_ease"]) / 2
    belly = max(0.0, (need_half - (xb + xf)) / 2)
    more = fit.extra(m, "waist_more")                # asked for at the waist: that much more (or less, down to the least) than it has without
    if more > 0:
        belly = max(belly, max(0.0, (need_half - more / 2 - (xb + xf)) / 2) + more / 4)
    elif more < 0 and belly == 0.0:
        belly = max(more / 4, (need_half - (xb + xf)) / 2)
    # hips wider than the chest gives room for flare the side seams in the same way, just enough for the smallest hip ease
    hip = hip_body = None
    at = hip_level(m, g, wy, hy - g.get("side_up", 0.0)) if g.get("hip_min") else None
    if at:
        yh, hip_body, at_hips = at
        plain = 2 * (xb + xf) + g.get("hip_extra", 0.0) + 4 * g.get("hem_flare", 0.0) * (yh - sd) / (hy - g.get("side_up", 0.0) - sd)
        belly = max(belly, (hip_body + g["hip_min"] - plain) / 4 * (wy - sd) / (yh - sd))
        hip = plain + 4 * belly * (yh - sd) / (wy - sd)
    # a belly also needs front LENGTH or the front hem rides up: extra drop at CF
    front_drop = max(0.0, (m["waist_body"] - C) / 4)
    return dict(C=C, Cf=Cf, sd=sd, bnw=bnw, fnd=fnd, hps=hps, hps_b=hps_b, nape=nape, sp=sp, xb=xb, xf=xf,
                ub=ub, uf=uf, ab=ab, af=af, back_arm=back_arm, front_arm=front_arm,
                back_neck=back_neck, front_neck=front_neck, neckline=neckline, back_low=float(nape[1]) - nape0, wy=wy, hy=hy, belly=belly,
                front_drop=front_drop, hip=hip, hip_body=hip_body, at_hips=bool(at and at[2]),
                side_x=lambda x, y: x + belly * max(0.0, y - sd) / (wy - sd),
                back_ah=plen(back_arm), front_ah=plen(front_arm),
                ah=plen(back_arm) + plen(front_arm))


def round_back(hps, sp, neck, c1, lift):
    """A rounded upper back (lift > 0, mm) needs more length at the centre back above the
    chest line and none at the armhole: the classic slash from the centre back neck to the
    shoulder point, spread at CB. The back's neck and shoulder turn about the shoulder point
    until the CB neck is `lift` higher; the neckline keeps its length (re-drawn to meet the
    fold square, leaving the shoulder at the same angle), so do the shoulder seam and the
    armhole. An erect back (lift < 0) turns the other way. Returns (the back's HPS, back
    neck from it to the nape, nape); the front keeps `hps`."""
    nape = np.asarray(neck[-1], float)
    if not lift:
        return hps, neck, nape
    v = nape - sp
    r, alpha = float(np.hypot(*v)), math.atan2(v[1], v[0])
    t = max(-1.0, min(1.0, (nape[1] - lift - sp[1]) / r))
    cands = [math.asin(t) - alpha, math.pi - math.asin(t) - alpha]
    phi = min(((c + math.pi) % (2 * math.pi) - math.pi for c in cands), key=abs)
    cs, sn = math.cos(phi), math.sin(phi)
    T = lambda p: sp + np.array([[cs, -sn], [sn, cs]]) @ (np.asarray(p, float) - sp)
    hps_b, c1b = T(hps), T(c1)
    nape_b = P(0, nape[1] - lift)
    L0 = plen(neck)
    curve = lambda c, k=1.0: cubic(hps_b, hps_b + k * (c1b - hps_b), P(c, nape_b[1]), nape_b)

    def solve(f, lo, hi):                              # f grows from lo to hi: f(x) = L0
        for _ in range(50):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) < L0 else (lo, mid)
        return (lo + hi) / 2
    if plen(curve(0.0)) <= L0:                         # the length grows as the curve squares up
        return hps_b, curve(solve(lambda c: plen(curve(c)), 0.0, float(hps_b[0]))), nape_b
    c = 0.35 * float(hps_b[0])                         # too long even so: a shorter handle at the HPS
    return hps_b, curve(c, solve(lambda k: plen(curve(c, k)), 0.0, 1.0)), nape_b


ARMHOLE_NOTCH_FRAC = 0.45     # armhole notches sit this far up from the underarm (arc)


def armhole_notch(b, side):
    """Body armhole notch matching the sleeve's B (front, single) / C (back, double)
    notch: same fraction of the armhole arc measured up from the underarm."""
    arm = b["front_arm"] if side == "front" else b["back_arm"]
    return point_at(list(reversed(arm)), ARMHOLE_NOTCH_FRAC * plen(arm))


# ------------------------------------------------------------------ sleeves

def cap_y(x, B, CH):
    u = min(1.0, abs(x) / (B / 2))
    return CH * (1 - math.cos(math.pi * u)) / 2


def cap_curve(x0, x1, B, CH, n=60):
    return [P(x, cap_y(x, B, CH)) for x in np.linspace(x0, x1, n)]


def solve_cap(B, target):
    lo, hi = 20.0, 520.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if plen(cap_curve(-B / 2, B / 2, B, mid, 200)) < target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


CAP_MAX = 0.36           # cap height <= this x the cap seam; a taller cap widens the bicep instead
MIN_UNDERARM = 30.0      # mm of underarm seam below the cap, however short the sleeve


def sleeve_base(blk, B, Wc, SL, cap_ease):
    """One-piece base sleeve: x=0 centre line, front = -x, y DOWN from cap top. Cap height is
    SOLVED so the cap seam = armhole + cap_ease. Underarm edges straight (bicep -> cuff).
    Notches: D (top, to the shoulder seam), B (front, single), C (back, double) — B and C
    sit at the same arc fraction as the body's armhole notches, with the cap ease spread
    in proportion.
    Big armholes (large busts and chests): a cap taller than CAP_MAX x the cap seam would
    make a narrow sleeve hanging from a deep armhole, so the bicep is widened until the cap
    is that height (normal sizes stay under it and are unchanged). A short sleeve is kept at
    least MIN_UNDERARM below the cap so its outline never folds over itself."""
    target = blk["ah"] + cap_ease
    CH = solve_cap(B, target)
    if CH > CAP_MAX * target:
        lo, hi = B, 2.5 * B
        for _ in range(50):
            mid = (lo + hi) / 2
            if plen(cap_curve(-mid / 2, mid / 2, mid, CAP_MAX * target, 200)) < target:
                lo = mid
            else:
                hi = mid
        B = (lo + hi) / 2
        Wc = max(Wc, 0.0)
        CH = solve_cap(B, target)
    SL = max(SL, CH + MIN_UNDERARM)
    cap = cap_curve(-B / 2, B / 2, B, CH, 200)
    share = blk["front_ah"] / blk["ah"]
    L = plen(cap)
    top_notch = point_at(cap, L * share)
    f_notch = point_at(cap, L * share * ARMHOLE_NOTCH_FRAC)
    b_notch = point_at(cap, L * (1 - (1 - share) * ARMHOLE_NOTCH_FRAC))
    return dict(B=B, Wc=Wc, SL=SL, CH=CH, cap=cap, cap_len=L, target=target, cap_ease=cap_ease,
                top_notch=top_notch, f_notch=f_notch, b_notch=b_notch)


SLEEVE_WORDS = {"none": "no", "short": "short", "three_quarter": "three-quarter", "long": "long",
                "long_cuff": "long, buttoned-cuff", "long_band": "long, banded", "puff": "short puff", "bell": "long bell",
                "bishop": "full, banded"}


def sleeve_size(kind, arm, widths, short_len):
    """(hem width, length from the top of the cap) of a one-piece sleeve of a kind, the
    same rule for every top that offers them (design.SLEEVE_KINDS): short = short_len,
    three-quarter = 72% of the arm, long = the arm. arm: the garment's full sleeve length
    (the sleeve measurement + its allowance - its shoulder extension); widths: {kind: hem
    width}, the garment's own (a knit's long sleeve is narrower than a woven one's)."""
    if kind == "long":
        return widths["long"], arm
    if kind == "three_quarter":
        return widths["three_quarter"], 0.72 * arm
    return widths["short"], short_len


def puffed(s, more, rise):
    """A base sleeve with a gathered cap: spread by `more` mm and `rise` mm higher between its B and C notches. From the underarm up to
    them it stays as it was, so there it is sewn flat; the D notch lies where evenly spread gathers put the shoulder seam."""
    f, b = s["f_notch"], s["b_notch"]
    r = lambda x: min(1.0, max(0.0, (x - f[0]) / (b[0] - f[0])))
    move = lambda p: P(p[0] - more / 2 + more * r(p[0]) ** 2 * (3 - 2 * r(p[0])), p[1] - rise * 16 * (r(p[0]) * (1 - r(p[0]))) ** 2)
    cap = [move(p) for p in s["cap"]]
    a, c = (cum_at(s["cap"], q) for q in (f, b))
    n = [plen([move(p) for p in part]) for part in (split_at(s["cap"], a)[0], split_at(s["cap"], c)[0])]
    top = n[0] + (cum_at(s["cap"], s["top_notch"]) - a) / (c - a) * (n[1] - n[0])
    return dict(s, B=s["B"] + more, cap=cap, f_notch=move(f), b_notch=move(b), top_notch=point_at(cap, top), full=plen(cap) - s["cap_len"],
                gather=(n[1] - n[0], (c - a) * (1 - s["cap_ease"] / s["cap_len"])))       # (that much cap into that much armhole)


def cum_at(pts, q):
    """The arc distance along a polyline of its place nearest to q."""
    a, q = np.asarray(pts, float), np.asarray(q, float)
    d = a[1:] - a[:-1]
    L = np.hypot(*d.T)
    t = np.clip(((q - a[:-1]) * d).sum(1) / np.maximum(L * L, 1e-12), 0.0, 1.0)
    i = int(np.argmin(np.hypot(*(a[:-1] + d * t[:, None] - q).T)))
    return float(L[:i].sum() + t[i] * L[i])


def split_at(pts, s):
    """A polyline cut in two at the arc distance s."""
    m, far, i = point_at(pts, s), 0.0, 0
    while i < len(pts) - 1 and far + float(np.hypot(*(pts[i + 1] - pts[i]))) < s:
        far += float(np.hypot(*(pts[i + 1] - pts[i])))
        i += 1
    return list(pts[:i + 1]) + [m], [m] + list(pts[i + 1:])


def belled(s, elbow, hem):
    """A base sleeve that is `elbow` mm wide at the elbow and flared from there to `hem`; its lower edge is curved, square to the seam, so
    that it hangs level: from the elbow down the seam is as long as the middle."""
    B, SL, CH = s["B"], s["SL"], s["CH"]
    ye = CH + (SL - CH) * 0.45
    e, down = P(elbow / 2, ye), SL - ye
    lower = lambda y: cubic(e, e + P(0, 0.4 * (y - ye)), P(hem / 2 - 0.35 * (hem - elbow) / 2, y - 0.3 * (y - ye)), P(hem / 2, y), 24)
    lo, hi = ye + 0.5 * down, SL
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if plen(lower(mid)) < down else (lo, mid)
    low = lower(lo)
    side = cubic(P(B / 2, CH), P(B / 2 - 0.3 * (B - elbow) / 2, CH + 0.35 * (ye - CH)), e - P(0, 0.35 * (ye - CH)), e, 16) + low[1:]
    u = unit(low[-1] - low[-2])
    in_ = min(0.2 * hem, 0.75 * (SL - low[-1][1]) / max(u[0], 0.05))          # (the middle stays the lowest: no wave)
    half = cubic(low[-1], low[-1] + P(-u[1], u[0]) * in_, P(0.22 * hem, SL), P(0, SL), 20)
    flip = lambda q: [p * [-1, 1] for p in reversed(q)]
    return dict(s, Wc=hem, side=side, hem=half + flip(half)[1:], elbow=(ye, elbow))


def curved_end(sl):
    """What the hem of a sleeve asks for where it is curved (belled); None for a straight one."""
    if sl is None or "hem" not in sl.edges or len(sl.edge_runs("hem")[0]) < 3:
        return None
    return ("The hem of this sleeve is curved, so its raw edge is longer than the line it is turned up to: run a row of long stitches 5 mm from "
            "the edge, press the hem up, and draw the stitches in until the edge lies flat.")


def one_piece_sleeve(garment, s, sa_cap, sa_seam, hem, cuts, elbow=True, name="SLEEVE"):
    """The sleeve piece of a base sleeve (sleeve_base; puffed: its cap is gathered; belled: it flares from the elbow)."""
    B, Wc, SL, CH = s["B"], s["Wc"], s["SL"], s["CH"]
    o = Outline(P(-B / 2, CH))
    o.path(s["cap"], sa_cap, "cap")
    if "side" in s:
        o.path(s["side"], sa_seam, "underarm back")
        o.path(s["hem"], hem, "hem")
        o.path([p * [-1, 1] for p in reversed(s["side"])], sa_seam, "underarm front")
    else:
        o.to(P(Wc / 2, SL), sa_seam, "underarm back")
        o.to(P(-Wc / 2, SL), hem, "hem")
    pc = Piece.build(garment, name, o, sa_seam, cuts, close_edge="underarm front")
    pc.notch(s["top_notch"], "D")
    pc.notch(s["f_notch"], "B")
    pc.notch(s["b_notch"], "C", double=True)
    if elbow:
        ye = CH + (SL - CH) * 0.45
        pc.lines.append(([P(-B / 2 + (B - Wc) / 2 * (ye - CH) / (SL - CH), ye),
                          P(B / 2 - (B - Wc) / 2 * (ye - CH) / (SL - CH), ye)], "ref"))
        pc.texts.append((P(-40, ye - 8), "ELBOW", 12, 0))
    pc.lines.append(([P(-B / 2, CH), P(B / 2, CH)], "ref"))
    pc.texts.append((P(-60, CH - 8), "BICEP %.0f mm" % B, 12, 0))
    if "elbow" in s:
        pc.lines.append(([P(-s["elbow"][1] / 2, s["elbow"][0]), P(s["elbow"][1] / 2, s["elbow"][0])], "ref"))
        pc.texts.append((P(-40, s["elbow"][0] - 8), "ELBOW", 12, 0))
    pc.lines.append(([P(-Wc / 2, SL), P(Wc / 2, SL)] if "hem" not in s else list(s["hem"]), "fold"))
    pc.texts.append((P(-60, SL - 8), "HEM LINE", 12, 0))
    pc.texts.append((P(-B / 2 + 30, CH + 40), "FRONT", 12, 0))
    pc.texts.append((P(B / 2 - 90, CH + 40), "BACK", 12, 0))
    pc.grain = (P(0, CH * 0.6), P(0, SL - 60))
    pc.label_at = P(0, CH + (SL - CH) * 0.25)
    ease = s["cap_ease"]
    pc.info = ["cap seam %.0f mm = armhole %.0f + %.0f ease" % (s["cap_len"], s["cap_len"] - ease, ease)]
    if "full" in s:
        pc.info = ["gather the cap between the B and C notches: %.0f mm into %.0f" % s["gather"]]
        pc.gathered = s["gather"][0] - s["gather"][1]            # (how much wider than the armhole takes: preview.py)
    return pc


def two_piece_sleeve(garment, s, sa_cap, sa_seam, hem, cuts, elbow_ease=8.0, vent=True,
                     names=("TOP SLEEVE", "UNDER SLEEVE")):
    """Split the straight base sleeve along two forward-curving lines (front seam ~18% in
    from the front underarm, back seam ~24% in from the back underarm). The under sleeve's
    two strips are re-joined along the old underarm line by a RIGID rotation (both underarm
    edges are straight and equal), so every seam keeps its true length. The top sleeve is
    then spread `elbow_ease` mm at the elbow on the back seam (elbow room + forward pitch),
    eased in between the double G notches. Notches: D top, F front seam elbow, G back seam
    (double, ease between), B/C cap notches on whichever piece they fall."""
    B, Wc, SL, CH = s["B"], s["Wc"], s["SL"], s["CH"]
    ye = CH + (SL - CH) * 0.45
    L = lambda y: -B / 2 + (B - Wc) / 2 * (y - CH) / (SL - CH)
    R = lambda y: -L(y)
    bow = lambda y: math.sin(math.pi * min(1, max(0, (y - CH) / (SL - CH))))
    cF = lambda y: L(y) + 0.18 * (R(y) - L(y)) + 10 * bow(y)     # hollow front seam
    cB = lambda y: R(y) - 0.24 * (R(y) - L(y)) + 8 * bow(y)      # rounded back seam
    ys = np.linspace(CH, SL, 40)
    cutF = [P(cF(CH), cap_y(cF(CH), B, CH))] + [P(cF(y), y) for y in ys]
    cutB = [P(cB(CH), cap_y(cB(CH), B, CH))] + [P(cB(y), y) for y in ys]

    # --- top sleeve (front cut -> cap -> back cut)
    top_cap = cap_curve(cF(CH), cB(CH), B, CH, 120)
    top = top_cap + cutB[1:] + [P(cF(SL), SL)] + list(reversed(cutF[1:-1]))
    hinge = P(cF(ye), ye)
    w = cB(ye) - cF(ye)
    ang = elbow_ease / w                       # opens the back edge, swings the cuff forward
    rr = lambda p: rot(p, hinge, ang) if p[1] > ye + 1e-6 else p
    top_sp = [rr(p) for p in top]
    nb = len(top_cap)
    o = Outline(top_sp[0])
    o.path(top_sp[:nb], sa_cap, "cap")
    back_edge = top_sp[nb - 1: nb - 1 + len(cutB)]
    vent_h, vent_w = 110.0, 35.0
    yv = SL - vent_h
    if vent:
        upper = [p for p in back_edge if p[1] < rot(P(cB(yv), yv), hinge, ang)[1]]
        o.path(upper, sa_seam, "back seam")
        v0 = rot(P(cB(yv), yv), hinge, ang)
        o.to(v0, sa_seam, "back seam")
        o.to(rot(P(cB(yv) + vent_w, yv + vent_w), hinge, ang), sa_seam, "vent")
        o.to(rot(P(cB(SL) + vent_w, SL), hinge, ang), sa_seam, "vent")
        back_len = plen(upper + [v0])
    else:
        o.path(back_edge, sa_seam, "back seam")
        back_len = plen(back_edge)
    cuff_front = rot(P(cF(SL), SL), hinge, ang)
    o.to(cuff_front, hem, "hem")
    front_edge = [rr(p) for p in reversed(cutF[1:])]
    o.path([cuff_front] + front_edge, sa_seam, "front seam")
    tp = Piece.build(garment, names[0], o, sa_seam, cuts, close_edge="front seam")
    tp.notch(s["top_notch"], "D")
    tp.notch(P(cF(ye), ye), "F")
    for dy in (-60, 60):
        y = ye + dy
        tp.notch(rr(P(cB(y), y)), "G" if dy < 0 else None, double=True)
    tp.lines.append(([cuff_front, rot(P(cB(SL) + (vent_w if vent else 0), SL), hinge, ang)], "fold"))
    tp.texts.append((rot(P(-40, SL - 10), hinge, ang), "HEM LINE", 12, 0))
    if vent:
        for k in range(4):
            yb = SL - 30 - k * 20
            tp.buttons.append((rot(P(cB(yb) - 15, yb), hinge, ang), 7))
        tp.lines.append(([rot(P(cB(yv), yv), hinge, ang), rot(P(cB(SL), SL), hinge, ang)], "fold"))
        tp.texts.append((rot(P(cB(SL - 70) + 4, SL - 70), hinge, ang), "VENT FOLD", 10, -90))
    tp.grain = (P(0, 40), rot(P(-10, SL - 80), hinge, ang))
    tp.label_at = P(0, CH + (SL - CH) * 0.22)
    tp.info = ["back seam: ease %.0f mm between the G notches" % elbow_ease]

    # --- under sleeve: back strip in place + front strip rotated onto the underarm line
    A, A2 = P(-B / 2, CH), P(B / 2, CH)
    dL = P(-Wc / 2, SL) - A
    dR = P(Wc / 2, SL) - A2
    th = math.atan2(dR[1], dR[0]) - math.atan2(dL[1], dL[0])
    T = lambda p: A2 + (rot(p, A, th) - A)
    back_cap = cap_curve(cB(CH), B / 2, B, CH, 60)
    front_cap = [T(p) for p in cap_curve(-B / 2, cF(CH), B, CH, 60)]
    fcut = [T(p) for p in cutF]
    o = Outline(back_cap[0])
    o.path(back_cap, sa_cap, "cap")
    o.path(front_cap, sa_cap, "cap")
    o.path(fcut[1:], sa_seam, "front seam")
    o.to(P(Wc / 2, SL), hem, "hem")
    o.to(P(cB(SL), SL), hem, "hem")
    if vent:
        o.to(P(cB(SL) - vent_w, SL), hem, "hem")
        o.to(P(cB(yv) - vent_w, yv + vent_w), sa_seam, "vent")
        o.to(P(cB(yv), yv), sa_seam, "vent")
        lower = [p for p in reversed(cutB[1:]) if p[1] <= yv]
        o.path(lower, sa_seam, "back seam")
        under_back = plen([P(cB(yv), yv)] + lower)
    else:
        o.path(list(reversed(cutB[1:])), sa_seam, "back seam")
        under_back = plen(cutB[1:])
    us = Piece.build(garment, names[1], o, sa_seam, cuts, close_edge="back seam")
    us.notch(T(P(cF(ye), ye)), "F")
    for dy in (-60, 60):
        us.notch(P(cB(ye + dy), ye + dy), "G" if dy < 0 else None, double=True)
    # cap notches B / C go on whichever piece's cap they fall
    if s["f_notch"][0] >= cF(CH):
        tp.notch(s["f_notch"], "B")
    else:
        us.notch(T(s["f_notch"]), "B")
    if s["b_notch"][0] <= cB(CH):
        tp.notch(s["b_notch"], "C", double=True)
    else:
        us.notch(s["b_notch"], "C", double=True)
    us.lines.append(([A2, P(Wc / 2, SL)], "ref"))
    us.texts.append((A2 + P(6, 60), "UNDERARM", 11, -80))
    us.lines.append(([P(cB(SL) - (vent_w if vent else 0), SL), T(P(cF(SL), SL))], "fold"))
    us.label_at = P(B / 2, CH + (SL - CH) * 0.3)
    us.transform(lambda p: rot(p, A2, -th / 2))
    gx = us.label_at[0] - 70
    us.grain = (P(gx, CH + 40), P(gx, SL - 80))
    # seam-length bookkeeping for the checks (seam lines, vents excluded)
    s.setdefault("two_piece", {})[names[0]] = dict(
        front_top=plen(front_edge), front_under=plen(fcut[1:]),
        back_top=back_len, back_under=under_back,
        cap_total=plen(top_cap) + plen(back_cap) + plen(front_cap))
    return tp, us


def mirror_x(pts):
    return [P(-p[0], p[1]) for p in pts]
