#!/usr/bin/env python3
"""
design.py — a person's own design of a garment: which details it has, and hand edits to the
outlines. Both live in the person's file next to the measurements:

    "design": {
      "vest": {
        "options": {"collar": "none", "closure": "buttons", "buttons": 6, "chest_pocket": false},
        "edits":   [{"piece": "FRONT", "at": [312.0, 690.0], "d": [0.0, 25.0], "r": 120.0}]
      }
    }

OPTIONS    what can be switched per garment: collar style, zip or buttons and how many,
           each pocket and its flaps, sleeve length, belt loops, storm flap, drawstring ...
           Every garment has some (the three fitting muslins have none). The builders in
           garments.py / coats.py / womens.py read them with design.opts(m, key): pieces,
           placement marks, notions, seam checks and sewing steps all follow
           (drafting.Garment.feature takes an optional detail out again cleanly).
edits      "handles" on a piece's seam line: the point `at` (piece mm, on the outline as
           drafted) is moved by `d`, and the outline within `r` mm along the seam follows
           smoothly (cosine falloff), so a pulled point makes a fair curve, not a spike.
           Points on a PLACE ON FOLD edge only slide along the fold, so the fold stays
           straight. The seam allowance, notches and edge names ride along.
link       (default on; "link": false turns it off) the edge a moved edge is SEWN TO moves
           the same way on its own piece, so the seam still fits: front side seam -> back
           side seam, front edge -> facing, shoulder -> shoulder, inseam -> inseam ...
           (seam_pairs / linked_edits). Seams of three or more edges (a collar on a
           neckline, a sleeve in an armhole) are not moved automatically: they get a note.

apply_edits() also compares every edited edge with its drafted length and says which
other edges it is sewn to, so a changed side seam is not forgotten on the other piece.
designer.py is the window that edits all this with the mouse.
"""
import copy
import math

import numpy as np

# (key, label, kind, default, extra)   kind: choice -> extra = [(value, label)],
#                                            int -> extra = (lo, hi), bool -> extra = None
# a 5th item of extra "when" dicts is kept simple: WHEN[garment][key] = (other key, value)
OPTIONS = {
    "vest": [
        ("collar", "Collar", "choice", "stand",
         [("stand", "Stand-up collar"), ("point", "Point collar (folds over)"),
          ("none", "No collar (faced neckline)")]),
        ("closure", "Front closure", "choice", "zip",
         [("zip", "Separating zip"), ("buttons", "Buttons")]),
        ("buttons", "Buttons", "int", 5, (3, 9)),
        ("lower_pockets", "Lower patch pockets", "bool", True, None),
        ("flaps", "Flaps on the lower pockets", "bool", True, None),
        ("chest_pocket", "Chest pocket", "bool", True, None),
    ],
    "jacket": [
        ("collar", "Collar", "choice", "point",
         [("point", "Point collar (folds over)"), ("stand", "Stand-up collar"),
          ("none", "No collar (faced neckline)")]),
        ("buttons", "Buttons", "int", 6, (4, 9)),
        ("lower_pockets", "Lower patch pockets", "bool", True, None),
        ("chest_pocket", "Chest pocket", "bool", True, None),
    ],
}
_SLEEVES = [("short", "Short sleeves"), ("long", "Long sleeves")]
_W_SLEEVES = [("short", "Short sleeves"), ("three_quarter", "Three-quarter sleeves")]
_TROUSERS = [
    ("back_pockets", "Back welt pockets", "bool", True, None),
    ("belt_loops", "Belt loops", "bool", True, None),
]
_WORK_COAT = [
    ("chest_pockets", "Chest pockets", "bool", True, None),
    ("chest_flaps", "Flaps on the chest pockets", "bool", True, None),
    ("lower_pockets", "Lower patch pockets", "bool", True, None),
    ("storm_flap", "Storm flap over the zip", "bool", True, None),
]
OPTIONS.update({
    "tee": [
        ("sleeves", "Sleeves", "choice", "short", _SLEEVES),
        ("chest_pocket", "Chest pocket", "bool", False, None),
    ],
    "shirt": [
        ("collar", "Collar", "choice", "classic",
         [("classic", "Collar on a stand"), ("band", "Band collar (stand only)")]),
        ("sleeves", "Sleeves", "choice", "long",
         [("long", "Long sleeves with cuffs"), ("short", "Short sleeves")]),
        ("chest_pocket", "Chest pocket", "bool", True, None),
    ],
    "pants": list(_TROUSERS),
    "shorts": list(_TROUSERS),
    "sport_coat": [
        ("chest_pocket", "Chest welt pocket", "bool", True, None),
        ("flaps", "Flaps on the hip pockets", "bool", True, None),
    ],
    "winter_coat": [
        ("lower_pockets", "Lower patch pockets", "bool", True, None),
        ("flaps", "Flaps on the lower pockets", "bool", True, None),
        ("storm_flap", "Storm flap over the zip", "bool", True, None),
    ],
    "summer_jacket": [
        ("collar", "Collar", "choice", "point",
         [("point", "Point collar (folds over)"), ("none", "No collar (faced neckline)")]),
        ("pockets", "Welt pockets", "bool", True, None),
    ],
    "work_coat": list(_WORK_COAT),
    "work_coat_hood": list(_WORK_COAT),
    "pajamas": [
        ("buttons", "Buttons", "int", 5, (4, 7)),
        ("chest_pocket", "Chest pocket", "bool", True, None),
    ],
    "skirt": [("pockets", "In-seam pockets", "bool", True, None)],
    "blouse": [("sleeves", "Sleeves", "choice", "short", _W_SLEEVES)],
    "dress": [
        ("sleeves", "Sleeves", "choice", "short", _W_SLEEVES),
        ("patch_pockets", "Patch pockets at the hip", "bool", False, None),
    ],
    "womens_pants": [("drawstring", "Drawstring (with the elastic)", "bool", True, None)],
})
WHEN = {"vest": {"buttons": ("closure", "buttons"), "flaps": ("lower_pockets", True)},
        "winter_coat": {"flaps": ("lower_pockets", True)},
        "work_coat": {"chest_flaps": ("chest_pockets", True)},
        "work_coat_hood": {"chest_flaps": ("chest_pockets", True)}}

