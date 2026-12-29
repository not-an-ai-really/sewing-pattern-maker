#!/usr/bin/env python3
"""safe_output_selftest.py — regression checks for the output-safety batch.

    python tools\\safe_output_selftest.py

Covers the failures that used to let a bad or stale pattern through:
    - wardrobe.write_index accepts the documented fit/adjust sections
    - fit.validate_measurements refuses impossible values and bad second readings
    - wardrobe, paper and export share the measurement + seam-check gate
    - forced output is stamped; failed wardrobe output is not promoted
    - keystone.show expands a folder of JPG frames, not only PNG
    - importing womens before garments no longer hits a circular import
    - app JSON writes go through a temp file; corrupt settings are moved aside
    - app frame swap replaces the old folder; --help/--version exit cleanly
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import export
import fit
import keystone
import output_safety
import paper
import wardrobe


def main():
    ok = True

    def check(name, condition, detail=""):
        nonlocal ok
        passed = bool(condition)
        ok = ok and passed
        print("  [%s] %s%s" % ("PASS" if passed else "FAIL", name,
                              ("  " + detail) if detail and not passed else ""))

    with tempfile.TemporaryDirectory() as td:
        raw = {"height": 1800, "chest": 1000,
               "fit": {"all": "slim"}, "adjust": {"sleeve_length": 10}}
        try:
            wardrobe.write_index(td, [], raw, [])
            index = os.path.join(td, "index.html")
            text = open(index, encoding="utf-8").read()
            check("write_index accepts fit/adjust",
                  "Fit style" in text and "slim" in text and "+10 mm" in text
                  and not os.path.exists(index + ".tmp"))
        except Exception as ex:
            check("write_index accepts fit/adjust", False, repr(ex))

        try:
            fit.validate_measurements({"height": -1}, "mm")
            check("validation rejects impossible values", False)
        except fit.MeasurementError:
            check("validation rejects impossible values", True)

        bad = os.path.join(td, "bad.json")
        with open(bad, "w", encoding="utf-8") as f:
            json.dump({"height": 1800, "chest": -10, "waist_body": 900, "seat": 1000,
                       "neck": 400, "shoulder": 450, "nape_waist": 450, "sleeve": 600,
                       "bicep": 300, "wrist": 180, "pant_waist": 900, "inseam": 800,
                       "rise": 250}, f)
        paper_out = os.path.join(td, "paper")
        export_out = os.path.join(td, "export")
        with contextlib.redirect_stdout(io.StringIO()):
            rc_paper = paper.main(["--only", "shirt", "--measurements", bad, "--out", paper_out])
            rc_export = export.main(["--only"] + ["shirt"] + ["--measurements", bad,
                                                              "--out", export_out])
        check("paper refuses invalid measurements", rc_paper == 2, "returned %s" % rc_paper)
        check("export refuses invalid measurements", rc_export == 2, "returned %s" % rc_export)
        check("refused outputs were not created",
              not os.path.exists(paper_out) and not os.path.exists(export_out))

        frames = os.path.join(td, "frames")
        os.makedirs(frames)
        for name in ("a.png", "b.jpg", "c.jpeg"):
            open(os.path.join(frames, name), "wb").close()
        files = keystone._expand_patterns([frames])
        check("show expands PNG + JPG folders",
              {os.path.basename(f) for f in files} == {"a.png", "b.jpg", "c.jpeg"})

        import app
        atomic = os.path.join(td, "atomic.json")
        app._write_json(atomic, {"ok": True})
        check("app JSON write is atomic",
              json.load(open(atomic, encoding="utf-8")) == {"ok": True}
              and not os.path.exists(atomic + ".tmp"))

        old = os.path.join(td, "frames_old")
        new = os.path.join(td, "frames_building")
        os.makedirs(old)
        os.makedirs(new)
        open(os.path.join(old, "old.txt"), "w").close()
        open(os.path.join(new, "new.txt"), "w").close()
        app._replace_dir(new, old)
        check("app frame swap replaces the old folder",
              os.path.exists(os.path.join(old, "new.txt"))
              and not os.path.exists(os.path.join(old, "old.txt"))
              and not os.path.exists(new) and not os.path.exists(old + ".old"))

    code = "import sys; sys.path.insert(0, %r); import womens" % HERE
    run = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    check("import womens works before import garments", run.returncode == 0,
          (run.stderr or run.stdout).strip())

    # output gate: a failed seam check blocks paper and export, force stamps the output
    import types
    from unittest import mock
    pc = types.SimpleNamespace(stamp="BAD")
    fake = types.SimpleNamespace(title="Bad shirt", key="bad", checks=[("side", 10.0, 20.0, 0.5)],
                                 pieces=[pc], stamp="BAD")
    try:
        output_safety.require_checks(fake)
        blocked = False
    except output_safety.OutputBlocked:
        blocked = True
    output_safety.mark_warning(fake, "SEAM CHECK FAILED")
    check("failed seam checks block output and forced output is stamped",
          blocked and "SEAM CHECK FAILED" in fake.stamp and pc.stamp == fake.stamp)
    with tempfile.TemporaryDirectory() as td:
        valid = os.path.join(HERE, "..", "models", "measurements.json")
        for mod, label in ((paper, "paper"), (export, "export")):
            out = os.path.join(td, label)
            with mock.patch.object(wardrobe, "build_garment", return_value=fake):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = mod.main(["--only", "shirt", "--measurements", valid, "--out", out])
            check("%s refuses a garment whose seam checks fail" % label,
                  rc == 2 and not os.path.exists(out), "returned %s" % rc)
        bad_g = types.SimpleNamespace(
            title="Bad shirt", key="bad", checks=[("side", 10.0, 20.0, 0.5)], pieces=[], steps=[],
            design={"options": {}, "edits": []}, design_notes=[], folder="bad", body={})
        out = os.path.join(td, "wardrobe")
        with mock.patch.object(wardrobe, "build_garment", return_value=bad_g):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = wardrobe.main(["--measurements", valid, "--out", out])
        check("wardrobe does not write or index a garment whose seam checks fail",
              rc == 1 and not os.path.exists(os.path.join(out, "bad"))
              and os.path.exists(os.path.join(out, "BUILD_FAILED.txt")), "returned %s" % rc)
        forced = types.SimpleNamespace(
            title="Bad shirt", key="bad", checks=[("side", 10.0, 20.0, 0.5)], pieces=[], steps=[],
            design={"options": {}, "edits": []}, design_notes=[], folder="bad", body={}, stamp="BAD")
        with mock.patch.object(wardrobe, "build_garment", return_value=forced), \
                mock.patch.object(wardrobe, "write_staged", return_value=(True, "1")):
            with contextlib.redirect_stdout(io.StringIO()):
                wardrobe.main(["--only", "shirt", "--force", "--measurements", valid, "--out", out])
        check("wardrobe --force writes only through the warning-stamped path",
              "SEAM CHECK FAILED" in forced.stamp)

    # second readings get the same finite / range checks as the first
    raw = json.load(open(os.path.join(HERE, "..", "models", "measurements.json"), encoding="utf-8"))
    raw["_second"] = {"chest": float("inf")}
    issues = fit.check_measurements(raw)
    check("a non-finite second reading is an error",
          any(level == "error" and key == "chest" for level, key, _ in issues))

    # app: corrupt settings are preserved, not silently overwritten; CLI help/version exit
    import app
    with tempfile.TemporaryDirectory() as td:
        bad_settings = os.path.join(td, "settings.json")
        with open(bad_settings, "w", encoding="utf-8") as f:
            f.write("{not json")
        old_data_dir = app.data_dir
        app.data_dir = lambda: td
        try:
            app.load_settings()
        finally:
            app.data_dir = old_data_dir
        kept = [n for n in os.listdir(td) if n.startswith("settings.bad")]
        check("corrupt app settings are moved aside", len(kept) == 1 and not os.path.exists(bad_settings))
    for flag in ("--help", "--version"):
        run = subprocess.run([sys.executable, os.path.join(HERE, "app.py"), flag],
                             capture_output=True, text=True, timeout=30)
        check("app %s exits without opening the window" % flag,
              run.returncode == 0 and "Sewing" in (run.stdout + run.stderr),
              (run.stderr or run.stdout)[:200])

    # the app's one-build pipeline: one draft feeds pieces, PDF and SVG
    import pipeline
    raw, m = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "measurements.json"))
    with tempfile.TemporaryDirectory() as td:
        res = pipeline.build_outputs("vest", raw, m, td, name="Pipeline test",
                                     export_formats=("svg",), log=lambda _s: None)
        check("the app pipeline writes pieces, PDF and SVG from one draft",
              res["ok"] and os.path.isdir(os.path.join(td, "vest", "pieces"))
              and os.path.exists(res["pdf"]["out"]) and len(res["files"]) == 1
              and os.path.exists(res["files"][0]))

    # several garments side by side: the same files as one after the other, and a stop leaves the rest
    with tempfile.TemporaryDirectory() as td:
        def files(sub):
            out = {}
            for at, _, names in os.walk(os.path.join(td, sub)):
                for n in names:
                    with open(os.path.join(at, n), "rb") as f:
                        data = f.read()
                    out[os.path.relpath(os.path.join(at, n), os.path.join(td, sub))] = None if n.endswith(".pdf") else data      # (a PDF has its time in it)
            return out
        keys, opts, said, went = ["skirt", "tee", "muslin_top"], dict(name="Pipeline test", export_formats=("svg",)), {}, []
        rw, mw = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "womens_sample.json"))
        good = [pipeline.build_many(keys, rw, mw, os.path.join(td, sub), opts, begun=lambda n, k: went.append(n),
                                    log=said.setdefault(sub, []).append, workers=w) for sub, w in (("one", 1), ("three", 3))]
        a, b = files("one"), files("three")
        drop = lambda lines: [ln for ln in lines if "booklet" not in ln]
        check("three garments built side by side: the same %d files as one after the other, the same words in the same order" % len(a),
              all(good) and len(a) > 30 and a == b and drop(said["one"]) == drop(said["three"]) and went == [0, 1, 2, 3] * 2,
              str((good, sorted(set(a) ^ set(b))[:4], [k for k in a if a[k] != b.get(k)][:4], went)))
        check("a build that is stopped says so and leaves no half-written folder",
              not pipeline.build_many(keys, rw, mw, os.path.join(td, "stop"), opts, cancelled=lambda: True, log=lambda s: None)
              and not [n for n in (os.listdir(os.path.join(td, "stop")) if os.path.isdir(os.path.join(td, "stop")) else []) if n.endswith(".building")])

    # a build's identity: the projector uses it to refuse pieces made from an older
    # design, shrinkage or stripe setting (projection must not be stale)
    import copy as copy_mod
    raw0, m0 = wardrobe.load_measurements(os.path.join(HERE, "..", "models", "measurements.json"))
    G0 = wardrobe.build_garment("vest", raw0, m0, name="Identity test")
    want0 = wardrobe.expected_build_info("vest", raw0, name="Identity test")
    with tempfile.TemporaryDirectory() as td:
        written = wardrobe.write_build_info(G0, td)
        have0 = wardrobe.read_build_info(td)
        same = wardrobe.build_matches(have0, want0) and have0 == written
        changed = copy_mod.deepcopy(raw0)
        changed["chest"] = float(changed["chest"]) + 20
        want_changed = wardrobe.expected_build_info("vest", changed, name="Identity test")
        stale = not wardrobe.build_matches(have0, want_changed)
        want_shrink = wardrobe.expected_build_info("vest", raw0, name="Identity test",
                                                    shrink=(4.0, 1.0), stripes=(50.0, 0.0), uneven=True)
        stale_opts = not wardrobe.build_matches(have0, want_shrink)
        missing = wardrobe.read_build_info(os.path.join(td, "nope")) is None
        pdir = os.path.join(td, "pieces")
        os.makedirs(pdir)
        for name in written["files"]:
            open(os.path.join(pdir, name), "wb").close()
        complete = wardrobe.current_build(td, want0) is not None
        os.remove(os.path.join(pdir, written["files"][0]))
        partial = wardrobe.current_build(td, want0) is None
        stale_dir = wardrobe.current_build(td, want_changed) is None
    check("build.json says what the pieces were made from, and notices a measurement, "
          "shrink or stripe change; a complete pieces folder is reusable, a missing piece is not",
          same and stale and stale_opts and missing and complete and partial and stale_dir)
    check("the stamp's stable mark is the same on any day and matches the built garment",
          G0.mark == wardrobe.stamp_mark("vest", raw0, name="Identity test")
          and G0.mark[0].startswith("#") and G0.stamp.endswith(" · ".join(G0.mark)))

    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
