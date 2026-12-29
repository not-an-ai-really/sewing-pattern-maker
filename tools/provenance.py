#!/usr/bin/env python3
"""provenance.py - where the app's outside code and ideas come from.

1. THIRD_PARTY_LICENSES.txt: the licence texts of every library the app bundles (the ones in
   requirements.txt and everything they need), of Python and of Tcl/Tk. They are read from
   the installed packages themselves, so the file always matches the versions that were
   built. build_exe.bat and build_mac.sh write it and put it inside the app; the Help page
   opens it.
2. docs/3d_sources.md: the provenance log of the 3D work (IMPROVEMENTS_3D.md, 3D-0). Every
   outside library a 3D module imports must have a line in its Libraries table, and every
   3D module must be named in it.

    python tools/provenance.py --write THIRD_PARTY_LICENSES.txt
    python tools/provenance.py --check-build build/SewingPatternMaker/Analysis-00.toc
                                    (after PyInstaller: the file covers every library it bundled)
    python tools/provenance.py --selftest
    SewingPatternMaker.exe --tool provenance --bundled      (the built app carries the file)
"""
import argparse
import ast
import os
import re
import sys
import sysconfig

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.abspath(os.path.join(HERE, ".."))
LICENCE_FILE = "THIRD_PARTY_LICENSES.txt"
LOG = os.path.join(PROJECT, "docs", "3d_sources.md")
# the modules the 3D provenance log covers (IMPROVEMENTS_3D.md); the ones that exist are checked
THREE_D_MODULES = ("aama", "assemble3d", "body3d", "view3d", "drape", "live", "pane3d", "trim3d", "cloth", "g3d", "poses")
# also bundled when present: the build tool whose bootloader starts the .exe
OPTIONAL = ("pyinstaller",)

_LICENCE_NAME = re.compile(r"(?i)^(licen[cs]e|copying|notice)")


