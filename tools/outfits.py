#!/usr/bin/env python3
"""
outfits.py - several garments worn together (IMPROVEMENTS.md, 50): what goes over what, the outfits a person keeps, all of an
outfit on one body, and one shopping list for it.

    python tools\\outfits.py jeans shirt sport_coat [--measurements models\\mens_sample.json] [--out outfit.png] [--list list.html]
    python tools\\outfits.py --selftest

Every garment is draped by itself on the person's form (drape.py). Worn together, the outer one keeps its shape and what lies under it
is pressed in: a full shirt sleeve is flattened by the coat over it, it does not blow the coat up. So another garment can be put on or taken off without
sewing the others again. What is well under another garment is not drawn at all.

An outfit is a list of [garment, design version ("" as drafted)], from the body outwards. A person's file holds them under "outfits":
{"on": [...], "saved": {name: [...]}}.
"""
import argparse
import html
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

# how far from the body each is worn, and what it takes the place of: two garments that share a word are not worn together
WORN = {
    "pants": (1, "legs"), "jeans": (1, "legs"), "shorts": (1, "legs"), "womens_pants": (1, "legs"), "skirt": (1, "legs"),
    "tee": (2, "tee"), "pajamas": (3, "legs shirt"), "dress": (3, "legs shirt"), "blouse": (3, "shirt"), "womens_shirt": (3, "shirt"), "shirt": (3, "shirt"),
    "vest": (4, "vest"), "sweatshirt": (5, "sweater"), "hoodie": (5, "sweater"), "sport_coat": (6, "coat"), "jacket": (6, "coat"), "summer_jacket": (6, "coat"),
    "work_coat": (7, "coat"), "work_coat_hood": (7, "coat"), "winter_coat": (7, "coat"),
}
UNDER = 5.0               # mm the cloth below another garment keeps from it
DEEP = 55.0               # mm from every edge of the garment above: from there on what is below is not drawn
REACH = 110.0             # mm to look for the garment above
SIDE = 22.0               # mm beside its nearest point: a place that far off is not under it
FADE = 50.0               # mm beyond that over which the pressing fades out: below a hem, beside an open front
KEYS = ("on", "saved")


# ------------------------------------------------------------------ what is worn

def put_on(worn, key, design=""):
    """The outfit with this garment on: (the new list, the garments that had to come off)."""
    level, takes = WORN[key]
    off = [g for g, _ in worn if g != key and set(WORN[g][1].split()) & set(takes.split())]
    out = [[g, d] for g, d in worn if g != key and g not in off] + [[key, design]]
    return sorted(out, key=lambda q: WORN[q[0]][0]), off


def take_off(worn, key):
    return [[g, d] for g, d in worn if g != key]


def clean(worn, cfg=None):
    """A list from a file: known garments only, each once, none that cannot be worn together; a design that is gone becomes the one
    chosen now."""
    import design
    out = []
    for q in worn if isinstance(worn, list) else []:
        if isinstance(q, (list, tuple)) and len(q) == 2 and q[0] in WORN and isinstance(q[1], str):
            d = q[1]
            if cfg is not None and d and d not in design.versions(cfg, q[0]):
                d = design.current_version(cfg, q[0]) or ""
            out = put_on(out, q[0], d)[0]
    return out


def read(cfg):
    """(what is on now, {name: outfit}) of a person's data."""
    o = (cfg or {}).get("outfits")
    o = o if isinstance(o, dict) else {}
    saved = o.get("saved") if isinstance(o.get("saved"), dict) else {}
    return clean(o.get("on"), cfg), {str(n): clean(w, cfg) for n, w in saved.items()}


def write(cfg, on=None, saved=None):
    """The person's data with these outfits (what is not given stays)."""
    now, kept = read(cfg)
    out = dict(cfg)
    out["outfits"] = dict(on=now if on is None else on, saved=kept if saved is None else saved)
    return out


def dressed(cfg, worn):
    """The person's data with each garment in the design it has in this outfit. For building; not to be saved."""
    out, d = dict(cfg), dict(cfg.get("design") or {})
    for g, name in worn:
        if isinstance(d.get(g), dict):
            d[g] = dict(d[g], current=name or None)
    out["design"] = d
    return out


def measured(cfg):
    """(the person's data with every measurement there, [the ones worked out from the others])."""
    import fit
    m, guessed = fit.complete(fit.numeric(cfg))
    return dict(cfg, **{k: m[k] for k in guessed}), guessed


# ------------------------------------------------------------------ worn over each other

