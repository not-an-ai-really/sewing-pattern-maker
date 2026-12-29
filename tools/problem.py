#!/usr/bin/env python3
"""
problem.py - a file about something that went wrong, for whoever looks into it (IMPROVEMENTS.md 63).

    parts = collect(base, person_file, build_folder, screen)      [(name, title, text, ticked)]
    write(path, words, parts)                                     a zip of what was ticked; -> path

Nothing is sent. The person sees every word that goes in, ticks what may, and hands the file over themselves. Names of people, the user's name and the places of
folders are taken out of everything (clean()). Measurements are only in it when they are ticked, and then without a name, notes, photos or what was said of a fitting.

    python tools\\problem.py --selftest
"""
import json
import os
import platform
import re
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from version import APP_VERSION

LOG = 150_000                                             # the last characters of app.log
KEEP = ("_block", "_size", "_estimated", "fit", "adjust", "adjust_garment", "design", "pattern", "machine")       # of a person, beside the measurements


def clean(text, names=(), home=None):
    """The text without the names of people and the places of folders."""
    home = home or os.path.expanduser("~")
    user = os.path.basename(home.rstrip("\\/"))
    spots = {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}
    for p in sorted(spots, key=len, reverse=True):
        if len(p) > 3:
            text = re.sub(re.escape(p), "<home>", text, flags=re.I)
    text = re.sub(r"(?i)([a-z]:[\\/]+users[\\/]+|/users/|/home/)[^\\/\"'\n]+", r"\1<user>", text)
    for k, n in enumerate(sorted({str(n).strip() for n in names if len(str(n).strip()) > 1}, key=len, reverse=True), 1):
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(n), "<person>", text, flags=re.I)
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(re.sub(r"\W+", "_", n)), "<person>", text, flags=re.I)
    if len(user) > 2:
        text = re.sub(r"(?<!\w)%s(?!\w)" % re.escape(user), "<user>", text, flags=re.I)
    # (no longer than an address can be: a long line without a space would take minutes else)
    return re.sub(r"[\w.+-]{1,64}@[\w-]{1,63}\.[\w.-]{1,190}", "<address>", text)


def people_in(base):
    d = os.path.join(base, "people")
    return [os.path.splitext(f)[0] for f in os.listdir(d) if f.lower().endswith(".json")] if os.path.isdir(d) else []


def _end_of(path, most):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - most * 2))
            return f.read().decode("utf-8", "replace")[-most:]
    except OSError:
        return ""


def body_of(path):
    """The measurements and choices of a person's file, without a name, a note, a photo or a fitting."""
    import people
    data = people.read(path)
    out = {k: data[k] for k in people.MEASURES if k in data}
    out.update({k: data[k] for k in KEEP if k in data})
    return json.dumps(out, indent=1, ensure_ascii=False)


def collect(base, person_file=None, folder=None, screen=""):
    names = people_in(base)
    import tkinter
    about = ["Sewing Pattern Maker %s%s" % (APP_VERSION, " (the .exe)" if getattr(sys, "frozen", False) else ""), "%s %s (%s)" % (platform.system(), platform.version(), platform.machine()),
             "Python %s, Tk %s" % (platform.python_version(), tkinter.TkVersion), "%s processor threads" % os.cpu_count()] + ([screen] if screen else [])
    try:
        import numpy
        import PIL
        about.append("numpy %s, Pillow %s" % (numpy.__version__, PIL.__version__))
    except ImportError:
        pass
    parts = [("about.txt", "The app and the computer: version, Windows, screen", "\n".join(about), True)]
    log = _end_of(os.path.join(base, "app.log"), LOG)
    if log.strip():
        parts.append(("app.log", "The app's list of errors", clean(log, names), True))
    build = _end_of(os.path.join(folder, "build.json"), 100_000) if folder else ""
    if build:
        parts.append(("build.json", "What the last pattern was made from", clean(build, names), True))
    if person_file and os.path.exists(person_file):
        try:
            parts.append(("body.json", "The measurements, designs and corrections (without the name)", clean(body_of(person_file), names), False))
        except (OSError, ValueError):
            pass
    return parts


def write(path, words, parts, names=()):
    tmp = path + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("what happened.txt", clean(words.strip(), names) + "\n")
            for name, _t, text, _on in parts:
                z.writestr(name, text)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return path


