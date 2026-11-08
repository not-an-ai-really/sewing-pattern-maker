#!/usr/bin/env python3
"""safe_output_selftest.py — regression checks for the output-safety batch.

    python tools\\safe_output_selftest.py

Covers the failures that used to let a bad or stale pattern through:
    - wardrobe.write_index accepts the documented fit/adjust sections
    - fit.validate_measurements refuses impossible values
    - paper.py and export.py use the same measurement gate
    - keystone.show expands a folder of JPG frames, not only PNG
    - importing womens before garments no longer hits a circular import
    - app JSON writes go through a temp file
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

    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
