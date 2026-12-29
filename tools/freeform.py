#!/usr/bin/env python3
"""
freeform.py - pieces and pattern operations that are not a builder's options
(IMPROVEMENTS.md, 59).

A design's version may hold a `freeform` document beside its options and outline edits:

    "freeform": {
        "pieces": [pattern_doc piece, ...],       # made on the blank board or imported
        "seams":  [{"a": {"piece", "edge"}, "b": {...}, "title", "body"}],
        "steps":  [{"title", "body", "sew": [[{"piece", "edge"}, ...]], "show": [...]}],
        "ops":    [{"op": "move_dart", "piece", "dart", "edge", "at"}, ...],
        "auto_steps": true
    }

`add_pieces(G, ff)` puts the custom pieces in a freshly drafted garment; `apply(G, ff, m)`
performs the operations and writes the sewing steps for their seams.  The pieces are
ordinary `drafting.Piece` objects, so labels, layouts, PDF/SVG/DXF, the seam graph and the
3D file see them without a second code path.

    add_piece / remove_piece       the custom pieces of a design
    add_seam / remove_seam         the explicit assembly graph
    move_dart / add_op             saved, undoable pattern operations
    suggest_seams                  likely partners for an edge, for the user to confirm

    python tools\freeform.py --selftest
"""
import argparse
import copy
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import pattern_doc  # noqa: E402
import freeform_edit  # noqa: E402

# Operations applied to the saved piece documents as they are made (the document is the
# result), and operations replayed on the drafted garment each time it is built.
DOC_OPS = ("edit_piece", "mirror_piece", "duplicate_piece")
RUN_OPS = ("slash_spread", "hinge_spread", "lengthen_shorten", "flare", "gather", "split_piece", "join_pieces")
KINDS = ("move_dart",) + DOC_OPS + RUN_OPS


def empty():
    return {"pieces": [], "seams": [], "steps": [], "ops": [], "auto_steps": True,
            "steps_complete": False}


def _str(v, default=""):
    return str(v) if v is not None else default


def _point(v, default=None):
    try:
        p = [float(v[0]), float(v[1])]
        return p if np.isfinite(p).all() else default
    except (TypeError, ValueError, IndexError):
        return default


def _unique(base, used, sep=" "):
    base = str(base or "PIECE")
    if base not in used:
        return base
    k = 2
    while "%s%s%d" % (base, sep, k) in used:
        k += 1
    return "%s%s%d" % (base, sep, k)


def clean_piece(p):
    """One custom piece from a file, made safe, or None when it cannot be used."""
    try:
        d = pattern_doc.normalize_piece(p)
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if pattern_doc.validate_piece(d):
        return None
    d["custom"] = True
    return d


def clean(ff):
    """The free-form part of a design, made safe. Unknown entries are left out."""
    out = empty()
    if not isinstance(ff, dict):
        return out
    used = set()
    for p in ff.get("pieces") or []:
        d = clean_piece(p)
        if d is None:
            continue
        d["name"] = _unique(d["name"], used)
        used.add(d["name"])
        d["id"] = _unique(d["id"], {q["id"] for q in out["pieces"]}, "-")
        out["pieces"].append(d)
    out["auto_steps"] = ff.get("auto_steps", True) is not False
    out["steps_complete"] = ff.get("steps_complete", False) is True
    for s in ff.get("seams") or []:
        if not isinstance(s, dict):
            continue
        a, b = (s.get("a") or {}), (s.get("b") or {})
        if not isinstance(a, dict) or not isinstance(b, dict) or not a.get("piece") or not b.get("piece"):
            continue
        out["seams"].append({"a": {"piece": str(a["piece"]), "edge": str(a.get("edge") or "")},
                             "b": {"piece": str(b["piece"]), "edge": str(b.get("edge") or "")},
                             "title": str(s.get("title") or "Seam"),
                             "body": [str(x) for x in s.get("body") or [] if x],
                              "direction": str(s.get("direction") or "as drawn"),
                              "match": [str(x) for x in s.get("match") or [] if x],
                              "role": str(s.get("role") or "")})
    for st in ff.get("steps") or []:
        if not isinstance(st, dict):
            continue
        groups = []
        for grp in st.get("sew") or []:
            if not isinstance(grp, list):
                continue
            mem = [{"piece": str(q.get("piece")), "edge": str(q.get("edge") or "")}
                   for q in grp if isinstance(q, dict) and q.get("piece")]
            if mem:
                groups.append(mem)
        out["steps"].append({"title": str(st.get("title") or "Sew"),
                             "body": [str(x) for x in st.get("body") or [] if x],
                             "sew": groups, "show": [str(x) for x in st.get("show") or []]})
    for op in ff.get("ops") or []:
        if not isinstance(op, dict) or op.get("op") not in KINDS:
            continue
        try:
            if op["op"] == "move_dart":
                at = _point(op.get("at"))
                out["ops"].append({"op": "move_dart", "piece": str(op.get("piece") or ""),
                                   "dart": max(0, int(op.get("dart", 0) or 0)),
                                   "edge": str(op.get("edge") or ""),
                                   **({"at": at} if at is not None else {}),
                                   **({"angle": float(op["angle"])} if _finite_num(op.get("angle")) else {}),
                                   **({"width": float(op["width"])} if _finite_num(op.get("width")) else {}),
                                   **({"depth": float(op["depth"])} if _finite_num(op.get("depth")) else {}),
                                   **({"source": op["source"]} if isinstance(op.get("source"), dict) else {})})
            else:
                out["ops"].append({str(k): _json_safe(v) for k, v in op.items()})
        except (TypeError, ValueError, IndexError):
            continue
    return out


def _json_safe(v):
    if isinstance(v, dict):
        return {str(k): _json_safe(q) for k, q in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(q) for q in v]
    if isinstance(v, np.ndarray):
        return [_json_safe(q) for q in v.tolist()]
    if isinstance(v, np.generic):
        return v.item()
    if v is None or isinstance(v, (str, int, float, bool)):
        return v
    return str(v)


def _finite_num(v):
    try:
        return math.isfinite(float(v))
    except (TypeError, ValueError):
        return False


# ------------------------------------------------------------------ editing the document

def add_piece(ff, piece):
    """A copy of ff with one custom piece more (its name/id made unique).

    Raises ValueError when the new piece cannot be cut (an open/crossing outline, no fabric...)."""
    out = clean(ff)
    d = pattern_doc.normalize_piece(piece)
    d["custom"] = True
    d["name"] = _unique(d["name"], {p["name"] for p in out["pieces"]})
    used_ids = {p["id"] for p in out["pieces"]}
    if d["id"] == "X1" and "X1" in used_ids:
        k = 2
        while "X%d" % k in used_ids:
            k += 1
        d["id"] = "X%d" % k
    else:
        d["id"] = _unique(d["id"], used_ids, "-")
    problems = pattern_doc.validate_piece(d)
    if problems:
        raise ValueError("%s: %s" % (d["name"], "; ".join(problems)))
    out["pieces"].append(d)
    return out


def new_piece(name, pts, sa=10.0, fabric="self", count=1, how="single", edges=None,
              grain=None, fold=None, place=None, id=None):
    """A polygon piece as a custom piece document, local mm coordinates."""
    P = np.asarray(pts, float).reshape(-1, 2)
    if len(P) > 1 and np.hypot(*(P[-1] - P[0])) < 1e-7:
        P = P[:-1]
    n = len(P)
    if edges is None:
        edges = ["edge %d" % (i + 1) for i in range(n)]
    if grain is None:
        lo, hi = P.min(axis=0), P.max(axis=0)
        mid = (lo + hi) / 2
        length = min(150.0, max(20.0, 0.45 * (hi[1] - lo[1])))
        grain = {"a": [float(mid[0]), float(mid[1] - length / 2)],
                 "b": [float(mid[0]), float(mid[1] + length / 2)]}
    out = {"id": id or "X1", "name": str(name), "custom": True,
               "cuts": [{"fabric": fabric, "count": int(count), "how": how}],
               "seam": pattern_doc.points(P), "sa": [float(sa)] * n,
               "edges": list(edges), "grain": grain, "fold": fold or []}
    if place:
        out["place"] = place
    return out


