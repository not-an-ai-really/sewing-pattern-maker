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
    "cloth": ("cloth",),                                  # what each garment is sewn from (cloth.py)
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
                     ("adjust", "fit corrections"), ("pattern", "seam allowance"), ("machine", "sewing machine"), ("outfits", "outfits"), ("cloth", "what garments are sewn from")):
        if (old.get(k) or None) != (new.get(k) or None):
            out.append(words)
    for k, words in (("design", "design of the %s"), ("adjust_garment", "finished size of the %s"), ("sewn", "how the %s was sewn")):
        a, b = old.get(k) or {}, new.get(k) or {}
        out += [words % title(g).lower() for g in dict.fromkeys(list(b) + list(a)) if a.get(g) != b.get(g)]
    return out


# ------------------------------------------------------------------ the people themselves (IMPROVEMENTS.md, 42)
# base: the app's folder (folders.base): base/people/<name>.json, base/people/.history/<name>, and base/<name> with their patterns

TAKEN = {"people", "projector", "cache"} | {"con", "prn", "aux", "nul"} | {"%s%d" % (d, n) for d in ("com", "lpt") for n in range(1, 10)}
FORMAT = "Sewing Pattern Maker person"
EXPORT_TYPE = ".sewing-person.json"
MAX_IMPORT = 20 * 1024 * 1024


def clean_name(name):
    """A person's name as a file name can have it ("" when nothing is left)."""
    return "".join(c for c in str(name or "") if c not in '\\/:*?"<>|' and ord(c) >= 32).strip(" .")[:80].strip(" .")


def file_of(base, name):
    return os.path.join(base, "people", name + ".json")


def name_problem(base, name, old=None):
    """Why a person cannot be called that ("" when they can). old: their name now (another spelling of it is fine)."""
    if not name:
        return "Type a name."
    if name.split(".")[0].strip().lower() in TAKEN:
        return "%s cannot be used as a name here." % name
    if old and name.lower() == old.lower():
        return ""
    if os.path.exists(file_of(base, name)):
        return "%s already exists." % name
    if old and os.path.exists(os.path.join(base, name)):
        return "There is a folder called %s already, with somebody's patterns." % name
    return ""


def free_name(base, name):
    """The name, or "name (2)" ... when it is taken."""
    n, out = 1, name
    while name_problem(base, out) or os.path.exists(os.path.join(base, out)):
        n += 1
        out = "%s (%d)" % (name, n)
        if n > 999:
            raise ValueError("no free name for %s" % name)
    return out


def rename(base, old, new):
    """Everything of a person under another name: file, earlier versions, patterns. All of it or nothing: when a file is open somewhere, what
    was moved goes back and OSError says so."""
    why = name_problem(base, new, old)
    if why:
        raise ValueError(why)
    done = []
    try:
        for a, b in ((os.path.join(base, old), os.path.join(base, new)), (_folder(file_of(base, old)), _folder(file_of(base, new))),
                     (file_of(base, old), file_of(base, new))):
            if os.path.exists(a) and a != b:
                if os.path.exists(b) and a.lower() != b.lower():
                    raise OSError("%s is there already" % b)
                os.rename(a, b)
                done.append((a, b))
    except OSError:
        for a, b in reversed(done):
            os.rename(b, a)
        raise


def copy_person(base, old, new):
    """A second person with the same measurements, corrections and designs; patterns and earlier versions stay with the first."""
    why = name_problem(base, new)
    if why:
        raise ValueError(why)
    write(file_of(base, new), read(file_of(base, old)))


def remove(base, name, patterns=False, to_bin=None):
    """The person into the recycle bin, with their earlier versions; patterns: their folder too."""
    import folders
    (to_bin or folders.to_bin)([p for p in (file_of(base, name), _folder(file_of(base, name))) + ((os.path.join(base, name),) if patterns else ()) if os.path.exists(p)])


def export_person(base, name, path):
    """One file with everything about a person but their patterns and photos: for another computer."""
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": FORMAT, "version": 1, "name": name, "person": read(file_of(base, name))}, f, indent=2)