def _key(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def requirements(path=None):
    """The top-level libraries in requirements.txt (names only)."""
    path = path or os.path.join(PROJECT, "requirements.txt")
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(re.match(r"[A-Za-z0-9_.\-]+", line).group(0))
    return out


def closure(names):
    """{key: Distribution} for names and every distribution they need on this computer, in
    the order found. Requirements behind an extra, or whose marker is false here, are left out."""
    import importlib.metadata as md
    try:
        from packaging.markers import Marker
    except ImportError:                                  # (packaging comes with matplotlib)
        Marker = None
    seen, todo = {}, list(names)
    while todo:
        n = todo.pop(0)
        k = _key(n)
        if k in seen:
            continue
        seen[k] = md.distribution(n)
        for r in seen[k].requires or []:
            name = re.match(r"[A-Za-z0-9_.\-]+", r).group(0)
            if ";" in r:
                marker = r.split(";", 1)[1]
                if "extra" in marker:
                    continue
                if Marker is not None and not Marker(marker).evaluate():
                    continue
            todo.append(name)
    return seen


def licence_files(dist):
    """[(path inside the package, text)] of a distribution's licence, copying and notice files
    (PEP 639 licenses/ folders included: numpy and pypdfium2 put the licences of the code
    they bundle there; matplotlib its fonts' next to them)."""
    out = []
    for f in dist.files or []:
        parts = str(f).replace("\\", "/").split("/")
        if parts[-1].endswith((".py", ".pyc")):
            continue
        if _LICENCE_NAME.match(parts[-1]) or any(p.lower() == "licenses" for p in parts[:-1]):
            try:
                text = dist.locate_file(f).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            if text.strip():
                out.append(("/".join(parts), text))
    return out


def licence_summary(dist):
    """One line: the package's own licence statement (SPDX expression where it gives one)."""
    md_ = dist.metadata
    if md_.get("License-Expression"):
        return md_["License-Expression"]
    lic = (md_.get("License") or "").strip()
    if lic and "\n" not in lic and len(lic) < 80:
        return lic
    cls = [c.split("::")[-1].strip() for c in md_.get_all("Classifier") or [] if c.startswith("License ::")]
    return ", ".join(cls) or (lic.splitlines()[0][:80] if lic else "see the text below")


def runtime_licences():
    """[(title, path)] of Python's and Tcl/Tk's licences, which every built app carries."""
    out = []
    for p in (os.path.join(sys.base_prefix, "LICENSE.txt"), os.path.join(sys.base_prefix, "LICENSE"),
              os.path.join(sysconfig.get_paths()["stdlib"], "LICENSE.txt")):
        if os.path.isfile(p):
            out.append(("Python %d.%d.%d" % sys.version_info[:3], p))
            break
    try:
        import tkinter
        tcl = tkinter.Tcl()
        lib = tcl.eval("info library")
        ver = tcl.eval("info patchlevel")
    except Exception:
        return out
    tcl_terms = os.path.join(lib, "license.terms")
    parent = os.path.dirname(lib)
    tk_terms = next((os.path.join(parent, d, "license.terms") for d in sorted(os.listdir(parent))
                     if d.startswith("tk8") and os.path.isfile(os.path.join(parent, d, "license.terms"))),
                    None) if os.path.isdir(parent) else None
    # Tcl and Tk ship the same terms; python.org's Windows Python carries only Tk's copy
    if os.path.isfile(tcl_terms) and tk_terms:
        out += [("Tcl %s" % ver, tcl_terms), ("Tk %s" % ver, tk_terms)]
    elif os.path.isfile(tcl_terms) or tk_terms:
        out.append(("Tcl and Tk %s (one licence covers both)" % ver, tk_terms or tcl_terms))
    return out


def collect():
    """[(title, licence summary, [(where, text)])]: the runtime first, then every library."""
    import importlib.metadata as md
    entries = []
    for title, path in runtime_licences():
        with open(path, encoding="utf-8", errors="replace") as f:
            entries.append((title, "see the text below", [(os.path.basename(path), f.read())]))
    dists = closure(requirements())
    for name in OPTIONAL:
        try:
            dists.setdefault(_key(name), md.distribution(name))
        except md.PackageNotFoundError:
            pass
    for k, d in dists.items():
        summary = licence_summary(d)
        if k == "pyinstaller":
            summary += ", with an exception for the bootloader inside the apps it builds"
        entries.append(("%s %s" % (d.metadata["Name"], d.version), summary, licence_files(d)))
    return entries


def write(path):
    entries = collect()
    rule = "=" * 78
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("Sewing Pattern Maker: licences of the software it includes\n\n"
                "The app is made with the programs and libraries below. Each keeps its own licence; "
                "the full\ntexts follow, as their authors ship them. The app's own code, pictures and "
                "sample files are\nnot covered by these licences.\n\n")
        for title, summary, files in entries:
            f.write("  %-34s %s\n" % (title, summary))
        for title, summary, files in entries:
            f.write("\n\n%s\n%s   (%s)\n%s\n" % (rule, title, summary, rule))
            for where, text in files:
                f.write("\n----- %s -----\n\n%s\n" % (where, text.rstrip()))
    return entries


def bundled_distributions(toc):
    """{distribution key: [top-level names]} of the installed libraries a PyInstaller build
    took in, from its Analysis-00.toc (a Python literal: (name, path, kind) entries)."""
    import importlib.metadata as md
    with open(toc, encoding="utf-8") as f:
        data = ast.literal_eval(f.read())
    tops = set()

    def walk(x):
        if isinstance(x, (list, tuple)):
            if len(x) == 3 and all(isinstance(v, str) for v in x) and x[2] in (
                    "PYMODULE", "EXTENSION", "BINARY", "DATA", "PYSOURCE"):
                name = x[0].replace("\\", "/")
                top = name.split("/")[0] if "/" in name else name.split(".")[0]
                tops.add(top[:-5] if top.endswith(".libs") else top)
                return
            for v in x:
                walk(v)
    walk(data)
    owners = md.packages_distributions()
    out = {}
    for t in sorted(tops):
        for d in owners.get(t, []):
            out.setdefault(_key(d), []).append(t)
    return out


def check_build(toc):
    """Problems: libraries a build bundles that THIRD_PARTY_LICENSES.txt does not cover (an
    optional import of a package that happens to be installed on the building computer, such
    as OpenCV for pypdfium2's own command line). [] if every one is covered."""
    covered = set(closure(requirements())) | {_key(n) for n in OPTIONAL}
    return ["the build bundles %s (as %s), which requirements.txt does not bring in: exclude it in the build "
            "script (--exclude-module %s) or add it to requirements.txt" % (d, ", ".join(t), t[0])
            for d, t in bundled_distributions(toc).items() if d not in covered]


def check_bundled(folder):
    """Problems with the licence file a built app carries in folder (sys._MEIPASS): [] if fine."""
    p = os.path.join(folder, LICENCE_FILE)
    if not os.path.isfile(p):
        return ["%s is not in the app" % LICENCE_FILE]
    with open(p, encoding="utf-8", errors="replace") as f:
        text = f.read()
    need = ["Python", "numpy", "matplotlib", "pillow", "pypdfium2", "pypdf", "sv-ttk"]
    return ["no licence for %s" % n for n in need
            if not re.search(r"(?im)^%s \d" % re.escape(n).replace(r"\-", "[-_]"), text)]


# ------------------------------------------------------------------ the 3D provenance log

def outside_imports(path):
    """Top-level names a module imports that are neither the standard library nor this
    app's own modules."""
    local = {f[:-3] for f in os.listdir(os.path.dirname(path)) if f.endswith(".py")}
    with open(path, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            names.add(n.module.split(".")[0])
    return sorted(x for x in names if x not in sys.stdlib_module_names and x not in local)


def log_libraries(path=LOG):
    """The import names in the log's Libraries table (its first column)."""
    with open(path, encoding="utf-8") as f:
        text = f.read()
    sec = re.search(r"(?ms)^## Libraries\s*$(.*?)(?=^## |\Z)", text)
    if not sec:
        return set()
    out = set()
    for line in sec.group(1).splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")] if line.strip().startswith("|") else []
        if cells and not set(cells[0]) <= set("-: ") and cells[0].lower() != "import":
            out.add(cells[0].strip("`").strip())
    return out


def check_log(modules=None, log=LOG, folder=HERE):
    """Problems with the 3D provenance log: [] if every 3D module that exists is named in the
    log and every outside library it imports has a line in the Libraries table."""
    probs = []
    with open(log, encoding="utf-8") as f:
        text = f.read()
    libs = log_libraries(log)
    for m in modules or THREE_D_MODULES:
        p = os.path.join(folder, m + ".py")
        if not os.path.isfile(p):
            continue
        if "%s.py" % m not in text:
            probs.append("%s.py is not named in %s" % (m, os.path.basename(log)))
        probs += ["%s.py imports %s, which has no line in the Libraries table" % (m, x)
                  for x in outside_imports(p) if x not in libs]
    return probs


# ------------------------------------------------------------------ selftest

def selftest():
    import importlib.metadata as md
    import shutil
    import tempfile
    fails = []

    def check(ok, what):
        print("  [%s] %s" % ("PASS" if ok else "FAIL", what))
        if not ok:
            fails.append(what)
    dists = closure(requirements())
    bare = [k for k, d in dists.items() if not licence_files(d)]
    check(len(dists) >= 6 and not bare, "every bundled library has its licence text: %d libraries (%s)%s" % (
        len(dists), ", ".join(dists), "; none for %s" % bare if bare else ""))
    # every outside import of the app's code belongs to a library in that list
    owners = md.packages_distributions()
    names = {_key(n) for n in dists}
    stray = []
    for f in sorted(os.listdir(HERE)):
        if f.endswith(".py"):
            for x in outside_imports(os.path.join(HERE, f)):
                if not {_key(d) for d in owners.get(x, [x])} & names:
                    stray.append("%s (%s)" % (x, f))
    check(not stray, "every library the app's code imports is in requirements.txt or needed by one that is%s" % (
        ": not %s" % ", ".join(stray) if stray else ""))
    rt = [t for t, _ in runtime_licences()]
    want = ("Python", "Tcl", "Tk") if sys.platform == "win32" else ("Python",)
    check(all(any(re.search(r"\b%s\b" % w, t) for t in rt) for w in want),
          "Python's and Tcl/Tk's licences are found (%s)" % ", ".join(rt))
    tmp = tempfile.mkdtemp()
    try:
        out = os.path.join(tmp, LICENCE_FILE)
        entries = write(out)
        size = os.path.getsize(out)
        check(size > 50000 and len(entries) >= len(dists) + 1 and not check_bundled(tmp),
              "%s is written: %d entries, %.0f KB, and a built app carrying it passes --bundled" % (
                  LICENCE_FILE, len(entries), size / 1024))
        os.remove(out)
        check(check_bundled(tmp) == ["%s is not in the app" % LICENCE_FILE], "--bundled notices a missing file")
        # a build that took in a library the licence file does not cover is caught
        toc = os.path.join(tmp, "Analysis-00.toc")
        with open(toc, "w") as f:
            f.write(repr([("numpy", "x", "PYMODULE"), ("numpy.libs\\x.dll", "x", "BINARY"),
                          ("matplotlib.pyplot", "x", "PYMODULE"), ("json", "x", "PYMODULE")]))
        clean = check_build(toc)
        with open(toc, "w") as f:
            f.write(repr([("numpy", "x", "PYMODULE"), ("pip._internal", "x", "PYMODULE")]))
        dirty = check_build(toc)
        check(not clean and len(dirty) == 1 and "pip" in dirty[0],
              "--check-build passes a build of bundled libraries and catches one that took in another (pip)")
        # the 3D log: a module importing a library the log does not list is caught
        libs = log_libraries()
        check({"numpy", "matplotlib"} <= libs, "the 3D sources log lists its libraries (%s)" % ", ".join(sorted(libs)))
        with open(os.path.join(tmp, "unlogged3d.py"), "w") as f:
            f.write("import numpy\nimport scipy.sparse\nfrom . import x\nimport json\n")
        got = check_log(["unlogged3d"], folder=tmp)
        check(any("scipy" in p for p in got) and not any("numpy" in p or "json" in p for p in got)
              and any("not named" in p for p in got),
              "a 3D module that imports an unlisted library, or is not named in the log, is caught (%d problems)"
              % len(got))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    probs = check_log()
    have = [m for m in THREE_D_MODULES if os.path.isfile(os.path.join(HERE, m + ".py"))]
    check(not probs, "the 3D modules there are (%s) are in the log with every library they import%s" % (
        ", ".join(have) or "none yet", ": " + "; ".join(probs) if probs else ""))
    print("HEADLESS %s" % ("FAIL" if fails else "PASS"))
    return 1 if fails else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="provenance", description=__doc__.split("\n\n")[0])
    ap.add_argument("--write", metavar="FILE", help="write the licence texts of everything the app bundles")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--bundled", action="store_true", help="(inside the built app) check it carries the licences")
    ap.add_argument("--check-build", metavar="TOC", help="a PyInstaller Analysis-00.toc: fail if it bundles a "
                                                         "library the licence file does not cover")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    if a.bundled:
        folder = getattr(sys, "_MEIPASS", PROJECT)
        probs = check_bundled(folder)
        print("\n".join(probs) or "the app carries %s" % LICENCE_FILE)
        return 1 if probs else 0
    if a.check_build:
        probs = check_build(a.check_build)
        print("\n".join(probs) or "the licence file covers every library the build bundled (%s)"
              % ", ".join(bundled_distributions(a.check_build)))
        return 1 if probs else 0
    if a.write:
        entries = write(a.write)
        print("wrote %s: %d entries" % (a.write, len(entries)))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
