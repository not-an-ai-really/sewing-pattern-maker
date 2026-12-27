#!/usr/bin/env python3
"""
people.py - how a person's file is changed (IMPROVEMENTS.md, 33).

The same person is open in several places at once: the Measurements, Fit and Make pages, the design
window, the comparison. Each holds a copy from when it was opened. So none of them writes that copy:
it hands over what it owns, and only that goes into the file as it is now. A design saved a minute ago
is not undone by a measurement saved after it, nor the other way round.

    update(path, owner, mine, garment)    the owner's keys of `mine` into the file; returns the data now
    write(path, data)                     the whole file (a new person)
    earlier(path)                         [(when, file)] the versions kept from before, newest first
    go_back(path, file)                   an earlier version is the current one again
    changes(old, new, ...)                what is different between two versions, in words

The last KEEP versions of every person are kept in  people\\.history\\<name>\\ .

    python tools\\people.py --selftest
"""
import datetime
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fit

KEEP = 20
MEASURES = tuple(fit.REQUIRED) + tuple(fit.OPTIONAL)
OWNS = {
    "measurements": MEASURES + ("_second", "_block", "figure", "_estimated", "_measured", "_size", "_note"),
    "fit": ("fit", "adjust"),
    "make": ("pattern", "machine", "_checks"),
    "design": ("design", "adjust_garment"),              # of one garment
    "outfits": ("outfits",),
    "sewn": ("sewn",),                                   # of one garment: what was made of it (sewn.py)
}
BY_GARMENT = ("design", "sewn")


