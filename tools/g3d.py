#!/usr/bin/env python3
"""
g3d.py - the sewn garment as an open file, garment3d.json (IMPROVEMENTS_3D.md, 3D-4): every piece of fabric as it is cut, which stretch of which edge is
sewn to which, where each piece goes on the body, the body's measurements and the cloth. For another program, or a script, that wants to sew it.

docs/garment3d_format.md describes it; that text is all a reader needs. The selftest takes the short reader out of that document and compares what it finds
with the seam graph, for every garment.

    python tools\\export.py --only shirt --format g3d
    python tools\\g3d.py FILE                         (what is in one)
    python tools\\g3d.py --selftest
"""
import argparse
import hashlib
import json
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import assemble3d
import fit

FORMAT, VERSION = "garment3d", 1
DOC = os.path.join(PROJECT, "docs", "garment3d_format.md")
xy = lambda p: [round(float(p[0]), 4), round(float(p[1]), 4)]


def sides(g, places):
    """{instance: "left", "right" or "middle"} of the wearer, for what goes on the body. Drafts of the body's pieces are the wearer's left, trouser legs their right; a
    sleeve, a cuff, a band or a collar is where the pieces are that it is sewn to. places: {piece name: place}."""
    on = [i for i in g.instances if i.layer == "shell" and places.get(i.piece.name)]
    out = {}
    for i in on:
        what = places[i.piece.name]
        if i.whole:
            out[i] = "middle"
        elif what in ("front", "back", "side") or what.startswith("leg"):
            out[i] = "left" if bool(i.mirrored) == what.startswith("leg") else "right"
    beside = {i: [] for i in on}                              # what a piece is sewn to, and on which half of that
    for s in g.seams:
        for k, q in enumerate(s.sides):
            a, b = s.sides[1 - k].run.inst, q.run.inst
            if a in beside and b in beside and a is not b:
                xs = [q.at(p[k])[0] - b.piece.fold[0][0][0] for p in s.points] if b.whole else [0.0]
                beside[a].append((b, "left" if min(xs) > -1.0 and max(xs) > 1.0 else "right" if max(xs) < 1.0 and min(xs) < -1.0 else None))
    more = True
    while more:                                               # (a cuff after its sleeve)
        new = {}
        for i in on:
            near = {half or out[j] for j, half in beside[i] if j in out}
            if i not in out and near:
                near.discard("middle")
                new[i] = near.pop() if len(near) == 1 else "middle"
        out.update(new)
        more = bool(new)
    return out