class ProblemWindow:
    """What happened, what goes into the file, every word of it to be read first."""

    def __init__(self, parent, look, parts, names, save, page):
        import tkinter as tk
        from tkinter import ttk
        self.parts, self.names, self.save_, C, S, F = parts, names, save, look["C"], look["S"], look["F"]
        w = self.win = tk.Toplevel(parent)
        w.title("Report a problem")
        w.configure(bg=C["bg"])
        w.transient(parent)
        w.bind("<Escape>", lambda e: w.destroy())
        lab = lambda p, text, size=10, weight="normal", colour=None, **kw: tk.Label(p, text=text, bg=C["bg"], fg=colour or C["text"], font=F(size, weight), justify="left", anchor="w", **kw)
        lab(w, "What went wrong?", 14, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        lab(w, "What did you do, what did you expect, and what came? This makes a file on your computer. Nothing is sent: you give it to whoever helps you.", 10, colour=C["sub"],
            wraplength=S(640)).pack(anchor="w", padx=S(14))
        self.text = tk.Text(w, height=5, wrap="word", bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat", font=F(11), padx=S(6), pady=S(4))
        self.text.pack(fill="x", padx=S(14), pady=S(8))
        lab(w, "What goes in with it (names and folders are taken out)", 10, "bold").pack(anchor="w", padx=S(14))
        self.on = []
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.view = tk.Text(w, height=12, wrap="none", bg=C["card"], fg=C["sub"], relief="flat", font=("Consolas", 9), padx=S(6), pady=S(4), state="disabled")
        for k, (name, title, _x, on) in enumerate(parts):
            r = tk.Frame(w, bg=C["bg"])
            r.pack(fill="x", padx=S(14))
            v = tk.BooleanVar(value=on)
            self.on.append(v)
            tk.Checkbutton(r, text=title, variable=v, bg=C["bg"], fg=C["text"], selectcolor=C["card"], activebackground=C["bg"], activeforeground=C["text"], font=F(10)).pack(side="left")
            ttk.Button(r, text="Read it", style=look["button"], command=lambda k=k: self.read(k)).pack(side="right", pady=S(2))
        self.view.pack(fill="both", expand=True, padx=S(14), pady=(S(6), 0))
        self.said = lab(foot, "", 10, colour=C["sub"], wraplength=S(300))
        self.said.pack(side="left")
        ttk.Button(foot, text="Save the file...", style=look["accent"], command=self.save).pack(side="right")
        ttk.Button(foot, text="Where problems are reported", style=look["button"], command=page).pack(side="right", padx=S(6))
        ttk.Button(foot, text="Close", style=look["button"], command=w.destroy).pack(side="right")
        self.read(0)

    def read(self, k):
        self.view.configure(state="normal")
        self.view.delete("1.0", "end")
        self.view.insert("1.0", self.parts[k][2])
        self.view.configure(state="disabled")

    def save(self, path=None):
        path = path or self.save_()
        if not path:
            return None
        try:
            write(path, self.text.get("1.0", "end"), [p for p, v in zip(self.parts, self.on) if v.get()], self.names)
        except OSError as ex:
            self.said.configure(text="Not saved: %s" % ex)
            return None
        self.said.configure(text="Saved: %s" % os.path.basename(path))
        return path


def selftest():
    import tempfile
    ok = True

    def check(cond, what):
        nonlocal ok
        ok &= bool(cond)
        print("  [%s] %s" % ("PASS" if cond else "FAIL", what), flush=True)
    home = "C:\\Users\\Wilhelmina"
    t = clean('File "C:\\Users\\Wilhelmina\\Documents\\x.py" and C:/Users/Wilhelmina/y, C:\\\\Users\\\\Wilhelmina\\\\z; Al is tall, also Anna Maria, anna_maria.json; Wilhelmina wrote to w.m@example.org; /home/bob/x; ' + "-" * 90 + 'zed@example.org', ["Al", "Anna Maria"], home)
    check(not re.search(r"wilhelmina|anna|example|bob|zed|(?<!\w)Al(?!\w)", t, re.I) and "tall, also" in t and "x.py" in t, "names, folders and addresses are taken out, words that only hold a name stay: %s" % t)
    import time
    t0 = time.time()
    for odd in ("x" * LOG, "a." * (LOG // 2), "C:\\Users\\" * (LOG // 9), "a@" * (LOG // 2), "/home/" * (LOG // 6), "_" * LOG):
        clean(odd, ["Al", "Anna Maria"], home)
    check(time.time() - t0 < 3, "a long line without a space does not hold the window up (%.2f s for six of them)" % (time.time() - t0))
    with tempfile.TemporaryDirectory() as base:
        os.makedirs(os.path.join(base, "people"))
        person = os.path.join(base, "people", "Zoe Quux.json")
        with open(person, "w", encoding="utf-8") as f:
            json.dump(dict(chest=987.0, _note="SECRET", figure={"photo": "SECRET.jpg"}, sewn={"tee": [{"notes": "SECRET"}]}, outfits={"SECRET": 1}, design={"tee": {"options": {"sleeves": "long"}}}), f)
        with open(os.path.join(base, "app.log"), "w", encoding="utf-8") as f:
            f.write("x" * (LOG + 5000) + "\nreading %s: broken\n" % person)
        build = os.path.join(base, "Zoe Quux", "tee")
        os.makedirs(build)
        with open(os.path.join(build, "build.json"), "w") as f:
            f.write('{"garment": "tee", "mark": ["#ABC123"]}')
        parts = collect(base, person, build, "1920 x 1080")
        on = {n: q for n, _t, _x, q in parts}
        check(on == {"about.txt": True, "app.log": True, "build.json": True, "body.json": False}, "the measurements are not ticked, the rest is")
        path = write(os.path.join(base, "problem.zip"), "Zoe Quux's skirt is too long", parts, people_in(base))
        with zipfile.ZipFile(path) as z:
            text = "\n".join(z.read(n).decode("utf-8") for n in z.namelist())
            names = z.namelist()
        check("Zoe" not in text and "Quux" not in text and "SECRET" not in text and "987" in text and "long" in text and "broken" in text and len(names) == 5, "in the file: no name, note, photo or fitting; the numbers only because they were asked for")
        check(APP_VERSION in text and "1920 x 1080" in text and len(text) < LOG + 20000, "the version, the screen and the end of the log are in it")
        check(len(collect(os.path.join(base, "nowhere"))) == 1, "with nothing there it still tells about the app")
    print("HEADLESS %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:] != ["--selftest"]:
        raise SystemExit(__doc__)
    sys.exit(selftest())
