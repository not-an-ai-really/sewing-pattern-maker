#!/usr/bin/env python3
"""p2_selftest.py — regression checks for the app's fit, output and projector helpers.

    python tools\\p2_selftest.py [part ...]     all of it, or only some parts; they run side by side

These are the headless parts of the 2026-11-07 app batch: the argument builders behind the
Make page, fit-style/correction JSON merging, inline measurement checks, the finished-
measurement preview, the projector geometry parsers, and the persisted start page.
"""
import argparse
import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import traceback
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)

import numpy as np

import app
import design
import fit
import paper
import wardrobe as W
from garments import BUILDERS
from sweep import side_by_side

RESULTS = []


def check(name, condition, detail=""):
    RESULTS.append(bool(condition))
    print("  [%s] %s%s" % ("PASS" if condition else "FAIL", name, "" if condition or not detail else "  " + detail))


def person():
    """The self-tests' reference body, without a design of its own: (raw, m)."""
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    raw.pop("design", None)
    return raw, m


def the_app():
    argv = app.paper_argv(["shirt", "pants"], "m.json", "out", "a4", trim=True,
                          margin=10, blanks=False, cols=2, pieces=["H3", "H6"])
    check("paper arguments carry every output option",
          argv[:7] == ["--only", "shirt", "pants", "--measurements", "m.json", "--out", "out"]
          and "--paper" in argv and "a4" in argv and "--trim" in argv
          and argv[argv.index("--margin") + 1] == "10" and "--no-blanks" in argv
          and argv[argv.index("--cols") + 1] == "2"
          and argv[argv.index("--pieces") + 1:argv.index("--pieces") + 3] == ["H3", "H6"],
          str(argv))

    argv = app.wardrobe_argv(["shirt"], "m.json", "out")
    check("wardrobe arguments without fabric options", argv == [
        "--only", "shirt", "--measurements", "m.json", "--out", "out"], str(argv))
    argv = app.wardrobe_argv(["shirt"], "m.json", "out", nap=True, width="45in")
    check("wardrobe arguments with nap and width",
          argv[-3:] == ["--nap", "--width", "45in"], str(argv))

    argv = app.export_argv(["vest"], "m.json", "out", formats=("svg",))
    check("export arguments choose the format",
          argv[-2:] == ["--format", "svg"], str(argv))

    check("decimal comma parses", app.parse_float_opt("1,5", "x") == 1.5)
    check("blank optional number is None", app.parse_float_opt(" ", "x") is None)
    try:
        app.parse_int_opt("0", "Pages across")
        check("pages across must be positive", False)
    except ValueError:
        check("pages across must be positive", True)

    # the projector's lengths: kept in mm, those of older settings (typed in inches) read once more, anything else the default
    old = {"span_in": "50", "sides": "48 49 50 51 68", "corners": "0,0 10,0 10.5,7.5 0,7.5", "check_in": "24.5 13"}
    was = {k: app.projector_mm(old, k) for k in app.PROJECTOR}
    now = {k: app.projector_mm(dict(old, span_mm=[1234.5], check_mm=[None, 3]), k) for k in app.PROJECTOR}
    none = {k: app.projector_mm(s_, k) for s_ in ({}, {"span_in": "x", "sides": "1 2 3", "corners_mm": [1], "check_in": ""}) for k in app.PROJECTOR}
    check("the projector's lengths in mm, from settings of any age (%s)" % was["check_mm"],
          was["span_mm"] == [1270.0] and was["sides_mm"] == [v * 25.4 for v in (48, 49, 50, 51, 68)] and was["corners_mm"][4:6] == [25.4 * 10.5, 25.4 * 7.5]
          and was["check_mm"] == [24.5 * 25.4, 13 * 25.4] and now["span_mm"] == [1234.5] and now["check_mm"] == [None, 3.0]
          and none == app.PROJECTOR, str([was, now, none]))

    check("format mm in inches", app.format_mm(25.4, "in") == "1.00 in")
    check("format mm in centimetres", app.format_mm(1000, "cm") == "100.0 cm")
    check("format mm in millimetres", app.format_mm(999, "mm") == "999 mm")

    tag = app.geom_tag(["--span", "1219.2"])
    check("geometry tag is stable and argument-specific",
          tag == app.geom_tag(["--span", "1219.2"])
          and tag != app.geom_tag(["--span", "1220"]), tag)

    raw = {"height": 1800, "chest": 1000, "fit": {"all": "regular"},
           "adjust": {"sleeve_length": 5}}
    merged, notes = app.fit_write(raw, "skirt", "relaxed",
                                  {"sleeve_length": 15, "chest_ease": 999, "bicep_room": 0})
    check("fit merge keeps every measurement",
          merged["height"] == 1800 and merged["chest"] == 1000, json.dumps(merged))
    check("fit merge keeps the old style and sets one garment",
          merged["fit"] == {"all": "regular", "skirt": "relaxed"}, json.dumps(merged["fit"]))
    check("fit merge clamps a correction and reports it",
          merged["adjust"]["chest_ease"] == 150 and len(notes) == 1, str(notes))
    check("fit merge drops a zero correction",
          "bicep_room" not in merged["adjust"], json.dumps(merged["adjust"]))
    check("fit merge leaves the input JSON alone",
          raw["fit"] == {"all": "regular"} and raw["adjust"] == {"sleeve_length": 5},
          json.dumps(raw))

    merged, notes = app.fit_write({"chest": 1000}, "all", "regular", {})
    check("empty corrections remove the adjust section",
          "adjust" not in merged and notes == [], json.dumps(merged))

    check("fit values are numbers and junk is ignored",
          app.fit_values({"adjust": {"sleeve_length": "12.5", "bad": "x", "zero": 0}})
          == {"sleeve_length": 12.5, "zero": 0.0})

    import wardrobe
    raw, m = wardrobe.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    plain = fit.machine({})
    check("machine defaults: no overlocker, four-step buttonholes",
          plain == {"serger": False, "coverstitch": False, "buttonhole": "four-step"}, str(plain))
    mixed = fit.machine({"machine": {"serger": True, "buttonhole": "one-step", "junk": 1}})
    check("machine settings merge and ignore junk",
          mixed["serger"] and mixed["buttonhole"] == "one-step" and "junk" not in mixed, str(mixed))

    def steps_of(machine):
        r2 = dict(raw, machine=machine)
        out = []
        for key in ("jacket", "tee", "shirt", "jeans"):
            G = wardrobe.build_garment(key, r2, m)
            out += [t for s in G.steps for t in s["body"]]
        return " ".join(out)

    no_serger = steps_of({"serger": False})
    check("no overlocker: no step says serger or overlock",
          "serger" not in no_serger and "overlock" not in no_serger.lower(),
          no_serger[:200])
    with_serger = steps_of({"serger": True, "buttonhole": "one-step"})
    check("with an overlocker the steps say overlock, and the one-step foot",
          "overlock" in with_serger.lower() and "one-step buttonhole" in with_serger,
          with_serger[:200])

    # what is typed in the app is the default everywhere
    with tempfile.TemporaryDirectory() as home:
        base = os.path.join(home, "Documents", "Sewing Patterns")
        os.makedirs(os.path.dirname(base))
        repo = os.path.join(PROJECT, "models", "measurements.json")
        with mock.patch.dict(os.environ, USERPROFILE=home, HOME=home):
            never = wardrobe.default_measurements()
            app.seed_people()
            first = wardrobe.default_measurements()
            typed = dict(app.load_person("Sample man"), chest=1104.9, adjust={"sleeve_length": 5},
                         design={"vest": {}}, _checks={"compared": ["vest"]})
            app.save_person("Sample man", typed)
            app.save_settings({"person": "Sample man"})
            used = wardrobe.default_measurements()
            copied = app.sample_person(False)[1]
            app.save_settings({"person": "Somebody deleted"})
            gone = wardrobe.default_measurements()
            os.remove(app.person_path("Sample man"))
            stock = app.sample_person(False)[1]
            same = [wardrobe.app_data_home()[0] == app.data_dir()]
        bare = os.path.join(home, "bare")                    # a home without a Documents folder
        os.makedirs(bare)
        with mock.patch.dict(os.environ, USERPROFILE=bare, HOME=bare):
            app.seed_people()
            same.append(wardrobe.app_data_home()[0] == app.data_dir() == os.path.join(bare, "Sewing Patterns"))
        people = os.path.join(base, "people")
        check("the tools draft from the person open in the app, else its sample woman / man",
              os.path.samefile(os.path.dirname(never), os.path.dirname(repo))
              and used == os.path.join(people, "Sample man.json")
              and first == gone == os.path.join(people, "Sample woman.json"), str([never, first, used, gone]))
        check("the tools look for the app's people where the app keeps them", all(same), str(same))
        check("a new person from the sample starts from what was typed there, without its corrections, "
              "designs and checks; from the stock sample when that one was deleted",
              copied["chest"] == 1104.9 and not {"adjust", "design", "_checks"} & set(copied)
              and set(copied["_estimated"]) == set(fit.REQUIRED) and fit.verification(copied)[1][0].endswith("13 of the measurements are estimated from the Sample man")
              and stock["chest"] == json.load(open(os.path.join(PROJECT, "models", "mens_sample.json")))["chest"],
              str(copied))

    issues = app.inline_issues({"chest": 500})
    check("inline check omits missing fields but keeps range errors",
          [i for i in issues if i[0] == "error" and i[1] == "chest"]
          and not any("is missing" in i[2] for i in issues), str(issues))

    rows = app.preview_data(["skirt"], os.path.join(PROJECT, "models", "womens_sample.json"),
                            width="45in")
    check("preview gives finished measurements and yardage",
          len(rows) == 1 and rows[0]["title"] == "A-line skirt" and rows[0]["yards"] > 0
          and len(rows[0]["finished"]) >= 2, json.dumps(rows)[:300])

    with tempfile.TemporaryDirectory() as td:
        frames = os.path.join(td, "frames")
        os.makedirs(frames)
        for name in ("a.png", "b.jpg", "c.jpeg", "notes.txt"):
            open(os.path.join(frames, name), "wb").close()
        found = [os.path.basename(p) for p in app.viewer_files(frames)]
        check("viewer finds PNG/JPG/JPEG in order",
              found == ["a.png", "b.jpg", "c.jpeg"], str(found))
        check("viewer ignores a missing path",
              app.viewer_files(os.path.join(td, "missing")) == [])

    valid = ("measure", "fit", "make", "project")
    check("start page prefers an explicit env page",
          app.pick_start({"page": "fit"}, "make", None, valid) == "make")
    check("start page maps the old tab index",
          app.pick_start({}, None, "2", valid) == "project")
    check("start page restores the saved page",
          app.pick_start({"page": "fit"}, None, None, valid) == "fit")
    check("start page falls back to measurements",
          app.pick_start({"page": "gone"}, None, "9", valid) == "measure")

    check("the exe can run every command-line tool (pdfpattern: its selftest checks the PDF libraries are in it; "
          "provenance --bundled: the licence texts are; drape --selftest: the 3D view works in it)",
          set(app.TOOL_MODULES) == {"wardrobe", "paper", "keystone", "export", "compare", "pdfpattern", "pdfjoin", "pattern_io", "seamly", "measures", "cutter", "sizes", "mesh", "library", "share", "provenance",
                                   "drape"},
          str(app.TOOL_MODULES))


