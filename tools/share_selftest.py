#!/usr/bin/env python3
"""
share_selftest.py - a design in a .spm project (share.py): nothing about the person is in it, a friend's own measurements are used, and
files that are damaged, too new, too large or made to do harm are refused in words.
"""
import copy
import json
import os
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import share  # noqa: E402


def run():
    import design
    import fit
    import freeform
    import people
    import sewn
    import wardrobe
    ok, n = True, 0

    def check(cond, what):
        nonlocal ok, n
        ok &= bool(cond)
        n += 1
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what))

    def why(job):
        try:
            job()
        except share.ShareError as ex:
            return str(ex)
        return ""
    models = os.path.join(os.path.dirname(HERE), "models")
    anna, _ = wardrobe.load_measurements(os.path.join(models, "womens_sample.json"))
    ben, _ = wardrobe.load_measurements(os.path.join(models, "mens_sample.json"))
    # a person with everything a person can have, each with a word or a number to be found again
    anna = dict(anna, _note="SECRETNOTE", chest=923.4567, adjust={"shoulder_slope": 7.7531}, adjust_garment={"tee": {"top_length": 11.1357}},
                figure={"photo": "SECRETPHOTO.jpg"}, outfits={"SECRETOUTFIT": {"wear": ["tee"]}}, cloth={"tee": "SECRETCLOTH"})
    anna = sewn.record(anna, "tee", {"date": "2026-11-20", "notes": "SECRETFIT", "photo": "SECRETBACK.jpg", "fabric": "SECRETFABRIC", "fits": True})
    ff = freeform.add_piece(freeform.empty(), freeform.new_piece("PATCH", [[0, 0], [120, 0], [120, 90], [0, 90]]))
    design.store(anna, "tee", {"sleeves": "long"}, [], version="with a patch", freeform=ff)
    design.store(anna, "skirt", {}, [])
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, "Summer tee.spm")
        said = share.make(p, anna, ["tee", "skirt"], title="Summer tee ☀", notes="Use a light jersey.")
        with zipfile.ZipFile(p) as z:
            names = sorted(z.namelist())
            text = b"\n".join(z.read(q) for q in names if not q.endswith(".png")).decode("utf-8")
        check(names == ["READ ME.txt", "preview/skirt.png", "preview/tee.png", "project.json"], "a project holds the designs, a picture of each and a page to read")
        body = [k for k in people.MEASURES if '"%s"' % k in text]
        found = [w for w in ("SECRET", "923.4", "7.753", "11.13", "anna", "Anna", "Sample") if w in text]
        check(not body and not found, "no measurement, name, correction, photo or note of the person is in it %s" % (body + found or ""))
        P = share.read(p)
        check(P.title == "Summer tee ☀" and P.notes == "Use a light jersey." and set(P.garments) == {"tee", "skirt"} and not P.said, "it is read back with its title and notes")
        check("once and it fitted them" in P.garments["tee"]["words"] and "On you it is not tested" in P.garments["tee"]["words"] and "Nobody has sewn" in P.garments["skirt"]["words"], P.garments["tee"]["words"])
        check(P.garments["tee"]["drawn"] == 1 and any("keep the size" in s for s in said) and P.picture("tee").size[0] > 300, "pieces drawn by hand are named, for they do not follow the body")
        # ---- on a friend's body
        G = lambda who, g: wardrobe.build_garment(g, who, fit.numeric(who))
        new = P.into(ben, ["tee"])
        size = lambda G_, name: max(q[0] for pc in G_.pieces if pc.name == name for q in pc.seam) - min(q[0] for pc in G_.pieces if pc.name == name for q in pc.seam)
        check(P.trial("tee", ben) == [] and "PATCH" in [pc.name for pc in G(new, "tee").pieces] and {k: v for k, v in new.items() if k != "design"} == {k: v for k, v in ben.items() if k != "design"},
              "a friend gets the design and keeps everything of their own")
        plain = P.into(dict(copy.deepcopy(ben), design={}), ["tee"])
        check(abs(size(G(new, "tee"), "FRONT") - size(G(plain, "tee"), "FRONT")) < 1e-6 and abs(size(G(new, "tee"), "FRONT") - size(G(anna, "tee"), "FRONT")) > 1, "and it is drafted for their measurements, not the sender's")
        # ---- PDFs only when they are asked for
        pdf = os.path.join(t, "tee ü.pdf")
        with open(pdf, "wb") as f:
            f.write(b"%PDF-1.4 only a test")
        q = os.path.join(t, "with.spm")
        said = share.make(q, anna, ["tee"], files={"tee": [pdf]})
        P2 = share.read(q)
        os.makedirs(os.path.join(t, "out"))
        got = P2.save_files(os.path.join(t, "out")) + P2.save_files(os.path.join(t, "out"))
        check("show the sizes" in said[-1] and "not for yours" in P2.said[0] and len(set(got)) == 2 and all(os.path.dirname(g) == os.path.join(t, "out") for g in got), "a PDF goes in only when it is chosen, and both sides are told what it is")
        check("only PDFs" in why(lambda: share.make(q, anna, ["tee"], files={"tee": [os.path.join(models, "mens_sample.json")]})) and why(lambda: share.make(q, anna, [])) and
              share.read(q).title == "tee" and not [f for f in os.listdir(t) if f.endswith(".tmp")], "anything else is refused, and the file that was there stays")
        # ---- files that are not as they should be
        project = json.loads(zipfile.ZipFile(p).read("project.json"))

        def bent(change=None, extra=(), raw=None, drop=()):
            d = copy.deepcopy(project)
            if change:
                change(d)
            b = os.path.join(t, "bent.spm")
            with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z_:
                z_.writestr("project.json", raw if raw is not None else json.dumps(d))
                for name, data in extra:
                    z_.writestr(name, data)
            return b
        check("newer version" in why(lambda: share.read(bent(lambda d: d.update(version=2, app="2031.1.1")))), "a project of a newer kind is refused, with what to do")
        N = share.read(bent(lambda d: d.update(app="2031.1.1")))
        check("newer version" in N.said[0] and "tee" in N.garments, "one from a newer app of the same kind opens with a warning")
        N = share.read(bent(lambda d: d["garments"].update(space_suit=dict(design={}))))
        check(any("space_suit" in s for s in N.said) and "space_suit" not in N.garments, "a garment this app does not have is left out and named")
        with open(os.path.join(t, "x.spm"), "wb") as f:
            f.write(b"PK\x03\x04 not a zip")
        odd = {"no zip": os.path.join(t, "x.spm"), "no json": bent(raw="{"), "deep json": bent(raw="[" * 100000), "another kind": bent(lambda d: d.update(format="x")), "no garment": bent(lambda d: d.update(garments={})),
               "a list": bent(raw="[1]"), "design is text": bent(lambda d: d["garments"]["tee"].update(design="x")), "only unknown": bent(lambda d: d.update(garments={"a": dict(design={})})),
               "missing": os.path.join(t, "none.spm"), "version is text": bent(lambda d: d.update(version="1")), "old": bent(lambda d: d.update(version=0))}
        got = {}
        for k in odd:                                       # (bent() writes one file: each is made again when it is read)
            got[k] = None
        makers = {"no json": dict(raw="{"), "deep json": dict(raw="[" * 100000), "another kind": dict(change=lambda d: d.update(format="x")), "no garment": dict(change=lambda d: d.update(garments={})),
                  "a list": dict(raw="[1]"), "design is text": dict(change=lambda d: d["garments"]["tee"].update(design="x")), "only unknown": dict(change=lambda d: d.update(garments={"a": dict(design={})})),
                  "version is text": dict(change=lambda d: d.update(version="1")), "old": dict(change=lambda d: d.update(version=0))}
        for k in odd:
            got[k] = why(lambda: share.read(bent(**makers[k]) if k in makers else odd[k]))
        check(all(got.values()), "damaged files are refused in words %s" % ([k for k, v in got.items() if not v] or ""))
        big = bent(raw=b" " * (share.MAX_JSON + 10))
        check(os.path.getsize(big) < 100000 and "too large" in why(lambda: share.read(big)), "a small file that unpacks to a huge one is stopped (%d bytes)" % os.path.getsize(big))
        N = share.read(bent(extra=[("files/../../evil.pdf", b"%PDF"), ("files/tee/../../evil.pdf", b"%PDF"), ("files/tee/run.exe", b"MZ"), ("/files/tee/a.pdf", b"%PDF"), ("files/tee/fake.pdf", b"MZ"),
                                   ("files/tee/CON.txt:x.pdf", b"%PDF"), ("preview/tee.png", b"\x89PNG broken")]))
        os.makedirs(os.path.join(t, "safe"))
        wrote = N.save_files(os.path.join(t, "safe"))
        check(wrote == [] and os.listdir(os.path.join(t, "safe")) == [] and N.picture("tee") is None and not os.path.exists(os.path.join(t, "evil.pdf")), "no file is written by a name the project gives, and a picture that is none is left out")
        N = share.read(bent(lambda d: d["garments"]["tee"].update(design={"current": "a", "versions": {"a": {"options": {"sleeves": 7, "x": []}, "edits": [{"piece": 3}, None, "x"], "freeform": {"pieces": [1], "ops": "x"}}}},
                                                                 tried=dict(sewn="9", fitted="yes"))))
        check(isinstance(N.trial("tee", ben), list) and N.garments["tee"]["tried"]["sewn"] == 0, "a design with nonsense in it breaks nothing (%s)" % (N.trial("tee", ben) or "it is drafted without the nonsense"))
        # one person's design for another of the list: the design and nothing else
        a = dict(fit.standard_body("men", "L", 1780.0), fit={"all": "slim"}, adjust={"chest_ease": 30}, sewn={"tee": [{"date": "2026-01-01"}]}, cloth={"tee": {"name": "mine"}})
        design.store(a, "tee", {"sleeves": "long"}, [])
        a["adjust_garment"] = {"tee": {"chest_ease": 40}}
        b = dict(fit.standard_body("men", "S", 1700.0), adjust={"chest_ease": -5})
        new = share.hand_over(a, b, ["tee"])
        rest = {k: v for k, v in new.items() if k != "design"}
        check(new["design"]["tee"] == a["design"]["tee"] and rest == {k: v for k, v in b.items() if k != "design"} and "design" not in b, "a design goes over to another person: their measurements, fit and corrections stay, and nothing else comes")
        new["design"]["tee"].clear()
        check(a["design"]["tee"], "and it is a copy")
        check(share.trial_for(a, b, "tee") == [] and share.trial_for(a, {k: v for k, v in b.items() if k != "neck"}, "shirt")[0].startswith("not measured yet: ") and
              "ERROR" not in str(share.trial_for(a, dict(b, chest=300.0), "shirt")) and share.trial_for(a, dict(b, chest=300.0), "shirt"),
              "it is drafted for them first; without their neck a shirt says so (%s), and a chest of 30 cm is refused" % share.trial_for(a, {k: v for k, v in b.items() if k != "neck"}, "shirt")[0])
        design.store(a, "tee", {}, [], freeform=freeform.add_piece(freeform.empty(), freeform.new_piece("PATCH", [[0, 0], [60, 0], [60, 60], [0, 60]])))
        check(share.drawn(a, "tee") == 1 and share.drawn(b, "tee") == 0, "pieces drawn by hand are counted")
    print("SHARED PROJECT %s (%d checks)" % ("PASS" if ok else "FAIL", n))
    return 0 if ok else 1


def main():
    return run()


if __name__ == "__main__":
    sys.exit(main())
