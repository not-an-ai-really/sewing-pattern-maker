#!/usr/bin/env python3
"""
stress.py - random design work on every garment, to find what nobody thought of testing.

    python tools\\stress.py work  [SEED]     options, seams, parts, undo, save in the design window's model
    python tools\\stress.py drape [SEED]     random designs put on the body, some of them sewn and hung
    python tools\\stress.py print [SEED]     random designs to pieces, booklet, PDF and export files (in a temporary folder)
    python tools\\stress.py seams [SEED]     ordinary pulls at one or two seams: how many leave a seam that does not fit
    python tools\\stress.py edges [SEED]     the same with whole edges and corners
    python tools\\stress.py --selftest       a short round of the first two and the last (in the test suite)

The same seed does the same work. Every line it prints as a fault names the garment and the last moves. A long round
takes about two minutes. (2026-12-26: 1800 moves, 550 drapes and 46 prints found six faults, all corrected.)
"""
import argparse
import copy
import json
import os
import random
import shutil
import sys
import tempfile
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MODELS = next((d for d in (os.path.join(HERE, "models"), os.path.join(HERE, "..", "models")) if os.path.isdir(d)), HERE)
WOMEN = ("blouse", "dress", "womens_shirt", "womens_pants", "skirt", "muslin_bodice")


def _person(g):
    import wardrobe as W
    return W.load_measurements(os.path.join(MODELS, ("womens" if g in WOMEN else "mens") + "_sample.json"))


def _where(ex):
    f = traceback.extract_tb(ex.__traceback__)[-1]
    return "%s: %s (%s:%d)" % (type(ex).__name__, str(ex)[:200], os.path.basename(f.filename), f.lineno)


def _failing(G):
    return [c[0] for c in G.checks if not ((c[1] >= c[2]) if c[3] is None else abs(c[1] - c[2]) <= c[3])]


def _option(M, R):
    import design
    spec = design.OPTIONS.get(M.key)
    if not spec:
        return None
    k, _, kind, _, extra = R.choice(spec)
    v = R.random() < 0.5 if kind == "bool" else R.randint(*extra) if kind == "int" else R.choice(extra)[0]
    M.set_option(k, v)
    return "%s=%s" % (k, v)


def _seam(M, R, far):
    import parts
    pc = R.choice([p for p in M.G.pieces if p.name in parts.HOSTS] or M.G.pieces)
    j = R.randrange(len(pc.seam0))
    k = M.add_point(pc, j, 0.5, R.choice([40, 120, 250]), move=R.choice(["line", "fit"]))
    M.start_drag(k)
    at = M.handle_pos(k)
    d = [R.uniform(-far, far), R.uniform(-far, far)]
    if at is not None:
        M.drag_to(k, *(at + d))
    return "%s.%s %+.0f, %+.0f" % (pc.name, pc.edges[j], *d)


def _whole(M, R, far, pc=None):
    """A whole edge or a corner pulled, as the window does it."""
    import numpy as np
    import edges
    import parts
    pc = pc or R.choice([p for p in M.G.pieces if p.name in parts.HOSTS] if R.random() < 0.8 else M.G.pieces)
    rim = M.rim(pc.name)
    if not rim.spans:
        return None
    S = np.asarray(pc.seam, float)
    if R.random() < 0.3:
        p, corner = S[R.choice(rim.corners)], 5.0
    else:
        q = S[rim.spans[R.randrange(len(rim.spans))]]
        p, corner = edges.along(q, edges.arcs(q), edges.arcs(q)[-1] * R.uniform(0.2, 0.8))[0], 0.0
    hit = M.edge_under(pc.name, p[0], p[1], 6.0, corner)
    if hit is None or hit["kind"] == "fold":
        return None
    k = M.grab_edge(hit, R.choice(["line", "fit"]))
    at = M.handle_pos(k)
    if at is None:
        return None
    M.start_drag(k, *at)
    d = [R.uniform(-far, far), R.uniform(-far, far)]
    for s in (0.4, 0.8, 1.0):
        M.drag_to(k, *(at + np.array(d) * s))
    why = M.stay_in_shape(k)
    M.make_room(pc.name)
    return "%s %s of %s %+.0f, %+.0f %s%s" % (hit["kind"], "+".join(sorted(hit["names"])), pc.name, *d, M.edits[k]["move"], " (%s)" % why if why else "")


def _typed(M, R):
    """A finished measurement typed in."""
    can = [(l_, v) for l_, v, c in M.finished() if c]
    if not can:
        return None
    l_, v = R.choice(can)
    to = v * R.uniform(0.8, 1.35)
    M.set_finished(l_, to)
    return "%s %.0f typed %.0f" % (l_, v, to)


