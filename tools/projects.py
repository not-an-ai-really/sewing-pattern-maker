#!/usr/bin/env python3
"""
projects.py - what is being sewn, how far it is, and the fabric on the shelf (IMPROVEMENTS.md 63).

Every build leaves sewing.json beside its booklet: the steps in words with their pictures, what to set up first, and how much fabric it takes
(sheet() makes it, wardrobe.write_garment writes it). A project remembers which steps are done. A step is known by what it says, not by its number: when
the pattern is made again and a step says something else, that one is not done any more, and the window says which.

    S = Shelf(base)                      base: the app's folder; everything is in  base\\sewing\\shelf.json  on this computer
    p = S.start(who, garment, folder)    the project of a build folder (the one that is open already, or a new one)
    S.tick(p["id"], step_id)             done; on=False: not done
    state(p, sheet_of(folder))           {"done", "changed", "at", "left"}
    S.add_fabric(name=..., have=mm)      S.use(project, fabric, mm)  takes it off the shelf;  S.give_back(project, fabric)

    python tools\\projects.py --selftest
"""
import datetime
import hashlib
import json
import os
import re
import sys
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

VERSION = 1
FILE = "sewing.json"
STAGES = ("planned", "cutting", "sewing", "done")
TEXTS = ("name", "fibre", "cost", "care", "note")            # of a fabric; its lengths are have and width, mm


class ShelfError(ValueError):
    """Why something was not kept, in words."""


# ------------------------------------------------------------------ what a build says of its sewing

def step_id(title, body, sew=()):
    return hashlib.sha1(json.dumps([title, list(body), [list(g) for g in sew]], ensure_ascii=False).encode("utf-8")).hexdigest()[:12]


def sheet(G, pictures=None, layouts=(), folder="", words=str):
    """What the sewing window needs of a garment. pictures: {step number: file}; words: puts inches behind lengths, as in the booklet."""
    rel = lambda p: os.path.relpath(p, folder).replace("\\", "/")
    steps = []
    for st in G.steps:
        sew = [["%s %s" % (pc.id, e) for pc, e in g] for g in st["sew"]]
        steps.append(dict(id=step_id(st["title"], st["body"], sew), n=st["n"], title=words(st["title"]), body=[words(t) for t in st["body"]],
                          pieces=[[pc.id, pc.name] for pc in st["show"]], sew=sew, picture=rel(pictures[st["n"]]) if (pictures or {}).get(st["n"]) else ""))
    return dict(version=VERSION, garment=G.key, title=G.title + (" - " + G.version if getattr(G, "version", None) else ""), mark=list(getattr(G, "mark", [])),
                before=[words(t) for t in G.prep], steps=steps, fabric=[dict(name={"self": "the main fabric"}.get(q["fabric"], q["fabric"]), length=round(float(q["total"])), width=round(float(q["width"]))) for q in layouts])


def write_sheet(folder, data):
    with open(os.path.join(folder, FILE), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)


def sheet_of(folder):
    """The sheet of a build folder, None when there is none (removed, or made before 2026-12-28)."""
    try:
        with open(os.path.join(folder, FILE), encoding="utf-8") as f:
            d = json.load(f)
        ok = isinstance(d["steps"], list) and all(isinstance(s, dict) and s["id"] and isinstance(s["title"], str) and isinstance(s["body"], list) for s in d["steps"])
        return d if ok else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def state(p, data):
    """How far a project is: done (step ids), changed (ids of steps that say something else than when they were done), at (index of the step to
    go on with), left (how many)."""
    ticks, ids = p.get("done") or {}, [s["id"] for s in data["steps"]]
    done = {i for i in ids if i in ticks}
    gone = {v.get("title") for i, v in ticks.items() if i not in ids}
    changed = {s["id"] for s in data["steps"] if s["id"] not in done and s["title"] in gone}
    at = next((k for k, i in enumerate(ids) if i not in done), max(0, len(ids) - 1))
    if p.get("at") in ids and p["at"] not in done:
        at = ids.index(p["at"])
    return dict(done=done, changed=changed, at=at, left=len(ids) - len(done))


# ------------------------------------------------------------------ the shelf