MAX_MOVE = 200.0      # mm: a handle is never moved further than this
MIN_R, MAX_R = 5.0, 600.0
STALE = 30.0          # mm: an edit whose anchor is further than this from the outline is skipped
DENSE = 10.0          # mm: edited outlines are resampled to at most this between points


def defaults(garment):
    return {k: d for k, _, _, d, _ in OPTIONS.get(garment, [])}


def clean_options(garment, given):
    """Defaults overlaid with the valid part of `given`."""
    out = defaults(garment)
    for k, _, kind, d, extra in OPTIONS.get(garment, []):
        if k not in (given or {}):
            continue
        v = given[k]
        if kind == "bool":
            out[k] = bool(v)
        elif kind == "int":
            try:
                out[k] = max(extra[0], min(extra[1], int(v)))
            except (TypeError, ValueError):
                pass
        elif v in [c for c, _ in extra]:
            out[k] = v
    return out


def clean_edits(edits):
    out = []
    for e in edits or []:
        try:
            at = [float(e["at"][0]), float(e["at"][1])]
            d = [float(e["d"][0]), float(e["d"][1])]
            r = max(MIN_R, min(MAX_R, float(e.get("r", 80.0))))
            n = math.hypot(*d)
            if n > MAX_MOVE:
                d = [d[0] * MAX_MOVE / n, d[1] * MAX_MOVE / n]
            out.append({"piece": str(e["piece"]), "at": at, "d": d, "r": r})
        except (KeyError, TypeError, ValueError, IndexError):
            continue
    return out


def for_garment(cfg, garment):
    """{'options': {...}, 'edits': [...]} of a person's file for one garment (cleaned)."""
    d = ((cfg or {}).get("design") or {}).get(garment) or {}
    return {"options": clean_options(garment, d.get("options")), "edits": clean_edits(d.get("edits")),
            "link": d.get("link", True) is not False}


def store(cfg, garment, options, edits, link=True):
    """Write a garment's design into a person's data (in place); defaults are not stored."""
    dflt = defaults(garment)
    opts = {k: v for k, v in clean_options(garment, options).items() if v != dflt.get(k)}
    edits = [e for e in clean_edits(edits) if math.hypot(*e["d"]) >= 0.05]
    allg = dict((cfg.get("design") or {}))
    if opts or edits:
        allg[garment] = {}
        if opts:
            allg[garment]["options"] = opts
        if edits:
            allg[garment]["edits"] = [dict(piece=e["piece"], at=[round(v, 1) for v in e["at"]],
                                           d=[round(v, 1) for v in e["d"]], r=round(e["r"], 1))
                                      for e in edits]
            if not link:
                allg[garment]["link"] = False
    else:
        allg.pop(garment, None)
    if allg:
        cfg["design"] = allg
    else:
        cfg.pop("design", None)
    return cfg


