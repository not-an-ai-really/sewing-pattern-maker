#!/usr/bin/env python3
"""
library.py - the patterns that came from elsewhere, and how each one was set up (IMPROVEMENTS.md, 61).

A bought or downloaded pattern (PDF, SVG, DXF, Seamly, Valentina) is shown once with its size, pages or scale chosen. The library keeps
that, so it opens the next time as it was left. It notes who made it, where it is from, what its licence says, the fabric and the tags.

    L = Library(base)                     base: the app's data folder; everything is in  <base>\\library\\library.json
    L.add(path, copy=False, title=...)    -> (entry, is it new); the same file twice is one entry (by its contents, not its name)
    L.change(id, setup=..., notes=...)    L.remove(id)    L.entries("words to look for")
    L.path(entry), L.state(entry)         where the file is; "" (there), "gone" or "changed"
    items(path, setup, person)            what the projector shows (keystone.LiveModel), set up as it was kept

A file stays where it is; copy=True puts a copy into  <base>\\library\\files.  Nothing is sent anywhere or fetched. The library never
goes into a shared project (share.py): a pattern somebody else made is not ours to pass on.

    python tools\\library.py [--base FOLDER] list [WORDS]
    python tools\\library.py --selftest
"""
import argparse
import datetime
import hashlib
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

VERSION = 1
KINDS = (".pdf", ".svg", ".dxf", ".sm2d", ".val")
WORDS = ("title", "designer", "source", "licence", "fabric", "notes")          # what is typed: one text each
LONGEST = 4000


# places to find patterns and tools (docs/open_pattern_resources.md has more, with their licences); a link is no permission to pass files on
ELSEWHERE = (
    ("FreeSewing", "https://freesewing.eu/", "Free designs drafted for your measurements in the browser. Take the measurements there from here (the menu beside the person: "
     "\"Measurements for another program\", .json), save the pattern as SVG, and show it here."),
    ("Seamly2D", "https://github.com/seamly/Seamly2D", "Free pattern-drawing program. Its patterns (.sm2d, .val) open here and are drafted for whoever is open."),
    ("Pattern Projector", "https://github.com/Pattern-Projector/pattern-projector", "A free projector page for the browser: good to have on a phone or another computer."),
    ("Open pattern projects", "https://github.com/topics/sewing-patterns", "Small open projects with pattern files. Read the licence of each: where there is none, it is not yours to pass on."),
    ("GarmentCode", "https://github.com/maria-korosteleva/GarmentCode", "Sewing patterns written as programs, from a university. For those who like to try things."),
)


class LibraryError(ValueError):
    """Why something cannot be done, in words."""


