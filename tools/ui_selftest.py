#!/usr/bin/env python3
"""ui_selftest.py - run the app (in a throwaway Documents folder) with its SPM_UITEST hook:
the form reads back exactly (also after switching units), the bust-dart block shows and
hides the women's fields, the options fold and the advanced switch work. It opens the window
for a couple of seconds. Ends UITEST PASS / UITEST FAIL.

    python tools/ui_selftest.py
    python tools/ui_selftest.py --app "dist/Sewing Pattern Maker.app/Contents/MacOS/Sewing Pattern Maker"
                                    # the same test on a built app (build_mac.sh)
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    cmd = [sys.executable, os.path.join(HERE, "app.py")]
    if argv[:1] == ["--app"] and len(argv) > 1:
        cmd = [os.path.abspath(argv[1])]
    home = tempfile.mkdtemp()
    try:
        pdir = os.path.join(home, "Documents", "Sewing Patterns", "people")
        os.makedirs(pdir)
        shutil.copy(os.path.join(PROJECT, "models", "mens_sample.json"), os.path.join(pdir, "Sample man.json"))
        with open(os.path.join(home, "Documents", "Sewing Patterns", "settings.json"), "w") as f:
            json.dump({"person": "Sample man", "unit": "in"}, f)
        env = dict(os.environ, USERPROFILE=home, HOME=home, SPM_PAGE="measure", SPM_UITEST="1", PYTHONFAULTHANDLER="1")
        r = subprocess.run(cmd, env=env, cwd=PROJECT,
                           capture_output=True, text=True, timeout=180)
        print(r.stdout.strip())
        if r.returncode or "UITEST PASS" not in r.stdout:
            print("return code %s (closed by hand, or ended by itself, when nothing is said above)" % r.returncode)
            print(r.stderr[-4000:])
            print("UITEST FAIL")
            return 1
        return 0
    finally:
        shutil.rmtree(home, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
