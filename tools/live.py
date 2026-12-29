#!/usr/bin/env python3
"""
live.py - the garment on the body, following the design window's edits (IMPROVEMENTS.md, 30).

A process of its own drapes what the window shows:
  * a garment seen for the first time is sewn and hung from scratch; pictures come as it goes;
  * after an edit of the same pieces the mesh moves with the outline and the hung cloth settles on
    from where it is (Drape.reshape, settle): an answer within half a second;
  * once nothing has been asked for IDLE seconds it is draped from scratch in the background, and
    that replaces the quick answer;
  * a newer request stops what is being draped;
  * in another pose (poses.py) it is hung standing first, then the body moves and the cloth goes along; pictures come as it goes.

    w = Worker(m)                   m: the person's measurements in mm
    w.show(key, cfg, pose)          cfg: the person's data with the design to show; pose: a key of poses.POSES
    for got in w.poll(): ...        dicts, in order (see `scene`, `moved`, `failed`)
    w.close()

    python tools\\live.py --selftest
"""
import argparse
import collections
import contextlib
import json
import multiprocessing
import os
import queue
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np

IDLE = 1.2                 # s without an edit before the garment is draped from scratch
KEEP = 5                   # finished drapes kept, to come back to a garment or version at once
f4 = lambda a: np.asarray(a, np.float32)


@contextlib.contextmanager
def one_thread():
    """Processes started in here do their sums on one thread. numpy reads this when it is loaded, so it
    has to be there before the process is; with a thread for every core, small sums on a busy PC
    wait for each other (an answer took 9 s instead of 0.3)."""
    names = ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS")
    before = {n: os.environ.get(n) for n in names}
    os.environ.update(dict.fromkeys(names, "1"))
    try:
        yield
    finally:
        for n, v in before.items():
            if v is None:
                os.environ.pop(n, None)
            else:
                os.environ[n] = v


def scene(D, who, state, X=None):
    """Everything a view needs of a drape: the mesh with each piece's place on the draft, and
    where it is now. X: the welded points (mm) while it is still moving."""
    panels = []
    for k, p in enumerate(D.panels):
        i, x = p.inst, p.inst.outline[:, 0]
        mid = float(D.start[D.off[k]:D.off[k + 1], 0].mean())
        panels.append(dict(name=i.piece.name, id=i.id, mirrored=i.mirrored, whole=i.whole, lo=float(x.min()), hi=float(x.max()),
                           fold=[tuple(map(float, q)) for q in i.piece.fold[0]] if i.whole else None,
                           a=int(D.off[k]), b=int(D.off[k + 1]), worn="middle" if i.whole else "left" if mid > 0 else "right"))
    return dict(moved(D, who, state, X), what="scene", key=D.G.key, title=D.G.title, tri=D.tri.astype(np.int32),
                piece=D.piece.astype(np.int32), seams=D.seam_lines().astype(np.int32), weld=D.weld.astype(np.int32), panels=panels, left_out=D.left_out(),
                knit=D.rec["fabric"] in ("knit", "fleece"), belt=bool(D.belted))


def moved(D, who, state, X=None):
    """Where the cloth is now. state: sewing, hanging, settling (its numbers will change) or settled."""
    if X is None:
        pos, nor = D.pos, D.normals()
    else:
        loose = len(X) == len(D.flat)                       # not sewn together yet
        pos = X * 1000 if loose else X[D.weld] * 1000
        nor = D.normals(loose=pos) if loose else D.normals(X * 1000)
        D._strain(pos)
    bent = hasattr(D, "stands")                             # in a pose: the hips stayed, the feet are to be on the floor
    down = np.array([0.0, D.form.drop() if bent else 0.0, 0.0])
    out = dict(what="moved", id=who, state=state, bent=bent, pos=f4(D.drawn(pos, nor) - down), nor=f4(nor), flat=f4(D.flat), stretch=f4(D.stretch))
    if state == "settled":
        if bent:
            import poses
        out.update(gap=f4(D.gap), problems=poses.problems(D) if bent else D.problems(), out=f4(D.form.distance(pos)[1]))      # (out: away from the body, for outfits)
    return out


def _design_of(key, cfg):
    """What two requests must share to be the same garment to the drape."""
    return key + json.dumps(cfg, sort_keys=True, default=str)