def _edge_far(pos, tri, weld, face):
    """How far each point is from the nearest place where the garment ends for the eye: its hem, neck and open front, and the fold of a
    lapel or a collar. mm, no more than REACH. face: + where its outside is out."""
    T = weld[tri]
    T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 2] != T[:, 0])]
    many = int(weld.max()) + 1
    X = np.zeros((many, 3))
    X[weld] = pos
    E, third = np.vstack([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]]), np.r_[T[:, 2], T[:, 0], T[:, 1]]
    E = np.sort(E, axis=1)
    order = np.lexsort((E[:, 1], E[:, 0]))
    E, third = E[order], third[order]
    first = np.where(np.r_[True, (E[1:] != E[:-1]).any(1)])[0]
    n = np.diff(np.r_[first, len(E)])
    A, B = E[first, 0], E[first, 1]
    along = X[B] - X[A]
    along /= np.maximum(np.linalg.norm(along, axis=1), 1e-9)[:, None]
    into = lambda k: (lambda v: v - (v * along).sum(1)[:, None] * along)(X[third[np.minimum(k, len(E) - 1)]] - X[A])
    u, v = into(first), into(first + 1)
    folded = (n == 2) & ((u * v).sum(1) > 0.3 * np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1))      # both sides of it lie on one side
    out = np.zeros(many, bool)
    out[weld] = face > 0                                      # its outside to the outside
    ends = (n == 1) | folded | (out[A] != out[B])             # (the shown side changes along a round fold)
    rim = pos[np.isin(weld, np.unique(np.r_[A[ends], B[ends]]))]
    return np.sqrt(np.minimum(_near(pos, rim)[1], REACH ** 2)) if len(rim) else np.full(len(pos), REACH)


def _near(P, Q, N=None, M=None, turn=0.0):
    """For each P the nearest of Q: (its number, the distance squared; 1e9 where there is none near). With directions N, M one that
    faces elsewhere counts as further off."""
    P, Q = np.asarray(P, np.float32), np.asarray(Q, np.float32)
    who, far = np.zeros(len(P), int), np.full(len(P), 1e9)
    if not len(P) or not len(Q):
        return who, far
    by, high = np.argsort(P[:, 1]), np.argsort(Q[:, 1])       # in slices by height: most of the garment is nowhere near
    Q = Q[high]
    N, M = (None, None) if N is None else (np.asarray(N, np.float32), np.asarray(M, np.float32)[high])
    for a in range(0, len(P), 512):
        i = by[a:a + 512]
        lo, hi = np.searchsorted(Q[:, 1], (P[i[0], 1] - 1.5 * REACH, P[i[-1], 1] + 1.5 * REACH))
        if lo == hi:
            continue
        mid = P[i[0]]
        p, q = P[i] - mid, Q[lo:hi] - mid
        d = (p * p).sum(1)[:, None] + (q * q).sum(1) - 2 * p @ q.T
        c = d if N is None else d + turn * np.maximum(0.7 - N[i] @ M[lo:hi].T, 0.0)
        k = c.argmin(1)
        who[i], far[i] = high[lo + k], np.maximum(d[np.arange(len(i)), k], 0.0)
    return who, far


def _innermost(P, D, room, V, T, away):
    """For each P, looking outwards along D: how far off the innermost layer of the cloth V, T lies there (mm, - where it is further in
    than P; REACH where there is none). What is further in than the body (room: how far off that is) lies over another part of it, and
    cloth that faces the other way is the far side of a sleeve: they do not count."""
    out = np.full(len(P), REACH)
    if not len(P) or not len(T):
        return out
    P, D, V = np.asarray(P, np.float32), np.asarray(D, np.float32), np.asarray(V, np.float32)
    deep = np.minimum(np.maximum(np.asarray(room, np.float32), 0.0) + UNDER, REACH)
    A, U, W = V[T[:, 0]], V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]]
    face = np.asarray(away, np.float32)[T].mean(1)
    low, high = V[T].min(1), V[T].max(1)
    ends = np.stack([P - deep[:, None] * D, P + UNDER * D])
    # neighbours that look the same way together, so that few triangles are asked about
    cell = np.c_[np.round(D), np.floor(P / 90.0)].astype(int)
    order = np.lexsort(cell.T)
    new = np.where(np.r_[True, (cell[order][1:] != cell[order][:-1]).any(1)])[0]
    for i in np.split(order, new[1:]):
        a, b = ends[:, i].min((0, 1)), ends[:, i].max((0, 1))
        k = np.where((high[:, 1] >= a[1]) & (low[:, 1] <= b[1]))[0]
        k = k[((high[k] >= a) & (low[k] <= b)).all(1)]
        if not len(k):
            continue
        d, u, w = D[i][:, None], U[k][None], W[k][None]
        h, s = np.cross(d, w), P[i][:, None] - A[k][None]
        det = (u * h).sum(-1)
        det = np.where(np.abs(det) > 1e-6, det, np.inf)       # (looked at edge on: no crossing)
        q = np.cross(s, u)
        b, c, t = (s * h).sum(-1) / det, (d * q).sum(-1) / det, (w * q).sum(-1) / det
        on = (b >= 0) & (c >= 0) & (b + c <= 1) & (t > -deep[i][:, None]) & np.isfinite(det) & (D[i] @ face[k].T > 0.2)
        out[i] = np.where(on, t, REACH).min(1)
    return out