class Shelf:
    def __init__(self, base):
        self.folder = os.path.join(base, "sewing")
        self.file = os.path.join(self.folder, "shelf.json")
        self.said = ""                                         # what was wrong with it when it was read
        self.length = lambda mm: "%.2f m" % (mm / 1000)        # how a length of fabric is said (the window: in yards for some)

    def _read(self):
        if not os.path.exists(self.file):
            return dict(version=VERSION, projects=[], fabrics=[])
        try:
            with open(self.file, encoding="utf-8") as f:
                d = json.load(f)
            if d.get("version", 1) > VERSION:
                raise ShelfError("the shelf was written by a newer version of the app")
            for k in ("projects", "fabrics"):
                d[k] = [e for e in d[k] if isinstance(e, dict) and e.get("id")]
            return d
        except ShelfError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            aside = os.path.join(self.folder, "shelf unreadable %s.json" % datetime.datetime.now().strftime("%Y-%m-%d %H.%M.%S"))
            os.replace(self.file, aside)                       # (never written over: somebody may still read it)
            self.said = "The list of what you sew could not be read. It was put aside as %s, and a new one begun." % os.path.basename(aside)
            return dict(version=VERSION, projects=[], fabrics=[])

    def _write(self, d):
        os.makedirs(self.folder, exist_ok=True)
        tmp = self.file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(d, version=VERSION), f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.file)

    @staticmethod
    def _of(entries, id):
        e = next((e for e in entries if e["id"] == id), None)
        if e is None:
            raise ShelfError("it is not on the list any more")
        return e

    # ---- projects
    def projects(self):
        """What is not finished first, the one worked on last on top."""
        return sorted(self._read()["projects"], key=lambda p: (p.get("stage") != "done", p.get("used") or ""), reverse=True)

    def project(self, id):
        return next((p for p in self._read()["projects"] if p["id"] == id), None)

    def start(self, who, garment, folder, title="", stage="planned"):
        d, folder = self._read(), os.path.abspath(folder)
        same = lambda p: os.path.normcase(p.get("folder", "")) == os.path.normcase(folder) and p.get("stage") != "done"
        p = next((p for p in d["projects"] if same(p)), None)
        if p is None:
            now = sheet_of(folder) or {}
            p = dict(id=uuid.uuid4().hex[:12], who=str(who), garment=str(garment), title=title or now.get("title") or str(garment), folder=folder, stage=stage, done={}, at="",
                     mark=now.get("mark") or [], begun=_now(), used=_now(), notes="", fabric={})
            d["projects"].append(p)
            self._write(d)
        return p

    def change(self, id, **new):
        d = self._read()
        p = self._of(d["projects"], id)
        if new.get("stage", STAGES[0]) not in STAGES:
            raise ShelfError("there is no stage %r" % new["stage"])
        p.update({k: v for k, v in new.items() if k in ("title", "stage", "notes", "at", "mark")}, used=_now())
        self._write(d)
        return p

    def tick(self, id, step, on=True):
        """A step is done, or not. The last one makes the project done; the first one makes it one that is being sewn."""
        d = self._read()
        p = self._of(d["projects"], id)
        data = sheet_of(p["folder"])
        s = next((s for s in (data or {}).get("steps", []) if s["id"] == step), None)
        if s is None:
            raise ShelfError("the pattern has no such step any more")
        ticks = p.setdefault("done", {})
        if on:
            ids = {q["id"] for q in data["steps"]}
            for old in [i for i, v in ticks.items() if i not in ids and v.get("title") == s["title"]]:
                del ticks[old]                                 # (done again as it says now)
            ticks[step] = dict(title=s["title"], when=_now())
        else:
            ticks.pop(step, None)
        p["stage"] = "done" if state(p, data)["left"] == 0 else "sewing"
        p["used"] = _now()
        self._write(d)
        return p

    def remove(self, id):
        """The project off the list; the pattern's folder and the fabric that was cut stay as they are."""
        d = self._read()
        d["projects"] = [p for p in d["projects"] if p["id"] != id]
        self._write(d)

    # ---- fabrics
    def fabrics(self):
        return sorted(self._read()["fabrics"], key=lambda f: f.get("name", "").lower())

    def _fabric(self, f, new):
        for k in TEXTS:
            if k in new:
                f[k] = str(new[k] or "").strip()[:500]
        if not f.get("name"):
            raise ShelfError("give the fabric a name")
        for k, what, most in (("have", "the length", 200000.0), ("width", "the width", 5000.0)):
            if k in new:
                v = float(new[k] or 0.0)
                if not 0.0 <= v <= most:
                    raise ShelfError("%s cannot be %.0f mm" % (what, v))
                f[k] = round(v, 1)
        return f

    def add_fabric(self, **new):
        d = self._read()
        f = self._fabric(dict(id=uuid.uuid4().hex[:12], have=0.0, width=0.0, photo=""), new)
        d["fabrics"].append(f)
        self._write(d)
        return f

    def change_fabric(self, id, **new):
        d = self._read()
        f = self._fabric(self._of(d["fabrics"], id), new)
        self._write(d)
        return f

    def remove_fabric(self, id):
        d = self._read()
        d["fabrics"] = [f for f in d["fabrics"] if f["id"] != id]
        self._write(d)

    def photo(self, id, path):
        """A small copy of a picture for a fabric (the picture itself is not touched)."""
        from PIL import Image
        d = self._read()
        f = self._of(d["fabrics"], id)
        try:
            with Image.open(path) as im:
                if im.width * im.height > 120e6:
                    raise ShelfError("the picture is too large")
                im = im.convert("RGB")
            im.thumbnail((1200, 1200))
        except ShelfError:
            raise
        except Exception as ex:                                # noqa: BLE001 - whatever is wrong with a picture
            raise ShelfError("this picture cannot be read (%s)" % type(ex).__name__) from None
        os.makedirs(self.folder, exist_ok=True)
        name = "fabric_%s.jpg" % f["id"]
        im.save(os.path.join(self.folder, name), quality=88)
        f["photo"] = name
        self._write(d)
        return os.path.join(self.folder, name)

    def use(self, project, fabric, mm):
        """Cut mm of a fabric for a project: off the shelf. Said again, it takes the place of what was said before."""
        d = self._read()
        p, f = self._of(d["projects"], project), self._of(d["fabrics"], fabric)
        before = float((p.get("fabric") or {}).get(fabric, {}).get("mm", 0.0))
        have, mm = float(f.get("have") or 0.0) + before, float(mm)
        if mm <= 0:
            raise ShelfError("say how much was cut")
        if mm > have + 0.5:
            raise ShelfError("there is only %s of %s" % (self.length(have), f["name"]))
        f["have"] = round(max(0.0, have - mm), 1)
        p.setdefault("fabric", {})[fabric] = dict(name=f["name"], mm=round(mm, 1))
        self._write(d)
        return f

    def give_back(self, project, fabric):
        d = self._read()
        p = self._of(d["projects"], project)
        q = (p.get("fabric") or {}).pop(fabric, None)
        f = next((f for f in d["fabrics"] if f["id"] == fabric), None)
        if q and f:
            f["have"] = round(float(f.get("have") or 0.0) + float(q["mm"]), 1)
        self._write(d)