def opts(m, garment):
    """The design options a builder drafts with (defaults unless build_garment put a
    person's design in m['_design'])."""
    return clean_options(garment, ((m.get("_design") or {}).get("options")))


def describe(garment, options):
    """Short text of what differs from the standard design, for logs and the stamp."""
    dflt, out = defaults(garment), []
    for k, label, kind, d, extra in OPTIONS.get(garment, []):
        v = options.get(k, d)
        cond = WHEN.get(garment, {}).get(k)
        if cond and options.get(cond[0]) != cond[1]:
            continue
        if v == d:
            continue
        if kind == "bool":
            out.append(("with " if v else "no ") + label.lower())
        elif kind == "int":
            out.append("%d %s" % (v, label.lower()))
        else:
            out.append("%s: %s" % (label.lower(), dict(extra)[v].lower()))
    return out


# ------------------------------------------------------------------ outline edits

def _densify(pc):
    """Resample the seam so no segment is longer than DENSE (SA and edge name kept)."""
    seam, sa, edges = [], [], []
    n = len(pc.seam)
    for i in range(n):
        a, b = pc.seam[i], pc.seam[(i + 1) % n]
        k = max(1, int(math.ceil(math.hypot(*(b - a)) / DENSE)))
        for j in range(k):
            seam.append(a + (b - a) * j / k)
            sa.append(pc.sa[i])
            edges.append(pc.edges[i])
    pc.seam, pc.sa, pc.edges = seam, sa, edges


def _insert(pc, at):
    """Make the point of the seam nearest to `at` a vertex, so a handle moves exactly."""
    at = np.asarray(at, float)
    n = len(pc.seam)
    best = None
    for i in range(n):
        a, b = pc.seam[i], pc.seam[(i + 1) % n]
        ab = b - a
        L2 = float(ab @ ab)
        t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, float((at - a) @ ab) / L2))
        q = a + ab * t
        d = math.hypot(*(q - at))
        if best is None or d < best[0]:
            best = (d, i, t, q)
    d, i, t, q = best
    L = math.hypot(*(pc.seam[(i + 1) % n] - pc.seam[i]))
    if d > STALE or t * L < 0.3 or (1 - t) * L < 0.3:
        return
    pc.seam.insert(i + 1, q)
    pc.sa.insert(i + 1, pc.sa[i])
    pc.edges.insert(i + 1, pc.edges[i])


def _fold_dir(pc, p):
    """Unit direction of the fold edge p lies on, or None."""
    for a, b in pc.fold:
        a, b = np.asarray(a, float), np.asarray(b, float)
        L = math.hypot(*(b - a))
        if L < 1e-6:
            continue
        u = (b - a) / L
        t = float((p - a) @ u)
        if -0.5 <= t <= L + 0.5 and abs(float((p - a) @ np.array([-u[1], u[0]]))) < 0.5:
            return u
    return None


def displacement(pc, edits):
    """Per-vertex displacement (n x 2) of pc's (already dense) seam under `edits`, and the
    edits that no longer find the outline."""
    seam = np.array(pc.seam)
    n = len(seam)
    seg = np.hypot(*(np.roll(seam, -1, axis=0) - seam).T)
    cum = np.concatenate([[0.0], np.cumsum(seg)])           # cum[i] = arc length to vertex i
    total = cum[-1]
    disp = np.zeros((n, 2))
    stale = []
    for e in edits:
        at = np.array(e["at"])
        dist = np.hypot(*(seam - at).T)
        i0 = int(np.argmin(dist))
        if dist[i0] > STALE:
            stale.append(e)
            continue
        arc = np.abs(cum[:n] - cum[i0])
        arc = np.minimum(arc, total - arc)
        w = np.where(arc < e["r"], 0.5 * (1 + np.cos(np.pi * arc / e["r"])), 0.0)
        disp += w[:, None] * np.array(e["d"])[None, :]
    for i in range(n):
        if disp[i, 0] or disp[i, 1]:
            u = _fold_dir(pc, seam[i])
            if u is not None:
                disp[i] = u * float(disp[i] @ u)
    return disp, stale


