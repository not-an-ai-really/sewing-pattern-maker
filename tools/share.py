#!/usr/bin/env python3
"""
share.py - a design in one file for a friend: a .spm project (IMPROVEMENTS.md, 61).

    make(path, data, ["tee"], title="Summer tee", notes="...")    -> what is in it, in words
    P = read(path)          P.garments {key: dict(design, trust, words, preview)}, P.title, P.notes, P.said (what to know first)
    P.trial(key, data)      the design drafted for somebody's measurements: what does not work out (a list of words, empty when it does)
    P.into(data, keys)      a copy of a person's data with the designs in it

A .spm is a zip file: project.json, READ ME.txt, a picture of each garment and, only when asked for, the PDFs. Body measurements, names,
fit corrections, photos and notes about fittings are NOT in it. The picture is drawn on a standard body for that reason. The PDFs of a
person show their sizes; files= is for those who know that. Patterns from elsewhere (library.py) are never put in.

Reading one trusts nothing: only the files named above are looked at, their sizes are limited, nothing is unpacked by a name the file
gives, and a design is drafted once before it is offered.

    python tools\\share.py show FILE.spm
    python tools\\share.py --selftest
"""
import argparse
import datetime
import io
import json
import os
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import trust
from version import APP_VERSION

FORMAT = "Sewing Pattern Maker project"
VERSION = 1                       # raised when an older app could not read the file; MIGRATE says how an older file becomes a newer one
MIGRATE = {}                      # {version: function(project) -> the project one version on}
TYPE = ".spm"
MAX_FILE, MAX_JSON, MAX_PICTURE, MAX_PDF, MAX_FILES = 300 << 20, 20 << 20, 5 << 20, 150 << 20, 100


class ShareError(ValueError):
    """Why a project cannot be made or read, in words."""


def _standard(garment):
    """A body that is nobody's, to draw a design on."""
    import fit
    import wardrobe
    return fit.standard_body("women", "US 8", 1680) if wardrobe.has_womens([garment]) else fit.standard_body("men", "M", 1780)


def _draft(garment, design, body, style=None):
    """The garment with a design, for a body."""
    import fit
    import wardrobe
    raw = {k: v for k, v in dict(body).items() if k not in ("design", "sewn", "outfits", "cloth")}
    if design:
        raw["design"] = {garment: design}
    return wardrobe.build_garment(garment, raw, fit.numeric(raw), style)


def _picture(G):
    import tempfile

    import preview
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "p.png")
        preview.sketch_png(G, p, px=(640, 400))
        with open(p, "rb") as f:
            return f.read()


def _tried(data, garment):
    """What the sender knows of it: how often it was sewn, never who by or what was seen."""
    import design
    import fit
    t = trust.of(data, garment, code=fit.measurement_code(design.stamp_cfg(data, garment)))
    return dict(sewn=t["own"], fitted=t["fits"], muslin=t["muslin"], unchanged=t["same"])


def _tried_words(garment, t):
    n = int(t.get("sewn") or 0)
    if n:
        return "The sender has sewn it %s%s%s. On you it is not tested: sew a muslin first." % (
            "once" if n == 1 else "%d times" % n, " and it fitted them" if t.get("fitted") else "", "; the design has changed since" if t.get("unchanged") is False else "")
    return "Nobody has sewn this design yet. Sew a muslin first."


READ_ME = """%s

This is a project of the Sewing Pattern Maker, version %s. Open the app, choose who the clothes are for, and choose
"Open a shared project..." in the menu beside the person's name. The pattern is then drafted for your measurements.

%s

What is not in it: the sender's measurements, name, fit corrections, photos and notes about fittings.%s
"""


