#!/usr/bin/env python3
r"""
pattern_doc.py - an import/export-neutral pattern document (IMPROVEMENTS.md, 59/60).

The app drafts with `drafting.Piece`, a closed polyline: one seam-allowance number and one
edge name per segment.  That is a good working model, but it is not a good interchange
format: a curve should stay a curve, and a piece should say what it is without a wardrobe
builder.  This module is the common layer between the app and other formats.

    piece_to_doc(pc) / piece_from_doc(doc)     a piece, both ways
    garment_to_doc(G) / garment_from_doc(doc)  pieces + steps + explicit seam graph
    validate_piece(doc) / validate_garment(doc)  what would make it unsafe to cut or sew

A document is plain JSON-safe data: mm, y down, like the app.  A piece carries

    id, name, fabric, quantity, how, cuts
    seam (flattened polyline), sa, edges (one per segment)
    path (curves: line / arc / quadratic / cubic segments; optional)
    cut (the cut outline, for a reader that does not want to offset)
    cut_of (with explicit_cut: `cut` is the file's own cut line, true for this outline only)
    notches, grain, fold, lines, texts, buttons, holes, label_at, info

`path` is the authoritative outline when present; `seam` is its flattening, kept so a
simple reader does not need a curve flattener.  `piece_from_doc` flattens curves at 0.1 mm
unless the caller asks for another tolerance.

    python tools\pattern_doc.py --selftest
"""
import argparse
import copy
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

FORMAT, VERSION = "spm-pattern", 1
TOL = 0.1                       # mm: how far a flattened curve may stray


def xy(p):
    return [round(float(p[0]), 5), round(float(p[1]), 5)]


def points(a):
    return [xy(p) for p in np.asarray(a, float).reshape(-1, 2)]


def array(a):
    return np.asarray(a, float).reshape(-1, 2)


def _finite(a):
    try:
        return bool(np.isfinite(np.asarray(a, float)).all())
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------ curved paths

def line_path(pts, closed=True):
    """A path through pts made of straight segments (the app's polyline, as a path)."""
    P = array(pts)
    if len(P) < 2:
        raise ValueError("a path needs at least two points")
    return {"start": xy(P[0]), "closed": bool(closed),
            "segments": [{"kind": "line", "to": xy(p)} for p in P[1:]]}


def _arc_steps(rx, ry, dtheta, tol):
    """How many straight pieces an arc of radius max(rx,ry) needs to stay within tol."""
    r = max(float(rx), float(ry), 1e-6)
    if tol >= r:
        return 1
    step = 2 * math.acos(max(-1.0, min(1.0, 1.0 - float(tol) / r)))
    return int(min(2000, max(1, math.ceil(abs(dtheta) / max(step, 1e-6)))))


def _endpoint_arc(p0, p3, rx, ry, phi, large, sweep, tol):
    """An SVG-style endpoint arc as points (p0 is already in the output)."""
    rx, ry = abs(float(rx)), abs(float(ry))
    if rx < 1e-9 or ry < 1e-9 or math.hypot(*(p3 - p0)) < 1e-9:
        return [p3]
    c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (p0[0] - p3[0]) / 2, (p0[1] - p3[1]) / 2
    x1, y1 = c * dx + s * dy, -s * dx + c * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = max(0.0, rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1)
    den = max(1e-12, rx * rx * y1 * y1 + ry * ry * x1 * x1)
    coef = (-1 if large == sweep else 1) * math.sqrt(num / den)
    cx1, cy1 = coef * rx * y1 / ry, -coef * ry * x1 / rx
    cx = c * cx1 - s * cy1 + (p0[0] + p3[0]) / 2
    cy = s * cx1 + c * cy1 + (p0[1] + p3[1]) / 2
    a0 = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    a1 = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx)
    d = a1 - a0
    if sweep and d < 0:
        d += 2 * math.pi
    elif not sweep and d > 0:
        d -= 2 * math.pi
    n = _arc_steps(rx, ry, d, tol)
    return [np.array([cx + c * rx * math.cos(a0 + d * k / n) - s * ry * math.sin(a0 + d * k / n),
                      cy + s * rx * math.cos(a0 + d * k / n) + c * ry * math.sin(a0 + d * k / n)])
            for k in range(1, n + 1)]


