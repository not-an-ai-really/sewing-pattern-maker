#!/usr/bin/env python3
"""
library_selftest.py - the pattern library (library.py): files added, found again under another name, moved, changed and taken out;
and patterns of each kind set up once, kept, and shown again as they were. In a folder of its own; nothing of the user's is read.
"""
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import numpy as np  # noqa: E402

import library  # noqa: E402

FORMATS = os.path.join(os.path.dirname(HERE), "tests", "formats")


def run():
    import pattern_io
    import pdfjoin
    import pdfjoin_selftest
    import pdfpattern
    import seamly_selftest
    import fit
    import wardrobe
    WOMAN = fit.numeric(wardrobe.load_measurements(os.path.join(os.path.dirname(HERE), "models", "womens_sample.json"))[0])
    ok, n = True, 0

    def check(cond, what):
        nonlocal ok, n
        ok &= bool(cond)
        n += 1
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    def why(job):
        try:
            job()
        except ValueError as ex:
            return str(ex)
        return ""
    with tempfile.TemporaryDirectory() as t:
        base, desk = os.path.join(t, "data"), os.path.join(t, "Schnittmuster é")
        os.makedirs(desk)
        L = library.Library(base)
        check(L.entries() == [] and not os.path.exists(base), "an empty library writes nothing")
        # ---- files
        a, svg = os.path.join(desk, "Ogden_Cami.pdf"), os.path.join(desk, "bag.svg")
        pdfpattern._test_pdf(a)
        shutil.copy(os.path.join(FORMATS, "inkscape_layers.svg"), svg)
        e, new = L.add(a, title="Ogden Cami", designer="True Bias", source="truebias.com/ogden", tags="top, Summer; top", licence="for my own use")
        check(new and e["title"] == "Ogden Cami" and e["tags"] == ["top", "Summer"] and not e["copied"] and L.state(e) == "", "a pattern is added where it is, with who made it, where it is from and its tags")
        twin = os.path.join(desk, "download (3).pdf")
        shutil.copy(a, twin)
        e2, new2 = L.add(twin)
        check(not new2 and e2["id"] == e["id"] and len(L.entries()) == 1, "the same file under another name is not added twice")
        s, _ = L.add(svg, copy=True, notes="for the beach")
        check(s["title"] == "bag" and s["copied"] and os.path.isfile(L.path(s)) and L.path(s).startswith(base), "a copy goes into the library's own folder")
        os.remove(svg)
        check(L.state(L.get(s["id"])) == "", "and is there when the first file is gone")
        check([q["id"] for q in L.entries("summer bias")] == [e["id"]] and L.entries("winter") == [] and [q["id"] for q in L.entries("BEACH")] == [s["id"]], "looked for by any of its words")
        check(why(lambda: L.add(os.path.join(desk, "x.docx"))) and why(lambda: L.add(os.path.join(desk, "none.pdf"))) and why(lambda: L.change(e["id"], colour="red")), "other files, missing files and unknown fields are refused")
        # ---- moved, changed, removed
        b = os.path.join(t, "moved.pdf")
        os.remove(twin)
        os.replace(a, b)
        check(L.state(L.get(e["id"])) == "gone", "a file that was moved is said to be gone")
        L.change(e["id"], setup=library.pdf_setup(["Size 12"], [0], 1))
        got, same = L.moved(e["id"], b)
        check(same and got["setup"] and L.state(got) == "", "it is shown where it is, and its setup stays")
        os.utime(b, (1e9, 1e9))
        check(L.state(L.get(e["id"])) == "", "another date alone is no change")
        pdfpattern._test_pdf(b, w_mm=500)
        check(L.state(L.get(e["id"])) == "changed", "other contents are")
        got, same = L.moved(e["id"], b)
        check(not same and got["setup"] is None and why(lambda: L.moved(e["id"], os.path.join(FORMATS, "picture_only.svg"))), "a newer file is set up anew, and another kind of file is refused")
        binned = []
        own = L.path(s)
        L.remove(s["id"], to_bin=binned.extend)
        L.remove(e["id"], to_bin=binned.extend)
        check(binned == [own] and os.path.exists(b) and L.entries() == [], "taken out: the library's copy goes to the bin, your own file is not touched")
        # ---- each kind, set up once and shown again
        same_items = lambda x, y: len(x) == len(y) > 0 and all(q[0].shape == r[0].shape and np.array_equal(q[0], r[0]) and q[1] == r[1] for q, r in zip(x, y))
        import keystone
        e, _ = L.add(b)
        L.change(e["id"], setup=library.pdf_setup(["Size 12"], [0], 1), used=True)
        kept = library.Library(base).get(e["id"])
        check(same_items(library.items(b, kept["setup"]), keystone.live_items([b], show=["Size 12"])) and
              not same_items(library.items(b, kept["setup"]), keystone.live_items([b])) and "Size 12" in library.words(kept["setup"]), "a PDF opens with the size chosen before (%s)" % library.words(kept["setup"]))
        check("no layer" in why(lambda: library.items(b, dict(kept["setup"], show=["Size 99"]))), "a layer that is not there now is said")
        home = os.path.join(t, "home.pdf")
        pdfjoin_selftest.cut_up(home, pdfjoin_selftest.pieces("skirt"))
        P = pdfjoin.propose(home).changed(step=None)
        P = P.changed(step=(P.step[0] + 1.5, P.step[1]))                  # put right by hand
        setup = json.loads(json.dumps(library.join_setup(P, None)))
        Q = pdfjoin.restore(home, setup["plan"])
        check(Q.cells == P.cells and np.allclose(Q.step, P.step) and np.allclose(Q.start, P.start) and Q.order == P.order and "before" in Q.how, "a joined pattern lies as it was put right by hand (%d pages)" % len(P.cells))
        check(same_items(library.items(home, setup), pdfjoin.items(P)), "and shows the same sheet")
        check("other pages" in why(lambda: pdfjoin.restore(b, setup["plan"])) or "no pages" in why(lambda: pdfjoin.restore(b, setup["plan"])), "on a file with other pages it is refused")
        f = os.path.join(FORMATS, "sizes_in_layers.svg")
        D = pattern_io.read(f)
        names = [q[0] for q in D.layers()]
        opts = dict(mm=30.0, layers=names[:1], roles={}, lines="auto", allowance=12.0)
        R = pattern_io.build(D, **opts)
        setup = dict(kind="pieces", options=opts, off=[R.pieces[0]["name"]] if len(R.pieces) > 1 else [])
        R2, left = library.result(f, json.loads(json.dumps(setup)))
        check([d["name"] for d in R2.pieces] == [d["name"] for d in R.pieces] and len(left) == len(R.pieces) - len(setup["off"]) and
              np.allclose(R2.pieces[-1]["seam"], R.pieces[-1]["seam"]), "a drawing opens with its scale, layer and allowance (%s)" % library.words(setup))
        check("none of the pieces" in why(lambda: library.result(f, dict(setup, off=[d["name"] for d in R.pieces]))), "nothing left is said")
        v = os.path.join(t, "skirt.val")
        with open(v, "w", encoding="utf-8") as fh:
            fh.write(seamly_selftest.skirt("0.6.8", "new"))
        needs = pattern_io.read(v, source=WOMAN).pattern.needs
        setup = dict(kind="pieces", source="person", at={}, typed={}, options=dict(mm=None, layers=None, roles={}, lines="auto", allowance=None), off=[])
        R1, _l = library.result(v, setup, person=("Ann", WOMAN))
        R2, _l = library.result(v, setup, person=("Eve", dict(WOMAN, seat=WOMAN["seat"] + 100)))
        wide = lambda R_: max(np.ptp(np.asarray(d["seam"]), axis=0)[0] for d in R_.pieces)
        check(needs and wide(R2) > wide(R1) + 5, "a Seamly pattern is drafted for whoever is open now (%.0f and %.0f mm wide)" % (wide(R1), wide(R2)))
        check("choose a person" in why(lambda: library.result(v, setup)) and "Ann" not in json.dumps(setup), "without a person it says so, and nobody's measurements are kept")
        # ---- the list itself
        check(library.web("truebias.com/ogden") == "https://truebias.com/ogden" and library.web("http://a.b/c") == "http://a.b/c" and
              not any(library.web(q) for q in ("file:///c:/x.exe", "javascript:alert(1)", "C:\\x.exe", "calc.exe:1", "a b.com", "", None, "ftp://a.b", "\\\\srv\\x")), "only web addresses open in the browser")
        with open(os.path.join(os.path.dirname(HERE), "docs", "open_pattern_resources.md"), encoding="utf-8") as fh:
            known = fh.read()
        check(all(library.web(u) == u and u in known for _t, u, _w in library.ELSEWHERE), "every link in Help is in the reviewed list")
        with open(L.file, "w") as fh:
            fh.write('{"version": 1, "patterns": [')
        L2 = library.Library(base)
        check(L2.entries() == [] and "put aside" in L2.said and any(q.startswith("library unreadable") for q in os.listdir(L2.folder)), "a damaged list is put aside, not written over")
        with open(L.file, "w") as fh:
            json.dump(dict(version=99, patterns=[]), fh)
        check("newer version" in why(L2.entries) and "newer version" in why(lambda: L2.add(b)), "a list of a newer app is left alone")
    print("PATTERN LIBRARY %s (%d checks)" % ("PASS" if ok else "FAIL", n))
    return 0 if ok else 1


def main():
    return run()


if __name__ == "__main__":
    sys.exit(main())
