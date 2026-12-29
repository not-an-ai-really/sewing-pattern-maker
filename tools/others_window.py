#!/usr/bin/env python3
"""
others_window.py - "Make this for other people": one person's designs for the rest of the family or for friends (IMPROVEMENTS.md 63).

    OthersWindow(parent, look, who, data, titles, garments, others, take, make)
        garments: what is offered (those with a design and those selected)     others: {name: the person's data}
        take(names, garments)      the designs are taken over               make(names, garments)      and the patterns made

Only designs go over (share.hand_over): never a measurement, a fit style, a correction, or a note of how something fitted. Every design is drafted for every
person who is ticked before it is offered, and what does not work out is said beside their name.

Tests: win.wait(), win.people, win.garments, win.go(make).
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import share  # noqa: E402
from import_window import Working  # noqa: E402


class OthersWindow(Working):
    def __init__(self, parent, look, who, data, titles, garments, others, take=None, make=None):
        import tkinter as tk
        from tkinter import ttk
        self._setup(parent, look, "Make this for other people")
        self.who, self.data, self.titles, self.others = who, data, titles, others
        self.do = dict(take=take, make=make)
        C, S, w = self.C, self.S, self.win
        self.warn = "#ff8a80" if sum(int(C["bg"][k:k + 2], 16) for k in (1, 3, 5)) < 384 else "#b3261e"
        self.lab(w, "%s's designs for other people" % who, 13, "bold").pack(anchor="w", padx=S(14), pady=(S(10), 0))
        self.lab(w, "The design goes over: neckline, sleeves, pockets, lengths you changed. Each pattern is drafted from that person's own measurements, with their own fit "
                    "style and corrections. No measurement is copied.", 10, colour=C["sub"], wraplength=S(640)).pack(anchor="w", padx=S(14))
        foot = tk.Frame(w, bg=C["bg"])
        foot.pack(side="bottom", fill="x", padx=S(14), pady=S(10))
        self.b_make = ttk.Button(foot, text="Take over and make the patterns", style=look["accent"], command=lambda: self.go(True))
        self.b_make.pack(side="right")
        self.b_take = ttk.Button(foot, text="Only take the designs over", style=look["button"], command=lambda: self.go(False))
        self.b_take.pack(side="right", padx=S(8))
        ttk.Button(foot, text="Cancel", style=look["button"], command=self.close).pack(side="left")
        body = tk.Frame(w, bg=C["bg"])
        body.pack(fill="both", expand=True, padx=S(14), pady=S(10))
        tick = lambda p, text, var: tk.Checkbutton(p, text=text, variable=var, bg=C["bg"], fg=C["text"], selectcolor=C["card"], activebackground=C["bg"], activeforeground=C["text"],
                                                   font=self.F(11), anchor="w", command=self.ask)
        left = tk.Frame(body, bg=C["bg"])
        left.pack(side="left", fill="y", anchor="n", padx=(0, S(30)))
        self.lab(left, "Which garments", 10, "bold").pack(anchor="w")
        self.garments, self.people, self.words = {}, {}, {}
        for g, on in garments:
            self.garments[g] = tk.BooleanVar(value=on)
            tick(left, titles.get(g, g) + ("" if (data.get("design") or {}).get(g) else "  (as drafted)"), self.garments[g]).pack(anchor="w")
        right = tk.Frame(body, bg=C["bg"])
        right.pack(side="left", fill="both", expand=True, anchor="n")
        self.lab(right, "For whom", 10, "bold").pack(anchor="w")
        for n in others:
            self.people[n] = tk.BooleanVar(value=len(others) == 1)
            tick(right, n, self.people[n]).pack(anchor="w")
            self.words[n] = self.lab(right, "", 9, colour=C["sub"], wraplength=S(400))
            self.words[n].pack(anchor="w", padx=(S(24), 0))
        if not others:
            self.lab(right, "There is nobody else yet. Add them with \"+ New person\": a standard size will do to begin with.", 10, colour=C["sub"], wraplength=S(400)).pack(anchor="w")
        self.bad = {}
        self.ask()
        w.after(30, self._poll)

    def chosen(self):
        return [n for n, v in self.people.items() if v.get()], [g for g, v in self.garments.items() if v.get()]

    def ask(self):
        """What is ticked, drafted for each of them."""
        names, keys = self.chosen()
        for b in (self.b_make, self.b_take):
            b.configure(state="disabled")
        for n, l_ in self.words.items():
            l_.configure(text="Trying it..." if n in names and keys else "", fg=self.C["sub"])
        if names and keys:
            self._want = (lambda: {n: {g: share.trial_for(self.data, self.others[n], g) for g in keys} for n in names}, self.tried)
        else:
            self._want = None

    def tried(self, got, ex):
        names, keys = self.chosen()
        if ex is not None or got is None or set(got) != set(names) or any(set(e) != set(keys) for e in got.values()):
            return                                            # (of an earlier question)
        self.bad = {n: [g for g, bad in e.items() if bad] for n, e in got.items()}
        for n, e in got.items():
            lines = ["%s: %s." % (self.titles.get(g, g), "; ".join(bad[:2])) for g, bad in e.items() if bad]
            known = [self.titles.get(g, g) for g in keys if (self.others[n].get("design") or {}).get(g)]
            drawn = [self.titles.get(g, g) for g in keys if share.drawn(self.data, g)]
            more = (["%s has a design of the %s: it is replaced, and stays under Earlier versions." % (n, ", ".join(known))] if known else []) + (
                ["Pieces of the %s were drawn by hand and keep the size they were drawn in." % ", ".join(drawn)] if drawn else [])
            self.words[n].configure(text="\n".join((lines or ["It works out."]) + more), fg=self.warn if lines else self.C["sub"])
        some = any(set(keys) - set(self.bad[n]) for n in names)
        for b in (self.b_make, self.b_take):
            b.configure(state="normal" if some else "disabled")

    def go(self, make):
        """What works out for each is handed over; what does not is left out, as was said."""
        names, keys = self.chosen()
        todo = {n: [g for g in keys if g not in self.bad.get(n, keys)] for n in names}
        todo = {n: k for n, k in todo.items() if k}
        if not todo:
            return
        self.win.destroy()
        self.do["make" if make else "take"](todo)