def seam_pairs(G):
    """{(piece name, edge): [(piece name, edge)]}: edges sewn to each other one to one. Taken
    from the sewing steps: a group of exactly two edges whose drafted lengths agree within
    4% (two hems worked in one step are in a group together but are not sewn to each other)."""
    names = {pc.name: pc for pc in G.pieces}
    out = {}
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            if len(mem) != 2:
                continue
            a, b = mem
            La, Lb = names[a[0]].edge_len(a[1]), names[b[0]].edge_len(b[1])
            if min(La, Lb) < 20 or abs(La - Lb) > 0.04 * max(La, Lb):
                continue
            if b not in out.setdefault(a, []):
                out[a].append(b)
            if a not in out.setdefault(b, []):
                out[b].append(a)
    return out


def _on_run(pc, edge, p):
    """The run of `edge` nearest to p: (run index, run, arc position of p's foot, distance)."""
    best = None
    for k, run in enumerate(pc.edge_runs(edge)):
        acc = 0.0
        for i in range(len(run) - 1):
            a, b = run[i], run[i + 1]
            ab = b - a
            L = math.hypot(*ab)
            t = 0.0 if L < 1e-9 else max(0.0, min(1.0, float((p - a) @ ab) / (L * L)))
            d = math.hypot(*(a + ab * t - p))
            if best is None or d < best[3]:
                best = (k, run, acc + t * L, d)
            acc += L
    return best


def _frame(pc, run, s, L):
    """Unit tangent (along the run) and outward normal of the seam at arc position s."""
    from drafting import point_at, signed_area
    t = point_at(run, min(L, s + 3.0)) - point_at(run, max(0.0, s - 3.0))
    t = t / max(math.hypot(*t), 1e-9)
    sgn = 1.0 if signed_area(pc.seam) > 0 else -1.0
    return t, sgn * np.array([t[1], -t[0]])


class _Arc:
    """Arc-length positions round a piece's (closed) seam line."""

    def __init__(self, pc):
        self.pts = np.array(pc.seam)
        seg = np.hypot(*(np.roll(self.pts, -1, axis=0) - self.pts).T)
        self.cum = np.concatenate([[0.0], np.cumsum(seg)])
        self.total = float(self.cum[-1])

    def pos(self, p):
        a = self.pts
        ab = np.roll(a, -1, axis=0) - a
        L2 = np.maximum((ab * ab).sum(axis=1), 1e-12)
        t = np.clip(((p - a) * ab).sum(axis=1) / L2, 0.0, 1.0)
        d = np.hypot(*(a + ab * t[:, None] - p).T)
        i = int(np.argmin(d))
        return float(self.cum[i] + t[i] * (self.cum[i + 1] - self.cum[i]))

    def at(self, s):
        s = s % self.total
        i = int(np.searchsorted(self.cum, s, side="right") - 1)
        i = max(0, min(len(self.pts) - 1, i))
        a, b = self.pts[i], self.pts[(i + 1) % len(self.pts)]
        L = self.cum[i + 1] - self.cum[i]
        return a + (b - a) * ((s - self.cum[i]) / L if L > 1e-9 else 0.0)

    def gap(self, s0, s1):
        """Shortest way round from s0 to s1: (distance, +1 forward / -1 backward)."""
        f = (s1 - s0) % self.total
        return (f, 1) if f <= self.total - f else (self.total - f, -1)