def _spot(M, R):
    import numpy as np
    import parts
    pc = R.choice([p for p in M.G.pieces if parts.host_of(M.G, p.name)])
    S = np.asarray(pc.seam, float)
    return pc.name, S.min(0) + np.ptp(S, axis=0) * [R.random(), R.random()]


def _part(M, R):
    import parts
    kind = R.choice(["patch", "welt", "zip", "button", "snap", "hole"])
    kw = dict(flap=R.random() < 0.5, button=R.random() < 0.5) if kind == "patch" else {}
    if kind in parts.TURNS and R.random() < 0.4:
        kw["rot"] = float(R.choice([90, 45, -20, R.randint(-180, 180)]))
    name, at = _spot(M, R)
    M.add_part(M.new_part(kind, side=R.choice(parts.SIDES), **kw), name, at)
    return "%s on %s" % (kind, name)


def _mark(M, R):
    """A pocket, a button or a row of them - the garment's own or one that was put on - pulled by a corner or by its knob, turned
    or sized by a number, moved, or put back."""
    import numpy as np
    import design
    marks = [(p, g["name"]) for p in M.G.pieces for g in M.marks_of(p) if (p.name, g["name"]) in M.G.own or "part" in g]
    if not marks:
        return None
    p, name = R.choice(marks)
    k = next((k for k, e in enumerate(M.edits) if design.is_part(e) and (e["piece"], e["mark"]) == (p.name, name)), None)
    k = M.mark_edit(p, name) if k is None else k
    op = R.choice(["grip", "grip", "grip", "turn", "size", "move", "back"])
    what = "%s of %s on %s" % (op, name, p.name)
    if op == "grip":
        grips = M.grips(k, 1.5)
        if not grips:
            return None
        g = R.choice(grips)
        M.take_grip(k, g, g["at"])
        d, free, even, n = np.array([R.uniform(-120, 120), R.uniform(-120, 120)]), R.random() < 0.3, R.random() < 0.3, len(M.undo)
        for s in (0.4, 1.0):
            M.pull_grip(k, g["at"] + d * s, free=free, even=even, undoable=len(M.undo) == n)
        what += " %s %+.0f, %+.0f" % (g["do"], *d)
    elif op == "turn":
        M.set_part(k, rot=R.uniform(-180, 180))
    elif op == "size":
        M.set_part(k, **{q: R.uniform(5, 300) for q in R.choice([("w",), ("h",), ("w", "h")])})
    elif op == "move" and not design.is_part(M.edits[k]):
        M.set_d(k, *(M.moved(k) + [R.uniform(-60, 60), R.uniform(-60, 60)]))
    elif op == "back":
        M.remove(k)
    return what


def _move(M, R):
    """One random thing a person can do in the design window; what it was, or None."""
    import numpy as np
    import design
    op = R.choice(["option", "seam", "whole", "whole", "whole", "typed", "part", "part", "carry", "size", "off", "undo", "redo", "drop", "row", "mark", "mark", "mark", "mark"])
    if op == "mark":
        return _mark(M, R)
    if op == "option":
        return _option(M, R)
    if op == "seam":
        return _seam(M, R, 25)
    if op == "whole":
        return _whole(M, R, R.choice([15, 40, 200]))
    if op == "typed":
        return _typed(M, R)
    if op == "part":
        return _part(M, R)
    if op in ("carry", "size", "off"):
        ks = [k for k, e in enumerate(M.edits) if design.is_part(e)]
        if not ks:
            return None
        k = R.choice(ks)
        what = "%s %s" % (op, M.edits[k]["mark"])
        if op == "carry":
            M.carry(k, *_spot(M, R), side=R.choice([None, "left", "right"]))
        elif op == "size":
            M.set_part(k, w=R.uniform(40, 320), **({"h": R.uniform(40, 320)} if "h" in M.edits[k] else {}))
        else:
            M.push()
            M.take_off(k)
        return what
    if op in ("undo", "redo"):
        M.step(op == "undo")
        return op
    if op == "drop":
        pc = M.piece("FRONT") or M.piece("TOP FRONT")
        if pc is None or not (pc.edge_runs("cf") or pc.buttons):
            return None
        at = np.mean(pc.edge_runs("cf")[0], axis=0) if pc.edge_runs("cf") else np.asarray(pc.buttons[0][0], float)
        way = M.closing(R.choice(["button", "zip"]), pc.name, at)
        if way and way[1]:
            M.set_option(way[1], way[2])
        return "at the front: %s" % (way or ("-",))[0]
    marks = [(p, g["name"]) for p in M.G.pieces for g in M.marks_of(p) if "part" not in g and not g.get("seam")]
    if not marks:
        return None
    p, name = R.choice(marks)
    k = M.mark_edit(p, name)
    M.push()                                               # (the window does, when a drag ends off the garment)
    M.take_off(k)
    return "%s off %s" % (name, p.name)


