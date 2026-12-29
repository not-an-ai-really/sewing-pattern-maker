#!/usr/bin/env python3
"""freeform_edit.py - vector edits to a free-form piece (IMPROVEMENTS.md, 59).

These are the geometry operations behind the board's drawing tools and the saved
pattern-making operations.  They work on `pattern_doc` pieces: a curve stays a curve when
it can, and every segment keeps its edge name and seam allowance.  Nothing here touches a
window or a garment; freeform.py stores the result as an undoable design change.
"""
import copy
import math

import numpy as np

import pattern_doc


TOL = 0.15


def _d(d):
    return pattern_doc.normalize_piece(d)


def _meta(seg, default_edge=None, default_sa=10.0):
    return {"edge": str(seg.get("edge") if seg.get("edge") is not None else (default_edge or "edge")),
            "sa": float(seg.get("sa") if seg.get("sa") is not None else default_sa)}


def _with_meta(seg, old):
    out = dict(seg)
    for k in ("edge", "sa"):
        if k in old:
            out[k] = old[k]
    return out


def _line(a, b, old=None, edge=None, sa=10.0):
    out = {"kind": "line", "to": pattern_doc.xy(b)}
    if old is not None:
        out.update(_meta(old))
    else:
        out.update(edge=str(edge or "edge"), sa=float(sa))
    return out


def _end(seg, start):
    if "to" in seg:
        return np.asarray(seg["to"], float).reshape(2)
    if seg.get("kind") == "arc" and "center" in seg:
        r = seg.get("r", seg.get("radius", 1.0))
        rx, ry = (float(r), float(r)) if isinstance(r, (int, float)) else (float(r[0]), float(r[1]))
        a = math.radians(float(seg.get("end", 0)))
        c = np.asarray(seg["center"], float).reshape(2)
        return np.array([c[0] + rx * math.cos(a), c[1] + ry * math.sin(a)])
    return np.asarray(start, float)


def canonical_path(d):
    """The piece's path with one segment per anchor and an explicit closing segment.

    Every segment carries `edge` and `sa`. An existing curve keeps its line/cubic/arc
    shape; a path without one is made from the piece's polyline.
    """
    d = _d(d)
    P = np.asarray(d["seam"], float).reshape(-1, 2)
    if not d.get("path"):
        n = len(P)
        return {"start": pattern_doc.xy(P[0]), "closed": True,
                "segments": [_line(P[i], P[(i + 1) % n], edge=d["edges"][i], sa=d["sa"][i])
                             for i in range(n)]}
    path = copy.deepcopy(d["path"])
    start = np.asarray(path.get("start", [0, 0]), float).reshape(2)
    segs = list(path.get("segments") or [])
    if not segs:
        return {"start": pattern_doc.xy(start), "closed": True, "segments": []}
    # an arc with a centre is easier to edit when its end point is explicit too
    cur = start.copy()
    for i, seg in enumerate(segs):
        end = _end(seg, cur)
        seg.setdefault("to", pattern_doc.xy(end))
        seg.setdefault("edge", d["edges"][min(i, len(d["edges"]) - 1)] if d["edges"] else "edge %d" % (i + 1))
        seg.setdefault("sa", float(d["sa"][min(i, len(d["sa"]) - 1)]) if d["sa"] else 10.0)
        cur = end
    if math.hypot(*(cur - start)) > 1e-7:
        segs.append(_line(cur, start, edge=(segs[-1].get("edge") if segs else "edge"),
                          sa=(segs[-1].get("sa", 10.0) if segs else 10.0)))
    else:
        segs[-1]["to"] = pattern_doc.xy(start)
    path["start"] = pattern_doc.xy(start)
    path["closed"] = True
    path["segments"] = segs
    return path


def anchors(d):
    """[anchor points] of a piece, one per path segment (the closing point is not repeated)."""
    path = canonical_path(d)
    segs = path["segments"]
    if not segs:
        return []
    start = np.asarray(path["start"], float).reshape(2)
    pts = [start]
    cur = start
    for seg in segs[:-1]:
        cur = _end(seg, cur)
        pts.append(cur)
    return [pattern_doc.xy(p) for p in pts]


def _path_doc(d, path):
    out = _d(d)
    out["path"] = path
    return _d(out)


def _path_start(path):
    return np.asarray(path["start"], float).reshape(2)


def _path_anchors(path):
    segs = path["segments"]
    start = _path_start(path)
    if not segs:
        return [start]
    pts = [start]
    cur = start
    for seg in segs[:-1]:
        cur = _end(seg, cur)
        pts.append(cur)
    return pts


def _set_anchors(path, pts):
    """Same segments, new anchor positions (the segment's own end moves with its anchor)."""
    path = copy.deepcopy(path)
    path["start"] = pattern_doc.xy(pts[0])
    for i, seg in enumerate(path["segments"]):
        seg["to"] = pattern_doc.xy(pts[(i + 1) % len(pts)])
    return path


def _split_cubic(seg, start, end, t):
    p0 = np.asarray(start, float)
    p3 = np.asarray(end, float)
    p1 = np.asarray(seg.get("c1", p0 + (p3 - p0) / 3), float)
    p2 = np.asarray(seg.get("c2", p0 + 2 * (p3 - p0) / 3), float)
    p01, p12, p23 = p0 + (p1 - p0) * t, p1 + (p2 - p1) * t, p2 + (p3 - p2) * t
    p012, p123 = p01 + (p12 - p01) * t, p12 + (p23 - p12) * t
    p = p012 + (p123 - p012) * t
    a = {"kind": "cubic", "c1": pattern_doc.xy(p01), "c2": pattern_doc.xy(p012), "to": pattern_doc.xy(p)}
    b = {"kind": "cubic", "c1": pattern_doc.xy(p123), "c2": pattern_doc.xy(p23), "to": pattern_doc.xy(p3)}
    return [_with_meta(a, seg), _with_meta(b, seg)]


def _as_cubic(seg, start, end):
    if seg.get("kind") == "cubic":
        return dict(seg)
    p0, p3 = np.asarray(start, float), np.asarray(end, float)
    if seg.get("kind") == "quad":
        q = np.asarray(seg.get("c", (p0 + p3) / 2), float)
        c1, c2 = p0 + 2 * (q - p0) / 3, p3 + 2 * (q - p3) / 3
    else:
        c1, c2 = p0 + (p3 - p0) / 3, p0 + 2 * (p3 - p0) / 3
    return _with_meta({"kind": "cubic", "c1": pattern_doc.xy(c1), "c2": pattern_doc.xy(c2),
                       "to": pattern_doc.xy(p3)}, seg)