def piece(ff, name):
    return next((p for p in (ff or {}).get("pieces", []) if p["name"] == name or p["id"] == name), None)


def _op_targets(op):
    if op.get("op") == "join_pieces":
        return (op["a"], op["b"])
    return (op,)


def remove_piece(ff, name):
    out = clean(ff)
    target = piece(out, name)
    if target is None:
        return out
    refs = {target["name"], target["id"]}
    out["pieces"].remove(target)
    out["seams"] = [s for s in out["seams"]
                    if s["a"]["piece"] not in refs and s["b"]["piece"] not in refs]
    out["ops"] = [o for o in out["ops"] if all(q.get("piece") not in refs for q in _op_targets(o))]
    kept = []
    for st in out["steps"]:
        groups = [g for g in st["sew"] if all(q["piece"] not in refs for q in g)]
        if st["sew"] and not groups:
            continue
        st["sew"] = groups
        st["show"] = [n for n in st["show"] if n not in refs]
        kept.append(st)
    out["steps"] = kept
    return out


def _sync_path_meta(p):
    """A piece whose path carries the edge names and allowances of its current seam."""
    if not p.get("path"):
        return p
    path = freeform_edit.canonical_path(p)
    A = freeform_edit.anchors(p)
    S = np.asarray(p["seam"], float)
    for i, seg in enumerate(path["segments"]):
        near = int(np.argmin(np.hypot(*(S - np.asarray(A[i], float)).T)))
        seg["sa"] = p["sa"][near]
        seg["edge"] = p["edges"][near]
    p["path"] = path
    return pattern_doc.normalize_piece(p)


def set_piece(ff, name, **kw):
    """Change fields of a custom piece (name, sa, edges, cuts, grain, fold, place)."""
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        return out
    if "name" in kw and kw["name"]:
        new = _unique(str(kw["name"]), {q["name"] for q in out["pieces"] if q is not p})
        old = p["name"]
        for s in out["seams"]:
            for side in ("a", "b"):
                if s[side]["piece"] == old:
                    s[side]["piece"] = new
        for st in out["steps"]:
            for grp in st["sew"]:
                for q in grp:
                    if q["piece"] == old:
                        q["piece"] = new
            st["show"] = [new if n == old else n for n in st["show"]]
        for o in out["ops"]:
            for q in _op_targets(o):
                if q.get("piece") == old:
                    q["piece"] = new
        p["name"] = new
    for k in ("sa", "edges", "grain", "fold", "place", "role", "label_at", "label_rot", "info", "notches", "lines"):
        if k in kw:
            p[k] = copy.deepcopy(kw[k])
    if "cuts" in kw:
        p["cuts"] = [{"fabric": str(f), "count": int(n), "how": str(h)} for f, n, h in kw["cuts"]]
    if p.get("path") and ("sa" in kw or "edges" in kw):
        out = _replace_doc(out, p, _sync_path_meta(p))
    return out


def set_edge_sa(ff, name, index, sa):
    """The allowance of one segment of a custom piece."""
    out = clean(ff)
    p = piece(out, name)
    if p is not None and 0 <= int(index) < len(p["sa"]):
        p["sa"][int(index)] = max(0.0, min(100.0, float(sa)))
    return out


def _replace_doc(ff, old, new):
    out = clean(ff)
    for i, p in enumerate(out["pieces"]):
        if p is old or p["name"] == old["name"]:
            out["pieces"][i] = new
            return out
    return out


def _audit(ff, op):
    out = clean(ff)
    out["ops"].append({"op": op.pop("op"), **_json_safe(op), "in_doc": True})
    return out


def edit_piece(ff, name, action, audit=True, **kw):
    """One board edit to a custom piece, saved with the design (undoable by the caller).

    action: add_anchor, delete_anchor, move_anchor, smooth_anchor, corner_anchor,
    curve_segment, set_handle, smooth_outline, spread, lengthen, flare, gather.
    """
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    fn = {"add_anchor": freeform_edit.add_anchor, "delete_anchor": freeform_edit.delete_anchor,
          "move_anchor": freeform_edit.move_anchor, "smooth_anchor": freeform_edit.smooth_anchor,
          "corner_anchor": freeform_edit.corner_anchor, "curve_segment": freeform_edit.curve_segment,
          "set_handle": freeform_edit.set_handle, "smooth_outline": freeform_edit.smooth_outline,
          "spread": freeform_edit.spread_doc, "lengthen": freeform_edit.lengthen_doc,
          "flare": freeform_edit.flare_doc, "gather": freeform_edit.flare_doc}.get(action)
    if fn is None:
        raise ValueError("unknown piece edit %r" % action)
    if action == "gather":
        kw["mode"] = "gather"
    new = fn(p, **kw)
    problems = pattern_doc.validate_piece(new)
    if problems:
        raise ValueError("%s: %s" % (new.get("name", name), "; ".join(problems)))
    out = _replace_doc(out, p, new)
    if not audit:
        return out
    return _audit(out, dict(op="edit_piece", piece=str(name), action=str(action), **kw))


def mirror_piece(ff, name, axis=0, about=None, copy=True):
    """A mirrored copy of a custom piece (or the piece itself when copy is False)."""
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    new = freeform_edit.mirror_doc(p, axis=axis, about=about)
    new["id"] = str(p["id"]) + "M"
    if not copy:
        new["name"] = p["name"]
        out = _replace_doc(out, p, new)
    else:
        out = add_piece(out, new)
    return _audit(out, {"op": "mirror_piece", "piece": str(name), "axis": int(axis),
                        "about": about, "copy": bool(copy)})


def duplicate_piece(ff, name, new_name=None, dx=20.0, dy=20.0):
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    new = freeform_edit.duplicate_doc(p, name=new_name, dx=dx, dy=dy)
    out = add_piece(out, new)
    return _audit(out, {"op": "duplicate_piece", "piece": str(name),
                        "new_name": new["name"], "dx": float(dx), "dy": float(dy)})