ODD = "the pieces in this shape cannot be put together on the body. The pattern itself is as the board shows it"


class Draper:
    """The worker's side: requests come from recv() / waiting(), pictures go to send()."""

    def __init__(self, m, send, waiting):
        from body3d import Form
        self.m, self.send, self.waiting = m, send, waiting
        self.form = Form(m)
        self.D, self.asked, self.settled, self.sent = None, None, True, None
        self.kept = collections.OrderedDict()
        self.Q, self.bent = None, collections.OrderedDict()   # (pose, the garment in it); {(design, pose): (the garment, what is said of it)}

    def body(self, form=None):
        """The body to draw: the plain form, or the one a waistband presses in (Form.pressed)."""
        self.sent = form = form or self.form
        if form.drawn is None:
            form.drawn = form.mesh(), form.mesh(bare=True)
        (V, T, N), (A, B, C) = form.drawn
        return dict(what="body", pos=f4(V), tri=T.astype(np.int32), nor=f4(N), bare=(f4(A), B.astype(np.int32), f4(C)),
                    height=float(V[:, 1].max()), levels=self.form.levels)

    def _posed(self, form, seen=None):
        """The body of a drape in a pose, with its feet on the floor. seen: the standing one's skin, for a quick picture on the way."""
        if seen is None:
            V, T, N = form.mesh()
        else:
            (V, N), T = form.skin(seen[0], seen[2]), seen[1]
        V = V - [0.0, form.drop(), 0.0]
        self.sent = form
        b = dict(what="body", pos=f4(V), tri=T.astype(np.int32), nor=f4(N), height=float(V[:, 1].max()), levels=self.form.levels)
        return b

    def _tick(self, who=None, D=None, every=0.2):
        """What a drape calls as it goes: gives up when a newer request waits, and sends a picture of
        D now and then when it is to be shown on the way."""
        from drape import Stopped
        last = [time.time()]

        def tick(tag, far, X):
            if self.waiting():
                raise Stopped()
            if D is not None and time.time() - last[0] > every:
                last[0] = time.time()
                self.send(moved(D, who, tag, X))
        return tick

    def _worn_on(self, D):
        if D.form is not self.sent:
            self.send(self.body(D.form))

    def _whole(self, who, G, show, quiet=False):
        """Drape from scratch; show: send pictures on the way. quiet: not even the last one."""
        from drape import Drape
        D = Drape(G, self.form)
        if not quiet:
            self._worn_on(D)
        if show:
            self.send(scene(D, who, "sewing", D.start * 1e-3))
        D.run(tick=self._tick(who, D if show else None))
        self.D, self.settled = D, True
        if quiet:
            return
        self.send(scene(D, who, "settled"))
        D.ready(self.waiting)

    def _bend(self, who, name, pose, show=True):
        """The garment that hangs, in a pose. show: with pictures on the way."""
        import poses
        from drape import Stopped
        D, last = self.D, [time.time()]
        if (name, pose) in self.bent:
            Q, said = self.bent[name, pose]
            self.bent.move_to_end((name, pose))
        else:
            if D.form.drawn is None:
                D.form.drawn = D.form.mesh(), D.form.mesh(bare=True)
            skin = D.form.drawn[0]

            def tick(tag, far, X, T):
                if self.waiting():
                    raise Stopped()
                if show and time.time() - last[0] > 0.2:
                    last[0] = time.time()
                    self.send(self._posed(T.form, skin))
                    self.send(moved(T, who, tag, X))
            Q = poses.move(D, pose, tick=tick)
            said = poses.report(D, Q)[0]
            self.bent[name, pose] = Q, said
            while len(self.bent) > KEEP:
                self.bent.popitem(last=False)
        self.Q = pose, Q
        self.send(self._posed(Q.form))
        self.send(scene(Q, who, "settled"))
        self.send(dict(what="said", id=who, pose=pose, words=said, guide=poses.GUIDE))

    def show(self, req):
        """One request: (id, key, cfg, pose)."""
        import wardrobe as W
        from drape import DrapeError, Stopped
        who, key, cfg, pose = req
        self.asked = req
        name, stands = _design_of(key, cfg), pose == "stand"
        if stands:
            self.Q = None
        try:
            if not stands and (name, pose) in self.bent and name in self.kept:
                self.D, self.settled = self.kept[name], True
                return self._bend(who, name, pose)
            if not stands and name not in self.kept and self.Q is not None and self.Q[0] == pose and self.Q[1].G.key == key:
                try:                                          # an edit while it is in a pose: the cloth follows there
                    Q = self.Q[1].twin().reshape(W.build_garment(key, cfg, self.m))
                    self.Q, self.settled = (pose, Q), False
                    for t in (0.05, 0.12, 0.35):
                        self.send(moved(Q.settle(t, tick=self._tick() if t > 0.05 else None, rest_at=8.0), who, "settling"))
                    return
                except DrapeError:
                    self.Q = None
            if name in self.kept:                             # seen before: at once
                self.D, self.settled = self.kept[name], True
                self.kept.move_to_end(name)
                self._worn_on(self.D)
                self.send(scene(self.D, who, "settled"))
                if not stands:
                    self._bend(who, name, pose)
                return
            G = W.build_garment(key, cfg, self.m)
            if self.D is not None and self.D.G.key == key:
                try:
                    D = self.D.twin().reshape(G)
                    self.D, self.settled = D, False
                    self.send(moved(D.settle(0.05), who, "settling"))        # every request is answered once, so the cloth
                    for t in (0.12, 0.35):                                   # follows a mouse that does not stop
                        self.send(moved(D.settle(t, tick=self._tick(), rest_at=8.0), who, "settling"))
                    return
                except DrapeError:
                    pass                                      # other pieces: from scratch
            again = self.D is not None and self.D.G.key == key   # the old picture stays while it is sewn anew
            if again:
                self.send(dict(what="busy", id=who))
            self._whole(who, G, not again)
            self._keep(name)
            if not stands:
                self._bend(who, name, pose)
        except Stopped:
            self.settled = False
        except (DrapeError, ValueError) as ex:
            self.D, self.settled = None, True
            self.send(dict(what="failed", id=who, why=str(ex) if isinstance(ex, DrapeError) else ODD))

    def _keep(self, name):
        self.kept[name] = self.D
        while len(self.kept) > KEEP:
            self.kept.popitem(last=False)

    def finish(self):
        """Nothing new for a while: the last garment asked for, from scratch."""
        import wardrobe as W
        from drape import DrapeError, Stopped
        who, key, cfg, pose = self.asked
        quick, name = self.D, _design_of(key, cfg)
        try:
            if name in self.kept:                             # (stopped while it moved: it hangs already)
                self.D = self.kept[name]
            else:
                self._whole(who, W.build_garment(key, cfg, self.m), False, quiet=pose != "stand")
                self._keep(name)
            if pose != "stand":
                self._bend(who, name, pose, show=False)
            self.settled = True
        except Stopped:
            self.D, self.settled = self.kept.get(name, quick), False
        except (DrapeError, ValueError):
            self.D, self.settled = quick, True                # the quick answer stays


