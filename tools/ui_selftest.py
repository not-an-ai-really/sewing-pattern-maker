#!/usr/bin/env python3
"""ui_selftest.py - run the app (each time in a throwaway Documents folder) with its SPM_UITEST hook:
the form reads back exactly (also after switching units), the bust-dart block shows and
hides the women's fields, the options fold and the advanced switch work, saving, the design
window, the projector page and the 3D view. Its parts (app.UI_PARTS) run side by side, each in a
window of its own, for about a minute; the design window's a second time, as large as it opens on a
small screen (GitHub's machines have one of 1024x768). Ends UITEST PASS / UITEST FAIL.

    python tools/ui_selftest.py [part ...]
    python tools/ui_selftest.py --one     # all of it in one window, one part after the other
    python tools/ui_selftest.py design --screen 1024x768     # as on a screen of that size
    python tools/ui_selftest.py --app "dist/Sewing Pattern Maker.app/Contents/MacOS/Sewing Pattern Maker"
                                    # the same test on a built app (build_mac.sh)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
SMALL = "1024x768"


def larger(size):
    """Is this computer's screen larger than that?"""
    import tkinter
    root = tkinter.Tk()
    root.withdraw()
    here = root.winfo_screenwidth(), root.winfo_screenheight()
    root.destroy()
    return any(a > int(b) for a, b in zip(here, size.split("x")))


def window(cmd, part, screen=None):
    """The app with these parts of its test (names with commas between, "1" for all), alone in a home folder, its windows as on a screen of
    another size when one is given: (what it said, did it pass)."""
    home, t0 = tempfile.mkdtemp(), time.time()
    try:
        pdir = os.path.join(home, "Documents", "Sewing Patterns", "people")
        os.makedirs(pdir)
        shutil.copy(os.path.join(PROJECT, "models", "mens_sample.json"), os.path.join(pdir, "Sample man.json"))
        with open(os.path.join(home, "Documents", "Sewing Patterns", "settings.json"), "w") as f:
            json.dump({"person": "Sample man", "unit": "in"}, f)
        env = dict(os.environ, USERPROFILE=home, HOME=home, SPM_PAGE="measure", SPM_UITEST=part, PYTHONFAULTHANDLER="1", PYTHONIOENCODING="utf-8")
        if screen:
            env["SPM_SCREEN"] = screen
        try:
            r = subprocess.run(cmd, env=env, cwd=PROJECT, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300)
        except subprocess.TimeoutExpired as ex:
            return "no end after 300 s (%s)\n%s" % (part, (ex.stderr or b"")[-2000:]), False
        said = ["as on a screen of %s:" % screen] * bool(screen) + [ln for ln in r.stdout.splitlines() if not ln.startswith("UITEST ")]
        good = r.returncode == 0 and "UITEST PASS" in r.stdout and any("PASS" in ln for ln in said)
        if not good:
            said += ["%s: return code %s (closed by hand, or ended by itself, when nothing is said above)" % (part, r.returncode), r.stderr[-4000:]]
        return "\n".join(said + ["  (%s: %.0f s)" % (part, time.time() - t0)]), good
    finally:
        shutil.rmtree(home, ignore_errors=True)


def main(argv=None):
    sys.path.insert(0, HERE)
    from app import UI_PARTS
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("parts", nargs="*", help="of %s (default: all)" % ", ".join(UI_PARTS))
    ap.add_argument("--one", action="store_true", help="in one window")
    ap.add_argument("--screen", metavar="WxH", help="the windows as large as on such a screen (default: this one; and the design window on %s too)" % SMALL)
    ap.add_argument("--at-once", type=int, default=max(2, (os.cpu_count() or 4) // 2), metavar="N",
                    help="so many windows side by side (default: one for two cores: they sew in processes of their own, and wait for them only so long)")
    ap.add_argument("--app", help="a built app to test instead of tools/app.py")
    args = ap.parse_args(argv)
    odd = [p for p in args.parts if p not in UI_PARTS]
    if odd:
        ap.error("no such part: %s" % ", ".join(odd))
    cmd = [os.path.abspath(args.app)] if args.app else [sys.executable, os.path.join(HERE, "app.py")]
    todo = args.parts or list(UI_PARTS)
    todo = [(p, args.screen) for p in ([",".join(todo)] if args.one else todo)]
    if not args.parts and not args.one and not args.screen and larger(SMALL):
        todo.append(("design", SMALL))
    # the outfit first and the design window last: the two that sew the most do so side by side for as short as can be
    first = sorted(todo, key=lambda p: (p[0] == "design") - (p[0] == "outfit"))
    with ThreadPoolExecutor(max(1, min(len(todo), args.at_once))) as ex:
        done = dict(zip(first, ex.map(lambda p: window(cmd, *p), first)))
    got = [done[p] for p in todo]
    for said, _ in got:
        print(said)
    ok = all(good for _, good in got)
    print("UITEST %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