def guards():
    raw, m = person()
    # guard the measurements (IMPROVEMENTS.md, 11)
    raw, m = W.load_measurements(os.path.join(PROJECT, "models", "measurements.json"))
    raw.pop("design", None)
    two = copy.deepcopy(raw)
    two["_second"] = {k: raw[k] for k in fit.REQUIRED}            # measured twice, all agree...
    two["_second"]["chest"] = round(raw["chest"] * 1.06, 1)        # ...but the chest, 6% off
    issues = app.inline_issues(two)
    chest_notes = [msg for lv, k, msg in issues if k == "chest"]
    check("a chest 6% off its second reading is flagged in the form, with the question to ask",
          chest_notes and "6% apart" in chest_notes[0] and "jumper" in chest_notes[0], str(issues))
    m2 = fit.numeric(two)
    check("the pattern is drafted from the average of the two readings",
          abs(m2["chest"] - raw["chest"] * 1.03) < 0.2 and m2["neck"] == raw["neck"], str(m2.get("chest")))
    check("second readings are part of the stamp code (they change the pattern)",
          fit.measurement_code(two) != fit.measurement_code(raw))
    G = W.build_garment("vest", two, m2)
    done, todo = G.checked
    with tempfile.TemporaryDirectory() as tmp:
        paper.make_pdf(G, os.path.join(tmp, "v.pdf"))
        made = os.path.getsize(os.path.join(tmp, "v.pdf")) > 0
    check("the vest's cover page carries the warning and says it was measured twice",
          made and G.measure_warnings and "chest" in G.measure_warnings[0].lower() and "measured twice" in done,
          str((G.measure_warnings, done, todo)))
    check("the sample people still have nothing worse than notes",
          all(not [i for i in fit.check_measurements(W.load_measurements(os.path.join(PROJECT, "models", f))[0])
                   if i[0] == "error"] for f in ("mens_sample.json", "womens_sample.json", "measurements.json")))