def _near_outline(d, at):
    P = np.asarray(d["seam"], float)
    A, B = P, np.roll(P, -1, axis=0)
    ab = B - A
    t = np.clip(((np.asarray(at, float) - A) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
    Q = A + ab * t[:, None]
    j = int(np.argmin(np.hypot(*(Q - np.asarray(at, float)).T)))
    return Q[j]


def add_notch(ff, name, at, letter=None, double=False):
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    q = _near_outline(p, at)
    p.setdefault("notches", []).append({"at": pattern_doc.xy(q),
                                         "letter": (str(letter) if letter else None),
                                         "double": bool(double)})
    return _audit(out, {"op": "edit_piece", "piece": str(name), "action": "add_notch",
                        "at": pattern_doc.xy(q), "letter": letter, "double": bool(double)})


def add_internal_line(ff, name, pts, style="mark"):
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    P = pattern_doc.points(pts)
    if len(P) < 2:
        raise ValueError("a line needs two points")
    p.setdefault("lines", []).append({"points": P, "style": str(style)})
    return _audit(out, {"op": "edit_piece", "piece": str(name), "action": "add_line",
                        "points": P, "style": str(style)})


def add_text(ff, name, at, text, size=10.0, rot=0.0):
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    p.setdefault("texts", []).append({"at": pattern_doc.xy(at), "text": str(text),
                                       "size": float(size), "rot": float(rot)})
    return _audit(out, {"op": "edit_piece", "piece": str(name), "action": "add_text",
                        "at": pattern_doc.xy(at), "text": str(text),
                        "size": float(size), "rot": float(rot)})


def add_button(ff, name, at, r=8.0, hole=False):
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("there is no custom piece called %s" % name)
    if hole:
        a = np.asarray(at, float)
        p.setdefault("holes", []).append({"a": pattern_doc.xy(a - [r, 0]),
                                           "b": pattern_doc.xy(a + [r, 0])})
    else:
        p.setdefault("buttons", []).append({"at": pattern_doc.xy(at), "r": float(r)})
    return _audit(out, {"op": "edit_piece", "piece": str(name),
                        "action": "add_buttonhole" if hole else "add_button",
                        "at": pattern_doc.xy(at), "r": float(r)})


def set_edge_allowances(ff, name, values):
    """The allowance of each segment of a custom piece, in one undoable change."""
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        return out
    vals = [max(0.0, min(100.0, float(v))) for v in values]
    if len(vals) != len(p["sa"]):
        raise ValueError("this piece has %d edges" % len(p["sa"]))
    p["sa"] = vals
    if p.get("path"):
        path = freeform_edit.canonical_path(p)
        A = freeform_edit.anchors(p)
        S = np.asarray(p["seam"], float)
        for i, seg in enumerate(path["segments"]):
            near = int(np.argmin(np.hypot(*(S - np.asarray(A[i], float)).T)))
            seg["sa"] = vals[near]
        p["path"] = path
        p = pattern_doc.normalize_piece(p)
        out = _replace_doc(out, piece(out, name), p)
    return out


def fold_edge(piece_doc, edge):
    """({"a","b"}, segment indices) of the longest run of a custom piece's edge, for a fold.

    The fold line joins the run's ends, and its segments have no seam allowance. None when the
    piece has no such edge."""
    d = pattern_doc.normalize_piece(piece_doc)
    edges, seam = d["edges"], d["seam"]
    n = len(edges)
    idx = [i for i, e in enumerate(edges) if e == edge]
    if not idx:
        return None
    runs, cur = [], []
    start = next((i for i in range(n) if edges[i] != edge), 0)
    for k in range(n):
        i = (start + 1 + k) % n
        if edges[i] == edge:
            cur.append(i)
        elif cur:
            runs.append(cur)
            cur = []
    if cur:
        runs.append(cur)
    run = max(runs, key=len)
    pts = [seam[i] for i in run] + [seam[(run[-1] + 1) % n]]
    return {"a": pts[0], "b": pts[-1]}, run


def name_stretch(ff, name, edge, start, end):
    """(the document, the stretch's name): a stretch of a custom piece's edge, start to end mm along it, becomes an edge of its own, so that it can be
    sewn by itself. The whole edge keeps its name."""
    out = clean(ff)
    p = piece(out, name)
    if p is None:
        raise ValueError("only a piece you drew or imported can be sewn along a part of its edge; %s is sewn along the whole of it" % name)
    length = freeform_edit.edge_run(p, edge)[0]
    if start < 0.5 and end > length - 0.5:
        return out, edge
    used = [s["title"] for s in out["seams"] for q in (s["a"], s["b"]) if (q["piece"], q["edge"]) == (p["name"], edge)]
    used += [st["title"] for st in out["steps"] for g in st["sew"] for q in g if (q["piece"], q["edge"]) == (p["name"], edge)]
    if used:
        raise ValueError("the %s of %s is sewn already (%s): take that seam out first" % (edge, name, used[0]))
    new = _unique(str(edge) + " part", set(p["edges"]))
    out = _replace_doc(out, p, freeform_edit.name_stretch(p, edge, start, end, new))
    return _audit(out, {"op": "edit_piece", "piece": str(name), "action": "name_stretch", "edge": str(edge), "start": float(start), "end": float(end), "new": new}), new


def add_seam(ff, a_piece, a_edge, b_piece, b_edge, title="Seam", body=(),
             direction="as drawn", match=(), role="", a_stretch=None, b_stretch=None):
    """a_stretch, b_stretch: (from, to) mm along the edge when only that part of it is sewn (name_stretch)."""
    out = clean(ff)
    if a_stretch:
        out, a_edge = name_stretch(out, a_piece, a_edge, *a_stretch)
    if b_stretch:
        out, b_edge = name_stretch(out, b_piece, b_edge, *b_stretch)
    out["seams"].append({"a": {"piece": str(a_piece), "edge": str(a_edge)},
                         "b": {"piece": str(b_piece), "edge": str(b_edge)},
                         "title": str(title), "body": [str(x) for x in body if x],
                         "direction": str(direction), "match": [str(x) for x in match if x],
                         "role": str(role)})
    if out["steps_complete"]:
        s = out["seams"][-1]
        return append_step(out, s["title"], s["body"], [[s["a"], s["b"]]], [a_piece, b_piece])
    return out


def remove_seam(ff, k):
    out = clean(ff)
    if 0 <= int(k) < len(out["seams"]):
        s = out["seams"].pop(int(k))
        if out["steps_complete"]:
            for i, st in enumerate(out["steps"]):
                if st["sew"] == [[s["a"], s["b"]]]:
                    del out["steps"][i]
                    break
    return out


def add_op(ff, op):
    out = clean(ff)
    if op.get("op") not in KINDS:
        raise ValueError("unknown free-form operation %r" % op.get("op"))
    out["ops"].append(op)
    return out


def dart_lines(pc):
    """[(index in pc.lines, [mouth, tip, mouth])] of a piece's darts."""
    return [(i, [np.asarray(q, float) for q in pts]) for i, (pts, st) in enumerate(pc.lines)
            if st == "dart" and len(pts) == 3]


def _source_edge(pc, Q):
    """The ordinary edge a dart opens on (the edge beside its "dart mouth" segment)."""
    S = np.asarray(pc.seam, float)
    A, B = Q[0], Q[2]

    def near(p):
        return int(np.argmin(np.hypot(*(S - p).T)))

    ia, ib = near(A), near(B)
    names = []
    for i in (ia, ib):
        for k in (i - 1, i, i + 1):
            e = pc.edges[k % len(pc.edges)]
            if e and e != "dart mouth":
                names.append(e)
    return max(names, key=names.count) if names else (pc.edges[ia] if pc.edges else "")


def move_dart(ff, piece_name, dart=0, edge="shoulder", at=None, angle=0.0):
    """A saved operation that moves (and turns) a dart to another seam of its piece."""
    return add_op(ff, {"op": "move_dart", "piece": str(piece_name), "dart": int(dart),
                       "edge": str(edge), "angle": float(angle),
                       **({"at": [float(at[0]), float(at[1])]} if at is not None else {})})


def _run_op(ff, op):
    return add_op(ff, op)


def _line_of(line):
    """A cut line as it is saved: two places of the piece, mm."""
    a, b = ([float(v) for v in p] for p in line)
    if len(a) != 2 or len(b) != 2 or not all(math.isfinite(v) for v in a + b) or math.dist(a, b) < 1.0:
        raise ValueError("the cut line needs two places that are apart")
    return [a, b]


def across_line(line):
    """{normal, at} of a drawn line, its normal to the right, or down for a line that lies more across."""
    (ax, ay), (bx, by) = _line_of(line)
    n = np.array([-(by - ay), bx - ax]) / math.dist((ax, ay), (bx, by))
    n = n * (1 if (n[0] if abs(n[0]) >= abs(n[1]) else n[1]) > 0 else -1)
    return dict(normal=[float(v) for v in n], at=float(n @ [ax, ay]))


def slash_spread(ff, piece_name, axis=0, at=0.0, amount=20.0, width=40.0, side=1, line=None):
    """A saved slash-and-spread on a piece (replayed when the garment is built). line: two places on the cut, at any angle,
    instead of axis and at."""
    return _run_op(ff, {"op": "slash_spread", "piece": str(piece_name), "axis": int(axis),
                        "at": float(at), "amount": float(amount), "width": float(width),
                        "side": int(side), **(across_line(line) if line is not None else {})})


def hinge_spread(ff, piece_name, line, amount=20.0):
    """A saved cut from line[0], where it opens by `amount`, to line[1], the hinge."""
    if not amount > 0:
        raise ValueError("the cut has to open by more than 0 mm; to take width out, use a dart")
    return _run_op(ff, {"op": "hinge_spread", "piece": str(piece_name), "line": _line_of(line), "amount": float(amount)})


def lengthen_shorten(ff, piece_name, at=0.0, amount=20.0, axis=1, width=30.0, side=1, line=None):
    return _run_op(ff, {"op": "lengthen_shorten", "piece": str(piece_name), "axis": int(axis),
                        "at": float(at), "amount": float(amount), "width": float(width),
                        "side": int(side), **(across_line(line) if line is not None else {})})


def flare(ff, piece_name, edge, amount=40.0):
    return _run_op(ff, {"op": "flare", "piece": str(piece_name), "edge": str(edge),
                        "amount": float(amount)})


def gather(ff, piece_name, edge, amount=40.0):
    return _run_op(ff, {"op": "gather", "piece": str(piece_name), "edge": str(edge),
                        "amount": float(amount)})


def split_piece(ff, piece_name, normal=(1.0, 0.0), at=0.0, names=None, line=None):
    return _run_op(ff, {"op": "split_piece", "piece": str(piece_name),
                        "normal": [float(normal[0]), float(normal[1])], "at": float(at),
                        **(dict(across_line(line), line=_line_of(line)) if line is not None else {}),
                        **({"names": [str(names[0]), str(names[1])]} if names else {})})


def join_pieces(ff, a_piece, a_edge, b_piece, b_edge):
    return _run_op(ff, {"op": "join_pieces", "a": {"piece": str(a_piece), "edge": str(a_edge)},
                        "b": {"piece": str(b_piece), "edge": str(b_edge)}})


# ------------------------------------------------------------------ into a garment

def add_pieces(G, ff):
    """Put the design's custom pieces in G (freshly drafted). Returns notes."""
    notes = []
    used_names = {pc.name for pc in G.pieces}
    used_ids = {pc.id for pc in G.pieces}
    names = {}
    G.freeform_names = names
    G.freeform_places = {}
    for d in (ff or {}).get("pieces", []):
        d = pattern_doc.normalize_piece(d)
        original = d["name"]
        name = _unique(original, used_names)
        used_names.add(name)
        names[original] = name
        pid = _unique(d["id"], used_ids, "-")
        used_ids.add(pid)
        d = dict(d, name=name, id=pid)
        try:
            pc = pattern_doc.piece_from_doc(d, garment=G.key)
        except Exception as ex:                                # noqa: BLE001 - a bad custom piece must not stop the build
            notes.append("The custom piece %s could not be read: %s" % (original, ex))
            continue
        pc.id = pid
        pc.custom = True
        if getattr(pc, "freeform_place", None):
            G.freeform_places[pc.name] = pc.freeform_place
        G.pieces.append(pc)
        for fab in {f for f, _n, _h in pc.cuts}:
            if fab not in G.fabrics:
                G.fabrics[fab] = (fab, 1500.0)
                notes.append("%s uses the fabric %r, which this garment did not have: added to its fabric list." %
                             (pc.ref, fab))
    return notes


def _find(G, name, names):
    name = names.get(name, name)
    pc = next((p for p in G.pieces if p.name == name), None)
    if pc is None:
        pc = next((p for p in G.pieces if p.id == name), None)
    return pc


def _run_for(pc, edge, at=None):
    """(run, point, segment index, t) on the named edge nearest `at`; the longest run's
    middle when at is None."""
    runs = pc.edge_runs(edge)
    if not runs:
        return None
    best = None
    for run in runs:
        R = np.asarray(run, float)
        if at is None:
            c = np.cumsum([0.0] + [math.hypot(*(b - a)) for a, b in zip(R, R[1:])])
            q = np.array([np.interp(c[-1] / 2, c, R[:, k]) for k in (0, 1)])
            if best is None or c[-1] > best[0]:
                i = int(np.clip(np.searchsorted(c, c[-1] / 2) - 1, 0, len(R) - 2))
                t = (c[-1] / 2 - c[i]) / max(c[i + 1] - c[i], 1e-9)
                best = (c[-1], R, q, i, t)
            continue
        A, B = R[:-1], R[1:]
        ab = B - A
        L2 = np.maximum((ab * ab).sum(1), 1e-12)
        t = np.clip(((np.asarray(at, float) - A) * ab).sum(1) / L2, 0.0, 1.0)
        Q = A + ab * t[:, None]
        d = np.hypot(*(Q - np.asarray(at, float)).T)
        i = int(np.argmin(d))
        if best is None or d[i] < best[0]:
            best = (float(d[i]), R, Q[i], i, float(t[i]))
    return None if best is None else best[1:]


def _run_point(run, s):
    R = np.asarray(run, float)
    c = np.r_[0.0, np.cumsum(np.hypot(*np.diff(R, axis=0).T))]
    s = min(max(float(s), 0.0), float(c[-1]))
    k = int(np.clip(np.searchsorted(c, s) - 1, 0, len(R) - 2))
    t = (s - c[k]) / max(c[k + 1] - c[k], 1e-9)
    return R[k] + t * (R[k + 1] - R[k]), k, float(c[-1])


def _fit_tip(pc, mid, direction, depth):
    """The dart tip: depth mm along direction, brought back inside when it leaves the piece."""
    from drafting import depths
    direction = np.asarray(direction, float)
    n = np.hypot(*direction)
    if n < 1e-9:
        return np.asarray(mid, float), 0.0, False
    direction = direction / n
    best = None
    for d in (direction, -direction):
        tip = np.asarray(mid, float) + d * depth
        clear = float(depths(pc.seam, [tip])[0])
        if best is None or clear > best[0]:
            best = (clear, tip)
    clear, tip = best
    if clear >= 5.0:
        return tip, depth, False
    lo, hi = 0.0, depth
    for _ in range(30):
        mid_d = (lo + hi) / 2
        t = np.asarray(mid, float) + (tip - np.asarray(mid, float)) / max(np.hypot(*(tip - np.asarray(mid, float))), 1e-9) * mid_d
        if float(depths(pc.seam, [t])[0]) >= 5.0:
            lo = mid_d
        else:
            hi = mid_d
    return np.asarray(mid, float) + (tip - np.asarray(mid, float)) / max(np.hypot(*(tip - np.asarray(mid, float))), 1e-9) * lo, lo, True


def _new_runtime_pieces(G, old, docs):
    """Replace a drafted piece with the pieces made from docs; returns the new pieces."""
    if old not in G.pieces:
        return []
    at = G.pieces.index(old)
    G.pieces.remove(old)
    used_names = {pc.name for pc in G.pieces}
    used_ids = {pc.id for pc in G.pieces}
    made = []
    for i, d in enumerate(docs):
        d = pattern_doc.normalize_piece(d)
        name = _unique(d["name"], used_names)
        used_names.add(name)
        pid = old.id if len(docs) == 1 and d["name"] == old.name and old.id not in used_ids else _unique(d["id"], used_ids, "-")
        used_ids.add(pid)
        d = dict(d, name=name, id=pid)
        pc = pattern_doc.piece_from_doc(d, garment=G.key)
        pc.id, pc.custom, pc.edited = pid, True, True
        place = getattr(old, "freeform_place", None) or getattr(pc, "freeform_place", None)
        if not place:
            try:
                import drape
                rec = drape.RECIPES.get(G.key)
                place = (rec.get("pieces") or {}).get(old.name) if rec else None
            except Exception:                                # noqa: BLE001 - 3D is optional here
                place = None
        if place:
            pc.freeform_place = place
            if not hasattr(G, "freeform_places"):
                G.freeform_places = {}
            G.freeform_places[pc.name] = place
        G.pieces.insert(at + i, pc)
        made.append(pc)
        for fab in {f for f, _n, _h in pc.cuts}:
            if fab not in G.fabrics:
                G.fabrics[fab] = (fab, 1500.0)
    return made


def _apply_run_op(G, op, names):
    """One saved operation other than move_dart, on the drafted pieces. Returns notes."""
    kind = op.get("op")
    if kind == "join_pieces":
        a, b = op.get("a") or {}, op.get("b") or {}
        pa, pb = _find(G, a.get("piece", ""), names), _find(G, b.get("piece", ""), names)
        if pa is None or pb is None:
            return ["A join was skipped: both pieces must be in this design."]
        try:
            doc = freeform_edit.join_docs(pattern_doc.piece_to_doc(pa), pattern_doc.piece_to_doc(pb),
                                          a.get("edge", ""), b.get("edge", ""))
        except (KeyError, TypeError, ValueError) as ex:
            return ["%s and %s were not joined: %s" % (pa.ref, pb.ref, ex)]
        if pb in G.pieces:
            G.pieces.remove(pb)
        made = _new_runtime_pieces(G, pa, [doc])
        return ["%s and %s are one piece: %s." % (pa.ref, pb.ref, made[0].ref if made else doc["name"])]
    pc = _find(G, op.get("piece", ""), names)
    if pc is None:
        return ["A %s operation was skipped: this design has no %s." % (kind.replace("_", " "), op.get("piece"))]
    d = pattern_doc.piece_to_doc(pc)
    try:
        if kind == "slash_spread":
            new = freeform_edit.spread_doc(d, op.get("axis", 0), op.get("at", 0.0), op.get("amount", 0.0),
                                           op.get("width", 40.0), op.get("side", 1), op.get("normal"))
            what = "Slash and spread"
        elif kind == "hinge_spread":
            new = freeform_edit.hinge_doc(d, *op.get("line"), op.get("amount", 0.0))
            what = "Opened from a hinge"
        elif kind == "lengthen_shorten":
            new = freeform_edit.lengthen_doc(d, op.get("at", 0.0), op.get("amount", 0.0),
                                             op.get("axis", 1), op.get("width", 30.0), op.get("side", 1), op.get("normal"))
            what = "Lengthen/shorten"
        elif kind in ("flare", "gather"):
            new = freeform_edit.flare_doc(d, op.get("edge", ""), op.get("amount", 0.0),
                                          mode="gather" if kind == "gather" else "flare")
            what = "Gathers" if kind == "gather" else "Flare"
        elif kind == "split_piece":
            said = []
            a, b = freeform_edit.split_doc(d, op.get("normal", (1.0, 0.0)), op.get("at", 0.0),
                                           op.get("names"), op.get("line"), said, next_letter(G))
            made = _new_runtime_pieces(G, pc, [a, b])
            return ["%s is split into %s." % (pc.ref, " and ".join(q.ref for q in made))] + ["%s: %s." % (pc.ref, t) for t in said]
        else:
            return []
    except (KeyError, TypeError, ValueError) as ex:
        return ["%s on %s was not done: %s" % (kind.replace("_", " "), pc.ref, ex)]
    made = _new_runtime_pieces(G, pc, [new])
    return ["%s: %s now." % (what, made[0].ref if made else new["name"])]


def _live_steps(G):
    """Rebind reshaped pieces and drop groups that lost a partner to a split or join."""
    current = {(pc.id, pc.name): pc for pc in G.pieces}
    keep = []
    for st in G.steps:
        groups = []
        had = bool(st.get("sew"))
        for grp in st.get("sew", []):
            mem = [(current[pc.id, pc.name], e) for pc, e in grp
                   if (pc.id, pc.name) in current and e in current[pc.id, pc.name].edges]
            if mem and len(mem) == len(grp):
                groups.append(mem)
        show = [current[pc.id, pc.name] for pc in st.get("show", []) if (pc.id, pc.name) in current]
        if had and not groups:
            continue
        if st.get("show") and not show:
            continue
        st = dict(st, sew=groups, show=show)
        keep.append(st)
    G.steps = keep


def apply_ops(G, ff, names=None):
    """The saved operations, in order, on the pieces of G. Returns notes."""
    notes = []
    names = names if names is not None else getattr(G, "freeform_names", {})
    for op in (ff or {}).get("ops", []):
        kind = op.get("op")
        if kind in DOC_OPS:
            continue
        if kind != "move_dart":
            notes += _apply_run_op(G, op, names)
            continue
        pc = _find(G, op.get("piece", ""), names)
        if pc is None:
            notes.append("A moved dart on %s was skipped: this design has no such piece." % op.get("piece"))
            continue
        darts = dart_lines(pc)
        if not darts:
            notes.append("A moved dart on %s was skipped: the piece has no dart." % pc.ref)
            continue
        k = min(max(int(op.get("dart", 0)), 0), len(darts) - 1)
        li, Q = darts[k]
        if not op.get("edge"):
            notes.append("A moved dart on %s was skipped: no seam was chosen." % pc.ref)
            continue
        got = _run_for(pc, op["edge"], op.get("at"))
        if got is None:
            notes.append("A moved dart on %s was skipped: it has no %s edge." % (pc.ref, op["edge"]))
            continue
        run, P, _i, _t = got
        R = np.asarray(run, float)
        length = float(np.hypot(*np.diff(R, axis=0).T).sum())
        width = float(op.get("width") or math.hypot(*(Q[2] - Q[0])))
        depth = float(op.get("depth") or math.hypot(*(Q[1] - (Q[0] + Q[2]) / 2)))
        if width > length - 4.0:
            notes.append("The dart moved to %s %s is narrower there: %.0f mm of room." %
                         (pc.ref, op["edge"], max(0.0, length - 4.0)))
            width = max(4.0, length - 4.0)
        c = np.cumsum([0.0] + [math.hypot(*(b - a)) for a, b in zip(R, R[1:])])
        # where the chosen point lies along the run
        A, B = R[:-1], R[1:]
        ab = B - A
        t = np.clip(((P - A) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
        near = A + ab * t[:, None]
        j = int(np.argmin(np.hypot(*(near - P).T)))
        s = float(c[j] + t[j] * (c[j + 1] - c[j]))
        s = min(max(s, width / 2), length - width / 2) if length > width else length / 2
        p0, _, _ = _run_point(R, s - width / 2)
        p2, _, _ = _run_point(R, s + width / 2)
        mid = (p0 + p2) / 2
        # the inward direction at the middle of the mouth: try both sides and the centroid
        centre = np.asarray(pc.seam, float).mean(axis=0)
        tangent = p2 - p0
        n = np.array([-tangent[1], tangent[0]])
        candidates = [n, -n, centre - mid]
        tips = []
        for d in candidates:
            tip, dep, cut = _fit_tip(pc, mid, d, depth)
            from drafting import depths
            tips.append((float(depths(pc.seam, [tip])[0]), tip, dep, cut))
        clear, tip, dep, cut = max(tips, key=lambda q: q[0])
        source = op.get("source") or {}
        restore = (source.get("line") and source.get("edge") == op.get("edge") and
                   source.get("at") and np.hypot(*(np.asarray(source["at"], float) - P)) < 2.0)
        if restore:
            new = [np.asarray(q, float) for q in source["line"]]
        else:
            new = [p0, tip, p2]
        angle = float(op.get("angle") or 0.0)
        if angle:
            # turn the dart about the middle of its mouth; the mouth stays on the seam
            a = math.radians(angle)
            cs, sn = math.cos(a), math.sin(a)
            v = np.asarray(new[1], float) - (np.asarray(new[0], float) + np.asarray(new[2], float)) / 2
            turned = np.array([[cs, -sn], [sn, cs]]) @ v
            tip2 = (np.asarray(new[0], float) + np.asarray(new[2], float)) / 2 + turned
            from drafting import depths
            if float(depths(pc.seam, [tip2])[0]) < 3.0:
                tip2, _dep, _cut = _fit_tip(pc, (np.asarray(new[0], float) + np.asarray(new[2], float)) / 2,
                                            turned, math.hypot(*turned))
            new = [new[0], tip2, new[2]]
        pc.lines[li] = (new, "dart")
        pc.edited = True
        if cut:
            notes.append("The dart on %s is shorter at the %s: %.0f mm fits there." % (pc.ref, op["edge"], dep))
        notes.append("Dart %s to the %s of %s." % ("turned" if angle else "moved", op["edge"], pc.ref))
    if any(op.get("op") in RUN_OPS for op in (ff or {}).get("ops", [])):
        _live_steps(G)
    return notes


def _default_seam_body(pa, ea, pb, eb, m, extra=None):
    from drafting import finish
    sa = next((pa.sa[i] for i, e in enumerate(pa.edges) if e == ea), 10.0)
    words = ["Sew %s %s to %s %s, right sides together, at %.0f mm; %s. Press the seam." % (
        pa.ref, ea, pb.ref, eb, sa, finish(m, "seam"))]
    extra = extra or {}
    if extra.get("direction") == "reverse":
        words.append("Sew it from the other end, so the nap and the seam direction agree.")
    if extra.get("match"):
        words.append("Match the %s notch%s before you sew." %
                     (", ".join(extra["match"]), "es" if len(extra["match"]) != 1 else ""))
    if extra.get("role"):
        words.append("This seam belongs to the %s layer." % extra["role"])
    return " ".join(words)


def _edge_notches(pc, edge):
    """The notches on an edge of a piece: [(where along it, 0..1, the notch's number)]."""
    P = np.asarray(pc.seam, float)
    Q = np.roll(P, -1, axis=0)
    L = np.hypot(*(Q - P).T)
    on = np.array([e == edge for e in pc.edges])
    n = len(P)
    first = next((i for i in range(n) if on[i] and not on[i - 1]), 0)
    order = [(first + k) % n for k in range(n)]
    start, s = {}, 0.0
    for i in order:
        if on[i]:
            start[i] = s
            s += L[i]
    out = []
    for k, (p, _letter, _double) in enumerate(pc.notches):
        t = np.clip(((np.asarray(p, float) - P) * (Q - P)).sum(1) / np.maximum(L * L, 1e-12), 0, 1)
        far = np.hypot(*(P + (Q - P) * t[:, None] - p).T)
        i = int(np.argmin(np.where(on, far, far + 1e-6)))
        if on[i] and far[i] < 15.0 and s > 0:
            out.append((float((start[i] + t[i] * L[i]) / s), k))
    return sorted(out)


def next_letter(G):
    """The first letter no notch of the garment has yet, or None."""
    used = {str(q[1]) for pc in G.pieces for q in pc.notches if q[1]}
    return next((c for c in "ABCDEFGHJKLMNPQRSTUVWXYZ" if c not in used), None)


def _pair_notches(G, pa, ea, pb, eb):
    """Notches without letters on two edges that are sewn together get the same letters when they lie at the same places, so that the
    sheet, the step and the 3D view say which belongs to which. Returns the letters given."""
    na, nb = _edge_notches(pa, ea), _edge_notches(pb, eb)
    if pa is pb or not na or len(na) != len(nb) or any(pc.notches[k][1] for pc, q in ((pa, na), (pb, nb)) for _t, k in q):
        return []
    ways = [(max(abs(a[0] - (1 - b[0] if back else b[0])) for a, b in zip(na, nb[::-1] if back else nb)), nb[::-1] if back else nb) for back in (True, False)]
    off, order = min(ways, key=lambda w: w[0])
    if off > 0.03:
        return []
    given = []
    for (_t, i), (_u, j) in zip(na, order):
        letter = next_letter(G)
        if letter is None:
            break
        for pc, k in ((pa, i), (pb, j)):
            pc.notches[k] = (pc.notches[k][0], letter, pc.notches[k][2])
        given.append(letter)
    return given


def _tell_seam(G, st, pa, ea, pb, eb, s):
    """What a seam's own fields say to the 3D view, and what they name that is not there. Returns notes."""
    notes, role = [], (s or {}).get("role")
    if role in ("shell", "lining"):
        from assemble3d import layer_of
        if all(any(layer_of(c[0]) == role for c in pc.cuts) for pc in (pa, pb)):
            G.seam3d(pa, ea, pb, eb, mode="layer", layer=role, step=st["n"])
        else:
            notes.append("The seam %s to %s is in the %s layer, but %s is not cut in it." % (
                pa.ref, pb.ref, role, " and ".join(pc.ref for pc in (pa, pb) if not any(layer_of(c[0]) == role for c in pc.cuts))))
    for letter in (s or {}).get("match") or []:
        gone = [pc.ref + " " + e for pc, e in ((pa, ea), (pb, eb)) if letter not in [pc.notches[k][1] for _t, k in _edge_notches(pc, e)]]
        if gone:
            notes.append("Notch %s is to be matched, but there is none on %s." % (letter, " or ".join(gone)))
    return notes


def add_steps(G, ff, m, names=None):
    """The custom pieces' steps: their darts, their seams, their hems, and any the user wrote.
    Returns notes. The garment's own steps keep their order; these are appended."""
    notes = []
    names = names if names is not None else getattr(G, "freeform_names", {})
    customs = [pc for pc in G.pieces if getattr(pc, "custom", False)]
    auto = ff.get("auto_steps", True) is not False
    complete = ff.get("steps_complete", False) is True
    real = not isinstance(G, _CaptureSteps)      # (letters given here can be others next time: they do not go into saved words)
    if auto:
        darted = [pc for pc in customs if dart_lines(pc)]
        if darted:
            G.step("Darts", ["Sew the darts of %s, each from its mouth to its point; tie the thread tails." %
                             ", ".join(pc.ref for pc in darted),
                             "Press the darts toward the hem."],
                   sew=[[(pc, "dart mouth")] for pc in darted if "dart mouth" in pc.edges],
                   show=darted)
    if not complete:
        for s in ff.get("seams", []):
            a, b = s["a"], s["b"]
            pa, pb = _find(G, a["piece"], names), _find(G, b["piece"], names)
            if pa is None or pb is None:
                notes.append("A custom seam was left out: %s to %s is not in this design." %
                             (a["piece"], b["piece"]))
                continue
            if a["edge"] not in pa.edges or b["edge"] not in pb.edges:
                notes.append("A custom seam was left out: %s has no %r or %s has no %r." %
                             (pa.ref, a["edge"], pb.ref, b["edge"]))
                continue
            said = dict(s, match=list(s.get("match") or []) + (_pair_notches(G, pa, a["edge"], pb, b["edge"]) if real else []))
            body = s.get("body") or [_default_seam_body(pa, a["edge"], pb, b["edge"], m, said)]
            G.step(s.get("title") or "Seam", body, sew=[[(pa, a["edge"]), (pb, b["edge"])]], show=[pa, pb])
            if real:
                notes += _tell_seam(G, G.steps[-1], pa, a["edge"], pb, b["edge"], said)
    if auto:
        hemmed = [pc for pc in customs if "hem" in pc.edges]
        if hemmed:
            G.step("Hem", ["Turn up and stitch the hem of %s; the allowance is included in the cut line." %
                           ", ".join(pc.ref for pc in hemmed)], show=hemmed)
    for st in ff.get("steps", []):
        groups = []
        for grp in st.get("sew", []):
            mem = []
            for q in grp:
                pc = _find(G, q["piece"], names)
                if pc is not None and q["edge"] in pc.edges:
                    mem.append((pc, q["edge"]))
                else:
                    notes.append("A custom step names %s %s, which this design does not have." %
                                 (q["piece"], q["edge"]))
            if mem and len(mem) == len(grp):
                groups.append(mem)
        show = [pc for pc in (_find(G, n, names) for n in st.get("show", [])) if pc is not None]
        body = list(st.get("body") or [])
        pairs = [(*grp[0], *grp[1], dict(next((s for s in ff["seams"] if [s["a"], s["b"]] == named), {}))) for grp, named in zip(groups, st.get("sew", []))
                 if len(grp) == 2 and len(groups) == len(st.get("sew", []))]
        given = [c for pa, ea, pb, eb, _s in pairs for c in _pair_notches(G, pa, ea, pb, eb)] if real else []
        if not body and len(groups) == 1 and pairs:
            body = [_default_seam_body(*pairs[0][:4], m, pairs[0][4])]
        if given:
            body.append("Match the %s notch%s before you sew." % (", ".join(given), "es" if len(given) != 1 else ""))
        G.step(st.get("title") or "Sew", body, sew=groups, show=show)
        for pa, ea, pb, eb, seam in pairs if real else ():
            notes += _tell_seam(G, G.steps[-1], pa, ea, pb, eb, seam)
    return notes


class _CaptureSteps:
    """The steps add_steps would append, as plain data (for the step editor)."""
    def __init__(self, pieces):
        self.pieces, self.steps = list(pieces), []

    def step(self, title, body, sew=(), show=(), marks=()):
        body = [body] if isinstance(body, str) else [t for t in body if t]
        self.steps.append({"title": str(title), "body": list(body),
                           "sew": [[{"piece": pc.name, "edge": e} for pc, e in grp] for grp in sew],
                           "show": [pc.name for pc in show]})


def materialize_steps(G, ff, m, names=None):
    """Turn the generated custom steps into editable data in the design.

    From then on the steps are exactly the list in `freeform.steps`: the user's order,
    wording, deletions and additions, saved with the version. Returns the new freeform."""
    out = clean(ff)
    if out.get("steps_complete"):
        return out
    cap = _CaptureSteps(G.pieces)
    add_steps(cap, out, m, names)
    out["steps"] = cap.steps
    out["auto_steps"] = False
    out["steps_complete"] = True
    return out


def append_step(ff, title="Sew", body=(), sew=(), show=()):
    out = clean(ff)
    out["steps_complete"] = True
    out["auto_steps"] = False
    out["steps"].append({"title": str(title), "body": [str(x) for x in body if x],
                         "sew": [[{"piece": str(q["piece"]), "edge": str(q.get("edge") or "")}
                                  for q in grp] for grp in sew],
                         "show": [str(n) for n in show]})
    return out


def edit_step(ff, index, title=None, body=None):
    out = clean(ff)
    if 0 <= int(index) < len(out["steps"]):
        if title is not None:
            out["steps"][int(index)]["title"] = str(title)
        if body is not None:
            out["steps"][int(index)]["body"] = [str(x) for x in body if x]
    return out


def move_step(ff, index, delta):
    out = clean(ff)
    i, j = int(index), int(index) + int(delta)
    if 0 <= i < len(out["steps"]) and 0 <= j < len(out["steps"]):
        out["steps"][i], out["steps"][j] = out["steps"][j], out["steps"][i]
    return out


def remove_step(ff, index):
    out = clean(ff)
    if 0 <= int(index) < len(out["steps"]):
        st = out["steps"].pop(int(index))
        if out["steps_complete"]:
            for i, s in enumerate(out["seams"]):
                if st["sew"] == [[s["a"], s["b"]]]:
                    del out["seams"][i]
                    break
    return out


def apply(G, ff, m):
    """Operations and steps of the free-form part of a design, after the custom pieces are in G."""
    ff = clean(ff)
    notes = apply_ops(G, ff)
    notes += add_steps(G, ff, m)
    return notes


# ------------------------------------------------------------------ suggestions

def _edge_runs(pc, edge):
    return [np.asarray(r, float) for r in pc.edge_runs(edge)]


def suggest_seams(G, name, limit=8):
    """Likely partners for the edges of a custom piece, best first: the same length and a
    similar shape. The user still has to choose one."""
    pc = next((p for p in G.pieces if p.name == name or p.id == name), None)
    if pc is None:
        return []
    out = []
    for edge in pc.edge_names():
        runs = _edge_runs(pc, edge)
        if not runs:
            continue
        la = sum(float(np.hypot(*np.diff(r, axis=0).T).sum()) for r in runs)
        for other in G.pieces:
            if other is pc:
                continue
            for e2 in other.edge_names():
                lb = other.edge_len(e2)
                if lb <= 0:
                    continue
                ratio = min(la, lb) / max(la, lb)
                if ratio < 0.75:
                    continue
                out.append({"a": {"piece": pc.name, "edge": edge},
                            "b": {"piece": other.name, "edge": e2},
                            "delta": round(abs(la - lb), 1), "ratio": round(ratio, 3),
                            "why": "same length" if abs(la - lb) < 1.0 else "%.0f%% of the length" % (100 * ratio)})
    out.sort(key=lambda s: (-s["ratio"], s["delta"]))
    return out[:limit]


def validate(G, ff):
    """What is wrong with the custom part of this garment ([] when it can be sewn)."""
    bad = []
    for d in (ff or {}).get("pieces", []):
        bad += ["%s: %s" % (d.get("name", "piece"), p) for p in pattern_doc.validate_piece(d)]
    for s in (ff or {}).get("seams", []):
        for side in ("a", "b"):
            q = s[side]
            pc = next((p for p in G.pieces if p.name == q["piece"] or p.id == q["piece"]), None)
            if pc is None:
                bad.append("a seam names %s, which is not in the design" % q["piece"])
            elif q["edge"] not in pc.edges:
                bad.append("%s has no edge %r" % (pc.name, q["edge"]))
    return bad


# ------------------------------------------------------------------ selftest

def selftest():
    import design
    import wardrobe
    import export
    import tempfile
    import shutil

    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    def near_line(P, q):
        P = np.asarray(P, float)
        A, B = P, np.roll(P, -1, axis=0)
        ab = B - A
        t = np.clip(((np.asarray(q, float) - A) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0.0, 1.0)
        return float(np.hypot(*(A + ab * t[:, None] - q).T).min())

    raw, m = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "womens_sample.json"))

    # ---- moving a bust dart to the shoulder and back with undo
    M = __import__("designer").Model(raw, m, "blouse")
    pc = M.piece("FRONT")
    old = [q for q in pc.lines if q[1] == "dart"][0][0]
    M.move_dart("FRONT", 0, "shoulder")
    pc = M.piece("FRONT")
    new = [q for q in pc.lines if q[1] == "dart"][0][0]
    check(len(M.freeform["ops"]) == 1 and M.dirty,
          "a dart move is a saved, unsaved-design change")
    check(any(np.hypot(*(np.asarray(q) - np.asarray(old[1]))) > 50 for q in new),
          "the dart's point moved from the side to the shoulder")
    S = np.asarray(pc.seam, float)
    on_shoulder = all(near_line(S, q) < 1.5 for q in (new[0], new[2]))
    check(on_shoulder, "the new dart mouth lies on the shoulder seam")
    check(not M.notes or not any("seam check failed" in n.lower() for n in M.notes),
          "the garment's own seam checks still pass")
    M.step(True)
    back = [q for q in M.piece("FRONT").lines if q[1] == "dart"][0][0]
    check(np.allclose(back, old), "undo puts the dart back exactly")
    # the same operation on a second body
    raw_m, m_m = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "mens_sample.json"))
    M_m = __import__("designer").Model(raw_m, m_m, "blouse")
    M_m.move_dart("FRONT", 0, "shoulder")
    q_m = [q for q in M_m.piece("FRONT").lines if q[1] == "dart"][0][0]
    check(all(near_line(np.asarray(M_m.piece("FRONT").seam, float), q) < 1.5 for q in (q_m[0], q_m[2])),
          "the dart moves on a second body too")

    # ---- the operation is data in the version, and survives save/load
    ff_move = {"pieces": [], "seams": [], "steps": [], "auto_steps": True,
               "ops": [{"op": "move_dart", "piece": "FRONT", "dart": 0, "edge": "shoulder"}]}
    cfg = design.store({}, "blouse", {}, [], version="shoulder dart", freeform=ff_move)
    cfg = design.store(cfg, "blouse", {"collar": "none"}, [], version="shoulder dart")
    D = design.for_garment(cfg, "blouse")
    check(len(D["freeform"]["ops"]) == 1 and D["freeform"]["ops"][0]["edge"] == "shoulder",
          "a version keeps its free-form operations when options are saved later")
    cfg = design.store(cfg, "blouse", {"collar": "none"}, [], version="shoulder dart",
                       freeform=empty())
    check(not design.for_garment(cfg, "blouse")["freeform"]["ops"],
          "saving an empty free-form part clears it")

    # ---- a custom piece, made from a polygon, with a seam and a step
    skirt = wardrobe.build_garment("skirt", raw, m)
    pc0 = next(p for p in skirt.pieces if p.name == "FRONT AND BACK")
    x0, x1 = pc0.bbox[0], pc0.bbox[1]
    y0 = pc0.bbox[2]
    w = min(120.0, x1 - x0)
    patch = new_piece("TEST PATCH", [[x0, y0], [x0 + w, y0], [x0 + w, y0 + 100], [x0, y0 + 100]],
                      sa=8.0, edges=["top", "right", "bottom", "left"], place="front")
    ff = add_piece(empty(), patch)
    ff = add_seam(ff, "TEST PATCH", "top", "FRONT AND BACK", "waist", title="Patch on")
    cfg2 = {"design": {"skirt": {"options": {}, "freeform": ff}}}
    G = wardrobe.build_garment("skirt", cfg2, m)
    p = next((p for p in G.pieces if p.name == "TEST PATCH"), None)
    check(p is not None and p.id.startswith("X") and p.custom and p.cut_text().startswith("CUT 1"),
          "a custom piece is a real piece of the garment, with its own cut instruction")
    check(any(st["title"] == "Patch on" for st in G.steps),
          "its seam is a sewing step")
    check(not any("could not" in n for n in G.design_notes), "the custom piece builds cleanly")
    tmp = tempfile.mkdtemp(prefix="spm-freeform-")
    try:
        svg = os.path.join(tmp, "skirt.svg")
        export.write_svg(G, svg)
        text = open(svg, encoding="utf-8").read()
        check("TEST PATCH" in text and "custom" not in text.lower(), "the custom piece is in the SVG export")
        import g3d
        d = g3d.data(G)
        check(any(q["name"] == "TEST PATCH" for q in d["pieces"]), "and in the open 3D file")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    # ---- a piece that came in through pattern_doc is editable like any other custom piece
    imported = pattern_doc.piece_to_doc(pc0)
    imported.update(id="I1", name="IMPORTED PANEL", custom=True)
    ff_i = add_piece(empty(), imported)
    G_i = wardrobe.build_garment("custom", {"design": {"custom": {"options": {}, "freeform": ff_i}}}, m)
    ip = next((p for p in G_i.pieces if p.name == "IMPORTED PANEL"), None)
    check(ip is not None and ip.custom and len(ip.seam) == len(pc0.seam),
          "a piece from the common document is a custom piece in a design")

    # ---- a blank board: a whole small garment, no builder pieces
    front = new_piece("FRONT", [[0, 0], [400, 0], [400, 500], [0, 500]],
                      edges=["waist", "right", "hem", "left"], place="front")
    back = new_piece("BACK", [[0, 0], [400, 0], [400, 500], [0, 500]],
                     edges=["waist", "right", "hem", "left"], place="back")
    band = new_piece("WAISTBAND", [[0, 0], [400, 0], [400, 60], [0, 60]],
                     edges=["waist front", "right", "waist back", "left"], place="waistband")
    ff2 = empty()
    for p in (front, back, band):
        ff2 = add_piece(ff2, p)
    for a, ea, b, eb, title in (("FRONT", "left", "BACK", "left", "Left side"),
                                ("FRONT", "right", "BACK", "right", "Right side"),
                                ("FRONT", "waist", "WAISTBAND", "waist front", "Front waist"),
                                ("BACK", "waist", "WAISTBAND", "waist back", "Back waist")):
        ff2 = add_seam(ff2, a, ea, b, eb, title=title)
    cfg3 = {"design": {"custom": {"options": {}, "freeform": ff2}}}
    G2 = wardrobe.build_garment("custom", cfg3, m)
    check([p.name for p in G2.pieces] == ["FRONT", "BACK", "WAISTBAND"],
          "a blank board holds the pieces that were drawn")
    check(len(G2.steps) >= 4 and all(pc.cutline for pc in G2.pieces),
          "with steps, allowances and cut lines")
    import assemble3d
    probs = assemble3d.seam_graph_problems(G2)
    check(not probs, "the custom garment's seam graph is sound: %s" % probs[:2])
    layouts = wardrobe.garment_layouts(G2)
    check(len(layouts) == 1 and len(layouts[0]["placed"]) == 3,
          "the blank board's pieces have a cutting layout")
    import paper
    tmp2 = tempfile.mkdtemp(prefix="spm-freeform-pdf-")
    try:
        pdf = os.path.join(tmp2, "custom.pdf")
        paper.make_pdf(G2, pdf)
        check(os.path.getsize(pdf) > 10000, "and a tiled PDF")
        wardrobe.write_garment(G2, tmp2)
        book = open(os.path.join(tmp2, "custom.html"), encoding="utf-8").read()
        check("Drawn on the blank board" in book and "FRONT" in book and "STEP" in book.upper(),
              "and a booklet with the drawn pieces and their steps")
    finally:
        shutil.rmtree(tmp2, ignore_errors=True)
    check(not any("not in this design" in n for n in G2.design_notes),
          "no custom seam was lost: %s" % G2.design_notes[:2])
    import copy as _copy
    M2 = __import__("designer").Model(_copy.deepcopy(raw), m, "blouse")
    nm = M2.add_freeform_polygon([[0, 0], [120, 0], [120, 140], [0, 140]], name="TEST PATCH")
    M2.commit()
    M3 = __import__("designer").Model(_copy.deepcopy(M2.raw), m, "blouse")
    check(nm == "TEST PATCH" and M3.piece("TEST PATCH") is not None and M3.piece("TEST PATCH").custom,
          "a drawn custom piece is saved with the design and comes back")
    check(M3.piece("TEST PATCH").cut_text().startswith("CUT 1"),
          "with its own cut instruction")
    before = len(M3.freeform["pieces"])
    bad_name = M3.add_freeform_polygon([[0, 0], [100, 100], [0, 100], [100, 0]], name="BOW TIE")
    check(bad_name is None and len(M3.freeform["pieces"]) == before,
          "a crossing outline is refused before it can be cut")
    ff3 = add_piece(empty(), new_piece("FOLD TEST", [[0, 0], [400, 0], [400, 500], [0, 500]],
                                       edges=["waist", "right", "hem", "left"]))
    fold_doc, idx = fold_edge(ff3["pieces"][0], "left")
    ff3 = set_piece(ff3, "FOLD TEST", fold=[fold_doc], sa=[0.0 if i in idx else 10.0 for i in range(4)],
                    cuts=[("self", 1, "fold")])
    fp = pattern_doc.piece_from_doc(ff3["pieces"][0])
    check(fold_doc["a"] == [0.0, 500.0] and fold_doc["b"] == [0.0, 0.0] and
          fp.sa[3] == 0.0 and fp.fold and fp.cuts == [("self", 1, "fold")],
          "a custom piece can be cut on the fold, with no allowance there")

    # ---- a custom piece is editable with the same outline edits
    cfg4 = {"design": {"custom": {"options": {}, "freeform": ff2,
                                  "edits": [{"piece": "FRONT", "at": [200.0, 0.0], "d": [0.0, -20.0], "r": 80.0}]}}}
    G3 = wardrobe.build_garment("custom", cfg4, m)
    f3 = next(p for p in G3.pieces if p.name == "FRONT")
    check(abs(f3.seam[0][1] - 0.0) < 1e-6 and min(q[1] for q in f3.seam) < -1,
          "a pulled edge of a custom piece is kept")

    print("freeform selftest:", "PASS" if ok else "FAIL")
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
