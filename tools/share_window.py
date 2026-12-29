#!/usr/bin/env python3
"""
share_window.py - the two windows of a shared project (share.py): what goes into it, and what came with one.

    ShareWindow(parent, look, who, data, titles, pdfs, done)       pdfs(garment) -> [the PDFs made for this person]; done(path)
    OpenWindow(parent, look, path, who, data, titles, take)        take(project, garments): the designs for this person

Tests: win.save(path); win.wait(), win.vars, win.ok().
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import share  # noqa: E402
from import_window import Working  # noqa: E402


def _tick(self, parent, text, var, **kw):
    return self.tk.Checkbutton(parent, text=text, variable=var, bg=self.C["bg"], fg=self.C["text"], selectcolor=self.C["card"], activebackground=self.C["bg"],
                               activeforeground=self.C["text"], font=self.F(kw.pop("size", 10)), anchor="w", **kw)


class ShareWindow(Working):
    def __init__(self, parent, look, who, data, titles, pdfs=None, done=None):
        import tkinter as tk
        from tkinter import ttk

        import design
        self._setup(parent, look, "Share designs")
        self.who, self.data, self.done, self.pdfs = who, data, done, pdfs or (lambda g: [])
        C, S, w = self.C, self.S, self.win
        self.lab(w, "Share designs with a friend", 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.lab(w, "One file (.spm) with the designs you tick. Your friend opens it in this app and gets the patterns for their own measurements. "
                    "Yours, your name, your fit corrections and your photos are not in it.", 10, colour=C["sub"], wraplength=S(560)).pack(anchor="w", padx=S(14))
        mine = [g for g in titles if (data.get("design") or {}).get(g)]
        self.vars = {}
        box = tk.Frame(w, bg=C["bg"])
        box.pack(fill="x", padx=S(14), pady=(S(8), 0))
        for g in mine:
            self.vars[g] = tk.BooleanVar(value=len(mine) == 1)
            names = design.versions(data, g)
            _tick(self, box, "%s%s" % (titles[g], "   (%s)" % ", ".join(names) if names else ""), self.vars[g]).pack(anchor="w", fill="x")
        if not mine:
            self.lab(box, "%s has no design yet. Make one with 'Design a garment...'." % who, 10, colour=C.get("warn", "#b3261e")).pack(anchor="w")
        else:
            self.lab(box, "The names in brackets go along: change one that names somebody.", 9, colour=C["sub"]).pack(anchor="w")
        self.vtitle = tk.StringVar()
        self.lab(w, "Name of the project", 10, "bold").pack(anchor="w", padx=S(14), pady=(S(8), 0))
        ttk.Entry(w, textvariable=self.vtitle, font=self.F(10)).pack(fill="x", padx=S(14))
        self.lab(w, "A word to your friend: fabric, what to watch", 10, "bold").pack(anchor="w", padx=S(14), pady=(S(8), 0))
        self.notes = tk.Text(w, height=4, wrap="word", bg=C["card"], fg=C["text"], insertbackground=C["text"], relief="flat", font=self.F(10), padx=S(6), pady=S(4))
        self.notes.pack(fill="x", padx=S(14))
        self.vpdf = tk.BooleanVar(value=False)
        _tick(self, w, "Put the printed patterns (PDF) in too: they show %s's sizes" % who, self.vpdf).pack(anchor="w", padx=S(12), pady=(S(6), 0))
        self.msg = self.lab(w, "", 10, colour=C.get("warn", "#b3261e"), wraplength=S(560))
        self.msg.pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(fill="x", padx=S(14), pady=S(10))
        self.b_ok = ttk.Button(foot, text="Save the project...", style=look["accent"], command=self.save, state="normal" if mine else "disabled")
        self.b_ok.pack(side="right")
        ttk.Button(foot, text="Cancel", style=look["button"], command=self.close).pack(side="right", padx=S(8))
        w.after(30, self._poll)

    def save(self, path=None):
        keys = [g for g, v in self.vars.items() if v.get()]
        if not keys:
            return self.msg.configure(text="Tick at least one garment.")
        title = self.vtitle.get().strip()
        if path is None:
            from tkinter import filedialog
            safe = "".join(c for c in title or "design" if c.isalnum() or c in " -_").strip() or "design"
            path = filedialog.asksaveasfilename(parent=self.win, title="Save the project", initialfile=safe + share.TYPE, defaultextension=share.TYPE,
                                                filetypes=[("Shared project", "*" + share.TYPE)])
            if not path:
                return
        files = {g: self.pdfs(g) for g in keys} if self.vpdf.get() else None
        notes, data = self.notes.get("1.0", "end").strip(), self.data
        self.msg.configure(text="Writing it...")
        self.b_ok.configure(state="disabled")

        def then(said, ex):
            if ex is not None:
                self.b_ok.configure(state="normal")
                return self.msg.configure(text="Not saved: %s." % str(ex).rstrip("."))
            self.close()
            if self.done:
                self.done(path, said)
        self._want = (lambda: share.make(path, data, keys, title, notes, files), then)


class OpenWindow(Working):
    def __init__(self, parent, look, path, who, data, titles, take=None):
        import tkinter as tk
        from tkinter import ttk
        self._setup(parent, look, "A shared project")
        self.look, self.who, self.data, self.titles, self.take, self.P = look, who, data, titles, take, None
        self.vars, self.trouble, self.photos = {}, {}, []
        C, S, w = self.C, self.S, self.win
        self.head = self.lab(w, os.path.basename(path), 13, "bold")
        self.head.pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.sub = self.lab(w, "Reading...", 10, colour=C["sub"], wraplength=S(620))
        self.sub.pack(anchor="w", padx=S(14))
        self.body = tk.Frame(w, bg=C["bg"])
        self.body.pack(fill="both", expand=True, padx=S(14), pady=S(8))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.b_ok = ttk.Button(foot, text="Use for %s" % who, style=look["accent"], command=self.ok, state="disabled")
        self.b_ok.pack(side="right")
        ttk.Button(foot, text="Close", style=look["button"], command=self.close).pack(side="right", padx=S(8))
        self.b_pdf = ttk.Button(foot, text="Save the sender's PDFs...", style=look["button"], command=self.pdfs)

        def job():
            P = share.read(path)
            return P, {g: P.trial(g, data) for g in P.garments}
        self._start(job, self._opened)
        w.after(30, self._poll)

    def _opened(self, got, ex):
        from PIL import ImageTk
        tk, C, S = self.tk, self.C, self.S
        if ex is not None:
            self.sub.configure(text="%s." % (str(ex)[:1].upper() + str(ex)[1:]).rstrip("."), fg=C.get("warn", "#b3261e"))
            return
        self.P, self.trouble = got
        P = self.P
        self.head.configure(text=P.title)
        self.sub.configure(text=P.notes or "No word came with it.")
        for line in P.said:
            self.lab(self.body, line, 10, colour=C.get("warn", "#b3261e"), wraplength=S(620)).pack(anchor="w")
        for g, e in P.garments.items():
            row = tk.Frame(self.body, bg=C["bg"])
            row.pack(fill="x", pady=(S(6), 0))
            im = P.picture(g)
            if im is not None:
                im.thumbnail((S(170), S(110)))
                self.photos.append(ImageTk.PhotoImage(im, master=self.win))
                tk.Label(row, image=self.photos[-1], bg=C["bg"]).pack(side="left", padx=(0, S(10)))
            col = tk.Frame(row, bg=C["bg"])
            col.pack(side="left", fill="x", expand=True)
            bad = self.trouble[g]
            broken = any(b.startswith("it cannot be drafted") for b in bad)
            self.vars[g] = tk.BooleanVar(value=not bad)
            _tick(self, col, self.titles.get(g, g), self.vars[g], size=11, state="disabled" if broken else "normal", command=self.count).pack(anchor="w", fill="x")
            has = bool((self.data.get("design") or {}).get(g))
            words = [e["words"]]
            if e["style"] != "regular":
                words.append("The sender wears it %s; your own fit style stays." % e["style"])
            if e["drawn"]:
                words.append("%d of its pieces %s drawn by hand and will not follow your measurements." % (e["drawn"], "was" if e["drawn"] == 1 else "were"))
            if has:
                words.append("%s has a design of this garment: it is replaced, and stays under Earlier versions." % self.who)
            self.lab(col, " ".join(words), 9, colour=C["sub"], wraplength=S(430)).pack(anchor="w")
            if bad:
                self.lab(col, "For %s %s." % (self.who, "; ".join(bad[:3])), 9, colour=C.get("warn", "#b3261e"), wraplength=S(430)).pack(anchor="w")
        if P.files:
            self.b_pdf.pack(side="left")
        self.count()

    def count(self):
        self.b_ok.configure(state="normal" if any(v.get() for v in self.vars.values()) else "disabled")

    def pdfs(self, folder=None):
        if folder is None:
            from tkinter import filedialog
            folder = filedialog.askdirectory(parent=self.win, title="Where to put the PDFs")
            if not folder:
                return
        try:
            n = len(self.P.save_files(folder))
        except (OSError, share.ShareError) as ex:
            return self.sub.configure(text="Not saved: %s." % ex)
        self.sub.configure(text="%d PDF%s saved. They were made for the sender's body." % (n, "" if n == 1 else "s"))

    def ok(self):
        keys = [g for g, v in self.vars.items() if v.get()]
        if self.P is None or not keys:
            return
        self.win.destroy()
        if self.take:
            self.take(self.P, keys)