def fabrics():
    raw, m = person()
    # fabric awareness (IMPROVEMENTS.md, 12)
    Gv = W.build_garment("vest", raw, m)
    L = W.layout_fabric(Gv, "self", stripes=(50.0, 0.0))
    phases = {}
    for pc, how, poly in L["placed"]:
        for o_poly, _ok, tmap in W._oriented(pc, how):
            off = poly.min(axis=0) - o_poly.min(axis=0)
            if o_poly.shape == poly.shape and np.allclose(o_poly + off, poly, atol=1e-6):
                for p_, letter, _ in pc.notches:
                    if letter == "A":
                        phases[pc.name] = (tmap(p_) + off)[0] % 50.0
                break
    d = abs(phases.get("FRONT", -99) - phases.get("BACK", 99))
    check("a 50 mm stripe repeat puts the vest front's and back's side-seam notch A on the same stripe",
          min(d, 50 - d) < 0.01 and L["extra"] >= 0, str(phases))
    W.add_match_lines(Gv, (50.0, 0.0))
    check("both get a MATCH line through that notch",
          all(any(st == "match" for _, st in pc.lines) for pc in Gv.pieces if pc.name in ("FRONT", "BACK")))
    check("the repeat reaches the build: --repeat / --uneven; '2in x 3in' reads as a plaid",
          app.wardrobe_argv(["vest"], "m.json", "out", repeat="2in", uneven=True)[-3:] == ["--repeat", "2in", "--uneven"]
          and W.parse_repeat("2in x 3in") == (2 * 25.4, 3 * 25.4) and W.parse_repeat("") is None)
    nb = {}
    for st_ in (20, 35, 60):
        rr = copy.deepcopy(raw)
        design.store(rr, "tee", {"stretch": st_}, [])
        Gt = W.build_garment("tee", rr, m)
        nb[st_] = next(pc for pc in Gt.pieces if pc.name == "NECKBAND").edge_len("long edge")
    check("the T-shirt's neckband follows the knit's stretch: firmer knit, longer band (%s)" % (
        ", ".join("%d%%: %.0f mm" % kv for kv in sorted(nb.items()))), nb[20] > nb[35] > nb[60])
    # a knit gives across its grain: whatever is stretched on is cut with the grain across it, a woven band along it
    turned, bands = [], 0
    for g_, o_ in (("tee", {"sleeves": "long_band"}), ("tee", {"sleeves": "none"}), ("sweatshirt", {}), ("hoodie", {}), ("blouse", {"sleeves": "long_band"})):
        rr = copy.deepcopy(raw)
        design.store(rr, g_, o_, [])
        for pc in W.build_garment(g_, rr, m).pieces:
            if "BAND" in pc.name:
                bands += 1
                d_, size = np.abs(np.subtract(pc.grain[1], pc.grain[0])), np.ptp(np.asarray(pc.seam, float), axis=0)
                long_way = bool((d_[0] > d_[1]) == (size[0] > size[1]))
                if long_way != (g_ == "blouse") or (g_ != "blouse") != any("stretch runs along" in t for t in pc.info):
                    turned.append("%s %s" % (g_, pc.name))
    check("knit bands (cuffs, hem, neck, armholes) are cut to stretch along the band (%d bands)" % bands, not turned and bands == 10, str(turned))