def _split_segment(seg, start, end, t=0.5):
    """[segments] of seg with a new anchor at parameter t (line/cubic stay curves)."""
    t = min(0.999999, max(0.000001, float(t)))
    kind = seg.get("kind", "line")
    if kind == "line":
        q = np.asarray(start, float) + (np.asarray(end, float) - start) * t
        return [_line(start, q, seg), _line(q, end, seg)]
    if kind in ("cubic", "quad"):
        return _split_cubic(_as_cubic(seg, start, end), start, end, t)
    # an arc (or an unknown segment): keep its shape as a fine polyline and split that
    flat = pattern_doc.flatten_path({"start": start, "closed": False, "segments": [seg]}, 0.1)
    P = np.asarray(flat, float)
    if len(P) < 2:
        P = np.array([start, end], float)
    lens = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    want = t * lens[-1]
    j = int(np.clip(np.searchsorted(lens, want) - 1, 0, len(P) - 2))
    u = (want - lens[j]) / max(lens[j + 1] - lens[j], 1e-9)
    q = P[j] + (P[j + 1] - P[j]) * u
    pts = list(P[:j + 1]) + [q] + list(P[j + 1:])
    return [_line(a, b, seg) for a, b in zip(pts, pts[1:])]


def add_anchor(d, index, t=0.5):
    """The piece with one more anchor in segment `index` (0 = first anchor -> next)."""
    path = canonical_path(d)
    segs = path["segments"]
    if not segs:
        raise ValueError("this piece has no outline")
    i = int(index) % len(segs)
    a = _path_anchors(path)
    start, end = a[i], a[(i + 1) % len(a)]
    segs[i:i + 1] = _split_segment(segs[i], start, end, t)
    return _path_doc(d, path)


def _along(d, edge):
    """The longest run of a piece's edge: (path, [its segments, in order], [each segment as a fine polyline])."""
    path = canonical_path(d)
    segs, A = path["segments"], _path_anchors(path)
    n = len(segs)
    named = [i for i in range(n) if segs[i]["edge"] == edge]
    if not named:
        raise ValueError("%s has no edge %r" % (d.get("name", "the piece"), edge))
    first = [i for i in named if segs[i - 1]["edge"] != edge] or [0]            # (one edge all round starts where the outline does)
    runs = []
    for i in first:
        run = [i]
        while len(run) < n and segs[(run[-1] + 1) % n]["edge"] == edge:
            run.append((run[-1] + 1) % n)
        lines = [np.asarray(pattern_doc.flatten_path({"start": A[k], "closed": False, "segments": [segs[k]]}, 0.02), float).reshape(-1, 2) for k in run]
        runs.append((sum(_length(P) for P in lines), run, lines))
    _, run, lines = max(runs, key=lambda r: r[0])
    return path, run, lines


def _length(P):
    return float(np.hypot(*np.diff(P, axis=0).T).sum()) if len(P) > 1 else 0.0


def edge_run(d, edge, start=0.0, end=None):
    """(how long the edge is, mm; the points from start to end mm along it; the edge that lies before its beginning)."""
    path, run, lines = _along(d, edge)
    P = np.vstack([lines[0]] + [q[1:] for q in lines[1:]])
    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
    a, b = max(0.0, float(start)), s[-1] if end is None else min(float(end), s[-1])
    at = lambda v: [float(np.interp(v, s, P[:, 0])), float(np.interp(v, s, P[:, 1]))]
    return float(s[-1]), np.array([at(a)] + [list(q) for q, v in zip(P, s) if a < v < b] + [at(b)]), path["segments"][run[0] - 1]["edge"]


def name_stretch(d, edge, start, end, name):
    """The piece with the stretch from start to end mm along an edge under a name of its own; the outline stays where it is."""
    length = edge_run(d, edge)[0]
    start, end = float(start), float(end)
    if not (-0.5 <= start < end <= length + 0.5):
        raise ValueError("the stretch must lie on the edge, which is %.0f mm long" % length)
    if end - start < 10.0:
        raise ValueError("the stretch must be at least 10 mm long")
    if name in {s["edge"] for s in canonical_path(d)["segments"]}:
        raise ValueError("there is an edge called %s already" % name)
    for at in (start, end):                                   # a corner at each end, where there is none
        _path, run, lines = _along(d, edge)
        for k, P in zip(run, lines):
            here = _length(P)
            if at <= here + 1e-9 or k == run[-1]:
                if 0.5 < at < here - 0.5:
                    s = np.r_[0.0, np.cumsum(np.hypot(*np.diff(P, axis=0).T))]
                    seg = canonical_path(d)["segments"][k]
                    t = at / here
                    if seg.get("kind") in ("cubic", "quad"):              # its parameter does not run evenly along it
                        u = np.linspace(0, 1, 2001)
                        Q = _curve_at(seg, P[0], P[-1], u)
                        v = np.r_[0.0, np.cumsum(np.hypot(*np.diff(Q, axis=0).T))]
                        t = float(np.interp(at / here * v[-1], v, u))
                    d = add_anchor(d, k, t)
                break
            at -= here
    path, run, lines = _along(d, edge)
    s = 0.0
    for k, P in zip(run, lines):
        here = _length(P)
        if start - 1.0 < s and s + here < end + 1.0:
            path["segments"][k]["edge"] = str(name)
        s += here
    return _path_doc(d, path)


def _merged(prev, nxt, start, via, end):
    if prev.get("kind", "line") == "line" and nxt.get("kind", "line") == "line":
        return _line(start, end, prev)
    a = _as_cubic(prev, start, via)
    b = _as_cubic(nxt, via, end)
    out = {"kind": "cubic", "c1": a["c1"], "c2": b["c2"], "to": pattern_doc.xy(end)}
    return _with_meta(out, prev)


def delete_anchor(d, index):
    """The piece without anchor `index`; its two neighbours are joined (curves stay curves)."""
    path = canonical_path(d)
    A = _path_anchors(path)
    n = len(A)
    if n <= 3:
        raise ValueError("a piece needs at least three corners")
    i = int(index) % n
    keep = [k for k in range(n) if k != i]
    segs = path["segments"]
    new = []
    for j, a in enumerate(keep):
        b = keep[(j + 1) % len(keep)]
        if (a + 1) % n == b:
            new.append(copy.deepcopy(segs[a]))
        else:                                     # the gap left by the removed anchor
            new.append(_merged(segs[a], segs[i], A[a], A[i], A[b]))
    path["start"] = pattern_doc.xy(A[keep[0]])
    path["segments"] = new
    return _path_doc(d, path)