def data(G, g=None):
    """The file's contents for a garment as it is drafted now (g: its seam graph, when there is one already)."""
    import cloth
    import drape
    from version import APP_VERSION
    g = g or assemble3d.seam_graph(G)
    rec = drape.RECIPES.get(G.key) or dict(fabric="woven", pieces={})
    if getattr(G, "freeform_places", None):
        rec = dict(rec)
        rec["pieces"] = dict(rec["pieces"])
        for name, place in G.freeform_places.items():
            rec["pieces"].setdefault(name, place)
    where, pieces = sides(g, rec["pieces"]), []
    for i in g.instances:
        n = len(i.outline)
        runs = []
        for r in assemble3d.runs_of(i):
            d = dict(edge=r.name, kind=r.kind, start=int(r.segs[0]) if r.segs else 0, segments=len(r.segs), role=r.role, length=round(r.length, 4))
            if r.kind == "fold":
                d.update(end=n // 2)
            d["notches"] = [dict(at=round(float(a), 4), letter=l, double=bool(two)) for a, l, two in r.notches]
            runs.append(d)
        pieces.append(dict(
            id=i.id, piece=i.piece.id, name=i.piece.name, fabric=i.fabric, layer=i.layer, copy=i.copy, mirrored=bool(i.mirrored), whole=bool(i.whole),
            grain=None if i.grain is None else [round(float(v), 6) for v in i.grain], place=rec["pieces"].get(i.piece.name) if i.layer == "shell" else None,
            side=where.get(i),
            outline=[xy(p) for p in i.outline], runs=runs))
    side = lambda s: dict(piece=s.run.inst.id, run=s.run.idx, start=round(s.a, 4), end=round(s.b, 4))
    seams = [dict(step=s.step, how="stretched" if s.mode == "ratio" or s.stretch else "even", sides=[side(q) for q in s.sides],
                  match=[[round(float(a), 4), round(float(b), 4)] for a, b in s.points]) for s in g.seams]
    own = getattr(G, "cloth", None) or {}
    usual = {k: v for k, v in drape.FABRICS[rec["fabric"]].items() if k in ("weight", "along", "across")}
    fabric = dict(name=getattr(G, "cloth_name", None), kind=rec["fabric"], weight=own.get("weight", usual["weight"]), along=own.get("along", usual["along"]),
                  across=own.get("across", usual["across"]), overhang=own.get("reach"), tested=sorted("overhang" if k == "reach" else k for k in own))
    out = dict(format=FORMAT, version=VERSION, units="mm", program="Sewing Pattern Maker %s" % APP_VERSION,
               garment=dict(key=G.key, title=G.title, shrink=list(G.notes.get("shrink") or (0.0, 0.0))),
               body={k: round(float(v), 1) for k, v in sorted((getattr(G, "body", None) or {}).items()) if k in fit.REQUIRED or k in fit.OPTIONAL},
               fabric=fabric, pieces=pieces, seams=seams)
    out["build"] = build(out)
    return out


def build(d):
    """The number of what is drafted: two files with the same one sew the same garment on the same body, whatever program version wrote them."""
    what = {k: d.get(k) for k in ("garment", "body", "fabric", "pieces", "seams")}
    return hashlib.sha256(json.dumps(what, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")).hexdigest()


def write(G, path):
    d = data(G)
    head = {k: v for k, v in d.items() if k not in ("pieces", "seams")}      # (one piece and one seam a line: a person can look into it)
    lines = lambda q: ",\n".join("  " + json.dumps(e, ensure_ascii=True) for e in q)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("{%s,\n\"pieces\": [\n%s\n],\n\"seams\": [\n%s\n]}\n" % (json.dumps(head, ensure_ascii=True)[1:-1], lines(d["pieces"]), lines(d["seams"])))
    return path


def read(path):
    """The file's contents; ValueError when it is not one of these, is newer than this program knows, or was changed after it was written."""
    with open(path, encoding="utf-8") as f:
        try:
            d = json.load(f)
        except ValueError:
            raise ValueError("%s is not a garment3d file." % os.path.basename(path))
    if not isinstance(d, dict) or d.get("format") != FORMAT:
        raise ValueError("%s is not a garment3d file." % os.path.basename(path))
    if d.get("version") != VERSION:
        raise ValueError("%s is version %s of the format; this program reads version %d." % (os.path.basename(path), d.get("version"), VERSION))
    if d.get("build") != build(d):
        raise ValueError("%s was changed after it was written." % os.path.basename(path))
    return d


# ------------------------------------------------------------------ selftest

def reader():
    """The reader printed in the format's document, as a function: load(path) -> [(step, [(piece, edge, points), (piece, edge, points)])]."""
    with open(DOC, encoding="utf-8") as f:
        code = re.search(r"```python\n(.*?)```", f.read(), re.S).group(1)
    room = {"__name__": "from_the_document"}
    exec(compile(code, DOC, "exec"), room)                    # noqa: S102 - our own document
    return room["load"], code


def _check(job):
    """What is wrong with one garment's file, read by the document's reader: [words], (pieces, seams, bytes)."""
    import tempfile
    import wardrobe as W
    key, who = job
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", who))
    G = W.build_garment(key, raw, m)
    g, wrong = assemble3d.seam_graph(G), []
    with tempfile.TemporaryDirectory() as d:
        p = write(G, os.path.join(d, "x.json"))
        size, back, seams = os.path.getsize(p), read(p), reader()[0](p)
    if back != json.loads(json.dumps(data(G))):
        wrong.append("read back it is not what was written")
    if len({q["id"] for q in back["pieces"]}) != len(g.instances) or len(seams) != len(g.seams):
        wrong.append("%d pieces, %d seams; %d and %d drafted" % (len(back["pieces"]), len(seams), len(g.instances), len(g.seams)))
    roles = [(r.inst.id, r.name, r.role, r.kind) for r in g.runs]
    if roles != [(q["id"], r["edge"], r["role"], r["kind"]) for q in back["pieces"] for r in q["runs"]]:
        wrong.append("other edges, or other roles")
    far = 0.0
    for s, (step, sides) in zip(g.seams, seams):
        for k, (piece, edge, points) in enumerate(sides):
            sd = s.sides[k]
            if (piece, edge, step, len(points)) != (sd.run.inst.id, sd.run.name, s.step, len(s.points)):
                wrong.append("another seam at step %s" % s.step)
                continue
            far = max(far, float(np.abs(np.array(points) - np.array([sd.at(q[k]) for q in s.points])).max()))
    if far > 0.02:
        wrong.append("a match point is %.2f mm off" % far)
    if any(k.startswith("_") for k in back["body"]) or not back["body"]:
        wrong.append("the body's measurements: %s" % list(back["body"]))
    return key, wrong, (len(back["pieces"]), len(seams), size, far)


def _sides(key):
    """Pieces the file puts on another side of the body than the drape does."""
    import body3d
    import drape
    import wardrobe as W
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "mens_sample.json"))
    G = W.build_garment(key, raw, m)
    D, said = drape.Drape(G, body3d.Form(m)), {p["id"]: p for p in data(G)["pieces"]}
    wrong, n = [], 0
    for k, p in enumerate(D.panels):
        x, q = float(np.median(D.start[D.off[k]:D.off[k + 1], 0])), said[p.inst.id]
        n += 1
        flap = q["place"] == "flap" and abs(x) < 50           # (sewn on one front, it reaches over the middle)
        if q["side"] != ("left" if x > 15 else "right" if x < -15 else "middle") and not flap or q["place"] is None:
            wrong.append("%s %s %s: %s, x %.0f" % (key, p.inst.id, q["name"], q["side"], x))
    return wrong, n


def selftest():
    import copy
    import tempfile
    from concurrent.futures import ProcessPoolExecutor
    import wardrobe as W
    from garments import BUILDERS
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    import live
    with live.one_thread(), ProcessPoolExecutor(min(8, os.cpu_count() or 1)) as ex:
        got = list(ex.map(_check, [(g, "mens_sample.json") for g in BUILDERS] + [("dress", "womens_sample.json"), ("blouse", "womens_sample.json")]))
        put = list(ex.map(_sides, BUILDERS))
    lines = reader()[1].count("\n")
    check(not any(w for _, w, _ in got), "every garment written and read back; the reader in docs/garment3d_format.md (%d lines) finds the same seams: %d pieces, %d seams, "
          "match points within %.3f mm, at most %d KB %s" % (lines, sum(n[0] for _, _, n in got), sum(n[1] for _, _, n in got), max(n[3] for _, _, n in got),
                                                             max(n[2] for _, _, n in got) // 1024, "; ".join("%s: %s" % (k, ", ".join(w)) for k, w, _ in got if w)))
    wrong = [w for q, _ in put for w in q]
    check(not wrong and sum(n for _, n in put) > 100, "left, right and middle are the wearer's, as the drape puts the pieces on (%d of every garment) %s" % (sum(n for _, n in put), "; ".join(wrong)))
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "mens_sample.json"))
    raw = dict(raw, _name="Someone", _note="a note")
    G = W.build_garment("tee", raw, m, name="Someone Private")
    d = data(G)
    check("Someone" not in json.dumps(d) and "note" not in json.dumps(d["body"]), "the file has measurements and no name")
    other = data(W.build_garment("tee", dict(raw, cloth={"tee": dict(name="jersey", weight="1.8", overhang="35")}), m))
    check(other["fabric"]["name"] == "jersey" and other["fabric"]["weight"] == 180.0 and other["fabric"]["tested"] == ["overhang", "weight"] and d["fabric"]["tested"] == []
          and other["build"] != d["build"] == data(W.build_garment("tee", raw, m))["build"], "its fabric is the one that was tested; another fabric is another build, the same draft the same one")
    S = W.build_garment("tee", raw, m)
    W.add_shrinkage(S, 4.0, 1.0)
    check(data(S)["garment"]["shrink"] == [4.0, 1.0], "pieces cut larger for shrinkage say so")
    said = []
    with tempfile.TemporaryDirectory() as t:
        p = write(G, os.path.join(t, "tee.json"))
        text = open(p, encoding="ascii").read()
        bent = copy.deepcopy(d)
        bent["pieces"][0]["outline"][0][0] += 5.0
        for n, s in enumerate(("not json", "[1]", json.dumps(dict(d, version=9)), json.dumps(bent), text)):
            q = os.path.join(t, "%d.json" % n)
            open(q, "w", encoding="ascii").write(s)
            try:
                read(q)
                said.append("")
            except ValueError as ex:
                said.append(str(ex))
    check([bool(s) for s in said] == [True] * 4 + [False] and "version 9" in said[2] and "changed" in said[3], "another file, a newer version and a changed one are refused with words")
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if not a.file:
        ap.error("which file?")
    try:
        d = read(a.file)
    except (OSError, ValueError) as ex:
        print(ex)
        return 2
    name = {p["id"]: p for p in d["pieces"]}
    print("%s, build %s, written by %s" % (d["garment"]["title"], d["build"][:12], d["program"]))
    for p in d["pieces"]:
        print("  %-10s %-24s %-12s %s" % (p["id"], p["name"], p["fabric"], " ".join(w for w in (p["place"], p["side"]) if w)))
    for s in d["seams"]:
        print("  step %-4s %s" % (s["step"], " to ".join("%s %s (%.0f mm)" % (
            q["piece"], name[q["piece"]]["runs"][q["run"]]["edge"], abs(q["end"] - q["start"])) for q in s["sides"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