def people_and_shapes():
    raw, m = person()
    # start from a standard size (IMPROVEMENTS.md, 14)
    std = fit.standard_body("men", "L", 1780)
    errs = [i for i in fit.check_measurements(std) if i[0] == "error"]
    built, stamped = 0, True
    for g in BUILDERS:
        Gs = W.build_garment(g, std, fit.numeric(std))
        built += bool(Gs.pieces)
        stamped &= Gs.stamp.endswith("from a standard size")
    check("a person from 'men L, 1780 mm' passes the checks and builds all %d garments, each stamped "
          "'from a standard size'" % len(BUILDERS), not errs and built == len(BUILDERS) and stamped, str(errs))
    typed = dict(std, chest=std["chest"] + 25.4)
    left = app.update_estimated(std, typed)
    check("typing a chest measurement takes chest off the estimated list (and nothing else)",
          "chest" not in left and len(left) == len(std["_estimated"]) - 1)
    check("the form marks the estimates, chest / waist / back length / shoulder first",
          any(k == "nape_waist" and "measure these first" in msg for lv, k, msg in app.inline_issues(std)))
    # whose numbers are they (IMPROVEMENTS.md, 36): the sample's, estimates, or their own
    stock_ = {w_: json.load(open(os.path.join(PROJECT, "models", f_ + "_sample.json"))) for w_, f_ in (("Sample man", "mens"), ("Sample woman", "womens"))}
    check("the sample people's numbers are the ones fit.SAMPLES knows, and every one is marked as an estimate",
          all({k: d_[k] for k in d_["_estimated"]} == fit.SAMPLES[w_] and set(fit.unmeasured(d_)) == set(fit.SAMPLES[w_]) for w_, d_ in stock_.items()))
    over = {k: v for k, v in stock_["Sample man"].items() if not k.startswith("_")}
    over.update(height=1880, chest=1067, waist_body=1181, seat=1156, neck=419, nape_waist=508, sleeve=640.1, bicep=381, wrist=190, pant_waist=965, inseam=864, rise=254)
    told = [fit.still_sample(d_)[1] for d_ in (over, dict(over, _measured=["sleeve"]), dict(over, _second={"shoulder": 462.0}, _measured=["sleeve"]))]
    said_ = [i for i in app.inline_issues(over) if i[1] == "shoulder"]
    check("an older file typed over the sample: the shoulder and the arm that are still the sample's are asked about, until they are said to be "
          "measured or measured again (%s)" % told, told == [["shoulder", "sleeve"], ["shoulder"], []] and said_[0][0] == "warning"
          and "Still the Sample man's?" in said_[0][2] and "shoulder width, arm length are exactly the Sample man's" in fit.verification(over)[1][0], str(said_))
    check("a number said to be measured leaves the list of estimates",
          app.update_estimated(std, dict(std, _measured=["neck"])) == [k for k in std["_estimated"] if k != "neck"])
    # your shape (IMPROVEMENTS.md, 15): sloping shoulders drop every top's shoulder point
    def shoulder_drop(G):
        bk = next((pc for pc in G.pieces if pc.name in ("BACK", "TOP BACK") and "shoulder" in pc.edges), None)
        if bk is None:
            return None
        run = max(bk.edge_runs("shoulder"), key=len)
        return max(run[0][1], run[-1][1]) - min(run[0][1], run[-1][1])
    sl = copy.deepcopy(raw)
    sl["figure"] = {"shoulders": "sloping"}
    diffs = {}
    for g in ("tee", "shirt", "vest", "jacket", "winter_coat", "summer_jacket", "work_coat", "pajamas",
              "blouse", "dress"):
        a_, b_ = shoulder_drop(W.build_garment(g, raw, m)), shoulder_drop(W.build_garment(g, sl, m))
        if a_ is not None:
            diffs[g] = round(b_ - a_, 1)
    check("sloping shoulders: every top's back shoulder drops by the preset 12 mm (%s)" % diffs,
          diffs and all(abs(v - 12.0) < 0.6 for v in diffs.values()), str(diffs))
    both = dict(sl, adjust={"shoulder_slope": 5})
    check("the shape preset and a typed correction add up (12 + 5 = 17 mm), and the Fit page can "
          "say how much comes from the shape",
          fit.adjustments(both).get("shoulder_slope") == 17.0 and fit.figure_adjust(sl) == {"shoulder_slope": 12.0}
          and fit.measurement_code(sl) != fit.measurement_code(raw))
    # the two shapes that needed new drafting: a rounded upper back lengthens every top at the
    # centre back neck, not at the shoulder; a full seat raises and slants the trousers'
    # back seam and lengthens their back crotch point
    def nape_and_shoulder(G):
        nk = [q for pc in G.pieces if pc.name in ("BACK", "YOKE", "TOP BACK") for r in pc.edge_runs("neck") for q in r]
        sh = [pc.edge_len("shoulder") for pc in G.pieces if pc.name in ("BACK", "YOKE", "TOP BACK") and "shoulder" in pc.edges]
        ln = sum(pc.edge_len("neck") for pc in G.pieces if pc.name in ("BACK", "YOKE", "TOP BACK"))
        return (min(nk, key=lambda p: abs(p[0]))[1], sh[0], ln) if nk and sh else None
    rb = copy.deepcopy(raw)
    rb["figure"] = {"back": "rounded"}
    lifts = {}
    for g in ("tee", "shirt", "vest", "jacket", "sport_coat", "winter_coat", "summer_jacket", "work_coat", "pajamas",
              "blouse", "dress", "muslin_top", "muslin_bodice"):
        a_, b_ = nape_and_shoulder(W.build_garment(g, raw, m)), nape_and_shoulder(W.build_garment(g, rb, m))
        lifts[g] = (round(float(a_[0] - b_[0]), 1), round(float(b_[1] - a_[1]), 1), round(float(b_[2] - a_[2]), 1))
    check("a rounded upper back: every top's back neck rises 12 mm at the centre back; its shoulder seam and "
          "its neckline (so the collar) keep their length (%s)" % lifts,
          all(abs(u - 12.0) < 0.1 and abs(s_) < 0.1 and abs(n_) < 0.3 for u, s_, n_ in lifts.values()), str(lifts))
    fs_ = copy.deepcopy(raw)
    fs_["figure"] = {"seat": "full"}
    seat_ok = {}
    # the cutting line runs its full allowance outside the stitching line, all the way round every piece (2026-12-26: at the
    # sharp tip of the sport coat's side panel it was 4 mm instead of 15)
    def allowance_(pc_):
        S_, C_, sa_ = np.asarray(pc_.seam, float), np.asarray(pc_.cutline, float), np.asarray(pc_.sa, float)
        far_ = lambda p_, Q_: np.hypot(*(Q_ + (np.roll(Q_, -1, 0) - Q_) * np.clip(((p_ - Q_) * (np.roll(Q_, -1, 0) - Q_)).sum(1) / np.maximum(
            ((np.roll(Q_, -1, 0) - Q_) ** 2).sum(1), 1e-12), 0, 1)[:, None] - p_).T)
        worst_ = 0.0
        for i_ in range(len(S_)):
            a_, b_ = S_[i_], S_[(i_ + 1) % len(S_)]
            if np.hypot(*(b_ - a_)) >= 0.5:
                d_ = far_((a_ + b_) / 2, C_).min()
                worst_ = max(worst_, sa_[far_((a_ + b_) / 2, S_) < max(1.6 * sa_[i_], 3.0)].min() - d_)
                out_ = np.array([(b_ - a_)[1], -(b_ - a_)[0]]) / np.hypot(*(b_ - a_)) * sa_[i_]
                if not any((far_((a_ + b_) / 2 + k_ * out_, S_) < sa_ - 0.05).any() for k_ in (0.99, -0.99)):
                    worst_ = max(worst_, d_ - sa_[i_])           # (in an inner corner the next edge's allowance reaches over this one's)
        return float(worst_)
    # and the trousers' crotch: front and back meet at the inseam in one smooth line, whoever they are for
    def crotch_(G_):
        out_ = 0.0
        for pc_ in G_.pieces:
            if "inseam" in pc_.edges and {"crotch", "seat seam"} & set(pc_.edges):
                S_, E_ = np.asarray(pc_.seam, float), pc_.edges
                i_ = next(i for i in range(len(S_)) if {E_[i - 1], E_[i]} in ({"crotch", "inseam"}, {"seat seam", "inseam"}))
                u_, v_ = S_[i_ - 1] - S_[i_], S_[(i_ + 1) % len(S_)] - S_[i_]
                out_ += float(np.degrees(np.arccos(u_ @ v_ / np.hypot(*u_) / np.hypot(*v_))))
        return out_
    thin_, meet_, n_ = [], {}, 0
    for f_ in ("measurements", "mens_sample", "womens_sample"):
        rj_, mj_ = W.load_measurements(os.path.join(HERE, "..", "models", f_ + ".json"))
        for g_ in BUILDERS:
            G_ = W.build_garment(g_, rj_, mj_)
            n_ += len(G_.pieces)
            thin_ += ["%s %s %s %.1f" % (f_, g_, pc_.name, allowance_(pc_)) for pc_ in G_.pieces if allowance_(pc_) > 1.0]
            if crotch_(G_):
                meet_[f_, g_] = crotch_(G_)
        if f_ == "mens_sample":
            for s_, r_, w_ in ((860, 245, 720), (1140, 285, 1040), (1320, 315, 1260)):
                for g_ in ("pants", "jeans", "shorts", "muslin_pants"):
                    meet_["seat %d" % s_, g_] = crotch_(W.build_garment(g_, rj_, dict(mj_, seat=float(s_), rise=float(r_), pant_waist=float(w_))))
    check("the cutting line keeps its allowance all round %d pieces %s" % (n_, thin_[:4]), not thin_ and n_ > 400, str(thin_))
    lo_, hi_ = min(meet_.values()), max(meet_.values())
    check("front and back crotch meet at the inseam in one line, for seats from 860 to 1320 mm (%.0f to %.0f degrees)" % (lo_, hi_),
          172 < lo_ and hi_ < 188 and len(meet_) >= 28, str(meet_))
    # the crotch seam from waist to waist against people of the same seat (ANSUR II: 4082 men; one seat differs by 34 mm)
    rj_, mj_ = W.load_measurements(os.path.join(HERE, "..", "models", "mens_sample.json"))
    room_ = {}
    for s_, r_, w_ in ((900, 250, 760), (1020, 265, 890), (1143, 292, 1041), (1250, 305, 1180)):
        for g_, up_, cas_ in (("pants", 40, 0), ("jeans", 40, 0), ("pajamas", 0, 48), ("womens_pants", 0, 48)):
            G_ = W.build_garment(g_, rj_, dict(mj_, seat=float(s_), rise=float(r_), pant_waist=float(w_)))
            seam_ = sum(pc_.edge_len(e_) for pc_ in G_.pieces if "inseam" in pc_.edges or "YOKE" in pc_.name
                        for e_ in ("cf", "crotch", "seat seam") if e_ in pc_.edges) - 2 * cas_
            room_[g_, s_] = round(float(seam_ - 2 * (r_ - up_) - (201 + 0.397 * (s_ - 1020))))
    check("the crotch seam is as long as people of that seat need, for seats from 900 to 1250 mm (%+d to %+d mm)" % (
        min(room_.values()), max(room_.values())), min(room_.values()) > -34 and max(room_.values()) < 70 and len(room_) == 16, str(room_))
    # a measured crotch length and thigh (IMPROVEMENTS.md, 37), measured on the pieces
    import finished
    import preview
    off_, moved_, n37_ = [], [], 0
    for s_, r_, w_ in ((900, 250, 760), (1020, 265, 890), (1143, 292, 1041), (1250, 305, 1180)):
        base_ = dict(rj_, seat=float(s_), rise=float(r_), pant_waist=float(w_))
        for g_, up_, cas_, ease_ in (("pants", 40, 0, 40), ("jeans", 40, 0, 25), ("shorts", 40, 0, 40), ("muslin_pants", 40, 0, 40), ("pajamas", 0, 48, 40),
                                     ("womens_pants", 0, 48, 40)):
            for more_, thigh_ in ((-68, 0.55), (-34, 0.60), (34, 0.65), (68, 0.72)):
                usual_ = fit.crotch_usual(base_)
                own_ = dict(base_, crotch_length=usual_ + more_, thigh=round(thigh_ * s_))
                G_, G0_ = W.build_garment(g_, own_, fit.numeric(own_)), W.build_garment(g_, base_, fit.numeric(base_))
                seams_ = [sum(pc_.edge_len(e_) for pc_ in H_.pieces if "inseam" in pc_.edges or "YOKE" in pc_.name
                              for e_ in ("cf", "crotch", "seat seam") if e_ in pc_.edges) for H_ in (G_, G0_)]
                n37_ += 1
                leg_ = next(v_ for k_, v_ in G_.finished if k_.endswith("thigh"))
                P_ = finished.Pieces(G_, False)
                cut_ = next(v_ for k_, v_ in G_.finished if k_.endswith("crotch length it is cut for"))
                fits_ = seams_[0] + 2 * (up_ - cas_) + (5 if up_ else -33)                   # the body this seam is made for, off the pieces
                want_ = usual_ + more_
                if abs(fits_ - cut_) > 3 or cut_ < want_ - 3 or cut_ > max(want_ + 3, usual_ - {900: 16, 1020: 56}.get(s_, 999)):
                    off_.append("%s, seat %d: crotch for %.0f (listed %.0f), measured %.0f" % (g_, s_, fits_, cut_, want_))
                if leg_ - own_["thigh"] < ease_ - 1 or abs(finished.RULES["thigh"](P_) - leg_) > 2:
                    off_.append("%s, seat %d: thigh %.0f in a leg of %.0f (%.0f measured)" % (g_, s_, own_["thigh"], leg_, finished.RULES["thigh"](P_)))
                off_ += ["%s, seat %d, %+d: %s %.1f" % (g_, s_, more_, c_[0], c_[1]) for c_ in G_.checks if (c_[1] < c_[2] if c_[3] is None else abs(c_[1] - c_[2]) > c_[3])]
                if not any(b_["what"] == "thigh" for b_ in preview.ease_bands(G_)):
                    off_.append("%s: no thigh band" % g_)
                fin_, fin0_ = dict(G_.finished), dict(G0_.finished)
                moved_ += ["%s: %s" % (g_, k_) for k_ in fin0_ if not k_.endswith("thigh") and (g_, k_) != ("shorts", "hem width") and abs(fin_[k_] - fin0_[k_]) > 1.0]
    check("trousers, jeans, shorts and pull-on pants take a measured crotch length to 3 mm (as far as a crotch curve goes) and give a measured thigh its room; waist, seat, "
          "inseam and hem stay (%d built)" % n37_, not off_ and not moved_ and n37_ == 96, "; ".join((off_ + sorted(set(moved_)))[:8]))
    # unisex tops go over the hips (IMPROVEMENTS.md, 35), measured on the pieces: the hips themselves, or the garment's end above them
    import drafting
    tight_, odd_, shown_ = [], [], 0
    for who_, mm_ in (("pear 900", fit.woman(900, 1650, "pear")), ("pear 1150", fit.woman(1150, shape="pear")), ("sample woman", json.load(open(os.path.join(PROJECT, "models", "womens_sample.json"))))):
        raw_ = {k: v for k, v in mm_.items() if not k.startswith("_")}
        for g_ in ("tee", "sweatshirt", "hoodie", "shirt", "vest", "jacket", "sport_coat", "winter_coat", "summer_jacket", "work_coat", "work_coat_hood", "pajamas"):
            G_ = W.build_garment(g_, raw_, fit.numeric(raw_))
            least_ = drafting.GARMENT_BLOCK[preview.BLOCK_OF.get(g_, g_)]["hip_min"]
            fin_ = next((v for k, v in G_.finished if k in ("hip", "top hip")), None)
            band_ = next((b_ for b_ in preview.ease_bands(G_) if b_["what"] == "hip"), None)
            tight_ += ["%s, %s: %s %.0f" % (who_, g_, c_[0], c_[1]) for c_ in G_.checks if "hip ease" in c_[0] and c_[1] < c_[2]]
            tight_ += ["%s, %s: no check" % (who_, g_)] if not any("hip ease" in c_[0] for c_ in G_.checks) else []
            if fin_ is not None:
                shown_ += 1
                if band_ is None or band_["word"] != "as drafted" or abs(band_["ease"] - (fin_ - raw_["seat"])) > 3 or fin_ - raw_["seat"] < least_ - 1:
                    odd_.append("%s, %s: finished %.0f, the sketch says %s" % (who_, g_, fin_, band_ and (band_["word"], round(band_["ease"]))))
    check("every unisex top goes over the hips of a pear shape with its smallest ease; where it reaches them, the sketch shows the band and the "
          "finished hip is listed (%d of 36), both the same" % shown_, not tight_ and not odd_ and shown_ >= 18, "; ".join((tight_ + odd_)[:6]))
    # the women's fitting bodice: the side seam runs straight for its last stretch over the hem (it hooked in there)
    rj_, mj_ = W.load_measurements(os.path.join(HERE, "..", "models", "womens_sample.json"))
    hook_ = {}
    for pc_ in W.build_garment("muslin_bodice", rj_, mj_).pieces:
        if pc_.name in ("FRONT", "BACK"):
            q_ = max((np.asarray(r_, float) for r_ in pc_.edge_runs("side")), key=lambda r: r[:, 1].max())
            q_ = q_ if q_[0][1] < q_[-1][1] else q_[::-1]
            d_ = np.degrees(np.unwrap(np.arctan2(*np.diff(q_[q_[:, 1] > q_[-1][1] - 60], axis=0).T)))
            hook_[pc_.name] = round(float(np.abs(np.diff(d_)).max()), 1) if len(d_) > 1 else 0.0
    check("the fitting bodice's side seam has no hook over the hem %s" % hook_, len(hook_) == 2 and max(hook_.values()) < 6.0, str(hook_))
    # the jeans' pockets and the trousers' left waistband (corrected 2026-12-26, seen in 3D)
    import trim3d as trim_
    off_ = []
    for f_ in ("measurements", "mens_sample", "womens_sample"):
        rj_, mj_ = W.load_measurements(os.path.join(HERE, "..", "models", f_ + ".json"))
        Gj_ = W.build_garment("jeans", rj_, mj_)
        pj_ = {p_.name: p_ for p_ in Gj_.pieces}
        box_ = lambda q_: (np.asarray(q_, float).min(0), np.asarray(q_, float).max(0))
        at_ = lambda n_, y_: float(np.interp(y_, *(np.asarray(pj_["BACK"].edge_runs(n_)[0], float)[::s_, c_] for s_ in (
            [1] if pj_["BACK"].edge_runs(n_)[0][0][1] < pj_["BACK"].edge_runs(n_)[0][-1][1] else [-1]) for c_ in (1, 0))))
        lo_, hi_ = box_(next(q_ for q_, st_ in pj_["BACK"].lines if st_ == "place"))
        yoke_, low_ = pj_["BACK"].edge_runs("yoke seam")[0][0][1], max(q_[1] for q_ in pj_["BACK"].edge_runs("seat seam")[0])
        a_, b_ = lo_[0] - at_("side", lo_[1]), at_("seat seam", lo_[1]) - hi_[0]
        if not (24 < lo_[1] - yoke_ < 41 and abs(hi_[1] - low_) < 6 and abs(a_ - b_) < 3 and min(a_, b_) > 40):
            off_.append("%s: back pocket %.0f below the yoke, %.0f past the crotch, %.0f / %.0f from side and seat seam" % (f_, lo_[1] - yoke_, hi_[1] - low_, a_, b_))
        clo_, chi_ = box_(next(q_ for q_, st_ in pj_["POCKET SIDE PIECE"].lines if st_ == "place"))
        cs_ = box_(pj_["COIN POCKET"].seam)
        if any(st_ == "place" for _, st_ in pj_["FRONT"].lines) or np.abs((chi_ - clo_) - (cs_[1] - cs_[0] - [0, 12])).max() > 0.5:
            off_.append("%s: the coin pocket's placement" % f_)
        shown_ = [s_ for s_ in trim_.shapes(Gj_) if s_.piece == "POCKET SIDE PIECE"]
        if [s_.worn for s_ in shown_] != ["right"] or not 30 < np.ptp(shown_[0].pts[:, 0]) < 61:
            off_.append("%s: the coin pocket does not show in the right scoop %s" % (f_, shown_))
        steps_ = [s_["title"] for s_ in Gj_.steps]
        if steps_.index("Coin pocket") > steps_.index("Scoop front pockets"):
            off_.append("the coin pocket is sewn on after its place is closed")
        for g_ in ("pants", "jeans", "shorts"):
            pw_ = {p_.name: p_ for p_ in W.build_garment(g_, rj_, mj_).pieces}
            L_, R_ = pw_["WAISTBAND LEFT"], pw_["WAISTBAND RIGHT"]
            wide_ = max(q_[0] for q_ in L_.seam)
            nl_, nr_ = ({l_: q_ for q_, l_, _ in p_.notches} for p_ in (L_, R_))
            if any(abs(wide_ - nl_[l_][0] - nr_[l_][0]) > 0.1 or abs(nl_[l_][1] - nr_[l_][1]) > 0.1 for l_ in "WN") or \
                    np.mean(L_.edge_runs("cb end")[0], axis=0)[0] < wide_ - 1 or np.mean(R_.edge_runs("cb end")[0], axis=0)[0] > 1:
                off_.append("%s %s: the left waistband is not the mirror image of the right one" % (f_, g_))
    check("jeans: back pockets on the seat, level with the crotch; the coin pocket in the right scoop, sewn on in time; the left "
          "waistband of all trousers mirrors the right", not off_, "; ".join(off_[:4]))
    rj_ = dict(rj_)
    design.store(rj_, "jeans", {"coin_pocket": False}, [])
    check("jeans without a coin pocket have none", not any("COIN" in p_.name for p_ in W.build_garment("jeans", rj_, mj_).pieces))
    for g, bname in (("pants", "BACK"), ("shorts", "BACK"), ("muslin_pants", "BACK"), ("womens_pants", "BACK"),
                     ("pajamas", "PANTS BACK")):
        Ga, Gb = W.build_garment(g, raw, m), W.build_garment(g, fs_, m)
        ba, bb = (next(pc for pc in G_.pieces if pc.name == bname) for G_ in (Ga, Gb))
        top = lambda pc: min(q[1] for q in pc.edge_runs("seat seam")[0] + pc.edge_runs("seat seam")[-1])
        far = lambda pc: max(q[0] for r in pc.edge_runs("seat seam") for q in r)
        seat_ok[g] = (round(top(ba) - top(bb)), round(far(bb) - far(ba)),
                      not any((c[3] is not None and abs(c[1] - c[2]) > c[3]) or (c[3] is None and c[1] < c[2])
                              for c in Gb.checks))
    check("a full seat: the trousers' back seam rises 12 mm at the waist and the back crotch point reaches "
          "further, every seam check still passing (%s)" % seat_ok,
          all(abs(t_ - 12) <= 1 and e_ > 3 and ok_ for t_, e_, ok_ in seat_ok.values()), str(seat_ok))