class Late(Exception):
    """Nobody waits for this any more."""


def layer(parts, wanted=lambda: True):
    """parts: [(points, directions, triangles, welded numbers, directions away from the body, room to it)] from the body outwards, mm. -> [(new points,
    triangles to draw)]: every part pressed under the ones outside it, and what is hidden well under one of them left out. wanted() is asked
    again and again on the way: False ends it (Late)."""
    def go_on():
        if not wanted():
            raise Late()
    out = [None] * len(parts)
    above = []
    for i in range(len(parts) - 1, -1, -1):
        pos, nor, tri, weld, away, room = parts[i]
        pos, away, hidden, first = np.array(pos, float), np.asarray(away, float), np.zeros(len(pos), bool), np.array(pos, float)
        for X, N, far, away_, whole in above:                 # (the outermost first: what is pressed under it is pressed on by the next)
            for turn in range(3):                             # (moved, another point may be the nearest)
                go_on()
                k, d2 = _near(pos, X, away, away_, turn=70.0 ** 2 if turn < 2 else 10.0 ** 2)
                d = pos - X[k]
                s = (d * N[k]).sum(1)                         # out through the garment above, + where this one sticks out of it
                side = np.sqrt(np.maximum(d2 - s * s, 0.0))
                on = (d2 < 2 * REACH ** 2) & ((away * away_[k]).sum(1) > 0.2) & (np.abs(s) < REACH)
                push = np.where(on, np.maximum(s + UNDER, 0.0), 0.0)
                wide = np.clip(2.0 * push, FADE, 3 * FADE)    # (a full skirt comes out from under a jacket little by little)
                push = np.where(side <= SIDE, push, 0.0 if turn else np.minimum(push * np.clip((SIDE + wide - side) / wide, 0.0, 1.0), np.maximum(room - 2.0, 0.0)))
                if push.max(initial=0.0) < 0.5:
                    break
                move = np.zeros((int(weld.max()) + 1, 3))     # one move for the points that are sewn together
                move[weld[np.argsort(push)]] = (-push[:, None] * N[k])[np.argsort(push)]
                pos = pos + move[weld]
            hidden |= on & (side < SIDE) & (far[k] > DEEP)
            # the nearest cloth can be a flap or a lapel, and beside its edge lies the front: under the innermost of what is over a point
            for turn in range(3):
                go_on()
                t = tri[~hidden[tri].all(1)]
                gone = ((first - pos) * away).sum(1)          # (pressed in so far)
                push = np.zeros(len(pos))
                if turn < 2:
                    see = np.unique(t)
                    push[see] = np.maximum(UNDER - _innermost(pos[see], away[see], room[see] - gone[see], *whole), 0.0)
                else:                                         # (a triangle at a hem, its corners below that, its middle not)
                    d = away[t].sum(1)
                    d /= np.maximum(np.linalg.norm(d, axis=1), 1e-9)[:, None]
                    by = 2.0 - _innermost(pos[t].mean(1), d, (room - gone)[t].mean(1), *whole)
                    np.maximum.at(push, t.ravel(), np.repeat(np.maximum(by, 0.0), 3))
                if push.max(initial=0.0) < 0.5:
                    continue
                move = np.zeros((int(weld.max()) + 1, 3))
                move[weld[np.argsort(push)]] = (-push[:, None] * away)[np.argsort(push)]
                pos = pos + move[weld]
        out[i] = (pos, tri[~hidden[tri].all(1)])
        if len(tri):
            one = np.unique(weld, return_index=True)[1]       # (seams once)
            N = nor * np.sign((nor * away).sum(1))[:, None] + away      # outwards also where the cloth is folded over or stands on its edge
            N /= np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]
            above.append((pos[one], N[one], _edge_far(pos, tri, weld, (nor * away).sum(1))[one], away[one], (pos, tri, away)))
    return out