def move_anchor(d, index, xy):
    """Move one anchor; the handles next to it move with it, so curves do not kink."""
    path = canonical_path(d)
    A = _path_anchors(path)
    i = int(index) % len(A)
    old, new = np.asarray(A[i], float), np.asarray(xy, float).reshape(2)
    if not np.isfinite(new).all():
        raise ValueError("that point is not on the board")
    delta = new - old
    A[i] = new
    segs = path["segments"]
    if segs[i - 1].get("kind") == "cubic":
        segs[i - 1]["c2"] = pattern_doc.xy(np.asarray(segs[i - 1]["c2"], float) + delta)
    if segs[i].get("kind") == "cubic":
        segs[i]["c1"] = pattern_doc.xy(np.asarray(segs[i]["c1"], float) + delta)
    path = _set_anchors(path, A)
    return _path_doc(d, path)


def smooth_anchor(d, index):
    """A smooth anchor: the two handles lie on the tangent through its neighbours."""
    path = canonical_path(d)
    A = _path_anchors(path)
    n = len(A)
    i = int(index) % n
    prev, nxt = A[(i - 1) % n], A[(i + 1) % n]
    tangent = np.asarray(nxt, float) - np.asarray(prev, float)
    length = math.hypot(*tangent)
    if length < 1e-9:
        raise ValueError("this point has no direction")
    tangent = tangent / length
    li = math.hypot(*(A[i] - prev)) / 3.0
    lo = math.hypot(*(nxt - A[i])) / 3.0
    segs = path["segments"]
    a = _as_cubic(segs[i - 1], prev, A[i])
    b = _as_cubic(segs[i], A[i], nxt)
    a["c2"] = pattern_doc.xy(A[i] - tangent * li)
    b["c1"] = pattern_doc.xy(A[i] + tangent * lo)
    segs[i - 1], segs[i] = a, b
    return _path_doc(d, path)


def corner_anchor(d, index):
    """A corner anchor: the two segments leave it straight, not on a shared tangent."""
    path = canonical_path(d)
    A = _path_anchors(path)
    n = len(A)
    i = int(index) % n
    segs = path["segments"]
    segs[i - 1] = _line(A[(i - 1) % n], A[i], segs[i - 1])
    segs[i] = _line(A[i], A[(i + 1) % n], segs[i])
    return _path_doc(d, path)


def curve_segment(d, index, bend=20.0):
    """Turn segment `index` into a Bézier with its handles `bend` mm to the left."""
    path = canonical_path(d)
    A = _path_anchors(path)
    n = len(A)
    i = int(index) % n
    start, end = A[i], A[(i + 1) % n]
    seg = path["segments"][i]
    old = dict(seg)
    seg = _as_cubic(seg, start, end)
    v = np.asarray(end, float) - np.asarray(start, float)
    length = math.hypot(*v)
    if length < 1e-9:
        raise ValueError("this segment has no length")
    normal = np.array([-v[1], v[0]]) / length
    c1 = np.asarray(seg["c1"], float) + normal * float(bend)
    c2 = np.asarray(seg["c2"], float) + normal * float(bend)
    seg["c1"], seg["c2"] = pattern_doc.xy(c1), pattern_doc.xy(c2)
    seg.update(_meta(old))
    path["segments"][i] = seg
    return _path_doc(d, path)


def set_handle(d, index, which, xy):
    """Put one Bézier handle (which = 'c1' or 'c2') of segment `index` at xy."""
    if which not in ("c1", "c2"):
        raise ValueError("a handle is c1 or c2")
    path = canonical_path(d)
    A = _path_anchors(path)
    n = len(A)
    i = int(index) % n
    seg = _as_cubic(path["segments"][i], A[i], A[(i + 1) % n])
    seg[which] = pattern_doc.xy(xy)
    path["segments"][i] = seg
    return _path_doc(d, path)


def smooth_outline(d):
    """A closed smooth Bézier outline through the piece's anchors (for a drawn curve)."""
    path = canonical_path(d)
    A = _path_anchors(path)
    n = len(A)
    if n < 3:
        raise ValueError("a piece needs at least three corners")
    segs = path["segments"]
    for i, seg in enumerate(segs):
        p0, p3 = A[i], A[(i + 1) % n]
        c1 = p0 + (A[(i + 1) % n] - A[(i - 1) % n]) / 6.0
        c2 = p3 - (A[(i + 2) % n] - A[i]) / 6.0
        # Keep the fabric fold straight even when smoothing its neighbouring seams.
        for fold in d.get("fold", []):
            span = [fold["a"], fold["b"]]
            if all(pattern_doc.dist_to_closed(span, p) < 1e-5 for p in (p0, p3)):
                c1, c2 = (2 * p0 + p3) / 3, (p0 + 2 * p3) / 3
                break
        segs[i] = _with_meta({"kind": "cubic", "c1": pattern_doc.xy(c1),
                              "c2": pattern_doc.xy(c2), "to": pattern_doc.xy(p3)}, seg)
    return _path_doc(d, path)


def handles(d):
    """[(segment index, anchor, c1, c2, edge)] for the Bézier handles of a piece."""
    path = canonical_path(d)
    A = _path_anchors(path)
    out = []
    for i, seg in enumerate(path["segments"]):
        cubic = _as_cubic(seg, A[i], A[(i + 1) % len(A)])
        out.append((i, pattern_doc.xy(A[i]), cubic["c1"], cubic["c2"],
                    cubic.get("edge", "")))
    return out


# ------------------------------------------------------------------ whole-piece operations