def marks_and_sizes():
    raw, m = person()
    # change a finished measurement directly (IMPROVEMENTS.md, 16)
    fr = copy.deepcopy(raw)
    c0 = dict(W.build_garment("shirt", fr, m).finished)["chest"]
    tee0 = W.build_garment("tee", fr, m)
    now, key_, val_, _note = W.set_finished(fr, m, "shirt", "chest", c0 + 50)
    tee1 = W.build_garment("tee", fr, m)
    check("the shirt's finished chest typed 50 mm larger: the shirt is redrafted to it (%.0f -> %.0f mm), "
          "the T-shirt is unchanged, stamp code included" % (c0, now),
          abs(now - (c0 + 50)) <= 2 and key_ == "chest_ease" and fr["adjust_garment"] == {"shirt": {"chest_ease": 50.0}}
          and dict(tee1.finished)["chest"] == dict(tee0.finished)["chest"] and tee1.stamp == tee0.stamp)
    rows = app.preview_data(["shirt"], os.path.join(PROJECT, "models", "measurements.json"))
    check("the preview shows the ease at the chest (finished minus body)",
          abs(rows[0]["ease"]["chest"] - (c0 - m["chest"])) < 0.5, str(rows[0].get("ease")))
    # seam allowance choice (IMPROVEMENTS.md, 17)
    G15 = W.build_garment("shirt", raw, m)
    hem_sa = lambda G_: sorted((pc.name, e, pc.sa[i]) for pc in G_.pieces for i, e in enumerate(pc.edges) if e and "hem" in e)
    r10 = dict(copy.deepcopy(raw), pattern={"sa": 10})
    G10 = W.build_garment("shirt", r10, m)
    main10 = {pc.sa[i] for pc in G10.pieces for i, e in enumerate(pc.edges)
              if e in ("side", "shoulder", "armhole", "underarm front", "underarm back", "cap")}
    ok10 = all((a >= b) if t is None else abs(a - b) <= t for _, a, b, t in G10.checks)
    check("the shirt at 1 cm: every side, shoulder, armhole and sleeve seam has 10 mm, the hems keep "
          "theirs, the seam checks pass, the stamp code changes",
          main10 == {10.0} and hem_sa(G10) == hem_sa(G15) and ok10 and G10.stamp != G15.stamp, str(main10))
    r0 = dict(copy.deepcopy(raw), pattern={"sa": 0})
    G0_ = W.build_garment("shirt", r0, m)
    left = {(pc.name, e) for pc in G0_.pieces for i, e in enumerate(pc.edges) if pc.sa[i] > 0 and not (e and "hem" in e)}
    check("'none': every edge but the hems is cut on the stitching line", not left, str(sorted(left)[:5]))
    # lengthen / shorten lines (IMPROVEMENTS.md, 18)
    bad18, n18 = [], 0
    for g in BUILDERS:
        Gl = W.build_garment(g, raw, m)
        ys = getattr(Gl, "adjust_lines", {})
        P_ = {pc.name: pc for pc in Gl.pieces}
        for edge in ("side", "panel seam", "back seam", "inseam"):
            dist = {}
            for nm, y in ys.items():
                pc = P_[nm]
                main_seam = (next((e for e in ("side", "panel seam", "back seam") if e in pc.edges), None)
                             if "armhole" in pc.edges or pc.name.endswith(("FACING", "LINING"))
                             and "cap" not in pc.edges else None)
                if (edge == "inseam" and "inseam" in pc.edges) or (edge != "inseam" and main_seam == edge
                                                                   and "inseam" not in pc.edges):
                    dist[nm] = W._run_y(pc, edge, "max") - y
            if len(dist) > 1:
                n18 += 1
                if max(dist.values()) - min(dist.values()) > 0.5:
                    bad18.append("%s %s: %s" % (g, edge, dist))
        sk = getattr(Gl, "adjust_lines_skirt", {})
        if g in ("skirt", "dress") and not sk:
            bad18.append("%s has no pair between the hip and the hem" % g)
        dist = {nm: W._run_y(P_[nm], "side", "max") - y for nm, y in sk.items() if "side" in P_[nm].edges}
        if len(dist) > 1:
            n18 += 1
            if max(dist.values()) - min(dist.values()) > 0.5:
                bad18.append("%s skirt: %s" % (g, dist))
        for nm, y in list(ys.items()) + list(sk.items()):
            if W._blocked(P_[nm], y):
                bad18.append("%s %s crosses a placement" % (g, nm))
    check("lengthen / shorten lines: on %d groups of pieces sewn together they are the same distance above "
          "the hem, none crosses a pocket or a dart, and the skirt and the dress have a second pair below "
          "the hip" % n18, n18 > 10 and not bad18, "; ".join(bad18[:4]))