def sha_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for part in iter(lambda: f.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def web(address):
    """An address that may be opened in the browser, or "": only http and https (a file or a program is not a source)."""
    t = str(address or "").strip()
    if t and "://" not in t and "." in t.split("/")[0] and " " not in t and ":" not in t.split("/")[0]:
        t = "https://" + t
    return t if t.lower().startswith(("http://", "https://")) and " " not in t and len(t) < 2000 else ""


def _clean(kw):
    out = {}
    for k, v in kw.items():
        if k in WORDS:
            out[k] = str(v or "").strip()[:LONGEST]
        elif k == "tags":
            v = v.replace(";", ",").split(",") if isinstance(v, str) else v or []
            out[k] = list(dict.fromkeys(t for t in (str(q).strip()[:60] for q in v) if t))[:30]
        elif k == "setup":
            out[k] = json.loads(json.dumps(v)) if v else None
        else:
            raise LibraryError("the library has no %r" % k)
    return out


class Library:
    def __init__(self, base):
        self.folder = os.path.join(base, "library")
        self.file = os.path.join(self.folder, "library.json")
        self.said = ""                                         # what was wrong with the list when it was read

    # ---- the list, read and written whole
    def _read(self):
        if not os.path.exists(self.file):
            return []
        try:
            with open(self.file, encoding="utf-8") as f:
                got = json.load(f)
            if got.get("version", 1) > VERSION:
                raise LibraryError("the library was written by a newer version of the app")
            return [e for e in got["patterns"] if isinstance(e, dict) and e.get("id") and e.get("file")]
        except LibraryError:
            raise
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            aside = os.path.join(self.folder, "library unreadable %s.json" % datetime.datetime.now().strftime("%Y-%m-%d %H.%M.%S"))
            os.replace(self.file, aside)                       # (never written over: somebody may still read it)
            self.said = "The library's list could not be read. It was put aside as %s, and a new one begun." % os.path.basename(aside)
            return []

    def _write(self, entries):
        os.makedirs(self.folder, exist_ok=True)
        tmp = self.file + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(version=VERSION, patterns=entries), f, indent=1, ensure_ascii=False)
        os.replace(tmp, self.file)

    def entries(self, words=""):
        """The patterns, the one used last first; words: only those that have every one of them somewhere."""
        words = str(words or "").lower().split()
        has = lambda e: " ".join([str(e.get(k) or "") for k in WORDS] + list(e.get("tags") or []) + [os.path.basename(e["file"])]).lower()
        return sorted((e for e in self._read() if all(w in has(e) for w in words)), key=lambda e: e.get("used") or e.get("added") or "", reverse=True)

    def get(self, id):
        return next((e for e in self._read() if e["id"] == id), None)

    def path(self, e):
        return os.path.join(self.folder, e["file"]) if e.get("copied") else e["file"]

    def state(self, e):
        """"" when the file is there as it was, "gone", or "changed" (another size or date, and other contents)."""
        try:
            now = os.stat(self.path(e))
        except OSError:
            return "gone"
        if (now.st_size, now.st_mtime_ns) == (e.get("size"), e.get("time")):
            return ""
        try:
            return "" if sha_of(self.path(e)) == e.get("sha") else "changed"
        except OSError:
            return "gone"

    def find(self, path):
        """The entry of this file: the same place, or the same contents under another name."""
        path = os.path.abspath(path)
        es = self._read()
        same = next((e for e in es if os.path.normcase(os.path.abspath(self.path(e))) == os.path.normcase(path)), None)
        if same is not None:
            return same
        try:
            size = os.path.getsize(path)
            if not any(e.get("size") == size for e in es):
                return None
            sha = sha_of(path)
        except OSError:
            return None
        return next((e for e in es if e.get("sha") == sha), None)

    def _facts(self, path):
        st = os.stat(path)
        return dict(sha=sha_of(path), size=st.st_size, time=st.st_mtime_ns)

    def add(self, path, copy=False, **kw):
        """A pattern file into the library. -> (its entry, True when it was not in it yet)"""
        path = os.path.abspath(path)
        if os.path.splitext(path)[1].lower() not in KINDS:
            raise LibraryError("a pattern is a file of one of these kinds: %s" % ", ".join(KINDS))
        if not os.path.isfile(path):
            raise LibraryError("there is no file %s" % path)
        new = _clean(kw)
        old = self.find(path)
        if old is not None:
            return (self.change(old["id"], **new) if new else old), False
        facts = self._facts(path)
        title = os.path.splitext(os.path.basename(path))[0].replace("_", " ").strip()
        now = datetime.datetime.now().isoformat(timespec="seconds")
        es = self._read()
        have = {e["id"] for e in es}
        e = dict(id=next(i for i in (facts["sha"][:n] for n in (12, 16, 24, 64)) if i not in have), title=title, file=path, copied=False, added=now, used=now, setup=None, tags=[], **facts)
        e.update((k, v) for k, v in new.items() if v or k != "title")
        if copy:
            e.update(self._copy(path))
        self._write(es + [e])
        return e, True

    def _copy(self, path):
        to = os.path.join(self.folder, "files")
        os.makedirs(to, exist_ok=True)
        stem, ext = os.path.splitext(os.path.basename(path))
        name = next(n for n in [stem + ext] + ["%s (%d)%s" % (stem, k, ext) for k in range(2, 10000)] if not os.path.exists(os.path.join(to, n)))
        shutil.copy2(path, os.path.join(to, name))
        return dict(file=os.path.join("files", name), copied=True, time=os.stat(os.path.join(to, name)).st_mtime_ns)

    def change(self, id, used=False, **kw):
        new, es = _clean(kw), self._read()
        e = next((e for e in es if e["id"] == id), None)
        if e is None:
            raise LibraryError("this pattern is not in the library any more")
        if "title" in new and not new["title"]:
            new.pop("title")
        was = dict(e)
        e.update(new)
        if used:
            e["used"] = datetime.datetime.now().isoformat(timespec="seconds")
        if e != was:
            self._write(es)
        return e

    def keep_copy(self, id):
        """A copy of the file into the library's own folder, for one that is in a folder that gets tidied up."""
        es = self._read()
        e = next((e for e in es if e["id"] == id), None)
        if e is None or e.get("copied"):
            return e
        if self.state(e) == "gone":
            raise LibraryError("the file is not there any more")
        e.update(self._copy(self.path(e)))
        self._write(es)
        return e

    def moved(self, id, path):
        """The file was moved, or there is a newer one: this is it. -> (the entry, is it the same as before)"""
        es = self._read()
        e = next((e for e in es if e["id"] == id), None)
        if e is None:
            raise LibraryError("this pattern is not in the library any more")
        if os.path.splitext(path)[1].lower() != os.path.splitext(e["file"])[1].lower():
            raise LibraryError("the pattern was a %s file" % os.path.splitext(e["file"])[1])
        facts = self._facts(path)
        same = facts["sha"] == e.get("sha")
        e.update(facts, file=os.path.abspath(path), copied=False)
        if not same:
            e["setup"] = None                                  # (another file: its pages and layers may be others)
        self._write(es)
        return e, same

    def remove(self, id, to_bin=None):
        """Out of the list. A copy the library made goes to the recycle bin; the user's own file is not touched."""
        es = self._read()
        e = next((e for e in es if e["id"] == id), None)
        if e is None:
            return
        self._write([q for q in es if q["id"] != id])
        if e.get("copied") and os.path.exists(self.path(e)):
            if to_bin is None:
                from folders import to_bin
            to_bin([self.path(e)])


