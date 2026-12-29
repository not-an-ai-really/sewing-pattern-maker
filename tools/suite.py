#!/usr/bin/env python3
"""
suite.py - every self-test of run_selftest.bat, side by side.

    python tools\\suite.py                 all of them (the list is run_selftest.bat itself: nothing is kept twice)
    python tools\\suite.py drape parts     only those with one of these words in their command
    python tools\\suite.py --keep-going    the rest too after one has failed
    python tools\\suite.py --copy          on a copy of the project as it is now (work on the files can go on meanwhile)

run_selftest.bat runs the tests one after the other and stops at the first that fails; it is what counts before a commit
on a computer with few cores. This runs the same commands, as many at once as there are cores for (a test that starts
processes of its own counts for all of them), the longest first, prints what failed in full and how long each took. The test that opens
the app's window runs by itself at the end: it works with real clicks and waits.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
TIMES = os.path.join(PROJECT, "out", "suite_times.json")
TAKES = {"design.py": 8, "p2_selftest.py": 6, "drape.py": 6, "sweep.py": 6, "stress.py": 6, "parts.py": 5, "pockets.py": 4, "linings.py": 4, "labels.py": 3, "live.py": 2, "cloth.py": 8, "g3d.py": 8, "outfits.py": 3, "poses.py": 4, "sewn.py": 8, "needs.py": 10, "shapes_selftest.py": 6, "wear.py": 6, "pattern_io.py": 6, "pdfjoin.py": 8}     # processes a test starts
ALONE = ("ui_selftest.py",)


def commands(root=PROJECT):
    """[(title, [arguments after python])] as run_selftest.bat has them."""
    out, title = [], ""
    with open(os.path.join(root, "run_selftest.bat"), encoding="utf-8") as f:
        for line in f:
            m = re.match(r"echo === (.*) ===", line)
            if m:
                title = m.group(1)
            m = re.match(r"python (.*?) \|\| goto fail", line)
            if m:
                out.append((title, m.group(1).replace("\\", "/").split()))
    return out


def run(todo, root=PROJECT, room=None, keep_going=True, log=lambda t: print(t, flush=True)):
    """Runs them; -> [(title, arguments, return code, seconds, output)] in the order of the list."""
    room = room or max(2, (os.cpu_count() or 2) - 4)
    try:
        with open(TIMES, encoding="utf-8") as f:
            times = json.load(f)
    except (OSError, ValueError):
        times = {}
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1", **{k: "1" for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS")})
    takes = lambda a: min(room, TAKES.get(os.path.basename(a[0]), 1))
    key = lambda a: " ".join(a)
    alone = lambda a: os.path.basename(a[0]) in ALONE
    wait = sorted(range(len(todo)), key=lambda i: (alone(todo[i][1]), -times.get(key(todo[i][1]), 30.0)))
    on, got, bad = {}, {}, False
    while wait or on:
        used = sum(takes(todo[i][1]) for i in on)
        for i in list(wait):
            a = todo[i][1]
            if (bad and not keep_going) or (alone(a) and on) or used + takes(a) > room:
                continue
            f = tempfile.TemporaryFile()
            on[i] = (subprocess.Popen([sys.executable] + a, cwd=root, stdout=f, stderr=subprocess.STDOUT, env=env), f, time.time())
            wait.remove(i)
            used += takes(a)
            if alone(a):
                break
        if bad and not keep_going and not on:
            break
        time.sleep(0.1)
        for i, (p, f, t0) in list(on.items()):
            if p.poll() is None:
                continue
            f.seek(0)
            text = f.read().decode("utf-8", "replace")
            f.close()
            del on[i]
            sec = time.time() - t0
            got[i] = (todo[i][0], todo[i][1], p.returncode, sec, text)
            times[key(todo[i][1])] = round(sec, 1)
            log("  [%s] %6.1f s  %s" % ("PASS" if p.returncode == 0 else "FAIL", sec, key(todo[i][1])))
            if p.returncode:
                bad = True
                log("\n".join("      " + q for q in (([q for q in text.splitlines() if "FAIL" in q] + ["..."]) if len(text) > 6000 else [])
                              + text.splitlines()[-40:]))
    os.makedirs(os.path.dirname(TIMES), exist_ok=True)
    with open(TIMES, "w", encoding="utf-8") as f:
        json.dump(times, f, indent=0, sort_keys=True)
    return [got[i] for i in sorted(got)]


def snapshot(to):
    """The project as it is now, without what is ignored (but with the licence file the build wrote), copied to a new folder."""
    import shutil
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=PROJECT, capture_output=True, check=True).stdout.decode("utf-8").split("\0")
    for n in [n for n in names if n] + ["THIRD_PARTY_LICENSES.txt"]:
        src, dst = os.path.join(PROJECT, n), os.path.join(to, n)
        if os.path.isfile(src):
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
    os.makedirs(os.path.join(to, "out"), exist_ok=True)
    return to


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("words", nargs="*", help="only the tests with one of these words in their command")
    ap.add_argument("--root", default=PROJECT, help="another copy of the project")
    ap.add_argument("--keep-going", action="store_true", help="run the rest after one has failed")
    ap.add_argument("--copy", action="store_true", help="test a copy of the project as it is now")
    args = ap.parse_args(argv)
    if args.copy:
        with tempfile.TemporaryDirectory(prefix="spm_suite_", ignore_cleanup_errors=True) as td:
            return main([w for w in (sys.argv[1:] if argv is None else argv) if w != "--copy"] + ["--root", snapshot(td)])
    todo = [c for c in commands(args.root) if not args.words or any(w in " ".join(c[1]) for w in args.words)]
    if not todo:
        print("no test has %s in its command" % " or ".join(args.words))
        return 2
    t0 = time.time()
    got = run(todo, args.root, keep_going=args.keep_going)
    failed = [g for g in got if g[2]]
    print("%d of %d tests in %.0f s (%.0f s one after the other), %d failed" % (len(got), len(todo), time.time() - t0, sum(g[3] for g in got), len(failed)))
    print("SUITE %s" % ("PASS" if not failed and len(got) == len(todo) else "FAIL"))
    return 0 if not failed and len(got) == len(todo) else 1


if __name__ == "__main__":
    sys.exit(main())