def serve(requests, pictures, m):
    """The worker process: until "stop" or the window goes away."""
    if sys.stdout is None:                                    # a windowed .exe has no console
        sys.stdout = open(os.devnull, "w")
        sys.stderr = sys.stderr or sys.stdout
    try:
        try:
            d = Draper(m, pictures.send, requests.poll)
            pictures.send(d.body())
        except ValueError as ex:                              # a measurement the form needs is missing
            pictures.send(dict(what="failed", id=0, why=str(ex)))
            return
        while True:
            if not d.settled and d.asked and not requests.poll(IDLE):
                d.finish()
                continue
            req = requests.recv()
            while requests.poll():                            # only the newest
                req = requests.recv()
            if req == "stop":
                return
            try:
                d.show(req)
            except Exception as ex:                           # noqa: BLE001 - shown in the window
                d.D, d.settled = None, True
                print("%s: %s" % (type(ex).__name__, ex), file=sys.stderr)
                pictures.send(dict(what="failed", id=req[0], why=ODD))
    except (EOFError, OSError, BrokenPipeError):
        return                                                # the window is gone


class Worker:
    """The window's side. show() never waits; poll() gives what has come since."""

    def __init__(self, m):
        ctx = multiprocessing.get_context("spawn")
        their_req, self._req = ctx.Pipe(duplex=False)
        self._pic, their_pic = ctx.Pipe(duplex=False)
        self.process = ctx.Process(target=serve, args=(their_req, their_pic, dict(m)), daemon=True)
        with one_thread():
            self.process.start()
        their_req.close()
        their_pic.close()
        self.id, self.closed = 0, False
        self._out = queue.Queue()
        threading.Thread(target=self._sender, daemon=True).start()

    def _sender(self):                                        # a full pipe must not hold up the window
        while True:
            x = self._out.get()
            while not self._out.empty():
                x = self._out.get()
            try:
                self._req.send(x)
            except (OSError, ValueError):
                return
            if x == "stop":
                return

    def show(self, key, cfg, pose="stand"):
        """Ask for a garment; anything asked before is dropped. Returns the request's number."""
        self.id += 1
        self._out.put((self.id, key, json.loads(json.dumps(cfg, default=str)), pose))
        return self.id

    def poll(self):
        out = []
        try:
            while self._pic.poll():
                out.append(self._pic.recv())
        except (EOFError, OSError):
            if not self.closed:
                out.append(dict(what="failed", id=self.id, why="the 3D view stopped by itself"))
                self.closed = True
        return out

    def close(self):
        if self.closed and not self.process.is_alive():
            return
        self.closed = True
        self._out.put("stop")
        self.process.join(0.3)
        if self.process.is_alive():
            self.process.terminate()
            self.process.join(2)