def together(scenes, body, title="Outfit", wanted=lambda: True):
    """scenes: live.scene() of each garment, inner ones first; body: live.Draper.body()'s message. -> (one scene of all of them for pane3d, whose pieces
    carry their garment's name; each garment's own cloth where it is worn now, for what is painted on it; the body). wanted: see layer()."""
    V, T, N = body["pos"], body["tri"], body["nor"]
    parts = [(V, N, T, np.arange(len(V)), N, np.zeros(len(V)))] + [(s["pos"], s["nor"], s["tri"], s["weld"], s["out"], s["gap"]) for s in scenes]
    got = layer(parts, wanted)
    worn = [dict(s, pos=p.astype(np.float32), shown=t.astype(np.int32)) for s, (p, t) in zip(scenes, got[1:])]
    skin = dict(body, pos=got[0][0].astype(np.float32), tri=got[0][1].astype(np.int32))
    if not scenes:
        return None, [], skin
    seen = [np.isin(np.arange(len(s["pos"])), s["shown"]) for s in worn]
    n, k = np.cumsum([0] + [len(s["pos"]) for s in worn]), np.cumsum([0] + [len(s["panels"]) for s in worn])
    cat = lambda f: np.concatenate([f(i, s) for i, s in enumerate(worn)])
    panels = [dict(p, name=s["key"], part=p["name"], a=p["a"] + int(n[i]), b=p["b"] + int(n[i])) for i, s in enumerate(worn) for p in s["panels"]]
    whole = dict(what="scene", id=0, key="+".join(s["key"] for s in worn), title=title, state="settled", tri=cat(lambda i, s: s["shown"] + n[i]).astype(np.int32),
                 piece=cat(lambda i, s: s["piece"] + k[i]).astype(np.int32), panels=panels, left_out=[], knit=False, belt=False, problems=[],
                 seams=cat(lambda i, s: s["seams"][seen[i][s["seams"]].all(1)] + n[i]).astype(np.int32),
                 **{f: cat(lambda i, s: s[f]) for f in ("pos", "nor", "flat", "stretch", "gap")})
    return whole, worn, skin


def shown_items(cloth, shown, items):
    """What is painted on a garment (trim3d), without what lies where its cloth is hidden under another (shown: the triangles that are drawn)."""
    left = np.unique(shown)
    if len(left) == len(cloth.pos):
        return items
    gone = np.setdiff1d(np.arange(len(cloth.pos)), left)
    out = []
    for V, N, T, rgb in items:
        if len(T) and len(gone):
            far = lambda who: _near(V, cloth.pos[who])[1] if len(who) else np.full(len(V), 1e9)
            T = T[~(far(gone) < far(left))[T].any(1)]
        if len(T):
            out.append((V, N, T, rgb))
    return out


# ------------------------------------------------------------------ one shopping list

def shopping(rows, who="", unit="in", title="Shopping list"):
    """rows: [(garment's title, its design or "", its layouts (wardrobe.garment_layouts), G)]. -> a page to print, with boxes to tick."""
    import lengths
    import wardrobe as W
    both = lengths.in_inches if unit == "in" else str
    e = html.escape
    h = ["<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width'><title>%s</title><style>%s"
         "li{list-style:none;margin:5px 0}li:before{content:'\\2610';margin-left:-24px;padding-right:9px}</style></head><body>" % (e(title), W.CSS),
         "<h1>%s%s</h1><p>%s</p>" % (e(title), " for %s" % e(who) if who else "", e(", ".join(t + (" (%s)" % d if d else "") for t, d, _, _ in rows))),
         "<h2>Fabric</h2><table><tr><th></th><th>For</th><th>Fabric</th><th>Width</th><th>Buy</th></tr>"]
    for t, d, layouts, G in rows:
        for L in layouts:
            h.append("<tr><td>&#9744;</td><td>%s</td><td><b>%s</b>: %s</td><td>%.0f mm (%.0f in)</td><td><b>%.2f m / %g yd</b></td></tr>" % (
                e(t), L["fabric"], e(L["desc"]), L["width"], L["width"] / W.MM_PER_IN, W.yards(L["total"]) * 0.9144, W.yards(L["total"])))
    h.append("</table><p class='small'>As in each garment's own booklet: the cutting layout + 10%. Wash washable cloth before cutting. One cloth for two garments: "
             "add their lengths up.</p><h2>Notions</h2>")
    for (what, times), who_ in notions([(t, W.notions_to_buy(G, layouts)) for t, _, layouts, G in rows]):
        if who_ is not None:
            h.append(("</ul>" if h[-1].startswith("<li") else "") + "<h3>%s</h3><ul>" % e(who_))
        h.append("<li>%s%s</li>" % (e(both(what)), " <b>(%d times: one for each)</b>" % times if times > 1 else ""))
    h.append("</ul></body></html>")
    return "\n".join(h)