def linked_edits(G, edits):
    """The edits that follow from `edits` on the edges they are sewn to (seam_pairs), so both
    sides of a seam move together and still fit: the same place along the partner edge, the
    same reach, the move turned into the partner's own directions (along the seam stays
    along the seam, outward stays outward). Two edges drawn on the very same line (a front
    and its facing, a lining and the facing it joins) get the identical move.
    A point also pulls the edges NEXT to the one it is on, as far as its reach goes round the
    corner; the partners of those edges get a point the same distance beyond their own
    corner, so they bend the same way. Followed on through further seams (front edge ->
    facing -> lining). Call BEFORE the outlines are moved."""
    from drafting import plen, point_at
    names = {pc.name: pc for pc in G.pieces}
    pairs = seam_pairs(G)
    arcs = {}
    arc = lambda pc: arcs.setdefault(pc.name, _Arc(pc))
    out = []
    for src, e0 in enumerate(edits):
        if e0["piece"] not in names:
            continue
        seen = set()
        made = [(e0["piece"], np.array(e0["at"]))]
        queue = [e0]

        def derive(e, pc, edge, opc, oedge, at2, tA, nA, tB, nB, coincide, near):
            if any(n_ == opc.name and math.hypot(*(at2 - q)) < near for n_, q in made):
                return
            d = np.array(e["d"])
            d2 = d if coincide else tB * float(d @ tA) + nB * float(d @ nA)
            e2 = {"piece": opc.name, "at": [float(at2[0]), float(at2[1])],
                  "d": [float(d2[0]), float(d2[1])], "r": e["r"], "from": src}
            made.append((opc.name, at2))
            out.append(e2)
            queue.append(e2)

        while queue:
            e = queue.pop(0)
            pc = names[e["piece"]]
            at = np.array(e["at"])
            A = arc(pc)
            sH = A.pos(at)
            on, reach = [], []
            for edge in pc.edge_names():
                if (pc.name, edge) not in pairs:
                    continue
                runs = pc.edge_runs(edge)
                hit = _on_run(pc, edge, at)
                if hit and hit[3] < 1.0:
                    on.append((edge, hit[0], hit[1], hit[2], len(runs)))
                    continue
                for k, run in enumerate(runs):       # reached round a corner?
                    ends = [(A.gap(sH, A.pos(run[0]))[0], 0), (A.gap(sH, A.pos(run[-1]))[0], 1)]
                    a0, end = min(ends)
                    if a0 < 0.9 * e["r"]:
                        reach.append((edge, k, run, a0, end, len(runs)))
            for edge, k, run, s, nruns in on:
                seen.add((pc.name, edge))
                L = plen(run)
                if L < 1e-6:
                    continue
                tA, nA = _frame(pc, run, s, L)
                for oname, oedge in pairs[(pc.name, edge)]:
                    if (oname, oedge) in seen:
                        continue
                    seen.add((oname, oedge))
                    opc = names[oname]
                    oruns = opc.edge_runs(oedge)
                    if not oruns:
                        continue
                    orun = oruns[k] if len(oruns) == nruns else max(oruns, key=plen)
                    Lo = plen(orun)
                    same = (math.hypot(*(run[0] - orun[0])) + math.hypot(*(run[-1] - orun[-1])) <=
                            math.hypot(*(run[0] - orun[-1])) + math.hypot(*(run[-1] - orun[0])))
                    so = (s / L if same else 1 - s / L) * Lo
                    at2 = point_at(orun, so)
                    tB, nB = _frame(opc, orun, so, Lo)
                    derive(e, pc, edge, opc, oedge, at2, tA, nA, tB if same else -tB, nB,
                           math.hypot(*(at2 - at)) < 2.0 and abs(Lo - L) < 2.0, 2.0)
            for edge, k, run, a0, end, nruns in reach:
                L = plen(run)
                if L < 1e-6:
                    continue
                for oname, oedge in pairs[(pc.name, edge)]:
                    if (oname, oedge) in seen:
                        continue
                    seen.add((oname, oedge))
                    opc = names[oname]
                    oruns = opc.edge_runs(oedge)
                    if not oruns:
                        continue
                    orun = oruns[k] if len(oruns) == nruns else max(oruns, key=plen)
                    Lo = plen(orun)
                    same = (math.hypot(*(run[0] - orun[0])) + math.hypot(*(run[-1] - orun[-1])) <=
                            math.hypot(*(run[0] - orun[-1])) + math.hypot(*(run[-1] - orun[0])))
                    oend = end if same else 1 - end
                    C, C2 = run[-1 if end else 0], orun[-1 if oend else 0]
                    # directions at the corner, pointing INTO each edge
                    tA, nA = _frame(pc, run, L if end else 0.0, L)
                    tB, nB = _frame(opc, orun, Lo if oend else 0.0, Lo)
                    tA, tB = (-tA if end else tA), (-tB if oend else tB)
                    B = arc(opc)
                    sC = B.pos(C2)
                    inside = B.pos(point_at(orun, Lo - min(5.0, Lo / 2) if oend else min(5.0, Lo / 2)))
                    away = -B.gap(sC, inside)[1]
                    at2 = B.at(sC + away * a0)
                    derive(e, pc, edge, opc, oedge, at2, tA, nA, tB, nB,
                           math.hypot(*(C - C2)) < 2.0 and abs(Lo - L) < 2.0, max(2.0, 0.5 * e["r"]))
    return out