def read(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError("a person file must contain a JSON object")
    return data


def merged(data, owner, mine, garment=None):
    """The person's `data` with the owner's keys taken from `mine` (a key `mine` has not is gone)."""
    out = dict(data)
    if owner in BY_GARMENT and garment is None:
        raise ValueError("%s: of which garment?" % owner)
    for k in OWNS[owner]:
        if owner in BY_GARMENT:
            sub, new = dict(out.get(k) or {}), (mine.get(k) or {}).get(garment)
            if new:
                sub[garment] = new
            else:
                sub.pop(garment, None)
        else:
            sub = mine.get(k)
        if sub is None or (owner in BY_GARMENT and not sub):
            out.pop(k, None)
        else:
            out[k] = sub
    return json.loads(json.dumps(out))                    # (a copy: nobody else's lists are in it)


def update(path, owner, mine, garment=None):
    """What `owner` has to say, into the person's file as it is now. Returns the data as written. A file
    that cannot be read is left alone (the error goes to the caller)."""
    now = read(path) if os.path.exists(path) else {}
    new = merged(now, owner, mine, garment)
    if new != now or not os.path.exists(path):
        write(path, new)
    return new


def write(path, data):
    """Write the file in one go; what it held before goes into the history."""
    try:
        if os.path.exists(path) and read(path) != json.loads(json.dumps(data)):
            _keep(path)
    except (OSError, ValueError):                         # an unreadable old file is no version to go back to
        pass
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ earlier versions

FORM = "%Y-%m-%d %H.%M.%S"


def _folder(path):
    d, name = os.path.split(os.path.abspath(path))
    return os.path.join(d, ".history", os.path.splitext(name)[0])


def _keep(path):
    folder = _folder(path)
    os.makedirs(folder, exist_ok=True)
    name = datetime.datetime.fromtimestamp(os.path.getmtime(path)).strftime(FORM)
    n = max([k for t, k, _ in _kept(path) if t.strftime(FORM) == name], default=0) + 1      # (two saves in one second)
    shutil.copy2(path, os.path.join(folder, name + (" (%d)" % n if n > 1 else "") + ".json"))
    for _, _, old in _kept(path)[KEEP:]:
        os.remove(old)


def _kept(path):
    """[(when, its number within that second, the file)], newest first."""
    folder, out = _folder(path), []
    if os.path.isdir(folder):
        for f in os.listdir(folder):
            base, ext = os.path.splitext(f)
            if ext != ".json":
                continue
            n = int(base[base.index("(") + 1:-1]) if base.endswith(")") else 1
            try:
                out.append((datetime.datetime.strptime(base.split(" (")[0], FORM), n, os.path.join(folder, f)))
            except ValueError:
                continue
    return sorted(out, reverse=True)


def earlier(path):
    """[(when it was saved, the file)] of the versions kept, newest first."""
    return [(t, p) for t, _, p in _kept(path)]


def go_back(path, file):
    """Make an earlier version the person's file. What it held until now goes into the history too, so
    going back can itself be undone. Returns the data."""
    data = read(file)
    write(path, data)
    return data


def changes(old, new, title=lambda g: g.replace("_", " "), length=lambda mm: "%.0f mm" % mm):
    """What `new` has that `old` has not, as a list of phrases. title(garment) names a garment, length(mm)
    writes a measurement."""
    out = []
    for k in MEASURES:
        a, b = old.get(k), new.get(k)
        if a == b or (k == "bust" and "chest" in new):
            continue
        name = fit.LABEL.get(k, k).lower()
        out.append("%s %s" % (name, length(float(b)) if a is None else "removed" if b is None else
                              "%s, was %s" % (length(float(b)), length(float(a)))))
    for k, words in (("_second", "second readings"), ("_block", "bust darts on or off"), ("figure", "your shape"), ("fit", "fit style"),
                     ("adjust", "fit corrections"), ("pattern", "seam allowance"), ("machine", "sewing machine"), ("outfits", "outfits")):
        if (old.get(k) or None) != (new.get(k) or None):
            out.append(words)
    for k, words in (("design", "design of the %s"), ("adjust_garment", "finished size of the %s"), ("sewn", "how the %s was sewn")):
        a, b = old.get(k) or {}, new.get(k) or {}
        out += [words % title(g).lower() for g in dict.fromkeys(list(b) + list(a)) if a.get(g) != b.get(g)]
    return out


# ------------------------------------------------------------------ selftest

def selftest():
    import tempfile
    import time
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))
    home = tempfile.mkdtemp()
    try:
        path = os.path.join(home, "Ann.json")
        base = {"height": 1700.0, "chest": 1000.0, "bust": 1000.0, "neck": 380.0, "_height": "no shoes", "figure": {"back": "rounded"}}
        write(path, base)
        check(read(path) == base and not earlier(path), "a new person is written, with nothing to go back to")

        # two windows with a copy each, saving in turn: nobody undoes the other
        form, designer_, other = read(path), read(path), read(path)
        designer_["design"] = {"vest": {"options": {"collar": "none"}}, "tee": {"options": {"never": "saved"}}}
        designer_["adjust_garment"] = {"vest": {"top_length": 20.0}}
        update(path, "design", designer_, "vest")
        form["chest"] = form["bust"] = 1010.0
        now = update(path, "measurements", form)
        check(now["design"] == {"vest": {"options": {"collar": "none"}}} and now["chest"] == 1010.0 and
              now["adjust_garment"] == {"vest": {"top_length": 20.0}} and now == read(path),
              "a design saved, then a measurement saved from a form opened before it: both are in the file")
        other["design"] = {"tee": {"options": {"neck": "v"}}}
        now = update(path, "design", other, "tee")
        check(set(now["design"]) == {"vest", "tee"} and now["chest"] == 1010.0 and "adjust_garment" in now,
              "another garment's design from a copy that knows neither: all three are there")
        now = update(path, "fit", {"fit": {"all": "slim"}, "adjust": {"rise": 5}, "chest": 1.0, "design": {}})
        check(now["chest"] == 1010.0 and "tee" in now["design"] and now["fit"] == {"all": "slim"},
              "the Fit page can only change the fit, whatever else its copy says")
        now = update(path, "make", {"pattern": {"sa": 10.0}})
        now = update(path, "make", {"machine": {"serger": True}})
        check("pattern" not in now and now["machine"] == {"serger": True} and now["_height"] == "no shoes",
              "a key the owner no longer has is taken out; notes nobody owns stay")
        del form["figure"]
        now = update(path, "design", {}, "vest")
        now = update(path, "measurements", form)
        check("vest" not in now["design"] and "adjust_garment" not in now and "figure" not in now,
              "back to the standard vest: its design and its own corrections are gone from the file")
        try:
            update(path, "design", {})
            check(False, "a design without its garment is refused")
        except ValueError:
            check(True, "a design without its garment is refused")

        # the versions from before
        n = len(earlier(path))
        update(path, "measurements", now)
        check(len(earlier(path)) == n and n == 8, "%d saves changed something and each version before is kept; one that changes nothing is not" % n)
        for i in range(25):
            now = update(path, "measurements", dict(now, height=1701.0 + i))
        files = earlier(path)
        times = [t for t, _ in files]
        check(len(files) == KEEP and times == sorted(times, reverse=True) and read(files[0][1])["height"] == 1724.0,
              "after many saves the last %d versions are kept, newest first" % KEEP)
        words = changes(read(files[3][1]), dict(now, design={"vest": {"a": 1}}, neck=None, fit={}), title={"vest": "Fleece vest", "tee": "T-shirt"}.get)
        check(words == ["height 1725 mm, was 1721 mm", "neck removed", "fit style", "design of the fleece vest", "design of the t-shirt"],
              "what is different, in words: %s" % "; ".join(words))
        back = go_back(path, files[3][1])
        check(read(path) == back and back["height"] == 1721.0 and read(earlier(path)[0][1])["height"] == 1725.0,
              "going back to an earlier version; the one it replaces is kept as well")

        # an unreadable file is not written over
        with open(path, "w") as f:
            f.write("{ broken")
        try:
            update(path, "fit", {"fit": {"all": "slim"}})
            said = False
        except ValueError:
            said = True
        with open(path) as f:
            check(said and f.read() == "{ broken", "a file that cannot be read is left as it is")
        # and many saves cost little
        write(path, dict(base, design={"g%d" % i: {"edits": [{"piece": "FRONT", "at": [1.0, 2.0], "d": [3.0, 4.0], "r": 100.0}] * 20} for i in range(20)}))
        t0 = time.time()
        for i in range(10):
            update(path, "measurements", dict(base, height=1600.0 + i))
        print("  (a save takes %.0f ms with twenty designs in the file)" % ((time.time() - t0) * 100))
    finally:
        shutil.rmtree(home, ignore_errors=True)
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    print(__doc__)