def notions(rows):
    """[((what to buy, how many times), a heading or None)] of [(title, its notions)]: what several garments need in the same words once, on top."""
    count = {}
    for _, words in rows:
        for x in dict.fromkeys(words):
            count[x] = count.get(x, 0) + 1
    out, same = [], [x for x, n in count.items() if n > 1]
    for i, x in enumerate(same):
        out.append(((x, count[x]), "For more than one of them" if i == 0 else None))
    for t, words in rows:
        for i, x in enumerate([x for x in dict.fromkeys(words) if count[x] == 1]):
            out.append(((x, 1), t if i == 0 else None))
    return out


def list_for(cfg, m, worn, path, who="", unit="in", names=None, **fabric):
    """Writes the shopping list of an outfit. fabric: nap, width, stripes, uneven of wardrobe.garment_layouts, shrink of parse_shrink."""
    import wardrobe as W
    shrink, rows, data = fabric.pop("shrink", None), [], dressed(cfg, worn)
    for g, d in worn:
        G = W.build_garment(g, data, m)
        if shrink:
            W.add_shrinkage(G, *shrink)
        rows.append(((names or {}).get(g, G.title), d, W.garment_layouts(G, **fabric), G))
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(shopping(rows, who, unit))
    return path


# ------------------------------------------------------------------ selftest and command line

def _draped(job):
    """(garment, the person's data) -> live.scene and the body it hangs on. Runs in a process of its own."""
    import fit
    import live
    import wardrobe as W
    from body3d import Form
    from drape import Drape
    key, cfg = job
    m = fit.numeric(cfg)
    got = []
    d = live.Draper(m, got.append, lambda: False)
    D = Drape(W.build_garment(key, cfg, m), Form(m)).run()
    return live.scene(D, 0, "settled"), d.body(D.form)


def drape_worn(cfg, worn, most=4):
    """Every garment of an outfit draped, several at once: [(scene, body)]."""
    from concurrent.futures import ProcessPoolExecutor
    import live
    data = dressed(measured(cfg)[0], worn)
    with live.one_thread(), ProcessPoolExecutor(max(1, min(most, len(worn)))) as ex:
        return list(ex.map(_draped, [(g, data) for g, _ in worn]))


def left_outside(inner, outer):
    """How many points of the inner garment that are drawn lie more than 1 mm outside the outer one, right under or over it."""
    see = np.unique(inner["shown"])
    P, away = inner["pos"][see], inner["out"][see]
    N = outer["nor"] * np.sign((outer["nor"] * outer["out"]).sum(1))[:, None] + outer["out"]
    N = N / np.maximum(np.linalg.norm(N, axis=1), 1e-9)[:, None]
    k, d2 = _near(P, outer["pos"])
    s = ((P - outer["pos"][k]) * N[k]).sum(1)
    side = np.sqrt(np.maximum(d2 - s * s, 0.0))
    return int(((side < 8.0) & (s > 1.0) & (s < 40.0) & ((away * outer["out"][k]).sum(1) > 0.6)).sum()), len(see)


def shows_through(inner, outer, near=45.0):
    """How much of the inner garment (cm2) is seen in front of the outer one: its drawn triangles with cloth of the outer one close behind
    them and none before them, looked at from the side. (Every triangle against every ray, on purpose: it checks what layer() does.)"""
    T = inner["shown"]
    P, D = inner["pos"][T].mean(1).astype(float), inner["out"][T].mean(1).astype(float)
    area = np.linalg.norm(np.cross(inner["pos"][T[:, 1]] - inner["pos"][T[:, 0]], inner["pos"][T[:, 2]] - inner["pos"][T[:, 0]]), axis=1) / 200.0
    D[:, 1] = 0.0
    long = np.linalg.norm(D, axis=1)
    ok = np.where(long > 0.5)[0]                              # (what looks up is a shoulder: not seen from the side)
    ok = ok[np.argsort(P[ok, 1])]
    V = outer["pos"].astype(float)[outer["tri"]]
    seen = 0.0
    for a in range(0, len(ok), 200):
        i = ok[a:a + 200]
        k = np.where((V[:, :, 1].max(1) >= P[i[0], 1]) & (V[:, :, 1].min(1) <= P[i[-1], 1]))[0]
        if not len(k):
            continue
        A, d = V[k, 0], D[i] / long[i][:, None]
        N = np.cross(V[k, 1] - A, V[k, 2] - A)
        slope = d @ N.T
        t = ((N * A).sum(1) - P[i] @ N.T) / np.where(np.abs(slope) < 1e-6, np.inf, slope)
        Q = P[i][:, None] + t[..., None] * d[:, None]         # where the ray meets each triangle's plane: inside its three edges?
        on = np.abs(slope) > 1e-6
        for u, v in ((0, 1), (1, 2), (2, 0)):
            on &= (np.cross(V[k, v] - V[k, u], Q - V[k, u]) * N).sum(-1) >= 0
        before, behind = (on & (t > 0) & (t < 160.0)).any(1), (on & (t < -1.0) & (t > -near)).any(1)
        seen += float(area[i][behind & ~before].sum())
    return seen