def _flat_cubic(p0, p1, p2, p3, tol, out, depth=0):
    """de Casteljau flattening of one cubic into `out` (which already holds p0)."""
    v = p3 - p0
    chord = math.hypot(*v)
    if chord < 1e-9:
        d1, d2 = math.hypot(*(p1 - p0)), math.hypot(*(p2 - p0))
    else:
        d1 = abs(v[0] * (p1[1] - p0[1]) - v[1] * (p1[0] - p0[0])) / chord
        d2 = abs(v[0] * (p2[1] - p0[1]) - v[1] * (p2[0] - p0[0])) / chord
    if max(d1, d2) <= tol or depth >= 20:
        out.append(p3)
        return
    p01, p12, p23 = (p0 + p1) / 2, (p1 + p2) / 2, (p2 + p3) / 2
    p012, p123 = (p01 + p12) / 2, (p12 + p23) / 2
    p = (p012 + p123) / 2
    _flat_cubic(p0, p01, p012, p, tol, out, depth + 1)
    _flat_cubic(p, p123, p23, p3, tol, out, depth + 1)


def _flatten_path_simple(path, tol=TOL):
    """The original flattener, one path without per-segment metadata."""
    if not path:
        return []
    p0 = array(path.get("start", [0, 0])).reshape(2)
    out = [p0]
    for seg in path.get("segments") or []:
        kind = seg.get("kind", "line")
        if kind == "line":
            out.append(array(seg["to"]).reshape(2))
        elif kind == "cubic":
            p1, p2, p3 = (array(seg[k]).reshape(2) for k in ("c1", "c2", "to"))
            _flat_cubic(out[-1], p1, p2, p3, max(float(tol), 1e-4), out)
        elif kind == "quad":
            q = array(seg["c"]).reshape(2)
            p3 = array(seg["to"]).reshape(2)
            p1, p2 = out[-1] + 2 * (q - out[-1]) / 3, p3 + 2 * (q - p3) / 3
            _flat_cubic(out[-1], p1, p2, p3, max(float(tol), 1e-4), out)
        elif kind == "arc":
            if "center" in seg:
                cen = array(seg["center"]).reshape(2)
                r = seg.get("r", seg.get("radius", 1.0))
                rx, ry = (float(r), float(r)) if isinstance(r, (int, float)) else (float(r[0]), float(r[1]))
                a0, a1 = math.radians(float(seg.get("start", 0))), math.radians(float(seg.get("end", 0)))
                ccw = bool(seg.get("ccw", True))
                d = a1 - a0
                if ccw and d < 0:
                    d += 2 * math.pi
                elif not ccw and d > 0:
                    d -= 2 * math.pi
                n = _arc_steps(rx, ry, d, max(float(tol), 1e-4))
                for k in range(1, n + 1):
                    a = a0 + d * k / n
                    out.append(np.array([cen[0] + rx * math.cos(a), cen[1] + ry * math.sin(a)]))
            else:
                p3 = array(seg["to"]).reshape(2)
                r = seg.get("r", [1.0, 1.0])
                rx, ry = (float(r), float(r)) if isinstance(r, (int, float)) else (float(r[0]), float(r[1]))
                out.extend(_endpoint_arc(out[-1], p3, rx, ry, float(seg.get("rot", 0)),
                                         int(bool(seg.get("large", 0))), int(bool(seg.get("sweep", 0))),
                                         max(float(tol), 1e-4)))
        else:
            raise ValueError("unknown path segment %r" % kind)
    if len(out) > 1 and math.hypot(*(out[-1] - out[0])) < 1e-7:
        out.pop()
    return [xy(p) for p in out]


def _seg_meta(seg):
    """The edge name and allowance a path segment carries (free-form editing keeps them
    on the segment, so a curve can be flattened without losing its per-edge data)."""
    if not isinstance(seg, dict):
        return None
    return {"sa": (float(seg["sa"]) if seg.get("sa") is not None else None),
            "edge": (str(seg["edge"]) if seg.get("edge") is not None else None)}