# ------------------------------------------------------------------ selftest

def selftest():
    import copy
    import design
    import drape
    import wardrobe as W
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    raw, m = W.load_measurements(os.path.join(drape.MODELS, "mens_sample.json"))
    G = W.build_garment("tee", raw, m)
    run = next(p for p in G.pieces if p.name == "FRONT").edge_runs("side")[0]
    at = (np.asarray(run[0]) + np.asarray(run[-1])) / 2

    def design_with(dx, key="tee", opts=None):
        r = copy.deepcopy(raw)
        design.store(r, key, opts or {}, [{"piece": "FRONT", "at": [float(at[0]), float(at[1])], "d": [dx, 0.0], "r": 150.0}] if dx else [])
        return r
    w = Worker(m)
    try:
        def until(test, limit):
            t0, got = time.time(), []
            while time.time() - t0 < limit:
                got += w.poll()
                if any(test(g) for g in got):
                    break
                time.sleep(0.01)
            return got, time.time() - t0
        n = w.show("tee", design_with(0))
        got, t = until(lambda g: g["what"] == "failed" or g.get("state") == "settled", 90)
        states = [g.get("state") for g in got if g["what"] != "body"]
        s = next((g for g in got if g["what"] == "scene" and g["state"] == "settled"), None)
        check(any(g["what"] == "body" for g in got) and s is not None and s["id"] == n and "sewing" in states and "hanging" in states,
              "a T-shirt is shown while it is sewn and hung, then settled (%.0f s, %d pictures)" % (t, len(states)))
        first = s["pos"] if s else None
        n = w.show("tee", dict(design_with(0), cloth={"tee": dict(name="heavy", weight="4.5", overhang="90")}))
        got, t = until(lambda g: g.get("id") == n and g.get("state") == "settled", 90)
        other = next((g for g in got if g["what"] == "scene" and g["state"] == "settled"), None)
        far = float(np.percentile(np.linalg.norm(other["pos"] - first, axis=1), 90)) if other is not None and first is not None and len(other["pos"]) == len(first) else -1.0
        check(far > 2.0, "in another cloth it is sewn anew and hangs otherwise (a tenth of it by more than %.0f mm)" % far)
        n = w.show("tee", design_with(0))
        until(lambda g: g.get("id") == n and g.get("state") == "settled", 90)
        n = w.show("tee", design_with(20.0))
        got, t = until(lambda g: g.get("id") == n and g["what"] == "moved", 20)
        q = next((g for g in got if g["what"] == "moved"), None)
        far = float(np.linalg.norm(q["pos"] - first, axis=1).max()) if q else 0
        check(q is not None and t < 3.0 and 8 < far < 80 and q["state"] == "settling",
              "its side seam pulled out 20 mm: the hung cloth follows (%.0f mm at most) in %.2f s" % (far, t))
        got, t = until(lambda g: g.get("id") == n and g.get("state") == "settled", 90)
        s2 = next((g for g in got if g.get("state") == "settled"), None)
        check(s2 is not None and s2["what"] == "scene", "left alone it is draped from scratch and that replaces it (%.0f s)" % t)
        # the body moves: pictures on the way, what it says of it, an edit there, and back to standing
        n = w.show("tee", design_with(20.0), "arms_up")
        got, t = until(lambda g: g.get("id") == n and g["what"] in ("said", "failed"), 120)
        way = [g for g in got if g["what"] == "body"]
        end = next((g for g in got if g["what"] == "scene" and g.get("bent")), None)
        said = next((g for g in got if g["what"] == "said"), {"words": []})["words"]
        check(len(way) > 5 and way[0]["height"] + 200 < way[-1]["height"] and end is not None and end["state"] == "settled" and any("rises" in q for q in said),
              "the arms go up and the T-shirt goes along, in %d pictures (%.0f s): %s" % (len(way), t, " ".join(said)))
        n = w.show("tee", design_with(30.0), "arms_up")
        got, t = until(lambda g: g.get("id") == n and g["what"] == "moved", 20)
        q = next((g for g in got if g["what"] == "moved" and g["id"] == n), None)
        check(q is not None and q["bent"] and end is not None and 1 < np.linalg.norm(q["pos"] - end["pos"], axis=1).max() < 80 and t < 4.0, "an edit while the arms are up: the cloth follows there (%.1f s)" % t)
        n = w.show("tee", design_with(20.0))
        got, t = until(lambda g: g.get("id") == n and g.get("state") == "settled", 60)
        q = next((g for g in got if g["what"] == "scene" and g["id"] == n), None)
        check(q is not None and not q["bent"] and np.array_equal(q["pos"], s2["pos"]) and any(g["what"] == "body" and "bare" in g for g in got), "and standing again it hangs as before (%.1f s)" % t)
        # two requests at once: only the newest is answered to the end
        w.show("vest", design_with(0, "vest"))
        n = w.show("tee", design_with(0))
        got, t = until(lambda g: g.get("id") == n and g.get("state") == "settled", 60)
        check(any(g.get("id") == n and g.get("state") == "settled" for g in got) and not any(
            g.get("id") == n - 1 and g.get("state") == "settled" for g in got),
              "of two requests the older is dropped; a garment seen before comes at once (%.1f s)" % t)
        n = w.show("tee", design_with(0, opts={"sleeves": "long"}))
        got, t = until(lambda g: g.get("id") == n and g["what"] == "scene", 60)
        check(any(g["what"] == "scene" and len(g["pos"]) != len(first) for g in got), "long sleeves are other pieces: sewn anew")
        # trousers are worn on the body as their waistband presses it in; a T-shirt after them on the plain one
        n = w.show("pants", design_with(0, "pants"))
        got, t = until(lambda g: g.get("id") == n and g["what"] == "scene", 60)
        worn = [g for g in got if g["what"] == "body"]
        band = next((g for g in got if g["what"] == "scene" and g["id"] == n), None)
        n = w.show("tee", design_with(0))
        got, _ = until(lambda g: g.get("id") == n and g["what"] == "scene", 60)
        back = [g for g in got if g["what"] == "body"]
        check(band is not None and any(p["name"] == "WAISTBAND LEFT" for p in band["panels"]) and len(worn) == 1 and len(back) == 1
              and "waistband" not in band["left_out"] and not np.array_equal(worn[0]["pos"], back[0]["pos"]),
              "trousers come with their waistband, on a body it presses in; a T-shirt after them on the plain body")
    finally:
        w.close()
    check(not w.process.is_alive(), "closing it ends its process")
    girths = ("chest", "bust", "waist_body", "seat")
    two = [Worker({k: v for k, v in m.items() if k not in gone}) for gone in (("neck",), girths)]      # one is worked out from the others; no body without a girth
    t0, first = time.time(), [None, None]
    while time.time() - t0 < 60 and None in first:
        for i, x in enumerate(two):
            for g in x.poll():
                first[i] = first[i] or g
        time.sleep(0.02)
    for x in two:
        x.close()
    check(first[0] and first[0]["what"] == "body" and first[1] and first[1]["what"] == "failed" and "chest" in first[1]["why"],
          "a missing neck is worked out; without any girth it says what it needs (%s)" % (first[1] or {}).get("why"))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    ap.print_help()
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