def _now():
    return datetime.datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ self-test

def selftest():
    import shutil
    import tempfile

    import wardrobe as W
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what), flush=True)

    def why(job):
        try:
            job()
        except ShelfError as ex:
            return str(ex)
        return ""
    base = tempfile.mkdtemp(prefix="spm_shelf_")
    try:
        raw, m = W.load_measurements(os.path.join(HERE, "..", "models", "womens_sample.json"))
        out = os.path.join(base, "patterns")
        G = W.build_garment("skirt", raw, m, name="Test")
        good, _ = W.write_staged(G, out, steps=True, log=lambda s: None)
        folder = os.path.join(out, "skirt")
        data = sheet_of(folder)
        check(good and [s["n"] for s in data["steps"]] == [s["n"] for s in G.steps] and all(os.path.exists(os.path.join(folder, s["picture"])) for s in data["steps"] if s["picture"])
              and data["before"] and data["fabric"][0]["length"] > 500, "a build leaves its %d steps with their pictures, what to set up, and %d mm of fabric" % (len(data["steps"]), data["fabric"][0]["length"]))
        S = Shelf(base)
        p = S.start("Test", "skirt", folder)
        ids = [s["id"] for s in data["steps"]]
        check(len(set(ids)) == len(ids) and S.start("Test", "skirt", folder)["id"] == p["id"] and state(p, data) == dict(done=set(), changed=set(), at=0, left=len(ids)), "a project begins at the first step, and is not begun twice")
        S.tick(p["id"], ids[0])
        p = S.tick(p["id"], ids[1])
        check(state(p, data)["at"] == 2 and p["stage"] == "sewing" and state(Shelf(base).project(p["id"]), data)["done"] == set(ids[:2]), "two steps done: opened again it goes on with the third")
        p = S.change(p["id"], at=ids[3])
        check(state(p, data)["at"] == 3, "or with the one that was open")
        G2 = W.build_garment("skirt", dict(raw, design={"skirt": {"options": {"pockets": "none"}}}), m, name="Test")
        if [s["title"] for s in G2.steps] == [s["title"] for s in G.steps]:
            G2.steps[0]["body"] = ["Something else."]
        G2.folder = G.folder
        W.write_staged(G2, out, steps=False, log=lambda s: None)
        new = sheet_of(folder)
        now = state(S.project(p["id"]), new)
        check(new["mark"] != data["mark"] and len(now["done"]) < 2 and all(s["id"] not in now["done"] for s in new["steps"] if s["id"] not in ids), "made again with another design, a step that says something else is not done any more (%d done, %d of them changed)" % (
            len(now["done"]), len(now["changed"])))
        for s in new["steps"]:
            p = S.tick(p["id"], s["id"])
        check(p["stage"] == "done" and S.tick(p["id"], new["steps"][0]["id"], False)["stage"] == "sewing", "the last step makes it done; one taken back, it is being sewn again")
        check("no such step" in why(lambda: S.tick(p["id"], "nothing")) and "no stage" in why(lambda: S.change(p["id"], stage="lost")), "a step or a stage that is none is refused")
        f = S.add_fabric(name="Blue linen", fibre="linen", have=3000, width=1400, care="40 degrees")
        S.use(p["id"], f["id"], 1800)
        left = S.fabrics()[0]["have"]
        S.use(p["id"], f["id"], 2000)
        check(left == 1200 and S.fabrics()[0]["have"] == 1000, "1.80 m cut from 3 m leave 1.20; corrected to 2 m, 1.00")
        check("only 3.00 m" in why(lambda: S.use(p["id"], f["id"], 3500)) and S.fabrics()[0]["have"] == 1000 and "name" in why(lambda: S.add_fabric(name=" ")) and "cannot be" in why(
            lambda: S.change_fabric(f["id"], have=-5)), "more than there is, no name and a length below nothing are refused")
        S.give_back(p["id"], f["id"])
        check(S.fabrics()[0]["have"] == 3000 and not S.project(p["id"])["fabric"], "not cut after all: back on the shelf")
        from PIL import Image
        pic = os.path.join(base, "photo.png")
        Image.new("RGB", (3000, 2000), "navy").save(pic)
        kept = S.photo(f["id"], pic)
        with open(os.path.join(base, "bad.jpg"), "wb") as fh:
            fh.write(b"no picture")
        check(max(Image.open(kept).size) == 1200 and "cannot be read" in why(lambda: S.photo(f["id"], os.path.join(base, "bad.jpg"))), "a photo is kept small; what is no picture is refused")
        S.remove(p["id"])
        check(not S.projects() and os.path.exists(os.path.join(folder, FILE)), "taken off the list, the pattern itself stays")
        with open(S.file, "w", encoding="utf-8") as fh:
            fh.write('{"projects": 3}')
        check(S.projects() == [] and "put aside" in S.said and any(re.match("shelf unreadable", n) for n in os.listdir(S.folder)), "a list that cannot be read is put aside, not written over")
        with open(S.file, "w", encoding="utf-8") as fh:
            json.dump(dict(version=99, projects=[], fabrics=[]), fh)
        check("newer version" in why(S.projects), "one from a newer version is left alone")
        with open(os.path.join(folder, FILE), "w", encoding="utf-8") as fh:
            fh.write('{"steps": [{"id": 1}]}')
        check(sheet_of(folder) is None and sheet_of(base) is None, "a damaged or missing sheet is none")
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] != ["--selftest"]:
        raise SystemExit(__doc__)
    sys.exit(selftest())