def work(job):
    """Moves in the model: no error, no failed check without a word about it, saved and opened again the same, and
    everything undone the garment it began as."""
    import assemble3d
    import designer
    import parts
    g, seed, moves, limit = job
    R, (raw, m) = random.Random("work %s %s" % (g, seed)), _person(g)
    M = designer.Model(copy.deepcopy(raw), m, g)
    first, log, bad, t0 = parts._look(M.G), [], [], time.time()
    for i in range(moves):
        if time.time() - t0 > limit:
            break
        try:
            what = _move(M, R)
            log += [what] if what else []
            for pc in M.G.pieces:
                if len(pc.fold) == 1:
                    assemble3d.unfold(pc)                  # (an error when its outline left the fold)
            if i % 6 == 5 and _failing(M.G) and not M.notes:
                bad.append("%s: %s fails and nothing is said, after %s" % (g, _failing(M.G)[:2], " > ".join(log[-3:])))
            if i % 15 == 14:
                M.commit()
                if parts._look(designer.Model(json.loads(json.dumps(M.raw, default=str)), m, g).G) != parts._look(M.G):
                    bad.append("%s: saved and opened again it is another garment, after %s" % (g, " > ".join(log[-3:])))
        except Exception as ex:                            # noqa: BLE001 - what is looked for
            bad.append("%s: %s after %s" % (g, _where(ex), " > ".join(log[-4:])))
            return len(log), bad
    n = 0
    while M.step(True):
        n += 1
    if n < 100 and parts._look(M.G) != first:
        bad.append("%s: %d steps undone it is not the garment it began as" % (g, n))
    return len(log), bad


def drapes(job):
    """Random designs on the body: every one is meshed and placed, every third is sewn and hung."""
    import body3d
    import designer
    import drape
    g, seed, designs, limit = job
    R, (raw, m) = random.Random("drape %s %s" % (g, seed)), _person(g)
    form, M, D, n, bad, t0 = body3d.Form(m), designer.Model(copy.deepcopy(raw), m, g), None, 0, [], time.time()
    while n < designs and time.time() - t0 < limit:
        log = [_option(M, R) for _ in range(R.randint(0, 2))] + [R.choice([_seam, _whole])(M, R, 22) for _ in range(R.randint(1, 3))]
        n += 1
        try:
            new = drape.Drape(M.G, form)
            if D is not None:
                try:
                    D.twin().reshape(M.G).settle(0.03)
                except drape.DrapeError:                   # other pieces: sewn anew
                    pass
            if n % 3 == 1:
                D = new.run(sew_time=0.5, hang_time=0.4)
                p = [q for q in D.problems() if "settled" not in q and "measured as" not in q]
                bad += ["%s: %s after %s" % (g, "; ".join(p), log)] if p else []
        except Exception as ex:                            # noqa: BLE001 - what is looked for
            bad.append("%s: %s after %s" % (g, _where(ex), log))
        if R.random() < 0.4:
            M.reset_outlines()
    return n, bad


def prints(job):
    """One random design through the whole output: files, or a refusal the window has a note for."""
    import matplotlib
    matplotlib.use("Agg")
    import designer
    import pipeline
    g, seed, _, _ = job
    R, (raw, m) = random.Random("print %s %s" % (g, seed)), _person(g)
    M = designer.Model(copy.deepcopy(raw), m, g)
    log = [_option(M, R) for _ in range(3)] + [_part(M, R) for _ in range(6)] + [_seam(M, R, 12)]
    M.commit()
    to = tempfile.mkdtemp(prefix="spm_stress_")
    try:
        pipeline.build_outputs(g, M.raw, m, to, export_formats=("svg", "dxf", "cut", "aama", "g3d") if R.random() < 0.6 else (), shrink=R.choice([None, "4x1"]),
                               paper_kind=R.choice(["letter", "a4"]), log=lambda *a: None)
        files = sum(len(f) for _, _, f in os.walk(to))
        if files < 9 and not (_failing(M.G) and M.notes):
            return 1, ["%s: only %d files after %s; notes %s" % (g, files, log, M.notes[:2])]
    except Exception as ex:                                # noqa: BLE001 - what is looked for
        return 1, ["%s: %s after %s" % (g, _where(ex), log)]
    finally:
        shutil.rmtree(to, ignore_errors=True)
    return 1, []


