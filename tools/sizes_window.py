#!/usr/bin/env python3
"""
sizes_window.py - the window that asks for the sizes of a multi-size pattern (sizes.py): whose table, which sizes, the height,
the paper (IMPROVEMENTS.md, 60).

    win = SizesWindow(parent, keys, names, look, unit, work, folder, like=(who, their file), on_done=open_it)
    work(job, done): runs job() beside the window, then done(what it returned was true)
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import fit  # noqa: E402
import lengths  # noqa: E402

PAPER = [("A4 pages to stick together", "a4"), ("Letter pages to stick together", "letter"), ("One large sheet (copy shop, projector)", None)]
HEIGHT = {"men": 1780.0, "women": 1650.0}


class SizesWindow:
    def __init__(self, parent, keys, names, look, unit, work, folder, like=None, women=False, letter=False, on_done=None):
        """keys: the garments to choose from; names: {key: its title}; like: None or (name, file of a person) whose design is offered."""
        import tkinter as tk
        from tkinter import ttk
        self.tk, self.ttk, self.C, self.S, self.F = tk, ttk, look["C"], look["S"], look["F"]
        self.keys, self.names, self.unit, self.work, self.folder, self.like, self.on_done = list(keys), names, unit, work, folder, like, on_done
        self.path = None
        C, S = self.C, self.S
        w = self.win = tk.Toplevel(parent)
        w.title("Several sizes in one PDF")
        w.configure(bg=C["bg"])
        w.transient(parent)
        w.bind("<Escape>", lambda e: w.destroy())
        self.lab(w, "Several sizes in one PDF", 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.lab(w, "Each piece is drawn in all the sizes, one inside the other, and each size is a layer: show and print only the ones you want. "
                    "Every size is drafted from its own body, from a table of averages; for a real person, their own measurements fit better.",
                 10, colour=C["sub"], wraplength=S(520)).pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.b_ok = ttk.Button(foot, text="Make the PDF", style=look["accent"], command=self.make)
        self.b_ok.pack(side="right")
        ttk.Button(foot, text="Close", style=look["button"], command=w.destroy).pack(side="right", padx=S(8))
        self.note = self.lab(w, "", 10, wraplength=S(520))
        self.note.pack(side="bottom", anchor="w", padx=S(14), pady=(S(6), 0))
        f = tk.Frame(w, bg=C["bg"])
        f.pack(fill="both", expand=True, padx=S(14), pady=(S(8), 0))
        row = iter(range(9))

        def line(words):
            r = next(row)
            self.lab(f, words, 11, "bold").grid(row=r, column=0, sticky="nw", padx=(0, S(12)), pady=S(3))
            q = tk.Frame(f, bg=C["bg"])
            q.grid(row=r, column=1, sticky="w", pady=S(3))
            return q
        self.vkey = tk.StringVar(value=names[self.keys[0]])
        ttk.Combobox(line("Garment"), textvariable=self.vkey, state="readonly", values=[names[k] for k in self.keys], width=34, font=F_(look, 11)).pack()
        self.vkind = tk.StringVar(value="women" if women else "men")
        q = line("Sizes for")
        for t, v in (("Women", "women"), ("Men", "men")):
            ttk.Radiobutton(q, text=t, value=v, variable=self.vkind, command=self.table).pack(side="left", padx=(0, S(12)))
        self.box = line("Sizes")
        self.vheight = tk.StringVar()
        q = line("Body height")
        ttk.Entry(q, textvariable=self.vheight, width=9, font=F_(look, 11)).pack(side="left")
        self.lab(q, unit, 10, colour=C["sub"]).pack(side="left", padx=S(6))
        self.vpaper = tk.StringVar(value=PAPER[1 if letter else 0][0])
        ttk.Combobox(line("Paper"), textvariable=self.vpaper, state="readonly", values=[t for t, _v in PAPER], width=34, font=F_(look, 11)).pack()
        self.vlike = tk.BooleanVar(value=bool(like))
        if like:
            ttk.Checkbutton(line("Design"), text="As %s has it (design and fit style; not their body or corrections)" % like[0], variable=self.vlike).pack()
        self.vsize = {}
        self.table()

    def lab(self, parent, text, size=10, weight="normal", colour=None, **kw):
        return self.tk.Label(parent, text=text, bg=self.C["bg"], fg=colour or self.C["text"], font=self.F(size, weight), justify="left", anchor="w", **kw)

    def table(self):
        """The sizes of the chosen table, four in the middle ticked."""
        for ch in self.box.winfo_children():
            ch.destroy()
        rows = fit.SIZES[self.vkind.get()]
        k = len(rows) // 2
        self.vsize = {}
        for i, (n, chest) in enumerate(rows):
            v = self.vsize[n] = self.tk.BooleanVar(value=k - 2 <= i < k + 2)
            c = self.ttk.Checkbutton(self.box, text="%s  (%s)" % (n, lengths.show(chest, self.unit)), variable=v)
            c.grid(row=i // 4, column=i % 4, sticky="w", padx=(0, self.S(10)))
        self.lab(self.box, "In brackets: %s, %s" % ("bust" if self.vkind.get() == "women" else "chest", self.unit), 9, colour=self.C["sub"]).grid(
            row=9, column=0, columnspan=4, sticky="w")
        self.vheight.set(lengths.show(HEIGHT[self.vkind.get()], self.unit))

    def say(self, words, wrong=False):
        self.note.configure(text=words, fg="#d93025" if wrong else self.C["text"])

    def make(self):
        """Draft and write it, beside the window."""
        import sizes
        try:
            high = lengths.parse(self.vheight.get(), self.unit)
            if not 1300 <= high <= 2200:
                raise ValueError("a body height of %s %s is not possible for an adult" % (self.vheight.get(), self.unit))
            who = sizes.bodies(self.vkind.get(), [n for n, v in self.vsize.items() if v.get()], high)
            if not who:
                raise ValueError("choose at least one size")
        except (ValueError, TypeError) as ex:
            self.say(str(ex)[:1].upper() + str(ex)[1:] + ".", True)
            return
        key = next(k for k in self.keys if self.names[k] == self.vkey.get())
        paper = dict(PAPER)[self.vpaper.get()]
        like = self.like[1] if self.like and self.vlike.get() else None
        path = os.path.join(self.folder, "%s_%s_%s.pdf" % (key, "-".join(n.replace(" ", "") for n, _r in (who[0], who[-1])), paper or "sheet"))
        got = {}

        def job():
            try:
                made, bad = sizes.draft(key, who, like)
                got.update(sizes.write(made, path, paper), bad=bad, sizes=[n for n, _g in made])
            except (ValueError, OSError, RuntimeError) as ex:
                got["error"] = str(ex)
            return "error" not in got

        def done(ok):
            if self.on_done and ok:
                self.on_done(path)
            self.path = path if ok else None
            if not self.win.winfo_exists():
                return
            self.b_ok.state(["!disabled"])
            if not ok:
                self.say("Not made: %s." % got.get("error", "see Details"), True)
                return
            lines = ["%s: %s, %s." % (os.path.basename(path), ", ".join(got["sizes"]), "%d pages" % got["pages"] if got["pages"] > 1 else
                                     "one sheet of %.0f x %.0f cm" % (got["sheet"][0] / 10, got["sheet"][1] / 10))]
            lines += ["Size %s is left out: %s." % b for b in got["bad"]] + ["%s." % n for n in got["notes"][:4]]
            self.say("\n".join(lines))
        self.say("Drafting %d sizes..." % len(who))
        if self.work(job, done):
            self.b_ok.state(["disabled"])
        else:
            self.say("")


def F_(look, size):
    return look["F"](size)