def apply_edits(G, edits, link=True):
    """Move the outlines of G's pieces as the edits say; with link, the edges they are sewn
    to follow (linked_edits; kept in G.design_linked). Returns the warnings (text): seams
    that no longer match the edge they are sewn to, and edits that could not be applied.
    Also sets G.design_notes (the same warnings) and G.design_info (every edge whose
    length changed, old and new)."""
    edits = clean_edits(edits)
    G.design_linked = linked_edits(G, edits) if link else []
    edits = edits + G.design_linked
    notes, info = [], []
    by_piece = {}
    for e in edits:
        by_piece.setdefault(e["piece"], []).append(e)
    names = {pc.name: pc for pc in G.pieces}
    for name in by_piece:
        if name not in names:
            notes.append("An outline edit for %s was skipped: this design has no such piece." % name)
    before = {(pc.name, e): pc.edge_len(e) for pc in G.pieces for e in pc.edge_names()}
    for name, es in by_piece.items():
        pc = names.get(name)
        if pc is None:
            continue
        _densify(pc)
        for e in es:
            _insert(pc, e["at"])
        orig = np.array(pc.seam)
        disp, stale = displacement(pc, es)
        if stale:
            notes.append("%d outline edit(s) on %s were skipped: the outline there has changed "
                         "(measurements or design options)." % (len(stale), pc.ref))
        pc.seam0 = [orig[i] for i in range(len(orig))]      # as drafted, same indices (designer.py)
        pc.seam = [orig[i] + disp[i] for i in range(len(orig))]
        moved = []
        for p, letter, double in pc.notches:
            i = int(np.argmin(np.hypot(*(orig - p).T)))
            moved.append((p + disp[i], letter, double))
        pc.notches = moved
        fold = []
        for a, b in pc.fold:
            ia = int(np.argmin(np.hypot(*(orig - a).T)))
            ib = int(np.argmin(np.hypot(*(orig - b).T)))
            fold.append((np.asarray(a, float) + disp[ia], np.asarray(b, float) + disp[ib]))
        pc.fold = fold
        pc.refresh()
        pc.edited = True
    after = {(pc.name, e): pc.edge_len(e) for pc in G.pieces for e in pc.edge_names()}
    changed = {k for k in before if abs(after[k] - before[k]) >= 1.5}
    for pc in G.pieces:
        for e in pc.edge_names():
            if (pc.name, e) in changed:
                info.append("%s %s: %.0f mm (drafted %.0f)" % (pc.ref, e, after[(pc.name, e)],
                                                               before[(pc.name, e)]))
    # seams: two edges sewn together must still differ by what they were drafted to differ
    # (ease); with three or more in a seam (collar to front + back neck) just say so
    seen = set()
    for st in G.steps:
        for grp in st["sew"]:
            mem = list(dict.fromkeys((pc.name, e) for pc, e in grp))
            key = tuple(sorted(mem))
            if len(mem) < 2 or key in seen or not any(k in changed for k in mem):
                continue
            seen.add(key)
            ref = lambda k: "%s %s" % (names[k[0]].ref, k[1])
            if len(mem) == 2:
                a, b = mem
                if abs(before[a] - before[b]) > 0.04 * max(before[a], before[b]):
                    continue        # worked in the same step but not sewn to each other (hems)
                off = (after[a] - after[b]) - (before[a] - before[b])
                if abs(off) >= max(2.0, 0.006 * max(after[a], after[b])):    # more than eases in unnoticed
                    lo, hi = (b, a) if off > 0 else (a, b)
                    notes.append("%s (%.0f mm) is now %.0f mm longer against %s (%.0f mm) than it was "
                                 "drafted; they are sewn together in step %d. Move one of them to "
                                 "match, or ease the difference in." % (
                                     ref(hi), after[hi], abs(off), ref(lo), after[lo], st["n"]))
            else:
                ch = [k for k in mem if k in changed]
                notes.append("%s changed length (%s); in step %d it is sewn with %s: check that they "
                             "still fit." % (
                                 " and ".join(ref(k) for k in ch),
                                 ", ".join("%+.0f mm" % (after[k] - before[k]) for k in ch), st["n"],
                                 ", ".join(ref(k) for k in mem if k not in ch) or "itself"))
    if G.design_linked:
        moved = list(dict.fromkeys(names[e["piece"]].ref for e in G.design_linked if e["piece"] in names))
        info.insert(0, "moved along with your points, so the seams still fit: " + ", ".join(moved))
    G.design_notes, G.design_info = notes, info
    return notes


def seam_points(pc):
    """Corners of a piece's seam line: where the edge name changes or the line turns more
    than 25 degrees. Natural places to grab the outline."""
    out = []
    n = len(pc.seam)
    for i in range(n):
        a, p, b = pc.seam[i - 1], pc.seam[i], pc.seam[(i + 1) % n]
        u, v = p - a, b - p
        lu, lv = math.hypot(*u), math.hypot(*v)
        if lu < 1e-6 or lv < 1e-6:
            continue
        ang = math.degrees(math.acos(max(-1.0, min(1.0, float(u @ v) / (lu * lv)))))
        if pc.edges[i - 1] != pc.edges[i] or ang > 25:
            out.append(np.asarray(p, float))
    return out