def transform_doc(d, fn, rigid=False):
    """Apply a point map to a piece and everything drawn on it; curves stay curves where
    the map can take their controls (an arc becomes a fine line/curve approximation).
    rigid: moved, turned or mirrored only, so a cut line of its own goes along."""
    d = _d(d)
    point_map = fn
    def fn(p):                                               # noqa: E731 - the name the body below uses
        return np.asarray(point_map(np.asarray(p, float).reshape(2)), float).reshape(2)
    out = copy.deepcopy(d)
    if d.get("path"):
        path = canonical_path(d)
        A = _path_anchors(path)
        segs = []
        for i, seg in enumerate(path["segments"]):
            start, end = A[i], A[(i + 1) % len(A)]
            kind = seg.get("kind", "line")
            if kind == "line":
                new = _line(fn(start), fn(end), seg)
            elif kind == "cubic":
                new = _with_meta({"kind": "cubic", "c1": pattern_doc.xy(fn(seg["c1"])),
                                  "c2": pattern_doc.xy(fn(seg["c2"])),
                                  "to": pattern_doc.xy(fn(end))}, seg)
            elif kind == "quad":
                new = _with_meta({"kind": "quad", "c": pattern_doc.xy(fn(seg["c"])),
                                  "to": pattern_doc.xy(fn(end))}, seg)
            else:
                flat = pattern_doc.flatten_path({"start": start, "closed": False,
                                                 "segments": [seg]}, 0.15)
                Q = [fn(p) for p in flat]
                segs.extend(_line(a, b, seg) for a, b in zip(Q, Q[1:]))
                continue
            segs.append(new)
        path["start"] = pattern_doc.xy(fn(A[0]))
        path["segments"] = segs
        out["path"] = path
        out = _d(out)
    else:
        out["seam"] = [pattern_doc.xy(fn(p)) for p in d["seam"]]
    out["notches"] = [dict(q, at=pattern_doc.xy(fn(q["at"]))) for q in d.get("notches", [])]
    out["lines"] = [{"points": [pattern_doc.xy(fn(p)) for p in q["points"]], "style": q["style"]}
                    for q in d.get("lines", [])]
    out["texts"] = [dict(q, at=pattern_doc.xy(fn(q["at"]))) for q in d.get("texts", [])]
    out["buttons"] = [dict(q, at=pattern_doc.xy(fn(q["at"]))) for q in d.get("buttons", [])]
    out["holes"] = [{"a": pattern_doc.xy(fn(q["a"])), "b": pattern_doc.xy(fn(q["b"]))}
                    for q in d.get("holes", [])]
    out["fold"] = [{"a": pattern_doc.xy(fn(q["a"])), "b": pattern_doc.xy(fn(q["b"]))}
                   for q in d.get("fold", [])]
    out["grain"] = (None if not d.get("grain") else
                    {"a": pattern_doc.xy(fn(d["grain"]["a"])), "b": pattern_doc.xy(fn(d["grain"]["b"]))})
    if d.get("label_at"):
        out["label_at"] = pattern_doc.xy(fn(d["label_at"]))
    if rigid and d.get("explicit_cut"):
        return pattern_doc.give_cut(out, [fn(p) for p in d["cut"]])
    return _d(out)


def mirror_doc(d, axis=0, about=None):
    """Mirror a piece left/right (axis 0) or up/down (axis 1), curves included."""
    P = np.asarray(_d(d)["seam"], float)
    c = float(np.mean(P[:, axis])) if about is None else float(about)
    def flip(p):
        q = np.array(p, float)
        q[axis] = 2 * c - q[axis]
        return q
    out = transform_doc(d, flip, rigid=True)
    out["name"] = str(_d(d)["name"]) + " MIRROR"
    return out


def duplicate_doc(d, name=None, dx=20.0, dy=20.0):
    out = copy.deepcopy(_d(d))
    out["name"] = str(name or (_d(d)["name"] + " COPY"))
    out["id"] = str(_d(d)["id"]) + "C"
    return transform_doc(out, lambda p: np.asarray(p, float) + [dx, dy], rigid=True)


def spread_doc(d, axis=0, at=0.0, amount=20.0, width=40.0, side=1, normal=None):
    """Slash-and-spread: one side of `at` moves by `amount`, eased over `width` mm.

    The cut line is at coordinate `at` on axis 0 (x) or 1 (y), or, with a normal, the line n.p = at at any angle;
    side 1 is the positive side, -1 the negative. It is a vector deformation: no outline or mark is rasterised.
    """
    axis = 0 if str(axis).lower() in ("0", "x", "vertical") else 1
    n = np.eye(2)[axis] if normal is None else np.asarray(normal, float).reshape(2)
    if math.hypot(*n) < 1e-9:
        raise ValueError("the cut line has no direction")
    n = n / math.hypot(*n)
    width = max(1.0, abs(float(width)))
    amount = float(amount)
    def move(p):
        q = np.array(p, float)
        s = float(q @ n)
        t = np.clip((s - float(at)) / width, 0.0, 1.0) if side > 0 else np.clip((float(at) - s) / width, 0.0, 1.0)
        t = t * t * (3 - 2 * t)
        return q + n * ((1 if side > 0 else -1) * amount * t)
    return transform_doc(d, move)


def lengthen_doc(d, at=0.0, amount=20.0, axis=1, width=30.0, side=1, normal=None):
    """Lengthen (positive) or shorten (negative) past a line across the piece."""
    return spread_doc(d, axis=axis, at=at, amount=amount, width=width, side=side, normal=normal)


# ------------------------------------------------------------------ a cut from one place of the outline to another

def across(ring, a, b):
    """The part of the line through a and b that lies in the closed line: (where it enters, where it leaves), going from a to b. Of
    several (a line over an armhole crosses the piece twice) the one that lies most between a and b."""
    P, a, b = np.asarray(ring, float), np.asarray(a, float).reshape(2), np.asarray(b, float).reshape(2)
    d = b - a
    L = math.hypot(*d)
    if not math.isfinite(L) or L < 1e-6:
        raise ValueError("the cut line has no direction")
    n = np.array([-d[1], d[0]]) / L
    s = (P - a) @ n
    Q, r = np.roll(P, -1, axis=0), np.roll(s, -1)
    hit = (s > 0) != (r > 0)
    X = P[hit] + (Q[hit] - P[hit]) * (s[hit] / (s[hit] - r[hit]))[:, None]
    X = X[np.argsort((X - a) @ d)]
    t = np.sort((X - a) @ d) / (L * L)
    best = None
    for i in range(0, len(t) - 1, 2):
        over = min(1.0, t[i + 1]) - max(0.0, t[i])
        if t[i + 1] - t[i] > 1e-6 and (best is None or over > best[0]):
            best = (over, X[i], X[i + 1])
    if best is None or best[0] <= 0:
        raise ValueError("the cut line does not cross the piece")
    return best[1], best[2]