def flatten_path_with_meta(path, tol=TOL):
    """(points, segment data) of a path, curves flattened to within tol mm.

    There is one entry in the second list for each polyline segment between two points.
    A closing segment may be explicit (its end is the path's start) or implicit; a curve
    used as the closing segment keeps its points. A repeated closing point is removed,
    never an intermediate point of a curved close."""
    if not path:
        return [], []
    p0 = array(path.get("start", [0, 0])).reshape(2)
    out, metas = [p0], []
    current = p0
    segs = path.get("segments") or []
    for seg in segs:
        one = _flatten_path_simple({"start": current, "closed": False, "segments": [seg]}, tol)
        meta = _seg_meta(seg)
        for q in one[1:]:
            q = np.asarray(q, float).reshape(2)
            if math.hypot(*(q - out[-1])) < 1e-9:
                continue
            out.append(q)
            metas.append(meta)
        if "to" in seg:
            current = array(seg["to"]).reshape(2)
        elif seg.get("kind") == "arc" and "center" in seg:
            r = seg.get("r", seg.get("radius", 1.0))
            rx, ry = (float(r), float(r)) if isinstance(r, (int, float)) else (float(r[0]), float(r[1]))
            a = math.radians(float(seg.get("end", 0)))
            cen = array(seg["center"]).reshape(2)
            current = np.array([cen[0] + rx * math.cos(a), cen[1] + ry * math.sin(a)])
        else:
            current = np.asarray(one[-1], float)
    closed = bool(path.get("closed", True))
    if closed and len(out) > 1:
        if math.hypot(*(out[-1] - p0)) < 1e-7:
            out.pop()                            # (the closing segment's data stays)
        else:
            metas.append(None)                   # the implicit straight close: no new point
    return [xy(p) for p in out], metas


def flatten_path(path, tol=TOL):
    """[(x, y)] of a path, curves flattened to within tol mm; no repeated closing point."""
    return flatten_path_with_meta(path, tol)[0]


def path_from_doc(d, tol=TOL):
    """The piece's outline as a polyline: its curve path when it has one, else `seam`."""
    return flatten_path(d["path"], tol) if d.get("path") else points(d.get("seam") or [])


# ------------------------------------------------------------------ geometry checks

def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a, b, p, eps=1e-7):
    return (min(a[0], b[0]) - eps <= p[0] <= max(a[0], b[0]) + eps and
            min(a[1], b[1]) - eps <= p[1] <= max(a[1], b[1]) + eps and
            abs(_orient(a, b, p)) <= eps)


def segments_cross(a, b, c, d):
    """True when segment ab properly crosses cd (shared endpoints count only when they
    lie in the other's middle: a polygon touching itself is not a cut line)."""
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if ((o1 > 1e-9 and o2 < -1e-9) or (o1 < -1e-9 and o2 > 1e-9)) and \
       ((o3 > 1e-9 and o4 < -1e-9) or (o3 < -1e-9 and o4 > 1e-9)):
        return True
    return ((abs(o1) <= 1e-9 and _on_segment(a, b, c)) or
            (abs(o2) <= 1e-9 and _on_segment(a, b, d)) or
            (abs(o3) <= 1e-9 and _on_segment(c, d, a)) or
            (abs(o4) <= 1e-9 and _on_segment(c, d, b)))


def self_intersections(pts):
    """[(i, j)] of non-adjacent segments of a closed polyline that cross or touch."""
    P = array(pts)
    n = len(P)
    if n < 4 or not np.isfinite(P).all():
        return []
    A, B = P, np.roll(P, -1, axis=0)
    long = np.hypot(*(B - A).T) >= 1e-9
    lo, hi = np.minimum(A, B) - 1e-6, np.maximum(A, B) + 1e-6
    out = []
    for i in np.flatnonzero(long):                # only those whose boxes meet: an imported outline has hundreds of points
        near = long & np.all((lo <= hi[i]) & (lo[i] <= hi), axis=1)
        near[:i + 2] = False
        if i == 0:
            near[n - 1] = False
        out += [(int(i), int(j)) for j in np.flatnonzero(near) if segments_cross(A[i], B[i], A[j], B[j])]
    return out


def signed_area(pts):
    P = array(pts)
    return 0.5 * float(np.dot(P[:, 0], np.roll(P[:, 1], -1)) -
                       np.dot(P[:, 1], np.roll(P[:, 0], -1)))