def seams(job):
    """One or two ordinary pulls at a seam (up to 15 mm, a reach of 120 or more) on the plain garment: whose seams
    do not fit any more, or whose outline folds over itself. Each has its note; there should be few of them."""
    import numpy as np
    import designer
    import parts
    g, seed, designs, limit = job
    R, (raw, m) = random.Random("seams %s %s" % (g, seed)), _person(g)
    M, n, bad, t0 = designer.Model(copy.deepcopy(raw), m, g), 0, [], time.time()
    plain = [(p.name, [np.asarray(q, float) for q in p.seam]) for p in M.G.pieces if p.name in parts.HOSTS]
    while n < designs and time.time() - t0 < limit:
        M.edits = []
        for _ in range(R.randint(1, 2)):
            name, S = R.choice(plain)
            M.edits.append({"piece": name, "at": S[R.randrange(len(S))].tolist(), "d": [R.uniform(-15, 15), R.uniform(-15, 15)],
                            "r": R.choice([120.0, 180.0, 250.0]), "move": R.choice(["fit", "line"])})
        M.build()
        n += 1
        said = [x for x in M.notes if "longer against" in x or "too long" in x or "too short" in x or "folds over" in x]
        if said:
            bad.append("%s: %s after %s" % (g, said[0][:110], ["%s %s %s" % (e["piece"], [round(v) for v in e["d"]], e["move"]) for e in M.edits]))
    return n, bad


def whole(job):
    """One or two ordinary pulls at whole edges and corners (up to 25 mm) of the main pieces, plain garment: whose seams do
    not fit any more, whose outline folds, or that went nowhere without a word."""
    import designer
    import parts
    g, seed, designs, limit = job
    R, (raw, m) = random.Random("edges %s %s" % (g, seed)), _person(g)
    M, n, bad, t0 = designer.Model(copy.deepcopy(raw), m, g), 0, [], time.time()
    names = [p.name for p in M.G.pieces if p.name in parts.HOSTS]
    while n < designs and time.time() - t0 < limit:
        M.edits, M.undo = [], []
        M.build()
        try:
            log = [_whole(M, R, 18, M.piece(R.choice(names))) for _ in range(R.randint(1, 2))]
        except Exception as ex:                            # noqa: BLE001 - what is looked for
            return n, bad + ["%s: CRASH %s" % (g, _where(ex))]
        n += 1
        said = [x for x in M.notes if "longer against" in x or "too long" in x or "too short" in x or "folds over" in x or "Seam check" in x]
        if said:
            bad.append("%s: %s after %s" % (g, said[0][:140], log))
    return n, bad


KINDS = {"work": (work, 45, 40.0, "moves"), "drape": (drapes, 8, 36.0, "designs on the body"), "print": (prints, 1, 0.0, "designs printed"),
         "seams": (seams, 25, 40.0, "designs with a pulled seam"), "edges": (whole, 40, 40.0, "designs with a whole edge pulled")}
FEW = {"seams": 0.09, "edges": 0.05}      # the share of designs that may have a word about a seam (one in five had until 2026-12-26)


def rounds(which, workers):
    """which: [(kind, seed, size or None, limit or None)], all in one pool of processes. -> [(how many, faults, words)]"""
    import concurrent.futures
    from garments import BUILDERS
    from live import one_thread
    with one_thread(), concurrent.futures.ProcessPoolExecutor(workers) as ex:
        jobs = [[ex.submit(KINDS[k][0], (g, seed, size or KINDS[k][1], limit or KINDS[k][2])) for g in BUILDERS] for k, seed, size, limit in which]
        got = [[j.result() for j in js] for js in jobs]
    return [(sum(r[0] for r in g), [b for r in g for b in r[1]], KINDS[w[0]][3]) for g, w in zip(got, which)]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", nargs="?", choices=list(KINDS))
    ap.add_argument("seed", nargs="?", default="1")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if not a.selftest and not a.kind:
        ap.print_help()
        return 0
    fails = 0
    which = [("work", "suite", 8, 12.0), ("drape", "suite", 1, 12.0), ("seams", "suite", 6, 12.0), ("edges", "suite", 6, 12.0)] if a.selftest else [(a.kind, a.seed, None, None)]
    for (kind, seed, _, _), (n, bad, words) in zip(which, rounds(which, 6 if a.selftest else 8)):
        ok = len(bad) <= FEW.get(kind, 0.0) * n and not any("CRASH" in b for b in bad)
        print("  [%s] seed %s: %d %s, %d %s" % ("PASS" if ok else "FAIL", seed, n, words, len(bad), "faults" if kind not in FEW else
                                                "with a seam to look at (up to %.0f%% may)" % (100 * FEW[kind])))
        if not ok or not a.selftest:
            print("\n".join("      " + b[:600] for b in bad[:20]), end="\n" if bad else "")
        fails += not ok
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