def _curve_at(seg, start, end, t):
    p0, p3, t = np.asarray(start, float), np.asarray(end, float), np.asarray(t, float)[:, None]
    if seg.get("kind", "line") == "line":
        return p0 + (p3 - p0) * t
    c = _as_cubic(seg, p0, p3)
    p1, p2 = np.asarray(c["c1"], float), np.asarray(c["c2"], float)
    return p0 * (1 - t) ** 3 + 3 * p1 * t * (1 - t) ** 2 + 3 * p2 * t * t * (1 - t) + p3 * t ** 3


def _anchored(path, p):
    """The path with an anchor at the place of the outline nearest to p, and that anchor's number."""
    A = _path_anchors(path)
    p = np.asarray(p, float)
    near = [math.hypot(*(np.asarray(q, float) - p)) for q in A]
    if min(near) < 0.3:
        return path, int(np.argmin(near))
    best = None
    for i, seg in enumerate(path["segments"]):
        t = np.linspace(0, 1, 81)
        for _ in range(4):
            far = np.hypot(*(_curve_at(seg, A[i], A[(i + 1) % len(A)], t) - p).T)
            k = int(np.argmin(far))
            t = np.linspace(t[max(k - 1, 0)], t[min(k + 1, len(t) - 1)], 41)
        if best is None or far[k] < best[0]:
            best = (far[k], i, float(t[20]))
    _far, i, t = best
    path = copy.deepcopy(path)
    path["segments"][i:i + 1] = _split_segment(path["segments"][i], A[i], A[(i + 1) % len(A)], t)
    return path, (i + 1) % len(path["segments"])


def _deep(ring, p):
    """How far inside the closed line a point is (outside: negative)."""
    far = pattern_doc.dist_to_closed(ring, p)
    return far if pattern_doc._inside(ring, p) else -far


def _halves(d, a, b):
    """The outline cut from a to b: ((a, the segments from a round to b), (b, the segments from b round to a)), a and b as they are on it."""
    d = _d(d)
    if any(s.get("kind", "line") not in ("line", "cubic", "quad") for s in (d.get("path") or {}).get("segments", [])):
        d = transform_doc(d, lambda p: p)                    # (an arc becomes a fine line first)
    a, b = across(d["seam"], a, b)
    path, _i = _anchored(canonical_path(d), a)
    path, ib = _anchored(path, b)
    path, ia = _anchored(path, a)
    path, ib = _anchored(path, b)
    if ia == ib:
        raise ValueError("the cut is too short")
    A, segs = _path_anchors(path), path["segments"]
    n = len(segs)
    going = lambda i, j: [copy.deepcopy(segs[(i + k) % n]) for k in range((j - i) % n)]
    return (np.asarray(A[ia], float), going(ia, ib)), (np.asarray(A[ib], float), going(ib, ia))


def _ring(start, segs):
    return np.asarray(pattern_doc.flatten_path({"start": pattern_doc.xy(start), "closed": True, "segments": segs}), float)


def _runs(pts, a, b, side):
    """A line cut where it crosses the cut a-b: [(which side, points)]; both runs hold the place where it was cut."""
    a, b = np.asarray(a, float), np.asarray(b, float)
    d = b - a
    out, cur = [], [np.asarray(pts[0], float)]
    for q in pts[1:]:
        p, q = cur[-1], np.asarray(q, float)
        e = q - p
        det = d[0] * e[1] - d[1] * e[0]
        if abs(det) > 1e-9:
            w = p - a
            t, u = (w[0] * e[1] - w[1] * e[0]) / det, (w[0] * d[1] - w[1] * d[0]) / det
            if 0 <= t <= 1 and 1e-6 < u < 1 - 1e-6:
                x = p + e * u
                out.append(cur + [x])
                cur = [x]
        cur.append(q)
    out.append(cur)

    def middle(run):
        run = np.asarray(run)
        L = np.hypot(*np.diff(run, axis=0).T)
        k = int(np.argmax(L)) if len(L) else 0
        return (run[k] + run[min(k + 1, len(run) - 1)]) / 2
    return [(side(middle(r)), r) for r in out]


MARKS = ("notches", "lines", "texts", "buttons", "holes", "fold", "grain", "label_at", "seam", "sa", "edges", "path", "cut", "explicit_cut")


def _share(d, rings, a, b, said=None, bridge=False):
    """The marks of a piece that is cut from a to b, for each of its two sides: [dict, dict]. said: a list that gets what could not be kept."""
    said = [] if said is None else said
    side = lambda p: int(_deep(rings[1], p) > _deep(rings[0], p))
    out = [dict(notches=[], lines=[], texts=[], buttons=[], holes=[]) for _ in rings]
    for q in d["notches"]:
        out[side(q["at"])]["notches"].append(copy.deepcopy(q))
    for q in d["texts"]:
        out[side(q["at"])]["texts"].append(copy.deepcopy(q))
    for q in d["buttons"]:
        k = side(q["at"])
        out[k]["buttons"].append(copy.deepcopy(q))
        if _deep(rings[k], q["at"]) < q["r"]:
            said.append("the cut runs through a button")
    for q in d["holes"]:
        runs = _runs([q["a"], q["b"]], a, b, side)
        if len(runs) > 1:
            said.append("the cut runs through a buttonhole: it is left out")
        else:
            out[runs[0][0]]["holes"].append(copy.deepcopy(q))
    for q in d["lines"]:
        if len(q["points"]) < 2:
            continue
        runs = _runs(q["points"], a, b, side)
        if q["style"] == "dart" and len(runs) > 1:
            if bridge:
                raise ValueError("the cut runs through a dart; cut beside it")
            said.append("the cut runs through a dart: it is no longer one, take its width out at the new seam")
            continue
        for k, run in runs:
            if len(run) > 1 and float(np.hypot(*np.diff(np.asarray(run), axis=0).T).sum()) > 1.0:
                out[k]["lines"].append(dict(points=pattern_doc.points(run), style=q["style"]))
    return out


def _grain_in(ring, grain):
    """The grain arrow, moved into the piece where it is no longer in it."""
    if not grain:
        return None
    P = np.asarray(ring, float)
    g0, g1 = np.asarray(grain["a"], float), np.asarray(grain["b"], float)
    t = np.linspace(0, 1, 15)[:, None]
    if all(_deep(P, p) > 3.0 for p in g0 + (g1 - g0) * t):
        return copy.deepcopy(grain)
    mid = _middle(P)
    d = (g1 - g0) / max(math.hypot(*(g1 - g0)), 1e-9)
    e0, e1 = across(P, mid - d, mid + d)
    size = min(math.hypot(*(g1 - g0)), 0.7 * math.hypot(*(e1 - e0)))
    c = (e0 + e1) / 2
    return {"a": pattern_doc.xy(c - d * size / 2), "b": pattern_doc.xy(c + d * size / 2)}