DESIGNS = "Sewing Pattern Maker designs"
DESIGNS_TYPE = ".sewing-designs.json"


def export_designs(base, name, path):
    """A person's designs of garments and nothing about the person: no measurement, no name, no correction for how clothes fit them.
    -> the garments in it"""
    design = {g: d for g, d in (read(file_of(base, name)).get("design") or {}).items() if d}
    if not design:
        raise ValueError("%s has no design of their own yet" % name)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"format": DESIGNS, "version": 1, "design": design}, f, indent=2)
    return sorted(design)


def read_designs(path):
    """{garment: design} from such a file; ValueError with the reason when it is none."""
    if os.path.getsize(path) > MAX_IMPORT:
        raise ValueError("that is no file of designs: it is too large")
    try:
        got = read(path)
    except (ValueError, RecursionError) as ex:
        raise ValueError("that is no file of designs (%s)" % str(ex)[:120])
    if got.get("format") != DESIGNS:
        raise ValueError("that is no file of designs")
    if got.get("version") != 1:
        raise ValueError("it was made by a newer version of the app")
    design = got.get("design")
    if not isinstance(design, dict) or not design or not all(isinstance(g, str) and isinstance(d, dict) for g, d in design.items()):
        raise ValueError("its designs are not as the app writes them")
    return design


def import_person(path):
    """(name, data) from such a file, or from a plain person file. Only what the app itself writes is taken over; ValueError with the reason
    when it is no such file."""
    if os.path.getsize(path) > MAX_IMPORT:
        raise ValueError("that is no person file: it is too large")
    try:
        got = read(path)
    except (ValueError, RecursionError) as ex:
        raise ValueError("that is no person file (%s)" % str(ex)[:120])
    name = os.path.basename(path)
    if got.get("format") == DESIGNS:
        raise ValueError("it holds designs, not a person: use \"Designs from a file...\"")
    name = name[:-len(EXPORT_TYPE)] if name.lower().endswith(EXPORT_TYPE) else os.path.splitext(name)[0]
    if got.get("format") == FORMAT:
        if got.get("version") != 1:
            raise ValueError("it was made by a newer version of the app")
        name, got = got.get("name") or name, got.get("person")
    mine = {k for ks in OWNS.values() for k in ks}
    if not isinstance(got, dict) or not any(k in got for k in MEASURES):
        raise ValueError("that is no person file: there are no measurements in it")
    out = {}
    for k, v in got.items():
        if k in MEASURES:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 < v < 1e5:
                raise ValueError("%s is not a length: %s" % (fit.LABEL.get(k, k), str(v)[:40]))
        elif k not in mine and not (k.startswith("_") and isinstance(v, str)):
            continue
        elif k in WANTS and not isinstance(v, WANTS[k]):
            raise ValueError("\"%s\" is not as the app writes it" % k)
        out[k] = v
    return clean_name(name) or "Imported", out