def ruler_of(g):
    """One garment's pieces drawn from the printed numbers: (worst mm, how many) with a ruler, the same with a curve, pieces, curves."""
    raw, m = person()
    worst, n19, worst_c, n19c, n19all, curve_words = 0.0, 0, 0.0, 0, 0, 0
    for pc in W.build_garment(g, raw, m).pieces:
        n19all += 1
        d = W.paperless(pc)
        if not d:
            continue
        if d[0] == "outline":
            # curves as offsets from the line between two points: what a person draws from the
            # printed words (a smooth curve through the marks) is close to the cut line
            n19c += 1
            txt = W.paperless_text(d)
            curve_words += txt.count("curve ")
            Q = W.parse_paperless(txt) + np.array(pc.cutline, float).min(axis=0)
            worst_c = max(worst_c, W._gap(Q, np.array(pc.cutline, float)))
            continue
        n19 += 1
        Q = W.parse_paperless(W.paperless_text(d)) + np.array(pc.cutline).min(axis=0)
        A, B = Q, np.roll(Q, -1, axis=0)
        AB = B - A
        L2 = np.maximum((AB * AB).sum(axis=1), 1e-12)
        for q in np.array(pc.cutline):
            t = np.clip(((q - A) * AB).sum(axis=1) / L2, 0, 1)
            worst = max(worst, float(np.hypot(*(A + AB * t[:, None] - q).T).min()))
    return worst, n19, worst_c, n19c, n19all, curve_words