def _middle(P):
    """A place well inside a closed line, for its name."""
    P = np.asarray(P, float)
    lo, hi = P.min(axis=0), P.max(axis=0)
    spots = [lo + (hi - lo) * [x, y] for x in np.linspace(.1, .9, 9) for y in np.linspace(.1, .9, 9)]
    return max(spots, key=lambda p: _deep(P, p))


def hinge_doc(d, a, b, amount=20.0):
    """Slash from a and spread around b: the piece is cut from the outline at a to the outline at b, where it hangs together, and the cut
    opens by `amount` mm at a. The side without the fold (else without the grain, else the smaller one) turns; the opening becomes part
    of the edge it is in. Curves stay curves, and every seam keeps its length but the one that opens."""
    d = _d(d)
    amount = float(amount)
    if not math.isfinite(amount) or amount <= 0:
        raise ValueError("the cut has to open by more than 0 mm; to take width out, use a dart")
    halves = _halves(d, a, b)
    a, b = halves[0][0], halves[1][0]
    L = math.hypot(*(a - b))
    if L < 10.0:
        raise ValueError("the cut is shorter than 1 cm")
    if amount > L:
        raise ValueError("a cut of %.0f mm cannot open by %.0f mm" % (L, amount))
    close = _line(a, b)                                      # (only to know the two sides)
    rings = [_ring(halves[0][0], halves[0][1] + [_line(b, a, close)]), _ring(halves[1][0], halves[1][1] + [close])]
    folds = [any(min(_deep(rings[k], q["a"]), _deep(rings[k], q["b"]), _deep(rings[k], (np.asarray(q["a"]) + q["b"]) / 2)) > -0.3 for q in d["fold"]) for k in (0, 1)]
    if d["fold"] and folds[0] == folds[1]:
        raise ValueError("the cut goes through the fold; both of its sides have to stay on it")
    if d["fold"]:
        turn = folds.index(False)
    elif d.get("grain"):
        g = (np.asarray(d["grain"]["a"], float) + d["grain"]["b"]) / 2
        turn = int(_deep(rings[0], g) > _deep(rings[1], g))
    else:
        turn = int(abs(pattern_doc.signed_area(rings[1])) < abs(pattern_doc.signed_area(rings[0])))
    u, c = a - b, _middle(rings[turn]) - b
    angle = 2 * math.asin(amount / (2 * L)) * (1 if u[0] * c[1] - u[1] * c[0] > 0 else -1)
    cs, sn = math.cos(angle), math.sin(angle)
    spin = lambda p: b + np.array([[cs, -sn], [sn, cs]]) @ (np.asarray(p, float) - b)

    def turned(segs):
        out = copy.deepcopy(segs)
        for s in out:
            for k in ("to", "c", "c1", "c2"):
                if k in s:
                    s[k] = pattern_doc.xy(spin(s[k]))
        return out
    marks = _share(d, rings, a, b, bridge=True)
    first, second = halves[0][1], halves[1][1]               # a -> b, b -> a
    if turn == 0:                                            # b -> a as it was, across the opening, then a' -> b
        beside = second[-1]
        path = dict(start=pattern_doc.xy(b), closed=True, segments=second + [_line(a, spin(a), beside)] + turned(first))
    else:
        beside = first[0]
        path = dict(start=pattern_doc.xy(a), closed=True, segments=first + turned(second) + [_line(spin(a), a, beside)])
    out = {k: copy.deepcopy(v) for k, v in d.items() if k not in MARKS}
    out["path"] = path
    here = lambda k, p: pattern_doc.xy(spin(p)) if k == turn else pattern_doc.xy(p)
    out["notches"] = [dict(q, at=here(k, q["at"])) for k in (0, 1) for q in marks[k]["notches"]]
    out["texts"] = [dict(q, at=here(k, q["at"])) for k in (0, 1) for q in marks[k]["texts"]]
    out["buttons"] = [dict(q, at=here(k, q["at"])) for k in (0, 1) for q in marks[k]["buttons"]]
    out["holes"] = [dict(a=here(k, q["a"]), b=here(k, q["b"])) for k in (0, 1) for q in marks[k]["holes"]]
    side = lambda p: int(_deep(rings[1], p) > _deep(rings[0], p))
    out["lines"] = []                                        # (a line over the cut is drawn on across the opening)
    for q in d["lines"]:
        if len(q["points"]) > 1:
            pts = [here(k, p) for k, run in _runs(q["points"], a, b, side) for p in run]
            out["lines"].append(dict(points=pattern_doc.points(_clean_polyline(pts)), style=q["style"]))
    out["fold"] = copy.deepcopy(d["fold"])
    out = _d(out)
    out["grain"] = _grain_in(out["seam"], d.get("grain"))
    out["label_at"] = here(side(d["label_at"]), d["label_at"]) if d.get("label_at") else None
    problems = pattern_doc.validate_piece(out)
    if problems:
        raise ValueError(problems[0])
    return _d(out)


def smooth_line(pts, step=3.0):
    """An open line through all the points, without corners (Catmull-Rom), as points about `step` mm apart."""
    P = [np.asarray(p, float) for p in _clean_polyline(pts)]
    if len(P) < 3:
        return pattern_doc.points(P)
    P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    out = [P[1]]
    for a, b, c, d in zip(P, P[1:], P[2:], P[3:]):
        seg = {"kind": "cubic", "c1": b + (c - a) / 6, "c2": c - (d - b) / 6}
        n = max(2, int(math.ceil(math.hypot(*(c - b)) / step)))
        out += list(_curve_at(seg, b, c, np.linspace(0, 1, n + 1)[1:]))
    return pattern_doc.points(out)


def _clean_polyline(pts, eps=1e-6):
    out = [np.asarray(pts[0], float)]
    for p in pts[1:]:
        if math.hypot(*(np.asarray(p, float) - out[-1])) > eps:
            out.append(np.asarray(p, float))
    return out if len(out) > 1 else [np.asarray(p, float) for p in pts[:2]]