def _tube(r, lo, hi, gap=0.0, n=48, rows=20):
    """A tube of cloth round the y axis, open over gap radians in front: the parts layer() wants."""
    a = np.linspace(gap / 2, 2 * np.pi - gap / 2, n, endpoint=gap > 0)
    y = np.linspace(lo, hi, rows)
    A, Y = np.meshgrid(a, y)
    R = np.broadcast_to(np.asarray(r(Y) if callable(r) else r, float), Y.shape)
    out = np.stack([np.sin(A), 0 * A, np.cos(A)], -1).reshape(-1, 3)
    pos = out * R.reshape(-1, 1) + np.c_[0 * Y.ravel(), Y.ravel(), 0 * Y.ravel()]
    i = np.arange(rows * n).reshape(rows, n)
    nx = np.roll(i, -1, 1) if gap == 0 else i[:, 1:]
    a_, b_ = (i[:-1], nx[:-1]), (i[1:], nx[1:])
    c = slice(None) if gap == 0 else slice(None, -1)
    T = np.vstack([np.c_[a_[0][:, c].ravel(), a_[1].ravel(), b_[0][:, c].ravel()], np.c_[a_[1].ravel(), b_[1].ravel(), b_[0][:, c].ravel()]])
    return pos, out, T, np.arange(len(pos)), out, R.reshape(-1) - 60.0