def make(path, data, garments, title="", notes="", files=None):
    """Write a project. files: {garment: [PDF paths]} to put in too (they show the sizes of the person they are for). -> [words]"""
    import fit
    garments = [g for g in dict.fromkeys(garments)]
    if not garments:
        raise ShareError("choose at least one garment")
    out, said, pictures = {}, [], {}
    for g in garments:
        d = (data.get("design") or {}).get(g) or {}
        try:
            style = fit.style_for(data, g)
            G = _draft(g, d, _standard(g), style)
        except (ValueError, KeyError, ArithmeticError) as ex:
            raise ShareError("the %s cannot be drafted on a standard body: %s" % (g.replace("_", " "), ex))
        pictures[g] = _picture(G)
        made = sum(1 for pc in G.pieces if getattr(pc, "custom", False))
        out[g] = dict(design=d, tried=_tried(data, g), drawn=made, style=style)
        said.append("%s: %s%s" % (g.replace("_", " "), "as drafted" if not d else "your design", ", %d piece%s drawn by hand keep the size they were drawn in" % (
            made, "" if made == 1 else "s") if made else ""))
    pdfs = []
    for g, ps in (files or {}).items():
        for p in ps if g in out else ():
            if not p.lower().endswith(".pdf"):
                raise ShareError("only PDFs can go into a project")
            pdfs.append(("files/%s/%s" % (g, re.sub(r"[^\w .()-]", "_", os.path.basename(p))), p))
    project = dict(format=FORMAT, version=VERSION, app=APP_VERSION, made=datetime.date.today().isoformat(), title=str(title or "").strip()[:200] or
                   ", ".join(g.replace("_", " ") for g in garments), notes=str(notes or "").strip()[:4000], garments=out, files=[n for n, _p in pdfs])
    tmp = path + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("project.json", json.dumps(project, indent=1, ensure_ascii=False))
            z.writestr("READ ME.txt", (READ_ME % (project["title"], APP_VERSION, "\n".join("%s: %s" % (g.replace("_", " ").capitalize(), _tried_words(g, out[g]["tried"])) for g in out),
                                                  "\nThe PDFs in it were made for the sender: they show the sender's sizes." if pdfs else "")).replace("\n", "\r\n"))
            for g, png in pictures.items():
                z.writestr("preview/%s.png" % g, png)
            for n, p in pdfs:
                z.write(p, n)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return said + (["with %d PDF%s, which show the sizes of the person they were made for" % (len(pdfs), "" if len(pdfs) == 1 else "s")] if pdfs else [])


def _number(v):
    return tuple(int(q) for q in re.findall(r"\d+", str(v))[:4])


class Project:
    def __init__(self, path):
        self.path, self.said = path, []
        try:
            if os.path.getsize(path) > MAX_FILE:
                raise ShareError("the file is too large for a project")
            with zipfile.ZipFile(path) as z:
                self._names = {i.filename: i for i in z.infolist()[:MAX_FILES * 4]}
                got = json.loads(self._get(z, "project.json", MAX_JSON).decode("utf-8"))
                if not isinstance(got, dict) or got.get("format") != FORMAT:
                    raise ShareError("this is no project of the Sewing Pattern Maker")
                v = got.get("version")
                if not isinstance(v, int) or v > VERSION:
                    raise ShareError("it was made by a newer version of the app (%s; this one is %s): update the app to open it" % (str(got.get("app"))[:20], APP_VERSION))
                while v < VERSION:
                    got = MIGRATE[v](got)
                    v += 1
                self._read(z, got)
        except ShareError:
            raise
        except (OSError, zipfile.BadZipFile, KeyError, ValueError, RecursionError, NotImplementedError, RuntimeError, EOFError) as ex:
            raise ShareError("this file cannot be read as a project (%s)" % (str(ex)[:120] or type(ex).__name__))

    def _get(self, z, name, most):
        """One file out of the zip, no further than `most` bytes whatever its header says."""
        i = self._names.get(name)
        if i is None:
            raise ShareError("there is no %s in it" % name)
        with z.open(i) as f:
            b = f.read(most + 1)
        if len(b) > most:
            raise ShareError("%s in it is too large" % name)
        return b

    def _read(self, z, got):
        import fit
        import wardrobe
        text = lambda k, n: re.sub(r"[^\S\n]+", " ", str(got.get(k) or ""))[:n].strip()
        self.title, self.notes, self.app, self.made = text("title", 200) or "A project", text("notes", 4000), text("app", 20), text("made", 20)
        self.garments, self.files = {}, []
        gs = got.get("garments")
        if not isinstance(gs, dict) or not gs:
            raise ShareError("there is no garment in it")
        if _number(self.app) > _number(APP_VERSION):
            self.said.append("It was made with a newer version of the app (%s; this one is %s): something in the design may be missing here." % (self.app, APP_VERSION))
        for g, e in list(gs.items())[:MAX_FILES]:
            if g not in wardrobe.BUILDERS and g != "custom":
                self.said.append("This version of the app has no garment \"%s\": it is left out." % str(g)[:40])
                continue
            if not isinstance(e, dict) or not isinstance(e.get("design"), dict):
                raise ShareError("its designs are not as the app writes them")
            t = e.get("tried") if isinstance(e.get("tried"), dict) else {}
            t = dict(sewn=t["sewn"] if type(t.get("sewn")) is int and 0 <= t["sewn"] < 1000 else 0, fitted=t.get("fitted") is True, unchanged=t.get("unchanged"))
            try:
                png = self._get(z, "preview/%s.png" % g, MAX_PICTURE)
                png = png if png.startswith(b"\x89PNG") else None
            except ShareError:
                png = None
            self.garments[g] = dict(design=e["design"], tried=t, words=_tried_words(g, t), preview=png, style=e["style"] if e.get("style") in fit.FIT_STYLES else "regular", drawn=e.get("drawn") if type(e.get("drawn")) is int else 0)
        if not self.garments:
            raise ShareError("none of its garments is in this version of the app")
        self.files = [n for n in self._names if re.fullmatch(r"files/[a-z_]+/[\w .()-]+\.pdf", n) and ".." not in n][:MAX_FILES]
        if self.files:
            self.said.append("%d PDF%s in it %s made for the sender's body, not for yours. Make your own patterns from the design." % (
                len(self.files), "" if len(self.files) == 1 else "s", "was" if len(self.files) == 1 else "were"))

    def picture(self, g):
        """The garment's picture (PIL), or None; one that is not what it says is no picture."""
        from PIL import Image
        try:
            im = Image.open(io.BytesIO(self.garments[g]["preview"]), formats=["PNG"])
            if im.size[0] * im.size[1] > 4000 * 4000:
                return None
            return im.convert("RGB")
        except Exception:                                          # noqa: BLE001 - whatever a strange file does: no picture
            return None

    def trial(self, g, data=None):
        """The design drafted for a person's measurements (without: a standard body). -> what does not work out, in words"""
        try:
            G = _draft(g, self.garments[g]["design"], data if data else _standard(g))
        except Exception as ex:                                    # noqa: BLE001 - a design from elsewhere may break a builder in any way
            return ["it cannot be drafted: %s" % (str(ex)[:200] or type(ex).__name__)]
        return ["%s does not match" % c for c in trust.failed(G)]

    def into(self, data, garments=None):
        """A copy of a person's data with the designs of these garments in place of their own."""
        out = json.loads(json.dumps(data))
        for g in garments if garments is not None else self.garments:
            d = json.loads(json.dumps(self.garments[g]["design"]))
            if d:
                out.setdefault("design", {})[g] = d
            else:
                (out.get("design") or {}).pop(g, None)
        return out

    def save_files(self, folder):
        """The PDFs into a folder, under names of our own making. -> the paths"""
        out = []
        with zipfile.ZipFile(self.path) as z:
            for n in self.files:
                b = self._get(z, n, MAX_PDF)
                if not b.startswith(b"%PDF"):
                    continue
                _f, g, name = n.split("/")
                p = os.path.join(folder, "%s - %s" % (g, name))
                k = 2
                while os.path.exists(p):
                    p = os.path.join(folder, "%s - %s (%d).pdf" % (g, name[:-4], k))
                    k += 1
                with open(p, "wb") as f:
                    f.write(b)
                out.append(p)
        return out