def _edge_run(P, edges, name):
    """(points, first index, segment indices) of the longest run of an edge, in outline order."""
    n = len(P)
    idx = [i for i, e in enumerate(edges) if e == name]
    if not idx:
        return None
    start = next((i for i in range(n) if edges[i] != name), 0)
    runs, cur = [], []
    for k in range(n):
        i = (start + 1 + k) % n
        if edges[i] == name:
            if not cur:
                cur = [i]
            cur.append(i)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    run = max(runs, key=len)
    pts = [P[run[0]]] + [P[(i + 1) % n] for i in run]
    return np.asarray(pts, float), run[0], run


def flare_doc(d, edge, amount=40.0, mode="flare"):
    """Add flare at the hem or gathers at an edge (mode='flare' or 'gather')."""
    d = _d(d)
    P = np.asarray(d["seam"], float)
    got = _edge_run(P, d["edges"], str(edge))
    if got is None:
        raise ValueError("this piece has no %s edge" % edge)
    R, _start, _idx = got
    mid = R.mean(axis=0)
    centre = P.mean(axis=0)
    inward = centre - mid
    if math.hypot(*inward) < 1e-6:
        inward = np.array([0.0, 1.0])
    depth = max(1.0, float(np.max((P - mid) @ inward / math.hypot(*inward))))
    if mode == "gather":
        along = R[-1] - R[0]
        L = math.hypot(*along)
        if L < 1e-6:
            raise ValueError("this edge has no length")
        u = along / L
        def move(p):
            q = np.asarray(p, float)
            t = np.clip((q - mid) @ inward / math.hypot(*inward) / depth, 0.0, 1.0)
            fall = (1.0 - t) ** 2
            return q + u * ((q - mid) @ u) * (float(amount) / L) * fall
    else:
        u = np.array([-inward[1], inward[0]]) / math.hypot(*inward)
        side = (P - centre) @ u
        scale = max(1.0, float(np.max(np.abs(side))))
        def move(p):
            q = np.asarray(p, float)
            t = np.clip((q - mid) @ inward / math.hypot(*inward) / depth, 0.0, 1.0)
            s = (q - centre) @ u / scale
            return q + u * (float(amount) / 2.0) * t * (1.0 if s >= 0 else -1.0)
    return transform_doc(d, move)


def _clean_polygon(P, eps=1e-7):
    out = []
    for p in P:
        q = np.asarray(p, float).reshape(2)
        if not out or math.hypot(*(q - out[-1])) > eps:
            out.append(q)
    if len(out) > 1 and math.hypot(*(out[-1] - out[0])) <= eps:
        out.pop()
    return out


def split_doc(d, normal=(1.0, 0.0), at=0.0, names=None, line=None, said=None, letter=None):
    """Split a piece in two along the line n.p = at, or from one place of the outline to another (line: two points). The first piece is the
    one on the line's negative side. Curves stay curves. Marks go with the side they are on; a line over the cut is cut too; both sides get
    a notch in the new seam, a little off its middle so that it tells which end is which. letter: the notch's. said: a list that gets what could not be kept."""
    d = _d(d)
    P = np.asarray(d["seam"], float)
    n = np.asarray(normal, float).reshape(2)
    if line is None:
        if not np.isfinite(n).all() or math.hypot(*n) < 1e-9:
            raise ValueError("the cut line has no direction")
        n = n / math.hypot(*n)
        u, s = np.array([-n[1], n[0]]), P @ np.array([-n[1], n[0]])
        line = (n * float(at) + u * (s.min() - 1), n * float(at) + u * (s.max() + 1))
        many = int(((P @ n > float(at)) != (np.roll(P, -1, axis=0) @ n > float(at))).sum())
        if many > 2:
            raise ValueError("choose a cut that makes two simple panels: this line crosses the outline %d times" % many)
    halves = _halves(d, line[0], line[1])
    a, b = halves[0][0], halves[1][0]
    usual = [v for v in d["sa"] if v > 0]
    sa = max(set(usual), key=usual.count) if usual else 10.0
    paths = [dict(start=pattern_doc.xy(a), closed=True, segments=halves[0][1] + [_line(b, a, edge="split", sa=sa)]),
             dict(start=pattern_doc.xy(b), closed=True, segments=halves[1][1] + [_line(a, b, edge="split", sa=sa)])]
    rings = [_ring(p["start"], p["segments"]) for p in paths]
    if min(abs(pattern_doc.signed_area(r)) for r in rings) < 100.0:
        raise ValueError("the cut leaves too little of the piece")
    marks = _share(d, rings, a, b, said)
    low = a + (b - a) * (0.4 if tuple(a) < tuple(b) else 0.6)
    order = (0, 1) if _middle(rings[0]) @ n <= _middle(rings[1]) @ n else (1, 0)
    if abs((b - a) @ n) > 0.99 * math.hypot(*(b - a)):       # (a drawn line along the normal: left or upper side first)
        m = np.array([-(b - a)[1], (b - a)[0]])
        m = m * (1 if (m[0] if abs(m[0]) > abs(m[1]) else m[1]) > 0 else -1)
        order = (0, 1) if _middle(rings[0]) @ m <= _middle(rings[1]) @ m else (1, 0)
    out = []
    for which, (k, suffix) in enumerate(zip(order, ("A", "B"))):
        part = {key: copy.deepcopy(v) for key, v in d.items() if key not in MARKS}
        part.update(marks[k], path=paths[k], name="%s %s" % (d["name"], suffix), id=str(d["id"]) + suffix, fold=[])
        if math.hypot(*(b - a)) > 80.0:
            part["notches"].append(dict(at=pattern_doc.xy(low), letter=letter, double=False))
        for q in d["fold"]:
            for _s, run in _runs([q["a"], q["b"]], a, b, lambda p: 0):
                if math.hypot(*(np.asarray(run[-1]) - run[0])) > 1.0 and all(pattern_doc.dist_to_closed(rings[k], p) < 0.3 for p in (run[0], run[-1], (np.asarray(run[0]) + run[-1]) / 2)):
                    part["fold"].append(dict(a=pattern_doc.xy(run[0]), b=pattern_doc.xy(run[-1])))
        # A panel away from the fold needs both mirrored halves cut separately.
        if not part["fold"]:
            for cut in part["cuts"]:
                if cut["how"] == "fold":
                    cut.update(how="pair", count=2 * cut["count"])
        part = _d(part)
        part["grain"] = _grain_in(part["seam"], d.get("grain"))
        part["label_at"] = copy.deepcopy(d["label_at"]) if d.get("label_at") and _deep(rings[k], d["label_at"]) > 15 else pattern_doc.xy(_middle(rings[k]))
        problems = pattern_doc.validate_piece(part)
        if problems:
            raise ValueError("choose a cut that makes two simple panels: " + problems[0])
        out.append(part)
    if names:
        out[0]["name"], out[1]["name"] = str(names[0]), str(names[1])
    return out[0], out[1]