def ruler():
    raw, m = person()
    # paperless: draw simple pieces with a ruler (IMPROVEMENTS.md, 19)
    got = side_by_side([(ruler_of, (g,)) for g in BUILDERS], 6)
    worst, worst_c = max(r[0] for r in got), max(r[2] for r in got)
    n19, n19c, n19all, curve_words = (sum(r[k] for r in got) for k in (1, 3, 4, 5))
    check("%d pieces can be drawn with a ruler: rebuilt from the printed numbers, each is within 1 mm of "
          "its cut line (worst %.2f mm)" % (n19, worst), n19 > 20 and worst <= 1.0)
    check("%d curved pieces of %d can be drawn with a ruler and a curve (%d curves given as offsets): rebuilt "
          "from the printed words, each is within %.1f mm of its cut line both ways (worst %.2f mm)"
          % (n19c, n19all, curve_words, W.PAPERLESS_TOL, worst_c),
          n19c > 60 and curve_words > 100 and worst_c <= W.PAPERLESS_TOL)
    # and the words for a curve read back: a 100 x 60 mm piece with a 10 mm bulge on its top edge
    top_mid = lambda Q: Q[np.argmin(np.abs(Q[:, 0] - 50) + 1000 * (Q[:, 1] > 40)), 1]
    d_ = ("outline", [(0.0, 10.0), (100.0, 10.0), (100.0, 70.0), (0.0, 70.0)], [(50, [10]), None, None, None])
    d2_ = ("outline", d_[1], [(50, [-10]), None, None, None])
    check("a curve's words read back: 'curve 1-2 every 50 mm: 10' bulges the top edge 10 mm away from the piece "
          "at its middle, '-10' 10 mm into it",
          W.paperless_text(d_).endswith("; curve 1-2 every 50 mm: 10")
          and abs(top_mid(W.parse_paperless(W.paperless_text(d_))) - 0.0) < 0.6
          and abs(top_mid(W.parse_paperless(W.paperless_text(d2_))) - 20.0) < 0.6, W.paperless_text(d_))