WANTS = {k: dict for k in ("_second", "figure", "fit", "adjust", "pattern", "machine", "_checks", "design", "adjust_garment", "outfits", "sewn", "cloth")}
WANTS.update({"_estimated": list, "_measured": list, "_block": str, "_size": str, "_note": str})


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
        # the people themselves: another name, a copy, away, and to another computer
        app = os.path.join(home, "Sewing Patterns")
        os.makedirs(os.path.join(app, "people"))
        full = dict(base, design={"vest": {"current": "short", "versions": {"short": {"options": {"collar": "none"}}}}}, adjust={"rise": 5}, _block="plain",
                    sewn={"vest": [{"date": "2026-11-28", "fits": True}]})
        write(file_of(app, "Ann"), base)
        write(file_of(app, "Ann"), full)
        os.makedirs(os.path.join(app, "Ann", "vest", "print"))
        printed = os.path.join("vest", "print", "vest_letter.printed.json")
        with open(os.path.join(app, "Ann", printed), "w") as f:
            f.write("{}")
        rename(app, "Ann", "Anna-Lena")
        check(read(file_of(app, "Anna-Lena")) == full and len(earlier(file_of(app, "Anna-Lena"))) == 1 and os.path.exists(os.path.join(app, "Anna-Lena", printed))
              and not os.path.exists(os.path.join(app, "Ann")) and not os.path.exists(file_of(app, "Ann")),
              "another name: designs, earlier versions and prints go along")
        rename(app, "Anna-Lena", "anna-lena")
        check(os.listdir(os.path.join(app, "people")).count("anna-lena.json") == 1, "only another spelling of the same name")
        write(file_of(app, "Bo"), base)
        said = [name_problem(app, n, o) != "" for n, o in (("", None), ("Bo", None), ("bo", "anna-lena"), ("cache", None), ("NUL", None), ("anna-lena", None))]
        check(all(said) and not name_problem(app, "Cy") and clean_name(' A/n:n? .') == "Ann", "names that are taken, or that Windows or the app needs, are refused")
        if os.name == "nt":
            with open(os.path.join(app, "anna-lena", printed)):
                try:
                    rename(app, "anna-lena", "Dora")
                    held = False
                except OSError:
                    held = os.path.exists(file_of(app, "anna-lena")) and os.path.exists(os.path.join(app, "anna-lena", printed)) and not os.path.exists(file_of(app, "Dora"))
            check(held, "while one of their files is open somewhere, nothing is moved")
        copy_person(app, "anna-lena", "Eve")
        check(read(file_of(app, "Eve")) == full and not earlier(file_of(app, "Eve")), "a copy has the measurements, corrections and designs")
        out = os.path.join(home, "Eve" + EXPORT_TYPE)
        export_person(app, "Eve", out)
        shared = os.path.join(home, "shared" + DESIGNS_TYPE)
        write(file_of(app, "Des"), dict(full, design={"tee": {"len": 20}, "skirt": {}}))
        gs = export_designs(app, "Des", shared)
        with open(shared, encoding="utf-8") as f:
            text = f.read()
        refused = []
        for job in (lambda: import_person(shared), lambda: read_designs(out)):
            try:
                job()
            except ValueError as ex:
                refused.append(str(ex))
        check(gs == ["tee"] and read_designs(shared) == {"tee": {"len": 20}} and "Des" not in text and not any('"%s"' % k in text for k in MEASURES) and len(refused) == 2,
              "designs alone in a file: no name and no measurement in it, and it is not taken for a person")
        os.remove(file_of(app, "Des"))
        name, got = import_person(out)
        check((name, got) == ("Eve", full) and free_name(app, name) == "Eve (2)" and import_person(file_of(app, "Eve")) == ("Eve", full),
              "to a file and back, the same; the name gets a number where it is taken")
        bad, sly = 0, dict(full, evil={"x": 1}, _height="no shoes")
        for text in ("{ no", "[1]", '{"a": 1}', '{"chest": "wide"}', '{"chest": -5}', '{"chest": 1000, "design": 7}', '{"chest": 1000, "_estimated": {}}',
                     json.dumps({"format": FORMAT, "version": 2, "person": base})):
            with open(os.path.join(home, "x.json"), "w") as f:
                f.write(text)
            try:
                import_person(os.path.join(home, "x.json"))
            except ValueError:
                bad += 1
        with open(os.path.join(home, "x.json"), "w") as f:
            json.dump({"format": FORMAT, "version": 1, "name": "..\\..\\up", "person": sly}, f)
        name, got = import_person(os.path.join(home, "x.json"))
        check(bad == 8 and name == "up" and "evil" not in got and got["_height"] == "no shoes", "a file that is no person is refused (%d of 8), a name cannot lead elsewhere" % bad)
        binned = []
        remove(app, "Eve", to_bin=binned.extend)
        remove(app, "anna-lena", patterns=True, to_bin=binned.extend)
        check([os.path.relpath(p, app) for p in binned] == [os.path.join("people", "Eve.json"), os.path.join("people", "anna-lena.json"),
                                                            os.path.join("people", ".history", "anna-lena"), "anna-lena"],
              "away means the recycle bin; the patterns only when asked")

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