def join_docs(da, db, edge_a, edge_b):
    """Join two pieces along the named edges; returns one piece.

    The second piece is placed with its edge exactly on the first's (reversed), and the
    shared outline is removed. The first piece supplies the default cut instructions and the grain.
    Marks of both stay; the notches of the seam that is gone go with it.
    """
    da, db = _d(da), _d(db)
    Pa, Pb = np.asarray(da["seam"], float), np.asarray(db["seam"], float)
    ra, rb = _edge_run(Pa, da["edges"], edge_a), _edge_run(Pb, db["edges"], edge_b)
    if ra is None or rb is None:
        raise ValueError("both pieces need the chosen edges")
    Ra, start_a, idx_a = ra
    Rb, start_b, idx_b = rb
    La = float(np.hypot(*np.diff(Ra, axis=0).T).sum())
    Lb = float(np.hypot(*np.diff(Rb, axis=0).T).sum())
    if La < 1e-6 or Lb < 1e-6 or abs(La - Lb) > max(3.0, 0.03 * max(La, Lb)):
        raise ValueError("the two edges are not the same length")
    ea = Ra[-1] - Ra[0]
    eb = Rb[-1] - Rb[0]
    ua, ub = ea / math.hypot(*ea), eb / math.hypot(*eb)
    na, nb = np.array([-ua[1], ua[0]]), np.array([-ub[1], ub[0]])
    # b0 -> a1, b1 -> a0: the shared edges lie on each other in opposite directions
    scale = La / Lb
    def place(p):
        q = np.asarray(p, float) - Rb[0]
        return Ra[-1] - ua * ((q @ ub) * scale) - na * (q @ nb)
    db2 = transform_doc(db, place)
    Pb2 = np.asarray(db2["seam"], float)
    rb2 = _edge_run(Pb2, db2["edges"], edge_b)
    if rb2 is None:
        raise ValueError("the second edge moved unexpectedly")

    def ordered(P, start, run):
        n = len(P)
        idx = list(range(start, start + len(run)))
        idx = [i % n for i in idx]
        rest = [i for i in range(start + len(run), start + n) if i % n not in idx]
        order = idx + [i % n for i in rest]
        return order
    oa = ordered(Pa, start_a, idx_a)
    ob = ordered(Pb2, rb2[1], rb2[2])
    # segment metadata in polygon order
    def segs_for(d, order):
        P = np.asarray(d["seam"], float)
        out = []
        for a, b in zip(order, order[1:] + order[:1]):
            out.append((P[a], P[b], d["edges"][a], d["sa"][a]))
        return out
    sa = segs_for(da, oa)
    sb = segs_for(db2, ob)
    # drop the shared runs; reverse the outer paths and join them
    outer_a = list(reversed(sa[len(idx_a):]))
    outer_b = list(reversed(sb[len(idx_b):]))
    boundary = []
    for a, b, e, s in outer_a + outer_b:
        boundary.append((np.asarray(b, float), np.asarray(a, float), e, s))
    P = _clean_polygon([q[1] for q in boundary])
    if len(P) < 3:
        raise ValueError("these pieces do not make one outline")
    # `_clean_polygon` can drop a point; rebuild the metadata from the nearest source segment
    sa_out, edges = [], []
    for a, b in zip(P, P[1:] + P[:1]):
        mid = (a + b) / 2
        best = None
        for x, y, e, s in boundary:
            m = (x + y) / 2
            dist = min(float(np.hypot(*(mid - m))), float(np.hypot(*(mid - x))), float(np.hypot(*(mid - y))))
            if best is None or dist < best[0]:
                best = (dist, e, s)
        sa_out.append(float(best[2] if best[2] is not None else 10.0))
        edges.append(best[1] or "join")
    out = {k: copy.deepcopy(v) for k, v in da.items()
           if k not in ("path", "seam", "sa", "edges", "cut", "notches", "lines", "texts",
                        "buttons", "holes", "fold", "grain", "label_at", "cuts")}
    out.update(name=str(da["name"]) + " + " + str(db["name"]), seam=pattern_doc.points(P),
               sa=sa_out, edges=edges, cuts=copy.deepcopy(da["cuts"]),
               notches=[], lines=[], texts=[], buttons=[], holes=[], fold=[],
               grain=copy.deepcopy(da.get("grain")), label_at=copy.deepcopy(da.get("label_at")))
    out["id"] = str(da["id"]) + "J"
    out.pop("explicit_cut", None)
    gone = np.asarray(Ra, float)

    def on_seam(p):
        A, D = gone[:-1], np.diff(gone, axis=0)
        t = np.clip(((np.asarray(p, float) - A) * D).sum(1) / np.maximum((D * D).sum(1), 1e-12), 0, 1)
        return float(np.hypot(*(A + D * t[:, None] - p).T).min()) < 1.5
    for part in (da, db2):
        out["notches"] += [copy.deepcopy(q) for q in part["notches"] if not on_seam(q["at"])]
        for k in ("lines", "texts", "buttons", "holes"):
            out[k] += copy.deepcopy(part[k])
    folds = da["fold"] + db2["fold"]
    if folds:
        points = np.array([f[end] for f in folds for end in ("a", "b")])
        distances = np.linalg.norm(points[:, None] - points, axis=2)
        i, j = np.unravel_index(distances.argmax(), distances.shape)
        a, b = points[i], points[j]
        if (abs(sum(np.linalg.norm(x - y) for x, y in points.reshape(-1, 2, 2))
                - distances[i, j]) > 1e-5 or
                any(pattern_doc.dist_to_closed(P, p) > 0.25 for p in (a, b, (a + b) / 2))):
            raise ValueError("the join does not leave a single fold on the outside edge")
        out["fold"] = [dict(a=pattern_doc.xy(a), b=pattern_doc.xy(b))]
        if not da["fold"]:
            out["cuts"] = copy.deepcopy(db2["cuts"])
    problems = pattern_doc.validate_piece(out)
    if problems:
        raise ValueError(problems[0])
    return _d(out)