def shrinking():
    raw, m = person()
    # fabric that shrinks, and saved fabrics (IMPROVEMENTS.md, 26)
    bad_p = []
    for txt_, want in (("4", (4.0, 0.0)), ("4%", (4.0, 0.0)), ("4x1", (4.0, 1.0)), ("4 x 1", (4.0, 1.0)),
                       ("4%/1%", (4.0, 1.0)), ("", None), ("0", None), ("2,5", (2.5, 0.0))):
        if W.parse_shrink(txt_) != want:
            bad_p.append(txt_)
    for txt_ in ("20", "abc", "4x1x2", "-3"):
        try:
            W.parse_shrink(txt_)
            bad_p.append(txt_)
        except ValueError:
            pass
    check("shrinkage reads '4', '4x1', '4%%/1%%', '2,5' and refuses 20%%, words and negatives; a 250 mm square "
          "washed to 240 x 247.5 shrank %s" % (W.shrink_from_square(250, 240, 247.5),),
          not bad_p and W.shrink_from_square(250, 240, 247.5) == (4.0, 1.0), str(bad_p))
    G0s, G1s = W.build_garment("shirt", raw, m), W.build_garment("shirt", raw, m)
    done_s = W.add_shrinkage(G1s, 4.0, 0.0)
    worst_a, worst_c, kept = 0.0, 0.0, True
    for p0, p1 in zip(G0s.pieces, G1s.pieces):
        if p1 not in done_s:
            kept &= np.allclose(np.array(p0.seam), np.array(p1.seam))
            continue
        d_ = np.array(p1.grain[1]) - np.array(p1.grain[0]) if p1.grain else np.array([0.0, 1.0])
        u_ = d_ / np.hypot(*d_)
        n_ = np.array([-u_[1], u_[0]])
        s0_, s1_ = np.array(p0.seam), np.array(p1.seam)
        worst_a = max(worst_a, abs(np.ptp(s1_ @ u_) / np.ptp(s0_ @ u_) - 1 / 0.96))
        worst_c = max(worst_c, abs(np.ptp(s1_ @ n_) / np.ptp(s0_ @ n_) - 1.0))
    by0, by1 = {p.name: p for p in G0s.pieces}, {p.name: p for p in G1s.pieces}
    side_ok = abs(by1["FRONT"].edge_len("side") - by1["BACK"].edge_len("side")) <= \
        abs(by0["FRONT"].edge_len("side") - by0["BACK"].edge_len("side")) + 0.5
    y0_ = W.garment_layouts(G0s)[0]["total"]
    y1_ = W.garment_layouts(G1s)[0]["total"]
    check("4%% shrinkage along the grain: the shirt's %d main-fabric pieces are cut 4.17%% longer along their own "
          "grain (off by %.5f) and no wider (%.5f); the interfacing-only piece is untouched; front and back side "
          "seams still match; the main fabric goes from %.0f to %.0f mm" % (len(done_s), worst_a, worst_c, y0_, y1_),
          len(done_s) >= 8 and worst_a < 1e-6 and worst_c < 1e-6 and kept and side_ok and y1_ > y0_
          and any("Shrinkage" in t for t in G1s.prep) and G1s.notes.get("shrink") == [4.0, 0.0])
    argv_ = app.wardrobe_argv(["shirt"], "p.json", "out", shrink="4x1")
    check("the app passes the shrinkage to the pieces, the print and the export (--shrink 4x1), and nothing "
          "when blank", argv_[-2:] == ["--shrink", "4x1"] and "--shrink" in app.paper_argv(["shirt"], "p", "o", "letter",
                                                                                          shrink="4")
          and "--shrink" in app.export_argv(["shirt"], "p", "o", shrink="4")
          and "--shrink" not in app.wardrobe_argv(["shirt"], "p", "o", shrink=" "), str(argv_))
    st_ = {}
    app.fabric_save(st_, " Denim ", dict(width="60in", nap=False, repeat="", uneven=False, shrink="4x1"))
    app.fabric_save(st_, "Linen", dict(width="150cm", nap=True, repeat="", uneven=False, shrink="3"))
    got_ = app.fabric_get(st_, "Denim")
    app.fabric_delete(st_, "Linen")
    try:
        app.fabric_save(st_, "  ", {})
        named = False
    except ValueError:
        named = True
    check("saved fabrics: kept under a name with every fabric field, listed, deleted, a fabric needs a name (%s)"
          % got_, got_ == dict(width="60in", nap=False, repeat="", uneven=False, shrink="4x1", weight="", along="", across="", overhang="")
          and app.fabric_names(st_) == ["Denim"] and named)
    app.fabric_save(st_, "Denim", dict(got_, weight="3,8", overhang="85"))
    import cloth
    now_ = cloth.numbers(app.fabric_get(st_, "Denim"))
    old_ = app.fabric_get({"fabrics": {"Old": dict(width="150cm", nap=True, repeat="", uneven=False, shrink="")}}, "Old")
    check("a fabric keeps the tests of how it hangs (%s); one saved before there were any hangs in the usual cloth" % now_,
          now_ == {"weight": 380.0, "reach": 85.0} and cloth.numbers(old_) == {})


def polish():
    raw, m = person()
    # app polish (IMPROVEMENTS.md, 22)
    reads = [round(app.parse_length(t, "in"), 1) for t in ("18 1/8", "18-1/8", '18 1/8"', "18⅛", "18.125")]
    check("'18 1/8' (and 18-1/8, the 1/8 character, 18.125) reads as 460.4 mm; 42 in shows as 42, 460.4 mm as 18 1/8, "
          "1/2 in as 1/2", reads == [460.4] * 5 and app.format_length(1066.8, "in") == "42"
          and app.format_length(460.375, "in") == "18 1/8" and app.format_length(12.7, "in") == "1/2"
          and app.parse_length("1/2", "in") == 12.7 and app.parse_length("45,5", "cm") == 455.0, str(reads))
    man_ = json.load(open(os.path.join(PROJECT, "models", "mens_sample.json")))
    keys_ = [k for k, _, _ in app.FIELDS]
    check("a person without bust measurements is shown none of the women's fields; with the darted "
          "block they are all there",
          not set(app.visible_fields(man_, keys_)) & app.WOMENS_ONLY
          and set(app.visible_fields(dict(man_, _block="darts"), keys_)) == set(keys_))
    check("the fit page's ranges read in the unit shown: %s" % app.range_text(-80, 150, "in"),
          app.range_text(-80, 150, "in") == "-3 1/8..+5 7/8 in" and app.range_text(-80, 150, "mm") == "-80..+150 mm")
    one = copy.deepcopy(raw)
    one["bicep"] = 225.0
    msg = [x for lv, k, x in app.inline_issues(one) if k == "bicep" and "would be about" in x]
    check("an upper arm out of proportion says what the chest predicts and what to ask",
          msg and "fullest part of the upper arm" in msg[0], str(app.inline_issues(one)))


# each in a process of its own; they share nothing
PARTS = (the_app, guards, fabrics, people_and_shapes, marks_and_sizes, ruler, shrinking, polish)


def told(name):
    """One part: (what it printed, whether all of it holds)."""
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        try:
            globals()[name]()
        except Exception:                                 # noqa: BLE001 - a part that stops is a failure, not the end of the others
            traceback.print_exc(file=said)
            RESULTS.append(False)
    return said.getvalue(), bool(RESULTS) and all(RESULTS)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("only", nargs="*", help="parts to run: %s (default: all)" % ", ".join(p.__name__ for p in PARTS))
    args = ap.parse_args(argv)
    names = [p.__name__ for p in PARTS if not args.only or p.__name__ in args.only]
    ok = bool(names)
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(len(names) or 1, max_tasks_per_child=1) as ex:
        for text, good in ex.map(told, names):
            print(text, end="", flush=True)
            ok = ok and good
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