def selftest():
    import json
    import tempfile
    import design
    import fit
    import people
    import wardrobe as W
    from garments import BUILDERS
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    check(set(WORN) == {k for k in BUILDERS if not k.startswith("muslin")}, "every garment but the fitting muslins can be worn (%d)" % len(WORN))
    on, off = [], []
    for k in ("sport_coat", "shirt", "jeans", "tee", "vest"):
        on, gone = put_on(on, k)
        off += gone
    on2, gone2 = put_on(on, "winter_coat")
    on3, gone3 = put_on(on2, "dress")
    check([g for g, _ in on] == ["jeans", "tee", "shirt", "vest", "sport_coat"] and not off and gone2 == ["sport_coat"] and set(gone3) == {"jeans", "shirt"}
          and [g for g, _ in on3] == ["tee", "dress", "vest", "winter_coat"], "whatever the order they are put on in, a coat is over the vest over the shirt; a dress "
          "takes the place of shirt and jeans, one coat that of the other")
    raw = json.load(open(os.path.join(HERE, "..", "models", "mens_sample.json"), encoding="utf-8"))
    design.new_version(raw, "shirt", "Work", copy_of=None)
    design.store(raw, "shirt", dict(design.defaults("shirt"), chest_pocket=False), [], version="Work")
    design.select_version(raw, "shirt", None)
    code = {g: fit.measurement_code(design.stamp_cfg(raw, g)) for g in ("shirt", "jeans")}
    data = write(raw, [["jeans", ""], ["shirt", "Work"]], {"Town": [["jeans", ""], ["shirt", "Work"], ["shirt", ""], ["nothing", ""]], "Old": [["shirt", "no more"]]})
    now, kept = read(data)
    check(now == [["jeans", ""], ["shirt", "Work"]] and kept["Old"] == [["shirt", ""]] and [g for g, _ in kept["Town"]] == ["jeans", "shirt"] and read({"outfits": 3}) == ([], {}),
          "outfits are read back; a design that is gone becomes the chosen one, what cannot be worn is left out, and so is nonsense")
    check(code == {g: fit.measurement_code(design.stamp_cfg(data, g)) for g in code} and design.current_version(dressed(data, now), "shirt") == "Work"
          and design.current_version(data, "shirt") is None, "an outfit does not date the prints, and wearing a design in it does not choose that design elsewhere")
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "a.json")
        people.write(path, raw)
        back = people.update(path, "outfits", data)
        check(people.read(path)["outfits"] == data["outfits"] and back["design"] == raw["design"], "they are saved with the person, and nothing else is")
    part, guessed = measured({k: v for k, v in raw.items() if k not in ("sleeve", "inseam")})
    check(set(guessed) == {"sleeve", "inseam"} and abs(part["inseam"] - raw["inseam"]) < 60, "missing measurements are worked out and named: inside leg %.0f mm (measured: %.0f)" % (
        part["inseam"], raw["inseam"]))

    # a wide sleeve under a narrow one, open in front: pressed under it, seen in the opening, not drawn deep below it
    skin, wide, coat = _tube(60.0, 0, 600), _tube(lambda y: 90 + 40 * np.sin(y / 60.0), 0, 600), _tube(100.0, 100, 500, gap=1.2)
    (b, bt), (w, wt), (c, ct) = layer([skin, wide, coat])
    r, ang, y = np.hypot(w[:, 0], w[:, 2]), np.abs(np.arctan2(w[:, 0], w[:, 2])), w[:, 1]
    below, beside = (ang > 0.75) & (y > 110) & (y < 490), (ang < 0.1) & (y > 200) & (y < 400)
    was = np.hypot(wide[0][:, 0], wide[0][:, 2])
    deep = (ang > 1.4) & (y > 180) & (y < 420)
    drawn = np.isin(np.arange(len(w)), wt)
    check(r[below].max() < 100.0 - 0.7 * UNDER and (c == coat[0]).all() and len(ct) == len(coat[2]) and np.abs(r - was)[beside].max() < 25 and np.abs(r - was)[y < 40].max() < 25,
          "cloth that is wider than the garment over it is pressed under it (%.1f of 100 mm), keeps its shape in the open front, and the outer one does not move" % r[below].max())
    check(not drawn[deep].any() and drawn[beside].all() and drawn[y < 80].all(), "what lies deep below is not drawn (%d of %d triangles are), what shows at the edges is" % (len(wt), len(wide[2])))

    # a coat with a flap that stands off it: beside the flap's edge what is below must be under the coat, not just under the flap
    flap = _tube(135.0, 200, 400, gap=2 * np.pi - 1.0)
    turned = lambda q: q * [-1.0, 1.0, -1.0]                  # (to the front: the gap of _tube is there)
    full, closed = _tube(125.0, 0, 600), _tube(100.0, 100, 500)
    out_ = np.vstack([closed[1], turned(flap[1])])
    both_ = (np.vstack([closed[0], turned(flap[0])]), out_, np.vstack([closed[2], flap[2] + len(closed[0])]), np.arange(len(out_)), out_, np.r_[closed[5], flap[5]])
    (_, _), (w, wt), _ = layer([skin, full, both_])
    see = np.unique(wt)
    r = np.hypot(w[see, 0], w[see, 2])[(w[see, 1] > 110) & (w[see, 1] < 490)]
    check(len(r) > 50 and r.max() < 100.0, "a full skirt under a coat with a flap that stands 35 mm off it is under the coat, not between the two (%.0f of 100 mm)" % r.max(initial=0.0))

    # a picture nobody waits for any more ends at the next look, not when it is done
    asked = []
    layer([skin, wide, coat], lambda: asked.append(1) or True)
    looks, ended = len(asked), []
    for n in (1, looks // 2, looks):
        asked.clear()
        try:
            layer([skin, wide, coat], lambda: asked.append(1) or len(asked) < n)
        except Late:
            ended.append(len(asked) == n)
    check(looks >= 6 and ended == [True] * 3, "layers that are not wanted any more are left at once (asked %d times on the way)" % looks)

    # two real ones
    worn = [["pants", ""], ["shirt", "Work"], ["vest", ""]]
    got = drape_worn(data, worn, 3)
    whole, each, skin = together([s for s, _ in got], got[0][1])
    out = {"%s under the %s" % (each[a]["key"], each[b]["key"]): left_outside(each[a], each[b]) for a in range(3) for b in range(a + 1, 3)}
    check(all(n <= 0.004 * of for n, of in out.values()), "trousers, a shirt and a vest worn together: points of cloth outside the garment over them: %s" % ", ".join(
        "%s %d of %d" % (k, n, of) for k, (n, of) in out.items()))
    lady = json.load(open(os.path.join(HERE, "..", "models", "womens_sample.json"), encoding="utf-8"))
    lady["design"] = {"dress": {"options": {"shape": "waist_gathered", "sleeves": "puff", "collar": "flat"}}}
    got2 = drape_worn(lady, [["dress", ""], ["winter_coat", ""], ["sport_coat", ""]], 3)
    through = {}
    for coat_ in (1, 2):
        _, two, _ = together([got2[0][0], got2[coat_][0]], got2[0][1])
        through[two[1]["key"]] = shows_through(*two)
    through.update(("%s, %s" % (each[a]["key"], each[b]["key"]), shows_through(each[a], each[b])) for a, b in ((0, 1), (0, 2), (1, 2)))
    check(max(through.values()) < 15.0, "a gathered skirt and puff sleeves stay under a coat, seen from outside: %s" % ", ".join("%s %.0f cm2" % q for q in through.items()))
    names = {p["name"] for p in whole["panels"]}
    check(names == {"pants", "shirt", "vest"} and whole["tri"].max() < len(whole["pos"]) and whole["piece"].max() < len(whole["panels"])
          and sum(len(s["shown"]) for s in each) == len(whole["tri"]) < sum(len(s["tri"]) for s, _ in got) and len(whole["gap"]) == len(whole["pos"]),
          "one picture of all three: %d of their %d triangles are drawn" % (len(whole["tri"]), sum(len(s["tri"]) for s, _ in got)))

    import view3d
    with tempfile.TemporaryDirectory() as d:
        there = view3d.read_glb(view3d.glb(os.path.join(d, "o.glb"), [("body", skin["pos"], skin["nor"], skin["tri"], (0.8, 0.7, 0.6)), ("all", whole["pos"], whole["nor"], whole["tri"], (0, 0.5, 1))]))
    check([q[0] for q in there] == ["body", "all"] and all(np.abs(P[T] - want["pos"][want["tri"]]).max() < 0.01 for (_, P, T, _), want in zip(there, (skin, whole))),
          "as a .glb file and back: every triangle where it was")

    m = fit.numeric(data)
    with tempfile.TemporaryDirectory() as d:
        page = open(list_for(data, m, [["tee", ""], ["shirt", "Work"], ["pants", ""]], os.path.join(d, "l", "list.html"), "A & B", "in"), encoding="utf-8").read()
    Gs = [W.build_garment(g, dressed(data, now), m) for g in ("shirt", "pants")]
    buy = [W.notions_to_buy(G, W.garment_layouts(G)) for G in Gs]
    both = [q for q, h in notions([("a", buy[0]), ("b", buy[1])]) if q[1] > 1]
    want = {html.escape(x) for words in buy for x in words}
    twice = {g: [n for n in W.notions_to_buy(G, W.garment_layouts(G)) if re.match(r"[\d.]+ m .*(interfacing|pocketing)", n)] for g in BUILDERS for G in [W.build_garment(g, raw, m)]}
    check(not any(twice.values()) and any("pocketing" in n for n in Gs[1].notions), "no cloth of the fabric table comes back among the notions with another length (%s)" % (
        {g: n for g, n in twice.items() if n} or "all %d garments" % len(twice)))
    import lengths
    check("A &amp; B" in page and "(Work)" in page and page.count("<tr>") >= 5 and all(html.escape(lengths.in_inches(html.unescape(x))) in page for x in want)
          and page.count("<ul>") == page.count("</ul>"), "one shopping list: every cloth, every notion of each garment, %d of them needed by both of two garments and listed once" % len(both))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("garments", nargs="*", help=", ".join(WORN))
    ap.add_argument("--measurements", default=os.path.join(HERE, "..", "models", "mens_sample.json"))
    ap.add_argument("--out", help="a picture (.png) or a 3D file (.glb) of them worn together")
    ap.add_argument("--list", help="the shopping list (.html)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    odd = [g for g in a.garments if g not in WORN]
    if odd or not a.garments:
        ap.error("no such garment: %s" % ", ".join(odd) if odd else "say what is worn")
    import design
    import wardrobe as W
    raw, m = W.load_measurements(a.measurements)
    worn = []
    for g in a.garments:
        worn, off = put_on(worn, g, design.current_version(raw, g) or "")
        for x in off:
            print("%s takes the place of %s" % (g, x))
    if a.list:
        print(list_for(raw, m, worn, a.list))
    if a.out:
        import pane3d
        import trim3d
        import view3d
        got = drape_worn(raw, worn)
        body = next((b for s, b in got if any(p["name"] == "HOOD" for p in s["panels"])), got[0][1])
        whole, each, skin = together([s for s, _ in got], body)
        colour = {g: pane3d.PALETTE[i % len(pane3d.PALETTE)] for i, (g, _) in enumerate(worn)}
        data, items = dressed(raw, worn), []
        for s in each:
            c = pane3d.Cloth(s)
            items += shown_items(c, s["shown"], trim3d.Trim(W.build_garment(s["key"], data, m)).items(c, lambda n, s=s: colour[s["key"]]))
        own = np.array([p["name"] for p in whole["panels"]])[whole["piece"][whole["tri"][:, 0]]]
        parts = [("body", skin["pos"], skin["nor"], skin["tri"], pane3d.SKIN_RGB)] + [(g, whole["pos"], whole["nor"], whole["tri"][own == g], colour[g]) for g, _ in worn] + [
            ("details %d" % i, *q) for i, q in enumerate(view3d.by_colour(items))]
        if a.out.lower().endswith(".glb"):
            view3d.glb(a.out, parts)
        else:
            view3d.picture(a.out, parts)
        print(a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