def selftest():
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import wardrobe as W
    here = os.path.dirname(os.path.abspath(__file__))
    raw, m = W.load_measurements(os.path.join(here, "..", "models", "measurements.json"))
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    def checks_pass(G):
        return all((a >= b) if tol is None else abs(a - b) <= tol for _, a, b, tol in G.checks)

    base = W.build_garment("vest", raw, m)
    n0 = len(base.pieces)
    # every combination of options drafts, passes its seam checks and refers only to real edges
    combos = 0
    for g in OPTIONS:
        keys = [o[0] for o in OPTIONS[g]]

        def walk(i, cur):
            nonlocal combos, ok
            if i == len(keys):
                r = copy.deepcopy(raw)
                store(r, g, cur, [])
                G = W.build_garment(g, r, m)
                combos += 1
                if not checks_pass(G) or not G.steps or not G.pieces:
                    ok = False
                    print("  [FAIL] %s %s" % (g, cur))
                return
            k, _, kind, d, extra = OPTIONS[g][i]
            vals = [True, False] if kind == "bool" else ([extra[0], extra[1]] if kind == "int"
                                                         else [c for c, _ in extra])
            for v in vals:
                walk(i + 1, dict(cur, **{k: v}))
        walk(0, {})
    check(ok, "%d option combinations of %d garments draft with every seam check passing" % (
        combos, len(OPTIONS)))
    r = copy.deepcopy(raw)
    store(r, "vest", {"collar": "none", "lower_pockets": False, "chest_pocket": False}, [])
    G = W.build_garment("vest", r, m)
    names = [pc.name for pc in G.pieces]
    check(len(G.pieces) == n0 - 4 and "STAND COLLAR" not in names and "LOWER POCKET" not in names,
          "vest without collar and pockets: %d pieces instead of %d" % (len(G.pieces), n0))
    check(G.stamp != base.stamp, "the stamp code changes with the design (%s vs %s)" % (
        G.stamp.split("#")[-1], base.stamp.split("#")[-1]))
    r = copy.deepcopy(raw)
    store(r, "vest", {"closure": "buttons", "buttons": 7}, [])
    G = W.build_garment("vest", r, m)
    fr = next(pc for pc in G.pieces if pc.name == "FRONT")
    check(len(fr.buttons) == 7 and len(fr.holes) == 7 and not any("zip" in n for n in G.notions),
          "vest with 7 buttons: 7 buttons + 7 buttonholes marked, no zip in the notions")
    # an outline edit: the handle point moves by d, far points stay, the fold stays straight
    fr0 = next(pc for pc in base.pieces if pc.name == "FRONT")
    bk0 = next(pc for pc in base.pieces if pc.name == "BACK")
    run = fr0.edge_runs("side")[0]
    mid = (run[0] + run[-1]) / 2
    hemc = max(bk0.seam, key=lambda p: p[1] - 10 * abs(p[0]))        # back hem at the CB fold
    r = copy.deepcopy(raw)
    store(r, "vest", {}, [{"piece": "FRONT", "at": list(mid), "d": [20, 0], "r": 150},
                          {"piece": "BACK", "at": list(hemc), "d": [30, 40], "r": 100}], link=False)
    G = W.build_garment("vest", r, m)
    fr = next(pc for pc in G.pieces if pc.name == "FRONT")
    bk = next(pc for pc in G.pieces if pc.name == "BACK")
    near = min(np.hypot(*(np.array(fr.seam) - (mid + [20, 0])).T))
    same = min(np.hypot(*(np.array(fr.seam) - fr0.seam[0]).T))
    check(near < 0.5 and same < 1e-6, "dragging the middle of the front side seam 20 mm: the point "
          "is there (%.2f mm off), the far corner did not move" % near)
    cb = [p for p in bk.seam if abs(p[0]) < 1e-6]
    check(max(p[1] for p in cb) > hemc[1] + 39 and all(abs(a[0]) < 1e-6 and abs(b[0]) < 1e-6
                                                         for a, b in bk.fold),
          "a handle on the CB fold only slides along it: the back is 40 mm longer, the fold still straight")
    check(any("FRONT side" in n and "BACK side" in n for n in G.design_notes),
          "the changed side seam is reported with the edge it is sewn to")
    for n in G.design_notes:
        print("        " + n)
    # the same move on both pieces of a seam: they still match, so no warning
    runb = bk0.edge_runs("side")[0]
    r3 = copy.deepcopy(raw)
    store(r3, "vest", {}, [{"piece": "FRONT", "at": list(mid), "d": [-15, 0], "r": 180},
                           {"piece": "BACK", "at": list((runb[0] + runb[-1]) / 2), "d": [-15, 0], "r": 180}],
          link=False)
    G3 = W.build_garment("vest", r3, m)
    check(not G3.design_notes and len(G3.design_info) == 2,
          "both side seams moved the same way: no warning, the new lengths are listed (%s)" %
          "; ".join(G3.design_info))
    # linked seams (the default): ONE point on the front side seam moves the back's too, and
    # one on the front's CF edge moves the facing's identically
    cfrun = fr0.edge_runs("cf")[0]
    cfm = (cfrun[0] + cfrun[-1]) / 2
    r4 = copy.deepcopy(raw)
    store(r4, "vest", {}, [{"piece": "FRONT", "at": list(mid), "d": [-18, 6], "r": 160},
                           {"piece": "FRONT", "at": list(cfm), "d": [-12, 0], "r": 200}])
    G4 = W.build_garment("vest", r4, m)
    p4 = {pc.name: pc for pc in G4.pieces}
    linked = sorted(e["piece"] for e in G4.design_linked)
    check(linked == ["BACK", "FRONT FACING"] and not G4.design_notes and
          abs(p4["FRONT"].edge_len("side") - p4["BACK"].edge_len("side")) < 3 and
          abs(p4["FRONT"].edge_len("cf") - p4["FRONT FACING"].edge_len("cf")) < 0.5 and
          abs(p4["BACK"].edge_len("side") - bk0.edge_len("side")) > 0.5,
          "linked seams: a point on the front side seam and one on its CF edge also move %s; no "
          "mismatch warnings (side %.0f / %.0f mm, CF %.0f / %.0f mm)" % (
              " and ".join(linked), p4["FRONT"].edge_len("side"), p4["BACK"].edge_len("side"),
              p4["FRONT"].edge_len("cf"), p4["FRONT FACING"].edge_len("cf")))
    xs = lambda pc: min(p[0] for p in pc.seam)
    check(abs(xs(p4["FRONT"]) - xs(p4["FRONT FACING"])) < 0.5 and xs(p4["FRONT"]) < -11,
          "the facing's CF edge is the front's CF edge, moved the same 12 mm")
    # every garment: a point on each two-edge seam leaves no mismatch behind
    from garments import BUILDERS
    rw, mw = W.load_measurements(os.path.join(here, "..", "models", "womens_sample.json"))
    bad, n = [], 0
    for g in BUILDERS:
        G0 = W.build_garment(g, rw, mw)
        for (pn, en), others in seam_pairs(G0).items():
            pc0 = next(pc for pc in G0.pieces if pc.name == pn)
            run = max(pc0.edge_runs(en), key=lambda r_: len(r_))
            from drafting import plen as _pl, point_at as _pa
            at = _pa(run, 0.5 * _pl(run))
            t, nrm = _frame(pc0, run, 0.5 * _pl(run), _pl(run))
            rr = copy.deepcopy(rw)
            store(rr, g, {}, [{"piece": pn, "at": list(at), "d": list(nrm * 12), "r": 120}])
            Gx = W.build_garment(g, rr, mw)
            n += 1
            # (a pull that reaches round a corner into a three-edge seam, e.g. the neckline
            # under a collar, still gets its "check that they fit" note: that is not a mismatch)
            mis = [x for x in Gx.design_notes if "longer against" in x or "skipped" in x]
            if mis or not Gx.design_linked:
                bad.append("%s %s %s: %s" % (g, pn, en, (mis or ["nothing linked"])[0][:110]))
    for b_ in bad[:8]:
        print("        " + b_)
    check(not bad, "all garments: a 12 mm outward pull on each of %d seam edges moves its partner "
          "too and leaves no two-edge seam mismatched" % n)
    area = lambda pts: abs(sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1]
                               for i in range(len(pts)))) / 2
    check(area(fr.cutline) > area(fr.seam) > area(fr0.seam), "the cut line follows the edited seam line")
    r2 = copy.deepcopy(r)
    r2["design"]["vest"]["edits"].append({"piece": "SLEEVE", "at": [0, 0], "d": [5, 5], "r": 50})
    G = W.build_garment("vest", r2, m)
    check(any("no such piece" in n for n in G.design_notes), "an edit for a piece the design no longer has is skipped and reported")
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    import sys
    sys.exit(selftest())