def dist_to_closed(pts, q):
    """How far q is from a closed polyline (mm)."""
    P = array(pts)
    if not len(P):
        return float("inf")
    A, B = P, np.roll(P, -1, axis=0)
    ab = B - A
    t = np.clip(((np.asarray(q, float) - A) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
    return float(np.hypot(*(A + ab * t[:, None] - np.asarray(q, float)).T).min())


def _inside(pts, q):
    """True when q is inside the closed polygon (ray casting)."""
    P = array(pts)
    x, y = float(q[0]), float(q[1])
    inside = False
    for a, b in zip(P, np.roll(P, -1, axis=0)):
        if (a[1] > y) != (b[1] > y):
            xx = a[0] + (y - a[1]) * (b[0] - a[0]) / (b[1] - a[1])
            if xx > x:
                inside = not inside
    return inside


# ------------------------------------------------------------------ piece <-> document

def _cuts(pc):
    return [{"fabric": str(f), "count": int(n), "how": str(h)} for f, n, h in pc.cuts]


def piece_to_doc(pc, id=None):
    """A `drafting.Piece` as a JSON-safe document (mm, y down)."""
    seam = points(pc.seam)
    d = {
        "id": str(id if id is not None else (pc.id or "X1")),
        "name": str(pc.name),
        "cuts": _cuts(pc),
        "seam": seam,
        "sa": [float(v) for v in pc.sa],
        "edges": [None if e is None else str(e) for e in pc.edges],
        "cut": points(pc.cutline),
        "notches": [{"at": xy(p), "letter": letter, "double": bool(two)}
                    for p, letter, two in pc.notches],
        "grain": None if pc.grain is None else {"a": xy(pc.grain[0]), "b": xy(pc.grain[1])},
        "fold": [{"a": xy(a), "b": xy(b)} for a, b in pc.fold],
        "lines": [{"points": points(pts), "style": str(st)} for pts, st in pc.lines],
        "texts": [{"at": xy(p), "text": str(t), "size": float(sz), "rot": float(r)}
                  for p, t, sz, r in pc.texts],
        "buttons": [{"at": xy(p), "r": float(r)} for p, r in pc.buttons],
        "holes": [{"a": xy(a), "b": xy(b)} for a, b in pc.holes],
        "label_at": None if pc.label_at is None else xy(pc.label_at),
        "label_rot": float(getattr(pc, "label_rot", 0.0)),
        "info": [str(s) for s in pc.info],
    }
    path = getattr(pc, "path", None)
    if path is not None:
        d["path"] = copy.deepcopy(path)
    if getattr(pc, "custom", False):
        d["custom"] = True
    if getattr(pc, "freeform_place", None):
        d["place"] = pc.freeform_place
    if getattr(pc, "role", None):
        d["role"] = str(pc.role)
    if pc._given_holds():
        d.update(explicit_cut=True, cut_of=outline_key(d))
    return d


def _cut_list(d):
    cuts = d.get("cuts")
    if cuts:
        out = []
        for c in cuts:
            if isinstance(c, dict):
                out.append((str(c.get("fabric", "self")), int(c.get("count", 1)),
                            str(c.get("how", "single"))))
            else:
                f, n, h = c
                out.append((str(f), int(n), str(h)))
        return out
    return [(str(d.get("fabric", "self")), int(d.get("quantity", 1)), str(d.get("how", "single")))]


def _norm_seg(seg):
    """One path segment as plain JSON data."""
    seg = dict(seg)
    if "to" in seg:
        seg["to"] = xy(seg["to"])
    kind = seg.get("kind", "line")
    if kind == "cubic":
        seg["c1"], seg["c2"] = xy(seg["c1"]), xy(seg["c2"])
    elif kind == "quad":
        seg["c"] = xy(seg["c"])
    elif kind == "arc":
        if "center" in seg:
            seg["center"] = xy(seg["center"])
            r = seg.get("r", seg.get("radius", 1.0))
            seg["r"] = float(r) if isinstance(r, (int, float)) else [float(r[0]), float(r[1])]
            seg["start"] = float(seg.get("start", 0))
            seg["end"] = float(seg.get("end", 0))
            seg["ccw"] = bool(seg.get("ccw", True))
        else:
            r = seg.get("r", [1.0, 1.0])
            seg["r"] = float(r) if isinstance(r, (int, float)) else [float(r[0]), float(r[1])]
            seg["rot"] = float(seg.get("rot", 0))
            seg["large"] = int(bool(seg.get("large", 0)))
            seg["sweep"] = int(bool(seg.get("sweep", 0)))
    return seg


def outline_key(d):
    """What a file's own cut line belongs to: a short code of the stitching line, allowances and fold (to 0.01 mm)."""
    import hashlib
    h = hashlib.sha1()
    for a in (d["seam"], d["sa"], [[q["a"], q["b"]] for q in d.get("fold") or []]):
        h.update((np.round(np.asarray(a, float), 2) + 0.0).tobytes())
    return h.hexdigest()[:12]


def give_cut(d, cut):
    """The document with a cut line of its own (as a file has it). It holds until the outline is changed."""
    d = normalize_piece(d)
    d["cut"], d["explicit_cut"], d["cut_of"] = points(cut), True, outline_key(d)
    return d


def normalize_piece(d):
    """A copy with the fields a piece needs, filled in from the short forms."""
    d = copy.deepcopy(d or {})
    d["id"] = str(d.get("id") or "X1")
    d["name"] = str(d.get("name") or "PIECE")
    d["cuts"] = [{"fabric": f, "count": n, "how": h} for f, n, h in _cut_list(d)]
    if d.get("path"):
        d["seam"], segmeta = flatten_path_with_meta(d["path"])
    else:
        d["seam"], segmeta = points(d.get("seam") or []), None
    n = len(d["seam"])
    sa = d.get("sa")
    if sa is None:
        sa = d.get("allowance", 10.0)
    if isinstance(sa, (int, float)):
        sa = [float(sa)] * n
    sa = list(sa)
    edges = d.get("edges")
    if isinstance(edges, str):
        edges = [edges]
    edges = list(edges or [])
    has_seg_sa = bool(segmeta) and any(q and q.get("sa") is not None for q in segmeta)
    has_seg_edges = bool(segmeta) and any(q and q.get("edge") is not None for q in segmeta)
    out_sa, out_edges = [], []
    for i in range(n):
        m = segmeta[i] if segmeta and i < len(segmeta) else None
        if has_seg_sa and m and m.get("sa") is not None:
            out_sa.append(float(m["sa"]))
        else:
            out_sa.append(float(sa[i if len(sa) == n else min(i, len(sa) - 1)]) if sa else 10.0)
        if has_seg_edges and m and m.get("edge") is not None:
            out_edges.append(str(m["edge"]))
        else:
            out_edges.append(None if i >= len(edges) or edges[i] is None else str(edges[i]))
    d["sa"] = out_sa
    d["edges"] = out_edges
    for i, e in enumerate(d["edges"]):
        if e is None:
            d["edges"][i] = "edge %d" % (i + 1)
    if not d.get("notches"):
        d["notches"] = []
    if not d.get("lines"):
        d["lines"] = []
    if not d.get("texts"):
        d["texts"] = []
    if not d.get("buttons"):
        d["buttons"] = []
    if not d.get("holes"):
        d["holes"] = []
    if not d.get("fold"):
        d["fold"] = []
    if not d.get("info"):
        d["info"] = []
    d["notches"] = [{"at": xy((q.get("at") if isinstance(q, dict) else q[0])),
                     "letter": (q.get("letter") if isinstance(q, dict) else q[1]),
                     "double": bool(q.get("double") if isinstance(q, dict) else q[2])}
                    for q in d["notches"]]
    d["lines"] = [{"points": points(q.get("points") if isinstance(q, dict) else q[0]),
                   "style": str(q.get("style") if isinstance(q, dict) else q[1])} for q in d["lines"]]
    d["texts"] = [{"at": xy(q.get("at") if isinstance(q, dict) else q[0]),
                   "text": str(q.get("text") if isinstance(q, dict) else q[1]),
                   "size": float(q.get("size", 10) if isinstance(q, dict) else q[2]),
                   "rot": float(q.get("rot", 0) if isinstance(q, dict) else q[3])} for q in d["texts"]]
    d["buttons"] = [{"at": xy(q.get("at") if isinstance(q, dict) else q[0]),
                     "r": float(q.get("r", 8) if isinstance(q, dict) else q[1])} for q in d["buttons"]]
    d["holes"] = [{"a": xy(q.get("a") if isinstance(q, dict) else q[0]),
                   "b": xy(q.get("b") if isinstance(q, dict) else q[1])} for q in d["holes"]]
    d["fold"] = [{"a": xy(q.get("a") if isinstance(q, dict) else q[0]),
                  "b": xy(q.get("b") if isinstance(q, dict) else q[1])} for q in d["fold"]]
    g = d.get("grain")
    d["grain"] = None if not g else {"a": xy(g.get("a") if isinstance(g, dict) else g[0]),
                                     "b": xy(g.get("b") if isinstance(g, dict) else g[1])}
    if d.get("label_at"):
        d["label_at"] = xy(d["label_at"])
    else:
        d["label_at"] = None
    d["info"] = [str(s) for s in d["info"]]
    d["label_rot"] = float(d.get("label_rot", 0.0) or 0.0)
    if d.get("path"):
        p = d["path"]
        d["path"] = {"start": xy(p.get("start", [0, 0])), "closed": bool(p.get("closed", True)),
                     "segments": [_norm_seg(seg) for seg in p.get("segments") or []]}
    if d.get("cut"):
        d["cut"] = points(d["cut"])
    if d.get("explicit_cut") and (not d.get("cut") or d.get("cut_of") != outline_key(d)):
        for k in ("explicit_cut", "cut_of", "cut"):          # the outline was changed since: worked out from the allowances again
            d.pop(k, None)
    return d


def validate_piece(d, tol=TOL):
    """What is wrong with one piece document ([] when it can be cut and sewn)."""
    d = normalize_piece(d)
    bad = []
    P = array(d["seam"])
    if d.get("path") and not d["path"].get("closed", True):
        bad.append("its outline is open")
    if len(P) < 3:
        bad.append("its outline has fewer than three points")
    if not _finite(P):
        bad.append("its outline has a coordinate that is not a number")
    elif len(P) >= 3:
        if self_intersections(P):
            bad.append("its outline crosses itself")
        if abs(signed_area(P)) < 1.0:
            bad.append("its outline encloses no area")
    if len(d["sa"]) != len(P):
        bad.append("seam allowances do not match the outline")
    if any(not math.isfinite(float(v)) or float(v) < 0 or float(v) > 100 for v in d["sa"]):
        bad.append("a seam allowance is not between 0 and 100 mm")
    if len(d["edges"]) != len(P):
        bad.append("edge names do not match the outline")
    if not d["cuts"]:
        bad.append("it has no fabric")
    for f, n, h in _cut_list(d):
        if h not in ("pair", "two", "fold", "single", "bias"):
            bad.append("unknown cutting instruction %r" % h)
        if n < 1 or n > 20:
            bad.append("a cut count is not between 1 and 20")
        if h == "fold" and n < 1:
            bad.append("a piece on the fold is cut at least once")
    if any(h == "fold" for _f, _n, h in _cut_list(d)) and len(d["fold"]) != 1:
        bad.append("a piece cut on the fold needs exactly one fold line")
    for q in d["fold"]:
        for p in (q["a"], q["b"]):
            if dist_to_closed(P, p) > 0.5:
                bad.append("a fold line is not on the outline")
                break
    if not str(d["name"]).strip():
        bad.append("it has no name")
    for q in d["notches"]:
        at = q.get("at") if isinstance(q, dict) else q[0]
        if not _finite(at):
            bad.append("a notch has no place")
    return bad


def piece_from_doc(d, garment="", name=None, id=None, tol=TOL):
    """A `drafting.Piece` from a document. Curves are flattened at `tol` mm."""
    from drafting import Piece
    d = normalize_piece(d)
    seam = path_from_doc(d, tol) if d.get("path") else [p[:] for p in d["seam"]]
    if name is not None:
        d["name"] = str(name)
    if id is not None:
        d["id"] = str(id)
    pc = Piece(garment, d["name"], seam, d["sa"], _cut_list(d), edges=d["edges"],
               fold=[(q["a"], q["b"]) if isinstance(q, dict) else (q[0], q[1]) for q in d["fold"]],
               info=list(d["info"]))
    pc.id = d["id"]
    pc.notches = [(array(q.get("at") if isinstance(q, dict) else q[0]).reshape(2),
                   (q.get("letter") if isinstance(q, dict) else q[1]),
                   bool(q.get("double") if isinstance(q, dict) else q[2])) for q in d["notches"]]
    pc.lines = [([array(p).reshape(2) for p in (q["points"] if isinstance(q, dict) else q[0])],
                 (q["style"] if isinstance(q, dict) else q[1])) for q in d["lines"]]
    pc.texts = [(array(q.get("at") if isinstance(q, dict) else q[0]).reshape(2),
                 str(q.get("text") if isinstance(q, dict) else q[1]),
                 float(q.get("size", 10) if isinstance(q, dict) else q[2]),
                 float(q.get("rot", 0) if isinstance(q, dict) else q[3])) for q in d["texts"]]
    pc.buttons = [(array(q.get("at") if isinstance(q, dict) else q[0]).reshape(2),
                   float(q.get("r", 8) if isinstance(q, dict) else q[1])) for q in d["buttons"]]
    pc.holes = [tuple(array(q[k] if isinstance(q, dict) else q[i]).reshape(2) for i, k in enumerate(("a", "b")))
                for q in d["holes"]]
    g = d.get("grain")
    pc.grain = None if not g else (array(g["a"] if isinstance(g, dict) else g[0]).reshape(2),
                                   array(g["b"] if isinstance(g, dict) else g[1]).reshape(2))
    pc.label_at = None if not d.get("label_at") else array(d["label_at"]).reshape(2)
    pc.label_rot = float(d.get("label_rot", 0.0))
    if d.get("path"):
        pc.path = copy.deepcopy(d["path"])
    if d.get("custom"):
        pc.custom = True
    if d.get("place"):
        pc.freeform_place = d["place"]
    if d.get("role"):
        pc.role = str(d["role"])
    if d.get("explicit_cut"):
        pc.give_cut(d["cut"])
    return pc


# ------------------------------------------------------------------ garment document

def garment_to_doc(G):
    """Pieces plus the sewing steps and the explicit seam graph, as one document."""
    pieces = [piece_to_doc(pc) for pc in G.pieces]
    steps = []
    seams = []
    for st in G.steps:
        groups = []
        for grp in st["sew"]:
            members = [{"piece": pc.name, "id": pc.id, "edge": e} for pc, e in grp]
            groups.append(members)
            if len(members) == 2:
                seams.append({"a": {"piece": grp[0][0].name, "edge": grp[0][1]},
                              "b": {"piece": grp[1][0].name, "edge": grp[1][1]},
                              "step": st["n"], "title": st["title"]})
        steps.append({"n": st["n"], "title": st["title"], "body": list(st["body"]),
                      "sew": groups, "show": [pc.name for pc in st["show"]]})
    return {"format": FORMAT, "version": VERSION, "kind": "garment",
            "key": G.key, "title": G.title, "prefix": G.prefix, "blurb": G.blurb,
            "fabrics": {k: list(v) for k, v in G.fabrics.items()},
            "pieces": pieces, "seams": seams, "steps": steps}


def _piece_named(G, name):
    return next((pc for pc in G.pieces if pc.name == name or pc.id == name), None)


def garment_from_doc(doc, key=None, title=None):
    """A `drafting.Garment` from a document: its pieces, steps and seam graph."""
    from drafting import Garment
    doc = doc or {}
    G = Garment(str(key or doc.get("key") or "custom"), str(title or doc.get("title") or "Custom pattern"),
                str(doc.get("prefix") or "X"), {k: tuple(v) for k, v in (doc.get("fabrics") or {}).items()}
                or {"self": ("main fabric", None)}, str(doc.get("blurb") or ""))
    used = set()
    for i, pd in enumerate(doc.get("pieces") or []):
        pd = normalize_piece(pd)
        pid = pd["id"]
        if pid in used:
            pid = "%s_%d" % (pid, i + 1)
        pd["id"] = pid
        used.add(pid)
        G.pieces.append(piece_from_doc(pd, garment=G.key))
    for st in doc.get("steps") or []:
        groups = []
        for grp in st.get("sew") or []:
            mem = []
            for m in grp:
                pc = _piece_named(G, m.get("piece") or m.get("id"))
                if pc is not None and m.get("edge") in pc.edges:
                    mem.append((pc, m["edge"]))
            if mem:
                groups.append(mem)
        show = [pc for pc in (_piece_named(G, n) for n in st.get("show") or []) if pc is not None]
        G.step(st.get("title", "Sew"), list(st.get("body") or []), sew=groups, show=show)
    if not (doc.get("steps") or []) and doc.get("seams"):
        for s in doc["seams"]:
            a, b = s.get("a") or {}, s.get("b") or {}
            pa, pb = _piece_named(G, a.get("piece")), _piece_named(G, b.get("piece"))
            if pa is None or pb is None or a.get("edge") not in pa.edges or b.get("edge") not in pb.edges:
                continue
            G.step(s.get("title", "Seam"), ["Sew %s %s to %s %s." % (pa.ref, a["edge"], pb.ref, b["edge"])],
                   sew=[[(pa, a["edge"]), (pb, b["edge"])]], show=[pa, pb])
    return G


def validate_garment(doc):
    """What is wrong with a garment document ([] when every piece and seam can be used)."""
    bad = []
    names, ids = set(), set()
    for pd in (doc or {}).get("pieces") or []:
        pd = normalize_piece(pd)
        if pd["name"] in names:
            bad.append("two pieces are called %s" % pd["name"])
        if pd["id"] in ids:
            bad.append("two pieces have the id %s" % pd["id"])
        names.add(pd["name"])
        ids.add(pd["id"])
        bad += ["%s: %s" % (pd["name"], p) for p in validate_piece(pd)]
    by_name = {normalize_piece(p)["name"]: normalize_piece(p) for p in (doc or {}).get("pieces") or []}
    for s in (doc or {}).get("seams") or []:
        for side in ("a", "b"):
            q = s.get(side) or {}
            pc = by_name.get(q.get("piece"))
            if pc is None:
                bad.append("a seam names a piece that is not there: %s" % q.get("piece"))
            elif q.get("edge") not in pc["edges"]:
                bad.append("%s has no edge %r" % (pc["name"], q.get("edge")))
    return bad


def to_json(doc, path=None, indent=None):
    text = json.dumps(doc, indent=indent, ensure_ascii=False)
    if path:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return text


def from_json(text_or_path):
    if hasattr(text_or_path, "read"):
        return json.load(text_or_path)
    s = str(text_or_path)
    if s.lstrip().startswith("{"):
        return json.loads(s)
    with open(s, encoding="utf-8") as f:
        return json.load(f)


# ------------------------------------------------------------------ selftest

def selftest():
    import wardrobe
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    raw, m = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "measurements.json"))
    G = wardrobe.build_garment("shirt", raw, m)
    pc = next(p for p in G.pieces if p.name == "FRONT")
    d = piece_to_doc(pc)
    pc2 = piece_from_doc(d)
    check(np.allclose(pc.seam, pc2.seam) and pc.edges == pc2.edges and pc.sa == pc2.sa,
          "a drafted piece keeps its outline, edge names and allowances")
    check(np.allclose(pc.cutline, pc2.cutline, atol=1e-3) and pc.cuts == pc2.cuts,
          "its cut line and cutting instruction")
    check(len(pc.notches) == len(pc2.notches) and len(pc.lines) == len(pc2.lines) and
          len(pc.texts) == len(pc2.texts) and len(pc.buttons) == len(pc2.buttons),
          "notches, marks, words and buttons")
    check(not validate_piece(d), "the document is valid: %s" % validate_piece(d))
    check(not validate_garment(garment_to_doc(G)), "the garment document is valid")
    G2 = garment_from_doc(garment_to_doc(G))
    check(len(G2.pieces) == len(G.pieces) and len(G2.steps) == len(G.steps),
          "a garment document reads back with its pieces and steps")
    # curves: a cubic stays a curve in the document, and flattens within tolerance
    curve = {"id": "C1", "name": "CURVED", "cuts": [{"fabric": "self", "count": 1, "how": "single"}],
             "path": {"start": [0, 0], "closed": True, "segments": [
                 {"kind": "line", "to": [100, 0]},
                 {"kind": "cubic", "c1": [150, 0], "c2": [150, 100], "to": [100, 100]},
                 {"kind": "line", "to": [0, 100]}]}}
    c = piece_from_doc(curve)
    check(len(c.seam) > 4 and 100 < c.bbox[1] - c.bbox[0] < 200 and
          hasattr(c, "path") and piece_to_doc(c)["path"]["segments"][1]["kind"] == "cubic",
          "a curve is kept in the document and flattened for the app")
    arc = {"start": [0, 0], "closed": False, "segments": [
        {"kind": "line", "to": [100, 0]},
        {"kind": "arc", "r": [50, 50], "rot": 0, "large": 0, "sweep": 1, "to": [200, 0]}]}
    flat = flatten_path(arc)
    check(len(flat) > 10 and abs(min(p[1] for p in flat) + 50) < 0.2,
          "an arc is kept as an arc and flattened within 0.2 mm")
    bad = dict(curve)
    bad["seam"] = [[0, 0], [100, 100], [0, 100], [100, 0]]
    bad["path"] = None
    check(any("crosses" in p for p in validate_piece(bad)), "a crossing outline is refused")
    # JSON round trip
    text = to_json({"piece": d})
    check(from_json(text)["piece"]["name"] == pc.name, "JSON keeps the document")
    print("pattern_doc selftest:", "PASS" if ok else "FAIL")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[1])
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(argv)
    if args.selftest:
        return 0 if selftest() else 1
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())