def hand_over(data, other, garments):
    """A copy of another person's data with these designs of the first person in it, and nothing else of theirs."""
    out = json.loads(json.dumps(other))
    for g in garments:
        d = json.loads(json.dumps((data.get("design") or {}).get(g) or {}))
        if d:
            out.setdefault("design", {})[g] = d
        else:
            (out.get("design") or {}).pop(g, None)
    return out


def drawn(data, garment):
    """How many pieces of a design were drawn by hand (they do not follow anybody's measurements)."""
    d = ((data.get("design") or {}).get(garment) or {})
    kept = [v.get("freeform") for v in [d, *(v for v in (d.get("versions") or {}).values() if isinstance(v, dict))] if isinstance(v, dict) and v.get("freeform")]
    return max([len(f.get("pieces") or []) for f in kept if isinstance(f, dict)] or [0])


def trial_for(data, other, garment):
    """One person's design drafted from another's measurements. -> what does not work out, in words"""
    import fit
    import needs
    import wardrobe
    new = hand_over(data, other, [garment])
    lack = needs.missing(new, garment)
    if lack:
        said = needs.names(lack)
        return ["not measured yet: %s" % (said if isinstance(said, str) else ", ".join(said))]
    try:
        fit.validate_measurements(new, "mm", women=wardrobe.has_womens([garment]) or None, needed=needs.needed(new, [garment]))
    except fit.MeasurementError as ex:
        return [" ".join(str(q)[len("ERROR: "):] for q in fit.report(ex.issues) if str(q).startswith("ERROR: ")) or "the measurements cannot be right"]
    try:
        G = _draft(garment, (new.get("design") or {}).get(garment) or {}, new)
    except Exception as ex:                                        # noqa: BLE001 - said, not hidden
        return ["it cannot be drafted: %s" % (str(ex)[:200] or type(ex).__name__)]
    return ["%s does not match" % c for c in trust.failed(G)]


def read(path):
    return Project(path)


def main(argv=None):
    ap = argparse.ArgumentParser(description="A design in one file for a friend, without anybody's measurements.")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("what", nargs="?", choices=["show"])
    ap.add_argument("file", nargs="?")
    args = ap.parse_args(argv)
    if args.selftest:
        import share_selftest
        return share_selftest.main()
    if not args.file:
        ap.error("show FILE.spm")
    try:
        P = read(args.file)
    except ShareError as ex:
        raise SystemExit("%s" % ex)
    print("%s (made %s with version %s)\n%s" % (P.title, P.made or "?", P.app or "?", P.notes))
    for g, e in P.garments.items():
        print("  %s: %s" % (g, e["words"]))
    print("\n".join(P.said))
    return 0


if __name__ == "__main__":
    sys.exit(main())