# ------------------------------------------------------------------ how a pattern was set up

def pdf_setup(show, pages, n):
    """pages: the numbers from 0 of those shown; n: how many the file has."""
    import pdfjoin
    return dict(kind="pdf", show=show, pages="all" if list(pages) == list(range(n)) else pdfjoin._say_pages(pages))


def join_setup(P, show):
    import pdfjoin
    return dict(kind="join", show=show, plan=pdfjoin.saved(P))


def words(setup, unit="mm"):
    """A setup in a few words."""
    if not setup:
        return "not set up yet"
    out = []
    if setup.get("kind") in ("pdf", "join"):
        if setup.get("show") is not None:
            out.append("shows %s" % (", ".join(setup["show"]) or "no layer"))
        if setup["kind"] == "join":
            out.append("%d pages joined into one sheet" % len(setup["plan"]["cells"]))
        else:
            out.append("all pages" if setup.get("pages") in (None, "all") else "pages %s" % setup["pages"])
    else:
        import lengths
        o = setup.get("options") or {}
        if setup.get("source") == "person":
            out.append("drafted for whoever is open")
        elif setup.get("source"):
            out.append("drafted from %s" % os.path.basename(setup["source"]))
        if o.get("layers") is not None:
            out.append("layers %s" % ", ".join(n or "without a name" for n in o["layers"]))
        if o.get("mm"):
            out.append("one unit is %g mm" % o["mm"])
        if o.get("allowance") is not None:
            out.append("seam allowance %s %s" % (lengths.show(o["allowance"], unit), unit))
        if setup.get("off"):
            out.append("without %s" % ", ".join(setup["off"]))
    return "; ".join(out) or "as the file has it"


def result(path, setup, person=None):
    """The pieces of an SVG, DXF or Seamly pattern as they were set up: (pattern_io.Result, the names of those that were left in)."""
    import pattern_io
    kw = {}
    if os.path.splitext(path)[1].lower() in (".val", ".sm2d"):
        source = setup.get("source")
        if source == "person":
            if not person:
                raise LibraryError("this pattern is drafted from measurements: choose a person first")
            source = dict(person[1], _size=person[0])
        kw = dict(source=source, at=dict(setup.get("at") or {}), more=dict(setup.get("typed") or {}))
    R = pattern_io.build(pattern_io.read(path, **kw), **(setup.get("options") or {}))
    left = [d["name"] for d in R.pieces if d["name"] not in (setup.get("off") or ())]
    if not left:
        raise LibraryError("none of the pieces that were chosen is in the file now; set it up again")
    return R, left


def items(path, setup, person=None):
    """What the projector shows of it (keystone.LiveModel), set up as it was kept."""
    if not setup:
        raise LibraryError("this pattern is not set up yet")
    if setup.get("kind") == "join":
        import pdfjoin
        return pdfjoin.items(pdfjoin.restore(path, setup["plan"], setup.get("show")), setup.get("show"))
    if setup.get("kind") == "pdf":
        import keystone
        import pdfpattern
        have = {n for n, _on in pdfpattern.layers(path)}
        gone = [n for n in setup.get("show") or () if n not in have]
        if gone:
            raise LibraryError("the file has no layer %s now; set it up again" % ", ".join(gone))
        return keystone.live_items([path], show=setup.get("show"), pages=None if setup.get("pages") in (None, "all") else setup["pages"])
    import pattern_io
    R, left = result(path, setup, person)
    return pattern_io.items(R, only=set(left))


def main(argv=None):
    ap = argparse.ArgumentParser(description="The patterns from elsewhere, and how each was set up.")
    ap.add_argument("--base", default=None, help="the app's data folder (default: Documents/Sewing Patterns)")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("what", nargs="?", choices=["list"], default="list")
    ap.add_argument("words", nargs="*")
    args = ap.parse_args(argv)
    if args.selftest:
        import library_selftest
        return library_selftest.main()
    if args.base is None:
        import folders
        args.base = folders.base()
    L = Library(args.base)
    es = L.entries(" ".join(args.words))
    for e in es:
        print("%s%s\n    %s\n    %s%s" % (e["title"], " (%s)" % e["designer"] if e.get("designer") else "", L.path(e), words(e.get("setup")),
                                         {"gone": "; THE FILE IS NOT THERE", "changed": "; the file is another one now"}.get(L.state(e), "")))
    print("%d pattern%s" % (len(es), "" if len(es) == 1 else "s"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
